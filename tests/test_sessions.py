"""Вход, cookie и изоляция сессий (блок 06 §01, чек-лист задачи 3)."""

from fastapi.testclient import TestClient

from ravix.main import Settings, create_app

from .conftest import PASSWORD


def test_login_sets_cookie(client):
    response = client.post("/login", json={"password": PASSWORD})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert len(body["session"]) == 32
    cookie = response.headers["set-cookie"]
    assert "ravix=" in cookie and "HttpOnly" in cookie


def test_wrong_password_401(client):
    assert client.post("/login", json={"password": "неверно"}).status_code == 401


def test_endpoints_require_login(client):
    for method, path in [("GET", "/chats"), ("POST", "/chats"),
                         ("GET", "/chats/x"), ("POST", "/turns"),
                         ("GET", "/jobs/x"), ("GET", "/audio/x")]:
        kwargs = {"json": {}} if method == "POST" else {}
        response = client.request(method, path, **kwargs)
        assert response.status_code == 401, f"{method} {path} без входа"


def test_session_isolation(settings, fake_ace, monkeypatch):
    monkeypatch.setattr("ravix.main.AceStepClient",
                        lambda *a, **kw: _stub_client(kw, fake_ace))
    with TestClient(create_app(settings)) as alice:
        with TestClient(create_app(settings)) as bob:
            alice.post("/login", json={"password": PASSWORD})
            bob.post("/login", json={"password": PASSWORD})

            chat_id = alice.post("/chats", json={}).json()["id"]
            assert alice.get(f"/chats/{chat_id}").status_code == 200
            assert bob.get(f"/chats/{chat_id}").status_code == 404  # чужой чат
            assert bob.get("/chats").json() == []


def _stub_client(kwargs, fake_ace):
    from ravix.acestep_client import AceStepClient

    kwargs["transport"] = fake_ace.transport()
    return AceStepClient(*("http://ace.test", "k"), **kwargs)
