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
    http -f http://127.0.0.1:18001/health | "$python" -c '
import json, sys
d = json.load(sys.stdin)["data"]
sys.exit(0 if d.get("models_initialized") is True and d.get("loaded_model") == "acestep-v15-xl-sft" else 1)
' 2>/dev/null
}

ravix_ready() {
    [[ $(http -o /dev/null -w '%{http_code}' "$url/chats") == 401 ]] &&
        http -f -o /dev/null "$url/ravix.js"
}

status() {
    local rc=0
    if ace_ready; then echo 'ACE-Step XL SFT ready on 127.0.0.1:18001'
    else echo 'ACE-Step XL SFT not ready'; rc=1; fi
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
    if ! ace_ready; then
        cp "$ace" "$root/ace.sh"
        echo "$ace_sha  $root/ace.sh" | sha256sum -c -
        unset ACE_VOLUME
        bash "$root/ace.sh" start 8>&-
        echo 'Waiting for XL SFT to load...'
        for ((i=0; i<300; i++)); do
            ace_ready && break
            tmux has-session -t '=ace-team' 2>/dev/null || fail 'ACE-Step exited. See /opt/ace-team/api.log'
            sleep 2
        done
        ace_ready || fail 'ACE-Step timeout. See /opt/ace-team/api.log'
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
    start|prepare) ;;
    *) fail 'Usage: bash start.sh [start|prepare|status]' ;;
esac
[[ $EUID == 0 && $(uname -m) == x86_64 ]] || fail 'Run as root on an x86_64 Pod'
mountpoint -q /workspace || fail 'Mount the existing Global Volume at /workspace'
[[ -s $ace && -s $bundle/release.sha256 && -d $data/sessions ]] ||
    fail 'Check the volume. Expected ace-team, ravix-team and ravix/sessions in /workspace'
mkdir -p "$root"
exec 8>"$root/deploy.lock"
flock -n 8 || fail 'Another deployment is running'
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
