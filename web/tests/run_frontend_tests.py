"""Run the mocked web-frontend checks in a headless Chromium/Chrome browser."""

from __future__ import annotations

import copy
import functools
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

WEB_DIR = Path(__file__).resolve().parents[1]

MOCK_LOCK = threading.Lock()
MOCK_STATE: dict = {
    "chats": [],
    "chat_states": {},
    "turn_responses": {},
    "next_chat": 0,
    "requests": [],
}


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args: object) -> None:
        pass


def empty_chat_state(chat_id: str) -> dict:
    return {
        "chat_id": chat_id,
        "title": "Новый чат",
        "events": [],
        "queue": [],
        "queue_position": None,
        "source_title": None,
        "reference_title": None,
        "last_result_audio_id": None,
    }


class MockHandler(QuietHandler):
    """Serve the static page plus in-memory mocked API responses."""

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def record(self, method: str, path: str, body: dict | None = None) -> None:
        entry: dict = {"method": method, "path": path}
        if body:
            entry["body"] = body
        with MOCK_LOCK:
            MOCK_STATE["requests"].append(entry)

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/__mock/requests":
            with MOCK_LOCK:
                requests = copy.deepcopy(MOCK_STATE["requests"])
            self.send_json(200, {"requests": requests})
            return

        self.record("GET", path)
        if path == "/account":
            self.send_json(200, {"saved": []})
            return
        if path == "/chats":
            with MOCK_LOCK:
                chats = copy.deepcopy(MOCK_STATE["chats"])
            self.send_json(200, {"chats": chats})
            return
        if path.startswith("/chats/"):
            chat_id = unquote(path[len("/chats/"):])
            with MOCK_LOCK:
                state = copy.deepcopy(MOCK_STATE["chat_states"].get(chat_id))
            if state is None:
                self.send_json(404, {"detail": "Чат не найден."})
            else:
                self.send_json(200, state)
            return
        if path.startswith("/audio/"):
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path.startswith("/jobs/"):
            self.send_json(404, {"detail": "Задача не найдена."})
            return
        super().do_GET()

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        body = self.read_json()
        if path == "/__mock/reset":
            with MOCK_LOCK:
                MOCK_STATE["chats"] = copy.deepcopy(body.get("chats") or [])
                MOCK_STATE["chat_states"] = copy.deepcopy(body.get("chat_states") or {})
                MOCK_STATE["turn_responses"] = copy.deepcopy(body.get("turn_responses") or {})
                MOCK_STATE["next_chat"] = int(body.get("next_chat") or 0)
                MOCK_STATE["requests"] = []
            self.send_json(200, {"ok": True})
            return

        self.record("POST", path, body)
        if path == "/chats":
            with MOCK_LOCK:
                MOCK_STATE["next_chat"] += 1
                chat_id = f"mock-chat-{MOCK_STATE['next_chat']}"
                MOCK_STATE["chats"].insert(0, {"chat_id": chat_id, "title": "Новый чат"})
                MOCK_STATE["chat_states"][chat_id] = empty_chat_state(chat_id)
            self.send_json(200, {"chat_id": chat_id})
            return
        if path == "/turns":
            message = str(body.get("message") or "")
            chat_id = body.get("chat_id")
            with MOCK_LOCK:
                response = copy.deepcopy(MOCK_STATE["turn_responses"].get(message))
                if response is not None:
                    response.setdefault("chat_id", chat_id)
                    chat_state = MOCK_STATE["chat_states"].get(chat_id)
                    if chat_state is not None:
                        chat_state.setdefault("events", []).append({"type": "user", "message": message})
                        event = {"type": "answer", **copy.deepcopy(response)}
                        for key in ("queue", "queue_position", "chat_id"):
                            event.pop(key, None)
                        chat_state["events"].append(event)
                        if isinstance(response.get("queue"), list):
                            chat_state["queue"] = copy.deepcopy(response["queue"])
                            chat_state["queue_position"] = response.get("queue_position")
                        if response.get("result_audio_id"):
                            chat_state["last_result_audio_id"] = response["result_audio_id"]
                        if response.get("source_title") is not None:
                            chat_state["source_title"] = response["source_title"]
                        if response.get("reference_title") is not None:
                            chat_state["reference_title"] = response["reference_title"]
                        if not chat_state.get("title") or chat_state.get("title") == "Новый чат":
                            title = message[:40] or "Новый чат"
                            chat_state["title"] = title
                            for chat in MOCK_STATE["chats"]:
                                if chat.get("chat_id") == chat_id:
                                    chat["title"] = title
            if response is None:
                self.send_json(500, {"detail": f"Нет подготовленного ответа для {message!r}"})
            else:
                self.send_json(200, response)
            return
        if path == "/account/saved":
            self.send_json(200, {"saved": []})
            return
        self.send_json(404, {"detail": "Неизвестный адрес."})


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


def run_page(port: int, page: str) -> tuple[list[str] | None, list[str] | None]:
    with tempfile.TemporaryDirectory(prefix="pickles-web-tests-") as profile:
        command = [
            chrome_path(),
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-background-networking",
            "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
            f"--user-data-dir={profile}",
            "--virtual-time-budget=20000",
            "--dump-dom",
            f"http://127.0.0.1:{port}/{page}",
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
            return None, ["Chrome did not finish the frontend tests in 90 seconds."]

    match = re.search(r'<pre id="out">(.*?)</pre>', result.stdout, re.S)
    if match is None:
        return None, [
            "Frontend tests did not write results. Browser output:",
            result.stdout[-4000:],
            result.stderr[-2000:],
        ]
    return html.unescape(match.group(1)).splitlines(), None


def main() -> int:
    handler = functools.partial(MockHandler, directory=str(WEB_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    pages = ("tests/frontend.html", "tests/chat_flow.html")
    overall = 0
    total_passed = 0
    try:
        for page in pages:
            print(f"[{page}]")
            lines, error = run_page(port, page)
            if error is not None:
                for line in error:
                    print(line)
                overall = 2
                continue
            for line in lines:
                print(line)
            passed = sum(line.startswith("PASS") for line in lines)
            total_passed += passed
            print(f"Frontend checks passed: {passed}")
            if any(line.startswith("FAIL") or line.startswith("THREW") for line in lines):
                overall = 1
        if overall == 0:
            print(f"All frontend checks passed: {total_passed}")
    finally:
        server.shutdown()
        server.server_close()
    return overall


if __name__ == "__main__":
    sys.exit(main())
