"""Flight: spotting the plane when AeroDataBox is behind (planes.py)."""
import os
import sys
from datetime import datetime, timezone
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest
import requests

from esp32board import clock, flight, planes
from test_settings import AUTH, BOARD, FakeTfl, client, fresh, london  # noqa: F401
from test_flight import _always_on

OPO, LGW, LYS = (41.2481, -8.6814), (51.1481, -0.1903), (45.7264, 5.0908)
MID = planes.along(OPO, LGW, 80)   # where the plane is, 80 nm out


def at(hh, mm):
    return datetime(2026, 11, 30, hh, mm, tzinfo=timezone.utc)


def t(hm):
    return {"utc": f"2026-11-30 {hm}Z", "local": f"2026-11-30 {hm}+00:00"}


def airport(iata, place):
    return {"iata": iata, "municipalityName": iata, "location": {"lat": place[0], "lon": place[1]}}


def leg(number, leaves, to, place, status="Boarding", **dep):
    return {"number": number, "status": status, "airline": {"name": "easyJet", "iata": "U2", "icao": "EZY"},
            "aircraft": {"model": "Airbus A319"}, "lastUpdatedUtc": "2026-11-30 12:48Z",
            "departure": {"airport": airport("OPO", OPO), "scheduledTime": t(leaves), **dep},
            "arrival": {"airport": airport(to, place), "scheduledTime": t("15:00")}}


OURS = leg("U2 8526", "12:40", "LGW", LGW)


def plane(hex_id="406544", callsign="EZY49ZD", place=MID, alt=30000, gs=400):
    return {"hex": hex_id, "flight": callsign + " ", "lat": place[0], "lon": place[1], "alt_baro": alt, "gs": gs}


def path(left, airport_at=OPO):
    """A plane that taxied, took off at `left` from airport_at and climbed away."""
    start = at(12, 0).timestamp()
    s = left.timestamp() - start
    away = planes.along(airport_at, LGW, 60)
    return {"timestamp": start, "trace": [
        [0, *airport_at, "ground", 0], [s - 60, *airport_at, "ground", 20], [s, *airport_at, 200, 140],
        [s + 30, *airport_at, 1500, 180], [s + 600, *away, 25000, 400]]}


class Sky:
    """AeroDataBox and adsb.lol."""

    def __init__(self, ours=OURS, board=(), around=(), paths=None, code=200):
        self.ours, self.board, self.around, self.paths, self.code = ours, list(board), list(around), paths or {}, code
        self.adb, self.adsb = [], []

    def __call__(self, url, params=None, headers=None, timeout=None, **kw):
        resp = mock.Mock(status_code=200)
        if url.startswith(planes.API):
            self.adsb.append(url[len(planes.API):])
            if "/v2/point/" in url:
                resp.json.return_value = {"ac": self.around}
            elif "/v2/hex/" in url:
                resp.json.return_value = {"ac": [a for a in self.around if url.endswith(a["hex"])]}
            else:
                resp.json.return_value = self.paths.get(url.rsplit("/", 1)[1], {"timestamp": 0, "trace": []})
            return resp
        if "aerodatabox" not in url:
            return FakeTfl()(url, params=params, timeout=timeout)
        self.adb.append(url)
        resp.status_code = self.code
        resp.json.return_value = {"departures": [OURS] + self.board} if "/airports/" in url else [self.ours]
        return resp


@pytest.fixture(autouse=True)
def _env():
    for d in (flight._SEARCH, flight._STATUS, flight._PLANES):
        d.clear()
    planes._used.update(day=None, count=0, wait=0)
    with mock.patch.dict(os.environ, {"AERODATABOX": "k"}), \
         mock.patch.object(flight, "_background", lambda work: work()):
        yield


def ask(client, sky, hh, mm):
    now = at(hh, mm)
    with mock.patch.object(requests, "get", sky), \
         mock.patch.object(clock, "local_now", return_value=london(2026, 11, 30, hh, mm)), \
         mock.patch.object(flight, "datetime", mock.Mock(wraps=datetime, now=lambda tz=None: now)):
        return client.get("/api/board/display", headers=AUTH).get_json()


def follow():
    flight.track(BOARD, "U28526", at(12, 0).date(), "OPO", "LGW")
    _always_on()


LYON = leg("U2 6807", "13:10", "LYS", LYS)


def test_take_off_spotted_while_aerodatabox_says_boarding(client):
    follow()
    sky = Sky(board=[LYON], around=[plane()], paths={"406544": path(at(13, 11))})
    body = ask(client, sky, 13, 24)
    assert (body["status"], body["kind"], body["led"]) == ("In the air", "air", "blue")
    assert body["dep"] == {"label": "Departed", "time": "13:11", "late": "+31m", "sched": "12:40"}
    assert body["info"] == "30,000 ft  ·  741 km/h" and body["countdown"].startswith("Lands in 1h 3")
    assert 0 < body["progress"] < 30


def test_then_followed_until_it_lands(client):
    follow()
    sky = Sky(around=[plane()], paths={"406544": path(at(13, 11))})
    ask(client, sky, 13, 24)
    calls = len(sky.adsb)
    ask(client, sky, 13, 25)
    assert len(sky.adsb) == calls                                   # not every check-in
    sky.around = [plane(place=LGW, alt="ground", gs=10)]
    body = ask(client, sky, 14, 52)
    assert sky.adsb[calls:] == ["/v2/hex/406544"]                   # and only that plane
    assert (body["status"], body["countdown"]) == ("Landed", "Landed at 14:52")


def test_aerodatabox_wins_once_it_knows(client):
    follow()
    sky = Sky(around=[plane()], paths={"406544": path(at(13, 11))})
    ask(client, sky, 13, 24)
    flight._STATUS.clear()
    sky.ours = {**OURS, "status": "EnRoute", "departure": {**OURS["departure"], "runwayTime": t("13:12")}}
    assert ask(client, sky, 13, 40)["dep"]["time"] == "13:12"


@pytest.mark.parametrize("board, around, paths", [
    ([], [plane(callsign="TAP12")], {"406544": path(at(13, 11))}),          # another airline
    ([], [plane()], {"406544": path(at(13, 11), (38.77, -9.13))}),          # it left Lisbon
    ([], [plane()], {"406544": path(at(12, 10))}),                          # left too early
    ([leg("U2 2458", "13:00", "LTN", (51.87, -0.37))], [plane()], {"406544": path(at(13, 11))}),  # could be Luton's
    ([LYON], [plane(place=planes.along(OPO, LYS, 80))], {"406544": path(at(13, 11))}),            # Lyon's
    ([], [{**plane(), "track": 205}], {"406544": path(at(13, 11))}),        # flying the other way
])
def test_no_match_unless_its_certain(client, board, around, paths):
    follow()
    body = ask(client, Sky(board=board, around=around, paths=paths), 13, 24)
    assert (body["status"], body["countdown"]) == ("Boarding", "Due out 12:40")
    assert body["info"] == "No update since 12:48"


def test_an_earlier_flight_to_the_same_place_doesnt_matter(client):
    follow()
    early = leg("U2 8520", "12:05", "LGW", LGW, "Departed", runwayTime=t("12:15"))
    sky = Sky(board=[early], around=[plane()], paths={"406544": path(at(13, 11))})
    assert ask(client, sky, 13, 24)["status"] == "In the air"


@pytest.mark.parametrize("took_off, status", [("06:20", "In the air"), ("13:05", "Boarding")])
def test_a_flight_listed_without_a_destination(client, took_off, status):
    """Only one that left around then could be this plane."""
    follow()
    nowhere = leg("U2 9042", took_off, "", LGW, "Departed", runwayTime=t(took_off))
    nowhere["arrival"] = {"airport": {"name": ""}}
    sky = Sky(board=[nowhere], around=[plane()], paths={"406544": path(at(13, 11))})
    assert ask(client, sky, 13, 24)["status"] == status


def test_not_looked_for_before_its_time(client):
    follow()
    sky = Sky(around=[plane()])
    body = ask(client, sky, 12, 30)
    assert not sky.adsb and body["countdown"] == "Departs in 10m" and body["info"] == "Airbus A319"


def test_the_days_requests_are_capped(client):
    planes._used.update(day=datetime.now(timezone.utc).date(), count=planes.DAILY)
    sky = Sky()
    with mock.patch.object(requests, "get", sky):
        assert planes._get("/v2/hex/406544") is None
    assert not sky.adsb


def test_a_failed_refresh_says_so_and_waits(client):
    follow()
    sky = Sky()
    ask(client, sky, 9, 0)
    hit = flight._STATUS[BOARD]
    hit["timestamp"] -= flight.STATUS_FAR + 1
    sky.code = 429
    for _ in range(3):
        body = ask(client, sky, 9, 1)
    assert len(sky.adb) == 2                     # one try, not one per check-in
    assert body["status"] == "Boarding" and body["info"].startswith("No update since")


def test_too_many_requests_waits_as_long_as_its_told(client):
    calls = []

    def busy(url, **kw):
        calls.append(url)
        return mock.Mock(status_code=429, headers={"Retry-After": "600"})

    with mock.patch.object(requests, "get", busy):
        assert planes.took_off("406544", OPO) is False  # not "it didn't leave here"
        planes._get("/v2/hex/406544")
        assert len(calls) == 1
        planes._used["wait"] -= 601
        planes._get("/v2/hex/406544")
    assert len(calls) == 2


def test_geometry():
    assert 685 < planes.distance(OPO, LGW) < 695
    assert abs(planes.distance(OPO, MID) - 80) < 0.1
    assert planes.turn(350, 10) == 20
