"""Короткие проверки подготовки WAV на синтетическом звуке."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import audio_prepare
from audio_prepare import (
    AudioDecodeError,
    AudioDurationLimitError,
    AudioPrepareError,
    FFmpegUnavailableError,
    prepare_audio,
)

FFMPEG_PATH = shutil.which("ffmpeg")


def _make_mp3(path: Path, *, duration_s: float) -> None:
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


class MissingFFmpegTests(unittest.TestCase):
    """Проверка отсутствия FFmpeg выполняется всегда, даже без установленного FFmpeg."""

    def test_missing_ffmpeg_is_reported_without_artifacts(self) -> None:
        with tempfile.TemporaryDirectory(prefix="audio-prepare-test-") as tmp:
            root = Path(tmp)
            source = root / "source.mp3"
            source.write_bytes(b"not decoded because ffmpeg is missing")
            original = source.read_bytes()
            output_dir = root / "out"
            output_dir.mkdir()

            with patch.object(audio_prepare.shutil, "which", return_value=None):
                with self.assertRaises(FFmpegUnavailableError):
                    prepare_audio(
                        source,
                        output_dir=output_dir,
                        sample_rate=44100,
                        channels=2,
                    )

            self.assertEqual(list(output_dir.iterdir()), [])
            self.assertTrue(source.is_file())
            self.assertEqual(source.read_bytes(), original)


@unittest.skipUnless(
    FFMPEG_PATH,
    "FFmpeg не найден в PATH: пропущены проверки успешной конвертации MP3→WAV, "
    "повреждённого входа и превышения лимита длительности; проверка отсутствия FFmpeg выполнена.",
)
class FFmpegAudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="audio-prepare-source-")
        cls.source_dir = Path(cls._tmp.name)
        cls.one_second = cls.source_dir / "one-second.mp3"
        cls.two_seconds = cls.source_dir / "two-seconds.mp3"
        _make_mp3(cls.one_second, duration_s=1.0)
        _make_mp3(cls.two_seconds, duration_s=2.0)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _out_dir(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="audio-prepare-output-")
        self.addCleanup(tmp.cleanup)
        output_dir = Path(tmp.name) / "audio"
        output_dir.mkdir()
        return output_dir

    def test_mp3_to_wav_has_requested_format_duration_and_clean_publication(self) -> None:
        output_dir = self._out_dir()
        original = self.one_second.read_bytes()

        audio_id, wav_path, duration_ms = prepare_audio(
            self.one_second,
            output_dir=output_dir,
            sample_rate=44100,
            channels=2,
        )

        self.assertEqual(audio_id, Path(audio_id).name)
        self.assertNotIn("one-second", audio_id)
        self.assertEqual(wav_path, output_dir / f"{audio_id}.wav")
        self.assertTrue(wav_path.is_file())
        self.assertEqual([item.name for item in output_dir.iterdir()], [wav_path.name])
        self.assertIsInstance(duration_ms, int)
        self.assertGreater(duration_ms, 0)
        self.assertAlmostEqual(duration_ms, 1000, delta=150)

        with wave.open(str(wav_path), "rb") as wav:
            self.assertEqual(wav.getnchannels(), 2)
            self.assertEqual(wav.getsampwidth(), 2)
            self.assertEqual(wav.getframerate(), 44100)
            self.assertEqual(wav.getcomptype(), "NONE")
            frames = wav.getnframes()
            data = wav.readframes(frames)
            self.assertEqual(len(data), frames * 2 * 2)
            self.assertEqual(duration_ms, round(frames * 1000 / 44100))

        self.assertTrue(self.one_second.is_file())
        self.assertEqual(self.one_second.read_bytes(), original)

    def test_corrupted_input_raises_and_leaves_output_dir_empty(self) -> None:
        output_dir = self._out_dir()
        with tempfile.TemporaryDirectory(prefix="audio-prepare-broken-") as tmp:
            broken = Path(tmp) / "broken.mp3"
            broken.write_bytes(b"this is not an mp3 file " * 64)
            original = broken.read_bytes()

            with self.assertRaises(AudioDecodeError) as context:
                prepare_audio(
                    broken,
                    output_dir=output_dir,
                    sample_rate=44100,
                    channels=2,
                )

            self.assertNotIn(str(broken), str(context.exception))
            self.assertNotIn(str(Path(tmp)), str(context.exception))
            self.assertTrue(broken.is_file())
            self.assertEqual(broken.read_bytes(), original)
        self.assertEqual(list(output_dir.iterdir()), [])

    def test_duration_over_limit_raises_without_truncation_or_artifacts(self) -> None:
        output_dir = self._out_dir()
        original = self.two_seconds.read_bytes()

        with self.assertRaises(AudioDurationLimitError) as context:
            prepare_audio(
                self.two_seconds,
                output_dir=output_dir,
                sample_rate=44100,
                channels=1,
                max_duration_ms=500,
            )

        self.assertIsInstance(context.exception, AudioPrepareError)
        self.assertTrue(self.two_seconds.is_file())
        self.assertEqual(self.two_seconds.read_bytes(), original)
        self.assertEqual(list(output_dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
