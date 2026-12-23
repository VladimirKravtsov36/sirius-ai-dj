"""Проверки ACE-Step без сети: формат JSON, ответ, проверки WAV и ошибки."""

from __future__ import annotations

import base64
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from agent import ConversationContext, EditPlan, Operation, run_turn
from agent.acestep import (
    AceStepBusy,
    AceStepClient,
    AceStepConfig,
    AceStepConfigError,
    AceStepError,
    AceStepFailed,
    AceStepLoading,
    AceStepResponseError,
    AceStepTooLong,
    CoverAudioError,
    build_cover_request,
    clean_lyrics,
    map_error,
    normalize_language,
    publish_cover,
    validate_cover_audio,
)
from agent.outputs import AgentDecision, AudioRef
from agent.providers import default_lyrics
from yandex_music_search import TrackMatch


def build_wav(
    *,
    seconds: float = 2.0,
    sample_rate: int = 44_100,
    channels: int = 1,
    bits: int = 16,
    audio_format: int = 1,
    silent: bool = False,
    nan: bool = False,
) -> bytes:
    """Синтетический WAV с шумом/тишиной или NaN; сеть и файлы не нужны."""
    frames = max(1, round(seconds * sample_rate))
    samples = frames * channels
    if audio_format == 3:
        values = [0.0 if silent else 0.25] * samples
        if nan:
            values[0] = float("nan")
        code = "f" if bits == 32 else "d"
        pcm = struct.pack(f"<{samples}{code}", *values)
    elif bits == 16:
        pcm = struct.pack("<h", 0 if silent else 12_000) * samples
    elif bits == 8:
        pcm = bytes([128 if silent else 160]) * samples
    elif bits == 24:
        pcm = (b"\x00\x00\x00" if silent else (200_000).to_bytes(3, "little", signed=True)) * samples
    elif bits == 32:
        pcm = struct.pack("<i", 0 if silent else 200_000_000) * samples
    else:
        raise ValueError(f"unsupported test bit depth: {bits}")
    block_align = channels * bits // 8
    fmt = struct.pack(
        "<HHIIHH",
        audio_format,
        channels,
        sample_rate,
        sample_rate * block_align,
        block_align,
        bits,
    )
    data = b"data" + len(pcm).to_bytes(4, "little") + pcm + (b"\x00" if len(pcm) % 2 else b"")
    riff_size = 4 + 8 + len(fmt) + len(data)
    return b"RIFF" + riff_size.to_bytes(4, "little") + b"WAVE" + b"fmt " + len(fmt).to_bytes(4, "little") + fmt + data


def audio_response(wav: bytes) -> dict:
    encoded = base64.b64encode(wav).decode("ascii")
    return {
        "choices": [{
            "message": {
                "audio": [{
                    "type": "audio_url",
                    "audio_url": {"url": f"data:audio/wav;base64,{encoded}"},
                }],
            },
        }],
    }


class FakeResponse:
    def __init__(self, status_code: int = 200, payload: object = None, text: str = "", json_error: bool = False):
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("not json")
        return self._payload


class FakePost:
    def __init__(self, *responses: object):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def __call__(self, url: str, **kwargs):
        self.calls.append({"url": url, **kwargs})
        response = self.responses[min(len(self.calls) - 1, len(self.responses) - 1)]
        if isinstance(response, BaseException):
            raise response
        return response


def cover_plan(**overrides) -> EditPlan:
    data = {
        "operation": Operation.RESTYLE_BY_TEXT,
        "source_id": "src-audio",
        "caption": "Add a bright synthesizer riff",
        "lyrics": "Куплет один\nПрипев",
        "vocal_language": "ru",
        "duration_s": 2,
    }
    data.update(overrides)
    return EditPlan(**data)


def scripted_model(decision: dict) -> FunctionModel:
    def reply(messages, info):
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, decision)])

    return FunctionModel(reply)


class CoverRequestBuilderTests(unittest.TestCase):
    def test_restyle_by_text_builds_exact_section_0_1_json(self):
        source_wav = b"RIFF-test-source-wav"
        plan = EditPlan(
            operation=Operation.RESTYLE_BY_TEXT,
            source_id="src-audio",
            caption="upbeat pop-rock, brighter tempo, catchy synthesizer lead, energetic drums",
            lyrics="Du, du hast, du hast mich\nDu, du hast, du hast mich",
            vocal_language="de",
            duration_s=238,
        )

        request = build_cover_request(plan, source_wav)
        expected = {
            "task_type": "cover",
            "audio_cover_strength": 0.45,
            "batch_size": 1,
            "seed": 42,
            "use_cot_caption": False,
            "use_cot_language": False,
            "lyrics": "Du, du hast, du hast mich\nDu, du hast, du hast mich",
            "audio_config": {
                "duration": 238,
                "vocal_language": "de",
                "format": "wav",
            },
            "messages": [{
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "<prompt>upbeat pop-rock, brighter tempo, catchy synthesizer lead, energetic drums</prompt>",
                    },
                    {
                        "type": "input_audio",
                        "input_audio": {
                            "data": base64.b64encode(source_wav).decode("ascii"),
                            "format": "wav",
                        },
                    },
                ],
            }],
        }
        self.assertEqual(request, expected)
        self.assertNotIn("repainting_start", request)
        self.assertNotIn("repainting_end", request)

    def test_restyle_by_reference_puts_reference_audio_second(self):
        source_wav = b"source-wav-bytes"
        reference_wav = b"reference-wav-bytes"
        plan = EditPlan(
            operation=Operation.RESTYLE_BY_REFERENCE,
            source_id="src-audio",
            reference_id="ref-audio",
            caption="Heavy industrial guitars with a driving drum groove",
            lyrics="Hello world\nSecond line",
            vocal_language="en",
            duration_s=180,
        )

        request = build_cover_request(plan, source_wav, reference_wav)
        content = request["messages"][0]["content"]
        self.assertEqual(request["task_type"], "cover")
        self.assertEqual(request["audio_cover_strength"], 0.3)
        self.assertEqual(len(content), 3)
        self.assertEqual(content[0], {
            "type": "text",
            "text": "<prompt>Heavy industrial guitars with a driving drum groove</prompt>",
        })
        self.assertEqual(content[1], {
            "type": "input_audio",
            "input_audio": {
                "data": base64.b64encode(source_wav).decode("ascii"),
                "format": "wav",
            },
        })
        self.assertEqual(content[2], {
            "type": "input_audio",
            "input_audio": {
                "data": base64.b64encode(reference_wav).decode("ascii"),
                "format": "wav",
            },
        })
        self.assertEqual(request["lyrics"], "Hello world\nSecond line")
        self.assertEqual(request["audio_config"], {
            "duration": 180, "vocal_language": "en", "format": "wav",
        })

    def test_plan_validation_requires_cover_fields_and_keeps_mix_tracks(self):
        for field, value in (("vocal_language", None),
                             ("vocal_language", "russian"), ("duration_s", None)):
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValidationError):
                    cover_plan(**{field: value})

        with self.assertRaises(ValidationError):
            cover_plan(operation=Operation.RESTYLE_BY_TEXT, reference_id="ref-audio")
        with self.assertRaises(ValidationError):
            cover_plan(operation=Operation.RESTYLE_BY_REFERENCE, reference_id=None)

        mix = EditPlan(operation=Operation.MIX_TRACKS, source_id="a", reference_id="b")
        self.assertEqual(mix.operation, Operation.MIX_TRACKS)
        self.assertFalse(mix.operation.is_cover)
        with self.assertRaises(ValidationError):
            EditPlan(operation=Operation.MIX_TRACKS, source_id="a", reference_id="b", caption="x")

    def test_blank_lyrics_are_omitted_from_the_request(self):
        forged = EditPlan.model_construct(
            operation=Operation.RESTYLE_BY_TEXT,
            source_id="src-audio",
            reference_id=None,
            caption="Add bass",
            lyrics="   ",
            vocal_language="en",
            duration_s=2,
        )
        post = FakePost(FakeResponse(200, audio_response(build_wav())))
        client = AceStepClient(post=post, config=AceStepConfig(base_url="http://fake-ace:8002"))

        client.cover(forged, build_wav())
        self.assertNotIn("lyrics", post.calls[0]["json"])
        self.assertIsNone(clean_lyrics("  \n[00:01.00]  \n"))
        self.assertEqual(normalize_language(None, "Привет"), "ru")
        self.assertEqual(normalize_language("EN-us", "Привет"), "en")
        self.assertEqual(normalize_language("bad", "Hello"), "en")

    def test_caption_over_512_is_refused_directly_and_cut_in_core(self):
        with self.assertRaises(ValidationError):
            cover_plan(caption="a" * 513)

        forged = EditPlan.model_construct(
            operation=Operation.RESTYLE_BY_TEXT,
            source_id="src-audio",
            reference_id=None,
            caption="a" * 513,
            lyrics="Hello",
            vocal_language="en",
            duration_s=2,
        )
        post = FakePost(FakeResponse(200, audio_response(build_wav())))
        client = AceStepClient(post=post, config=AceStepConfig(base_url="http://fake-ace:8002"))
        with self.assertRaises(ValueError):
            client.cover(forged, build_wav())
        self.assertEqual(post.calls, [])

    def test_repaint_and_other_non_cover_plans_never_reach_client(self):
        self.assertFalse(hasattr(Operation, "REPAINT"))
        self.assertNotIn("repaint", {operation.value for operation in Operation})

        decision = AgentDecision.model_validate({
            "action": "ready",
            "operation": "repaint",
            "source_query": "Demo",
            "caption": "Add bass",
        })
        legacy = EditPlan(
            operation=decision.operation,
            source_id="src-audio",
            caption="Add bass",
            lyrics="Hello",
            vocal_language="en",
            duration_s=2,
        )
        self.assertEqual(build_cover_request(legacy, b"wav")["task_type"], "cover")

        repaint = EditPlan.model_construct(
            operation="repaint",
            source_id="src-audio",
            reference_id=None,
            caption="Add bass",
            lyrics="Hello",
            vocal_language="en",
            duration_s=2,
        )
        mix = EditPlan(operation=Operation.MIX_TRACKS, source_id="a", reference_id="b")
        post = FakePost(FakeResponse(200, audio_response(build_wav())))
        client = AceStepClient(post=post, config=AceStepConfig(base_url="http://fake-ace:8002"))
        for plan in (repaint, mix):
            with self.subTest(operation=plan.operation):
                with self.assertRaises(ValueError):
                    client.cover(plan, build_wav())
        self.assertEqual(post.calls, [])

    def test_validation_checks_silence_and_nan_directly(self):
        valid = validate_cover_audio(build_wav(seconds=2), expected_duration_s=2, expected_sample_rate=44_100)
        self.assertEqual((valid.duration_ms, valid.sample_rate, valid.channels, valid.bits),
                         (2_000, 44_100, 1, 16))
        for wav, fragment in (
            (build_wav(seconds=2, silent=True), "тишину"),
            (build_wav(seconds=2, audio_format=3, bits=32, nan=True), "NaN"),
        ):
            with self.subTest(fragment=fragment):
                with self.assertRaises(CoverAudioError) as caught:
                    validate_cover_audio(wav, expected_duration_s=2, expected_sample_rate=44_100)
                self.assertIn(fragment, str(caught.exception))


class AceStepClientTests(unittest.TestCase):
    def setUp(self):
        self.source_wav = build_wav(seconds=2)

    def test_client_from_env_posts_exact_json_and_validates_audio(self):
        post = FakePost(FakeResponse(200, audio_response(self.source_wav)))
        env = {
            "ACESTEP_BASE_URL": "http://fake-ace:8002/",
            "ACESTEP_API_KEY": "test-ace-key",
            "ACESTEP_TIMEOUT_S": "12",
        }
        with patch.dict(os.environ, env, clear=True):
            client = AceStepClient.from_env(post=post, expected_sample_rate=44_100)
        plan = cover_plan()

        audio = client.cover(plan, self.source_wav)

        self.assertEqual(len(post.calls), 1)
        call = post.calls[0]
        self.assertEqual(call["url"], "http://fake-ace:8002/v1/chat/completions")
        self.assertEqual(call["headers"]["Content-Type"], "application/json")
        self.assertEqual(call["headers"]["Authorization"], "Bearer test-ace-key")
        self.assertEqual(call["timeout"], 12.0)
        self.assertEqual(call["json"], build_cover_request(plan, self.source_wav))
        self.assertEqual(audio.data, self.source_wav)
        self.assertEqual(audio.duration_ms, 2_000)
        self.assertEqual(audio.sample_rate, 44_100)
        self.assertEqual((audio.channels, audio.bits), (1, 16))

    def test_config_reads_address_key_and_timeout_only_from_env(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(AceStepConfigError) as caught:
                AceStepConfig.from_env()
        self.assertEqual(caught.exception.kind, "config")
        self.assertIn("Не задан адрес ACE-Step", str(caught.exception))

        with patch.dict(os.environ, {"ACESTEP_BASE_URL": "http://ace:8002/"}, clear=True):
            config = AceStepConfig.from_env()
        self.assertEqual(config.base_url, "http://ace:8002")
        self.assertIsNone(config.api_key)
        self.assertEqual(config.timeout_s, 600.0)

        with patch.dict(os.environ, {"ACESTEP_BASE_URL": "http://ace:8002", "ACESTEP_TIMEOUT_S": "nope"},
                        clear=True):
            with self.assertRaises(AceStepConfigError):
                AceStepConfig.from_env()
        with patch.dict(os.environ, {"ACESTEP_BASE_URL": "http://ace:8002", "ACESTEP_TIMEOUT_S": "0"},
                        clear=True):
            with self.assertRaises(AceStepConfigError):
                AceStepConfig.from_env()

    def test_each_error_code_maps_to_safe_message_and_logs_upstream(self):
        secret = "UPSTREAM_SECRET_BODY http://internal.example"
        cases = {
            400: (AceStepFailed, "неверные параметры"),
            401: (AceStepConfigError, "ключ"),
            429: (AceStepBusy, "Подождите"),
            500: (AceStepFailed, "другую правку"),
            503: (AceStepLoading, "ещё запускается"),
            504: (AceStepTooLong, "слишком много времени"),
        }
        plan = cover_plan()
        for status, (error_type, fragment) in cases.items():
            with self.subTest(status=status):
                post = FakePost(FakeResponse(status_code=status, text=secret))
                client = AceStepClient(post=post, config=AceStepConfig(base_url="http://fake-ace:8002"))
                with self.assertLogs("agent.acestep", level="WARNING") as logs:
                    with self.assertRaises(error_type) as caught:
                        client.cover(plan, self.source_wav)
                message = str(caught.exception)
                self.assertIn(fragment.lower(), message.lower())
                self.assertNotIn(secret, message)
                self.assertNotIn("internal.example", message)
                self.assertEqual(caught.exception.kind, error_type.kind)
                self.assertEqual(caught.exception.upstream, secret)
                self.assertIn(secret, "\n".join(logs.output))
                self.assertEqual(len(post.calls), 1)

        self.assertEqual(map_error(400).kind, "failed")
        self.assertEqual(map_error(418).kind, "failed")

    def test_network_failure_is_safe_and_does_not_leak_details(self):
        secret = "http://internal.example?token=SECRET"
        post = FakePost(RuntimeError(secret))
        client = AceStepClient(post=post, config=AceStepConfig(base_url="http://fake-ace:8002"))

        with self.assertLogs("agent.acestep", level="WARNING"):
            with self.assertRaises(AceStepError) as caught:
                client.cover(cover_plan(), self.source_wav)
        self.assertNotIn("SECRET", str(caught.exception))
        self.assertNotIn("internal.example", str(caught.exception))
        self.assertEqual(len(post.calls), 1)

    def test_missing_audio_or_bad_data_url_is_response_error(self):
        payloads = [
            {},
            {"choices": [{"message": {"audio": []}}]},
            {"choices": [{"message": {"audio": [{"audio_url": {"url": "http://example/a.wav"}}]}}]},
            {"choices": [{"message": {"audio": [{"audio_url": {"url": "data:audio/wav;base64,***"}}]}}]},
            {"choices": [{"message": {"audio": [{"audio_url": {"url": "data:audio/wav;base64,"}}]}}]},
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                post = FakePost(FakeResponse(200, payload))
                client = AceStepClient(post=post, config=AceStepConfig(base_url="http://fake-ace:8002"))
                with self.assertRaises(AceStepResponseError) as caught:
                    client.cover(cover_plan(), self.source_wav)
                self.assertEqual(caught.exception.kind, "response")

        post = FakePost(FakeResponse(200, json_error=True))
        client = AceStepClient(post=post, config=AceStepConfig(base_url="http://fake-ace:8002"))
        with self.assertLogs("agent.acestep", level="WARNING"):
            with self.assertRaises(AceStepResponseError):
                client.cover(cover_plan(), self.source_wav)

    def test_response_wav_checks_sample_rate_duration_silence_and_nan(self):
        cases = [
            ("sample rate", cover_plan(), build_wav(seconds=2, sample_rate=48_000), "Частота"),
            ("duration", cover_plan(duration_s=10), build_wav(seconds=2), "Длительность"),
            ("silence", cover_plan(), build_wav(seconds=2, silent=True), "тишину"),
            ("nan", cover_plan(), build_wav(seconds=2, audio_format=3, bits=32, nan=True), "NaN"),
        ]
        for name, plan, wav, fragment in cases:
            with self.subTest(check=name):
                post = FakePost(FakeResponse(200, audio_response(wav)))
                client = AceStepClient(
                    post=post,
                    config=AceStepConfig(base_url="http://fake-ace:8002"),
                    expected_sample_rate=44_100,
                )
                with self.assertRaises(CoverAudioError) as caught:
                    client.cover(plan, self.source_wav)
                self.assertIn(fragment, str(caught.exception))
                self.assertEqual(caught.exception.kind, "invalid_audio")


class LyricsGateTests(unittest.IsolatedAsyncioTestCase):
    def _search_and_resolve(self):
        def search(query):
            return [TrackMatch("demo:1", "Demo", None, ("Artist",), None, 2_000)]

        def resolve(track_id, **kwargs):
            return AudioRef(audio_id="src-audio", duration_ms=2_000)

        return search, resolve

    async def test_no_lyrics_still_builds_a_plan_and_request_without_lyrics(self):
        search, resolve = self._search_and_resolve()
        post = FakePost(FakeResponse(200, audio_response(build_wav())))
        client = AceStepClient(post=post, config=AceStepConfig(base_url="http://fake-ace:8002"))
        model = scripted_model({
            "action": "ready", "operation": "restyle_by_text",
            "source_query": "Demo", "caption": "Warm vintage keys",
        })

        result = await run_turn(
            "Сделай Demo джазовой", ConversationContext(), model=model,
            search=search, resolve_audio=resolve, lyrics=lambda track_id: None,
        )
        self.assertEqual(result.kind, "ready", result)
        self.assertIsNone(result.plan.lyrics)
        client.cover(result.plan, build_wav())
        self.assertNotIn("lyrics", post.calls[0]["json"])
        self.assertEqual(post.calls[0]["json"]["audio_config"]["vocal_language"], "en")

    async def test_uploaded_track_is_edited_without_lyrics(self):
        post = FakePost(FakeResponse(200, audio_response(build_wav())))
        model = scripted_model({
            "action": "ready", "operation": "restyle_by_text",
            "source_query": "My Upload", "caption": "Add bass",
        })

        def search(query):
            return [TrackMatch("upload:abc123", "My Upload", None, ("Me",), None, 2_000)]

        result = await run_turn(
            "Сделай My Upload джазовым", ConversationContext(), model=model,
            search=search,
            resolve_audio=lambda track_id, **kwargs: AudioRef(audio_id="upload-audio", duration_ms=2_000),
        )
        self.assertEqual(result.kind, "ready", result)
        self.assertIsNone(result.plan.lyrics)
        client = AceStepClient(post=post, config=AceStepConfig(base_url="http://fake-ace:8002"))
        client.cover(result.plan, build_wav())
        self.assertNotIn("lyrics", post.calls[0]["json"])
        self.assertIsNone(default_lyrics("upload:abc123"))

    async def test_core_cuts_caption_over_512_and_cleans_lyrics_for_request(self):
        search, resolve = self._search_and_resolve()
        model = scripted_model({
            "action": "ready", "operation": "restyle_by_text",
            "source_query": "Demo", "caption": "word " * 200,
            "vocal_language": "en",
        })
        result = await run_turn(
            "Make Demo jazzy", ConversationContext(), model=model,
            search=search, resolve_audio=resolve,
            lyrics=lambda track_id: "[00:01.00]Hello\n\n[00:02.50]World\n   \n",
        )
        self.assertEqual(result.kind, "ready")
        self.assertLessEqual(len(result.plan.caption), 512)
        self.assertTrue(result.plan.caption.startswith("word"))
        self.assertEqual(result.plan.lyrics, "Hello\nWorld")
        self.assertEqual(result.plan.vocal_language, "en")
        self.assertEqual(result.plan.duration_s, 2)

        post = FakePost(FakeResponse(200, audio_response(build_wav())))
        client = AceStepClient(post=post, config=AceStepConfig(base_url="http://fake-ace:8002"))
        audio = client.cover(result.plan, build_wav())

        self.assertEqual(audio.duration_ms, 2_000)
        self.assertEqual(len(post.calls), 1)
        sent = post.calls[0]["json"]
        self.assertEqual(sent["task_type"], "cover")
        self.assertEqual(sent["lyrics"], "Hello\nWorld")
        self.assertEqual(sent["audio_config"], {"duration": 2, "vocal_language": "en", "format": "wav"})


class PublishCoverTests(unittest.TestCase):
    def test_publish_cover_writes_validated_wav_atomically(self):
        wav = build_wav(seconds=2)
        with tempfile.TemporaryDirectory() as directory:
            audio_id, path, duration_ms = publish_cover(wav, output_dir=Path(directory))
            self.assertEqual(len(audio_id), 32)
            self.assertEqual(path.name, f"{audio_id}.wav")
            self.assertEqual(path.read_bytes(), wav)
            self.assertEqual(duration_ms, 2_000)
            self.assertEqual([entry.name for entry in Path(directory).iterdir()], [path.name])


if __name__ == "__main__":
    unittest.main()
