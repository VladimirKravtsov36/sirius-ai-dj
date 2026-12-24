"""Подготовить кэш Whisper для RAVIX без выделения видеопамяти."""

from pathlib import Path

from ravix.main import Settings


def main() -> None:
    settings = Settings.from_env()
    if not settings.lyrics_fallback:
        return

    from faster_whisper.utils import download_model

    model = settings.whisper_model
    path = Path(model)
    if not path.is_dir():
        print(f"Downloading Whisper: {model}", flush=True)
        path = Path(download_model(model, cache_dir=settings.whisper_model_dir or None))
    # При недоступности сети download_model может вернуть неполный старый кэш.
    for name in ("model.bin", "config.json", "tokenizer.json"):
        file = path / name
        if not file.is_file() or not file.stat().st_size:
            raise SystemExit(f"Whisper model incomplete: {file}")
    print(f"Whisper ready: {path}")


if __name__ == "__main__":
    main()
