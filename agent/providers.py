"""Внедряемые зависимости. Сеть здесь не используется, пока их не вызовут."""

from __future__ import annotations

from functools import lru_cache

from pydantic_ai.models import Model

from yandex_music_download import AudioDownloadError

from .outputs import AudioRef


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


def select_model(model: Model | None = None) -> Model | None:
    """Точка внедрения модели; тесты передают FunctionModel."""
    return model
