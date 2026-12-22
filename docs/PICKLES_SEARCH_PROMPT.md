# Задание для Пиклса — приёмка поиска в веб-чате

```text
Pickles — verify the search-only chat in D:\My_VSCode_projects\AI_DJ.
Read web/index.html, web/app.js and the /chats, /turns and /audio routes
in server/app.py. Use AI_DJ_AGENT=search for manual checks.

The browser must create a chat with POST /chats, then send the returned
chat_id with every turn and multipart upload. A track-choice button
must send its number to that same chat. A ready response can include
track and result_audio_id together. In that case the player must load
GET /audio/{result_audio_id} and label the result as the original.
If the server returns a track without playable audio, show result_note.

Verify initial page load, catalogue search with several releases,
clicking a result, playing the original, New Chat, and recoverable
errors. Include a late response from the previous chat and verify it
does not replace the new chat's state. Use mocked responses for
automated frontend tests. The search-only path must not use a model.

Report the URL you tested, the request and response shape for each
step, and anything that still fails. Limit edits to the web and its
frontend tests unless the backend owner agrees to a contract change.
```
