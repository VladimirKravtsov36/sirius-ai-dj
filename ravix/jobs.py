"""Задания генерации (задача 4, блок 06 §03–04): job_id ↔ task_id, фоновый опрос.

Каждый принятый запрос создаёт одну задачу на GPU. Статусы: running → done |
failed | unknown; текст исходника при отсутствии в каталоге сервер получает
сам (Whisper → LLM), `lyrics_failed` живёт в чате, не здесь.
Аудио передаётся абсолютными путями в /tmp/ravix-{job_id}/ (оба процесса на
одном Pod). WAV проверяется до публикации.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from .acestep_client import AceStepClient, AceStepError
from .storage.files import Storage
from .wavcheck import WavCheckError, check_wav

LOGGER = logging.getLogger(__name__)

POLL_INTERVAL_S = 2.5
# Доска: «При таймауте с task_id опрашиваем ту же задачу» — не бросаем задачу
# быстро; через лимит помечаем unknown (запуск не подтверждён).
TASK_TIMEOUT_S = 20 * 60

OnFinish = Callable[["Job", str | None, str | None], Awaitable[None]]


@dataclass
class Job:
    job_id: str
    sid: str
    chat_id: str
    plan: dict[str, Any]          # src_track_id, reference_track_id, prompt, candidates
    recipe: dict[str, Any]        # всё сохраняемое в generations/{id}/recipe.json
    status: str = "running"       # running | done | failed | unknown
    task_id: str | None = None
    result_audio_id: str | None = None
    error: str | None = None
    attempts: int = 0
    created: float = field(default_factory=time.time)

    def public_view(self) -> dict[str, Any]:
        return {"job_id": self.job_id, "status": self.status,
                "result_audio_id": self.result_audio_id}


class JobManager:
    def __init__(
        self,
        storage: Storage,
        ace: AceStepClient,
        on_finish: OnFinish,
        *,
        tmp_root: str | Path = "/tmp",
        poll_interval: float = POLL_INTERVAL_S,
        task_timeout: float = TASK_TIMEOUT_S,
    ) -> None:
        self._storage = storage
        self._ace = ace
        self._on_finish = on_finish
        self._tmp_root = Path(tmp_root)
        self._poll_interval = poll_interval
        self._task_timeout = task_timeout
        self._jobs: dict[str, Job] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    # --- состояние --------------------------------------------------------
    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def busy(self) -> bool:
        """Одна GPU — одна задача; очередь нет, занятость → 409."""
        return any(job.status == "running" for job in self._jobs.values())

    def prepare_job_dir(self, job_id: str, src_path: Path,
                        reference_path: Path | None = None) -> tuple[Path, Path]:
        """Копии для генератора: /tmp/ravix-{job_id}/{source,reference}.wav.

        В relyrics референса нет: reference.wav дублирует source, чтобы
        структура файлов задания оставалась прежней; в payload он не попадает.
        """
        job_dir = self._tmp_root / f"ravix-{job_id}"
        job_dir.mkdir(parents=True, exist_ok=True)
        src_copy = job_dir / "source.wav"
        ref_copy = job_dir / "reference.wav"
        shutil.copyfile(src_path, src_copy)
        shutil.copyfile(reference_path or src_path, ref_copy)
        return src_copy, ref_copy

    def drop_job_dir(self, job_id: str) -> None:
        shutil.rmtree(self._tmp_root / f"ravix-{job_id}", ignore_errors=True)

    # --- запуск -----------------------------------------------------------
    def submit(self, *, sid: str, chat_id: str, plan: dict[str, Any],
               lyrics: str, vocal_language: str,
               src_path: Path, ref_path: Path | None = None) -> Job:
        if self.busy():
            raise RuntimeError("submit при занятой GPU")
        job_id = uuid.uuid4().hex[:12]
        recipe = {
            "job_id": job_id,
            "sid": sid,
            "chat_id": chat_id,
            "plan": plan,
            "prompt": plan["prompt"],
            "src_track_id": plan["src_track_id"],
            "reference_track_id": plan["reference_track_id"],
            "lyrics": lyrics,
            "vocal_language": vocal_language,
            "status": "running",
            "attempts": 0,
        }
        job = Job(job_id=job_id, sid=sid, chat_id=chat_id, plan=plan, recipe=recipe)
        self._jobs[job_id] = job
        src_copy, ref_copy = self.prepare_job_dir(job_id, src_path, ref_path)
        # Полный запрос сохраняем в recipe: ID, роли, промпт, seed и настройки
        # версии должны восстанавливаться для повтора (блок 04 доски).
        payload = self._ace.build_cover_payload(
            src_audio_path=str(src_copy),
            reference_audio_path=str(ref_copy) if ref_path is not None else None,
            prompt=plan["prompt"], lyrics=lyrics, vocal_language=vocal_language,
            operation=plan.get("operation", "cover"),
        )
        job.recipe["release"] = payload
        self._spawn(job, payload)
        return job

    def retry(self, job: Job, src_path: Path, ref_path: Path) -> None:
        """Повтор подтверждённого сбоя теми же параметрами (тот же job_id)."""
        job.status = "running"
        job.error = None
        job.task_id = None  # новая попытка не опрашивает предыдущую (ревью)
        job.result_audio_id = None
        job.recipe["status"] = "running"
        job.recipe.pop("task_id", None)
        job.recipe.pop("error", None)
        self.drop_job_dir(job.job_id)
        src_copy, ref_copy = self.prepare_job_dir(job.job_id, src_path, ref_path)
        payload = dict(job.recipe.get("release") or {})
        payload["src_audio_path"] = str(src_copy)
        if ref_path is not None:
            payload["reference_audio_path"] = str(ref_copy)
        else:
            # relyrics: референса нет — поле уходит из payload совсем.
            payload.pop("reference_audio_path", None)
        job.recipe["release"] = payload
        self._spawn(job, payload)

    def _spawn(self, job: Job, payload: dict) -> None:
        job.attempts += 1
        job.recipe["attempts"] = job.attempts
        self._storage.save_generation(job.job_id, job.recipe)
        task = asyncio.create_task(self._run_job(job, payload), name=f"job-{job.job_id}")
        task.add_done_callback(self._log_crash)
        self._tasks[job.job_id] = task

    @staticmethod
    def _log_crash(task: asyncio.Task) -> None:
        """Молчаливые падения фоновой задачи недопустимы: задача на GPU и деньги."""
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            LOGGER.error("Фоновая задача %s упала: %r", task.get_name(), exc)

    # --- восстановление после перезапуска ---------------------------------
    def recover(self, running_recipes: list[dict[str, Any]]) -> list[str]:
        """Продолжить наблюдение за задачами, не завершёнными до рестарта.

        `running_recipes` — recipe.json со статусом running из storage.
        Возвращает список job_id, которые продолжают опрос.
        """
        resumed: list[str] = []
        for recipe in running_recipes:
            job_id = str(recipe.get("job_id") or "")
            plan = dict(recipe.get("plan") or {})
            if not job_id or not plan:
                continue
            job = Job(job_id=job_id, sid=str(recipe.get("sid", "")),
                      chat_id=str(recipe.get("chat_id", "")), plan=plan, recipe=recipe)
            job.attempts = int(recipe.get("attempts") or 0)
            self._jobs[job_id] = job
            job_dir = self._tmp_root / f"ravix-{job_id}"
            src_copy, ref_copy = job_dir / "source.wav", job_dir / "reference.wav"
            if not (src_copy.is_file() and ref_copy.is_file()):
                job.status = "unknown"
                job.error = "Файлы задачи пропали после перезапуска"
                job.recipe["status"] = "unknown"
                self._storage.save_generation(job_id, job.recipe)
                continue
            task = asyncio.create_task(self._resume_poll(job), name=f"job-{job_id}")
            task.add_done_callback(self._log_crash)
            self._tasks[job_id] = task
            resumed.append(job_id)
        return resumed

    # --- фон --------------------------------------------------------------
    async def _run_job(self, job: Job, payload: dict) -> None:
        try:
            job.task_id = await self._ace.release_cover(payload)
        except AceStepError as exc:
            # Потерянный ответ (таймаут/сеть) ≠ подтверждённый отказ: ACE-Step
            # мог принять задачу и считает её на GPU. Помечаем unknown, не
            # разрешаем повтор и не удаляем входные файлы.
            if exc.kind in ("timeout", "network"):
                await self._mark_unknown(job, exc.kind, exc.detail)
            else:
                await self._fail(job, exc.kind, exc.detail)
            return
        # task_id в recipe сразу: таймаут/рестарт → продолжаем опрашивать ту же задачу.
        job.recipe["task_id"] = job.task_id
        self._storage.save_generation(job.job_id, job.recipe)
        LOGGER.info("job %s -> task %s", job.job_id, job.task_id)
        await self._poll_until_done(job)

    async def _resume_poll(self, job: Job) -> None:
        if not job.task_id:
            job.task_id = str(job.recipe.get("task_id") or "")
        if not job.task_id:
            # Рецепт running без task_id: задача могла быть принята ACE-Step до
            # рестарта — unknown, файлы сохранены, повтор запрещён (ревью P1).
            await self._mark_unknown(job, "unknown", "task_id не сохранился до перезапуска")
            return
        await self._poll_until_done(job)

    async def _poll_until_done(self, job: Job) -> None:
        deadline = time.monotonic() + self._task_timeout
        while time.monotonic() < deadline:
            assert job.task_id
            try:
                row = await self._ace.query_result(job.task_id)
            except AceStepError as exc:
                # Сеть/ACE моргнул — продолжаем опрашивать ту же задачу.
                LOGGER.warning("poll %s: %s", job.task_id, exc)
                await asyncio.sleep(self._poll_interval)
                continue
            status = int(row.get("status", 0))
            if status == 1:
                await self._complete(job, row)
                return
            if status not in (0, 1):
                await self._fail(job, "task_failed", f"ACE-Step вернул статус {status}")
                return
            await asyncio.sleep(self._poll_interval)
        await self._mark_unknown(job, "timeout", "Задача не подтвердилась за лимит времени")

    # --- завершение -------------------------------------------------------
    async def _complete(self, job: Job, row: dict[str, Any]) -> None:
        try:
            # Результат проверяем до индексации (ревью P1: пустой список и
            # "[null]" — не падение фоновой задачи, а контролируемая ошибка).
            tracks = json.loads(row.get("result") or "[]")
            file_query = ""
            if isinstance(tracks, list) and tracks and isinstance(tracks[0], dict):
                file_query = tracks[0].get("file") or ""
            if not isinstance(file_query, str) or not file_query:
                raise AceStepError("bad_result", "ACE-Step не вернул ссылку на аудио")
            audio = await self._ace.download_audio(file_query)
            info = check_wav(audio)
        except (AceStepError, WavCheckError, ValueError, KeyError, IndexError,
                AttributeError) as exc:
            await self._fail(job, getattr(exc, "kind", "wav_rejected"),
                             str(getattr(exc, "detail", "") or exc))
            return
        job.status = "done"
        job.result_audio_id = job.job_id  # аудио версии = generations/{job_id}/audio.wav
        job.recipe.update(status="done", task_id=job.task_id, duration_s=info.duration_s,
                          sample_rate=info.sample_rate, channels=info.channels)
        self._storage.save_generation(job.job_id, job.recipe)
        self._storage.attach_generation_audio(job.job_id, audio)
        self.drop_job_dir(job.job_id)
        LOGGER.info("job %s done: %.1f c, %s Гц", job.job_id, info.duration_s, info.sample_rate)
        await self._on_finish(job, job.result_audio_id, None)

    async def _fail(self, job: Job, kind: str, detail: str) -> None:
        """Подтверждённый сбой: повтор разрешён, входные файлы больше не нужны."""
        job.status = "failed"
        job.error = f"{kind}: {detail}"
        job.recipe.update(status="failed", task_id=job.task_id, error=job.error)
        self._storage.save_generation(job.job_id, job.recipe)
        self.drop_job_dir(job.job_id)
        await self._on_finish(job, None, job.error)

    async def _mark_unknown(self, job: Job, kind: str, detail: str) -> None:
        """Судьба задачи неизвестна: повтор запрещён, файлы сохранены до выяснения."""
        job.status = "unknown"
        job.error = f"{kind}: {detail}"
        job.recipe.update(status="unknown", task_id=job.task_id, error=job.error)
        self._storage.save_generation(job.job_id, job.recipe)
        await self._on_finish(job, None, job.error)

    def restore(self, job_id: str) -> Job | None:
        """Ленивое восстановление задачи из recipe.json (ревью: retry после рестарта).

        После рестарта в памяти остаются только running-задачи; failed/unknown
        восстанавливаем при первом обращении. task_id не переносится: новая
        попытка не должна опрашивать предыдущую.
        """
        if job_id in self._jobs:
            return self._jobs[job_id]
        recipe = self._storage.get_generation(job_id)
        if not recipe or recipe.get("status") == "running":
            return None
        plan = dict(recipe.get("plan") or {})
        if not plan:
            return None
        job = Job(job_id=job_id, sid=str(recipe.get("sid", "")),
                  chat_id=str(recipe.get("chat_id", "")), plan=plan, recipe=recipe)
        job.status = str(recipe.get("status", "unknown"))
        job.attempts = int(recipe.get("attempts") or 0)
        self._jobs[job_id] = job
        return job

    def stop(self) -> None:
        for task in self._tasks.values():
            task.cancel()
        self._tasks.clear()
