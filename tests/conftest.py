"""Фикстуры: приложение с FakeAceStep и сеянными треками, без GPU и сети.

Для тестов с фоновыми задачами (`drive_app`) используется httpx.AsyncClient на
одном живом цикле — как в проде под uvicorn: синхронный TestClient этой
starlette-версии закрывает цикл после каждого запроса и задачи умирают.
"""

from __future__ import annotations

import asyncio
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from ravix.acestep_client import AceStepClient  # noqa: E402
from ravix.main import Settings, create_app  # noqa: E402
from ravix.storage.files import Storage  # noqa: E402
from scripts.seed_tracks import PRESET_TRACKS, seed  # noqa: E402
from tests.helpers import FakeAceStep  # noqa: E402

PASSWORD = "test-password"


@pytest.fixture()
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture()
def fake_ace() -> FakeAceStep:
    return FakeAceStep()


@pytest.fixture()
def data_root(tmp_path: Path) -> Path:
    root = tmp_path / "ravix-data"
    storage = Storage(root)
    seed(storage, PRESET_TRACKS)
    return root


@pytest.fixture()
def settings(data_root: Path) -> Settings:
    return Settings(
        data_root=str(data_root),
        password=PASSWORD,
        ace_url="http://ace.test",
        ace_key="test-ace-key",
        tmp_root=str(data_root.parent / "tmp"),
        poll_interval=0.05,
        agent_mode="stub",  # детерминизм: LLM-агент проверяется отдельно
    )


@pytest.fixture()
def client(settings: Settings, fake_ace: FakeAceStep, monkeypatch):
    """Синхронный TestClient без фоновых задач (auth, аудио, изоляция)."""
    from fastapi.testclient import TestClient

    import ravix.main as main_module

    def patched_client(base_url, api_key, **kwargs):
        kwargs["transport"] = fake_ace.transport()
        return AceStepClient(base_url, api_key, **kwargs)

    monkeypatch.setattr(main_module, "AceStepClient", patched_client)
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@asynccontextmanager
async def drive_app(settings: Settings, fake_ace: FakeAceStep, monkeypatch,
                    lyrics_service=None):
    """Асинхронный клиент: lifespan + живой цикл, фоновые задачи работают."""
    import httpx

    import ravix.main as main_module

    def patched_client(base_url, api_key, **kwargs):
        kwargs["transport"] = fake_ace.transport()
        return AceStepClient(base_url, api_key, **kwargs)

    monkeypatch.setattr(main_module, "AceStepClient", patched_client)
    app = create_app(settings, lyrics_service=lyrics_service)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as async_client:
            yield async_client


def login(client) -> None:
    response = client.post("/login", json={"password": PASSWORD})
    assert response.status_code == 200


def make_chat(client) -> str:
    return client.post("/chats", json={}).json()["id"]


async def login_async(client) -> None:
    response = await client.post("/login", json={"password": PASSWORD})
    assert response.status_code == 200


async def make_chat_async(client) -> str:
    return (await client.post("/chats", json={})).json()["id"]


async def wait_job_async(client, job_id: str, timeout: float = 5.0) -> dict:
    """Браузерный опрос /jobs/{jid}; в тестах интервал короче."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        row = (await client.get(f"/jobs/{job_id}")).json()
        if row["status"] != "running":
            return row
        await asyncio.sleep(0.05)
    raise TimeoutError(f"Задача {job_id} не завершилась за {timeout} c")


async def wait_release_async(fake_ace, count: int = 1, timeout: float = 5.0) -> None:
    """Фоновая задача отправляет release после ответа /turns — ждём её шага."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if len(fake_ace.release_payloads) >= count:
            return
        await asyncio.sleep(0.02)
    raise TimeoutError(f"release_task не отправлен за {timeout} c")
