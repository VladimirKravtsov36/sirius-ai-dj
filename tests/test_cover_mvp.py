import io
import json
import tempfile
import unittest
import wave
from pathlib import Path

from fastapi.testclient import TestClient

from server.cover_storage import Storage


def wav():
    data = io.BytesIO()
    with wave.open(data, 'wb') as w:
        w.setparams((1, 2, 8000, 0, 'NONE', ''))
        w.writeframes(b'\x11\x33\x00\x00' * 4000)
    return data.getvalue()


class StorageTests(unittest.TestCase):
    def test_partial_write_does_not_destroy_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Storage(Path(tmp))
            session, chat = 'a' * 32, 'b' * 32
            store.save_chat(session, chat, {"events": ["first"]})
            store.save_chat(session, chat, {"events": ["second"]})
            latest = max((Path(tmp) / 'sessions' / session / chat).glob('*.json'))
            latest.write_text('{"events":')
            self.assertEqual(Storage(Path(tmp)).load_chat(session, chat)["events"], ["first"])


class Sessions(unittest.TestCase):
    def test_reference_stays_private_during_generation_and_on_reopen(self):
        from pydantic_ai.messages import ModelResponse, ToolCallPart
        from test_ravix_cover import Generator, demo
        from test_ravix_reference import Pair

        def respond(messages, info):
            if len(messages) == 1:
                return ModelResponse(parts=[ToolCallPart("search_music", {"query": title})
                                            for title in ("Знаешь ли ты", "Du Hast")])
            return ModelResponse(parts=[ToolCallPart("cover", dict(
                src_audio="1:3", reference_audio="2:4", prompt="Industrial metal"))])

        def check_public(chat):
            self.assertFalse(set(chat) - {"id", "title", "updated", "events", "active_job"})
            for value in ("Du Hast", "Rammstein", "2:4"):
                self.assertNotIn(value, json.dumps(chat))

        generator = Generator()
        with tempfile.TemporaryDirectory() as root:
            with TestClient(demo(root, generator, respond, Pair())) as client:
                client.post("/login", json={"password": "demo"})
                cid = client.post("/chats").json()["id"]
                chat = client.post("/turns", json={
                    "chat_id": cid, "message": "Сделай Знаешь ли ты в стиле индастриал-метал",
                }).json()
                self.assertIn("reference_audio_path", generator.releases[0])
                check_public(chat)
                self.assertEqual(client.get("/jobs/" + chat["active_job"]).json()["status"], "done")
            with TestClient(demo(root, generator, respond, Pair())) as reopened:
                reopened.cookies.update(client.cookies)
                saved = reopened.get("/chats/" + cid).json()
                check_public(saved)
                result = saved["events"][-1]
                self.assertEqual(result["track"]["title"], "Знаешь ли ты")
                for key in ("audio_id", "original_audio_id"):
                    self.assertEqual(reopened.get("/audio/" + result[key]).status_code, 200)

    def test_owner_only_history_survives_restart(self):
        from server.ravix import create_app

        with tempfile.TemporaryDirectory() as root:
            def restart():
                return TestClient(create_app(Path(root), 'пароль'))

            owner = restart()
            self.assertEqual(owner.get('/chats').status_code, 401)
            self.assertEqual(owner.post('/login', json={'password': 'wrong'}).status_code, 401)
            owner.post('/login', json={'password': 'пароль'})
            first = owner.post('/chats').json()
            self.assertEqual(first['events'], [])
            owner.post('/turns', json={'chat_id': first['id'], 'message': 'Музыка'})
            second = owner.post('/chats').json()
            other = restart()
            other.post('/login', json={'password': 'пароль'})
            self.assertEqual(other.get('/chats').json(), [])
            target = '/chats/' + first['id']
            self.assertEqual(other.get(target).status_code, 404)
            again = restart()
            again.cookies.update(owner.cookies)
            self.assertEqual(again.get(target).json()['events'][0]['text'], 'Музыка')
            self.assertEqual(again.get('/chats/' + second['id']).json()['events'], [])
