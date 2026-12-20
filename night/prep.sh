#!/bin/bash
set -eu
cd /workspace/ai-dj
export PATH="$PWD/ACE-Step-1.5/.venv/bin:$PATH"
mkdir -p night/{web,work,state}
for t in max link du psy wait; do
    f=(night-input/"$t".*)
    if ! test -s night/work/$t.wav; then
        ffmpeg -nostdin -loglevel error -y -i "${f[0]}" -ar 44100 -ac 2 -c:a pcm_f32le night/work/$t.tmp.wav
        mv night/work/$t.tmp.wav night/work/$t.wav
    fi
    ffmpeg -nostdin -loglevel error -y -i night/work/$t.wav -b:a 192k night/web/$t.mp3
    if ! test -f night/work/$t.done; then
        python -m demucs --float32 --clip-mode clamp --two-stems=vocals -n htdemucs -o night/work night/work/$t.wav
        touch night/work/$t.done
    fi
done
for t in du psy max link wait; do
    if ! test -f night/work/$t.six; then
        python -m demucs --float32 --clip-mode clamp -n htdemucs_6s -o night/work night/work/$t.wav
        touch night/work/$t.six
    fi
done
