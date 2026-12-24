# Sirius AI DJ

Репозиторий команды Sirius AI DJ.

**Фронтенд сайта RAVIX** находится в этой ветке `main` (и рабочей ветке `frontend`).

---

# Полная интеграция (ветка `agent-integration`)

Сервер RAVIX (FastAPI) + собранный сайт + агент (OpenRouter) + Яндекс Музыка + ACE-Step — одним процессом.

```bash
pip install -r requirements.txt
npm install && npm run build      # собирает dist/ — сервер отдаёт его на GET /

# переменные окружения (или файл .env рядом с запуском — читается автоматически):
#   RAVIX_PASSWORD=пароль        (обязателен — его спрашивает сайт при входе)
#   ACESTEP_URL=http://127.0.0.1:18002
#   RAVIX_DATA=./ravix-data      (по умолчанию /workspace/ravix — путь для RunPod)
#   RAVIX_HOST=0.0.0.0  RAVIX_PORT=8010
#   OPENROUTER_API_KEY=...  YANDEX_MUSIC_TOKEN=...   (без них — режим заглушки)
python -m ravix.main              # сайт и API на одном порту
```

Вход: cookie-сессия; если браузер не хранит cookie (iframe-предпросмотр,
строгая приватность), пароль автоматически дублируется заголовком — повторные
запросы пароль не спрашивают. Неверный пароль — сообщение «Неверный пароль
сервера».

---

# RAVIX — Premium AI Music Studio

Тёмное музыкальное веб-приложение с ИИ-диджеем: лендинг с виниловым hero,
студия с чатом, плеером и коллекцией миксов. Полностью переработано из
одиночного HTML-файла в структурированный **React 18 + Vite + TypeScript**
проект с сохранением исходного дизайна, анимаций и функциональности.

## Быстрый старт

Требуется Node.js 18+.

```bash
npm install    # установка зависимостей
npm run dev    # запуск dev-сервера (http://localhost:5173)
```

Продакшен-сборка и предпросмотр:

```bash
npm run build   # проверка типов (tsc) + сборка в dist/
npm run preview # локальный предпросмотр собранной версии
```

## Публикация

- **Vercel / Netlify** — импортируйте репозиторий, команда сборки `npm run build`,
  каталог публикации `dist/`. Настройки уже корректны: `vite.config.ts` использует
  `base: './'` (относительные пути).
- **GitHub Pages** — соберите проект и опубликуйте содержимое `dist/` в ветку
  `gh-pages` (например, пакетом `gh-pages` или действием `actions/deploy-pages`).

### Загрузка на GitHub

```bash
git init
git add .
git commit -m "RAVIX: React + Vite + TypeScript"
git branch -M main
git remote add origin https://github.com/<ваш-логин>/ravix.git
git push -u origin main
```

`.env` в репозиторий не попадает (см. `.gitignore`); шаблон — `.env.example`.

## Структура проекта

```
ravix/
├── public/
│   └── favicon.svg              # иконка (винил)
├── src/
│   ├── components/
│   │   ├── GlobalNav.tsx        # закреплённая навигация «О нас / Студия / Коллекция»
│   │   ├── landing/
│   │   │   ├── LandingHero.tsx      # hero: свечения, частицы, CTA
│   │   │   ├── VinylScene.tsx       # декоративная пластинка
│   │   │   ├── vinylTransition.ts   # анимация «НАЧАТЬ» → студия (Web Animations API)
│   │   │   ├── FeaturesSection.tsx  # витрина возможностей
│   │   │   └── …
│   │   ├── studio/
│   │   │   ├── Sidebar.tsx          # список чатов, поиск, переименование
│   │   │   ├── ChatPanel.tsx        # шапка чата и статус диджея
│   │   │   ├── ChatMessages.tsx     # сообщения, микс-чипы, песни, аудио-карточки
│   │   │   └── Composer.tsx         # поле ввода и вложение аудио
│   │   ├── player/MusicPlayer.tsx   # плеер: винил, перемотка, транспорт
│   │   ├── collection/CollectionView.tsx
│   │   ├── overlays/                # подтверждение, справка, меню чата, тост, нижнее меню
│   │   └── ui/icons.tsx             # inline-SVG иконки из исходной разметки
│   ├── pages/                       # LandingPage / StudioPage (тонкие обёртки)
│   ├── context/
│   │   ├── UIContext.tsx            # разделы, тост, подтверждения, меню, drawer, статусы
│   │   ├── PlayerContext.tsx        # состояние плеера (ядро + playhead отдельно)
│   │   └── ChatFlowContext.tsx      # сценарий диджея и вложения
│   ├── hooks/useChatStore.ts        # useSyncExternalStore над стором
│   ├── services/                    # storage, chatStore, songSource, dj, audioPlayer, theme, download
│   ├── utils/format.ts
│   ├── types/                       # общие типы данных
│   └── styles/                      # variables/base/skin/landing/player/collection/overlays/patches
├── index.html
├── vite.config.ts
├── tsconfig*.json
├── .env.example
└── .gitignore
```

## Архитектура состояния

- **Стор чатов и миксов** (`services/chatStore.ts`) — фреймворк-независимый
  синглтон с валидацией и персистентностью в `localStorage` (ключ сохранён:
  `mixdj.chats.v1`, данные старой версии подхватываются). Компоненты читают его
  через `useSyncExternalStore`.
- **PlayerContext** — воспроизведение живёт в провайдере, а не в DOM: плеер
  монтируется в студии или в коллекции без потери позиции/звука. Таймер тикает
  раз в секунду только во время воспроизведения. `playhead` вынесен в отдельный
  контекст — тик не перерисовывает весь интерфейс.
- **UIContext** — разделы (about/studio/collection переключаются классами на
  `body`, как в исходнике), тост, promise-based подтверждение, меню чата,
  мобильная панель, статусы «диджей занят».
- **Единый Audio-объект** (`services/audioPlayer.ts`) — для прикреплённых
  файлов; ререндеры не создают дублирующих аудиопотоков.

## Выполненные оптимизации

1. **4,3 МБ inline base64 → 0**: в исходнике 9 встроенных PNG (3,4 МБ) не
   отображались (скрыты CSS: `.bot-dot`, `.brandmark img`, `#dj[hidden]`) —
   из React-версии исключены полностью; страницы стали легче на ~97%.
2. **Код-сплиттинг**: React вынесен в отдельный вендорный чанк (`manualChunks`),
   кэшируется между релизами.
3. **Таймеры без утечек**: интервальный тик плеера и таймеры сценария диджея
   очищаются в cleanup-функциях эффектов.
4. **Точечные перерендеры**: `playhead` в отдельном контексте; строки сообщений
   в `React.memo`; действия стора стабильны; список чатов фильтруется через
   `useMemo`.
5. **Анимации на transform/opacity** (как в исходнике) + уважение
   `prefers-reduced-motion` (винил, переход, частицы).
6. **Нет глобального загрязнения `window`**: все «глобальные» функции исходника
   (`switchPage`, `ravixGo*`, `startVinylTransition`, `Help`, `Collection`…)
   стали модулем/контекстом/компонентом.
7. **Шрифты через `<link rel="preconnect">`** вместо блокирующего `@import` в CSS.
8. `base: './'` — сборка разворачивается где угодно без перенастройки.

Бандл: ~57 КБ JS приложения (20,8 КБ gzip) + 140 КБ React (45 КБ gzip)
против 4,6 МБ исходного HTML.

## Демонстрационный режим (нужен backend)

Функции, работающие локально без сервера:

- **Ответы ИИ-диджея** — встроенная эвристика по контексту одного чата.
  Подключение: `VITE_AI_URL` в `.env` (POST `{chat}` → `{text, mixName, source, songs?}`).
- **Каталог песен для рекомендаций** — вымышленный демо-каталог
  (`services/songSource.ts`); замените `searchSongs()` на реальный API.
- **Воспроизведение миксов** — симуляция с таймером и перемоткой (реальных
  аудиофайлов в исходнике не было). Для реального звука подключите HTML5 Audio
  в `PlayerContext` — интерфейс плеера уже готов.
- **Скачивание микса** — текстовый файл с описанием треков (как в исходнике);
  для аудиофайла нужен backend, генерирующий звук.

Всё остальное (чаты, коллекция, сохранение, вложения до 600 КБ, переименование,
копирование, удаление, поиск, справка, темы-переменные) работает полностью
локально и переживает перезагрузку.

---

# Инфраструктура и сервис RAVIX (ветка `infrastructure`)

Задачи Кирилла из блока 07 доски v2: RunPod, ACE-Step как HTTP-сервис, FastAPI + Storage, задания генерации. План работ и сверка с планом агента — `plans/infrastructure_plan.md`; требования — `holst-board.md`.

| Файл / каталог | Назначение |
| --- | --- |
| `RunPod-XL-Turbo.md` | Инструкция по запуску ACE-Step 1.5 XL Turbo на RunPod: Pod с общим томом в `/workspace`, `bash /workspace/ravix-team/start.sh turbo`, health на `127.0.0.1:18002`, SSH-туннель с ноутбука, Bearer-ключ из `/opt/ace-team/key` |
| `acestep_api_check.py` | Smoke-тест API без внешних зависимостей: `/health`, тестовое задание (10 с техно), скачивание WAV. Запуск при открытом SSH-туннеле: `python acestep_api_check.py --key <КЛЮЧ>` |
| `setup_acestep_server.sh` | Установщик ACE-Step 1.5 + Demucs для vast.ai (референс; текущий RunPod-деплой использует `start.sh` с тома команды) |
| `ravix/` | Сервис RAVIX-профиля: FastAPI (вход/чаты/задания/аудио по блоку 06), storage-снимки на Global Volume, задания `job_id`↔`task_id`, клиент ACE-Step с пресетом блока 05, проверка WAV, заглушка агента |
| `tests/` | 29 pytest без GPU и сети: FakeAceStep + сеяные треки |
| `scripts/seed_tracks.py` | Сеялка тестовых треков вместо каталога Яндекс Музыки |

Текущее состояние: на pod 81.27.69.179 (RTX 4090) работают ACE-Step XL Turbo (`127.0.0.1:18002`, tmux `ravix-turbo`) и сервис `ravix/` (`127.0.0.1:8011`, tmux `ravix-kirill`); e2e-кавер сгенерирован, рестарт с восстановлением чата проверен. Наружу открыт только SSH.

Запуск сервиса на pod'е: `python -m ravix.main` (переменные: `RAVIX_PASSWORD`, `RAVIX_DATA`, `ACESTEP_URL`, `ACESTEP_API_KEY`). Тесты: `python -m pytest tests/ -q` (нужны `pip install -r requirements.txt`).
