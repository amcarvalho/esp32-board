"""ISS passes: visible passes from a fixed orbit, cloud, the LED, the
moment that turns the screen on, and the display reply."""
import os
import sys
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest
import requests
from esp32board import clock, iss, moments, settings, sky
from test_settings import AUTH, BOARD, client, fresh  # noqa: F401

TLE = ["ISS (ZARYA)",
       "1 25544U 98067A   26339.97218382  .00008791  00000+0  16322-3 0  9994",
       "2 25544  51.6300 169.9286 0007317  99.4095 260.7721 15.49740666598388"]
LAT, LON = 51.50853, -0.12574
EARLY = datetime(2026, 12, 16, 6, 0, tzinfo=clock.LOCAL_TZ)   # a bright pass from about 07:12


def forecast(cloud=10):
    start = datetime(2026, 12, 15)
    times = [start + timedelta(hours=i) for i in range(96)]
    return {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in times], "cloud_cover": [cloud] * 96}


@pytest.fixture(autouse=True)
def clean():
    iss._PASSES.clear()
    iss._TLE.clear()
    iss._TLE.update(timestamp=1e18, lines=TLE)   # never stale: no outside call
    moments.reset()
    yield
    iss._TLE.clear()


def board(**moment):
    return settings.normalize({"iss": {"min_alt": 20}, "moments": moment})


def get(now=EARLY, cloud=10, s=None):
    with mock.patch.object(sky, "fetch_forecast", return_value=forecast(cloud)):
        return iss.get_iss(s or board(), now)


def test_passes_from_the_orbit():
    found = iss.passes(TLE, LAT, LON, EARLY, 20, hours=3)
    assert len(found) == 1
    p = found[0]
    assert p["start"].strftime("%H:%M") == "07:12" and p["alt"] >= 75
    assert (p["from"], p["to"]) == ("W", "E") and p["mag"] < -3
    assert p["start"] < p["peak"] < p["end"] and p["end"] - p["start"] < timedelta(minutes=12)


def test_daytime_passes_are_left_out():
    noon = datetime(2026, 12, 7, 8, 0, tzinfo=clock.LOCAL_TZ)   # passes all day, none in the dark
    assert iss.passes(TLE, LAT, LON, noon, 10, hours=8) == []


def test_the_display_lists_passes_with_cloud():
    found = get()
    first = found["items"][0]
    assert first["day"] == "Today" and first["time"] == "07:12" and first["from"] == "W" and first["to"] == "E"
    assert first["date"] == f"{EARLY:%a} {EARLY.day} {EARLY:%b}"
    assert first["clear"] is True and first["cloud"] == 10 and first["mag"].startswith("-3")
    assert found["next"]["in"] in ("In 1h 12m", "In 1h 13m") and found["next"]["status"] == "later" and 1 <= len(found["items"]) <= iss.SHOWN
    assert get(cloud=80)["items"][0]["clear"] is False


def test_led_before_and_during_a_pass():
    s = board()
    assert iss.iss_led(get(), s) == "off"
    soon = get(EARLY.replace(hour=7, minute=5))
    assert soon["next"]["status"] == "soon" and soon["next"]["in"].startswith("In ") and iss.iss_led(soon, s) == "amber"
    now = get(EARLY.replace(hour=7, minute=15))
    assert now["next"] == {"in": "Now", "status": "now"} and iss.iss_led(now, s) == "green"
    s["iss"]["led"] = "off"
    assert iss.iss_led(now, s) == "off"


def test_no_orbit_or_no_passes_say_so():
    iss._TLE.clear()
    with mock.patch.object(requests, "get", side_effect=requests.ConnectionError("down")):
        assert get()["note"] == "Can't get the ISS's orbit just now"
    iss._TLE.update(timestamp=1e18, lines=TLE)
    with mock.patch.object(iss, "passes", return_value=[]):
        assert get()["note"].startswith("No passes")


def test_a_clear_pass_turns_the_screen_on():
    s = board(iss_pass=True)
    at = EARLY.replace(hour=7, minute=9)
    with mock.patch.object(sky, "fetch_forecast", return_value=forecast(10)):
        assert moments.check_in(BOARD, s, False, now=EARLY) == (None, False, False)
        shown, on, visible = moments.check_in(BOARD, s, False, now=at)
    assert shown == "iss" and on and visible
    moments.reset()
    with mock.patch.object(sky, "fetch_forecast", return_value=forecast(90)):   # cloudy: stays off
        assert moments.check_in(BOARD, s, False, now=at) == (None, False, False)
    moments.reset()
    with mock.patch.object(sky, "fetch_forecast", return_value=forecast(10)):
        assert moments.check_in(BOARD, board(), False, now=at) == (None, False, False)   # not ticked


def test_passes_before_6am_only_if_asked():
    early = datetime(2026, 12, 15, 4, 50, tzinfo=clock.LOCAL_TZ)   # a pass from 04:51
    with mock.patch.object(sky, "fetch_forecast", return_value=forecast(10)):
        assert not moments.active(board(iss_pass=True) | {"iss": {"min_alt": 10, "led": "pass", "theme": "dark"}}, early)
        found = moments.active(settings.normalize({"iss": {"min_alt": 10}, "moments": {"iss_pass": True, "iss_night": True}}), early)
    assert [m["display"] for m in found] == ["iss"]


def test_display_endpoint(client):
    s = settings.load_settings(BOARD)
    s["mode"], s["general"]["screen"] = "iss", "always"
    settings.save_settings(BOARD, s)
    with mock.patch.object(clock, "local_now", return_value=EARLY.replace(hour=7, minute=10)), \
            mock.patch.object(sky, "fetch_forecast", return_value=forecast(10)):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "iss" and body["theme"] == "dark" and body["led"] == "amber"
    assert body["items"][0]["time"] == "07:12" and body["next"]["status"] == "soon" and body["red"] is False


def test_settings_from_the_form(client):
    from test_settings import PAGE, _form
    r = client.post(PAGE, data=_form(iss_min_alt="30", iss_led="off", moments_shown="1", moment_iss_pass="1"))
    assert r.status_code in (200, 302)
    s = settings.load_settings(BOARD)
    assert s["iss"]["min_alt"] == 30 and s["iss"]["led"] == "off" and s["moments"]["iss_pass"] and not s["moments"]["iss_night"]
