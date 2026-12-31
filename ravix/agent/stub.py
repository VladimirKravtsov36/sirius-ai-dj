"""Детерминированная заглушка агента (пока нет PydanticAI + OpenRouter).

Формат команд в чате (тесты и ручной e2e):

- `cover <src_id> <ref_id> <описание звучания на английском>` — план кавера;
  запасные референсы: `ref=<id1,id2>` в конце строки, до трёх;
- `relyrics <src_id> <новый текст песни>` — замена только слов: музыка source
  не меняется, план без референса (relyrics_by_text);
- любой другой текст — подсказка с форматом команды.

Слова исходника, выбор по номеру и смена ролей — контракт реального агента,
здесь не эмулируются.
"""

from __future__ import annotations

from typing import Any

from .protocol import AgentReply, CoverPlan

HINT = (
    "Я заглушка агента. Отправьте: cover <исходник> <образец> <описание звучания "
    "на английском>. Пример: cover trk-a trk-b 'Jazz trio, swing rhythm, "
    "upright bass, brushed drums'. Либо: relyrics <исходник> <новый текст песни>."
)

PROMPT_LIMIT = 512  # тот же контракт, что у настоящего агента (пункт 5.2 Гоши)


class StubAgent:
    async def run_turn(self, message: str, chat: dict[str, Any]) -> AgentReply:
        text = message.strip()
        if text.casefold().startswith("cover"):
            plan = self._parse_cover(text)
            if plan is None:
                return AgentReply(kind="reply", text=HINT)
            return AgentReply(kind="cover_plan", plan=plan)
        if text.casefold().startswith("relyrics"):
            plan = self._parse_relyrics(text)
            if plan is None:
                return AgentReply(kind="reply", text=HINT)
            return AgentReply(kind="cover_plan", plan=plan)
        return AgentReply(kind="reply", text=HINT)

    @staticmethod
    def _parse_cover(text: str) -> CoverPlan | None:
        parts = text.split(maxsplit=3)
        if len(parts) < 4:
            return None
        _, src, ref, prompt = parts
        candidates: list[str] = []
        tail = prompt.rsplit("ref=", 1)
        if len(tail) == 2 and tail[1].strip():
            candidates = [c for c in tail[1].replace(" ", "").split(",") if c][:3]
            prompt = tail[0].strip()
        if not src or not ref or not prompt:
            return None
        return CoverPlan(
            src_track_id=src,
            prompt=prompt.strip("'\"")[:PROMPT_LIMIT],
            reference_track_id=ref,
            reference_candidates=tuple(candidates),
        )

    @staticmethod
    def _parse_relyrics(text: str) -> CoverPlan | None:
        parts = text.split(maxsplit=2)
        if len(parts) < 3 or not parts[1].strip() or not parts[2].strip():
            return None
        _, src, lyrics = parts
        return CoverPlan(
            src_track_id=src,
            prompt="",
            reference_track_id=None,
            operation="relyrics_by_text",
            lyrics=lyrics.strip("'\""),
        )
