"""Типы ответов агента и структурированный план правки."""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, StrictInt, field_validator, model_validator

CAPTION_LIMIT = 512
_LANGUAGE_CODE = re.compile(r"[a-z]{2}")


class Operation(str, Enum):
    SEARCH = "search"
    RESTYLE_BY_TEXT = "restyle_by_text"
    RESTYLE_BY_REFERENCE = "restyle_by_reference"
    RELYRICS_BY_TEXT = "relyrics_by_text"
    MIX_TRACKS = "mix_tracks"

    @property
    def needs_second_track(self) -> bool:
        return self in {Operation.RESTYLE_BY_REFERENCE, Operation.MIX_TRACKS}

    @property
    def needs_caption(self) -> bool:
        return self not in {Operation.SEARCH, Operation.MIX_TRACKS, Operation.RELYRICS_BY_TEXT}

    @property
    def is_cover(self) -> bool:
        return self in {Operation.RESTYLE_BY_TEXT, Operation.RESTYLE_BY_REFERENCE,
                        Operation.RELYRICS_BY_TEXT}


class AskKind(str, Enum):
    GENERAL = "general"
    TRACK_CHOICE = "track_choice"
    AUDIO_UNAVAILABLE = "audio_unavailable"
    ROLE = "role"


class EditPlan(BaseModel):
    """План, который получает бэкенд после успешного хода диалога.

    ACE-Step принимает только ``cover``: план описывает правку всей песни,
    обязательный текст из Яндекс Музыки, язык вокала и длительность.
    ``mix_tracks`` остаётся отдельной локальной операцией.
    """

    operation: Operation
    source_id: str
    caption: str | None = None
    reference_id: str | None = None
    lyrics: str | None = None
    vocal_language: str | None = None
    duration_s: StrictInt | None = Field(default=None, gt=0)

    @field_validator("caption")
    @classmethod
    def normalize_caption(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = " ".join(value.split())
        if len(text) > CAPTION_LIMIT:
            raise ValueError(f"caption не должен превышать {CAPTION_LIMIT} знаков.")
        return text or None

    @field_validator("lyrics")
    @classmethod
    def normalize_lyrics(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        return text or None

    @field_validator("vocal_language")
    @classmethod
    def normalize_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        code = value.strip().lower()
        if not _LANGUAGE_CODE.fullmatch(code):
            raise ValueError("vocal_language должен быть кодом ISO 639-1 из двух букв.")
        return code

    @model_validator(mode="after")
    def validate_shape(self) -> EditPlan:
        if self.operation is Operation.SEARCH:
            raise ValueError("Поиск возвращает запись без плана правки.")
        if not self.source_id:
            raise ValueError("План требует source_id.")

        if self.operation is Operation.MIX_TRACKS:
            if not self.reference_id:
                raise ValueError("mix_tracks требует reference_id.")
            if self.caption or self.lyrics or self.vocal_language or self.duration_s:
                raise ValueError("mix_tracks не использует поля cover.")
            return self

        if self.operation is Operation.RELYRICS_BY_TEXT:
            # Замена только слов: музыка source не меняется, поэтому caption и
            # reference_id не нужны; обязателен именно новый текст песни.
            if self.reference_id:
                raise ValueError("relyrics_by_text не использует reference_id.")
            if self.caption:
                raise ValueError("relyrics_by_text не использует caption.")
            if not self.lyrics:
                raise ValueError("relyrics_by_text требует новый текст песни (lyrics).")
            if not self.vocal_language:
                raise ValueError("relyrics_by_text требует vocal_language.")
            if self.duration_s is None:
                raise ValueError("relyrics_by_text требует duration_s.")
            return self

        if not self.caption:
            raise ValueError("План cover требует caption.")
        if self.operation is Operation.RESTYLE_BY_TEXT and self.reference_id:
            raise ValueError("restyle_by_text не использует reference_id.")
        if self.operation is Operation.RESTYLE_BY_REFERENCE and not self.reference_id:
            raise ValueError("restyle_by_reference требует reference_id.")
        if not self.vocal_language:
            raise ValueError("План cover требует vocal_language.")
        if self.duration_s is None:
            raise ValueError("План cover требует duration_s.")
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
    # Текст нужен только для запроса в ACE-Step; в ответах и SQLite его не храним.
    lyrics: str | None = Field(default=None, exclude=True)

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
    request: str | None = None
    selection_failed: bool = False
    cached_reference: list[TrackOption] | None = None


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
    lyrics: str | None = None
    vocal_language: str | None = None
    reason: str | None = None
    ask_options: list[str] = Field(default_factory=list)

    @field_validator("lyrics")
    @classmethod
    def normalize_lyrics(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = value.strip()
        return text or None

    @field_validator("operation", mode="before")
    @classmethod
    def legacy_repaint_is_cover(cls, value: Any) -> Any:
        """Старые ответы модели с repaint считаем правкой всей песни."""
        if isinstance(value, str) and value.strip().casefold() == "repaint":
            return Operation.RESTYLE_BY_TEXT.value
        return value
