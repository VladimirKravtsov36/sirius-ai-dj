"""Внедряемые зависимости. Сеть здесь не используется, пока их не вызовут."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from pydantic_ai.models import Model

from yandex_music_download import AudioDownloadError

from .outputs import AudioRef

GEMINI_DEFAULT_MODEL = "gemini-3.5-flash-lite"
GEMINI_MAX_OUTPUT_TOKENS = 1024
ZAI_BASE_URL = "https://api.z.ai/api/paas/v4/"
ORCAROUTER_BASE_URL = "https://api.orcarouter.ai/v1"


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


_lyrics_client_cache: tuple[str, Any] | None = None


def _lyrics_client() -> Any | None:
    """Клиент Яндекс Музыки для текста песни; без токена текста нет."""
    global _lyrics_client_cache
    token = os.getenv("YANDEX_MUSIC_TOKEN", "").strip()
    if not token:
        return None
    if _lyrics_client_cache is not None and _lyrics_client_cache[0] == token:
        return _lyrics_client_cache[1]
    from yandex_music import Client

    client = Client(token)
    client.init(timeout=20)
    _lyrics_client_cache = (token, client)
    return client


def default_lyrics(track_id: str) -> str | None:
    """Текст песни из Яндекс Музыки; None для загрузок, при сбое и без текста."""
    if not track_id or track_id.startswith("upload:"):
        return None
    try:
        client = _lyrics_client()
        if client is None:
            return None
        return fetch_catalog_lyrics(client, track_id)
    except Exception:
        return None


def fetch_catalog_lyrics(client: Any, track_id: str) -> str | None:
    """Искать текст по ID записи и по ID трека без суффикса релиза."""
    from .acestep import clean_lyrics

    bare_id = track_id.partition(":")[0]
    candidates = (track_id, bare_id) if bare_id.isdecimal() and bare_id != track_id else (track_id,)
    for candidate in candidates:
        try:
            info = client.tracks_lyrics(candidate)
            lyrics = clean_lyrics(info.fetch_lyrics() if info else None)
        except Exception:
            continue
        if lyrics:
            return lyrics
    return None


def _build_gemini_model(*, api_key: str, model_name: str, http_client=None) -> Model:
    import httpx
    from google.genai import errors as google_errors
    from pydantic_ai.exceptions import ModelHTTPError
    from pydantic_ai.models.google import GoogleModel
    from pydantic_ai.providers.google import GoogleProvider

    class SafeGoogleModel(GoogleModel):
        """Приводит ошибки Google SDK к ModelHTTPError без тела ответа."""

        async def request(self, messages, model_settings, model_request_parameters):
            try:
                return await super().request(messages, model_settings, model_request_parameters)
            except ModelHTTPError as error:
                raise ModelHTTPError(error.status_code, self.model_name, {}) from None
            except google_errors.APIError as error:
                status = int(getattr(error, "code", 0) or 0)
                if not 100 <= status <= 599:
                    status = 500
                raise ModelHTTPError(status, self.model_name, {}) from None
            except httpx.TransportError:
                raise ModelHTTPError(503, self.model_name, {}) from None

    provider = GoogleProvider(api_key=api_key, http_client=http_client)
    return SafeGoogleModel(
        model_name,
        provider=provider,
        settings={"max_tokens": GEMINI_MAX_OUTPUT_TOKENS},
    )


def _build_openai_compatible_model(*, api_key: str, model_name: str, base_url: str) -> Model:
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

    if provider not in {"gemini", "zai", "orcarouter"}:
        raise ValueError(f"Unknown model provider: {provider}")
    env_prefix = provider.upper()
    api_key = os.getenv(f"{env_prefix}_API_KEY", "").strip()
    model_name = (model_name or os.getenv(f"{env_prefix}_MODEL", "")).strip()
    if not api_key or not model_name:
        return None

    if provider == "zai":
        base_url = os.getenv("ZAI_BASE_URL", "").strip() or ZAI_BASE_URL
        return _build_openai_compatible_model(api_key=api_key, model_name=model_name, base_url=base_url)
    if provider == "orcarouter":
        base_url = os.getenv("ORCAROUTER_BASE_URL", "").strip() or ORCAROUTER_BASE_URL
        return _build_openai_compatible_model(api_key=api_key, model_name=model_name, base_url=base_url)
    return _build_gemini_model(api_key=api_key, model_name=model_name)
