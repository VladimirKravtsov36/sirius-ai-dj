import unittest

from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from agent import ConversationContext, Operation, run_turn
from agent.outputs import AskKind, AudioRef, TrackRef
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
    async def test_switches_from_previous_song_to_named_song_and_uses_whole_track(self):
        context = ConversationContext(selected={
            "source": TrackRef(role="source", query="67", track_id="gazan:1",
                               title="67", artists=("Gazan",), audio_id="old-audio"),
        })
        calls = []

        def search(query):
            calls.append(query)
            return [
                TrackMatch("bells:1", "Jingle Bells", None, ("Demo",), "First", 123_450),
                TrackMatch("bells:2", "Jingle Bells", None, ("Demo",), "Second", 123_450),
            ]

        downloaded = []

        def resolve(track_id, **kwargs):
            downloaded.append(track_id)
            return demo_audio(track_id, **kwargs)

        confused = scripted("first-model", {
            "action": "ask",
            "reason": "Уточните, к какой песне применить изменение и на каком участке.",
            "ask_options": ["67 (Gazan)", "Другой трек Jingle Bells"],
        })
        backup = scripted("second-model", {
            "action": "ready", "operation": "repaint", "source_query": "67",
            "caption": "Add more bells", "position": "beginning", "start_s": 0, "end_s": 15,
        })
        switches = []
        result = await run_turn(
            "в песне jingle bells добавь больше колоколов", context,
            model=confused, fallback_models=[backup],
            on_model_switch=lambda old, new, error: switches.append(error.reason),
            search=search, resolve_audio=resolve, lyrics=lambda track_id: "Текст песни",
        )
        self.assertEqual(switches, ["model_response_error"])
        self.assertEqual(result.ask_kind, AskKind.TRACK_CHOICE)
        self.assertEqual([option.track_id for option in result.options], ["bells:1", "bells:2"])
        self.assertEqual(calls, ["jingle bells"])
        self.assertEqual(downloaded, [])

        picked = await run_turn("2", context, model=backup, search=search, resolve_audio=resolve,
                                lyrics=lambda track_id: "Текст песни")
        self.assertEqual(picked.kind, "ready")
        self.assertEqual(picked.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(picked.plan.lyrics, "Текст песни")
        self.assertEqual(picked.plan.duration_s, 123)
        self.assertFalse(hasattr(picked.plan, "start_s"))
        self.assertFalse(hasattr(picked.plan, "end_s"))
        self.assertEqual(downloaded, ["bells:2"])
        self.assertEqual(context.selected["source"].track_id, "bells:2")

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
                scripted("nemotron-super", {"action": "ask",
                                            "reason": "Уточните, к какой песне применить изменение."}),
                scripted("glm", {"action": "ready", "operation": "restyle_by_text",
                                 "source_query": "67", "caption": "Add bass"}),
            ],
            on_model_switch=lambda old, new, error: switches.append((old.model_name, new.model_name, error)),
            search=demo_search,
            resolve_audio=resolve,
            lyrics=lambda track_id: "Текст песни",
        )
        self.assertEqual([(old, new, error.reason) for old, new, error in switches], [
            ("nemotron-ultra", "nemotron-super", "model_rate_limit"),
            ("nemotron-super", "glm", "model_response_error"),
        ])
        self.assertNotIn("private mock body", switches[0][2].message)
        self.assertEqual(answer.kind, "ready")
        self.assertEqual(answer.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(answer.plan.caption, "Add bass")
        self.assertEqual(answer.plan.lyrics, "Текст песни")
        self.assertEqual(answer.plan.duration_s, 123)
        self.assertEqual(calls, ["demo:1"])
        self.assertEqual(len(context.history), 2)

    async def test_fragment_wish_becomes_whole_song_cover_without_repaint_fields(self):
        model = scripted("test-model", {"action": "ready", "operation": "repaint", "position": "end",
                                       "source_query": "67", "caption": "Add bass"})
        context = ConversationContext()
        result = await run_turn("В песне 67 добавь бас в конце.", context,
                                model=model, search=demo_search, resolve_audio=demo_audio,
                                lyrics=lambda track_id: "Текст песни")
        self.assertEqual(result.kind, "ready")
        self.assertEqual(result.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(result.plan.caption, "Add bass")
        self.assertEqual(result.plan.duration_s, 123)
        self.assertEqual(result.plan.lyrics, "Текст песни")
        self.assertFalse(hasattr(result.plan, "start_s"))
        self.assertFalse(hasattr(result.plan, "end_s"))
        confirmations = await run_turn("да", context, model=model)
        self.assertEqual(confirmations.kind, "ask")

        explicit = await run_turn(
            "Добавь бас в начале, с 5 по 12 секунд.", ConversationContext(),
            model=scripted("test-model", {"action": "ready", "operation": "repaint", "position": "beginning",
                                         "source_query": "67", "caption": "Add bass", "start_s": 5, "end_s": 12}),
            search=demo_search, resolve_audio=demo_audio,
            lyrics=lambda track_id: "Текст песни",
        )
        self.assertEqual(explicit.kind, "ready")
        self.assertEqual(explicit.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(explicit.plan.duration_s, 123)
        self.assertFalse(hasattr(explicit.plan, "start_s"))
        self.assertFalse(hasattr(explicit.plan, "end_s"))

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
