"""Состояние диалога и разбор коротких ответов пользователя."""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, field_validator

from yandex_music_search import TrackMatch

from .outputs import AgentDecision, AudioRef, Operation, PendingChoice, PendingPlan, TrackOption, TrackRef


SearchFn = Callable[[str], Sequence[TrackMatch]]
ResolverFn = Callable[..., AudioRef]
LyricsFn = Callable[[str], str | None]
LyricsFallback = Callable[[str], Awaitable[str]]


class ConversationContext(BaseModel):
    """Всё состояние одного диалога; передаётся явно между ходами."""

    selected: dict[str, TrackRef] = Field(default_factory=dict)
    pending_choices: list[PendingChoice] = Field(default_factory=list)
    pending_plan: PendingPlan | None = None
    pending_interval: AgentDecision | None = None
    last_edit: AgentDecision | None = None
    history: list[str] = Field(default_factory=list)

    @field_validator("pending_choices")
    @classmethod
    def visible_choices(cls, choices: list[PendingChoice]) -> list[PendingChoice]:
        # В старых сохранённых чатах скрытый образец мог остаться в очереди.
        return [
            item for item in choices
            if not (item.role == "reference" and item.draft.get("operation") == Operation.RESTYLE_BY_REFERENCE)
        ]


@dataclass
class AgentDeps:
    """Зависимости хода: каталог, резолвер, текст песни и то, что вернули инструменты."""

    context: ConversationContext
    search: SearchFn
    resolve_audio: ResolverFn
    lyrics: LyricsFn
    search_results: dict[str, list[TrackOption]] = field(default_factory=dict)
    resolved: dict[str, AudioRef] = field(default_factory=dict)
    search_calls: list[str] = field(default_factory=list)
    resolve_calls: list[str] = field(default_factory=list)
    reference_candidates: list[TrackOption] | None = None
    lyrics_fallback: LyricsFallback | None = None


_NUMBER_WORDS = {
    "один": 1, "одна": 1, "первый": 1, "первая": 1, "первую": 1,
    "два": 2, "две": 2, "второй": 2, "вторая": 2, "вторую": 2,
    "три": 3, "третий": 3, "третья": 3, "третью": 3,
    "четыре": 4, "четвертый": 4, "четвертая": 4, "четвертую": 4,
    "пять": 5, "пятый": 5, "пятая": 5, "пятую": 5,
    "first": 1, "second": 2, "third": 3,
}
_CHOICE = re.compile(r"(?:(?:вариант|номер|запись|трек)\s+)?№?\s*(\w+)[.!]?")
_CONFIRM_PHRASES = {
    "да", "давай", "да заменить", "давай заменить", "заменить",
    "подтверждаю", "подтвердить", "подтверждаю замену",
    "ок", "окей", "согласен", "согласна", "делай", "делай замену",
}
_REJECT_WORDS = {"нет", "отмена", "отменить", "стоп"}
_PLAN_ID = re.compile(r"(?<![\w-])([0-9a-f]{8})(?![\w-])", re.IGNORECASE)


def is_choice_message(message: str) -> bool:
    return choice_number(message) is not None


def choice_number(message: str) -> int | None:
    match = _CHOICE.fullmatch(message.strip().casefold().replace("ё", "е"))
    if not match:
        return None
    text = match[1]
    if text.isdecimal():
        # Слишком длинный номер тоже оставляет список открытым.
        return int(text) if len(text) <= 10 else 0
    return _NUMBER_WORDS.get(text)


def is_confirmation(message: str) -> tuple[bool, str | None]:
    """Только явное согласие с планом; «давай поменяем трек» — новый запрос."""
    text = message.strip().casefold()
    match = _PLAN_ID.search(text)
    plan_id = match.group(1).lower() if match else None
    cleaned = _PLAN_ID.sub(" ", text)
    cleaned = re.sub(r"[^\w\s-]+", " ", cleaned, flags=re.UNICODE)
    cleaned = " ".join(cleaned.split())
    words = set(re.findall(r"[^\W\d_]+", cleaned, flags=re.UNICODE))
    if words & _REJECT_WORDS:
        return False, plan_id
    return cleaned in _CONFIRM_PHRASES, plan_id


def new_plan_id() -> str:
    return uuid.uuid4().hex[:8]
