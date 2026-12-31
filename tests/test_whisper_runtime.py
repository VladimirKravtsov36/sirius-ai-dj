"""Запуск Whisper и подготовка RunPod без сети и GPU."""

import sys
from types import SimpleNamespace

import pytest

from ravix.lyrics import FasterWhisperTranscriber, TranscriptionError
from scripts.runpod import prepare_whisper


@pytest.mark.parametrize("stage", ["load", "decode", "segments"])
def test_gpu_failure_retries_same_audio_on_cpu(monkeypatch, tmp_path, stage):
    calls = []

    class Model:
        def __init__(self, name, *, device, compute_type, download_root):
            calls.append((device, compute_type))
            assert download_root == str(tmp_path)
            self.fail = len(calls) == 1
            if self.fail and stage == "load":
                raise RuntimeError("CUDA initialization failed")

        def transcribe(self, path, *, language, **kwargs):
            assert path == str(tmp_path / "test.wav") and language == "ru"
            if self.fail and stage == "decode":
                raise RuntimeError("CUDA out of memory")

            def segments():
                if self.fail and stage == "segments":
                    raise RuntimeError("cuDNN error")
                yield SimpleNamespace(text="Тест")

            return segments(), SimpleNamespace(language=language)

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Model))
    worker = FasterWhisperTranscriber(model_dir=str(tmp_path))
    assert worker.transcribe(tmp_path / "test.wav", "ru").text == "Тест"
    assert calls == [("cuda", "float16"), ("cpu", "int8")]
    # Следующий файл снова использует GPU, успешная модель переиспользуется.
    for _ in range(2):
        assert worker.transcribe(tmp_path / "test.wav", "ru").text == "Тест"
    assert calls[2:] == [("cuda", "float16")]


@pytest.mark.parametrize("device, fallback, expected", [
    ("cuda", True, ["cuda", "cpu"]), ("cuda", False, ["cuda"]), ("cpu", True, ["cpu"]),
])
def test_whisper_retry_is_bounded(monkeypatch, tmp_path, device, fallback, expected):
    calls = []

    def broken(name, *, device, **kwargs):
        calls.append(device)
        raise RuntimeError("failed on " + device)

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=broken))
    worker = FasterWhisperTranscriber(device=device, fallback_cpu=fallback)
    with pytest.raises(TranscriptionError, match="failed on " + expected[-1]):
        worker.transcribe(tmp_path / "test.wav")
    assert calls == expected


def test_prepare_whisper_uses_server_settings(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RAVIX_DATA", str(tmp_path / "data"))
    monkeypatch.delenv("LYRICS_WHISPER_MODEL_DIR", raising=False)
    monkeypatch.delenv("LYRICS_WHISPER_MODEL", raising=False)
    monkeypatch.setenv("LYRICS_FALLBACK_ENABLED", "1")
    calls = []

    def download(model, *, cache_dir):
        calls.append((model, cache_dir))
        return str(tmp_path)

    monkeypatch.setitem(sys.modules, "faster_whisper.utils", SimpleNamespace(download_model=download))
    with pytest.raises(SystemExit, match="model.bin"):
        prepare_whisper.main()
    assert calls == [("Systran/faster-whisper-large-v3", str(tmp_path / "models" / "whisper"))]
    for name in ("model.bin", "config.json", "tokenizer.json"):
        (tmp_path / name).write_bytes(b"test")
    monkeypatch.setenv("LYRICS_WHISPER_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("LYRICS_WHISPER_MODEL", "small")
    prepare_whisper.main()
    assert calls[-1] == ("small", str(tmp_path))
    monkeypatch.setenv("LYRICS_WHISPER_MODEL", str(tmp_path))
    prepare_whisper.main()
    monkeypatch.setenv("LYRICS_FALLBACK_ENABLED", "0")
    monkeypatch.setenv("LYRICS_WHISPER_MODEL", "small")
    prepare_whisper.main()
    assert len(calls) == 2
