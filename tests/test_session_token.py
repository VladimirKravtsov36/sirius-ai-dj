"""Токен сессии вместо повторной отправки пароля.

`/login` выдаёт каждому входу свой sid-токен. Клиент шлёт его заголовком
`X-Ravix-Session` (cookie при этом остаётся основным путём), а для `/audio`
— в `?session=`, потому что `<audio>` и ссылка скачивания заголовки не
отправляют. Разные входы с одним паролем получают разные пространства чатов.
"""

from __future__ import annotations

import asyncio
import re
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ravix.main import Settings, create_app  # noqa: E402
from ravix.sessions import COOKIE_NAME  # noqa: E402
from tests.conftest import (  # noqa: E402
    PASSWORD,
    drive_app,
    wait_release_async,
)

COVER_CMD = ("cover trk-src-ru trk-ref-jazz "
             "'Jazz trio, swing rhythm, upright bass, brushed drums'")


def login_token(client: TestClient, password: str = PASSWORD) -> str:
    response = client.post("/login", json={"password": password})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    token = body["session"]
    assert re.fullmatch(r"[0-9a-f]{32}", token)
    return token


def test_login_sets_cookie_and_returns_session_token(client) -> None:
    response = client.post("/login", json={"password": PASSWORD})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert re.fullmatch(r"[0-9a-f]{32}", body["session"])
    assert COOKIE_NAME in response.headers["set-cookie"]


def test_wrong_password_is_401(client) -> None:
    assert client.post("/login", json={"password": "неверно"}).status_code == 401


def test_session_token_header_authenticates_without_cookie(client) -> None:
    token = login_token(client)
    client.cookies.clear()  # cookie отключена / не сохранилась
    response = client.get("/chats", headers={"X-Ravix-Session": token})
    assert response.status_code == 200


def test_bearer_session_token_accepted(client) -> None:
    token = login_token(client)
    client.cookies.clear()
    response = client.get("/chats", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200


def test_wrong_or_missing_token_is_401(client) -> None:
    login_token(client)
    client.cookies.clear()
    assert client.get("/chats", headers={"X-Ravix-Session": "0" * 32}).status_code == 401
    assert client.get("/chats").status_code == 401
    # Пароль в заголовке больше не принимается: только токен сессии.
    assert client.get("/chats", headers={"X-Ravix-Password": PASSWORD}).status_code == 401


def test_cookie_login_still_works(client) -> None:
    login_token(client)
    assert client.get("/chats").status_code == 200


def test_each_login_gets_own_chat_space_without_cookie(client) -> None:
    """Два профиля браузера с одним паролем: у каждого свой токен и свои чаты."""
    token_a = login_token(client)
    token_b = login_token(client)
    assert token_a != token_b
    client.cookies.clear()  # оба без cookie

    headers_a = {"X-Ravix-Session": token_a}
    headers_b = {"X-Ravix-Session": token_b}
    chat_id = client.post("/chats", json={}, headers=headers_a).json()["id"]
    assert client.get(f"/chats/{chat_id}", headers=headers_a).status_code == 200
    assert client.get(f"/chats/{chat_id}", headers=headers_b).status_code == 404
    assert client.get("/chats", headers=headers_b).json() == []


def test_audio_accepts_session_query_without_cookie(client) -> None:
    """Плеер и ссылка скачивания берут /audio напрямую — токен в query."""
    token = login_token(client)
    client.cookies.clear()

    assert client.get("/audio/trk-src-ru").status_code == 401
    full = client.get(f"/audio/trk-src-ru?session={token}")
    assert full.status_code == 200
    assert full.headers["content-type"].startswith("audio/wav")

    download = client.get(f"/audio/trk-src-ru?session={token}&download=1")
    assert download.status_code == 200
    assert "attachment" in download.headers["content-disposition"]

    part = client.get(f"/audio/trk-src-ru?session={token}",
                      headers={"Range": "bytes=0-99"})
    assert part.status_code == 206

    assert client.get(f"/audio/trk-src-ru?session={'0' * 32}").status_code == 401


def test_audio_session_query_does_not_work_for_other_endpoints(client) -> None:
    """Токен в query разрешён только для /audio, не для всего API."""
    token = login_token(client)
    client.cookies.clear()
    assert client.get(f"/chats?session={token}").status_code == 401


def test_cyrillic_password_login_returns_token(tmp_path: Path) -> None:
    settings = Settings(data_root=str(tmp_path / "data"), password="пароль",
                        ace_url="http://ace.test", ace_key="",
                        tmp_root=str(tmp_path / "tmp"), agent_mode="stub")
    with TestClient(create_app(settings)) as client:
        token = login_token(client, password="пароль")
        client.cookies.clear()
        assert client.get("/chats", headers={"X-Ravix-Session": token}).status_code == 200


@pytest.mark.anyio
async def test_full_flow_without_cookies(settings, fake_ace, monkeypatch) -> None:
    """Без cookie: вход → чат → генерация → прослушивание → скачивание.

    Плюс второй вход с тем же паролем не видит чужой чат и чужую версию.
    """
    async with drive_app(settings, fake_ace, monkeypatch) as client:
        response = await client.post("/login", json={"password": PASSWORD})
        token = response.json()["session"]
        client.cookies.clear()
        headers = {"X-Ravix-Session": token}

        chat_id = (await client.post("/chats", json={}, headers=headers)).json()["id"]
        view = await client.post("/turns", headers=headers,
                                 json={"chat_id": chat_id, "message": COVER_CMD})
        assert view.status_code == 200
        job_id = view.json()["active_job"]["job_id"]

        await wait_release_async(fake_ace)
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            row = (await client.get(f"/jobs/{job_id}", headers=headers)).json()
            if row["status"] != "running":
                break
            await asyncio.sleep(0.05)
        assert row["status"] == "done"
        assert row["result_audio_id"] == job_id

        # Прослушивание (как <audio>) и скачивание — токен в query.
        played = await client.get(f"/audio/{job_id}?session={token}")
        assert played.status_code == 200
        assert played.headers["content-type"].startswith("audio/wav")
        downloaded = await client.get(f"/audio/{job_id}?session={token}&download=1")
        assert downloaded.status_code == 200
        assert "attachment" in downloaded.headers["content-disposition"]
        assert downloaded.content == played.content

        # Второй браузер с тем же паролем — своя сессия.
        other = (await client.post("/login", json={"password": PASSWORD})).json()["session"]
        client.cookies.clear()
        assert other != token
        other_headers = {"X-Ravix-Session": other}
        assert (await client.get(f"/chats/{chat_id}", headers=other_headers)).status_code == 404
        assert (await client.get("/chats", headers=other_headers)).json() == []
        assert (await client.get(f"/audio/{job_id}?session={other}")).status_code == 404
