"""Контракт агента (стык с Аней, доска блок 06 §02).

Агент получает сообщение пользователя и контекст чата, возвращает один из
вариантов:

- `AgentReply(kind="reply")` — сообщение в чат, GPU не трогается;
- `AgentReply(kind="cover_plan")` — план кавера: сервер проверяет записи,
  применяет пресет блока 05 и запускает задачу на GPU;
- `needs_input` (нет слов исходника) решается на сервере без вызова агента:
  план сохраняется в `pending_request`, следующая реплика с текстом продолжает
  его без нового вызова LLM.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class CoverPlan:
    """План кавера: две записи (ID из каталога) и английский промпт.

    Для relyrics_by_text референса нет (reference_track_id=None), а в lyrics
    лежит новый текст песни — музыка source остаётся без изменений.
    """

    src_track_id: str
    prompt: str
    reference_track_id: str | None = None
    reference_candidates: tuple[str, ...] = field(default=())
    operation: str = "cover"
    lyrics: str | None = None


@dataclass(frozen=True)
class AgentReply:
    kind: str  # "reply" | "cover_plan"
    text: str | None = None
    plan: CoverPlan | None = None
    choices: tuple[dict[str, Any], ...] = ()


class Agent(Protocol):
    """Реализация Ани должна удовлетворять этому протоколу.

    Ход асинхронный: реальный агент ходит в LLM и Яндекс по сети — из
    корутины FastAPI синхронный вызов остановил бы весь сервер.
    """

    async def run_turn(self, message: str, chat: dict[str, Any]) -> AgentReply: ...
