"""Типы ответов агента и структурированный план правки."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class Operation(str, Enum):
    SEARCH = "search"
    RESTYLE_BY_TEXT = "restyle_by_text"
    RESTYLE_BY_REFERENCE = "restyle_by_reference"
    REPAINT = "repaint"
    MIX_TRACKS = "mix_tracks"

    @property
    def needs_second_track(self) -> bool:
        return self in {Operation.RESTYLE_BY_REFERENCE, Operation.MIX_TRACKS}

    @property
    def needs_caption(self) -> bool:
        return self not in {Operation.SEARCH, Operation.MIX_TRACKS}


class AskKind(str, Enum):
    GENERAL = "general"
    TRACK_CHOICE = "track_choice"
    INTERVAL = "interval"
    AUDIO_UNAVAILABLE = "audio_unavailable"
    ROLE = "role"


class EditPlan(BaseModel):
    """План, который получает бэкенд после успешного хода диалога."""

    operation: Operation
    source_id: str
    caption: str | None = None
    reference_id: str | None = None
    start_s: int | float | None = None
    end_s: int | float | None = None

    @model_validator(mode="after")
    def validate_shape(self) -> EditPlan:
        if self.operation is Operation.SEARCH:
            raise ValueError("Поиск возвращает запись без плана правки.")
        if not self.source_id:
            raise ValueError("План требует source_id.")
        if self.operation.needs_caption and not (self.caption and self.caption.strip()):
            raise ValueError("План требует source_id и caption.")
        if self.operation is Operation.RESTYLE_BY_TEXT and self.reference_id:
            raise ValueError("restyle_by_text не использует reference_id.")
        if self.operation.needs_second_track and not self.reference_id:
            raise ValueError(f"{self.operation.value} требует reference_id.")
        if self.operation is Operation.REPAINT:
            if self.start_s is None or self.end_s is None:
                raise ValueError("repaint требует start_s и end_s.")
            if self.start_s < 0 or self.end_s <= self.start_s:
                raise ValueError("Неверный интервал repaint.")
        return self


class TrackRef(BaseModel):
    """Выбранная запись: полный track_id хранится внутри, в LLM уходит только метаданные."""

    role: Literal["source", "reference"]
    query: str
    track_id: str
    title: str
    version: str | None = None
    artists: tuple[str, ...] = ()
    release: str | None = None
    duration_ms: int | None = None
    audio_id: str | None = None
    resolved_duration_ms: int | None = None

    @property
    def effective_duration_ms(self) -> int | None:
        return self.resolved_duration_ms or self.duration_ms


class AudioRef(BaseModel):
    audio_id: str
    duration_ms: int | None = None
    track_id: str | None = None


class AudioToolResult(BaseModel):
    ok: bool
    track_id: str
    audio_id: str | None = None
    duration_ms: int | None = None
    error_kind: Literal["ambiguous", "unavailable", "technical"] | None = None
    message: str | None = None


class TrackOption(BaseModel):
    number: int
    label: str
    track_id: str
    title: str
    version: str | None = None
    artists: tuple[str, ...] = ()
    release: str | None = None
    duration_ms: int | None = None


class ChoiceOption(BaseModel):
    number: int
    label: str
    track_id: str | None = None
    title: str | None = None
    version: str | None = None
    artists: tuple[str, ...] = ()
    release: str | None = None
    duration_ms: int | None = None


class PendingChoice(BaseModel):
    role: Literal["source", "reference"]
    query: str
    options: list[ChoiceOption]
    draft: dict[str, Any]


class PendingPlan(BaseModel):
    plan_id: str
    plan: EditPlan
    warning: str | None = None


class TurnResult(BaseModel):
    """Ответ пользователю. `ask` и `error` никогда не запускают генерацию."""

    kind: Literal["ask", "confirm", "ready", "error"]
    message: str
    plan: EditPlan | None = None
    track: TrackRef | None = None
    plan_id: str | None = None
    options: list[ChoiceOption] = Field(default_factory=list)
    ask_kind: AskKind | None = None
    reason: str | None = None


class AgentDecision(BaseModel):
    """Структурированный результат текста пользователя до проверок ядра."""

    action: Literal["ready", "ask", "error"]
    operation: Operation | None = None
    source_query: str | None = None
    reference_query: str | None = None
    caption: str | None = None
    start_s: int | float | None = None
    end_s: int | float | None = None
    position: Literal["beginning", "middle", "end"] | None = None
    span_s: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    reason: str | None = None
    ask_options: list[str] = Field(default_factory=list)
