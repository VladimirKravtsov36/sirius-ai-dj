"""Проверка WAV до публикации: заголовок, длительность, тишина."""

import pytest

from tests.helpers import make_wav, silence_wav

from ravix.wavcheck import WavCheckError, check_wav


def test_valid_wav():
    info = check_wav(make_wav(seconds=2.0))
    assert info.duration_s == pytest.approx(2.0, abs=0.01)
    assert info.sample_rate == 48_000
    assert info.channels == 2


def test_garbage_rejected():
    with pytest.raises(WavCheckError) as exc:
        check_wav(b"\x00" * 100)
    assert exc.value.reason == "not_wav"


def test_too_short():
    with pytest.raises(WavCheckError) as exc:
        check_wav(make_wav(seconds=0.05))
    assert exc.value.reason == "too_short"


def test_silence_rejected():
    with pytest.raises(WavCheckError) as exc:
        check_wav(silence_wav())
    assert exc.value.reason == "silence"
