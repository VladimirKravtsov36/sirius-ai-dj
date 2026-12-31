"""FastAPI-сервис RAVIX-профиля (блок 06 доски): чаты, задания, аудио, вход.

Запуск на Pod: python -m ravix.main  (или uvicorn ravix.main:create_app --factory --port 8011)
Переменные окружения: RAVIX_PASSWORD, RAVIX_DATA (по умолчанию /workspace/ravix),
ACESTEP_URL (127.0.0.1:18002), ACESTEP_API_KEY (необязателен: наш ACE-Step без ключа).
Для тестов: create_app(Settings(...)) с подставленными зависимостями.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from weakref import WeakValueDictionary

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from starlette.datastructures import UploadFile

from audio_prepare import AudioPrepareError, FFmpegUnavailableError
from .attachments import FILE_LIMIT, prepare_attachments, render_transition
from . import mixing
from fastapi.responses import (HTMLResponse, JSONResponse, PlainTextResponse,
                               Response, FileResponse)
from fastapi.staticfiles import StaticFiles

from .acestep_client import AceStepClient
from .agent import Agent, AgentReply, StubAgent
from .agent.llm import build_llm_agent
from .jobs import JobManager, POLL_INTERVAL_S
from .lyrics import (
    DEFAULT_WHISPER_MODEL,
    FasterWhisperTranscriber,
    LyricsService,
    LyricsUnavailable,
    build_default_corrector,
)
from .sessions import COOKIE_MAX_AGE_S, COOKIE_NAME, Sessions
from .storage.files import Storage, new_id

LOGGER = logging.getLogger(__name__)

CYRILLIC = re.compile(r"[А-Яа-яЁё]")
DEFAULT_DATA_ROOT = "/workspace/ravix"
DEFAULT_ACE_URL = "http://127.0.0.1:18002"
ACE_KEY_FILE = Path("/opt/ace-team/key")


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() not in {"0", "false", "no", "off", "нет"}


@dataclass
class Settings:
    data_root: str = DEFAULT_DATA_ROOT
    password: str = ""
    ace_url: str = DEFAULT_ACE_URL
    ace_key: str = ""
    tmp_root: str = "/tmp"
    poll_interval: float = POLL_INTERVAL_S
    agent_mode: str = "auto"
    # Автоматический текст песни, если его нет в Яндекс Музыке.
    lyrics_fallback: bool = True
    lyrics_correction: bool = True
    whisper_model: str = DEFAULT_WHISPER_MODEL
    whisper_device: str = "cuda"
    whisper_compute_type: str = "float16"
    whisper_model_dir: str = "/workspace/models/whisper"
    whisper_language: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        _load_dotenv()
        key = os.environ.get("ACESTEP_API_KEY", "")
        if not key and ACE_KEY_FILE.is_file():
            key = ACE_KEY_FILE.read_text(encoding="utf-8").strip()
        data_root = os.environ.get("RAVIX_DATA", DEFAULT_DATA_ROOT)
        default_model_dir = str(Path(data_root).parent / "models" / "whisper")
        return cls(
            data_root=data_root,
            password=os.environ.get("RAVIX_PASSWORD", ""),
            ace_url=os.environ.get("ACESTEP_URL", DEFAULT_ACE_URL),
            ace_key=key,
            tmp_root=os.environ.get("RAVIX_TMP", "/tmp"),
            agent_mode=os.environ.get("RAVIX_AGENT", "auto"),
            lyrics_fallback=_env_bool("LYRICS_FALLBACK_ENABLED", True),
            lyrics_correction=_env_bool("LYRICS_CORRECTION_ENABLED", True),
            whisper_model=os.environ.get("LYRICS_WHISPER_MODEL", DEFAULT_WHISPER_MODEL),
            whisper_device=os.environ.get("LYRICS_WHISPER_DEVICE", "cuda"),
            whisper_compute_type=os.environ.get("LYRICS_WHISPER_COMPUTE_TYPE", "float16"),
            whisper_model_dir=os.environ.get("LYRICS_WHISPER_MODEL_DIR", default_model_dir),
            whisper_language=os.environ.get("LYRICS_WHISPER_LANGUAGE", ""),
        )


def detect_vocal_language(lyrics: str, metadata: dict[str, Any]) -> str:
    """Язык вокала — от исходника: поле каталога или алфавит текста."""
    lang = str(metadata.get("language") or "").strip()
    if len(lang) == 2:
        return lang
    return "ru" if CYRILLIC.search(lyrics or "") else "en"


def _load_dotenv() -> None:
    """KEY=VALUE из .env рядом с запуском — в окружение, не затирая явное.

    `python -m ravix.main` сам .env не читает, а .env.example описывает
    именно файл; без этого переменные «в файле» молча не действуют.
    """
    env_file = Path(".env")
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


class OriginalLyricsError(Exception):
    """Связывает сбой распознавания с записью до появления плана генерации."""

    def __init__(self, track_id: str, error: LyricsUnavailable) -> None:
        super().__init__(str(error))
        self.track_id = track_id
        self.error = error


def build_lyrics_service(settings: Settings, storage: Storage) -> LyricsService:
    """Собрать автоматический сервис текста: Whisper large-v3 + LLM-коррекция."""
    transcriber = None
    if settings.lyrics_fallback:
        transcriber = FasterWhisperTranscriber(
            settings.whisper_model,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
            model_dir=settings.whisper_model_dir or None,
            language=settings.whisper_language or None,
        )
    corrector = build_default_corrector() if (
        settings.lyrics_fallback and settings.lyrics_correction
    ) else None
    return LyricsService(storage, transcriber=transcriber, corrector=corrector)


def create_app(
    settings: Settings | None = None, *, lyrics_service: LyricsService | None = None
) -> FastAPI:
    settings = settings or Settings.from_env()
    if not settings.password:
        raise RuntimeError("RAVIX_PASSWORD не задан")
    # ACE-Step на RunPod работает без ключа (решение Ани, 23.12), поэтому
    # пустой ACESTEP_API_KEY — норма, а не ошибка запуска.

    storage = Storage(settings.data_root)
    sessions = Sessions(settings.password, Path(settings.data_root) / "sessions")
    ace = AceStepClient(settings.ace_url, settings.ace_key)
    lyrics_service = lyrics_service or build_lyrics_service(settings, storage)
    launch_lock = asyncio.Lock()

    # Снимок хранит весь чат. Два хода, параллельная загрузка и завершение
    # фоновой задачи должны последовательно читать и обновлять один снимок.
    # Не удерживаем объекты неактивных чатов в памяти.
    chat_locks: WeakValueDictionary[tuple[str, str], asyncio.Lock] = WeakValueDictionary()

    def chat_lock(sid: str, chat_id: str) -> asyncio.Lock:
        return chat_locks.setdefault((sid, chat_id), asyncio.Lock())

    async def on_finish(job, result_audio_id: str | None, error: str | None) -> None:
        async with chat_lock(job.sid, job.chat_id):
            finish_chat(job, result_audio_id, error)

    def finish_chat(job, result_audio_id: str | None, error: str | None) -> None:
        """Фоновое завершение задачи при закрытой вкладке: событие и снимок чата.

        Статус события = статусу задачи; повтор предлагается только для failed,
        для unknown запуск не подтверждён и повтор временно недоступен (доска,
        «Неудачный запуск»).
        """
        chat = storage.load_chat(job.sid, job.chat_id)
        if chat is None:
            return
        retryable = job.status == "failed"
        for event in chat.get("events", []):
            if event.get("job_id") == job.job_id and event.get("type") == "cover":
                event["status"] = job.status
                if result_audio_id:
                    event["result_audio_id"] = result_audio_id
                else:
                    event["error"] = error
                    event["retryable"] = retryable
        text = {
            "done": "Версия готова — слушайте в плеере.",
            "failed": "Генерация не удалась. Повторите запрос теми же параметрами.",
            "unknown": "ACE-Step не подтвердил запуск задачи; повтор временно недоступен.",
        }.get(job.status, "Генерация завершилась нештатно.")
        chat.setdefault("events", []).append({"type": "assistant", "text": text,
                                              "ts": time.time()})
        if chat.get("active_job", {}).get("job_id") == job.job_id:
            chat["active_job"] = {"job_id": job.job_id, "status": job.status}
        chat["updated"] = time.time()
        storage.save_chat(job.sid, job.chat_id, chat)

    jobs = JobManager(storage, ace, on_finish, tmp_root=settings.tmp_root,
                      poll_interval=settings.poll_interval)

    async def recognize_original(track_id: str) -> str:
        # Распознавание делит GPU с генерацией. На время переписывания слов
        # моделью блокировку освобождаем, при запуске _launch проверит её снова.
        async with launch_lock:
            if jobs.busy():
                raise HTTPException(409, "Сервер занят — генерация выполняется, повторите позже")
            track = storage.get_track(track_id)
            if track is None:
                raise HTTPException(422, f"Запись {track_id} недоступна")
            try:
                return await lyrics_service.ensure_lyrics(track)
            except LyricsUnavailable as exc:
                raise OriginalLyricsError(track_id, exc) from exc

    agent: Agent = build_llm_agent(settings, storage, recognize_original) or StubAgent()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        resumed = jobs.recover(storage.list_running_recipes())
        if resumed:
            LOGGER.info("Возобновлён опрос задач: %s", resumed)
        yield
        jobs.stop()
        await ace.aclose()

    app = FastAPI(title="AI DJ RAVIX", version="0.1.0", lifespan=lifespan)

    # --- вход и сессии ----------------------------------------------------
    def require_sid(request: Request, allow_query: bool = False) -> str:
        """Сессия из cookie или токена X-Ravix-Session (Bearer тоже принимается).

        Пароль в заголовке не принимается: каждый /login выдаёт свой sid-токен,
        поэтому общий sid по паролю больше не смешивает чаты разных браузеров.
        Для /audio токен можно передать в ?session= — <audio> и ссылка
        скачивания заголовки не отправляют.
        """
        sid = request.cookies.get(COOKIE_NAME)
        if sessions.valid(sid):
            return sid
        token = request.headers.get("X-Ravix-Session") or ""
        if not token and (auth := request.headers.get("Authorization", "")).startswith("Bearer "):
            token = auth[len("Bearer "):]
        if sessions.valid(token):
            return token
        if allow_query:
            query_token = request.query_params.get("session") or ""
            if sessions.valid(query_token):
                return query_token
        raise HTTPException(401, "Требуется вход")

    def _own_chat(sid: str, chat_id: str) -> dict[str, Any]:
        _check_id(chat_id)
        chat = storage.load_chat(sid, chat_id)
        if chat is None:
            raise HTTPException(404, "Чат не найден")
        return chat

    def _song_info(track_id: Any) -> dict[str, Any]:
        """Название и исполнители исходной записи для событий cover."""
        if not isinstance(track_id, str) or not track_id:
            return {}
        try:
            track = storage.get_track(track_id)
        except ValueError:
            return {}
        if track is None:
            return {}
        title = str(track.metadata.get("title") or "").strip()
        raw_artists = track.metadata.get("artists")
        artists = ([str(a).strip() for a in raw_artists if str(a).strip()]
                   if isinstance(raw_artists, list) else [])
        return {"title": title, "artists": artists} if title else {}

    def _view(chat: dict[str, Any]) -> dict[str, Any]:
        # В старых событиях cover названия песни нет — добираем из каталога
        # по исходному треку, чтобы плеер показывал название, а не текст запроса.
        for event in chat.get("events", []):
            if event.get("type") == "cover" and not event.get("title"):
                track_id = event.get("src_track_id") or event.get("original_audio_id")
                event.update(_song_info(track_id))
        return {"id": chat["id"], "title": chat.get("title", "Новый чат"),
                "updated": chat.get("updated", 0), "events": chat.get("events", []),
                "mix_draft": mixing.public_draft(chat.get("mix_draft")),
                "active_job": chat.get("active_job")}

    def _check_id(value: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", value):
            raise HTTPException(422, "Некорректный идентификатор")

    @app.post("/login")
    async def login(request: Request) -> JSONResponse:
        body = await request.json()
        sid = sessions.login(str(body.get("password", "")))
        if sid is None:
            raise HTTPException(401, "Неверный пароль")
        response = JSONResponse({"ok": True, "session": sid})
        response.set_cookie(COOKIE_NAME, sid, max_age=COOKIE_MAX_AGE_S,
                            httponly=True, samesite="lax", path="/")
        return response

    # --- чаты -------------------------------------------------------------
    @app.get("/chats")
    async def chats(request: Request) -> list[dict[str, Any]]:
        return storage.list_chats(require_sid(request))

    @app.post("/chats")
    async def create_chat(request: Request) -> dict[str, Any]:
        sid = require_sid(request)
        chat_id = new_id("chat")
        now = time.time()
        chat = {"id": chat_id, "title": "Новый чат", "created": now, "updated": now,
                "events": []}
        storage.save_chat(sid, chat_id, chat)
        return _view(chat)

    @app.get("/chats/{chat_id}")
    async def get_chat(chat_id: str, request: Request) -> dict[str, Any]:
        return _view(_own_chat(require_sid(request), chat_id))

    # --- задания ----------------------------------------------------------
    @app.get("/jobs/{job_id}")
    async def get_job(job_id: str, request: Request) -> dict[str, Any]:
        sid = require_sid(request)
        _check_id(job_id)
        job = jobs.get(job_id)
        if job is None or job.sid != sid:
            raise HTTPException(404, "Задача не найдена")
        return job.public_view()

    # --- ход диалога ------------------------------------------------------
    audio_slots = asyncio.Semaphore(2)

    @app.post("/chats/{chat_id}/audio")
    async def attach_audio(chat_id: str, request: Request) -> dict[str, Any]:
        sid = require_sid(request)
        _own_chat(sid, chat_id)
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or int(size) > 2 * FILE_LIMIT + 65536:
            raise HTTPException(413, "Прикрепите до двух записей по 40 МБ.")
        async with audio_slots, request.form(max_files=2, max_fields=1) as form:
            files = form.getlist("files")
            if not 1 <= len(files) <= 2 or not all(isinstance(f, UploadFile) for f in files):
                raise HTTPException(422, "Прикрепите одну запись или две для сведения.")
            if any(not f.size or f.size > FILE_LIMIT for f in files):
                raise HTTPException(413, "Каждая запись должна быть от 1 байта до 40 МБ.")
            names = [Path(f.filename or "Аудио").stem[:100] for f in files]
            message = str(form.get("message") or "").strip()[:1000]
            try:
                prepared = await asyncio.to_thread(prepare_attachments, files)
            except FFmpegUnavailableError as error:
                raise HTTPException(503, "На сервере недоступен FFmpeg.") from error
            except AudioPrepareError as error:
                raise HTTPException(422, "Не удалось обработать запись. Проверьте формат и длительность до 10 минут.") from error

        # После обработки перечитываем чат: за это время могла завершиться другая задача.
        async with chat_lock(sid, chat_id):
            chat = _own_chat(sid, chat_id)
            records = []
            for name, (data, duration) in zip(names, prepared):
                audio_id = await asyncio.to_thread(save_recording, sid, chat_id, data, "upload")
                records.append({"id": audio_id, "title": name or "Аудио", "version": None,
                                "artists": [], "chat": chat["title"], "durationSec": duration / 1000})
            chat.setdefault("mix_inputs", []).extend(records)
            _append(chat, {"type": "user", "text": message or " → ".join(names), "attachment": True})
            if len(records) == 1:
                add_recording(chat, records[0], "Загруженное аудио")
            await asyncio.to_thread(mixing.add_files, chat, records, message, storage, sid)
            reset_choices(chat)
            storage.save_chat(sid, chat_id, chat)
            return _view(chat)

    def save_recording(sid: str, chat_id: str, data: bytes, operation: str) -> str:
        audio_id = new_id("mix" if operation == "mix_tracks" else "upload")
        storage.save_generation(audio_id, {"sid": sid, "chat_id": chat_id,
                                           "status": "done", "operation": operation})
        storage.attach_generation_audio(audio_id, data)
        return audio_id

    def add_recording(chat: dict, track: dict, source: str) -> None:
        _append(chat, {"type": "cover", "status": "done", "job_id": track["id"],
                       "title": track["title"], "result_audio_id": track["id"],
                       "durationSec": track["durationSec"], "source": source})

    def reset_choices(chat: dict) -> None:
        state = chat.get("agent_state")
        if state:
            state["pending_choices"] = []
            state["pending_plan"] = None
            state["pending_interval"] = None

    async def mix_turn(sid: str, chat: dict, label: str | mixing.MixStep) -> dict:
        if label is mixing.MixStep.CONFIRM:
            first, second = chat["mix_draft"]["tracks"]
            a = mixing.owned_audio(storage, sid, first)
            b = mixing.owned_audio(storage, sid, second)
            try:
                async with audio_slots:
                    data, duration = await asyncio.to_thread(render_transition, a, b)
                    audio_id = await asyncio.to_thread(save_recording, sid, chat["id"], data, "mix_tracks")
            except FFmpegUnavailableError as error:
                raise HTTPException(503, "На сервере недоступен FFmpeg.") from error
            except AudioPrepareError as error:
                raise HTTPException(422, str(error)) from error
            _append(chat, {"type": "user", "text": "Свести"})
            add_recording(chat, {"id": audio_id, "durationSec": duration / 1000,
                                 "title": first["title"] + " → " + second["title"]}, "Сведение")
            chat.pop("mix_draft")
        else:
            _append(chat, {"type": "user", "text": label})
        reset_choices(chat)
        storage.save_chat(sid, chat["id"], chat)
        return _view(chat)

    @app.post("/turns")
    async def turns(request: Request) -> dict[str, Any]:
        sid = require_sid(request)
        body = await request.json()
        chat_id = str(body.get("chat_id") or "")
        message = str(body.get("message") or "").strip()
        retry_job_id = str(body.get("retry_job_id") or "")
        # Повтор допускает пустой message (клиент шлёт {chat_id, retry_job_id});
        # обычный ход требует и то и другое.
        if not chat_id or (not message and not retry_job_id and body.get("mix_action") is None):
            raise HTTPException(422, "Нужны chat_id и message (или retry_job_id)")
        async with chat_lock(sid, chat_id):
            chat = _own_chat(sid, chat_id)
            # seen_update (блок 06 §01): клиент подтверждает, что видел текущее
            # состояние. Расхождение — 409 до любых записей (ревью: «Устаревший чат»).
            seen = body.get("seen_update")
            if seen is not None and abs(float(seen) - float(chat.get("updated", 0))) > 1e-9:
                raise HTTPException(409, "Чат изменился — перечитайте состояние")

            if retry_job_id:
                return await _retry(sid, chat, retry_job_id)
            # player_version (блок 01 доски): «Для правки передаём номер версии».
            player_version = body.get("player_version")
            action = body.get("mix_action")
            label = await asyncio.to_thread(mixing.interpret, chat, message, action, player_version, storage, sid)
            if label is not None:
                return await mix_turn(sid, chat, label)
            return await _turn(sid, chat, message, player_version)

    def _append(chat: dict[str, Any], event: dict[str, Any]) -> None:
        chat.setdefault("events", []).append({"ts": time.time(), **event})
        chat["updated"] = time.time()

    async def _retry(sid: str, chat: dict[str, Any], retry_job_id: str) -> dict[str, Any]:
        # После рестарта в памяти живут только running; failed/unknown
        # восстанавливаем лениво из recipe.json (ревью: «Повтор после рестарта»).
        job = jobs.restore(retry_job_id)
        if job is None or job.sid != sid or job.chat_id != chat["id"]:
            raise HTTPException(404, "Задача не найдена")
        if job.status != "failed":
            raise HTTPException(409, f"Повтор недоступен: статус {job.status}")
        if jobs.busy():
            raise HTTPException(409, "Сервер занят, повторите позже")
        src, ref = _resolve_tracks(chat, job.plan)
        _append(chat, {"type": "user", "text": "Повторить генерацию"})
        _mark_running(chat, job.job_id)
        jobs.retry(job, src.audio_path, ref.audio_path)
        chat["active_job"] = {"job_id": job.job_id, "status": "running"}
        storage.save_chat(sid, chat["id"], chat)
        return _view(chat)

    def _version_audio_id(chat: dict[str, Any], player_version: Any) -> str:
        """Номер версии (1..N по готовым cover) → audio_id генерации.

        Версия обязана принадлежать этому чату (готовые события считаются
        только из его истории) — чужая или несуществующая версия даёт 422.
        """
        try:
            number = int(player_version)
        except (TypeError, ValueError):
            raise HTTPException(422, "player_version должен быть номером версии")
        done = [e for e in chat.get("events", [])
                if e.get("type") == "cover" and e.get("status") == "done"]
        if number < 1 or number > len(done):
            raise HTTPException(422, f"Версия {player_version} недоступна: "
                                     f"готовых версий {len(done)}")
        audio_id = str(done[number - 1].get("result_audio_id") or "")
        generation = storage.get_generation(audio_id) if audio_id else None
        if not audio_id or generation is None or not generation.get("audio_path"):
            raise HTTPException(422, f"Аудио версии {number} недоступно")
        return audio_id

    def _lyrics_failed(sid: str, chat: dict[str, Any], track_id: str,
                       error: LyricsUnavailable) -> dict[str, Any]:
        LOGGER.warning("Текст для %s не получен: %s", track_id, error)
        _append(chat, {"type": "cover", "status": "lyrics_failed",
                       "reason": error.reason, "text": str(error),
                       "src_track_id": track_id, "original_audio_id": track_id,
                       **_song_info(track_id)})
        storage.save_chat(sid, chat["id"], chat)
        return _view(chat)

    async def _turn(sid: str, chat: dict[str, Any], message: str,
                    player_version: Any = None) -> dict[str, Any]:
        edit_audio_id = (_version_audio_id(chat, player_version)
                         if player_version is not None else None)
        if edit_audio_id:
            # Контекст выбранной версии доступен агенту в словаре чата
            # (ревью: «передать её контекст агенту»).
            chat["player_version"] = {"number": int(player_version),
                                      "audio_id": edit_audio_id}
        # Старые чаты могли сохранить pending_request от needs_input: теперь
        # текст получается автоматически, ожидание ввода пользователя убираем.
        chat.pop("pending_request", None)
        try:
            reply: AgentReply = await agent.run_turn(message, chat)
        except OriginalLyricsError as exc:
            _append(chat, {"type": "user", "text": message})
            return _lyrics_failed(sid, chat, exc.track_id, exc.error)
        _append(chat, {"type": "user", "text": message})
        if reply.kind != "cover_plan" or reply.plan is None:
            event = {"type": "assistant", "text": reply.text or ""}
            if reply.choices:
                event["choices"] = list(reply.choices)
            _append(chat, event)
            storage.save_chat(sid, chat["id"], chat)
            return _view(chat)
        plan = _with_reference_fallback({
            "src_track_id": reply.plan.src_track_id,
            "reference_track_id": reply.plan.reference_track_id,
            "reference_candidates": list(reply.plan.reference_candidates),
            "prompt": reply.plan.prompt,
            "operation": reply.plan.operation,
            "lyrics": reply.plan.lyrics,
        })
        return await _launch(sid, chat, plan, edit_audio_id)

    def _resolve_tracks(chat: dict[str, Any], plan: dict[str, Any]):
        """Исходник обязателен; референс — для relyrics не нужен вовсе."""
        src = storage.get_track(plan["src_track_id"])
        ref_id = plan.get("reference_track_id")
        ref = storage.get_track(ref_id) if ref_id else None
        if src is None:
            raise HTTPException(422, f"Запись {plan['src_track_id']} недоступна")
        if ref_id and ref is None:
            raise HTTPException(422, f"Запись {ref_id} недоступна")
        return src, ref

    def _with_reference_fallback(plan: dict[str, Any]) -> dict[str, Any]:
        """Основной референс всегда в приоритете: запасные — только если он
        недоступен (ревью: не подменять живой референс). Исходник из кандидатов
        исключается — кавер с самим собой не имеет смысла. В relyrics референса
        нет вовсе — план не трогаем."""
        if plan.get("operation") == "relyrics_by_text":
            return plan
        candidates = [c for c in plan.get("reference_candidates", [])
                      if c and c != plan["src_track_id"]]
        if storage.get_track(plan["reference_track_id"]) is None:
            for candidate in candidates:
                if storage.get_track(candidate) is not None:
                    plan["reference_track_id"] = candidate
                    break
        return plan

    async def _launch(sid: str, chat: dict[str, Any], plan: dict[str, Any],
                      edit_audio_id: str | None = None) -> dict[str, Any]:
        # Подготовка текста (Whisper) и постановка задачи сериализуются: пока
        # первый запрос распознаёт текст, второй ждёт и затем получает 409,
        # если генерация уже запущена.
        async with launch_lock:
            return await _launch_locked(sid, chat, plan, edit_audio_id)

    async def _launch_locked(sid: str, chat: dict[str, Any], plan: dict[str, Any],
                             edit_audio_id: str | None = None) -> dict[str, Any]:
        if jobs.busy():
            raise HTTPException(409, "Сервер занят — генерация выполняется, повторите позже")
        src, ref = _resolve_tracks(chat, plan)
        song = _song_info(src.track_id)
        if plan.get("operation") == "relyrics_by_text":
            # Агент уже подготовил новые слова. Оригинал в генерацию не подставляем.
            lyrics = (plan.get("lyrics") or "").strip() or None
            if lyrics is None:
                raise HTTPException(422, "Для relyrics_by_text нужен новый текст песни")
        else:
            try:
                lyrics = await lyrics_service.ensure_lyrics(src)
            except LyricsUnavailable as exc:
                return _lyrics_failed(sid, chat, src.track_id, exc)
        if jobs.busy():
            raise HTTPException(409, "Сервер занят — генерация выполняется, повторите позже")
        # Правка выбранной версии (ревью P1): исходник — WAV этой версии,
        # маркер сохраняется в плане/рецепте.
        src_path = src.audio_path
        if edit_audio_id:
            generation = storage.get_generation(edit_audio_id)
            edit_path = Path(generation["audio_path"])
            if not edit_path.is_file():
                raise HTTPException(422, f"Аудио версии недоступно: {edit_audio_id}")
            src_path = edit_path
            plan = {**plan, "edit_version_audio_id": edit_audio_id}
        job = jobs.submit(
            sid=sid, chat_id=chat["id"], plan=plan,
            lyrics=lyrics,
            vocal_language=detect_vocal_language(lyrics, src.metadata),
            src_path=src_path,
            ref_path=ref.audio_path if ref is not None else None,
        )
        _append(chat, {"type": "cover", "status": "running", "job_id": job.job_id,
                       "src_track_id": plan["src_track_id"],
                       "original_audio_id": plan["src_track_id"], **song})
        chat["active_job"] = {"job_id": job.job_id, "status": "running"}
        storage.save_chat(sid, chat["id"], chat)
        return _view(chat)

    def _mark_running(chat: dict[str, Any], job_id: str) -> None:
        for event in chat.get("events", []):
            if event.get("job_id") == job_id and event.get("type") == "cover":
                event["status"] = "running"

    # --- аудио ------------------------------------------------------------
    @app.get("/audio/{audio_id}/lyrics")
    def version_lyrics(audio_id: str, request: Request) -> JSONResponse:
        sid = require_sid(request)
        _check_id(audio_id)
        recipe = storage.get_generation(audio_id)
        if not recipe or recipe.get("sid") != sid or recipe.get("status") != "done":
            raise HTTPException(404, "Текст версии недоступен")
        # Для старых заданий без release используем сохранённые слова этой же версии.
        lyrics = (recipe.get("release") or {}).get("lyrics", recipe.get("lyrics"))
        if not isinstance(lyrics, str) or not lyrics.strip():
            raise HTTPException(404, "Текст версии недоступен")
        return JSONResponse({"lyrics": lyrics}, headers={"Cache-Control": "private, no-store"})

    @app.get("/audio/{audio_id}")
    async def audio(audio_id: str, request: Request, download: int = 0) -> Response:
        sid = require_sid(request, allow_query=True)
        _check_id(audio_id)
        path = _audio_path(audio_id, sid)
        if path is None:
            raise HTTPException(404, "Аудио не найдено")
        headers = {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=3600"}
        if download:
            # ?download=1 — сохранить файл, а не играть в плеере (план Гоши).
            headers["Content-Disposition"] = f'attachment; filename="{audio_id}.wav"'
        range_header = request.headers.get("range")
        if not range_header:
            # Полный файл — потоково, без чтения в память.
            return FileResponse(path, media_type="audio/wav", headers=headers)
        total = path.stat().st_size
        start, end = _parse_range(range_header, total)
        # Читаем только запрошенный диапазон: перемотка не грузит весь трек
        # и не блокирует цикл событий (ревью P2).
        with path.open("rb") as file:
            file.seek(start)
            data = file.read(end - start + 1)
        headers["Content-Range"] = f"bytes {start}-{end}/{total}"
        return Response(data, status_code=206, media_type="audio/wav", headers=headers)

    def _audio_path(audio_id: str, sid: str) -> Path | None:
        """Сгенерированные версии — только владельцу (404 чужим, ревью P1);
        треки каталога доступны всем вошедшим."""
        generation = storage.get_generation(audio_id)
        if generation is not None:
            if generation.get("sid") != sid or not generation.get("audio_path"):
                return None
            return Path(generation["audio_path"])
        track = storage.get_track(audio_id)
        if track:
            return track.audio_path
        return None

    # --- статика: собранный SPA (npm run build → dist/) или заглушка ------
    dist = Path(os.environ.get("RAVIX_DIST", Path(__file__).resolve().parents[1] / "dist"))

    @app.get("/", response_class=HTMLResponse)
    async def index() -> Response:
        built = dist / "index.html"
        if built.is_file():
            # index.html всегда перепроверяется: ассеты с хэшами в имени можно
            # кэшировать, а вот сама страница — нет (иначе браузер сидит на
            # старом бандле до жёсткого обновления).
            return FileResponse(built, headers={"Cache-Control": "no-cache"})
        return HTMLResponse("<!doctype html><title>AI DJ RAVIX</title>"
                            "<h1>AI DJ RAVIX</h1><p>UI не собран: npm run build.</p>")

    @app.get("/ravix.js", response_class=PlainTextResponse)
    async def ravix_js() -> PlainTextResponse:
        return PlainTextResponse("// Клиентский скрипт будет добавлен отдельно.\n",
                                 media_type="application/javascript")

    # Монтирование самым последним: явные маршруты (/, /login, /chats, /turns,
    # /audio, /ravix.js) приоритетнее; остальное (assets, favicon) — SPA.
    if dist.is_dir() and (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="spa")

    return app


def _parse_range(header: str, total: int) -> tuple[int, int]:
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not match or (not match[1] and not match[2]):
        raise HTTPException(416, "Неподдерживаемый Range")
    if match[1]:
        start = int(match[1])
        end = min(int(match[2]) if match[2] else total - 1, total - 1)
    else:  # суффиксный диапазон bytes=-N
        start = max(total - int(match[2]), 0)
        end = total - 1
    if start > end or start >= total:
        raise HTTPException(416, "Диапазон вне файла")
    return start, end


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    host = os.environ.get("RAVIX_HOST", "127.0.0.1")
    port = int(os.environ.get("RAVIX_PORT", "8011"))
    uvicorn.run(create_app(Settings.from_env()), host=host, port=port, workers=1)


if __name__ == "__main__":
    main()
