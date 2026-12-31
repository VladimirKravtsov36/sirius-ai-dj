#!/usr/bin/env bash
# Clean Ubuntu 24.04 host. "volume" uses the existing team assets for ACE only.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
mode=${1:-clean}
case "$mode" in clean|volume|ace) ;; *) echo 'Usage: install.sh [clean|volume|ace]' >&2; exit 2 ;; esac
[[ $EUID == 0 && $(uname -sm) == 'Linux x86_64' ]] || { echo 'Run as root on Ubuntu 24.04 x86_64'; exit 1; }
nvidia-smi --query-gpu=name,memory.free,driver_version --format=csv
apt-get update
packages=(ca-certificates git curl ffmpeg libsndfile1 python3-venv tmux openssl build-essential zstd)
if [[ $mode != ace ]]; then packages+=(nodejs npm); fi
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${packages[@]}"

/usr/bin/python3 -m venv /opt/ravix-tools
/opt/ravix-tools/bin/python -m pip install uv
uv=/opt/ravix-tools/bin/uv
if [[ $mode != ace ]]; then
    /usr/bin/python3 -m venv .venv
    "$uv" pip install --python .venv/bin/python -r requirements.txt -r requirements-whisper.txt
    .venv/bin/python -c 'import ravix.main, ravix.catalog'
    .venv/bin/python -m scripts.runpod.prepare_whisper
    npm ci --no-audit --no-fund
    VITE_API_URL='' npm run build
fi
if [[ $mode == volume ]]; then
    exec bash scripts/runpod/start.sh turbo
fi

home=/opt/ace-team
src=/opt/ace-xl-turbo
rev=2e59c9d00d62c86ddb3d3b779203a20663f001f7
mkdir -p "$src" "$home"
exec 9>"$src/install.lock"
flock -n 9 || { echo 'Another installation is running'; exit 1; }
if tmux has-session -t '=ravix-turbo' 2>/dev/null; then
    echo 'Turbo already running. Stop it before reinstalling.' >&2
    exit 1
fi
if [[ ! -d $src/.git ]]; then git init "$src"; fi
if ! git -C "$src" rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C "$src" fetch --depth 1 https://github.com/ACE-Music/ACE-Step-1.5.git "$rev"
    git -C "$src" checkout --detach "$rev"
fi
[[ $(git -C "$src" rev-parse HEAD) == "$rev" ]] || { echo "Unexpected ACE-Step version in $src"; exit 1; }
(
    cd "$src"
    "$uv" sync --frozen --no-dev --python /usr/bin/python3
    CUDA_VISIBLE_DEVICES=0 .venv/bin/python - <<'PY'
import torch
from huggingface_hub import snapshot_download
print(torch.cuda.get_device_name(0), torch.ones(1, device="cuda"))
snapshot_download("ACE-Music/Ace-Step1.5", revision="19671f406d603126926c1b7e2adc169acbcade22",
                  local_dir="checkpoints")
snapshot_download("ACE-Music/acestep-v15-xl-turbo", revision="d4a0b288b83ebb7e25a8c0b32c573c22e134e8ee",
                  local_dir="checkpoints/acestep-v15-xl-turbo")
PY
    cp acestep/models/xl_turbo/{configuration_acestep_v15,modeling_acestep_v15_xl_turbo}.py checkpoints/acestep-v15-xl-turbo/
)
if [[ ! -s $home/key ]]; then openssl rand -hex 32 > "$home/key"; fi
chmod 600 "$home/key"
exec 9>&-
exec bash scripts/runpod/turbo.sh
