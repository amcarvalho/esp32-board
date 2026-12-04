"""Football: next match, live score, result, the LED, team search and saving."""
import os
import sys
from datetime import datetime
from unittest import mock

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import clock, football, settings
from test_settings import AUTH, BOARD, PAGE, _form, client, fresh  # noqa: F401

SAT_1200 = datetime(2026, 12, 5, 12, 0, tzinfo=clock.LOCAL_TZ)
SUN_1700 = datetime(2026, 12, 6, 17, 0, tzinfo=clock.LOCAL_TZ)   # 30' into the derby
SUN_1900 = datetime(2026, 12, 6, 19, 0, tzinfo=clock.LOCAL_TZ)   # after it
ARS = {"id": "359", "name": "Arsenal", "short": "Arsenal", "abbr": "ARS", "colour": "#E20520", "league": "eng.1"}
TOT = {"id": "367", "name": "Tottenham Hotspur", "short": "Spurs", "abbr": "TOT", "colour": "#FFFFFF", "league": "eng.1"}
SLB = {"id": "1929", "name": "Benfica", "short": "Benfica", "abbr": "SLB", "colour": "#CA281D", "league": "por.1"}


def team(t, score=None, side="home"):
    out = {"homeAway": side, "team": {"id": t["id"], "displayName": t["name"], "shortDisplayName": t["short"],
                                      "abbreviation": t["abbr"]}}
    if score is not None:
        out["score"] = {"displayValue": str(score)}
    return out


def event(eid, date, home, away, state="pre", league="Premier League", hs=None, as_=None, completed=False):
    return {"id": eid, "date": date, "league": {"shortName": league},
            "competitions": [{"competitors": [team(home, hs, "home"), team(away, as_, "away")],
                              "status": {"displayClock": "0'", "type": {"state": state, "completed": completed,
                                                                         "name": "X", "shortDetail": ""}}}]}


DERBY = event("1", "2026-12-06T16:30Z", TOT, ARS)
FIXTURES = {"359": [DERBY, event("2", "2026-12-13T14:00Z", ARS, TOT)],
            "1929": [event("3", "2026-12-05T15:30Z", SLB, ARS, league="Liga Portugal")]}
RESULTS = {"359": [event("0", "2026-12-02T20:15Z", ARS, TOT, "post", hs=1, as_=1, completed=True)], "1929": []}


class FakeEspn:
    def __init__(self, summary=None, fail=False):
        self.summary, self.fail, self.calls = summary, fail, []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls.append(url)
        if self.fail:
            raise requests.ConnectionError("down")
        path = url[len(football.BASE) + 1:]
        resp = mock.Mock()
        resp.raise_for_status.return_value = None
        if path.endswith("/teams"):
            league = path.split("/")[0]
            teams = {"eng.1": [ARS, TOT], "por.1": [SLB]}.get(league, [])
            resp.json.return_value = {"sports": [{"leagues": [{"teams": [
                {"team": {"id": t["id"], "displayName": t["name"], "shortDisplayName": t["short"],
                          "abbreviation": t["abbr"], "color": t["colour"][1:]}} for t in teams]}]}]}
        elif path.endswith("/schedule"):
            tid = path.split("/")[2]
            resp.json.return_value = {"events": (FIXTURES if params else RESULTS).get(tid, [])}
        elif path == "all/summary":
            resp.json.return_value = {"header": self.summary or {}}
        elif path.startswith("all/teams/"):
            tid = path.split("/")[2]
            t = {"359": ARS, "1929": SLB}.get(tid)
            resp.json.return_value = {"team": {"id": t["id"], "displayName": t["name"], "shortDisplayName": t["short"],
                                               "abbreviation": t["abbr"], "color": t["colour"][1:],
                                               "defaultLeague": {"slug": t["league"]}}} if t else {}
        return resp


@pytest.fixture(autouse=True)
def clean():
    football._CACHE.clear()
    yield


def live(state="in", hs=0, as_=2, detail="30'", completed=False):
    e = event("1", "2026-12-06T16:30Z", TOT, ARS, state, hs=hs, as_=as_, completed=completed)
    e["competitions"][0]["status"]["type"]["shortDetail"] = detail
    return e


def get(teams, now, summary=None):
    s = settings.normalize({"football": {"teams": teams}})
    with mock.patch.object(requests, "get", FakeEspn(summary)):
        found = football.get_football(s, now)
    return found, football.football_led(found, s)


def test_next_match_with_the_last_result():
    found, led = get([ARS], SAT_1200)
    [m] = found["items"]
    assert found["layout"] == "one" and m["status"] == "next" and led == "off"
    assert (m["day"], m["time"], m["comp"], m["side"]) == ("Tomorrow", "16:30", "Premier League", "away")
    assert m["home"]["abbr"] == "TOT" and m["home"]["colour"] == "#FFFFFF"  # opponent's colour from its league
    assert m["last"] == "Last: Arsenal 1-1 Spurs"


def test_two_teams_two_rows():
    found, _ = get([ARS, SLB], SAT_1200)
    assert found["layout"] == "two" and [m["comp"] for m in found["items"]] == ["Premier League", "Liga Portugal"]


def test_live_score_and_led():
    found, led = get([ARS, SLB], SUN_1700, live())
    [m] = found["items"]  # only the match being played
    assert m["status"] == "live" and m["clock"] == "30'" and (m["home"]["score"], m["away"]["score"]) == ("0", "2")
    assert m["outcome"] == "win" and led == football.WIN


def test_same_match_for_both_teams_shown_once():
    found, led = get([ARS, TOT], SUN_1700, live())
    assert len(found["items"]) == 1 and found["items"][0]["outcome"] == "win" and led == football.WIN


def test_result_after_the_final_whistle():
    found, led = get([ARS], SUN_1900, live("post", 2, 2, "FT", True))
    m = found["items"][0]
    assert m["status"] == "result" and m["clock"] == "FT" and led == football.DRAW


def test_no_teams():
    found, _ = get([], SAT_1200)
    assert found["items"] == [] and found["note"] == "Choose your teams on the settings page"


def test_espn_down_says_no_matches():
    s = settings.normalize({"football": {"teams": [ARS]}})
    with mock.patch.object(requests, "get", FakeEspn(fail=True)):
        assert football.get_football(s, SAT_1200)["note"] == "No matches coming up"


def test_search_teams():
    with mock.patch.object(requests, "get", FakeEspn()):
        found = football.search_teams("benf")
    assert [(t["name"], t["league_name"]) for t in found] == [("Benfica", "Primeira Liga")]


def test_display_endpoint(client):
    s = settings.load_settings(BOARD)
    s["mode"], s["football"]["teams"] = "football", [ARS]
    s["general"]["windows"] = [{"start": "00:00", "end": "23:59", "days": list(range(7))}]
    settings.save_settings(BOARD, s)
    with mock.patch.object(clock, "local_now", return_value=SAT_1200), mock.patch.object(requests, "get", FakeEspn()):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "football" and body["layout"] == "one" and body["items"][0]["away"]["abbr"] == "ARS"
    assert body["theme"] == "dark" and body["led"] == "off"


def test_saving_teams_from_the_form(client):
    form = _form(football_shown="1", team0="359", team1="1929", football_led="off")
    with mock.patch.object(requests, "get", FakeEspn()):
        assert client.post(PAGE, data=form).status_code == 302
    fb = settings.load_settings(BOARD)["football"]
    assert [t["abbr"] for t in fb["teams"]] == ["ARS", "SLB"] and fb["led"] == "off"
    assert fb["teams"][0] == ARS


def test_unknown_team_is_refused(client):
    form = _form(football_shown="1", team0="999")
    with mock.patch.object(requests, "get", FakeEspn()):
        html = client.post(PAGE, data=form).get_data(as_text=True)
    assert "That team couldn&#39;t be found" in html or "That team couldn't be found" in html


def test_bad_saved_teams_are_dropped():
    s = settings.normalize({"football": {"teams": [ARS, {"id": "x"}, "junk", SLB, TOT], "led": "?"}})
    assert s["football"]["teams"] == [ARS, SLB] and s["football"]["led"] == "result"
