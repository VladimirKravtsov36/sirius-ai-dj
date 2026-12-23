"""Shows which models answer right now. Run by check-models.cmd."""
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
from agent.runtime import turn_models  # noqa: E402
from agent.session import AgentDeps  # noqa: E402


def search(query):
    from yandex_music_search import TrackMatch

    return [TrackMatch("demo:1", query, None, ("Artist",), "Album", 200_000)]


async def attempt(label, model, text):
    deps = AgentDeps(context=ConversationContext(), search=search, resolve_audio=None)
    started = time.time()
    try:
        run = await build_agent(model).run(user_prompt(text, {}, []), deps=deps)
        print(f"{label}: OK {run.output.action} | {time.time() - started:.0f} s")
    except ModelHTTPError as error:
        print(f"{label}: HTTP {error.status_code} | {str(error.body)[:160]}")
    except Exception as error:  # noqa: BLE001 - the check must print any failure
        print(f"{label}: {type(error).__name__}: {str(error)[:160]}")


async def main():
    first, fallbacks = turn_models()
    chain = ([first] if first else []) + list(fallbacks)
    if not chain:
        print("No model keys loaded. Add a key with add-key.cmd (OpenRouter or Gemini).")
        return
    for model in chain:
        name = getattr(model, "model_name", "") or type(model).__name__
        await attempt(f"{name[:40]:40}", model, "Find Du hast")
    print("OK = the model works. HTTP 403/429 = OpenRouter refuses. HTTP 400 = Gemini rejects our request.")


asyncio.run(main())
