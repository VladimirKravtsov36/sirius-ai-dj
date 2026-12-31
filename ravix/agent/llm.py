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
- «нет слов исходника»: сервер сам получает текст (Яндекс → Whisper → LLM),
  при замене слов исходник нужен до второго запроса к модели, для кавера —
  при запуске генерации. При сбое возвращается статус lyrics_failed.
- команды сведения обрабатывает сервер до запуска LLM;
- кавер без образца: агент сам подбирает запись по описанию стиля (доска,
  блок 02 «Как агент выбирает образец»); если подбор не удался — просит
  назвать образец вручную (пункт 5.1: без выбора референс не берём).
"""

from __future__ import annotations

from typing import Any

from pydantic_ai.models import Model

from agent import ConversationContext, Operation, run_turn
from agent.outputs import AskKind, TurnResult
from agent.runtime import DEFAULT_TIMEOUT, load_models
from agent.session import LyricsFallback, LyricsFn, ResolverFn, SearchFn

from .protocol import AgentReply, CoverPlan

PROMPT_LIMIT = 512  # тот же контракт, что у заглушки (пункт 5.2 Гоши)
STATE_KEY = "agent_state"  # ключ словаря чата с состоянием ConversationContext
REFERENCE_PICKS = 5  # сколько кандидатов пробуем при автоподборе образца

MIX_NOT_IN_MVP = "Напишите «Сведи» и два названия из ваших записей или прикрепите два файла."
REFERENCE_REQUIRED = (
    "Нужен образец звучания: назовите трек-референс или выберите один из "
    "найденных — без него кавер не запускаю."
)


def build_llm_agent(settings, storage=None, lyrics_fallback: LyricsFallback | None = None) -> LlmAgent | None:
    """Собрать агента из настроек; None — брать StubAgent.

    В режиме auto отсутствие ключа выбранного провайдера включает заглушку.
    В режиме llm ключ обязателен. Режим stub не читает настройки моделей.
    """
    if settings.agent_mode == "stub":
        return None
    models = load_models(required=settings.agent_mode == "llm")
    if models is None:
        return None
    if storage is not None:
        from ..catalog import Catalog, local_track_id

        catalog = Catalog(storage)
        search = catalog.search
        resolve_audio = catalog.import_track

        def lyrics(track_id: str) -> str | None:
            # ID бывают внешние (123:678 из Я.Музыки — их отдаёт поиск) и
            # локальные (ya-123-678 из Storage — так их сохраняет импорт).
            # get_lyrics кидает ValueError на двоеточии — поэтому прямой
            # вызов в try, затем маппинг на локальный ID (ревью P1).
            try:
                direct = storage.get_lyrics(track_id)
            except (ValueError, OSError):
                direct = None
            return direct or storage.get_lyrics(local_track_id(track_id))
    else:
        from agent.providers import default_lyrics, default_resolve_audio, default_search

        search = default_search
        resolve_audio = default_resolve_audio
        lyrics = default_lyrics
    return LlmAgent(
        models.primary,
        fallback_model=models.fallback,
        search=search,
        resolve_audio=resolve_audio,
        lyrics=lyrics,
        lyrics_fallback=lyrics_fallback,
        model_timeout=models.timeout,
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
        lyrics_fallback: LyricsFallback | None = None,
        fallback_model: Model | None = None,
        model_timeout: float | None = DEFAULT_TIMEOUT,
    ) -> None:
        self._model = model
        self._fallback = fallback_model
        self._search = search
        self._resolve_audio = resolve_audio
        self._lyrics = lyrics
        self._lyrics_fallback = lyrics_fallback
        self._model_timeout = model_timeout

    async def run_turn(self, message: str, chat: dict[str, Any]) -> AgentReply:
        raw_state = chat.get(STATE_KEY)
        context = (ConversationContext.model_validate(raw_state)
                   if raw_state else ConversationContext())
        result = await run_turn(
            message, context,
            model=self._model,
            fallback_model=self._fallback,
            model_timeout=self._model_timeout,
            search=self._search,
            resolve_audio=self._resolve_audio,
            lyrics=self._lyrics,
            lyrics_fallback=self._lyrics_fallback,
        )
        chat[STATE_KEY] = context.model_dump(mode="json")
        if result.kind == "ready" and result.plan is not None:
            plan = result.plan
            if plan.operation is Operation.RELYRICS_BY_TEXT:
                # Замена только слов: один исходник, без референса и подбора
                # образца; новый текст уходит в план как есть.
                return _cover_plan_reply(plan, None)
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


def _cover_plan_reply(plan, reference_id: str | None) -> AgentReply:
    return AgentReply(
        kind="cover_plan",
        plan=CoverPlan(
            src_track_id=plan.source_id,
            prompt=(plan.caption or "")[:PROMPT_LIMIT],
            reference_track_id=reference_id,
            operation=plan.operation.value,
            lyrics=plan.lyrics,
        ),
    )




def _text_reply(result: TurnResult) -> AgentReply:
    """ask/confirm/error/готовый не-cover план → текст, варианты — списком."""
    if result.kind == "ready" and result.plan is not None \
            and result.plan.operation is Operation.MIX_TRACKS:
        return AgentReply(kind="reply", text=MIX_NOT_IN_MVP)
    text = result.message or ""
    if result.ask_kind is AskKind.TRACK_CHOICE and result.options:
        choices = tuple({
            "number": item.number,
            "title": f"{item.title} ({item.version})" if item.version else item.title or item.label,
            "artists": list(item.artists),
            "release": item.release,
            "durationSec": item.duration_ms / 1000 if item.duration_ms else None,
        } for item in result.options)
        return AgentReply(kind="reply", text=text, choices=choices)
    if result.kind == "ask" and result.options:
        lines = [f"{option.number}. {option.label}" for option in result.options]
        text = "\n".join([text, *lines])
    return AgentReply(kind="reply", text=text)
