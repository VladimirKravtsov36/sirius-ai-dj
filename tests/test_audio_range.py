"""GET /audio/{id}: Range/206 для перемотки плеера (блок 06 §04)."""

from fastapi.testclient import TestClient

from ravix.main import create_app
from tests.conftest import login
from tests.helpers import make_wav

from ravix.storage.files import Storage


def test_range_requests(settings, fake_ace, monkeypatch):
    monkeypatch.setattr("ravix.main.AceStepClient",
                        lambda *a, **kw: _client(kw, fake_ace))
    with TestClient(create_app(settings)) as client:
        storage = Storage(settings.data_root)
        storage.save_track("trk-range", make_wav(seconds=1.0), {"title": "R"})
        login(client)
        total = len(storage.get_track("trk-range").audio_path.read_bytes())

        full = client.get("/audio/trk-range")
        assert full.status_code == 200
        assert full.headers["accept-ranges"] == "bytes"
        assert len(full.content) == total

        part = client.get("/audio/trk-range", headers={"Range": "bytes=0-99"})
        assert part.status_code == 206
        assert part.headers["content-range"] == f"bytes 0-99/{total}"
        assert len(part.content) == 100

        suffix = client.get("/audio/trk-range", headers={"Range": "bytes=-50"})
        assert suffix.status_code == 206
        assert suffix.headers["content-range"] == f"bytes {total - 50}-{total - 1}/{total}"
        assert suffix.content == full.content[-50:]

        assert client.get("/audio/trk-range",
                          headers={"Range": f"bytes={total + 10}-"}).status_code == 416


def _client(kwargs, fake_ace):
    from ravix.acestep_client import AceStepClient

    kwargs["transport"] = fake_ace.transport()
    return AceStepClient(*("http://ace.test", "k"), **kwargs)
    total = len(storage.get_track("trk-range").audio_path.read_bytes())

    full = client.get("/audio/trk-range")
    assert full.status_code == 200
    assert full.headers["accept-ranges"] == "bytes"
    assert len(full.content) == total

    part = client.get("/audio/trk-range", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206
    assert part.headers["content-range"] == f"bytes 0-99/{total}"
    assert len(part.content) == 100

    suffix = client.get("/audio/trk-range", headers={"Range": "bytes=-50"})
    assert suffix.status_code == 206
    assert suffix.headers["content-range"] == f"bytes {total - 50}-{total - 1}/{total}"
    assert suffix.content == full.content[-50:]

    assert client.get("/audio/trk-range",
                      headers={"Range": f"bytes={total + 10}-"}).status_code == 416


def test_audio_requires_login(settings, fake_ace, monkeypatch):
    monkeypatch.setattr("ravix.main.AceStepClient",
                        lambda *a, **kw: _client(kw, fake_ace))
    with TestClient(create_app(settings)) as client:
        assert client.get("/audio/whatever").status_code == 401


def test_unknown_audio_404(client):
    login(client)
    assert client.get("/audio/missing-file").status_code == 404
