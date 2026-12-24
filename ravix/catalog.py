"""Яндекс Музыка как источник каталога ravix: поиск и импорт записей.

Импорт: `download_track` (полный MP3) → `prepare_audio` (WAV 48 кГц) →
`check_wav` (тишина/обрыв — понятная ошибка, пункт 3.3 плана Гоши) →
Storage: audio.wav + metadata.json + lyrics.txt (Яндекс). Если текста в
каталоге нет, сервер сам получает его через Whisper → LLM и кладёт в
lyrics.asr.txt — пользователь в цепочке не участвует.

ID записей Яндекса содержат двоеточие (``12345:678``), а Storage принимает
только [A-Za-z0-9._-]; маппинг в ``ya-12345-678`` детерминированный, поэтому
повторный выбор той же записи скачивание не повторяет.
"""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from agent.outputs import AudioRef
from agent.providers import fetch_catalog_lyrics
from audio_prepare import prepare_audio
from yandex_music_download import AudioDownloadError, AudioUnavailableError, download_track
from yandex_music_search import TrackMatch, search_yandex

from .storage.files import Storage
from .wavcheck import WavCheckError, check_wav

SAMPLE_RATE = 48_000
CHANNELS = 2


def local_track_id(track_id: str) -> str:
    """``12345:678`` → ``ya-12345-678``: ID каталога без двоеточий."""
    return "ya-" + track_id.replace(":", "-")


class Catalog:
    """Поиск и импорт записей Яндекс Музыки в каталог ravix (Storage)."""

    def __init__(self, storage: Storage, *, token: str | None = None,
                 client: Any = None) -> None:
        self._storage = storage
        self._token = token if token is not None else os.getenv("YANDEX_MUSIC_TOKEN", "").strip()
        self._client: Any = client  # инъекция для тестов; иначе ленивая инициализация

    def _ensure_client(self) -> Any:
        """Клиент Яндекс Музыки; без токена — понятная ошибка (создаём лениво)."""
        if self._client is None:
            if not self._token:
                raise AudioDownloadError(
                    "Для поиска и скачивания нужен токен Яндекс Музыки "
                    "(YANDEX_MUSIC_TOKEN).")
            from yandex_music import Client

            client = Client(self._token)
            client.init(timeout=20)
            self._client = client
        return self._client

    def search(self, query: str) -> list[TrackMatch]:
        """До пяти релизов в порядке выдачи Яндекса (пункт 3.1)."""
        return search_yandex(query, client=self._ensure_client())

    def import_track(self, track_id: str, *, duration_ms: int | None = None) -> AudioRef:
        """Скачать запись и опубликовать в каталоге; вернуть AudioRef каталога.

        audio_id совпадает с ID трека в Storage — так EditPlan ядра агента
        (source_id = audio_id резолвера) попадает в CoverPlan и Storage.
        Сбой скачивания или тихая запись поднимают AudioUnavailableError:
        агент предложит выбрать другую версию той же песни.
        """
        local_id = local_track_id(track_id)
        existing = self._storage.get_track(local_id)
        if existing is not None:
            return AudioRef(audio_id=local_id, duration_ms=duration_ms, track_id=local_id)

        client = self._ensure_client()
        with TemporaryDirectory(prefix="ravix-import-") as work:
            work_dir = Path(work)
            mp3 = download_track(track_id, client=client, output_dir=work_dir,
                                 expected_duration_ms=duration_ms)
            _, wav_path, actual_ms = prepare_audio(
                mp3, output_dir=work_dir, sample_rate=SAMPLE_RATE, channels=CHANNELS)
            wav_bytes = wav_path.read_bytes()
            try:
                check_wav(wav_bytes)
            except WavCheckError as error:
                raise AudioUnavailableError(
                    f"У этой записи нет звука ({error.reason}) — попробуйте "
                    "другую версию той же песни.") from None
            self._storage.save_track(local_id, wav_bytes, self._metadata(client, track_id, actual_ms))
            self._save_lyrics(client, local_id, track_id)
        return AudioRef(audio_id=local_id, duration_ms=actual_ms, track_id=local_id)

    def _metadata(self, client: Any, track_id: str, actual_ms: int) -> dict[str, Any]:
        """Метаданные для каталога; сбой запроса не отменяет импорт."""
        info: dict[str, Any] = {"source": "yandex", "source_track_id": track_id,
                                "duration_ms": actual_ms}
        try:
            tracks = client.tracks([track_id], timeout=10)
            track = next((item for item in tracks or () if item.track_id == track_id), None)
            if track is not None:
                info["title"] = track.title or "Без названия"
                info["artists"] = list(track.artists_name())
                if track.version:
                    info["version"] = track.version
                if track.albums and track.albums[0].title:
                    info["release"] = track.albums[0].title
        except Exception:  # noqa: BLE001 - метаданные не критичны для генерации
            pass
        return info

    def _save_lyrics(self, client: Any, local_id: str, track_id: str) -> None:
        """Текст песни — в lyrics.txt рядом с треком; нет текста — нет файла."""
        try:
            lyrics = fetch_catalog_lyrics(client, track_id)
        except Exception:  # noqa: BLE001 - нет текста → сервер распознает через Whisper
            return
        if lyrics:
            self._storage.save_lyrics(local_id, lyrics)


__all__ = ["Catalog", "local_track_id"]
