"""Formula 1: the next race weekend (every session in UK time, a countdown
to the next one, "Live now" during it), or the last race's result for a
couple of days after it, with the championship standings beside.

Data: Jolpica (the keyless successor to the Ergast API), cached: the
season calendar 12 hours (also looked up while the screen is off, at most
that often, when the race-start moment is on), results and standings 30
minutes."""

import time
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


def calendar(fetch=True):
    """The season's races: [{"round", "name", "sessions": [{"label", "start",
    "end"}] in order, the race last}], or None."""
    data = _get("current.json", CALENDAR_TTL, fetch)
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
        races.append({"round": r.get("round", ""), "name": r.get("raceName", ""), "sessions": sessions})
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


def _standings(kind):
    path = "current/constructorStandings.json" if kind == "teams" else "current/driverStandings.json"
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


def get_f1(settings, now=None):
    """{"layout": "weekend" | "result", "title", "items", "next", "standings",
    "standings_title", "note"} for the board."""
    now = now or clock.local_now()
    kind = settings["f1"]["standings"]
    out = {"layout": "weekend", "title": "Formula 1", "items": [], "standings": _standings(kind),
           "standings_title": "Teams" if kind == "teams" else "Drivers"}
    races = calendar()
    if races is None:
        out["note"] = "Couldn't reach the F1 results just now"
        return out
    upcoming = [r for r in races if r["sessions"][-1]["end"] > now]
    done = [r for r in races if r["sessions"][-1]["end"] <= now]
    just_raced = done and now - done[-1]["sessions"][-1]["end"] < RESULT_FOR
    if not upcoming or just_raced:
        result = _result()
        if result and done and result["round"] == done[-1]["round"]:
            out.update(layout="result", items=result["items"], title=f'{result["name"]} · Result')
            return out
        if not upcoming:  # the season's over (or its last result isn't in yet)
            out["note"] = "Results on their way" if just_raced else "No more races this season"
            return out
        # Just raced, results not in yet: the next weekend meanwhile.
    race = upcoming[0]
    out["title"] = f'Round {race["round"]} · {race["name"]}'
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


def f1_led(found):
    """Green while a session is on, otherwise off."""
    return "green" if any(i.get("state") == "live" for i in found.get("items", [])) else "off"
