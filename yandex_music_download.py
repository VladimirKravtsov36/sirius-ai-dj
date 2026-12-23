import hashlib
import os
import re
import shutil
import subprocess
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from yandex_music import Client, Track
from yandex_music.exceptions import InvalidBitrateError, NotFoundError


class AudioDownloadError(Exception):
    """Причина, которую можно показать пользователю без данных из ответа API."""


class AudioUnavailableError(AudioDownloadError):
    """Яндекс Музыка не предоставила полный файл выбранной записи."""


def track_filename(track: Track) -> str:
    artists = ", ".join(track.artists_name()) or "Неизвестный исполнитель"
    title = track.title or "Без названия"
    if track.version:
        title = f"{title} ({track.version})"
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", f"{artists} — {title}")
    name = " ".join(name.split()).strip(" .")
    # Оставляем место для номера копии и расширения даже при длинном списке артистов.
    name = name.encode("utf-8")[:180].decode("utf-8", errors="ignore").rstrip(" .")
    return f"Трек {name}" if Path(name).is_reserved() else name


def file_digest(path: Path) -> str:
    with path.open("rb") as audio:
        return hashlib.file_digest(audio, "sha256").hexdigest()


def saved_copy(directory: Path, record: Path) -> Path | None:
    """Проверить, что под прежним именем остался тот же проверенный файл."""
    if not record.is_file():
        return None
    digest, _, filename = record.read_text(encoding="utf-8", errors="replace").partition("\n")
    if not filename.endswith(".mp3") or Path(filename).name != filename:
        return None
    path = directory / filename
    if not path.is_symlink() and path.is_file() and file_digest(path) == digest:
        return path
    return None


def save_without_overwriting(source: Path, directory: Path, name: str) -> Path:
    for number in count(1):
        suffix = "" if number == 1 else f" ({number})"
        path = directory / f"{name}{suffix}.mp3"
        try:
            if os.name == "nt":
                source.rename(path)
            else:
                path.hardlink_to(source)
        except FileExistsError:
            continue
        return path


def verify_mp3(path: Path, *, ffmpeg: str, expected_duration_ms: int | None) -> None:
    try:
        result = subprocess.run(
            [
                ffmpeg, "-nostdin", "-v", "error", "-xerror", "-nostats", "-progress", "pipe:1",
                "-f", "mp3", "-i", str(path), "-map", "0:a:0", "-f", "null", "-",
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except subprocess.TimeoutExpired as error:
        raise AudioDownloadError("Проверка аудиофайла заняла больше двух минут.") from error
    except OSError as error:
        raise AudioDownloadError("Не удалось запустить FFmpeg. Проверьте, что он доступен в терминале.") from error

    decoded_us = 0
    for line in result.stdout.splitlines():
        key, _, value = line.partition("=")
        if key == "out_time_us" and value.isdecimal():
            decoded_us = int(value)

    if result.returncode or not decoded_us:
        raise AudioDownloadError("Скачанный MP3 не удалось декодировать целиком.")
    if expected_duration_ms and abs(decoded_us // 1_000 - expected_duration_ms) > 1_000:
        raise AudioDownloadError("Длительность скачанного файла отличается от длительности выбранного трека.")


def download_track(
    track_id: str,
    *,
    client: Client,
    output_dir: Path,
    expected_duration_ms: int | None = None,
) -> Path:
    """Скачать полный MP3 выбранной записи и сохранить его после проверки."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise AudioDownloadError("Для проверки файла нужен FFmpeg. Добавьте его в PATH.")

    try:
        tracks = client.tracks([track_id], timeout=10)
        track = next((item for item in tracks or () if item.track_id == track_id), None)
        if track is None:
            raise AudioUnavailableError("Выбранная версия трека недоступна.")

        index = output_dir / ".index"
        index.mkdir(parents=True, exist_ok=True)
        record = index / f"track-{quote(track_id, safe='')}.txt"
        existing = saved_copy(output_dir, record)
        if existing:
            return existing

        options = track.get_download_info(timeout=10)
        full_mp3 = (item for item in options or () if item.codec == "mp3" and not item.preview)
        selected = max(full_mp3, key=lambda item: item.bitrate_in_kbps, default=None)
        if selected is None:
            raise AudioUnavailableError("Яндекс Музыка не предоставила полный MP3 для выбранной записи.")

        # Track.download() ищет вариант по кодеку и битрейту. Оставляем ему именно полную запись.
        track.download_info = [selected]
        with TemporaryDirectory(prefix=".download-", dir=output_dir) as temporary_dir:
            temporary_file = Path(temporary_dir) / "track.mp3"
            track.download(str(temporary_file), codec="mp3", bitrate_in_kbps=selected.bitrate_in_kbps, timeout=30)
            verify_mp3(temporary_file, ffmpeg=ffmpeg, expected_duration_ms=expected_duration_ms or track.duration_ms)
            digest = file_digest(temporary_file)
            final_path = save_without_overwriting(temporary_file, output_dir, track_filename(track))
            temporary_record = Path(temporary_dir) / "record"
            temporary_record.write_text(f"{digest}\n{final_path.name}", encoding="utf-8")
            temporary_record.replace(record)
    except (NotFoundError, InvalidBitrateError) as error:
        raise AudioUnavailableError("Яндекс Музыка не предоставила выбранный файл.") from error
    except OSError as error:
        raise AudioDownloadError("Не удалось записать аудиофайл. Проверьте доступ к папке и свободное место.") from error

    return final_path
