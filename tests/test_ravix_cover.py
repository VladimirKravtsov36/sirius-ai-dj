import json
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from playwright.sync_api import expect
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from server.ravix import create_app
from test_cover_mvp import wav
from test_ravix_browser import live_browser, send


class Catalog:
    def search(self, query):
        return [dict(track_id="12:34", title="Psychosocial", artists=["Slipknot"],
                     duration_ms=1000, version=None, release="Album")]

    def download(self, track, directory):
        source = directory / "music.wav"
        source.write_bytes(wav())
        return source

    def lyrics(self, track_id):
        return "We are looking for the stars in the sky and singing through the night"


def respond(messages, info):
    if len(messages) == 1:
        return ModelResponse(parts=[ToolCallPart("search_music", {"query": "Psychosocial"})])
    return ModelResponse(parts=[ToolCallPart("cover", dict(src_audio="12:34", prompt="Uptempo jazz",
                                                          cover_strength=0))])


class Generator:
    def __init__(self):
        self.releases = []

    def __call__(self, request):
        if request.url.path == "/release_task":
            payload = json.loads(request.content)
            self.releases.append(payload)
            self.audio = Path(payload["src_audio_path"]).read_bytes()
            return httpx.Response(200, json={"data":{"task_id":"task-1"}})
        if request.url.path == "/query_result":
            assert json.loads(request.content) == {"task_id_list":["task-1"]}
            return httpx.Response(200, json={"data":[dict(task_id="task-1", status=1,
                result=json.dumps([{"file":"/v1/audio?path=output.wav"}]))]})
        assert request.url.path == "/v1/audio"
        return httpx.Response(200, content=self.audio)


def demo(root, generator, model=respond, catalog=None):
    from server.generation import Ace
    return create_app(Path(root), "demo", model=FunctionModel(model), catalog=catalog or Catalog(),
                      ace=Ace("test", Path(root), transport=httpx.MockTransport(generator)))


class TextCover(unittest.TestCase):
    def test_submit_with_original_words_and_zero_strength(self):
        generator = Generator()
        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator)) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]
            chat = client.post("/turns", json={"chat_id":cid,"message":"Psychosocial в стиле джаз"}).json()
            self.assertIn("job_id", chat["events"][-1], chat)
            payload, = generator.releases
            self.assertNotIn("bpm", payload)
            self.assertEqual(payload["shift"], 1)
            self.assertEqual(payload["audio_cover_strength"], 0)
            self.assertEqual(payload["vocal_language"], "en")
            self.assertEqual(payload["lyrics"], Catalog().lyrics("12:34"))
            self.assertNotIn("reference_audio_path", payload)
            self.assertEqual(payload["task_type"], "cover")
            self.assertNotIn(root, json.dumps(chat))

    def test_tempo_only_when_requested(self):
        def model(messages, info):
            if len(messages) == 1:
                return respond(messages, info)
            return ModelResponse(parts=[ToolCallPart("cover", dict(
                src_audio="12:34", prompt="Swing jazz, 115 BPM, muted trumpet"))])

        for request, expected in [("джаз", None), ("джаз 98 BPM", 98), ("джаз 102 удара в минуту", 102)]:
            generator = Generator()
            with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator, model)) as client:
                client.post("/login", json={"password": "demo"})
                cid = client.post("/chats").json()["id"]
                client.post("/turns", json={"chat_id": cid, "message": "Psychosocial в стиле " + request})
                payload, = generator.releases
                self.assertEqual(payload.get("bpm"), expected)
                self.assertNotIn("115 BPM", payload["prompt"])
                self.assertIn("muted trumpet", payload["prompt"])

    def test_browser_wait_play_download(self):
        generator = Generator()
        with tempfile.TemporaryDirectory() as root, live_browser(demo(root, generator)) as login:
            page = login()
            send(page, "Сделай Slipknot — Psychosocial в стиле джаз")
            expect(page.locator("#messages")).to_contain_text("Создаю новую версию трека…")
            expect(page.locator("#prompt")).to_be_disabled()
            expect(page.locator("#downloadBtn")).to_be_visible()
            expect(page.locator("#prompt")).to_be_enabled()
            page.locator("#playBtn").click()
            page.wait_for_function("document.querySelector('audio').currentTime > 0")
            page.locator("#seekBar").press("Home")
            with page.expect_download() as downloaded:
                page.locator("#downloadBtn").click()
            self.assertEqual(downloaded.value.path().read_bytes(), generator.audio)
            self.assertEqual(len(generator.releases), 1)

    def test_limit_rejected_before_submission(self):
        class TooLong(Catalog):
            def search(self, query):
                return [dict(super().search(query)[0], duration_ms=481000)]

        generator = Generator()
        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator, catalog=TooLong())) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]
            chat = client.post("/turns", json={"chat_id":cid,"message":"Psychosocial в стиле джаз"}).json()
            self.assertIn("8 минут", chat["events"][-1]["text"])
            self.assertFalse(generator.releases)
