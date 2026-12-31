"""Сквозные сценарии сведения без сети, GPU и музыки."""

import pytest

from ravix.mixing import parse_mix
from tests.conftest import login, make_chat
from tests.test_chat_audio import silent_wav


@pytest.mark.parametrize(("text", "wanted"), [
    ("Сведи", []),
    ("Соедини два трека", []),
    ("сведи А и Б", ["А", "Б"]),
    ("соедини Первый с треком Второй", ["Первый", "Второй"]),
    ("Соедини «Один и два» с «Три с половиной»", ["Один и два", "Три с половиной"]),
    ("Сведи:\n1. Север\n2. Юг", ["Север", "Юг"]),
    ("соедини с Юг", ["", "Юг"]),
    ("сделай переход из A в B", ["A", "B"]),
    ("сведения об исполнителе", None),
    ("найди композицию Сведи", None),
])
def test_command(text, wanted):
    assert parse_mix(text) == wanted


@pytest.fixture
def studio(client, monkeypatch):
    import ravix.main as main

    login(client)
    monkeypatch.setattr(main, "prepare_attachments", lambda files: [(silent_wav(), 1000) for _ in files])

    class Studio:
        def __init__(self):
            self.id = make_chat(client)

        def post(self, text="", **body):
            return client.post("/turns", json={"chat_id": self.id, "message": text, **body})

        def say(self, text, **body):
            reply = self.post(text, **body)
            assert reply.status_code == 200, reply.text
            return reply.json()["mix_draft"]

        def view(self):
            return client.get("/chats/" + self.id).json()

        def attach(self, *names, message=""):
            files = [("files", (name + ".wav", silent_wav(), "audio/wav")) for name in names]
            result = client.post(f"/chats/{self.id}/audio", files=files, data={"message": message})
            assert result.status_code == 200, result.text
            return result.json()["mix_draft"]

        def action(self, state, kind, index=None):
            reply = self.post(mix_action={"token": state["token"], "kind": kind, "index": index})
            assert reply.status_code == 200, reply.text
            return reply.json()["mix_draft"]

    return Studio()


def titles(draft):
    return [t and t["title"] for t in draft["tracks"]]


def test_empty_command_and_sequential_files(studio):
    assert studio.say("Сведи")["slot"] == 0
    assert titles(studio.attach("Волна")) == ["Волна", None]
    pair = studio.attach("Берег")
    assert pair["slot"] is None
    assert titles(pair) == ["Волна", "Берег"]
    swapped = studio.action(pair, "swap")
    assert titles(swapped) == ["Берег", "Волна"]
    assert studio.post(mix_action={"kind": "confirm", "token": pair["token"]}).status_code == 409
    assert studio.view()["mix_draft"] == swapped
    replacing = studio.action(swapped, "replace", 0)
    assert titles(replacing) == [None, "Волна"]
    assert titles(studio.attach("Порт")) == ["Порт", "Волна"]
    assert studio.say("отмена") is None


def test_single_file_and_title_in_another_chat(studio, client):
    offer = studio.attach("Север")
    assert offer["offer"]
    assert studio.action(offer, "cancel") is None
    old = studio.id
    studio.id = make_chat(client)
    ready = studio.attach("Юг", message="Соедини с Север")
    assert titles(ready) == ["Юг", "Север"]
    assert studio.view()["mix_draft"] == ready
    studio.id = old
    assert studio.view()["mix_draft"] is None
    assert titles(studio.say("сведи Север и Юг")) == ["Север", "Юг"]
    studio.say("отмена")
    client.cookies.clear()
    login(client)
    studio.id = make_chat(client)
    missing = studio.say("сведи Север и Юг")
    assert not missing["options"] and not any(missing["tracks"])


def test_by_name_and_player_version(studio):
    studio.attach("First", "Second")
    studio.say("Отмена")
    assert titles(studio.say("Соедини Second и First")) == ["Second", "First"]
    studio.say("Отмена")
    studio.attach("Left")
    studio.say("Отмена")
    studio.attach("Right")
    studio.say("Отмена")
    assert titles(studio.say("Сведи с Second", player_version=1)) == ["Left", "Second"]
    assert studio.post("Сведи с Second", player_version=999).status_code == 422


def test_ambiguous_names_and_typed_choice(studio):
    studio.attach("Город Live", "Город Studio")
    studio.say("Отмена")
    pair = studio.say("Сведи Город и Закат")
    assert len(pair["options"]) == 2 and pair["slot"] == 0
    assert studio.say("9")["options"] == pair["options"]
    second = studio.say("вторую")
    assert second["slot"] == 1
    assert titles(second) == [pair["options"][1]["title"], None]
    assert "Закат" in second["hint"]
    ready = studio.attach("Закат")
    assert titles(ready) == [pair["options"][1]["title"], "Закат"]
    assert not ready["options"]


def test_transition_error_can_retry_in_selected_order(studio, monkeypatch):
    import ravix.main as main

    state = studio.attach("Before", "After")
    state = studio.action(state, "swap")

    def unavailable(*paths):
        raise main.AudioPrepareError("Недостаточная длительность.")

    monkeypatch.setattr(main, "render_transition", unavailable)
    body = {"kind": "confirm", "token": state["token"]}
    assert studio.post(mix_action=body).status_code == 422
    assert studio.view()["mix_draft"] == state
    assert not any(e["type"] == "cover" for e in studio.view()["events"])
    monkeypatch.setattr(main, "render_transition", lambda a, b: (silent_wav(), 1500))
    assert studio.action(state, "confirm") is None
    event = studio.view()["events"][-1]
    assert event["title"] == "After → Before"
    assert event["result_audio_id"]
    assert studio.post(mix_action=body).status_code == 409
    assert len([e for e in studio.view()["events"] if e["type"] == "cover"]) == 1
