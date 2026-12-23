"""Импорт записей Яндекс Музыки в каталог ravix: сеть и FFmpeg подменены."""

from __future__ import annotations

import io
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ravix.catalog as catalog_module  # noqa: E402
from ravix.catalog import Catalog, local_track_id  # noqa: E402
from ravix.storage.files import Storage  # noqa: E402
from yandex_music_download import AudioDownloadError, AudioUnavailableError  # noqa: E402
from yandex_music_search import TrackMatch  # noqa: E402


def wav_bytes(amplitude: int, seconds: float = 2.0, rate: int = 48_000) -> bytes:
    """WAV в памяти: синус или тишина для check_wav."""
    import array
    import math

    mono = array.array("h", (
        int(amplitude * math.sin(2 * math.pi * 220 * i / rate))
        for i in range(int(seconds * rate))
    ))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(mono.tobytes())
    return buffer.getvalue()


class FakeTrack:
    track_id = "12345:678"
    title = "Знаешь ли ты"
    version = None

    def artists_name(self):
        return ["МакSим"]

    albums = [type("Album", (), {"title": "Альбом"})()]


class FakeClient:
    def tracks(self, ids, timeout=10):
        return [FakeTrack()]


@pytest.fixture()
def storage(tmp_path: Path) -> Storage:
    return Storage(tmp_path / "data")


@pytest.fixture()
def downloads(monkeypatch):
    """Подменный download_track: пишет MP3-заглушку, считает вызовы."""
    calls: list[str] = []

    def fake_download(track_id, *, client, output_dir, expected_duration_ms=None):
        calls.append(track_id)
        path = Path(output_dir) / "track.mp3"
        path.write_bytes(b"mp3")
        return path

    monkeypatch.setattr(catalog_module, "download_track", fake_download)
    return calls


@pytest.fixture()
def prepare(monkeypatch):
    """Подменный prepare_audio: кладёт заданный WAV, возвращает путь и длительность."""
    holder: dict = {"wav": wav_bytes(12000)}

    def fake_prepare(source, *, output_dir, sample_rate, channels):
        path = Path(output_dir) / "out.wav"
        path.write_bytes(holder["wav"])
        return "aid", path, 6000

    monkeypatch.setattr(catalog_module, "prepare_audio", fake_prepare)
    return holder


def test_local_track_id_mapping():
    assert local_track_id("12345:678") == "ya-12345-678"
    assert local_track_id("35120907:987654") == local_track_id("35120907:987654")


def test_import_saves_track_lyrics_and_metadata(storage, downloads, prepare, monkeypatch):
    monkeypatch.setattr(catalog_module, "fetch_catalog_lyrics",
                        lambda client, track_id: "Знаешь ли ты, ночью долгой")
    catalog = Catalog(storage, client=FakeClient())

    ref = catalog.import_track("12345:678", duration_ms=210_000)

    assert ref.audio_id == "ya-12345-678"
    assert ref.track_id == "ya-12345-678"
    track = storage.get_track("ya-12345-678")
    assert track is not None and track.audio_path.is_file()
    assert track.metadata["title"] == "Знаешь ли ты"
    assert track.metadata["artists"] == ["МакSим"]
    assert track.metadata["duration_ms"] == 6000
    assert storage.get_lyrics("ya-12345-678") == "Знаешь ли ты, ночью долгой"
    assert downloads == ["12345:678"]


def test_reimport_reuses_catalog_without_download(storage, downloads, prepare):
    catalog = Catalog(storage, client=FakeClient())
    catalog.import_track("12345:678")
    ref = catalog.import_track("12345:678")

    assert downloads == ["12345:678"]  # второй раз скачки нет
    assert ref.audio_id == "ya-12345-678"


def test_silent_record_is_unavailable(storage, downloads, prepare, monkeypatch):
    prepare["wav"] = wav_bytes(0)  # тишина: пункт 3.3 плана Гоши
    catalog = Catalog(storage, client=FakeClient())

    with pytest.raises(AudioUnavailableError) as raised:
        catalog.import_track("12345:678")
    assert "звук" in str(raised.value)
    assert storage.get_track("ya-12345-678") is None


def test_search_returns_matches_and_uses_client(storage, monkeypatch):
    seen: dict = {}

    def fake_search(query, *, client):
        seen["query"], seen["client"] = query, client
        return [TrackMatch("9:8", "67", None, ("Gazan",), "Релиз", 200_000)]

    monkeypatch.setattr(catalog_module, "search_yandex", fake_search)
    client = FakeClient()
    catalog = Catalog(storage, client=client)

    matches = catalog.search("Gazan 67")
    assert matches[0].track_id == "9:8"
    assert seen == {"query": "Gazan 67", "client": client}


def test_without_token_raises_readable_error(storage, downloads, prepare):
    catalog = Catalog(storage, token="")

    with pytest.raises(AudioDownloadError) as raised:
        catalog.import_track("12345:678")
    assert "токен" in str(raised.value)
