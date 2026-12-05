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
    assert c == {"face": "digits", "hours": 12, "date": False, "brightness": 10, "theme": "light"}


def test_odd_clock_settings_are_repaired():
    c = settings.normalize({"clock": {"hours": 13, "brightness": 7, "date": False}})["clock"]
    assert c == {"face": "digits", "hours": 24, "date": False, "brightness": 100, "theme": "dark"}


def test_page_shows_the_clock_section(client):
    html = client.get(PAGE).get_data(as_text=True)
    assert "⏰ Clock" in html and 'name="clock_brightness"' in html


# ---------- the words face ----------
from datetime import datetime  # noqa: E402

from esp32board import clock, clockface  # noqa: E402


def at(month, day, hour, minute=0):
    return datetime(2026, month, day, hour, minute, tzinfo=clock.LOCAL_TZ)


def test_words_face_sends_a_line_and_the_sun(client):
    s = settings.load_settings(BOARD)
    s.update(mode="clock")
    s["general"]["screen"] = "always"
    s["clock"]["face"] = "words"
    settings.save_settings(BOARD, s)
    with mock.patch.object(clock, "local_now", return_value=at(12, 2, 15, 30)):  # a Wednesday
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["face"] == "words"
    assert body["quip"] in ("Kettle on?", "Time for a cuppa")
    assert (body["sunrise"], body["sunset"]) == ("07:44", "15:55")  # London (almanac: 07:45, 15:53)


def test_digits_face_sends_no_extras():
    s = settings.normalize({})
    assert clockface.get_face(s, at(12, 5, 13)) == {"face": "digits"}


def test_sun_times_are_close_to_the_almanac():
    rise, sett = clockface.sun_times(51.5, -0.13, at(6, 21, 12).date())
    assert (rise.strftime("%H:%M"), sett.strftime("%H:%M")) in {("04:42", "21:21"), ("04:43", "21:21")}
    assert clockface.sun_times(78.2, 15.6, at(6, 21, 12).date()) is None  # Svalbard: midnight sun


def test_quips_for_special_days():
    s = settings.normalize({"countdown": {"events": [{"name": "Sam", "date": "1990-12-05", "yearly": True}]}})
    assert clockface.quip(s, at(12, 5, 9)) == "Big day: Sam"
    assert clockface.quip(s, at(12, 25, 9)) == "Merry Christmas!"
    plain = settings.normalize({})
    assert clockface.quip(plain, at(12, 4, 18)) == "Friday. Finally."
    assert clockface.quip(plain, at(12, 7, 8)) == "Monday. Be brave."
    assert clockface.quip(plain, at(12, 6, 8)) in clockface.WEEKEND_MORNING
    assert all(clockface.quip(plain, at(12, 2, h)) for h in range(24))  # always something


def test_face_from_the_form(client):
    form = _form(clock_shown="1", clock_face="words")
    with mock.patch.object(requests, "get", FakeTfl()):
        client.post(PAGE, data=form)
    assert settings.load_settings(BOARD)["clock"]["face"] == "words"
    assert settings.normalize({"clock": {"face": "sundial"}})["clock"]["face"] == "digits"


# ---------- the weather face ----------
from esp32board import weather  # noqa: E402


def test_weather_face_sends_today(client):
    weather._WEATHER_CACHE.clear()
    s = settings.load_settings(BOARD)
    s.update(mode="clock")
    s["general"]["screen"] = "always"
    s["clock"]["face"] = "weather"
    settings.save_settings(BOARD, s)
    with mock.patch.object(clock, "local_now", return_value=at(11, 29, 20)), \
            mock.patch.object(weather, "_local_hour", return_value=20), \
            mock.patch.object(requests, "get", FakeTfl()):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["face"] == "weather"
    assert body["weather"] == {"now": 15, "high": 16, "low": 8, "icon": "partly", "summary": "Partly cloudy",
                               "rain": 10, "night": True}


def test_weather_face_without_a_forecast_sends_none():
    s = settings.normalize({"clock": {"face": "weather"}})
    with mock.patch.object(weather, "fetch_forecast", return_value=None):
        assert clockface.get_face(s, at(12, 5, 13)) == {"face": "weather"}


def test_holding_boot_on_the_clock_changes_the_face(client):
    faces = []
    for _ in range(3):
        faces.append(client.post("/api/board/hold?mode=clock", headers=AUTH).get_json()["face"])
    assert faces == ["words", "weather", "digits"]
    assert settings.load_settings(BOARD)["clock"]["face"] == "digits"  # saved: the page shows it


def test_holding_boot_elsewhere_does_nothing(client):
    assert client.post("/api/board/hold?mode=bus", headers=AUTH).get_json()["done"] is False


def test_holding_boot_on_tube_switches_1_and_3_lines(client):
    assert settings.load_settings(BOARD)["tube"]["layout"] == 3
    reply = client.post("/api/board/hold?mode=tube", headers=AUTH).get_json()
    assert reply == {"mode": "tube", "layout": 1, "done": True}
    assert settings.load_settings(BOARD)["tube"]["layout"] == 1  # saved: the page shows it
    assert client.post("/api/board/hold?mode=tube", headers=AUTH).get_json()["layout"] == 3
    assert settings.load_settings(BOARD)["tube"]["layout"] == 3
