"""Проверка: отдаёт ли Яндекс Музыка текст песни и в каком виде."""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
from yandex_music import Client

token = os.environ.get("YANDEX_MUSIC_TOKEN", "").strip()
if not token:
    print("Нет токена")
    sys.exit(2)
client = Client(token).init(timeout=20)
for track_id in sys.argv[1:]:
    try:
        info = client.tracks_lyrics(track_id)
    except Exception as error:  # noqa: BLE001
        print(f"{track_id}: ошибка запроса {type(error).__name__}: {str(error)[:160]}")
        continue
    if info is None:
        print(f"{track_id}: текст не предоставляется (пустой ответ)")
        continue
    print(f"{track_id}: url={'да' if info.download_url else 'нет'} | авторы: {', '.join(info.writers)[:80]}")
    try:
        text = info.fetch_lyrics()
    except Exception as error:  # noqa: BLE001
        print(f"   скачать не удалось: {type(error).__name__}: {str(error)[:160]}")
        continue
    lines = [line for line in text.splitlines() if line.strip()]
    timed = [line for line in lines if line.startswith("[")]
    print(f"   строк: {len(lines)} | строк с меткой времени: {len(timed)}")
    for line in lines[:8]:
        print("   |", line[:90])
    print("   ...")
    for line in lines[-3:]:
        print("   |", line[:90])
