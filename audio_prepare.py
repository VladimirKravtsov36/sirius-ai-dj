"""Подготовка проверенного WAV из локального аудиофайла через FFmpeg."""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

FFMPEG_TIMEOUT_SECONDS = 120
SAMPLE_WIDTH_BYTES = 2  # PCM 16 бит — рабочий формат прототипа.


class AudioPrepareError(Exception):
    """Ошибка подготовки WAV с понятной причиной для пользователя."""


class FFmpegUnavailableError(AudioPrepareError):
    """FFmpeg не найден или не запускается."""


class AudioDecodeError(AudioPrepareError):
    """Исходный файл отсутствует, повреждён или не декодируется целиком."""


class AudioDurationLimitError(AudioPrepareError):
    """Длительность файла превышает переданный лимит."""


def _validate_settings(sample_rate: int, channels: int, max_duration_ms: int | None) -> None:
    if isinstance(sample_rate, bool) or not isinstance(sample_rate, int) or sample_rate <= 0:
        raise ValueError("sample_rate должен быть положительным целым числом.")
    if isinstance(channels, bool) or not isinstance(channels, int) or channels <= 0:
        raise ValueError("channels должен быть положительным целым числом.")
    if max_duration_ms is not None and (
        isinstance(max_duration_ms, bool)
        or not isinstance(max_duration_ms, int)
        or max_duration_ms <= 0
    ):
        raise ValueError("max_duration_ms должен быть положительным целым числом или None.")


def _decode_to_wav(
    source: Path,
    temporary_path: Path,
    *,
    ffmpeg: str,
    sample_rate: int,
    channels: int,
    max_duration_ms: int | None = None,
) -> None:
    command = [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-v",
        "error",
        "-xerror",
        "-nostats",
        "-protocol_whitelist", "file",
        "-format_whitelist", "wav,mp3,ogg,mov,flac,aac,matroska,webm,aiff,asf",
        "-i",
        str(source),
        *(["-t", str(max_duration_ms / 1000 + 1)] if max_duration_ms else []),
        "-map",
        "0:a:0",
        "-vn",
        "-sn",
        "-dn",
        "-map_metadata",
        "-1",
        "-ac",
        str(channels),
        "-ar",
        str(sample_rate),
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        "-y",
        str(temporary_path),
    ]
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=FFMPEG_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as error:
        raise AudioPrepareError(
            f"Декодирование аудио заняло больше {FFMPEG_TIMEOUT_SECONDS} секунд."
        ) from error
    except OSError as error:
        raise FFmpegUnavailableError(
            "Не удалось запустить FFmpeg. Проверьте, что он установлен и доступен в PATH."
        ) from error

    if result.returncode != 0:
        raise AudioDecodeError(
            "Не удалось декодировать исходный аудиофайл целиком. "
            "Проверьте, что файл не повреждён и содержит поддерживаемое аудио."
        )


def _validate_wav(path: Path, *, sample_rate: int, channels: int) -> int:
    """Проверить заголовок, параметры, число кадров и чтение файла целиком."""
    try:
        with path.open("rb") as stream:
            header = stream.read(12)
        if len(header) != 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
            raise AudioDecodeError("FFmpeg создал файл с неверным заголовком WAV.")

        with wave.open(str(path), "rb") as wav:
            if wav.getcomptype() != "NONE":
                raise AudioDecodeError("WAV не содержит PCM-данные без сжатия.")
            if wav.getsampwidth() != SAMPLE_WIDTH_BYTES:
                raise AudioDecodeError("WAV создан не в 16-битном формате.")
            if wav.getnchannels() != channels or wav.getframerate() != sample_rate:
                raise AudioDecodeError("Параметры WAV не совпадают с запрошенными.")

            frames = wav.getnframes()
            if frames <= 0:
                raise AudioDecodeError("В декодированном аудио нет кадров.")

            bytes_per_frame = channels * SAMPLE_WIDTH_BYTES
            block_frames = max(1, 64 * 1024 // bytes_per_frame)
            remaining = frames
            while remaining:
                chunk_frames = min(block_frames, remaining)
                data = wav.readframes(chunk_frames)
                if len(data) != chunk_frames * bytes_per_frame:
                    raise AudioDecodeError("WAV повреждён или обрывается при чтении целиком.")
                remaining -= chunk_frames
            if wav.tell() != frames:
                raise AudioDecodeError("Число прочитанных кадров WAV не совпадает с заголовком.")
            if wav.readframes(1):
                raise AudioDecodeError("В WAV обнаружены лишние кадры за пределами заголовка.")
        return frames
    except (wave.Error, EOFError) as error:
        raise AudioDecodeError("Не удалось прочитать WAV после декодирования.") from error
    except OSError as error:
        raise AudioPrepareError("Не удалось прочитать временный WAV для проверки.") from error


def prepare_audio(
    source: Path,
    *,
    output_dir: Path,
    sample_rate: int,
    channels: int,
    max_duration_ms: int | None = None,
) -> tuple[str, Path, int]:
    """Декодировать локальный файл в проверенный WAV и атомарно опубликовать его.

    Возвращает непрозрачный ``audio_id``, путь к опубликованному WAV и фактическую
    длительность в миллисекундах, вычисленную по декодированным кадрам.
    """
    _validate_settings(sample_rate, channels, max_duration_ms)

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FFmpegUnavailableError("Для подготовки WAV нужен FFmpeg. Добавьте его в PATH.")

    source = Path(source)
    output_dir = Path(output_dir)
    if not source.is_file():
        raise AudioDecodeError("Исходный аудиофайл не найден или не является файлом.")

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise AudioPrepareError(
            "Не удалось подготовить папку для готового WAV. Проверьте доступ к папке."
        ) from error

    # ID генерируется модулем и не зависит от имени исходного файла.
    audio_id = secrets.token_hex(16)
    final_path = output_dir / f"{audio_id}.wav"
    temporary_path: Path | None = None
    published = False
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{audio_id}-", suffix=".wav", dir=output_dir
        )
        os.close(descriptor)
        temporary_path = Path(temporary_name)

        _decode_to_wav(
            source,
            temporary_path,
            ffmpeg=ffmpeg,
            max_duration_ms=max_duration_ms,
            sample_rate=sample_rate,
            channels=channels,
        )
        frames = _validate_wav(temporary_path, sample_rate=sample_rate, channels=channels)

        duration_ms = round(frames * 1000 / sample_rate)
        if max_duration_ms is not None and frames * 1000 > max_duration_ms * sample_rate:
            raise AudioDurationLimitError(
                f"Длительность аудио {duration_ms} мс превышает допустимый предел "
                f"{max_duration_ms} мс. Аудио не обрезано."
            )

        os.replace(temporary_path, final_path)
        published = True
        return audio_id, final_path, duration_ms
    except OSError as error:
        raise AudioPrepareError(
            "Не удалось записать WAV. Проверьте доступ к папке и свободное место."
        ) from error
    finally:
        if not published and temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
