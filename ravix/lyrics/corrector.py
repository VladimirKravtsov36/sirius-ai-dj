"""LLM-коррекция сырого текста Whisper: только явные ошибки ASR.

Модель получает сырой текст и метаданные песни, возвращает обычный текст без
разметки и комментариев. Результат проверяется на близость к исходному: если
LLM переписала текст, добавила куплеты/теги или ответила мусором — вызывающий
код использует сырой текст Whisper.
"""

from __future__ import annotations

import asyncio
import logging
import re
from difflib import SequenceMatcher
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.settings import ModelSettings

LOGGER = logging.getLogger(__name__)

CORRECTOR_INSTRUCTIONS = """\
Ты редактор текста песни, распознанного Whisper. Твоя единственная задача —
исправить явные ошибки распознавания речи и пунктуацию.

Жёсткие правила:
- не переписывай строки, не меняй смысл и порядок слов;
- не добавляй и не удаляй куплеты, строки и повторы припева;
- не добавляй теги вроде [Verse], [Chorus], [Intro] и пояснения;
- не переводи текст и не меняй язык;
- восстанавливай пунктуацию, регистр и разбивку на строки по смыслу;
- если не уверен в исправлении — оставь как есть;
- верни ТОЛЬКО исправленный текст песни, без markdown и комментариев.
"""


def _strip_code_fences(text: str) -> str:
    value = text.strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        value = "\n".join(lines).strip()
    return value


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold(), flags=re.UNICODE)


def _cyrillic_count(text: str) -> int:
    return len(re.findall(r"[А-Яа-яЁё]", text))


def _tags(text: str) -> list[str]:
    return re.findall(r"\[[^\]]+\]", text)


def validate_correction(raw_text: str, candidate: str) -> str | None:
    """Вернуть исправленный текст, если LLM его не переписала; иначе None."""
    raw = raw_text.strip()
    result = _strip_code_fences(candidate)
    if not raw or not result:
        return None
    if len(result) > max(2000, int(len(raw) * 1.6)):
        return None
    # Новые теги разделов — признак того, что модель начала сочинять разметку.
    if len(_tags(result)) > len(_tags(raw)):
        return None

    raw_tokens = _tokens(raw)
    result_tokens = _tokens(result)
    if not raw_tokens or not result_tokens:
        return None
    if len(result_tokens) > int(len(raw_tokens) * 1.35) + 2:
        return None
    if len(result_tokens) < max(1, int(len(raw_tokens) * 0.7)) - 1:
        return None
    ratio = SequenceMatcher(None, raw_tokens, result_tokens).ratio()
    min_ratio = 0.6 if len(raw_tokens) < 8 else 0.72
    if ratio < min_ratio:
        return None

    raw_cyr = _cyrillic_count(raw)
    result_cyr = _cyrillic_count(result)
    if raw_cyr and not result_cyr:
        return None
    if not raw_cyr and result_cyr:
        return None
    return result


def _prompt(raw_text: str, metadata: dict[str, Any]) -> str:
    title = str(metadata.get("title") or "").strip()
    artists = metadata.get("artists")
    if isinstance(artists, list):
        artist_line = ", ".join(str(a).strip() for a in artists if str(a).strip())
    else:
        artist_line = str(artists or "").strip()
    language = str(metadata.get("language") or "").strip()
    header = []
    if title:
        header.append(f"Название: {title}")
    if artist_line:
        header.append(f"Исполнитель: {artist_line}")
    if language:
        header.append(f"Язык: {language}")
    context = ("\n".join(header) + "\n\n") if header else ""
    return (
        f"{context}Сырой текст Whisper:\n<<<\n{raw_text}\n>>>\n\n"
        "Верни только исправленный текст песни."
    )


class LlmLyricsCorrector:
    """Один запрос к LLM на текст; primary → fallback, ошибки не пробрасываются."""

    def __init__(
        self,
        model: Any,
        *,
        fallback_model: Any | None = None,
        timeout: float = 45.0,
        max_tokens: int = 4096,
    ) -> None:
        self._models = [model] + ([fallback_model] if fallback_model is not None else [])
        self._timeout = timeout
        self._settings = ModelSettings(temperature=0.0, max_tokens=max_tokens)

    async def correct(self, raw_text: str, metadata: dict[str, Any]) -> str | None:
        if not raw_text.strip():
            return None
        prompt = _prompt(raw_text, metadata)
        for model in self._models:
            try:
                agent = Agent(model, instructions=CORRECTOR_INSTRUCTIONS, output_type=str)
                async with asyncio.timeout(self._timeout):
                    run = await agent.run(prompt, model_settings=self._settings)
                candidate = str(run.output or "")
                accepted = validate_correction(raw_text, candidate)
                if accepted is not None:
                    return accepted
                LOGGER.warning("LLM-коррекция отклонена проверкой близости к сырому тексту")
            except Exception as exc:  # noqa: BLE001 - коррекция не должна ломать генерацию
                LOGGER.warning("LLM-коррекция не удалась: %s", type(exc).__name__)
        return None


def build_default_corrector() -> LlmLyricsCorrector | None:
    """Собрать корректор из текущих LLM_* настроек; None — LLM не настроена."""
    try:
        from agent.runtime import load_models

        models = load_models(required=False)
    except Exception as exc:  # noqa: BLE001 - сервер не должен падать из-за коррекции
        LOGGER.warning("LLM-коррекция отключена: %s", type(exc).__name__)
        return None
    if models is None:
        return None
    return LlmLyricsCorrector(
        models.primary,
        fallback_model=models.fallback,
        timeout=max(45.0, float(models.timeout)),
    )
