"""Синтез короткого финального трека для презентации RAVIX (без внешних сэмплов).

Запуск: py -3 presentation/make_track.py
Результат: presentation/assets/closing-track.wav (21 с, 44.1 кГц, stereo 16-bit)
"""
from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

SR = 44100
BPM = 112.0
BEAT = 60.0 / BPM
BAR = 4 * BEAT
BARS = 10
N = int(round(BAR * BARS * SR))

rng = np.random.default_rng(7)
mix = np.zeros((N, 2), dtype=np.float64)


def note_hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def add(sig: np.ndarray, start: float, gain: float = 1.0, pan: float = 0.0) -> None:
    i = int(round(start * SR))
    if i >= N:
        return
    j = min(N, i + len(sig))
    if j <= i:
        return
    ang = (pan + 1) * math.pi / 4
    mix[i:j, 0] += sig[: j - i] * gain * math.cos(ang)
    mix[i:j, 1] += sig[: j - i] * gain * math.sin(ang)


def env_ar(n: int, attack: float, decay: float, *, hold: float = 0.0) -> np.ndarray:
    t = np.arange(n) / SR
    env = np.exp(-t / decay)
    a = max(1, int(attack * SR))
    env[:a] *= np.linspace(0, 1, a)
    if hold > 0:
        h = int(hold * SR)
        env[:h] = 1.0
    return env


def kick() -> np.ndarray:
    n = int(0.42 * SR)
    t = np.arange(n) / SR
    freq = 44 + 120 * np.exp(-t * 26)
    phase = 2 * np.pi * np.cumsum(freq) / SR
    body = np.sin(phase) * np.exp(-t * 9.5)
    click = rng.standard_normal(n) * np.exp(-t * 260) * 0.25
    return body + click


def snare() -> np.ndarray:
    n = int(0.28 * SR)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    noise = np.concatenate([[0], np.diff(noise)]) * 0.75
    tone = np.sin(2 * np.pi * (185 + 40 * np.exp(-t * 30)) * t)
    return (noise * np.exp(-t * 22) * 0.6 + tone * np.exp(-t * 28) * 0.45)


def hat(open_: bool = False) -> np.ndarray:
    dur = 0.34 if open_ else 0.07
    n = int(dur * SR)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    hp = np.concatenate([np.zeros(2), np.diff(noise, n=2)])
    return hp * np.exp(-t * (14 if open_ else 85)) * 0.38


def saw(freq: float, n: int, detune: float = 0.0) -> np.ndarray:
    t = np.arange(n) / SR
    phase = 2 * np.pi * freq * (1 + detune) * t
    out = np.zeros(n)
    for k in range(1, 9):
        out += np.sin(k * phase) / k
    return out * 0.6


def pluck(freq: float, dur: float = 0.34) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    tone = (
        np.sin(2 * np.pi * freq * t)
        + 0.35 * np.sin(4 * np.pi * freq * t)
        + 0.14 * np.sin(6 * np.pi * freq * t)
    )
    env = np.exp(-t * 11) * np.minimum(1, t / 0.006)
    return tone * env


def bass_note(midi: float, dur: float) -> np.ndarray:
    n = int(dur * SR)
    f = note_hz(midi)
    t = np.arange(n) / SR
    sub = np.sin(2 * np.pi * f * t) * 0.9
    upper = np.tanh(2.4 * saw(f, n)) * 0.55
    sig = sub + upper
    # однополюсный lowpass
    out = np.empty(n)
    acc = 0.0
    a = 0.16
    for i in range(n):
        acc += a * (sig[i] - acc)
        out[i] = acc
    env = np.minimum(1, t / 0.008) * np.exp(-t * 2.6)
    return out * env


def chord_stab(midis: list[float], dur: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    left = np.zeros(n)
    right = np.zeros(n)
    for m in midis:
        f = note_hz(m)
        left += saw(f, n, -0.004)
        right += saw(f, n, +0.004)
    env = np.minimum(1, t / 0.012) * np.exp(-t * 4.8)
    # мягкий lowpass через усреднение
    kernel = np.hanning(41)
    kernel /= kernel.sum()
    left = np.convolve(left, kernel, mode="same")
    right = np.convolve(right, kernel, mode="same")
    return np.stack([left * env, right * env], axis=1)


def pad_chord(midis: list[float], dur: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    left = np.zeros(n)
    right = np.zeros(n)
    for m in midis:
        f = note_hz(m)
        left += saw(f, n, -0.006) * 0.5
        right += saw(f, n, +0.006) * 0.5
    env = np.minimum(1, t / 0.35) * np.minimum(1, (dur - t) / 0.5)
    return np.stack([left * env, right * env], axis=1)


# Аккорды: Am7 | Fmaj7 | Cmaj7 | G7
AM = [45, 57, 60, 64, 67]  # A2 + A3 C4 E4 G4
F = [41, 53, 57, 60, 64]
C = [48, 55, 59, 64, 67]
G = [43, 50, 55, 59, 62]
PROG = [AM, F, C, G, AM, F, C, G]
BASS_ROOTS = [33, 29, 36, 31, 33, 29, 36, 31]  # A1 F1 C2 G1 (октавы ниже)

K = kick()
SN = snare()
HC = hat(False)
HO = hat(True)

# Барабаны: интро-бар без бита, затем 8 грувовых баров, последний — распад.
for bar in range(BARS):
    t0 = bar * BAR
    groove = 1 <= bar <= 8
    if not groove:
        continue
    for b in range(4):
        add(K, t0 + b * BEAT, 0.95)
    add(SN, t0 + BEAT, 0.55)
    add(SN, t0 + 3 * BEAT, 0.55)
    if bar % 2 == 1:
        add(SN, t0 + 3 * BEAT + 0.25 * BEAT, 0.22)
    for e in range(8):
        swing = 0.055 * BEAT if e % 2 == 1 else 0.0
        add(HC, t0 + e * 0.5 * BEAT + swing, 0.36 if e % 2 == 0 else 0.24, pan=0.25 if e % 2 else -0.2)
    if bar % 4 == 3:
        add(HO, t0 + 3.5 * BEAT, 0.42, pan=0.3)

# Бас и аккорды.
for i, (chord, root) in enumerate(zip(PROG, BASS_ROOTS)):
    bar_t = (i + 1) * BAR
    # аккордовые стабы на 1 и 3 доле + короткий на "и" перед 4
    for beat_pos, gain, dur in [(0.0, 0.62, 0.75), (1.5, 0.36, 0.42), (2.5, 0.5, 0.55)]:
        st = chord_stab(chord[1:], dur * BEAT)
        start = bar_t + beat_pos * BEAT
        i0 = int(start * SR)
        for c in range(2):
            # дакинг под кик
            nseg = len(st)
            tt = np.arange(nseg) / SR
            duck = 1 - 0.42 * np.exp(-((tt % BEAT) * 11))
            seg = st[:, c] * duck
            j = min(N, i0 + nseg)
            if j > i0:
                mix[i0:j, c] += seg[: j - i0] * gain
    # бас: восьмые с акцентами
    pattern = [(0.0, 0, 0.42, 0.9), (0.5, 0, 0.34, 0.62), (1.0, 12, 0.36, 0.8), (1.5, 0, 0.34, 0.65),
               (2.0, 7, 0.4, 0.82), (2.5, 0, 0.34, 0.6), (3.0, 12, 0.36, 0.78), (3.5, 7, 0.34, 0.66)]
    for pos, semi, dur, gain in pattern:
        bn = bass_note(root + semi, dur * BEAT)
        add(bn, bar_t + pos * BEAT, gain, pan=0.0)

# Пад-подушка в интро и аутро.
pad_in = pad_chord(AM[1:], BAR * 1.05)
add(pad_in[:, 0], 0.0, 0.24, pan=0.0)
add(pad_in[:, 1], 0.0, 0.24, pan=0.0)
pad_out = pad_chord(AM[1:], BAR * 1.1)
add(pad_out[:, 0], 9 * BAR, 0.26, pan=0.0)
add(pad_out[:, 1], 9 * BAR, 0.26, pan=0.0)

# Мелодия: короткие плаки с эхом.
melody = [
    (0.0, 76), (0.5, 74), (0.75, 72), (1.5, 69), (2.0, 72), (2.5, 76), (3.0, 74),
    (4.0, 72), (4.5, 69), (4.75, 67), (5.5, 64), (6.0, 67), (6.5, 72), (7.0, 71),
    (8.0, 76), (8.5, 79), (9.0, 76), (9.5, 74), (10.0, 72), (10.5, 67), (11.0, 72),
    (12.0, 74), (12.5, 71), (13.0, 67), (13.5, 71), (14.0, 74), (14.5, 79), (15.0, 74),
]
for bar in range(2):
    for beat_pos, midi in melody:
        if bar == 1 and midi < 72:
            midi += 12
        t = (1 + bar * 4) * BAR + beat_pos * BEAT
        s = pluck(note_hz(midi))
        add(s, t, 0.26, pan=-0.18)
        add(s, t + 0.5 * BEAT, 0.11, pan=0.35)
        add(s, t + 1.0 * BEAT, 0.055, pan=0.1)
# повтор мелодии с вариацией в конце
for beat_pos, midi in melody[:14]:
    t = 9 * 0 + (5) * BAR + beat_pos * BEAT
    s = pluck(note_hz(midi + 12) * 0.5)  # октава ниже, мягкий отклик
    add(s, t, 0.14, pan=0.2)

# Виниловый шорох и треск.
crackle = np.zeros(N)
impulses = rng.random(N) < 0.00035
crackle[impulses] = rng.uniform(-1, 1, impulses.sum())
crackle = np.convolve(crackle, np.array([0.25, 0.5, 0.25]), mode="same")
hiss = rng.standard_normal(N) * 0.006
vinyl = crackle * 0.55 + hiss
fade = np.ones(N)
fade[: int(0.25 * SR)] = np.linspace(0, 1, int(0.25 * SR))
fade[-int(0.9 * SR):] = np.linspace(1, 0, int(0.9 * SR))
mix[:, 0] += vinyl * fade
mix[:, 1] += vinyl * fade

# Глобальный фейд-аут и мягкий лимитер.
mix[-int(0.35 * SR):] *= np.linspace(1, 0, int(0.35 * SR))[:, None]
peak = np.max(np.abs(mix))
mix = np.tanh(mix / max(peak, 1e-9) * 1.4)
mix *= 0.89 / max(np.max(np.abs(mix)), 1e-9)

out = (mix * 32767).astype(np.int16)
out_path = Path(__file__).resolve().parent / "assets" / "closing-track.wav"
with wave.open(str(out_path), "wb") as wf:
    wf.setnchannels(2)
    wf.setsampwidth(2)
    wf.setframerate(SR)
    wf.writeframes(out.tobytes())
print(f"saved {out_path} ({out_path.stat().st_size} bytes, {N / SR:.2f}s)")
