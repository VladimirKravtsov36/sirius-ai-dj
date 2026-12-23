"""Проверка доступности ACE-Step: одна строка — живой сервер или нет.

Запуск на сервере RunPod (ACE-Step на той же машине):
    /opt/ravix-venv/bin/python scripts/check_acestep.py
Адрес берётся из ACESTEP_URL, по умолчанию http://127.0.0.1:18002.
"""
import asyncio
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ravix.acestep_client import AceStepClient, AceStepError  # noqa: E402


async def main() -> None:
    url = os.environ.get("ACESTEP_URL", "http://127.0.0.1:18002")
    client = AceStepClient(url)
    try:
        health = await client.health()
        info = " ".join(str(v) for k, v in health.items()
                        if k in ("model", "model_name", "status", "version") and v)
        print(f"ACE-Step OK {url} {info}".rstrip())
    except AceStepError as error:
        print(f"ACE-Step FAIL {url}: {error.kind} {error.detail}")
        raise SystemExit(1) from None
    finally:
        await client.aclose()


asyncio.run(main())
