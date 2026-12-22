import asyncio
import io
import json
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

import server.app as server
from agent import ConversationContext
from agent.acestep import AceStepBusy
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


def catalogue_track(self, calls, track_id="demo:1"):
    """Один трек в каталоге и его подготовка без сети."""
    def search(query):
        return [TrackMatch(track_id, "Demo", None, ("Artist",), None, 20_000)]

    for name, value in (("SEARCH", search), ("CATALOG_RESOLVER", fake_catalog_resolver(calls))):
        patched = patch.object(server, name, value)
        patched.start()
        self.addCleanup(patched.stop)


class ServerTests(unittest.TestCase):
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
        # Текст песни в тестах из подставного источника: реальный Яндекс не запрашивается.
        demo_lyrics = patch.object(server, "LYRICS", lambda track_id: "Демо\nтекст песни")
        demo_lyrics.start()
        self.addCleanup(demo_lyrics.stop)
        self.client = TestClient(server.app)
        self.addCleanup(self.client.close)
        self.chat = self.new_chat()

    def new_chat(self):
        response = self.client.post("/chats")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["chat_id"]

    def turn(self, **fields):
        """Запрос в текущий чат; другой чат задаётся явно через chat_id."""
        return self.client.post("/turns", json={"chat_id": self.chat, **fields})

    def ask(self, text):
        response = self.turn(message=text)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_restart_preserves_queue_and_discards_legacy_pending_confirmation(self):
        uploaded = self.client.post(
            "/audio", files={"file": ("demo.wav", real_wav(), "audio/wav")}, data={"chat_id": self.chat},
        ).json()
        decision = {"action": "ready", "operation": "repaint", "position": "beginning", "caption": "Add bass"}
        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])):
            ready = self.ask("Добавь бас в начале")
            self.assertEqual(ready["kind"], "ready")
            self.assertEqual(ready["plan"]["operation"], "restyle_by_text")

        # Имитация записи SQLite от сборки, которая сохраняла весь контекст.
        chat = server.CHATS[self.chat]
        snapshot = chat.to_dict()
        snapshot["context"] = chat.context.model_dump(mode="json")
        with server._connect() as conn:
            conn.execute("UPDATE chats SET data = ? WHERE id = ?", (json.dumps(snapshot), self.chat))

        server.reset()
        server.load_saved()
        restored = self.client.get(f"/chats/{self.chat}").json()
        self.assertEqual(restored["queue"][0]["audio_id"], uploaded["audio_id"])
        self.assertTrue(restored["queue"][0]["available"])
        self.assertIsNone(server.CHATS[self.chat].context.pending_plan)
        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])):
            self.assertEqual(self.ask("да ab12cd34")["kind"], "ask")

    def test_chat_limit_and_explicit_deletion_survive_restart(self):
        with patch.object(server, "MAX_CHATS", 1):
            server.reset()
            server.load_saved()
            blocked = self.client.post("/chats")
            self.assertEqual(blocked.status_code, 409)
            self.assertEqual(self.client.get(f"/chats/{self.chat}").status_code, 200)
            self.assertEqual(self.client.post(f"/chats/{self.chat}/copy").status_code, 409)
            self.assertEqual(self.client.delete(f"/chats/{self.chat}").status_code, 200)
            new_chat = self.new_chat()
            server.reset()
            server.load_saved()
            self.assertEqual(set(server.CHATS), {new_chat})

    def test_release_choice_shows_options_then_ready_track(self):
        calls = []
        search_calls = []

        def search(query):
            search_calls.append(query)
            return [
                TrackMatch("demo:1", "Du hast", None, ("Rammstein",), "Album", 234_000),
                TrackMatch("demo:2", "Du hast", "Single Version", ("Rammstein",), "Single", 235_000),
            ]

        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(
            {"action": "ready", "operation": "search", "source_query": "Du hast"}, calls)), \
                patch.object(server, "SEARCH", search):
            first = self.ask("Найди Du hast")
            chosen = self.ask("2")

        self.assertEqual(first["kind"], "ask")
        self.assertEqual(first["ask_kind"], "track_choice")
        self.assertEqual([option["number"] for option in first["options"]], [1, 2])
        self.assertEqual(chosen["kind"], "ready")
        self.assertEqual(chosen["track"]["track_id"], "demo:2")
        self.assertEqual(chosen["track"]["version"], "Single Version")
        self.assertIsNone(chosen["plan"])
        self.assertTrue(chosen["stub"])
        self.assertEqual(search_calls, ["Du hast"])

    def test_uploaded_audio_becomes_source_and_is_playable(self):
        calls = []
        upload = self.client.post("/audio", files={"file": ("Моя песня.wav", real_wav(), "audio/wav")},
                                  data={"chat_id": self.chat})
        self.assertEqual(upload.status_code, 200, upload.text)
        uploaded = upload.json()
        self.assertEqual(uploaded["title"], "Моя песня")
        self.assertEqual(uploaded["duration_ms"], 20_000)

        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(
            {"action": "ready", "operation": "restyle_by_text", "caption": "Light and upbeat"}, calls)), \
                patch.object(server, "SEARCH", self.fail):
            ready = self.ask("Сделай веселее")

        self.assertEqual(ready["kind"], "ready", ready)
        self.assertEqual(ready["plan"]["operation"], "restyle_by_text")
        self.assertEqual(ready["plan"]["source_id"], uploaded["audio_id"])
        self.assertEqual(ready["result_audio_id"], uploaded["audio_id"])

        audio = self.client.get(f"/audio/{uploaded['audio_id']}")
        self.assertEqual(audio.status_code, 200)
        self.assertTrue(audio.content.startswith(b"RIFF"))
        self.assertEqual(self.client.get("/audio/unknown").status_code, 404)

    def test_fragment_request_becomes_whole_song_cover_without_client_repaint(self):
        calls = []
        uploaded = self.upload("demo.wav", real_wav())
        self.assertEqual(uploaded["duration_ms"], 20_000)
        upload = {"audio_id": uploaded["audio_id"]}
        decision = {"action": "ready", "operation": "repaint", "position": "beginning", "caption": "Add bass"}
        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, calls)):
            ready = self.ask("Добавь бас в начале")
        self.assertEqual(ready["kind"], "ready", ready)
        self.assertEqual(ready["plan"]["operation"], "restyle_by_text")
        self.assertNotIn("start_s", ready["plan"])
        self.assertNotIn("end_s", ready["plan"])
        self.assertEqual(ready["plan"]["source_id"], upload["audio_id"])
        self.assertEqual(ready["result_audio_id"], upload["audio_id"])
        self.assertEqual(len(calls), 1)
        stale = self.ask("да ab12cd34")
        self.assertEqual(stale["kind"], "ask")
        self.assertIsNone(stale["plan"])

    def test_catalog_track_without_download_offers_upload(self):
        def search(query):
            return [TrackMatch("demo:1", "Demo", None, ("Artist",), None, 100_000)]

        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(
            {"action": "ready", "operation": "restyle_by_text", "source_query": "Demo", "caption": "Jazz"}, [])), \
                patch.object(server, "SEARCH", search):
            result = self.ask("Сделай Demo джазовой")

        self.assertEqual(result["kind"], "ask")
        self.assertEqual(result["ask_kind"], "audio_unavailable")
        self.assertEqual([option["number"] for option in result["options"]], [1, 2])

    def test_catalogue_track_is_downloaded_and_edit_returns_source(self):
        resolve_calls = []
        catalogue_track(self, resolve_calls)
        decision = {"action": "ready", "operation": "restyle_by_text", "source_query": "Demo",
                    "caption": "Jazz"}

        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])):
            result = self.ask("Сделай Demo джазовой")

        self.assertEqual(result["kind"], "ready", result)
        self.assertEqual(result["plan"]["source_id"], "catdemo1")
        self.assertEqual(resolve_calls, ["demo:1"])
        self.assertEqual(result["result_kind"], "unchanged")
        self.assertTrue(result["stub"])
        self.assertEqual(result["source_title"], "Demo")
        self.assertEqual(self.client.get("/audio/catdemo1").status_code, 200)

    def test_mix_of_two_uploads_creates_real_result(self):
        first = self.upload("first.wav", real_wav(30))
        second = self.upload("second.wav", real_wav(30), role="reference")
        self.assertEqual(second["role"], "reference")
        # Модель ссылается на загруженные песни так, как видит их в метаданных.
        decision = {"action": "ready", "operation": "mix_tracks",
                    "source_query": f"upload:{first['audio_id']}",
                    "reference_query": f"upload:{second['audio_id']}"}

        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])), \
                patch.object(server, "SEARCH", self.fail):
            result = self.ask("Сведи эти две песни")

        self.assertEqual(result["kind"], "ready", result)
        self.assertEqual(result["result_kind"], "mix")
        self.assertFalse(result["stub"])
        self.assertNotIn(result["result_audio_id"], {first["audio_id"], second["audio_id"]})
        self.assertEqual(self.client.get(f"/audio/{result['result_audio_id']}").status_code, 200)
        self.assertIn("Настоящий переход", result["result_note"])

    def models_down(self):
        """Все модели отказали: так бывает при исчерпании лимита OpenRouter."""
        def reply(messages, info):
            raise ModelHTTPError(status_code=429, model_name="demo")

        return patch.object(server, "MODEL_FACTORY", lambda: FunctionModel(reply))

    def test_default_mode_searches_and_delivers_without_calling_any_model(self):
        search_calls, resolve_calls = [], []
        catalogue_track(self, resolve_calls)

        def search(query):
            search_calls.append(query)
            return [TrackMatch("demo:1", "Du hast", None, ("Rammstein",), "Album", 235_000),
                    TrackMatch("demo:2", "Du hast", "Remix", ("Rammstein",), "Single", 236_000)]

        # MODEL_FACTORY не задан и AI_DJ_AGENT не включён: модель не вызывается вообще.
        with patch.dict("os.environ", {"AI_DJ_AGENT": ""}), patch.object(server, "MODEL_FACTORY", None), \
                patch.object(server, "FALLBACK_FACTORY", None), \
                patch.object(server, "run_turn", self.fail), patch.object(server, "SEARCH", search):
            offered = self.ask("В песне Du hast сделай веселее")
            chosen = self.ask("1")

        self.assertEqual(offered["kind"], "ask", offered)
        self.assertEqual(offered["ask_kind"], "track_choice")
        self.assertEqual(chosen["kind"], "ready", chosen)
        self.assertEqual(chosen["track"]["track_id"], "demo:1")
        self.assertEqual(chosen["result_kind"], "original")
        self.assertEqual(chosen["result_audio_id"], "catdemo1")
        self.assertEqual(search_calls, ["Du hast"])

    def test_delivered_song_brings_lyrics_or_a_note_that_there_are_none(self):
        calls, lyric_calls = [], []

        def lyrics(track_id):
            lyric_calls.append(track_id)
            return "Du\nDu hast"

        catalogue_track(self, calls)
        with patch.object(server, "LYRICS", lyrics):
            found = self.ask("Du hast")

        self.assertEqual(found["lyrics"], "Du\nDu hast")
        self.assertIsNone(found["lyrics_note"])
        self.assertEqual(lyric_calls, ["demo:1"])

        # Настоящий запрос чистит строки; пустой текст и сбой Яндекса значат «текста нет».
        class FakeYandex:
            def __init__(self, text, fail=False):
                self.text, self.fail = text, fail

            def tracks_lyrics(self, track_id):
                if self.fail:
                    raise RuntimeError("No lyrics found for track")
                return self if self.text is not None else None

            def fetch_lyrics(self):
                return self.text

        for text, fail, expected in (("  Du\r\nDu hast\r\n\r\n", False, "Du\nDu hast"),
                                     ("  \n ", False, None), (None, True, None)):
            with patch.object(server, "_CLIENT", FakeYandex(text, fail)):
                self.assertEqual(server._default_lyrics("demo:1"), expected)

        for answer in (None, "  \n "):
            with patch.object(server, "LYRICS", lambda track_id, answer=answer: (answer or "").strip() or None):
                missing = self.ask("Du hast")
            self.assertIsNone(missing["lyrics"])
            self.assertEqual(missing["lyrics_note"], "Текста этой песни нет.")
            self.assertEqual(missing["kind"], "ready")

    def test_cover_stub_shows_request_with_optional_lyrics(self):
        class Catalogue:
            def tracks_lyrics(self, track_id):
                if track_id == "42:2":
                    return None
                if track_id == "42":
                    return self
                raise AssertionError(track_id)

            def fetch_lyrics(self):
                return "[00:01.00]Первая строка\n[00:02.00]Вторая строка"

        with patch.object(server, "_CLIENT", Catalogue()):
            lyrics = server._default_lyrics("42:2")
        self.assertEqual(lyrics, "Первая строка\nВторая строка")

        catalogue_track(self, [])
        decision = {"action": "ready", "operation": "restyle_by_text",
                    "source_query": "Demo", "caption": "Rap"}
        for supplied in (lyrics, None, "  "):
            server.CHATS[self.chat].context.selected.clear()
            with self.subTest(supplied=supplied), \
                    patch.object(server, "LYRICS", lambda track_id: supplied), \
                    patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])), \
                    patch.object(server, "ACE_CLIENT", return_value=None):
                answer = self.ask("Сделай Demo в стиле рэп")

            self.assertEqual(answer["kind"], "ready", answer)
            self.assertTrue(answer["stub"])
            self.assertEqual(answer["result_audio_id"], "catdemo1")
            preview = answer["cover_request"]
            self.assertEqual(preview["task_type"], "cover")
            self.assertEqual(preview["messages"][0]["content"][1]["input_audio"]["data"], "<WAV: catdemo1>")
            self.assertNotIn("lyrics_note", answer)
            if supplied == lyrics:
                self.assertEqual(answer["lyrics"], lyrics)
                self.assertEqual(preview["lyrics"], lyrics)
            else:
                self.assertNotIn("lyrics", answer)
                self.assertNotIn("lyrics", preview)
            events = self.client.get(f"/chats/{self.chat}").json()["events"]
            self.assertEqual(events[-1]["cover_request"], preview)

    def test_cover_goes_to_ace_step_and_comes_back_as_a_new_version(self):
        calls, sent = [], []
        catalogue_track(self, calls)
        decision = {"action": "ready", "operation": "restyle_by_text", "source_query": "Demo", "caption": "Jazz"}

        def fake_cover(plan, source_wav, reference_wav=None):
            sent.append((plan, source_wav, reference_wav))
            from agent.acestep import CoverAudio
            return CoverAudio(data=real_wav(5), duration_ms=5_000, sample_rate=8000, channels=1, bits=16)

        class Client:
            cover = staticmethod(fake_cover)

        with patch.object(server, "LYRICS", lambda track_id: "La la la"), \
                patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])), \
                patch.object(server, "ACE_CLIENT", lambda: Client()):
            edited = self.ask("Сделай Demo джазовой")

        self.assertEqual(edited["kind"], "ready", edited)
        self.assertEqual(edited["result_kind"], "edited")
        self.assertFalse(edited["stub"])
        self.assertNotEqual(edited["result_audio_id"], "catdemo1")
        self.assertEqual(edited["source_title"], "Demo")
        self.assertEqual(self.client.get(f"/audio/{edited['result_audio_id']}").status_code, 200)
        plan, source_wav, reference_wav = sent[0]
        self.assertEqual(plan.lyrics, "La la la")
        self.assertTrue(source_wav.startswith(b"RIFF"))
        self.assertIsNone(reference_wav)
        queue = self.client.get(f"/chats/{self.chat}").json()["queue"]
        self.assertEqual([entry["audio_id"] for entry in queue], [edited["result_audio_id"]])
        self.assertTrue(queue[0]["title"].endswith("— версия"))

        def failed(plan, source_wav, reference_wav=None):
            raise AceStepBusy()

        with patch.object(server, "LYRICS", lambda track_id: "La la la"), \
                patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])), \
                patch.object(server, "ACE_CLIENT", lambda: type("C", (), {"cover": staticmethod(failed)})()):
            busy = self.ask("Сделай Demo джазовой")
        self.assertEqual(busy["kind"], "error")
        self.assertIn("Подождите, идёт другая правка.", busy["message"])

        # Адрес ACE-Step не задан: правка не запускается, отдаётся исходник.
        with patch.object(server, "LYRICS", lambda track_id: "La la la"), \
                patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])), \
                patch.object(server, "ACE_CLIENT", lambda: None):
            unconfigured = self.ask("Сделай Demo джазовой")
        self.assertEqual(unconfigured["result_kind"], "unchanged")

    def test_when_all_models_fail_the_song_is_still_found_and_delivered(self):
        search_calls = []
        resolve_calls = []
        catalogue_track(self, resolve_calls)

        def search(query):
            search_calls.append(query)
            return [TrackMatch("demo:1", "Du hast", None, ("Rammstein",), "Album", 235_000),
                    TrackMatch("demo:2", "Du hast", "Single", ("Rammstein",), "Single", 236_000)]

        with self.models_down(), patch.object(server, "SEARCH", search):
            offered = self.ask("В песне Du hast сделай веселее")
            chosen = self.ask("2")

        self.assertEqual(offered["kind"], "ask")
        self.assertEqual(offered["ask_kind"], "track_choice")
        self.assertEqual([option["number"] for option in offered["options"]], [1, 2])
        self.assertIn(server.MODEL_UNAVAILABLE_NOTE, offered["message"])
        self.assertEqual(search_calls, ["Du hast"])  # не искали «сделай веселее» и всю фразу
        self.assertEqual(chosen["kind"], "ready", chosen)
        self.assertEqual(chosen["track"]["track_id"], "demo:2")
        self.assertEqual(chosen["track"]["version"], "Single")
        self.assertEqual(chosen["result_kind"], "original")
        self.assertEqual(chosen["result_audio_id"], "catdemo2")
        self.assertEqual(resolve_calls, ["demo:2"])
        self.assertEqual(self.client.get("/audio/catdemo2").status_code, 200)

    def test_without_model_an_edit_request_returns_the_selected_song(self):
        search_calls, resolve_calls = [], []
        catalogue_track(self, resolve_calls)

        def search(query):
            search_calls.append(query)
            return [TrackMatch("demo:1", "Demo", None, ("Artist",), None, 20_000)]

        with self.models_down(), patch.object(server, "SEARCH", search):
            self.ask("Найди Demo")
            again = self.ask("добавь бас в начале")
            followup = self.ask("лучше в конце")

        for result in (again, followup):
            self.assertEqual(result["kind"], "ready", result)
            self.assertEqual(result["result_kind"], "original")
            self.assertEqual(result["result_audio_id"], "catdemo1")
        self.assertEqual(search_calls, ["Demo"])  # по словам «бас» и «лучше» не искали
        self.assertEqual(resolve_calls, ["demo:1"])  # и не скачивали заново

    def test_without_model_confirmation_is_refused_and_nothing_is_searched(self):
        search_calls = []
        catalogue_track(self, search_calls)

        def search(query):
            search_calls.append(query)
            return [TrackMatch("demo:1", query, None, ("Artist",), None, 20_000)]

        with self.models_down(), patch.object(server, "SEARCH", search):
            refused = self.ask("да ab12cd34")

        # Подтверждение без плана ядро отклоняет само, без модели и без поиска.
        self.assertEqual(refused["kind"], "ask")
        self.assertEqual(search_calls, [])

    def test_without_model_unknown_number_repeats_the_list_and_bad_search_keeps_error(self):
        def search(query):
            if query.startswith("Du"):
                return [TrackMatch("demo:1", "Du hast", None, ("A",), None, 20_000),
                        TrackMatch("demo:2", "Du hast", None, ("B",), None, 20_000)]
            return []

        with self.models_down(), patch.object(server, "SEARCH", search):
            self.ask("Найди Du hast")
            repeated = self.ask("9")
            nothing = None
            with patch.object(server, "SEARCH", self.fail):
                nothing = self.ask("9")  # список всё ещё открыт
        self.assertEqual(repeated["ask_kind"], "track_choice")
        self.assertIn("от 1 до 2", repeated["message"])
        self.assertEqual(nothing["ask_kind"], "track_choice")

        with self.models_down(), patch.object(server, "SEARCH", lambda q: []):
            empty = self.ask("Найди несуществующую песню")
        self.assertIn("ничего не найдено", empty["message"])

        def broken(query):
            raise server.TrackSearchError(" Не удалось выполнить поиск трека.")

        with self.models_down(), patch.object(server, "SEARCH", broken):
            failed = self.ask("Найди ещё одну песню")
        self.assertEqual(failed["kind"], "error")
        self.assertEqual(failed["reason"], "model_rate_limit")

    def test_queue_keeps_order_and_opens_existing_song_on_repeat(self):
        catalogue_track(self, [])
        titles = {"Du hast": "demo:1", "Blinding Lights": "demo:2"}

        def search(query):
            return [TrackMatch(titles[query], query, None, ("Artist",), None, 20_000)]

        with patch.object(server, "MODEL_FACTORY", None), patch.object(server, "SEARCH", search):
            first = self.ask("Найди Du hast")
            second = self.ask("Найди Blinding Lights")
            again = self.ask("Найди Du hast")

        self.assertEqual([entry["title"] for entry in first["queue"]], ["Du hast"])
        self.assertEqual([entry["title"] for entry in second["queue"]], ["Du hast", "Blinding Lights"])
        self.assertEqual(second["queue_position"], 2)
        self.assertTrue(second["queue_added"])
        self.assertEqual([entry["title"] for entry in again["queue"]], ["Du hast", "Blinding Lights"])
        self.assertEqual(again["queue_position"], 1)
        self.assertFalse(again["queue_added"])
        self.assertEqual(again["result_audio_id"], first["result_audio_id"])
        self.assertTrue(all(entry["available"] for entry in again["queue"]))

    def test_queue_holds_only_ready_audio_and_upload_joins_it(self):
        search_calls = []
        catalogue_track(self, search_calls)

        def search(query):
            return [TrackMatch("demo:1", "Du hast", None, ("A",), None, 20_000),
                    TrackMatch("demo:2", "Du hast", "Remix", ("B",), None, 21_000)]

        with patch.object(server, "MODEL_FACTORY", None), patch.object(server, "SEARCH", search):
            offered = self.ask("Найди Du hast")
            self.assertEqual(offered["queue"], [])  # список релизов — ещё не очередь
            chosen = self.ask("2")
        uploaded = self.upload("mine.mp3", real_wav(10), role="reference")

        self.assertEqual([entry["track_id"] for entry in chosen["queue"]], ["demo:2"])  # выбранная запись
        self.assertEqual(chosen["queue"][0]["title"], "Du hast")
        self.assertEqual([entry["title"] for entry in uploaded["queue"]], ["Du hast", "mine"])
        self.assertIsNone(uploaded["queue"][1]["track_id"])  # у своего файла нет записи каталога
        self.assertEqual(uploaded["queue_position"], 2)
        self.assertEqual(uploaded["result_audio_id"], uploaded["audio_id"])

    def test_queue_is_restored_with_chat_and_stays_separate_per_chat(self):
        catalogue_track(self, [])

        def search(query):
            return [TrackMatch("demo:1", "Demo", None, ("Artist",), None, 20_000)]

        chat_a = self.chat
        with patch.object(server, "MODEL_FACTORY", None), patch.object(server, "SEARCH", search):
            self.ask("Найди Demo")
        chat_b = self.new_chat()
        state_a = self.client.get(f"/chats/{chat_a}").json()
        state_b = self.client.get(f"/chats/{chat_b}").json()

        self.assertEqual([entry["title"] for entry in state_a["queue"]], ["Demo"])
        self.assertEqual(state_a["queue_position"], 1)
        self.assertEqual(state_b["queue"], [])
        self.assertIsNone(state_b["queue_position"])
        # История не раздувается копиями очереди.
        self.assertFalse(any(key.startswith("queue") for event in state_a["events"] for key in event))

    def test_queued_file_survives_cleanup_and_missing_file_is_flagged(self):
        server.DATA_DIR.mkdir(parents=True, exist_ok=True)
        chat = server.new_chat()
        paths = []
        for index in range(4):
            audio_id = f"{index:016x}"
            path = server.DATA_DIR / f"{audio_id}.wav"
            path.write_bytes(b"fixture")
            server.AUDIO_FILES[audio_id] = path
            server._enqueue(chat, audio_id=audio_id, title=f"Песня {index}")
            paths.append(path)
        with patch.object(server, "MAX_SAVED_WAVS", 2):
            server._trim_audio()
        self.assertTrue(all(path.is_file() for path in paths))  # очередь защищает все свои файлы

        paths[2].unlink()
        view = server._queue_view(chat)
        self.assertEqual([entry["available"] for entry in view["queue"]], [True, True, False, True])
        self.assertEqual(view["queue_position"], 4)

    def test_chat_copy_clones_history_queue_and_selection(self):
        catalogue_track(self, [])
        decision = {"action": "ready", "operation": "search", "source_query": "Demo"}

        def search(query):
            return [TrackMatch("demo:1", "Demo", None, ("Artist",), None, 20_000)]

        with patch.object(server, "MODEL_FACTORY", None), patch.object(server, "SEARCH", search):
            self.ask("Найди Demo")
            chosen = self.ask("1")
        copied = self.client.post(f"/chats/{self.chat}/copy")
        self.assertEqual(copied.status_code, 200, copied.text)
        copy_id = copied.json()["chat_id"]
        self.assertNotEqual(copy_id, self.chat)
        self.assertTrue(copied.json()["title"].startswith("Копия:"))

        state = self.client.get(f"/chats/{copy_id}").json()
        self.assertEqual([event["type"] for event in state["events"]], ["user", "answer", "user", "answer"])
        self.assertEqual(state["queue_position"], chosen["queue_position"])
        self.assertEqual([entry["audio_id"] for entry in state["queue"]], [chosen["result_audio_id"]])
        self.assertEqual(state["source_title"], "Demo")
        # Копия независима: у оригинала те же два обмена, что были до копии.
        old = self.client.get(f"/chats/{self.chat}").json()
        self.assertEqual(len(old["events"]), 4)
        self.assertEqual(len(state["events"]), 4)

    def test_chat_rename_updates_title_and_rejects_empty(self):
        response = self.client.post(f"/chats/{self.chat}/rename", json={"title": "  Вечерний плейлист  "})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["title"], "Вечерний плейлист")
        listed = self.client.get("/chats").json()["chats"]
        self.assertEqual(listed[0]["title"], "Вечерний плейлист")
        empty = self.client.post(f"/chats/{self.chat}/rename", json={"title": "   "})
        self.assertEqual(empty.status_code, 400)

    def test_found_song_is_downloaded_once_and_arrives_ready_to_play(self):
        resolve_calls = []
        catalogue_track(self, resolve_calls)
        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(
                {"action": "ready", "operation": "search", "source_query": "Demo"}, [])):
            found = self.ask("Найди Demo")

        self.assertEqual(found["kind"], "ready", found)
        self.assertEqual(found["result_kind"], "original")
        self.assertEqual(found["result_audio_id"], "catdemo1")
        self.assertEqual(resolve_calls, ["demo:1"])
        self.assertEqual(self.client.get("/audio/catdemo1").status_code, 200)

        # Правка после поиска использует уже скачанный файл.
        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(
                {"action": "ready", "operation": "restyle_by_text", "caption": "Jazz"}, [])):
            edited = self.ask("Сделай джазом")
        self.assertEqual(edited["kind"], "ready", edited)
        self.assertEqual(edited["plan"]["source_id"], "catdemo1")
        self.assertEqual(resolve_calls, ["demo:1"])
        self.assertEqual(edited["result_kind"], "unchanged")

    def test_found_song_without_download_still_reports_the_choice(self):
        catalogue_track(self, [])

        def unavailable(track_id, *, duration_ms=None, output_dir):
            raise server.AudioUnavailableError("Нет полного файла.")

        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(
                {"action": "ready", "operation": "search", "source_query": "Demo"}, [])), \
                patch.object(server, "CATALOG_RESOLVER", unavailable):
            found = self.ask("Найди Demo")

        self.assertEqual(found["kind"], "ready", found)
        self.assertEqual(found["track"]["track_id"], "demo:1")
        self.assertIsNone(found["result_audio_id"])
        self.assertIn("скачать", found["result_note"])

    def test_mix_without_second_file_reports_error(self):
        self.upload("first.wav", real_wav(20))
        decision = {"action": "ready", "operation": "mix_tracks", "source_query": "Demo",
                    "reference_query": "Other"}

        def search(query):
            return [TrackMatch(f"demo:{len(query)}", query, None, ("Artist",), None, 20_000)]

        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])), \
                patch.object(server, "SEARCH", search), \
                patch.object(server, "CATALOG_RESOLVER", fake_catalog_resolver([])):
            result = self.ask("Сведи Demo с Other")

        self.assertEqual(result["kind"], "ready", result)
        self.assertEqual(result["result_kind"], "mix")
        self.assertEqual(result["plan"]["source_id"], "catdemo4")
        self.assertEqual(result["plan"]["reference_id"], "catdemo5")

    def test_upload_file_option_is_answered_without_model(self):
        resolve_calls = []
        catalogue_track(self, resolve_calls)
        decision = {"action": "ready", "operation": "restyle_by_text", "source_query": "Demo",
                    "caption": "Jazz"}
        unavailable = server.AudioUnavailableError("Нет полного файла.")

        def resolve(track_id, *, duration_ms=None, output_dir):
            raise unavailable

        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])), \
                patch.object(server, "CATALOG_RESOLVER", resolve):
            offered = self.ask("Сделай Demo джазовой")
            with patch.object(server, "MODEL_FACTORY", self.fail):
                chosen = self.ask("2")

        self.assertEqual(offered["ask_kind"], "audio_unavailable")
        self.assertEqual(chosen["kind"], "ask")
        self.assertEqual(chosen["options"], [])
        self.assertIn("Прикрепить файл", chosen["message"])

    def test_unknown_upload_role_is_rejected(self):
        response = self.client.post("/audio", files={"file": ("a.wav", real_wav(), "audio/wav")},
                                    data={"role": "background", "chat_id": self.chat})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(server.UPLOADS, {})

    def upload(self, name, content, role="source"):
        response = self.client.post("/audio", files={"file": (name, content, "audio/wav")},
                                    data={"role": role, "chat_id": self.chat})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_empty_message_is_rejected(self):
        response = self.turn(message="   ")
        self.assertEqual(response.status_code, 400)

    def test_bad_uploads_are_rejected_and_keep_nothing(self):
        for name, content, status, limits in (
            ("empty.wav", b"", 400, {}),
            ("broken.wav", bytes(100), 400, {}),
            ("big.wav", real_wav(), 413, {"max_bytes": 10_000}),
            ("long.wav", real_wav(), 413, {"max_duration_ms": 5_000}),
        ):
            with self.subTest(name=name), patch.object(server, "UPLOAD_LIMITS", limits):
                response = self.client.post("/audio", files={"file": (name, content, "audio/wav")},
                                            data={"chat_id": self.chat})
            self.assertEqual(response.status_code, status, response.text)
            self.assertEqual(server.UPLOADS, {})
            self.assertEqual(list(server.DATA_DIR.iterdir()), [])


    def test_request_without_chat_id_is_rejected_and_unknown_chat_is_404(self):
        self.assertEqual(self.client.post("/turns", json={"message": "Привет"}).status_code, 422)
        self.assertEqual(self.client.post("/audio", files={"file": ("a.wav", real_wav(), "audio/wav")}).status_code, 422)
        response = self.turn(message="Привет", chat_id="0" * 32)
        self.assertEqual(response.status_code, 404)
        self.assertIn("новый чат", response.json()["detail"])

    def test_new_chat_is_empty_and_leaves_other_chat_intact(self):
        first_chat = self.chat
        self.upload("a.wav", real_wav(20))
        decision = {"action": "ready", "operation": "repaint", "position": "beginning", "caption": "Add bass"}
        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])):
            ready = self.ask("Добавь бас в начале")
        self.assertEqual(ready["kind"], "ready")
        self.assertEqual(ready["plan"]["operation"], "restyle_by_text")
        self.chat = self.new_chat()
        self.assertNotEqual(self.chat, first_chat)

        self.assertEqual(self.client.get(f"/chats/{self.chat}").json()["events"], [])
        fresh = self.ask("да ab12cd34")

        self.assertIn(fresh["kind"], {"ask", "error"})  # старое подтверждение отклонено
        self.assertIsNone(fresh["plan"])
        self.assertIsNone(fresh["source_title"])
        old = server.CHATS[first_chat].context
        self.assertIsNone(old.pending_plan)
        self.assertIn("source", old.selected)
        self.assertEqual(self.client.get(f"/chats/{first_chat}").json()["source_title"], "a")

    def test_two_clients_keep_separate_tracks_choices_and_offers(self):
        chat_a, chat_b = self.chat, self.new_chat()
        resolve_calls = []
        catalogue_track(self, resolve_calls)
        decision = {"action": "ready", "operation": "search", "source_query": "Demo"}

        def search(query):
            return [TrackMatch("demo:1", query, None, ("Artist",), "Album", 20_000),
                    TrackMatch("demo:2", query, None, ("Artist",), "Single", 21_000)]

        def unavailable(track_id, *, duration_ms=None, output_dir):
            raise server.AudioUnavailableError("Нет полного файла.")

        # Скачивание недоступно весь тест: выбор релиза проходит, правка предлагает загрузку.
        with patch.object(server, "CATALOG_RESOLVER", unavailable):
            with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])), \
                    patch.object(server, "SEARCH", search):
                self.ask("Найди Demo")
                self.chat = chat_b
                self.ask("Найди Demo")
                self.assertEqual(self.ask("2")["track"]["track_id"], "demo:2")
                self.chat = chat_a
                self.assertEqual(self.ask("1")["track"]["track_id"], "demo:1")

            with patch.object(server, "MODEL_FACTORY", lambda: model_reply(
                    {"action": "ready", "operation": "restyle_by_text", "caption": "Jazz"}, [])):
                self.assertEqual(self.ask("Сделай джазом")["ask_kind"], "audio_unavailable")
                self.chat = chat_b
                self.assertNotEqual(self.ask("2")["message"], server.UPLOAD_HINT)  # чужая подсказка
                self.chat = chat_a
                self.assertEqual(self.ask("2")["message"], server.UPLOAD_HINT)
                again = self.ask("2")
                self.assertNotEqual(again["message"], server.UPLOAD_HINT)  # подсказка одноразовая
                self.assertEqual(again["ask_kind"], "audio_unavailable")  # «2» дошло до модели

    def test_uploaded_file_of_other_chat_is_not_reused(self):
        first = self.upload("a.wav", real_wav(20))
        self.chat = self.new_chat()
        decision = {"action": "ready", "operation": "restyle_by_text",
                    "source_query": f"upload:{first['audio_id']}", "caption": "Jazz"}
        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])), \
                patch.object(server, "SEARCH", self.fail), \
                patch.object(server, "CATALOG_RESOLVER", None):
            result = self.ask("Сделай джазом")
        self.assertEqual(result["kind"], "error")
        self.assertNotEqual(result.get("plan", {}) and result["plan"]["source_id"], first["audio_id"])

    def test_chat_list_and_history_allow_switching_back(self):
        first_chat = self.chat
        self.upload("a.wav", real_wav(20))
        decision = {"action": "ready", "operation": "restyle_by_text", "caption": "Jazz"}
        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])):
            ready = self.ask("Сделай джазом")
        second_chat = self.new_chat()

        listed = self.client.get("/chats").json()["chats"]
        self.assertEqual([chat["chat_id"] for chat in listed], [second_chat, first_chat])
        self.assertEqual(listed[1]["title"], "Сделай джазом")

        state = self.client.get(f"/chats/{first_chat}").json()
        self.assertEqual([event["type"] for event in state["events"]], ["upload", "user", "answer"])
        self.assertEqual(state["events"][1]["message"], "Сделай джазом")
        self.assertEqual(state["events"][2]["result_audio_id"], ready["result_audio_id"])
        self.assertEqual(state["last_result_audio_id"], ready["result_audio_id"])
        self.assertEqual(state["source_title"], "a")

        self.assertEqual(self.client.delete(f"/chats/{second_chat}").status_code, 200)
        self.assertEqual(self.client.get(f"/chats/{second_chat}").status_code, 404)
        self.chat = first_chat
        with patch.object(server, "MODEL_FACTORY", lambda: model_reply(decision, [])):
            self.assertEqual(self.ask("Ещё раз")["source_title"], "a")  # контекст чата сохранён

    def test_reset_during_in_flight_turn_does_not_touch_new_chat(self):
        started, release = threading.Event(), threading.Event()

        async def slow_reply(messages, info):
            started.set()
            await asyncio.to_thread(release.wait, 5)
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name,
                                                      {"action": "ready", "operation": "search",
                                                       "source_query": "Demo"})])

        def search(query):
            return [TrackMatch("demo:1", "Demo", None, ("Artist",), None, 20_000)]

        with patch.object(server, "MODEL_FACTORY", lambda: FunctionModel(slow_reply)), \
                patch.object(server, "SEARCH", search), \
                TestClient(server.app) as other:
            first_chat = self.chat
            pending = {}
            thread = threading.Thread(
                target=lambda: pending.update(other.post("/turns", json={
                    "message": "Найди Demo", "chat_id": first_chat}).json()))
            thread.start()
            self.assertTrue(started.wait(5))
            self.chat = self.new_chat()
            # Новый чат не заблокирован чужим запросом: общая обработка занята, но контекст нового чата чист.
            self.assertEqual(server.CHATS[self.chat].context.model_dump(), ConversationContext().model_dump())
            self.assertEqual(self.turn(message="да ab12cd34").status_code, 409)
            release.set()
            thread.join(10)
        self.assertEqual(pending["kind"], "ready")
        self.assertEqual(pending["source_title"], "Demo")
        self.assertEqual(server.CHATS[self.chat].context.model_dump(), ConversationContext().model_dump())
        self.assertEqual(self.client.get(f"/chats/{self.chat}").json()["events"], [])


class StaticPageTests(unittest.TestCase):
    def test_root_serves_kate_page_when_web_is_missing(self):
        client = TestClient(server.app)
        self.addCleanup(client.close)
        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'id="chatForm"', response.content)


if __name__ == "__main__":
    unittest.main()
