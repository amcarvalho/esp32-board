"""Countdown: days until events entered on the settings page."""
import os
import sys
from datetime import date, datetime
from unittest import mock

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import clock, countdown, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401

DEC5 = datetime(2026, 12, 5, 10, 0, tzinfo=clock.LOCAL_TZ)
XMAS = {"name": "Christmas", "date": "2025-12-25", "yearly": True}
TRIP = {"name": "Lisbon trip", "date": "2027-03-14", "yearly": False}
GONE = {"name": "Concert", "date": "2026-11-01", "yearly": False}
BDAY = {"name": "Sam's birthday", "date": "1990-12-05", "yearly": True}


def found(*events, now=DEC5, led="today"):
    s = settings.normalize({"countdown": {"events": list(events), "led": led}})
    f = countdown.get_countdown(s, now)
    return f, countdown.countdown_led(f, s)


def test_next_first_then_the_rest():
    f, led = found(TRIP, XMAS, GONE)
    assert [(i["name"], i["days"], i["when"]) for i in f["items"]] == [("Christmas", 20, "20 days"),
                                                                       ("Lisbon trip", 99, "99 days")]
    assert f["items"][0]["date"] == "Fri 25 Dec" and led == "off"


def test_yearly_event_today_and_after():
    f, led = found(BDAY, XMAS)
    assert f["items"][0] == {"name": "Sam's birthday", "days": 0, "date": "Sat 5 Dec", "when": "Today"}
    assert led == countdown.TODAY_LED
    f, _ = found(BDAY, now=DEC5.replace(day=6))
    assert f["items"][0]["days"] == 364 and f["items"][0]["date"] == "Sun 5 Dec 2027"


def test_leap_day_birthday():
    e = {"name": "Leap", "date": "2000-02-29", "yearly": True}
    assert countdown.next_date(e, date(2027, 1, 1)) == date(2027, 2, 28)
    assert countdown.next_date(e, date(2028, 1, 1)) == date(2028, 2, 29)


def test_only_three_and_tomorrow():
    f, _ = found(XMAS, TRIP, BDAY, {"name": "Party", "date": "2026-12-06", "yearly": False})
    assert [i["when"] for i in f["items"]] == ["Today", "Tomorrow", "20 days"]


def test_notes():
    assert found()[0]["note"] == "Add events on the settings page"
    assert found(GONE)[0]["note"] == "No events coming up"


def test_saving_events_from_the_form(client):
    form = _form(countdown_shown="1", cd0_name=" Christmas ", cd0_date="2025-12-25", cd0_yearly="1",
                 cd1_name="Lisbon trip", cd1_date="2027-03-14", cd2_name="", cd2_date="", countdown_led="off")
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=form).status_code == 302
    cd = settings.load_settings(BOARD)["countdown"]
    assert cd["events"] == [XMAS, TRIP] and cd["led"] == "off"


def test_event_without_a_date_is_refused(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.post(PAGE, data=_form(countdown_shown="1", cd0_name="Party")).get_data(as_text=True)
    assert "Party: needs a name and a date." in html


def test_display_endpoint(client):
    s = settings.load_settings(BOARD)
    s["mode"], s["countdown"]["events"] = "countdown", [XMAS, BDAY]
    s["general"]["windows"] = [{"start": "00:00", "end": "23:59", "days": list(range(7))}]
    settings.save_settings(BOARD, s)
    with mock.patch.object(clock, "local_now", return_value=DEC5):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "countdown" and body["theme"] == "dark" and body["led"] == countdown.TODAY_LED
    assert [i["name"] for i in body["items"]] == ["Sam's birthday", "Christmas"]


def test_no_limit_on_events(client):
    fields = {}
    for i in range(12):
        fields[f"cd{i * 3}_name"], fields[f"cd{i * 3}_date"] = f"Event {i}", f"2027-01-{i + 1:02d}"
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=_form(countdown_shown="1", **fields)).status_code == 302
    events = settings.load_settings(BOARD)["countdown"]["events"]
    assert [e["name"] for e in events] == [f"Event {i}" for i in range(12)]  # in page order, gaps skipped
    html = client.get(PAGE).get_data(as_text=True)
    assert 'name="cd11_name" value="Event 11"' in html


def test_bad_saved_events_dropped():
    s = settings.normalize({"countdown": {"events": [XMAS, {"name": "x"}, "junk", {**TRIP, "yearly": "yes"}], "led": "?"}})
    assert s["countdown"]["events"] == [XMAS] and s["countdown"]["led"] == "today"
