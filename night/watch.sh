#!/bin/bash
set -eu
cd /workspace/ai-dj
exec flock -n night/watch.lock python3 -u sirius-ai-dj/night/supervise.py
