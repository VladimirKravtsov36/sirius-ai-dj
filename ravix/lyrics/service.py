"""Сервис текста песни: Яндекс/кэш → Whisper → LLM → Storage.

Пользователь не участвует в получении исходного текста. Если распознать не
удалось, поднимается LyricsUnavailable; сервер показывает технический статус
lyrics_failed и не просит вставить текст.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any

from ..storage.files import Storage, TrackFiles
from .corrector import validate_correction
from .transcriber import Transcriber, TranscriptionError

LOGGER = logging.getLogger(__name__)


class LyricsUnavailable(Exception):
    """Текст нельзя получить автоматически."""

    def __init__(self, message: str, *, reason: str = "transcription_failed") -> None:
        super().__init__(message)
        self.reason = reason


class LyricsService:
    """Единая точка получения исходного текста для cover/relyrics."""

    def __init__(
        self,
        storage: Storage,
        *,
        transcriber: Transcriber | None = None,
        corrector: Any | None = None,
    ) -> None:
        self._storage = storage
        self._transcriber = transcriber
        self._corrector = corrector
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock(self, track_id: str) -> asyncio.Lock:
        lock = self._locks.get(track_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[track_id] = lock
        return lock

    @staticmethod
    def _language_hint(metadata: dict[str, Any]) -> str | None:
        language = str(metadata.get("language") or "").strip().lower()
        return language if len(language) == 2 else None

    async def ensure_lyrics(self, track: TrackFiles) -> str:
        """Вернуть текст: Яндекс → кэш ASR → Whisper + LLM. Без вопросов пользователю."""
        try:
            return await self._ensure_lyrics(track)
        except (OSError, UnicodeError) as exc:
            LOGGER.exception("Ошибка хранилища текста %s", track.track_id)
            raise LyricsUnavailable(
                "Не удалось прочитать или сохранить текст песни.", reason="lyrics_storage_failed"
            ) from exc

    async def _ensure_lyrics(self, track: TrackFiles) -> str:
        existing = self._storage.get_lyrics(track.track_id)
        if existing:
            return existing

        async with self._lock(track.track_id):
            existing = self._storage.get_lyrics(track.track_id)
            if existing:
                return existing
            if self._transcriber is None:
                raise LyricsUnavailable(
                    "Текст песни не найден, а автоматическое распознавание отключено.",
                    reason="fallback_disabled",
                )

            try:
                transcript = await asyncio.to_thread(
                    self._transcriber.transcribe,
                    track.audio_path,
                    self._language_hint(track.metadata),
                )
            except TranscriptionError as exc:
                LOGGER.warning("Whisper не распознал %s: %s", track.track_id, exc)
                raise LyricsUnavailable(str(exc), reason="transcription_failed") from exc
            except Exception as exc:  # noqa: BLE001
                LOGGER.exception("Сбой распознавания %s", track.track_id)
                raise LyricsUnavailable(
                    "Не удалось распознать текст песни.", reason="transcription_failed"
                ) from exc

            raw_text = (transcript.text or "").strip()
            if transcript.is_instrumental or not raw_text:
                raise LyricsUnavailable(
                    "Похоже, в треке нет вокала — текст не распознан.",
                    reason="instrumental",
                )

            final_text = raw_text
            corrected = False
            if self._corrector is not None:
                try:
                    candidate = await self._corrector.correct(raw_text, track.metadata)
                except Exception as exc:  # noqa: BLE001 - LLM не должна ломать пайплайн
                    LOGGER.warning("LLM-коррекция %s не удалась: %s", track.track_id, type(exc).__name__)
                    candidate = None
                if candidate:
                    accepted = validate_correction(raw_text, candidate)
                    if accepted is not None:
                        final_text = accepted
                        corrected = True
                    else:
                        LOGGER.warning("LLM-коррекция %s отклонена проверкой", track.track_id)

            metadata = {
                "source": "whisper+llm" if corrected else "whisper",
                "model": getattr(self._transcriber, "model_name", ""),
                "language": transcript.language,
                "language_probability": transcript.language_probability,
                "corrected": corrected,
                "raw_chars": len(raw_text),
                "chars": len(final_text),
                "created": time.time(),
            }
            self._storage.save_asr_lyrics(track.track_id, final_text, raw_text, metadata)
            return final_text
