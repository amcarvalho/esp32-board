"""Auto-rotate: the displays in turn while the screen is on; notes and
moments first; BOOT restarts it; a double-click switches it on and off."""
import os
import sys
from unittest import mock

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import moments, rotation, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401

T0 = 1_800_000_000.0


@pytest.fixture(autouse=True)
def clean():
    rotation.reset()
    moments.reset()
    yield
    rotation.reset()  # the other files expect it off


def setup(rotate=True, every=5, mode="tube", displays=("tube", "weather", "clock"), screen="always"):
    s = settings.load_settings(BOARD)
    s["mode"] = mode
    s["general"].update(rotate=rotate, rotate_every=every, displays=list(displays), screen=screen)
    if screen == "schedule":
        s["general"]["windows"] = [{"start": "03:00", "end": "03:01", "days": [6]}]
    settings.save_settings(BOARD, s)


def display(c, t):
    with mock.patch.object(rotation, "_clock", return_value=t), mock.patch.object(requests, "get", FakeTfl()):
        return c.get("/api/board/display", headers=AUTH).get_json()


def boot(c, t):
    with mock.patch.object(rotation, "_clock", return_value=t), mock.patch.object(requests, "get", FakeTfl()):
        return c.post("/api/board/mode/next", headers=AUTH).get_json()["mode"]


def test_rotates_every_few_seconds_and_says_when_next(client):
    setup()
    body = display(client, T0)
    assert (body["mode"], body["rotate_in"]) == ("tube", 5)
    assert display(client, T0 + 2)["rotate_in"] == 3
    assert [display(client, T0 + t)["mode"] for t in (5, 10, 15)] == ["weather", "clock", "tube"]
    assert settings.load_settings(BOARD)["mode"] == "tube"   # the steps aren't saved


def test_off_by_default_and_no_rotate_in():
    assert settings.normalize({})["general"]["rotate"] is False


def test_rotation_off_sends_nothing(client):
    setup(rotate=False)
    assert "rotate_in" not in display(client, T0)


def test_boot_goes_on_from_the_display_on_screen_and_restarts(client):
    setup()
    display(client, T0)
    assert display(client, T0 + 6)["mode"] == "weather"
    assert boot(client, T0 + 7) == "clock"                  # next after the one on screen
    body = display(client, T0 + 7)
    assert (body["mode"], body["rotate_in"]) == ("clock", 5)  # a full interval
    assert display(client, T0 + 12)["mode"] == "tube"


def test_starts_from_the_usual_display_when_the_screen_comes_on(client):
    setup()
    display(client, T0)
    assert display(client, T0 + 6)["mode"] == "weather"
    setup(screen="schedule")
    assert display(client, T0 + 7)["screen"] == "off"
    setup()
    assert display(client, T0 + 100)["mode"] == "tube"


def test_empty_displays_are_skipped(client):
    setup(displays=("tube", "bins", "football", "clock"))   # no bins or teams set up
    display(client, T0)
    assert display(client, T0 + 5)["mode"] == "clock"


def test_a_moment_comes_first(client):
    setup()
    s = settings.load_settings(BOARD)
    s["moments"]["times"] = [{"display": "weather", "start": "00:00", "end": "23:59", "days": list(range(7)),
                              "wake": False}]
    settings.save_settings(BOARD, s)
    body = display(client, T0)
    assert body["mode"] == "weather" and "rotate_in" not in body
    boot(client, T0 + 1)                                     # dismissed: rotation carries on
    assert "rotate_in" in display(client, T0 + 2)


def test_a_note_comes_first(client):
    setup()
    with mock.patch.object(requests, "get", FakeTfl()):
        client.post(PAGE + "/note", data={"note_text": "Hi", "note_wake": "1"})
    assert display(client, T0)["mode"] == "note"


def test_double_click_switches_it_on_and_off(client):
    setup(rotate=False, every=30)
    assert client.post("/api/board/rotate", headers=AUTH).get_json() == {"rotate": True, "every": 30}
    assert settings.load_settings(BOARD)["general"]["rotate"] is True
    assert client.post("/api/board/rotate", headers=AUTH).get_json()["rotate"] is False


def test_from_the_settings_page(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        client.post(PAGE, data=_form(rotate="60"))
        g = settings.load_settings(BOARD)["general"]
        assert (g["rotate"], g["rotate_every"]) == (True, 60)
        client.post(PAGE, data=_form(rotate="0"))
    g = settings.load_settings(BOARD)["general"]
    assert (g["rotate"], g["rotate_every"]) == (False, 60)   # remembered for the double-click
    assert settings.normalize({"general": {"rotate_every": 7}})["general"]["rotate_every"] == 5


def test_wifi_code_starts_out_of_the_rotation(client):
    general = settings.load_settings(BOARD)["general"]
    assert "wifi" in general["order"] and "wifi" not in general["displays"]
    old = {"general": {"displays": ["bus"], "known_displays": [m for m in settings.MODES if m != "wifi"]}}
    assert "wifi" not in settings.normalize(old)["general"]["displays"]


def test_auto_rotate_skips_the_wifi_code_and_waits_on_it(client):
    s = settings.load_settings(BOARD)
    s["mode"] = "tube"
    s["general"].update(screen="always", rotate=True, rotate_every=10, displays=["tube", "history", "wifi"],
                        order=settings.full_order(["tube", "history", "wifi"]))
    settings.save_settings(BOARD, s)
    assert rotation.order(s) == ["tube", "history"]
    assert display(client, 1000)["mode"] == "tube"
    # BOOT steps onto it, and it stays there, however long it takes to scan.
    assert boot(client, 1001) == "history"
    assert boot(client, 1002) == "wifi"
    for t in (1003, 1100, 5000):
        body = display(client, t)
        assert body["mode"] == "wifi" and "rotate_in" not in body
        assert body["items"] == [] and body["led"] == "off"
    # The next press carries on with the rotation.
    assert boot(client, 5001) == "tube"
    assert display(client, 5002)["rotate_in"] > 0
