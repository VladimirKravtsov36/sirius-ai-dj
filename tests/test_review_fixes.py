"""Регрессионные тесты по ревью PR #17 (4 P1 + 5 P2)."""

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest

from ravix.acestep_client import AceStepClient
from ravix.main import create_app
from tests.conftest import (
    PASSWORD,
    drive_app,
    login_async,
    make_chat_async,
    wait_job_async,
    wait_release_async,
)

COVER_CMD = ("cover trk-src-ru trk-ref-jazz "
             "'Jazz trio, swing rhythm, upright bass, brushed drums'")


@pytest.mark.anyio
async def test_audio_isolation(settings, fake_ace, monkeypatch):
    """P1: чужая генерация → 404 (включая Range); каталог доступен всем вошедшим."""
    monkeypatch.setattr("ravix.main.AceStepClient",
                        lambda *a, **kw: _client(kw, fake_ace))
    alice_app, bob_app = create_app(settings), create_app(settings)
    async with alice_app.router.lifespan_context(alice_app):
        async with bob_app.router.lifespan_context(bob_app):
            alice = httpx.AsyncClient(transport=httpx.ASGITransport(app=alice_app),
                                      base_url="http://t")
            bob = httpx.AsyncClient(transport=httpx.ASGITransport(app=bob_app),
                                    base_url="http://t")
            await alice.post("/login", json={"password": PASSWORD})
            await bob.post("/login", json={"password": PASSWORD})
            chat_id = (await alice.post("/chats", json={})).json()["id"]
            view = await alice.post("/turns",
                                    json={"chat_id": chat_id, "message": COVER_CMD})
            job_id = view.json()["active_job"]["job_id"]
            await wait_release_async(fake_ace)
            assert (await wait_job_async(alice, job_id))["status"] == "done"

            # Чужая версия: и целиком, и диапазоном.
            assert (await bob.get(f"/audio/{job_id}")).status_code == 404
            foreign_range = await bob.get(f"/audio/{job_id}",
                                          headers={"Range": "bytes=0-99"})
            assert foreign_range.status_code == 404

            # Свои: 200 и 206.
            assert (await alice.get(f"/audio/{job_id}")).status_code == 200
            own_range = await alice.get(f"/audio/{job_id}",
                                        headers={"Range": "bytes=0-99"})
            assert own_range.status_code == 206

            # Трек каталога — любому вошедшему.
            assert (await bob.get("/audio/trk-src-ru")).status_code == 200
            await alice.aclose()
            await bob.aclose()


@pytest.mark.anyio
async def test_reference_priority(settings, fake_ace, monkeypatch):
    """P1: живой основной референс не подменяется запасным."""
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        view = await client.post("/turns", json={
            "chat_id": chat_id,
            "message": "cover trk-src-ru trk-ref-jazz 'Jazz trio' ref=trk-no-lyrics"})
        assert view.status_code == 200
        job_id = view.json()["active_job"]["job_id"]
        assert (await wait_job_async(client, job_id))["status"] == "done"
        recipe = json.loads(
            (Path(settings.data_root) / "generations" / job_id / "recipe.json")
            .read_text(encoding="utf-8"))
        assert recipe["reference_track_id"] == "trk-ref-jazz"  # основной сохранён


@pytest.mark.anyio
async def test_empty_result_frees_slot(settings, fake_ace, monkeypatch):
    """P1: пустой результат → failed, слот свободен, следующая генерация принимается."""
    fake_ace.drop_result_file = True
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        view = await client.post("/turns",
                                 json={"chat_id": chat_id, "message": COVER_CMD})
        job_id = view.json()["active_job"]["job_id"]
        assert (await wait_job_async(client, job_id))["status"] == "failed"

        # Слот освобождён: следующая генерация принимается (не 409).
        fake_ace.drop_result_file = False
        second = await client.post("/turns",
                                   json={"chat_id": chat_id, "message": COVER_CMD})
        assert second.status_code == 200
        assert second.json()["active_job"]["status"] == "running"


@pytest.mark.anyio
async def test_release_timeout_is_unknown(settings, fake_ace, monkeypatch):
    """P1: потерянный ответ запуска → unknown, без повтора и без второго запуска."""
    fake_ace.fail_release = "timeout"
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        view = await client.post("/turns",
                                 json={"chat_id": chat_id, "message": COVER_CMD})
        job_id = view.json()["active_job"]["job_id"]
        row = await wait_job_async(client, job_id)
        assert row["status"] == "unknown"

        # Повтор недоступен (только failed), автоповтора не было.
        retry = await client.post("/turns",
                                  json={"chat_id": chat_id, "retry_job_id": job_id})
        assert retry.status_code == 409
        assert len(fake_ace.release_payloads) == 0

        # Файлы входа сохранены до выяснения судьбы задачи.
        job_dir = Path(settings.tmp_root) / f"ravix-{job_id}"
        assert (job_dir / "source.wav").is_file()
        assert (job_dir / "reference.wav").is_file()

        # В чате — unknown, не failed.
        chat = (await client.get(f"/chats/{chat_id}")).json()
        cover_event = next(e for e in chat["events"] if e.get("job_id") == job_id)
        assert cover_event["status"] == "unknown"
        assert cover_event["retryable"] is False


@pytest.mark.anyio
async def test_retry_after_restart_failed(settings, fake_ace, monkeypatch):
    """P2: failed-задача после рестарта восстанавливается лениво и повторяется."""
    async with drive_app(settings, fake_ace, monkeypatch) as first:
        await login_async(first)
        chat_id = await make_chat_async(first)
        fake_ace.statuses = [2]
        view = await first.post("/turns",
                                json={"chat_id": chat_id, "message": COVER_CMD})
        job_id = view.json()["active_job"]["job_id"]
        assert (await wait_job_async(first, job_id))["status"] == "failed"
        cookie = first.cookies.get("ravix")

    fake_ace.statuses = [1]
    async with drive_app(settings, fake_ace, monkeypatch) as second:
        second.cookies.set("ravix", cookie)
        view = await second.post("/turns",
                                 json={"chat_id": chat_id, "retry_job_id": job_id})
        assert view.status_code == 200, view.text
        assert (await wait_job_async(second, job_id))["status"] == "done"


@pytest.mark.anyio
async def test_seen_update_conflict(settings, fake_ace, monkeypatch):
    """P2: устаревший seen_update → 409 без записи реплики и запуска задачи."""
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        first = await client.post("/turns", json={
            "chat_id": chat_id,
            "message": "cover trk-src-ru trk-ref-jazz 'Dream pop'"})
        assert first.status_code == 200
        await wait_release_async(fake_ace)
        # Дожидаемся фонового завершения и фиксируем актуальное состояние.
        import asyncio
        for _ in range(100):
            chat_now = (await client.get(f"/chats/{chat_id}")).json()
            if chat_now.get("active_job", {}).get("status") != "running":
                break
            await asyncio.sleep(0.02)
        updated = chat_now["updated"]
        events_before = len(chat_now["events"])

        # Вторая вкладка со старым seen_update: реплика не должна попасть в чат.
        stale = await client.post("/turns", json={
            "chat_id": chat_id, "message": "Ещё один запрос",
            "seen_update": updated - 1})
        assert stale.status_code == 409
        assert len(fake_ace.release_payloads) == 1  # новая генерация не запущена

        chat_now = (await client.get(f"/chats/{chat_id}")).json()
        assert len(chat_now["events"]) == events_before  # реплика не записана

        # Актуальный seen_update — ход обрабатывается штатно.
        ok = await client.post("/turns", json={
            "chat_id": chat_id, "message": "привет",
            "seen_update": chat_now["updated"]})
        assert ok.status_code == 200
        assert ok.json()["events"][-1]["type"] == "assistant"


@pytest.mark.anyio
async def test_chats_responsive_during_slow_ace(settings, fake_ace, monkeypatch):
    """P2: медленный ACE-Step не блокирует обработку других запросов."""
    slow_release = 1.2

    async def slow_handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/release_task":
            await asyncio.sleep(slow_release)
            return httpx.Response(200, json={"code": 200, "error": None,
                                             "data": {"task_id": "task-slow"}})
        return fake_ace.handle(request)

    def patched(base, key, **kwargs):
        kwargs["transport"] = httpx.MockTransport(slow_handle)
        return AceStepClient(base, key, **kwargs)

    monkeypatch.setattr("ravix.main.AceStepClient", patched)
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://t") as client:
            await login_async(client)
            chat_id = await make_chat_async(client)
            view = await client.post("/turns",
                                     json={"chat_id": chat_id, "message": COVER_CMD})
            job_id = view.json()["active_job"]["job_id"]

            # Release ещё «висит» — /chats должен отработать без ожидания.
            started = time.monotonic()
            chats = await client.get("/chats")
            elapsed = time.monotonic() - started
            assert chats.status_code == 200
            assert elapsed < slow_release / 2, \
                f"GET /chats занял {elapsed:.2f} с — цикл заблокирован"

            row = await wait_job_async(client, job_id)
            assert row["status"] == "done"


@pytest.mark.anyio
async def test_range_reads_only_slice(settings, fake_ace, monkeypatch):
    """P2: 206/Content-Range/416 сохраняются; диапазон читается частями."""
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        total = (await client.get("/audio/trk-src-ru")).content.__len__()
        part = await client.get("/audio/trk-src-ru", headers={"Range": "bytes=0-99"})
        assert part.status_code == 206
        assert part.headers["content-range"] == f"bytes 0-99/{total}"
        assert len(part.content) == 100
        suffix = await client.get("/audio/trk-src-ru", headers={"Range": "bytes=-50"})
        assert suffix.status_code == 206
        assert suffix.headers["content-range"] == f"bytes {total - 50}-{total - 1}/{total}"
        bad = await client.get("/audio/trk-src-ru",
                               headers={"Range": f"bytes={total + 10}-"})
        assert bad.status_code == 416


@pytest.mark.anyio
async def test_null_result_element_frees_slot(settings, fake_ace, monkeypatch):
    """Ревью 2: result="[null]" → failed, слот свободен, следующая генерация принята."""
    fake_ace.result_json = "[null]"
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        view = await client.post("/turns",
                                 json={"chat_id": chat_id, "message": COVER_CMD})
        job_id = view.json()["active_job"]["job_id"]
        assert (await wait_job_async(client, job_id))["status"] == "failed"

        # Слот освобождён: следующая генерация принимается и завершается успешно.
        fake_ace.result_json = None
        fake_ace.statuses = [1]
        second = await client.post("/turns",
                                   json={"chat_id": chat_id, "message": COVER_CMD})
        assert second.status_code == 200
        second_job = second.json()["active_job"]["job_id"]
        assert (await wait_job_async(client, second_job))["status"] == "done"


@pytest.mark.anyio
async def test_resume_running_without_task_id_is_unknown(settings, fake_ace, monkeypatch):
    """Ревью 2: рецепт running без task_id после рестарта → unknown без повторного запуска."""
    from ravix.storage.files import Storage

    async with drive_app(settings, fake_ace, monkeypatch) as first:
        await login_async(first)
        chat_id = await make_chat_async(first)
        cookie = first.cookies.get("ravix")
        sid = cookie

    # Готовим «обломок» рестарта: рецепт running, входные файлы на месте, task_id нет.
    storage = Storage(settings.data_root)
    job_id = "job-nottask01"
    plan = {"src_track_id": "trk-src-ru", "reference_track_id": "trk-ref-jazz",
            "reference_candidates": [], "prompt": "Jazz trio"}
    storage.save_generation(job_id, {
        "job_id": job_id, "sid": sid, "chat_id": chat_id, "plan": plan,
        "prompt": plan["prompt"], "status": "running", "attempts": 1,
        "vocal_language": "ru", "lyrics": "слова",
    })
    src_track = storage.get_track("trk-src-ru")
    ref_track = storage.get_track("trk-ref-jazz")
    job_dir = Path(settings.tmp_root) / f"ravix-{job_id}"
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "source.wav").write_bytes(src_track.audio_path.read_bytes())
    (job_dir / "reference.wav").write_bytes(ref_track.audio_path.read_bytes())
    chat = storage.load_chat(sid, chat_id)
    chat.setdefault("events", []).append(
        {"type": "cover", "status": "running", "job_id": job_id,
         "src_track_id": "trk-src-ru", "original_audio_id": "trk-src-ru"})
    storage.save_chat(sid, chat_id, chat)

    # Рестарт: recover должен пометить unknown, не трогая файлы и не запуская release.
    async with drive_app(settings, fake_ace, monkeypatch) as second:
        second.cookies.set("ravix", cookie)
        row = await wait_job_async(second, job_id)
        assert row["status"] == "unknown"
        assert (job_dir / "source.wav").is_file()
        assert (job_dir / "reference.wav").is_file()
        assert fake_ace.release_payloads == []  # второй запуск не случился

        retry = await second.post("/turns",
                                  json={"chat_id": chat_id, "retry_job_id": job_id})
        assert retry.status_code == 409, retry.text
        assert len(fake_ace.release_payloads) == 0

        chat_after = (await second.get(f"/chats/{chat_id}")).json()
        event = next(e for e in chat_after["events"] if e.get("job_id") == job_id)
        assert event["status"] == "unknown"
        assert event["retryable"] is False


def _client(kwargs, fake_ace):
    kwargs["transport"] = fake_ace.transport()
    return AceStepClient(*("http://ace.test", "k"), **kwargs)
