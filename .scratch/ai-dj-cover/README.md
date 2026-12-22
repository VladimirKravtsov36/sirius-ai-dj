# AI DJ · Локальные задачи MVP

[Спецификация](spec.md) · [Критерии приёмки в браузере](spec.md#testing-decisions)

Начните с [задачи 01](issues/01-ravix-chats.md). После поиска музыки (02) можно параллельно делать уточнения (03) и первый кавер (04).

Ведём статусы и отмечаем критерии в файлах задач. Метка `ready-for-agent` означает, что задача описана. К работе можно приступать, когда завершены все задачи из **Blocked by**. Порядок работ определяют локальные зависимости. Номера GitHub приведены для сверки.

| Задача | Что завершить сначала | GitHub |
| --- | --- | --- |
| [01 · Открыть RAVIX по паролю и сохранять диалоги между запусками](issues/01-ravix-chats.md) | Можно начинать | [#6](https://github.com/VladimirKravtsov36/sirius-ai-dj/issues/6) |
| [02 · Найти песню через search_music и послушать оригинал](issues/02-music-search.md) | [01](issues/01-ravix-chats.md) | [#7](https://github.com/VladimirKravtsov36/sirius-ai-dj/issues/7) |
| [03 · Уточнять выбор релиза и продолжать запрос из истории](issues/03-track-selection.md) | [02](issues/02-music-search.md) | [#8](https://github.com/VladimirKravtsov36/sirius-ai-dj/issues/8) |
| [04 · Создать кавер по описанию и скачать WAV](issues/04-text-cover.md) | [02](issues/02-music-search.md) | [#9](https://github.com/VladimirKravtsov36/sirius-ai-dj/issues/9) |
| [05 · Сделать кавер в стиле второй записи](issues/05-reference-cover.md) | [03](issues/03-track-selection.md), [04](issues/04-text-cover.md) | [#10](https://github.com/VladimirKravtsov36/sirius-ai-dj/issues/10) |
| [06 · Запросить недостающие слова и завершить тот же кавер](issues/06-missing-lyrics.md) | [04](issues/04-text-cover.md) | [#11](https://github.com/VladimirKravtsov36/sirius-ai-dj/issues/11) |
| [07 · Сравнивать версии и дорабатывать выбранный кавер](issues/07-version-history.md) | [04](issues/04-text-cover.md) | [#12](https://github.com/VladimirKravtsov36/sirius-ai-dj/issues/12) |
| [08 · Менять роли треков, заменять и убирать референс в диалоге](issues/08-reference-controls.md) | [05](issues/05-reference-cover.md), [07](issues/07-version-history.md) | [#13](https://github.com/VladimirKravtsov36/sirius-ai-dj/issues/13) |
| [09 · Восстанавливать активную генерацию без повторного запуска GPU](issues/09-job-recovery.md) | [04](issues/04-text-cover.md) | [#14](https://github.com/VladimirKravtsov36/sirius-ai-dj/issues/14) |
| [10 · Показать ошибку и повторить неудачный кавер с прежними параметрами](issues/10-retry-generation.md) | [04](issues/04-text-cover.md) | [#15](https://github.com/VladimirKravtsov36/sirius-ai-dj/issues/15) |
| [11 · Развернуть MVP на RunPod и пройти браузерную приёмку](issues/11-runpod-acceptance.md) | [06](issues/06-missing-lyrics.md), [08](issues/08-reference-controls.md), [09](issues/09-job-recovery.md), [10](issues/10-retry-generation.md) | [#16](https://github.com/VladimirKravtsov36/sirius-ai-dj/issues/16) |

## После экспериментов с каверами

[12 · Единый пресет и скрытый подбор референса](issues/12-cover-preset.md) уточняет итоговые правила задач 04, 05, 07, 08 и 10. Старые протоколы приёмки описывают предыдущую версию.
