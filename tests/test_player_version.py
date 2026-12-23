"""player_version: правка выбранной версии и валидация номера (ревью P1).

Две готовые версии, затем ход с player_version=1: исходником новой задачи
становится WAV первой версии (путь в data/generations), а не сеяный трек.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.conftest import drive_app, login_async, make_chat_async, wait_release_async  # noqa: E402
from tests.helpers import FakeAceStep  # noqa: E402

COVER = "cover trk-src-ru trk-ref-jazz jazz trio arrangement"


async def send(client, chat_id: str, **extra) -> tuple[dict, int]:
    response = await client.post("/turns", json={"chat_id": chat_id,
                                                 "message": COVER, **extra})
    return response.json(), response.status_code


async def wait_done(client, chat_id: str, timeout: float = 5.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chat = (await client.get(f"/chats/{chat_id}")).json()
        covers = [e for e in chat["events"] if e.get("type") == "cover"]
        if covers and covers[-1].get("status") in ("done", "failed"):
            return covers[-1]["status"]
        await asyncio.sleep(0.05)
    chat = (await client.get(f"/chats/{chat_id}")).json()
    raise TimeoutError(f"задача не завершилась: "
                       f"{[(e.get('type'), e.get('status'), e.get('error')) for e in chat['events']]} "
                       f"active={chat.get('active_job')}")
    raise TimeoutError("задача не завершилась")


@pytest.mark.anyio
async def test_edit_of_first_version_uses_its_wav(settings, data_root, monkeypatch):
    # Три задачи: statuses по одному ответу на каждый опрос (дефолт — одна).
    fake_ace = FakeAceStep(statuses=(1, 1, 1, 1, 1, 1))
    # Spy на prepare_job_dir: фиксируем исходник, отданный генератору.
    from ravix.jobs import JobManager

    submitted_src: dict = {}
    original_prepare = JobManager.prepare_job_dir

    def spy_prepare(self, job_id, src_path, reference_path):
        submitted_src["path"] = str(src_path)
        return original_prepare(self, job_id, src_path, reference_path)

    monkeypatch.setattr(JobManager, "prepare_job_dir", spy_prepare)
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)

        # Версия 1 и версия 2 (обе от исходного сеяного трека).
        _, status = await send(client, chat_id)
        assert status == 200
        await wait_release_async(fake_ace)
        assert await wait_done(client, chat_id) == "done"

        _, status = await send(client, chat_id)
        assert status == 200
        await wait_release_async(fake_ace)
        assert await wait_done(client, chat_id) == "done"
        first_src = fake_ace.release_payloads[0]["src_audio_path"]

        # audio_id версии 1 из истории чата.
        chat = (await client.get(f"/chats/{chat_id}")).json()
        done_covers = [e for e in chat["events"]
                       if e.get("type") == "cover" and e.get("status") == "done"]
        version1_audio_id = done_covers[0]["result_audio_id"]

        # Правка первой версии: исходник — WAV версии 1 из generations.
        view, status = await send(client, chat_id, player_version=1)
        assert status == 200
        await wait_release_async(fake_ace)
        assert await wait_done(client, chat_id) == "done"

        from ravix.storage.files import Storage
        generation_path = str(Storage(str(data_root)).get_generation(version1_audio_id)["audio_path"])
        # Исходник правки — именно WAV версии 1, а не сеяный трек каталога.
        assert submitted_src["path"] == generation_path


@pytest.mark.anyio
async def test_invalid_versions_are_rejected(settings, fake_ace, monkeypatch):
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)

        view, status = await send(client, chat_id, player_version=1)
        assert status == 422  # готовых версий ещё нет

        _, status = await send(client, chat_id)
        assert status == 200
        await wait_release_async(fake_ace)
        assert await wait_done(client, chat_id) == "done"

        _, status = await send(client, chat_id, player_version=5)
        assert status == 422
        _, status = await send(client, chat_id, player_version="abc")
        assert status == 422
