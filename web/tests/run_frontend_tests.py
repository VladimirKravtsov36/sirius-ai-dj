"""Run the mocked web-frontend checks in a headless Chromium/Chrome browser."""

from __future__ import annotations

import functools
import html
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parents[1]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args: object) -> None:
        pass


def chrome_path() -> str:
    candidates = [
        shutil.which("chrome"),
        shutil.which("msedge"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit("Chrome or Edge not found; cannot run frontend tests.")


def main() -> int:
    handler = functools.partial(QuietHandler, directory=str(WEB_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with tempfile.TemporaryDirectory(prefix="pickles-web-tests-") as profile:
            command = [
                chrome_path(),
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                f"--user-data-dir={profile}",
                "--virtual-time-budget=8000",
                "--dump-dom",
                f"http://127.0.0.1:{port}/tests/frontend.html",
            ]
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=90,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                print("Chrome did not finish the frontend tests in 90 seconds.")
                return 2
    finally:
        server.shutdown()
        server.server_close()

    match = re.search(r'<pre id="out">(.*?)</pre>', result.stdout, re.S)
    if match is None:
        print("Frontend tests did not write results. Browser output:")
        print(result.stdout[-4000:])
        print(result.stderr[-2000:])
        return 2
    lines = html.unescape(match.group(1)).splitlines()
    for line in lines:
        print(line)
    if any(line.startswith("FAIL") or line.startswith("THREW") for line in lines):
        return 1
    print(f"Frontend checks passed: {sum(line.startswith('PASS') for line in lines)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
