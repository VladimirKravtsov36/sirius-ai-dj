#!/bin/bash
# Bounded recovery after an unexpected worker exit. Never interrupt a running worker.
set -eu
cd /workspace/ai-dj
attempts=0
end=$((SECONDS+8*3600))
while (( SECONDS < end )); do
    if ! tmux has-session -t '=djnight' 2>/dev/null; then
        if python3 -c 'import json; r=json.load(open("night/metrics.json")); exit(0 if len(r)==len(json.load(open("sirius-ai-dj/night/plan.json"))) and all(j["ok"] for j in r) else 1)'; then
            echo "All jobs passed"
            exit 0
        fi
        if (( attempts >= 2 )); then exit 1; fi
        attempts=$((attempts+1))
        echo "Retry $attempts"
        tmux new-session -d -s djnight 'bash sirius-ai-dj/night/launch.sh >>night/gpu.log 2>&1'
    fi
    sleep 60
done
