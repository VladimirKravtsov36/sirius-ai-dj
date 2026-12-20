import gc, json, os, re, shutil, sys, time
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
        print(f"[ACE-Step] Загрузка модели {job['model_name']}...", flush=True)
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
            raise RuntimeError(f"Модель не инициализировалась: {status}")

        total = len(job["jobs"])
        for number, item in enumerate(job["jobs"], start=1):
            name = re.sub(r"[^A-Za-z0-9_-]+", "_", item["name"]).strip("_") or f"variant_{number}"
            print(f"\n[ACE-Step] Вариант {number}/{total}: {name} | участок {item['repainting_start']}-{item['repainting_end']} с"
                  f" | mode={item['repaint_mode']}, strength={item['repaint_strength']}", flush=True)
            print(f"[ACE-Step] Промпт: {item['caption']}", flush=True)
            t_item = time.time()
            cover = item["cover"] is not None
            vocal = item["joint"] or item["target"]=="vocals"
            params = GenerationParams(
                task_type="cover" if cover else "repaint",
                audio_cover_strength=item["cover"] if cover else 1.0,
                reference_audio=item["reference"],
                instruction="Generate audio semantic tokens based on the given conditions:" if cover else "Fill the audio semantic mask based on the given conditions:",
                src_audio=item["src_audio"],
                caption=item["caption"],
                lyrics=item["lyrics"],
                instrumental=not vocal,
                vocal_language=item["lang"] if vocal else "unknown",
                bpm=105 if cover else None,
                keyscale="",
                timesignature="",
                duration=-1.0,
                repainting_start=0.0 if cover else item["repainting_start"],
                repainting_end=-1.0 if cover else item["repainting_end"],
                chunk_mask_mode="explicit",
                repaint_mode=item["repaint_mode"],
                repaint_strength=item["repaint_strength"],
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
            config = GenerationConfig(batch_size=1, use_random_seed=item["seed"] < 0, seeds=[item["seed"]], audio_format="wav")
            result = generate_music(dit_handler=handler, llm_handler=None, params=params, config=config, save_dir=output_dir)
            if not result.success:
                raise RuntimeError(f"Вариант {name}: {result.error or result.status_message}")
            audio = result.audios[0]
            clean = os.path.join(output_dir, f"backing_edited_{name}_{stamp}.wav")
            if audio.get("path") and os.path.exists(audio["path"]):
                os.replace(audio["path"], clean)
            else:
                raise RuntimeError("Missing generated WAV")
            manifest["outputs"].append({
                "name": name,
                "cover": item["cover"], "path": clean, "target": item["target"],
                "caption": item["caption"],
                "repainting_start": item["repainting_start"],
                "repainting_end": item["repainting_end"],
                "repaint_mode": item["repaint_mode"],
                "repaint_strength": item["repaint_strength"],
                "seed": (audio.get("params") or {}).get("seed"),
                "seconds": round(time.time() - t_item, 1),
            })
            with open(manifest_path, "w") as stream:
                json.dump(manifest,stream)
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        manifest["success"] = True
        print(f"\n[ACE-Step] Готово вариантов: {len(manifest['outputs'])}", flush=True)
    except Exception as exc:
        manifest["error"] = str(exc)
        print(f"[ACE-Step] ОШИБКА: {exc}", file=sys.stderr, flush=True)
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
