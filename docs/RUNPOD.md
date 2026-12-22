# RAVIX · RunPod

## Подготовка

Нужны GPU Pod с Python 3.11–3.13, FFmpeg в PATH и Global Volume в `/workspace`. Доступ к тому и root предоставляйте только доверенной команде. Данные разных браузеров разделены на уровне приложения. Администраторы тома видят все файлы.

На Pod проверьте `mountpoint /workspace`, `ffmpeg -version` и `bash /workspace/ace-team/run.sh status`. Ожидается отдельный ACE-Step на `127.0.0.1:18001`, `models_initialized=true`, `loaded_model=acestep-v15-xl-sft`. При первом восстановлении используйте `bash /workspace/ace-team/run.sh start` из проверенного комплекта оператора. Порт 18001 оставьте внутренним.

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

## Запуск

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

Для локальной проверки через SSH откройте с ноутбука `ssh -N -L 18011:127.0.0.1:8011 -p PORT root@IP`, затем [RAVIX](http://127.0.0.1:18011). Для общей демонстрации укажите HTTP-порт 8011 в конфигурации Pod, запускайте Uvicorn с `--host 0.0.0.0` и откройте HTTPS-ссылку на этот порт из Connect. Проверьте вход и загрузку WAV именно по ней. Туннель проверяет приложение отдельно от Proxy.

## Проверка в браузере

В локальном окружении установите `python -m pip install -r requirements-test.txt` и `python -m playwright install chromium`. Для проверки с подменёнными провайдерами и локальным FFmpeg выполните `python -m unittest discover -s tests -p 'test_ravix*.py'` и `python -m unittest discover -s tests -p test_runpod_smoke.py`.

Следующий запуск запрашивает **две реальные генерации**, каждую в новом браузерном сеансе. Замените адрес туннеля на HTTPS-ссылку для финальной проверки. Укажите новую папку. Для одного прогона добавьте `--case jazz` или `--case reference`.

```bash
python -m scripts.runpod_smoke http://127.0.0.1:18011 --out .local/acceptance-01 --headed
```

Сценарий проверяет воспроизведение после обновления страницы, перемотку, совпадение адреса скачивания с плеером и содержимое WAV 48 кГц. При запросе уточнения не запускает повтор автоматически. Прослушайте оба файла полностью и сверьте язык, текст и стиль. Проверьте также [остальные сценарии](../.scratch/ai-dj-cover/spec.md#testing-decisions) в обычном браузере и на телефоне. Результаты реальных прогонов, тесты с подменой и пропуски фиксируйте отдельно в [задаче 11](../.scratch/ai-dj-cover/issues/11-runpod-acceptance.md).

## Перезапуск и замена Pod

Остановите Uvicorn через Ctrl+C и повторите команду запуска в той же сессии. ACE-Step продолжает работать. В прежнем браузере проверьте историю, версии и опрос принятой задачи. Удаление cookie или смена адреса лишает браузер доступа к старому сеансу.

Перед заменой Pod дождитесь завершения заданий и остановите приложение. На новом Pod подключите тот же том в `/workspace`, восстановите ACE-Step и окружение приложения по шагам выше. Считайте новый ключ из `/opt/ace-team/key`. Сохраните путь `RAVIX_DATA`. Проверьте историю с тем же адресом и cookie, например через прежний локальный туннель. При смене домена Proxy старые файлы останутся на томе, автоматического переноса cookie между доменами нет. Очередь ACE-Step и временные файлы Pod не переносятся.
