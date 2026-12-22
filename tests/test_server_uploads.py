"""Сервер: два своих файла в чате, роли, лимит и сведение без модели."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import server.app as server


def real_wav(seconds: int = 3) -> bytes:
    """Настоящий WAV нужной длительности, чтобы заглушка измерила её."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x01\x00\x02\x00\x7f\x00\xfe\xff" * 2000 * seconds)
    return buffer.getvalue()


def forbidden(*args, **kwargs):
    raise AssertionError("В режиме без модели это не должно вызываться.")


class TwoUploadsAndDefaultMixTests(unittest.TestCase):
    def setUp(self):
        server.reset()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        limits = patch.object(server, "UPLOAD_LIMITS", {})
        limits.start()
        self.addCleanup(limits.stop)
        audio_dir = Path(folder.name) / "audio"
        audio_dir.mkdir()
        folder_patch = patch.object(server, "DATA_DIR", audio_dir)
        folder_patch.start()
        self.addCleanup(folder_patch.stop)
        self.ace_calls: list[object] = []

        def ace_factory():
            self.ace_calls.append(object())
            raise AssertionError("ACE-Step не должен вызываться.")

        for name, value in (
            ("SEARCH", forbidden),
            ("LYRICS", forbidden),
            ("ACE_CLIENT", ace_factory),
        ):
            patched = patch.object(server, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        self.client = TestClient(server.app)
        self.addCleanup(self.client.close)
        self.chat = self.new_chat()

    def new_chat(self) -> str:
        response = self.client.post("/chats")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["chat_id"]

    def upload(self, name: str, content: bytes, role: str = "source", *,
               chat_id: str | None = None, status: int = 200) -> dict:
        response = self.client.post(
            "/audio",
            files={"file": (name, content, "audio/wav")},
            data={"role": role, "chat_id": chat_id or self.chat},
        )
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def ask(self, text: str) -> dict:
        response = self.client.post("/turns", json={"message": text, "chat_id": self.chat})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    @contextlib.contextmanager
    def default_mode(self):
        with (
            patch.dict("os.environ", {"AI_DJ_AGENT": ""}),
            patch.object(server, "MODEL_FACTORY", None),
            patch.object(server, "FALLBACK_FACTORY", None),
            patch.object(server, "run_turn", forbidden),
        ):
            yield

    def test_two_uploads_give_source_then_reference_and_stay_playable(self):
        first = self.upload("Первый.wav", real_wav(), role="source")
        second = self.upload("Второй.wav", real_wav(), role="reference")

        chat = server.CHATS[self.chat]
        self.assertEqual(chat.context.selected["source"].audio_id, first["audio_id"])
        self.assertEqual(chat.context.selected["reference"].audio_id, second["audio_id"])
        self.assertEqual(set(chat.uploads), {first["audio_id"], second["audio_id"]})
        self.assertEqual(set(chat.files), {first["audio_id"], second["audio_id"]})
        for uploaded in (first, second):
            self.assertTrue(server.AUDIO_FILES[uploaded["audio_id"]].is_file())
            playable = self.client.get(f"/audio/{uploaded['audio_id']}")
            self.assertEqual(playable.status_code, 200)
            self.assertTrue(playable.content.startswith(b"RIFF"))
        state = self.client.get(f"/chats/{self.chat}").json()
        self.assertEqual(state["source_title"], "Первый")
        self.assertEqual(state["reference_title"], "Второй")
        self.assertEqual([entry["title"] for entry in state["queue"]], ["Первый", "Второй"])

    def test_third_upload_is_409_with_exact_text_and_keeps_existing_pair(self):
        first = self.upload("Первый.wav", real_wav(), role="source")
        second = self.upload("Второй.wav", real_wav(), role="reference")
        files_before = {path.name for path in server.DATA_DIR.glob("*.wav")}

        response = self.client.post(
            "/audio",
            files={"file": ("Третий.wav", real_wav(), "audio/wav")},
            data={"role": "source", "chat_id": self.chat},
        )

        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"], "Можно прикрепить не больше двух файлов.")
        self.assertIn("Можно прикрепить не больше двух файлов.", response.text)
        chat = server.CHATS[self.chat]
        self.assertEqual(set(chat.uploads), {first["audio_id"], second["audio_id"]})
        self.assertEqual(set(chat.files), {first["audio_id"], second["audio_id"]})
        self.assertEqual(set(server.UPLOADS), {first["audio_id"], second["audio_id"]})
        self.assertEqual(chat.context.selected["source"].audio_id, first["audio_id"])
        self.assertEqual(chat.context.selected["reference"].audio_id, second["audio_id"])
        self.assertEqual([entry.title for entry in chat.queue], ["Первый", "Второй"])
        self.assertEqual({path.name for path in server.DATA_DIR.glob("*.wav")}, files_before)

    def test_failed_second_upload_keeps_first_source_and_chat_usable(self):
        first = self.upload("Первый.wav", real_wav(), role="source")

        broken = self.client.post(
            "/audio",
            files={"file": ("broken.wav", b"not audio " * 200, "audio/wav")},
            data={"role": "reference", "chat_id": self.chat},
        )
        self.assertEqual(broken.status_code, 400, broken.text)
        with patch.object(server, "ingest_upload", side_effect=RuntimeError("boom")):
            crashed = self.client.post(
                "/audio",
                files={"file": ("crash.wav", real_wav(), "audio/wav")},
                data={"role": "reference", "chat_id": self.chat},
            )
        self.assertEqual(crashed.status_code, 500, crashed.text)

        chat = server.CHATS[self.chat]
        self.assertEqual(set(chat.uploads), {first["audio_id"]})
        self.assertEqual(set(chat.files), {first["audio_id"]})
        self.assertEqual(chat.context.selected["source"].audio_id, first["audio_id"])
        self.assertNotIn("reference", chat.context.selected)
        self.assertTrue(server.AUDIO_FILES[first["audio_id"]].is_file())
        self.assertEqual([entry.title for entry in chat.queue], ["Первый"])

        with self.default_mode():
            edited = self.ask("Сделай веселее")
        self.assertEqual(edited["kind"], "ask")
        self.assertEqual(edited["message"], server.OWN_UPLOAD_EDIT_ANSWER)
        self.assertIsNone(edited["plan"])
        self.assertEqual(self.ace_calls, [])

        second = self.upload("Второй.wav", real_wav(), role="reference")
        with self.default_mode():
            mixed = self.ask("Сведи")
        self.assertEqual(mixed["kind"], "ready", mixed)
        self.assertEqual(mixed["plan"]["source_id"], first["audio_id"])
        self.assertEqual(mixed["plan"]["reference_id"], second["audio_id"])
        self.assertEqual(mixed["result_kind"], "mix")

    def test_default_mode_mixes_two_uploads_for_each_trigger_phrase(self):
        first = self.upload("Первый.wav", real_wav(), role="source")
        second = self.upload("Второй.wav", real_wav(), role="reference")

        with self.default_mode():
            for phrase in ("Сведи эти две песни", "Соедини два трека", "Сделай переход между ними"):
                with self.subTest(phrase=phrase):
                    result = self.ask(phrase)
                    self.assertEqual(result["kind"], "ready", result)
                    self.assertEqual(result["plan"]["operation"], "mix_tracks")
                    self.assertEqual(result["plan"]["source_id"], first["audio_id"])
                    self.assertEqual(result["plan"]["reference_id"], second["audio_id"])
                    self.assertEqual(result["result_kind"], "mix")
                    self.assertFalse(result["stub"])
                    self.assertNotIn(result["result_audio_id"],
                                     {first["audio_id"], second["audio_id"]})
                    self.assertIn("Настоящий переход", result["result_note"])
                    self.assertEqual(
                        self.client.get(f"/audio/{result['result_audio_id']}").status_code, 200
                    )
                    queue = result["queue"]
                    self.assertEqual([entry["title"] for entry in queue[:2]], ["Первый", "Второй"])
                    self.assertIn(result["result_audio_id"], [entry["audio_id"] for entry in queue])
                    self.assertTrue(all(entry["available"] for entry in queue))
        self.assertEqual(self.ace_calls, [])

    def test_default_mode_mixes_named_uploads_in_named_order(self):
        first = self.upload("Первый файл.wav", real_wav(), role="source")
        second = self.upload("Второй файл.wav", real_wav(), role="reference")

        with self.default_mode():
            result = self.ask("Сведи «Второй файл» с «Первый файл»")

        self.assertEqual(result["kind"], "ready", result)
        self.assertEqual(result["plan"]["operation"], "mix_tracks")
        self.assertEqual(result["plan"]["source_id"], second["audio_id"])
        self.assertEqual(result["plan"]["reference_id"], first["audio_id"])
        self.assertEqual(result["result_kind"], "mix")
        self.assertEqual(
            [entry["title"] for entry in result["queue"]],
            ["Первый файл", "Второй файл", "Второй файл → Первый файл"],
        )
        self.assertIn(result["result_audio_id"], server.AUDIO_FILES)
        self.assertTrue(server.AUDIO_FILES[result["result_audio_id"]].is_file())

    def test_default_mode_edit_of_own_file_asks_and_never_calls_ace(self):
        self.upload("Первый.wav", real_wav(), role="source")
        self.upload("Второй.wav", real_wav(), role="reference")
        expected = (
            "Изменить звучание своего файла сейчас не могу: нейросеть выключена. "
            "Слушать и сводить файлы можно."
        )

        with self.default_mode():
            for message in ("Сделай веселее", "В стиле джаз", "Сделай громче",
                            "Добавь бас в начале", "Сделай в стиле рок"):
                with self.subTest(message=message):
                    result = self.ask(message)
                    self.assertEqual(result["kind"], "ask", result)
                    self.assertIsNone(result["plan"])
                    self.assertEqual(result["message"], expected)
                    self.assertIsNone(result["result_audio_id"])
                    self.assertIsNone(result["result_kind"])

        self.assertEqual(self.ace_calls, [])
        self.assertEqual([entry.title for entry in server.CHATS[self.chat].queue],
                         ["Первый", "Второй"])

    def test_two_uploads_and_mix_survive_trim_audio_at_low_file_limit(self):
        self.assertEqual(server.MAX_UPLOAD_BYTES, 100_000_000)
        self.assertEqual(server.MAX_TRACK_MS, 15 * 60_000)
        first = self.upload("Первый.wav", real_wav(), role="source")
        second = self.upload("Второй.wav", real_wav(), role="reference")

        with self.default_mode(), patch.object(server, "MAX_SAVED_WAVS", 2):
            result = self.ask("Сведи")

        self.assertEqual(result["result_kind"], "mix", result)
        ids = [first["audio_id"], second["audio_id"], result["result_audio_id"]]
        for audio_id in ids:
            self.assertIn(audio_id, server.AUDIO_FILES)
            self.assertTrue(server.AUDIO_FILES[audio_id].is_file())
        chat = server.CHATS[self.chat]
        self.assertEqual(set(chat.uploads), {first["audio_id"], second["audio_id"]})
        self.assertEqual(set(chat.files), set(ids))
        self.assertEqual([entry.audio_id for entry in chat.queue], ids)
        self.assertTrue(all(entry["available"] for entry in server._queue_view(chat)["queue"]))

    def test_old_upload_survives_trim_even_without_queue_or_selection(self):
        first = self.upload("старый.wav", real_wav(), role="source")
        chat = server.CHATS[self.chat]
        chat.context.selected.clear()
        chat.queue.clear()
        chat.queue_pos = -1
        upload_path = server.AUDIO_FILES[first["audio_id"]]
        old = time.time() - 1000
        os.utime(upload_path, (old, old))
        orphan = server.DATA_DIR / "0000000000000001.wav"
        orphan.write_bytes(b"fixture")

        with patch.object(server, "MAX_SAVED_WAVS", 1):
            server._trim_audio()

        self.assertTrue(upload_path.is_file())
        self.assertIn(first["audio_id"], chat.uploads)
        self.assertIn(first["audio_id"], server.AUDIO_FILES)
        self.assertFalse(orphan.exists())


if __name__ == "__main__":
    unittest.main()
