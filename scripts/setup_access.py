"""Local setup. OAuth secrets stay in the user's private config directory."""
import getpass
import json
import os
import tempfile
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

from yandex_music import Client


def show_code(code):
    url = code.verification_url
    if urlparse(url).hostname not in ("ya.ru", "yandex.ru", "oauth.yandex.ru", "passport.yandex.ru",
                                      "yandex.com", "oauth.yandex.com", "passport.yandex.com"):
        raise ValueError("Unexpected verification URL")
    print(f"Откройте {url} и подтвердите вход кодом {code.user_code}.")
    webbrowser.open(url)


def main():
    directory = Path.home() / ".config" / "ai-dj"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = directory / "access.json"
    values = json.loads(target.read_text()) if target.exists() else {}

    def save():
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as tmp:
            json.dump(values, tmp)
        os.replace(tmp.name, target)

    if not values.get("YANDEX_MUSIC_TOKEN") or input("Обновить токен Музыки? [y/N] ").lower() == "y":
        print("Подтвердите доступ к своему аккаунту только на сайте Яндекса.")
        try:
            token = Client().device_auth(on_code=show_code, device_name="AI DJ")
            Client(token.access_token).init(timeout=15)
        except Exception:
            raise SystemExit("Не удалось подтвердить вход в Яндекс Музыку. Повторите авторизацию.") from None
        values["YANDEX_MUSIC_TOKEN"] = token.access_token
        save()
        print("Доступ к Яндекс Музыке проверен и сохранён.")
    if not values.get("OPENROUTER_API_KEY") or input("Заменить ключ OpenRouter? [y/N] ").lower() == "y":
        print("На https://openrouter.ai/settings/keys создайте отдельный ключ с лимитом.")
        webbrowser.open("https://openrouter.ai/settings/keys")
        key = getpass.getpass("Ключ OpenRouter (Enter — пропустить) ").strip()
        if key:
            values["OPENROUTER_API_KEY"] = key
            save()
    print(f"Локальные настройки хранятся в {target}. Не отправляйте этот файл в чат.")


if __name__ == "__main__":
    main()
