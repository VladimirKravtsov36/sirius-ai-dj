import json
import os
import unittest
from unittest.mock import patch

import httpx
from pydantic_ai.providers.openrouter import OpenRouterProvider

from agent import ConversationContext, run_turn
from agent.openrouter import OPENROUTER_MODELS_URL, choose_free_model, select_openrouter_model
from agent.outputs import AudioRef, Operation
from yandex_music_search import TrackMatch


NEMOTRON = "nvidia/nemotron-3-ultra-550b-a55b:free"
DEEPSEEK = "deepseek/example:free"


def catalog_model(model_id, *, tools=True, price="0"):
    return {
        "id": model_id,
        "pricing": {"prompt": price, "completion": price},
        "supported_parameters": ["tools"] if tools else [],
    }


class OpenRouterCatalogTests(unittest.TestCase):
    def test_prefers_free_nemotron_and_uses_non_qwen_fallback(self):
        examples = [
            catalog_model("qwen/example:free"),
            catalog_model(DEEPSEEK),
            catalog_model(NEMOTRON.removesuffix(":free"), price="0.001"),
            catalog_model(NEMOTRON, tools=False),
        ]
        for entries, expected in ((examples, DEEPSEEK), (examples + [catalog_model(NEMOTRON)], NEMOTRON)):
            with self.subTest(expected=expected), patch(
                "agent.openrouter.httpx.get",
                return_value=httpx.Response(200, json={"data": entries},
                                            request=httpx.Request("GET", OPENROUTER_MODELS_URL)),
            ):
                self.assertEqual(choose_free_model(), expected)


class OpenRouterProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_model_skips_catalog_and_returns_plan(self):
        def respond(request):
            self.assertEqual(str(request.url), "https://openrouter.ai/api/v1/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer test-router-key")
            payload = json.loads(request.content)
            self.assertEqual(payload["model"], NEMOTRON)
            self.assertTrue(payload["provider"]["require_parameters"])
            output_tool = next(
                tool["function"]["name"] for tool in payload["tools"]
                if tool["function"]["name"] not in {"search_tracks", "resolve_audio"}
            )
            arguments = {"action": "ready", "operation": "restyle_by_text",
                         "source_query": "Demo", "caption": "Jazz arrangement"}
            return httpx.Response(200, json={
                "id": "test-response", "model": NEMOTRON, "created": 1,
                "object": "chat.completion",
                "choices": [{
                    "index": 0, "finish_reason": "tool_calls",
                    "message": {"role": "assistant", "tool_calls": [{
                        "id": "test-call", "type": "function",
                        "function": {"name": output_tool, "arguments": json.dumps(arguments)},
                    }]},
                }],
            })

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http_client:
            with (
                patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-router-key"}, clear=True),
                patch("agent.openrouter.choose_free_model") as catalog,
                patch("pydantic_ai.providers.openrouter.OpenRouterProvider",
                      side_effect=lambda **kwargs: OpenRouterProvider(http_client=http_client, **kwargs)),
            ):
                model = select_openrouter_model(NEMOTRON)
                result = await run_turn(
                    "Сделай тестовую песню джазовой.", ConversationContext(), model=model,
                    search=lambda query: [TrackMatch("test:1", "Demo", None, ("Demo",), None, 1000)],
                    resolve_audio=lambda track_id, **kwargs: AudioRef(audio_id="test-audio"),
                    lyrics=lambda track_id: "Demo lyrics",
                )
                catalog.assert_not_called()
        self.assertEqual(result.kind, "ready")
        self.assertEqual(result.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(result.plan.lyrics, "Demo lyrics")
