import json
import tempfile
import unittest
from pathlib import Path

from playwright.sync_api import expect
from pydantic_ai.messages import ModelResponse, ToolCallPart, TextPart
from pydantic_ai.models.function import FunctionModel

from server.ravix import create_app
from test_ravix_browser import live_browser, send


class Catalog:
    def __init__(self):
        self.queries = []

    def search(self, query):
        self.queries.append(query)
        if query == "Безрезультатно":
            return []
        return [
            dict(track_id="1:10", title="Песня", artists=["Один"], release="Весна", version=None, duration_ms=70000),
            dict(track_id="2:20", title="Песня", artists=["Два"], release="Осень", version="live", duration_ms=81000),
        ]


def reply(**kwargs):
    return ModelResponse(parts=[TextPart(json.dumps(kwargs, ensure_ascii=False))])


def respond(messages, info):
    context = json.loads(messages[0].parts[0].content)
    current = context["events"][-1]["text"]
    if current.startswith("Найди"):
        query = current.removeprefix("Найди ")
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("search_music", {"query":query})])
        if not messages[-1].parts[0].content:
            return reply(text="Уточните название")
        return reply(text="Какой релиз?", choice_ids=["1:10", "2:20"])
    if current == "Весна" and context.get("choices"):
        return reply(text="Выбрана Весна", track_id="1:10")
    if current == "Повтори" and context.get("selected_id"):
        return reply(text="Вот он", track_id=context["selected_id"])
    if context.get("chosen_id"):
        return reply(text="Выбран релиз", track_id=context["chosen_id"])
    return reply(text="Уточните запрос")


class Selection(unittest.TestCase):
    def test_choice_survives_reload_and_stays_in_chat(self):
        with tempfile.TemporaryDirectory() as tmp:
            catalog = Catalog()
            app = create_app(Path(tmp), "demo", model=FunctionModel(respond), catalog=catalog)
            with live_browser(app) as login:
                page = login()
                send(page, "Найди Песня")
                messages = page.locator("#messages")
                expect(messages).to_contain_text("2. Два")
                page.reload(wait_until="domcontentloaded")
                send(page, "2")
                expect(page.locator("#trackDesc")).to_contain_text("Осень")
                send(page, "1")
                expect(messages).to_contain_text("нет активного списка")
                page.reload(wait_until="domcontentloaded")
                send(page, "Повтори")
                expect(messages).to_contain_text("Вот он")
                expect(page.locator("#trackDesc")).to_contain_text("Осень")
                page.get_by_title("Новый чат", exact=True).first.click()
                expect(messages).to_be_empty()
                send(page, "2")
                expect(messages).to_contain_text("нет активного списка")
                expect(page.locator("#playerEmpty")).to_be_visible()
                send(page, "Найди Безрезультатно")
                expect(messages).to_contain_text("Уточните название")
                send(page, "Найди Песня")
                expect(messages).to_contain_text("1. Один")
                send(page, "Весна")
                expect(page.locator("#trackDesc")).to_contain_text("Весна")
                self.assertEqual(catalog.queries, ["Песня", "Безрезультатно", "Песня"])

    def test_stale_tab_and_unsupported_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp), "demo", model=FunctionModel(respond), catalog=Catalog())
            with live_browser(app) as login:
                page = login()
                send(page, "Вырежи припев")
                expect(page.locator("#messages")).to_contain_text("кавер всей песни")
                send(page, "Найди Песня")
                expect(page.locator("#messages")).to_contain_text("1. Один")
                old = page.context.new_page()
                old.goto(page.url, wait_until="domcontentloaded")
                expect(old.locator("#messages")).to_contain_text("1. Один")
                send(page, "Найди Песня")
                expect(page.locator("#messages .bot")).to_have_count(3)
                old.locator("#prompt").fill("1")
                old.locator("#prompt").press("Enter")
                expect(old.locator("#toast")).to_contain_text("Список изменился")
                expect(old.locator("#playerEmpty")).to_be_visible()
