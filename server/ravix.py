"""Single-process RAVIX server. Run uvicorn server.ravix:configured_app --factory."""
import asyncio
import hashlib
import os
import secrets
import time
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, SecretStr

from server.cover_storage import Storage

WEB = Path(__file__).resolve().parents[1] / "web"


class Login(BaseModel):
    password: SecretStr


class Turn(BaseModel):
    chat_id: str
    message: str = Field(min_length=1, max_length=32000)


def configured_app():
    return create_app(Path(os.environ["RAVIX_DATA"]), os.environ["RAVIX_PASSWORD"])


def create_app(root: Path, password: str):
    if not password.strip():
        raise ValueError("Set RAVIX_PASSWORD")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    store = Storage(root)
    chats = {}
    writing = set()
    for sid, cid in store.chats():
        chat = store.load_chat(sid, cid)
        if chat:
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

    @app.post("/chats")
    async def create(sid=Depends(session)):
        cid = secrets.token_hex(16)
        chat = dict(id=cid, title="Новый чат", events=[], updated=time.time())
        store.save_chat(sid, cid, chat)
        chats[sid, cid] = chat
        return chat

    @app.get("/chats/{cid}")
    async def read(cid: str, sid=Depends(session)):
        return owned(sid, cid)

    @app.post("/turns")
    async def turn(data: Turn, sid=Depends(session)):
        chat = owned(sid, data.chat_id)
        text = data.message.strip()
        if not text:
            raise HTTPException(422, "Введите сообщение")
        if data.chat_id in writing:
            raise HTTPException(409, "Дождитесь ответа")
        writing.add(data.chat_id)
        try:
            if not chat["events"]:
                chat["title"] = text[:60]
            chat["events"].append(dict(role="user", text=text))
            chat["updated"] = time.time()
            store.save_chat(sid, data.chat_id, chat)
            return chat
        finally:
            writing.discard(data.chat_id)

    return app
