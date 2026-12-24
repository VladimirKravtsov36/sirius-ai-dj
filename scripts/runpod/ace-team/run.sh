#!/usr/bin/env bash
# Run with bash. Requires a trusted team volume, Linux x86_64 and NVIDIA.
set -euo pipefail
umask 077
root=/opt/ace-team
volume=${ACE_VOLUME:-/workspace/ace-team/v1}
mkdir -p "$root"
cd "$root"
exec 9>.deploy.lock
flock -n 9 || { echo "Another deployment is running"; exit 1; }
case "${1:-start}" in
  stop) tmux kill-session -t '=ace-team'; exit ;;
  log) exec tail -n 40 -F api.log 9>&- ;;
  status) curl -fsS http://127.0.0.1:18001/health; echo; exit ;;
  start|prepare) ;;
  *) echo "Use start | prepare | status | log | stop"; exit 2 ;;
esac
if [[ ${1:-start} == start ]] && tmux has-session -t '=ace-team' 2>/dev/null; then echo 'ACE-Step already started'; exit; fi
if [[ ${1:-start} == prepare && -f .ready-v1 ]]; then exit 0; fi
for bin in tmux ffmpeg openssl python3 zstd nvidia-smi; do command -v "$bin" >/dev/null || { echo "Missing $bin"; exit 1; }; done
nvidia-smi --query-gpu=name,memory.free --format=csv
restore() {
  local name=$1 hash=$2
  echo "Restoring $name from $volume" >&2
  python3 - "$volume" "$name" "$hash" <<'PY'
from concurrent.futures import ThreadPoolExecutor
from collections import deque
import hashlib, pathlib, sys, tempfile, shutil
base, name, expected = sys.argv[1:]
base = pathlib.Path(base)
manifest = (base / (name+'.sha256')).read_bytes()
if hashlib.sha256(manifest).hexdigest() != expected:
    sys.exit('Manifest mismatch: '+name)
def verify(row):
    digest, part = row.split()
    h = hashlib.sha256()
    tmp = tempfile.TemporaryFile(dir='.')
    with (base / part).open('rb') as src:
        while data := src.read(8*1024**2):
            h.update(data)
            tmp.write(data)
        if h.hexdigest() != digest:
            sys.exit('Invalid chunk: '+part)
        tmp.seek(0)
        return tmp
rows = iter(manifest.decode().splitlines())
with ThreadPoolExecutor(4) as pool:
    pending = deque(pool.submit(verify, row) for _, row in zip(range(4), rows))
    while pending:
        with pending.popleft().result() as tmp:
            shutil.copyfileobj(tmp, sys.stdout.buffer, 1024**2)
        print(f'{name}: chunk restored', file=sys.stderr)
        row = next(rows, None)
        if row:
            pending.append(pool.submit(verify, row))
PY
}
if [[ ! -f .ready-v1 ]]; then
  if [[ -e app || -e python ]]; then echo "Existing installation in $root, refusing to overwrite"; exit 1; fi
  [[ $(df -Pk . | awk 'END{print $4}') -gt 45000000 ]] || { echo 'Need 46 GB free on /opt'; exit 1; }
  mkdir -p .stage
  restore env 95edfaa75b2bee1b34249f5bff4f86e6aa574ce9372a5bb53b5499a9889fd2e3 | zstd -dc | tar -xpf - -C .stage
  restore weights ae2f2ab0cce0727e5abdce7ea32a238f439c3c0dffa3add6cd2231927211c50e | tar -xpf - -C .stage
  mv .stage/{python,app} .
  touch .ready-v1
fi
if [[ ${1:-start} == prepare ]]; then exit 0; fi
if [[ ! -s key ]]; then openssl rand -hex 32 >key; fi
chmod 600 key
cat > serve.sh <<'SH'
set -eu
umask 077
cd /opt/ace-team/app
export CUDA_VISIBLE_DEVICES=0 ACESTEP_DEVICE=cuda ACESTEP_CONFIG_PATH=acestep-v15-xl-sft
export ACESTEP_NO_INIT=false ACESTEP_INIT_LLM=false ACESTEP_USE_FLASH_ATTENTION=false
export ACESTEP_ON_DEMAND_MODEL_LOAD=false HF_HUB_OFFLINE=1
ACESTEP_API_KEY=$(cat ../key)
export ACESTEP_API_KEY
: "${ACESTEP_API_KEY:?Missing API key}"
exec .venv/bin/acestep-api --host 127.0.0.1 --port 18001 >> ../api.log 2>&1
SH
tmux new-session -d -s ace-team 'bash /opt/ace-team/serve.sh' 9>&-
echo 'Starting ACE-Step on 127.0.0.1:18001. Check status and log.'
