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


# --- Ревью P1 (агент-слой): маппинг ID и второй ход после выбора по номеру ---

import io  # noqa: E402
from typing import Any  # noqa: E402

from pydantic_ai.messages import ModelResponse, ToolCallPart  # noqa: E402
from pydantic_ai.models.function import FunctionModel  # noqa: E402

from agent import ConversationContext, run_turn  # noqa: E402
from agent.outputs import AudioRef  # noqa: E402
from ravix.catalog import local_track_id  # noqa: E402
from tests.helpers import make_wav  # noqa: E402
from yandex_music_search import TrackMatch  # noqa: E402

ORIGINAL_TEXT = "Оригинальные слова песни, найденные в Яндекс Музыке."
MODIFIED_TEXT = "Изменённые слова песни, сохраняющие структуру и рифму."


def _decision(payload: dict[str, Any]) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart("final_result", payload)])


def _model_with_prompts(prompts: list[str], decisions: list[dict[str, Any]]) -> FunctionModel:
    """Функциональная модель: копит промпты и отдаёт решения по очереди."""

    def reply(messages, info):
        last = messages[-1]
        parts = getattr(last, "parts", []) or []
        text = chr(10).join(str(getattr(p, "content", p)) for p in parts)
        prompts.append(text)
        decision = decisions[min(len(prompts), len(decisions)) - 1]
        return _decision(decision)

    return FunctionModel(reply)


def _robust_lyrics(storage, track_id: str) -> str | None:
    """Тот же контракт, что в адаптере llm.py: внешний и локальный ID."""
    try:
        direct = storage.get_lyrics(track_id)
    except (ValueError, OSError):
        direct = None
    return direct or storage.get_lyrics(local_track_id(track_id))


@pytest.mark.anyio
async def test_relyrics_reads_original_by_local_id(tmp_path, anyio_backend):
    """Ревью P1: lyrics хранятся по локальному ID (ya-demo-1), у агента
    внешний (demo:1) — второй запрос модели содержит оригинальный текст."""
    from ravix.storage.files import Storage

    storage = Storage(tmp_path / "data")
    storage.save_track("ya-demo-1", make_wav(), {"title": "Demo"})
    storage.save_lyrics("ya-demo-1", ORIGINAL_TEXT)

    prompts: list[str] = []
    decisions = [
        {"action": "ready", "operation": "relyrics_by_text", "source_query": "Demo"},
        {"action": "ready", "operation": "relyrics_by_text", "lyrics": MODIFIED_TEXT},
    ]
    model = _model_with_prompts(prompts, decisions)

    def search(query):
        # Внешний ID из выдачи Я.Музыки — не локальный ID каталога.
        return [TrackMatch("demo:1", "Demo", None, ("Demo",), None, 100_000)]

    def resolve(track_id, **kwargs):
        # Импорт сохраняет трек и текст под локальным ID.
        assert track_id == "demo:1"
        return AudioRef(audio_id="ya-demo-1", track_id="ya-demo-1",
                        duration_ms=100_000)

    def lyrics(track_id: str):
        return _robust_lyrics(storage, track_id)

    context = ConversationContext()
    result = await run_turn("Замени слова в Demo", context, model=model,
                            search=search, resolve_audio=resolve, lyrics=lyrics)
    assert result.kind == "ready", result.message
    assert result.plan.lyrics == MODIFIED_TEXT
    # Второй запрос модели получил оригинальный текст, найденный по
    # локальному ID (ревью P1: без маппинга он был бы пустым).
    assert "Оригинальный текст песни" in prompts[1]
    assert len(prompts) == 2


@pytest.mark.anyio
async def test_relyrics_choice_continuation_sends_second_request(tmp_path, anyio_backend):
    """Ревью P1: после выбора релиза по номеру второй запрос к модели
    содержит исходную просьбу пользователя и текст выбранного релиза."""
    from ravix.storage.files import Storage

    storage = Storage(tmp_path / "data")
    storage.save_track("ya-demo-1", make_wav(), {"title": "Demo One"})
    storage.save_track("ya-demo-2", make_wav(), {"title": "Demo Two"})
    storage.save_lyrics("ya-demo-1", ORIGINAL_TEXT)
    storage.save_lyrics("ya-demo-2", ORIGINAL_TEXT)

    prompts: list[str] = []
    decisions = [
        {"action": "ready", "operation": "relyrics_by_text", "source_query": "Demo"},
        {"action": "ready", "operation": "relyrics_by_text", "lyrics": MODIFIED_TEXT},
    ]
    model = _model_with_prompts(prompts, decisions)

    def search(query):
        return [
            TrackMatch("demo:1", "Demo One", None, ("Demo",), None, 100_000),
            TrackMatch("demo:2", "Demo Two", None, ("Demo",), None, 101_000),
        ]

    def resolve(track_id, **kwargs):
        local = local_track_id(track_id)
        return AudioRef(audio_id=local, track_id=local, duration_ms=100_000)

    def lyrics(track_id: str):
        return _robust_lyrics(storage, track_id)

    context = ConversationContext()
    first = await run_turn("Замени слова в Demo", context, model=model,
                           search=search, resolve_audio=resolve, lyrics=lyrics)
    # Две записи: агент просит выбрать номер, второй запрос ещё не уходил.
    assert first.kind == "ask"
    assert len(prompts) == 1

    chosen = await run_turn("1", context, model=model,
                            search=search, resolve_audio=resolve, lyrics=lyrics)
    assert chosen.kind == "ready", chosen.message
    assert chosen.plan.lyrics == MODIFIED_TEXT
    # Второй запрос содержит исходную просьбу и текст выбранного релиза
    # (ревью P1: раньше выбор по номеру пропускал второй запрос).
    assert "Замени слова в Demo" in prompts[1]
    assert ORIGINAL_TEXT in prompts[1]
    assert len(prompts) == 2


@pytest.mark.anyio
@pytest.mark.parametrize("scenario", [
    "recognize", "choice", "failed", "supplied", "cached", "catalog", "broken_cache",
])
async def test_relyrics_original_before_rewrite(settings, fake_ace, monkeypatch, data_root, scenario):
    """Проверяем путь от выбора записи до payload ACE-Step через настоящий LyricsService."""
    from types import SimpleNamespace

    from ravix.catalog import Catalog
    from ravix.lyrics import LyricsService, TranscriptionError
    from tests.test_lyrics_fallback import CORRECTED, FakeCorrector, FakeTranscriber

    settings.agent_mode = "llm"
    storage = Storage(data_root)
    storage.save_track("ya-demo-1", make_wav(), {"title": "Demo"})
    if scenario == "cached":
        storage.save_asr_lyrics("ya-demo-1", CORRECTED, "raw", {})
    elif scenario == "catalog":
        storage.save_lyrics("ya-demo-1", ORIGINAL_TEXT)
    elif scenario == "broken_cache":
        track = storage.get_track("ya-demo-1")
        (track.audio_path.parent / "lyrics.asr.txt").write_bytes(b"\xff")
    error = TranscriptionError("Ошибка Whisper") if scenario == "failed" else None
    transcriber = FakeTranscriber(error=error)
    corrector = FakeCorrector()
    service = LyricsService(storage, transcriber=transcriber, corrector=corrector)
    matches = [TrackMatch("demo:1", "Demo", None, ("Demo",), None, 100_000)]
    if scenario == "choice":
        matches.append(TrackMatch("demo:2", "Demo Live", None, ("Demo",), None, 101_000))
    monkeypatch.setattr(Catalog, "search", lambda self, query: matches)
    prompts = []
    first = {"action": "ready", "operation": "relyrics_by_text", "source_query": "Demo"}
    if scenario == "supplied":
        first["lyrics"] = MODIFIED_TEXT
    model = _model_with_prompts(prompts, [
        first, {"action": "ready", "operation": "relyrics_by_text", "lyrics": MODIFIED_TEXT},
    ])
    monkeypatch.setattr("ravix.agent.llm.load_models", lambda required: SimpleNamespace(
        primary=model, fallback=None, timeout=5))
    async with drive_app(settings, fake_ace, monkeypatch, lyrics_service=service) as client:
        await login_async(client)
        chat_id = await make_chat_async(client)
        request = "Замени слова в Demo на текст про Сириус"
        if scenario == "supplied":
            request += " " + MODIFIED_TEXT
        response = await client.post("/turns", json={"chat_id": chat_id, "message": request})
        if scenario == "choice":
            assert response.json()["events"][-1]["choices"]
            assert not transcriber.calls
            response = await client.post("/turns", json={"chat_id": chat_id, "message": "1"})
        assert response.status_code == 200
        chat = response.json()
        if scenario in ("failed", "broken_cache"):
            assert chat["events"][-1]["status"] == "lyrics_failed"
            assert chat["events"][-1]["src_track_id"] == "ya-demo-1"
            assert len(prompts) == 1 and not fake_ace.release_payloads
            return
        assert chat["active_job"]["status"] == "running"
        assert len(transcriber.calls) == len(corrector.calls) == int(scenario in ("recognize", "choice"))
        if scenario == "supplied":
            assert len(prompts) == 1
        else:
            original = ORIGINAL_TEXT if scenario == "catalog" else CORRECTED
            assert len(prompts) == 2 and original in prompts[1] and request in prompts[1]
            assert storage.get_lyrics("ya-demo-1") == original
        await wait_release_async(fake_ace)
        assert fake_ace.release_payloads[0]["lyrics"] == MODIFIED_TEXT
        assert (await wait_job_async(client, chat["active_job"]["job_id"]))["status"] == "done"


@pytest.mark.anyio
@pytest.mark.parametrize("choose", [False, True])
@pytest.mark.parametrize("backup_ok", [False, True])
async def test_rewrite_retry(choose, backup_ok, caplog):
    """План без слов на втором вызове не должен превращаться в просьбу прислать текст."""
    request = "Переделай слова Demo про вайбкодера, сохрани ритм"
    plan = {"action": "ready", "operation": "relyrics_by_text", "source_query": "Demo"}
    first, backup = [], []
    primary = _model_with_prompts(first, [plan, plan])
    fallback = _model_with_prompts(backup, [{"lyrics": MODIFIED_TEXT if backup_ok else ORIGINAL_TEXT}])
    matches = [TrackMatch("demo:1", "Demo", None, ("Demo",), None, 100_000)]
    if choose:
        matches.append(TrackMatch("demo:2", "Demo Live", None, ("Demo",), None, 101_000))
    ctx = ConversationContext()

    async def turn(message):
        return await run_turn(
            message, ctx, model=primary, fallback_model=fallback,
            search=lambda query: matches, lyrics=lambda track_id: ORIGINAL_TEXT,
            resolve_audio=lambda track_id, **kwargs: AudioRef(audio_id="selected", duration_ms=100_000),
        )

    result = await turn(request)
    if choose:
        assert result.options
        result = await turn("1")
    assert "Пришлите новые слова" not in result.message, result.message
    assert len(backup) == 1
    assert request in backup[0] and ORIGINAL_TEXT in backup[0]
    assert ORIGINAL_TEXT not in caplog.text and request not in caplog.text
    if backup_ok:
        assert result.kind == "ready" and result.plan.lyrics == MODIFIED_TEXT
        assert result.plan.source_id == "selected"
    else:
        assert result.kind == "error" and result.reason == "lyrics_rewrite_failed"
        assert result.plan is None


@pytest.mark.anyio
async def test_rewrite_timeout_after_cover(caplog):
    """Продолжение чата со старой записью, без нового поиска и передачи текста в лог."""
    from agent.outputs import TrackRef

    ctx = ConversationContext(selected={"source": TrackRef(
        role="source", query="Demo", title="Demo", track_id="demo:1",
        audio_id="selected", duration_ms=100_000,
    )})
    request = "А теперь переделай текст про вайбкодера, сохрани ритм"
    calls = []

    async def primary(messages, info):
        calls.append(info.output_tools[0].parameters_json_schema)
        if len(calls) == 1:
            return _decision({"action": "ready", "operation": "relyrics_by_text"})
        raise TimeoutError(ORIGINAL_TEXT)

    prompts = []
    result = await run_turn(
        request, ctx, model=FunctionModel(primary), lyrics=lambda _: ORIGINAL_TEXT,
        fallback_model=_model_with_prompts(prompts, [{"lyrics": MODIFIED_TEXT}]),
        search=lambda _: pytest.fail("Повторный поиск"),
    )
    assert result.kind == "ready" and result.plan.lyrics == MODIFIED_TEXT
    assert result.plan.source_id == "selected"
    assert calls[1]["required"] == ["lyrics"]
    assert request in prompts[0] and ORIGINAL_TEXT in prompts[0]
    assert "reason=timeout" in caplog.text and ORIGINAL_TEXT not in caplog.text
