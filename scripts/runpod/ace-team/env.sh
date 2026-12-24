#!/usr/bin/env bash
# Source in a Bash shell on the Pod. Keep the API key out of the shared volume.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    echo 'Use: source /workspace/ace-team/env.sh' >&2
    exit 2
fi
bash /workspace/ace-team/run.sh prepare || return 1
source /opt/ace-team/app/.venv/bin/activate || return 1
export ACESTEP_CHECKPOINTS_DIR=/opt/ace-team/app/checkpoints
export AI_DJ_INPUTS=/workspace/ai-dj/inputs
