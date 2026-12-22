"""Offline configuration tests for the Gemini provider selection."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import httpx
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.models.function import FunctionModel

from agent import ConversationContext, providers, run_turn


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


class GeminiEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_builder_uses_gemini_provider(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(403, json={"error": {"code": 403, "message": "Forbidden"}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = providers._build_gemini_model(
                api_key="secret", model_name="gemini-3.5-flash-lite", http_client=client
            )
            with self.assertRaises(ModelHTTPError):
                await Agent(model).run("hello")

        self.assertEqual(providers.GEMINI_DEFAULT_MODEL, "gemini-3.5-flash-lite")
        self.assertEqual(providers.GEMINI_MAX_OUTPUT_TOKENS, 1024)
        self.assertEqual(model.model_name, "gemini-3.5-flash-lite")
        self.assertEqual(model.settings["max_tokens"], 1024)
        self.assertEqual(requests[0].url.host, "generativelanguage.googleapis.com")
        self.assertEqual(requests[0].headers["x-goog-api-key"], "secret")


class GeminiErrorStatusTests(unittest.IsolatedAsyncioTestCase):
    """Google SDK error status is preserved without leaking response bodies."""

    SECRETS = ("SECRET_BODY", "secret.example", "fake-google-key")

    def _client(self, handler) -> httpx.AsyncClient:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        self.addAsyncCleanup(client.aclose)
        return client

    def _error_model(self, status: int | None) -> object:
        if status is None:
            def handler(request):
                raise httpx.ConnectError("SECRET_BODY https://secret.example/fake", request=request)
        else:
            def handler(request):
                return httpx.Response(
                    status,
                    json={"error": {"code": status, "message": "SECRET_BODY https://secret.example/fake"}},
                )
        return providers._build_gemini_model(
            api_key="fake-google-key",
            model_name="gemini-3.5-flash-lite",
            http_client=self._client(handler),
        )

    async def test_http_statuses_become_safe_run_results(self):
        expected = {
            400: "model_api_error",
            403: "model_api_error",
            404: "model_not_found",
            429: "model_rate_limit",
        }
        for status, reason in expected.items():
            with self.subTest(status=status):
                result = await run_turn(
                    "Сделай трек джазовым",
                    ConversationContext(),
                    model=self._error_model(status),
                    search=lambda query: [],
                    resolve_audio=lambda track_id, *, duration_ms=None: None,
                )
                self.assertEqual(result.kind, "error")
                self.assertEqual(result.reason, reason)
                text = f"{result.message} {result.reason}"
                for secret in self.SECRETS:
                    self.assertNotIn(secret, text)

    async def test_transport_failure_is_sanitized(self):
        with self.assertRaises(ModelHTTPError) as caught:
            await Agent(self._error_model(None)).run("hello")
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(caught.exception.body, {})
        for secret in self.SECRETS:
            self.assertNotIn(secret, str(caught.exception))

    async def test_sdk_error_body_is_discarded(self):
        with self.assertRaises(ModelHTTPError) as caught:
            await Agent(self._error_model(404)).run("hello")
        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(caught.exception.body, {})
        for secret in self.SECRETS:
            self.assertNotIn(secret, str(caught.exception))

    async def test_explicit_function_model_still_wins(self):
        injected = FunctionModel(lambda messages, info: None)
        self.assertIs(providers.select_model(injected), injected)


if __name__ == "__main__":
    unittest.main()
