"""Run one Colab repaint experiment on a CUDA host."""
import argparse
import json
import soundfile as sf
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument("source", type=Path)
parser.add_argument("--variant", type=int, default=1)
parser.add_argument("--work", type=Path, default=Path("runs") / time.strftime("%Y%m%d-%H%M%S"))
parser.add_argument("--recipe", choices=["scratch", "vocals", "joint", "stems", "balanced", "genres", "psychosocial", "full"], default="scratch")
parser.add_argument("--lyrics", type=Path)
parser.add_argument("--russian", type=Path)
parser.add_argument("--reference", type=Path)
args = parser.parse_args()
required = {"joint":["lyrics"], "stems":["lyrics"], "vocals":["lyrics"], "full":["lyrics","russian"], "psychosocial":["reference"]}
for key in required.get(args.recipe, []):
    path = getattr(args, key)
    if not path or not path.is_file():
        parser.error(f"--{key} required for {args.recipe}")
    setattr(args, key, path.resolve())
if args.recipe == "full" and args.variant:
    parser.error("full requires all stages, use --variant 0")
WORK = args.work.resolve()
WORK.mkdir(parents=True, exist_ok=False)
PROJECT_ROOT = str(HERE.parent / "ACE-Step-1.5")
SRC_AUDIO = str(args.source.resolve(strict=True))
SEP_DIR = str(HERE.parent / "separated")
OUT_DIR = str(WORK)
MODEL_NAME = "acestep-v15-turbo"
INFERENCE_STEPS, GUIDANCE_SCALE, SHIFT = 8, 1.0, 3.0
VENV_PYTHON = sys.executable

def sh(cmd):
    subprocess.run(cmd, check=True)

def step(name):
    path = HERE / (name + ".py")
    exec(compile(path.read_text(), str(path), "exec"), globals())


def generate():
    global VARIANTS, OUT_DIR
    OUT_DIR = str(Path(OUT_DIR).resolve())
    if args.variant:
        if not 1 <= args.variant <= len(VARIANTS):
            parser.error("Unknown variant")
        VARIANTS = [VARIANTS[args.variant - 1]]
    step("generate")

os.chdir(WORK)
print(WORK, flush=True)
if args.recipe == "joint":
    original = WORK / "joint.wav"
    sh(["ffmpeg","-loglevel","error","-i",SRC_AUDIO,"-t","70","-ar","44100","-ac","2",str(original)])
elif args.recipe != "balanced":
    step("separate")

if args.recipe in ("scratch","vocals"):
    step("experiments")
    if args.recipe == "vocals":
        step("vocals")
    generate()
    step("mix")
else:
    step(args.recipe)
