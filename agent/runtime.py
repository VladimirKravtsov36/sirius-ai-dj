"""Единая настройка моделей сервера и скрипта проверки."""

import math
import os
from dataclasses import dataclass

from pydantic_ai.models import Model

from .providers import build_model

DEFAULT_MODEL = "google/gemini-3.8-flash"
DEFAULT_FALLBACK = "nvidia/nemotron-3.5-super-vl:free"
DEFAULT_TIMEOUT = 20.0


@dataclass(frozen=True)
class AgentModels:
    primary: Model
    fallback: Model | None
    timeout: float


def load_models(*, required: bool = True) -> AgentModels | None:
    provider = os.getenv("LLM_PROVIDER", "openrouter").strip().lower()
    if provider not in {"openrouter", "gemini", "zai", "orcarouter"}:
        raise ValueError("LLM_PROVIDER должен быть openrouter, gemini, zai или orcarouter")
    primary = os.getenv("LLM_MODEL", DEFAULT_MODEL if provider == "openrouter" else "").strip()
    if not primary:
        raise ValueError("Укажите LLM_MODEL для выбранного провайдера")
    default_backup = DEFAULT_FALLBACK if provider == "openrouter" and primary == DEFAULT_MODEL else ""
    backup = os.getenv("LLM_FALLBACK_MODEL", default_backup).strip()
    if backup == primary:
        raise ValueError("LLM_FALLBACK_MODEL совпадает с LLM_MODEL")
    timeout = float(os.getenv("LLM_TIMEOUT", str(DEFAULT_TIMEOUT)))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("LLM_TIMEOUT должен быть положительным числом секунд")

    key_name = f"{provider.upper()}_API_KEY"
    key = os.getenv(key_name, "").strip()
    if not key:
        if required:
            raise RuntimeError(f"Для LLM_PROVIDER={provider} задайте {key_name}")
        return None

    def build(name: str) -> Model:
        return build_model(provider=provider, api_key=key, model_name=name)

    return AgentModels(build(primary), build(backup) if backup else None, timeout)
