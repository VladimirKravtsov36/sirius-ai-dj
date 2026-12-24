#!/usr/bin/env bash
set -euo pipefail
umask 077
src=/opt/ace-xl-turbo
log=$src/turbo.log
ready() {
    curl --noproxy '*' -fs --max-time 5 http://127.0.0.1:18002/health |
        /usr/bin/python3 -c 'import sys,json
d=json.load(sys.stdin)["data"]
sys.exit(0 if d.get("models_initialized") is True and d.get("loaded_model")=="acestep-v15-xl-turbo" else 1)' 2>/dev/null
}
if [[ ${1:-} == serve ]]; then
    cd "$src"
    exec >>"$log" 2>&1
    export CUDA_VISIBLE_DEVICES=0 ACESTEP_DEVICE=cuda ACESTEP_CONFIG_PATH=acestep-v15-xl-turbo
    export ACESTEP_NO_INIT=false ACESTEP_INIT_LLM=false ACESTEP_USE_FLASH_ATTENTION=false
    export ACESTEP_ON_DEMAND_MODEL_LOAD=false HF_HUB_OFFLINE=1
    export ACESTEP_OFFLOAD_TO_CPU=true ACESTEP_OFFLOAD_DIT_TO_CPU=true
    export ACESTEP_CHECKPOINTS_DIR="$PWD/checkpoints" PYTHONPATH="$PWD" ACESTEP_TMPDIR=/tmp
    export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True OMP_NUM_THREADS=6
    ACESTEP_API_KEY=$(cat /opt/ace-team/key)
    export ACESTEP_API_KEY
    : "${ACESTEP_API_KEY:?Missing API key}"
    exec .venv/bin/python -u -m acestep.api_server --host 127.0.0.1 --port 18002
fi
if ready; then echo 'XL Turbo ready'; exit 0; fi
if ! tmux has-session -t '=ravix-turbo' 2>/dev/null; then
    [[ -x $src/.venv/bin/python && -s /opt/ace-team/key ]] || { echo 'Run install.sh first'; exit 1; }
    tmux new-session -d -s ravix-turbo -c "$src" bash "$(realpath "$0")" serve >>"$log" 2>&1
fi
echo "Waiting for XL Turbo. Log: $log"
for ((i=0; i<300; i++)); do
    if ready; then echo 'XL Turbo ready on 127.0.0.1:18002'; exit 0; fi
    tmux has-session -t '=ravix-turbo' 2>/dev/null || break
    sleep 2
done
echo "XL Turbo not ready. Check $log" >&2
exit 1
