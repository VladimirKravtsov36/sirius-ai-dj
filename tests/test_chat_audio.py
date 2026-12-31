import io
import shutil
import wave

import pytest

from tests.conftest import login, make_chat


def silent_wav():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as stream:
        stream.setparams((1, 2, 44100, 0, "NONE", ""))
        stream.writeframes(bytes(88200))
    return buffer.getvalue()


def test_upload_requires_owner_and_valid_files(client):
    login(client)
    endpoint = f"/chats/{make_chat(client)}/audio"
    assert client.post(endpoint, files={"files": ("invalid.wav", b"bad")}).status_code == 422
    files = [("files", ("a.wav", b"bad"))] * 3
    assert client.post(endpoint, files=files).status_code in (400, 422)
    client.cookies.clear()
    assert client.post(endpoint, files={"files": ("a.wav", b"bad")}).status_code == 401


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_private_upload_and_two_file_mix(client, monkeypatch):
    login(client)
    chat_id = make_chat(client)
    endpoint = f"/chats/{chat_id}/audio"
    file = ("source.wav", silent_wav(), "audio/wav")
    response = client.post(endpoint, files={"files": file})
    assert response.status_code == 200, response.text
    first = response.json()["events"][-1]
    assert first["title"] == "source"
    uri = "/audio/" + first["result_audio_id"]
    assert client.get(uri).content.startswith(b"RIFF")
    assert client.get(uri, headers={"Range": "bytes=0-7"}).status_code == 206
    # Тишина не содержит перехода. Проверяем передачу нормализованных файлов
    # готовому алгоритму и сохранение результата, не создавая музыку.
    from types import SimpleNamespace
    def transition(a, b, **kwargs):
        assert a != b and a.is_file() and b.is_file()
        return SimpleNamespace(path=b, duration_ms=1000)
    monkeypatch.setattr("ravix.attachments.mix_tracks", transition)
    pair = [("files", file), ("files", ("next.wav", silent_wav(), "audio/wav"))]
    response = client.post(endpoint, files=pair)
    assert response.status_code == 200, response.text
    state = response.json()["mix_draft"]
    assert [track["title"] for track in state["tracks"]] == ["source", "next"]
    assert len([e for e in response.json()["events"] if e["type"] == "cover"]) == 1
    confirm = {"chat_id": chat_id, "mix_action": {"kind": "confirm", "token": state["token"]}}
    done = client.post("/turns", json=confirm)
    assert done.status_code == 200, done.text
    assert done.json()["mix_draft"] is None
    assert client.post("/turns", json=confirm).status_code == 409
    events = client.get("/chats/" + chat_id).json()["events"]
    assert events[-1]["title"] == "source → next"
    assert events[-1]["result_audio_id"] != first["result_audio_id"]
    client.cookies.clear()
    login(client)
    assert client.get(uri).status_code == 404
    assert client.post(endpoint, files=pair).status_code == 404
