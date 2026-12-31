"""Выбор подходящей записи из выдачи поиска: отдельный вызов LLM без инструментов."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from pydantic import BaseModel, StrictInt
from pydantic_ai import Agent
from pydantic_ai.models import Model

from .outputs import TrackOption


class TrackSelection(BaseModel):
    """Структурированный ответ селектора: номер кандидата или null."""

    number: StrictInt | None
    reason: str | None = None


@dataclass(frozen=True)
class SelectionOutcome:
    """Результат автовыбора: номер или отсутствие подходящей записи/сбой."""

    number: int | None = None
    failed: bool = False


SELECTION_INSTRUCTIONS = """Ты выбираешь одну наиболее подходящую музыкальную запись
из результатов поиска Яндекс Музыки для запроса пользователя.

Правила:
- Выбирай только из пронумерованного списка кандидатов и верни его number.
- Сверяй название и исполнителя с запросом пользователя и ролью записи.
- Если пользователь явно не просил live, ремикс, караоке или кавер, предпочитай
  оригинальную студийную версию, а не концертную или трибьют.
- Не выбирай другую песню или другого исполнителя только потому, что запись
  существует в списке.
- Если ни одна запись не подходит, верни number=null.
- В reason коротко объясни выбор или причину отказа (на русском языке)."""


def _prompt(message: str, role: str, query: str, options: list[TrackOption]) -> str:
    role_name = "исходник" if role == "source" else "образец звучания"
    lines = [
        f"Запрос пользователя: {message}",
        f"Роль записи: {role_name}",
        f"Поисковый запрос: {query}",
        "Кандидаты:",
        *(f"{option.number}. {option.label}" for option in options),
    ]
    return "\n".join(lines)


async def select_track(
    model: Model,
    *,
    message: str,
    role: str,
    query: str,
    options: list[TrackOption],
    timeout: float | None,
) -> SelectionOutcome:
    """Спросить модель, какой кандидат подходит; сбой не ломает ход диалога."""
    if not options:
        return SelectionOutcome()

    try:
        async with asyncio.timeout(timeout):
            agent = Agent(model, instructions=SELECTION_INSTRUCTIONS, output_type=TrackSelection, retries=0)
            run = await agent.run(_prompt(message, role, query, options))
    except Exception:  # noqa: BLE001 - при сбое ядро покажет список вручную
        return SelectionOutcome(failed=True)

    number = run.output.number
    if number is None:
        return SelectionOutcome()
    if not 1 <= number <= len(options):
        return SelectionOutcome(failed=True)
    return SelectionOutcome(number=number)
