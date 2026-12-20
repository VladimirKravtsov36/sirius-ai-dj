#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
rev=2e59c9d00d62c86ddb3d3b779203a20663f001f7
if [[ ! -d ACE-Step-1.5 ]]; then
    git init ACE-Step-1.5
    git -C ACE-Step-1.5 fetch --depth 1 https://github.com/ACE-Music/ACE-Step-1.5.git "$rev"
    git -C ACE-Step-1.5 checkout --detach FETCH_HEAD
fi
cd ACE-Step-1.5
[[ $(git rev-parse HEAD) == "$rev" ]] || { echo "Unexpected ACE-Step version"; exit 1; }
export UV_CACHE_DIR=/dev/shm/aidj-uv HF_HOME=/dev/shm/aidj-hf UV_LINK_MODE=copy
mkdir -p /dev/shm/aidj-models
if [[ ! -e checkpoints && ! -L checkpoints ]]; then ln -s /dev/shm/aidj-models checkpoints; fi
uv sync --frozen --python 3.11 --inexact
uv pip install --no-upgrade demucs==4.1.0 praat-parselmouth
.venv/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('ACE-Step/Ace-Step1.5',local_dir='checkpoints')"
