# Презентация RAVIX · Sirius AI DJ

Защита проекта: 12 слайдов, 16:9, расчётное время — 8 минут + вопросы.

- `index.html` — интерактивная версия для показа со сцены (открывается двойным кликом, интернет не нужен).
- `RAVIX-presentation.pdf` — та же колода для печати и отправки (12 страниц, 16:9, 2,1 МБ).
- `assets/closing-track.wav` — финальный трек (21 с), синтезирован специально для презентации.
- `assets/shot-*.png` — реальные скриншоты продукта для слайда «Демо».
- `fonts/` — локальные Oswald, Unbounded и Inter (кириллица включена).

## Управление

| Действие | Клавиши |
| --- | --- |
| Следующий / предыдущий слайд | `→` / `←`, `Space`, `PageDown` / `PageUp` |
| Первый / последний слайд | `Home` / `End` |
| Во весь экран | `F` или кнопка `⤢` |
| Свайп на тач-экране | влево / вправо |
| Переход к слайду по ссылке | `index.html?slide=10` или `index.html#10` |

На последнем слайде кнопка ▶ запускает финальный трек.

## Что заменить перед защитой

- **Имена и роли команды.** Имена взяты из истории git (`Владимир`, `Екатерина`, `Кирилл`, `kepchup228`). Замените их на слайдах 02 и 12 и при необходимости укажите, кто за что отвечает.
- **Финальный трек.** Если есть трек, сгенерированный в RAVIX, положите его вместо `assets/closing-track.wav` (можно перезаписать тем же именем). Если длительность отличается, поправьте подпись «21 сек» и время `0:21` на слайде 12.
- **Скриншоты.** Сделаны на текущей версии приложения; при желании переснимите и замените файлы `assets/shot-*.png` с теми же именами.
- **PDF.** После правок пересоберите из корня репозитория:

```powershell
# сервер для локальной раздачи presentation/ (иначе Chrome не отдаст шрифты и аудио)
py -3 -m http.server 4180 --bind 127.0.0.1 --directory presentation

# печать в PDF (Windows, Chrome)
& 'C:\Program Files\Google\Chrome\Application\chrome.exe' --headless=new --disable-gpu `
  --user-data-dir="$env:TEMP\chrome-pdf-profile" --no-pdf-header-footer `
  --run-all-compositor-stages-before-draw --virtual-time-budget=12000 `
  --print-to-pdf="$PWD\presentation\RAVIX-presentation.pdf" http://127.0.0.1:4180/index.html
```

Трек при необходимости можно пересобрать скриптом `make_track.py` (`py -3 presentation/make_track.py`).

## Факты на слайдах

Все цифры и названия сверены с кодом репозитория: `agent/prompts.py`, `agent/providers.py`, `agent/acestep.py`, `agent/core.py`, `ravix/jobs.py`, `ravix/wavcheck.py`, `audio_prepare.py`, `src/context/*`, `src/services/ravix.ts`.
