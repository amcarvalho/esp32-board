"""Football: next match, live score, result, the LED, team search and saving."""
import io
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
    def __init__(self, summary=None, fail=False, extra=None):
        self.summary, self.fail, self.calls, self.extra = summary, fail, [], extra or {}

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls.append(url)
        if self.fail:
            raise requests.ConnectionError("down")
        if url.startswith("https://a.espncdn.com/"):
            from PIL import Image
            buf = io.BytesIO()
            Image.new("RGBA", (100, 50), (255, 0, 0, 255)).save(buf, "PNG")  # a wide red logo
            resp = mock.Mock(content=buf.getvalue())
            resp.raise_for_status.return_value = None
            return resp
        resp = mock.Mock()
        resp.raise_for_status.return_value = None
        if "/apis/v2/" in url and url.endswith("/standings"):
            league = url.split("/")[-2]
            names = {"eng.1": ["Arsenal", "Man City", "Chelsea", "Aston Villa", "Spurs", "Fulham", "Brighton",
                               "Brentford", "Everton", "Wolves", "Leeds", "Burnley"],
                     "por.1": ["Benfica", "Porto", "Sporting", "Braga"]}[league]
            ids = {"Arsenal": "359", "Spurs": "367", "Benfica": "1929"}
            resp.json.return_value = {"name": "x", "abbreviation": "x", "children": [{"standings": {"entries": [
                {"team": {"id": ids.get(n, str(900 + i)), "abbreviation": n[:3].upper(),
                          "shortDisplayName": n + ("é" if n == "Braga" else "")},
                 "note": {"color": "#81D6AC"} if i == 0 else None,
                 "stats": [{"name": "rank", "displayValue": str(i + 1)}, {"name": "gamesPlayed", "displayValue": "13"},
                           {"name": "pointDifferential", "displayValue": f"{8 - i:+d}"},
                           {"name": "points", "displayValue": str(40 - 2 * i)}]}
                for i, n in reversed(list(enumerate(names)))]}}]}
            return resp
        path = url[len(football.BASE) + 1:]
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
            summary = self.summary.get(params["event"]) if isinstance(self.summary, dict) and "id" not in self.summary \
                else self.summary
            resp.json.return_value = {"header": summary or {}, **self.extra}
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
    football._LOGOS.clear()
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
    # The soonest match on top: Benfica today, before Arsenal tomorrow.
    assert found["layout"] == "two" and [m["comp"] for m in found["items"]] == ["Liga Portugal", "Premier League"]
    assert [m["comp"] for m in get([SLB, ARS], SAT_1200)[0]["items"]] == ["Liga Portugal", "Premier League"]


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


def test_matches_come_with_logos():
    found, _ = get([ARS, SLB], SAT_1200)
    assert found["logo_size"] == 40
    assert found["items"][0]["away"]["logo"] == "/api/board/football/logo/359.rgb565?size=40&theme=dark"


def test_logo_pixels_on_the_background():
    with mock.patch.object(requests, "get", FakeEspn()) as fake:
        px = football.logo_pixels("359", 40, "dark")
    assert len(px) == 40 * 40 * 2
    assert px[:2] == b"\x00\x00"                      # top-left: black background (logo is wide)
    mid = (20 * 40 + 20) * 2
    assert px[mid:mid + 2] == (0xF800).to_bytes(2, "little")  # middle: red
    assert fake.calls == ["https://a.espncdn.com/i/teamlogos/soccer/500-dark/359.png"]  # dark screen: dark version


def test_logo_endpoint(client):
    with mock.patch.object(requests, "get", FakeEspn()):
        r = client.get("/api/board/football/logo/359.rgb565?size=64&theme=light", headers=AUTH)
        assert r.status_code == 200 and len(r.data) == 64 * 64 * 2
        assert client.get("/api/board/football/logo/359.rgb565?size=999", headers=AUTH).status_code == 404
        assert client.get("/api/board/football/logo/359.rgb565?size=64").status_code == 401


def test_bad_saved_teams_are_dropped():
    s = settings.normalize({"football": {"teams": [ARS, {"id": "x"}, "junk", SLB, TOT], "led": "?"}})
    assert s["football"]["teams"] == [ARS, SLB] and s["football"]["led"] == "result"


# ---------- goal flashes ----------

def test_any_goal_flashes_the_scorers_colour():
    football._SCORES.clear()
    t = 1_800_000_000

    def goal(hs, as_, at):
        found, _ = get([ARS], SUN_1700, live(hs=hs, as_=as_))
        football._CACHE.clear()  # a fresh live score each time
        return football.goal(BOARD, found, at)

    assert goal(0, 1, t) is None                # first sight: just remembered
    assert goal(0, 1, t + 15) is None           # no change
    assert goal(0, 2, t + 30) == "#E20520"      # Arsenal (away) scored: their red
    assert goal(1, 2, t + 45) == "#FFFFFF"      # Spurs scored too: their white
    assert goal(2, 2, t + 400) is None          # not seen for a while (another display): no late flash
    assert goal(3, 2, t + 415) == "#FFFFFF"


def test_dark_club_colours_flash_white():
    assert football._led_colour("#000000") == "#FFFFFF" and football._led_colour("#0A0A14") == "#FFFFFF"
    assert football._led_colour("#ca281d") == "#CA281D" and football._led_colour("") == "#FFFFFF"


def test_no_flash_before_kick_off():
    football._SCORES.clear()
    found, _ = get([ARS], SAT_1200)
    assert football.goal(BOARD, found) is None and football._SCORES[BOARD] == {}


def test_display_sends_the_goal(client):
    football._SCORES.clear()
    s = settings.load_settings(BOARD)
    s["mode"], s["football"]["teams"] = "football", [ARS]
    s["general"]["screen"] = "always"
    settings.save_settings(BOARD, s)

    def body(hs, as_):
        football._CACHE.clear()
        with mock.patch.object(clock, "local_now", return_value=SUN_1700), \
                mock.patch.object(requests, "get", FakeEspn(live(hs=hs, as_=as_))):
            return client.get("/api/board/display", headers=AUTH).get_json()

    assert "goal" not in body(0, 0)
    assert body(1, 0)["goal"] == "#FFFFFF"   # Spurs (home) scored
    assert "goal" not in body(1, 0)


def test_holding_boot_steps_through_the_league_tables(client):
    football._VIEW.clear()
    s = settings.load_settings(BOARD)
    s["mode"], s["football"]["teams"] = "football", [TOT, SLB, ARS]   # two in the Premier League: one table
    s["moments"]["match_day"] = s["moments"]["kick_off"] = False
    s["general"]["windows"] = [{"start": "00:00", "end": "23:59", "days": list(range(7))}]
    settings.save_settings(BOARD, s)

    def show():
        with mock.patch.object(clock, "local_now", return_value=SAT_1200), mock.patch.object(requests, "get", FakeEspn()):
            return client.get("/api/board/display", headers=AUTH).get_json()

    def hold():
        return client.post("/api/board/hold?mode=football", headers=AUTH).get_json()["done"]

    assert show()["layout"] in ("one", "two")
    assert hold()
    body = show()
    assert body["layout"] == "table" and body["title"] == "Premier League" and body["page"] == "1/2"
    rows = body["table"]["rows"]
    assert len(rows) == 7 and body["table"]["team"] == "367" and body["table"]["size"] == 12
    assert [r["rank"] for r in rows] == [2, 3, 4, 5, 6, 7, 8] and rows[3]["name"] == "Spurs"   # Spurs in the middle
    assert rows[3]["gd"] == "+4" and rows[3]["points"] == 32 and body["items"] == []
    full = body["table"]["all"]
    assert len(full) == 12 and full[0] == ["359", 1, "Arsenal", 13, 40, "#81D6AC"] and full[4][2] == "Spurs"
    assert hold()
    body = show()
    assert body["title"] == "Primeira Liga" and body["page"] == "2/2"
    assert [r["rank"] for r in body["table"]["rows"]] == [1, 2, 3, 4]     # a short league: all of it, top first
    assert body["table"]["rows"][0]["zone"] == "#81D6AC" and body["table"]["rows"][3]["name"] == "Bragae"  # accents dropped (ASCII fonts)
    assert hold()
    assert show()["layout"] != "table"                                    # back to the matches
    hold()
    s["mode"] = "tube"
    settings.save_settings(BOARD, s)
    with mock.patch("esp32board.app.get_tube_status", return_value=[]), mock.patch("esp32board.app.tube_led", return_value="off"):
        assert show()["mode"] == "tube"                                   # another display: back to the matches
    s["mode"] = "football"
    settings.save_settings(BOARD, s)
    assert show()["layout"] != "table"


def test_no_tables_without_teams(client):
    assert not client.post("/api/board/hold?mode=football", headers=AUTH).get_json()["done"]


def box(tid, side, **stats):
    return {"team": {"id": tid}, "homeAway": side,
            "statistics": [{"name": k, "displayValue": str(v)} for k, v in stats.items()]}


STATS = {"boxscore": {"teams": [
    box("367", "home", possessionPct=38.6, totalShots=5, shotsOnTarget=1, wonCorners=2, foulsCommitted=9,
        yellowCards=2, redCards=0, saves=3),
    box("359", "away", possessionPct=61.4, totalShots=14, shotsOnTarget=6, wonCorners=7, foulsCommitted=4,
        yellowCards=0, redCards=0)]},
    "keyEvents": [
        {"scoringPlay": False, "type": {"type": "yellow-card"}, "team": {"id": "367"}},
        {"scoringPlay": True, "type": {"type": "goal"}, "clock": {"displayValue": "12'"}, "team": {"id": "359"},
         "participants": [{"athlete": {"displayName": "Bukayo Saka"}}, {"athlete": {"displayName": "Martin Odegaard"}}]},
        {"scoringPlay": True, "type": {"type": "own-goal"}, "clock": {"displayValue": "27'"}, "team": {"id": "359"},
         "participants": [{"athlete": {"displayName": "Cristian Romero"}}]}]}


def test_holding_boot_on_a_live_match_shows_its_stats_first(client):
    football._VIEW.clear()
    s = settings.load_settings(BOARD)
    s["mode"], s["football"]["teams"] = "football", [ARS]
    s["moments"]["match_day"] = s["moments"]["kick_off"] = False
    s["general"]["windows"] = [{"start": "00:00", "end": "23:59", "days": list(range(7))}]
    settings.save_settings(BOARD, s)
    espn = FakeEspn(live(hs=0, as_=2), extra=STATS)

    def show():
        with mock.patch.object(clock, "local_now", return_value=SUN_1700), mock.patch.object(requests, "get", espn):
            return client.get("/api/board/display", headers=AUTH).get_json()

    def hold(q="&stats=1"):
        with mock.patch.object(clock, "local_now", return_value=SUN_1700), mock.patch.object(requests, "get", espn):
            return client.post(f"/api/board/hold?mode=football{q}", headers=AUTH).get_json()["done"]

    assert show()["items"][0]["status"] == "live"
    assert hold()
    body = show()
    st = body["stats"]
    assert body["layout"] == "stats" and body["items"] == [] and body["title"] == "Premier League"
    assert st["home"]["abbr"] == "TOT" and st["away"]["score"] == "2" and st["clock"] == "30'" and st["status"] == "live"
    assert st["rows"][0] == ["Possession", "39%", "61%", 39, 61]
    assert [r[0] for r in st["rows"]] == ["Possession", "Shots", "On target", "Corners", "Fouls", "Yellow cards"]  # no reds: no row
    assert st["rows"][1] == ["Shots", "5", "14", 5, 14]
    assert st["goals"] == {"home": [], "away": ["Saka 12'", "Romero 27' (og)"]}   # an own goal counts for the other side
    assert body["led"] != "off"                                     # the match's LED carries on
    assert hold() and show()["layout"] == "table"                   # then the league table
    assert hold() and show()["layout"] == "one"                     # then the match again
    football._VIEW.clear()
    assert hold("") and show()["layout"] == "table"                 # older firmware: tables only


def test_no_stats_before_the_match(client):
    football._VIEW.clear()
    s = settings.load_settings(BOARD)
    s["mode"], s["football"]["teams"] = "football", [ARS]
    settings.save_settings(BOARD, s)
    with mock.patch.object(clock, "local_now", return_value=SAT_1200), mock.patch.object(requests, "get", FakeEspn()):
        assert client.post("/api/board/hold?mode=football&stats=1", headers=AUTH).get_json()["done"]
    assert football._VIEW[BOARD] == 1                               # straight to the table


def test_stats_without_a_boxscore_say_so():
    s = settings.normalize({"football": {"teams": [ARS]}})
    with mock.patch.object(clock, "local_now", return_value=SUN_1700), \
            mock.patch.object(requests, "get", FakeEspn(live())):
        found = football.get_stats(s)
    assert found["note"] == "No stats for this match yet" and found["stats"]["rows"] == []
    with mock.patch.object(clock, "local_now", return_value=SAT_1200), mock.patch.object(requests, "get", FakeEspn()):
        football._CACHE.clear()
        assert football.get_stats(s) is None


def test_two_matches_on_at_once_each_get_their_stats(client, monkeypatch):
    football._VIEW.clear()
    benfica = event("4", "2026-12-06T16:30Z", SLB, TOT, "in", league="Liga Portugal", hs=1, as_=1)
    monkeypatch.setitem(FIXTURES, "1929", [benfica])
    s = settings.load_settings(BOARD)
    s["mode"], s["football"]["teams"] = "football", [ARS, SLB]
    s["moments"]["match_day"] = s["moments"]["kick_off"] = False
    s["general"]["windows"] = [{"start": "00:00", "end": "23:59", "days": list(range(7))}]
    settings.save_settings(BOARD, s)
    espn = FakeEspn({"1": live(hs=0, as_=2), "4": benfica}, extra=STATS)

    def show():
        with mock.patch.object(clock, "local_now", return_value=SUN_1700), mock.patch.object(requests, "get", espn):
            return client.get("/api/board/display", headers=AUTH).get_json()

    def hold():
        with mock.patch.object(clock, "local_now", return_value=SUN_1700), mock.patch.object(requests, "get", espn):
            return client.post("/api/board/hold?mode=football&stats=1", headers=AUTH).get_json()["done"]

    assert show()["layout"] == "two"
    assert hold()
    body = show()
    assert body["layout"] == "stats" and body["page"] == "1/2" and body["stats"]["away"]["abbr"] == "ARS"
    assert hold()
    body = show()
    assert body["layout"] == "stats" and body["page"] == "2/2" and body["stats"]["home"]["abbr"] == "SLB"
    assert body["title"] == "Liga Portugal"
    assert hold() and show()["layout"] == "table"                   # Premier League
    assert hold() and show()["layout"] == "table"                   # Primeira Liga
    assert hold() and show()["layout"] == "two"                     # the matches again
    football._VIEW[BOARD] = -2
    monkeypatch.setitem(FIXTURES, "1929", [])                       # Benfica's match drops off
    football._CACHE.clear()
    assert show()["layout"] == "one" and BOARD not in football._VIEW
