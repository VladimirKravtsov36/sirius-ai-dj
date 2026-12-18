"""Единственный вход ядра агента: run_turn(message, context, ...)."""

from __future__ import annotations

from pydantic import ValidationError
from pydantic_ai import Agent, Tool
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior
from pydantic_ai.models import Model

from .outputs import (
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
from .providers import default_resolve_audio, default_search, select_model
from .session import (
    AgentDeps,
    ConversationContext,
    ResolverFn,
    SearchFn,
    choice_number,
    is_choice_message,
    is_confirmation,
    new_plan_id,
)
from .tools import TrackSearchError, resolve_track, resolve_audio_tool, search_tracks, search_yandex_tool


def build_agent(model: Model) -> Agent[AgentDeps, AgentDecision]:
    return Agent(
        model,
        instructions=SYSTEM_PROMPT,
        output_type=AgentDecision,
        deps_type=AgentDeps,
        tools=[
            Tool(search_yandex_tool, name="search_tracks"),
            Tool(resolve_audio_tool, name="resolve_audio"),
        ],
    )


def _error(message: str, *, reason: str | None = None) -> TurnResult:
    return TurnResult(kind="error", message=message, reason=reason or message)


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
    if plan.operation is Operation.REPAINT:
        return f"{plan.operation.value}: {plan.start_s}–{plan.end_s} с, caption: {plan.caption}"
    if plan.reference_id:
        return f"{plan.operation.value}: source={plan.source_id}, reference={plan.reference_id}, caption={plan.caption}"
    return f"{plan.operation.value}: source={plan.source_id}, caption={plan.caption}"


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


def _to_ref(role: str, query: str, option: ChoiceOption) -> TrackRef | None:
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


def _interval_error() -> TurnResult:
    return _ask(
        "Уточните интервал в секундах, который нужно заменить (например, 32–48).",
        ask_kind=AskKind.INTERVAL,
        options=[ChoiceOption(number=1, label="Указать интервал в секундах")],
    )


def _duration_error(plan: EditPlan, duration_s: float) -> TurnResult:
    return _error(f"Интервал {plan.start_s}–{plan.end_s} с выходит за границы записи ({duration_s:g} с).")


def _valid_interval(plan: EditPlan) -> bool:
    return plan.start_s is not None and plan.end_s is not None and 3 <= plan.end_s - plan.start_s <= 90


def _check_repaint_boundaries(plan: EditPlan, context: ConversationContext) -> TurnResult | None:
    if plan.operation is not Operation.REPAINT:
        return None
    if not _valid_interval(plan):
        return _error("Фрагмент для repaint должен быть от 3 до 90 секунд.")
    source = context.selected.get("source")
    duration_ms = source.effective_duration_ms if source else None
    if duration_ms is not None and plan.end_s is not None:
        if plan.end_s > duration_ms / 1_000:
            return _duration_error(plan, duration_ms / 1_000)
    return None


async def _handle_confirmation(
    message: str,
    context: ConversationContext,
    explicit_id: str | None,
) -> TurnResult:
    pending = context.pending_plan
    if pending is None:
        return _ask("Нет ожидающего плана repaint. Что подтвердить?")

    if explicit_id and explicit_id != pending.plan_id:
        return _error(f"ID плана {explicit_id} не совпадает с ожидающим {pending.plan_id}. Правка не запущена.")

    # План гасится до запуска: повторное подтверждение не должно изображать готовый результат.
    context.pending_plan = None
    plan = pending.plan
    if plan.operation is not Operation.REPAINT:
        return _error("Ожидающий план не является repaint, подтверждение не применено.")

    problem = _check_repaint_boundaries(plan, context)
    if problem is not None:
        return problem
    return TurnResult(kind="ready", message=f"План {pending.plan_id} подтверждён: {_plan_text(plan)}", plan=plan)


async def _handle_choice(
    context: ConversationContext,
    deps: AgentDeps,
    number: int,
) -> TurnResult:
    if not context.pending_choices:
        return _ask("Нет списка вариантов для выбора.")
    pending = context.pending_choices[0]
    if not 1 <= number <= len(pending.options):
        return _ask(
            f"Нет варианта №{number}. Выберите от 1 до {len(pending.options)}.",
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
    return await _apply_decision(decision, context, deps)


async def _prepare_tracks(
    decision: AgentDecision,
    context: ConversationContext,
    deps: AgentDeps,
) -> TurnResult | None:
    roles: list[str] = ["source"]
    if decision.operation.needs_second_track:
        roles.append("reference")

    for role in roles:
        query = decision.source_query if role == "source" else decision.reference_query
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
        except TrackSearchError as error:
            return _error(str(error), reason="track_search_error")
        if not options:
            return _ask(f"По запросу «{query}» ничего не найдено. Уточните название или исполнителя.")
        if len(options) > 1:
            context.pending_choices.append(
                PendingChoice(
                    role=role,  # type: ignore[arg-type]
                    query=query,
                    options=[ChoiceOption.model_validate(option.model_dump()) for option in options],
                    draft=decision.model_dump(mode="json"),
                )
            )
            continue

        ref = _to_ref(role, query, options[0])
        if ref is None:
            return _error("У найденной записи нет полного track_id.")
        context.selected[role] = ref

    if context.pending_choices:
        pending = context.pending_choices[0]
        role = pending.role
        if decision.operation is Operation.MIX_TRACKS:
            role = "первая песня" if role == "source" else "вторая песня"
        return _ask(
            f"По запросу «{pending.query}» найдено несколько записей для роли «{role}». Выберите номер:",
            ask_kind=AskKind.TRACK_CHOICE,
            options=pending.options,
        )

    return None


async def _resolve_selected(
    decision: AgentDecision,
    context: ConversationContext,
    deps: AgentDeps,
) -> TurnResult | None:
    roles = ["source"]
    if decision.operation.needs_second_track:
        roles.append("reference")

    for role in roles:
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


async def _apply_decision(
    decision: AgentDecision,
    context: ConversationContext,
    deps: AgentDeps,
) -> TurnResult:
    if decision.action == "error":
        return _error(decision.reason or "Агент не смог обработать запрос.", reason=decision.reason)

    if decision.action == "ask":
        if decision.operation is Operation.REPAINT and (decision.start_s is None or decision.end_s is None):
            return _interval_error()
        options = [ChoiceOption(number=number, label=label) for number, label in enumerate(decision.ask_options, start=1)]
        return _ask(decision.reason or "Уточните, пожалуйста, запрос.", options=options, reason=decision.reason)

    if decision.operation is None:
        return _ask("Уточните, что именно нужно сделать с треком.")
    caption = decision.caption.strip() if decision.caption else None
    if decision.operation is not Operation.MIX_TRACKS and not caption:
        return _ask("Уточните, что именно сделать и в каком стиле (caption на английском).")

    if decision.operation is Operation.REPAINT and (decision.start_s is None or decision.end_s is None):
        return _interval_error()

    problem = await _prepare_tracks(decision, context, deps)
    if problem is not None:
        return problem

    problem = await _resolve_selected(decision, context, deps)
    if problem is not None:
        return problem

    source = context.selected.get("source")
    if source is None or not source.audio_id:
        return _error("Исходный трек не подготовлен.")
    reference = context.selected.get("reference")
    if decision.operation.needs_second_track and (reference is None or not reference.audio_id):
        return _error("Второй трек не подготовлен.")

    try:
        plan = EditPlan(
            operation=decision.operation,
            source_id=source.audio_id,
            reference_id=reference.audio_id if decision.operation.needs_second_track and reference else None,
            start_s=decision.start_s if decision.operation is Operation.REPAINT else None,
            end_s=decision.end_s if decision.operation is Operation.REPAINT else None,
            caption=caption if decision.operation is not Operation.MIX_TRACKS else None,
        )
    except ValidationError as error:
        if decision.operation is Operation.REPAINT:
            return _error("Интервал repaint должен быть от 3 до 90 секунд и начинаться до окончания.")
        return _error(f"Не удалось собрать план: {error.errors()[0]['msg'] if error.errors() else 'неверные параметры'}.")

    if decision.operation is Operation.REPAINT:
        problem = _check_repaint_boundaries(plan, context)
        if problem is not None:
            return problem
        plan_id = new_plan_id()
        context.pending_plan = PendingPlan(
            plan_id=plan_id,
            plan=plan,
            warning="Будет заменён весь микс внутри выделенного участка.",
        )
        return TurnResult(
            kind="confirm",
            message=(
                f"План {plan_id}: {_plan_text(plan)}. "
                "Будет заменён весь микс внутри выделенного участка. Подтвердите, чтобы запустить repaint."
            ),
            plan=plan,
            plan_id=plan_id,
        )

    context.pending_plan = None
    return TurnResult(kind="ready", message=f"План готов: {_plan_text(plan)}", plan=plan)


async def run_turn(
    message: str,
    context: ConversationContext,
    *,
    model: Model | None = None,
    search: SearchFn | None = None,
    resolve_audio: ResolverFn | None = None,
) -> TurnResult:
    """Обработать одну реплику. Контекст меняется на месте; модель и IO внедряются."""
    message = message.strip()
    if not message:
        return _error("Пустое сообщение.")

    chosen_model = select_model(model)
    if chosen_model is None:
        result = _error("Модель LLM не настроена: передайте model (например, FunctionModel в тестах).")
        _remember(context, message, result)
        return result

    deps = AgentDeps(
        context=context,
        search=search or default_search,
        resolve_audio=resolve_audio or default_resolve_audio,
    )

    confirmed, explicit_id = is_confirmation(message)
    if confirmed:
        result = await _handle_confirmation(message, context, explicit_id)
        _remember(context, message, result)
        return result

    number = choice_number(message) if context.pending_choices and is_choice_message(message) else None
    if number is not None:
        result = await _handle_choice(context, deps, number)
        _remember(context, message, result)
        return result

    # Любая новая реплика снимает старые ожидания: подтверждать можно только текущий план.
    context.pending_choices = []
    context.pending_plan = None

    prompt = user_prompt(message, _selected_metadata(context), context.history)
    try:
        run = await build_agent(chosen_model).run(prompt, deps=deps)
    except TrackSearchError as error:
        result = _error(str(error), reason="track_search_error")
    except ModelHTTPError as error:
        if error.status_code == 429:
            result = _error(
                "Модель достигла лимита запросов или токенов. Повторите через минуту.",
                reason="model_rate_limit",
            )
        else:
            result = _error(f"API модели вернул ошибку HTTP {error.status_code}.", reason="model_api_error")
    except UnexpectedModelBehavior:
        result = _error("Модель вернула ответ в неподдерживаемом формате.", reason="model_response_error")
    except Exception:
        result = _error("Не удалось завершить запрос к модели.", reason="model_request_error")
    else:
        result = await _apply_decision(run.output, context, deps)

    _remember(context, message, result)
    return result
