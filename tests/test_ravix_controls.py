import json
import tempfile
import unittest
from pathlib import Path

from playwright.sync_api import expect
from pydantic_ai.messages import ModelResponse, ToolCallPart

from test_ravix_browser import live_browser, send
from test_ravix_cover import Generator, demo
from test_ravix_reference import Pair, choose_roles


class Songs(Pair):
    def lyrics(self, track_id):
        words = super().lyrics(track_id)
        return words or "Wir gehen durch die Stadt und hören die Musik der Menschen auf der Straße."

    def search(self, query):
        match, = super().search(query)
        if query == "Кино":
            match.update(track_id="3:6", title="Звезда", artists=["Кино"])
        elif query == "ABBA":
            match.update(track_id="4:7", title="Dancing Queen", artists=["ABBA"])
        return [match]


class Recorded(Generator):
    def __init__(self):
        super().__init__()
        self.inputs = []

    def __call__(self, request):
        if request.url.path == "/release_task":
            payload = json.loads(request.content)
            self.inputs.append([Path(payload[key]).read_bytes() for key in
                                ("src_audio_path", "reference_audio_path") if key in payload])
        return super().__call__(request)


def model(messages, info):
    ctx = json.loads(messages[0].parts[0].content)
    if not ctx["versions"]:
        return choose_roles(messages, info)
    change = ctx.get("role_change", {})
    if change.get("action") == "replace" and len(messages) == 1:
        query = "ABBA" if len(ctx["versions"]) == 2 else "Кино"
        return ModelResponse(parts=[ToolCallPart("search_music", {"query":query, "for_reference":True})])
    prompt = {"swap":"Russian pop ballad", "replace":"Post-punk"}.get(change.get("action"), "Acoustic pop")
    replacement = "4:7" if len(ctx["versions"]) == 2 else "3:6"
    # Stale roles from an earlier turn must not override explicit directions.
    return ModelResponse(parts=[ToolCallPart("cover", dict(src_audio="1:3", prompt=prompt,
        reference_audio=replacement if len(messages) > 1 else "2:4"))])


class Controls(unittest.TestCase):
    def test_browser_roles_and_language(self):
        catalog, generator = Songs(), Recorded()
        with tempfile.TemporaryDirectory() as root, live_browser(demo(root, generator, model, catalog)) as login:
            page = login()
            messages = page.locator("#messages")
            send(page, "А теперь наоборот")
            expect(messages).to_contain_text("две записи")
            self.assertFalse(generator.releases)
            send(page, "Знаешь ли ты и Du Hast")
            expect(messages).to_contain_text("Какую песню переделать?")
            send(page, "Знаешь ли ты в стиле Du Hast")
            expect(messages).to_contain_text("Версия 1", timeout=10000)
            send(page, "А теперь наоборот")
            expect(messages).to_contain_text("Версия 2", timeout=10000)
            self.assertEqual(generator.inputs[0][::-1], generator.inputs[1])
            self.assertEqual(generator.releases[1]["vocal_language"], "de")
            self.assertIn("Wir gehen", generator.releases[1]["lyrics"])
            self.assertEqual(generator.releases[1]["prompt"], "Russian pop ballad")
            send(page, "Без референса")
            expect(messages).to_contain_text("Версия 3", timeout=10000)
            self.assertIn("reference_audio_path", generator.releases[2])
            self.assertEqual(generator.inputs[2][0], generator.inputs[1][0])
            expect(messages).not_to_contain_text("Dancing Queen")
            page.reload(wait_until="domcontentloaded")
            send(page, "Замени образец на Кино — Звезда")
            expect(messages).to_contain_text("Версия 4", timeout=10000)
            self.assertEqual(generator.releases[3]["vocal_language"], "de")
            self.assertEqual(generator.inputs[3][0], generator.inputs[1][0])
            self.assertIn("reference_audio_path", generator.releases[3])
            self.assertCountEqual(catalog.searches, ["Знаешь ли ты", "Du Hast", "ABBA", "Кино"])
            expect(page.get_by_label("Версия трека").locator("option")).to_have_count(6)
