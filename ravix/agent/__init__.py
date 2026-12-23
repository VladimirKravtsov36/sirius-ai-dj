"""Агент: контракт и заглушка.

Реальный агент (PydanticAI + OpenRouter, инструменты `search_music` и `cover`,
блок 06 §02) заменяет `StubAgent` за тем же интерфейсом `run_turn` — FastAPI
не меняется. Роли треков и промпт назначает агент; сервер только проверяет
записи и применяет пресет.
"""

from .protocol import AgentReply, CoverPlan
from .stub import StubAgent

__all__ = ["AgentReply", "CoverPlan", "StubAgent"]
