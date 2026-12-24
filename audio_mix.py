"""Локальное сведение двух WAV с выбором участка по огибающей громкости."""

from __future__ import annotations

import math
import shutil
import subprocess
import sys
import tempfile
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path

from audio_prepare import AudioPrepareError, FFMPEG_TIMEOUT_SECONDS, prepare_audio


@dataclass(frozen=True)
class MixResult:
    audio_id: str
    path: Path
    duration_ms: int
    transition_s: float
    second_entry_s: float
    overlap_s: float


def _read_levels(
    wav: wave.Wave_read,
    start: int,
    stop: int,
    hop: int,
) -> list[float]:
    wav.setpos(start)
    levels = []
    for frame in range(start, stop - hop + 1, hop):
        samples = array("h", wav.readframes(min(hop, stop - frame)))
        if len(samples) != hop * wav.getnchannels():
            raise AudioPrepareError("Запись обрывается до конца WAV.")
        if sys.byteorder == "big":
            samples.byteswap()
        levels.append(math.sqrt(sum(sample * sample for sample in samples) / len(samples)))
    return levels


def _pick_transition(first: wave.Wave_read, second: wave.Wave_read) -> tuple[int, int, int]:
    rate = first.getframerate()
    hop = max(1, rate // 4)
    overlap = max(1, min(24, (first.getnframes() // hop) // 3, (second.getnframes() // hop) // 3))
    if min(first.getnframes(), second.getnframes()) < hop * 2:
        raise AudioPrepareError("Для перехода обе записи должны быть не короче половины секунды.")

    tail_start = max(0, first.getnframes() - 35 * rate)
    tail = _read_levels(first, tail_start, first.getnframes(), hop)
    intro = _read_levels(second, 0, min(second.getnframes(), 30 * rate), hop)
    if min(max(tail), max(intro)) < 16:
        raise AudioPrepareError("В начальном или конечном участке записи слишком мало слышимого звука.")

    tail_floor = max(16, 0.06 * max(tail))
    intro_floor = max(16, 0.06 * max(intro))
    last_sound = max(index for index, level in enumerate(tail) if level >= tail_floor)
    first_sound = next(index for index, level in enumerate(intro) if level >= intro_floor)
    usual_exit = min(len(tail) - overlap, max(0, last_sound + 1 - overlap))
    usual_entry = min(len(intro) - overlap, first_sound)

    # Ищем рядом с последним и первым слышимыми участками. Предпочитаем
    # сопоставимую громкость и обход резких перепадов внутри наложения.
    def cost(exit_index: int, entry_index: int) -> float:
        left = tail[exit_index:exit_index + overlap]
        right = intro[entry_index:entry_index + overlap]
        left_mean = sum(left) / overlap
        right_mean = sum(right) / overlap
        level_gap = abs(math.log((left_mean + 16) / (right_mean + 16)))
        proximity = 0.035 * (abs(exit_index - usual_exit) + abs(entry_index - usual_entry))
        quiet = 2 * (left_mean < tail_floor) + 2 * (right_mean < intro_floor)
        change = sum(abs(a - b) for a, b in zip(left, left[1:])) / (overlap * (left_mean + 16))
        change += sum(abs(a - b) for a, b in zip(right, right[1:])) / (overlap * (right_mean + 16))
        return level_gap + proximity + quiet + 0.3 * change

    candidates = (
        (exit_index, entry_index)
        for exit_index in range(max(0, usual_exit - 24), min(len(tail) - overlap, usual_exit + 2) + 1)
        for entry_index in range(usual_entry, min(len(intro) - overlap, usual_entry + 12) + 1)
    )
    exit_index, entry_index = min(candidates, key=lambda pair: cost(*pair))
    return tail_start + exit_index * hop, entry_index * hop, overlap * hop


def mix_tracks(
    first_path: Path,
    second_path: Path,
    *,
    output_dir: Path,
    max_duration_ms: int | None = None,
) -> MixResult:
    """Сохранить начало первой песни, переход и остаток второй в отдельный WAV."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise AudioPrepareError("Для сведения нужен FFmpeg. Добавьте его в PATH.")

    try:
        with wave.open(str(first_path), "rb") as first, wave.open(str(second_path), "rb") as second:
            rate, channels = first.getframerate(), first.getnchannels()
            if (
                first.getsampwidth() != 2 or second.getsampwidth() != 2
                or rate != second.getframerate() or channels != second.getnchannels()
            ):
                raise AudioPrepareError("Обе записи должны иметь одинаковый формат PCM 16 бит.")
            exit_frame, entry_frame, overlap = _pick_transition(first, second)
    except (OSError, EOFError, wave.Error) as error:
        raise AudioPrepareError("Не удалось прочитать одну из записей для сведения.") from error

    filters = (
        f"[0:a]atrim=end_sample={exit_frame + overlap},asetpts=PTS-STARTPTS[first];"
        f"[1:a]atrim=start_sample={entry_frame},asetpts=PTS-STARTPTS[second];"
        f"[first][second]acrossfade=ns={overlap}:c1=tri:c2=tri"
    )
    with tempfile.TemporaryDirectory(prefix="sirius-mix-") as directory:
        mixed = Path(directory) / "mixed.wav"
        try:
            result = subprocess.run(
                [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-i", str(first_path),
                 "-i", str(second_path), "-filter_complex", filters,
                 "-map_metadata", "-1", "-c:a", "pcm_s16le", str(mixed)],
                capture_output=True,
                timeout=FFMPEG_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise AudioPrepareError("Не удалось выполнить сведение в FFmpeg.") from error
        if result.returncode:
            raise AudioPrepareError("FFmpeg не смог создать переход между записями.")
        audio_id, path, duration_ms = prepare_audio(
            mixed, output_dir=output_dir, sample_rate=rate, channels=channels,
            max_duration_ms=max_duration_ms,
        )
    return MixResult(audio_id, path, duration_ms, exit_frame / rate, entry_frame / rate, overlap / rate)
