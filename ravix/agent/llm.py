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
- маппит результат: cover-план → `cover_plan`, остальное → текст в чат;
- «нет слов исходника» сюда не попадает: план без лирики уходит на сервер, и
  существующий needs_input/pending_request (`ravix/main.py`) срабатывает как
  раньше — механику не дублируем;
- сведение (mix_tracks) вне MVP (план Гоши, блок «Не входит в MVP»);
- кавер без образца не запускаем (пункт 5.1: без выбора референса не берём).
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
        from .catalog import Catalog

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
        return _to_reply(result)


def _to_reply(result: TurnResult) -> AgentReply:
    """TurnResult ядра → ответ протокола ravix."""
    if result.kind == "ready" and result.plan is not None:
        plan = result.plan
        if plan.operation.is_cover:
            if not plan.reference_id:
                return AgentReply(kind="reply", text=REFERENCE_REQUIRED)
            return AgentReply(
                kind="cover_plan",
                plan=CoverPlan(
                    src_track_id=plan.source_id,
                    prompt=(plan.caption or "")[:PROMPT_LIMIT],
                    reference_track_id=plan.reference_id,
                ),
            )
        if plan.operation is Operation.MIX_TRACKS:
            return AgentReply(kind="reply", text=MIX_NOT_IN_MVP)
    return AgentReply(kind="reply", text=result.message or "")
