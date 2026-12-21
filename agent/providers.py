"""Внедряемые зависимости. Сеть здесь не используется, пока их не вызовут."""

from __future__ import annotations

import os
from functools import lru_cache

from pydantic_ai.models import Model

from yandex_music_download import AudioDownloadError

from .outputs import AudioRef

GEMINI_DEFAULT_MODEL = "gemini-3.5-flash-lite"
GEMINI_MAX_OUTPUT_TOKENS = 1024
ZAI_BASE_URL = "https://api.z.ai/api/paas/v4/"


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


def _build_zai_model(*, api_key: str, model_name: str, base_url: str) -> Model:
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.profiles.openai import OpenAIModelProfile
    from pydantic_ai.providers.openai import OpenAIProvider

    return OpenAIChatModel(
        model_name,
        provider=OpenAIProvider(api_key=api_key, base_url=base_url),
        profile=OpenAIModelProfile(
            openai_supports_strict_tool_definition=False,
            openai_supports_tool_choice_required=False,
        ),
    )


def select_model(
    model: Model | None = None,
    *,
    provider: str = "gemini",
    model_name: str | None = None,
) -> Model | None:
    """Точка внедрения модели: явная модель важнее env, без env модель не выбирается."""
    if model is not None:
        return model

    if provider not in {"gemini", "zai"}:
        raise ValueError(f"Unknown model provider: {provider}")
    env_prefix = provider.upper()
    api_key = os.getenv(f"{env_prefix}_API_KEY", "").strip()
    model_name = (model_name or os.getenv(f"{env_prefix}_MODEL", "")).strip()
    if not api_key or not model_name:
        return None

    if provider == "zai":
        base_url = os.getenv("ZAI_BASE_URL", "").strip() or ZAI_BASE_URL
        return _build_zai_model(api_key=api_key, model_name=model_name, base_url=base_url)
    return _build_gemini_model(api_key=api_key, model_name=model_name)
