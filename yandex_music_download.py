import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from yandex_music import Client
from yandex_music.exceptions import InvalidBitrateError, NotFoundError


class AudioDownloadError(Exception):
    """Причина, которую можно показать пользователю без данных из ответа API."""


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
            raise AudioDownloadError("Выбранная версия трека недоступна.")

        options = track.get_download_info(timeout=10)
        full_mp3 = (item for item in options or () if item.codec == "mp3" and not item.preview)
        selected = max(full_mp3, key=lambda item: item.bitrate_in_kbps, default=None)
        if selected is None:
            raise AudioDownloadError("Яндекс Музыка не предоставила полный MP3 для выбранной записи.")

        # Track.download() ищет вариант по кодеку и битрейту. Оставляем ему именно полную запись.
        track.download_info = [selected]
        output_dir.mkdir(parents=True, exist_ok=True)
        final_path = output_dir / f"track-{quote(track_id, safe='')}.mp3"

        with TemporaryDirectory(prefix=".download-", dir=output_dir) as temporary_dir:
            temporary_file = Path(temporary_dir) / "track.mp3"
            track.download(str(temporary_file), codec="mp3", bitrate_in_kbps=selected.bitrate_in_kbps, timeout=30)
            verify_mp3(temporary_file, ffmpeg=ffmpeg, expected_duration_ms=expected_duration_ms or track.duration_ms)
            temporary_file.replace(final_path)
    except (NotFoundError, InvalidBitrateError) as error:
        raise AudioDownloadError("Яндекс Музыка не предоставила выбранный файл.") from error
    except OSError as error:
        raise AudioDownloadError("Не удалось записать аудиофайл. Проверьте доступ к папке и свободное место.") from error

    return final_path
