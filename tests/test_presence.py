"""Phone nearby: the board reports what it hears; the server combines it
with the schedule, and passes on pairing and forgetting."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from datetime import datetime
from unittest import mock

import pytest
import requests

from esp32board import clock, presence, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401


@pytest.fixture(autouse=True)
def _empty():
    for d in (presence._REPORTS, presence._PAIR, presence._PAIRING):
        d.clear()
    yield


def setup(screen="schedule", **cfg):
    s = settings.load_settings(BOARD)
    s["mode"], s["general"]["screen"] = "clock", screen
    s["general"]["windows"] = [{"start": "07:00", "end": "23:00", "days": list(range(7))}]
    s["presence"].update(cfg)
    settings.save_settings(BOARD, s)


def check_in(client, query="", hour=12):
    with mock.patch.object(clock, "local_now", return_value=datetime(2026, 12, 14, hour, 0, tzinfo=clock.LOCAL_TZ)), \
            mock.patch.object(requests, "get", FakeTfl()):
        return client.get("/api/board/display" + query, headers=AUTH).get_json()


def test_without_phones_the_schedule_alone(client):
    setup()
    assert check_in(client)["screen"] == "on"                      # old firmware: says nothing
    assert check_in(client, "?phones=0&near=-1&seen=")["screen"] == "on"
    assert check_in(client, hour=3)["screen"] == "off"


def test_schedule_and_phone_by_default(client):
    setup()
    body = check_in(client, "?phones=1&near=4&seen=4:-60")
    assert body["screen"] == "on" and body["phone_rssi"] == -82
    assert check_in(client, "?phones=1&near=400&seen=2:-95")["screen"] == "off"   # heard, but only faintly lately
    assert check_in(client, "?phones=1&near=-1&seen=-1:0")["screen"] == "off"
    assert check_in(client, "?phones=1&near=4&seen=4:-60", hour=3)["screen"] == "off"   # near, outside the schedule


def test_away_time_and_modes(client):
    setup(away=2, close="desk")
    assert check_in(client, "?phones=2&near=110&seen=110:-65,-1:0")["screen"] == "on"
    assert check_in(client, "?phones=2&near=130&seen=130:-65,-1:0")["screen"] == "off"
    assert check_in(client)["phone_rssi"] == -70
    setup(mode="or")
    assert check_in(client, "?phones=1&near=4&seen=4:-60", hour=3)["screen"] == "on"
    assert check_in(client, "?phones=1&near=-1&seen=-1:0")["screen"] == "on"
    setup(mode="only", screen="always")
    assert check_in(client, "?phones=1&near=-1&seen=-1:0")["screen"] == "off"
    setup(mode="off")
    assert check_in(client, "?phones=1&near=-1&seen=-1:0")["screen"] == "on"


def test_a_stale_report_falls_back_to_the_schedule(client):
    setup()
    check_in(client, "?phones=1&near=-1&seen=-1:0")
    presence._REPORTS[BOARD]["at"] -= presence.STALE + 1
    assert presence.screen_on(BOARD, settings.load_settings(BOARD), True) is True


def test_pairing_and_forgetting_from_the_settings_page(client):
    setup()
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
        assert "Phone nearby" in html and "No phones paired." in html
        r = client.post(f"{PAGE}/phones/pair")
        assert r.status_code == 302 and "phones=pair" in r.headers["Location"]
        assert "Desk board 9QX4" in client.get(PAGE + "?phones=pair").get_data(as_text=True)
    assert check_in(client)["phone_pair"] == presence.PAIR_SECONDS
    assert "phone_pair" not in check_in(client)                   # once
    check_in(client, "?phones=2&near=30&seen=30:-60,7200:-85")
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
    assert "2 phones paired:" in html and "Phone 1: heard just now, strong signal" in html
    assert "Phone 2: heard 2 h ago, weak signal" in html and "Forget all phones" in html
    with mock.patch.object(requests, "get", FakeTfl()):
        client.post(f"{PAGE}/phones/forget")
        assert client.post(f"{PAGE}/phones/other").status_code == 404
    assert check_in(client)["phone_forget"] is True


def test_settings_are_saved_and_fixed(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=_form(presence_mode="or", presence_close="next", presence_away="15")).status_code == 302
    p = settings.load_settings(BOARD)["presence"]
    assert (p["mode"], p["close"], p["away"]) == ("or", "next", 15)
    assert settings.normalize({"presence": {"mode": "x", "close": "y", "away": 7}})["presence"] == \
        {"mode": "and", "close": "room", "away": 5}
