#!/usr/bin/env bash
# =============================================================================
# ACE-Step + Demucs track-editing pipeline: one-shot installer for vast.ai
# =============================================================================
# Installs on a fresh instance: uv, ffmpeg, ACE-Step 1.5 (repo + venv + weights),
# Demucs, and the track pipeline code (embedded below). Idempotent: safe to re-run.
#
# Run from YOUR machine (no upload needed):
#   ssh -p <SSH_PORT> root@<SERVER_IP> "bash -s" < setup_acestep_server.sh
# Full end-to-end self-test after install (adds ~3 min of GPU time):
#   ssh -p <SSH_PORT> root@<SERVER_IP> "SELFTEST=1 bash -s" < setup_acestep_server.sh
# =============================================================================
set -euo pipefail

BASE=/workspace/acestep
REPO=$BASE/ACE-Step-1.5
CODE=$BASE/code
VENV_PY=$REPO/.venv/bin/python
SUDO=""
[ "$(id -u)" != "0" ] && SUDO="sudo"
export PATH="$HOME/.local/bin:$PATH"

step() { echo -e "\n===== [$1] $2 ====="; }

# --- 1/9. GPU check ----------------------------------------------------------
step "1/9" "GPU check"
command -v nvidia-smi >/dev/null || { echo "ERROR: nvidia-smi not found — this is not a GPU instance"; exit 1; }
nvidia-smi -L
GPU_COUNT=$(nvidia-smi -L | grep -c "GPU " || true)
if [ "$GPU_COUNT" -ge 2 ]; then
    DEFAULT_GPU=1                        # multi-GPU box: the pipeline uses GPU1 only
elif [ "$GPU_COUNT" -eq 1 ]; then
    DEFAULT_GPU=0
    echo "WARNING: only one GPU found — the pipeline will use GPU0 instead of GPU1"
else
    echo "ERROR: no GPUs detected"; exit 1
fi
echo "Pipeline GPU default: $DEFAULT_GPU (override at runtime with PIPELINE_GPU=<id>)"

# --- 2/9. System tools -------------------------------------------------------
step "2/9" "System tools (ffmpeg if missing)"
command -v ffmpeg >/dev/null || { $SUDO apt-get update -qq && $SUDO apt-get install -y -qq ffmpeg; }
ffmpeg -version | head -1

# --- 3/9. uv -----------------------------------------------------------------
step "3/9" "uv package manager"
if ! command -v uv >/dev/null; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi
# Pin Python 3.12: the flash-attn wheel for Python 3.11 comes from GitHub
# Releases, which is unreachable from some containers (bulk transfers stall) —
# on 3.12 flash-attn is excluded by lockfile markers (as proven on the first
# server). UV_HTTP_TIMEOUT makes uv retry instead of stalling forever.
# Also undo the image's baked-in uv config: UV_NO_CACHE=1 disables the download
# cache (every stall loses all progress) and the USTC mirror stalls on big
# wheels — use the default PyPI index and a real cache dir instead.
unset UV_NO_CACHE UV_INDEX_URL PIP_INDEX_URL
export UV_CACHE_DIR=/root/.uv_cache
export UV_PYTHON=3.12
export UV_HTTP_TIMEOUT=60
command -v python3.12 >/dev/null || { echo "ERROR: python3.12 not found in the image — required"; exit 1; }
uv --version

# --- 4/9. Folders + repo + environment ---------------------------------------
step "4/9" "Folders, ACE-Step repository, python environment"
mkdir -p "$BASE"/{in,out,sep,logs,code}
if [ ! -d "$REPO/.git" ]; then
    git clone --depth 1 https://github.com/ACE-Music/ACE-Step-1.5.git "$REPO"
else
    echo "Repository already present: $REPO"
fi
# The venv counts as ready only if torch actually imports (a half-created venv
# from an interrupted run must not pass this check).
if [ -x "$VENV_PY" ] && "$VENV_PY" -c "import torch" >/dev/null 2>&1; then
    echo "Environment already present and healthy: $VENV_PY"
else
    rm -rf "$REPO/.venv"
    # --frozen: install strictly from the shipped lockfile WITHOUT re-resolving.
    # A fresh resolve re-validates every locked wheel (including flash-attn
    # hosted on GitHub Releases, which is unreachable from some containers)
    # and stalls forever. Frozen install on Python 3.12 never touches GitHub.
    (cd "$REPO" && uv sync --python 3.12 --frozen 2>&1 | tail -2)
    "$VENV_PY" -c "import torch" || { echo "ERROR: torch still not importable after uv sync"; exit 1; }
fi

# --- 5/9. Model weights (~10 GB, skipped when complete) -----------------------
step "5/9" "ACE-Step model weights"
(cd "$REPO" && uv run --python 3.12 --frozen acestep-download 2>&1 | tail -2)
du -sh "$REPO/checkpoints"

# --- 6/9. Demucs (into the same venv, model prefetch) ------------------------
step "6/9" "Demucs"
if ! "$VENV_PY" -c "import demucs" >/dev/null 2>&1; then
    (cd "$REPO" && uv pip install -q demucs)
else
    echo "demucs already installed"
fi
CUDA_VISIBLE_DEVICES=$DEFAULT_GPU "$VENV_PY" -c "import torch, demucs.pretrained as p; p.get_model('htdemucs'); print('demucs ok | gpu:', torch.cuda.get_device_name(0))"

# --- 7/9. Pipeline code (embedded) -------------------------------------------
step "7/9" "Pipeline code"
cd "$CODE"

cat > runner.py <<'ACE_FILE_EOF'
"""Multi-variant ACE-Step repaint runner.

Usage: runner.py <job.json> <manifest.json>
The job file has the same schema the Colab notebook builds (jobs list + model config).
"""
import gc
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime

import torch

from acestep.handler import AceStepHandler
from acestep.inference import GenerationConfig, GenerationParams, generate_music


def main():
    job_path, manifest_path = sys.argv[1], sys.argv[2]
    with open(job_path, encoding="utf-8") as f:
        job = json.load(f)
    output_dir = job["output_dir"]
    os.makedirs(output_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    manifest = {"success": False, "error": None, "outputs": [], "elapsed_sec": 0.0}
    t0 = time.time()
    try:
        print(f"[ACE-Step] Loading model {job['model_name']}...", flush=True)
        handler = AceStepHandler()
        status, ok = handler.initialize_service(
            project_root=os.getcwd(),
            config_path=job["model_name"],
            device=job["device"],
            use_flash_attention=False,
            compile_model=False,
            offload_to_cpu=job["offload_to_cpu"],
            offload_dit_to_cpu=job["offload_dit_to_cpu"],
            quantization=job["quantization"],
            prefer_source="huggingface",
        )
        print(status, flush=True)
        if not ok:
            raise RuntimeError(f"Model init failed: {status}")

        total = len(job["jobs"])
        for number, item in enumerate(job["jobs"], start=1):
            name = re.sub(r"[^A-Za-z0-9_-]+", "_", item["name"]).strip("_") or f"variant_{number}"
            print(f"\n[ACE-Step] Variant {number}/{total}: {name} | section "
                  f"{item['repainting_start']}-{item['repainting_end']} s | "
                  f"mode={item['repaint_mode']}, strength={item['repaint_strength']}, "
                  f"cover_strength={item.get('audio_cover_strength', 1.0)}", flush=True)
            print(f"[ACE-Step] Prompt: {item['caption']}", flush=True)
            t_item = time.time()
            params = GenerationParams(
                task_type="repaint",
                instruction="Fill the audio semantic mask based on the given conditions:",
                src_audio=job["src_audio"],
                caption=item["caption"],
                lyrics="",
                instrumental=False,
                vocal_language="unknown",
                bpm=None,
                keyscale="",
                timesignature="",
                duration=-1.0,
                repainting_start=item["repainting_start"],
                repainting_end=item["repainting_end"],
                chunk_mask_mode="explicit",
                repaint_mode=item["repaint_mode"],
                repaint_strength=item["repaint_strength"],
                audio_cover_strength=float(item.get("audio_cover_strength", 1.0)),
                repaint_latent_crossfade_frames=10,
                repaint_wav_crossfade_sec=job["repaint_wav_crossfade_sec"],
                inference_steps=job["inference_steps"],
                guidance_scale=job["guidance_scale"],
                shift=job["shift"],
                infer_method="ode",
                seed=item["seed"],
                enable_normalization=True,
                normalization_db=-1.0,
                thinking=False,
                use_cot_metas=False,
                use_cot_caption=False,
                use_cot_language=False,
            )
            config = GenerationConfig(batch_size=1, use_random_seed=item["seed"] < 0, seeds=None, audio_format="wav")
            result = generate_music(dit_handler=handler, llm_handler=None, params=params, config=config, save_dir=output_dir)
            if not result.success:
                raise RuntimeError(f"Variant {name}: {result.error or result.status_message}")
            audio = result.audios[0]
            clean = os.path.join(output_dir, f"backing_edited_{name}_{stamp}.wav")
            if audio.get("path") and os.path.exists(audio["path"]):
                shutil.copy2(audio["path"], clean)
            manifest["outputs"].append({
                "name": name,
                "path": clean,
                "caption": item["caption"],
                "repainting_start": item["repainting_start"],
                "repainting_end": item["repainting_end"],
                "repaint_mode": item["repaint_mode"],
                "repaint_strength": item["repaint_strength"],
                "seed": (audio.get("params") or {}).get("seed"),
                "seconds": round(time.time() - t_item, 1),
            })
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        manifest["success"] = True
        print(f"\n[ACE-Step] Done: {len(manifest['outputs'])} variants", flush=True)
    except Exception as exc:
        manifest["error"] = str(exc)
        print(f"[ACE-Step] ERROR: {exc}", file=sys.stderr, flush=True)
        import traceback
        traceback.print_exc()
    finally:
        manifest["elapsed_sec"] = round(time.time() - t0, 1)
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    if not manifest["success"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
ACE_FILE_EOF
cat > pipeline.py <<'ACE_FILE_EOF'
"""Track editing pipeline: Demucs separation -> ACE-Step repaint variants -> vocals back.

Usage: pipeline.py <track_file> [--variants variants.json]
Runs only on the GPU given by PIPELINE_GPU (default: 1).
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BASE = Path("/workspace/acestep")
REPO = BASE / "ACE-Step-1.5"
VENV_PY = REPO / ".venv" / "bin" / "python"
CODE = BASE / "code"
SEP_ROOT = BASE / "sep"
OUT_ROOT = BASE / "out"
GPU = os.environ.get("PIPELINE_GPU", "__DEFAULT_GPU__")
# Model can be switched without editing code: ACESTEP_MODEL=acestep-v15-xl-sft run.sh <track>
MODEL_NAME = os.environ.get("ACESTEP_MODEL", "acestep-v15-turbo")
IS_TURBO = "turbo" in MODEL_NAME.lower()
INFERENCE_STEPS = 8 if IS_TURBO else 50
GUIDANCE_SCALE = 1.0 if IS_TURBO else 7.0
SHIFT = 3.0 if IS_TURBO else 1.0


def run(cmd, env=None, cwd=None):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    merged = {**os.environ, "CUDA_VISIBLE_DEVICES": GPU, **(env or {})}
    subprocess.run([str(c) for c in cmd], check=True, env=merged,
                   cwd=str(cwd) if cwd else None)


def ffprobe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True)
    return float(out.stdout.strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("track", help="path to the source track (mp3/wav/flac/ogg/m4a)")
    ap.add_argument("--variants", default=str(CODE / "variants.json"))
    args = ap.parse_args()

    track = Path(args.track).resolve()
    if not track.exists():
        raise SystemExit(f"Track not found: {track}")
    duration = ffprobe_duration(track)
    print(f"Track: {track} | {duration:.1f} s | GPU {GPU} | model {MODEL_NAME} "
          f"(steps={INFERENCE_STEPS}, cfg={GUIDANCE_SCALE}, shift={SHIFT})")
    if duration > 600:
        raise SystemExit("ACE-Step supports tracks up to 600 s.")

    cfg = json.loads(Path(args.variants).read_text(encoding="utf-8"))
    section_start = float(cfg["REPAINTING_START"])
    section_end = float(cfg["REPAINTING_END"])
    default_seed = int(cfg["SEED"])
    variants = cfg["VARIANTS"]
    if not variants:
        raise SystemExit("VARIANTS list is empty.")

    jobs = []
    for number, variant in enumerate(variants, start=1):
        caption = str(variant.get("caption", "")).strip()
        if not caption:
            raise SystemExit(f"Variant #{number}: caption is empty.")
        if len(caption) > 512:
            raise SystemExit(f"Variant #{number}: caption is longer than 512 chars.")
        mode = variant.get("mode", "balanced")
        if mode not in ("conservative", "balanced", "aggressive"):
            raise SystemExit(f"Variant #{number}: unknown mode {mode}.")
        start = float(variant.get("start", section_start))
        end = float(variant.get("end", section_end))
        if start < 0 or not (end == -1 or end > start):
            raise SystemExit(f"Variant #{number}: bad section {start}-{end}.")
        if end != -1 and end > duration + 0.5:
            print(f"! variant #{number}: end {end} s is past the track end — clamped")
            end = -1
        jobs.append({
            "name": str(variant.get("name") or f"variant_{number}"),
            "caption": caption,
            "repainting_start": start,
            "repainting_end": end,
            "repaint_mode": mode,
            "repaint_strength": float(variant.get("strength", 0.5)),
            "audio_cover_strength": float(variant.get("cover_strength", 1.0)),
            "seed": int(variant.get("seed", default_seed)),
        })

    # 1. Demucs: vocals / no_vocals
    run([VENV_PY, "-m", "demucs", "--two-stems=vocals", "-n", "htdemucs", "-o", SEP_ROOT, track])
    stem_dir = SEP_ROOT / "htdemucs" / track.stem
    vocals = stem_dir / "vocals.wav"
    backing = stem_dir / "no_vocals.wav"
    if not vocals.exists() or not backing.exists():
        found_v = glob.glob(str(SEP_ROOT / "**/vocals.wav"), recursive=True)
        found_b = glob.glob(str(SEP_ROOT / "**/no_vocals.wav"), recursive=True)
        if not found_v or not found_b:
            raise SystemExit(f"Demucs output not found in {SEP_ROOT}")
        vocals, backing = Path(sorted(found_v)[-1]), Path(sorted(found_b)[-1])
    print(f"Vocals: {vocals}\nBacking: {backing}")

    # 2. ACE-Step repaint of the backing track, one run per variant
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = OUT_ROOT / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    job = {
        "jobs": jobs,
        "src_audio": str(backing),
        "model_name": MODEL_NAME,
        "device": "cuda",
        "offload_to_cpu": False,   # RTX 5090: 32 GB VRAM, offload not needed
        "offload_dit_to_cpu": False,
        "quantization": None,
        "inference_steps": INFERENCE_STEPS,
        "guidance_scale": GUIDANCE_SCALE,
        "shift": SHIFT,
        "repaint_wav_crossfade_sec": 0.05,
        "output_dir": str(out_dir),
    }
    job_path = out_dir / "job.json"
    job_path.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest_path = out_dir / "manifest.json"
    run([VENV_PY, "-u", CODE / "runner.py", job_path, manifest_path], cwd=REPO)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest.get("success"):
        raise SystemExit(f"Generation failed: {manifest.get('error')}")

    # 3. Vocals back on top of every edited variant
    sys.path.insert(0, str(CODE))
    import mix_back

    import numpy as np  # noqa: E402  (mix_back needs numpy on the path too)
    import soundfile as sf

    voc, voc_sr = sf.read(vocals, dtype="float32", always_2d=True)
    orig, orig_sr = sf.read(backing, dtype="float32", always_2d=True)
    shutil.copy2(vocals, out_dir / "vocals.wav")
    shutil.copy2(backing, out_dir / "no_vocals.wav")

    print()
    results = []
    for item in manifest["outputs"]:
        edited, edited_sr = sf.read(item["path"], dtype="float32", always_2d=True)
        v = voc if voc.shape[1] == edited.shape[1] else np.repeat(voc[:, :1], edited.shape[1], axis=1)
        o = orig if orig.shape[1] == edited.shape[1] else np.repeat(orig[:, :1], edited.shape[1], axis=1)
        end = duration if item["repainting_end"] == -1 else item["repainting_end"]
        mix, info = mix_back.mix_vocals_back(v, voc_sr, o, orig_sr, edited, edited_sr,
                                             item["repainting_start"], end)
        out = out_dir / ("final_mix_" + Path(item["path"]).name)
        sf.write(out, mix, edited_sr, subtype="PCM_16")
        results.append((item, out, info))
        print(f"{item['name']}: {out}")
        print(f"   vocal fit: shift {info['lag_ms']} ms, gain x{info['gain']}, "
              f"unchanged-part correlation {info['correlation']}")

    print(f"\nDone. {len(results)} final tracks in {out_dir}:")
    for item, out, _ in results:
        print(f"  {out}")


if __name__ == "__main__":
    main()
ACE_FILE_EOF
cat > mix_back.py <<'ACE_FILE_EOF'
from fractions import Fraction

import numpy as np
from scipy.signal import correlate, resample_poly


def resample_to(x, sr_in, sr_out):
    """Перевести аудио [сэмплы, каналы] в частоту sr_out."""
    x = np.asarray(x, dtype=np.float32)
    if int(sr_in) == int(sr_out):
        return x
    frac = Fraction(int(sr_out), int(sr_in)).limit_denominator(10000)
    return resample_poly(x, frac.numerator, frac.denominator, axis=0).astype(np.float32)


def _mono(x):
    x = np.asarray(x, dtype=np.float64)
    return x.mean(axis=1) if x.ndim == 2 else x


def _rms(x):
    x = np.asarray(x, dtype=np.float64)
    return float(np.sqrt(np.mean(x ** 2))) if x.size else 0.0


def estimate_offset_and_gain(original, edited, start, length, max_lag):
    """Сравнить неизменённый участок обработанного минуса с оригиналом.

    Возвращает (сдвиг в сэмплах, отношение громкости, корреляцию).
    Положительный сдвиг: содержимое `edited` звучит позже, чем в `original`.
    """
    ref = _mono(original[start:start + length])
    lo, hi = max(0, start - max_lag), min(len(edited), start + length + max_lag)
    seg = _mono(edited[lo:hi])
    if len(ref) < 2 or len(seg) < len(ref):
        return 0, 1.0, 0.0
    corr = correlate(seg, ref, mode="valid", method="fft")
    k = int(np.argmax(corr))
    norm = float(np.sqrt(np.sum(ref ** 2) * np.sum(seg[k:k + len(ref)] ** 2)))
    quality = float(corr[k] / norm) if norm > 0 else 0.0
    lag = lo + k - start
    # Отступ с обеих сторон, чтобы в сравнение громкости не попали сэмплы отредактированного участка.
    guard = max_lag if length > 3 * max_lag else length // 4
    a, b = start + guard, start + length - guard
    gain = _rms(edited[a + lag:b + lag]) / max(_rms(original[a:b]), 1e-9)
    return lag, float(gain), quality


def mix_vocals_back(vocals, vocals_sr, backing_original, original_sr, edited, edited_sr,
                    edit_start_sec, edit_end_sec, window_sec=4.0, max_lag_sec=0.5):
    """Наложить вокал на обработанный минус, подогнав его по времени и громкости.

    vocals, backing_original, edited: массивы [сэмплы, каналы] float32.
    Возвращает (микс float32 с частотой edited_sr, словарь с параметрами подгонки).
    """
    sr = int(edited_sr)
    voc = resample_to(vocals, vocals_sr, sr)
    orig = resample_to(backing_original, original_sr, sr)
    n = min(len(voc), len(orig), len(edited))
    voc, orig = voc[:n], orig[:n]
    edited = np.asarray(edited, dtype=np.float32)[:n]

    # Неизменённый участок для сравнения: перед правкой или сразу после неё — где громче.
    window = int(window_sec * sr)
    candidates = []
    if int(edit_start_sec * sr) >= window:
        candidates.append(int(edit_start_sec * sr) - window)
    if int(edit_end_sec * sr) + window <= n:
        candidates.append(int(edit_end_sec * sr))
    lag, gain, quality = 0, 1.0, 1.0
    if candidates:
        start = max(candidates, key=lambda s: _rms(orig[s:s + window]))
        lag, gain, quality = estimate_offset_and_gain(orig, edited, start, window, int(max_lag_sec * sr))
    if quality < 0.3:
        print(f"⚠️ Неизменённый участок слабо совпадает с оригиналом (корреляция {quality:.2f}): "
              "сдвиг и громкость вокала оставлены как есть.")
        lag, gain = 0, 1.0
    if not 0.1 <= gain <= 10.0:
        print(f"⚠️ Подозрительное отношение громкости {gain:.3f}: громкость вокала не меняется.")
        gain = 1.0

    voc_aligned = np.zeros_like(voc)
    if lag >= 0:
        end = max(0, n - lag)
        voc_aligned[lag:lag + end] = voc[:end]
    else:
        end = max(0, n + lag)
        voc_aligned[:end] = voc[-lag:-lag + end]
    mix = edited + gain * voc_aligned
    peak = float(np.abs(mix).max()) if mix.size else 0.0
    if peak > 0.99:
        mix = mix * (0.99 / peak)
    info = {"lag_samples": lag, "lag_ms": round(lag / sr * 1000, 2), "gain": round(gain, 4),
            "correlation": round(quality, 4), "peak_scaled": bool(peak > 0.99)}
    return mix.astype(np.float32), info
ACE_FILE_EOF
cat > variants.json <<'ACE_FILE_EOF'
{
  "REPAINTING_START": 2.0,
  "REPAINTING_END": 22.0,
  "SEED": -1,
  "VARIANTS": [
    {
      "name": "soft",
      "caption": "Smooth, seamless transition with a gentle, soft-edged feel. Preserve the original melody, harmony, rhythm, and instrumentation as closely as possible. Only soften the edges and smooth out any harsh transitions.",
      "mode": "balanced",
      "strength": 0.9
    },
    {
      "name": "piano",
      "caption": "The same groove carried by a gentle piano arpeggio with soft dynamics and warm sustain, calm and intimate, with light bass underneath. Keep the tempo, key and groove of the rest of the track so the section connects smoothly.",
      "mode": "balanced",
      "strength": 0.5
    },
    {
      "name": "synth",
      "caption": "The same groove carried by dreamy analog synth pads with a soft lead line and a slow filter sweep, atmospheric and spacious, with a deep smooth bassline. Keep the tempo, key and groove of the rest of the track.",
      "mode": "balanced",
      "strength": 0.5
    },
    {
      "name": "strings",
      "caption": "The same groove carried by a lush string ensemble with a slow cinematic swell, emotional and wide, with a subtle low-end pulse. Keep the tempo, key and groove of the rest of the track.",
      "mode": "conservative"
    },
    {
      "name": "guitar",
      "caption": "The same groove led by a warm electric guitar riff with light overdrive and tasteful fills, rhythmic and tight, with punchy drums and driving bassline underneath. Keep the tempo, key and groove of the rest of the track.",
      "mode": "balanced",
      "strength": 0.6
    },
    {
      "name": "drums_power",
      "caption": "The full band hits harder: punchy drum break with a tight kick and crisp hats, driving bassline, and the same melodic theme carried by bright synth stabs. Keep the tempo, key and groove of the rest of the track.",
      "mode": "balanced",
      "strength": 0.4
    }
  ]
}
ACE_FILE_EOF
cat > run.sh <<'ACE_FILE_EOF'
#!/bin/bash
# Track pipeline entry point: run.sh <track file>
# Only GPU1 is used (PIPELINE_GPU can override).
set -euo pipefail
export CUDA_VISIBLE_DEVICES="${PIPELINE_GPU:-__DEFAULT_GPU__}"
# A track filename may contain spaces. When the caller does not quote the path,
# the shell splits it into several arguments — join them back into one path.
# If --variants is passed explicitly, forward arguments unchanged instead.
PY=/workspace/acestep/ACE-Step-1.5/.venv/bin/python
PIPELINE=/workspace/acestep/code/pipeline.py
case "$*" in
  *--variants*) exec "$PY" "$PIPELINE" "$@" ;;
  *)            exec "$PY" "$PIPELINE" "$*" ;;
esac
ACE_FILE_EOF
sed -i "s/__DEFAULT_GPU__/$DEFAULT_GPU/" "$CODE/pipeline.py" "$CODE/run.sh"
chmod +x "$CODE/run.sh"

# --- 8/9. Verification -------------------------------------------------------
step "8/9" "Verification"
python3 -c "import json, py_compile; [py_compile.compile('$CODE/' + n, doraise=True) for n in ('runner.py', 'pipeline.py', 'mix_back.py')]; json.load(open('$CODE/variants.json')); print('code syntax ok')"
CUDA_VISIBLE_DEVICES=$DEFAULT_GPU "$VENV_PY" -c "import torch; x = torch.randn(512, 512, device='cuda'); print('gpu ok:', torch.cuda.get_device_name(0), '| tensor sum:', float((x @ x).sum()))"

# --- 9/9. Optional end-to-end self-test ---------------------------------------
step "9/9" "Self-test"
if [ "${SELFTEST:-0}" = "1" ]; then
    ffmpeg -y -loglevel error \
        -f lavfi -i "sine=frequency=220:duration=40" -f lavfi -i "sine=frequency=330:duration=40" \
        -filter_complex "[0:a][1:a]join=inputs=2:channel_layout=stereo" "$BASE/in/_selftest.wav"
    "$CODE/run.sh" "$BASE/in/_selftest.wav" 2>&1 | tail -15
else
    echo "Skipped (run with SELFTEST=1 to process a generated test track end-to-end, ~3 min)."
fi

# --- Done ---------------------------------------------------------------------
cat <<'USAGE_EOF'

===============================================================================
 INSTALL COMPLETE. Usage from your Windows machine (cmd):
===============================================================================
 1) Upload a track:
    scp -P <SSH_PORT> "C:\path\to\track.mp3" root@<SERVER_IP>:/workspace/acestep/in/

 2) Process it (uses GPU1 on multi-GPU servers):
    ssh -p <SSH_PORT> root@<SERVER_IP> "/workspace/acestep/code/run.sh /workspace/acestep/in/track.mp3"
    -> prints the result folder: /workspace/acestep/out/<stamp>/ with
       final_mix_*.wav per variant + vocals.wav + no_vocals.wav

 3) Download results (create the folder first, NO trailing backslash before the quote):
    mkdir "C:\Users\User\Music\acestep_results"
    scp -P <SSH_PORT> "root@<SERVER_IP>:/workspace/acestep/out/<stamp>/final_mix_*.wav" "C:\Users\User\Music\acestep_results"

 Edit styles / section: /workspace/acestep/code/variants.json
 NOTE: without a volume, /workspace does NOT survive instance recycle/destroy —
       download results promptly (weights re-install with this same script).
===============================================================================
USAGE_EOF
echo "setup finished OK"
