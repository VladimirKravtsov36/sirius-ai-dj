"""Адаптер LlmAgent: TurnResult → AgentReply и e2e через /turns с FunctionModel.

Сеть и GPU не используются: модель — FunctionModel со сценарием, поиск/скачивание
— подменные каталог и резолвер, ACE-Step — FakeAceStep из conftest.
"""

from __future__ import annotations

import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic_ai.models.function import FunctionModel  # noqa: E402

import ravix.main as main_module  # noqa: E402
from agent.outputs import AudioRef, ChoiceOption, EditPlan, Operation, TurnResult  # noqa: E402
from ravix.agent.llm import (  # noqa: E402
    MIX_NOT_IN_MVP,
    PROMPT_LIMIT,
    REFERENCE_REQUIRED,
    STATE_KEY,
    LlmAgent,
    _cover_plan_reply,
    _text_reply,
)
from tests.test_agent import FakeCatalog, FakeResolver, ScriptedModel, track  # noqa: E402
from tests.conftest import (  # noqa: E402
    PASSWORD,
    login_async,
    make_chat_async,
    wait_release_async,
)

CAPTION = "Jazz trio arrangement with upright bass and brushed drums, warm swing feel"

READY_WITH_REFERENCE = {"output": {
    "action": "ready", "operation": "restyle_by_reference",
    "source_query": "Демо Знаешь ли ты", "reference_query": "Demo Jazz",
    "caption": CAPTION,
}}


def cover_plan(**overrides) -> EditPlan:
    fields = {
        "operation": Operation.RESTYLE_BY_REFERENCE,
        "source_id": "trk-src-ru",
        "caption": "Jazz trio, upright bass, brushed drums",
        "reference_id": "trk-ref-jazz",
        "vocal_language": "ru",
        "duration_s": 6,
    }
    fields.update(overrides)
    return EditPlan(**fields)


class TestMapping:
    """TurnResult → AgentReply без сети: чистый маппинг."""

    def test_cover_plan_maps_to_ravix_plan(self):
        reply = _cover_plan_reply(cover_plan(), "trk-ref-jazz")
        assert reply.kind == "cover_plan"
        assert reply.plan is not None
        assert reply.plan.src_track_id == "trk-src-ru"
        assert reply.plan.reference_track_id == "trk-ref-jazz"
        assert reply.plan.prompt == "Jazz trio, upright bass, brushed drums"

    def test_prompt_truncated_to_limit(self):
        # EditPlan валидатор сам отвергает >512; адаптер режет на всякий случай
        # (защита от будущих правок валидатора), поэтому план без валидации.
        plan = EditPlan.model_construct(
            operation=Operation.RESTYLE_BY_REFERENCE, source_id="trk-src-ru",
            caption="x" * 700, reference_id="trk-ref-jazz",
            vocal_language="ru", duration_s=6)
        reply = _cover_plan_reply(plan, "trk-ref-jazz")
        assert reply.kind == "cover_plan"
        assert len(reply.plan.prompt) == PROMPT_LIMIT

    def test_mix_tracks_refused(self):
        plan = cover_plan(operation=Operation.MIX_TRACKS, caption=None,
                          vocal_language=None, duration_s=None)
        reply = _text_reply(TurnResult(kind="ready", message="", plan=plan))
        assert reply.kind == "reply"
        assert reply.text == MIX_NOT_IN_MVP

    def test_ask_and_error_pass_message(self):
        ask = _text_reply(TurnResult(kind="ask", message="Какой трек взять за исходник?"))
        assert ask.kind == "reply" and "исходник" in ask.text
        error = _text_reply(TurnResult(kind="error", message="Модель недоступна, попробуйте позже."))
        assert error.kind == "reply" and "Модель недоступна" in error.text

    def test_ask_options_listed_with_numbers(self):
        """Варианты записи видны в сообщении: версии различимы (ревью P1)."""
        ask = _text_reply(TurnResult(
            kind="ask", message="Выберите номер записи.",
            options=[
                ChoiceOption(number=1, label="Кино — Группа крови | Студийная | 3:20"),
                ChoiceOption(number=2, label="Кино — Группа крови | Концертная | 4:01"),
            ],
        ))
        assert ask.kind == "reply"
        assert "1. Кино — Группа крови | Студийная" in ask.text
        assert "2. Кино — Группа крови | Концертная" in ask.text


class TestReferencePick:
    """Без референса агент сам подбирает запись по описанию стиля (ревью P1)."""

    def agent(self, catalog, resolver):
        return LlmAgent(FunctionModel(ScriptedModel([READY_WITH_REFERENCE])),
                        search=catalog, resolve_audio=resolver,
                        lyrics=lambda _: "текст")

    @pytest.mark.anyio
    async def test_picks_resolved_reference_different_from_source(self):
        from yandex_music_download import AudioUnavailableError

        caption = CAPTION
        catalog = FakeCatalog({caption: [track("r:bad", "Jazz Loop", ("Trio",), "Релиз"),
                                         track("r:ok", "Jazz Demo", ("Trio",), "Релиз")]})

        calls: list[str] = []

        def resolver(track_id, *, duration_ms=None):
            calls.append(track_id)
            if track_id == "r:bad":
                raise AudioUnavailableError("тихая запись")
            return AudioRef(audio_id="trk-ref-jazz", duration_ms=duration_ms, track_id=track_id)

        plan = cover_plan(operation=Operation.RESTYLE_BY_TEXT, reference_id=None,
                          caption=caption)
        reply = await self.agent(catalog, resolver)._cover_reply(plan)
        assert reply.kind == "cover_plan"
        assert reply.plan.reference_track_id == "trk-ref-jazz"
        assert reply.plan.src_track_id == "trk-src-ru"
        assert calls == ["r:bad", "r:ok"]  # тихая запись пропущена

    @pytest.mark.anyio
    async def test_without_candidates_asks_for_reference(self):
        plan = cover_plan(operation=Operation.RESTYLE_BY_TEXT, reference_id=None)
        reply = await self.agent(FakeCatalog({}), FakeResolver({}))._cover_reply(plan)
        assert reply.kind == "reply"
        assert reply.text == REFERENCE_REQUIRED

    @pytest.mark.anyio
    async def test_named_reference_is_kept(self):
        plan = cover_plan()  # reference_id задан ядром
        reply = await self.agent(FakeCatalog({}), FakeResolver({}))._cover_reply(plan)
        assert reply.kind == "cover_plan"
        assert reply.plan.reference_track_id == "trk-ref-jazz"


class TestStartup:
    """Запуск приложения с реальным агентом без подмен build_llm_agent (ревью P0)."""

    @pytest.fixture(autouse=True)
    def isolated_config(self, monkeypatch):
        for name in ("OPENROUTER_API_KEY", "LLM_PROVIDER", "LLM_MODEL", "LLM_FALLBACK_MODEL", "LLM_TIMEOUT"):
            monkeypatch.delenv(name, raising=False)

    def test_llm_mode_with_key_builds_catalog_agent(self, data_root, monkeypatch):
        from ravix.agent.llm import LlmAgent, build_llm_agent
        from ravix.storage.files import Storage

        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        settings = main_module.Settings(data_root=str(data_root), password=PASSWORD,
                                        ace_url="http://ace.test", ace_key="", agent_mode="llm")
        agent = build_llm_agent(settings, Storage(data_root))
        assert isinstance(agent, LlmAgent)
        assert agent._model.model_name == "google/gemini-3.8-flash"
        assert agent._fallback.model_name == "nvidia/nemotron-3.5-super-vl:free"
        assert agent._model_timeout == 20

    def test_llm_mode_app_serves(self, data_root, monkeypatch):
        """create_app с RAVIX_AGENT=llm и ключом: без ModuleNotFoundError."""
        from fastapi.testclient import TestClient

        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        settings = main_module.Settings(data_root=str(data_root), password=PASSWORD,
                                        ace_url="http://ace.test", ace_key="",
                                        tmp_root=str(data_root.parent / "tmp"),
                                        poll_interval=0.05, agent_mode="llm")
        with TestClient(main_module.create_app(settings)) as client:
            login_async_sync(client)

    def test_auto_mode_without_key_falls_back_to_stub(self, data_root):
        from fastapi.testclient import TestClient

        settings = main_module.Settings(data_root=str(data_root), password=PASSWORD,
                                        ace_url="http://ace.test", ace_key="",
                                        tmp_root=str(data_root.parent / "tmp"), agent_mode="auto")
        assert main_module.build_llm_agent(settings, None) is None
        with TestClient(main_module.create_app(settings)) as client:
            login_async_sync(client)


def login_async_sync(client) -> None:
    response = client.post("/login", json={"password": PASSWORD})
    assert response.status_code == 200


class TestStatePersistence:
    """Состояние диалога живёт в chat[agent_state] между ходами адаптера."""

    @pytest.mark.anyio
    async def test_choice_resolved_on_next_turn(self):
        catalog = FakeCatalog({
            "Демо Знаешь ли ты": [
                track("y:1", "Знаешь ли ты", ("Демо",), "Альбом"),
                track("y:2", "Знаешь ли ты", ("Демо",), "Сингл"),
            ],
            "Demo Jazz": [track("y:ref", "Jazz Demo Loop", ("Demo Trio",), "Релиз")],
        })
        resolver = FakeResolver({"y:2": "trk-src-ru", "y:ref": "trk-ref-jazz"})
        lyrics = lambda track_id: "Знаешь ли ты, ночью долгой"  # noqa: E731
        agent = LlmAgent(FunctionModel(ScriptedModel([READY_WITH_REFERENCE, {"output": {"number": None}}])),
                         search=catalog, resolve_audio=resolver, lyrics=lyrics)
        chat: dict = {}

        first = await agent.run_turn("Сделай Знаешь ли ты Демо джазовой как Demo Jazz", chat)
        assert first.kind == "reply"
        assert "Выберите" in first.text
        assert [item["number"] for item in first.choices] == [1, 2]
        assert all(item["title"] and "track_id" not in item for item in first.choices)
        assert STATE_KEY in chat

        second = await agent.run_turn("2", chat)
        assert second.kind == "cover_plan"
        assert second.plan.src_track_id == "trk-src-ru"
        assert second.plan.reference_track_id == "trk-ref-jazz"
        # Ядро передаёт резолверу длительность выбранной записи (мс из каталога).
        assert resolver.calls == [("y:2", 200_000), ("y:ref", 200_000)]


@pytest.fixture()
def llm_app(fake_ace, monkeypatch):
    """Приложение с LlmAgent на FunctionModel и подменными IO вместо Яндекса."""
    catalog = FakeCatalog({
        "Демо Знаешь ли ты": [track("y:src", "Знаешь ли ты", ("Демо",), "Альбом", 6000)],
        "Demo Jazz": [track("y:ref", "Jazz Demo Loop", ("Demo Trio",), "Релиз", 6000)],
    })
    resolver = FakeResolver({"y:src": "trk-src-ru", "y:ref": "trk-ref-jazz"})
    lyrics = lambda track_id: "Знаешь ли ты, ночью долгой\nНе гаснет свет в окне."  # noqa: E731

    agent = LlmAgent(FunctionModel(ScriptedModel([READY_WITH_REFERENCE])),
                     search=catalog, resolve_audio=resolver, lyrics=lyrics)
    monkeypatch.setattr(main_module, "build_llm_agent", lambda settings, storage, fallback: agent)
    return agent


@asynccontextmanager
async def drive_llm_app(settings, fake_ace, monkeypatch, agent, lyrics_service=None):
    """Как drive_app, но с LLM-агентом вместо заглушки."""
    import httpx

    monkeypatch.setattr(main_module, "build_llm_agent", lambda s, storage, fallback: agent)

    def patched_client(base_url, api_key, **kwargs):
        kwargs["transport"] = fake_ace.transport()
        from ravix.acestep_client import AceStepClient
        return AceStepClient(base_url, api_key, **kwargs)

    monkeypatch.setattr(main_module, "AceStepClient", patched_client)
    app = main_module.create_app(settings, lyrics_service=lyrics_service)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as async_client:
            yield async_client


async def wait_cover_done(client, chat_id: str, timeout: float = 5.0) -> dict:
    """Опрос чата до завершения cover-события (done или failed)."""
    import asyncio

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chat = (await client.get(f"/chats/{chat_id}")).json()
        covers = [e for e in chat["events"] if e.get("type") == "cover"]
        if covers and covers[-1].get("status") in ("done", "failed"):
            return covers[-1]
        await asyncio.sleep(0.05)
    raise TimeoutError("Задача не завершилась")


class TestEndToEnd:
    """Полный ход: сообщение → LLM-план → задача на FakeAceStep → готовый трек."""

    @pytest.mark.anyio
    async def test_message_reaches_gpu_and_player(self, settings, fake_ace, monkeypatch, llm_app):
        import asyncio

        async with drive_llm_app(settings, fake_ace, monkeypatch, llm_app) as client:
            await login_async(client)
            chat_id = await make_chat_async(client)
            view = (await client.post("/turns", json={
                "chat_id": chat_id,
                "message": "Сделай Знаешь ли ты Демо джазовой как Demo Jazz",
            })).json()

            cover = [e for e in view["events"] if e.get("type") == "cover"][-1]
            assert cover["status"] == "running"
            assert view["active_job"]["status"] == "running"

            await wait_release_async(fake_ace)
            payload = fake_ace.release_payloads[0]
            assert payload["prompt"] == CAPTION
            assert payload["vocal_language"] == "ru"
            assert payload["src_audio_path"].endswith("source.wav")
            assert payload["reference_audio_path"].endswith("reference.wav")

            done = await wait_cover_done(client, chat_id)
            assert done["status"] == "done"

            audio_id = done["result_audio_id"]
            audio = await client.get(f"/audio/{audio_id}")
            assert audio.status_code == 200
            assert audio.headers["content-type"].startswith("audio/wav")

    @pytest.mark.anyio
    async def test_missing_lyrics_transcribed_automatically(self, settings, fake_ace, monkeypatch):
        from tests.helpers import FakeLyricsService

        catalog = FakeCatalog({
            "Демо Знаешь ли ты": [track("y:src", "Знаешь ли ты", ("Демо",), "Альбом", 6000)],
            "Demo Jazz": [track("y:ref", "Jazz Demo Loop", ("Demo Trio",), "Релиз", 6000)],
        })
        # Исходник без текста в каталоге (trk-no-lyrics сеется без lyrics.txt).
        resolver = FakeResolver({"y:src": "trk-no-lyrics", "y:ref": "trk-ref-jazz"})
        agent = LlmAgent(FunctionModel(ScriptedModel([READY_WITH_REFERENCE])),
                         search=catalog, resolve_audio=resolver, lyrics=lambda _: None)
        service = FakeLyricsService("Snow falls over the silent city")

        async with drive_llm_app(settings, fake_ace, monkeypatch, agent,
                                 lyrics_service=service) as client:
            await login_async(client)
            chat_id = await make_chat_async(client)
            view = (await client.post("/turns", json={
                "chat_id": chat_id,
                "message": "Сделай Знаешь ли ты Демо джазовой как Demo Jazz",
            })).json()

            assert service.calls == ["trk-no-lyrics"]
            cover = [e for e in view["events"] if e.get("type") == "cover"][-1]
            assert cover["status"] == "running"
            assert not [e for e in view["events"] if e.get("status") == "needs_input"]
            assert "pending_request" not in view
            assert view["active_job"]["status"] == "running"

            await wait_release_async(fake_ace)
            payload = fake_ace.release_payloads[0]
            assert payload["lyrics"] == "Snow falls over the silent city"

            done = await wait_cover_done(client, chat_id)
            assert done["status"] == "done"

    @pytest.mark.anyio
    async def test_model_failure_leaves_readable_reply(self, settings, fake_ace, monkeypatch):
        from pydantic_ai.exceptions import ModelHTTPError
        from pydantic_ai.models.function import AgentInfo
        from pydantic_ai.messages import ModelMessage, ModelResponse

        def broken(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            raise ModelHTTPError(429, "test-model", {"detail": "quota"})

        agent = LlmAgent(FunctionModel(broken),
                         search=FakeCatalog({}), resolve_audio=FakeResolver({}),
                         lyrics=lambda _: None)
        async with drive_llm_app(settings, fake_ace, monkeypatch, agent) as client:
            await login_async(client)
            chat_id = await make_chat_async(client)
            view = (await client.post("/turns", json={
                "chat_id": chat_id, "message": "Сделай что-нибудь джазовое",
            })).json()
            replies = [e for e in view["events"] if e.get("type") == "assistant"]
            # Понятное сообщение вместо падения; служебных деталей нет.
            assert replies and replies[-1]["text"]
            assert "quota" not in replies[-1]["text"]
            assert fake_ace.release_payloads == []
