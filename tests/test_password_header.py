"""Вход заголовком X-Ravix-Password: cookie может не сохраняться (iframe и т.п.).

Пароль из localStorage дублируется заголовком — сервер принимает cookie ИЛИ
пароль, стабильный sid по паролю хранит изоляцию чатов между паролями.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from ravix.main import Settings, create_app  # noqa: E402
from ravix.sessions import COOKIE_NAME, sid_for_password  # noqa: E402
from tests.conftest import PASSWORD  # noqa: E402


@pytest.fixture()
def client(data_root: Path, fake_ace, monkeypatch):
    from fastapi.testclient import TestClient

    settings = Settings(data_root=str(data_root), password=PASSWORD,
                        ace_url="http://ace.test", ace_key="",
                        tmp_root=str(data_root.parent / "tmp"), agent_mode="stub")
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_header_password_authenticates(client) -> None:
    response = client.get("/chats", headers={"X-Ravix-Password": PASSWORD})
    assert response.status_code == 200


def test_bearer_form_accepted(client) -> None:
    response = client.get("/chats", headers={"Authorization": f"Bearer {PASSWORD}"})
    assert response.status_code == 200


def test_wrong_header_password_is_401(client) -> None:
    response = client.get("/chats", headers={"X-Ravix-Password": "wrong-password"})
    assert response.status_code == 401


def test_without_cookie_and_header_is_401(client) -> None:
    assert client.get("/chats").status_code == 401


def test_cookie_login_still_works(client) -> None:
    client.post("/login", json={"password": PASSWORD})
    assert client.get("/chats").status_code == 200


def test_password_sid_is_stable_and_matches_safe_format() -> None:
    sid = sid_for_password("secret")
    assert sid == sid_for_password("secret")
    assert sid != sid_for_password("другой")
    assert __import__("re").fullmatch(r"[0-9a-f]{32}", sid)


def test_header_session_is_persistent(client) -> None:
    """Заголовочная сессия стабильна: чат, созданный без cookie, виден далее.

    Чужой пароль (401) не даёт доступ к чужим чатам — изоляция sid не слабее
    cookie-пути (сами разные cookie-sid проверены в test_sessions).
    """
    chat_id = client.post("/chats", json={},
                          headers={"X-Ravix-Password": PASSWORD}).json()["id"]
    assert client.get(f"/chats/{chat_id}",
                      headers={"X-Ravix-Password": PASSWORD}).status_code == 200
    no_cookies = TestClient(client.app)
    assert no_cookies.get(f"/chats/{chat_id}",
                          headers={"X-Ravix-Password": "another-password"}).status_code == 401


def test_base64_header_with_cyrillic_password(client) -> None:
    """Клиент шлёт base64: кириллица в пароле доезжает и работает."""
    import base64

    cyrillic = base64.b64encode("пароль".encode("utf-8")).decode("ascii")
    response = client.get("/chats", headers={"X-Ravix-Password": cyrillic})
    assert response.status_code == 401  # неверный пароль — но заголовок принят

    good = base64.b64encode(PASSWORD.encode("utf-8")).decode("ascii")
    assert client.get("/chats", headers={"X-Ravix-Password": good}).status_code == 200
