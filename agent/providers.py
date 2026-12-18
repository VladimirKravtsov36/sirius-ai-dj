"""Внедряемые зависимости. Сеть здесь не используется, пока их не вызовут."""

from __future__ import annotations

import os
from functools import lru_cache

from pydantic_ai.models import Model

from yandex_music_download import AudioDownloadError

from .outputs import AudioRef

GROQ_BASE_URL = "https://api.groq.com/openai/v1"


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


def _build_groq_model(*, api_key: str, model_name: str) -> Model:
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    provider = OpenAIProvider(base_url=GROQ_BASE_URL, api_key=api_key)
    return OpenAIChatModel(model_name, provider=provider)


def select_model(model: Model | None = None) -> Model | None:
    """Точка внедрения модели: явная модель важнее env, без env модель не выбирается."""
    if model is not None:
        return model

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    model_name = os.getenv("GROQ_MODEL", "").strip()
    if not api_key or not model_name:
        return None

    return _build_groq_model(api_key=api_key, model_name=model_name)
