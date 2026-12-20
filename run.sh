#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
ace="$here/../ACE-Step-1.5"
export HF_HOME=/dev/shm/aidj-hf PYTHONPATH="$ace"
exec "$ace/.venv/bin/python" -u "$here/run.py" "$@"
