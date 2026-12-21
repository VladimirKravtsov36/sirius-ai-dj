# Подготовка к подключению веба

Пользователь ведёт бэкенд и забирает HTML у Кати. Пиклс отвечает за привязку интерфейса к запросам. Дима отвечает за проверку и подготовку загруженного аудио. Контракт между ними сверяется с [обработкой запроса](REQUEST_FLOW.md) и разделом HTTP API в [обзоре проекта](PROJECT_OVERVIEW.md).

Гоша помогает проверить стык веба и агента. Для первого запуска ZCode доступны [описание роли](GOSHA_HANDOFF.md) и [стартовый промпт](GOSHA_PROMPT.md).

## Задание для Пиклса

Подключить поле загрузки аудио в HTML Кати и проверить, как интерфейс показывает ответы агента. Пока HTML и сервер не готовы, подготовить адаптер на подставных ответах.

```text
Pickles — connect Katya's HTML to the chat and upload flows.

1. Use Katya's HTML once it is handed over. Identify the chat form,
   file input, role controls and player. Preserve the markup and styling
   where feasible. While the HTML or backend is pending, exercise the
   JavaScript adapter against a small mock.
2. Wire the file input to POST /audio. Propose a multipart field named
   file and confirm it with the backend owner. Show uploading, success
   and failure states. After success, keep the returned audio_id, title
   and duration, and let the user use the file as source or reference.
   Preview it through GET /audio/{id} when that endpoint is available.
3. Render POST /turns responses using kind and ask_kind. For a track
   choice, send the number from the currently displayed list. For
   confirm, show the interval and send the current plan_id with the
   confirmation. Show ready + track as a search result and ready + plan
   as a prepared plan.
4. Prevent double submission and discard stale responses after a newer
   selection. Keep the prior selection usable after an upload error.
   Keep API credentials in the backend and render returned text as text.
5. Demonstrate with mocks: valid upload used as source, bad upload with
   retry, release selection, and confirmation of a fragment. Record
   changed files, the agreed payload and any steps waiting on the backend.
```

## Задание для Димы

Подготовить переиспользуемый серверный шаг для файла из поля загрузки. Он должен вернуть идентификатор и проверенный исходный WAV для работы агента.

```text
Dima — prepare the server-side audio ingestion helper for uploaded files.

1. Review audio_prepare.py and audio_resolver.py. Implement a small helper
   the backend owner can call from POST /audio. Reuse the same WAV profile
   and storage convention as the existing source preparation flow.
2. Use a server-generated audio_id and a temporary file. Decode and verify
   the entire input before publishing the WAV. Apply byte and duration
   limits supplied by the backend, and clean up temporary files after
   cancellation or failure. Use the original filename only as display
   metadata. Return audio_id, title and measured duration in milliseconds.
3. Agree with the backend owner how an uploaded audio_id is attached to
   the source or reference role. The same validated asset must be usable
   by the agent without a catalogue lookup or another download. Keep
   storage paths internal to the server.
4. Provide a small integration example for the backend owner. The route
   is owned by the backend owner. Use locally generated audio to verify
   success, a corrupt input, and one configured limit. Report commands,
   results and the public error shape so Pickles can render it.
```
