import json
import os
import unittest
from unittest.mock import patch

import httpx
from pydantic_ai.providers.openrouter import OpenRouterProvider

from agent import ConversationContext, run_turn
from agent.runtime import load_models
from agent.outputs import AudioRef, Operation
from yandex_music_search import TrackMatch


GEMINI = "google/gemini-3.8-flash"


class OpenRouterProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_model_accepts_router_service_tier_and_returns_plan(self):
        def respond(request):
            self.assertEqual(str(request.url), "https://openrouter.ai/api/v1/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer test-router-key")
            payload = json.loads(request.content)
            self.assertEqual(payload["model"], GEMINI)
            self.assertTrue(payload["provider"]["require_parameters"])
            output_tool = next(
                tool["function"]["name"] for tool in payload["tools"]
                if tool["function"]["name"] not in {"search_tracks", "resolve_audio"}
            )
            arguments = {"action": "ready", "operation": "restyle_by_text",
                         "source_query": "Demo", "caption": "Jazz arrangement"}
            return httpx.Response(200, json={
                "id": "test-response", "model": GEMINI, "created": 1,
                "object": "chat.completion", "service_tier": "standard",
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
                patch("agent.openrouter.OpenRouterProvider",
                      side_effect=lambda **kwargs: OpenRouterProvider(http_client=http_client, **kwargs)),
            ):
                model = load_models().primary
                result = await run_turn(
                    "Сделай тестовую песню джазовой.", ConversationContext(), model=model,
                    search=lambda query: [TrackMatch("test:1", "Demo", None, ("Demo",), None, 1000)],
                    resolve_audio=lambda track_id, **kwargs: AudioRef(audio_id="test-audio"),
                    lyrics=lambda track_id: "Demo lyrics",
                )
        self.assertEqual(result.kind, "ready")
        self.assertEqual(result.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(result.plan.lyrics, "Demo lyrics")
