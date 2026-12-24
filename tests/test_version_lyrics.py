from ravix.sessions import COOKIE_NAME
from ravix.storage.files import Storage
from tests.conftest import login


def test_private_version_lyrics(client, data_root):
    storage = Storage(data_root)
    path = "/audio/version1/lyrics"
    assert client.get(path).status_code == 401
    login(client)
    sid = client.cookies[COOKIE_NAME]
    recipe = {"sid": sid, "status": "done", "lyrics": "Первая версия",
              "release": {"lyrics": "Куплет\n\nПрипев", "prompt": "private"}}
    storage.save_generation("version1", recipe)
    storage.save_generation("version2", {**recipe, "release": {"lyrics": "Новая версия"}})
    storage.save_generation("legacy", {"sid": sid, "status": "done", "lyrics": "Архив"})
    storage.save_generation("upload", {"sid": sid, "status": "done"})
    storage.save_generation("unfinished", {**recipe, "status": "running"})
    response = client.get(path)
    assert response.json() == {"lyrics": "Куплет\n\nПрипев"}
    assert "no-store" in response.headers["cache-control"]
    assert client.get("/audio/version2/lyrics").json() == {"lyrics": "Новая версия"}
    assert client.get("/audio/legacy/lyrics").json() == {"lyrics": "Архив"}
    for key in ("upload", "unfinished", "missing", "trk-src-ru"):
        assert client.get(f"/audio/{key}/lyrics").status_code == 404
    client.cookies.clear()
    login(client)
    assert client.get(path).status_code == 404
