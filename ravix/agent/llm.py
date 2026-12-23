"""Реальный агент (пакет `agent/`) за протоколом ravix (`protocol.py`).

Стык двух архитектур: ядро агента Гоши возвращает `TurnResult` (ask/confirm/
ready/error) и хранит своё состояние в `ConversationContext`, серверу ravix
нужен `AgentReply` (reply/cover_plan) и словарь чата. Адаптер:

- держит `ConversationContext` в ключе `agent_state` словаря чата — состояние
  переживает рестарт вместе с чатом (Storage.save_chat сохраняет весь dict);
- внедряет IO поиска/скачивания/лирики (Яндекс), в тестах подменяются.
  Важно: `EditPlan.source_id` ядра — это `AudioRef.audio_id` резолвера, поэтому
  резолвер обязан возвращать `audio_id == track_id` каталога ravix, иначе
  `cover_plan` промахнётся мимо Storage (проверяется в tests/test_llm_agent.py);
- маппит результат: cover-план → `cover_plan`, остальное → текст в чат, с
  нумерованным списком вариантов при выборе записи;
- «нет слов исходника» сюда не попадает: план без лирики уходит на сервер, и
  существующий needs_input/pending_request (`ravix/main.py`) срабатывает как
  раньше — механику не дублируем;
- сведение (mix_tracks) вне MVP (план Гоши, блок «Не входит в MVP»);
- кавер без образца: агент сам подбирает запись по описанию стиля (доска,
  блок 02 «Как агент выбирает образец»); если подбор не удался — просит
  назвать образец вручную (пункт 5.1: без выбора референс не берём).
"""

from __future__ import annotations

from typing import Any, Sequence

from pydantic_ai.models import Model

from agent import ConversationContext, Operation, run_turn
from agent.outputs import TurnResult
from agent.runtime import MODEL_TIMEOUT_S
from agent.session import LyricsFn, ResolverFn, SearchFn

from .protocol import AgentReply, CoverPlan

PROMPT_LIMIT = 512  # тот же контракт, что у заглушки (пункт 5.2 Гоши)
STATE_KEY = "agent_state"  # ключ словаря чата с состоянием ConversationContext
REFERENCE_PICKS = 5  # сколько кандидатов пробуем при автоподборе образца

MIX_NOT_IN_MVP = (
    "Сведение двух треков пока не входит в MVP. Могу сделать кавер: назовите "
    "исходник, образец звучания и как должна звучать новая версия."
)
REFERENCE_REQUIRED = (
    "Нужен образец звучания: назовите трек-референс или выберите один из "
    "найденных — без него кавер не запускаю."
)


def build_llm_agent(settings, storage=None) -> LlmAgent | None:
    """Собрать агента из настроек; None — брать StubAgent.

    Режим RAVIX_AGENT: `auto` (по умолчанию) — LLM при наличии ключей моделей,
    иначе заглушка; `llm` — требует ключи (OPENROUTER_API_KEY/GEMINI_API_KEY),
    без них ошибка запуска; `stub` — всегда заглушка (отладка сервера).

    IO: с Storage — Яндекс-каталог ravix (поиск/импорт/текст с диска); без
    Storage — провайдеры пакета agent (для скриптов и отладки без каталога).
    """
    from agent.runtime import turn_models

    mode = settings.agent_mode
    if mode == "stub":
        return None
    first, fallbacks = turn_models()
    if first is None:
        if mode == "llm":
            raise RuntimeError(
                "RAVIX_AGENT=llm, но ключей моделей нет: задайте "
                "OPENROUTER_API_KEY или GEMINI_API_KEY")
        return None
    if storage is not None:
        from ..catalog import Catalog

        catalog = Catalog(storage)
        search = catalog.search
        resolve_audio = catalog.import_track
        lyrics = lambda track_id: storage.get_lyrics(track_id)  # noqa: E731
    else:
        from agent.providers import default_lyrics, default_resolve_audio, default_search

        search = default_search
        resolve_audio = default_resolve_audio
        lyrics = default_lyrics
    return LlmAgent(
        first,
        fallback_models=fallbacks,
        search=search,
        resolve_audio=resolve_audio,
        lyrics=lyrics,
        model_timeout=MODEL_TIMEOUT_S,
    )


class LlmAgent:
    """Асинхронная реализация протокола Agent поверх `agent.core.run_turn`."""

    def __init__(
        self,
        model: Model,
        *,
        search: SearchFn,
        resolve_audio: ResolverFn,
        lyrics: LyricsFn,
        fallback_models: Sequence[Model] = (),
        model_timeout: float | None = MODEL_TIMEOUT_S,
    ) -> None:
        self._model = model
        self._fallbacks = tuple(fallback_models)
        self._search = search
        self._resolve_audio = resolve_audio
        self._lyrics = lyrics
        self._model_timeout = model_timeout

    async def run_turn(self, message: str, chat: dict[str, Any]) -> AgentReply:
        raw_state = chat.get(STATE_KEY)
        context = (ConversationContext.model_validate(raw_state)
                   if raw_state else ConversationContext())
        result = await run_turn(
            message, context,
            model=self._model,
            fallback_models=self._fallbacks,
            model_timeout=self._model_timeout,
            search=self._search,
            resolve_audio=self._resolve_audio,
            lyrics=self._lyrics,
        )
        chat[STATE_KEY] = context.model_dump(mode="json")
        if result.kind == "ready" and result.plan is not None:
            plan = result.plan
            if plan.operation.is_cover:
                return await self._cover_reply(plan)
        return _text_reply(result)

    async def _cover_reply(self, plan) -> AgentReply:
        """cover-план → cover_plan; без референса подбираем по стилю (доска 02).

        Кандидаты из поиска по описанию звучания резолвим по очереди: тихая или
        недоступная запись пропускается; образец не может совпадать с исходником.
        Ничего подходящего не нашлось — просим образец вручную.
        """
        caption = (plan.caption or "").strip()
        if plan.reference_id:
            return _cover_plan_reply(plan, plan.reference_id)
        if not caption:
            return AgentReply(kind="reply", text=REFERENCE_REQUIRED)
        try:
            matches = list(self._search(caption))[:REFERENCE_PICKS]
        except Exception:  # noqa: BLE001 - сбой поиска не роняет ход
            matches = []
        for match in matches:
            try:
                ref = self._resolve_audio(match.track_id, duration_ms=match.duration_ms)
            except Exception:  # noqa: BLE001 - пробуем следующую запись
                continue
            if ref.audio_id and ref.audio_id != plan.source_id:
                return _cover_plan_reply(plan, ref.audio_id)
        return AgentReply(kind="reply", text=REFERENCE_REQUIRED)


def _cover_plan_reply(plan, reference_id: str) -> AgentReply:
    return AgentReply(
        kind="cover_plan",
        plan=CoverPlan(
            src_track_id=plan.source_id,
            prompt=(plan.caption or "")[:PROMPT_LIMIT],
            reference_track_id=reference_id,
        ),
    )


def _text_reply(result: TurnResult) -> AgentReply:
    """ask/confirm/error/готовый не-cover план → текст, варианты — списком."""
    if result.kind == "ready" and result.plan is not None \
            and result.plan.operation is Operation.MIX_TRACKS:
        return AgentReply(kind="reply", text=MIX_NOT_IN_MVP)
    text = result.message or ""
    if result.kind == "ask" and result.options:
        lines = [f"{option.number}. {option.label}" for option in result.options]
        text = "\n".join([text, *lines])
    return AgentReply(kind="reply", text=text)
