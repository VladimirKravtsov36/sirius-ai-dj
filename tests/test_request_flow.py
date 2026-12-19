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

    async def test_short_scope_followup_reuses_audio_and_changes_pending_plan(self):
        calls = []
        model = model_reply({"action": "ready", "operation": "repaint", "source_query": "67",
                             "position": "beginning", "caption": "Add bass"}, calls)
        context = ConversationContext()
        search_calls = []
        resolve_calls = []

        def search(query):
            search_calls.append(query)
            return [TrackMatch("demo:1", "67", None, ("Demo",), None, 100_000)]

        def resolve(track_id, **kwargs):
            resolve_calls.append(track_id)
            return AudioRef(audio_id="demo-wav", duration_ms=100_000)

        original = await run_turn("В песне 67 добавь бас в начале", context, model=model,
                                  search=search, resolve_audio=resolve)
        changed = await run_turn("Лучше в конце", context, model=model, search=search, resolve_audio=resolve)
        stale = await run_turn(f"да {original.plan_id}", context, model=model)
        self.assertEqual(changed.kind, "confirm")
        self.assertEqual((changed.plan.start_s, changed.plan.end_s), (85, 100))
        self.assertEqual(changed.plan.caption, "Add bass")
        self.assertEqual(stale.kind, "error")
        self.assertEqual(len(calls), 1)
        self.assertEqual(search_calls, ["67"])
        self.assertEqual(resolve_calls, ["demo:1"])

    async def test_time_reply_continues_the_incomplete_repaint(self):
        calls = []
        model = model_reply({"action": "ask", "operation": "repaint", "source_query": "Demo",
                             "caption": "Add a guitar riff"}, calls)
        context = ConversationContext()

        def search(query):
            self.assertEqual(query, "Demo")
            return [TrackMatch("demo:1", "Demo", None, ("Artist",), None, 120_000)]

        def resolve(track_id, **kwargs):
            return AudioRef(audio_id="demo-wav", duration_ms=120_000)

        question = await run_turn("Вставь рифф перед припевом в песне Demo", context, model=model,
                                  search=search, resolve_audio=resolve)
        plan = await run_turn("с 1:15 до 1:40", context, model=model, search=search, resolve_audio=resolve)
        self.assertEqual(question.ask_kind, AskKind.INTERVAL)
        self.assertEqual(plan.kind, "confirm")
        self.assertEqual(plan.plan.operation, Operation.REPAINT)
        self.assertEqual((plan.plan.start_s, plan.plan.end_s), (75, 100))
        self.assertEqual(len(calls), 1)
