#!/usr/bin/env bash
# Ubuntu 24.04 x86_64, trusted Global Volume. Only /opt holds runtime credentials.
set -euo pipefail
set +x
umask 077
bundle=/workspace/ravix-team
root=/opt/ravix-team
data=/workspace/ravix
ace=/workspace/ace-team/run.sh
ace_sha=16fd4c78c89889c8aaa7e6ebfc52d9d9b8022b007e243c969c5d6f43ef1114b7
url=http://127.0.0.1:8011
python=/usr/bin/python3
mode=${1:-start}

fail() { echo "RAVIX: $*" >&2; exit 1; }
http() { curl --noproxy '*' -s --max-time 4 "$@"; }

ace_ready() {
    http -f http://127.0.0.1:18002/health | "$python" -c '
import json, sys
d = json.load(sys.stdin)["data"]
sys.exit(0 if d.get("models_initialized") is True and d.get("loaded_model") == "acestep-v15-xl-turbo" else 1)
' 2>/dev/null
}

ravix_ready() {
    [[ $(http -o /dev/null -w '%{http_code}' "$url/chats") == 401 ]] &&
        http -f -o /dev/null "$url/ravix.js"
}

status() {
    local rc=0
    if ace_ready; then echo 'ACE-Step XL Turbo ready on 127.0.0.1:18002'
    else echo 'ACE-Step XL Turbo not ready'; rc=1; fi
    if ravix_ready; then echo "RAVIX ready on $url"
    else echo 'RAVIX not ready'; rc=1; fi
    return "$rc"
}

system_requirements() {
    local missing=() bin
    for bin in ffmpeg tmux zstd curl openssl; do
        command -v "$bin" >/dev/null || missing+=("$bin")
    done
    "$python" -m ensurepip --version >/dev/null 2>&1 || missing+=(python3-venv)
    if (( ${#missing[@]} )); then
        apt-get update
        DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${missing[@]}"
    fi
    "$python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' ||
        fail 'Expected Ubuntu 24.04 with system Python 3.12'
    nvidia-smi --query-gpu=name --format=csv,noheader
}

read_credentials() {
    local name
    for name in RAVIX_PASSWORD OPENROUTER_API_KEY YANDEX_MUSIC_TOKEN; do
        if [[ -z ${!name:-} ]]; then
            [[ -t 0 ]] || fail "Set $name in RunPod Secrets or run in an interactive terminal"
            read -rsp "$name: " "$name"
            echo
        fi
        [[ ${!name} =~ [^[:space:]] && ${!name} != *'{{'* ]] || fail "Invalid or missing $name"
        export -n "$name"
    done
}

prepare_app() {
    local digest archive
    digest=$(cat "$bundle/release.sha256")
    [[ $digest =~ ^[0-9a-f]{64}$ ]] || fail 'Invalid release manifest'
    app=$root/$digest
    if [[ ! -f $app/.ready ]]; then
        mkdir -p "$app"
        archive=$app/bundle.tar.gz
        cp "$bundle/$digest.tar.gz" "$archive"
        echo "$digest  $archive" | sha256sum -c -
        tar -xzf "$archive" -C "$app"
        "$python" -m venv "$app/venv"
        (
            cd "$app"
            venv/bin/python -m pip install -q --no-index --find-links=wheels \
                -r requirements-agent.txt -r requirements-yandex-music.txt
            venv/bin/python -m pip check
            venv/bin/python -c 'import uvicorn, server.ravix'
        )
        touch "$app/.ready"
    fi
    echo "RAVIX build $(cat "$app/REVISION")"
}

start_ace() {
    local home=/opt/ace-team name=acestep-v15-xl-turbo runtime=$root/turbo weights
    if ! ace_ready; then
        if http -o /dev/null http://127.0.0.1:18002/health || tmux has-session -t '=ravix-turbo' 2>/dev/null; then
            fail 'Check service on port 18002 and /opt/ravix-team/turbo.log'
        fi
        cp "$ace" "$root/ace.sh"
        echo "$ace_sha  $root/ace.sh" | sha256sum -c -
        unset ACE_VOLUME
        bash "$root/ace.sh" prepare 8>&-
        if [[ ! -s $home/key ]]; then openssl rand -hex 32 > "$home/key"; fi
        chmod 600 "$home/key"

        # Reuse the verified ACE runtime, but keep Turbo's code, cache and API separate.
        mkdir -p "$runtime/checkpoints"
        [[ -d $runtime/acestep ]] || cp -r "$home/app/acestep" "$runtime/"
        for part in vae Qwen3-Embedding-0.6B acestep-v15-turbo; do
            [[ -e $runtime/checkpoints/$part ]] || ln -s "$home/app/checkpoints/$part" "$runtime/checkpoints/$part"
        done
        weights=$runtime/checkpoints/$name
        if [[ ! -d $weights && $(df -Pk /dev/shm | awk 'END{ print $4 }') -gt 22000000 ]]; then
            mkdir -p /dev/shm/ravix-xl-turbo
            ln -sfn /dev/shm/ravix-xl-turbo "$weights"
        fi
        mkdir -p "$weights"
        while read -r hash file; do
            if ! echo "$hash  $weights/$file" | sha256sum --status -c - 2>/dev/null; then
                cp "$bundle/$name/$file" "$weights/$file.part"
                echo "$hash  $weights/$file.part" | sha256sum -c -
                mv "$weights/$file.part" "$weights/$file"
            fi
        done <<'WEIGHTS'
e3665376d46477cbd3e76203cd4e241f11a6a6bb5f88464c49f3c6aae51a918b  config.json
0a0c7e153a7bb6f6061b155739e9502cf83977bb959186d4df688595302a9474  model.safetensors.index.json
a778e9dd942f5e8b2c09c55370782d318834432b03dabbcdf70e6ed49ad6358b  silence_latent.pt
e54a8413c981797312f53d512dec9944023d03f42f0740cbe86f62582cc27bdc  model-00001-of-00004.safetensors
b45f788b6dc9f15957cfa3d9b403f25f3f64c5211ecaf18dda45b67ea6470664  model-00002-of-00004.safetensors
a4f6bd572eab79cf5f3e4678796f904c6d6c33680a3e6ed09034d6de7cabea4d  model-00003-of-00004.safetensors
a868b05493c73808408f58b33a903371bb2846b53c8b19bd7476991bc8837259  model-00004-of-00004.safetensors
WEIGHTS
        cp "$runtime/acestep/models/xl_turbo/"{configuration_acestep_v15,modeling_acestep_v15_xl_turbo}.py "$weights/"
        cat > "$root/serve-turbo.sh" <<'TURBO'
set -eu
umask 077
export CUDA_VISIBLE_DEVICES=0 ACESTEP_DEVICE=cuda ACESTEP_CONFIG_PATH=acestep-v15-xl-turbo
export ACESTEP_NO_INIT=false ACESTEP_INIT_LLM=false ACESTEP_USE_FLASH_ATTENTION=false
export ACESTEP_ON_DEMAND_MODEL_LOAD=false HF_HUB_OFFLINE=1 ACESTEP_API_KEY="$(cat /opt/ace-team/key)"
export ACESTEP_OFFLOAD_TO_CPU=true ACESTEP_OFFLOAD_DIT_TO_CPU=true
export ACESTEP_CHECKPOINTS_DIR="$PWD/checkpoints" PYTHONPATH="$PWD" ACESTEP_TMPDIR=/tmp
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True OMP_NUM_THREADS=6
exec /opt/ace-team/app/.venv/bin/python -u -m acestep.api_server --host 127.0.0.1 --port 18002
TURBO
        tmux new-session -d -s ravix-turbo -c "$runtime" "exec bash $root/serve-turbo.sh >>$root/turbo.log 2>&1" 8>&-
        echo 'Waiting for XL Turbo to load...'
        for ((i=0; i<300; i++)); do
            ace_ready && break
            tmux has-session -t '=ravix-turbo' 2>/dev/null || fail 'XL Turbo exited. See /opt/ravix-team/turbo.log'
            sleep 2
        done
        ace_ready || fail 'XL Turbo timeout. See /opt/ravix-team/turbo.log'
    fi
    [[ -s /opt/ace-team/key ]] || fail 'Missing ACE-Step API key'
}

start_ravix() {
    # tmux may predate this SSH session. Keep secrets out of its command line.
    local runner
    runner=$(mktemp "$root/serve.XXXXXXXX")
    {
        printf 'set -eu\numask 077\nrm -- "$0"\n'
        printf 'export RAVIX_PASSWORD=%q OPENROUTER_API_KEY=%q YANDEX_MUSIC_TOKEN=%q\n' \
            "$RAVIX_PASSWORD" "$OPENROUTER_API_KEY" "$YANDEX_MUSIC_TOKEN"
        printf 'export RAVIX_DATA=%q ACESTEP_TMPDIR=/tmp\n' "$data"
        cat <<'RUN'
export ACESTEP_API_KEY="$(cat /opt/ace-team/key)"
exec venv/bin/python -m uvicorn server.ravix:configured_app --factory \
    --host 127.0.0.1 --port 8011 --workers 1 --no-access-log
RUN
    } > "$runner"
    mv "$runner" "$root/serve.sh"
    tmux new-session -d -s ravix -c "$app" "exec bash $root/serve.sh >>$root/server.log 2>&1" 8>&-
    for ((i=0; i<90; i++)); do
        ravix_ready && return
        tmux has-session -t '=ravix' 2>/dev/null || break
        sleep 2
    done
    fail "RAVIX not ready. See $root/server.log"
}

case "$mode" in
    status) status; exit ;;
    start|prepare|turbo) ;;
    *) fail 'Usage: bash start.sh [start|prepare|turbo|status]' ;;
esac
[[ $EUID == 0 && $(uname -m) == x86_64 ]] || fail 'Run as root on an x86_64 Pod'
mountpoint -q /workspace || fail 'Mount the existing Global Volume at /workspace'
[[ -s $ace && -s $bundle/release.sha256 && -d $data/sessions ]] ||
    fail 'Check the volume. Expected ace-team, ravix-team and ravix/sessions in /workspace'
mkdir -p "$root"
exec 8>"$root/deploy.lock"
flock -n 8 || fail 'Another deployment is running'
if [[ $mode == turbo ]]; then
    system_requirements
    start_ace
    exit
fi
if [[ $mode == start ]]; then
    if ravix_ready; then
        echo 'Existing RAVIX detected. Keeping it running.'
        if ! ace_ready; then
            [[ -s /opt/ace-team/key ]] || fail 'ACE-Step key missing. Restart both services together.'
            start_ace
        fi
        status
        exit
    fi
    if tmux has-session -t '=ravix' 2>/dev/null || http -o /dev/null "$url/"; then
        fail 'Check existing ravix session or port 8011 before starting'
    fi
    read_credentials
fi
system_requirements
prepare_app
if [[ $mode == prepare ]]; then exit; fi
start_ace
start_ravix
status
