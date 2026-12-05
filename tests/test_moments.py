"""Moments: displays taking over the screen at set times, on match day and
kick-off, and on the day of a countdown event."""
import os
import sys
from datetime import datetime
from unittest import mock

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import clock, football, moments, settings
from test_football import ARS, FakeEspn
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=clock.LOCAL_TZ)


MON_1700, MON_1730, MON_2205 = at(7, 17), at(7, 17, 30), at(7, 22, 5)   # Monday 7 December
SUN_0730, SUN_1000, SUN_1640, SUN_1900 = at(6, 7, 30), at(6, 10), at(6, 16, 40), at(6, 19)  # derby 16:30
BINS = {"display": "bins", "start": "17:00", "end": "22:00", "days": [0], "wake": True}
TUBE = {"display": "tube", "start": "07:00", "end": "09:00", "days": list(range(7)), "wake": False}
RECYCLING = {"name": "Recycling", "colour": "blue", "every": 2, "next": "2026-12-08"}
BIRTHDAY = {"name": "Sam's birthday", "date": "1990-12-06", "yearly": True}


class Fake:
    """TfL, weather and ESPN."""
    def __init__(self):
        self.tfl, self.espn = FakeTfl(), FakeEspn()

    def __call__(self, url, params=None, headers=None, timeout=None):
        if url.startswith(football.BASE) or "espncdn" in url:
            return self.espn(url, params=params, headers=headers, timeout=timeout)
        return self.tfl(url, params=params, timeout=timeout)


@pytest.fixture(autouse=True)
def clean():
    moments.reset()
    football._CACHE.clear()
    yield


def setup(mode="bus", times=(), teams=(), events=(), rotation=("bus", "tube", "bins", "football", "countdown"), **auto):
    s = settings.load_settings(BOARD)
    s["mode"] = mode
    s["general"]["windows"] = [{"start": "07:00", "end": "09:00", "days": list(range(7))}]
    s["general"]["displays"] = list(rotation)
    s["moments"].update({"times": list(times)} | auto)
    s["bins"]["collections"] = [RECYCLING]
    s["football"]["teams"] = list(teams)
    s["countdown"]["events"] = list(events)
    settings.save_settings(BOARD, s)


def display(c, now, wake=False, fake=None):
    with mock.patch.object(clock, "local_now", return_value=now), mock.patch.object(requests, "get", fake or Fake()):
        return c.get("/api/board/display" + ("?wake=1" if wake else ""), headers=AUTH).get_json()


def boot(c, now):
    with mock.patch.object(clock, "local_now", return_value=now), mock.patch.object(requests, "get", Fake()):
        return c.post("/api/board/mode/next", headers=AUTH).get_json()["mode"]


def test_old_bin_reminder_becomes_a_moment():
    s = settings.normalize({"bins": {"windows": [{"start": "17:00", "end": "22:00", "days": [0]}, "junk"]}})
    assert s["moments"]["times"] == [BINS]
    assert "windows" not in s["bins"]
    kept = settings.normalize({"bins": {"windows": [{"start": "17:00", "end": "22:00", "days": [0]}]},
                               "moments": {"times": []}})
    assert kept["moments"]["times"] == []  # already moved: not again


def test_set_time_turns_the_screen_on_and_boot_goes_back(client):
    setup(times=[BINS])
    body = display(client, MON_1700)
    assert (body["mode"], body["screen"]) == ("bins", "on")
    assert settings.load_settings(BOARD)["mode"] == "bus"           # shown, not saved
    assert boot(client, MON_1730) == "bus"                          # dismissed: the usual display
    assert display(client, MON_1730, wake=True)["screen"] == "off"  # on its schedule (the press wakes it)
    assert boot(client, MON_1730) == "tube"                         # rotating as usual
    assert boot(client, MON_1730) == "bins"
    assert display(client, MON_1730, wake=True)["screen"] == "on"   # back on Bin day: stays on
    assert display(client, MON_2205)["screen"] == "off"             # after the moment


def test_dismissed_until_the_screen_next_comes_on(client):
    setup(times=[BINS])
    display(client, MON_1700)
    boot(client, MON_1700)
    assert display(client, MON_1730)["mode"] == "bus"   # off, and stays dismissed
    assert display(client, MON_1730.replace(minute=50))["screen"] == "off"
    body = display(client, MON_1730.replace(minute=55), wake=True)  # a button wake later on
    assert body["mode"] == "bins"


def test_boot_when_the_usual_display_is_the_moments_rotates_on(client):
    setup(mode="bins", times=[BINS])
    display(client, MON_1700)
    assert boot(client, MON_1700) == "countdown"  # the next in the rotation


def test_moment_without_a_screen_turn_on_follows_the_schedule(client):
    setup(times=[{**BINS, "wake": False}])
    body = display(client, MON_1700)
    assert (body["mode"], body["screen"]) == ("bins", "off")
    assert display(client, MON_1700, wake=True)["mode"] == "bins"   # shows when woken


def test_birthday_first_on_wake_then_tube_then_usual(client):
    setup(times=[TUBE], events=[BIRTHDAY])
    assert display(client, SUN_0730)["mode"] == "countdown"   # all-day moments first
    assert boot(client, SUN_0730) == "tube"
    assert display(client, SUN_0730)["mode"] == "tube"
    assert boot(client, SUN_0730) == "bus"
    assert display(client, SUN_0730)["mode"] == "bus"


def test_match_day_then_kick_off_again(client):
    setup(teams=[ARS])
    assert display(client, SUN_0730)["mode"] == "football"    # match day
    assert boot(client, SUN_0730) == "bus"
    assert display(client, SUN_0730)["mode"] == "bus"
    body = display(client, SUN_1640)                          # kick-off: new moment, screen on
    assert (body["mode"], body["screen"]) == ("football", "on")
    assert display(client, SUN_1900)["screen"] == "off"       # after full time


def test_with_the_screen_off_fixtures_are_looked_up_twice_a_day_at_most(client):
    setup(teams=[ARS])
    s = settings.load_settings(BOARD)
    fake = Fake()
    with mock.patch.object(requests, "get", fake):
        found = moments.active(s, SUN_1640, fetch=False)   # nothing cached yet: looked up
        n = len(fake.espn.calls)
        moments.active(s, SUN_1900, fetch=False)           # 2.5 hours later: from the cache
    assert [(m["display"], m["wake"]) for m in found] == [("football", True)]
    assert n == 2 and len(fake.espn.calls) == 2            # fixtures and results, once

def test_kick_off_moment_can_start_early(client):
    setup(teams=[ARS], match_day=False, kick_off_before=10)
    assert display(client, at(6, 16, 15))["screen"] == "off"     # 15 minutes before: not yet
    body = display(client, at(6, 16, 21))                         # 9 minutes before
    assert (body["mode"], body["screen"]) == ("football", "on")
    assert display(client, at(6, 18, 40))["screen"] == "on"      # until about full time (kick-off + 2h15)
    assert display(client, at(6, 18, 50))["screen"] == "off"


def test_newest_moment_first_and_boot_steps_back(client):
    setup(times=[{**BINS, "days": [6], "start": "16:00", "end": "22:00"}], teams=[ARS], match_day=False)
    assert display(client, at(6, 16, 10))["mode"] == "bins"
    assert display(client, SUN_1640)["mode"] == "football"   # kick-off is newer
    assert boot(client, SUN_1640) == "bins"
    assert boot(client, SUN_1640) == "bus"


def test_automatic_moments_can_be_turned_off(client):
    setup(teams=[ARS], events=[BIRTHDAY], match_day=False, kick_off=False, event_day=False)
    assert display(client, SUN_0730)["mode"] == "bus"
    assert display(client, SUN_1640)["screen"] == "off"


def test_a_note_still_comes_first(client):
    setup(times=[BINS])
    with mock.patch.object(requests, "get", FakeTfl()):
        client.post(PAGE + "/note", data={"note_text": "Bins!", "note_wake": "1"})
    assert display(client, MON_1700)["mode"] == "note"


def test_moments_from_the_form(client):
    form = _form(moments_shown="1", mt0_display="tube", mt0_start="07:00", mt0_end="09:00", mt0_days=["0", "1"],
                 mt5_display="bins", mt5_start="17:00", mt5_end="22:00", mt5_days=["0"], mt5_wake="1",
                 mt7_display="bus", mt7_start="", mt7_end="", moment_match_day="1", moment_event_day="1",
                 moment_kick_off_before="10")
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=form).status_code == 302
    m = settings.load_settings(BOARD)["moments"]
    assert m["times"] == [{**TUBE, "days": [0, 1]}, BINS]
    assert (m["match_day"], m["kick_off"], m["kick_off_wake"], m["event_day"]) == (True, False, False, True)
    assert m["kick_off_before"] == 10


def test_moment_without_days_is_refused(client):
    form = _form(moments_shown="1", mt0_display="tube", mt0_start="07:00", mt0_end="09:00")
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.post(PAGE, data=form).get_data(as_text=True)
    assert "Moment 1 (Tube status) needs at least one day." in html
