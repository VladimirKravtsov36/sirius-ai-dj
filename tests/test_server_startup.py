"""Запуск сервера руками: чтение .env и раздача собранного SPA.

Оба случая появились из проверки вживую: переменные в файле .env молча не
действовали, а монтирование статики на "/" перекрывало явный маршрут "/" —
из-за этого index.html уходил без Cache-Control: no-cache.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from ravix.main import Settings, _load_dotenv, create_app  # noqa: E402
from tests.conftest import PASSWORD  # noqa: E402

SAMPLE = "RAVIX_SAMPLE"


# --- .env -----------------------------------------------------------------

def test_dotenv_values_are_loaded(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / ".env").write_text(
        f"{SAMPLE}=a\n# комментарий\n\nRAVIX_OTHER=b\n", encoding="utf-8")
    monkeypatch.delenv(SAMPLE, raising=False)
    monkeypatch.delenv("RAVIX_OTHER", raising=False)
    monkeypatch.chdir(tmp_path)

    _load_dotenv()

    assert os.environ[SAMPLE] == "a"
    assert os.environ["RAVIX_OTHER"] == "b"


def test_environment_wins_over_dotenv(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / ".env").write_text(f"{SAMPLE}=from-file\n", encoding="utf-8")
    monkeypatch.setenv(SAMPLE, "from-env")
    monkeypatch.chdir(tmp_path)

    _load_dotenv()

    assert os.environ[SAMPLE] == "from-env"


def test_settings_from_env_reads_dotenv(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / ".env").write_text("RAVIX_PASSWORD=from-file\n", encoding="utf-8")
    for name in ("RAVIX_PASSWORD", "RAVIX_DATA", "RAVIX_AGENT", "ACESTEP_URL", "RAVIX_TMP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)

    settings = Settings.from_env()

    assert settings.password == "from-file"


def test_without_dotenv_nothing_changes(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv(SAMPLE, raising=False)
    monkeypatch.chdir(tmp_path)

    _load_dotenv()

    assert SAMPLE not in os.environ


# --- собранный SPA ---------------------------------------------------------

@pytest.fixture()
def spa_client(tmp_path: Path, data_root: Path, fake_ace, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>RAVIX test</title>",
                                     encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('app')", encoding="utf-8")
    monkeypatch.setenv("RAVIX_DIST", str(dist))
    settings = Settings(data_root=str(data_root), password=PASSWORD,
                        ace_url="http://ace.test", ace_key="",
                        tmp_root=str(data_root.parent / "tmp"), agent_mode="stub")
    with TestClient(create_app(settings)) as client:
        yield client


def test_index_is_served_with_no_cache(spa_client) -> None:
    response = spa_client.get("/")

    assert response.status_code == 200
    assert "RAVIX test" in response.text
    # Явный маршрут, а не монтирование статики: страницу нужно перепроверять.
    assert response.headers["cache-control"] == "no-cache"


def test_assets_are_served(spa_client) -> None:
    response = spa_client.get("/assets/app.js")

    assert response.status_code == 200
    assert "console.log" in response.text


def test_api_is_not_shadowed_by_spa(spa_client) -> None:
    """Монтирование на "/" не перекрывает API: /chats требует вход, а не отдаёт страницу."""
    response = spa_client.get("/chats")

    assert response.status_code == 401
    assert "RAVIX test" not in response.text
