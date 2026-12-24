"""Подготовка личной записи или перехода между двумя вложениями чата."""

from pathlib import Path
from tempfile import TemporaryDirectory

from starlette.datastructures import UploadFile

from audio_mix import mix_tracks
from audio_prepare import AudioPrepareError, prepare_audio

FILE_LIMIT = 40 * 1024 * 1024
MAX_DURATION_MS = 10 * 60_000


def prepare_attachments(files: list[UploadFile]) -> tuple[bytes, int]:
    with TemporaryDirectory(prefix="ravix-upload-") as directory:
        root = Path(directory)
        tracks = []
        for index, file in enumerate(files):
            source = root / f"input-{index}"
            with source.open("wb") as target:
                while chunk := file.file.read(1024 * 1024):
                    target.write(chunk)
            _, path, duration = prepare_audio(
                source, output_dir=root, sample_rate=44100, channels=2,
                max_duration_ms=MAX_DURATION_MS,
            )
            tracks.append(path)
        if len(tracks) == 2:
            result = mix_tracks(*tracks, output_dir=root, max_duration_ms=2 * MAX_DURATION_MS)
            path, duration = result.path, result.duration_ms
        if not duration:
            raise AudioPrepareError("Запись пустая.")
        return path.read_bytes(), duration
