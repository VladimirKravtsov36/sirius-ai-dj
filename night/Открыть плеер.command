#!/bin/zsh
cd "${0:A:h}"
url=http://127.0.0.1:18797/
player_ready() {
  curl -fsS --max-time 2 "$url" 2>/dev/null | grep 'SIRIUS / AI DJ' >/dev/null
}
if ! player_ready; then
  export PATH=/Library/Frameworks/Python.framework/Versions/3.12/bin:/opt/homebrew/bin:/usr/local/bin:$PATH
  nohup python3 local_player.py </dev/null >local-player.log 2>&1 &!
  for n in {1..25}; do
    sleep 0.2
    player_ready && break
  done
fi
if player_ready; then
  open "$url"
else
  echo 'Плеер не запустился. Подробности в local-player.log'
  exit 1
fi
