"""Flight: follow one flight (picked on the board's page) until it lands.

Anyone the board is shared with searches by departure and arrival airport
and day, then picks a flight (or types its number). The board then shows
it: status, the route with a plane along it, departure and arrival times
(each airport's local time, like a ticket), the delay, a countdown, and
height and speed in the air. An hour after landing (or a few hours after a
cancellation) it stops by itself.

Data: AeroDataBox, with the server's key in AERODATABOX (RapidAPI by
default; AERODATABOX_VIA=apimarket or direct for those gateways). Its free
plan is small, so: searches are cached CACHE_SEARCH per airport and half
day; the tracked flight's status is fetched only while it's on the screen,
every STATUS_NEAR around take-off, landing and in the air, else every
STATUS_FAR. The plane's progress comes from the times, without calls.

The tracked flight is kept in boards.flight (JSON), apart from the
settings, so saving the settings page never touches it:
{"number", "date", "dep", "arr", "showing", "since"}."""

import json
import os
import re
import time
from datetime import date as date_cls, datetime, timedelta, timezone

import requests

from . import clock, db

GATEWAYS = {
    "rapidapi": "https://aerodatabox.p.rapidapi.com",
    "apimarket": "https://prod.api.market/api/v1/aedbx/aerodatabox",
    "direct": "https://api.aerodatabox.com",
}
CACHE_SEARCH = 30 * 60
STATUS_NEAR = 10 * 60
STATUS_FAR = 30 * 60
ERROR_RETRY = 5 * 60
HICCUP_RETRY = 15               # a search that timed out or got a server error: soon again
DONE_AFTER_LANDING = 60 * 60
DONE_AFTER_CANCEL = 3 * 3600
NUMBER = re.compile(r"^[A-Z0-9]{2,3}\d{1,4}[A-Z]?$")
AIRPORT = re.compile(r"^[A-Z]{3}$")
# Per person, for the search (each costs API units).
SEARCHES = (20, 3600)

_SEARCH = {}   # (dep, from, to) -> {"timestamp", "for" (seconds kept), "flights" | "error"}
_STATUS = {}   # board_id -> {"timestamp", "key", "flight" | "error"}


class FlightError(Exception):
    """A problem to show on the page or the board. `hiccup`: likely to
    work if tried again (no answer, or a server error)."""

    def __init__(self, text, hiccup=False):
        super().__init__(text)
        self.hiccup = hiccup


def ready():
    return bool(os.getenv("AERODATABOX"))


def _headers():
    key = os.getenv("AERODATABOX", "")
    via = os.getenv("AERODATABOX_VIA", "rapidapi")
    h = {"Accept": "application/json", "User-Agent": "esp32-board/1.0"}
    if via == "apimarket":
        h["x-api-market-key"] = key
    elif via == "direct":
        h["X-Api-Key"] = key
    else:
        h.update({"X-RapidAPI-Key": key, "X-RapidAPI-Host": "aerodatabox.p.rapidapi.com"})
    return h


def _get(path, params, tries=1):
    """The reply's JSON (None if empty). `tries` above 1 only where nobody's
    board is waiting for the answer."""
    base = GATEWAYS.get(os.getenv("AERODATABOX_VIA", "rapidapi"), GATEWAYS["rapidapi"])
    for left in reversed(range(tries)):
        try:
            r = requests.get(base + path, params=params, headers=_headers(), timeout=10, allow_redirects=False)
            break
        except requests.RequestException as e:
            print(f"AeroDataBox: {type(e).__name__}")  # never the request (it has the key)
            if not left:
                raise FlightError("Can't reach the flight data service just now", hiccup=True) from None
    if r.status_code == 204:
        return None
    if r.status_code in (401, 403):
        print(f"AeroDataBox: HTTP {r.status_code}")
        raise FlightError("The flight data service didn't accept the server's key")
    if r.status_code == 429:
        raise FlightError("The flight data service's limit is used up for now")
    if r.status_code != 200:
        print(f"AeroDataBox: HTTP {r.status_code} for {path.split('/')[1]}")
        raise FlightError("The flight data service isn't answering just now", hiccup=r.status_code >= 500)
    try:
        return r.json()
    except ValueError:
        raise FlightError("The flight data service sent something unexpected") from None


# ---------- times ----------
def _utc(t):
    """A DateTimeContract's UTC time as an aware datetime, or None."""
    if not isinstance(t, dict) or not isinstance(t.get("utc"), str):
        return None
    try:
        return datetime.fromisoformat(t["utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def _local_hm(t):
    """"10:30" from a DateTimeContract's local time ("2026-12-06 10:30+00:00")."""
    text = t.get("local") if isinstance(t, dict) else None
    m = re.search(r"[ T](\d{2}:\d{2})", text or "")
    return m.group(1) if m else ""


def _best(move, keys=("runwayTime", "revisedTime", "predictedTime", "scheduledTime")):
    for k in keys:
        if _utc(move.get(k)):
            return move[k]
    return None


def _mins(td):
    return int(td.total_seconds() // 60)


def span(minutes):
    """"45m", "1h 05m", "2d 3h"."""
    minutes = max(0, minutes)
    h, m = divmod(minutes, 60)
    if h >= 48:
        return f"{h // 24}d {h % 24}h"
    return f"{h}h {m:02d}m" if h else f"{m}m"


# ---------- search ----------
def windows(day, now):
    """(from, to) local-time strings for the day's two halves (a search
    covers at most 12 hours); today's past half is skipped."""
    out = []
    for start, end in (("00:00", "11:59"), ("12:00", "23:59")):
        if day == now.date() and end < now.strftime("%H:%M"):
            continue
        out.append((f"{day.isoformat()}T{start}", f"{day.isoformat()}T{end}"))
    return out


def _airport_flights(dep, frm, to):
    key = (dep, frm, to)
    hit = _SEARCH.get(key)
    if hit and time.time() - hit["timestamp"] < hit["for"]:
        if "error" in hit:
            raise FlightError(hit["error"])
        return hit["flights"]
    try:
        body = _get(f"/flights/airports/iata/{dep}/{frm}/{to}",
                    {"direction": "Departure", "withLeg": "true", "withCancelled": "true",
                     "withCodeshared": "false", "withCargo": "false", "withPrivate": "false",
                     "withLocation": "false"}, tries=2)
    except FlightError as e:
        _SEARCH[key] = {"timestamp": time.time(), "for": HICCUP_RETRY if e.hiccup else ERROR_RETRY, "error": str(e)}
        raise
    flights = (body.get("departures") if isinstance(body, dict) else None) or []
    _SEARCH[key] = {"timestamp": time.time(), "for": CACHE_SEARCH, "flights": flights}
    return flights


def search(dep, arr, day, now=None):
    """Flights from dep to arr (IATA codes) leaving on `day`, by departure
    time: [{"number", "airline", "departs", "arrives", "status"}]."""
    now = now or clock.local_now()
    found = []
    for frm, to in windows(day, now):
        for f in _airport_flights(dep, frm, to):
            if not isinstance(f, dict):
                continue
            leg_dep, leg_arr = f.get("departure") or {}, f.get("arrival") or {}
            if ((leg_arr.get("airport") or {}).get("iata") or "").upper() != arr:
                continue
            number = re.sub(r"\s+", "", str(f.get("number") or "")).upper()
            if not NUMBER.match(number):
                continue
            sched = _utc(leg_dep.get("scheduledTime"))
            found.append({"number": number, "label": str(f.get("number") or number),
                          "airline": str((f.get("airline") or {}).get("name") or ""),
                          "departs": _local_hm(leg_dep.get("scheduledTime")),
                          "arrives": _local_hm(leg_arr.get("scheduledTime")),
                          # A departures board only knows the flight left.
                          "status": "Departed" if f.get("status") in ("Departed", "EnRoute", "Approaching")
                          else STATUS.get(f.get("status"), ("", ""))[0],
                          "_at": sched or datetime.max.replace(tzinfo=timezone.utc)})
    found.sort(key=lambda f: f["_at"])
    for f in found:
        del f["_at"]
    return found


# ---------- the tracked flight ----------
def current(board_id):
    with db.connect() as conn:
        row = conn.execute("SELECT flight FROM boards WHERE id = ?", (board_id,)).fetchone()
    try:
        rec = json.loads(row["flight"]) if row and row["flight"] else None
    except ValueError:
        rec = None
    return rec if isinstance(rec, dict) and rec.get("number") else None


def _save(board_id, rec):
    with db.connect() as conn:
        conn.execute("UPDATE boards SET flight = ? WHERE id = ?", (json.dumps(rec) if rec else None, board_id))


def track(board_id, number, day, dep="", arr=""):
    """Follow this flight; the board switches to it."""
    _save(board_id, {"number": number, "date": day.isoformat(), "dep": dep, "arr": arr,
                     "showing": True, "since": time.time()})
    _STATUS.pop(board_id, None)


def stop(board_id):
    _save(board_id, None)
    _STATUS.pop(board_id, None)


def set_showing(board_id, showing):
    rec = current(board_id)
    if rec and rec.get("showing") != showing:
        rec["showing"] = showing
        _save(board_id, rec)


def forget(board_id):
    _STATUS.pop(board_id, None)


def _due(entry):
    """Seconds the cached status is good for."""
    if "error" in entry:
        return ERROR_RETRY
    f = entry["flight"]
    if f.get("status") in ("Departed", "EnRoute", "Approaching", "Boarding", "GateClosed", "Delayed"):
        return STATUS_NEAR
    now = datetime.now(timezone.utc)
    for move in (f.get("departure") or {}, f.get("arrival") or {}):
        t = _utc(_best(move) or {})
        if t and abs((t - now).total_seconds()) < 3600:
            return STATUS_NEAR
    return STATUS_FAR


def status(board_id, rec):
    """The flight from AeroDataBox (a FlightContract), cached."""
    key = (rec["number"], rec["date"])
    hit = _STATUS.get(board_id)
    if hit and hit["key"] == key and time.time() - hit["timestamp"] < _due(hit):
        if "error" in hit:
            raise FlightError(hit["error"])
        return hit["flight"]
    try:
        body = _get(f"/flights/number/{rec['number']}/{rec['date']}",
                    {"dateLocalRole": "Departure", "withLocation": "true", "withAircraftImage": "false"})
    except FlightError as e:
        if hit and hit["key"] == key and "flight" in hit:
            return hit["flight"]  # a blip: keep the last we knew
        _STATUS[board_id] = {"timestamp": time.time(), "key": key, "error": str(e)}
        raise
    items = [f for f in (body or []) if isinstance(f, dict)] if isinstance(body, list) else []
    if not items:
        _STATUS[board_id] = {"timestamp": time.time(), "key": key, "error": "Flight not found"}
        raise FlightError(f"{rec['number']} not found on that day")
    pick = next((f for f in items if ((f.get("departure") or {}).get("airport") or {}).get("iata") == rec.get("dep")),
                items[0])
    _STATUS[board_id] = {"timestamp": time.time(), "key": key, "flight": pick}
    return pick


# AeroDataBox status -> (what the board says, kind: ok | late | air | landed | bad)
STATUS = {
    "Unknown": ("Scheduled", "ok"), "Expected": ("Scheduled", "ok"), "CheckIn": ("Check-in", "ok"),
    "Boarding": ("Boarding", "ok"), "GateClosed": ("Gate closed", "ok"), "Delayed": ("Delayed", "late"),
    "Departed": ("In the air", "air"), "EnRoute": ("In the air", "air"), "Approaching": ("Landing soon", "air"),
    "Arrived": ("Landed", "landed"), "Canceled": ("Cancelled", "bad"), "CanceledUncertain": ("Cancelled?", "bad"),
    "Diverted": ("Diverted", "bad"),
}


def _place(move):
    a = move.get("airport") or {}
    return {"code": str(a.get("iata") or a.get("icao") or "?"),
            "city": str(a.get("municipalityName") or a.get("shortName") or a.get("name") or "")}


def _times(move, label_before, label_after, done):
    sched, best = move.get("scheduledTime"), _best(move)
    out = {"label": label_after if done else label_before, "time": _local_hm(best or {}) or "--:--", "late": ""}
    s, b = _utc(sched), _utc(best or {})
    out["_late"] = _mins(b - s) if s and b else 0
    if s and b:
        late = out["_late"]
        if late >= 5:
            out["late"] = f"+{span(late)}"
            out["sched"] = _local_hm(sched)
        elif late <= -5:
            out["late"] = f"-{span(-late)}"
            out["sched"] = _local_hm(sched)
    return out


def for_board(f, now_utc):
    """What the board draws for a FlightContract."""
    dep, arr = f.get("departure") or {}, f.get("arrival") or {}
    text, kind = STATUS.get(f.get("status"), ("Scheduled", "ok"))
    t_dep, t_arr = _utc(_best(dep) or {}), _utc(_best(arr) or {})
    took_off = kind in ("air", "landed") or bool(_utc(dep.get("runwayTime") or {}))
    landed = kind == "landed"
    d = _times(dep, "Departs", "Departed", took_off)
    a = _times(arr, "Arrives", "Landed", landed)
    if kind == "ok" and d.pop("_late") >= 15:
        text, kind = "Delayed", "late"
    d.pop("_late", None)
    a.pop("_late", None)
    progress = 0
    if landed:
        progress = 100
    elif took_off and t_dep and t_arr and t_arr > t_dep:
        progress = max(1, min(99, round(100 * (now_utc - t_dep).total_seconds() / (t_arr - t_dep).total_seconds())))
    countdown = ""
    if kind == "bad":
        countdown = ""
    elif landed:
        countdown = f"Landed at {a['time']}"
    elif took_off and t_arr:
        countdown = f"Lands in {span(_mins(t_arr - now_utc))}" if t_arr > now_utc else "Landing now"
    elif t_dep:
        countdown = f"Departs in {span(_mins(t_dep - now_utc))}" if t_dep > now_utc else "Departing now"
    info = ""
    loc = f.get("location") or {}
    if kind == "air" and isinstance(loc, dict):
        alt = (loc.get("altitude") or {}).get("feet")
        speed = (loc.get("groundSpeed") or {}).get("kmPerHour")
        parts = []
        if isinstance(alt, (int, float)) and alt > 0:
            parts.append(f"{round(alt, -2):,.0f} ft")
        if isinstance(speed, (int, float)) and speed > 0:
            parts.append(f"{round(speed):,} km/h")
        info = "  ·  ".join(parts)
    model = str((f.get("aircraft") or {}).get("model") or "")
    return {"number": str(f.get("number") or ""), "airline": str((f.get("airline") or {}).get("name") or ""),
            "status": text, "kind": kind, "from": _place(dep), "to": _place(arr), "dep": d, "arr": a,
            "progress": progress, "countdown": countdown, "info": info or model}


def finished(f, now_utc):
    """True once the flight is over: landed an hour ago, cancelled hours ago."""
    dep, arr = f.get("departure") or {}, f.get("arrival") or {}
    kind = STATUS.get(f.get("status"), ("", ""))[1]
    landed = _utc(_best(arr) or {})
    if kind == "landed" and landed and (now_utc - landed).total_seconds() > DONE_AFTER_LANDING:
        return True
    sched = _utc(dep.get("scheduledTime") or {})
    return kind == "bad" and sched is not None and (now_utc - sched).total_seconds() > DONE_AFTER_CANCEL


def get_flight(board_id, rec, now=None):
    """For the board: for_board(), or {"note"} when there's nothing to show.
    Stops tracking once the flight is over."""
    now = now or clock.local_now()
    now_utc = now.astimezone(timezone.utc)
    out = {"title": "Flight " + rec["number"], "items": []}
    if now.date() > date_cls.fromisoformat(rec["date"]) + timedelta(days=2):
        stop(board_id)
        out["note"] = "That flight is over"
        return out
    if not ready():
        out["note"] = "Flight data isn't set up on this server"
        return out
    try:
        f = status(board_id, rec)
    except FlightError as e:
        out["note"] = str(e)
        return out
    if finished(f, now_utc):
        stop(board_id)
    out.update(for_board(f, now_utc))
    return out


def flight_led(found):
    return {"air": "blue", "late": "amber", "landed": "green", "bad": "red"}.get(found.get("kind"), "off")
