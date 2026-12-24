#!/usr/bin/env bash
# Run in a clean git archive on a trusted Ubuntu 24.04 Pod.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
[[ -f server/ravix.py && -f requirements-agent.txt ]] || {
    echo 'Only for the legacy codex/ai-dj-cover archive. Use install.sh on main.' >&2
    exit 1
}
mountpoint -q /workspace
[[ -d /workspace/ravix/sessions && -s /workspace/ace-team/run.sh ]]
[[ $(uname -m) == x86_64 && ${1:-} =~ ^[0-9a-f]{40}$ ]]
/usr/bin/python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'
dest=/workspace/ravix-team
mkdir -p "$dest"
/usr/bin/python3 -m venv build
build/bin/python -m pip wheel --disable-pip-version-check -q -w wheels \
    -r requirements-agent.txt -r requirements-yandex-music.txt
build/bin/python -m pip install -q --no-index --find-links=wheels \
    -r requirements-agent.txt -r requirements-yandex-music.txt
build/bin/python -m pip check
build/bin/python -c 'import uvicorn, server.ravix'
printf '%s\n' "$1" > REVISION
tar -czf release.tar.gz REVISION wheels requirements-agent.txt requirements-yandex-music.txt \
    agent/*.py server/{ravix,music,generation,cover_storage}.py audio_prepare.py \
    yandex_music_{download,search}.py web/ravix.{html,js}
digest=$(sha256sum release.tar.gz | cut -d' ' -f1)
cp release.tar.gz "$dest/$digest.tar.gz"
echo "$digest  $dest/$digest.tar.gz" | sha256sum -c -
cp scripts/runpod/start.sh "$dest/start.sh"
cmp scripts/runpod/start.sh "$dest/start.sh"
printf '%s\n' "$digest" > "$dest/release.sha256"
echo "Published $1 to $dest"
