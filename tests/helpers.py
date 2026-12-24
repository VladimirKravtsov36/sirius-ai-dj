"""Общие хелперы тестов: генерация WAV и поддельный ACE-Step (httpx MockTransport)."""

from __future__ import annotations

import io
import json
import math
import wave
from typing import Any, Callable

import httpx

from ravix.acestep_client import COVER_PRESET


def make_wav(seconds: float = 2.0, rate: int = 48_000, amplitude: int = 12000) -> bytes:
    """Валидный 16-битный стерео WAV с различимым сигналом."""
    import array

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        stereo = array.array("h")
        for i in range(int(seconds * rate)):
            value = int(amplitude * math.sin(2 * math.pi * 220 * i / rate))
            stereo.extend((value, value))
        wav.writeframes(stereo.tobytes())
    return buffer.getvalue()


def silence_wav(seconds: float = 2.0, rate: int = 48_000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00" * int(seconds * rate))
    return buffer.getvalue()


class FakeAceStep:
    """Подменяет сеть: мгновенная задача, управляемые статусы и ошибки.

    statuses — очередь ответов /query_result: 0 ждём, 1 готово, 2 ошибка.
    fail_release — ошибка при /release_task ("auth", "timeout", ...).
    """

    def __init__(
        self,
        wav: bytes | None = None,
        statuses: tuple[int, ...] = (1,),
        fail_release: str | None = None,
        drop_result_file: bool = False,
        result_json: str | None = None,
    ) -> None:
        self.wav = wav or make_wav()
        self.statuses = list(statuses)
        self.fail_release = fail_release
        self.drop_result_file = drop_result_file
        self.result_json = result_json  # сырое поле result: "[null]", "42" и т.п.
        self.release_payloads: list[dict[str, Any]] = []
        self.task_seq = 0

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == "/health":
            return httpx.Response(200, json={"data": {"models_initialized": True}, "code": 200})
        if request.method == "POST" and path == "/release_task":
            if self.fail_release == "timeout":
                # Судьба задачи неизвестна: ACE-Step мог принять задание.
                raise httpx.ConnectTimeout("fake: ответ потерян", request=request)
            if self.fail_release:
                status = 401 if self.fail_release == "auth" else 500
                return httpx.Response(status, json={"error": self.fail_release})
            payload = json.loads(request.content.decode())
            self.release_payloads.append(payload)
            self.task_seq += 1
            return httpx.Response(
                200, json={"code": 200, "error": None,
                           "data": {"task_id": f"task-{self.task_seq}"}})
        if request.method == "POST" and path == "/query_result":
            task_id = json.loads(request.content.decode())["task_id_list"][0]
            status = self.statuses.pop(0) if self.statuses else self.statuses_default
            if self.result_json is not None:
                result = self.result_json
            elif self.drop_result_file:
                result = "[]"
            else:
                result = json.dumps(
                    [{"file": "/v1/audio?path=%2Ftmp%2Fgen.wav",
                      "dit_model": COVER_PRESET["model"]}])
            return httpx.Response(
                200, json={"code": 200, "error": None,
                           "data": [{"task_id": task_id, "status": status, "result": result}]})
        if request.method == "GET" and path == "/v1/audio":
            return httpx.Response(200, content=self.wav)
        return httpx.Response(404, json={"error": f"unknown path {path}"})

    statuses_default = 0


# --- подменный сервис текста песни (Whisper + LLM без GPU/сети) -------------

class FakeLyricsService:
    """Автоматический текст для тестов /turns без Whisper и LLM.

    `text` — что вернуть; `error` — исключение (например LyricsUnavailable);
    calls — track_id, для которых сервис вызывался.
    """

    def __init__(self, text: str = "Snow falls over the silent city", error: Exception | None = None):
        self.text = text
        self.error = error
        self.calls: list[str] = []

    async def ensure_lyrics(self, track) -> str:
        self.calls.append(track.track_id)
        if self.error is not None:
            raise self.error
        return self.text


TransportFactory = Callable[[], httpx.MockTransport]
