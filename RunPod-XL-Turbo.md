# ACE-Step 1.5 XL Turbo на RunPod

На чистом сервере выполните [установку из README](README.md#install) с аргументом `ace`, затем перейдите к [подключению](#подключение-с-ноутбука). Для проверки генерации RAVIX не нужен.

## Вариант с томом команды

Для этого варианта нужен доверенный Pod с root-доступом и подготовленным Global Volume команды AI DJ в `/workspace`. Для нового Pod рекомендуем Ubuntu 24.04 x86_64 с NVIDIA, RTX 4090 24 ГБ и контейнерный диск 80 ГБ. Достаточно открыть SSH. Секреты RAVIX, OpenRouter и Яндекс Музыки не нужны.

## На сервере под root

Проверьте, что GPU свободна и подключён нужный том.

```bash
nvidia-smi
df -h /opt /dev/shm
mountpoint /workspace
ls -ld /workspace/ace-team/run.sh /workspace/ravix-team/{start.sh,release.sha256,acestep-v15-xl-turbo} /workspace/ravix/sessions
```

Если файлов нет, проверьте подключение тома. Если всё на месте, выполните

```bash
bash /workspace/ravix-team/start.sh turbo
curl -fsS http://127.0.0.1:18002/health
```

На новом Pod дождитесь завершения команды. Скрипт восстановит окружение из архивов и скопирует веса с тома. После запуска API работает в tmux. Повторный запуск использует готовый сервис.

В ответе проверьте оба поля внутри `data` — `models_initialized: true` и `loaded_model: "acestep-v15-xl-turbo"`. Если запуск не удался, посмотрите `tail -n 60 /opt/ravix-team/turbo.log`. Команда `bash /workspace/ace-team/run.sh start` запускает другую модель XL SFT на порту 18001.

## Подключение с ноутбука

Подставьте SSH-порт и IP из RunPod Connect → SSH over exposed TCP. Оставьте туннель открытым на время работы.

```bash
ssh -N -L 18002:127.0.0.1:18002 -p PORT root@IP
```

В другом терминале проверьте `curl -fsS http://127.0.0.1:18002/health`. Базовый URL клиента — `http://127.0.0.1:18002`. Для генерации передавайте заголовок `Authorization: Bearer <ключ>`. Ключ доступен на Pod в `/opt/ace-team/key` и создаётся заново на новом Pod. Не сохраняйте его на общем томе, в Git или переписке.

## Проверка генерации

Оставьте SSH-туннель открытым. В другом терминале **на ноутбуке** выполните весь блок из папки, куда хотите скачать WAV. Нужен только Python 3. При запросе вставьте ключ из `cat /opt/ace-team/key` на Pod. Ввод скрыт.

Тест проверит модель, отправит одно задание на 10 секунд инструментального техно и скачает результат через API.

```bash
python3 - <<'PY'
import getpass, json, time
from pathlib import Path
from urllib.request import Request, urlopen

base = "http://127.0.0.1:18002"
key = getpass.getpass("Ключ ACE-Step: ").strip()
model = "acestep-v15-xl-turbo"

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
    "use_cot_language": False, "inference_steps": 8, "guidance_scale": 1,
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
        print("OK", model, output.resolve(), len(audio), "байт")
        break
    time.sleep(3)
else:
    raise TimeoutError(f"Проверьте журнал и статус задания {task_id}")
PY
```

При успехе увидите `OK acestep-v15-xl-turbo`, полный путь к файлу `ace-<task_id>.wav` и его размер. Скрипт проверяет модель и заголовок WAV. Откройте файл в плеере и убедитесь, что слышна музыка продолжительностью около 10 секунд.

Если получили HTTP 401, проверьте ключ текущего Pod. Если задание завершилось с ошибкой или за 10 минут не пришёл результат, посмотрите на сервере `tail -n 100 /opt/ravix-team/turbo.log`. Сохраните выведенный `task_id` — после таймаута генерация может продолжаться, а повторный запуск создаст новое задание.
