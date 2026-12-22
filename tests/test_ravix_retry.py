"""Public HTTP and Chromium seams, replacing only external providers."""
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from test_ravix_browser import live_browser, send
from test_ravix_cover import Generator, demo


class Retry(unittest.TestCase):
    def test_definite_rejection_and_exact_retry(self):
        class Reject(Generator):
            def __call__(self, request):
                response = super().__call__(request)
                if request.url.path == "/release_task" and len(self.releases) == 1:
                    return httpx.Response(400, text="provider-secret")
                return response

        gen = Reject()
        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, gen)) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]
            chat = client.post("/turns", json={"chat_id":cid,"message":"Jazz"}).json()
            event = chat["events"][-1]
            self.assertTrue(event.get("retry"), event)
            self.assertNotIn("provider-secret", str(chat))
            self.assertFalse(Path(gen.releases[0]["src_audio_path"]).exists())
            retry = {"chat_id":cid, "message":"Повторить", "retry_job_id":event["job_id"]}
            jid = client.post("/turns", json=retry).json()["active_job"]
            self.assertEqual(client.get("/jobs/"+jid).json()["status"], "done")
            self.assertEqual(client.post("/turns", json=retry).status_code, 409)
            first, second = gen.releases
            self.assertNotEqual(first.pop("src_audio_path"), second.pop("src_audio_path"))
            self.assertNotEqual(first.pop("reference_audio_path"), second.pop("reference_audio_path"))
            self.assertEqual(first, second)

    def test_browser_failure_corruption_and_retry(self):
        class FailThenCorrupt(Generator):
            def __call__(self, request):
                response = super().__call__(request)
                if request.url.path == "/query_result" and len(self.releases) == 2:
                    return httpx.Response(200, json={"data":[dict(task_id="task-1",status=2)]})
                if request.url.path == "/v1/audio" and len(self.releases) == 3:
                    return httpx.Response(200, content=b"broken")
                return response

        gen = FailThenCorrupt()
        with tempfile.TemporaryDirectory() as root, live_browser(demo(root, gen)) as login:
            page = login()
            send(page, "Psychosocial джаз")
            expect(page.locator("#downloadBtn")).to_be_visible(timeout=9000)
            original = page.locator("audio").get_attribute("src")
            send(page, "Сделай ещё")
            for error in ("не смог создать", "повреждён"):
                expect(page.locator("#messages")).to_contain_text(error, timeout=9000)
                expect(page.locator("#prompt")).to_be_enabled()
                expect(page.locator("audio")).to_have_attribute("src", original)
                page.get_by_role("button", name="Повторить", exact=True).click(timeout=3000)
            expect(page.locator("audio")).not_to_have_attribute("src", original, timeout=9000)
            page.locator("#playBtn").click()
            page.wait_for_function("document.querySelector('audio').currentTime > 0")
            with page.expect_download() as downloaded:
                page.locator("#downloadBtn").click()
            self.assertEqual(downloaded.value.path().read_bytes(), gen.audio)
            self.assertEqual(len(gen.releases), 4)
