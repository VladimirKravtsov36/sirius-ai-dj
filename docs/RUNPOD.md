# RAVIX и ACE-Step XL Turbo на RunPod

## Быстрый запуск на новом Pod

В терминале Pod под root выполните одну команду.

```bash
bash /workspace/ravix-team/start.sh
```

Команда рассчитана на **уже подготовленный Global Volume команды AI DJ**. Скрипт проверяет том, устанавливает RAVIX из готового архива, запускает ACE-Step и ждёт загрузки XL Turbo. После этого запускается один процесс FastAPI с историей из `/workspace/ravix`. Окно терминала можно закрыть после появления двух строк `ready`. Оба сервиса продолжат работать в tmux.

### 1. Создание Pod

- Выберите GPU с 24 ГБ VRAM, например RTX 4090, образ **Ubuntu 24.04 x86_64 с NVIDIA** и системным Python 3.12. Для контейнерного диска рекомендуем 80 ГБ. На поде с 24 ГБ свободного места в /dev/shm и достаточным запасом RAM можно использовать 60 ГБ диска. До распаковки ACE-Step на `/opt` нужно около 46 ГБ свободного места.
- Подключите тот же **Global Volume** в `/workspace`. Если одновременно подключён Network Volume, проверьте пути монтирования. По умолчанию Global Volume в этом случае может оказаться в `/workspace-global`. См. [хранилища RunPod](https://docs.runpod.io/storage/overview).
- Для прямого SSH включите SSH-доступ, добавьте публичный ключ и откройте TCP-порт 22 в шаблоне. API ACE-Step на 18002 и RAVIX на 8011 слушают только `127.0.0.1`.
- Убедитесь, что старый Pod больше не пишет в эту историю. Два RAVIX на разных Pod не должны одновременно обслуживать один каталог. Запускайте скрипты только с тома, доступного на запись доверенной команде.

### 2. Секреты

Для автоматического старта задайте три переменные в шаблоне Pod через [RunPod Secrets](https://docs.runpod.io/pods/templates/environment-variables). Пример для секретов с именами `ravix_password`, `openrouter_api_key` и `yandex_music_token`.

| Переменная в шаблоне | Значение | Назначение |
| --- | --- | --- |
| `RAVIX_PASSWORD` | `{{ RUNPOD_SECRET_ravix_password }}` | Пароль входа в демо |
| `OPENROUTER_API_KEY` | `{{ RUNPOD_SECRET_openrouter_api_key }}` | Внешняя LLM |
| `YANDEX_MUSIC_TOKEN` | `{{ RUNPOD_SECRET_yandex_music_token }}` | Поиск, слова и загрузка музыки |

Можно пропустить настройку шаблона и запустить ту же команду в интерактивном терминале. Скрипт скрыто запросит только недостающие значения. Если SSH-сессия не унаследовала переменные, будет тот же запрос. При запуске без терминала и без переменных установка остановится с именем недостающей переменной.

На новом Pod ACE-Step создаст собственный ключ в `/opt/ace-team/key`. RAVIX подхватывает его автоматически. Пароли и ключи не помещайте в Git, команды запуска или общий том. При ручном вводе потребуются исходные значения для следующего запуска. Изменение переменных в настройках уже работающего Pod вызывает его перезапуск.

### 3. Готовность и вход

При первом запуске установщик читает около 35 ГБ архивов ACE-Step с тома и проверяет SHA-256 по частям. Для XL Turbo скрипт дополнительно проверяет и копирует около 20 ГБ весов из `/workspace/ravix-team/acestep-v15-xl-turbo` в /dev/shm или на диск при нехватке разделяемой памяти. Установка Python-пакетов RAVIX идёт локально, без GitHub и PyPI. Для недостающих системных пакетов нужен доступ к репозиториям Ubuntu. Для работы приложения нужны OpenRouter и Яндекс Музыка.

При успешном старте или проверке `bash /workspace/ravix-team/start.sh status` появятся две строки.

```text
ACE-Step XL Turbo ready on 127.0.0.1:18002
RAVIX ready on http://127.0.0.1:8011
```

На ноутбуке подставьте внешний порт и IP из **Connect → SSH over exposed TCP**. Оставьте туннель открытым.

```bash
ssh -N -L 18011:127.0.0.1:8011 -p PORT root@IP
```

Откройте [RAVIX](http://127.0.0.1:18011) и войдите с паролем демо. Для продолжения своей истории используйте прежний профиль браузера, тот же адрес и сохранённую cookie. Один и тот же пароль в новом профиле даст отдельную сессию.

### Управление и диагностика

| Задача | Команда на Pod |
| --- | --- |
| Запустить или проверить уже работающую пару | `bash /workspace/ravix-team/start.sh` |
| Только проверить готовность обоих сервисов | `bash /workspace/ravix-team/start.sh status` |
| Только подготовить окружение RAVIX | `bash /workspace/ravix-team/start.sh prepare` |
| Поднять только XL Turbo | `bash /workspace/ravix-team/start.sh turbo` |
| Просмотреть лог генератора | `tail -n 60 /opt/ravix-team/turbo.log` |
| Посмотреть лог FastAPI после запуска этим скриптом | `tail -n 60 /opt/ravix-team/server.log` |
| Проверить сессии обоих процессов | `tmux ls` |

Повторная команда запуска оставляет уже работающий RAVIX на месте. Для применения новой сборки или смены ключей дождитесь завершения заданий, остановите только FastAPI через `tmux send-keys -t ravix:0.0 C-c`, дождитесь исчезновения сессии `ravix` и повторите команду запуска. ACE-Step продолжит работать. Для уже запущенной версии RAVIX с XL SFT тоже нужен перезапуск FastAPI. Порт 18001 остаётся за SFT для прежних заданий. На новом поде по умолчанию запускается только XL Turbo в сессии `ravix-turbo`.

При ошибке монтирования проверьте `mountpoint /workspace` и наличие `ace-team/run.sh`, `ace-team/v1/`, `ravix-team/release.sha256`, `ravix/sessions/`. При ошибке SHA-256 проверьте том и комплект, не отключайте проверку. Если модель ещё загружается, проверьте её лог и повторите команду после загрузки. Остановка служб внутри Pod не прекращает оплату GPU.

### Обновление комплекта из GitHub

Этот шаг нужен **только при выпуске новой версии RAVIX**. Новый Pod с уже подготовленным томом пропускает его. [Установщик](../scripts/runpod/start.sh) использует отдельный проверенный комплект ACE-Step из `/workspace/ace-team`. [Сборщик](../scripts/runpod/publish.sh) обновляет только `/workspace/ravix-team`. Он собирает приложение и Python-пакеты на Linux, проверяет установку и публикует контрольную сумму последней.

Выполните из корня нужной ревизии Git на ноутбуке. Замените `PORT` и `IP` данными подключённого Pod с Python 3.12, `python3-venv` и доступом к PyPI.

```bash
set -o pipefail
rev=$(git rev-parse HEAD)
git archive "$rev" agent server audio_prepare.py yandex_music_download.py \
  yandex_music_search.py web/ravix.html web/ravix.js requirements-agent.txt \
  requirements-yandex-music.txt scripts/runpod |
  ssh -p PORT root@IP "set -eu; umask 077; dir=\$(mktemp -d /opt/ravix-build.XXXXXXXX); \
    cd \$dir; tar xf -; bash scripts/runpod/publish.sh $rev"
```

Проверьте новую сборку командой `bash /workspace/ravix-team/start.sh prepare`. Публикация сохраняет предыдущий архив. Дождитесь окончания записи и проверки перед использованием нового комплекта на другом Pod. Сборка не меняет запущенные процессы, историю или веса.

<details>
<summary>Резервный вариант для ручной установки RAVIX из Git</summary>

Запустите генератор через `bash /workspace/ravix-team/start.sh turbo`. Проверьте `curl -fsS http://127.0.0.1:18002/health` и поле `loaded_model` со значением `acestep-v15-xl-turbo`.

Из корня локальной интеграционной ветки передайте отслеживаемый код на новый Pod. Для обновления сначала остановите только Uvicorn после завершения заданий и сохраните предыдущий каталог приложения отдельно.

```bash
git archive HEAD | ssh -p PORT root@IP 'mkdir -p /opt/ravix/app && tar xf - -C /opt/ravix/app'
```

В Bash на Pod установите зависимости в отдельное окружение приложения.

```bash
cd /opt/ravix/app
python3 -m venv ../venv
../venv/bin/python -m pip install -r requirements-agent.txt -r requirements-yandex-music.txt
../venv/bin/python -m pip check
```

### Запуск Uvicorn

В отдельной сессии tmux на Pod запустите один процесс. Введите значения скрыто или передайте переменные из защищённого окружения. Не сохраняйте их в Git, истории команд или на Global Volume.

```bash
cd /opt/ravix/app
read -rsp 'Пароль RAVIX: ' RAVIX_PASSWORD && echo
read -rsp 'OpenRouter: ' OPENROUTER_API_KEY && echo
read -rsp 'Яндекс Музыка: ' YANDEX_MUSIC_TOKEN && echo
export RAVIX_PASSWORD OPENROUTER_API_KEY YANDEX_MUSIC_TOKEN
export ACESTEP_API_KEY="$(cat /opt/ace-team/key)"
export ACESTEP_TMPDIR=/tmp RAVIX_DATA=/workspace/ravix
../venv/bin/python -m uvicorn server.ravix:configured_app --factory --host 127.0.0.1 --port 8011 --workers 1 --no-access-log
```

</details>

## Проверка в браузере

В локальном окружении установите `python -m pip install -r requirements-test.txt` и `python -m playwright install chromium`. Для проверки с подменёнными провайдерами и локальным FFmpeg выполните `python -m unittest discover -s tests -p 'test_ravix*.py'` и `python -m unittest discover -s tests -p test_runpod_smoke.py`.

Следующий запуск запрашивает **две реальные генерации**, каждую в новом браузерном сеансе. Укажите новую папку. Для одного прогона добавьте `--case jazz` или `--case reference`.

```bash
python -m scripts.runpod_smoke http://127.0.0.1:18011 --out .local/acceptance-01 --headed
```

Сценарий проверяет воспроизведение после обновления страницы, перемотку, совпадение адреса скачивания с плеером и содержимое WAV 48 кГц. При запросе уточнения не запускает повтор автоматически. Прослушайте оба файла полностью и сверьте язык, текст и стиль. Проверьте также [остальные сценарии](../.scratch/ai-dj-cover/spec.md#testing-decisions) в обычном браузере и на телефоне. Результаты реальных прогонов, тесты с подменой и пропуски фиксируйте отдельно в [задаче 11](../.scratch/ai-dj-cover/issues/11-runpod-acceptance.md).

## Замена Pod

Дождитесь завершения активных генераций. История, кэш и готовые WAV хранятся в `/workspace/ravix`. Содержимое `/opt`, временные результаты прямых запросов к ACE-Step и очередь заданий в комплект не входят. Сохраните нужные файлы отдельно. Подключите тот же Global Volume к новому Pod и выполните команду быстрого запуска.
