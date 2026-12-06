"""Formula 1: the next race weekend (every session in UK time, a countdown
to the next one, "Live now" during it), or the last race's result for a
couple of days after it, with the championship standings beside. During a
race, the running order and the lap (sent as "live"), and the finishing
order until the official result is in.

Off-season (two days after the last race): the champions and the final
standings, then, once the next season's calendar is out, its first race
weekend with a countdown.

Data: Jolpica (the keyless successor to the Ergast API), cached: the
season calendar 12 hours (also looked up while the screen is off, at most
that often, when the race-start moment is on), results and standings 30
minutes. The live order: ESPN's public scoreboard (no key), cached 30
seconds, only asked from 5 minutes before a race start to 4 hours after."""

import time
import unicodedata
from datetime import datetime, timedelta, timezone

import requests

from . import clock
from .clock import LOCAL_TZ

BASE = "https://api.jolpi.ca/ergast/f1"
HEADERS = {"User-Agent": "esp32-board/1.0", "Accept": "application/json"}
CALENDAR_TTL = 12 * 3600
RESULTS_TTL = 30 * 60
RESULT_FOR = timedelta(days=2)   # after a race, its result shows this long
STANDINGS = ("drivers", "teams")
SHOWN = 5                        # standings rows, result rows

# Ergast session keys -> (label on the board, how long it runs).
SESSIONS = (
    ("FirstPractice", "FP1", 60), ("SecondPractice", "FP2", 60), ("ThirdPractice", "FP3", 60),
    ("SprintQualifying", "Sprint Q", 45), ("Sprint", "Sprint", 60), ("Qualifying", "Quali", 60),
)
RACE_LENGTH = 120
LONG_NAMES = {"FP1": "Practice 1", "FP2": "Practice 2", "FP3": "Practice 3", "Sprint Q": "Sprint qualifying",
              "Sprint": "Sprint", "Quali": "Qualifying", "Race": "Race"}

# Team colours (the broadcast graphics') and short names.
TEAMS = {
    "mercedes": ("#27F4D2", "MER"), "red_bull": ("#3671C6", "RBR"), "ferrari": ("#E8002D", "FER"),
    "mclaren": ("#FF8000", "MCL"), "aston_martin": ("#229971", "AMR"), "alpine": ("#FF87BC", "ALP"),
    "williams": ("#64C4FF", "WIL"), "rb": ("#6692FF", "RB"), "sauber": ("#52E252", "SAU"),
    "audi": ("#C0C0C0", "AUD"), "haas": ("#B6BABD", "HAA"), "cadillac": ("#D4AF37", "CAD"),
}

ESPN = "https://site.api.espn.com/apis/site/v2/sports/racing/f1/scoreboard"
LIVE_TTL = 30
LIVE_FROM, LIVE_UNTIL = timedelta(minutes=5), timedelta(hours=4)  # around the race start
LIVE_ROWS = 20

_CACHE = {}  # path -> {"timestamp", "data"}


def _get(path, ttl, fetch=True):
    """Jolpica JSON (MRData), cached for `ttl`; None if unreachable. With
    fetch=False, only what's cached (however old)."""
    hit = _CACHE.get(path)
    if hit and (not fetch or time.time() - hit["timestamp"] < ttl):
        return hit["data"]
    if not fetch:
        return None
    try:
        r = requests.get(f"{BASE}/{path}", headers=HEADERS, timeout=8)
        r.raise_for_status()
        data = r.json()["MRData"]
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        print(f"F1 error: {e}")
        return hit["data"] if hit else None
    _CACHE[path] = {"timestamp": time.time(), "data": data}
    return data


def _when(d):
    """A session's start as a local datetime, or None."""
    try:
        return datetime.fromisoformat(f'{d["date"]}T{d.get("time", "12:00:00Z").replace("Z", "+00:00")}').astimezone(LOCAL_TZ)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def calendar(fetch=True, season="current"):
    """The season's races: [{"round", "name", "season", "sessions": [{"label",
    "start", "end"}] in order, the race last}], or None."""
    data = _get(f"{season}.json", CALENDAR_TTL, fetch)
    if not data:
        return None
    races = []
    for r in data.get("RaceTable", {}).get("Races", []):
        sessions = []
        for key, label, minutes in SESSIONS:
            start = _when(r.get(key) or {})
            if start:
                sessions.append({"label": label, "start": start, "end": start + timedelta(minutes=minutes)})
        start = _when(r)
        if not start:
            continue
        sessions.sort(key=lambda s: s["start"])
        sessions.append({"label": "Race", "start": start, "end": start + timedelta(minutes=RACE_LENGTH)})
        races.append({"round": r.get("round", ""), "name": r.get("raceName", ""), "season": str(r.get("season", "")),
                      "sessions": sessions})
    return races


def race_today(now, fetch=True):
    """Today's race start (local), for the race-start moment, or None."""
    for r in calendar(fetch) or []:
        race = r["sessions"][-1]
        if race["start"].date() == now.date():
            return race["start"]
    return None


def _countdown(delta):
    mins = int(delta.total_seconds() // 60)
    if mins < 1:
        return "starting"
    if mins < 60:
        return f"in {mins} min"
    hours, mins = divmod(mins, 60)
    if hours < 24:
        return f"in {hours}h {mins:02d}m"
    days, hours = divmod(hours, 24)
    return f"in {days}d {hours}h"


def _standings(kind, season="current"):
    path = f"{season}/constructorStandings.json" if kind == "teams" else f"{season}/driverStandings.json"
    data = _get(path, RESULTS_TTL)
    try:
        table = data["StandingsTable"]["StandingsLists"][0]
        rows = table["ConstructorStandings" if kind == "teams" else "DriverStandings"]
    except (TypeError, KeyError, IndexError):
        return []
    out = []
    for x in rows[:SHOWN]:
        team = x["Constructor"] if kind == "teams" else (x.get("Constructors") or [{}])[-1]
        colour, short = TEAMS.get(team.get("constructorId"), ("#9AA0A6", team.get("name", "")[:3].upper()))
        code = short if kind == "teams" else x["Driver"].get("code") or x["Driver"].get("familyName", "")[:3].upper()
        out.append({"pos": x.get("position", ""), "code": code, "points": x.get("points", ""), "colour": colour})
    return out


def _result():
    """The last race's top finishers, or None."""
    data = _get("current/last/results.json", RESULTS_TTL)
    try:
        race = data["RaceTable"]["Races"][0]
    except (TypeError, KeyError, IndexError):
        return None
    rows = []
    for x in race.get("Results", [])[:SHOWN]:
        team = x.get("Constructor", {})
        colour, short = TEAMS.get(team.get("constructorId"), ("#9AA0A6", team.get("name", "")[:3].upper()))
        gap = (x.get("Time") or {}).get("time") or x.get("status", "")
        rows.append({"pos": x.get("position", ""), "code": x["Driver"].get("code", ""), "team": team.get("name", ""),
                     "colour": colour, "gap": gap})
    return {"round": race.get("round", ""), "name": race.get("raceName", ""), "items": rows}


# ================= LIVE RACE ORDER =================
def _fold(s):
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).encode("ascii", "ignore").decode()


def _champion(season):
    """A finished season's champions: {"season", "name", "surname", "team",
    "colour", "points", "teams": {"name", "colour", "points"}}, or None."""
    try:
        d = _get(f"{season}/driverStandings.json", RESULTS_TTL)["StandingsTable"]["StandingsLists"][0]["DriverStandings"][0]
    except (TypeError, KeyError, IndexError):
        return None
    team = (d.get("Constructors") or [{}])[-1]
    driver = d.get("Driver", {})
    out = {"season": str(season), "name": _fold(f'{driver.get("givenName", "")} {driver.get("familyName", "")}').strip(),
           "team": _fold(team.get("name", "")), "colour": TEAMS.get(team.get("constructorId"), ("#9AA0A6",))[0],
           "points": d.get("points", ""), "surname": _fold(driver.get("familyName", ""))}
    try:
        t = _get(f"{season}/constructorStandings.json", RESULTS_TTL)["StandingsTable"]["StandingsLists"][0][
            "ConstructorStandings"][0]
        c = t.get("Constructor", {})
        out["teams"] = {"name": _fold(c.get("name", "")), "colour": TEAMS.get(c.get("constructorId"), ("#9AA0A6",))[0],
                        "points": t.get("points", "")}
    except (TypeError, KeyError, IndexError):
        pass
    return out


def _drivers():
    """Every driver in the standings: {surname folded and lower-case:
    (code, team colour)}."""
    data = _get("current/driverStandings.json", RESULTS_TTL)
    try:
        rows = data["StandingsTable"]["StandingsLists"][0]["DriverStandings"]
    except (TypeError, KeyError, IndexError):
        return {}
    out = {}
    for x in rows:
        d = x.get("Driver", {})
        team = (x.get("Constructors") or [{}])[-1]
        colour = TEAMS.get(team.get("constructorId"), ("#9AA0A6",))[0]
        if d.get("familyName"):
            out[_fold(d["familyName"]).lower()] = (d.get("code") or "", colour)
    return out


def _espn():
    hit = _CACHE.get(ESPN)
    if hit and time.time() - hit["timestamp"] < LIVE_TTL:
        return hit["data"]
    try:
        r = requests.get(ESPN, headers=HEADERS, timeout=8)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        print(f"F1 live error: {e}")
        return hit["data"] if hit else None
    _CACHE[ESPN] = {"timestamp": time.time(), "data": data}
    return data


def live_order(race_start):
    """ESPN's order for the race starting at `race_start`: {"state": "live"
    | "finished", "lap", "rows": [{"pos", "code", "name", "colour"}]}, or
    None before the start or without data."""
    data = _espn()
    try:
        races = [c for e in data["events"] for c in e["competitions"]
                 if (c.get("type") or {}).get("abbreviation") == "Race"]
    except (TypeError, KeyError):
        return None
    for c in races:
        try:
            start = datetime.fromisoformat(c["date"].replace("Z", "+00:00"))
        except (KeyError, ValueError, AttributeError):
            continue
        if abs(start - race_start) > timedelta(hours=3):
            continue
        state = (c.get("status") or {}).get("type", {}).get("state")
        if state not in ("in", "post"):
            return None
        known = _drivers()
        rows = []
        for i, x in enumerate(sorted(c.get("competitors", []), key=lambda x: x.get("order") or 99)[:LIVE_ROWS]):
            a = x.get("athlete") or {}
            surname = _fold((a.get("shortName") or a.get("displayName") or "").split(". ")[-1])
            code, colour = known.get(surname.lower(), ("", "#9AA0A6"))
            rows.append({"pos": i + 1, "code": code or surname.replace(" ", "")[:3].upper(), "name": surname,
                         "colour": colour})
        if not rows:
            return None
        return {"state": "live" if state == "in" else "finished", "lap": int(c["status"].get("period") or 0),
                "rows": rows}
    return None


def _live(races, now, result_round):
    """The live block for a race on now (or just finished, until its
    official result is in), or None."""
    for r in races:
        start = r["sessions"][-1]["start"]
        if start - LIVE_FROM <= now < start + LIVE_UNTIL:
            found = live_order(start)
            if not found or (found["state"] == "finished" and result_round == r["round"]):
                return None
            name = r["name"].replace("Grand Prix", "GP")
            found["title"] = f'{name} · ' + (f'Lap {found["lap"]}' if found["state"] == "live" else "Finished")
            return found
    return None


def get_f1(settings, now=None):
    """{"layout": "weekend" | "result", "title", "items", "next", "standings",
    "standings_title", "note"} for the board; off-season also "champion"
    (until the next season's calendar is out)."""
    now = now or clock.local_now()
    kind = settings["f1"]["standings"]
    out = {"layout": "weekend", "title": "Formula 1", "items": [], "standings": _standings(kind),
           "standings_title": "Teams" if kind == "teams" else "Drivers"}
    races = calendar()
    if races is None:
        out["note"] = "Couldn't reach the F1 results just now"
        return out
    if not races:  # a new year before its calendar is out: last season's
        races = calendar(season=str(now.year - 1)) or []
    live = _live(races, now, (_result() or {}).get("round") if any(
        r["sessions"][-1]["start"] - LIVE_FROM <= now < r["sessions"][-1]["start"] + LIVE_UNTIL for r in races) else None)
    if live:
        out["live"] = live  # drawn in place of the rest by firmware 1.0.103 on; older boards ignore it
    upcoming = [r for r in races if r["sessions"][-1]["end"] > now]
    done = [r for r in races if r["sessions"][-1]["end"] <= now]
    just_raced = done and now - done[-1]["sessions"][-1]["end"] < RESULT_FOR
    if just_raced:
        result = _result()
        if result and result["round"] == done[-1]["round"]:
            out.update(layout="result", items=result["items"], title=f'{result["name"]} · Result')
            return out
        if not upcoming:  # the season's last result isn't in yet
            out["note"] = "Results on their way"
            return out
        # Just raced, results not in yet: the next weekend meanwhile.
    elif not upcoming:
        return _off_season(out, done[-1]["season"] if done else "", kind, now)
    return _weekend(out, upcoming[0], now)


def _weekend(out, race, now, prefix=""):
    """The race weekend: every session, and a countdown to the next."""
    out["title"] = f'{prefix}Round {race["round"]} · {race["name"]}'
    nxt = None
    for s in race["sessions"]:
        state = "done" if s["end"] <= now else "live" if s["start"] <= now else "later"
        if state != "done" and nxt is None:
            nxt = s
            state = "live" if state == "live" else "next"
        out["items"].append({"day": f'{s["start"]:%a}', "label": s["label"], "time": f'{s["start"]:%H:%M}',
                             "state": state})
    out["next"] = {"label": LONG_NAMES.get(nxt["label"], nxt["label"]),
                   "when": "Live now" if nxt["start"] <= now else _countdown(nxt["start"] - now)}
    return out


def _off_season(out, season, kind, now):
    """After the last race's two days: the next season's first weekend if
    its calendar is out, else the champions; the finished season's final
    standings beside either."""
    if not season.isdigit():
        out["note"] = "No more races this season"
        return out
    following = str(int(season) + 1)
    out["standings"] = _standings(kind, season)
    out["standings_title"] = f'{season} {"Teams" if kind == "teams" else "Drivers"}'
    upcoming = [r for r in calendar(season=following) or [] if r["sessions"][-1]["end"] > now]
    if upcoming:
        return _weekend(out, upcoming[0], now, prefix=f"{following} · ")
    out["title"] = f"{season} · Season over"
    out["note"] = f"{following} calendar not out yet"  # what boards before 1.0.111 show
    champion = _champion(season)
    if champion:
        out["champion"] = champion
    return out


def f1_led(found):
    """Green while a session is on, otherwise off."""
    return "green" if any(i.get("state") == "live" for i in found.get("items", [])) else "off"
