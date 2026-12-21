"""Проверка и подготовка WAV для аудиофайла, загруженного пользователем."""

from __future__ import annotations

import os
import subprocess
import tempfile
import uuid
import wave
from dataclasses import dataclass
from pathlib import Path

from audio_prepare import FFMPEG_TIMEOUT_SECONDS, SAMPLE_WIDTH_BYTES

SAMPLE_RATE = 44_100
CHANNELS = 2


class UploadRejectedError(Exception):
    """Загрузка отклонена; сообщение можно показать пользователю."""


@dataclass
class UploadedAudio:
    audio_id: str      # 16 hex characters from uuid4().hex
    title: str         # file name without folder and without extension
    duration_ms: int   # measured from the decoded WAV, integer
    path: Path         # final WAV file inside out_dir


def _title_from_filename(filename: str) -> str:
    """Взять только имя файла без папок и расширения."""
    leaf = filename.replace("\\", "/").rsplit("/", 1)[-1]
    title = Path(leaf).stem.strip()
    return title or "Аудио"


def _convert_to_wav(source: Path, target: Path, *, ffmpeg: str, max_duration_ms: int) -> None:
    command = [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-v",
        "error",
        "-xerror",
        "-nostats",
        "-protocol_whitelist",
        "file",
        "-format_whitelist",
        "wav,mp3,ogg,flac,aac,mov,matroska,webm,aiff,asf,amr,ape,wv,ac3,eac3",
        "-i",
        str(source),
        # Decode a short margin beyond the limit so oversized files are rejected.
        "-t",
        f"{(max_duration_ms + 100) / 1000:.3f}",
        "-map",
        "0:a:0",
        "-vn",
        "-sn",
        "-dn",
        "-map_metadata",
        "-1",
        "-ac",
        str(CHANNELS),
        "-ar",
        str(SAMPLE_RATE),
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        "-y",
        str(target),
    ]
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=FFMPEG_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as error:
        raise UploadRejectedError("Обработка аудио заняла больше двух минут.") from error
    except OSError as error:
        raise UploadRejectedError("Не удалось запустить FFmpeg для проверки аудио.") from error

    if result.returncode != 0:
        raise UploadRejectedError("Не удалось декодировать аудиофайл. Загрузите другой файл.")


def _wav_duration_ms(path: Path) -> int:
    try:
        with wave.open(str(path), "rb") as wav:
            if (
                wav.getcomptype() != "NONE"
                or wav.getsampwidth() != SAMPLE_WIDTH_BYTES
                or wav.getframerate() != SAMPLE_RATE
                or wav.getnchannels() != CHANNELS
            ):
                raise UploadRejectedError("Не удалось подготовить WAV нужного формата.")
            frames = wav.getnframes()
            framerate = wav.getframerate()

            bytes_per_frame = CHANNELS * SAMPLE_WIDTH_BYTES
            block_frames = max(1, 64 * 1024 // bytes_per_frame)
            remaining = frames
            while remaining:
                chunk_frames = min(block_frames, remaining)
                data = wav.readframes(chunk_frames)
                if len(data) != chunk_frames * bytes_per_frame:
                    raise UploadRejectedError("Не удалось прочитать подготовленный WAV.")
                remaining -= chunk_frames
            if wav.tell() != frames or wav.readframes(1):
                raise UploadRejectedError("Не удалось прочитать подготовленный WAV.")
    except (wave.Error, EOFError, OSError) as error:
        raise UploadRejectedError("Не удалось прочитать подготовленный WAV.") from error

    return frames * 1000 // framerate


def ingest_upload(
    data: bytes,
    filename: str,
    *,
    out_dir: Path,
    ffmpeg: str = "ffmpeg",
    max_bytes: int = 100_000_000,
    max_duration_ms: int = 900_000,
) -> UploadedAudio:
    """Проверить загруженный файл целиком и опубликовать его как WAV."""
    if not data:
        raise UploadRejectedError("Файл пустой.")
    if len(data) > max_bytes:
        raise UploadRejectedError("Файл слишком большой.")

    title = _title_from_filename(filename)
    out_dir = Path(out_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise UploadRejectedError("Не удалось подготовить папку для загрузки.") from error

    audio_id = uuid.uuid4().hex[:16]
    final_path = out_dir / f"{audio_id}.wav"
    input_path: Path | None = None
    output_path: Path | None = None
    try:
        input_fd, input_name = tempfile.mkstemp(prefix=".upload-", suffix=".src", dir=out_dir)
        os.close(input_fd)
        input_path = Path(input_name)
        input_path.write_bytes(data)

        output_fd, output_name = tempfile.mkstemp(prefix=".upload-", suffix=".wav", dir=out_dir)
        os.close(output_fd)
        output_path = Path(output_name)

        _convert_to_wav(input_path, output_path, ffmpeg=ffmpeg, max_duration_ms=max_duration_ms)
        duration_ms = _wav_duration_ms(output_path)
        if duration_ms == 0:
            raise UploadRejectedError("В аудиофайле нет звука.")
        if duration_ms > max_duration_ms:
            raise UploadRejectedError("Аудиофайл слишком длинный.")

        os.replace(output_path, final_path)
        return UploadedAudio(
            audio_id=audio_id,
            title=title,
            duration_ms=duration_ms,
            path=final_path,
        )
    except OSError as error:
        raise UploadRejectedError("Не удалось сохранить аудиофайл на сервере.") from error
    finally:
        for temporary in (input_path, output_path):
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
