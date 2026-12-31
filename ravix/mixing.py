"""Два слота сведения. Клиент передаёт номера, пути берём только из личного хранилища."""

from __future__ import annotations

import re
from enum import Enum
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from agent.session import choice_number
from .storage.files import Storage, new_id

_COMMAND = re.compile(
    r"^(?:пожалуйста[,\s]+)?(?:сведи(?:те)?|соедини(?:те)?|объедини(?:те)?|смешай(?:те)?|"
    r"сделай(?:те)?\s+(?:переход|микс|сведение)|микс|mix)(?=$|[\s:,.!])[\s:,.!]*",
    re.I,
)
_PREFIX = re.compile(
    r"^(?:(?:эти |два |две |мои )*(?:трек(?:и|а|ом)?|песн[ияю]|песней|запис[ьи]|"
    r"композици[ию]|файлы?)|из)(?:\s*:\s*|\s+|$)", re.I,
)
_QUOTED = re.compile(r'«([^»]+)»|"([^"]+)"|“([^”]+)”')
_CURRENT = {"этот", "этот трек", "его", "эту", "эту песню", "текущий", "текущий трек", "выбранный трек"}
_ORDERS = {"сведи", "соедини", "свести", "запусти сведение"}
_CANCEL = {"отмена", "отмени", "отмени сведение", "отменить", "стоп"}
Track = dict[str, Any]


class MixStep(Enum):
    CONFIRM = "confirm"


def _clean(title: str) -> str:
    return _PREFIX.sub("", title.strip()).strip(' «»"“”.,!')


def parse_mix(message: str) -> list[str] | None:
    match = _COMMAND.match(message)
    if not match:
        return None
    rest = _clean(message[match.end():])
    rest = re.sub(r"^\d+[.)]\s*", "", rest)
    if not rest or rest.casefold() in {"2 трека", "2 песни", "два трека", "две песни", "их", "их вместе", "оба", "эти два", "вместе"}:
        return []
    quoted = [next(part for part in m.groups() if part) for m in _QUOTED.finditer(message)]
    if len(quoted) > 2:
        raise HTTPException(422, "Для перехода выберите ровно две записи.")
    if len(quoted) == 2:
        return quoted
    parts = re.split(r"(?:\s*(?:\n+|→|->|;|\+|\s+затем\s+)\s*|\s+(?:и|с|со|в)\s+|,\s*)",
                     rest, maxsplit=1, flags=re.I)
    if len(parts) == 1 and re.match(r"^(?:со?|и)\s+", rest, re.I):
        return ["", re.sub(r"^(?:со?|и)\s+", "", rest, flags=re.I)]
    return [_clean(re.sub(r"^\d+[.)]\s*", "", part)) for part in parts]


def _key(value: str) -> str:
    return " ".join(re.findall(r"\w+", value.casefold().replace("ё", "е").replace("_", " ")))


def draft() -> dict:
    return {"tracks": [None, None], "queries": ["", ""], "slot": 0, "options": [], "offer": False}


def public_draft(state: dict | None) -> dict | None:
    if state is None:
        return None

    def label(track):
        return {key: track[key] for key in ("title", "durationSec", "version", "chat")} if track else None
    return {
        "token": state["token"], "tracks": [label(track) for track in state["tracks"]],
        "slot": state["slot"], "options": [label(track) for track in state["options"]],
        "hint": state["hint"], "offer": state["offer"],
    }


def _track(event: dict, version: int, title: str) -> Track:
    return {"id": event["result_audio_id"], "title": event.get("title") or f"Версия {version}",
            "durationSec": event.get("durationSec"), "version": version, "chat": title,
            "artists": event.get("artists") or []}


def versions(chat: dict) -> list[Track]:
    ready = [e for e in chat.get("events", []) if e.get("type") == "cover"
             and e.get("status") == "done" and e.get("result_audio_id")]
    return [_track(e, n, chat["title"]) for n, e in enumerate(ready, 1)]


def _library(storage: Storage, sid: str, chat: dict):
    # В выдаче только файлы текущей сессии, в том числе исходники прошлых переходов.
    seen = set()
    for item in storage.list_chats(sid):
        state = chat if item["id"] == chat["id"] else storage.load_chat(sid, item["id"])
        if not state:
            continue
        for track in [*reversed(versions(state)), *state.get("mix_inputs", [])]:
            if track["id"] not in seen:
                seen.add(track["id"])
                yield track


def _matches(query: str, tracks: list[Track]) -> list[Track]:
    key = _key(query)
    if not key:
        return []
    exact, partial = [], []
    for track in tracks:
        title = _key(track["title"])
        full = _key(" ".join([*track["artists"], track["title"]]))
        if key in (title, full):
            exact.append(track)
        elif all(word in full.split() for word in key.split()):
            partial.append(track)
    return (exact or partial)[:10]


def select_next(state: dict, storage: Storage, sid: str, chat: dict) -> None:
    state.update(token=new_id("draft"), options=[], offer=False)
    tracks = state["tracks"]
    library = None
    for index, track in enumerate(tracks):
        if track:
            continue
        state["slot"] = index
        query = state["queries"][index]
        role = "первый" if index == 0 else "второй"
        if not query:
            state["hint"] = f"Укажите {role} трек по названию или прикрепите файл."
            return
        if library is None:
            library = list(_library(storage, sid, chat))
        options = _matches(query, library)
        if len(options) == 1:
            tracks[index] = options[0]
            continue
        state["options"] = options
        state["hint"] = (f"Выберите {role} трек из списка." if options else
                         f"«{query}» нет в ваших записях. Прикрепите файл или уточните название.")
        return
    state.update(slot=None, hint="Проверьте порядок треков перед сведением.")


def start(chat: dict, queries: list[str], player_version: int | None, storage: Storage, sid: str) -> None:
    previous = chat.get("mix_draft")
    state = draft()
    if previous and (not queries or not queries[0]):
        state["tracks"] = previous["tracks"].copy()
    for index, name in enumerate(queries):
        if name.casefold() in _CURRENT or (index == 0 and not name):
            tracks = versions(chat)
            if player_version is not None and (type(player_version) is not int or not 1 <= player_version <= len(tracks)):
                raise HTTPException(422, "Выбранная версия недоступна в этом чате.")
            if player_version:
                state["tracks"][index] = tracks[player_version - 1]
            elif tracks and not state["tracks"][index]:
                state["tracks"][index] = tracks[-1]
        elif name:
            state["queries"][index] = name
            state["tracks"][index] = None
    chat["mix_draft"] = state
    select_next(state, storage, sid, chat)


def add_files(chat: dict, records: list[Track], message: str, storage: Storage, sid: str) -> None:
    previous = chat.get("mix_draft")
    state = draft()
    queries = parse_mix(message)
    if len(records) == 2:
        state["tracks"] = records.copy()
    else:
        if previous and previous["slot"] is not None:
            state = previous
        slot = state["slot"] or 0
        state["tracks"][slot] = records[0]
        state["queries"][slot] = ""
        if queries:
            partner = queries[-1]
            if len(queries) == 2 and _key(queries[1]) == _key(records[0]["title"]):
                state["tracks"] = [None, records[0]]
                state["queries"] = [queries[0], ""]
            elif partner and _key(partner) != _key(records[0]["title"]):
                state["queries"][1 - slot] = partner
                state["tracks"][1 - slot] = None
    chat["mix_draft"] = state
    select_next(state, storage, sid, chat)
    if len(records) == 1 and (not previous or previous["slot"] is None) and queries is None:
        state.update(offer=True, hint="Добавить второй трек для сведения?")


def interpret(chat: dict, text: str, action: dict | None, player_version: int | None,
              storage: Storage, sid: str) -> str | MixStep | None:
    """Вернуть None для обычного диалога, confirm для запуска, иначе подпись хода."""
    state = chat.get("mix_draft")
    key = text.casefold().strip(" .!")
    if action is not None:
        if not isinstance(action, dict) or not state or state["token"] != action.get("token"):
            raise HTTPException(409, "Выбор изменился. Откройте актуальную карточку.")
        kind, index = action.get("kind"), action.get("index")
    elif state and key in _CANCEL:
        kind, index = "cancel", None
    elif state and key in {"поменяй местами", "поменять местами", "наоборот"}:
        kind, index = "swap", None
    elif state and key in _ORDERS and all(state["tracks"]):
        kind, index = "confirm", None
    elif (queries := parse_mix(text)) is not None:
        start(chat, queries, player_version, storage, sid)
        return text
    elif state and state["slot"] is not None and (not state["offer"] or key.startswith(("с ", "со ", "и "))):
        number = choice_number(text)
        if number is not None and state["options"]:
            kind, index = "pick", number - 1
        else:
            state["queries"][state["slot"]] = _clean(re.sub(r"^(?:со?|и)\s+", "", text, flags=re.I))
            select_next(state, storage, sid, chat)
            return text
    elif state and not state["offer"]:
        state.update(hint="Нажмите «Свести» или замените запись в карточке.", token=new_id("draft"))
        return text
    else:
        chat.pop("mix_draft", None)
        return None

    if kind == "cancel":
        chat.pop("mix_draft")
        return "Отменить сведение"
    if kind == "confirm":
        if not all(state["tracks"]):
            raise HTTPException(422, "Сначала выберите обе записи.")
        return MixStep.CONFIRM
    if kind == "add" and state["offer"]:
        label = "Добавить второй трек"
    elif kind == "swap" and all(state["tracks"]):
        state["tracks"].reverse()
        state["queries"].reverse()
        label = "Поменять местами"
    elif kind == "replace" and type(index) is int and index in (0, 1):
        state["tracks"][index] = None
        state["queries"][index] = ""
        label = "Заменить " + ("первую запись" if index == 0 else "вторую запись")
    elif kind == "pick" and type(index) is int and state["slot"] is not None:
        if not 0 <= index < len(state["options"]):
            state.update(token=new_id("draft"), hint="Нет такого номера. Выберите вариант из списка.")
            return text or "Другой вариант"
        selected = state["options"][index]
        state["tracks"][state["slot"]] = selected
        label = selected["title"]
        if selected["version"]:
            label += " · версия " + str(selected["version"])
    else:
        raise HTTPException(422, "Действие недоступно.")
    select_next(state, storage, sid, chat)
    return label


def owned_audio(storage: Storage, sid: str, track: Track) -> Path:
    item = storage.get_generation(track["id"])
    if not item or item.get("sid") != sid or not item.get("audio_path"):
        raise HTTPException(422, "Запись недоступна. Замените её в карточке.")
    path = Path(item["audio_path"])
    if not path.is_file():
        raise HTTPException(422, "Файл недоступен. Замените его в карточке.")
    return path
