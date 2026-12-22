"""Single-process RAVIX server. Run uvicorn server.ravix:configured_app --factory."""
import asyncio
from contextlib import asynccontextmanager, suppress
import hashlib
import os
import secrets
import time
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, SecretStr

from server.music import selection_number, CatalogError, Yandex, converse, openrouter, prepare_track
from server.cover_storage import Storage
from server.generation import Ace, poll, start_cover, unconfirmed

WEB = Path(__file__).resolve().parents[1] / "web"


class Login(BaseModel):
    password: SecretStr


class Turn(BaseModel):
    retry_job_id: str | None = None
    chat_id: str
    player_version: int | None = Field(default=None, ge=1)
    seen_update: float | None = None
    message: str = Field(min_length=1, max_length=32000)


def configured_app():
    return create_app(Path(os.environ["RAVIX_DATA"]), os.environ["RAVIX_PASSWORD"],
                      model=openrouter(key) if (key := os.getenv("OPENROUTER_API_KEY")) else None,
                      ace=Ace(os.getenv("ACESTEP_API_KEY"), Path(os.getenv("ACESTEP_TMPDIR", "/tmp"))),
                      catalog=Yandex(os.getenv("YANDEX_MUSIC_TOKEN")))


def create_app(root: Path, password: str, *, model=None, catalog=None, ace=None):
    if not password.strip():
        raise ValueError("Set RAVIX_PASSWORD")
    submitting = asyncio.Lock()
    polling = asyncio.Lock()
    busy = "Генератор занят. Дождитесь окончания текущей версии."

    last_poll = {}

    async def observe(chat, job, sid):
        async with polling:
            if job["status"] == "running":
                await poll(chat, job, sid, store, ace)
                if job["status"] == "running":
                    last_poll[job["job_id"]] = time.monotonic()
                else:
                    last_poll.pop(job["job_id"], None)

    async def monitor():
        # A closed tab must not hold the Pod forever.
        while True:
            await asyncio.sleep(3)
            for (owner, _), chat in list(chats.items()):
                jid = chat.get("active_job")
                if jid and time.monotonic() - last_poll.get(jid, 0) >= 3:
                    await observe(chat, chat["jobs"][jid], owner)

    @asynccontextmanager
    async def lifespan(app):
        watcher = asyncio.create_task(monitor())
        try:
            yield
        finally:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    store = Storage(root)
    chats = {}
    writing = set()
    for sid, cid in store.chats():
        chat = store.load_chat(sid, cid)
        if chat:
            for job in chat.get("jobs", {}).values():
                if job["status"] == "submitting":
                    chat["events"].append(unconfirmed(job, store))
                    store.save_chat(sid, cid, chat)
            chats[sid, cid] = chat

    def session(request: Request):
        token = request.cookies.get("ravix", "")
        sid = hashlib.sha256(token.encode()).hexdigest()[:32]
        if not token or not (root / "sessions" / sid).is_dir():
            raise HTTPException(401, "Войдите в RAVIX")
        return sid

    def owned(sid, cid):
        if (sid, cid) not in chats:
            raise HTTPException(404, "Чат не найден")
        return chats[sid, cid]

    @app.middleware("http")
    async def private(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.get("/")
    async def home():
        return FileResponse(WEB / "ravix.html")

    @app.get("/ravix.js")
    async def script():
        return FileResponse(WEB / "ravix.js")

    @app.post("/login")
    async def login(data: Login, request: Request, response: Response):
        if not secrets.compare_digest(password.encode(), data.password.get_secret_value().encode()):
            await asyncio.sleep(.5)
            raise HTTPException(401, "Пароль не подходит")
        token = secrets.token_hex(32)
        sid = hashlib.sha256(token.encode()).hexdigest()[:32]
        (root / "sessions" / sid).mkdir(parents=True)
        response.set_cookie("ravix", token, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https" or request.url.hostname not in
                            {"localhost", "127.0.0.1", "testserver"}, max_age=86400 * 90)
        return {"ok": True}

    @app.get("/chats")
    async def index(sid=Depends(session)):
        items = [chat for (owner, _), chat in chats.items() if owner == sid]
        return [{"id": c["id"], "title": c["title"]}
                for c in sorted(items, key=lambda x: x["updated"], reverse=True)]

    def public(chat):
        # Catalog matches, draft roles and generation recipes stay on the server.
        return {key: chat[key] for key in ("id", "title", "updated", "events", "active_job") if key in chat}

    @app.post("/chats")
    async def create(sid=Depends(session)):
        cid = secrets.token_hex(16)
        chat = dict(id=cid, title="Новый чат", events=[], updated=time.time())
        store.save_chat(sid, cid, chat)
        chats[sid, cid] = chat
        return public(chat)

    @app.get("/chats/{cid}")
    async def read(cid: str, sid=Depends(session)):
        return public(owned(sid, cid))

    @app.post("/turns")
    async def turn(data: Turn, sid=Depends(session)):
        chat = owned(sid, data.chat_id)
        text = data.message.strip()
        if not text:
            raise HTTPException(422, "Введите сообщение")
        if data.chat_id in writing or chat.get("active_job"):
            raise HTTPException(409, busy if chat.get("active_job") else "Дождитесь ответа")
        if data.seen_update is not None and data.seen_update != chat["updated"]:
            if selection_number(text):
                raise HTTPException(409, "Список изменился. Откройте чат заново.")
            raise HTTPException(409, "Диалог изменился. Откройте чат заново.")
        retry = None
        if data.retry_job_id is not None:
            retry = chat.get("jobs", {}).get(data.retry_job_id)
            if not retry or retry["status"] != "failed" or retry.get("retried"):
                raise HTTPException(409, "Повтор недоступен. Обновите чат.")
        pending_lyrics = chat.get("awaiting_lyrics")
        writing.add(data.chat_id)
        try:
            if not chat["events"]:
                chat["title"] = text[:60]
            message = dict(role="user", text=text)
            if data.player_version and any(event.get("version") == data.player_version for event in chat["events"]):
                message["player_version"] = data.player_version
            chat["events"].append(message)
            try:
                async def start(plan):
                    if submitting.locked() or any(c.get("active_job") for c in chats.values()):
                        raise HTTPException(409, busy)
                    async with submitting:
                        if not retry and pending_lyrics:
                            message["kind"] = "lyrics"
                            store.save_lyrics(plan["src_audio"], text, sid)
                            chat.pop("awaiting_lyrics")
                        return await start_cover(chat, plan, sid=sid, store=store, catalog=catalog,
                                                 original=original, ace=ace)

                if retry:
                    event = await start(retry["plan"])
                    if event.get("job_id"):
                        retry["retried"] = True
                        for old in chat["events"]:
                            if old.get("job_id") == data.retry_job_id:
                                old.pop("retry", None)
                elif pending_lyrics:
                    event = await start(pending_lyrics)
                elif model is not None:
                    event = await converse(chat, model, catalog, start)
                else:
                    event = dict(role="assistant", text="OpenRouter не настроен.")
            except HTTPException as error:
                if error.status_code == 409:
                    chat["events"].pop()
                    if pending_lyrics:
                        chat["awaiting_lyrics"] = pending_lyrics
                    if not chat["events"]:
                        chat["title"] = "Новый чат"
                    store.save_chat(sid, data.chat_id, chat)
                    raise
                event = dict(role="assistant", text=error.detail)
            except CatalogError as exc:
                event = dict(role="assistant", text=str(exc))
            except OSError:
                event = dict(role="assistant", text="Ошибка хранилища. Повторите попытку позже.")
            except Exception:
                event = dict(role="assistant", text="Не удалось подготовить кавер.")
            chat["events"].append(event)
            chat["updated"] = time.time()
            store.save_chat(sid, data.chat_id, chat)
            return public(chat)
        finally:
            writing.discard(data.chat_id)

    preparing = {}

    async def original(track):
        tid = track["track_id"]
        if tid not in preparing:
            task = asyncio.create_task(asyncio.to_thread(prepare_track, store, catalog, track))
            preparing[tid] = task
            task.add_done_callback(lambda _: preparing.pop(tid, None))
        try:
            return await asyncio.shield(preparing[tid])
        except CatalogError as exc:
            raise HTTPException(502, str(exc)) from None
        except Exception:
            raise HTTPException(502, "Не удалось подготовить запись") from None

    @app.get("/jobs/{jid}")
    async def check_job(jid: str, sid=Depends(session)):
        for (owner, _), chat in chats.items():
            if owner == sid and jid in chat.get("jobs", {}):
                job = chat["jobs"][jid]
                await observe(chat, job, sid)
                return dict(job_id=jid, status=job["status"], result_audio_id=job.get("result_audio_id"))
        raise HTTPException(404, "Задание не найдено")

    @app.get("/audio/{audio_id}")
    async def audio(audio_id: str, sid=Depends(session)):
        for (owner, _), chat in chats.items():
            if owner != sid:
                continue
            for job in chat.get("jobs", {}).values():
                if job.get("result_audio_id") == audio_id:
                    return FileResponse(store.get_generation(job["job_id"]), media_type="audio/wav")
            if audio_id in chat.get("audio", {}):
                track = chat["tracks"][chat["audio"][audio_id]]
                return FileResponse(await original(track), media_type="audio/wav")
        raise HTTPException(404, "Запись не найдена")

    return app
