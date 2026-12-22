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
                page = browser.new_page()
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
