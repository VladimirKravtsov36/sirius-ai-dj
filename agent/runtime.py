"""Цепочка моделей и настройки для сервера ravix и проверочных скриптов.

Логика перенесена из server/app.py при интеграции (сам server/app.py на ветку
не переезжает): выбор моделей по ключам в окружении нужен и адаптеру LlmAgent
(ravix/agent/llm.py), и scripts/check_models.py.
"""

from __future__ import annotations

import os

from pydantic_ai.models import Model

from .openrouter import AUTO_OPENROUTER_MODELS, select_openrouter_model
from .providers import GEMINI_DEFAULT_MODEL, select_model

MODEL_TIMEOUT_S = 60.0


def model_chain() -> list[Model]:
    """Модели из ключей в окружении: OpenRouter (авто-список), затем Gemini."""
    models: list[Model] = []
    if os.getenv("OPENROUTER_API_KEY", "").strip():
        try:
            models.extend(select_openrouter_model(name) for name in AUTO_OPENROUTER_MODELS)
        except (ValueError, ImportError):
            pass
    gemini_name = os.getenv("GEMINI_MODEL", "").strip() or GEMINI_DEFAULT_MODEL
    gemini = select_model(provider="gemini", model_name=gemini_name)
    if gemini is not None:
        models.append(gemini)
    return models


def turn_models() -> tuple[Model | None, list[Model]]:
    """Первая модель и запасные; (None, []) — ключей нет."""
    models = model_chain()
    return (models[0], models[1:]) if models else (None, [])
