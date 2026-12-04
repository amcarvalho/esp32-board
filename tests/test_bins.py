"""Bin day: next collection, its reminder times, BOOT dismissing it."""
import os
import sys
from datetime import date, datetime
from unittest import mock

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import bins, clock, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401

TUE_1800 = datetime(2026, 12, 1, 18, 0, tzinfo=clock.LOCAL_TZ)   # a Tuesday evening
TUE_2130 = datetime(2026, 12, 1, 21, 30, tzinfo=clock.LOCAL_TZ)
RECYCLING = {"name": "Recycling", "colour": "blue", "every": 2, "next": "2026-12-02"}
FOOD = {"name": "Food waste", "colour": "green", "every": 1, "next": "2026-12-02"}
REFUSE = {"name": "General waste", "colour": "black", "every": 2, "next": "2026-12-09"}


@pytest.fixture(autouse=True)
def clean():
    bins.reset()
    yield


def use_bins(mode="bus", **cfg):
    s = settings.load_settings(BOARD)
    s["mode"] = mode
    s["general"]["windows"] = [{"start": "07:15", "end": "08:00", "days": [0, 1, 2, 3, 4]}]
    s["bins"].update({"collections": [RECYCLING, FOOD, REFUSE],
                      "windows": [{"start": "17:00", "end": "21:00", "days": [1]}]} | cfg)
    settings.save_settings(BOARD, s)


def display(c, now):
    with mock.patch.object(clock, "local_now", return_value=now), mock.patch.object(requests, "get", FakeTfl()):
        return c.get("/api/board/display", headers=AUTH).get_json()


def boot(c, now):
    with mock.patch.object(clock, "local_now", return_value=now):
        return c.post("/api/board/mode/next", headers=AUTH).get_json()


def test_next_collection_and_the_one_after():
    s = settings.normalize({"bins": {"collections": [RECYCLING, FOOD, REFUSE]}})
    found = bins.get_bins(s, TUE_1800)
    assert found["title"] == "Tomorrow" and found["date"] == "Wed 2 Dec"
    assert [i["name"] for i in found["items"]] == ["Recycling", "Food waste"]
    assert found["items"][0] == {"name": "Recycling", "colour": "#1F6FD1", "led": "#0050FF"}
    assert found["next"] == "Then Food waste + General waste · Wed 9 Dec"


def test_alternate_weeks_run_both_ways_from_the_date():
    c = {"name": "R", "colour": "blue", "every": 2, "next": "2026-12-09"}
    assert bins.next_date(c, date(2026, 12, 10)) == date(2026, 12, 23)
    assert bins.next_date(c, date(2026, 11, 20)) == date(2026, 11, 25)


def test_reminder_turns_the_screen_on_and_shows_bins(client):
    use_bins()
    body = display(client, TUE_1800)
    assert body["mode"] == "bins" and body["screen"] == "on"
    assert body["title"] == "Tomorrow" and body["led"] == "#0050FF" and body["theme"] == "dark"
    assert settings.load_settings(BOARD)["mode"] == "bus"  # the display showing isn't changed


def test_outside_the_reminder_the_board_is_as_usual(client):
    use_bins()
    body = display(client, TUE_2130)
    assert body["mode"] == "bus" and body["screen"] == "off"


def test_boot_hides_the_reminder_until_it_ends(client):
    use_bins()
    assert boot(client, TUE_1800) == {"mode": "bus"}  # dismissed, not rotated
    assert display(client, TUE_1800)["mode"] == "bus"
    next_week = datetime(2026, 12, 8, 17, 30, tzinfo=clock.LOCAL_TZ)
    assert display(client, next_week)["mode"] == "bins"


def test_no_bins_no_reminder(client):
    use_bins(collections=[])
    assert display(client, TUE_1800)["mode"] == "bus"


def test_bins_as_a_normal_display(client):
    use_bins(mode="bins", windows=[], led="off")
    body = display(client, datetime(2026, 11, 30, 7, 30, tzinfo=clock.LOCAL_TZ))
    assert body["mode"] == "bins" and body["title"] == "Wednesday" and body["led"] == "off"


def test_no_bins_entered_says_so(client):
    use_bins(mode="bins", collections=[], windows=[])
    body = display(client, datetime(2026, 11, 30, 7, 30, tzinfo=clock.LOCAL_TZ))
    assert body["items"] == [] and body["note"] == "Add your bins on the settings page"


def test_saving_bins_from_the_form(client):
    form = _form(bins_shown="1", bin0_name=" Recycling ", bin0_colour="blue", bin0_every="2", bin0_next="2026-12-02",
                 bin1_name="", binwin0_start="17:00", binwin0_end="21:00", binwin0_days=["1"], bins_led="colour")
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=form).status_code == 302
    b = settings.load_settings(BOARD)["bins"]
    assert b["collections"] == [{"name": "Recycling", "colour": "blue", "next": "2026-12-02", "every": 2}]
    assert b["windows"] == [{"start": "17:00", "end": "21:00", "days": [1]}]


def test_bin_without_a_date_is_refused(client):
    form = _form(bins_shown="1", bin0_name="Recycling", bin0_colour="blue", bin0_every="2", bin0_next="")
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.post(PAGE, data=form).get_data(as_text=True)
    assert "Recycling: pick a colour, how often, and the date of a collection." in html


def test_reminder_needs_days(client):
    form = _form(bins_shown="1", binwin0_start="17:00", binwin0_end="21:00")
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.post(PAGE, data=form).get_data(as_text=True)
    assert "Bin day reminder 1 needs at least one day." in html


def test_bad_saved_bins_are_dropped():
    s = settings.normalize({"bins": {"collections": [RECYCLING, {"name": "x"}, "junk"], "windows": ["junk"], "led": "?"}})
    assert s["bins"]["collections"] == [RECYCLING] and s["bins"]["windows"] == [] and s["bins"]["led"] == "colour"


def test_switching_back_to_bins_during_the_reminder_keeps_it_on(client):
    use_bins(windows=[{"start": "17:00", "end": "22:00", "days": [1]}])
    s = settings.load_settings(BOARD)
    s["general"]["displays"] = ["bus", "bins"]
    settings.save_settings(BOARD, s)
    assert boot(client, TUE_1800) == {"mode": "bus"}           # leaves the reminder
    assert display(client, TUE_1800)["screen"] == "off"        # normal: outside the schedule
    assert boot(client, TUE_1800) == {"mode": "bins"}          # back to Bin day
    body = display(client, TUE_1800)
    assert body["mode"] == "bins" and body["screen"] == "on"   # stays on
    assert display(client, TUE_2130.replace(hour=22, minute=5))["screen"] == "off"  # after the reminder time


def test_boot_on_a_reminder_when_bins_was_already_showing_moves_on(client):
    use_bins(mode="bins")
    s = settings.load_settings(BOARD)
    s["general"]["displays"] = ["bus", "tube", "bins"]
    settings.save_settings(BOARD, s)
    assert boot(client, TUE_1800) == {"mode": "bus"}
