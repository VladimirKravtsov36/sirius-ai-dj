"""Автоматический текст песни: Whisper → LLM → Storage, без участия пользователя."""

from __future__ import annotations

import asyncio
import time

import pytest

from ravix.lyrics import (
    LyricsService,
    LyricsUnavailable,
    TranscriptResult,
    TranscriptionError,
    clean_transcript,
    validate_correction,
)
from ravix.storage.files import Storage
from tests.helpers import make_wav

RAW = "знаешь ли ты ночью долгой не гаснет свет в окне"
CORRECTED = "Знаешь ли ты, ночью долгой —\nНе гаснет свет в окне."


class FakeTranscriber:
    model_name = "fake-whisper"

    def __init__(self, result: TranscriptResult | None = None, error: Exception | None = None,
                 delay: float = 0.0):
        self.result = result or TranscriptResult(RAW, language="ru", language_probability=0.99)
        self.error = error
        self.delay = delay
        self.calls: list[tuple[str, str | None]] = []

    def transcribe(self, audio_path, language=None):
        if self.delay:
            time.sleep(self.delay)
        self.calls.append((str(audio_path), language))
        if self.error is not None:
            raise self.error
        return self.result


class FakeCorrector:
    def __init__(self, result: str | None = CORRECTED, error: Exception | None = None):
        self.result = result
        self.error = error
        self.calls: list[tuple[str, dict]] = []

    async def correct(self, raw_text, metadata):
        self.calls.append((raw_text, dict(metadata)))
        if self.error is not None:
            raise self.error
        return self.result


@pytest.fixture()
def storage(tmp_path):
    storage = Storage(tmp_path / "data")
    storage.save_track("trk", make_wav(), {"title": "Demo", "artists": ["Trio"], "language": "ru"})
    return storage


def _track(storage):
    track = storage.get_track("trk")
    assert track is not None
    return track


@pytest.mark.anyio
async def test_service_transcribes_corrects_and_caches(storage):
    transcriber = FakeTranscriber()
    corrector = FakeCorrector()
    service = LyricsService(storage, transcriber=transcriber, corrector=corrector)

    text = await service.ensure_lyrics(_track(storage))

    assert text == CORRECTED
    assert transcriber.calls == [(str(storage.get_track("trk").audio_path), "ru")]
    assert corrector.calls and corrector.calls[0][0] == RAW
    assert storage.get_lyrics("trk") == CORRECTED
    raw_file = storage.root / "tracks" / "trk" / "lyrics.asr.raw.txt"
    assert raw_file.read_text(encoding="utf-8") == RAW
    meta = storage.get_asr_lyrics_metadata("trk")
    assert meta["source"] == "whisper+llm" and meta["corrected"] is True
    assert meta["model"] == "fake-whisper"

    # Повтор берёт кэш: Whisper и LLM больше не вызываются.
    assert await service.ensure_lyrics(_track(storage)) == CORRECTED
    assert len(transcriber.calls) == 1
    assert len(corrector.calls) == 1


@pytest.mark.anyio
async def test_existing_yandex_lyrics_skip_whisper(storage):
    storage.save_lyrics("trk", "Текст из Яндекса")
    transcriber = FakeTranscriber()
    service = LyricsService(storage, transcriber=transcriber, corrector=FakeCorrector())

    assert await service.ensure_lyrics(_track(storage)) == "Текст из Яндекса"
    assert transcriber.calls == []


@pytest.mark.anyio
async def test_llm_failure_uses_raw_whisper(storage):
    transcriber = FakeTranscriber()
    service = LyricsService(storage, transcriber=transcriber,
                            corrector=FakeCorrector(error=RuntimeError("llm down")))

    assert await service.ensure_lyrics(_track(storage)) == RAW
    assert storage.get_lyrics("trk") == RAW
    assert storage.get_asr_lyrics_metadata("trk")["source"] == "whisper"


@pytest.mark.anyio
async def test_llm_rewrite_is_rejected_and_raw_used(storage):
    transcriber = FakeTranscriber()
    rewritten = "Совсем другой текст про лето, море и солнце, которого не было в песне."
    service = LyricsService(storage, transcriber=transcriber,
                            corrector=FakeCorrector(result=rewritten))

    assert await service.ensure_lyrics(_track(storage)) == RAW
    assert storage.get_asr_lyrics_metadata("trk")["corrected"] is False


@pytest.mark.anyio
async def test_transcription_failure_raises_unavailable(storage):
    service = LyricsService(
        storage,
        transcriber=FakeTranscriber(error=TranscriptionError("нет GPU")),
        corrector=FakeCorrector(),
    )
    with pytest.raises(LyricsUnavailable) as raised:
        await service.ensure_lyrics(_track(storage))
    assert raised.value.reason == "transcription_failed"
    assert storage.get_lyrics("trk") is None
    assert storage.get_asr_lyrics_metadata("trk") is None


@pytest.mark.anyio
async def test_instrumental_is_reported_without_saving_text(storage):
    transcriber = FakeTranscriber(TranscriptResult("", is_instrumental=True))
    service = LyricsService(storage, transcriber=transcriber, corrector=FakeCorrector())
    with pytest.raises(LyricsUnavailable) as raised:
        await service.ensure_lyrics(_track(storage))
    assert raised.value.reason == "instrumental"
    assert storage.get_lyrics("trk") is None


@pytest.mark.anyio
async def test_disabled_fallback_is_technical_error(storage):
    service = LyricsService(storage, transcriber=None, corrector=None)
    with pytest.raises(LyricsUnavailable) as raised:
        await service.ensure_lyrics(_track(storage))
    assert raised.value.reason == "fallback_disabled"


@pytest.mark.anyio
async def test_concurrent_requests_transcribe_once(storage):
    transcriber = FakeTranscriber(delay=0.1)
    service = LyricsService(storage, transcriber=transcriber, corrector=FakeCorrector())

    first, second = await asyncio.gather(
        service.ensure_lyrics(_track(storage)),
        service.ensure_lyrics(_track(storage)),
    )
    assert first == second == CORRECTED
    assert len(transcriber.calls) == 1


def test_clean_transcript_removes_hallucinations_and_duplicates():
    raw = "\n".join([
        "Первая строка",
        "Первая строка",
        "[Music]",
        "Субтитры сделал DimaTorzok",
        "Вторая строка",
        "Продолжение следует...",
        "Thank you for watching",
        "",
    ])
    assert clean_transcript(raw) == "Первая строка\nВторая строка"


def test_validate_correction_accepts_punctuation_and_rejects_rewrites():
    assert validate_correction(RAW, CORRECTED) == CORRECTED
    assert validate_correction(RAW, RAW) == RAW
    # Совсем другой текст / другой язык / новые теги разделов — отказ.
    assert validate_correction(RAW, "Мы гуляем по Москве и поём совсем другую песню") is None
    assert validate_correction(RAW, "You know, at night so long, the light is on") is None
    assert validate_correction(RAW, f"[Verse]\n{CORRECTED}") is None
    assert validate_correction(RAW, "") is None
    assert validate_correction(RAW, RAW + "\n" + RAW + "\n" + RAW) is None


def test_validate_correction_strips_code_fences():
    fenced = f"```text\n{CORRECTED}\n```"
    assert validate_correction(RAW, fenced) == CORRECTED
