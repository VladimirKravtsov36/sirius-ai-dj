# Новый чат и доработка локального сервера

Кнопка «Новый чат» открывает пустой диалог. Предыдущие сообщения, выбранные песни, ожидающие подтверждения и подсказки загрузки в него не переходят. Внутри одного чата агент помнит только то, что нужно для продолжения запроса, выбора релиза и подтверждения плана.

В рабочей папке уже есть незакоммиченные правки ревью в `server/app.py`, `audio_upload.py`, `web/app.js`, `tests/test_server_edges.py`, `requirements-agent.txt` и `.gitignore`. Сверяйте свои изменения с этими правками. Codex проверит итог после передачи.

## Гоша — бэкенд нового чата

```text
Gosha — implement a clean New Chat flow and isolate conversations on
the FastAPI server. Own server/app.py and the server tests.

1. Define how the page creates a new chat and identifies that chat on
   /turns and /audio. Propose the payload to Pickles before wiring it.
   The server must issue the ID and start with an empty
   ConversationContext, no selected tracks, no pending plan and no
   upload offer. Creating a chat must leave other clients' chats intact.
2. Keep release selection, confirmation and upload offers scoped to
   the active chat. Consume an upload offer once. An answer or upload
   from one client must never change another client's context.
3. Coordinate capacity and cleanup with Dima. Make the 409 check atomic
   for concurrent requests that mutate the same chat. Keep any existing
   server-wide limit required by shared processing. Test turn/turn and
   turn/upload overlap, and verify a reset during an in-flight turn
   cannot write back into the new chat.
4. Confirm that invalid request bodies, provider errors and server logs
   do not expose API keys, tokens or upstream response bodies. Include
   SDK and asyncio diagnostics in this check. Keep
   Yandex authentication failures visible and retryable. Review the
   existing draft in app.py and test_server_edges.py.
5. Add or adapt tests with two independent clients. Cover different
   selected tracks, isolation of choices and upload offers, clean
   New Chat, plus an old confirmation rejected in the new chat. Report
   the final endpoint contract and test results. Leave changes for review.
```

## Пиклс — кнопка и переключение чатов в вебе

```text
Pickles — add New Chat to Katya's web interface. Own web/index.html
and web/app.js. Coordinate the session contract with Gosha.

1. Add a visible New Chat button in the chat area. Keep the existing
   layout and embedded artwork. On success, clear displayed messages,
   input, release and confirmation buttons, upload status, selected
   source/reference labels and player state.
2. Send the active chat ID with turns and uploads once the server
   contract is agreed. Handle page open and chat creation errors.
   Keep the current chat usable if creating a new one fails.
3. Scope every pending request to the chat that started it. Ignore
   responses from the previous chat after a switch, including upload
   completions. Preserve a same-chat release choice after HTTP 409
   so it can be retried.
4. Verify with mocks first, then with the local server: empty new
   chat, old player stopped, old responses ignored, and two browser
   tabs working independently. Report the changed files and results.
```

## Дима — аудиофайлы и ограничение хранилища

```text
Dima — review audio upload and file retention with Gosha. Own
audio_upload.py and tests/test_audio_upload.py. Agree on any server
changes with Gosha.

1. Review the existing FFmpeg draft. Preserve valid WAV/MP3/OGG
   uploads, reject corrupt and oversized files, and remove temporary
   files on failure. Confirm that upload decoding uses only the
   intended local input and has size, duration and timeout limits.
2. Define what owns each audio_id. A chat may use only the uploaded
   assets available to that chat. A new chat starts without previous
   selections. Agree with Gosha on what survives while an older chat
   is still open.
3. Agree on limits and cleanup for .local/server-data. Cover uploaded
   WAVs, catalogue WAVs, temporary downloads and mix results. Preserve
   assets used by live chats or the player and remove expired ones,
   including entries in the server's registry. Account for Windows
   files held open by playback. Never prune unrelated folders.
4. Use synthetic fixtures to verify valid audio, failed upload cleanup
   and retention across two chats. Document the limits and hand the
   server-side tests to Gosha for integration.
```

## Итоговое ревью

Codex проверяет согласованность контракта, запись серверных зависимостей в requirements и чистоту Git-индекса. После передачи командой прогоняет весь unittest и коммитит завершённые части в `anya`.
