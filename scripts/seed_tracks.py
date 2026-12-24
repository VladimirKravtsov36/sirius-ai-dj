"""Сеялка тестовых треков вместо каталога Яндекс Музыки (стык с Аней).

Кладёт в {data_root}/tracks/{id}/: audio.wav (синус/аккорды), metadata.json,
опционально lyrics.txt. Трек без текста проверяет автоматический fallback:
Whisper → LLM → ACE-Step.

Примеры:
  python scripts/seed_tracks.py --data-root /workspace/ravix
  python scripts/seed_tracks.py --data-root ./local-data --seed-preset demo
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ravix.storage.files import Storage  # noqa: E402

RATE = 48_000
SECONDS = 6.0

# id фиксированные — StubAgent-команды в чате получаются воспроизводимыми
PRESET_TRACKS = [
    {"id": "trk-src-ru", "title": "Знаешь ли ты (тест)", "artists": ["Демо"],
     "language": "ru", "lyrics": "Знаешь ли ты, ночью долгой\nНе гаснет свет в окне.",
     "duration_ms": 6000},
    {"id": "trk-ref-jazz", "title": "Jazz Demo Loop", "artists": ["Demo Trio"],
     "language": "en", "lyrics": None, "duration_ms": 6000},
    {"id": "trk-no-lyrics", "title": "Instrumental Source", "artists": ["Demo"],
     "language": "en", "lyrics": None, "duration_ms": 6000},
]


def make_wav(seconds: float = SECONDS, rate: int = RATE, seed: int = 1) -> bytes:
    """Простой мелодичный синус, чтобы WAV проходил проверку звука."""
    import array

    total = int(seconds * rate)
    mono = array.array("h")
    for i in range(total):
        t = i / rate
        freq = 220 + 110 * (seed % 3)  # немного разной высоты у разных треков
        value = int(12000 * math.sin(2 * math.pi * freq * t)
                    + 6000 * math.sin(2 * math.pi * freq * 2 * t))
        mono.append(max(-32767, min(32767, value)))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        stereo = array.array("h")
        for value in mono:
            stereo.extend((value, value))
        wav.writeframes(stereo.tobytes())
    return buffer.getvalue()


def seed(storage: Storage, tracks: list[dict]) -> list[str]:
    seeded: list[str] = []
    for spec in tracks:
        wav = make_wav(seed=len(spec["id"]))
        storage.save_track(spec["id"], wav, spec)
        if spec.get("lyrics"):
            storage.save_lyrics(spec["id"], spec["lyrics"])
        seeded.append(spec["id"])
    return seeded


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", default="/workspace/ravix")
    parser.add_argument("--seed-preset", choices=["demo"], default="demo")
    args = parser.parse_args()
    storage = Storage(args.data_root)
    ids = seed(storage, PRESET_TRACKS)
    print(json.dumps({"seeded": ids, "data_root": args.data_root}, ensure_ascii=False))


if __name__ == "__main__":
    main()
