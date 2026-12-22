"""One writer. Snapshots never replace the previous chat on the mounted volume."""
import hashlib
import json
import re
import shutil
import time
from pathlib import Path


def checked(value):
    if not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError("Invalid local ID")
    return value


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class Storage:
    def __init__(self, root: Path):
        self.root = root

    def _chat(self, sid, chat_id):
        return self.root / "sessions" / checked(sid) / checked(chat_id)

    def chats(self):
        for path in (self.root / "sessions").glob("*/*"):
            if path.is_dir() and all(re.fullmatch("[a-f0-9]{32}", p) for p in path.parts[-2:]):
                yield path.parent.name, path.name

    def save_chat(self, sid, chat_id, chat):
        path = self._chat(sid, chat_id)
        write_json(path / f"{time.time_ns():020d}.json", {"version": 1, "chat": chat})
        # Keep a fallback snapshot even when the most recent write is incomplete.
        for old in sorted(path.glob("*.json"))[:-4]:
            old.unlink(missing_ok=True)

    def load_chat(self, sid, chat_id):
        for path in sorted(self._chat(sid, chat_id).glob("*.json"), reverse=True):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data["version"] == 1 and isinstance(data["chat"]["events"], list):
                    return data["chat"]
            except (ValueError, KeyError, TypeError, FileNotFoundError):
                continue
        return None

    def _track(self, track_id):
        digest = hashlib.sha256(track_id.encode()).hexdigest()
        return self.root / "tracks" / digest

    def get_track(self, track_id):
        path = self._track(track_id)
        try:
            meta = json.loads((path / "metadata.json").read_text())
            audio = path / "audio.wav"
            if audio.stat().st_size == meta["bytes"] and meta["track_id"] == track_id:
                return audio
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            pass
        return None

    def save_track(self, track, source):
        path = self._track(track["track_id"])
        path.mkdir(parents=True, exist_ok=True)
        audio = path / "audio.wav"
        shutil.copyfile(source, audio)
        write_json(path / "metadata.json", {**track, "bytes": source.stat().st_size})
        return audio

    def get_lyrics(self, track_id, sid=None):
        path = self._track(track_id) / (f"{checked(sid)}.txt" if sid else "lyrics.txt")
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def save_lyrics(self, track_id, text, sid=None):
        path = self._track(track_id)
        path.mkdir(parents=True, exist_ok=True)
        (path / (f"{checked(sid)}.txt" if sid else "lyrics.txt")).write_text(text, encoding="utf-8")

    def get_generation(self, job_id):
        return self.root / "generations" / checked(job_id) / "audio.wav"

    def save_generation(self, job, audio=None):
        path = self.get_generation(job["job_id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        if audio is not None:
            path.write_bytes(audio)
        write_json(path.parent / "recipe.json", job)

