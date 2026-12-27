"""Notes on the board's screen, and each display's dark/light theme."""
import os
import sys
import time
from unittest import mock

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import boards, limits, notes, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh, sign_in  # noqa: F401


@pytest.fixture(autouse=True)
def no_limits():
    limits.reset()
    yield


def display(c, wake=False):
    with mock.patch.object(requests, "get", FakeTfl()):
        return c.get("/api/board/display" + ("?wake=1" if wake else ""), headers=AUTH).get_json()


def screen_off_schedule():
    s = settings.load_settings(BOARD)
    s["general"]["windows"] = [{"start": "09:00", "end": "10:00", "days": [0, 1, 2, 3, 4]}]
    settings.save_settings(BOARD, s)


# ---------- notes ----------

def test_note_takes_over_the_screen(client):
    resp = client.post(f"{PAGE}/note", data={"note_text": "Dinner’s in the oven 🍲", "note_from": "Sam", "note_wake": "1"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("?note=sent#note")
    body = display(client)
    assert body["mode"] == "note" and body["screen"] == "on" and body["led"] == "note"
    assert body["message"]["text"] == "Dinner's in the oven" and body["message"]["from"] == "Sam"
    assert len(body["message"]["time"]) == 5  # "HH:MM"
    assert body["items"] == []
    assert "on the screen until someone presses BOOT" in client.get(PAGE).get_data(as_text=True)


def test_note_wakes_the_screen_outside_the_schedule(client):
    screen_off_schedule()
    client.post(f"{PAGE}/note", data={"note_text": "Hi", "note_wake": "1"})
    assert display(client)["screen"] == "on"


def test_quiet_note_waits_for_the_screen(client):
    screen_off_schedule()
    client.post(f"{PAGE}/note", data={"note_text": "Hi"})  # box unticked
    body = display(client)
    assert body["screen"] == "off" and body["mode"] == "bus"
    assert display(client, wake=True)["mode"] == "note"


def test_boot_clears_the_note_and_keeps_the_display(client):
    client.post(f"{PAGE}/note", data={"note_text": "Hi", "note_wake": "1"})
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "bus"}
    assert notes.current(BOARD) is None
    assert display(client)["mode"] == "bus"
    # The next press rotates again.
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "tube"}


def test_note_removed_on_the_page(client):
    client.post(f"{PAGE}/note", data={"note_text": "Hi", "note_wake": "1"})
    client.post(f"{PAGE}/note/clear")
    assert notes.current(BOARD) is None and display(client)["mode"] == "bus"


def test_note_expires_after_a_day(client):
    notes.send(BOARD, "Old", now=time.time() - notes.NOTE_HOURS * 3600 - 1)
    assert display(client)["mode"] == "bus"
    assert notes.current(BOARD) is None


def test_empty_note_refused(client):
    resp = client.post(f"{PAGE}/note", data={"note_text": "  🍲  "})
    assert resp.headers["Location"].endswith("?note=empty#note")
    assert notes.current(BOARD) is None


def test_note_length_and_cleaning():
    assert notes.clean("a" * 200, notes.MAX_TEXT) == "a" * notes.MAX_TEXT
    assert notes.clean("Café — 5 min…\n  ok", 140) == "Café - 5 min... ok"


def test_notes_rate_limited(client):
    for _ in range(notes.PER_PERSON[0]):
        client.post(f"{PAGE}/note", data={"note_text": "Hi"})
    assert client.post(f"{PAGE}/note", data={"note_text": "Hi"}).headers["Location"].endswith("?note=limit#note")


def test_people_it_is_shared_with_can_send_notes(client):
    friend = sign_in(client, "friend@example.com")
    assert client.post(f"{PAGE}/note", data={"note_text": "Hi"}).status_code == 404
    boards.add_member(BOARD, friend)
    assert client.post(f"{PAGE}/note", data={"note_text": "Hi"}).status_code == 302
    assert notes.current(BOARD)["text"] == "Hi"


# ---------- themes ----------

def test_default_themes(client):
    s = settings.load_settings(BOARD)
    assert {m: s[m]["theme"] for m in settings.THEMED} == {"bus": "dark", "tube": "light", "train": "dark", "weather": "light", "air": "light", "sky": "dark", "iss": "dark", "bins": "dark", "countdown": "dark",
                                                          "football": "dark", "cycling": "dark", "f1": "dark", "invest": "dark", "exchange": "dark", "running": "dark", "history": "light", "headlines": "dark", "riddle": "light", "clock": "dark", "worldclock": "dark", "wifi": "dark"}
    assert display(client)["theme"] == "dark"


def test_theme_saved_from_the_form_and_sent(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        client.post(PAGE, data=_form(bus_theme="light", tube_theme="dark", weather_theme="nonsense"))
    s = settings.load_settings(BOARD)
    assert (s["bus"]["theme"], s["tube"]["theme"], s["weather"]["theme"]) == ("light", "dark", "light")
    assert display(client)["theme"] == "light"


def test_bad_saved_theme_repaired():
    assert settings.normalize({"tube": {"theme": "purple"}})["tube"]["theme"] == "light"


def test_page_shows_theme_choice(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
    assert 'name="bus_theme" value="dark" checked' in html
