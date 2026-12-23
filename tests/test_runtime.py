import asyncio
import os
from unittest.mock import patch

import pytest
from pydantic_ai.models.function import FunctionModel

from agent import ConversationContext, run_turn
from agent.runtime import load_models
from tests.test_model_fallback import scripted


@pytest.fixture(autouse=True)
def clean_env():
    with patch.dict(os.environ, {"OPENROUTER_API_KEY": "test"}, clear=True):
        yield


def test_defaults_ignore_other_keys_and_legacy_settings(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "other")
    monkeypatch.setenv("OPENROUTER_MODEL", "obsolete/model")
    models = load_models()
    assert models.primary.model_name == "google/gemini-3.8-flash"
    assert models.fallback.model_name == "nvidia/nemotron-3.5-super-vl:free"
    assert models.timeout == 20


def test_custom_model_and_timeout(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "vendor/primary")
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "vendor/backup")
    monkeypatch.setenv("LLM_TIMEOUT", "4.5")
    models = load_models()
    assert models.primary.model_name == "vendor/primary"
    assert models.fallback.model_name == "vendor/backup"
    assert models.timeout == 4.5


def test_empty_fallback_disables_it(monkeypatch):
    monkeypatch.setenv("LLM_FALLBACK_MODEL", "")
    assert load_models().fallback is None


def test_explicit_provider_uses_only_its_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "gemini-3.8-flash")
    assert load_models(required=False) is None
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        load_models()
    monkeypatch.setenv("GEMINI_API_KEY", "test-google")
    with patch("agent.providers._build_gemini_model") as build:
        assert load_models().fallback is None
        build.assert_called_once_with(api_key="test-google", model_name="gemini-3.8-flash")


@pytest.mark.parametrize("name,value", [
    ("LLM_PROVIDER", "unknown"), ("LLM_MODEL", "no-slash"), ("LLM_MODEL", ""),
    ("LLM_TIMEOUT", "0"), ("LLM_TIMEOUT", "nan"), ("LLM_TIMEOUT", "inf"),
    ("LLM_FALLBACK_MODEL", "google/gemini-3.8-flash"),
])
def test_bad_configuration_fails_at_startup(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        load_models()


@pytest.mark.anyio
async def test_timeout_switches_once_without_reading_env(monkeypatch):
    async def slow(messages, info):
        await asyncio.sleep(10)

    monkeypatch.setenv("LLM_PROVIDER", "invalid")
    switches = []
    result = await run_turn(
        "Привет", ConversationContext(), model=FunctionModel(slow),
        fallback_model=scripted("backup", {"action": "ask", "reason": "Какую песню?"}),
        model_timeout=0.1, on_model_switch=lambda a, b, error: switches.append(error.reason),
    )
    assert switches == ["model_timeout"]
    assert result.message == "Какую песню?"
