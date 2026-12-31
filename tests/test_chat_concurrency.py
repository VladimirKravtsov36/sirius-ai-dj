"""Регрессия: обработка сообщения не должна стирать версию из соседней вкладки."""

import asyncio

import pytest

from ravix.agent.protocol import AgentReply
from tests.conftest import drive_app, login_async, make_chat_async


@pytest.mark.anyio
async def test_track_choice_and_upload_keep_both_events(settings, fake_ace, monkeypatch):
    import ravix.main as main

    started = asyncio.Event()
    release = asyncio.Event()

    class WaitingAgent:
        async def run_turn(self, message, chat):
            if message == "Версии":
                started.set()
                await release.wait()
            return AgentReply(kind="reply", text="Выберите запись", choices=(
                {"number": 1, "title": "Демо", "artists": [], "release": "Live", "durationSec": 61},
                {"number": 2, "title": "Демо", "artists": [], "release": "Studio", "durationSec": 64},
            ))

    monkeypatch.setattr(main, "build_llm_agent", lambda *args: WaitingAgent())
    # Тестируем ожидание хода и запись истории, без кодеков и обращения к каталогу.
    monkeypatch.setattr(main, "prepare_attachments", lambda files: [(b"audio", 1000)])
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat = await make_chat_async(client)
        other = await make_chat_async(client)
        turn = asyncio.create_task(client.post("/turns", json={"chat_id": chat, "message": "Версии"}))
        await asyncio.wait_for(started.wait(), timeout=3)
        try:
            independent = await asyncio.wait_for(
                client.post("/turns", json={"chat_id": other, "message": "Другой чат"}), timeout=3,
            )
            assert independent.status_code == 200
            assert len(independent.json()["events"]) == 2
            initial = (await client.get("/chats/" + chat)).json()
            assert initial["events"] == []
            stale = asyncio.create_task(client.post(
                "/turns", json={"chat_id": chat, "message": "2", "seen_update": initial["updated"]},
            ))
            upload = asyncio.create_task(client.post(
                f"/chats/{chat}/audio", files={"files": ("version.wav", b"audio", "audio/wav")},
            ))
            done, _ = await asyncio.wait({upload, stale}, timeout=0.1)
            assert not done, "Записи в текущем чате должны ждать завершения первого хода"
        finally:
            release.set()
        answer, version, outdated = await asyncio.gather(turn, upload, stale)
        assert outdated.status_code == 409
        assert answer.status_code == version.status_code == 200
        events = (await client.get("/chats/" + chat)).json()["events"]
        assert [e["type"] for e in events] == ["user", "assistant", "user", "cover"]
        assert events[1]["choices"][1]["number"] == 2
        assert events[-1]["result_audio_id"] == version.json()["events"][-1]["result_audio_id"]
