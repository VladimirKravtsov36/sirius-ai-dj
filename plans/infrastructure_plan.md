# План работ: Backend & Infrastructure (Кирилл)

> Синхронизационный документ. Источник требований — доска v2 (`holst-board.md`, снимок 2026-12-23), блоки 01, 05, 06 и задачи 3–4 из блока 07.
> Вся работа (код сервиса, планы, скрипты деплоя) ведётся в ветке `infrastructure`.

## Статус по задачам блока 07

| № | Задача | Статус |
|---|---|---|
| 1 | Подготовить RunPod и GPU | **Done** — Pod 81.27.69.179:33637 (RTX 4090 24 ГБ), Global Volume в `/workspace`, доступ по SSH-ключу |
| 2 | Развернуть ACE-Step как HTTP-сервис | **Done** — `start.sh turbo`, health на `127.0.0.1:18002`: `models_initialized=true`, `loaded_model=acestep-v15-xl-turbo`, Bearer-ключ `/opt/ace-team/key`, сервис в tmux `ravix-turbo`. Тест генерации пройден (10 с техно → WAV 48 кГц). Полная RAVIX-часть (`start.sh` без аргумента, порт 8011) **не запускалась** — по скоупу нужен только ACE-Step |
| 3 | Подключить FastAPI и Storage | **в работе** — см. план ниже |
| 4 | Управлять заданиями генерации | **в работе** — см. план ниже |

Файлы деплоя в этой ветке: `RunPod-XL-Turbo.md` (инструкция), `acestep_api_check.py` (smoke-тест API, stdlib-only), `setup_acestep_server.sh` (старый vast.ai-установщик, референс).

---

## Что строю: сервис RAVIX-профиля (задачи 3–4)

Один процесс FastAPI на том же Pod (`127.0.0.1:8011`), рядом с ACE-Step (`127.0.0.1:18002`). Хранение — файлы на Global Volume, без СУБД (блок 01). UI не входит в мои задачи — отдаю заглушки `GET /` и `GET /ravix.js`, проверяюсь curl/pytest.

### Структура (ветка `infrastructure`)

```
ravix/
  main.py               # ручки блока 06 §01, §04
  sessions.py           # POST /login, cookie ravix (HttpOnly, 90 дней), изоляция sid (401/404)
  jobs.py               # job_id ↔ task_id, статусы, retry_job_id, фоновый опрос задачи
  acestep_client.py     # /release_task → /query_result → /v1/audio; 401/таймаут → понятные ошибки
  wavcheck.py           # проверка WAV до публикации: RIFF, длительность, тишина, NaN/Inf
  storage/files.py      # 8 функций интерфейса из блока 01
  agent/stub.py         # ЗАГЛУШКА агента — контракт для Ани (см. ниже)
tests/
scripts/seed_tracks.py  # сеет тестовые треки в /workspace/ravix/tracks/{id}/
```

### HTTP API (сверяюсь с блоком 06 §01, §04)

| Ручка | Поведение |
|---|---|
| `GET /`, `GET /ravix.js` | статика-заглушка (страница и клиентский скрипт появятся отдельно от меня) |
| `POST /login` | `{password}` → `{ok: true}` + cookie `ravix`; пароль из env сервера |
| `GET /chats` · `POST /chats` | список `[{id, title}]` по времени обновления · создание чата |
| `GET /chats/{cid}` | `{id, title, updated, events, active_job?}` |
| `POST /turns` | `{chat_id, message, seen_update?, player_version?, retry_job_id?}` → обновлённый чат |
| `GET /jobs/{jid}` | `{job_id, status, result_audio_id}`; браузер опрашивает раз в 2,5 с |
| `GET /audio/{audio_id}` | `audio/wav`, Range/206; плеер и скачивание — один адрес |

Ошибки: 401 — нет входа; 404 — объекта нет или чужая сессия; 422 — неверные поля; 409 — задача уже выполняется / чат изменился.

### Storage (блок 01, `/workspace/ravix/`)

| Путь | Содержимое |
|---|---|
| `sessions/{sid}/{chat_id}/` | сообщения и состояние — версии JSON-снимков; после рестарта загружаю последний целый |
| `tracks/{id}/` | аудио (WAV 48 кГц), `metadata.json`, `lyrics.txt` |
| `generations/{id}/` | `recipe.json` (статус, роли, промпт, параметры) + `audio.wav` после проверки |

Интерфейс ровно 8 функций: `load_chat` · `save_chat` · `get_track` · `save_track` · `get_lyrics` · `save_lyrics` · `get_generation` · `save_generation`. Сервер держит состояние чата в RAM и пишет новые снимки.

### Задания генерации (задача 4)

- Публичный `job_id` связан с внутренним `task_id` ACE-Step; статусы `running → done | failed | unknown`, плюс `needs_input` (нет слов — план сохранён, ждём текст в чате без нового вызова LLM).
- Аудио в ACE-Step — абсолютные пути: готовлю `/tmp/ravix-{job_id}/source.wav` и `reference.wav`, передаю `src_audio_path` + `reference_audio_path`.
- Пресет блока 05 зафиксирован: `audio_cover_strength=0.5`, `cover_noise_strength=0`, `infer_steps=8`, `guidance_scale=1`, `shift=3`, `seed=20261219`, `batch_size=1`, `wav`, `thinking/use_format/use_cot_*=false`, `bpm` не отправляю.
- Опрос `POST /query_result` раз в 2–3 с; при таймауте продолжаю опрашивать ту же задачу; фоновая проверка живёт при закрытой вкладке.
- Повтор после `failed` — `POST /turns` с `retry_job_id`, теми же сохранёнными параметрами.
- WAV проверяю до публикации, затем `save_generation` + новая версия в чате, плееру — `result_audio_id`.

---

## Стык с агентом (Аня) — контракт заглушки

Пока агента нет, вместо него `agent/stub.py`. Когда Аня подключит PydanticAI + OpenRouter (`google/gemini-3.8-flash`) с инструментами `search_music` и `cover` (блок 06 §02), заглушка заменяется за тем же интерфейсом — FastAPI не меняется.

**Вход агента:** сообщение пользователя + контекст чата (история, треки, версии, текущий выбор, pending_request).

**Выход агента (то, что сервер исполняет):**

| Вариант | Поля | Что делает сервер |
|---|---|---|
| `reply` | `text` | просто сообщение в чат, GPU не трогается |
| `cover_plan` | `src_track_id`, `prompt` (англ.), `reference_track_id`, `reference_candidates` (до 3 запасных ID) | проверки → пресет → задача на GPU → событие в чате с `job_id` |
| `needs_input` | `reason = "lyrics_missing"`, сохранённый план | событие `status=needs_input`; следующая реплика с текстом продолжает план без LLM |

**Треки вместо Яндекса.** Поиск и скачивание (Яндекс Музыка) — задача Ани; сервер про Яндекс ничего не знает, он получает `track_id` и читает файлы из storage. Для всех проверок до подключения каталога: `scripts/seed_tracks.py` кладёт в `tracks/{id}/` WAV + `metadata.json` + `lyrics.txt` (в т.ч. трек без `lyrics.txt` — для сценария `needs_input`). При желании треки от пользователя без каталога: тот же путь в storage, `sid` входит в ключ для пользовательского текста.

**В тестах:** `FakeAceStepClient` (httpx MockTransport: мгновенный task_id → готовый WAV; сценарии 401, таймаут, ошибка задачи) и фиксированные планы StubAgent — GPU и сеть не нужны.

---

## Как проверяю (чек-листы задач 3–4)

1. **pytest (без GPU/сети):** вход и 401; изоляция сессий (чужой `chat_id` → 404); 409 при занятой задаче; `needs_input` → текст продолжает план; retry после `failed`; восстановление чата из снимка после перезапуска процесса; Range/206 на `/audio/{id}`; валидация WAV до публикации; связка `job_id`↔`task_id`; оба аудиовхода и пресет блока 05 в исходящем JSON.
2. **Smoke реального ACE-Step:** `acestep_api_check.py` из этой ветки — пройден.
3. **Ручной e2e на Pod:** seed треков → login → turns (заглушка строит план) → jobs → audio → слушаем WAV; перезапуск процесса → чат и версии на месте.

## Порядок работ

1. `storage/files.py` + тесты снимков
2. `sessions.py` (login/cookie/изоляция)
3. `acestep_client.py` + `wavcheck.py` + `scripts/seed_tracks.py`
4. `jobs.py` + ручки `main.py`
5. `agent/stub.py` + интеграционные pytest
6. e2e на Pod, затем HTTPS через RunPod Proxy — отдельно

---

## Синхронизация с планом Ани и Гоши (`agent/plans/RAVIX_PLAN_GOSHA.md`)

**Важно:** в их таблице мой блок значится на ветке `Kirill` — устарело, с 23.12 **вся работа ведётся в ветке `infrastructure`** (`ravix/`, `tests/`, `scripts/`). Пусть обновят у себя.

Границы совпали: я — сервис (сессии, хранение, задания, клиент ACE-Step, проверка WAV, пресет), они — настоящий агент вместо `agent/stub.py`, OpenRouter `google/gemini-3.8-flash`, поиск и скачивание Яндекса.

### Ответы на их вопросы

**1. Подпись заглушки (чтобы модуль встал без правок).** В `ravix/agent/protocol.py` (ветка `infrastructure`):

```python
class Agent(Protocol):
    def run_turn(self, message: str, chat: dict[str, Any]) -> AgentReply: ...

@dataclass(frozen=True)
class CoverPlan:
    src_track_id: str
    prompt: str                        # готовое английское описание, ≤ 512 знаков
    reference_track_id: str
    reference_candidates: tuple[str, ...] = ()   # до 3 запасных ID

@dataclass(frozen=True)
class AgentReply:
    kind: str            # "reply" | "cover_plan"
    text: str | None = None
    plan: CoverPlan | None = None
```

`main.py` создаёт `agent = StubAgent()` — их класс подставляется одной строкой. Импорты типов — из `ravix.agent.protocol`, чтобы не тянуть ветку.

**2. Кто пишет трек в хранение — сервис вызывает их функцию.** Агент storage не трогает. Сервер после получения плана проверяет `get_track(id)`; если файла нет — зовёт хук скачивания: контракт `ensure_track(track_id) -> None` (ошибка → «запись недоступна», сервер пробует `reference_candidates`). Точка подключения — параметр `create_app(...)`, появится отдельным коммитом. До их готовности: треки от `scripts/seed_tracks.py`, отсутствующий исходник → 422.

**3. `prompt` — готовое описание на английском от агента**, сервер его не перестраивает и в `release_task` уходит как есть; `use_cot_caption=false`. Формулировка блока 03 «инструкция своими словами» — про то, как агент понимает запрос, а не про поле запроса к ACE-Step. Ограничение — 512 знаков (их 5.2 совпадает). `/format_input` сервером сейчас не вызывается — отдельный вопрос, если Дима попросит.

**4. Вставленный пользователем текст.** Агент при этом ходе **не вызывается** (план продолжается без LLM, блок 06 §04). Сервер сохраняет текст через `save_lyrics(track_id, text, sid)` → `tracks/{id}/lyrics-{sid}.txt`, событие в историю: `{type: "user", text}`. В следующих ходах агент видит его как обычное событие в контексте `chat`.

**5. Страница.** `GET /` и `GET /ravix.js` сейчас — заглушки («UI в разработке»). Готов отдать отдачу статики из папки: присылают `index.html` + `ravix.js` — подключаю без смены ручек. Владелец UI в блоке 07 не назначен — вопрос к команде.

### Расхождения и договорённости по пунктам их плана

| Пункт | Решение |
|---|---|
| 1.4 `needs_input` как выход агента | Сервер сам решает: план есть, слов нет → `needs_input`. Агенту возвращать `needs_input` не нужно (и негде — контракт только `reply`/`cover_plan`) |
| «Подменный исполнитель cover_plan» в их тестах | Шов: их фейк повторяет поведение `POST /turns` на план — `needs_input` \| принятие задачи (событие `cover running` + `job_id`) \| `409 busy` \| ошибка недоступной записи. Либо тестируются против моего приложения с `FakeAceStep` (транспорт подменяется без сети/GPU) — покажу на созвоне |
| 3.3 «нет звука → другая запись» | Для референса — `reference_candidates` (уже реализовано, до запуска ACE-Step). Для исходника — повторный поиск на их стороне |
| 3.4 пользовательский текст → `lyrics.txt` под сессией | Реализовано: `lyrics-{sid}.txt`, приоритет над каталогом |
| 4.1 сжатие старых реплик | Бэклог у них; у меня события не режутся, снимки чата ограничены `KEEP_SNAPSHOTS=5` |
| 5.3 версии по `player_version` | Поле принимается в `/turns`, исполнение «взять версию как исходник» — бэклог (блок 02, узел AGAIN) |
| Их вопрос Ане (какой из двух серверов на демо) | Вне моей зоны; мой сервис — самостоятельный RAVIX-профиль на RunPod, старый `server/app.py` Ани не трогаю |

### Что мне нужно от них дальше

1. Класс агента с `run_turn` — подставлю вместо заглушки.
2. `ensure_track` — когда будет готово скачивание Яндекса.
3. Ответ по UI (страница и `ravix.js`).
