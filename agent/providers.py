"""Внедряемые зависимости. Сеть здесь не используется, пока их не вызовут."""

from __future__ import annotations

import os
from functools import lru_cache

from pydantic_ai.models import Model

from yandex_music_download import AudioDownloadError

from .outputs import AudioRef

GEMINI_DEFAULT_MODEL = "gemini-3.5-flash-lite"
GEMINI_MAX_OUTPUT_TOKENS = 1024


@lru_cache(maxsize=1)
def _anonymous_client():
    from yandex_music import Client

    return Client()


def default_search(query: str):
    from yandex_music_search import search_yandex

    return search_yandex(query, client=_anonymous_client())


def default_resolve_audio(track_id: str, *, duration_ms: int | None = None) -> AudioRef:
    raise AudioDownloadError(
        "Подготовка WAV и публикация audio_id ещё не реализованы: "
        "MP3 в staging не имеет публичного audio_id."
    )


def _build_gemini_model(*, api_key: str, model_name: str) -> Model:
    from pydantic_ai.models.google import GoogleModel
    from pydantic_ai.providers.google import GoogleProvider

    provider = GoogleProvider(api_key=api_key)
    return GoogleModel(
        model_name,
        provider=provider,
        settings={"max_tokens": GEMINI_MAX_OUTPUT_TOKENS},
    )


def select_model(model: Model | None = None) -> Model | None:
    """Точка внедрения модели: явная модель важнее env, без env модель не выбирается."""
    if model is not None:
        return model

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model_name = os.getenv("GEMINI_MODEL", "").strip()
    if not api_key or not model_name:
        return None

    return _build_gemini_model(api_key=api_key, model_name=model_name)
