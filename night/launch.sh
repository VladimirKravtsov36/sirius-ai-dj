#!/bin/bash
set -eu
cd /workspace/ai-dj
export PYTHONPATH=$PWD/ACE-Step-1.5 HF_HOME=/dev/shm/aidj-hf OMP_NUM_THREADS=6
cd ACE-Step-1.5
exec flock -n ../night/lock .venv/bin/python -u ../sirius-ai-dj/night/worker.py
