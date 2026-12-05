"""The clock display: the board keeps the time; the server says how to show it."""
import os
import sys
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401


def test_clock_display_sends_how_to_show_it(client):
    s = settings.load_settings(BOARD)
    s["mode"] = "clock"
    s["general"]["screen"] = "always"
    settings.save_settings(BOARD, s)
    body = client.get("/api/board/display", headers=AUTH).get_json()
    assert (body["mode"], body["led"], body["theme"], body["items"]) == ("clock", "off", "dark", [])
    assert (body["hours"], body["date"], body["brightness"]) == (24, True, 100)


def test_clock_settings_from_the_form(client):
    form = _form(clock_shown="1", clock_hours="12", clock_brightness="10", clock_theme="light")
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=form).status_code == 302
    c = settings.load_settings(BOARD)["clock"]
    assert c == {"hours": 12, "date": False, "brightness": 10, "theme": "light"}


def test_odd_clock_settings_are_repaired():
    c = settings.normalize({"clock": {"hours": 13, "brightness": 7, "date": False}})["clock"]
    assert c == {"hours": 24, "date": False, "brightness": 100, "theme": "dark"}


def test_page_shows_the_clock_section(client):
    html = client.get(PAGE).get_data(as_text=True)
    assert "⏰ Clock" in html and 'name="clock_brightness"' in html
