"""Formula 1: the next weekend with a countdown, the last result for two
days after a race, standings, and the race-start moment."""
import os
import sys
from datetime import datetime
from unittest import mock

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import clock, f1, moments, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401


def race(rnd, name, day, hour, quali_day, season="2026"):
    return {"season": season, "round": str(rnd), "raceName": name, "date": day, "time": f"{hour:02d}:00:00Z",
            "FirstPractice": {"date": quali_day, "time": "09:30:00Z"},
            "Qualifying": {"date": quali_day, "time": "14:00:00Z"}}


SEASON = {"MRData": {"RaceTable": {"Races": [
    race(22, "Qatar Grand Prix", "2026-11-29", 16, "2026-11-28"),
    race(23, "Abu Dhabi Grand Prix", "2026-12-06", 13, "2026-12-05"),
]}}}
DRIVERS = {"MRData": {"StandingsTable": {"StandingsLists": [{"DriverStandings": [
    {"position": "1", "points": "427", "Driver": {"code": "ANT", "givenName": "Andrea Kimi", "familyName": "Antonelli"},
     "Constructors": [{"constructorId": "mercedes"}]},
    {"position": "2", "points": "316", "Driver": {"code": "VER", "familyName": "Verstappen"},
     "Constructors": [{"constructorId": "red_bull"}]},
    {"position": "3", "points": "200", "Driver": {"code": "HUL", "familyName": "Hülkenberg"},
     "Constructors": [{"constructorId": "audi"}]},
]}]}}}
TEAMS = {"MRData": {"StandingsTable": {"StandingsLists": [{"ConstructorStandings": [
    {"position": "1", "points": "700", "Constructor": {"constructorId": "mercedes", "name": "Mercedes"}},
]}]}}}


def results(rnd, name):
    return {"MRData": {"RaceTable": {"Races": [{"round": str(rnd), "raceName": name, "Results": [
        {"position": "1", "Driver": {"code": "ANT"}, "Constructor": {"constructorId": "mercedes", "name": "Mercedes"},
         "Time": {"time": "1:23:58.209"}, "status": "Finished"},
        {"position": "2", "Driver": {"code": "RUS"}, "Constructor": {"constructorId": "mercedes", "name": "Mercedes"},
         "Time": {"time": "+31.476"}, "status": "Finished"},
        {"position": "3", "Driver": {"code": "STR"}, "Constructor": {"constructorId": "aston_martin", "name": "Aston Martin"},
         "status": "Lapped"},
    ]}]}}}


def espn(state="in", lap=31, order=("Verstappen", "Hülkenberg", "Antonelli", "Newbie")):
    return {"events": [{"competitions": [
        {"type": {"abbreviation": "Qual"}, "date": "2026-12-05T14:00Z", "status": {"type": {"state": "post"}}},
        {"type": {"abbreviation": "Race"}, "date": "2026-12-06T13:00Z",
         "status": {"period": lap, "type": {"state": state}},
         "competitors": [{"order": i + 1, "athlete": {"shortName": f"X. {n}"}} for i, n in reversed(list(enumerate(order)))]},
    ]}]}


class FakeJolpica:
    def __init__(self, last=(22, "Qatar Grand Prix"), fail=False, espn=None, next_season=None, current=None):
        self.last, self.fail, self.calls, self.espn = last, fail, [], espn
        self.next_season, self.current = next_season, current

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls.append(url)
        resp = mock.Mock()
        if self.fail:
            resp.raise_for_status.side_effect = requests.HTTPError("503")
            return resp
        resp.raise_for_status.return_value = None
        if url == f1.ESPN:
            resp.json.return_value = self.espn or {"events": []}
            return resp
        path = url[len(f1.BASE) + 1:]
        empty = {"MRData": {"RaceTable": {"Races": []}}}
        resp.json.return_value = {"current.json": self.current or SEASON, "2026.json": SEASON,
                                  "2027.json": self.next_season or empty,
                                  "current/driverStandings.json": DRIVERS, "2026/driverStandings.json": DRIVERS,
                                  "current/constructorStandings.json": TEAMS, "2026/constructorStandings.json": TEAMS,
                                  "current/last/results.json": results(*self.last)}[path]
        return resp


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=clock.LOCAL_TZ)


@pytest.fixture(autouse=True)
def clean():
    f1._CACHE.clear()
    moments.reset()
    yield


def get(now, fake=None, **cfg):
    s = settings.normalize({"f1": cfg})
    with mock.patch.object(requests, "get", fake or FakeJolpica()):
        return f1.get_f1(s, now)


def test_weekend_with_a_countdown_to_the_next_session():
    found = get(at(5, 12))   # Saturday noon: qualifying at 14:00
    assert found["layout"] == "weekend" and found["title"] == "Round 23 · Abu Dhabi Grand Prix"
    assert [(i["day"], i["label"], i["time"], i["state"]) for i in found["items"]] == [
        ("Sat", "FP1", "09:30", "done"), ("Sat", "Quali", "14:00", "next"), ("Sun", "Race", "13:00", "later")]
    assert found["next"] == {"label": "Qualifying", "when": "in 2h 00m"}
    assert found["standings"][0] == {"pos": "1", "code": "ANT", "points": "427", "colour": "#27F4D2"}
    assert f1.f1_led(found) == "off"


def test_live_session_and_green_led():
    found = get(at(6, 13, 30))
    assert found["next"] == {"label": "Race", "when": "Live now"} and found["items"][-1]["state"] == "live"
    assert f1.f1_led(found) == "green"


def test_countdown_wording():
    assert get(at(4, 6))["next"]["when"] == "in 1d 3h"      # FP1 Saturday 09:30
    assert get(at(5, 13, 50))["next"]["when"] == "in 10 min"


def test_result_for_two_days_after_a_race():
    found = get(at(1, 9))    # Tuesday after Qatar
    assert found["layout"] == "result" and found["title"] == "Qatar Grand Prix · Result"
    assert [(i["pos"], i["code"], i["gap"]) for i in found["items"]] == [
        ("1", "ANT", "1:23:58.209"), ("2", "RUS", "+31.476"), ("3", "STR", "Lapped")]
    assert get(at(3, 9))["layout"] == "weekend"


def test_after_the_last_race_waits_for_its_result():
    assert get(at(6, 16))["note"] == "Results on their way"          # Jolpica still has Qatar
    f1._CACHE.clear()
    found = get(at(6, 16), FakeJolpica(last=(23, "Abu Dhabi Grand Prix")))
    assert found["title"] == "Abu Dhabi Grand Prix · Result"
    assert get(at(8, 12), FakeJolpica(last=(23, "Abu Dhabi Grand Prix")))["layout"] == "result"  # two days on


def test_off_season_shows_the_champions():
    found = get(at(9, 12), FakeJolpica(last=(23, "Abu Dhabi Grand Prix")))
    assert found["title"] == "2026 · Season over" and found["items"] == []
    assert found["note"] == "2027 calendar not out yet"
    assert found["champion"] == {"season": "2026", "name": "Andrea Kimi Antonelli", "team": "",
                                 "colour": f1.TEAMS["mercedes"][0], "points": "427", "surname": "Antonelli",
                                 "teams": {"name": "Mercedes", "colour": f1.TEAMS["mercedes"][0], "points": "700"}}
    assert found["standings_title"] == "2026 Drivers" and found["standings"][0]["code"] == "ANT"


def test_off_season_counts_down_to_next_season():
    following = {"MRData": {"RaceTable": {"Races": [
        race(1, "Australian Grand Prix", "2027-03-14", 4, "2027-03-13", season="2027")]}}}
    found = get(at(20, 12), FakeJolpica(last=(23, "Abu Dhabi Grand Prix"), next_season=following))
    assert found["title"] == "2027 · Round 1 · Australian Grand Prix" and "champion" not in found
    assert found["next"]["label"] == "Practice 1" and found["next"]["when"].startswith("in 82d")
    assert found["standings_title"] == "2026 Drivers"


def test_new_year_before_the_calendar_is_out():
    empty = {"MRData": {"RaceTable": {"Races": []}}}
    found = get(datetime(2027, 1, 5, 12, tzinfo=clock.LOCAL_TZ),
                FakeJolpica(last=(23, "Abu Dhabi Grand Prix"), current=empty))
    assert found["title"] == "2026 · Season over" and found["champion"]["points"] == "427"


def test_team_standings():
    found = get(at(5, 12), standings="teams")
    assert found["standings_title"] == "Teams" and found["standings"][0]["code"] == "MER"


def test_unreachable():
    assert get(at(5, 12), FakeJolpica(fail=True))["note"] == "Couldn't reach the F1 results just now"


def test_display_endpoint_and_form(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        client.post(PAGE, data=_form(f1_standings="teams"))
    s = settings.load_settings(BOARD)
    assert s["f1"]["standings"] == "teams"
    s["mode"], s["general"]["screen"] = "f1", "always"
    settings.save_settings(BOARD, s)
    with mock.patch.object(clock, "local_now", return_value=at(5, 12)), mock.patch.object(requests, "get", FakeJolpica()):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "f1" and body["theme"] == "dark" and body["layout"] == "weekend"


def test_race_start_moment_turns_the_screen_on(client):
    s = settings.load_settings(BOARD)
    s["moments"]["f1_race"] = True
    s["general"]["windows"] = [{"start": "07:00", "end": "08:00", "days": [0]}]
    settings.save_settings(BOARD, s)

    def display(now):
        with mock.patch.object(clock, "local_now", return_value=now), mock.patch.object(requests, "get", FakeJolpica()):
            return client.get("/api/board/display", headers=AUTH).get_json()

    assert display(at(6, 12, 50))["screen"] == "off"
    body = display(at(6, 12, 56))
    assert (body["mode"], body["screen"]) == ("f1", "on")
    assert display(at(6, 15, 1))["screen"] == "off"


def test_live_running_order_during_the_race():
    fake = FakeJolpica(espn=espn())
    found = get(at(6, 14), fake)
    live = found["live"]
    assert live["title"] == "Abu Dhabi GP · Lap 31" and live["state"] == "live"
    assert [(r["pos"], r["code"], r["name"], r["colour"]) for r in live["rows"]] == [
        (1, "VER", "Verstappen", "#3671C6"), (2, "HUL", "Hulkenberg", "#C0C0C0"),
        (3, "ANT", "Antonelli", "#27F4D2"), (4, "NEW", "Newbie", "#9AA0A6")]   # not in the standings yet
    assert found["layout"] == "weekend" and found["items"]                      # older firmware: as before
    assert f1.f1_led(found) == "green"


def test_finished_order_until_the_official_result():
    found = get(at(6, 15, 30), FakeJolpica(espn=espn("post", 58)))
    assert found["live"]["title"] == "Abu Dhabi GP · Finished" and found["live"]["state"] == "finished"
    f1._CACHE.clear()
    found = get(at(6, 15, 30), FakeJolpica(last=(23, "Abu Dhabi Grand Prix"), espn=espn("post", 58)))
    assert "live" not in found and found["layout"] == "result"                   # the result is in


def test_no_live_order_outside_the_race():
    fake = FakeJolpica(espn=espn())
    assert "live" not in get(at(5, 12), fake) and f1.ESPN not in fake.calls       # Saturday: not asked
    assert "live" not in get(at(6, 13), FakeJolpica(espn=espn("pre")))            # not started
    assert "live" not in get(at(6, 14), FakeJolpica(espn=None))                   # ESPN has nothing
