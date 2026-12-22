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
