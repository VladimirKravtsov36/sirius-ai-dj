#!/usr/bin/env python3
"""Smoke-test for the ACE-Step 1.5 XL Turbo API (RunPod, port 18002).

Checks /health, submits one 10-second instrumental techno job, polls the
status and downloads the WAV. Standard library only.

Usage (SSH tunnel open: ssh -N -L 18002:127.0.0.1:18002 -p PORT root@IP):
    python acestep_api_check.py --key <KEY>
    ACESTEP_API_KEY=<KEY> python acestep_api_check.py --base-url http://127.0.0.1:18002
Key lives on the Pod in /opt/ace-team/key (cat /opt/ace-team/key).
"""
import argparse
import getpass
import json
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

MODEL = "acestep-v15-xl-turbo"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18002")
    parser.add_argument("--key", default="", help="Bearer key from /opt/ace-team/key")
    parser.add_argument("--prompt", default="Melodic techno, deep bass, 124 BPM")
    parser.add_argument("--duration", type=int, default=10, help="Audio length in seconds")
    parser.add_argument("--timeout", type=int, default=600, help="Generation wait, seconds")
    parser.add_argument("--out", default="", help="Output WAV path (default ace-<task_id>.wav)")
    args = parser.parse_args()

    key = args.key or __import__("os").environ.get("ACESTEP_API_KEY", "").strip()
    if not key:
        key = getpass.getpass("Ключ ACE-Step: ").strip()
    if not key:
        sys.exit("Пустой ключ — передача Authorization: Bearer невозможна")

    def call(path: str, body: dict | None = None):
        data = None if body is None else json.dumps(body).encode()
        req = Request(args.base_url + path, data=data,
                      headers={"Content-Type": "application/json"})
        req.add_unredirected_header("Authorization", "Bearer " + key)
        with urlopen(req, timeout=60) as response:
            if path.startswith("/v1/audio?"):
                return response.read()
            result = json.load(response)
        if result.get("error") or result.get("code") != 200:
            raise RuntimeError(result)
        return result["data"]

    health = call("/health")
    if not health.get("models_initialized") or health.get("loaded_model") != MODEL:
        sys.exit(f"Модель не готова: {health}")
    print(f"health OK: {MODEL} on {args.base_url}")

    job = call("/release_task", {
        "model": MODEL, "prompt": args.prompt,
        "lyrics": "[Instrumental]", "instrumental": True,
        "audio_duration": args.duration,
        "thinking": False, "use_format": False, "use_cot_caption": False,
        "use_cot_language": False, "inference_steps": 8, "guidance_scale": 1,
        "batch_size": 1, "audio_format": "wav",
    })
    task_id = job["task_id"]
    print("task_id", task_id)

    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        row = call("/query_result", {"task_id_list": [task_id]})[0]
        if row["status"] == 2:
            raise RuntimeError(row)
        if row["status"] == 1:
            track = json.loads(row["result"])[0]
            if track["dit_model"] != MODEL or not track["file"].startswith("/v1/audio?"):
                raise RuntimeError(track)
            audio = call(track["file"])
            if audio[8:12] != b"WAVE" or len(audio) <= 44:
                raise RuntimeError("Некорректный WAV")
            output = Path(args.out) if args.out else Path(f"ace-{task_id}.wav")
            output.write_bytes(audio)
            print("OK", MODEL, output.resolve(), len(audio), "байт")
            return
        time.sleep(3)
    raise TimeoutError(
        f"За {args.timeout} c результата нет. Проверьте журнал на сервере "
        f"(tail -n 100 /opt/ravix-team/turbo.log) и статус задания {task_id}"
    )


if __name__ == "__main__":
    main()
