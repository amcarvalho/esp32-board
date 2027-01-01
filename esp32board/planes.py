"""Live plane positions, for when AeroDataBox is behind (see flight.py).

AeroDataBox can go on saying "Boarding" long after a flight has left. Once
one is due out, find() looks for its plane in adsb.lol's open feed (no key;
data under the ODbL) and follow() then reads its height, speed and position.

Nothing in the feed says which flight a plane is flying, and the public
callsign-to-route lists are often wrong, so find() needs proof: a plane of
that airline, on the way, whose recorded path starts at the departure
airport at about the right time. If another of the airline's departures
could be that plane just as well, there's no match: showing nothing is
better than showing someone else's flight.

adsb.lol allows 500 requests a day for each address, and fewer in a burst
(a 429 says how long to wait); DAILY stays well below that, over all
boards. Only its documented API is used."""

import math
import threading
import time
from datetime import datetime, timezone

import requests

API = "https://api.adsb.lol"
DAILY = 300
REACH = 250             # nm: the most one request covers
FASTEST = 9.0           # nm a minute, with a tailwind
CRUISE = 7.2            # nm a minute, for the arrival estimate
APPROACH = 8            # minutes added for the way down
BACK_OFF = 15 * 60      # after a 429 that doesn't say how long
NEAR_AIRPORT = 6        # nm
LOW = 3000              # ft
EARLY = 15 * 60         # a flight may leave this much before its time
TRACES = 2              # paths read in one look
RECHECK = 20 * 60       # a plane that wasn't it is left alone this long
OFF_COURSE = 35         # degrees between a plane and its flight's direction
CLEARER = 12            # degrees closer than the airline's other flights
# Airlines that fly under several callsign prefixes.
FAMILIES = [{"EZY", "EJU", "EZS"}, {"RYR", "RUK", "RYS", "MAY"}, {"WZZ", "WUK", "WMT", "WAZ"},
            {"BAW", "SHT", "CFE", "EFW"}, {"KLM", "KLC"}, {"DLH", "CLH"}]

_lock = threading.Lock()
_used = {"day": None, "count": 0, "wait": 0}   # wait: no requests before this


def _get(path):
    """The reply's JSON, or None (no answer, or today's requests are used up)."""
    today = datetime.now(timezone.utc).date()
    with _lock:
        if _used["day"] != today:
            _used.update(day=today, count=0)
        if _used["count"] >= DAILY or time.time() < _used["wait"]:
            return None
        _used["count"] += 1
    try:
        r = requests.get(API + path, timeout=10, headers={"User-Agent": "esp32-board/1.0"})
        if r.status_code == 429:
            try:
                wait = int(r.headers.get("Retry-After", ""))
            except ValueError:
                wait = BACK_OFF
            with _lock:
                _used["wait"] = time.time() + max(60, wait)
        if r.status_code != 200:
            print(f"adsb.lol: HTTP {r.status_code}")
            return None
        body = r.json()
        return body if isinstance(body, dict) else None
    except (requests.RequestException, ValueError) as e:
        print(f"adsb.lol: {type(e).__name__}")
        return None


# ---------- geometry: points are (lat, lon) ----------
def distance(a, b):
    """Nautical miles."""
    (la1, lo1), (la2, lo2) = [tuple(map(math.radians, p)) for p in (a, b)]
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 3440.065 * 2 * math.asin(min(1, math.sqrt(h)))


def bearing(a, b):
    (la1, lo1), (la2, lo2) = [tuple(map(math.radians, p)) for p in (a, b)]
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return math.degrees(math.atan2(y, x)) % 360


def turn(a, b):
    """Degrees between two bearings, 0-180."""
    return abs((a - b + 180) % 360 - 180)


def along(a, b, nm):
    """The point nm from a on the way to b."""
    d, brg, la, lo = nm / 3440.065, math.radians(bearing(a, b)), math.radians(a[0]), math.radians(a[1])
    la2 = math.asin(math.sin(la) * math.cos(d) + math.cos(la) * math.sin(d) * math.cos(brg))
    lo2 = lo + math.atan2(math.sin(brg) * math.sin(d) * math.cos(la), math.cos(d) - math.sin(la) * math.sin(la2))
    return math.degrees(la2), (math.degrees(lo2) + 540) % 360 - 180


def _point(a):
    lat, lon = a.get("lat"), a.get("lon")
    return (lat, lon) if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) else None


def _callsign(a):
    return str(a.get("flight") or "").strip().upper()


def family(icao):
    return next((f for f in FAMILIES if icao in f), {icao})


# ---------- finding it ----------
def took_off(hex_id, dep):
    """When this plane last left dep (epoch seconds), from its recorded
    path; None if it didn't, False if the path can't be had."""
    body = _get(f"/1/trace/full/{hex_id}")
    if body is None:
        return False
    start, left = body.get("timestamp"), None
    if not isinstance(start, (int, float)):
        return None
    for p in reversed(body.get("trace") or []):
        if p[1] is None or p[2] is None:
            continue
        near = distance((p[1], p[2]), dep) <= NEAR_AIRPORT
        flying = isinstance(p[3], (int, float))
        if left is None:
            if p[3] == "ground" and not near:
                return None  # it last left somewhere else
            if near and (p[3] == "ground" or flying and p[3] < LOW):
                left = start + p[0]
        elif near and flying:
            left = start + p[0]  # back to the moment it lifted off
        else:
            break
    return left


def find(dep, arr, airline, due, now, others, known, callsign=""):
    """The plane flying this flight: {"hex", "callsign", "left"}, or None.

    dep, arr: the airports' positions. airline: its ICAO code. due, now:
    epoch seconds. others(): the airline's other departures around then,
    [{"to": position or None, "left" (take-off, if known), "callsign", "hex"}], or None if that isn't known (only
    asked for once there's a candidate). known: {hex: (when read, take-off or
    None)}, kept by the caller, so the same paths aren't read again and again."""
    route, course = distance(dep, arr), bearing(dep, arr)
    out = min(route, max(0, now - due + EARLY) / 60 * FASTEST)
    prefixes, seen = family(airline), {}
    for i in range(3):
        nm = i * 400
        if i and nm - REACH > out:
            break
        lat, lon = along(dep, arr, min(nm, route)) if nm else dep
        for a in (_get(f"/v2/point/{lat:.3f}/{lon:.3f}/{REACH}") or {}).get("ac") or []:
            at = _point(a)
            if not at or not a.get("hex") or _callsign(a)[:3] not in prefixes:
                continue
            if not isinstance(a.get("alt_baro"), (int, float)) or (a.get("gs") or 0) < 100:
                continue
            gone, left = distance(dep, at), distance(at, arr)
            # Clear of the airport, no further than it could be, on the way
            # and (once past the first turns) flying towards the other end.
            if not NEAR_AIRPORT < gone <= out + 20 or gone + left > route * 1.15 + 40:
                continue
            if turn(bearing(dep, at), course) > OFF_COURSE:
                continue
            track = a.get("track")
            if gone > 30 and left > 60 and isinstance(track, (int, float)) and turn(track, bearing(at, arr)) > 60:
                continue
            seen[a["hex"]] = (gone + left, at, _callsign(a))

    rivals, read = None, 0
    for hex_id, (_, at, cs) in sorted(seen.items(), key=lambda kv: (kv[1][2] != callsign, kv[1][0])):
        when, left = known.get(hex_id, (0, None))
        if left is None and now - when >= RECHECK:
            if read >= TRACES:
                continue  # the others next time
            read += 1
            left = took_off(hex_id, dep)
            if left is False:
                continue
            known[hex_id] = (now, left)
        if left is None or left < due - EARLY:
            continue
        match = {"hex": hex_id, "callsign": cs, "left": left}
        if callsign and cs == callsign:
            return match
        if rivals is None:
            rivals = others()
            if rivals is None:
                return None
        # One that took off at another time isn't this plane.
        then = [r for r in rivals if r["left"] is None or abs(r["left"] - left) <= EARLY]
        if any(r["hex"] == hex_id.upper() or r["callsign"] and r["callsign"] == cs for r in then):
            continue
        heading = bearing(dep, at)
        # (Nor can one going who knows where be ruled out.)
        if all(r["to"] and turn(heading, bearing(dep, r["to"])) >= turn(heading, course) + CLEARER for r in then):
            return match
    return None


def follow(plane, arr, now):
    """Update plane with where it is: "feet", "kmh", "eta" and, once it's
    down, "landed" (epoch seconds). Unchanged if it can't be heard."""
    for a in (_get(f"/v2/hex/{plane['hex']}") or {}).get("ac") or []:
        at = _point(a)
        if not at or _callsign(a) != plane["callsign"]:
            continue  # no position, or already on its next flight
        to_go = distance(at, arr)
        if a.get("alt_baro") == "ground":
            if to_go <= NEAR_AIRPORT:
                plane["landed"] = now
            continue
        plane["feet"] = a.get("alt_baro")
        plane["kmh"] = (a.get("gs") or 0) * 1.852
        plane["eta"] = now + (to_go / CRUISE + APPROACH * min(1, to_go / 60)) * 60
