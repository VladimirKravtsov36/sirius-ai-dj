# RAVIX на RunPod

## 1. На ноутбуке (IP и PORT из RunPod Connect)

```bash
ssh -L 8011:127.0.0.1:8011 -p PORT root@IP
```

## 2. На новом поде с Ubuntu 24.04 и томом команды в /workspace

```bash
set -e
nvidia-smi
test -f /workspace/ravix-team/start.sh
apt-get update
apt-get install -y git curl tmux ffmpeg python3-venv nodejs npm
bash /workspace/ravix-team/start.sh turbo
curl -fsS http://127.0.0.1:18002/health | python3 -c 'import json,sys; d=json.load(sys.stdin)["data"]; assert d["models_initialized"] and d["loaded_model"]=="acestep-v15-xl-turbo"'

git clone https://github.com/VladimirKravtsov36/sirius-ai-dj.git /opt/sirius-ai-dj
cd /opt/sirius-ai-dj
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci
VITE_API_URL='' npm run build
```

## 3. Запуск приложения на поде (оставьте SSH открытым)

```bash
cd /opt/sirius-ai-dj
for key in RAVIX_PASSWORD OPENROUTER_API_KEY YANDEX_MUSIC_TOKEN; do
  read -rsp "$key: " "$key"
  echo
  test -n "${!key}" || exit 1
  export "$key"
done
# Gemini через OpenRouter оплачивается по токенам. Пустой LLM_FALLBACK_MODEL отключает резерв.
export LLM_PROVIDER=openrouter LLM_MODEL=google/gemini-3.8-flash LLM_TIMEOUT=20
export LLM_FALLBACK_MODEL=nvidia/nemotron-3.5-super-vl:free
export RAVIX_AGENT=llm RAVIX_DATA=/workspace/ravix
export RAVIX_HOST=127.0.0.1 RAVIX_PORT=8011 ACESTEP_URL=http://127.0.0.1:18002
.venv/bin/python -m ravix.main
```

## 4. В браузере на ноутбуке

[http://127.0.0.1:8011](http://127.0.0.1:8011)
