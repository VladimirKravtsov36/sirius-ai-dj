# ACE-Step 1.5 XL SFT на Vast.ai через REST API

Цель — запустить штатный `acestep-api` на одной GPU и получить HTTPS-адрес для клиента Sirius AI DJ. Проверка в конце создаёт 10 секунд инструментальной музыки и скачивает WAV. Gradio и дополнительная 5Hz LM выключены.

Используем [XL SFT](https://huggingface.co/ACE-Music/acestep-v15-xl-sft) и [версию API](https://github.com/ACE-Music/ACE-Step-1.5/blob/2e59c9d00d62c86ddb3d3b779203a20663f001f7/docs/en/API.md) из ревизии, указанной в [setup.sh](setup.sh). Для API создаём отдельный каталог на диске. Так веса не зависят от размера `/dev/shm`, а окружение экспериментов остаётся без изменений. Запускать `setup.sh` для этого сценария не требуется.

## 1. Подготовить сервер

Подойдёт образ Vast.ai с Linux x86_64, драйвером NVIDIA для CUDA 12.8 и установленными инструментами ниже. Для XL желательно от 20 ГБ VRAM. На сервере с двумя RTX 5090 достаточно одной карты. В примере это GPU 0. Проверьте её загрузку и свободное место перед установкой.

Подключитесь по SSH командой из панели Vast.ai. Блоки 1–3 выполняйте в Bash на сервере.

```bash
nvidia-smi
df -h /workspace
for tool in git uv ffmpeg tmux openssl curl cloudflared; do command -v "$tool" || echo "Отсутствует $tool"; done
ss -ltn | grep ':8001 ' || echo 'Порт 8001 свободен'
```

Если 8001 занят, выберите другой свободный порт во всех серверных командах. Порт Jupyter 8080 и пробросы портов Vast.ai менять не нужно. Для варианта с SSH программа `cloudflared` не нужна.

```bash
(
  set -eu
  rev=2e59c9d00d62c86ddb3d3b779203a20663f001f7
  mkdir -p /workspace/ace-xl-api
  cd /workspace/ace-xl-api
  if [ ! -d .git ]; then git init; fi
  if ! git rev-parse --verify HEAD >/dev/null 2>&1; then
    git fetch --depth 1 https://github.com/ACE-Music/ACE-Step-1.5.git "$rev"
    git checkout --detach "$rev"
  fi
  [ "$(git rev-parse HEAD)" = "$rev" ] || { echo 'Проверьте версию ACE-Step'; exit 1; }
  uv sync --frozen --no-dev --python 3.11
  CUDA_VISIBLE_DEVICES=0 .venv/bin/python -c 'import torch; print(torch.cuda.get_device_name(0)); print(torch.ones(1, device="cuda"))'
)
```

Продолжайте после успешного вычисления на CUDA. При первом запуске ACE-Step скачает общие веса и XL SFT в `/workspace/ace-xl-api/checkpoints`. Оставьте запас в несколько десятков ГБ для окружения, кеша и весов. При уничтожении инстанса данные без отдельного тома пропадут.

## 2. Запустить API и проверить модель

Ключ хранится в домашнем каталоге вне Git. Один раз создайте файл запуска. Повторное выполнение сохраняет существующий ключ.

```bash
(
  set -eu
  umask 077
  mkdir -p ~/.config/ace-xl
  cd ~/.config/ace-xl
  if [ ! -s key ]; then openssl rand -hex 32 > key; fi
  chmod 600 key
  cat > start.sh <<'SH'
#!/usr/bin/env bash
set -eu
umask 077
cd /workspace/ace-xl-api
export CUDA_VISIBLE_DEVICES=0
export ACESTEP_DEVICE=cuda
export ACESTEP_CONFIG_PATH=acestep-v15-xl-sft
export ACESTEP_NO_INIT=false ACESTEP_INIT_LLM=false ACESTEP_USE_FLASH_ATTENTION=false
export ACESTEP_ON_DEMAND_MODEL_LOAD=false
ACESTEP_API_KEY=$(cat "$HOME/.config/ace-xl/key")
export ACESTEP_API_KEY
: "${ACESTEP_API_KEY:?Нет ключа API}"
exec .venv/bin/acestep-api --host 127.0.0.1 --port 8001 >> "$HOME/.config/ace-xl/api.log" 2>&1
SH
)
```

Запустите процесс в tmux. Он продолжит работать после выхода из SSH. Для просмотра журнала нажмите Ctrl+C, когда сервер будет готов. Это остановит только `tail`.

```bash
tmux new-session -d -s ace-api 'bash "$HOME/.config/ace-xl/start.sh"'
tail -n 40 -F ~/.config/ace-xl/api.log
```

Проверьте готовность и защиту до открытия доступа.

```bash
curl -fsS http://127.0.0.1:8001/health
curl -sS -o /dev/null -w '\nHTTP %{http_code}\n' http://127.0.0.1:8001/v1/models
curl -fsS -H "Authorization: Bearer $(cat ~/.config/ace-xl/key)" http://127.0.0.1:8001/v1/models
```

В `/health` ожидаются `data.models_initialized=true` и `data.loaded_model="acestep-v15-xl-sft"`. Запрос списка моделей без ключа должен вернуть 401 или 403, с ключом — JSON с `data.default_model="acestep-v15-xl-sft"`. Если проверки не прошли, оставьте API локальным и прочитайте журнал. Один лишь ответ 200 от `/health` не подтверждает загрузку весов.

## 3. Выбрать способ доступа

### Внешний HTTPS-адрес для тестов

На сервере запустите [Cloudflare Quick Tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/). Через Cloudflare проходит трафик, включая аудио. Туннель открывает весь API, включая публичный `/health`. Выдавайте ключ только доверенным клиентам, поскольку он даёт доступ и к служебным методам.

```bash
tmux new-session -d -s ace-tunnel 'umask 077; exec cloudflared tunnel --url http://127.0.0.1:8001 > "$HOME/.config/ace-xl/tunnel.log" 2>&1'
tail -n 30 -F ~/.config/ace-xl/tunnel.log
```

Скопируйте URL вида `https://….trycloudflare.com` из журнала и нажмите Ctrl+C. После перезапуска туннеля URL меняется. Для постоянного домена настройте [именованный туннель](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/) на тот же адрес `http://127.0.0.1:8001`.

### Только для своего компьютера через SSH

Пропустите запуск Cloudflare. На компьютере подставьте SSH-порт и адрес из Vast.ai. Оставьте это окно открытым.

```bash
ssh -N -o ExitOnForwardFailure=yes -p SSH_PORT -L 127.0.0.1:18001:127.0.0.1:8001 root@HOST
```

В следующем шаге укажите `http://127.0.0.1:18001`. В этом режиме публичного URL нет.

## 4. Проверить генерацию с компьютера

На сервере прочитайте ключ через SSH командой `cat ~/.config/ace-xl/key`. На компьютере сохраните следующий блок как `check_ace.py` и запустите `python3 check_ace.py`. Нужен только Python 3. Введите адрес из шага 3 и ключ по запросу. Не вставляйте ключ в код, URL или Git.

```python
import getpass
import json
import time
from pathlib import Path
from urllib.request import Request, urlopen

base = input("URL API: ").strip().rstrip("/")
if not (base.startswith("https://") or base == "http://127.0.0.1:18001"):
    raise SystemExit("Используйте HTTPS или локальный SSH-туннель")
key = getpass.getpass("Ключ ACE-Step: ")
model = "acestep-v15-xl-sft"

def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = Request(base + path, data=data, headers={"Content-Type": "application/json"})
    req.add_unredirected_header("Authorization", "Bearer " + key)
    with urlopen(req, timeout=60) as response:
        if path.startswith("/v1/audio?"):
            return response.read()
        result = json.load(response)
    if result.get("error") or result.get("code") != 200:
        raise RuntimeError(result)
    return result["data"]

health = call("/health")
if not health["models_initialized"] or health["loaded_model"] != model:
    raise SystemExit(health)
job = call("/release_task", {
    "model": model, "prompt": "Melodic techno, deep bass, 124 BPM",
    "lyrics": "[Instrumental]", "instrumental": True, "audio_duration": 10,
    "thinking": False, "use_format": False, "use_cot_caption": False,
    "use_cot_language": False, "inference_steps": 50, "guidance_scale": 7,
    "batch_size": 1, "audio_format": "wav",
})
task_id = job["task_id"]
print("task_id", task_id)
deadline = time.monotonic() + 600
while time.monotonic() < deadline:
    row = call("/query_result", {"task_id_list": [task_id]})[0]
    if row["status"] == 2:
        raise RuntimeError(row)
    if row["status"] == 1:
        track = json.loads(row["result"])[0]
        if track["dit_model"] != model or not track["file"].startswith("/v1/audio?"):
            raise RuntimeError(track)
        audio = call(track["file"])
        if audio[8:12] != b"WAVE" or len(audio) <= 44:
            raise RuntimeError("Некорректный WAV")
        output = Path(f"ace-{task_id}.wav")
        output.write_bytes(audio)
        print(model, output, len(audio), "байт")
        break
    time.sleep(3)
else:
    raise TimeoutError(f"Проверьте журнал и статус задания {task_id}")
```

`POST /release_task` ставит задание в очередь. У `POST /query_result` статус 0 означает ожидание или исполнение, 1 — успех, 2 — ошибку. Вложенное поле `result` содержит строку JSON. Скачивайте аудио по возвращённому пути с тем же ключом. После таймаута сначала проверьте прежний `task_id`, чтобы не создать дубликат.

## 5. Остановить или перезапустить

Выполняйте на сервере. Первая команда нужна только для публичного туннеля. До остановки API дождитесь завершения заданий и скачайте результаты. Очередь хранится в памяти процесса.

```bash
tmux kill-session -t '=ace-tunnel'
tmux kill-session -t '=ace-api'
```

После перезапуска контейнера снова запустите tmux из шагов 2 и 3. Если ключ раскрыт, остановите процессы, выполните `(umask 077; openssl rand -hex 32 > ~/.config/ace-xl/key)`, запустите API и обновите ключ у клиентов. Остановка API не останавливает аренду GPU на Vast.ai.
