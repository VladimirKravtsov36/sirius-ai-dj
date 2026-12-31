"""Единственный вход ядра агента: run_turn(message, context, ...)."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable

from pydantic import ValidationError
from pydantic_ai import Agent, Tool
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior
from pydantic_ai.models import Model

from .acestep import clean_lyrics, normalize_language
from .outputs import (
    CAPTION_LIMIT,
    AgentDecision,
    AskKind,
    AudioToolResult,
    ChoiceOption,
    EditPlan,
    Operation,
    PendingChoice,
    PendingPlan,
    TrackOption,
    TrackRef,
    TurnResult,
)
from .prompts import SYSTEM_PROMPT, user_prompt
from .providers import default_lyrics, default_resolve_audio, default_search
from .rewrite import rewrite_lyrics
from .selection import select_track
from .session import (
    AgentDeps,
    ConversationContext,
    LyricsFallback,
    LyricsFn,
    ResolverFn,
    SearchFn,
    choice_number,
    is_confirmation,
    new_plan_id,
)
from .tools import (
    TrackSearchError,
    _option_from_ref,
    resolve_track,
    resolve_audio_tool,
    search_tracks,
    search_yandex_tool,
)


ModelSwitch = Callable[[Model, Model, TurnResult], None]
_EDIT_VERB = r"(?:добавь|убери|вставь|замени|измени|усиль|приглуши|сделай)"
_NAMED_EDIT = re.compile(
    rf"^(?:пожалуйста,?\s+)?в\s+(?:песне|треке|композиции)\s+"
    rf'(?P<source>«[^»]+».*?|"[^"]+".*?|[^«"].*?)\s+(?P<edit>{_EDIT_VERB}\s+.+)$',
    re.IGNORECASE,
)
_TRACK_QUESTION = re.compile(r"\b(?:какой (?:песне|трек)|какому треку)\b", re.IGNORECASE)
_TITLE_QUOTES = str.maketrans("", "", '«»"„“”')


def build_agent(model: Model, *, use_music_tools: bool = True) -> Agent[AgentDeps, AgentDecision]:
    return Agent(
        model,
        instructions=SYSTEM_PROMPT,
        output_type=AgentDecision,
        deps_type=AgentDeps,
        tools=[
            Tool(search_yandex_tool, name="search_tracks"),
            Tool(resolve_audio_tool, name="resolve_audio"),
        ] if use_music_tools else [],
    )


def _error(message: str, *, reason: str | None = None) -> TurnResult:
    return TurnResult(kind="error", message=message, reason=reason or message)


async def _request_decision(
    model: Model, prompt: str, deps: AgentDeps, timeout: float | None, *, use_music_tools: bool,
) -> AgentDecision | TurnResult:
    try:
        async with asyncio.timeout(timeout):
            run = await build_agent(model, use_music_tools=use_music_tools).run(prompt, deps=deps)
    except TrackSearchError as error:
        return _error(str(error), reason="track_search_error")
    except ModelHTTPError as error:
        if error.status_code == 429:
            return _error("Модель достигла лимита запросов или токенов (HTTP 429).", reason="model_rate_limit")
        if error.status_code == 404:
            return _error("API не нашёл выбранную модель (HTTP 404).", reason="model_not_found")
        return _error(f"API модели вернул ошибку HTTP {error.status_code}.", reason="model_api_error")
    except TimeoutError:
        return _error("Модель не ответила за отведённое время.", reason="model_timeout")
    except UnexpectedModelBehavior:
        return _error("Модель вернула ответ в неподдерживаемом формате.", reason="model_response_error")
    except Exception:
        return _error("Не удалось завершить запрос к модели.", reason="model_request_error")

    decision = run.output
    if decision.action == "error":
        return _error(
            "Модель не смогла составить план. Уточните название трека и желаемую правку.",
            reason="model_declined",
        )
    return decision


def _ask(
    message: str,
    *,
    ask_kind: AskKind = AskKind.GENERAL,
    options: list[ChoiceOption] | None = None,
    reason: str | None = None,
) -> TurnResult:
    return TurnResult(kind="ask", message=message, ask_kind=ask_kind, options=options or [], reason=reason)


def _plan_text(plan: EditPlan) -> str:
    if plan.operation is Operation.MIX_TRACKS:
        return "автоматический переход от первой песни ко второй"
    if plan.reference_id:
        return (
            f"{plan.operation.value}: source={plan.source_id}, reference={plan.reference_id}, "
            f"caption={plan.caption}, язык={plan.vocal_language}, длительность={plan.duration_s} с"
        )
    return (
        f"{plan.operation.value}: source={plan.source_id}, caption={plan.caption}, "
        f"язык={plan.vocal_language}, длительность={plan.duration_s} с"
    )


def _selected_metadata(context: ConversationContext) -> dict[str, str]:
    result: dict[str, str] = {}
    for role, ref in context.selected.items():
        artists = ", ".join(ref.artists) or "исполнитель неизвестен"
        duration = ref.effective_duration_ms
        result[role] = (
            f"{ref.title} — {artists} | track_id={ref.track_id} | "
            f"audio_id={ref.audio_id or 'не подготовлено'} | "
            f"длительность={duration if duration is not None else 'неизвестна'} мс"
        )
    return result


def _remember(context: ConversationContext, message: str, result: TurnResult) -> None:
    context.history.append(f"Пользователь: {message}")
    context.history.append(f"Агент ({result.kind}): {result.message}")
    del context.history[:-12]


def _to_ref(role: str, query: str, option: ChoiceOption | TrackOption) -> TrackRef | None:
    if not option.track_id:
        return None
    return TrackRef(
        role=role,  # type: ignore[arg-type]
        query=query,
        track_id=option.track_id,
        title=option.title or option.label,
        version=option.version,
        artists=option.artists,
        release=option.release,
        duration_ms=option.duration_ms,
    )


def _same_query(query: str, ref: TrackRef) -> bool:
    needle = query.strip().casefold()
    return bool(needle) and needle in {ref.query.strip().casefold(), ref.title.strip().casefold()}


def _as_track_option(option: ChoiceOption) -> TrackOption | None:
    if not option.track_id or not option.title:
        return None
    return TrackOption(
        number=option.number,
        label=option.label,
        track_id=option.track_id,
        title=option.title,
        version=option.version,
        artists=option.artists,
        release=option.release,
        duration_ms=option.duration_ms,
    )


def _unavailable_result(role: str, detail: str) -> TurnResult:
    return _ask(
        f"Аудио для «{role}» недоступно полностью. {detail} "
        "Выберите другую запись или загрузите свой файл.",
        ask_kind=AskKind.AUDIO_UNAVAILABLE,
        options=[
            ChoiceOption(number=1, label="Найти другую запись"),
            ChoiceOption(number=2, label="Загрузить свой файл"),
        ],
        reason=detail,
    )


async def _handle_confirmation(
    message: str,
    context: ConversationContext,
    explicit_id: str | None,
) -> TurnResult:
    pending = context.pending_plan
    if pending is None:
        return _ask("Нет ожидающего плана. Опишите, что изменить в песне.")

    if explicit_id and explicit_id != pending.plan_id:
        return _error(f"ID плана {explicit_id} не совпадает с ожидающим {pending.plan_id}. Правка не запущена.")

    # План гасится до запуска: повторное подтверждение не должно изображать готовый результат.
    context.pending_plan = None
    return TurnResult(
        kind="ready",
        message=f"План {pending.plan_id} подтверждён: {_plan_text(pending.plan)}",
        plan=pending.plan,
        plan_id=pending.plan_id,
    )


async def _handle_choice(
    context: ConversationContext,
    deps: AgentDeps,
    number: int,
    *,
    rewrite_models: tuple[Model, ...],
    model: Model,
    model_timeout: float | None,
) -> TurnResult:
    if not context.pending_choices:
        return _ask("Нет списка вариантов для выбора.")
    pending = context.pending_choices[0]
    if not 1 <= number <= len(pending.options):
        return _ask(
            f"Нет варианта №{number}. Вот что нашлось по запросу «{pending.query}»:",
            ask_kind=AskKind.TRACK_CHOICE,
            options=pending.options,
        )

    option = pending.options[number - 1]
    ref = _to_ref(pending.role, pending.query, option)
    if ref is None:
        return _error("У выбранного варианта нет полного track_id.")

    track_option = _as_track_option(option)
    if track_option is None:
        return _error("У выбранного варианта нет полного track_id.")

    context.selected[pending.role] = ref
    context.pending_choices.pop(0)
    deps.search_results[pending.query] = [track_option]
    decision = AgentDecision.model_validate(pending.draft)
    if pending.cached_reference is not None and decision.reference_query:
        deps.search_results[decision.reference_query.strip()] = pending.cached_reference
    return await _apply_decision(
        decision, context, deps,
        rewrite_models=rewrite_models, model=model,
        model_timeout=model_timeout,
        request=pending.request or pending.query,
    )


def _choice_ask(pending: PendingChoice) -> TurnResult:
    """Явно сказать, что подходящей записи нет, и показать список для ручного выбора."""
    role = "второго трека" if pending.role == "reference" else "песни"
    return _ask(
        f"Выберите версию {role} «{pending.query}».",
        ask_kind=AskKind.TRACK_CHOICE,
        options=pending.options,
    )


async def _prepare_tracks(
    decision: AgentDecision,
    context: ConversationContext,
    deps: AgentDeps,
    *,
    model: Model,
    model_timeout: float | None,
    request: str,
) -> TurnResult | None:
    roles: list[str] = ["source"]
    if decision.operation.needs_second_track:
        roles.append("reference")

    for role in roles:
        query = decision.source_query if role == "source" else decision.reference_query
        cover_reference = role == "reference" and decision.operation is Operation.RESTYLE_BY_REFERENCE
        if cover_reference and context.pending_choices:
            # Лишь после ручного выбора исходника подбираем скрытый образец.
            if query:
                context.pending_choices[0].cached_reference = deps.search_results.get(query.strip())
            break
        current = context.selected.get(role)
        if current is not None:
            if query and not _same_query(query, current):
                # Новый запрос явно заменяет трек на этой роли.
                del context.selected[role]
                current = None
            else:
                continue

        if any(pending.role == role for pending in context.pending_choices):
            continue
        if not query:
            return _ask(f"Не могу определить трек для роли «{role}». Уточните название или исполнителя.", ask_kind=AskKind.ROLE)

        try:
            options = await search_tracks(deps, query)
            alternate = " ".join(query.translate(_TITLE_QUOTES).replace("ё", "е").replace("Ё", "Е").split())
            if not options and alternate and alternate != query:
                options = await search_tracks(deps, alternate)
        except TrackSearchError as error:
            return _error(str(error), reason="track_search_error")
        if not options and not cover_reference:
            return _ask(f"По запросу «{query}» ничего не найдено. Уточните название или исполнителя.")

        if cover_reference:
            if len(options) > 1:
                outcome = await select_track(
                    model, message=request, role=role, query=query,
                    options=options, timeout=model_timeout,
                )
                if outcome.number is None and not outcome.failed:
                    return _ask("Не нашёл подходящий образец. Уточните стиль или назовите другую песню.",
                                ask_kind=AskKind.AUDIO_UNAVAILABLE)
                if outcome.number is not None:
                    options = options.copy()
                    options.insert(0, options.pop(outcome.number - 1))
            deps.reference_candidates = options
            continue

        if len(options) > 1:
            context.pending_choices.append(
                PendingChoice(
                    role=role,  # type: ignore[arg-type]
                    query=query,
                    options=[ChoiceOption.model_validate(option.model_dump()) for option in options],
                    draft=decision.model_dump(mode="json"),
                    request=request,
                )
            )
            continue

        ref = _to_ref(role, query, options[0])
        if ref is None:
            return _error("У найденной записи нет полного track_id.")
        context.selected[role] = ref

    if context.pending_choices:
        return _choice_ask(context.pending_choices[0])

    return None


async def _resolve_reference(
    query: str, options: list[TrackOption], context: ConversationContext, deps: AgentDeps,
) -> TurnResult | None:
    """Выбрать первую доступную запись из выдачи каталога, не раскрывая её в чате."""
    source = context.selected["source"]
    for option in options:
        ref = _to_ref("reference", query, option)
        if ref is None or ref.track_id == source.track_id:
            continue
        # resolve_track принимает только выбранные записи или однозначный результат.
        context.selected["reference"] = ref
        result = await resolve_track(deps, ref.track_id)
        if result.ok and result.audio_id != source.audio_id:
            ref.audio_id = result.audio_id
            ref.resolved_duration_ms = result.duration_ms
            return None
        del context.selected["reference"]
        if result.error_kind == "technical":
            return _error("Не удалось подготовить образец. Попробуйте ещё раз.", reason="audio_prepare_error")
    return _ask("Не удалось подобрать доступный образец. Уточните стиль или назовите другую песню.",
                ask_kind=AskKind.AUDIO_UNAVAILABLE)


async def _resolve_selected(
    decision: AgentDecision,
    context: ConversationContext,
    deps: AgentDeps,
) -> TurnResult | None:
    roles = ["source"]
    if decision.operation.needs_second_track:
        roles.append("reference")

    for role in roles:
        if role == "reference" and decision.reference_query and deps.reference_candidates is not None:
            return await _resolve_reference(decision.reference_query, deps.reference_candidates, context, deps)
        ref = context.selected.get(role)
        if ref is None:
            return _ask(f"Трек для роли «{role}» ещё не выбран.")
        if ref.audio_id:
            continue
        result: AudioToolResult = await resolve_track(deps, ref.track_id)
        if result.ok:
            ref.audio_id = result.audio_id
            if result.duration_ms is not None:
                ref.resolved_duration_ms = result.duration_ms
            continue
        if result.error_kind == "unavailable":
            return _unavailable_result(ref.title, result.message or "Полный файл отсутствует.")
        if result.error_kind == "ambiguous":
            options = [
                ChoiceOption.model_validate(option.model_dump())
                for options in deps.search_results.values()
                for option in options
            ]
            return _ask("Выберите конкретную запись перед подготовкой аудио.", ask_kind=AskKind.TRACK_CHOICE, options=options)
        return _error(
            f"Технический сбой при подготовке «{ref.title}»: {result.message or 'неизвестная причина'}.",
            reason="audio_prepare_error",
        )

    return None


def _truncate_caption(caption: str) -> str:
    text = " ".join(caption.split())
    if len(text) <= CAPTION_LIMIT:
        return text
    cut = text[:CAPTION_LIMIT].rsplit(" ", 1)[0].rstrip(" ,.;:-")
    return cut or text[:CAPTION_LIMIT]


def _duration_seconds(source: TrackRef) -> int | None:
    duration_ms = source.effective_duration_ms
    if duration_ms is None or duration_ms <= 0:
        return None
    return max(1, round(duration_ms / 1000))


def _lyrics_for(source: TrackRef, deps: AgentDeps) -> str | None:
    if source.track_id.startswith("upload:"):
        return None
    if source.lyrics is None:
        try:
            source.lyrics = deps.lyrics(source.track_id)
        except Exception:
            return None
    return clean_lyrics(source.lyrics)


async def _apply_decision(
    decision: AgentDecision,
    context: ConversationContext,
    deps: AgentDeps,
    *,
    rewrite_models: tuple[Model, ...],
    model: Model,
    model_timeout: float | None,
    request: str,
) -> TurnResult:
    if decision.action == "ask":
        options = [ChoiceOption(number=number, label=label) for number, label in enumerate(decision.ask_options, start=1)]
        return _ask(decision.reason or "Уточните, пожалуйста, запрос.", options=options, reason=decision.reason)

    if decision.operation is None:
        return _ask("Уточните, что именно нужно сделать с треком.")
    caption = _truncate_caption(decision.caption) if decision.caption else None
    if decision.operation.needs_caption and not caption:
        return _ask("Уточните, что именно сделать и в каком стиле (caption на английском).")

    problem = await _prepare_tracks(
        decision, context, deps,
        model=model,
        model_timeout=model_timeout,
        request=request,
    )
    if problem is not None:
        return problem

    if decision.operation is Operation.SEARCH:
        source = context.selected["source"]
        context.last_edit = None
        label = _option_from_ref(source, 1).label
        return TurnResult(kind="ready", message=f"Выбрана запись «{label}».", track=source)

    problem = await _resolve_selected(decision, context, deps)
    if problem is not None:
        return problem

    source = context.selected.get("source")
    if source is None or not source.audio_id:
        return _error("Исходный трек не подготовлен.")
    reference = context.selected.get("reference")
    if decision.operation.needs_second_track and (reference is None or not reference.audio_id):
        return _error("Второй трек не подготовлен.")

    if decision.operation is Operation.MIX_TRACKS:
        try:
            plan = EditPlan(
                operation=decision.operation,
                source_id=source.audio_id,
                reference_id=reference.audio_id if reference else None,
            )
        except ValidationError as error:
            return _error(f"Не удалось собрать план: {error.errors()[0]['msg'] if error.errors() else 'неверные параметры'}.")
        context.pending_plan = None
        context.last_edit = None
        return TurnResult(kind="ready", message=f"План готов: {_plan_text(plan)}", plan=plan)

    if decision.operation is Operation.RELYRICS_BY_TEXT:
        # Готовые слова не требуют ни распознавания, ни второго запроса к модели.
        new_words = (decision.lyrics or "").strip()
        original = None if new_words else _lyrics_for(source, deps)
        if not new_words and not original and deps.lyrics_fallback is not None:
            # Резолвер уже подготовил локальную запись, в том числе после выбора по номеру.
            original = clean_lyrics(await deps.lyrics_fallback(source.audio_id))
        if original:
            # Полный текст обычно требует больше времени, чем выбор операции.
            timeout = max(45.0, model_timeout) if model_timeout is not None else 45.0
            new_words = await rewrite_lyrics(request, original, rewrite_models, timeout)
            if not new_words:
                return _error("Не удалось переписать слова. Повторите запрос чуть позже.",
                              reason="lyrics_rewrite_failed")
            decision = decision.model_copy(update={"lyrics": new_words})
        if not new_words:
            return _error("Не удалось получить исходный текст песни. Попробуйте другую запись.",
                          reason="lyrics_unavailable")
        duration_s = _duration_seconds(source)
        if duration_s is None:
            return _error("Не удалось определить длительность записи для правки.")
        language = normalize_language(decision.vocal_language, new_words)
        try:
            plan = EditPlan(
                operation=decision.operation,
                source_id=source.audio_id,
                lyrics=new_words,
                vocal_language=language,
                duration_s=duration_s,
            )
        except ValidationError as error:
            return _error(f"Не удалось собрать план: {error.errors()[0]['msg'] if error.errors() else 'неверные параметры'}.")
        context.pending_plan = None
        context.last_edit = decision.model_copy(update={"source_query": source.query})
        return TurnResult(kind="ready", message=f"План готов: {_plan_text(plan)}", plan=plan)

    lyrics = _lyrics_for(source, deps)  # текста может не быть: ACE-Step делает cover и без него

    duration_s = _duration_seconds(source)
    if duration_s is None:
        return _error("Не удалось определить длительность записи для правки.")

    language = normalize_language(decision.vocal_language, lyrics or "")
    try:
        plan = EditPlan(
            operation=decision.operation,
            source_id=source.audio_id,
            reference_id=reference.audio_id if decision.operation is Operation.RESTYLE_BY_REFERENCE and reference else None,
            caption=caption,
            lyrics=lyrics,
            vocal_language=language,
            duration_s=duration_s,
        )
    except ValidationError as error:
        return _error(f"Не удалось собрать план: {error.errors()[0]['msg'] if error.errors() else 'неверные параметры'}.")

    context.pending_plan = None
    context.last_edit = decision.model_copy(update={"source_query": source.query, "caption": caption})
    return TurnResult(kind="ready", message=f"План готов: {_plan_text(plan)}", plan=plan)


async def run_turn(
    message: str,
    context: ConversationContext,
    *,
    model: Model | None = None,
    search: SearchFn | None = None,
    resolve_audio: ResolverFn | None = None,
    lyrics: LyricsFn | None = None,
    lyrics_fallback: LyricsFallback | None = None,
    fallback_model: Model | None = None,
    on_model_switch: ModelSwitch | None = None,
    model_timeout: float | None = None,
) -> TurnResult:
    """Обработать одну реплику. Контекст меняется на месте; модель и IO внедряются."""
    message = message.strip()
    if not message:
        return _error("Пустое сообщение.")

    if model is None:
        from .runtime import load_models
        configured = load_models(required=False)
        if configured:
            model = configured.primary
            fallback_model = configured.fallback
            model_timeout = configured.timeout
    if model is None:
        result = _error("Модель LLM не настроена: передайте model (например, FunctionModel в тестах).")
        _remember(context, message, result)
        return result

    deps = AgentDeps(
        context=context,
        search=search or default_search,
        resolve_audio=resolve_audio or default_resolve_audio,
        lyrics=lyrics or default_lyrics,
        lyrics_fallback=lyrics_fallback,
    )

    confirmed, explicit_id = is_confirmation(message)
    if confirmed:
        result = await _handle_confirmation(message, context, explicit_id)
        _remember(context, message, result)
        return result

    models = (model, fallback_model) if fallback_model is not None else (model,)
    number = choice_number(message) if context.pending_choices else None
    if number is not None:
        result = await _handle_choice(
            context, deps, number, model=model, model_timeout=model_timeout,
            rewrite_models=models,
        )
        _remember(context, message, result)
        return result

    # Любая новая реплика снимает старые ожидания.
    previous_edit = context.last_edit
    context.pending_choices = []
    context.pending_plan = None
    context.pending_interval = None

    named_edit = _NAMED_EDIT.match(message)
    source_query = named_edit["source"].translate(_TITLE_QUOTES).strip() if named_edit else None
    selected = _selected_metadata(context)
    new_source = (
        source_query and "source" in context.selected and not _same_query(source_query, context.selected["source"])
    )
    if new_source:
        selected.pop("source", None)
        context.last_edit = None
    prompt = user_prompt(
        message, selected, context.history, source_query=source_query,
        previous_caption=previous_edit.caption if previous_edit and not new_source else None,
    )
    for index, candidate in enumerate(models):
        response = await _request_decision(candidate, prompt, deps, model_timeout,
                                           use_music_tools=source_query is None)
        if isinstance(response, AgentDecision):
            if source_query and response.action == "ready":
                response = response.model_copy(update={"source_query": source_query})
            clarification = " ".join((response.reason or "", *response.ask_options))
            wrong_scope = (
                source_query and response.action == "ask" and _TRACK_QUESTION.search(clarification)
            )
            incomplete = response.action == "ready" and (
                response.operation is None
                or (response.operation.needs_caption and not (response.caption or "").strip())
            )
            if wrong_scope:
                response = _error("Модель запросила уточнение для уже указанного трека и правки.",
                                  reason="model_response_error")
            elif incomplete and fallback_model is not None:
                response = _error("Модель вернула неполный план.", reason="model_response_error")
            else:
                result = await _apply_decision(
                    response, context, deps,
                    model=candidate, rewrite_models=models[index:],
                    model_timeout=model_timeout,
                    request=message,
                )
                break
        result = response
        if result.reason == "track_search_error" or index + 1 == len(models):
            break
        if on_model_switch is not None:
            on_model_switch(candidate, models[index + 1], result)

    _remember(context, message, result)
    return result
