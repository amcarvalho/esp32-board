"""Flight: searching, following a flight, and what the board shows."""
import json
import os
import sys
from datetime import datetime, timezone
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest
import requests

from esp32board import clock, flight, limits, presence, rotation, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, client, fresh, london, sign_in  # noqa: F401

KEY = "adb-key-0123456789"


def t(local, utc):
    return {"local": f"2026-11-30 {local}+00:00", "utc": f"2026-11-30 {utc}Z"}


def airport(iata, city):
    return {"iata": iata, "icao": "X" + iata, "name": city + " Airport", "shortName": city, "municipalityName": city}


def departure(number, dep_at, arr, arr_at, status="Expected"):
    return {"number": number, "callSign": "X", "status": status, "airline": {"name": "TAP Air Portugal"},
            "departure": {"airport": airport("OPO", "Porto"), "scheduledTime": t(dep_at, dep_at)},
            "arrival": {"airport": airport(arr, "London"), "scheduledTime": t(arr_at, arr_at)}}


BOARD_AM = [departure("TP 1336", "10:30", "LGW", "13:05"), departure("FR 8355", "09:15", "STN", "11:50"),
            departure("U2 8162", "06:40", "LGW", "09:15", "Departed")]
BOARD_PM = [departure("TP 1338", "18:20", "LGW", "20:55")]


def status_flight(status="Expected", dep_rev=None, runway=None, arr_rev=None, location=None):
    dep = {"airport": airport("OPO", "Porto"), "scheduledTime": t("10:30", "10:30")}
    arr = {"airport": airport("LGW", "London"), "scheduledTime": t("13:05", "13:05")}
    if dep_rev:
        dep["revisedTime"] = t(dep_rev, dep_rev)
    if runway:
        dep["runwayTime"] = t(runway, runway)
    if arr_rev:
        arr["revisedTime"] = t(arr_rev, arr_rev)
    f = {"number": "TP 1336", "status": status, "airline": {"name": "TAP Air Portugal"},
         "aircraft": {"model": "Airbus A320"}, "departure": dep, "arrival": arr}
    if location:
        f["location"] = location
    return f


class FakeADB:
    def __init__(self, status=None, code=200):
        self.status, self.code, self.calls = status, code, []

    def __call__(self, url, params=None, headers=None, timeout=None, allow_redirects=True, **kw):
        if "aerodatabox" not in url:
            return FakeTfl()(url, params=params, timeout=timeout)
        assert headers["X-RapidAPI-Key"] == KEY
        self.calls.append(url)
        resp = mock.Mock()
        resp.status_code = self.code
        if "/flights/airports/" in url:
            resp.json.return_value = {"departures": BOARD_AM if url.endswith("T11:59") else BOARD_PM}
        else:
            resp.json.return_value = [self.status or status_flight()]
        return resp


@pytest.fixture(autouse=True)
def _env():
    flight._SEARCH.clear()
    flight._STATUS.clear()
    limits.reset()
    rotation.reset()
    with mock.patch.dict(os.environ, {"AERODATABOX": KEY}):
        yield
    presence._REPORTS.clear()  # a phone that's away would turn the screen off in other tests


def _always_on():
    s = settings.load_settings(BOARD)
    s["general"]["screen"] = "always"
    settings.save_settings(BOARD, s)


# ---------- the page ----------

def test_search_lists_flights_to_that_airport_by_time(client):
    fake = FakeADB()
    with mock.patch.object(requests, "get", fake):
        body = client.get(PAGE + "/flight/search?from=opo&to=lgw&day=1").get_json()
    assert body["date"] == "2026-12-01"
    assert [(f["number"], f["departs"], f["arrives"]) for f in body["flights"]] == [
        ("U28162", "06:40", "09:15"), ("TP1336", "10:30", "13:05"),
        ("TP1338", "18:20", "20:55")]
    assert body["flights"][0]["status"] == "Departed" and body["flights"][1]["label"] == "TP 1336"
    assert len(fake.calls) == 2 and "/flights/airports/iata/OPO/2026-12-01T00:00/2026-12-01T11:59" in fake.calls[0]
    with mock.patch.object(requests, "get", fake):
        client.get(PAGE + "/flight/search?from=OPO&to=LGW&day=1")
    assert len(fake.calls) == 2  # cached


def test_search_today_skips_the_morning_once_it_has_gone(client):
    fake = FakeADB()
    with mock.patch.object(requests, "get", fake), \
         mock.patch.object(clock, "local_now", return_value=london(2026, 11, 30, 14, 0)):
        body = client.get(PAGE + "/flight/search?from=OPO&to=LGW").get_json()
    assert [f["number"] for f in body["flights"]] == ["TP1338"] and len(fake.calls) == 1


def test_search_checks_airports_and_limits(client):
    assert "3-letter" in client.get(PAGE + "/flight/search?from=PORTO&to=LGW").get_json()["error"]
    with mock.patch.object(requests, "get", FakeADB()):
        for _ in range(flight.SEARCHES[0]):
            client.get(PAGE + "/flight/search?from=OPO&to=LGW")
        assert "a lot of searches" in client.get(PAGE + "/flight/search?from=OPO&to=LGW").get_json()["error"]


def test_search_without_a_key(client):
    with mock.patch.dict(os.environ, {"AERODATABOX": ""}):
        assert "isn't set up" in client.get(PAGE + "/flight/search?from=OPO&to=LGW").get_json()["error"]
        assert "Flight data isn't set up on this server yet" in client.get(PAGE).get_data(as_text=True)


def test_rejected_key_is_explained(client):
    with mock.patch.object(requests, "get", FakeADB(code=403)):
        body = client.get(PAGE + "/flight/search?from=OPO&to=LGW").get_json()
    assert "didn't accept the server's key" in body["error"] and KEY not in json.dumps(body)


def test_anyone_shared_can_follow_and_stop(client):
    client.post(PAGE + "/share", data={"email": "partner@example.com"})
    sign_in(client, "partner@example.com")
    resp = client.post(PAGE + "/flight/track", data={"number": "tp 1336", "day": "0", "from": "OPO", "to": "LGW"})
    assert resp.status_code == 302 and "flight=tracking" in resp.location
    rec = flight.current(BOARD)
    assert (rec["number"], rec["date"], rec["dep"], rec["arr"], rec["showing"]) == ("TP1336", "2026-11-30", "OPO", "LGW", True)
    assert "TP1336 · OPO → LGW" in client.get(PAGE).get_data(as_text=True)
    assert client.post(PAGE + "/flight/stop").status_code == 302 and flight.current(BOARD) is None


def test_bad_number(client):
    resp = client.post(PAGE + "/flight/track", data={"number": "hello world"})
    assert "flight=bad" in resp.location and flight.current(BOARD) is None


def test_settings_page_save_keeps_the_flight(client):
    flight.track(BOARD, "TP1336", london(2026, 11, 30, 7, 0).date())
    s = settings.load_settings(BOARD)
    settings.save_settings(BOARD, s)
    assert flight.current(BOARD)["number"] == "TP1336"


def test_removing_the_board_stops_it(client):
    flight.track(BOARD, "TP1336", london(2026, 11, 30, 7, 0).date())
    assert client.post(PAGE + "/remove").status_code == 200
    assert flight.current(BOARD) is None


# ---------- the board ----------

def _follow():
    flight.track(BOARD, "TP1336", london(2026, 11, 30, 7, 0).date(), "OPO", "LGW")
    _always_on()


def test_board_switches_to_the_flight(client):
    _follow()
    fake = FakeADB()
    with mock.patch.object(requests, "get", fake):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "flight" and body["title"] == "Flight TP1336"
    assert body["items"] == []  # the board needs the list, even empty
    assert (body["status"], body["kind"], body["led"]) == ("Scheduled", "ok", "off")
    assert body["from"] == {"code": "OPO", "city": "Porto"} and body["to"]["code"] == "LGW"
    assert body["dep"] == {"label": "Departs", "time": "10:30", "late": ""}
    assert body["countdown"] == "Departs in 3h 00m" and body["progress"] == 0 and body["info"] == "Airbus A320"
    assert "/flights/number/TP1336/2026-11-30" in fake.calls[0]
    with mock.patch.object(requests, "get", fake):
        client.get("/api/board/display", headers=AUTH)
    assert len(fake.calls) == 1  # cached


def test_delayed(client):
    _follow()
    with mock.patch.object(requests, "get", FakeADB(status_flight(dep_rev="11:10", arr_rev="13:40"))):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert (body["status"], body["kind"], body["led"]) == ("Delayed", "late", "amber")
    assert body["dep"] == {"label": "Departs", "time": "11:10", "late": "+40m", "sched": "10:30"}
    assert body["arr"]["late"] == "+35m"


def test_in_the_air(client):
    _follow()
    loc = {"lat": 45.0, "lon": -5.0, "altitude": {"feet": 36998.0, "meter": 11277}, "groundSpeed": {"kmPerHour": 812.4}}
    f = status_flight("EnRoute", runway="10:40", arr_rev="13:00", location=loc)
    with mock.patch.object(requests, "get", FakeADB(f)), \
         mock.patch.object(clock, "local_now", return_value=london(2026, 11, 30, 11, 50)):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert (body["status"], body["kind"], body["led"]) == ("In the air", "air", "blue")
    assert body["dep"]["label"] == "Departed" and body["dep"]["time"] == "10:40"
    assert body["progress"] == 50 and body["countdown"] == "Lands in 1h 10m"
    assert body["info"] == "37,000 ft  ·  812 km/h"


def test_landed_then_stops_by_itself(client):
    _follow()
    f = status_flight("Arrived", runway="10:40", arr_rev="12:58")
    with mock.patch.object(requests, "get", FakeADB(f)), \
         mock.patch.object(clock, "local_now", return_value=london(2026, 11, 30, 13, 30)):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert (body["status"], body["led"], body["progress"]) == ("Landed", "green", 100)
    assert body["arr"]["label"] == "Landed" and body["countdown"] == "Landed at 12:58"
    assert flight.current(BOARD) is not None
    flight._STATUS.clear()
    with mock.patch.object(requests, "get", FakeADB(f)), \
         mock.patch.object(clock, "local_now", return_value=london(2026, 11, 30, 14, 5)):
        client.get("/api/board/display", headers=AUTH)
        assert flight.current(BOARD) is None
        assert client.get("/api/board/display", headers=AUTH).get_json()["mode"] == "bus"


def test_cancelled(client):
    _follow()
    with mock.patch.object(requests, "get", FakeADB(status_flight("Canceled"))):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert (body["status"], body["kind"], body["led"], body["countdown"]) == ("Cancelled", "bad", "red", "")


def test_boot_moves_on_and_comes_back_round(client):
    _follow()
    s = settings.load_settings(BOARD)
    s["general"]["displays"], s["mode"] = ["bus", "weather"], "bus"
    settings.save_settings(BOARD, s)
    seen = []
    for _ in range(4):
        seen.append(client.post("/api/board/mode/next", headers=AUTH).get_json()["mode"])
    assert seen == ["bus", "weather", "flight", "bus"]  # it was showing the flight
    assert settings.load_settings(BOARD)["mode"] == "bus" and not flight.current(BOARD)["showing"]
    with mock.patch.object(requests, "get", FakeADB()):
        assert client.get("/api/board/display", headers=AUTH).get_json()["mode"] == "bus"


def test_no_calls_while_the_screen_is_off(client):
    flight.track(BOARD, "TP1336", london(2026, 11, 30, 7, 0).date())
    s = settings.load_settings(BOARD)
    s["general"]["windows"] = [{"start": "06:00", "end": "07:00", "days": [0, 1, 2, 3, 4, 5, 6]}]
    settings.save_settings(BOARD, s)
    fake = FakeADB()
    with mock.patch.object(requests, "get", fake):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["screen"] == "off" and not fake.calls


def test_old_flight_is_dropped(client):
    _follow()
    with mock.patch.object(requests, "get", FakeADB()), \
         mock.patch.object(clock, "local_now", return_value=london(2026, 12, 3, 9, 0)):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["note"] == "That flight is over" and flight.current(BOARD) is None and body["items"] == []


def test_span():
    assert flight.span(5) == "5m" and flight.span(65) == "1h 05m" and flight.span(60 * 50) == "2d 2h"


def test_a_search_that_times_out_is_tried_again(client):
    ok = FakeADB()
    fails = {"left": 1, "calls": 0}

    def flaky(url, **kw):
        if "aerodatabox" in url:
            fails["calls"] += 1
            if fails["left"]:
                fails["left"] -= 1
                raise requests.ReadTimeout("slow")
        return ok(url, **kw)

    url = f"{PAGE}/flight/search?from=OPO&to=LGW&day=1"
    with mock.patch.object(requests, "get", flaky):
        assert client.get(url).get_json()["flights"]        # the second try answered
        flight._SEARCH.clear()
        fails.update(left=2, calls=0)
        assert "Can't reach" in client.get(url).get_json()["error"] and fails["calls"] == 2
        client.get(url)
        assert fails["calls"] == 2                          # not hammered...
        for hit in flight._SEARCH.values():
            hit["timestamp"] -= flight.HICCUP_RETRY + 1
        assert client.get(url).get_json()["flights"]        # ...but soon tried again


def test_a_refused_search_waits_longer(client):
    adb = FakeADB(code=429)
    url = f"{PAGE}/flight/search?from=OPO&to=LGW&day=1"
    with mock.patch.object(requests, "get", adb):
        assert "limit" in client.get(url).get_json()["error"]
        for hit in flight._SEARCH.values():
            hit["timestamp"] -= flight.HICCUP_RETRY + 1
        client.get(url)
    assert len(adb.calls) == 1


# ---------- keeping the screen on ----------

def _phone_away(hours=("06:00", "23:00")):
    """On during those hours, but only with a phone near; it isn't."""
    s = settings.load_settings(BOARD)
    s["general"]["screen"] = "schedule"
    s["general"]["windows"] = [{"start": hours[0], "end": hours[1], "days": [0, 1, 2, 3, 4, 5, 6]}]
    settings.save_settings(BOARD, s)


def _check_in(client, fake, hh, mm):
    url = "/api/board/display?phones=1&near=7200&seen=0:-80"
    with mock.patch.object(requests, "get", fake), \
         mock.patch.object(clock, "local_now", return_value=london(2026, 11, 30, hh, mm)):
        return client.get(url, headers=AUTH).get_json()


def _follow_from_page(client, fake):
    with mock.patch.object(requests, "get", fake):
        client.post(PAGE + "/flight/track", data={"number": "TP1336", "day": "0", "from": "OPO", "to": "LGW"})


def test_screen_stays_on_around_the_flight(client):
    _phone_away()
    fake = FakeADB()                        # leaves 10:30, lands 13:05
    _follow_from_page(client, fake)
    assert len(fake.calls) == 1             # its times, as the screen is off
    on = {hm: _check_in(client, fake, *hm)["screen"] for hm in ((9, 20), (9, 35), (12, 0), (14, 0), (14, 10))}
    assert on == {(9, 20): "off", (9, 35): "on", (12, 0): "on", (14, 0): "on", (14, 10): "off"}


def test_screen_stays_on_outside_the_schedule(client):
    _phone_away(("07:00", "08:00"))
    fake = FakeADB()
    _follow_from_page(client, fake)
    assert _check_in(client, fake, 12, 0)["screen"] == "on"
    assert _check_in(client, fake, 14, 10)["screen"] == "off"


def test_but_not_overnight_unless_the_schedule_says_so(client):
    s = settings.load_settings(BOARD)
    rec = {"leaves": london(2026, 11, 30, 5, 0).timestamp(), "lands": london(2026, 11, 30, 8, 0).timestamp()}
    on = lambda hh, mm, in_hours: flight.keeps_on(rec, s, in_hours, london(2026, 11, 30, hh, mm))
    assert not on(5, 59, False) and on(5, 59, True) and on(6, 0, False)


def test_keeping_the_screen_on_can_be_switched_off(client):
    _phone_away()
    fake = FakeADB()
    _follow_from_page(client, fake)
    assert "Keep the screen on" in client.get(PAGE).get_data(as_text=True)
    client.post(PAGE + "/flight/screen", data={})
    assert settings.load_settings(BOARD)["general"]["flight_screen"] is False
    assert _check_in(client, fake, 12, 0)["screen"] == "off"
    client.post(PAGE + "/flight/screen", data={"on": "1"})
    assert _check_in(client, fake, 12, 0)["screen"] == "on"


def test_a_delay_moves_the_end(client):
    _phone_away()
    _follow_from_page(client, FakeADB(status_flight(dep_rev="12:30")))  # arrival not updated yet
    assert _check_in(client, FakeADB(), 11, 0)["screen"] == "off"
    rec = flight.current(BOARD)
    assert rec["lands"] - rec["leaves"] == (2 * 60 + 35) * 60


def test_stopping_it_lets_the_screen_go_off(client):
    _phone_away()
    fake = FakeADB()
    _follow_from_page(client, fake)
    assert _check_in(client, fake, 12, 0)["screen"] == "on"
    client.post(PAGE + "/flight/stop")
    assert _check_in(client, fake, 12, 0)["screen"] == "off"
