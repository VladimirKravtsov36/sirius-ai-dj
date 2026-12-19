import unittest

from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from agent import ConversationContext, Operation, run_turn
from agent.outputs import AudioRef
from yandex_music_search import TrackMatch


def scripted(name, decision):
    def reply(messages, info):
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, decision)])

    return FunctionModel(reply, model_name=name)


def demo_search(query):
    return [TrackMatch("demo:1", "67", None, ("Gazan",), None, 123_450)]


def demo_audio(track_id, **kwargs):
    return AudioRef(audio_id="demo-audio", duration_ms=123_450)


class ModelFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_switches_on_api_error_and_wrong_scope_before_preparing_audio(self):
        def rate_limit(messages, info):
            raise ModelHTTPError(429, "nemotron-ultra", {"detail": "private mock body"})

        calls = []

        def resolve(track_id, **kwargs):
            calls.append(track_id)
            return demo_audio(track_id, **kwargs)

        switches = []
        context = ConversationContext()
        answer = await run_turn(
            "В песне 67 добавь бас в начале.", context,
            model=FunctionModel(rate_limit, model_name="nemotron-ultra"),
            fallback_models=[
                scripted("nemotron-super", {"action": "ready", "operation": "restyle_by_text",
                                            "source_query": "67", "caption": "Add bass"}),
                scripted("glm", {"action": "ready", "operation": "repaint",
                                 "source_query": "67", "caption": "Add bass"}),
            ],
            on_model_switch=lambda old, new, error: switches.append((old.model_name, new.model_name, error)),
            search=demo_search,
            resolve_audio=resolve,
        )
        self.assertEqual([(old, new, error.reason) for old, new, error in switches], [
            ("nemotron-ultra", "nemotron-super", "model_rate_limit"),
            ("nemotron-super", "glm", "model_response_error"),
        ])
        self.assertNotIn("private mock body", switches[0][2].message)
        self.assertEqual(answer.kind, "confirm")
        self.assertEqual((answer.plan.operation, answer.plan.start_s, answer.plan.end_s), (Operation.REPAINT, 0, 15))
        self.assertEqual(calls, ["demo:1"])
        self.assertEqual(len(context.history), 2)

    async def test_end_reaches_the_actual_end_and_explicit_seconds_are_preserved(self):
        model = scripted("test-model", {"action": "ready", "operation": "repaint", "position": "end",
                                       "source_query": "67", "caption": "Add bass"})
        context = ConversationContext()
        result = await run_turn("В песне 67 добавь бас в конце.", context,
                                model=model, search=demo_search, resolve_audio=demo_audio)
        self.assertEqual(result.kind, "confirm")
        self.assertAlmostEqual(result.plan.start_s, 108.45)
        self.assertAlmostEqual(result.plan.end_s, 123.45)
        confirmations = await run_turn("да", context, model=model)
        self.assertEqual(confirmations.kind, "ready")

        explicit = await run_turn(
            "Добавь бас в начале, с 5 по 12 секунд.", ConversationContext(),
            model=scripted("test-model", {"action": "ready", "operation": "repaint", "position": "beginning",
                                         "source_query": "67", "caption": "Add bass", "start_s": 5, "end_s": 12}),
            search=demo_search, resolve_audio=demo_audio,
        )
        self.assertEqual((explicit.plan.start_s, explicit.plan.end_s), (5, 12))

    async def test_search_error_does_not_switch_models(self):
        def broken_search(query):
            raise RuntimeError("fake search failure")

        current = scripted("current", {"action": "ready", "operation": "restyle_by_text",
                                        "source_query": "67", "caption": "Jazz"})
        switches = []
        result = await run_turn("Сделай песню 67 джазовой.", ConversationContext(),
                                model=current, fallback_models=[current],
                                on_model_switch=lambda *args: switches.append(args),
                                search=broken_search, resolve_audio=demo_audio)
        self.assertEqual(result.reason, "track_search_error")
        self.assertEqual(switches, [])
