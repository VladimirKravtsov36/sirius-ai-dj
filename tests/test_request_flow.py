import unittest

from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from agent import ConversationContext, Operation, run_turn
from agent.outputs import AskKind, AudioRef
from yandex_music_search import TrackMatch


def model_reply(decision, calls):
    def reply(messages, info):
        calls.append(decision)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, decision)])

    return FunctionModel(reply)


class RequestFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_only_returns_the_chosen_release_without_resolving_audio(self):
        calls = []
        model = model_reply({"action": "ready", "operation": "search", "source_query": "Du hast"}, calls)
        context = ConversationContext()

        def search(query):
            self.assertEqual(query, "Du hast")
            return [
                TrackMatch("demo:1", "Du hast", None, ("Demo",), "Album", 100_000),
                TrackMatch("demo:2", "Du hast", None, ("Demo",), "Single", 101_000),
            ]

        def resolve(*args, **kwargs):
            self.fail("Search-only must not resolve audio.")

        first = await run_turn("Найди Du hast", context, model=model, search=search, resolve_audio=resolve)
        chosen = await run_turn("2", context, model=model, search=search, resolve_audio=resolve)
        self.assertEqual(first.ask_kind, AskKind.TRACK_CHOICE)
        self.assertEqual(chosen.kind, "ready")
        self.assertEqual(chosen.track.track_id, "demo:2")
        self.assertIsNone(chosen.plan)
        self.assertEqual(len(calls), 1)

    async def test_short_scope_followup_reuses_audio_and_updates_whole_song_plan(self):
        calls = []
        decisions = [
            {"action": "ready", "operation": "restyle_by_text", "source_query": "67",
             "caption": "Add bass"},
            {"action": "ready", "operation": "restyle_by_text", "source_query": "67",
             "caption": "Add bass at the end"},
        ]

        def reply(messages, info):
            decision = decisions[min(len(calls), len(decisions) - 1)]
            calls.append(decision)
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, decision)])

        model = FunctionModel(reply)
        context = ConversationContext()
        search_calls = []
        resolve_calls = []

        def search(query):
            search_calls.append(query)
            return [TrackMatch("demo:1", "67", None, ("Demo",), None, 100_000)]

        def resolve(track_id, **kwargs):
            resolve_calls.append(track_id)
            return AudioRef(audio_id="demo-wav", duration_ms=100_000)

        lyrics = lambda track_id: "Текст песни"
        original = await run_turn("В песне 67 добавь бас в начале", context, model=model,
                                  search=search, resolve_audio=resolve, lyrics=lyrics)
        changed = await run_turn("Лучше в конце", context, model=model, search=search, resolve_audio=resolve,
                                 lyrics=lyrics)
        stale = await run_turn("да ab12cd34", context, model=model)
        self.assertEqual(original.kind, "ready")
        self.assertEqual(original.plan.caption, "Add bass")
        self.assertEqual(changed.kind, "ready")
        self.assertEqual(changed.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(changed.plan.caption, "Add bass at the end")
        self.assertEqual(changed.plan.duration_s, 100)
        self.assertEqual(changed.plan.lyrics, "Текст песни")
        self.assertFalse(hasattr(changed.plan, "start_s"))
        self.assertFalse(hasattr(changed.plan, "end_s"))
        self.assertEqual(stale.kind, "ask")
        self.assertIsNone(stale.plan)
        self.assertEqual(len(calls), 2)
        self.assertEqual(search_calls, ["67"])
        self.assertEqual(resolve_calls, ["demo:1"])

    async def test_time_reply_legacy_repaint_becomes_whole_song_cover(self):
        calls = []
        model = model_reply({"action": "ready", "operation": "repaint", "source_query": "Demo",
                             "caption": "Add a guitar riff", "start_s": 75, "end_s": 100}, calls)
        context = ConversationContext()

        def search(query):
            self.assertEqual(query, "Demo")
            return [TrackMatch("demo:1", "Demo", None, ("Artist",), None, 120_000)]

        def resolve(track_id, **kwargs):
            return AudioRef(audio_id="demo-wav", duration_ms=120_000)

        plan = await run_turn("Добавь гитарный рифф с 1:15 до 1:40 в песне Demo", context, model=model,
                              search=search, resolve_audio=resolve,
                              lyrics=lambda track_id: "Текст песни")
        self.assertEqual(plan.kind, "ready")
        self.assertEqual(plan.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(plan.plan.caption, "Add a guitar riff")
        self.assertEqual(plan.plan.duration_s, 120)
        self.assertEqual(plan.plan.lyrics, "Текст песни")
        self.assertFalse(hasattr(plan.plan, "start_s"))
        self.assertFalse(hasattr(plan.plan, "end_s"))
        self.assertEqual(len(calls), 1)
