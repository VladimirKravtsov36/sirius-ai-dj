"""Storage: снимки чатов, треки, слова, генерации (блок 01 доски)."""

from __future__ import annotations

import json

from tests.helpers import make_wav

from ravix.storage.files import Storage


def test_chat_snapshot_roundtrip(tmp_path):
    storage = Storage(tmp_path / "data")
    storage.save_chat("sid1", "chat1", {"id": "chat1", "title": "Т", "updated": 1})
    storage.save_chat("sid1", "chat1", {"id": "chat1", "title": "Т", "updated": 2})
    state = storage.load_chat("sid1", "chat1")
    assert state["updated"] == 2  # последний снимок
    assert storage.load_chat("sid1", "missing") is None
    assert storage.load_chat("other", "chat1") is None  # изоляция сессий


def test_corrupt_snapshot_is_skipped(tmp_path):
    storage = Storage(tmp_path / "data")
    chat_dir = tmp_path / "data" / "sessions" / "sid" / "chat"
    chat_dir.mkdir(parents=True)
    (chat_dir / "00001.json").write_text("{битый json", encoding="utf-8")
    storage.save_chat("sid", "chat", {"id": "chat", "updated": 5})
    assert storage.load_chat("sid", "chat")["updated"] == 5


def test_snapshot_pruning(tmp_path):
    from ravix.storage.files import KEEP_SNAPSHOTS

    storage = Storage(tmp_path / "data")
    for n in range(10):
        storage.save_chat("sid", "chat", {"n": n})
    files = sorted((tmp_path / "data" / "sessions" / "sid" / "chat").glob("*.json"))
    assert len(files) == KEEP_SNAPSHOTS
    assert storage.load_chat("sid", "chat")["n"] == 9


def test_track_and_lyrics(tmp_path):
    storage = Storage(tmp_path / "data")
    storage.save_track("trk-1", make_wav(), {"title": "Demo", "language": "en"})
    track = storage.get_track("trk-1")
    assert track is not None and track.lyrics_path is None
    assert storage.get_track("missing") is None

    storage.save_lyrics("trk-1", "слова каталога")
    assert storage.get_lyrics("trk-1") == "слова каталога"
    # Старый пользовательский файл из needs_input игнорируется: пользователь
    # больше не участвует в получении исходного текста.
    (tmp_path / "data" / "tracks" / "trk-1" / "lyrics-sid9.txt").write_text(
        "текст пользователя", encoding="utf-8")
    assert storage.get_lyrics("trk-1") == "слова каталога"


def test_asr_lyrics_fallback_and_priority(tmp_path):
    storage = Storage(tmp_path / "data")
    storage.save_track("trk-1", make_wav(), {"title": "Demo", "language": "en"})
    storage.save_asr_lyrics("trk-1", "ASR corrected", "ASR raw",
                            {"source": "whisper+llm", "model": "test"})
    assert storage.get_lyrics("trk-1") == "ASR corrected"
    assert (tmp_path / "data" / "tracks" / "trk-1" / "lyrics.asr.raw.txt"
            ).read_text(encoding="utf-8") == "ASR raw"
    assert storage.get_asr_lyrics_metadata("trk-1")["model"] == "test"
    # Текст Яндекса всегда приоритетнее автоматического.
    storage.save_lyrics("trk-1", "слова каталога")
    assert storage.get_lyrics("trk-1") == "слова каталога"


def test_generation_lifecycle(tmp_path):
    storage = Storage(tmp_path / "data")
    recipe = {"job_id": "job1", "status": "running"}
    storage.save_generation("job1", recipe)
    assert storage.get_generation("job1")["audio_path"] is None
    assert storage.list_running_recipes() == [recipe]

    storage.attach_generation_audio("job1", make_wav())
    storage.save_generation("job1", {**recipe, "status": "done"})
    row = storage.get_generation("job1")
    assert row["status"] == "done" and row["audio_path"]
    assert storage.list_running_recipes() == []


def test_invalid_ids_rejected(tmp_path):
    storage = Storage(tmp_path / "data")
    for bad in ["../escape", "a/b", "", "x" * 200]:
        try:
            storage.get_track(bad)
        except ValueError:
            continue
        raise AssertionError(f"ID {bad!r} должен был отклониться")


def test_list_chats_sorted_by_updated(tmp_path):
    storage = Storage(tmp_path / "data")
    storage.save_chat("sid", "a", {"id": "a", "title": "A", "updated": 10})
    storage.save_chat("sid", "b", {"id": "b", "title": "B", "updated": 20})
    rows = storage.list_chats("sid")
    assert [r["id"] for r in rows] == ["b", "a"]
    assert json.dumps(rows)  # сериализуемо для API
