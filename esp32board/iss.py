"""ISS passes: when the International Space Station can be seen from the
board's location over the next three days, worked out on the server with
PyEphem, and whether the sky should be clear for each.

A pass counts only while the station is sunlit and the sky is dark (the
Sun 6° or more below the horizon), at least `min_alt` high. Its brightness
is estimated from its distance and how much of it is lit.

Data: the station's orbit (TLE) from CelesTrak, keyless, cached 12 hours
(also fetched while the screen is off when the ISS moment is ticked); cloud
cover from Open-Meteo through sky.fetch_forecast. A clear pass can turn the
screen on (moments.py): from ISS_BEFORE before it until it ends."""

import math
import time
from datetime import timedelta

import ephem
import requests

from . import clock, sky

TLE_URL = "https://celestrak.org/NORAD/elements/gp.php?CATNR=25544&FORMAT=TLE"
HEADERS = {"User-Agent": "esp32-board/1.0"}
TLE_TTL = 12 * 3600
PASSES_TTL = 10 * 60
OFF_FORECAST_TTL = 3 * 3600  # cloud while the screen is off: only near a pass
HOURS = 72                   # how far ahead to look (the forecast's three days)
SHOWN = 4                    # passes sent to the board
STEP = 5                     # seconds between samples along a pass
DARK_SUN_ALT = -6            # civil twilight over: dark enough to see it
STD_MAG = -1.3               # brightness at 1,000 km, half lit
MIN_ALTS = (10, 20, 30, 40)
ISS_BEFORE = timedelta(minutes=5)

_TLE = {}     # {"timestamp", "lines"}
_PASSES = {}  # (lat, lon, min_alt) -> {"timestamp", "data"}


def fetch_tle():
    """The ISS's orbit as three TLE lines, cached; None if never reached."""
    if _TLE and time.time() - _TLE["timestamp"] < TLE_TTL:
        return _TLE["lines"]
    try:
        r = requests.get(TLE_URL, headers=HEADERS, timeout=8)
        r.raise_for_status()
        lines = [x.strip() for x in r.text.strip().splitlines() if x.strip()]
        if len(lines) != 3 or not lines[1].startswith("1 ") or not lines[2].startswith("2 "):
            raise ValueError("not a TLE")
        ephem.readtle(*lines)
    except (requests.RequestException, ValueError) as e:
        print(f"ISS orbit error: {e}")
        return _TLE.get("lines")
    _TLE.update(timestamp=time.time(), lines=lines)
    return lines


def _magnitude(range_m, elongation):
    """Rough brightness from distance and phase (elongation from the Sun
    as seen from the ground, radians)."""
    phase = math.pi - elongation
    lit = (math.sin(phase) + (math.pi - phase) * math.cos(phase)) / math.pi
    if lit <= 0:
        return None
    return STD_MAG + 5 * math.log10(range_m / 1e6) - 2.5 * math.log10(lit * math.pi)


def passes(lines, lat, lon, now, min_alt=10, hours=HOURS):
    """Visible passes starting within `hours` (or on now): [{"start",
    "end", "peak" (local datetimes), "alt" (°), "from", "to" (compass),
    "mag"}]."""
    sat = ephem.readtle(*lines)
    sun = ephem.Sun()
    obs = sky._observer(lat, lon, now - timedelta(minutes=20))
    obs.pressure = 0
    end_by = sky._ephem_date(now + timedelta(hours=hours))
    found = []
    for _ in range(80):
        try:
            rise, _, _, _, setting, _ = obs.next_pass(sat)
        except (ValueError, TypeError):
            break
        if rise is None or setting is None or rise > end_by:
            break
        seen = []
        t = rise
        while t <= setting:
            obs.date = t
            sat.compute(obs)
            sun.compute(obs)
            if sat.alt > 0 and not sat.eclipsed and math.degrees(sun.alt) <= DARK_SUN_ALT:
                elong = ephem.separation((sat.az, sat.alt), (sun.az, sun.alt))
                seen.append((ephem.Date(t), math.degrees(sat.alt), math.degrees(sat.az),
                             _magnitude(sat.range, float(elong))))
            t = ephem.Date(t + STEP * ephem.second)
        if seen:
            top = max(seen, key=lambda s: s[1])
            mags = [s[3] for s in seen if s[3] is not None]
            p = {"start": sky._local(seen[0][0]), "end": sky._local(seen[-1][0]), "peak": sky._local(top[0]),
                 "alt": round(top[1]), "from": sky.compass(seen[0][2]), "to": sky.compass(seen[-1][2]),
                 "mag": round(min(mags), 1) if mags else None}
            if p["alt"] >= min_alt and p["end"] > now and p["end"] - p["start"] >= timedelta(seconds=30):
                found.append(p)
        obs.date = ephem.Date(setting + ephem.minute)
    return found


def _passes(settings, now, fetch=True):
    loc, min_alt = settings["general"]["location"], settings["iss"]["min_alt"]
    key = (loc["lat"], loc["lon"], min_alt)
    hit = _PASSES.get(key)
    if hit and time.time() - hit["timestamp"] < PASSES_TTL and (not hit["data"] or hit["data"][-1]["end"] > now):
        return [p for p in hit["data"] if p["end"] > now]
    lines = fetch_tle() if fetch else _TLE.get("lines")
    if not lines:
        return None
    data = passes(lines, loc["lat"], loc["lon"], now, min_alt)
    _PASSES[key] = {"timestamp": time.time(), "data": data}
    return data


def cloud_at(hourly, when):
    """Cloud cover (%) in the hour of `when`, or None."""
    if not hourly:
        return None
    stamp = when.strftime("%Y-%m-%dT%H:00")
    try:
        value = hourly["cloud_cover"][hourly["time"].index(stamp)]
    except (KeyError, ValueError, IndexError):
        return None
    return value if isinstance(value, (int, float)) else None


def _clear(cloud, settings):
    return None if cloud is None else cloud < settings["sky"]["clear_below"]


def _day(when, now):
    if when.date() == now.date():
        return "Tonight" if when.hour >= 15 else "Today"
    if when.date() == (now + timedelta(days=1)).date():
        return "Tomorrow" if when.hour >= 6 else "Tonight"
    return f"{when:%a}"


def _until(p, now):
    if p["start"] <= now:
        return "Now"
    mins = math.ceil((p["start"] - now).total_seconds() / 60)
    if mins < 60:
        return f"In {mins} min"
    h, m = divmod(mins, 60)
    return f"In {h}h {m:02d}m" if h < 24 else f"{_day(p['start'], now)} {p['start']:%H:%M}"


def get_iss(settings, now=None):
    """{"title", "items": [{"day", "date" ("Wed 9 Dec"), "time", "end", "from", "to", "alt",
    "mag", "cloud", "clear"}] (the next first), "next": {"in", "status"
    ("now" | "soon" | "later")}, "red"}, or "note" without passes."""
    now = now or clock.local_now()
    loc = settings["general"]["location"]
    out = {"title": "ISS passes", "place": loc["name"], "items": [], "red": settings["sky"]["night_vision"]}
    found = _passes(settings, now)
    if found is None:
        out["note"] = "Can't get the ISS's orbit just now"
        return out
    if not found:
        out["note"] = "No passes you can see in the next 3 days"
        return out
    hourly = sky.fetch_forecast(loc["lat"], loc["lon"])
    for p in found[:SHOWN]:
        cloud = cloud_at(hourly, p["peak"])
        out["items"].append({"day": _day(p["start"], now), "date": f"{p['start']:%a} {p['start'].day} {p['start']:%b}",
                             "time": f"{p['start']:%H:%M}", "end": f"{p['end']:%H:%M}",
                             "from": p["from"], "to": p["to"], "alt": p["alt"],
                             "mag": f"{p['mag']:.1f}" if p["mag"] is not None else "",
                             "cloud": round(cloud) if cloud is not None else None,
                             "clear": _clear(cloud, settings)})
    first = found[0]
    status = "now" if first["start"] <= now else "soon" if first["start"] - now <= ISS_BEFORE * 3 else "later"
    out["next"] = {"in": _until(first, now), "status": status}
    return out


def moment(settings, now, screen_on):
    """A clear pass about to start or under way: (key, start) for its
    moment, else None. While the screen is off the orbit comes from a cache
    up to 12 hours old and the cloud forecast up to 3 hours old, fetched
    only around a pass."""
    found = _passes(settings, now)
    p = next((p for p in found or [] if p["start"] - ISS_BEFORE <= now < p["end"] + timedelta(minutes=1)), None)
    if not p:
        return None
    loc = settings["general"]["location"]
    hourly = sky.fetch_forecast(loc["lat"], loc["lon"], ttl=None if screen_on else OFF_FORECAST_TTL)
    if not _clear(cloud_at(hourly, p["peak"]), settings):
        return None
    return f"iss:{p['start']:%Y%m%d%H%M}", p["start"] - ISS_BEFORE


def iss_led(found, settings):
    """Green while a pass is on, amber in the minutes before; else off."""
    if settings["iss"]["led"] == "off" or not found.get("next"):
        return "off"
    return {"now": "green", "soon": "amber"}.get(found["next"]["status"], "off")
