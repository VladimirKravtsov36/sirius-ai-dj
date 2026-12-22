import json
import tempfile
import unittest

from fastapi.testclient import TestClient
from playwright.sync_api import expect
from pydantic_ai.messages import ModelResponse, ToolCallPart

from test_ravix_browser import live_browser, send
from test_ravix_cover import Generator, demo
from test_ravix_reference import Pair

WORDS = "Свет за окном и наши следы на снегу\nСлышишь, как ветер шумит во дворе?"


class Missing(Pair):
    def lyrics(self, track_id):
        self.words.append(track_id)
        return None


def reference(messages, info):
    ctx = json.loads(messages[0].parts[-1].content)
    if not ctx["tracks"] and len(messages) == 1:
        return ModelResponse(parts=[ToolCallPart("search_music", {"query": title})
                                    for title in ("Знаешь ли ты", "Du Hast")])
    return ModelResponse(parts=[ToolCallPart("cover", dict(src_audio="1:3", reference_audio="2:4",
                                                         prompt="Heavy riffs", cover_strength=.8))])


class MissingLyrics(unittest.TestCase):
    def test_resume_after_restart_without_cross_session_reuse(self):
        catalog, generator = Missing(), Generator()
        with tempfile.TemporaryDirectory() as root:
            with TestClient(demo(root, generator, reference, catalog)) as owner:
                owner.post("/login", json={"password":"demo"})
                cid = owner.post("/chats").json()["id"]
                turn = {"chat_id":cid, "message":"Знаешь ли ты в стиле Du Hast"}
                prompt = owner.post("/turns", json=turn).json()["events"][-1]
                self.assertEqual((prompt["status"], prompt["reason"]), ("needs_input", "lyrics_missing"))
                self.assertFalse(generator.releases)
            app = demo(root, generator, reference, catalog)
            with TestClient(app) as returning:
                returning.cookies.update(owner.cookies)
                chat = returning.post("/turns", json=dict(turn, message=WORDS)).json()
                self.assertIn("active_job", chat)
                payload, = generator.releases
                self.assertEqual(payload["lyrics"], WORDS)
                self.assertEqual(payload["prompt"], "Heavy riffs")
                self.assertEqual(payload["audio_cover_strength"], .8)
                self.assertIn("reference_audio_path", payload)
                self.assertEqual(len(catalog.searches), 2)
                returning.get("/jobs/" + chat["active_job"])
                returning.post("/login", json={"password":"demo"})
                turn["chat_id"] = returning.post("/chats").json()["id"]
                prompt = returning.post("/turns", json=turn).json()["events"][-1]
                self.assertEqual(prompt["reason"], "lyrics_missing")
                self.assertEqual(len(generator.releases), 1)

    def test_browser_resume_download_reuse_without_sending_words_to_model(self):
        contexts = []

        def observe(messages, info):
            contexts.append(messages[0].parts[-1].content)
            return reference(messages, info)

        catalog, generator = Missing(), Generator()
        with tempfile.TemporaryDirectory() as root, live_browser(demo(root, generator, observe, catalog)) as login:
            page = login()
            send(page, "Знаешь ли ты в стиле Du Hast")
            expect(page.locator("#messages")).to_contain_text("Вставьте")
            page.reload(wait_until="domcontentloaded")
            expect(page.locator("#messages")).to_contain_text("Вставьте")
            send(page, WORDS)
            expect(page.locator("#downloadBtn")).to_be_visible(timeout=10000)
            with page.expect_download() as downloaded:
                page.locator("#downloadBtn").click()
            self.assertEqual(downloaded.value.path().read_bytes(), generator.audio)
            send(page, "Ещё один вариант")
            expect(page.locator("#messages")).to_contain_text("Создаю новую версию трека…")
            self.assertEqual([p["lyrics"] for p in generator.releases], [WORDS, WORDS])
            self.assertEqual(catalog.words, ["1:3"])
            self.assertEqual(len(contexts), 3)
            self.assertEqual(json.loads(contexts[-1])["versions"][0]["prompt"], "Heavy riffs")
            self.assertTrue(all("Свет за окном" not in context for context in contexts))

    def test_conflict_keeps_prompt_and_retry_out_of_model(self):
        catalog, generator = Missing(), Generator()
        calls = []

        def observe(messages, info):
            calls.append(messages[0].parts[-1].content)
            return reference(messages, info)

        with tempfile.TemporaryDirectory() as root, TestClient(demo(root, generator, observe, catalog)) as client:
            client.post("/login", json={"password":"demo"})
            first, second = [client.post("/chats").json()["id"] for _ in range(2)]
            for cid in (first, second):
                client.post("/turns", json={"chat_id":cid,"message":"Знаешь ли ты в стиле Du Hast"})
            jid = client.post("/turns", json={"chat_id":first,"message":WORDS}).json()["active_job"]
            retry = {"chat_id":second,"message":WORDS}
            self.assertEqual(client.post("/turns", json=retry).status_code, 409)
            client.get("/jobs/" + jid)
            self.assertIn("active_job", client.post("/turns", json=retry).json())
            self.assertEqual(len(calls), 4)
