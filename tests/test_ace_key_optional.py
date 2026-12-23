"""ACE-Step без ключа (решение Ани, 23.12): запуск приложения и запросы без Authorization."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ravix.acestep_client import AceStepClient  # noqa: E402
from ravix.main import Settings, create_app  # noqa: E402
from tests.conftest import PASSWORD, login, make_chat  # noqa: E402


def test_settings_without_ace_key_are_valid(data_root: Path) -> None:
    settings = Settings(data_root=str(data_root), password=PASSWORD,
                        ace_url="http://ace.test", ace_key="")
    assert settings.ace_key == ""


def test_client_without_key_sends_no_authorization() -> None:
    client = AceStepClient("http://ace.test")
    # Заголовка нет в конфигурации клиента.
    assert "authorization" not in client._http.headers


def test_client_with_key_sends_authorization() -> None:
    client = AceStepClient("http://ace.test", "secret")
    assert client._http.headers["authorization"] == "Bearer secret"


def test_app_starts_without_ace_key(data_root: Path, monkeypatch) -> None:
    """Пустой ключ — норма: create_app не падает, чаты работают (заглушка агента)."""
    from fastapi.testclient import TestClient

    settings = Settings(data_root=str(data_root), password=PASSWORD,
                        ace_url="http://ace.test", ace_key="",
                        tmp_root=str(data_root.parent / "tmp"), poll_interval=0.05)
    with TestClient(create_app(settings)) as client:
        login(client)
        chat_id = make_chat(client)
        response = client.get(f"/chats/{chat_id}")
        assert response.status_code == 200
