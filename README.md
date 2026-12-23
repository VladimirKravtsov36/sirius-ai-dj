# Sirius AI DJ

Репозиторий команды Sirius AI DJ.

## Инфраструктура (ветка `infrastructure`)

| Файл | Назначение |
| --- | --- |
| `RunPod-XL-Turbo.md` | Инструкция по запуску ACE-Step 1.5 XL Turbo на RunPod: Pod с общим томом в `/workspace`, `bash /workspace/ravix-team/start.sh turbo`, health на `127.0.0.1:18002`, SSH-туннель с ноутбука, Bearer-ключ из `/opt/ace-team/key` |
| `acestep_api_check.py` | Smoke-тест API без внешних зависимостей: проверяет `/health`, отправляет тестовое задание (10 с инструментального техно) и скачивает WAV. Запуск при открытом SSH-туннеле: `python acestep_api_check.py --key <КЛЮЧ>` |
| `setup_acestep_server.sh` | Установщик ACE-Step 1.5 + Demucs одной командой для vast.ai (остаётся как референс; текущий RunPod-деплой использует `start.sh` с тома команды) |

Текущее состояние: сервис развёрнут на Pod 81.27.69.179:33637 (RTX 4090), модель `acestep-v15-xl-turbo` на порту 18002, доступ по SSH-туннелю.
