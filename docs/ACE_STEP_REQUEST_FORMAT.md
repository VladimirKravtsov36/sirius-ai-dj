# ACE-Step 1.5: как переформатировать наш запрос под его API

Черновик для ревью Codex. Автор — Гоша (ZCode), 22.12.2026. ACE-Step уже запущен ребятами на их сервере — см. раздел 8. **Это предложение, а не решение.** Ничего в коде не менялось, ACE-Step не запускался. Всё, что помечено «проверить», взято из документации, а не из опыта.

## 0. Решение пользователя (22.12.2026) — обязательное

1. **В ACE-Step уходим только через `cover`** (изменить звучание whole песни). `repaint` (правка отдельного куска) **не делаем**. Разделы про `repaint` (4.3, часть 5) оставить как справку, они не в работе.
2. Поле lyrics добавляется, если каталог вернул текст. Тот же текст показывается в чате. Если текста нет, запрос cover собирается без поля lyrics. Пока ACE Step не подключён, чат показывает запрос с обозначениями WAV и даёт прослушать исходное аудио.

## 0.1. Единственный формат запроса в ACE-Step

```json
POST http://<адрес ребят>:8002/v1/chat/completions
Content-Type: application/json

{
  "task_type": "cover",
  "audio_cover_strength": 0.45,
  "batch_size": 1,
  "seed": 42,
  "use_cot_caption": false,
  "use_cot_language": false,
  "lyrics": "<текст песни из Яндекс Музыки, без меток времени>",
  "audio_config": {
    "duration": <длина песни в секундах, целое>,
    "vocal_language": "<ru | en | de | ...>",
    "format": "wav"
  },
  "messages": [
    {
      "role": "user",
      "content": [
        {"type": "text", "text": "<prompt><caption на английском, до 512 знаков></prompt>"},
        {"type": "input_audio", "input_audio": {"data": "<base64 WAV исходной песни>", "format": "wav"}}
      ]
    }
  ]
}
```

С образом («в стиле песни B») добавляется **третий** элемент в `content` сразу после исходника — тот же блок `input_audio` с песней-образцом; `audio_cover_strength` берётся ниже (0.2–0.45).

Правила:
- `task_type` — всегда `"cover"`. Полей `repainting_start` / `repainting_end` в запросе нет.
- `lyrics` — обязателен и непустой. Без текста запрос не отправляется.
- `use_cot_caption`, `use_cot_language` — всегда `false`: описание и язык задаём мы, их нейросеть не привлекается.
- `batch_size` 1, `seed` 42 — для демо одинаковый результат.
- Ответ: звук в `choices[0].message.audio[0].audio_url.url` (data-URL base64) → декодировать в WAV → проверки длины/тишины → новая версия песни.

## 1. Что прочитано

| Источник | Что оттуда взято |
|---|---|
| [README ACE-Step (v1)](https://github.com/ace-step/ACE-Step) | Общее устройство: cover, repaint, lyric editing |
| [ACE-Step 1.5 README](https://github.com/ACE-Music/ACE-Step-1.5) | Таблица «видеопамять → какая модель и нужен ли LM» |
| [INFERENCE.md](https://github.com/ACE-Music/ACE-Step-1.5/blob/main/docs/en/INFERENCE.md) | Параметры `GenerationParams`, типы задач, `shift=3.0` для turbo |
| [Openrouter_API_DOC.md](https://github.com/ACE-Music/ACE-Step-1.5/blob/main/docs/en/Openrouter_API_DOC.md) | HTTP-API `/v1/chat/completions`: поля запроса, ответы, коды ошибок |
| `acestep/api/http/release_task_request_parser.py` | Второй HTTP-сервер (REST): принимает JSON или файлы через форму |
| Наш `docs/PROJECT_OVERVIEW.md`, раздел 4 | Что уже решено: `cover` / `repaint`, окно ±4 с, `chunk_mask_mode="explicit"` |

## 2. Главные выводы

1. **Модель правильно называется ACE-Step 1.5 Turbo** (`acestep-v15-turbo`). Не первая версия.
2. **К ней есть три дороги:**
   - **A. Python-функция** `generate_music(...)` внутри нашего процесса FastAPI — так написано в `PROJECT_OVERVIEW`.
   - **B. Отдельный HTTP-сервер «как OpenRouter»**: `POST http://сервер:8002/v1/chat/completions`, аудио передаётся прямо в запросе (base64). Ответ — тоже JSON с аудио внутри.
   - **C. Отдельный REST-сервер** (порт 8001): аудио передаётся файлом через форму или путём на диске.
3. **Для `cover` и `repaint` внутренняя language-модель ACE-Step не нужна** — она пропускается автоматически. На картах до 6 ГБ она вообще отключена по умолчанию. Значит, наш путь (без LM) — штатный, а не обходной.
4. **Наша нейросеть-агент не обязательна для ACE-Step.** Ему нужны только: описание звучания на английском, исходное аудио, границы участка. Это можно собрать и правилами.
5. **Свежая находка — тексты песен теперь у нас есть.** В `cover`/`repaint` ACE-Step не получает текст от своей LM, и если его не передать, вокал может пропасть или стать неразборчивым (проверить). Мы вчера научились брать текст из Яндекса — его и надо подставлять в поле `lyrics`.
6. **HTTP-документация не описывает `chunk_mask_mode`** и `shift`. Для `repaint` в `PROJECT_OVERVIEW` нужен `chunk_mask_mode="explicit"`. Проверить, доходит ли он до HTTP-сервера; если нет — дорога A надёжнее.

## 3. Моя рекомендация: дорога B (HTTP «как OpenRouter»)

**Почему не A:** модель уже работает у ребят, а `pip install` ACE-Step тянет PyTorch, vllm и много версионных зависимостей. Нашему серверу достаточно сделать обычный HTTP-запрос — он уже умеет ходить в Яндекс и OpenRouter. Плюс модель остаётся на сервере ребят, к нашему проекту ничего тяжёлого не ставится.

**Что это меняет в проекте:** в `PROJECT_OVERVIEW` написано «один Python-процесс держит модель». На практике модель уже запущена у ребят на их сервере, и мы только шлём туда запросы. Раздел в `PROJECT_OVERVIEW` надо поправить — решение за Codex.

**Что теряем:** поле `shift` (для turbo надо `3.0`, а в HTTP его нет в списке; надо проверить, ставит ли его сервер сам) и, возможно, `chunk_mask_mode`.

## 4. Как наш `EditPlan` превращается в запрос

Наш план (`agent/outputs.py`) уже почти совпадает с тем, что просит ACE-Step:

| Поле `EditPlan` | Куда в запросе ACE-Step | Как считать |
|---|---|---|
| `operation` = `restyle_by_text`, `restyle_by_reference` | `task_type: "cover"` | Напрямую |
| `operation` = `repaint` | `task_type: "repaint"` | Напрямую |
| `operation` = `mix_tracks` | — | Не для ACE-Step, остаётся в `audio_mix.py` |
| `source_id` | `input_audio` №1 (base64 WAV) | Файл `/audio/{id}.wav` целиком |
| `reference_id` | `input_audio` №2 | Только для `restyle_by_reference`. Порядок важен: сначала исходник, потом образец |
| `caption` | текст сообщения или `<prompt>…</prompt>` | Английский, до 512 знаков |
| — | `lyrics` | Текст из Яндекса (новое поле в плане или отдельный запрос) |
| — | `audio_config.vocal_language` | По языку текста: `ru`, `en`, `de` |
| — | `audio_config.duration` | Длина песни в секундах |
| `start_s`, `end_s` | `repainting_start`, `repainting_end` | **Отсчёт от начала переданного окна, не от начала песни** (см. 4.3) |

### 4.1. «Сделай веселее» → `cover`

```json
POST http://IMLADRIS:8002/v1/chat/completions
{
  "task_type": "cover",
  "audio_cover_strength": 0.45,
  "batch_size": 1,
  "seed": 42,
  "use_cot_caption": false,
  "use_cot_language": false,
  "lyrics": "Du, du hast, du hast mich …",
  "audio_config": {"duration": 238, "vocal_language": "de", "format": "wav"},
  "messages": [{
    "role": "user",
    "content": [
      {"type": "text", "text": "<prompt>upbeat pop-rock, brighter tempo, catchy synthesizer lead, energetic drums</prompt>"},
      {"type": "input_audio", "input_audio": {"data": "<base64 WAV песни>", "format": "wav"}}
    ]
  }]
}
```

### 4.2. «В стиле Blinding Lights» → `cover` с образцом

То же самое, но после исходника добавляется второй блок `input_audio` с образом. `audio[0]` — исходник, `audio[1]` — образец. `audio_cover_strength` ниже (0.2–0.45), чтобы звучание сильнее ушло к образцу. Значения 0.45 и 0.75 сравнить на слух — это уже записано в `PROJECT_OVERVIEW`.

### 4.3. «Добавь бас в начале» → `repaint` участка 0–15 с — ОТМЕНЕНО, не делаем (решение в разделе 0)

Мы сами вырезаем окно с запасом ±4 с (по `PROJECT_OVERVIEW`) и передаём **окно**, а не песню:

| Правка | Окно, которое передаём | `repainting_start` | `repainting_end` |
|---|---|---|---|
| 32–48 с | 28–52 с | 4 | 20 |
| 0–15 с | 0–19 с | 0 | 15 |
| 45–78 с | 41–82 с | 4 | 37 |

```json
{
  "task_type": "repaint",
  "repainting_start": 4,
  "repainting_end": 20,
  "batch_size": 1,
  "seed": 42,
  "audio_config": {"duration": 24, "format": "wav"},
  "messages": [{
    "role": "user",
    "content": [
      {"type": "text", "text": "<prompt>add a bright synthesizer melody over the existing mix</prompt>"},
      {"type": "input_audio", "input_audio": {"data": "<base64 WAV окна 28–52 с>", "format": "wav"}}
    ]
  }]
}
```

Готовое окно мы вклеиваем обратно в песню с плавными переходами. **Не в работе: repaint отменён пользователем 22.12.**

### 4.4. Ответ

```json
{
  "choices": [{
    "message": {
      "content": "Music generated successfully.",
      "audio": [{"type": "audio_url", "audio_url": {"url": "data:audio/wav;base64,..."}}]
    },
    "finish_reason": "stop"
  }]
}
```

Из `audio_url.url` отрезаем всё до запятой, декодируем base64 → готовый файл. Дальше — наши проверки из `PROJECT_OVERVIEW` (длина, тишина, `NaN`) и сохранение как новой версии песни.

### 4.5. Ошибки ACE-Step → наши ответы

| Код ACE-Step | Что значит | Что показываем пользователю |
|---|---|---|
| 400 | Неверный запрос | «Не удалось изменить песню: неверные параметры.» + в лог |
| 401 | Нужен ключ сервера | Ошибка настройки, в лог |
| 429 | Сервер занят, очередь полна | Наш `409`: «Подождите, идёт другая правка.» |
| 500 | Сбой генерации | «Не удалось изменить песню. Попробуйте другую правку.» |
| 503 | Модель ещё загружается | «Нейросеть ещё запускается, подождите полминуты.» |
| 504 | Превышено время | «Правка заняла слишком много времени.» |

Время ожидания по умолчанию на стороне ACE-Step — 600 с. Нашему запросу нужен таймаут не меньше.

### 4.6. Откуда взять `caption`, когда агент выключен

Сейчас основной режим — без нейросети, и `caption` брать неоткуда. Предлагаю маленький словарь правил в бэкенде (без модели):

| Пользователь написал | `caption` |
|---|---|
| «веселее», «бодрее» | `upbeat, bright, energetic` |
| «добавь бас» | `add a deep, punchy bass line` |
| «тише», «мягче» | `soft, gentle, mellow, acoustic` |
| «в стиле рок» | `rock, electric guitars, driving drums` |
| «в стиле X» (X — песня) | берётся второй аудиовход, `caption` короткий: `style transfer, keep the original melody` |

Словарь — набросок; полный список согласовать после первых настоящих правок.

## 5. Что нужно проверить на настоящей видеокарте

Проверяют те, у кого уже запущен ACE-Step. По каждому пункту — один воспроизводимый пример (вход, параметры, что слышно, сколько секунд).

1. Запуск Turbo на 8 ГБ и 16 ГБ без LM: `start_api_server.bat` или скрипт OpenRouter-сервера; какая карта, сколько занято.
2. Принимает ли сервер **WAV 44,1 кГц** как `input_audio` или нужен mp3. Сколько весит base64 четырёхминутной песни и не обрывается ли запрос.
3. Доходит ли `chunk_mask_mode="explicit"` до модели через HTTP, и что слышно без него (для `repaint`).
4. Ставит ли сервер `shift=3.0` для turbo сам, или результат без этого хуже.
5. Вокал в `cover`: (а) без `lyrics`, (б) с текстом из Яндекса, (в) с `[Instrumental]`. Что происходит с голосом.
6. `audio_cover_strength` 0.45 против 0.75: где песня ещё узнаваема, а просьба уже слышна.
7. Время одной правки для песни 3–4 минуты и для окна 24 секунды. Укладывается ли в 600 с.
8. Формат ответа: просили `wav` — что реально приходит.

## 6. Вопросы к Codex

1. Дорога B (отдельный HTTP-сервер ACE-Step) или дорога A (модель внутри нашего процесса, как в `PROJECT_OVERVIEW`)? Я за B.
2. Текст песни передавать в ACE-Step? Если да — добавлять ли поле `lyrics` в `EditPlan` или подавать отдельно из `_attach_original`?
3. Держат ли ребята сервер включённым во время демо и что делать, если он выключен?
4. Словарь правил для `caption` без нейросети — делать сейчас или ждать рабочую LLM?
5. Согласовать ли `PROJECT_OVERVIEW`, раздел 4, с тем, что найдём в пункте 5.

## 7. Задание для Пиклса (интерфейс: ожидание, версии, сравнение)

Русский пересказ: прочитать тот же документ, посмотреть, как страница сейчас показывает ответ диджея, и предложить (только предложить, не делать), как показать «идёт правка», как переключать оригинал и изменённые версии и как показывать ошибки ACE-Step. Результат — в новый файл `docs/ACE_STEP_RESEARCH_PICKLES.md`. Макет Кати не трогать.

```text
Pickles — plan the UI for real audio edits (reading only, no changes
to web/index.html or Katya's layout in this task).
Read first: docs/ACE_STEP_REQUEST_FORMAT.md, section 5 "HTTP API" and
"Povedenie UI i pleera" in docs/PROJECT_OVERVIEW.md, and
docs/UI_CHAT_LOGIC.md.

1. One edit can take from several seconds to about a minute
   (ACE-Step allows up to 600 s). Propose what the page shows while
   waiting: the user's message, a "editing..." state on the DJ answer,
   and that the previous version stays playable. Check what
   sendTurn/applyResponse do today when a request takes long.

2. After an edit the song has versions: original, version 1, version 2.
   Propose how the player switches between them from the same second,
   and how a repaint result starts 2 s before the edited interval.
   List what the page needs from the server for this (field names) and
   compare with what POST /turns returns now.

3. Propose the messages for the errors in section 4.5 of
   docs/ACE_STEP_REQUEST_FORMAT.md (busy, still loading, too long,
   failed), and what the user can do next in each case.

4. Describe what you would verify by clicking in the page. Do not
   change any file except the new one below.

5. Write docs/ACE_STEP_RESEARCH_PICKLES.md in Russian: per zone, what
   to add, which server fields it needs, and an open-question list for
   Gosha (backend) and Katya (layout). Keep field names already used by
   the page untouched.
```

## 8. Как нам звать их готовый ACE-Step

Ребята уже запускают ACE-Step у себя на сервере (в блокноте) и настраивают его. Мы ничего у себя не ставим и по SSH не ходим. Наш сервер должен просто отправлять HTTP-запрос на их адрес.

| Что у них открыто | Как мы подключаемся | Что нам от них нужно |
|---|---|---|
| Сервер «как OpenRouter» (порт 8002) | Напрямую: `POST http://адрес:8002/v1/chat/completions` — примеры в разделе 4 | Адрес, порт, ключ (если ставили), какая модель |
| Веб-окно Gradio с публичной ссылкой | Через адрес ссылки: у Gradio есть свой API `/gradio_api/call/...` | Ссылка, название функции (например `generate_music`), порядок полей |
| Только блокнот, ничего наружу | Никак — надо, чтобы они запустили один из двух вариантов выше | Попросить их |

**Что спросить у ребят (готовый текст):**

```text
Привет! Мы на бэкенде хотим слать наши правки в ваш ACE-Step по HTTP,
ничего не устанавливая у себя. Что у вас сейчас открыто наружу?
1. Запущен ли OpenRouter-сервер ACE-Step (порт 8002, POST /v1/chat/completions)
   или только блокнот / Gradio?
2. Какой адрес и порт достучаться с другого компьютера в сети?
   Нужен ли ключ?
3. Какая модель: acestep-v15-turbo? Загружена ли 5Hz LM?
4. Можно ли прислать аудио прямо в запросе (base64) или нужен файл на вашем диске?
5. Поддерживаете ли task_type cover и repaint с параметрами
   repainting_start / repainting_end?
Если пока ничего не открыто — можете запустить OpenRouter-сервер?
Он идёт в комплекте: docs/en/Openrouter_API_DOC.md. Нам хватит его одного.
```

Ответы записать сюда, в таблицу выше. После них раздел 5 («что проверить») сократится до того, что ребята ещё не пробовали.

## 9. Задание для Димы — поправить формат нашей модели под ACE-Step `cover`

Русский пересказ: пользователь решил, что в ACE-Step уходим только через `cover` и всегда с текстом песни. Сейчас наша модель (агент) умеет выдавать план и на `repaint`, и на `cover` без текста. Надо, чтобы план всегда был одинаковый и правильный: `cover`, английское описание, текст песни, язык вокала, длина — и из него собирался ровно тот JSON, что в разделе 0.1. Составить JSON — тестом на подставных данных; настоящий ACE-Step не трогать, он у ребят.

```text
Dima — make our agent always emit the one ACE-Step cover request
(cover only, lyrics required). Read first: sections 0 and 0.1 of
docs/ACE_STEP_REQUEST_FORMAT.md, then docs/REQUEST_FLOW.md and
agent/outputs.py. Do not contact the real ACE-Step server: the team
runs it. Work against a fake HTTP client in tests.

1. Plan shape. EditPlan must describe only a cover:
   operation (restyle_by_text or restyle_by_reference), source_id,
   reference_id (optional), caption (English, <= 512 chars),
   lyrics (required, non-empty), vocal_language (ISO code such as
   "ru", "en", "de"), duration_s (integer). Drop repaint from the
   agent's outputs and prompts: an edit of a single fragment must
   become either a whole-song cover with the wish in the caption or
   a clear answer that fragment edits are not available in the demo.
   Do not break mix_tracks.

2. Lyrics. Take them from the server (the chat already stores them
   with the delivered song). If there are no lyrics for the song,
   the plan must not be created: the agent answers that this song
   has no lyrics and cannot be changed, and nothing is sent.

3. Request builder. Add one function that turns the plan into the
   exact JSON of section 0.1: task_type "cover", batch_size 1,
   seed 42, use_cot_caption false, use_cot_language false, lyrics,
   audio_config {duration, vocal_language, format "wav"}, and
   messages with a <prompt> text part followed by one input_audio
   (source) and, for restyle_by_reference, a second input_audio
   (reference) in that order. Audio is base64 WAV, format "wav".
   audio_cover_strength: 0.45 without a reference, 0.3 with one.

4. Response handling. Decode the data-URL from
   choices[0].message.audio[0].audio_url.url to a WAV file, then
   run the existing checks (sample rate, duration, silence, NaN).
   Map ACE-Step errors as in section 4.5: 429 -> busy, 503 ->
   still loading, 504 -> too long, 400/500 -> failed with the
   server text kept in the log only.

5. Tests with a fake client: (a) restyle_by_text produces exactly
   the section 0.1 JSON; (b) restyle_by_reference puts the reference
   audio second; (c) no lyrics -> no request, friendly answer;
   (d) caption over 512 chars is cut or refused; (e) each error code
   gives the mapped answer; (f) a repaint request never reaches the
   client. Keep the existing tests green.

6. Keep server addresses and keys in environment variables, never
   in code. Report: changed files, the final JSON for one example,
   and anything in docs/ACE_STEP_REQUEST_FORMAT.md that was wrong.
```

Файлы, которых касается задание: `agent/outputs.py`, `agent/prompts.py`, `agent/core.py` (зона Codex — согласовать с ним), новый построитель запроса и тесты. `server/app.py` правит Гоша после ревью Codex.

## 10. Куда писать результаты

| Кто | Файл |
|---|---|
| Пиклс | `docs/ACE_STEP_RESEARCH_PICKLES.md` |
| Ответы ребят про их сервер | этот файл, раздел 8 |
| Codex | решения — этот файл, раздел 6, либо `docs/NEXT_SERVER_TASKS.md` |
| Дима | правки формата плана и тесты — задание в разделе 9 |
