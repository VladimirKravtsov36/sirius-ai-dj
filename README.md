# Sirius AI DJ

Репозиторий команды Sirius AI DJ.

**Фронтенд сайта RAVIX** находится в этой ветке `main` (и рабочей ветке `frontend`).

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

# Агент RAVIX на RunPod (backend)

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
export RAVIX_AGENT=llm RAVIX_DATA=/workspace/ravix
export RAVIX_HOST=127.0.0.1 RAVIX_PORT=8011 ACESTEP_URL=http://127.0.0.1:18002
.venv/bin/python -m ravix.main
```

## 4. В браузере на ноутбуке

[http://127.0.0.1:8011](http://127.0.0.1:8011)
