"""Offline configuration tests for the Groq provider selection."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from pydantic_ai.models.function import FunctionModel

from agent import providers


class GroqSelectionTests(unittest.TestCase):
    def setUp(self):
        self.env = {"GROQ_API_KEY": "", "GROQ_MODEL": ""}
        env_patch = patch.dict(providers.os.environ, self.env, clear=True)
        builder_patch = patch.object(providers, "_build_groq_model", side_effect=lambda **kwargs: kwargs)
        env_patch.start()
        builder_patch.start()
        self.addCleanup(builder_patch.stop)
        self.addCleanup(env_patch.stop)

    def test_explicit_model_wins_over_environment(self):
        providers.os.environ.update({"GROQ_API_KEY": "secret", "GROQ_MODEL": "llama-3.3-70b-versatile"})
        injected = FunctionModel(lambda messages, info: None)
        self.assertIs(providers.select_model(injected), injected)
        providers._build_groq_model.assert_not_called()

    def test_missing_key_or_model_keeps_unconfigured_behavior(self):
        self.assertIsNone(providers.select_model())
        providers.os.environ["GROQ_API_KEY"] = "secret"
        self.assertIsNone(providers.select_model())
        providers.os.environ["GROQ_API_KEY"] = ""
        providers.os.environ["GROQ_MODEL"] = "llama-3.3-70b-versatile"
        self.assertIsNone(providers.select_model())
        providers._build_groq_model.assert_not_called()

    def test_blank_values_are_treated_as_unconfigured(self):
        providers.os.environ.update({"GROQ_API_KEY": "   ", "GROQ_MODEL": "  "})
        self.assertIsNone(providers.select_model())
        providers._build_groq_model.assert_not_called()

    def test_configured_environment_builds_groq_model(self):
        providers.os.environ.update({"GROQ_API_KEY": "secret", "GROQ_MODEL": "llama-3.3-70b-versatile"})
        self.assertEqual(providers.os.environ["GROQ_API_KEY"], "secret")
        self.assertEqual(providers.os.environ["GROQ_MODEL"], "llama-3.3-70b-versatile")
        self.assertEqual(
            providers.select_model(),
            {"api_key": "secret", "model_name": "llama-3.3-70b-versatile"},
        )
        providers._build_groq_model.assert_called_once_with(
            api_key="secret", model_name="llama-3.3-70b-versatile"
        )


class GroqEndpointTests(unittest.TestCase):
    def test_builder_uses_openai_compatible_groq_endpoint(self):
        with patch("pydantic_ai.providers.openai.AsyncOpenAI") as client:
            model = providers._build_groq_model(api_key="secret", model_name="llama-3.3-70b-versatile")

        self.assertEqual(providers.GROQ_BASE_URL, "https://api.groq.com/openai/v1")
        self.assertEqual(model.model_name, "llama-3.3-70b-versatile")
        self.assertEqual(str(client.call_args.kwargs["base_url"]), providers.GROQ_BASE_URL)
        self.assertEqual(client.call_args.kwargs["api_key"], "secret")


if __name__ == "__main__":
    unittest.main()
