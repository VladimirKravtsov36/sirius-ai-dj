# Локальный сервер с HTML Кати и агентом — план работ

Этот документ хранит план и задания команды. Актуальные команды запуска и проверки находятся в [инструкции по развёртыванию](LOCAL_SETUP.md). Текущий сервер поддерживает поиск без LLM, отдельные чаты и очередь правого плеера. ACE-Step остаётся следующим этапом.
Цель: открыть страницу Кати с другого устройства в локальной сети, написать диджею и увидеть настоящий ответ агента.

## 1. Кто что делает

| Кто | Задача | Файлы |
|---|---|---|
| Гоша (ZCode) | Сервер FastAPI, подключение агента, заглушки, проверка сценариев | `server/app.py`, `tests/test_server.py` |
| Пиклс | JS в HTML Кати: чат, кнопки выбора и подтверждения, загрузка файла, настоящий плеер | `web/index.html`, `web/app.js` |
| Дима | Настоящая проверка и подготовка загруженного файла (позже заменит заглушку) | `audio_upload.py`, `tests/test_audio_upload.py` |
| Codex | Только ревью и коммиты после готовности | — |
| Пользователь | Ключи в переменных окружения, разрешение на новые пакеты, запуск сервера | — |

Дополнительные агенты и чаты сейчас не нужны. Они понадобятся на этапе ACE-Step.

## 2. Этапы

### Этап 0. Подготовка (пользователь)

1. Разрешить поставить в окружение проекта три пакета: `fastapi`, `uvicorn`, `python-multipart`.
   Сейчас в `.local/yandex-music/.venv` их нет. Ставит Гоша после «го».
2. Задать ключ и имя модели в переменных окружения, иначе агент отвечает
   «Модель LLM не настроена». Одна из пар: `GEMINI_API_KEY` + `GEMINI_MODEL`,
   `ZAI_API_KEY` + `ZAI_MODEL` или `ORCAROUTER_API_KEY` + `ORCAROUTER_MODEL`.
   Ключи не записывать в файлы репозитория.
3. Для поиска песен задать `YANDEX_MUSIC_TOKEN`. Без него поиск вернёт ошибку — это нормально для первого запуска.

### Этап 1. Сервер отдаёт HTML в локальной сети (Гоша)

1. Создать `server/app.py`: FastAPI, `GET /` отдаёт `web/index.html`, `GET /app.js` отдаёт `web/app.js`.
2. Запуск: `.local\yandex-music\start-server.ps1` (загружает сохранённые ключи и запускает
   `uvicorn server.app:app --host 0.0.0.0 --port 8000`).
3. Проверка: страница открывается на этом компьютере по `http://127.0.0.1:8000`
   и на телефоне или втором компьютере по адресу вида `http://<IPv4>:8000`.
   Адрес смотрим в `ipconfig`, строка «IPv4-адрес». При первом запуске Windows спросит про брандмауэр — разрешить.

Пока `web/index.html` не готов, сервер отдаёт копию файла Кати без изменений.

### Этап 2. Агент отвечает в чат (Гоша)

Текущие формы запросов в демо.

| Запрос | Тело | Ответ 200 | Ошибка |
|---|---|---|---|
| `POST /chats` | — | `{"chat_id": "..."}` | 409 — достигнут лимит чатов |
| `GET /chats/{id}` | — | История и очередь указанного чата | 404 — чат не найден |
| `POST /turns` | `{"chat_id": "...", "message": "текст реплики"}` | JSON ответа агента, `stub`, `result_audio_id` и очередь | 400 — пустое сообщение, 404 — чат не найден, 409 — предыдущий запрос ещё идёт |
| `POST /audio` | multipart, обязательные `chat_id` и `file`, необязательное `role` (`source` или `reference`) | Метаданные аудио и обновлённая очередь чата | 400 — файл битый или роль неизвестна, 404 — чат не найден, 413 — слишком большой |
| `GET /audio/{audio_id}` | — | аудиопоток | 404 |

Поля ответа агента: `kind` (`ask`, `confirm`, `ready`, `error`), `message`, `options`, `ask_kind`,
`plan`, `track`, `plan_id`, `reason`. Полный список — в `agent/outputs.py`, класс `TurnResult`.

1. Для каждого чата сервер держит отдельный `ConversationContext`. `POST /chats` создаёт чат, а `chat_id` передаётся в запросах `/turns` и `/audio`. SQLite хранит историю и очередь между перезапусками. Незавершённый выбор и подтверждение после перезапуска сбрасываются.
2. `POST /turns` вызывает `run_turn(message, context)` и возвращает результат как JSON.
3. `search` — настоящий каталог (`default_search`).
4. `resolve_audio` — заглушка №1: выбрасывает `AudioUnavailableError`. Агент тогда предлагает
   другую запись или загрузку файла. Скачивание из Яндекс Музыки подключается позже.
5. Исполнитель — заглушка №2: при `ready` с `plan` ничего не генерирует, `result_audio_id` равен
   `plan.source_id`. В плеере играет исходник без изменений.

### Этап 3. Загрузка файла (Гоша, потом Дима)

1. Заглушка №3 в `POST /audio`: сохранить файл как есть в `.local/server-data/audio/<audio_id>`,
   выдать `audio_id`, имя файла и длительность `null`.
2. После успешной загрузки сервер ставит файл на роль исходника: в `context.selected["source"]`
   кладётся `TrackRef` с готовым `audio_id`. Код агента не меняется.
3. Дима делает настоящую подготовку файла (задание ниже). Когда она готова, Гоша меняет заглушку №3
   на его функцию: файл превращается в WAV, длительность настоящая, битые файлы отклоняются.

### Этап 4. Интерфейс (Пиклс)

Пиклс начинает сразу и параллельно: сначала гоняет свой код на подставных ответах, потом переключает на сервер.

### Этап 5. Проверка и передача на ревью (Гоша, затем Codex)

1. Прогнать три сценария из раздела 5 на подставных данных, потом вручную в браузере с телефоном.
2. Обновить `HANDOFF.md` одной записью и отдать Codex список файлов на ревью.
3. Коммиты — только Codex и только после ревью.

## 3. Задание Гоши

1. Поставить пакеты из этапа 0 после «го» пользователя.
2. Написать `server/app.py` по контракту из этапа 2. Только `server/app.py`, агент не менять.
3. Написать `tests/test_server.py`: `TestClient` из FastAPI и `run_turn` с `FunctionModel`,
   как в `tests/test_request_flow.py`. Три теста — по одному на сценарий из раздела 5.
4. Запустить `.local\yandex-music\.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"`.
   Все тесты зелёные, включая прежние.
5. Запустить сервер, открыть с телефона, написать отчёт пользователю.

## 4. Задание для Пиклса

Русский пересказ: сделать из макета Кати рабочий чат. Отправка сообщения идёт на сервер,
ответы агента показываются по типу, для выбора песни и подтверждения появляются кнопки,
рядом с полем ввода появляется кнопка загрузки своего файла, плеер играет настоящий звук.
Пока сервер не готов — работать на подставных ответах.

```text
Pickles — turn Katya's mock page into a working chat UI for the Sirius AI DJ agent.
Work in D:\My_VSCode_projects\AI_DJ, branch anya. Do not run git commands. Do not edit
Python files. Do not touch agent/ or server/.

Files you create:
1. Copy .local\kate\ae62564\best now ru.html to web\index.html (create folder web).
   The copy must stay byte-identical except for the edits listed below.
2. Create web\app.js with all new JavaScript.

Rules for web\index.html:
- Line 130 is a 1.7 MB picture. NEVER edit or reformat it. Open the file in an editor that
  does not wrap or reformat on save.
- Delete the whole inline <script>...</script> block (lines 161-185) and replace it with
  <script src="/app.js"></script>.
- In <form class="composer" id="chatForm"> add, before the send button:
  <label class="small-btn upload-control">Прикрепить файл<input id="fileInput" type="file"
  accept="audio/*" hidden></label>
- Change the disclaimer <p class="disclaimer"> to text: "Заглушка: звук пока не изменяется."
- Change nothing else in markup and CSS. If you believe something else must change, stop and ask.

Contract with the server (you must match it exactly):
- POST /turns  body JSON {"message": "<user text>"}. Response JSON has fields:
  kind ("ask" | "confirm" | "ready" | "error"), message, options (array), ask_kind,
  plan, track, plan_id, result_audio_id (string or null), stub (true).
  Each option is {number, label, track_id, title, version, artists, release, duration_ms}.
- POST /audio  multipart form with ONE field named "file". Response:
  {"audio_id": "...", "title": "...", "duration_ms": 200000}.
  Errors: 400 bad file, 413 too big. Error body: {"detail": "<reason>"}.
- GET /audio/{audio_id}  returns an audio stream for the player.

Rules for web\app.js:
1. Start from the old inline script. Keep these as they were: setStatus, notify, addMessage,
   the nav buttons, the seek bar. They may read the DOM but must not send anything to a server.
2. Replace sendPrompt(text). It must:
   a. return if text is empty or a request is already running;
   b. add the user's message with addMessage(text,'user'), clear #prompt, set busy=true;
   c. send POST /turns; while waiting call setStatus('thinking','Думаю...');
   d. render the answer by kind (rule 4);
   e. set busy=false in every case, including network errors.
3. Add a helper sendTurn(text) used by every button and by the form. It only calls sendPrompt.
4. Render by kind. Always insert text with textContent, never innerHTML.
   - "ask": addMessage(message,'bot'). If options is not empty, add one button under the
     bubble for each option. Button text = option.number + ". " + option.label.
     On click: remove all option buttons and sendTurn(String(option.number)).
     If ask_kind is "interval", there are no buttons; the user types the time.
   - "confirm": addMessage(message,'bot'). Show interval from plan: start_s and end_s in
     seconds. Add two buttons: "Да, запустить" -> sendTurn("да " + plan_id),
     "Отмена" -> sendTurn("отмена"). Remove both buttons after a click.
   - "ready" with track: addMessage(message,'bot'). Do not open the player.
   - "ready" with plan: addMessage(message,'bot'). Show #result and play
     "/audio/" + result_audio_id. Put track title into #trackName.
   - "error": addMessage(message,'bot').
5. Player: create one new Audio() object for the whole page. #playBtn, #seekBar and
   #duration must use the real audio element. Delete the fake timer, mixQueue, titleFor,
   and the fake text download in #downloadBtn.
6. Upload: when #fileInput gets a file, send it to POST /audio immediately.
   - show "Файл загружается..." as a bot-style message with id="uploadStatus";
   - on success change that text to "Файл загружен: <title>. Теперь это исходник." and keep
     audio_id in a variable;
   - on failure show "Файл не принят: <detail>. Попробуйте другой файл." Keep the previous
     selection usable.
   - Do not call /turns after upload. The user writes the request himself.
7. Mock mode: at the top of app.js write const API = {...} with three functions
   (turn, upload, audioUrl). Below it write const MOCK = {...} with the same three functions
   returning fixed answers after a 500 ms delay, and const USE_MOCK = true.
   Mock answers must be these exact objects:
   - turn("Найди Du hast") -> {kind:"ask", ask_kind:"track_choice", message:"Найдено несколько записей. Выберите номер.", options:[{number:1,label:"Rammstein — Du hast | Album | 3:54"},{number:2,label:"Rammstein — Du hast (Single) | Single | 3:55"}], plan:null, track:null, plan_id:null, result_audio_id:null, stub:true}
   - turn("2") -> {kind:"ready", message:"Выбрана запись «Du hast — Rammstein».", track:{title:"Du hast",artists:["Rammstein"]}, plan:null, plan_id:null, options:[], result_audio_id:null, stub:true}
   - turn("добавь бас в начале") -> {kind:"confirm", message:"План ab12cd34: repaint 0–15 с.", plan:{operation:"repaint",start_s:0,end_s:15,caption:"Add bass"}, plan_id:"ab12cd34", options:[], result_audio_id:null, stub:true}
   - turn("да ab12cd34") -> {kind:"ready", message:"План подтверждён.", plan:{operation:"repaint",start_s:0,end_s:15,caption:"Add bass"}, plan_id:null, options:[], result_audio_id:"demo1", stub:true}
   - any other text -> {kind:"error", message:"Заглушка: агент не подключён.", options:[], plan:null, track:null, plan_id:null, result_audio_id:null, stub:true}
   - upload(file) -> {audio_id:"demo1", title:file.name, duration_ms:200000}
   - audioUrl(id) -> "" in mock mode.
8. Test in the browser with USE_MOCK = true: release choice, confirm + accept,
   confirm + cancel, an error, a successful upload. Then set USE_MOCK = false.

When done, report in Russian: files changed, the list of markup edits, what was checked in
the browser, and anything you could not do.
```

## 5. Задание для Димы

Русский пересказ: пользователь загружает свой аудиофайл. Нужно написать одну функцию,
которая проверит файл целиком, превратит его в WAV и вернёт идентификатор, название и длительность.
Сервер и интерфейс Дима не трогает.

```text
Dima — write the server-side helper for a user-uploaded audio file.
Work in D:\My_VSCode_projects\AI_DJ, branch anya. Do not run git commands.
Create exactly two files: audio_upload.py and tests\test_audio_upload.py.
Do not edit any other file. If you think another file must change, stop and ask.

Read first: audio_prepare.py (reuse its WAV profile), audio_resolver.py, audio_mix.py.

Write in audio_upload.py:

    @dataclass
    class UploadedAudio:
        audio_id: str      # 16 hex characters from uuid4().hex
        title: str         # file name without folder and without extension
        duration_ms: int   # measured from the decoded WAV, integer
        path: Path         # final WAV file inside out_dir

    def ingest_upload(data: bytes, filename: str, *, out_dir: Path,
                      ffmpeg: str = "ffmpeg", max_bytes: int = 100_000_000,
                      max_duration_ms: int = 900_000) -> UploadedAudio

Rules:
1. Write data to a temporary file inside out_dir. If anything fails, delete the temporary
   file and raise. Never leave partial files.
2. Reject empty data and data larger than max_bytes before calling ffmpeg.
3. Run ffmpeg on the whole file and convert to PCM WAV, 44100 Hz, 2 channels, 16-bit,
   same as the profile in audio_prepare.py. Use a subprocess timeout of 120 seconds.
   A non-zero exit code means the file is bad: raise your error, do not return.
4. Open the result with the wave module and read duration_ms = frames * 1000 // framerate.
   If duration_ms is 0 or greater than max_duration_ms, delete the file and raise.
5. Move the file to out_dir / f"{audio_id}.wav" only after all checks pass.
6. Use filename only for the title. Never put filename into the output path
   (it may contain ".." or path separators).
7. Raise one exception class UploadRejectedError(Exception) with a short Russian message.
   The caller turns it into HTTP 400 or 413.

Tests in tests\test_audio_upload.py (unittest, generate audio with the wave module,
no network, no real music files):
- a valid 2-second WAV returns audio_id of 16 hex chars, duration_ms 1900..2100,
  and the file exists with a .wav name;
- a corrupt input (100 random bytes) raises UploadRejectedError and leaves no files;
- an input longer than max_duration_ms raises, with max_duration_ms set small;
- an input larger than max_bytes raises before ffmpeg, with max_bytes set small;
- a filename like "..\\..\\evil.mp3" gives title "evil" and a safe output path.

Run: .local\yandex-music\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_audio_upload.py -v
ffmpeg is installed on this computer and is on PATH.

When done, report in Russian: the two files, the command you ran, its output,
and the list of error messages a user can see.
```

## 6. Три сценария проверки

| № | Действия | Ожидаемый ответ |
|---|---|---|
| 1 | «Найди Du hast» → в списке нажать «2» | `ask` с вариантами и кнопками → `ready` с записью «Du hast (Single)» |
| 2 | Загрузить файл → «сделай веселее» | `ready` с планом, `plan.source_id` равен `audio_id` файла; плеер играет этот файл |
| 3 | «добавь бас в начале» → «Да, запустить» → ещё раз «да <plan_id>» | `confirm` с интервалом 0–15 с → `ready` с планом → `ask` «Нет ожидающего плана»: повторный запуск не происходит |

Сценарии 1 и 3 закрыты тестами в `tests/test_request_flow.py` и `tests/test_server.py`.

## 6.1. Сценарии этапа 6

| № | Действия | Ожидаемый ответ |
|---|---|---|
| 4 | «В песне Du hast сделай веселее» → выбрать релиз | Песня скачивается из Яндекса; `ready` с планом, `result_kind="unchanged"`, в плеере играет оригинал |
| 5 | Прикрепить песню, прикрепить образец → «сведи эти две песни» | `ready`, `result_kind="mix"`, `stub=false`; в плеере настоящий переход между песнями |
| 6 | Песня без файла → вариант «Загрузить свой файл» | Ответ-подсказка без вызова модели; кнопка открывает выбор файла |

## 7. Этап 6. Каталог, роли и настоящее сведение (сделано 19.12.2026)

Запуск сервера с сохранёнными ключами, без ввода ключей:
`.local\yandex-music\start-server.ps1`. Ключи OpenRouter и Gemini — для агента,
токен Яндекса — для поиска и скачивания.

1. Модели: та же цепочка, что в консольном запуске, — OpenRouter (Nemotron → GLM), затем Gemini.
   Z.AI и OrcaRouter не используются.
2. Песня из каталога скачивается и готовится в WAV через `AudioResolver` (`server/app.py`,
   функция `_default_catalog_resolver`).
3. `POST /audio` принимает необязательное поле `role`: `source` (песня, по умолчанию)
   или `reference` (образец звучания).
4. План `mix_tracks` исполняется по-настоящему через `audio_mix.mix_tracks`: получается новый WAV
   с переходом. Остальные операции возвращают исходник без изменений.
5. Ответ `POST /turns` получил поля: `result_kind` (`mix`, `unchanged` или `null`), `result_note`
   (пояснение для пользователя), `source_title`, `reference_title`.
6. Выбор варианта «Загрузить свой файл» получает подсказку без вызова модели.

## 7.1. Этап 7. Несколько чатов и переключение между ними

Каждый диалог живёт на сервере отдельно. Запрос без `chat_id` отклоняется с кодом 422.

| Метод и путь | Запрос | Ответ |
|---|---|---|
| `POST /chats` | — | `{"chat_id": "..."}` — новый пустой диалог; остальные чаты не меняются |
| `GET /chats` | — | `{"chats": [{"chat_id": "...", "title": "..."}]}` — сначала недавние; title — первая реплика или «Новый чат» |
| `GET /chats/{chat_id}` | — | `{"chat_id", "title", "events", "source_title", "reference_title", "last_result_audio_id"}` |
| `DELETE /chats/{chat_id}` | — | `{"deleted": "..."}`; файлы на диске убирает общий ограничитель хранилища |
| `POST /chats/{chat_id}/copy` | — | `{"chat_id", "title"}` — полная копия: переписка, очередь, выбранные песни; ожидающие вопросы не переносятся |
| `POST /chats/{chat_id}/rename` | `{"title": "..."}` | `{"chat_id", "title"}`; пустое название — 400, длиннее 60 символов — обрезается |
| `POST /turns` | `{"message": "...", "chat_id": "..."}` | ответ агента с полем `chat_id` |
| `POST /audio` | multipart: `file`, `role`, `chat_id` | `{"audio_id", "title", "duration_ms", "role", "chat_id"}` |

Ошибки: 404 `Чат не найден. Начните новый чат.` — неизвестный или удалённый `chat_id`;
409 — в этом чате или на сервере уже идёт запрос.

`events` — история чата по порядку, три типа:

- `{"type": "user", "message": "..."}` — реплика пользователя;
- `{"type": "answer", ...}` — ответ агента: те же поля, что ответ `POST /turns`;
- `{"type": "upload", "role", "title", "audio_id", "duration_ms"}` — успешная загрузка файла.

Правила изоляции:

- выбор релиза, подтверждение и подсказка «Загрузить свой файл» действуют только внутри своего чата;
- подсказка одноразовая: снимается любым следующим ответом этого чата;
- загруженный файл доступен только тому чату, куда его загрузили;
- старое подтверждение в новом чате отклоняется агентом;
- новый чат не наследует ни сообщений, ни выбранных песен, ни плеера.

Хранение: до `MAX_CHATS = 64` чатов (вытесняется самый давно неиспользуемый),
до `MAX_CHAT_EVENTS = 400` событий на чат. `GET /audio/{id}` без `chat_id`: идентификаторы
случайные, 128 бит. Внутри чата агент помнит последние 12 реплик.

## 8. Что пока не делается

- Изменение звучания (ACE-Step): правка стиля и фрагмента возвращает исходник без изменений.
- Несколько диалогов и история сделаны в этапе 7.1.
