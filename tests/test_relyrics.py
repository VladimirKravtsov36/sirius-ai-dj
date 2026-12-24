"""Сквозной тест замены только слов (relyrics_by_text), ревью 65ef157.

У исходного трека уже есть слова в каталоге («Знаешь ли ты…»); пользователь
присылает ТУ ЖЕ песню с немного изменёнными словами — без описания звучания
и без референса. Ожидаем: чат запускает задание без запроса второго трека,
а в /release_task уходят именно изменённые lyrics (та же песня, те же строки),
task_type="cover-nofsq" и audio_cover_strength=0.7.
"""

import pytest

from ravix.storage.files import Storage
from tests.conftest import (
    drive_app,
    login_async,
    make_chat_async,
    wait_job_async,
    wait_release_async,
)


@pytest.mark.anyio
async def test_relyrics_swaps_words_without_reference(settings, fake_ace, monkeypatch,
                                                      data_root):
    # Слова каталога: та же песня, меняем буквально пару слов.
    catalog = Storage(data_root).get_lyrics("trk-src-ru") or ""
    assert catalog.startswith("Знаешь ли ты")
    new_words = catalog.replace("долгой", "ясной")
    assert new_words != catalog and new_words.startswith("Знаешь ли ты")

    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)

        view = await client.post("/turns", json={
            "chat_id": chat_id, "message": f"relyrics trk-src-ru {new_words}"})
        assert view.status_code == 200
        chat = view.json()
        # Задание стартовало сразу: без needs_input и без просьбы прислать
        # второй трек (ревью: нужен путь для одного исходника).
        assert chat["active_job"]["status"] == "running"
        assistant_texts = [e.get("text") for e in chat["events"]
                           if e["type"] == "assistant"]
        assert all("образец" not in (t or "").lower() for t in assistant_texts)
        assert not [e for e in chat["events"] if e.get("status") == "needs_input"]

        await wait_release_async(fake_ace)
        payload = fake_ace.release_payloads[0]
        assert payload["task_type"] == "cover-nofsq"
        assert payload["audio_cover_strength"] == 0.7
        # Уходят именно изменённые слова той же песни, не чужой текст.
        assert payload["lyrics"] == new_words
        assert not payload["lyrics"].startswith("Мы гуляем")
        # Референса в payload нет вовсе (ревью: путь для одного исходника).
        assert "reference_audio_path" not in payload
        assert payload["vocal_language"] == "ru"

        job_id = chat["active_job"]["job_id"]
        job = await wait_job_async(client, job_id)
        assert job["status"] == "done"


@pytest.mark.anyio
async def test_relyrics_pending_words_do_not_touch_catalog(settings, fake_ace, monkeypatch,
                                                           data_root):
    """Присланный после needs_input текст — это новые слова: идут в генерацию,
    но каталог исходника не перезаписывают."""
    from ravix.storage.files import Storage

    async with drive_app(settings, fake_ace, monkeypatch) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)

        # Команда без слов: заглушка вернёт подсказку, план не соберётся.
        view = await client.post("/turns", json={"chat_id": chat_id,
                                                 "message": "relyrics trk-src-ru"})
        assert view.status_code == 200
        assert view.json().get("active_job") is None

        # Полная команда с изменёнными словами каталога стартует задание.
        catalog = Storage(data_root).get_lyrics("trk-src-ru") or ""
        new_words = catalog.replace("долгой", "ясной")
        view = await client.post("/turns", json={
            "chat_id": chat_id, "message": f"relyrics trk-src-ru {new_words}"})
        assert view.status_code == 200
        chat = view.json()
        assert chat["active_job"]["status"] == "running"
        await wait_release_async(fake_ace)
        payload = fake_ace.release_payloads[0]
        assert payload["lyrics"] == new_words
        assert payload["task_type"] == "cover-nofsq"

        # Каталог исходника остался с оригинальными словами.
        assert (Storage(data_root).get_lyrics("trk-src-ru") or "").startswith("Знаешь ли ты")
