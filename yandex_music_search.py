import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from yandex_music import Client
from yandex_music.exceptions import NetworkError, TimedOutError, UnauthorizedError, YandexMusicError

from yandex_music_download import AudioDownloadError, download_track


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


def choose_track(query: str, *, client: Client, list_only: bool) -> TrackMatch | None:
    while True:
        if not query:
            query = input("Название трека или исполнитель (0 — выход): ").strip()
            if query == "0":
                return None
            if not query:
                print("Введите непустой запрос.", file=sys.stderr)
                continue

        tracks = search_yandex(query, client=client)
        numbered_tracks = {str(number): track for number, track in enumerate(tracks, start=1)}
        if not numbered_tracks:
            print(f"По запросу «{query}» треков не найдено.")
        for number, track in numbered_tracks.items():
            print(f"{number}. {format_track(track)}")
        if list_only:
            return None

        query = ""
        if not numbered_tracks:
            continue

        while True:
            choice = input("Номер трека, «новый» для поиска или 0 для выхода: ").strip().casefold()
            if choice == "0":
                return None
            if choice in {"новый", "new"}:
                break
            track = numbered_tracks.get(choice)
            if track is not None:
                return track
            print(f"Введите номер от 1 до {len(numbered_tracks)}, «новый» или 0.", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description="Найти и выбрать трек в Яндекс Музыке.")
    parser.add_argument("query", nargs="?", help="Название трека или имя исполнителя.")
    parser.add_argument("--anonymous", action="store_true", help="Искать без OAuth-токена.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--list-only", action="store_true", help="Показать список и завершить поиск.")
    modes.add_argument("--download", action="store_true", help="Скачать выбранный трек целиком в MP3.")
    args = parser.parse_args()

    token = None if args.anonymous else os.environ.get("YANDEX_MUSIC_TOKEN", "").strip() or None
    if args.download and not token:
        print("Для скачивания задайте YANDEX_MUSIC_TOKEN и запустите команду без --anonymous.", file=sys.stderr)
        return 2

    try:
        client = Client(token)
        if token:
            client.init(timeout=10)
        selected_track = choose_track((args.query or "").strip(), client=client, list_only=args.list_only)
        if selected_track is None:
            return 0

        print(f"Выбран трек: {format_track(selected_track)}")
        if args.download:
            output_dir = Path(__file__).resolve().parent / ".local" / "yandex-music" / "downloads"
            saved_path = download_track(
                selected_track.track_id,
                client=client,
                output_dir=output_dir,
                expected_duration_ms=selected_track.duration_ms,
            )
            print(f"Файл сохранён: {saved_path}")
    except (EOFError, KeyboardInterrupt):
        print("\nДействие отменено.", file=sys.stderr)
        return 1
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
    except AudioDownloadError as error:
        print(f"{error} Попробуйте выбрать другую запись или использовать свой аудиофайл.", file=sys.stderr)
        return 5

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
