"""Проверки связки скачивания MP3 и подготовки WAV без сети."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
import wave
from dataclasses import dataclass
from pathlib import Path

from agent.outputs import AudioRef
from audio_prepare import AudioDecodeError, AudioDurationLimitError
from audio_resolver import PREPARE_FAILURE_MESSAGE, AudioResolver
from yandex_music_download import AudioDownloadError, AudioUnavailableError

FFMPEG_PATH = shutil.which("ffmpeg")


def _make_mp3(path: Path, *, duration_s: float = 1.0) -> None:
    subprocess.run(
        [
            FFMPEG_PATH,
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=44100:duration={duration_s}",
            "-ac",
            "1",
            "-c:a",
            "libmp3lame",
            "-q:a",
            "4",
            str(path),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
    )


@dataclass
class DownloadCall:
    track_id: str
    client: object
    output_dir: Path
    expected_duration_ms: int | None


class FakeDownload:
    """Подставное скачивание: копирует локальный MP3 или поднимает заданную ошибку."""

    def __init__(self, source: Path | None = None, *, error: Exception | None = None) -> None:
        self.source = source
        self.error = error
        self.calls: list[DownloadCall] = []

    def __call__(
        self,
        track_id: str,
        *,
        client: object,
        output_dir: Path,
        expected_duration_ms: int | None = None,
    ) -> Path:
        self.calls.append(
            DownloadCall(
                track_id=track_id,
                client=client,
                output_dir=Path(output_dir),
                expected_duration_ms=expected_duration_ms,
            )
        )
        if self.error is not None:
            raise self.error
        if self.source is None:
            raise AssertionError("FakeDownload требует source или error")

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / "track.mp3"
        target.write_bytes(self.source.read_bytes())
        return target


@dataclass
class PrepareCall:
    source: Path
    output_dir: Path
    sample_rate: int
    channels: int
    max_duration_ms: int | None


class FakePrepare:
    """Подставная подготовка WAV: фиксирует конфигурацию и создаёт файл."""

    def __init__(
        self,
        *,
        audio_id: str = "fixed-audio-id",
        duration_ms: int = 1234,
        error: Exception | None = None,
    ) -> None:
        self.audio_id = audio_id
        self.duration_ms = duration_ms
        self.error = error
        self.calls: list[PrepareCall] = []

    def __call__(
        self,
        source: Path,
        *,
        output_dir: Path,
        sample_rate: int,
        channels: int,
        max_duration_ms: int | None = None,
    ) -> tuple[str, Path, int]:
        output_dir = Path(output_dir)
        self.calls.append(
            PrepareCall(
                source=Path(source),
                output_dir=output_dir,
                sample_rate=sample_rate,
                channels=channels,
                max_duration_ms=max_duration_ms,
            )
        )
        if self.error is not None:
            raise self.error

        output_dir.mkdir(parents=True, exist_ok=True)
        wav_path = output_dir / f"{self.audio_id}.wav"
        wav_path.write_bytes(b"published wav placeholder")
        return self.audio_id, wav_path, self.duration_ms


class AudioResolverTests(unittest.TestCase):
    def test_returns_audio_ref_with_explicit_configuration(self) -> None:
        with tempfile.TemporaryDirectory(prefix="audio-resolver-test-") as tmp:
            root = Path(tmp)
            source = root / "downloaded.mp3"
            source.write_bytes(b"fake mp3")
            cache_dir = root / "cache"
            output_dir = root / "audio"
            client = object()
            download = FakeDownload(source)
            prepare = FakePrepare(audio_id="abc123", duration_ms=9876)
            resolver = AudioResolver(
                client=client,
                cache_dir=cache_dir,
                output_dir=output_dir,
                sample_rate=22050,
                channels=1,
                max_duration_ms=30_000,
                download=download,
                prepare=prepare,
            )

            audio = resolver("track:1", duration_ms=10_000)

            self.assertIsInstance(audio, AudioRef)
            self.assertEqual(audio.audio_id, "abc123")
            self.assertEqual(audio.duration_ms, 9876)
            self.assertEqual(audio.track_id, "track:1")
            self.assertTrue((output_dir / "abc123.wav").is_file())

            self.assertEqual(len(download.calls), 1)
            self.assertEqual(download.calls[0].track_id, "track:1")
            self.assertIs(download.calls[0].client, client)
            self.assertEqual(download.calls[0].output_dir, cache_dir)
            self.assertEqual(download.calls[0].expected_duration_ms, 10_000)

            self.assertEqual(len(prepare.calls), 1)
            self.assertEqual(prepare.calls[0].source, cache_dir / "track.mp3")
            self.assertEqual(prepare.calls[0].output_dir, output_dir)
            self.assertEqual(prepare.calls[0].sample_rate, 22050)
            self.assertEqual(prepare.calls[0].channels, 1)
            self.assertEqual(prepare.calls[0].max_duration_ms, 30_000)

    def test_unavailable_download_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory(prefix="audio-resolver-test-") as tmp:
            root = Path(tmp)
            output_dir = root / "audio"
            output_dir.mkdir()
            error = AudioUnavailableError("Нет полного файла")
            download = FakeDownload(error=error)
            prepare = FakePrepare()
            resolver = AudioResolver(
                client=object(),
                cache_dir=root / "cache",
                output_dir=output_dir,
                sample_rate=44100,
                channels=2,
                download=download,
                prepare=prepare,
            )

            with self.assertRaises(AudioUnavailableError) as context:
                resolver("track:2", duration_ms=5000)

            self.assertIs(context.exception, error)
            self.assertEqual(prepare.calls, [])
            self.assertEqual(list(output_dir.iterdir()), [])

    def test_preparation_failure_becomes_safe_technical_error(self) -> None:
        with tempfile.TemporaryDirectory(prefix="audio-resolver-test-") as tmp:
            root = Path(tmp)
            source = root / "downloaded.mp3"
            source.write_bytes(b"fake mp3")
            output_dir = root / "audio"
            output_dir.mkdir()
            internal_error = AudioDecodeError(f"не удалось прочитать {source}")
            resolver = AudioResolver(
                client=object(),
                cache_dir=root / "cache",
                output_dir=output_dir,
                sample_rate=44100,
                channels=2,
                download=FakeDownload(source),
                prepare=FakePrepare(error=internal_error),
            )

            with self.assertRaises(AudioDownloadError) as context:
                resolver("track:3")

            self.assertNotIsInstance(context.exception, AudioUnavailableError)
            self.assertEqual(str(context.exception), PREPARE_FAILURE_MESSAGE)
            self.assertNotIn(str(source), str(context.exception))
            self.assertNotIn(str(root), str(context.exception))
            self.assertIs(context.exception.__cause__, internal_error)
            self.assertEqual(list(output_dir.iterdir()), [])


@unittest.skipUnless(
    FFMPEG_PATH,
    "FFmpeg не найден в PATH: пропущена сквозная проверка MP3→WAV через резолвер.",
)
class AudioResolverFFmpegTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="audio-resolver-source-")
        cls.source_dir = Path(cls._tmp.name)
        cls.mp3 = cls.source_dir / "synthetic.mp3"
        _make_mp3(cls.mp3)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _resolver(
        self,
        root: Path,
        *,
        max_duration_ms: int | None = 30_000,
    ) -> tuple[AudioResolver, FakeDownload]:
        download = FakeDownload(self.mp3)
        resolver = AudioResolver(
            client=object(),
            cache_dir=root / "cache",
            output_dir=root / "audio",
            sample_rate=22050,
            channels=1,
            max_duration_ms=max_duration_ms,
            download=download,
        )
        return resolver, download

    def test_publishes_real_wav_before_returning_audio_ref(self) -> None:
        with tempfile.TemporaryDirectory(prefix="audio-resolver-test-") as tmp:
            root = Path(tmp)
            resolver, download = self._resolver(root)

            audio = resolver("track:4", duration_ms=1000)

            self.assertIsInstance(audio, AudioRef)
            self.assertEqual(audio.track_id, "track:4")
            self.assertIsInstance(audio.audio_id, str)
            self.assertRegex(audio.audio_id, r"^[0-9a-f]{32}$")
            wav_path = root / "audio" / f"{audio.audio_id}.wav"
            self.assertTrue(wav_path.is_file())
            self.assertEqual([item.name for item in (root / "audio").iterdir()], [wav_path.name])
            self.assertTrue((root / "cache" / "track.mp3").is_file())
            self.assertEqual(download.calls[0].expected_duration_ms, 1000)

            with wave.open(str(wav_path), "rb") as wav:
                self.assertEqual(wav.getnchannels(), 1)
                self.assertEqual(wav.getsampwidth(), 2)
                self.assertEqual(wav.getframerate(), 22050)
                frames = wav.getnframes()
                data = wav.readframes(frames)
                self.assertEqual(len(data), frames * 1 * 2)
            self.assertEqual(audio.duration_ms, round(frames * 1000 / 22050))
            self.assertAlmostEqual(audio.duration_ms, 1000, delta=150)

    def test_duration_limit_is_translated_and_no_wav_is_published(self) -> None:
        with tempfile.TemporaryDirectory(prefix="audio-resolver-test-") as tmp:
            root = Path(tmp)
            resolver, _download = self._resolver(root, max_duration_ms=500)

            with self.assertRaises(AudioDownloadError) as context:
                resolver("track:5")

            self.assertNotIsInstance(context.exception, AudioUnavailableError)
            self.assertEqual(str(context.exception), PREPARE_FAILURE_MESSAGE)
            self.assertIsInstance(context.exception.__cause__, AudioDurationLimitError)
            self.assertTrue((root / "audio").is_dir())
            self.assertEqual(list((root / "audio").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
