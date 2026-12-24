"""Запрос в ACE-Step 1.5 Turbo (только ``cover``) и разбор ответа без сети.

Формат повторяет раздел 0.1 ``docs/ACE_STEP_REQUEST_FORMAT.md``:
обязательный ``lyrics`` из Яндекс Музыки, английский ``caption`` до 512
знаков, ``vocal_language``, целая длительность, WAV исходника и, для
``restyle_by_reference``, WAV образца вторым ``input_audio``.
"""

from __future__ import annotations

import base64
import binascii
import io
import logging
import math
import os
import re
import secrets
import sys
import tempfile
from array import array
from collections.abc import Callable
from dataclasses import dataclass
from operator import mul
from pathlib import Path
from typing import Any

from .outputs import CAPTION_LIMIT, EditPlan, Operation

LOGGER = logging.getLogger(__name__)

DEFAULT_TIMEOUT_S = 600.0
DEFAULT_SAMPLE_RATE = 44_100
STRENGTH_WITHOUT_REFERENCE = 0.45
STRENGTH_WITH_REFERENCE = 0.3
RELYRICS_STRENGTH = 0.7  # замена слов: cover-nofsq держит музыку source
MIN_SILENCE_RMS = 1e-4
DURATION_TOLERANCE_S = 2.0

_TIMESTAMP_LINE = re.compile(r"^\s*\[\d{1,3}:\d{2}(?:[.,]\d+)?\]\s*")
_LANGUAGE = re.compile(r"[a-z]{2}")

PostFn = Callable[..., Any]


def clean_lyrics(text: str | None) -> str | None:
    """Убрать метки времени в начале строк и пустые строки; пустой текст → None."""
    if not text:
        return None
    lines = []
    for line in text.splitlines():
        line = _TIMESTAMP_LINE.sub("", line).rstrip()
        if line.strip():
            lines.append(line)
    cleaned = "\n".join(lines).strip()
    return cleaned or None


def normalize_language(value: str | None, lyrics: str) -> str:
    """ISO 639-1 из ответа модели; запасной вариант — по алфавиту текста."""
    if value:
        code = value.strip().lower().replace("_", "-").split("-")[0]
        if _LANGUAGE.fullmatch(code):
            return code
    return "ru" if re.search(r"[А-Яа-яЁё]", lyrics) else "en"


class AceStepError(Exception):
    """Ошибка ACE-Step с сообщением для пользователя; сырой ответ — в ``upstream``."""

    kind = "failed"

    def __init__(self, message: str, *, upstream: str | None = None) -> None:
        super().__init__(message)
        self.upstream = upstream


class AceStepConfigError(AceStepError):
    kind = "config"


class AceStepBusy(AceStepError):
    kind = "busy"

    def __init__(self, upstream: str | None = None) -> None:
        super().__init__("Подождите, идёт другая правка.", upstream=upstream)


class AceStepLoading(AceStepError):
    kind = "loading"

    def __init__(self, upstream: str | None = None) -> None:
        super().__init__("Нейросеть ещё запускается, подождите полминуты.", upstream=upstream)


class AceStepTooLong(AceStepError):
    kind = "too_long"

    def __init__(self, upstream: str | None = None) -> None:
        super().__init__("Правка заняла слишком много времени.", upstream=upstream)


class AceStepFailed(AceStepError):
    kind = "failed"


class AceStepResponseError(AceStepError):
    kind = "response"


class CoverAudioError(AceStepError):
    kind = "invalid_audio"


def map_error(status_code: int, upstream: str | None = None) -> AceStepError:
    """Коды раздела 4.5; текст ACE-Step остаётся только в журнале."""
    if status_code == 401:
        return AceStepConfigError(
            "ACE-Step отклонил ключ сервера. Проверьте настройки ACE-Step.", upstream=upstream
        )
    if status_code == 429:
        return AceStepBusy(upstream)
    if status_code == 503:
        return AceStepLoading(upstream)
    if status_code == 504:
        return AceStepTooLong(upstream)
    if status_code == 400:
        return AceStepFailed("Не удалось изменить песню: неверные параметры.", upstream=upstream)
    return AceStepFailed("Не удалось изменить песню. Попробуйте другую правку.", upstream=upstream)


def _audio_part(wav: bytes) -> dict[str, Any]:
    return {
        "type": "input_audio",
        "input_audio": {
            "data": base64.b64encode(wav).decode("ascii"),
            "format": "wav",
        },
    }


def build_cover_request(
    plan: EditPlan,
    source_wav: bytes,
    reference_wav: bytes | None = None,
) -> dict[str, Any]:
    """Собрать ровно то тело запроса, что описано в разделе 0.1."""
    if not (isinstance(plan.operation, Operation) and plan.operation.is_cover):
        raise ValueError("ACE-Step принимает только cover-план (restyle/relyrics).")
    if plan.operation is not Operation.RELYRICS_BY_TEXT:
        if not plan.caption or len(plan.caption) > CAPTION_LIMIT:
            raise ValueError(f"caption обязателен и не длиннее {CAPTION_LIMIT} знаков.")
    if not plan.vocal_language:
        raise ValueError("vocal_language обязателен.")
    if plan.duration_s is None or plan.duration_s <= 0:
        raise ValueError("duration_s должен быть положительным целым.")
    if not source_wav:
        raise ValueError("Нужен WAV исходной песни.")
    if plan.operation is Operation.RESTYLE_BY_REFERENCE and not reference_wav:
        raise ValueError("restyle_by_reference требует WAV образца.")
    if plan.operation in (Operation.RESTYLE_BY_TEXT, Operation.RELYRICS_BY_TEXT) \
            and reference_wav is not None:
        raise ValueError(f"{plan.operation.value} не передаёт образец.")
    if plan.operation is Operation.RELYRICS_BY_TEXT and not (plan.lyrics or "").strip():
        raise ValueError("relyrics_by_text требует новый текст песни.")

    audio_parts = [_audio_part(source_wav)]
    if reference_wav is not None:
        audio_parts.append(_audio_part(reference_wav))
    return _cover_request(plan, audio_parts)


def preview_cover_request(plan: EditPlan) -> dict[str, Any]:
    """Тело запроса с обозначениями WAV для предпросмотра."""
    audio_ids = [plan.source_id]
    if plan.reference_id is not None:
        audio_ids.append(plan.reference_id)
    return _cover_request(plan, [
        {"type": "input_audio", "input_audio": {"data": f"<WAV: {audio_id}>", "format": "wav"}}
        for audio_id in audio_ids
    ])


def _cover_request(plan: EditPlan, audio_parts: list[dict[str, Any]]) -> dict[str, Any]:
    lyrics = clean_lyrics(plan.lyrics)
    if plan.operation is Operation.RELYRICS_BY_TEXT:
        # Замена только слов: cover-nofsq, музыка source не меняется.
        content = [{"type": "text", "text": f"<prompt>{plan.caption or ''}</prompt>"}, *audio_parts]
        request: dict[str, Any] = {
            "task_type": "cover-nofsq",
            "audio_cover_strength": RELYRICS_STRENGTH,
        }
    else:
        content = [{"type": "text", "text": f"<prompt>{plan.caption}</prompt>"}, *audio_parts]
        request: dict[str, Any] = {
            "task_type": "cover",
            "audio_cover_strength": (
                STRENGTH_WITH_REFERENCE if len(audio_parts) == 2 else STRENGTH_WITHOUT_REFERENCE
            ),
        }
    request.update({
        "batch_size": 1,
        "seed": 42,
        "use_cot_caption": False,
        "use_cot_language": False,
        "audio_config": {
            "duration": plan.duration_s,
            "vocal_language": plan.vocal_language,
            "format": "wav",
        },
        "messages": [{"role": "user", "content": content}],
    })
    if lyrics is not None:
        request["lyrics"] = lyrics
    return request


def decode_audio_response(payload: Any) -> bytes:
    """Достать WAV из data-URL в ``choices[0].message.audio[0].audio_url.url``."""
    try:
        url = payload["choices"][0]["message"]["audio"][0]["audio_url"]["url"]
    except (KeyError, IndexError, TypeError):
        raise AceStepResponseError("ACE-Step вернул ответ без аудио.") from None
    if not isinstance(url, str) or not url:
        raise AceStepResponseError("ACE-Step вернул пустую ссылку на аудио.")
    header, separator, encoded = url.partition(",")
    if not separator or "base64" not in header.lower():
        raise AceStepResponseError("ACE-Step вернул аудио не в формате base64.")
    try:
        data = base64.b64decode("".join(encoded.split()), validate=True)
    except (binascii.Error, ValueError):
        raise AceStepResponseError("ACE-Step вернул повреждённое base64-аудио.") from None
    if not data:
        raise AceStepResponseError("ACE-Step вернул пустое аудио.")
    return data


@dataclass(frozen=True)
class CoverAudio:
    data: bytes
    duration_ms: int
    sample_rate: int
    channels: int
    bits: int


def _parse_wav(data: bytes) -> tuple[tuple[int, int, int, int], bytes]:
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise CoverAudioError("Ответ ACE-Step не является WAV.")
    offset = 12
    fmt: tuple[int, int, int, int] | None = None
    pcm: bytes | None = None
    while offset + 8 <= len(data):
        chunk_id = data[offset:offset + 4]
        size = int.from_bytes(data[offset + 4:offset + 8], "little")
        start = offset + 8
        end = start + size
        if end > len(data):
            raise CoverAudioError("WAV обрывается: длина блока больше файла.")
        if chunk_id == b"fmt ":
            if size < 16:
                raise CoverAudioError("В WAV повреждён заголовок формата.")
            audio_format, channels, sample_rate, _byte_rate, _block_align, bits = (
                int.from_bytes(data[start:start + 2], "little"),
                int.from_bytes(data[start + 2:start + 4], "little"),
                int.from_bytes(data[start + 4:start + 8], "little"),
                int.from_bytes(data[start + 8:start + 12], "little"),
                int.from_bytes(data[start + 12:start + 14], "little"),
                int.from_bytes(data[start + 14:start + 16], "little"),
            )
            fmt = (audio_format, channels, sample_rate, bits)
        elif chunk_id == b"data" and pcm is None:
            pcm = data[start:end]
        offset = end + (size & 1)
    if fmt is None or pcm is None:
        raise CoverAudioError("В WAV не хватает заголовка формата или аудиоданных.")
    return fmt, pcm


def _check_samples(audio_format: int, bits: int, pcm: bytes) -> None:
    """Проверить тишину и NaN/Inf по всему файлу."""
    if audio_format == 3:
        code = "f" if bits == 32 else "d"
        values = array(code)
        values.frombytes(pcm)
        if sys.byteorder == "big":
            values.byteswap()
        for value in values:
            if not math.isfinite(value):
                raise CoverAudioError("В аудио ACE-Step обнаружены NaN/Inf.")
        if not len(values):
            raise CoverAudioError("В WAV нет отсчётов.")
        rms = math.sqrt(sum(map(mul, values, values)) / len(values))
        if rms < MIN_SILENCE_RMS:
            raise CoverAudioError("ACE-Step вернул тишину вместо песни.")
        return

    if not len(pcm):
        raise CoverAudioError("В WAV нет отсчётов.")
    if bits == 8:
        values = array("B", pcm)
        rms = math.sqrt(sum((value - 128) ** 2 for value in values) / len(values)) / 128
    elif bits == 16:
        values = array("h")
        values.frombytes(pcm)
        if sys.byteorder == "big":
            values.byteswap()
        rms = math.sqrt(sum(map(mul, values, values)) / len(values)) / 32768
    elif bits == 24:
        count = len(pcm) // 3
        total = 0
        for index in range(0, len(pcm), 3):
            value = int.from_bytes(pcm[index:index + 3], "little", signed=True)
            total += value * value
        rms = math.sqrt(total / count) / 8_388_608
    elif bits == 32:
        values = array("i")
        values.frombytes(pcm)
        if sys.byteorder == "big":
            values.byteswap()
        rms = math.sqrt(sum(map(mul, values, values)) / len(values)) / 2_147_483_648
    else:
        raise CoverAudioError("WAV ACE-Step содержит неподдерживаемую разрядность.")
    if rms < MIN_SILENCE_RMS:
        raise CoverAudioError("ACE-Step вернул тишину вместо песни.")


def validate_cover_audio(
    data: bytes,
    *,
    expected_duration_s: int | None = None,
    expected_sample_rate: int | None = None,
    duration_tolerance_s: float = DURATION_TOLERANCE_S,
) -> CoverAudio:
    """Проверить WAV ответа: формат, частоту, длину, тишину и NaN/Inf."""
    (audio_format, channels, sample_rate, bits), pcm = _parse_wav(data)
    if audio_format not in {1, 3}:
        raise CoverAudioError("WAV ACE-Step не PCM и не IEEE float.")
    if channels <= 0 or sample_rate <= 0:
        raise CoverAudioError("В WAV неверные число каналов или частота дискретизации.")
    if expected_sample_rate is not None and sample_rate != expected_sample_rate:
        raise CoverAudioError(
            f"Частота WAV {sample_rate} Гц не совпадает с ожидаемой {expected_sample_rate} Гц."
        )
    if audio_format == 3 and bits not in {32, 64}:
        raise CoverAudioError("IEEE float WAV должен быть 32 или 64 бит.")
    if audio_format == 1 and bits not in {8, 16, 24, 32}:
        raise CoverAudioError("PCM WAV содержит неподдерживаемую разрядность.")
    frame_bytes = channels * bits // 8
    if frame_bytes <= 0 or len(pcm) % frame_bytes:
        raise CoverAudioError("WAV обрывается на неполном кадре.")
    frames = len(pcm) // frame_bytes
    if frames <= 0:
        raise CoverAudioError("В WAV нет кадров.")
    duration_s = frames / sample_rate
    if expected_duration_s is not None and abs(duration_s - expected_duration_s) > duration_tolerance_s:
        raise CoverAudioError(
            f"Длительность ответа {duration_s:.1f} с отличается от ожидаемой {expected_duration_s} с."
        )
    _check_samples(audio_format, bits, pcm)
    return CoverAudio(
        data=data,
        duration_ms=round(frames * 1000 / sample_rate),
        sample_rate=sample_rate,
        channels=channels,
        bits=bits,
    )


@dataclass(frozen=True)
class AceStepConfig:
    base_url: str
    api_key: str | None = None
    timeout_s: float = DEFAULT_TIMEOUT_S

    @classmethod
    def from_env(cls) -> AceStepConfig:
        """Адрес, ключ и таймаут — только из переменных окружения."""
        base_url = os.getenv("ACESTEP_BASE_URL", "").strip()
        if not base_url:
            raise AceStepConfigError("Не задан адрес ACE-Step (ACESTEP_BASE_URL).")
        api_key = os.getenv("ACESTEP_API_KEY", "").strip() or None
        raw_timeout = os.getenv("ACESTEP_TIMEOUT_S", "").strip()
        try:
            timeout = float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT_S
        except ValueError:
            raise AceStepConfigError("ACESTEP_TIMEOUT_S должен быть числом секунд.") from None
        if timeout <= 0:
            raise AceStepConfigError("ACESTEP_TIMEOUT_S должен быть положительным.")
        return cls(base_url=base_url.rstrip("/"), api_key=api_key, timeout_s=timeout)


def http_post(url: str, *, json: Any, headers: dict[str, str], timeout: float) -> Any:
    import httpx

    return httpx.post(url, json=json, headers=headers, timeout=timeout)


def _response_text(response: Any) -> str:
    text = getattr(response, "text", "")
    return text if isinstance(text, str) else str(text)


class AceStepClient:
    """Собрать cover-запрос, отправить его внедрённым ``post`` и проверить ответ."""

    def __init__(
        self,
        *,
        post: PostFn,
        config: AceStepConfig,
        expected_sample_rate: int | None = DEFAULT_SAMPLE_RATE,
        logger: logging.Logger = LOGGER,
    ) -> None:
        self._post = post
        self._config = config
        self._expected_sample_rate = expected_sample_rate
        self._logger = logger

    @classmethod
    def from_env(
        cls,
        *,
        post: PostFn | None = None,
        expected_sample_rate: int | None = DEFAULT_SAMPLE_RATE,
        logger: logging.Logger = LOGGER,
    ) -> AceStepClient:
        return cls(
            post=post or http_post,
            config=AceStepConfig.from_env(),
            expected_sample_rate=expected_sample_rate,
            logger=logger,
        )

    def cover(
        self,
        plan: EditPlan,
        source_wav: bytes,
        reference_wav: bytes | None = None,
    ) -> CoverAudio:
        request = build_cover_request(plan, source_wav, reference_wav)
        headers = {"Content-Type": "application/json"}
        if self._config.api_key:
            headers["Authorization"] = f"Bearer {self._config.api_key}"
        url = f"{self._config.base_url}/v1/chat/completions"
        try:
            response = self._post(url, json=request, headers=headers, timeout=self._config.timeout_s)
        except AceStepError:
            raise
        except Exception:
            self._logger.warning("ACE-Step недоступен по сети.")
            raise AceStepError("Не удалось связаться с ACE-Step. Попробуйте позже.") from None
        status = int(getattr(response, "status_code", 0) or 0)
        if status != 200:
            upstream = _response_text(response)
            self._logger.warning("ACE-Step вернул HTTP %s: %s", status, upstream[:500])
            raise map_error(status, upstream)
        try:
            payload = response.json()
        except Exception:
            self._logger.warning("ACE-Step вернул не-JSON ответ.")
            raise AceStepResponseError("ACE-Step вернул ответ в неверном формате.") from None
        wav = decode_audio_response(payload)
        return validate_cover_audio(
            wav,
            expected_duration_s=plan.duration_s,
            expected_sample_rate=self._expected_sample_rate,
        )


def publish_cover(data: bytes, *, output_dir: Path) -> tuple[str, Path, int]:
    """Проверить WAV и атомарно опубликовать его как ``{audio_id}.wav``."""
    audio = validate_cover_audio(data)
    output_dir = Path(output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise AceStepError("Не удалось подготовить папку для результата правки.") from error
    audio_id = secrets.token_hex(16)
    final_path = output_dir / f"{audio_id}.wav"
    temporary_path: Path | None = None
    published = False
    try:
        descriptor, name = tempfile.mkstemp(prefix=f".{audio_id}-", suffix=".wav", dir=output_dir)
        os.close(descriptor)
        temporary_path = Path(name)
        temporary_path.write_bytes(data)
        os.replace(temporary_path, final_path)
        published = True
    except OSError as error:
        raise AceStepError("Не удалось сохранить результат правки.") from error
    finally:
        if not published and temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
    return audio_id, final_path, audio.duration_ms
