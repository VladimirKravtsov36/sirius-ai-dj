"""Дополнительные проверки локального сервера: конфликты, роли, подсказка, Range и микс."""

from __future__ import annotations

import asyncio
import io
import json
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

import server.app as server
from yandex_music_search import TrackMatch


def real_wav(seconds: int = 20) -> bytes:
    """Настоящий WAV нужной длительности, чтобы заглушка измерила её."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x01\x00\x02\x00\x7f\x00\xfe\xff" * 2000 * seconds)
    return buffer.getvalue()


def model_reply(decision, calls):
    def reply(messages, info):
        calls.append(decision)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, decision)])

    return FunctionModel(reply)


def fake_catalog_resolver(calls):
    """Скачать без сети: положить настоящий WAV под именем audio_id.wav."""
    def resolve(track_id, *, duration_ms=None, output_dir):
        calls.append(track_id)
        audio_id = "cat" + track_id.replace(":", "")
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        (Path(output_dir) / f"{audio_id}.wav").write_bytes(real_wav(20))
        return server.AudioRef(audio_id=audio_id, duration_ms=20_000, track_id=track_id)

    return resolve


class ServerEdgesTests(unittest.TestCase):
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
        self.client = TestClient(server.app)
        self.addCleanup(self.client.close)
        self.chat = self.client.post("/chats").json()["chat_id"]

    def ask(self, text):
        response = self.client.post("/turns", json={"message": text, "chat_id": self.chat})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def upload(self, name, content, role="source"):
        response = self.client.post("/audio", files={"file": (name, content, "audio/wav")},
                                    data={"role": role, "chat_id": self.chat})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_second_turn_while_first_is_running_returns_409(self):
        started = threading.Event()
        calls = []

        async def slow_reply(messages, info):
            calls.append(info)
            started.set()
            await asyncio.sleep(0.3)
            decision = {"action": "ask", "reason": "Уточните запрос."}
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, decision)])

        model = FunctionModel(slow_reply)
        chat_id = self.chat
        results = {}
        errors = {}

        def send(label, wait_for_first):
            client = TestClient(server.app)
            try:
                if wait_for_first:
                    started.wait(5)
                response = client.post("/turns", json={"message": f"Запрос {label}", "chat_id": chat_id})
                results[label] = response.status_code
                if wait_for_first:
                    response = client.post("/audio", files={"file": ("test.wav", b"wav", "audio/wav")},
                                           data={"chat_id": chat_id})
                    results["upload"] = response.status_code
            except Exception as error:
                errors[label] = error
            finally:
                client.close()

        with patch.object(server, "MODEL_FACTORY", lambda: model), \
                patch.object(server, "SEARCH", self.fail):
            first = threading.Thread(target=send, args=("first", False))
            second = threading.Thread(target=send, args=("second", True))
            first.start()
            second.start()
            first.join(10)
            second.join(10)

        self.assertFalse(first.is_alive())
        self.assertFalse(second.is_alive())
        self.assertEqual(errors, {})
        self.assertTrue(started.is_set(), "Первый запрос не дошёл до модели.")
        self.assertEqual(results, {"first": 200, "second": 409, "upload": 409})
        self.assertEqual(len(calls), 1)

    def test_reference_survives_new_source_upload(self):
        reference = self.upload("a.wav", real_wav(30), role="reference")
        source = self.upload("b.wav", real_wav(30), role="source")
        decision = {"action": "ready", "operation": "mix_tracks",
                    "source_query": f"upload:{source['audio_id']}",
                    "reference_query": f"upload:{reference['audio_id']}"}

        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])), \
                patch.object(server, "SEARCH", self.fail):
            result = self.ask("Сведи эти две песни")

        self.assertEqual(result["kind"], "ready", result)
        self.assertEqual(result["plan"]["source_id"], source["audio_id"])
        self.assertEqual(result["plan"]["reference_id"], reference["audio_id"])

    def test_upload_hint_is_cleared_by_next_message(self):
        calls = []
        decision = {"action": "ready", "operation": "restyle_by_text",
                    "source_query": "Demo", "caption": "Jazz"}

        def search(query):
            return [TrackMatch("demo:1", "Demo", None, ("Artist",), None, 100_000)]

        def unavailable(track_id, *, duration_ms=None, output_dir):
            raise server.AudioUnavailableError("Нет полного файла.")

        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, calls)), \
                patch.object(server, "SEARCH", search), \
                patch.object(server, "CATALOG_RESOLVER", unavailable):
            offered = self.ask("Сделай Demo джазовой")
            hint = self.ask("2")
            again = self.ask("Сделай Demo джазовой")

        self.assertEqual(offered["kind"], "ask")
        self.assertEqual(offered["ask_kind"], "audio_unavailable")
        self.assertEqual(hint["kind"], "ask")
        self.assertEqual(hint["message"], server.UPLOAD_HINT)
        self.assertEqual(again["kind"], "ask")
        self.assertEqual(again["ask_kind"], "audio_unavailable")
        self.assertNotEqual(again["message"], server.UPLOAD_HINT)
        self.assertEqual(len(calls), 2)

    def test_stale_two_after_normal_message_goes_to_model(self):
        calls = []
        decisions = [
            {"action": "ready", "operation": "restyle_by_text",
             "source_query": "Demo", "caption": "Jazz"},
            {"action": "ask", "reason": "Уточните, что изменить."},
        ]

        def reply(messages, info):
            calls.append(info)
            decision = decisions[min(len(calls) - 1, len(decisions) - 1)]
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, decision)])

        def search(query):
            return [TrackMatch("demo:1", "Demo", None, ("Artist",), None, 100_000)]

        def unavailable(track_id, *, duration_ms=None, output_dir):
            raise server.AudioUnavailableError("Нет полного файла.")

        with patch.object(server, "MODEL_FACTORY", lambda: FunctionModel(reply)), \
                patch.object(server, "SEARCH", search), \
                patch.object(server, "CATALOG_RESOLVER", unavailable):
            offered = self.ask("Сделай Demo джазовой")
            hint = self.ask("2")
            normal = self.ask("сделай громче")
            calls_before = len(calls)
            after_two = self.ask("2")

        self.assertEqual(offered["ask_kind"], "audio_unavailable")
        self.assertEqual(hint["message"], server.UPLOAD_HINT)
        self.assertEqual(normal["kind"], "ask")
        self.assertEqual(after_two["kind"], "ask")
        self.assertEqual(len(calls), calls_before + 1)

    def test_audio_range_request_returns_partial_content(self):
        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(
                {"action": "ask", "reason": "Уточните запрос."}, [])), \
                patch.object(server, "SEARCH", self.fail):
            uploaded = self.upload("range.wav", real_wav(20))
            response = self.client.get(f"/audio/{uploaded['audio_id']}",
                                       headers={"Range": "bytes=0-99"})

        self.assertEqual(response.status_code, 206, response.text)
        self.assertEqual(len(response.content), 100)

    def test_mix_of_two_catalogue_tracks_registers_result(self):
        resolve_calls = []
        search_calls = []

        def search(query):
            search_calls.append(query)
            return [TrackMatch(f"demo:{query}", query, None, ("Artist",), None, 20_000)]

        decision = {"action": "ready", "operation": "mix_tracks",
                    "source_query": "Demo", "reference_query": "Other"}

        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])), \
                patch.object(server, "SEARCH", search), \
                patch.object(server, "CATALOG_RESOLVER", fake_catalog_resolver(resolve_calls)):
            result = self.ask("Сведи Demo с Other")

        self.assertEqual(result["kind"], "ready", result)
        self.assertEqual(result["result_kind"], "mix")
        self.assertIn(result["result_audio_id"], server.AUDIO_FILES)
        self.assertTrue(server.AUDIO_FILES[result["result_audio_id"]].is_file())
        self.assertEqual(search_calls, ["Demo", "Other"])

    def test_unknown_audio_id_is_404(self):
        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(
                {"action": "ask", "reason": "Уточните запрос."}, [])), \
                patch.object(server, "SEARCH", self.fail):
            response = self.client.get("/audio/does-not-exist")

        self.assertEqual(response.status_code, 404)

    def test_offer_of_one_chat_is_not_consumed_from_another_chat(self):
        offered = server.TurnResult(kind="ask", ask_kind="audio_unavailable", message="Нет полного файла.")
        regular = server.TurnResult(kind="ask", message="Уточните запрос.")
        handler = AsyncMock(side_effect=[offered, regular, regular, regular])
        other_chat = self.client.post("/chats").json()["chat_id"]

        def other(message):
            return self.client.post("/turns", json={"message": message, "chat_id": other_chat})

        with (
            patch.object(server, "run_turn", handler),
            patch.object(server, "MODEL_FACTORY", lambda: None),
        ):
            self.ask("Ищу файл")
            self.assertEqual(other("2").json()["message"], "Уточните запрос.")
            self.assertEqual(self.ask("2")["message"], server.UPLOAD_HINT)
            self.assertEqual(other("2").json()["message"], "Уточните запрос.")
        contexts = [call.args[1] for call in handler.call_args_list]
        self.assertEqual(len({id(context) for context in contexts}), 2)  # свой контекст у каждого чата

    def test_upload_during_turn_in_same_chat_is_409_and_leaves_selection_intact(self):
        started, release = threading.Event(), threading.Event()

        async def slow_reply(messages, info):
            started.set()
            await asyncio.to_thread(release.wait, 5)
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name,
                                                      {"action": "ask", "reason": "Уточните запрос."})])

        with (
            patch.object(server, "MODEL_FACTORY", lambda: FunctionModel(slow_reply)),
            TestClient(server.app) as other,
        ):
            chat_id = self.chat
            thread = threading.Thread(target=lambda: other.post(
                "/turns", json={"message": "Долгий запрос", "chat_id": chat_id}))
            thread.start()
            self.assertTrue(started.wait(5))
            busy = self.client.post("/audio", files={"file": ("a.wav", real_wav(20), "audio/wav")},
                                    data={"role": "reference", "chat_id": chat_id})
            release.set()
            thread.join(10)
        self.assertEqual(busy.status_code, 409, busy.text)
        self.assertEqual(server.UPLOADS, {})  # отказ не оставил файл и не изменил выбор
        self.assertEqual(server.CHATS[chat_id].context.selected, {})

    def test_secrets_are_redacted_from_turn_validation_and_logs(self):
        secret = "review-test-private-key"
        result = server.TurnResult(kind="error", message=f"Upstream: {secret}")
        handler = AsyncMock(side_effect=[result, RuntimeError(secret)])
        with (
            patch.dict("os.environ", {"OPENROUTER_API_KEY": secret}),
            patch.object(server, "run_turn", handler),
            patch.object(server, "MODEL_FACTORY", lambda: None),
        ):
            response = self.client.post("/turns", json={"message": secret, "chat_id": self.chat})
            self.assertNotIn(secret, response.text)
            self.assertNotIn(secret, handler.call_args.args[0])
            invalid = self.client.post("/turns", json={"message": [secret], "chat_id": self.chat})
            self.assertEqual(invalid.status_code, 422)
            self.assertNotIn(secret, invalid.text)
            with self.assertLogs("server.app", "WARNING") as logs:
                crashed = self.client.post("/turns", json={"message": "Проверка", "chat_id": self.chat})
            self.assertEqual(crashed.status_code, 500)
            self.assertNotIn(secret, crashed.text + "".join(logs.output))
            history = self.client.get(f"/chats/{self.chat}").json()
            self.assertNotIn(secret, json.dumps(history, ensure_ascii=False))

    def test_yandex_auth_failure_is_not_replaced_by_anonymous_search(self):
        with (
            patch.dict("os.environ", {"YANDEX_MUSIC_TOKEN": "review-test-token"}),
            patch("yandex_music.Client") as client,
            patch.object(server, "search_yandex") as search,
        ):
            client.return_value.init.side_effect = RuntimeError("review-test-token")
            with self.assertLogs("server.app", "WARNING") as logs:
                with self.assertRaisesRegex(server.AudioDownloadError, "Проверьте токен"):
                    server.search_catalog("Demo")
            search.assert_not_called()
            self.assertNotIn("review-test-token", "".join(logs.output))
            client.return_value.init.side_effect = None
            server.search_catalog("Demo")
            search.assert_called_once_with("Demo", client=client.return_value)

    def test_storage_prunes_old_wavs_and_keeps_selected_files(self):
        server.DATA_DIR.mkdir(parents=True, exist_ok=True)
        paths = []
        for index in range(3):
            audio_id = f"{index:016x}"
            path = server.DATA_DIR / f"{audio_id}.wav"
            path.write_bytes(b"fixture")
            server.AUDIO_FILES[audio_id] = path
            paths.append(path)
        chat = server.new_chat()
        chat.context.selected["source"] = server.TrackRef(
            role="source", query="Demo", title="Demo", track_id="demo:1", audio_id=paths[0].stem,
        )
        with patch.object(server, "MAX_SAVED_WAVS", 2):
            server._trim_audio(paths[2].stem)
        self.assertTrue(paths[0].is_file())
        self.assertTrue(paths[2].is_file())
        self.assertFalse(paths[1].exists())
        self.assertNotIn(paths[1].stem, server.AUDIO_FILES)


if __name__ == "__main__":
    unittest.main()
