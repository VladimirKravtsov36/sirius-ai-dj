"""Связка скачивания MP3 с подготовкой проверенного WAV."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from agent.outputs import AudioRef
from audio_prepare import AudioPrepareError, prepare_audio
from yandex_music_download import AudioDownloadError, download_track

PREPARE_FAILURE_MESSAGE = (
    "Не удалось подготовить WAV из скачанного файла. Попробуйте другую запись."
)

DownloadFn = Callable[..., Path]
PrepareFn = Callable[..., tuple[str, Path, int]]


class AudioResolver:
    """Скачать запись и вернуть AudioRef только после публикации готового WAV.

    Параметры WAV и папки задаются при создании; вызов резолвера принимает
    ``track_id`` и необязательную ожидаемую длительность исходного трека.
    """

    def __init__(
        self,
        *,
        client: Any,
        cache_dir: Path,
        output_dir: Path,
        sample_rate: int,
        channels: int,
        max_duration_ms: int | None = None,
        download: DownloadFn | None = None,
        prepare: PrepareFn | None = None,
    ) -> None:
        self._client = client
        self._cache_dir = Path(cache_dir)
        self._output_dir = Path(output_dir)
        self._sample_rate = sample_rate
        self._channels = channels
        self._max_duration_ms = max_duration_ms
        self._download = download or download_track
        self._prepare = prepare or prepare_audio

    def __call__(self, track_id: str, *, duration_ms: int | None = None) -> AudioRef:
        """Подготовить WAV для track_id; ошибки скачивания не подменяются."""
        source = self._download(
            track_id,
            client=self._client,
            output_dir=self._cache_dir,
            expected_duration_ms=duration_ms,
        )

        try:
            audio_id, _wav_path, wav_duration_ms = self._prepare(
                source,
                output_dir=self._output_dir,
                sample_rate=self._sample_rate,
                channels=self._channels,
                max_duration_ms=self._max_duration_ms,
            )
        except AudioPrepareError as error:
            raise AudioDownloadError(PREPARE_FAILURE_MESSAGE) from error

        return AudioRef(
            audio_id=audio_id,
            duration_ms=wav_duration_ms,
            track_id=track_id,
        )
