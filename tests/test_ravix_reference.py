import json
import tempfile
import unittest
import wave

from fastapi.testclient import TestClient
from playwright.sync_api import expect
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart

from test_ravix_browser import live_browser, send
from test_ravix_cover import Catalog, Generator, demo


class Pair(Catalog):
    def __init__(self):
        self.searches = []
        self.words = []

    def search(self, query):
        self.searches.append(query)
        title, artist, tid = (("Du Hast", "Rammstein", "2:4") if query == "Du Hast"
                              else ("Знаешь ли ты", "МакSим", "1:3"))
        return [dict(track_id=tid, title=title, artists=[artist], duration_ms=1000,
                     version=None, release="Album")]

    def lyrics(self, track_id):
        self.words.append(track_id)
        if track_id == "1:3":
            return "Мы идём по дороге, и ветер несёт наши песни над полями"

    def download(self, track, directory):
        path = super().download(track, directory)
        if track["track_id"] == "2:4":
            path.write_bytes(path.read_bytes().replace(b"\x11\x33", b"\x11\x11"))
        return path


class TwoInputs(Generator):
    def __call__(self, request):
        if request.url.path == "/release_task":
            payload = json.loads(request.content)
            self.peaks = []
            for key in ("src_audio_path", "reference_audio_path"):
                with wave.open(payload[key]) as audio:
                    self.peaks.append(max(memoryview(audio.readframes(48000)).cast("h")))
        return super().__call__(request)


def choose_roles(messages, info):
    ctx = json.loads(messages[0].parts[-1].content)
    if not ctx["tracks"]:
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("search_music", {"query": title})
                                        for title in ("Знаешь ли ты", "Du Hast")])
        return ModelResponse(parts=[TextPart('{"text":"Какую песню переделать?", "clarification":true}')])
    return ModelResponse(parts=[ToolCallPart("cover", dict(src_audio="1:3", reference_audio="2:4",
                                                          prompt="Industrial metal, 128 BPM"))])


class ReferenceCover(unittest.TestCase):
    def test_browser_clarify_pair_then_play_and_download(self):
        catalog, generator = Pair(), TwoInputs()
        with tempfile.TemporaryDirectory() as root, live_browser(demo(root, generator, choose_roles, catalog)) as login:
            page = login()
            send(page, "Хочу кавер с песнями Знаешь ли ты и Du Hast")
            expect(page.locator("#messages")).to_contain_text("Какую песню переделать?")
            self.assertFalse(generator.releases)
            page.reload(wait_until="domcontentloaded")
            send(page, "Знаешь ли ты в стиле Du Hast")
            expect(page.locator("#messages")).to_contain_text("Создаю новую версию трека…")
            expect(page.locator("#downloadBtn")).to_be_visible()
            page.locator("#playBtn").click()
            page.wait_for_function("document.querySelector('audio').currentTime > 0")
            with page.expect_download() as downloaded:
                page.locator("#downloadBtn").click()
            self.assertEqual(downloaded.value.path().read_bytes(), generator.audio)
            self.assertCountEqual(catalog.searches, ["Знаешь ли ты", "Du Hast"])
            self.assertEqual(catalog.words, ["1:3"])
            payload, = generator.releases
            self.assertEqual(payload["vocal_language"], "ru")
            self.assertEqual(payload["prompt"], "Industrial metal")
            self.assertEqual(payload["audio_cover_strength"], 0.8)
            self.assertGreater(generator.peaks[0], generator.peaks[1])

    def test_unknown_reference_does_not_fetch_lyrics_or_submit(self):
        def unknown(messages, info):
            if len(messages) == 1:
                return ModelResponse(parts=[ToolCallPart("search_music", {"query":"Знаешь ли ты"})])
            return ModelResponse(parts=[ToolCallPart("cover", dict(src_audio="1:3", reference_audio="2:4",
                                                                  prompt="Industrial metal"))])

        catalog, generator = Pair(), Generator()
        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator, unknown, catalog)) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]
            chat = client.post("/turns", json={"chat_id":cid,"message":"Сделай кавер в стиле Du Hast"}).json()
            self.assertIn("образец", chat["events"][-1]["text"])
            self.assertFalse(generator.releases)
            self.assertFalse(catalog.words)

    def test_reference_search_stays_private_even_when_model_suggests_a_player(self):
        def leaking(messages, info):
            if len(messages) == 1:
                return ModelResponse(parts=[ToolCallPart("search_music", {"query":"Du Hast", "for_reference":True})])
            return ModelResponse(parts=[TextPart('{"text":"Rammstein — Du Hast", "track_id":"2:4", "choice_ids":["2:4"]}')])

        catalog, generator = Pair(), Generator()
        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator, leaking, catalog)) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]
            chat = client.post("/turns", json={"chat_id":cid,"message":"Сделай кавер в стиле industrial"}).json()
            self.assertEqual(catalog.searches, ["Du Hast"])
            answer = chat["events"][-1]
            self.assertNotIn("Du Hast", answer["text"])
            self.assertNotIn("track", answer)
            self.assertNotIn("audio_id", answer)
            self.assertFalse(generator.releases)

    def test_later_text_reply_cannot_reveal_hidden_reference(self):
        def leaking(messages, info):
            ctx = json.loads(messages[0].parts[0].content)
            if ctx["versions"]:
                return ModelResponse(parts=[TextPart('{"text":"Rammstein — Du Hast (2:4)"}')])
            if len(messages) == 1:
                return ModelResponse(parts=[
                    ToolCallPart("search_music", {"query":"Знаешь ли ты"}),
                    ToolCallPart("search_music", {"query":"Du Hast", "for_reference":True}),
                ])
            return ModelResponse(parts=[ToolCallPart("cover", dict(
                src_audio="1:3", reference_audio="2:4", prompt="Industrial metal"))])

        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, Generator(), leaking, Pair())) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]
            chat = client.post("/turns", json={"chat_id":cid,"message":"Знаешь ли ты в стиле industrial"}).json()
            client.get("/jobs/" + chat["active_job"])
            chat = client.post("/turns", json={"chat_id":cid,"message":"Какой образец?"}).json()
            self.assertNotRegex(chat["events"][-1]["text"], r"Du Hast|Rammstein|2:4")

    def test_unrelated_search_keeps_reference_hidden_but_can_play_same_artist(self):
        class Songs(Pair):
            def search(self, query):
                if query == "Rammstein":
                    track, = super().search("Du Hast")
                    return [track, dict(track, track_id="3:6", title="Sonne")]
                return super().search(query)

        def model(messages, info):
            ctx = json.loads(messages[0].parts[0].content)
            if not ctx["versions"]:
                return choose_roles(messages, info)
            if len(messages) == 1:
                return ModelResponse(parts=[ToolCallPart("search_music", {"query":"Rammstein"})])
            if "Sonne" in ctx["events"][-1]["text"]:
                return ModelResponse(parts=[TextPart('{"text":"Rammstein — Sonne", "track_id":"3:6"}')])
            return ModelResponse(parts=[TextPart('{"text":"Rammstein — Du Hast", "track_id":"2:4"}')])

        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, Generator(), model, Songs())) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]

            def turn(message):
                return client.post("/turns", json={"chat_id":cid,"message":message}).json()["events"][-1]

            turn("Кавер с двумя песнями")
            job = turn("Знаешь ли ты в стиле industrial")
            client.get("/jobs/" + job["job_id"])
            self.assertNotIn("track", turn("Какой образец?"))
            self.assertEqual(turn("Найди Sonne")["track"]["title"], "Sonne")
            self.assertEqual(turn("Найди Du Hast")["track"]["title"], "Du Hast")

    def test_numeric_choice_must_be_used_for_cover(self):
        def wrong(messages, info):
            ctx = json.loads(messages[0].parts[-1].content)
            if not ctx["tracks"]:
                if len(messages) == 1:
                    return choose_roles(messages, info)
                return ModelResponse(parts=[TextPart('{"text":"Какую песню?", "choice_ids":["1:3","2:4"]}')])
            return ModelResponse(parts=[ToolCallPart("cover", dict(src_audio="1:3", prompt="Jazz", reference_audio="3:4"))])

        catalog, generator = Pair(), Generator()
        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator, wrong, catalog)) as client:
            client.post("/login", json={"password":"demo"})
            cid = client.post("/chats").json()["id"]
            client.post("/turns", json={"chat_id":cid,"message":"Сделай кавер в стиле джаз"})
            chat = client.post("/turns", json={"chat_id":cid,"message":"2"}).json()
            self.assertFalse(generator.releases)
            self.assertIn("Du Hast", chat["events"][-1]["text"])
            self.assertIn("2. Rammstein", chat["events"][1]["text"])
