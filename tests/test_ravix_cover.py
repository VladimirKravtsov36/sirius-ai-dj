import json
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from playwright.sync_api import expect
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from server.ravix import create_app
from test_cover_mvp import wav
from test_ravix_browser import live_browser, send


class Catalog:
    def search(self, query):
        if query == "Fly Me to the Moon":
            return [dict(track_id="45:67", title=query, artists=["Frank Sinatra"],
                         duration_ms=1000, version=None, release="Album")]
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
        return ModelResponse(parts=[
            ToolCallPart("search_music", {"query": "Psychosocial"}),
            ToolCallPart("search_music", {"query": "Fly Me to the Moon", "for_reference": True}),
        ])
    return ModelResponse(parts=[ToolCallPart("cover", dict(src_audio="12:34", prompt="Uptempo jazz",
                                                          reference_audio="45:67"))])


class Generator:
    def __init__(self):
        self.releases = []
        self.ports = []

    def __call__(self, request):
        self.ports.append(request.url.port)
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
    def test_submit_with_original_words_and_fixed_preset(self):
        generator = Generator()
        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator)) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]
            chat = client.post("/turns", json={"chat_id":cid,"message":"Psychosocial в стиле джаз"}).json()
            self.assertIn("job_id", chat["events"][-1], chat)
            payload, = generator.releases
            self.assertTrue(Path(payload.pop("src_audio_path")).is_file())
            self.assertTrue(Path(payload.pop("reference_audio_path")).is_file())
            self.assertEqual(payload, dict(
                model="acestep-v15-xl-turbo", task_type="cover", audio_cover_strength=0.8,
                cover_noise_strength=0, inference_steps=8, guidance_scale=1, shift=3,
                instrumental=False, thinking=False, use_format=False, use_cot_caption=False,
                use_cot_language=False, use_random_seed=False, seed=20261219, batch_size=1,
                audio_format="wav", prompt="Uptempo jazz", vocal_language="en",
                lyrics=Catalog().lyrics("12:34"),
            ))
            self.assertNotIn(root, json.dumps(chat))
            self.assertEqual(client.get("/jobs/" + chat["active_job"]).json()["status"], "done")
            self.assertEqual(generator.ports, [18002, 18002, 18002])

    def test_unavailable_reference_is_replaced_before_the_only_submission(self):
        class Fallback(Catalog):
            def search(self, query):
                tracks = super().search(query)
                if query == "Fly Me to the Moon":
                    tracks.append(dict(tracks[0], track_id="45:68"))
                return tracks

            def download(self, track, directory):
                attempts.append(track["track_id"])
                if track["track_id"] == "45:67":
                    raise FileNotFoundError("unavailable")
                return super().download(track, directory)

        def model(messages, info):
            context = json.loads(messages[0].parts[-1].content)
            if context["versions"]:
                versions.extend(context["versions"])
                return ModelResponse(parts=[TextPart('{"text":"Готово"}')])
            if len(messages) == 1:
                return respond(messages, info)
            return ModelResponse(parts=[ToolCallPart("cover", dict(
                src_audio="12:34", prompt="Swing jazz", reference_audio="45:67",
                reference_candidates=["45:68"]))])

        attempts, versions = [], []
        generator = Generator()
        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator, model, Fallback())) as client:
            client.post("/login", json={"password": "demo"})
            cid = client.post("/chats").json()["id"]
            chat = client.post("/turns", json={"chat_id": cid, "message": "Psychosocial в стиле джаз"}).json()
            self.assertEqual(attempts, ["12:34", "45:67", "45:68"])
            release, = generator.releases
            self.assertTrue(Path(release["reference_audio_path"]).is_file())
            self.assertEqual(client.get("/jobs/" + chat["active_job"]).json()["status"], "done")
            client.post("/turns", json={"chat_id": cid, "message": "Спасибо"})
            self.assertEqual(versions[0]["reference_audio"], "45:68")

    def test_without_suggested_backup_only_another_release_of_same_song_is_used(self):
        class Fallback(Catalog):
            def search(self, query):
                queries.append(query)
                if query != "Frank Sinatra Fly Me to the Moon":
                    return super().search(query)
                track, = super().search("Fly Me to the Moon")
                return [track, dict(track, track_id="2:3", artists=["Other"]),
                        dict(track, track_id="3:4", title="Other"), dict(track, track_id="45:68")]

            def download(self, track, directory):
                attempts.append(track["track_id"])
                if track["track_id"] == "45:67":
                    raise FileNotFoundError("unavailable")
                return super().download(track, directory)

        attempts, queries, generator = [], [], Generator()
        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator, catalog=Fallback())) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]
            chat = client.post("/turns", json={"chat_id":cid, "message":"Psychosocial джаз"}).json()
            self.assertEqual(attempts, ["12:34", "45:67", "45:68"])
            self.assertEqual(queries.count("Frank Sinatra Fly Me to the Moon"), 1)
            self.assertNotIn("45:68", json.dumps(chat))
            self.assertEqual(len(generator.releases), 1)

    def test_tempo_only_prompt_requires_style_before_submission(self):
        def model(messages, info):
            if len(messages) == 1:
                return respond(messages, info)
            return ModelResponse(parts=[ToolCallPart("cover", dict(
                src_audio="12:34", reference_audio="45:67", prompt="115 BPM"))])

        generator = Generator()
        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator, model)) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]
            chat = client.post("/turns", json={"chat_id":cid, "message":"Psychosocial 115 BPM"}).json()
            self.assertIn("звучание", chat["events"][-1]["text"])
            self.assertFalse(generator.releases)

    def test_numeric_tempo_omitted_even_when_requested(self):
        def model(messages, info):
            if len(messages) == 1:
                return respond(messages, info)
            return ModelResponse(parts=[ToolCallPart("cover", dict(
                src_audio="12:34", reference_audio="45:67", prompt="Swing jazz, 115 BPM, muted trumpet"))])

        for request in ["джаз", "джаз 98 BPM", "джаз 102 удара в минуту"]:
            generator = Generator()
            with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator, model)) as client:
                client.post("/login", json={"password": "demo"})
                cid = client.post("/chats").json()["id"]
                client.post("/turns", json={"chat_id": cid, "message": "Psychosocial в стиле " + request})
                payload, = generator.releases
                self.assertNotIn("bpm", payload)
                self.assertNotRegex(payload["prompt"], r"115|98|102|(?i:bpm)")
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
