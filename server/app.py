"""Локальный сервер демо: страница Кати, агент, каталог, загрузка и сведение.

Запуск с сохранёнными ключами:
    .local\\yandex-music\\start-server.ps1
ACE-Step пока нет: правка стиля и фрагмента возвращает исходник без изменений.
"""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import closing, contextmanager
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from typing import Any

import anyio
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from pydantic_ai.models import Model

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent import ConversationContext, TrackRef, run_turn  # noqa: E402
from agent.acestep import AceStepClient, AceStepError, preview_cover_request, publish_cover  # noqa: E402
from agent.openrouter import AUTO_OPENROUTER_MODELS, select_openrouter_model  # noqa: E402
from agent.outputs import AskKind, AudioRef, ChoiceOption, EditPlan, Operation, TurnResult  # noqa: E402
from agent.providers import GEMINI_DEFAULT_MODEL, fetch_catalog_lyrics, select_model  # noqa: E402
from agent.session import choice_number, is_choice_message, is_confirmation  # noqa: E402
from agent.tools import TrackSearchError, _option_from_match  # noqa: E402
from audio_mix import mix_tracks  # noqa: E402
from audio_prepare import AudioPrepareError  # noqa: E402
from audio_resolver import AudioResolver  # noqa: E402
from audio_upload import UploadRejectedError, ingest_upload  # noqa: E402
from yandex_music_download import AudioDownloadError, AudioUnavailableError  # noqa: E402
from yandex_music_search import search_yandex  # noqa: E402

WEB_DIR = ROOT / "web"
DATA_DIR = ROOT / ".local" / "server-data" / "audio"
DOWNLOAD_DIR = ROOT / ".local" / "server-data" / "downloads"
KATE_HTML = ROOT / ".local" / "kate" / "ae62564" / "best now ru.html"
SAMPLE_RATE = 44_100
CHANNELS = 2
MAX_TRACK_MS = 15 * 60_000
MAX_UPLOAD_BYTES = 100_000_000
MAX_SAVED_WAVS = 12
MAX_CHAT_UPLOADS = 2
ROLES = ("source", "reference")
UPLOAD_OPTION_NUMBER = 2  # «Загрузить свой файл» в списке агента
UPLOAD_HINT = "Нажмите «Прикрепить файл» рядом с полем ввода и выберите свой аудиофайл."
UPLOAD_LIMIT_MESSAGE = "Можно прикрепить не больше двух файлов."
OWN_UPLOAD_EDIT_ANSWER = (
    "Изменить звучание своего файла сейчас не могу: нейросеть выключена. Слушать и сводить файлы можно."
)
MIX_NEEDS_TWO_UPLOADS = "Для сведения нужны два своих файла."
EDITING_MESSAGE = "Меняю песню…"
EDIT_BUSY_MESSAGE = "Подождите, идёт другая правка."
MODEL_UNAVAILABLE_NOTE = "Работаю без нейросети: нахожу и выдаю песню, но не меняю её."
_UNSET = object()
_CLIENT: Any = _UNSET
LOGGER = logging.getLogger(__name__)
YANDEX_CLIENT_ERROR = "Не удалось подключиться к Яндекс Музыке. Проверьте токен и подключение."


class UploadedFile(BaseModel):
    audio_id: str
    title: str
    duration_ms: int | None
    path: Path


class QueueEntry(BaseModel):
    """Позиция очереди чата: то, что нужно странице, без путей и ключей."""

    audio_id: str
    title: str
    artist: str | None = None
    duration_ms: int | None = None
    track_id: str | None = None  # запись из каталога; у загруженного файла его нет
    available: bool = True  # файл ещё на диске и доступен для прослушивания


class TurnRequest(BaseModel):
    message: str
    chat_id: str


class RenameRequest(BaseModel):
    title: str


class Chat:
    """Один диалог: состояние агента, загрузки и доступные этому чату файлы."""

    def __init__(self) -> None:
        self.id = secrets.token_hex(16)
        self.context = ConversationContext()
        self.lock = Lock()  # одна меняющая запрос операция на чат
        self.upload_offer: str | None = None  # одноразовая подсказка «Загрузить свой файл»
        self.uploads: dict[str, UploadedFile] = {}  # файлы, загруженные в этом чате
        self.files: dict[str, Path] = {}  # audio_id -> WAV, полученный в этом чате
        self.log: list[dict] = []  # события чата для показа истории при переключении
        self.queue: list[QueueEntry] = []  # очередь песен отдельно от переписки
        self.queue_pos = -1  # текущая позиция очереди (индекс), -1 — ничего не выбрано
        self.fallback_choices: list = []  # открытый список релизов, собранный без модели
        self.job: dict | None = None  # последняя задача правки: переживает перезапуск в SQLite
        self.title = "Новый чат"
        self.touched = time.time()

    def remember(self, event: dict) -> None:
        """Сохранить событие чата; история ограничена, чтобы чат не рос бесконечно.

        Очередь в события не пишется: она живёт отдельно и приходит целиком в состоянии чата.
        """
        if event.get("type") == "user" and self.title == "Новый чат":
            self.title = event["message"].strip()[:40] or self.title
        stored = {key: value for key, value in event.items() if not key.startswith("queue")}
        stored.setdefault("created_at_ms", int(time.time() * 1000))
        self.log.append(stored)
        del self.log[:-MAX_CHAT_EVENTS]
        self.touched = time.time()

    def state(self) -> dict:
        """Состояние чата для страницы: история, выбранные песни, очередь и последний результат."""
        last_player = next((event.get("result_audio_id") for event in reversed(self.log)
                            if event.get("type") == "answer" and event.get("result_audio_id")), None)
        state = {"chat_id": self.id, "title": self.title, "events": list(self.log),
                 "last_result_audio_id": last_player, **_titles(self), **_queue_view(self),
                 **_versions_view(self.log)}
        job = self.job
        if job:
            state["job"] = _job_view(job)
        return state

    def to_dict(self) -> dict:
        """Всё, что переживает перезапуск сервера; ожидающие вопросы и подсказки не сохраняются."""
        return {
            "title": self.title,
            "context": self.context.model_dump(
                mode="json", exclude={"pending_choices", "pending_plan", "pending_interval"},
            ),
            "log": self.log,
            "queue": [entry.model_dump(mode="json") for entry in self.queue],
            "queue_pos": self.queue_pos,
            "uploads": {key: value.model_dump(mode="json") for key, value in self.uploads.items()},
            "files": {key: str(value) for key, value in self.files.items()},
            "job": self.job,
        }

    @classmethod
    def from_dict(cls, chat_id: str, data: dict) -> "Chat":
        chat = cls()
        chat.id = chat_id
        chat.title = data.get("title") or "Новый чат"
        chat.context = ConversationContext.model_validate(data.get("context") or {})
        chat.context.pending_choices = []
        chat.context.pending_plan = None
        chat.context.pending_interval = None
        chat.log = list(data.get("log") or [])
        chat.queue = [QueueEntry.model_validate(entry) for entry in data.get("queue") or []]
        chat.queue_pos = int(data.get("queue_pos", -1))
        for key, value in (data.get("uploads") or {}).items():
            chat.uploads[key] = UploadedFile.model_validate(value)
        for key, value in (data.get("files") or {}).items():
            chat.files[key] = Path(value)
        job = data.get("job")
        chat.job = dict(job) if isinstance(job, dict) else None
        return chat


# Точки внедрения для тестов: модели, поиск и скачивание.
# Первая модель, затем резервные — та же цепочка, что в консольном запуске.
MODEL_FACTORY: Callable[[], Model | None] | None = None
FALLBACK_FACTORY: Callable[[], list[Model]] | None = None
CHATS: dict[str, Chat] = {}
UPLOADS: dict[str, UploadedFile] = {}  # все загрузки всех чатов
AUDIO_FILES: dict[str, Path] = {}  # все WAV на диске: загрузки, каталог, сведение
UPLOAD_LIMITS: dict = {}  # переопределяет лимиты ingest_upload в тестах
# (track_id, *, duration_ms, output_dir) -> AudioRef; WAV публикуется в output_dir.
CATALOG_RESOLVER: Callable[..., AudioRef] | None = None  # назначается после _default_catalog_resolver
_TURN_LOCK = Lock()  # общая обработка (FFmpeg, будущее GPU): одна операция на сервер
_EDIT_LOCK = Lock()  # одна фоновая правка ACE-Step на весь сервер
_JOB_LOCK = Lock()  # атомарные снимки задачи правки для /jobs и состояния чата
_CHAT_REGISTRY_LOCK = Lock()
MODEL_TIMEOUT_S = 60.0
MAX_CHATS = 64
MAX_CHAT_EVENTS = 400
MAX_QUEUE = 50


def _model_chain() -> list[Model]:
    """Модели из ключей в окружении: OpenRouter (Nemotron → GLM), затем Gemini."""
    import os

    models: list[Model] = []
    if os.getenv("OPENROUTER_API_KEY", "").strip():
        try:
            models.extend(select_openrouter_model(name) for name in AUTO_OPENROUTER_MODELS)
        except (ValueError, ImportError):
            pass
    gemini_name = os.getenv("GEMINI_MODEL", "").strip() or GEMINI_DEFAULT_MODEL
    gemini = select_model(provider="gemini", model_name=gemini_name)
    if gemini is not None:
        models.append(gemini)
    return models


def _turn_models() -> tuple[Model | None, list[Model]]:
    if MODEL_FACTORY is not None:
        return MODEL_FACTORY(), FALLBACK_FACTORY() if FALLBACK_FACTORY is not None else []
    models = _model_chain()
    return (models[0], models[1:]) if models else (None, [])


def _yandex_client() -> Any:
    """Создать авторизованный клиент. Не кэшировать сбой подключения."""
    global _CLIENT
    if _CLIENT is _UNSET:
        token = os.getenv("YANDEX_MUSIC_TOKEN", "").strip()
        if not token:
            raise AudioUnavailableError("Для поиска и скачивания нужен токен Яндекс Музыки.")
        try:
            from yandex_music import Client

            client = Client(token)
            client.init(timeout=20)
            _CLIENT = client
        except Exception:
            LOGGER.warning("Не удалось инициализировать клиент Яндекс Музыки.")
            raise AudioDownloadError(YANDEX_CLIENT_ERROR) from None
    return _CLIENT


def reset() -> None:
    """Удалить все чаты и хранилище (тесты, перезапуск)."""
    global _CLIENT
    _CLIENT = _UNSET
    CHATS.clear()
    UPLOADS.clear()
    AUDIO_FILES.clear()


def _event_title(event: dict) -> str | None:
    """Название записи из события истории: трек, результат или «Песня»."""
    track = event.get("track")
    if isinstance(track, dict) and track.get("title"):
        return str(track["title"])
    if event.get("result_title"):
        return str(event["result_title"])
    return None


def _versions_view(events: list[dict]) -> dict:
    """Версии из истории чата: оригинал первым, затем доставленные правки/сведение."""
    versions: list[dict] = []
    seen: set[str] = set()
    active: str | None = None
    for event in events:
        kind = event.get("type")
        if kind == "upload":
            audio_id = event.get("audio_id")
            title = event.get("title") or "Своя запись"
            result_kind = event.get("result_kind") or "original"
        elif kind == "answer":
            audio_id = event.get("result_audio_id")
            if not audio_id:
                continue
            title = _event_title(event) or "Песня"
            result_kind = event.get("result_kind") or "original"
        else:
            continue
        if not audio_id:
            continue
        active = audio_id
        if audio_id in seen:
            continue
        seen.add(audio_id)
        versions.append({
            "audio_id": audio_id,
            "title": title,
            "label": "Оригинал" if not versions else f"Версия {len(versions)}",
            "result_kind": result_kind,
            "created_at_ms": int(event.get("created_at_ms") or 0),
        })
    return {"versions": versions, "active_version_id": active}


def _job_view(job: dict) -> dict:
    """Публичная форма задачи: без внутренних отметок времени и сырых ошибок."""
    now = int(time.time() * 1000)
    started = int(job.get("started_at_ms") or now)
    finished = int(job.get("finished_at_ms") or now)
    return {
        "job_id": job.get("job_id"),
        "chat_id": job.get("chat_id"),
        "status": job.get("status") or "editing",
        "phase": "editing",
        "elapsed_ms": max(0, finished - started),
        "result": job.get("result"),
    }


def _update_job(chat: Chat, **fields) -> None:
    """Заменить снимок задачи атомарно: фоновый поток и опрос не мешают друг другу."""
    with _JOB_LOCK:
        job = dict(chat.job or {})
        job.update(fields)
        chat.job = job


def _new_job(chat: Chat, *, request_id: str | None = None) -> dict:
    now = int(time.time() * 1000)
    return {
        "job_id": secrets.token_hex(12),
        "chat_id": chat.id,
        "request_id": request_id or secrets.token_hex(12),
        "status": "editing",
        "started_at_ms": now,
        "finished_at_ms": None,
        "result": None,
    }


def _recover_loaded_job(chat: Chat) -> None:
    """Незаконченная задача после перезапуска не может продолжиться: показать ошибку."""
    job = chat.job
    if not job or job.get("status") != "editing":
        return
    payload = {
        "kind": "error",
        "error_code": "failed",
        "message": "Правка не завершена: сервер был перезапущен.",
        "plan": None,
        "track": None,
        "plan_id": None,
        "options": [],
        "ask_kind": None,
        "reason": None,
        "result_audio_id": None,
        "result_kind": None,
        "result_note": None,
        "stub": True,
        "queue_added": None,
        **_titles(chat),
        **_queue_view(chat),
        **_versions_view(chat.log),
        "chat_id": chat.id,
    }
    _update_job(chat, status="failed", finished_at_ms=int(time.time() * 1000), result=payload)
    _persist(chat)


def new_chat() -> Chat:
    """Пустой диалог: ничего из других чатов в него не переходит."""
    chat = Chat()
    _register_chat(chat)
    return chat


def _register_chat(chat: Chat) -> None:
    with _CHAT_REGISTRY_LOCK:
        if len(CHATS) >= MAX_CHATS:
            raise HTTPException(status_code=409, detail="Достигнут лимит чатов. Удалите ненужный чат.")
        if not _persist(chat):
            raise HTTPException(status_code=503, detail="Не удалось сохранить новый чат.")
        CHATS[chat.id] = chat


def _get_chat(chat_id: str) -> Chat:
    chat = CHATS.get(chat_id)
    if chat is None:
        raise HTTPException(status_code=404, detail="Чат не найден. Начните новый чат.")
    return chat


# ---------------- База: один общий аккаунт, все чаты переживают перезапуск ----------------

def _db_path() -> Path:
    return DATA_DIR.parent / "sirius.sqlite"


@contextmanager
def _connect():
    _db_path().parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(_db_path(), timeout=10)) as conn, conn:
        conn.execute("CREATE TABLE IF NOT EXISTS chats (id TEXT PRIMARY KEY, updated REAL NOT NULL, data TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS account (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        yield conn


def _persist(chat: Chat) -> bool:
    """Сохранить чат в базе. Вызывается под блокировкой чата после любого изменения."""
    try:
        with _connect() as conn:
            conn.execute("INSERT OR REPLACE INTO chats VALUES (?, ?, ?)",
                         (chat.id, chat.touched, json.dumps(chat.to_dict(), ensure_ascii=False)))
        return True
    except (sqlite3.Error, OSError, TypeError, ValueError):
        LOGGER.warning("Не удалось сохранить чат в базе.")
        return False


def _forget(chat_id: str) -> bool:
    try:
        with _connect() as conn:
            conn.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
        return True
    except (sqlite3.Error, OSError):
        LOGGER.warning("Не удалось удалить чат из базы.")
        return False


def account_get(key: str, default):
    try:
        with _connect() as conn:
            row = conn.execute("SELECT value FROM account WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default
    except (sqlite3.Error, OSError, ValueError):
        return default


def account_set(key: str, value) -> None:
    with _connect() as conn:
        conn.execute("INSERT OR REPLACE INTO account VALUES (?, ?)", (key, json.dumps(value)))


def load_saved() -> None:
    """Вернуть чаты из базы при запуске сервера; файлы, которых уже нет на диске, не регистрируются."""
    if not _db_path().is_file():
        return
    try:
        with _connect() as conn:
            rows = conn.execute("SELECT id, updated, data FROM chats ORDER BY updated").fetchall()
    except sqlite3.Error:
        LOGGER.warning("Не удалось прочитать базу чатов.")
        return
    for chat_id, updated, raw in rows:
        try:
            chat = Chat.from_dict(chat_id, json.loads(raw))
            chat.touched = updated
        except (ValueError, TypeError, KeyError):
            LOGGER.warning("Чат из базы повреждён и пропущен.")
            continue
        CHATS[chat_id] = chat
        for audio_id, uploaded in chat.uploads.items():
            if uploaded.path.is_file():
                UPLOADS[audio_id] = uploaded
                AUDIO_FILES[audio_id] = uploaded.path
        for audio_id, path in chat.files.items():
            if path.is_file():
                AUDIO_FILES[audio_id] = path


def search_catalog(query: str):
    client = _yandex_client()
    try:
        return search_yandex(query, client=client)
    except Exception:
        LOGGER.warning("Не удалось выполнить поиск в Яндекс Музыке.")
        raise TrackSearchError(YANDEX_CLIENT_ERROR) from None


SEARCH = search_catalog


def _catalog_dir() -> Path:
    return DATA_DIR.parent / "catalog"


def _default_catalog_resolver(track_id: str, *, duration_ms: int | None = None,
                              output_dir: Path) -> AudioRef:
    """Скачать выбранную запись и опубликовать проверенный WAV."""
    client = _yandex_client()
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="turn-", dir=DOWNLOAD_DIR) as cache:
        resolver = AudioResolver(
            client=client, cache_dir=Path(cache), output_dir=output_dir,
            sample_rate=SAMPLE_RATE, channels=CHANNELS, max_duration_ms=MAX_TRACK_MS,
        )
        return resolver(track_id, duration_ms=duration_ms)


CATALOG_RESOLVER = _default_catalog_resolver


def _default_lyrics(track_id: str) -> str | None:
    """Текст песни из Яндекс Музыки; None, если его там нет или запрос не удался."""
    try:
        return fetch_catalog_lyrics(_yandex_client(), track_id)
    except Exception:
        LOGGER.info("Текст песни %s не получен.", track_id)
        return None


LYRICS = _default_lyrics


def _upload_track_id(audio_id: str) -> str:
    return f"upload:{audio_id}"


def _resolve_audio(chat: Chat, track_id: str, *, duration_ms: int | None = None) -> AudioRef:
    """Свой файл — только из этого чата, иначе запись из каталога."""
    for audio_id, uploaded in chat.uploads.items():
        if _upload_track_id(audio_id) == track_id:
            return AudioRef(audio_id=audio_id, duration_ms=uploaded.duration_ms, track_id=track_id)
    if CATALOG_RESOLVER is None:
        raise AudioUnavailableError("Скачивание из Яндекс Музыки пока не подключено.")
    output_dir = _catalog_dir()
    ref = CATALOG_RESOLVER(track_id, duration_ms=duration_ms, output_dir=output_dir)
    path = output_dir / f"{ref.audio_id}.wav"
    AUDIO_FILES[ref.audio_id] = path
    chat.files[ref.audio_id] = path
    return ref


def _select_upload(context: ConversationContext, role: str, audio_id: str, uploaded: UploadedFile) -> None:
    """Загруженный файл сразу занимает роль; код агента не меняется.

    В query лежит тот же идентификатор, что модель видит в track_id: иначе ссылка
    модели на загруженную песню считается новым названием и уходит в поиск.
    """
    context.selected[role] = TrackRef(
        role=role,  # type: ignore[arg-type]
        query=_upload_track_id(audio_id),
        track_id=_upload_track_id(audio_id),
        title=uploaded.title,
        duration_ms=uploaded.duration_ms,
        audio_id=audio_id,
    )
    context.pending_plan = None
    context.pending_interval = None
    if role == "source":
        context.pending_choices.clear()
        context.last_edit = None


def _default_ace_client():
    """Клиент ACE-Step из переменных окружения; None — адрес не задан, правки не подключены."""
    return AceStepClient.from_env() if os.getenv("ACESTEP_BASE_URL", "").strip() else None


ACE_CLIENT = _default_ace_client


def _cover_file(chat: Chat, audio_id: str | None) -> Path | None:
    """Путь к WAV по audio_id: свой файл или результат в этом чате."""
    if not audio_id:
        return None
    uploaded = chat.uploads.get(audio_id)
    return uploaded.path if uploaded else chat.files.get(audio_id)


def _execute_cover(chat: Chat, plan: EditPlan) -> tuple[str | None, str | None, str | None]:
    """Правка всей песни через ACE-Step: запрос → проверка → новая версия в очереди чата."""
    try:
        client = ACE_CLIENT()
    except AceStepError as error:
        LOGGER.warning("ACE-Step не настроен: %s", error)
        client = None
    if client is None:
        # Адрес не задан: результатом служит исходник без изменений.
        return plan.source_id, "Звук пока не изменяется: генерация музыки ещё не подключена.", None
    available = chat.uploads | chat.files
    source = available.get(plan.source_id)
    reference = available.get(plan.reference_id or "")
    if source is None or (plan.reference_id and reference is None):
        return None, None, "Не удалось изменить песню: исходные записи не найдены."
    try:
        source_wav = _cover_file(chat, plan.source_id).read_bytes()
        reference_wav = _cover_file(chat, plan.reference_id).read_bytes() if plan.reference_id else None
        result = client.cover(plan, source_wav, reference_wav)
        audio_id, path, duration_ms = publish_cover(result.data, output_dir=_catalog_dir())
    except AceStepError as error:
        LOGGER.warning("ACE-Step: %s | %s", error.kind, (error.upstream or "")[:500])
        message = ("Правки пока недоступны: сервер генерации не настроен." if error.kind == "config"
                   else str(error))
        return None, None, message
    except OSError:
        return None, None, "Не удалось изменить песню. Попробуйте другую правку."
    AUDIO_FILES[audio_id] = path
    chat.files[audio_id] = path
    selected = chat.context.selected.get("source")
    title = f"{selected.title if selected else 'Песня'} — версия"
    _enqueue(chat, audio_id=audio_id, title=title, artist=", ".join(selected.artists) or None if selected else None,
             duration_ms=duration_ms)
    return audio_id, f"Песня изменена: {plan.caption}", None


def _plan_title(chat: Chat, audio_id: str | None, fallback: str) -> str:
    """Название записи плана для очереди: свой файл или выбранный трек."""
    uploaded = chat.uploads.get(audio_id or "")
    if uploaded is not None:
        return uploaded.title
    if audio_id:
        for ref in chat.context.selected.values():
            if ref.audio_id == audio_id and ref.title:
                return ref.title
    return fallback


def _execute_plan(chat: Chat, plan: EditPlan) -> tuple[str | None, str | None, str | None]:
    """Вернуть (audio_id результата, пояснение, причина ошибки)."""
    if plan.operation.is_cover:
        return _execute_cover(chat, plan)
    try:
        if plan.operation is Operation.MIX_TRACKS:
            available = chat.uploads | chat.files
            mixed = mix_tracks(available[plan.source_id], available[plan.reference_id or ""],
                               output_dir=_catalog_dir())
            AUDIO_FILES[mixed.audio_id] = mixed.path
            chat.files[mixed.audio_id] = mixed.path
            source_title = _plan_title(chat, plan.source_id, "Песня")
            reference_title = _plan_title(chat, plan.reference_id, "песня")
            _enqueue(chat, audio_id=mixed.audio_id,
                     title=f"{source_title} → {reference_title}",
                     duration_ms=mixed.duration_ms)
            note = (f"Настоящий переход: первая песня до {mixed.transition_s:g} с, "
                    f"затем вторая с {mixed.second_entry_s:g} с.")
            return mixed.audio_id, note, None
    except (AudioPrepareError, KeyError, OSError):
        return None, None, "Не удалось свести песни. Проверьте исходные записи."
    # Заглушка ACE-Step: результатом служит исходник без изменений.
    return plan.source_id, "Звук пока не изменяется: генерация музыки ещё не подключена.", None


def _titles(chat: Chat) -> dict:
    selected = chat.context.selected
    return {
        "source_title": (selected["source"].title or None) if "source" in selected else None,
        "reference_title": (selected["reference"].title or None) if "reference" in selected else None,
    }


def _enqueue(chat: Chat, *, audio_id: str, title: str, artist: str | None = None,
             duration_ms: int | None = None, track_id: str | None = None) -> tuple[QueueEntry, bool]:
    """Поставить готовую песню в очередь чата и сделать её текущей.

    Тот же track_id или уже добавленный audio_id не дублируется — открывается существующая позиция.
    Возвращает (позиция, добавлена ли заново).
    """
    for entry in chat.queue:
        if entry.audio_id == audio_id or (track_id and entry.track_id == track_id):
            chat.queue_pos = chat.queue.index(entry)
            return entry, False
    entry = QueueEntry(audio_id=audio_id, title=title, artist=artist,
                       duration_ms=duration_ms, track_id=track_id)
    chat.queue.append(entry)
    chat.queue_pos = len(chat.queue) - 1
    # Длина очереди ограничена: уходят самые старые позиции (текущая — только что добавленная).
    while len(chat.queue) > MAX_QUEUE:
        chat.queue.pop(0)
        chat.queue_pos -= 1
    return entry, True


def _queue_view(chat: Chat) -> dict:
    """Очередь для страницы: позиции, доступность файла и текущее место (с единицы)."""
    entries = []
    for entry in chat.queue:
        path = AUDIO_FILES.get(entry.audio_id)
        data = entry.model_dump(mode="json")
        data["available"] = bool(path and path.is_file())
        entries.append(data)
    return {"queue": entries, "queue_position": chat.queue_pos + 1 if chat.queue_pos >= 0 else None}


def _attach_original(chat: Chat, result, payload: dict) -> dict:
    """Найденная песня сразу готовится к прослушиванию: поиск → скачивание → файл в чате.

    Тот же audio_id остаётся в контексте чата, поэтому следующая правка не качает песню заново.
    """
    track = result.track
    audio_id = track.audio_id
    if audio_id is None and CATALOG_RESOLVER is not None:
        try:
            ref = _resolve_audio(chat, track.track_id, duration_ms=track.effective_duration_ms)
            audio_id = ref.audio_id
            selected = chat.context.selected.get(track.role)
            if selected is not None and selected.track_id == track.track_id:
                selected.audio_id = ref.audio_id
                selected.resolved_duration_ms = ref.duration_ms
        except AudioDownloadError:
            payload["result_note"] = "Песня выбрана, но скачать её не удалось. Попробуйте другую запись."
            return payload
    if audio_id is None:
        payload["result_note"] = "Песня выбрана. Прослушать её пока нельзя."
        return payload
    payload["track"]["audio_id"] = audio_id
    entry, added = _enqueue(chat, audio_id=audio_id, title=track.title,
                            artist=", ".join(track.artists) or None,
                            duration_ms=track.effective_duration_ms, track_id=track.track_id)
    payload.update(result_audio_id=audio_id, result_kind="original",
                   result_note="Оригинал без изменений.", queue_added=added)
    # Текст показывается только у записей из каталога: у своего файла его негде взять.
    lyrics = None if track.track_id.startswith("upload:") or LYRICS is None else LYRICS(track.track_id)
    if lyrics:
        payload.update(lyrics=lyrics, lyrics_note=None)
    else:
        payload.update(lyrics=None, lyrics_note="Текста этой песни нет.")
    return payload


def _payload(chat: Chat, result) -> dict:
    payload = result.model_dump(mode="json")
    payload.update(_titles(chat))
    payload.update(result_audio_id=None, result_kind=None, result_note=None, stub=True)
    if result.kind != "ready":
        return payload
    if result.plan is None:
        return _attach_original(chat, result, payload) if result.track is not None else payload
    audio_id, note, problem = _execute_plan(chat, result.plan)
    if result.plan.operation.is_cover:
        request_preview = preview_cover_request(result.plan)
        payload["message"] = f"План готов: {result.plan.caption}."
        if "lyrics" in request_preview:
            payload["lyrics"] = request_preview["lyrics"]
        if problem is None and audio_id == result.plan.source_id:
            payload["cover_request"] = request_preview
    if problem is not None:
        payload.update(kind="error", message=f"{result.message} {problem}", plan=None)
        return payload
    real = audio_id != result.plan.source_id
    if not real:
        # Заглушка возвращает исходник: в очереди открывается его существующая позиция.
        source = chat.context.selected.get("source")
        if source is not None and audio_id in chat.files | chat.uploads:
            payload["queue_added"] = _enqueue(chat, audio_id=audio_id, title=source.title,
                                              artist=", ".join(source.artists) or None,
                                              track_id=source.track_id)[1]
    payload.update(
        result_audio_id=audio_id, result_note=note,
        result_kind=("mix" if result.plan.operation is Operation.MIX_TRACKS else "edited") if real else "unchanged",
        stub=not real,
    )
    return payload


def _static_upload_answer(chat: Chat) -> dict:
    """Ответ без вызова модели: пользователь выбрал «Загрузить свой файл»."""
    return {"kind": "ask", "message": UPLOAD_HINT, "plan": None, "track": None, "plan_id": None,
            "options": [], "ask_kind": "audio_unavailable", "reason": None, "stub": True,
            "result_audio_id": None, "result_kind": None, "result_note": None}


def _answer(chat: Chat, payload: dict) -> dict:
    """Завершить ответ чата: идентификатор, очередь, очистка секретов, запись в историю."""
    payload = _redact({**_titles(chat), **_queue_view(chat), **payload, "chat_id": chat.id})
    payload.setdefault("queue_added", None)
    chat.remember({"type": "answer", **payload})
    _persist(chat)
    return payload


def _model_failed(result) -> bool:
    """Все модели отказали или не настроены — можно работать без нейросети."""
    reason = result.reason or ""
    return result.kind == "error" and (
        reason.startswith("model_") or (reason == result.message and "не настроена" in reason)
    )


def _agent_enabled() -> bool:
    """Нейросеть включается переменной окружения AI_DJ_AGENT=llm; в тестах — явной моделью.

    Без неё сервер работает как поиск и выдача песни: надёжно и без ожидания модели.
    """
    return MODEL_FACTORY is not None or os.getenv("AI_DJ_AGENT", "").strip().lower() == "llm"


_QUOTED = re.compile(r"[«\"„“]([^»\"“”]{2,80})[»\"“”]")
# Начало реплики, которое не является названием: «В песне …», «Найди …», «Сделай …».
_LEAD = re.compile(
    r"^(?:(?:пожалуйста|а|давай|ну|то)\s+)*"
    r"(?:в\s+(?:песне|треке|композиции)\s+|(?:найди|поищи|ищи|найти|покажи)\s+"
    r"|(?:сделай|сделать|сведи|обработай)\s+)",
    re.IGNORECASE,
)
# Конец реплики, где начинается просьба что-то изменить: «… сделай веселее».
_TAIL = re.compile(
    r"[,.!?]|(?:\s+|\b)(?:сделай|сделать|добавь|убери|вставь|замени|измени|усиль|приглуши|в стиле|сведи"
    r"|веселее|веселей|громче|тише|жёстче|жестче|мягче|быстрее|медленнее|медленней"
    r"|в конце|в начале|в середине|с\s|со\s)",
    re.IGNORECASE,
)


def _split_message(message: str) -> tuple[str, str]:
    """Реплика без вводных слов и её часть до просьбы что-то изменить."""
    stripped = _LEAD.sub("", message.strip())
    head = _TAIL.split(stripped, maxsplit=1)[0].strip() if stripped else ""
    return stripped, head


def search_queries(message: str, skip: str | None = None) -> list[str]:
    """Названия песен, которые могут стоять в реплике, от вероятного к маловероятному."""
    skip = skip.casefold().strip() if skip else None
    stripped, head = _split_message(message)
    candidates = [*_QUOTED.findall(message), head, stripped, message.strip()]
    queries = []
    for candidate in candidates:
        key = candidate.casefold().strip()
        if len(candidate.strip()) < 2 or key == skip or key in queries:
            continue
        queries.append(key)
        yield candidate.strip()


def _select_catalogue_track(chat: Chat, query: str, option) -> TurnResult:
    """Выбрать запись из каталога без модели: она сразу становится исходником чата."""
    artists = ", ".join(option.artists)
    chat.context.selected["source"] = TrackRef(
        role="source", query=option.title, track_id=option.track_id, title=option.title,
        version=option.version, artists=tuple(option.artists), release=option.release,
        duration_ms=option.duration_ms,
    )
    name = f"{option.title} — {artists}" if artists else option.title
    return TurnResult(kind="ready", message=f"Выбрана запись «{name}».",
                      track=chat.context.selected["source"])


_MIX_UPLOADS = re.compile(
    r"\b(?:сведи(?:те)?|соедини(?:те)?|сделай(?:те)?\s+переход)\b",
    re.IGNORECASE,
)


def _is_mix_request(message: str) -> bool:
    return bool(_MIX_UPLOADS.search(message))


def _upload_pair(chat: Chat, message: str) -> tuple[str, str] | None:
    """Два своих файла чата; если в реплике названы оба — в порядке упоминания."""
    if len(chat.uploads) < 2:
        return None
    folded = message.casefold()
    hits: list[tuple[int, str]] = []
    for audio_id, uploaded in chat.uploads.items():
        title = uploaded.title.casefold().strip()
        if not title:
            continue
        position = folded.find(title)
        if position != -1:
            hits.append((position, audio_id))
    ordered: list[str] = []
    for _, audio_id in sorted(hits, key=lambda item: item[0]):
        if audio_id not in ordered:
            ordered.append(audio_id)
    if len(ordered) >= 2:
        return ordered[0], ordered[1]
    source, reference = chat.context.selected.get("source"), chat.context.selected.get("reference")
    if (
        source is not None and reference is not None
        and source.audio_id in chat.uploads and reference.audio_id in chat.uploads
        and source.audio_id != reference.audio_id
    ):
        return source.audio_id, reference.audio_id  # type: ignore[return-value]
    first, second = list(chat.uploads)[:2]
    return first, second


def _without_model(chat: Chat, message: str) -> TurnResult | None:
    """Запасной путь, когда нейросеть недоступна: поиск, выдача песни и сведение своих файлов."""
    selected = chat.context.selected.get("source")
    source_is_upload = bool(
        selected is not None
        and (selected.audio_id in chat.uploads or selected.track_id.startswith("upload:"))
    )
    edit_own_upload = source_is_upload or (selected is None and bool(chat.uploads))
    if is_confirmation(message)[0] or message.casefold() in {"нет", "отмена", "стоп"}:
        return TurnResult(kind="ask", message=f"{MODEL_UNAVAILABLE_NOTE} Подтверждать нечего.")
    if _is_mix_request(message):
        pair = _upload_pair(chat, message)
        if pair is not None:
            plan = EditPlan(operation=Operation.MIX_TRACKS, source_id=pair[0], reference_id=pair[1])
            return TurnResult(kind="ready", message=f"{MODEL_UNAVAILABLE_NOTE} Свожу две песни.", plan=plan)
        if chat.uploads:
            return TurnResult(kind="ask", message=MIX_NEEDS_TWO_UPLOADS)
    stripped, head = _split_message(message)
    looks_like_edit = bool(
        (selected is not None or edit_own_upload)
        and head != stripped
        and (edit_own_upload or (not _QUOTED.search(message) and not _LEAD.match(message.strip())))
    )
    if edit_own_upload and looks_like_edit:
        return TurnResult(kind="ask", message=OWN_UPLOAD_EDIT_ANSWER)
    queries = [] if looks_like_edit else list(search_queries(message, skip=selected.title if selected else None))
    if not queries:
        if edit_own_upload:
            return TurnResult(kind="ask", message=OWN_UPLOAD_EDIT_ANSWER)
        if selected is not None:
            return TurnResult(kind="ready", message=f"{MODEL_UNAVAILABLE_NOTE} «{selected.title}» без изменений.",
                              track=selected)
        return TurnResult(kind="ask", message=f"{MODEL_UNAVAILABLE_NOTE} Напишите название песни.")
    for query in queries:
        try:
            matches = SEARCH(query)
        except AudioUnavailableError:
            return TurnResult(kind="error", reason="track_search_error",
                              message="Для поиска и прослушивания загрузите токен Яндекс Музыки.")
        except (TrackSearchError, AudioDownloadError):
            return None
        if not matches:
            continue
        options = [ChoiceOption.model_validate(_option_from_match(match, number).model_dump())
                   for number, match in enumerate(matches[:5], start=1)]
        if len(options) == 1:
            return _select_catalogue_track(chat, query, options[0])
        chat.fallback_choices = options
        return TurnResult(
            kind="ask", message=f"{MODEL_UNAVAILABLE_NOTE} По запросу «{query}» найдено несколько записей. Выберите номер.",
            ask_kind=AskKind.TRACK_CHOICE, options=options,
        )
    return TurnResult(kind="ask", message=f"{MODEL_UNAVAILABLE_NOTE} По запросу «{queries[0]}» ничего не найдено. "
                                              "Напишите название иначе или имя исполнителя.")


def _fallback_choice(chat: Chat, message: str) -> TurnResult:
    """Номер из списка, собранного без модели."""
    number = choice_number(message)
    options = chat.fallback_choices
    if number is None or not 1 <= number <= len(options):
        return TurnResult(kind="ask", ask_kind=AskKind.TRACK_CHOICE, options=options,
                          message=f"{MODEL_UNAVAILABLE_NOTE} Нет варианта «{message}». Выберите от 1 до {len(options)}.")
    chat.fallback_choices = []
    return _select_catalogue_track(chat, options[number - 1].title, options[number - 1])


@contextmanager
def _exclusive_mutation(chat: Chat):
    """Общая обработка и сам чат должны быть свободны; проверка и захват без ожидания."""
    if not _TURN_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Предыдущий запрос ещё обрабатывается.")
    try:
        if not chat.lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="В этом чате предыдущий запрос ещё обрабатывается.")
        try:
            if CHATS.get(chat.id) is not chat:
                raise HTTPException(status_code=404, detail="Чат не найден. Начните новый чат.")
            chat.touched = time.time()
            yield
        finally:
            chat.lock.release()
    finally:
        _TURN_LOCK.release()


def _trim_audio(keep_id: str | None = None) -> None:
    """Хранить последние WAV, сохраняя исходники всех открытых чатов и ответ."""
    protected = {keep_id}
    for chat in CHATS.copy().values():
        protected |= set(chat.uploads)  # все свои файлы открытых чатов, даже старые
        protected |= {ref.audio_id for ref in chat.context.selected.values()}
        protected |= {entry.audio_id for entry in chat.queue}  # песня в очереди не удаляется
    paths = []
    for folder in (DATA_DIR, _catalog_dir()):
        for path in folder.glob("*.wav"):
            if not re.fullmatch(r"(?:[a-f0-9]{16}|[a-f0-9]{32})", path.stem) or path.is_symlink():
                continue
            try:
                paths.append((path.stat().st_mtime_ns, path))
            except OSError:
                continue
    remaining = len(paths)
    for _, path in sorted(paths):
        if remaining <= MAX_SAVED_WAVS:
            break
        if path.stem in protected:
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            continue
        UPLOADS.pop(path.stem, None)
        AUDIO_FILES.pop(path.stem, None)
        for chat in CHATS.values():
            chat.uploads.pop(path.stem, None)
            chat.files.pop(path.stem, None)
        remaining -= 1


def _redact(value):
    sensitive = sorted({
        os.getenv(name, "").strip()
        for name in ("OPENROUTER_API_KEY", "GEMINI_API_KEY", "YANDEX_MUSIC_TOKEN")
    } - {""}, key=len, reverse=True)

    def clean(item):
        if isinstance(item, str):
            for secret in sensitive:
                item = item.replace(secret, "[скрыто]")
        elif isinstance(item, dict):
            return {key: clean(nested) for key, nested in item.items()}
        elif isinstance(item, list):
            return [clean(nested) for nested in item]
        return item

    return clean(value)


# Эти отказы означают превышение лимита, а не битый файл.
_TOO_LARGE_MESSAGES = {"Файл слишком большой.", "Аудиофайл слишком длинный."}


app = FastAPI(title="Sirius AI DJ — локальное демо")


@app.on_event("startup")
def startup() -> None:
    load_saved()


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, _error: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": "Неверные поля запроса."})


@app.get("/")
def index() -> FileResponse:
    page = WEB_DIR / "index.html"
    if not page.is_file():
        page = KATE_HTML
    return FileResponse(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@app.get("/app.js")
def app_js() -> FileResponse:
    script = WEB_DIR / "app.js"
    if not script.is_file():
        raise HTTPException(status_code=404, detail="web/app.js ещё не готов.")
    return FileResponse(script, media_type="text/javascript; charset=utf-8", headers={"Cache-Control": "no-cache"})


@app.get("/account")
def account() -> dict:
    """Один общий аккаунт для всех посетителей: коллекция сохранённого."""
    return {"saved": account_get("saved", [])}


class SavedRequest(BaseModel):
    audio_id: str
    saved: bool = True


@app.post("/account/saved")
def account_saved(request: SavedRequest) -> dict:
    saved = set(account_get("saved", []))
    if request.saved:
        saved.add(request.audio_id)
    else:
        saved.discard(request.audio_id)
    account_set("saved", sorted(saved))
    return {"saved": sorted(saved)}


@app.get("/chats")
def chats_list() -> dict:
    """Чаты для переключения: сначала недавние."""
    recent = sorted(CHATS.copy().values(), key=lambda chat: chat.touched, reverse=True)
    return {"chats": [{"chat_id": chat.id, "title": chat.title} for chat in recent]}


@app.post("/chats")
def chats() -> dict:
    """Новый пустой диалог; остальные чаты не меняются."""
    return {"chat_id": new_chat().id}


@app.get("/chats/{chat_id}")
def chat_state(chat_id: str) -> dict:
    chat = _get_chat(chat_id)
    chat.touched = time.time()
    return chat.state()


@app.post("/chats/{chat_id}/copy")
def chat_copy(chat_id: str) -> dict:
    """Полная копия чата: переписка, очередь и выбранные песни; ожидающие вопросы не копируются."""
    source = _get_chat(chat_id)
    with _exclusive_mutation(source):
        chat = Chat()
        chat.context = source.context.model_copy(deep=True)
        chat.context.pending_choices = []
        chat.context.pending_plan = None
        chat.context.pending_interval = None
        chat.queue = [entry.model_copy() for entry in source.queue]
        chat.queue_pos = source.queue_pos
        chat.log = [dict(event) for event in source.log]
        chat.uploads = dict(source.uploads)
        chat.files = dict(source.files)
        chat.title = f"Копия: {source.title}"
        _register_chat(chat)
        return {"chat_id": chat.id, "title": chat.title}


@app.post("/chats/{chat_id}/rename")
def chat_rename(chat_id: str, request: RenameRequest) -> dict:
    chat = _get_chat(chat_id)
    title = request.title.strip()[:60]
    if not title:
        raise HTTPException(status_code=400, detail="Пустое название.")
    with _exclusive_mutation(chat):
        chat.title = title
        _persist(chat)
    return {"chat_id": chat.id, "title": chat.title}


@app.delete("/chats/{chat_id}")
def chat_delete(chat_id: str) -> dict:
    chat = _get_chat(chat_id)
    with _exclusive_mutation(chat), _CHAT_REGISTRY_LOCK:
        if not _forget(chat_id):
            raise HTTPException(status_code=503, detail="Не удалось удалить чат.")
        CHATS.pop(chat_id, None)
    return {"deleted": chat_id}


@app.post("/turns")
async def turns(turn: TurnRequest) -> dict:
    chat = _get_chat(turn.chat_id)
    message = _redact(turn.message.strip())
    if not message:
        raise HTTPException(status_code=400, detail="Пустое сообщение.")
    with _exclusive_mutation(chat):
        # Подсказка одноразовая: снимается до любого ответа этого чата.
        offered, chat.upload_offer = chat.upload_offer, None
        if chat.fallback_choices and is_choice_message(message):
            chat.remember({"type": "user", "message": message})
            return _answer(chat, _payload(chat, await anyio.to_thread.run_sync(_fallback_choice, chat, message)))
        chat.fallback_choices = []
        if offered and is_choice_message(message) and choice_number(message) == UPLOAD_OPTION_NUMBER:
            chat.remember({"type": "user", "message": message})
            return _answer(chat, _static_upload_answer(chat))
        if chat.context.pending_plan and message.casefold() == "отмена":
            chat.context.pending_plan = None
            chat.remember({"type": "user", "message": message})
            return _answer(chat, {"kind": "ask", "message": "Правка отменена.", "plan": None,
                                  "track": None, "plan_id": None, "options": []})
        payload = None
        try:
            chat.remember({"type": "user", "message": message})
            if _agent_enabled():
                model, fallbacks = _turn_models()
                result = await run_turn(message, chat.context, model=model, fallback_models=fallbacks,
                                        search=SEARCH, resolve_audio=partial(_resolve_audio, chat),
                                        lyrics=LYRICS, model_timeout=MODEL_TIMEOUT_S)
                payload = await anyio.to_thread.run_sync(_payload, chat, result)
                if _model_failed(result):
                    # Все модели отказали: выдать песню без нейросети, если реплика похожа на поиск.
                    fallback = await anyio.to_thread.run_sync(_without_model, chat, message)
                    if fallback is not None:
                        payload = await anyio.to_thread.run_sync(_payload, chat, fallback)
                if result.kind == "ask" and result.ask_kind == "audio_unavailable":
                    chat.upload_offer = secrets.token_urlsafe(24)
            else:
                # Основной режим: поиск и выдача песни без нейросети.
                result = await anyio.to_thread.run_sync(_without_model, chat, message)
                if result is None:
                    result = TurnResult(kind="error", reason="track_search_error", message=YANDEX_CLIENT_ERROR)
                payload = await anyio.to_thread.run_sync(_payload, chat, result)
            return _answer(chat, payload)
        except Exception:
            LOGGER.warning("Сбой обработки реплики.")
            chat.remember({"type": "answer", "kind": "error", "message": "Не удалось обработать запрос.",
                           "plan": None, "track": None, "plan_id": None, "options": [],
                           "result_audio_id": None, "result_kind": None, "result_note": None})
            raise HTTPException(status_code=500, detail="Не удалось обработать запрос.") from None
        finally:
            keep_id = payload.get("result_audio_id") if payload else None
            await anyio.to_thread.run_sync(_trim_audio, keep_id)


@app.post("/audio")
async def audio(file: UploadFile = File(...), role: str = Form("source"),
                chat_id: str = Form(...)) -> dict:
    if role not in ROLES:
        raise HTTPException(status_code=400, detail="Неизвестная роль файла.")
    chat = _get_chat(chat_id)
    with _exclusive_mutation(chat):
        if len(chat.uploads) >= MAX_CHAT_UPLOADS:
            raise HTTPException(status_code=409, detail=UPLOAD_LIMIT_MESSAGE)
        max_bytes = UPLOAD_LIMITS.get("max_bytes", MAX_UPLOAD_BYTES)
        data = await file.read(max_bytes + 1)
        try:
            prepared = await anyio.to_thread.run_sync(
                lambda: ingest_upload(data, _redact(file.filename or ""), out_dir=DATA_DIR, **UPLOAD_LIMITS)
            )
        except UploadRejectedError as error:
            status = 413 if str(error) in _TOO_LARGE_MESSAGES else 400
            raise HTTPException(status_code=status, detail=_redact(str(error))) from None
        except Exception:
            LOGGER.warning("Сбой подготовки загруженного аудио.")
            raise HTTPException(status_code=500, detail="Не удалось подготовить аудио.") from None
        audio_id = prepared.audio_id
        uploaded = UploadedFile(audio_id=audio_id, title=prepared.title, duration_ms=prepared.duration_ms,
                                path=prepared.path)
        UPLOADS[audio_id] = uploaded
        AUDIO_FILES[audio_id] = prepared.path
        chat.uploads[audio_id] = uploaded
        chat.files[audio_id] = prepared.path
        _select_upload(chat.context, role, audio_id, uploaded)
        chat.upload_offer = None
        _enqueue(chat, audio_id=audio_id, title=uploaded.title, duration_ms=uploaded.duration_ms)
        await anyio.to_thread.run_sync(_trim_audio, audio_id)
        chat.remember({"type": "upload", "role": role, "title": uploaded.title, "audio_id": audio_id,
                       "duration_ms": uploaded.duration_ms})
        _persist(chat)
        return {"audio_id": audio_id, "title": uploaded.title, "duration_ms": uploaded.duration_ms,
                "role": role, "chat_id": chat.id, "result_audio_id": audio_id,
                "result_kind": "original", **_queue_view(chat)}


@app.get("/audio/{audio_id}")
def get_audio(audio_id: str) -> FileResponse:
    path = AUDIO_FILES.get(audio_id)
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="Аудио не найдено.")
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type)
