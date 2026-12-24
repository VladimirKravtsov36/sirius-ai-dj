#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
[[ -s dist/index.html && -x .venv/bin/python ]] || { echo 'Run install.sh first'; exit 1; }
export ACESTEP_URL=http://127.0.0.1:18002
curl -fsS --max-time 10 "$ACESTEP_URL/health" | .venv/bin/python -c '
import sys, json
d = json.load(sys.stdin)["data"]
if not d.get("models_initialized") or d.get("loaded_model") != "acestep-v15-xl-turbo":
    sys.exit("Start XL Turbo first")'
for name in RAVIX_PASSWORD OPENROUTER_API_KEY YANDEX_MUSIC_TOKEN; do
    if [[ -z ${!name:-} ]]; then
        read -rsp "$name: " "$name"
        echo
    fi
    [[ ${!name} =~ [^[:space:]] ]] || { echo "Missing $name"; exit 1; }
    export "$name"
done
export LLM_PROVIDER=openrouter LLM_MODEL="${LLM_MODEL:-google/gemini-3.8-flash}" LLM_TIMEOUT="${LLM_TIMEOUT:-20}"
export LLM_FALLBACK_MODEL="${LLM_FALLBACK_MODEL-nvidia/nemotron-3.5-super-vl:free}"
export RAVIX_AGENT=llm
export RAVIX_HOST=127.0.0.1 RAVIX_PORT=8011
# CTranslate2 ищет библиотеки CUDA при загрузке модели. Сохраняем системные пути.
for lib in .venv/lib/python*/site-packages/nvidia/{cuda_nvrtc,cublas,cudnn}/lib; do
    if [[ -d "$lib" ]]; then
        export LD_LIBRARY_PATH="$PWD/$lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    fi
done
exec .venv/bin/python -m ravix.main
