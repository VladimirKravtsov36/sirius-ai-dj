"""Автоматическое получение текста песни: Whisper → LLM → Storage.

Используется сервером ravix, когда в каталоге Яндекса текста нет. Пользователь
в цепочке не участвует: при сбое возвращается техническая ошибка.
"""

from .transcriber import (
    DEFAULT_WHISPER_MODEL,
    FasterWhisperTranscriber,
    TranscriptResult,
    TranscriptionError,
    clean_transcript,
)
from .corrector import (
    LlmLyricsCorrector,
    build_default_corrector,
    validate_correction,
)
from .service import LyricsService, LyricsUnavailable

__all__ = [
    "DEFAULT_WHISPER_MODEL",
    "FasterWhisperTranscriber",
    "LlmLyricsCorrector",
    "LyricsService",
    "LyricsUnavailable",
    "TranscriptResult",
    "TranscriptionError",
    "build_default_corrector",
    "clean_transcript",
    "validate_correction",
]
