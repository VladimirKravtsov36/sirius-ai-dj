"""Сквозные сценарии блока 02/04: cover, авто-текст, retry, 409, восстановление.

Живой цикл события на весь тест (drive_app) — как в проде: фоновые задачи
JobManager опрашивают ACE-Step между запросами.
"""

import pytest

from tests.conftest import (
    drive_app,
    login_async,
    make_chat_async,
    wait_job_async,
    wait_release_async,
)

COVER_CMD = ("cover trk-src-ru trk-ref-jazz "
             "'Jazz trio, swing rhythm, upright bass, brushed drums'")


@pytest.mark.anyio
async def test_full_cover_flow(settings, fake_ace, monkeypatch):
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)

        view = await client.post("/turns", json={"chat_id": chat_id, "message": COVER_CMD})
        assert view.status_code == 200
        chat = view.json()
        cover_events = [e for e in chat["events"] if e["type"] == "cover"]
        assert cover_events and cover_events[0]["status"] == "running"
        assert cover_events[0]["title"] == "Знаешь ли ты (тест)"
        assert cover_events[0]["artists"] == ["Демо"]
        job_id = chat["active_job"]["job_id"]

        # Пресет блока 05 ушёл в ACE-Step (задача 4): сверяем исходящий JSON.
        await wait_release_async(fake_ace)
        payload = fake_ace.release_payloads[0]
        assert payload["task_type"] == "cover"
        assert payload["model"] == "acestep-v15-xl-turbo"
        assert payload["audio_cover_strength"] == 0.5
        assert payload["cover_noise_strength"] == 0
        assert payload["inference_steps"] == 8          # не infer_steps из блока 05!
        assert payload["guidance_scale"] == 1
        assert payload["shift"] == 3
        assert payload["seed"] == 20261219 and payload["use_random_seed"] is False
        assert payload["batch_size"] == 1 and payload["audio_format"] == "wav"
        assert payload["src_audio_path"].endswith("source.wav")
        assert payload["reference_audio_path"].endswith("reference.wav")
        assert payload["lyrics"].startswith("Знаешь ли ты")
        assert payload["vocal_language"] == "ru"

        # Связка job_id ↔ task_id и результат.
        job = await wait_job_async(client, job_id)
        assert job["status"] == "done"
        assert job["result_audio_id"] == job_id

        chat = (await client.get(f"/chats/{chat_id}")).json()
        done_events = [e for e in chat["events"]
                       if e["type"] == "cover" and e.get("status") == "done"]
        assert done_events[0]["result_audio_id"] == job_id
        assert done_events[0]["original_audio_id"] == "trk-src-ru"
        assert done_events[0]["title"] == "Знаешь ли ты (тест)"

        # Аудио версии и исходник отдаются плееру.
        assert (await client.get(f"/audio/{job_id}")).status_code == 200
        assert (await client.get("/audio/trk-src-ru")).status_code == 200


@pytest.mark.anyio
async def test_missing_lyrics_auto_transcribed_then_cover(settings, fake_ace, monkeypatch):
    """Нет слов в каталоге → Whisper/LLM автоматически → ACE-Step, без вопросов пользователю."""
    from tests.helpers import FakeLyricsService

    service = FakeLyricsService("Snow falls over the silent city")
    async with drive_app(settings, fake_ace, monkeypatch, lyrics_service=service) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)

        view = await client.post("/turns", json={
            "chat_id": chat_id,
            "message": "cover trk-no-lyrics trk-ref-jazz 'Dream pop, lush reverb'"})
        assert view.status_code == 200
        chat = view.json()
        assert service.calls == ["trk-no-lyrics"]
        assert not [e for e in chat["events"] if e.get("status") == "needs_input"]
        assert "pending_request" not in chat
        assert chat["active_job"]["status"] == "running"

        await wait_release_async(fake_ace)
        payload = fake_ace.release_payloads[0]
        assert payload["lyrics"] == "Snow falls over the silent city"
        job_id = chat["active_job"]["job_id"]
        assert (await wait_job_async(client, job_id))["status"] == "done"


@pytest.mark.anyio
async def test_lyrics_failure_is_technical_status_not_user_prompt(settings, fake_ace, monkeypatch):
    """Сбой распознавания → lyrics_failed, пользователя не просят вставить текст."""
    from ravix.lyrics import LyricsUnavailable
    from tests.helpers import FakeLyricsService

    service = FakeLyricsService(error=LyricsUnavailable(
        "Похоже, в треке нет вокала — текст не распознан.", reason="instrumental"))
    async with drive_app(settings, fake_ace, monkeypatch, lyrics_service=service) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)

        view = await client.post("/turns", json={
            "chat_id": chat_id,
            "message": "cover trk-no-lyrics trk-ref-jazz 'Dream pop, lush reverb'"})
        assert view.status_code == 200
        chat = view.json()
        event = next(e for e in chat["events"] if e.get("type") == "cover")
        assert event["status"] == "lyrics_failed"
        assert event["reason"] == "instrumental"
        assert "вокал" in event["text"]
        assert "вставьте" not in event["text"].lower()
        assert chat["active_job"] is None
        assert "pending_request" not in chat
        assert fake_ace.release_payloads == []


@pytest.mark.anyio
async def test_busy_409_no_queue(settings, fake_ace, monkeypatch):
    """Одна GPU: вторая генерация при активной задаче → 409 без очереди."""
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        fake_ace.statuses = [0]  # первая задача «висит»
        first = await client.post("/turns",
                                  json={"chat_id": chat_id, "message": COVER_CMD})
        assert first.status_code == 200

        second = await client.post("/turns", json={
            "chat_id": chat_id,
            "message": "cover trk-src-ru trk-ref-jazz 'Another style'"})
        assert second.status_code == 409


@pytest.mark.anyio
async def test_unknown_command_is_reply_only(settings, fake_ace, monkeypatch):
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        view = await client.post("/turns", json={"chat_id": chat_id, "message": "привет"})
        chat = view.json()
        assert chat["active_job"] is None
        assert chat["events"][-1]["type"] == "assistant"
        assert "cover" in chat["events"][-1]["text"]


@pytest.mark.anyio
async def test_missing_track_422(settings, fake_ace, monkeypatch):
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        view = await client.post("/turns", json={
            "chat_id": chat_id,
            "message": "cover trk-missing trk-ref-jazz 'Style'"})
        assert view.status_code == 422


@pytest.mark.anyio
async def test_retry_after_failed(settings, fake_ace, monkeypatch):
    """failed → повтор через retry_job_id теми же параметрами (тот же job_id)."""
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        fake_ace.statuses = [2]  # задача завершится ошибкой
        first = await client.post("/turns",
                                  json={"chat_id": chat_id, "message": COVER_CMD})
        job_id = first.json()["active_job"]["job_id"]
        assert (await wait_job_async(client, job_id))["status"] == "failed"

        fake_ace.statuses = [1]  # повтор успешен
        view = await client.post("/turns", json={"chat_id": chat_id,
                                                 "retry_job_id": job_id,
                                                 "message": "Повторить"})
        assert view.status_code == 200
        assert view.json()["active_job"]["job_id"] == job_id
        await wait_release_async(fake_ace, count=2)
        assert fake_ace.release_payloads[1] == fake_ace.release_payloads[0]
        assert (await wait_job_async(client, job_id))["status"] == "done"


@pytest.mark.anyio
async def test_retry_rejected_when_not_failed(settings, fake_ace, monkeypatch):
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        fake_ace.statuses = [0]
        first = await client.post("/turns",
                                  json={"chat_id": chat_id, "message": COVER_CMD})
        job_id = first.json()["active_job"]["job_id"]
        view = await client.post("/turns", json={"chat_id": chat_id,
                                                 "retry_job_id": job_id,
                                                 "message": "Повторить"})
        assert view.status_code == 409  # задача ещё running


@pytest.mark.anyio
async def test_reference_candidates_fallback(settings, fake_ace, monkeypatch):
    """Главный референс недоступен → сервер берёт первого живого из запасных."""
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        view = await client.post("/turns", json={
            "chat_id": chat_id,
            "message": "cover trk-src-ru trk-missing 'Jazz trio' ref=trk-also-missing,trk-ref-jazz"})
        assert view.status_code == 200
        await wait_release_async(fake_ace)
        payload = fake_ace.release_payloads[0]
        assert payload["reference_audio_path"].endswith("reference.wav")
        assert "trk-missing" not in payload["reference_audio_path"]


@pytest.mark.anyio
async def test_retry_without_message(settings, fake_ace, monkeypatch):
    """Клиент шлёт {chat_id, retry_job_id} без текста — повтор работает."""
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        fake_ace.statuses = [2]
        first = await client.post("/turns",
                                  json={"chat_id": chat_id, "message": COVER_CMD})
        job_id = first.json()["active_job"]["job_id"]
        assert (await wait_job_async(client, job_id))["status"] == "failed"

        fake_ace.statuses = [1]
        view = await client.post("/turns",
                                 json={"chat_id": chat_id, "retry_job_id": job_id})
        assert view.status_code == 200
        assert (await wait_job_async(client, job_id))["status"] == "done"


@pytest.mark.anyio
async def test_recipe_keeps_release_payload(settings, fake_ace, monkeypatch):
    """recipe.json хранит полный запрос: ID, роли, промпт, seed, настройки (блок 04)."""
    import json
    from pathlib import Path

    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        view = await client.post("/turns",
                                 json={"chat_id": chat_id, "message": COVER_CMD})
        job_id = view.json()["active_job"]["job_id"]
        assert (await wait_job_async(client, job_id))["status"] == "done"
        recipe = json.loads(
            (Path(settings.data_root) / "generations" / job_id / "recipe.json")
            .read_text(encoding="utf-8"))
        release = recipe["release"]
        assert release["seed"] == 20261219 and release["use_random_seed"] is False
        assert release["audio_cover_strength"] == 0.5
        assert release["inference_steps"] == 8 and release["guidance_scale"] == 1
        assert release["src_audio_path"].endswith("source.wav")
        assert release["reference_audio_path"].endswith("reference.wav")
        assert recipe["prompt"] == release["prompt"]
        assert recipe["task_id"] == "task-1"  # для продолжения опроса после рестарта


@pytest.mark.anyio
async def test_recovery_after_restart(settings, fake_ace, monkeypatch):
    """После перезапуска: снимок чата на месте, активная задача продолжается.

    Cookie у браузера сохраняется (90 дней) — второй «процесс» узнаёт тот же sid
    по реестру на диске, повторный вход не нужен.
    """
    async with drive_app(settings, fake_ace, monkeypatch) as first:
        await login_async(first)
        chat_id = await make_chat_async(first)
        fake_ace.statuses = [0]  # задача «в работе» при падении процесса
        view = await first.post("/turns",
                                json={"chat_id": chat_id, "message": COVER_CMD})
        job_id = view.json()["active_job"]["job_id"]
        await wait_release_async(fake_ace)  # task_id успевает сохраниться в recipe
        assert (await first.get(f"/jobs/{job_id}")).json()["status"] == "running"
        cookie = first.cookies.get("ravix")

    # Перезапуск: новый процесс, те же хранилище и ACE-Step; cookie переносим.
    fake_ace.statuses = [1]
    async with drive_app(settings, fake_ace, monkeypatch) as second:
        second.cookies.set("ravix", cookie)
        chat = (await second.get(f"/chats/{chat_id}")).json()
        assert any(e["type"] == "cover" for e in chat["events"])  # история из снимка
        assert (await wait_job_async(second, job_id))["status"] == "done"
        assert (await second.get(f"/audio/{job_id}")).status_code == 200
