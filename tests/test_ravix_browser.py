import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager

from playwright.sync_api import sync_playwright, expect


@contextmanager
def serve(root, port):
    env = dict(os.environ, RAVIX_DATA=root, RAVIX_PASSWORD="demo", OPENROUTER_API_KEY="")
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "server.ravix:configured_app",
                             "--factory", "--port", str(port), "--log-level", "warning"], env=env)
    try:
        for _ in range(400):
            if proc.poll() is not None:
                raise RuntimeError("uvicorn failed")
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(.05)
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=10)


class Browser(unittest.TestCase):
    def test_chats(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            url = "http://127.0.0.1:%s" % (port := sock.getsockname()[1])
        with tempfile.TemporaryDirectory() as root, sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))

            def login():
                page = browser.new_context().new_page()
                page.on("pageerror", lambda e: print(e))
                page.set_default_timeout(5000)
                page.goto(url, wait_until="domcontentloaded", timeout=25000)
                page.get_by_label("Пароль").fill("demo")
                page.get_by_text("Войти", exact=True).click()
                expect(page.locator("#prompt")).to_be_enabled()
                return page

            with serve(root, port):
                page = login()
                page.locator("#prompt").fill("Найди Du Hast")
                page.locator("#prompt").press("Enter")
                expect(page.locator("#messages")).to_contain_text("Найди Du Hast")
                page.get_by_title("Новый чат", exact=True).first.click()
                expect(page.locator("#messages")).not_to_contain_text("Найди Du Hast")
                expect(login().locator("#chatList")).not_to_contain_text("Найди Du Hast")
            with serve(root, port):
                page.set_viewport_size({"width": 390, "height": 844})
                page.reload(wait_until="domcontentloaded", timeout=25000)
                page.locator("#bottomNav button").first.click()
                page.locator("#chatList").get_by_text("Найди Du Hast").click()
                expect(page.locator("#messages")).to_contain_text("Найди Du Hast")
                page.locator("#bottomNav button").first.click()
                page.locator("#themeSwitch").click()
                expect(page.locator("html")).to_have_attribute("data-theme", "night")
            browser.close()


@contextmanager
def live_browser(app):
    """Run a real app with external providers supplied by the scenario."""
    import threading
    import uvicorn
    with socket.socket() as sock, sync_playwright() as pw:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
        thread.start()
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        try:
            def login():
                page = browser.new_context().new_page()
                page.set_default_timeout(10000)
                page.goto(url, wait_until="domcontentloaded")
                page.get_by_label("Пароль").fill("demo")
                page.get_by_text("Войти", exact=True).click()
                expect(page.locator("#prompt")).to_be_enabled()
                return page
            yield login
        finally:
            browser.close()
            server.should_exit = True
            thread.join(timeout=10)


def send(page, text):
    page.locator("#prompt").fill(text)
    page.locator("#prompt").press("Enter")
    expect(page.locator("#messages")).to_contain_text(text)


class SearchBrowser(unittest.TestCase):
    def test_listen_and_reload(self):
        from pathlib import Path
        from pydantic_ai.messages import ModelResponse, ToolCallPart, TextPart
        from pydantic_ai.models.function import FunctionModel
        from server.ravix import create_app
        from test_cover_mvp import wav
        downloads = []

        def respond(messages, info):
            if len(messages) == 1:
                return ModelResponse(parts=[ToolCallPart("search_music", {"query":"Du Hast"})])
            return ModelResponse(parts=[TextPart('{"text":"Нашёл","track_id":"12:34"}')])

        class Catalog:
            def search(self, query):
                return [dict(track_id="12:34", title="Du Hast", artists=["Rammstein"],
                             duration_ms=1000, version=None, release="Sehnsucht")]

            def download(self, track, directory):
                downloads.append(track["track_id"])
                source = directory / "music.wav"
                source.write_bytes(wav())
                return source

        with tempfile.TemporaryDirectory() as root:
            app = create_app(Path(root), "demo", model=FunctionModel(respond), catalog=Catalog())
            with live_browser(app) as login:
                page = login()
                send(page, "Найди Du Hast")
                expect(page.locator("#trackName")).to_have_text("Du Hast")
                page.locator("#playBtn").click()
                page.wait_for_function("document.querySelector('audio').currentTime > 0")
                page.locator("#seekBar").press("Home")
                url = page.locator("audio").evaluate("a => a.src")
                self.assertEqual(page.request.get(url, headers={"Range":"bytes=0-10"}).status, 206)
                self.assertEqual(login().request.get(url).status, 404)
                page.reload(wait_until="domcontentloaded")
                expect(page.locator("#trackName")).to_have_text("Du Hast")
                self.assertEqual(downloads, ["12:34"])
