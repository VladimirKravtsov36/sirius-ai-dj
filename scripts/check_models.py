"""Проверка настроенных моделей с тестовым каталогом. Запросы могут быть платными."""
import asyncio
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic_ai.exceptions import ModelHTTPError  # noqa: E402

from agent import ConversationContext  # noqa: E402
from agent.core import build_agent  # noqa: E402
from agent.prompts import user_prompt  # noqa: E402
from agent.runtime import load_models  # noqa: E402
from agent.session import AgentDeps  # noqa: E402


def search(query):
    from yandex_music_search import TrackMatch

    return [TrackMatch("demo:1", query, None, ("Artist",), "Album", 200_000)]


async def attempt(model, timeout):
    label = model.model_name
    deps = AgentDeps(context=ConversationContext(), search=search, resolve_audio=None)
    started = time.monotonic()
    try:
        async with asyncio.timeout(timeout):
            run = await build_agent(model).run(user_prompt("Найди Du hast", {}, []), deps=deps)
        print(f"{label}: OK {run.output.action} | {time.monotonic() - started:.0f} s")
    except ModelHTTPError as error:
        print(f"{label}: HTTP {error.status_code}")
    except Exception as error:  # noqa: BLE001 - the check must print any failure
        print(f"{label}: {type(error).__name__}")


async def main():
    models = load_models()
    await attempt(models.primary, models.timeout)
    if models.fallback:
        await attempt(models.fallback, models.timeout)


asyncio.run(main())
