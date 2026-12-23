"""Выбор и настройка моделей OpenRouter для пробных запусков."""

import os

import httpx
from pydantic_ai.models import Model


OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
FREE_MODEL_PRIORITY = ("nvidia/nemotron-3-ultra", "deepseek/", "mistralai/", "nvidia/")
AUTO_OPENROUTER_MODELS = (
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3.5-lightning:free",
    "z-ai/glm-5.3:free",
)


def choose_free_model() -> str:
    """Выбрать бесплатную модель с инструментами, начиная с Nemotron 3 Ultra."""
    try:
        response = httpx.get(OPENROUTER_MODELS_URL, timeout=8, follow_redirects=False)
        response.raise_for_status()
        models = response.json()["data"]
        if not isinstance(models, list):
            raise TypeError("Expected a model list")
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise ValueError("Каталог OpenRouter недоступен. Укажи известный ID через --model.") from error

    candidates = []
    for model in models:
        model_id = model.get("id", "")
        family, _, name = model_id.partition("/")
        pricing = model.get("pricing") or {}
        if family == "qwen" or name.startswith("qwen") or not model_id.endswith(":free"):
            continue
        if "tools" not in (model.get("supported_parameters") or []):
            continue
        if any(str(pricing.get(unit)) not in {"0", "0.0"} for unit in ("prompt", "completion")):
            continue
        if str(pricing.get("request", "0")) not in {"0", "0.0"}:
            continue
        priority = next(
            (index for index, prefix in enumerate(FREE_MODEL_PRIORITY) if model_id.startswith(prefix)),
            len(FREE_MODEL_PRIORITY),
        )
        candidates.append((priority, -(model.get("created") or 0), model_id))

    if not candidates:
        raise ValueError("В каталоге OpenRouter сейчас нет бесплатных моделей с инструментами.")
    return min(candidates)[-1]


def select_openrouter_model(model_name: str | None = None) -> Model:
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise ValueError("Загрузи профиль OpenRouter через api-keys.ps1 -Action Load -Provider OpenRouter.")
    model_id = (model_name or os.getenv("OPENROUTER_MODEL", "")).strip() or choose_free_model()
    if "/" not in model_id:
        raise ValueError("ID модели OpenRouter должен быть в формате поставщик/модель.")

    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openrouter import OpenRouterProvider

    return OpenAIChatModel(
        model_id,
        provider=OpenRouterProvider(api_key=key),
        settings={"extra_body": {"provider": {"require_parameters": True}}},
    )
