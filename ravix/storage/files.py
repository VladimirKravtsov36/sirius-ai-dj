"""Storage на Global Volume: снимки чатов (JSON), треки и генерации (блок 01 доски).

Интерфейс ровно восемь функций: load_chat / save_chat / get_track / save_track /
get_lyrics / save_lyrics / get_generation / save_generation. Один процесс FastAPI
пишет новые снимки из памяти; после перезапуска читается последний целый JSON.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

KEEP_SNAPSHOTS = 5  # сколько последних снимков чата храним

_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(8)}"


def _check_id(value: str, what: str) -> str:
    if not _SAFE_ID.fullmatch(value):
        raise ValueError(f"Некорректный {what}: {value!r}")
    return value


@dataclass(frozen=True)
class TrackFiles:
    """Файлы трека: аудио, метаданные и путь к тексту (если есть)."""

    track_id: str
    audio_path: Path
    metadata: dict[str, Any]
    lyrics_path: Path | None


class Storage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        (self.root / "sessions").mkdir(parents=True, exist_ok=True)
        (self.root / "tracks").mkdir(parents=True, exist_ok=True)
        (self.root / "generations").mkdir(parents=True, exist_ok=True)

    # --- chats ------------------------------------------------------------
    def _chat_dir(self, sid: str, chat_id: str) -> Path:
        _check_id(sid, "sid")
        _check_id(chat_id, "chat_id")
        return self.root / "sessions" / sid / chat_id

    def save_chat(self, sid: str, chat_id: str, state: dict[str, Any]) -> None:
        """Новый снимок чата; старые сверх KEEP_SNAPSHOTS удаляются."""
        chat_dir = self._chat_dir(sid, chat_id)
        chat_dir.mkdir(parents=True, exist_ok=True)
        seq = 0
        for name in chat_dir.glob("*.json"):
            try:
                seq = max(seq, int(name.stem))
            except ValueError:
                continue
        target = chat_dir / f"{seq + 1:05d}.json"
        _atomic_write_json(target, state)
        keep = {target.name} | {f"{n:05d}.json" for n in range(seq + 2 - KEEP_SNAPSHOTS, seq + 1)}
        for name in chat_dir.glob("*.json"):
            if name.name not in keep:
                name.unlink(missing_ok=True)

    def load_chat(self, sid: str, chat_id: str) -> dict[str, Any] | None:
        """Последний целый снимок; битые файлы пропускаются."""
        chat_dir = self._chat_dir(sid, chat_id)
        if not chat_dir.is_dir():
            return None
        snapshots = sorted(chat_dir.glob("*.json"), reverse=True)
        for path in snapshots:
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(state, dict):
                return state
        return None

    def list_chats(self, sid: str) -> list[dict[str, Any]]:
        """[{id, title, updated}] по времени обновления, свежие сверху."""
        base = self.root / "sessions" / sid
        if not base.is_dir():
            return []
        chats = []
        for chat_dir in base.iterdir():
            if not chat_dir.is_dir():
                continue
            state = self.load_chat(sid, chat_dir.name)
            if state:
                chats.append({"id": state.get("id", chat_dir.name),
                              "title": state.get("title", "Новый чат"),
                              "updated": state.get("updated", 0)})
        chats.sort(key=lambda row: row["updated"], reverse=True)
        return chats

    # --- tracks -----------------------------------------------------------
    def _track_dir(self, track_id: str) -> Path:
        _check_id(track_id, "track_id")
        return self.root / "tracks" / track_id

    def save_track(
        self, track_id: str, wav_bytes: bytes, metadata: dict[str, Any]
    ) -> None:
        track_dir = self._track_dir(track_id)
        track_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write_bytes(track_dir / "audio.wav", wav_bytes)
        _atomic_write_json(track_dir / "metadata.json", metadata)

    def get_track(self, track_id: str) -> TrackFiles | None:
        track_dir = self._track_dir(track_id)
        audio = track_dir / "audio.wav"
        meta_path = track_dir / "metadata.json"
        if not audio.is_file() or not meta_path.is_file():
            return None
        try:
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        lyrics = track_dir / "lyrics.txt"
        return TrackFiles(track_id, audio, metadata, lyrics if lyrics.is_file() else None)

    def save_lyrics(self, track_id: str, text: str) -> None:
        """Текст каталога (Яндекс Музыки) — `lyrics.txt`."""
        _atomic_write_bytes(self._track_dir(track_id) / "lyrics.txt", text.encode("utf-8"))

    def save_asr_lyrics(
        self, track_id: str, text: str, raw_text: str, metadata: dict[str, Any]
    ) -> None:
        """Текст, полученный автоматически: Whisper → LLM.

        Исправленный текст читается генерацией (`lyrics.asr.txt`), сырой и
        метаданные остаются рядом для отладки и прозрачности.
        """
        track_dir = self._track_dir(track_id)
        _atomic_write_bytes(track_dir / "lyrics.asr.txt", text.encode("utf-8"))
        _atomic_write_bytes(track_dir / "lyrics.asr.raw.txt", raw_text.encode("utf-8"))
        _atomic_write_json(track_dir / "lyrics.asr.json", metadata)

    def get_asr_lyrics_metadata(self, track_id: str) -> dict[str, Any] | None:
        path = self._track_dir(track_id) / "lyrics.asr.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def get_lyrics(self, track_id: str) -> str | None:
        """Исходный текст песни: сначала Яндекс, затем автоматический Whisper.

        Пользовательские файлы `lyrics-{sid}.txt` из старой схемы needs_input
        намеренно игнорируются: пользователь не участвует в получении текста.
        """
        track_dir = self._track_dir(track_id)
        for name in ("lyrics.txt", "lyrics.asr.txt"):
            path = track_dir / name
            if path.is_file():
                text = path.read_text(encoding="utf-8").strip()
                if text:
                    return text
        return None

    # --- generations ------------------------------------------------------
    def _generation_dir(self, generation_id: str) -> Path:
        _check_id(generation_id, "generation_id")
        return self.root / "generations" / generation_id

    def save_generation(self, generation_id: str, recipe: dict[str, Any]) -> None:
        """recipe.json со статусом, ролями, промптом и параметрами."""
        _atomic_write_json(self._generation_dir(generation_id) / "recipe.json", recipe)

    def attach_generation_audio(self, generation_id: str, wav_bytes: bytes) -> None:
        """audio.wav добавляется после проверки WAV."""
        _atomic_write_bytes(self._generation_dir(generation_id) / "audio.wav", wav_bytes)

    def get_generation(self, generation_id: str) -> dict[str, Any] | None:
        gen_dir = self._generation_dir(generation_id)
        recipe_path = gen_dir / "recipe.json"
        if not recipe_path.is_file():
            return None
        try:
            recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        audio = gen_dir / "audio.wav"
        return {**recipe, "audio_path": str(audio) if audio.is_file() else None}

    def list_running_recipes(self) -> list[dict[str, Any]]:
        """recipe.json всех генераций со статусом running — для восстановления."""
        running: list[dict[str, Any]] = []
        for gen_dir in (self.root / "generations").iterdir():
            recipe_path = gen_dir / "recipe.json"
            if not gen_dir.is_dir() or not recipe_path.is_file():
                continue
            try:
                recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(recipe, dict) and recipe.get("status") == "running":
                running.append(recipe)
        return running


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp-{os.getpid()}-{secrets.token_hex(4)}")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _atomic_write_json(path: Path, state: dict[str, Any]) -> None:
    _atomic_write_bytes(path, json.dumps(state, ensure_ascii=False, indent=1).encode("utf-8"))
