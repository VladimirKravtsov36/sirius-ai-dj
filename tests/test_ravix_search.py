import json
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from yandex_music.exceptions import UnauthorizedError


class Search(unittest.TestCase):
    def test_openrouter_request_and_catalog_authorization(self):
        from server.ravix import create_app
        from server.music import openrouter
        seen = []

        def respond(request):
            seen.append(json.loads(request.content))
            call = {"id": "abc", "type": "function", "function": {
                "name": "search_music", "arguments": '{"query":"Du Hast"}'}}
            return httpx.Response(200, json={
                "provider":"Google","id":"a", "object":"chat.completion", "created":1, "model":seen[-1]["model"],
                "choices":[{"index":0, "finish_reason":"tool_calls",
                            "message":{"role":"assistant", "tool_calls":[call]}}]})

        class Denied:
            def search(self, query):
                raise UnauthorizedError("do-not-disclose")

        with tempfile.TemporaryDirectory() as root:
            model = openrouter("test", httpx.AsyncClient(transport=httpx.MockTransport(respond)))
            app = create_app(Path(root), "demo", model=model, catalog=Denied())
            with TestClient(app) as client:
                client.post("/login", json={"password":"demo"})
                cid = client.post("/chats").json()["id"]
                response = client.post("/turns", json={"chat_id":cid,"message":"Найди Du Hast"})
                self.assertEqual(len(seen), 1)
                self.assertEqual(seen[0]["model"], "google/gemini-3.8-flash")
                self.assertEqual(seen[0]["reasoning"]["effort"], "medium")
                self.assertIn("авторизац", response.json()["events"][-1]["text"])
                self.assertNotIn("do-not-disclose", response.text)
