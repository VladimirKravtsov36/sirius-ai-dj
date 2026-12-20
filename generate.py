# 8.2. Перегенерация целевых дорожек с общим seed
import json
assert 0 <= START < END <= sf.info(original).duration
REPAINTING_START,REPAINTING_END=START,END
if not VARIANTS:
    raise RuntimeError("В шаге 8 список VARIANTS пуст.")

jobs = []
for number, variant in enumerate(VARIANTS, start=1):
    if not str(variant.get("caption", "")).strip():
        raise ValueError(f"В варианте №{number} не задан caption.")
    if len(variant["caption"]) > 512:
        raise ValueError(f"В варианте №{number} промпт длиннее 512 символов.")
    mode = variant.get("mode", "balanced")
    if mode not in ("conservative", "balanced", "aggressive"):
        raise ValueError(f"В варианте №{number} неизвестный mode: {mode}.")
    start = float(variant.get("start", REPAINTING_START))
    end = float(variant.get("end", REPAINTING_END))
    if start < 0 or not (end == -1 or end > start):
        raise ValueError(f"В варианте №{number} неверные границы участка: {start}-{end}.")
    jobs.append({
        "name": str(variant.get("name") or f"variant_{number}"),
        "caption": variant["caption"],
        "target": variant["target"],
        "lyrics": variant.get("lyrics",""),
        "src_audio": str(original if args.recipe=="joint" else variant.get("input") or tracks(variant["target"])[0]),
        "joint": args.recipe=="joint",
        "cover": variant.get("cover"),
        "lang": variant.get("lang","en"),
        "reference": str(ref_audio) if args.recipe=="psychosocial" else None,
        "repainting_start": start,
        "repainting_end": end,
        "repaint_mode": mode,
        "repaint_strength": float(variant.get("strength", 0.5)),
        "seed": int(variant.get("seed", SEED)),
    })

JOB_CONFIG = {
    "jobs": jobs,

    "model_name": MODEL_NAME, "device": "cuda",
    "offload_to_cpu": True, "offload_dit_to_cpu": False, "quantization": None,
    "inference_steps": INFERENCE_STEPS, "guidance_scale": GUIDANCE_SCALE, "shift": SHIFT,
    "repaint_wav_crossfade_sec": 0.05,
    "output_dir": OUT_DIR,
}
JOB_CONFIG_PATH, MANIFEST_PATH = f"{WORK}/repaint_job.json", f"{OUT_DIR}/last_result_{jobs[0]['name']}.json"
with open(JOB_CONFIG_PATH, "w", encoding="utf-8") as f:
    json.dump(JOB_CONFIG, f, ensure_ascii=False, indent=2)

RUNNER_SCRIPT = str(HERE / "ace_runner.py")
print(f"Запущено вариантов: {len(jobs)} | модель {MODEL_NAME}", flush=True)
with open(f"{WORK}/ace.log","w") as logfile:
    proc=subprocess.Popen([VENV_PYTHON, "-u", RUNNER_SCRIPT, JOB_CONFIG_PATH, MANIFEST_PATH], cwd=PROJECT_ROOT, stdout=logfile, stderr=subprocess.STDOUT)
    import time
    last=''
    while proc.poll() is None:
        time.sleep(4)
        lines=Path(f"{WORK}/ace.log").read_text(errors="replace").splitlines()
        progress=next((x for x in reversed(lines) if x.startswith('[ACE-Step] Вариант')),None)
        if progress and progress!=last:
            print(progress,flush=True)
            last=progress
print(Path(f"{WORK}/ace.log").read_text(errors="replace")[-1600:])
if proc.returncode:
    raise RuntimeError(f"Проверьте журнал {WORK}/ace.log")
with open(MANIFEST_PATH, encoding="utf-8") as f:
    manifest = json.load(f)
for item in manifest["outputs"]:
    print(f"Готово: {item['name']} за {item['seconds']} с → {item['path']}")
