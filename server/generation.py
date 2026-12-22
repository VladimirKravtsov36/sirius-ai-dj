"""One-shot submission and observation of an ACE-Step cover."""
import asyncio
from copy import deepcopy
import json
import secrets
import shutil
import wave
from pathlib import Path

import httpx
from fastapi import HTTPException
from langdetect import DetectorFactory, LangDetectException, detect

from agent.acestep import CoverAudioError, clean_lyrics, normalize_language, validate_cover_audio
from server.music import catalog_call, original_id, without_tempo

DetectorFactory.seed = 0


class Ace:
    def __init__(self, key, directory: Path, transport=None):
        self.key = key
        self.directory = directory.resolve()
        self.transport = transport

    def client(self, model):
        # Poll pre-migration jobs on the API that accepted them.
        port = {"acestep-v15-xl-turbo": 18002, "acestep-v15-xl-sft": 18001}[model]
        return httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                                 headers={"Authorization": f"Bearer {self.key}"},
                                 transport=self.transport, timeout=30)

    def stage(self, job_id, source, reference):
        directory = self.directory / ("ravix-" + job_id)
        directory.mkdir(mode=0o700)
        return {
            "src_audio_path": str(shutil.copyfile(source, directory / "source.wav")),
            "reference_audio_path": str(shutil.copyfile(reference, directory / "reference.wav")),
        }

    def cleanup(self, job_id):
        shutil.rmtree(self.directory / ("ravix-" + job_id), ignore_errors=True)

    async def result(self, task_id, model):
        async with self.client(model) as client:
            response = await client.post("/query_result", json={"task_id_list": [task_id]})
            if response.status_code in (408, 429) or response.status_code >= 500:
                return None
            item = response.raise_for_status().json()["data"][0]
            if item["task_id"] != task_id:
                raise ValueError("Unexpected task")
            if item["status"] == 0:
                return None
            if item["status"] != 1:
                raise ValueError("ACE-Step failed")
            url = json.loads(item["result"])[0]["file"]
            if not url.startswith("/v1/audio?path="):
                raise ValueError("Invalid audio path")
            return (await client.get(url)).raise_for_status().content

    async def submit(self, job, source, lyrics, reference):
        paths = await asyncio.to_thread(self.stage, job["job_id"], source, reference)
        payload = dict(job["params"], lyrics=lyrics, **paths)
        # Keep the measured duration for validation. ACE derives timing from the source.
        payload.pop("audio_duration")
        async with self.client(payload["model"]) as client:
            response = await client.post("/release_task", json=payload)
            task_id = response.raise_for_status().json()["data"]["task_id"]
            if not isinstance(task_id, str) or not task_id:
                raise ValueError("Missing task ID")
            return task_id


def parameters(plan, lyrics, source):
    try:
        lang = detect(lyrics)
    except LangDetectException:
        lang = None
    with wave.open(str(source)) as audio:
        duration = audio.getnframes() / audio.getframerate()
    return dict(
        model="acestep-v15-xl-turbo", task_type="cover", audio_cover_strength=0.8,
        cover_noise_strength=0, inference_steps=8, guidance_scale=1, shift=3,
        instrumental=False, thinking=False, use_format=False, use_cot_caption=False,
        use_cot_language=False, use_random_seed=False, seed=20261219, batch_size=1,
        audio_format="wav", prompt=plan["prompt"], vocal_language=normalize_language(lang, lyrics),
        audio_duration=duration,
    )


def unconfirmed(job, store):
    job["status"] = "unknown"
    store.save_generation(job)
    return dict(role="assistant", text="Не удалось подтвердить запуск ACE-Step. Повтора не было.",
                job_id=job["job_id"])


def failure(job, store, message):
    job["status"] = "failed"
    store.save_generation(job)
    return dict(role="assistant", text=message, job_id=job["job_id"], retry=True)


async def other_releases(chat, catalog, candidates, source_id):
    """One bounded lookup after all planned downloads failed."""
    first = chat["tracks"][candidates[0]]
    if not first["artists"]:
        return []
    query = " ".join([*first["artists"], first["title"]])
    matches = await asyncio.to_thread(catalog_call, catalog.search, query)
    alternatives = {}
    for track in matches[:5]:
        tid = track["track_id"]
        if (tid != source_id and tid not in candidates
                and track["title"].casefold() == first["title"].casefold()
                and list(track["artists"]) == list(first["artists"])):
            alternatives[tid] = track
    chat["tracks"].update(alternatives)
    chat["private_references"] = sorted(set(chat.get("private_references", ())).union(alternatives))
    return list(alternatives)


async def start_cover(chat, plan, *, sid, store, catalog, original, ace):
    # Old saved plans (lyrics resumption or retry) may still contain BPM.
    plan = dict(plan, prompt=without_tempo(plan["prompt"]))
    if not plan["prompt"]:
        return dict(role="assistant", text="Какое звучание вы хотите получить?")
    tid = plan["src_audio"]
    requested = [plan.get("reference_audio"), *plan.get("reference_candidates", [])]
    candidates = [ref for ref in dict.fromkeys(requested) if ref in chat["tracks"] and ref != tid]
    if not candidates:
        return dict(role="assistant", text="Не удалось подобрать образец. Уточните желаемое звучание.")
    if tid not in chat["tracks"]:
        return dict(role="assistant", text="Уточните исходную запись.")
    too_long = dict(role="assistant", text="ACE-Step поддерживает песни длительностью до 8 минут.")
    if (chat["tracks"][tid].get("duration_ms") or 0) > 480000:
        return too_long
    lyrics = store.get_lyrics(tid, sid) or store.get_lyrics(tid)
    if not lyrics:
        lyrics = clean_lyrics(await asyncio.to_thread(catalog_call, catalog.lyrics, tid))
        if not lyrics:
            chat["awaiting_lyrics"] = plan
            chat.pop("choices", None)
            chat.pop("draft", None)
            return dict(role="assistant", text=f'Не нашёл слова песни «{chat["tracks"][tid]["title"]}». '
                                               'Вставьте их в чат одним сообщением.',
                        status="needs_input", reason="lyrics_missing")
        store.save_lyrics(tid, lyrics)
    if not ace or not ace.key:
        return dict(role="assistant", text="ACE-Step не настроен.")
    source = await original(chat["tracks"][tid])
    params = await asyncio.to_thread(parameters, plan, lyrics, source)
    if params["audio_duration"] > 480:
        return too_long
    remaining = candidates.copy()
    searched = False
    while remaining:
        ref = remaining.pop(0)
        try:
            reference = await original(chat["tracks"][ref])
        except HTTPException as error:
            if error.status_code != 502:
                raise
            if not remaining and not searched:
                searched = True
                remaining = await other_releases(chat, catalog, candidates, tid)
            if not remaining:
                raise
            continue
        plan = dict(plan, reference_audio=ref, reference_candidates=remaining,
                    cover_strength=params["audio_cover_strength"])
        break
    jid = secrets.token_hex(16)
    job = dict(job_id=jid, plan=plan, params=params, status="submitting")
    chat.setdefault("jobs", {})[jid] = job
    store.save_chat(sid, chat["id"], chat)
    try:
        job["task_id"] = await ace.submit(job, source, lyrics, reference)
    except Exception as exc:
        code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        if code == 429:
            ace.cleanup(jid)
            del chat["jobs"][jid]
            raise HTTPException(409, "Генератор занят. Попробуйте позже.") from None
        if code is not None and 400 <= code < 500 and code != 408:
            ace.cleanup(jid)
            return failure(job, store, "ACE-Step отклонил запрос на генерацию.")
        if isinstance(exc, (OSError, httpx.ConnectError, httpx.ConnectTimeout)):
            ace.cleanup(jid)
            return failure(job, store, "Не удалось подготовить или отправить файлы в ACE-Step.")
        return unconfirmed(job, store)
    job["status"] = "running"
    chat["active_job"] = jid
    chat["selected_id"] = tid
    chat.pop("choices", None)
    chat.pop("draft", None)
    store.save_chat(sid, chat["id"], chat)
    store.save_generation(job)
    return dict(role="assistant", text="Создаю новую версию трека…", job_id=jid)


async def poll(chat, job, sid, store, ace):
    # Publish only once the WAV, recipe and chat snapshot have all been written.
    pending = deepcopy(chat)
    updated = pending["jobs"][job["job_id"]]
    try:
        await finish(pending, updated, sid, store, ace)
    except OSError:
        # Keep polling this task if the shared volume becomes unavailable.
        return
    if updated["status"] != "running":
        job.update(updated)
        pending["jobs"][job["job_id"]] = job
        chat.clear()
        chat.update(pending)


async def finish(chat, job, sid, store, ace):
    jid = job["job_id"]
    try:
        data = await ace.result(job["task_id"], job["params"]["model"])
        if data is None:
            return
        await asyncio.to_thread(validate_cover_audio, data, expected_duration_s=job["params"]["audio_duration"],
                                expected_sample_rate=48000)
    except CoverAudioError:
        event = failure(job, store, "Получен повреждённый или неподходящий WAV. Файл не опубликован.")
    except httpx.TransportError:
        return
    except Exception:
        event = failure(job, store, "ACE-Step не смог создать кавер.")
    else:
        audio_id = secrets.token_hex(16)
        number = 1 + sum(item["status"] == "done" for item in chat["jobs"].values())
        job.update(status="done", result_audio_id=audio_id, version=number)
        await asyncio.to_thread(store.save_generation, job, data)
        track = chat["tracks"][job["plan"]["src_audio"]]
        event = dict(role="assistant", text=f"Кавер готов · Версия {number}", track=track,
                     job_id=jid, audio_id=audio_id, version=number,
                     original_audio_id=original_id(chat, track["track_id"]))
    chat.pop("active_job", None)
    for entry in chat["events"]:
        if entry.get("job_id") == jid:
            entry.update(event)
            break
    else:
        chat["events"].append(event)
    store.save_chat(sid, chat["id"], chat)
    ace.cleanup(jid)
