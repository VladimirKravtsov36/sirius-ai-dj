import argparse
import os
import sys
from dataclasses import dataclass

from yandex_music import Client
from yandex_music.exceptions import NetworkError, TimedOutError, UnauthorizedError, YandexMusicError


@dataclass(frozen=True)
class TrackMatch:
    track_id: str
    title: str
    version: str | None
    artists: tuple[str, ...]
    release: str | None
    duration_ms: int | None


def search_yandex(query: str, *, client: Client) -> list[TrackMatch]:
    """Вернуть первые пять треков в порядке выдачи Яндекс Музыки."""
    query = query.strip()
    if not query:
        raise ValueError("Введите название трека или имя исполнителя.")

    result = client.search(query, type_="track", timeout=10)
    if result is None or result.tracks is None:
        return []

    return [
        TrackMatch(
            track_id=track.track_id,
            title=track.title or "Без названия",
            version=track.version,
            artists=tuple(track.artists_name()),
            release=track.albums[0].title if track.albums else None,
            duration_ms=track.duration_ms,
        )
        for track in result.tracks.results[:5]
    ]


def format_track(track: TrackMatch) -> str:
    title = f"{track.title} ({track.version})" if track.version else track.title
    artists = ", ".join(track.artists) or "исполнитель не указан"
    release = track.release or "релиз не указан"
    duration = "длительность не указана"
    if track.duration_ms is not None:
        minutes, seconds = divmod(track.duration_ms // 1_000, 60)
        duration = f"{minutes}:{seconds:02d}"
    return f"{artists} — {title} | {release} | {duration} | ID {track.track_id}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Показать до пяти треков из Яндекс Музыки.")
    parser.add_argument("query", nargs="?", help="Название трека или имя исполнителя.")
    parser.add_argument("--anonymous", action="store_true", help="Искать без OAuth-токена.")
    args = parser.parse_args()

    query = (args.query or "").strip()
    while not query:
        try:
            query = input("Название трека или исполнитель: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nПоиск отменён.", file=sys.stderr)
            return 1
        if not query:
            print("Введите непустой запрос.", file=sys.stderr)

    token = None if args.anonymous else os.environ.get("YANDEX_MUSIC_TOKEN", "").strip() or None
    try:
        client = Client(token)
        if token:
            client.init(timeout=10)
        tracks = search_yandex(query, client=client)
    except UnauthorizedError:
        print("Яндекс Музыка отклонила токен. Проверьте авторизацию.", file=sys.stderr)
        return 2
    except TimedOutError:
        print("Яндекс Музыка не ответила за отведённое время.", file=sys.stderr)
        return 3
    except NetworkError:
        print("Не удалось соединиться с Яндекс Музыкой. Проверьте сеть.", file=sys.stderr)
        return 3
    except YandexMusicError:
        print("Клиент получил ошибку API Яндекс Музыки.", file=sys.stderr)
        return 4

    if not tracks:
        print(f"По запросу «{query}» треков не найдено.")
        return 0

    for number, track in enumerate(tracks, start=1):
        print(f"{number}. {format_track(track)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
