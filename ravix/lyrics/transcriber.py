"""Распознавание текста песни через faster-whisper (large-v3).

`faster-whisper` импортируется лениво: основной сервер ravix может работать
без тяжёлых GPU-зависимостей, а понятная ошибка появится только при попытке
распознавания. Модель — Systran/faster-whisper-large-v3 (CTranslate2).
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

LOGGER = logging.getLogger(__name__)

DEFAULT_WHISPER_MODEL = "Systran/faster-whisper-large-v3"
DEFAULT_BEAM_SIZE = 5
DEFAULT_TEMPERATURES = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)

# Известные галлюцинации Whisper на тишине/музыке без вокала.
_HALLUCINATIONS = (
    re.compile(r"^субтитры\s+(сделал|создавал|делал|подготовил)\b", re.I),
    re.compile(r"^продолжение\s+следует\b", re.I),
    re.compile(r"^спасибо\s+за\s+просмотр\b", re.I),
    re.compile(r"^подпишитесь\s+на\s+канал\b", re.I),
    re.compile(r"^(thank\s+you|thanks)\s+for\s+watching\b", re.I),
    re.compile(r"^subtitles?\s+by\b", re.I),
    re.compile(r"^please\s+subscribe\b", re.I),
    re.compile(r"^amara\.org\b", re.I),
)
_NON_VOCAL_LINE = re.compile(
    r"^[\s\[(]*(music|applause|silence|instrumental|noise|музыка|аплодисменты|тишина|без\s+слов)[\s\])]*$",
    re.I,
)


class Transcriber(Protocol):
    model_name: str

    def transcribe(self, audio_path: Path, language: str | None = None) -> "TranscriptResult":
        ...


class TranscriptionError(Exception):
    """Технический сбой распознавания (модель/зависимость/аудио)."""


@dataclass(frozen=True)
class TranscriptResult:
    text: str
    language: str | None = None
    language_probability: float | None = None
    is_instrumental: bool = False


def clean_transcript(text: str) -> str:
    """Убрать пустые строки, повторы подряд и типовые галлюцинации Whisper."""
    lines: list[tuple[str, str]] = []
    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        if not line:
            continue
        if _NON_VOCAL_LINE.match(line):
            continue
        if any(pattern.search(line) for pattern in _HALLUCINATIONS):
            continue
        key = re.sub(r"\W+", "", line.casefold(), flags=re.UNICODE)
        if not key:
            continue
        if lines and lines[-1][1] == key:
            continue  # Whisper любит дублировать одну и ту же фразу подряд
        lines.append((line, key))
    return "\n".join(line for line, _ in lines).strip()


class FasterWhisperTranscriber:
    """Обёртка над faster_whisper.WhisperModel с ленивой загрузкой модели."""

    def __init__(
        self,
        model_name: str = DEFAULT_WHISPER_MODEL,
        *,
        device: str = "cuda",
        compute_type: str = "float16",
        model_dir: str | None = None,
        language: str | None = None,
        beam_size: int = DEFAULT_BEAM_SIZE,
        vad_filter: bool = False,
        fallback_cpu: bool = True,
    ) -> None:
        self.model_name = model_name
        self._device = device
        self._compute_type = compute_type
        self._model_dir = model_dir
        self._language = language or None
        self._beam_size = beam_size
        self._vad_filter = vad_filter
        self._fallback_cpu = fallback_cpu
        self._model: Any = None
        self._lock = threading.Lock()

    def _load_model(self) -> Any:
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:  # pragma: no cover - зависит от окружения pod
                raise TranscriptionError(
                    "faster-whisper не установлен: установите requirements-whisper.txt"
                ) from exc
            try:
                self._model = WhisperModel(
                    self.model_name,
                    device=self._device,
                    compute_type=self._compute_type,
                    download_root=self._model_dir,
                )
            except Exception as exc:  # noqa: BLE001 - превращаем в понятную ошибку
                raise TranscriptionError(f"Не удалось загрузить модель Whisper: {exc}") from exc
            return self._model

    def _drop_model(self) -> None:
        with self._lock:
            self._model = None

    def _run(self, audio_path: Path, language: str | None) -> TranscriptResult:
        model = self._load_model()
        segments, info = model.transcribe(
            str(audio_path),
            language=language,
            beam_size=self._beam_size,
            vad_filter=self._vad_filter,
            condition_on_previous_text=False,
            temperature=list(DEFAULT_TEMPERATURES),
            word_timestamps=False,
        )
        kept: list[str] = []
        for segment in segments:
            text = (getattr(segment, "text", "") or "").strip()
            if not text:
                continue
            no_speech = float(getattr(segment, "no_speech_prob", 0.0) or 0.0)
            logprob = float(getattr(segment, "avg_logprob", 0.0) or 0.0)
            # Очень неуверенные сегменты обычно шум/музыка, а не вокал.
            if no_speech >= 0.85 and logprob <= -1.2:
                continue
            kept.append(text)

        text = clean_transcript("\n".join(kept))
        detected = getattr(info, "language", None)
        probability = getattr(info, "language_probability", None)
        return TranscriptResult(
            text=text,
            language=str(detected) if detected else None,
            language_probability=float(probability) if probability is not None else None,
            is_instrumental=not text,
        )

    def transcribe(self, audio_path: Path, language: str | None = None) -> TranscriptResult:
        hint = language or self._language
        try:
            return self._run(audio_path, hint)
        except TranscriptionError:
            raise
        except Exception as exc:  # noqa: BLE001 - сюда попадает OOM/ошибка CUDA
            if self._device != "cpu" and self._fallback_cpu:
                LOGGER.warning("Whisper на %s недоступен (%s), пробуем CPU/int8", self._device, exc)
                self._drop_model()
                self._device = "cpu"
                self._compute_type = "int8"
                try:
                    return self._run(audio_path, hint)
                except Exception as cpu_exc:  # noqa: BLE001
                    raise TranscriptionError(
                        f"Whisper не смог обработать аудио: {cpu_exc}"
                    ) from cpu_exc
            raise TranscriptionError(f"Whisper не смог обработать аудио: {exc}") from exc
