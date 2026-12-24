"""Проверка выбора Z.AI и структурированного ответа без живых API."""

import json
import os
import unittest
from unittest.mock import patch

import httpx
from pydantic_ai.providers.openai import OpenAIProvider

from agent import ConversationContext, run_turn
from agent.outputs import AudioRef, Operation
from agent.providers import ZAI_BASE_URL
from agent.runtime import load_models
from yandex_music_search import TrackMatch


class ZaiProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_switch_uses_zai_credentials_and_accepts_structured_plan(self):
        requests = []

        def respond(request):
            requests.append(request)
            payload = json.loads(request.content)
            self.assertEqual(payload["model"], "test-model-override")
            output_tool = next(
                tool["function"]["name"] for tool in payload["tools"]
                if tool["function"]["name"] not in {"search_tracks", "resolve_audio"}
            )
            arguments = {
                "action": "ready", "operation": "restyle_by_text",
                "source_query": "Demo", "caption": "Jazz arrangement",
            }
            return httpx.Response(200, json={
                "id": "test-response", "model": payload["model"], "created": 1,
                "object": "chat.completion",
                "choices": [{
                    "index": 0, "finish_reason": "tool_calls",
                    "message": {"role": "assistant", "tool_calls": [{
                        "id": "test-call", "type": "function",
                        "function": {"name": output_tool, "arguments": json.dumps(arguments)},
                    }]},
                }],
            })

        env = {
            "ZAI_API_KEY": "test-zai-key", "LLM_PROVIDER": "zai", "LLM_MODEL": "test-model-override",
            "GEMINI_API_KEY": "test-other-key", "GEMINI_MODEL": "test-other-model",
        }
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http_client:
            with (
                patch.dict(os.environ, env, clear=True),
                patch("pydantic_ai.providers.openai.OpenAIProvider",
                      side_effect=lambda **kwargs: OpenAIProvider(http_client=http_client, **kwargs)),
            ):
                model = load_models().primary
                result = await run_turn(
                    "Make Demo jazzy.", ConversationContext(), model=model,
                    search=lambda query: [TrackMatch("test:1", "Demo", None, ("Demo",), None, 1_000)],
                    resolve_audio=lambda track_id, **kwargs: AudioRef(audio_id="test-audio"),
                    lyrics=lambda track_id: "Demo lyrics",
                )

        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0].headers["Authorization"], "Bearer test-zai-key")
        self.assertEqual(str(requests[0].url), ZAI_BASE_URL + "chat/completions")
        self.assertEqual(result.kind, "ready")
        self.assertEqual(result.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(result.plan.lyrics, "Demo lyrics")
