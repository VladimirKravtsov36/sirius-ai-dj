"""Public HTTP and Chromium seams, replacing only external providers."""
import tempfile
import unittest

import httpx
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from test_ravix_browser import live_browser, send
from test_ravix_cover import Generator, demo


class Recovery(unittest.TestCase):
    def test_conflict_disconnect_and_return(self):
        class InProgress(Generator):
            ready = False

            def __call__(self, request):
                # The server polls independently even while the browser is offline.
                if request.url.path == "/query_result" and not self.ready:
                    return httpx.Response(200, json={"data": [{"task_id": "task-1", "status": 0}]})
                return super().__call__(request)

        gen = InProgress()
        with tempfile.TemporaryDirectory() as root, live_browser(demo(root, gen)) as login:
            page = login()
            other = page.context.new_page()
            other.goto(page.url, wait_until="domcontentloaded")
            with other.expect_response(lambda response: response.url.endswith("/chats") and response.request.method == "POST"):
                other.locator("#newChatBtn").click()
            expect(other.locator("#prompt")).to_be_enabled()
            page.route("**/jobs/*", lambda route: route.abort())
            send(page, "Psychosocial в стиле джаз")
            other.locator("#prompt").fill("Psychosocial в стиле блюз")
            with other.expect_response("**/turns") as response:
                other.locator("#prompt").press("Enter")
            self.assertEqual(response.value.status, 409)
            expect(other.locator("#toast")).to_contain_text("занят")
            with page.expect_event("requestfailed", predicate=lambda req: "/jobs/" in req.url):
                page.reload(wait_until="domcontentloaded")
                expect(page.locator("#prompt")).to_be_disabled()
            page.unroute("**/jobs/*")
            gen.ready = True
            expect(page.locator("#downloadBtn")).to_be_visible(timeout=9000)
            expect(page.locator("#prompt")).to_be_enabled()
            with page.expect_download() as downloaded:
                page.locator("#downloadBtn").click()
            self.assertEqual(downloaded.value.path().read_bytes(), gen.audio)
            self.assertEqual(len(gen.releases), 1)

    def test_restart_and_transient_status(self):
        class Unavailable(Generator):
            offline = True
            def __call__(self, request):
                if request.url.path == "/query_result" and self.offline:
                    return httpx.Response(503)
                return super().__call__(request)

        gen = Unavailable()
        with tempfile.TemporaryDirectory() as root:
            with TestClient(demo(root, gen)) as client:
                client.post("/login", json={"password":"demo"})
                cid = client.post("/chats").json()["id"]
                session = client.cookies
                jid = client.post("/turns", json={"chat_id":cid,"message":"Jazz"}).json()["active_job"]
            with TestClient(demo(root, gen)) as client:
                client.post("/login", json={"password":"demo"})
                other = client.cookies.get("ravix")
                self.assertEqual(client.get("/jobs/"+jid).status_code, 404)
                cid2 = client.post("/chats").json()["id"]
                self.assertEqual(client.post("/turns", json={"chat_id":cid2,"message":"Jazz"}).status_code, 409)
                client.cookies.update(session)
                self.assertEqual(client.get("/jobs/"+jid).json()["status"], "running")
                gen.offline = False
                result = client.get("/jobs/"+jid).json()["result_audio_id"]
                self.assertTrue(result)
                self.assertEqual(client.get("/jobs/"+jid).json()["result_audio_id"], result)
                client.cookies.clear()
                client.cookies.set("ravix", other)
                self.assertEqual(client.get("/audio/"+result).status_code, 404)
                self.assertEqual(len(gen.releases), 1)

    def test_restart_during_unconfirmed_submission(self):
        import shutil
        from pathlib import Path
        with tempfile.TemporaryDirectory() as root:
            data = Path(root) / "data"
            snapshot = Path(root) / "interrupted"

            class Timeout(Generator):
                def __call__(self, request):
                    super().__call__(request)
                    shutil.copytree(data, snapshot)
                    raise httpx.ReadTimeout("no response")

            gen = Timeout()
            with TestClient(demo(data, gen)) as client:
                client.post("/login", json={"password":"demo"})
                cid = client.post("/chats").json()["id"]
                session = client.cookies
                client.post("/turns", json={"chat_id":cid,"message":"Jazz"})
            with TestClient(demo(snapshot, gen)) as client:
                client.cookies.update(session)
                chat = client.get("/chats/"+cid).json()
                self.assertIn("подтвердить", chat["events"][-1]["text"])
                self.assertFalse(chat.get("active_job"))
                self.assertEqual(len(gen.releases), 1)

    def test_volume_recovers_without_resubmitting(self):
        from pathlib import Path

        gen = Generator()
        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, gen)) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]
            jid = client.post("/turns", json={"chat_id":cid,"message":"Jazz"}).json()["active_job"]
            volume = Path(root) / "generations"
            saved = volume.rename(Path(root) / "paused")
            volume.touch()
            try:
                pending = client.get("/jobs/"+jid).json()
                self.assertEqual(pending["status"], "running")
                self.assertIsNone(pending["result_audio_id"])
            finally:
                volume.unlink()
                saved.rename(volume)
            ready = client.get("/jobs/"+jid).json()
            self.assertEqual(ready["status"], "done")
            self.assertEqual(client.get("/audio/"+ready["result_audio_id"]).content, gen.audio)
            self.assertEqual(len(gen.releases), 1)

    def test_failed_navigation_preserves_job_watcher(self):
        gen = Generator()
        with tempfile.TemporaryDirectory() as root, live_browser(demo(root, gen)) as login:
            page = login()
            send(page, "Psychosocial в стиле джаз")
            expect(page.locator("#prompt")).to_be_disabled()
            page.route("**/chats", lambda route: route.abort())
            with page.expect_event("requestfailed"):
                page.locator("#newChatBtn").click()
            expect(page.locator("#downloadBtn")).to_be_visible(timeout=9000)
            expect(page.locator("#prompt")).to_be_enabled()
