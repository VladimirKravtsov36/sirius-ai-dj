"""Offline configuration tests for the Gemini provider selection."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from pydantic_ai.models.function import FunctionModel

from agent import providers


class GeminiSelectionTests(unittest.TestCase):
    def setUp(self):
        self.env = {"GEMINI_API_KEY": "", "GEMINI_MODEL": ""}
        env_patch = patch.dict(providers.os.environ, self.env, clear=True)
        builder_patch = patch.object(providers, "_build_gemini_model", side_effect=lambda **kwargs: kwargs)
        env_patch.start()
        builder_patch.start()
        self.addCleanup(builder_patch.stop)
        self.addCleanup(env_patch.stop)

    def test_explicit_model_wins_over_environment(self):
        providers.os.environ.update({"GEMINI_API_KEY": "secret", "GEMINI_MODEL": "gemini-2.5-pro"})
        injected = FunctionModel(lambda messages, info: None)
        self.assertIs(providers.select_model(injected), injected)
        providers._build_gemini_model.assert_not_called()

    def test_missing_key_or_model_keeps_unconfigured_behavior(self):
        self.assertIsNone(providers.select_model())
        providers.os.environ["GEMINI_API_KEY"] = "secret"
        self.assertIsNone(providers.select_model())
        providers.os.environ["GEMINI_API_KEY"] = ""
        providers.os.environ["GEMINI_MODEL"] = "gemini-3.5-flash-lite"
        self.assertIsNone(providers.select_model())
        providers._build_gemini_model.assert_not_called()

    def test_blank_values_are_treated_as_unconfigured(self):
        providers.os.environ.update({"GEMINI_API_KEY": "   ", "GEMINI_MODEL": "  "})
        self.assertIsNone(providers.select_model())
        providers._build_gemini_model.assert_not_called()

    def test_configured_environment_builds_gemini_model(self):
        providers.os.environ.update({"GEMINI_API_KEY": "secret", "GEMINI_MODEL": "gemini-3.5-flash-lite"})
        self.assertEqual(
            providers.select_model(),
            {"api_key": "secret", "model_name": "gemini-3.5-flash-lite"},
        )
        providers._build_gemini_model.assert_called_once_with(
            api_key="secret", model_name="gemini-3.5-flash-lite"
        )


class GeminiEndpointTests(unittest.TestCase):
    def test_builder_uses_gemini_provider(self):
        with patch("pydantic_ai.providers.google._SafelyClosingClient") as client:
            model = providers._build_gemini_model(
                api_key="secret", model_name="gemini-3.5-flash-lite"
            )

        self.assertEqual(providers.GEMINI_DEFAULT_MODEL, "gemini-3.5-flash-lite")
        self.assertEqual(providers.GEMINI_MAX_OUTPUT_TOKENS, 1024)
        self.assertEqual(model.model_name, "gemini-3.5-flash-lite")
        self.assertEqual(model.settings["max_tokens"], 1024)
        self.assertEqual(client.call_args.kwargs["api_key"], "secret")
        self.assertFalse(client.call_args.kwargs["vertexai"])


if __name__ == "__main__":
    unittest.main()
