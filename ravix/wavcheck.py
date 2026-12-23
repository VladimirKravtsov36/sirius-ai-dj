"""Проверка WAV до публикации (задача 4, блок 06 §03): заголовок, длительность, тишина.

Только стандартная библиотека. Ожидаем 16-битный PCM от конвейера (WAV 48 кГц),
но любая частота/каналы читаются через модуль `wave`.
"""

from __future__ import annotations

import io
import wave
from dataclasses import dataclass

MIN_PEAK_16BIT = 40  # ~0.1% полной шкалы: ниже — считаем запись тишиной


class WavCheckError(Exception):
    """WAV не прошёл проверку; `reason` — короткий код для recipe.json."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True)
class WavInfo:
    duration_s: float
    sample_rate: int
    channels: int


def check_wav(data: bytes, *, min_duration_s: float = 1.0) -> WavInfo:
    if len(data) <= 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise WavCheckError("not_wav", "Нет RIFF/WAVE заголовка")
    try:
        with wave.open(io.BytesIO(data)) as wav:
            channels = wav.getnchannels()
            sampwidth = wav.getsampwidth()
            rate = wav.getframerate()
            frames = wav.getnframes()
            raw = wav.readframes(frames)
    except wave.Error as exc:
        raise WavCheckError("not_wav", f"Файл не читается: {exc}") from exc
    if frames <= 0:
        raise WavCheckError("empty", "Нет сэмплов")
    duration = frames / rate if rate else 0.0
    if duration < min_duration_s:
        raise WavCheckError("too_short", f"Длительность {duration:.2f} c < {min_duration_s} c")
    _check_sound(raw, sampwidth)
    return WavInfo(duration_s=round(duration, 3), sample_rate=rate, channels=channels)


def _check_sound(raw: bytes, sampwidth: int) -> None:
    """Обрыв/тишина/числовые ошибки: запись должна иметь различимый сигнал."""
    if sampwidth == 2:
        import array

        samples = array.array("h")
        samples.frombytes(raw[: len(raw) // 2 * 2])
        peak = max((abs(v) for v in samples), default=0)
    else:
        peak = max(raw) if raw else 0
    if peak < MIN_PEAK_16BIT:
        raise WavCheckError("silence", f"Пиковая амплитуда {peak} — тишина или обрыв")
