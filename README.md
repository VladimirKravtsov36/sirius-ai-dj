# Sirius AI DJ

**MVP RAVIX** · [Развёртывание и приёмка на RunPod](docs/RUNPOD.md) · [Спецификация](.scratch/ai-dj-cover/spec.md)

## Быстрый запуск RAVIX и ACE-Step XL Turbo

На новом GPU Pod с Ubuntu 24.04 подключите подготовленный Global Volume команды в `/workspace`. Выполните в терминале Pod под root

```bash
bash /workspace/ravix-team/start.sh
```

Для старта без вопросов задайте `RAVIX_PASSWORD`, `OPENROUTER_API_KEY` и `YANDEX_MUSIC_TOKEN` через RunPod Secrets. Иначе скрипт запросит их скрыто. [Настройка Pod, подключение через SSH и диагностика](docs/RUNPOD.md).

## Предыдущая версия Sirius AI DJ

Для запуска веб-чата и правого плеера на своём компьютере используй [инструкцию по развёртыванию](docs/LOCAL_SETUP.md).

### Статус предыдущей версии

Первый этап завершён. Консольный сценарий ищет до пяти треков, принимает выбор по номеру и скачивает проверенный MP3. Если подходящей записи нет, можно повторить поиск или выйти.

Диалоговый агент принимает запросы в свободной форме и подготавливает план для бэкенда и ACE-Step Turbo. Примеры, проверки и поля плана описаны в [логике обработки запроса](docs/REQUEST_FLOW.md). Задания для подключения HTML и поля загрузки собраны в [передаче задач по вебу](docs/WEB_HANDOFF.md).

## Поиск и скачивание треков из Яндекс Музыки

Для запуска нужны Python 3.11+ и, для скачивания, FFmpeg в `PATH`. Команды выполняются из корня проекта в PowerShell.

```powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements-yandex-music.txt
& .\.venv\Scripts\python.exe .\yandex_music_search.py --anonymous --list-only "Кино Группа крови"
```

Для скачивания введи свой OAuth-токен Яндекс Музыки через скрытый ввод. Затем выбери номер из списка. Готовый MP3 появится в `.local/yandex-music/downloads/`. Скрипт напечатает полный путь.

```powershell
$musicSecret = Read-Host "OAuth-токен Яндекс Музыки" -AsSecureString
$previousMusicToken = $env:YANDEX_MUSIC_TOKEN
try {
    $env:YANDEX_MUSIC_TOKEN = [Net.NetworkCredential]::new('', $musicSecret).Password
    & .\.venv\Scripts\python.exe .\yandex_music_search.py --download "Кино Группа крови"
} finally {
    $env:YANDEX_MUSIC_TOKEN = $previousMusicToken
    Remove-Variable previousMusicToken
    $musicSecret.Dispose()
}
```

## Подключение к бэкенду

Закрепляйте выбранный релиз по полному `track_id` из результатов поиска. Функции синхронные, поэтому при подключении к асинхронному обработчику запускайте их в рабочем потоке.

| Функция | Вход и выход |
| --- | --- |
| `yandex_music_search.search_yandex(query, client=client)` | Возвращает до пяти `TrackMatch` с `track_id`, названием, исполнителями, версией, релизом и длительностью в миллисекундах. Версия, релиз и длительность могут отсутствовать. Без совпадений возвращает пустой список. Пустой запрос вызывает `ValueError`. |
| `yandex_music_download.download_track(track_id, client=client, output_dir=path, expected_duration_ms=duration_ms)` | Принимает авторизованный `yandex_music.Client` и локальный `pathlib.Path`. Возвращает путь к проверенному MP3. Длительность можно передать из `TrackMatch`. |

Бэкенд создаёт `Client(token)` на сервере. Токен передаётся через окружение сервера. Для поиска без входа можно использовать `Client()`.

Предлагаемая реализация `resolve_audio(track_id)` следует [обзору проекта](docs/PROJECT_OVERVIEW.md). Бэкенд вызывает `download_track`, конвертирует MP3 в WAV по параметрам аудиопроцессора, проверяет WAV и публикует его как `/data/audio/{audio_id}.wav`. Затем возвращает `audio_id` и длительность готового WAV. Если выбранная запись недоступна, бэкенд предлагает другую запись или загрузку файла через `POST /audio`. На границе API обрабатывайте `AudioDownloadError` и исключения `yandex_music`, а пользователю возвращайте понятную причину сбоя без содержимого ответа клиента.
