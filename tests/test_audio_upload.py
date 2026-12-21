"""Проверки загрузки и подготовки пользовательского WAV."""

from __future__ import annotations

import io
import math
import random
import subprocess
import tempfile
import unittest
import wave
from array import array
from pathlib import Path
from unittest.mock import patch

from audio_upload import UploadRejectedError, ingest_upload


def _wav_bytes(duration_s: float = 2.0, *, sample_rate: int = 44_100) -> bytes:
    frames = int(duration_s * sample_rate)
    samples = array(
        "h",
        (int(8_000 * math.sin(2 * math.pi * 440 * index / sample_rate)) for index in range(frames)),
    )
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(samples.tobytes())
    return buffer.getvalue()


class AudioUploadTests(unittest.TestCase):
    def _out_dir(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="audio-upload-test-")
        self.addCleanup(tmp.cleanup)
        out_dir = Path(tmp.name) / "audio"
        out_dir.mkdir()
        return out_dir

    def _ffmpeg_audio(self, suffix: str, *codec_args: str) -> bytes:
        with tempfile.TemporaryDirectory(prefix="audio-upload-src-") as tmp:
            source = Path(tmp) / f"source{suffix}"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=2",
                    *codec_args,
                    str(source),
                ],
                check=True,
                capture_output=True,
            )
            return source.read_bytes()

    def _assert_standard_wav(self, path: Path) -> None:
        self.assertEqual(path.suffix, ".wav")
        self.assertTrue(path.is_file())
        with wave.open(str(path), "rb") as wav:
            self.assertEqual(wav.getframerate(), 44_100)
            self.assertEqual(wav.getnchannels(), 2)
            self.assertEqual(wav.getsampwidth(), 2)

    def test_valid_wav_is_published(self) -> None:
        out_dir = self._out_dir()

        uploaded = ingest_upload(_wav_bytes(), "valid.wav", out_dir=out_dir)

        self.assertRegex(uploaded.audio_id, r"^[0-9a-f]{16}$")
        self.assertEqual(uploaded.title, "valid")
        self.assertGreaterEqual(uploaded.duration_ms, 1900)
        self.assertLessEqual(uploaded.duration_ms, 2100)
        self.assertEqual(uploaded.path, out_dir / f"{uploaded.audio_id}.wav")
        self.assertTrue(uploaded.path.is_file())
        self.assertEqual([item.name for item in out_dir.iterdir()], [uploaded.path.name])

        with wave.open(str(uploaded.path), "rb") as wav:
            self.assertEqual(wav.getnchannels(), 2)
            self.assertEqual(wav.getsampwidth(), 2)
            self.assertEqual(wav.getframerate(), 44_100)
            frames = wav.getnframes()
            self.assertEqual(uploaded.duration_ms, frames * 1000 // wav.getframerate())

    def test_mp3_input_is_converted_to_standard_wav(self) -> None:
        out_dir = self._out_dir()
        data = self._ffmpeg_audio(".mp3", "-c:a", "libmp3lame", "-b:a", "64k")

        uploaded = ingest_upload(data, "track.mp3", out_dir=out_dir)

        self.assertEqual(uploaded.title, "track")
        self.assertGreaterEqual(uploaded.duration_ms, 1900)
        self.assertLessEqual(uploaded.duration_ms, 2100)
        self._assert_standard_wav(uploaded.path)

    def test_ogg_input_is_converted_to_standard_wav(self) -> None:
        out_dir = self._out_dir()
        data = self._ffmpeg_audio(".ogg", "-c:a", "libopus", "-b:a", "64k")

        uploaded = ingest_upload(data, "track.ogg", out_dir=out_dir)

        self.assertEqual(uploaded.title, "track")
        self.assertGreaterEqual(uploaded.duration_ms, 1900)
        self.assertLessEqual(uploaded.duration_ms, 2100)
        self._assert_standard_wav(uploaded.path)

    def test_mp3_content_with_wav_extension_is_accepted(self) -> None:
        out_dir = self._out_dir()
        data = self._ffmpeg_audio(".mp3", "-c:a", "libmp3lame", "-b:a", "64k")

        uploaded = ingest_upload(data, "song.wav", out_dir=out_dir)

        self.assertEqual(uploaded.title, "song")
        self._assert_standard_wav(uploaded.path)

    def test_text_file_named_mp3_is_rejected_without_files(self) -> None:
        out_dir = self._out_dir()
        data = b"not audio " * 200
        self.assertEqual(len(data), 2000)

        with self.assertRaises(UploadRejectedError):
            ingest_upload(data, "song.mp3", out_dir=out_dir)

        self.assertEqual(list(out_dir.iterdir()), [])

    def test_two_uploads_with_same_data_get_different_ids(self) -> None:
        out_dir = self._out_dir()
        data = self._ffmpeg_audio(".mp3", "-c:a", "libmp3lame", "-b:a", "64k")

        first = ingest_upload(data, "same.mp3", out_dir=out_dir)
        second = ingest_upload(data, "same.mp3", out_dir=out_dir)

        self.assertNotEqual(first.audio_id, second.audio_id)

    def test_corrupt_input_is_rejected_without_files(self) -> None:
        out_dir = self._out_dir()
        corrupt = random.Random(1234).randbytes(100)

        with self.assertRaises(UploadRejectedError):
            ingest_upload(corrupt, "broken.mp3", out_dir=out_dir)

        self.assertEqual(list(out_dir.iterdir()), [])

    def test_too_long_input_is_rejected_without_files(self) -> None:
        out_dir = self._out_dir()

        with self.assertRaises(UploadRejectedError):
            ingest_upload(_wav_bytes(), "long.wav", out_dir=out_dir, max_duration_ms=500)

        self.assertEqual(list(out_dir.iterdir()), [])

    def test_too_large_input_is_rejected_before_ffmpeg(self) -> None:
        out_dir = self._out_dir()

        with patch("audio_upload.subprocess.run") as run:
            with self.assertRaises(UploadRejectedError):
                ingest_upload(_wav_bytes(), "large.wav", out_dir=out_dir, max_bytes=10)

        run.assert_not_called()
        self.assertEqual(list(out_dir.iterdir()), [])

    def test_filename_cannot_escape_output_path(self) -> None:
        out_dir = self._out_dir()

        uploaded = ingest_upload(_wav_bytes(), r"..\..\evil.mp3", out_dir=out_dir)

        self.assertEqual(uploaded.title, "evil")
        self.assertEqual(uploaded.path.parent, out_dir)
        self.assertEqual(uploaded.path.name, f"{uploaded.audio_id}.wav")
        self.assertNotIn("evil", uploaded.path.name)
        self.assertTrue(uploaded.path.is_file())


if __name__ == "__main__":
    unittest.main()
