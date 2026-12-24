# RAVIX и ACE-Step 1.5 XL Turbo

Для чистого сервера достаточно этого репозитория и доступа в интернет. Скрипт скачивает ACE-Step и веса, собирает интерфейс и запускает генератор. Существующий том RunPod нужен только для ускоренного варианта `volume`.

## 1. Подготовить сервер

Используйте Ubuntu 24.04 x86_64 с root-доступом, установленным драйвером NVIDIA для CUDA 12.8 и свободной GPU 0. Ориентир для XL Turbo — RTX 4090 с 24 ГБ VRAM. Для чистой установки рекомендуем 100 ГБ свободного места под код, веса, окружения и кеши. Нужен доступ к Ubuntu, GitHub, PyPI, PyTorch, npm и Hugging Face. Внешний доступ к портам приложений открывать не нужно.

На ноутбуке подставьте SSH-порт и адрес сервера (RunPod → Connect → SSH over exposed TCP). Оставьте соединение открытым.

```bash
ssh -o ExitOnForwardFailure=yes -L 8011:127.0.0.1:8011 -L 18002:127.0.0.1:18002 -p PORT root@IP
```

<a id="install"></a>
## 2. Установить на сервере

Выполните в Bash под root. Если репозиторий закрытый, для клонирования потребуется доступ на чтение. Не включайте токены в URL.

```bash
nvidia-smi
df -h /opt /root
apt-get update && apt-get install -y git ca-certificates
git clone --branch main https://github.com/VladimirKravtsov36/sirius-ai-dj.git /opt/sirius-ai-dj
cd /opt/sirius-ai-dj
bash scripts/runpod/install.sh
```

Выберите один вариант последней команды.

| Команда | Что произойдёт |
|---|---|
| `bash scripts/runpod/install.sh` | Чистая установка RAVIX и XL Turbo. Каталог `/workspace` может отсутствовать. |
| `bash scripts/runpod/install.sh ace` | Только XL Turbo из интернета. Пропустите шаг 3. |
| `bash scripts/runpod/install.sh volume` | Сборка RAVIX из main и восстановление ACE из архивов [подготовленного тома](RunPod-XL-Turbo.md) в `/workspace`. Нужен доверенный том команды. |

Для чистой установки [install.sh](scripts/runpod/install.sh) создаёт отдельные окружения для RAVIX и [ACE-Step](https://github.com/ACE-Music/ACE-Step-1.5/tree/2e59c9d00d62c86ddb3d3b779203a20663f001f7), проверяет CUDA, скачивает [базовый комплект](https://huggingface.co/ACE-Music/Ace-Step1.5) и [XL Turbo](https://huggingface.co/ACE-Music/acestep-v15-xl-turbo) в `/opt/ace-xl-turbo/checkpoints`. Ревизии кода и обоих комплектов весов закреплены в скрипте. Если загрузка прервалась, повторите команду установки из каталога проекта.

Дождитесь успешного завершения. Генератор продолжит работать в tmux. На сервере или ноутбуке с туннелем проверьте готовность.

```bash
curl -fsS http://127.0.0.1:18002/health
```

Внутри `data` ожидаются `models_initialized: true` и `loaded_model: "acestep-v15-xl-turbo"`. [Проверка генерации и скачивания WAV](RunPod-XL-Turbo.md#проверка-генерации) выполняется с ноутбука. Ключ API создаётся в `/opt/ace-team/key`, RAVIX читает его автоматически.

## 3. Запустить RAVIX

На сервере выполните

```bash
cd /opt/sirius-ai-dj
bash scripts/runpod/ravix.sh
```

Скрипт скрыто запросит недостающие переменные. Можно заранее задать их через секреты Pod.

- `RAVIX_PASSWORD` — придумайте пароль для входа в интерфейс.
- `OPENROUTER_API_KEY` — ключ OpenRouter для диалога. Запросы к модели могут тарифицироваться.
- `YANDEX_MUSIC_TOKEN` — токен Яндекс Музыки для функций каталога.

Секреты не помещайте в Git или на общий том. По умолчанию используются `google/gemini-3.8-flash` и резервная `nvidia/nemotron-3.5-super-vl:free`. Их можно изменить через `LLM_MODEL` и `LLM_FALLBACK_MODEL` перед запуском. Пустая строка в `LLM_FALLBACK_MODEL` отключает резерв.

После запуска Uvicorn откройте [RAVIX](http://127.0.0.1:8011) на ноутбуке и войдите с заданным паролем. Оставьте терминал открытым. По умолчанию данные записываются в `/workspace/ravix`. Для другого пути задайте `RAVIX_DATA`. На сервере без постоянного тома сохраните нужные данные до удаления сервера. Не запускайте два экземпляра RAVIX с одним каталогом.

Пароль вводится один раз, далее браузер хранит сессию в cookie. Если cookie не сохраняются (страница открыта во фрейме или включён строгий режим приватности), сервер после входа выдаёт браузеру отдельный токен сессии: клиент присылает его в заголовке `X-Ravix-Session`, а для `/audio` — в параметре `session` (плеер и скачивание не умеют отправлять заголовки). Каждый вход получает собственное пространство чатов, даже если пароль общий. При запуске без `ravix.sh` сервер читает переменные из файла `.env` в каталоге запуска; переменные окружения имеют приоритет.

## Остановка и повторный запуск

Остановите RAVIX через Ctrl+C. После завершения заданий генератор можно остановить командой `tmux send-keys -t ravix-turbo:0.0 C-c`. Оплата GPU продолжится до остановки аренды у провайдера.

На том же сервере с сохранённым диском повторная установка не требуется. Из `/opt/sirius-ai-dj` запустите генератор по таблице, затем снова выполните `bash scripts/runpod/ravix.sh`.

| Установка | Запуск генератора | Лог |
|---|---|---|
| Чистая | `bash scripts/runpod/turbo.sh` | `tail -n 100 /opt/ace-xl-turbo/turbo.log` |
| С томом команды | `bash scripts/runpod/start.sh turbo` | `tail -n 100 /opt/ravix-team/turbo.log` |

Если генератор не готов, проверьте лог, `nvidia-smi`, `df -h /opt /root` и `tmux ls`. При смене Pod без сохранённого `/opt` повторите установку с шага 2.

## Скрипты командного тома

- [start.sh](scripts/runpod/start.sh) соответствует запуску `/workspace/ravix-team/start.sh turbo`. Для приложения из main нужен именно аргумент `turbo`. Без него скрипт запускает прежнее приложение с тома.
- [run.sh](scripts/runpod/ace-team/run.sh) и [env.sh](scripts/runpod/ace-team/env.sh) — исходники файлов из `/workspace/ace-team/`. Для восстановления нужны архивы `v1`. Режим `run.sh start` запускает XL SFT на 18001.
- [publish.sh](scripts/runpod/publish.sh) и [start_from_mac.py](scripts/runpod/start_from_mac.py) относятся к прежней сборке из ветки `codex/ai-dj-cover`. Для main они не требуются.
- Корневой `setup_acestep_server.sh` устанавливает отдельный пайплайн редактирования треков на Vast.ai.
