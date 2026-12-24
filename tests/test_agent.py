"""Пять сценариев AGENT_ACCEPTANCE.md на реальном ядре с FunctionModel."""

from __future__ import annotations

import unittest

from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent import AskKind, ConversationContext, Operation, TrackRef, run_turn
from agent.outputs import AudioRef
from agent.tools import _option_from_ref
from yandex_music_download import AudioDownloadError, AudioUnavailableError
from yandex_music_search import TrackMatch


def track(
    track_id: str,
    title: str,
    artists: tuple[str, ...],
    release: str,
    duration_ms: int = 200_000,
    version: str | None = None,
) -> TrackMatch:
    return TrackMatch(
        track_id=track_id,
        title=title,
        version=version,
        artists=tuple(artists),
        release=release,
        duration_ms=duration_ms,
    )


class ScriptedModel:
    """FunctionModel с фиксированной последовательностью вызовов."""

    __name__ = "scripted_model"

    def __init__(self, steps: list[dict]):
        self.steps = steps
        self.calls = 0

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        step = self.steps[min(self.calls, len(self.steps) - 1)]
        self.calls += 1
        if "output" in step:
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, step["output"])])
        parts = [ToolCallPart(name, args) for name, args in step["tools"]]
        return ModelResponse(parts=parts)


class FakeCatalog:
    def __init__(self, results: dict[str, list]):
        self.results = results
        self.calls: list[str] = []

    def __call__(self, query: str):
        self.calls.append(query)
        return self.results.get(query, [])


class FakeResolver:
    def __init__(self, ids: dict[str, str], *, unavailable: set[str] | None = None, broken: set[str] | None = None):
        self.ids = ids
        self.unavailable = unavailable or set()
        self.broken = broken or set()
        self.calls: list[tuple[str, int | None]] = []

    def __call__(self, track_id: str, *, duration_ms: int | None = None) -> AudioRef:
        self.calls.append((track_id, duration_ms))
        if track_id in self.unavailable:
            raise AudioUnavailableError("Нет полного файла")
        if track_id in self.broken:
            raise AudioDownloadError("FFmpeg не найден")
        return AudioRef(audio_id=self.ids[track_id], duration_ms=duration_ms, track_id=track_id)


class AgentAcceptanceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.context = ConversationContext()

    async def test_service_failures_report_the_stage_without_exception_details(self):
        private_detail = "private-service-detail"

        def broken_search(query):
            raise RuntimeError(private_detail)

        def broken_audio(track_id, *, duration_ms=None):
            raise RuntimeError(private_detail)

        def rate_limited_model(messages, info):
            raise ModelHTTPError(429, "test-model", {"detail": private_detail})

        def missing_model(messages, info):
            raise ModelHTTPError(404, "test-model", {"detail": private_detail})

        ready = {"output": {
            "action": "ready", "operation": "restyle_by_text",
            "source_query": "Группа крови", "caption": "Jazz arrangement",
        }}
        search_call = {"tools": [("search_tracks", {"query": "Группа крови"})]}
        catalog = FakeCatalog({
            "Группа крови": [track("42:1", "Группа крови", ("Кино",), "Релиз 1")],
        })
        cases = [
            ("model_rate_limit", FunctionModel(rate_limited_model), catalog),
            ("model_not_found", FunctionModel(missing_model), catalog),
            (
                "model_declined",
                FunctionModel(ScriptedModel([{"output": {"action": "error", "reason": private_detail}}])),
                catalog,
            ),
            ("track_search_error", FunctionModel(ScriptedModel([search_call, ready])), broken_search),
            ("track_search_error", FunctionModel(ScriptedModel([ready])), broken_search),
            ("audio_prepare_error", FunctionModel(ScriptedModel([ready])), catalog),
        ]
        for reason, model, search in cases:
            with self.subTest(reason=reason, model=model):
                result = await run_turn(
                    "Сделай трек джазовым", ConversationContext(),
                    model=model, search=search, resolve_audio=broken_audio,
                )
                self.assertEqual(result.kind, "error")
                self.assertEqual(result.reason, reason)
                self.assertNotIn(private_detail, result.message)

    async def test_ready_decision_without_tool_call_auto_selects_second_release(self):
        catalog = FakeCatalog({
            "Кино — Группа крови": [
                track("42:1", "Группа крови", ("Кино",), "Релиз 1"),
                track("42:2", "Группа крови", ("Кино",), "Релиз 2"),
            ],
        })
        resolver = FakeResolver({"42:2": "src2"})
        scripted = ScriptedModel([
            {"output": {
                "action": "ready", "operation": "restyle_by_text",
                "source_query": "Кино — Группа крови", "caption": "Jazz arrangement",
            }},
            {"output": {"number": 2}},  # селектор выбирает вторую запись автоматически
        ])
        model = FunctionModel(scripted)

        asked = await run_turn("Сделай Группу крови джазовой", self.context,
                               model=model, search=catalog, resolve_audio=resolver,
                               lyrics=lambda track_id: "Текст песни")
        # Селектор выбрал подходящую запись сам — список пользователю не показываем.
        self.assertEqual(asked.kind, "ready")
        self.assertEqual(asked.plan.source_id, "src2")
        self.assertEqual(asked.plan.lyrics, "Текст песни")
        self.assertEqual(asked.plan.vocal_language, "ru")
        self.assertEqual(asked.plan.duration_s, 200)
        self.assertEqual(catalog.calls, ["Кино — Группа крови"])
        self.assertEqual(scripted.calls, 2)

    async def test_mix_waits_for_both_releases_and_keeps_playback_order(self):
        catalog = FakeCatalog({
            "МакSим Знаешь ли ты": [
                track("1:1", "Знаешь ли ты", ("МакSим",), "Альбом"),
                track("1:2", "Знаешь ли ты", ("МакSим",), "Сингл"),
            ],
            "Gazan 67": [
                track("2:1", "67", ("Gazan",), "Релиз"),
                track("2:2", "67", ("Gazan",), "Другая запись"),
            ],
        })
        resolver = FakeResolver({"1:2": "first-audio", "2:1": "second-audio"})
        scripted = ScriptedModel([{"output": {
            "action": "ready", "operation": "mix_tracks",
            "source_query": "МакSим Знаешь ли ты", "reference_query": "Gazan 67",
        }}, {"output": {"number": None}}, {"output": {"number": None}}])
        messages = ["Сведи Знаешь ли ты МакSим с 67 Газана", "2", "1"]
        kinds = []
        for message in messages:
            result = await run_turn(
                message, self.context, model=FunctionModel(scripted),
                search=catalog, resolve_audio=resolver,
            )
            kinds.append(result.kind)
            if result.kind == "ask":
                self.assertEqual(resolver.calls, [])
        self.assertEqual(kinds, ["ask", "ask", "ready"])
        self.assertEqual(result.plan.operation, Operation.MIX_TRACKS)
        self.assertEqual(result.plan.source_id, "first-audio")
        self.assertEqual(result.plan.reference_id, "second-audio")
        self.assertIsNone(result.plan.caption)
        self.assertEqual(scripted.calls, 3)

    async def test_1_ambiguous_source_waits_for_exact_second_track_id(self):
        catalog = FakeCatalog({
            "Группа крови": [
                track("42:1", "Группа крови", ("Кино",), "Релиз 1"),
                track("42:2", "Группа крови", ("Кино",), "Релиз 2"),
            ],
            "Du hast": [track("77:1", "Du hast", ("Rammstein",), "Reise")],
        })
        resolver = FakeResolver({"42:2": "src2", "77:1": "ref1"})
        model = ScriptedModel([
            {"tools": [
                ("search_tracks", {"query": "Группа крови"}),
                ("search_tracks", {"query": "Du hast"}),
            ]},
            {"output": {
                "action": "ready",
                "operation": "restyle_by_reference",
                "source_query": "Группа крови",
                "reference_query": "Du hast",
                "caption": "Aggressive industrial guitar riff and driving drums",
            }},
            {"output": {"number": None}},
        ])

        lyrics = lambda track_id: "Текст песни"
        asked = await run_turn(
            "Сделай «Группу крови» в стиле «Du hast»",
            self.context,
            model=FunctionModel(model),
            search=catalog,
            resolve_audio=resolver,
            lyrics=lyrics,
        )
        self.assertEqual(asked.kind, "ask")
        self.assertEqual(asked.ask_kind, AskKind.TRACK_CHOICE)
        self.assertEqual(len(asked.options), 2)
        self.assertEqual(asked.options[1].track_id, "42:2")
        self.assertEqual(resolver.calls, [])

        ready = await run_turn(
            "2", self.context, model=FunctionModel(model), search=catalog, resolve_audio=resolver,
            lyrics=lyrics,
        )
        self.assertEqual(ready.kind, "ready")
        self.assertEqual(ready.plan.operation, Operation.RESTYLE_BY_REFERENCE)
        self.assertEqual(ready.plan.source_id, "src2")
        self.assertEqual(ready.plan.reference_id, "ref1")
        self.assertEqual(ready.plan.caption, "Aggressive industrial guitar riff and driving drums")
        self.assertEqual(ready.plan.lyrics, "Текст песни")
        self.assertEqual(ready.plan.duration_s, 200)
        self.assertEqual(self.context.selected["source"].track_id, "42:2")
        self.assertEqual(catalog.calls, ["Группа крови", "Du hast"])
        self.assertEqual({call[0] for call in resolver.calls}, {"42:2", "77:1"})
        self.assertEqual(model.calls, 3)

    async def test_2_reversed_wording_keeps_roles_and_does_not_search_selected_tracks(self):
        self.context.selected = {
            "source": TrackRef(
                role="source", query="Группа крови", track_id="42:2", title="Группа крови",
                artists=("Кино",), audio_id="src2", resolved_duration_ms=200_000,
            ),
            "reference": TrackRef(
                role="reference", query="Du hast", track_id="77:1", title="Du hast",
                artists=("Rammstein",), audio_id="ref1", resolved_duration_ms=240_000,
            ),
        }
        catalog = FakeCatalog({})
        resolver = FakeResolver({})
        model = ScriptedModel([{"output": {
            "action": "ready",
            "operation": "restyle_by_reference",
            "caption": "Heavy industrial guitars with a driving drum groove",
        }}])

        result = await run_turn(
            "Возьми стиль «Du hast» для «Группы крови»",
            self.context,
            model=FunctionModel(model),
            search=catalog,
            resolve_audio=resolver,
            lyrics=lambda track_id: "Текст песни",
        )
        self.assertEqual(result.kind, "ready")
        self.assertEqual(result.plan.source_id, "src2")
        self.assertEqual(result.plan.reference_id, "ref1")
        self.assertEqual(result.plan.lyrics, "Текст песни")
        self.assertEqual(catalog.calls, [])
        self.assertEqual(resolver.calls, [])
        self.assertEqual(model.calls, 1)

    async def test_3_repaint_becomes_whole_song_cover_without_confirmation(self):
        self.context.selected = {
            "source": TrackRef(
                role="source", query="Группа крови", track_id="42:2", title="Группа крови",
                artists=("Кино",), audio_id="src2", resolved_duration_ms=120_000,
            ),
        }
        lyrics_calls = []

        def lyrics(track_id):
            lyrics_calls.append(track_id)
            return "[00:01.00]Текст песни\n[00:05.00]Ещё строка"

        model = ScriptedModel([{"output": {
            "action": "ready",
            "operation": "repaint",
            "caption": "Add a bright synthesizer riff",
            "start_s": 32,
            "end_s": 48,
        }}])

        ready = await run_turn(
            "С 32-й по 48-ю секунду добавь рифф",
            self.context, model=FunctionModel(model), search=FakeCatalog({}), resolve_audio=FakeResolver({}),
            lyrics=lyrics,
        )
        self.assertEqual(ready.kind, "ready")
        self.assertEqual(ready.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(ready.plan.source_id, "src2")
        self.assertEqual(ready.plan.caption, "Add a bright synthesizer riff")
        self.assertEqual(ready.plan.lyrics, "Текст песни\nЕщё строка")
        self.assertEqual(ready.plan.vocal_language, "ru")
        self.assertEqual(ready.plan.duration_s, 120)
        self.assertFalse(hasattr(ready.plan, "start_s"))
        self.assertFalse(hasattr(ready.plan, "end_s"))
        self.assertIsNone(self.context.pending_plan)
        self.assertEqual(lyrics_calls, ["42:2"])

        repeat = await run_turn(
            "да, заменить",
            self.context, model=FunctionModel(model), search=FakeCatalog({}), resolve_audio=FakeResolver({}),
            lyrics=lyrics,
        )
        self.assertEqual(repeat.kind, "ask")
        self.assertIsNone(repeat.plan)
        self.assertEqual(model.calls, 1)

    async def test_4_missing_lyrics_still_gives_a_plan_without_lyrics(self):
        catalog = FakeCatalog({
            "Группа крови": [track("42:1", "Группа крови", ("Кино",), "Релиз 1")],
        })
        resolver = FakeResolver({"42:1": "src1"})
        model = ScriptedModel([{"output": {
            "action": "ready",
            "operation": "restyle_by_text",
            "source_query": "Группа крови",
            "caption": "Warm vintage keys",
        }}])

        result = await run_turn(
            "Сделай «Группу крови» теплее",
            self.context, model=FunctionModel(model), search=catalog, resolve_audio=resolver,
            lyrics=lambda track_id: None,
        )
        self.assertEqual(result.kind, "ready", result)
        self.assertIsNone(result.plan.lyrics)
        self.assertEqual(model.calls, 1)

    async def test_5_unavailable_reference_asks_without_disclosing_candidates(self):
        self.context.selected = {
            "source": TrackRef(
                role="source", query="Группа крови", track_id="42:2", title="Группа крови",
                artists=("Кино",), audio_id="src2", resolved_duration_ms=200_000,
            ),
        }
        catalog = FakeCatalog({"Du hast": [track("77:1", "Du hast", ("Rammstein",), "Reise")]})
        resolver = FakeResolver({"77:1": "ref1"}, unavailable={"77:1"})
        model = ScriptedModel([
            {"tools": [("search_tracks", {"query": "Du hast"})]},
            {"output": {
                "action": "ready",
                "operation": "restyle_by_reference",
                "source_query": "Группа крови",
                "reference_query": "Du hast",
                "caption": "Industrial metal with heavy guitars",
            }},
        ])

        result = await run_turn(
            "В стиле «Du hast»",
            self.context, model=FunctionModel(model), search=catalog, resolve_audio=resolver,
            lyrics=lambda track_id: "Текст песни",
        )
        self.assertEqual(result.kind, "ask")
        self.assertEqual(result.ask_kind, AskKind.AUDIO_UNAVAILABLE)
        self.assertIsNone(result.plan)
        self.assertFalse(result.options)
        self.assertNotIn("Du hast", result.message)
        self.assertNotIn("reference", self.context.selected)
        self.assertEqual(catalog.calls, ["Du hast"])
        self.assertEqual([call[0] for call in resolver.calls], ["77:1"])
        self.assertEqual(model.calls, 2)

    async def test_6_real_track_match_shows_artists_release_and_one_version(self):
        catalog = FakeCatalog({
            "Группа крови": [
                track("42:1", "Группа крови", ("Кино",), "Релиз 1", version="Live"),
                track("42:2", "Группа крови", ("Кино",), "Релиз 2"),
            ],
        })
        resolver = FakeResolver({"42:1": "src1", "42:2": "src2"})
        model = ScriptedModel([
            {"tools": [("search_tracks", {"query": "Группа крови"})]},
            {"output": {
                "action": "ready",
                "operation": "restyle_by_text",
                "source_query": "Группа крови",
                "caption": "Warm vintage keys",
            }},
            {"output": {"number": None}},
        ])

        asked = await run_turn(
            "Сделай «Группу крови» теплее",
            self.context, model=FunctionModel(model), search=catalog, resolve_audio=resolver,
            lyrics=lambda track_id: "Текст песни",
        )
        self.assertEqual(asked.kind, "ask")
        self.assertEqual(asked.ask_kind, AskKind.TRACK_CHOICE)
        first = asked.options[0]
        self.assertEqual(first.track_id, "42:1")
        self.assertEqual(first.title, "Группа крови")
        self.assertEqual(first.version, "Live")
        self.assertEqual(first.artists, ("Кино",))
        self.assertEqual(first.release, "Релиз 1")
        self.assertIn("Кино — Группа крови (Live) | Релиз 1", first.label)
        self.assertEqual(first.label.count("(Live)"), 1)

        ready = await run_turn(
            "1", self.context, model=FunctionModel(model), search=catalog, resolve_audio=resolver,
            lyrics=lambda track_id: "Текст песни",
        )
        self.assertEqual(ready.kind, "ready")
        self.assertEqual(ready.plan.source_id, "src1")
        self.assertEqual(ready.plan.lyrics, "Текст песни")
        again = _option_from_ref(self.context.selected["source"], 1)
        self.assertIn("Кино — Группа крови (Live) | Релиз 1", again.label)
        self.assertEqual(again.label.count("(Live)"), 1)
        self.assertEqual(model.calls, 3)

    async def test_7_only_source_requires_a_choice(self):
        catalog = FakeCatalog({
            "Группа крови": [
                track("42:1", "Группа крови", ("Кино",), "Релиз 1"),
                track("42:2", "Группа крови", ("Кино",), "Релиз 2"),
            ],
            "Du hast": [
                track("77:1", "Du hast", ("Rammstein",), "Reise"),
                track("77:2", "Du hast", ("Rammstein",), "Live"),
            ],
        })
        resolver = FakeResolver({
            "42:1": "src1", "42:2": "src2", "77:1": "ref1", "77:2": "ref2",
        })
        model = ScriptedModel([
            {"tools": [
                ("search_tracks", {"query": "Группа крови"}),
                ("search_tracks", {"query": "Du hast"}),
            ]},
            {"output": {
                "action": "ready",
                "operation": "restyle_by_reference",
                "source_query": "Группа крови",
                "reference_query": "Du hast",
                "caption": "Aggressive industrial guitar tone",
            }},
            {"output": {"number": None}},
            {"output": {"number": 1}},
        ])

        first = await run_turn(
            "Сделай «Группу крови» в стиле «Du hast»",
            self.context, model=FunctionModel(model), search=catalog, resolve_audio=resolver,
            lyrics=lambda track_id: "Текст песни",
        )
        self.assertEqual(first.kind, "ask")
        self.assertEqual([option.track_id for option in first.options], ["42:1", "42:2"])

        self.assertEqual([choice.role for choice in self.context.pending_choices], ["source"])
        self.assertEqual(model.calls, 3)
        self.context = ConversationContext.model_validate_json(self.context.model_dump_json())
        self.assertEqual(resolver.calls, [])
        ready = await run_turn(
            "вторую", self.context, model=FunctionModel(model), search=catalog, resolve_audio=resolver,
            lyrics=lambda track_id: "Текст песни",
        )
        self.assertEqual(ready.kind, "ready")
        self.assertEqual(ready.plan.source_id, "src2")
        self.assertEqual(ready.plan.reference_id, "ref1")
        self.assertEqual(ready.plan.lyrics, "Текст песни")
        self.assertEqual(self.context.selected["source"].track_id, "42:2")
        self.assertEqual(self.context.selected["reference"].track_id, "77:1")
        self.assertEqual(catalog.calls, ["Группа крови", "Du hast"])
        self.assertEqual(model.calls, 4)

    async def test_style_reference_skips_source_and_unavailable_recordings(self):
        query = "Dave Brubeck Take Five"
        source = track("1:1", "Группа крови", ("Кино",), "Альбом")
        catalog = FakeCatalog({
            "Группа крови": [source],
            query: [source, track("2:1", "Take Five", ("Dave Brubeck",), "Live"),
                    track("2:2", "Take Five", ("Dave Brubeck",), "Time Out")],
        })
        resolver = FakeResolver({"1:1": "src", "2:2": "jazz"}, unavailable={"2:1"})
        decision = {"action": "ready", "operation": "restyle_by_reference",
                    "source_query": "Группа крови", "reference_query": query,
                    "caption": "Cool jazz with brushed drums"}
        model = FunctionModel(ScriptedModel([{"output": decision}, {"output": {"number": 2}}]))
        result = await run_turn(
            "Сделай Группу крови в стиле джаз", self.context, model=model,
            search=catalog, resolve_audio=resolver, lyrics=lambda _: "Текст песни",
        )
        self.assertEqual(result.kind, "ready")
        self.assertEqual(result.plan.reference_id, "jazz")
        self.assertEqual(result.plan.caption, decision["caption"])
        self.assertEqual(catalog.calls, ["Группа крови", query])
        self.assertEqual([call[0] for call in resolver.calls], ["1:1", "2:1", "2:2"])
        self.assertFalse(self.context.pending_choices)

    async def test_hidden_reference_uses_selected_release_before_catalog_order(self):
        catalog = FakeCatalog({
            "Source": [track("1:1", "Source", ("A",), "Album")],
            "Example": [track("2:1", "Example", ("B",), "Live"),
                        track("2:2", "Example", ("B",), "Studio")],
        })
        resolver = FakeResolver({"1:1": "src", "2:1": "live", "2:2": "studio"})
        scripted = ScriptedModel([
            {"output": {"action": "ready", "operation": "restyle_by_reference",
                        "source_query": "Source", "reference_query": "Example", "caption": "Jazz"}},
            {"output": {"number": 2}},
        ])
        result = await run_turn("Сделай Source в стиле Example", self.context,
                                model=FunctionModel(scripted), search=catalog, resolve_audio=resolver,
                                lyrics=lambda _: "Текст песни")
        self.assertEqual(result.plan.reference_id, "studio")
        self.assertEqual([call[0] for call in resolver.calls], ["1:1", "2:2"])
        self.assertFalse(result.options)
        self.assertFalse(self.context.pending_choices)

    async def test_rejected_reference_asks_for_style_but_failure_keeps_fallback(self):
        catalog = FakeCatalog({
            "Source": [track("1:1", "Source", ("A",), "Album")],
            "Private": [track("2:1", "Example", ("B",), "Live"),
                        track("2:2", "Example", ("B",), "Studio")],
        })
        decision = {"action": "ready", "operation": "restyle_by_reference",
                    "source_query": "Source", "reference_query": "Private", "caption": "Jazz"}
        for number in (None, 99):
            with self.subTest(number=number):
                context = ConversationContext()
                resolver = FakeResolver({"1:1": "src", "2:1": "fallback"})
                model = FunctionModel(ScriptedModel([{"output": decision}, {"output": {"number": number}}]))
                result = await run_turn("Сделай в стиле джаз", context, model=model, search=catalog,
                                        resolve_audio=resolver, lyrics=lambda _: "Текст песни")
                self.assertFalse(context.pending_choices)
                self.assertFalse(result.options)
                if number is None:
                    self.assertEqual(result.kind, "ask")
                    self.assertIn("Уточните стиль", result.message)
                    self.assertNotIn("Private", result.message)
                    self.assertFalse(resolver.calls)
                else:
                    self.assertEqual(result.plan.reference_id, "fallback")

    async def test_source_error_does_not_expose_hidden_reference_on_number(self):
        catalog = FakeCatalog({
            "Source": [track("1:1", "Source", ("A",), "Album"), track("1:2", "Source", ("A",), "Live")],
            "Private": [track("2:1", "Secret", ("B",), "Album")],
        })
        scripted = ScriptedModel([
            {"output": {"action": "ready", "operation": "restyle_by_reference",
                        "source_query": "Source", "reference_query": "Private", "caption": "Jazz"}},
            {"output": {"number": None}},
            {"output": {"action": "ask", "reason": "Уточните запрос."}},
        ])
        model = FunctionModel(scripted)
        resolver = FakeResolver({}, broken={"1:2"})
        first = await run_turn("Обработай Source", self.context, model=model, search=catalog, resolve_audio=resolver)
        self.assertEqual(first.ask_kind, AskKind.TRACK_CHOICE)
        failed = await run_turn("2", self.context, model=model, search=catalog, resolve_audio=resolver)
        self.assertEqual(failed.kind, "error")
        self.assertFalse(self.context.pending_choices)
        # Совместимость с сохранённым до исправления чатом с образцом в очереди.
        state = self.context.model_dump(mode="json")
        state["pending_choices"] = [{
            "role": "reference", "query": "Private", "draft": {"operation": "restyle_by_reference"},
            "options": [{"number": 1, "label": "Secret", "track_id": "2:1"}],
        }]
        self.context = ConversationContext.model_validate(state)
        again = await run_turn("9", self.context, model=model, search=catalog)
        self.assertFalse(again.options)
        self.assertNotIn("Private", again.message)
        self.assertEqual(scripted.calls, 3)

    async def test_empty_reference_search_keeps_query_private(self):
        query = "Dave Brubeck Take Five"
        catalog = FakeCatalog({"Исходник": [track("1:1", "Исходник", ("Группа",), "Альбом")]})
        model = FunctionModel(ScriptedModel([{"output": {
            "action": "ready", "operation": "restyle_by_reference", "source_query": "Исходник",
            "reference_query": query, "caption": "Cool jazz",
        }}]))
        result = await run_turn("Сделай джазовый кавер", self.context, model=model,
                                search=catalog, resolve_audio=FakeResolver({"1:1": "src"}))
        self.assertEqual(result.ask_kind, AskKind.AUDIO_UNAVAILABLE)
        self.assertNotIn(query, result.message)
        self.assertFalse(result.options)
        self.assertFalse(self.context.pending_choices)

    async def test_8_change_source_is_new_request_and_old_plan_cannot_confirm(self):
        self.context.selected = {
            "source": TrackRef(
                role="source", query="Старый исходник", track_id="42:1", title="Старый исходник",
                artists=("Кино",), audio_id="src1", resolved_duration_ms=120_000,
            ),
        }
        catalog = FakeCatalog({
            "Новый исходник": [track("42:9", "Новый исходник", ("Кино",), "Релиз 3")],
        })
        resolver = FakeResolver({"42:9": "src9"})
        model = ScriptedModel([
            {"output": {
                "action": "ready",
                "operation": "repaint",
                "caption": "Add a short riff",
                "start_s": 32,
                "end_s": 48,
            }},
            {"tools": [("search_tracks", {"query": "Новый исходник"})]},
            {"output": {
                "action": "ready",
                "operation": "restyle_by_text",
                "source_query": "Новый исходник",
                "caption": "Soft piano texture",
            }},
        ])
        lyrics = lambda track_id: "Текст песни"

        first = await run_turn(
            "С 32-й по 48-ю добавь рифф",
            self.context, model=FunctionModel(model), search=catalog, resolve_audio=resolver,
            lyrics=lyrics,
        )
        self.assertEqual(first.kind, "ready")
        self.assertEqual(first.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(first.plan.source_id, "src1")

        changed = await run_turn(
            "Давай поменяем исходный трек",
            self.context, model=FunctionModel(model), search=catalog, resolve_audio=resolver,
            lyrics=lyrics,
        )
        self.assertEqual(changed.kind, "ready")
        self.assertEqual(changed.plan.operation, Operation.RESTYLE_BY_TEXT)
        self.assertEqual(changed.plan.source_id, "src9")
        self.assertEqual(changed.plan.caption, "Soft piano texture")
        self.assertEqual(self.context.selected["source"].track_id, "42:9")
        self.assertIsNone(self.context.pending_plan)
        self.assertEqual(model.calls, 3)

        repeated = await run_turn(
            "да, заменить ab12cd34",
            self.context, model=FunctionModel(model), search=catalog, resolve_audio=resolver,
            lyrics=lyrics,
        )
        self.assertEqual(repeated.kind, "ask")
        self.assertIsNone(repeated.plan)
        self.assertEqual(model.calls, 3)


if __name__ == "__main__":
    unittest.main()
