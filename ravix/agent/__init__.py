"""Агент: контракт, заглушка и LLM-реализация.

`LlmAgent` (PydanticAI + OpenRouter/Gemini, пакет `agent/`) заменяет `StubAgent`
за тем же интерфейсом `run_turn` — FastAPI не меняется. Роли треков и промпт
назначает агент; сервер только проверяет записи и применяет пресет.
Какой агент включён, решает `build_llm_agent(settings)` (RAVIX_AGENT).
"""

from .llm import LlmAgent, build_llm_agent
from .protocol import Agent, AgentReply, CoverPlan
from .stub import StubAgent

__all__ = [
    "Agent",
    "AgentReply",
    "CoverPlan",
    "LlmAgent",
    "StubAgent",
    "build_llm_agent",
]
