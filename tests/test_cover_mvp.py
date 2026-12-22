import io
import json
import tempfile
import unittest
import wave
from pathlib import Path

import httpx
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
