"""Sky tonight, for astrophotography: will the sky be clear, when is it
dark, where's the Moon, and what's worth photographing from where you
stand (the directions you can see, how high a target must be).

- Darkness: astronomical (Sun 18° below the horizon); in midsummer, when
  London never gets that dark, nautical (12°).
- Clouds: Open-Meteo's hourly forecast for the weather place, cached 30
  minutes; an hour is clear when cloud cover is at most the chosen
  percentage and rain is unlikely.
- Targets: the Moon, the planets and a built-in list of deep-sky objects
  that suit a city (bright clusters and galaxies, and emission nebulae
  for a narrowband filter), worked out with PyEphem on the server (no
  outside call), sampled every 15 minutes through the night. A target
  counts while it's above the minimum altitude in one of the directions
  you can see (each covers 45°), or high overhead (60°+) when that's
  ticked."""

import math
import time
from datetime import datetime, timedelta, timezone

import ephem
import requests

from . import clock
from .clock import LOCAL_TZ

FORECAST_API = "https://api.open-meteo.com/v1/forecast"
HEADERS = {"User-Agent": "esp32-board/1.0"}
FORECAST_TTL = 30 * 60
TARGETS_TTL = 10 * 60
STEP = timedelta(minutes=15)
OVERHEAD_ALT = 60
MIN_DSO_HOURS = 0.75   # a deep-sky target must be in view this long
SHOWN = 5              # targets on the screen

DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
MIN_ALTS = (10, 15, 20, 25, 30, 40)
UNTIL = ("dawn", "23", "00", "01", "02", "03", "04")
CLEAR_BELOW = (10, 20, 30, 40, 50)
KINDS = {  # settings key -> label on the settings page
    "moon": "The Moon",
    "planets": "Planets",
    "deep_sky": "Clusters and galaxies",
    "nebulae": "Nebulae (narrowband)",
}

# (name on the board, what it is, kind for settings, RA (hours), Dec (°), magnitude)
CATALOGUE = (
    ("M45 Pleiades", "cluster", "deep_sky", 3.790, 24.12, 1.6),
    ("M31 Andromeda", "galaxy", "deep_sky", 0.712, 41.27, 3.4),
    ("M42 Orion Nebula", "nebula", "deep_sky", 5.588, -5.39, 4.0),
    ("M13 Hercules Cluster", "globular", "deep_sky", 16.695, 36.46, 5.8),
    ("M92", "globular", "deep_sky", 17.285, 43.14, 6.4),
    ("M3", "globular", "deep_sky", 13.703, 28.38, 6.2),
    ("M5", "globular", "deep_sky", 15.310, 2.08, 5.6),
    ("M15", "globular", "deep_sky", 21.500, 12.17, 6.2),
    ("M2", "globular", "deep_sky", 21.558, -0.82, 6.5),
    ("Double Cluster", "cluster", "deep_sky", 2.333, 57.13, 3.7),
    ("M44 Beehive", "cluster", "deep_sky", 8.668, 19.98, 3.1),
    ("M35", "cluster", "deep_sky", 6.148, 24.33, 5.1),
    ("M37", "cluster", "deep_sky", 5.873, 32.55, 5.6),
    ("M36", "cluster", "deep_sky", 5.602, 34.13, 6.0),
    ("M38", "cluster", "deep_sky", 5.478, 35.83, 6.4),
    ("NGC 457 Owl Cluster", "cluster", "deep_sky", 1.318, 58.33, 6.4),
    ("M81 Bode's Galaxy", "galaxy", "deep_sky", 9.927, 69.07, 6.9),
    ("M82 Cigar Galaxy", "galaxy", "deep_sky", 9.930, 69.68, 8.4),
    ("M51 Whirlpool", "galaxy", "deep_sky", 13.498, 47.20, 8.4),
    ("M101 Pinwheel", "galaxy", "deep_sky", 14.053, 54.35, 7.9),
    ("M33 Triangulum", "galaxy", "deep_sky", 1.565, 30.66, 5.7),
    ("M106", "galaxy", "deep_sky", 12.317, 47.30, 8.4),
    ("M63 Sunflower", "galaxy", "deep_sky", 13.263, 42.03, 8.6),
    ("M64 Black Eye", "galaxy", "deep_sky", 12.945, 21.68, 8.5),
    ("M104 Sombrero", "galaxy", "deep_sky", 12.667, -11.62, 8.0),
    ("M57 Ring Nebula", "planetary", "deep_sky", 18.893, 33.03, 8.8),
    ("M27 Dumbbell", "planetary", "deep_sky", 19.993, 22.72, 7.5),
    ("M11 Wild Duck", "cluster", "deep_sky", 18.852, -6.27, 5.8),
    ("M78", "nebula", "deep_sky", 5.778, 0.05, 8.3),
    ("Albireo", "double", "deep_sky", 19.512, 27.96, 3.1),
    ("NGC 7000 North America", "nebula", "nebulae", 20.988, 44.33, 4.0),
    ("IC 1805 Heart", "nebula", "nebulae", 2.557, 61.45, 6.5),
    ("IC 1848 Soul", "nebula", "nebulae", 2.853, 60.43, 6.5),
    ("Rosette Nebula", "nebula", "nebulae", 6.562, 5.00, 9.0),
    ("NGC 6888 Crescent", "nebula", "nebulae", 20.200, 38.35, 7.4),
    ("Veil Nebula", "nebula", "nebulae", 20.850, 30.70, 7.0),
    ("M8 Lagoon", "nebula", "nebulae", 18.060, -24.38, 6.0),
    ("M16 Eagle", "nebula", "nebulae", 18.313, -13.82, 6.0),
    ("M17 Omega", "nebula", "nebulae", 18.347, -16.17, 6.0),
    ("Horsehead and Flame", "nebula", "nebulae", 5.682, -2.46, 7.0),
    ("NGC 7635 Bubble", "nebula", "nebulae", 23.345, 61.20, 10.0),
    ("IC 1396 Elephant's Trunk", "nebula", "nebulae", 21.652, 57.50, 5.0),
    ("NGC 281 Pacman", "nebula", "nebulae", 0.880, 56.62, 7.4),
    ("IC 405 Flaming Star", "nebula", "nebulae", 5.270, 34.27, 6.0),
    ("NGC 2264 Cone", "nebula", "nebulae", 6.685, 9.88, 3.9),
    ("IC 443 Jellyfish", "nebula", "nebulae", 6.283, 22.52, 12.0),
    ("California Nebula", "nebula", "nebulae", 4.057, 36.42, 6.0),
    ("M1 Crab Nebula", "nebula", "nebulae", 5.575, 22.02, 8.4),
    ("Sadr Region", "nebula", "nebulae", 20.367, 40.25, 7.0),
)
PLANETS = (("Mercury", ephem.Mercury), ("Venus", ephem.Venus), ("Mars", ephem.Mars),
           ("Jupiter", ephem.Jupiter), ("Saturn", ephem.Saturn), ("Uranus", ephem.Uranus))

_FORECAST = {}  # (lat, lon) -> {"timestamp", "data"}
_TARGETS = {}   # (lat, lon, view..., window start) -> {"timestamp", "data"}


# ---------------- time and darkness ----------------

def _ephem_date(dt):
    return ephem.Date(dt.astimezone(timezone.utc).replace(tzinfo=None))


def _local(d):
    return ephem.Date(d).datetime().replace(tzinfo=timezone.utc).astimezone(LOCAL_TZ)


def _observer(lat, lon, when):
    o = ephem.Observer()
    o.lat, o.lon, o.elevation = str(lat), str(lon), 0
    o.date = _ephem_date(when)
    return o


def night(lat, lon, now, until="dawn"):
    """(start, end, "astronomical" | "nautical") of tonight's darkness, from
    now if it's already dark, ended early at `until` o'clock; None if it
    never gets dark enough."""
    for horizon, kind in (("-18", "astronomical"), ("-12", "nautical")):
        o = _observer(lat, lon, now)
        o.horizon = horizon
        sun = ephem.Sun()
        try:
            sun.compute(o)
            if math.degrees(float(sun.alt)) <= float(horizon):
                start = now
            else:
                start = _local(o.next_setting(sun, use_center=True))
            o.date = _ephem_date(start)
            end = _local(o.next_rising(sun, use_center=True))
        except (ephem.AlwaysUpError, ephem.NeverUpError):
            continue
        if until != "dawn":
            stop = start.replace(hour=int(until), minute=0, second=0, microsecond=0)
            if stop <= start:
                stop += timedelta(days=1)
            if stop < end:
                end = stop
        return start, end, kind
    return None


# ---------------- clouds ----------------

def fetch_forecast(lat, lon, ttl=None):
    """Open-Meteo's hourly cloud and more, cached FORECAST_TTL (or `ttl`)."""
    key = (lat, lon)
    hit = _FORECAST.get(key)
    if hit and time.time() - hit["timestamp"] < (ttl or FORECAST_TTL):
        return hit["data"]
    params = {
        "latitude": lat, "longitude": lon, "timezone": "Europe/London", "forecast_days": 3,
        "hourly": "cloud_cover,precipitation_probability,temperature_2m,dew_point_2m,wind_speed_10m",
    }
    try:
        r = requests.get(FORECAST_API, params=params, headers=HEADERS, timeout=8)
        r.raise_for_status()
        data = r.json()["hourly"]
        if not isinstance(data.get("time"), list):
            raise ValueError("no hourly times")
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        print(f"Sky forecast error: {e}")
        return hit["data"] if hit else None
    _FORECAST[key] = {"timestamp": time.time(), "data": data}
    return data


def _hhmm(dt):
    return f"{dt:%H:%M}"


def clouds(hourly, start, end, clear_below):
    """{"hours": [{"h", "cloud", "clear"}], "verdict", "status", "details"}
    for the hours of the night; None without a forecast."""
    if not hourly:
        return None
    index = {t: i for i, t in enumerate(hourly["time"])}
    hours, hour = [], start.replace(minute=0, second=0, microsecond=0)
    while hour < end:
        i = index.get(hour.strftime("%Y-%m-%dT%H:00"))
        if i is not None and hourly["cloud_cover"][i] is not None:
            cloud = int(hourly["cloud_cover"][i])
            rain = hourly["precipitation_probability"][i] or 0
            hours.append({"h": f"{hour:%H}", "cloud": cloud, "clear": cloud <= clear_below and rain < 40,
                          "at": hour, "i": i})
        hour += timedelta(hours=1)
    if not hours:
        return None

    # The longest clear stretch.
    best, run = (0, 0), None
    for n, h in enumerate(hours + [{"clear": False}]):
        if h["clear"] and run is None:
            run = n
        elif not h["clear"] and run is not None:
            if n - run > best[1] - best[0]:
                best = (run, n)
            run = None
    length = best[1] - best[0]
    if length == len(hours):
        verdict, status = "Clear all night", "clear"
    elif length:
        a = max(hours[best[0]]["at"], start)
        b = min(hours[best[1] - 1]["at"] + timedelta(hours=1), end)
        verdict = f"{'Clear' if length >= 2 else 'Brief gap'} {_hhmm(a)}-{_hhmm(b)}"
        status = "clear" if length >= 2 else "partly"
    elif min(h["cloud"] for h in hours) <= 60:
        verdict, status = "Mostly cloudy", "cloudy"
    else:
        verdict, status = "Cloudy all night", "cloudy"

    idx = [h["i"] for h in hours]
    temps = [hourly["temperature_2m"][i] for i in idx if hourly["temperature_2m"][i] is not None]
    winds = [hourly["wind_speed_10m"][i] for i in idx if hourly["wind_speed_10m"][i] is not None]
    spreads = [hourly["temperature_2m"][i] - hourly["dew_point_2m"][i] for i in idx
               if hourly["temperature_2m"][i] is not None and hourly["dew_point_2m"][i] is not None]
    details = []
    if temps:
        details.append(f"Low {round(min(temps))}°")
    if winds:
        details.append(f"wind {round(max(winds))} km/h")
    if spreads and min(spreads) <= 2:
        details.append("dew likely")
    return {"hours": [{"h": h["h"], "cloud": h["cloud"], "clear": h["clear"]} for h in hours],
            "verdict": verdict, "status": status, "details": " · ".join(details)}


# ---------------- the Moon and targets ----------------

def compass(az):
    return DIRECTIONS[int((az + 22.5) // 45) % 8]


def in_view(alt, az, sky):
    if alt < sky["min_alt"]:
        return False
    if sky["overhead"] and alt >= OVERHEAD_ALT:
        return True
    return compass(az) in sky["view"]


def _samples(start, end):
    t = start
    while t <= end:
        yield t
        t += STEP


def moon(lat, lon, start, end):
    """{"illumination" %, "waxing", "text"} for the night."""
    o = _observer(lat, lon, start)
    m = ephem.Moon(o)
    illum = round(m.phase)
    o.date = _ephem_date(start + timedelta(days=1))
    waxing = ephem.Moon(o).phase > m.phase
    o.date = _ephem_date(start)
    up = m.alt > 0
    try:
        change = _local(o.next_setting(m) if up else o.next_rising(m))
    except (ephem.AlwaysUpError, ephem.NeverUpError):
        change = None
    if change and change < end:
        text = f"{'sets' if up else 'rises'} {_hhmm(change)}"
    else:
        text = "up all night" if up else "down all night"
    # How much of the night it's up, for the bright-Moon advice.
    ups = []
    for t in _samples(start, end):
        o.date = _ephem_date(t)
        m.compute(o)
        ups.append(m.alt > 0)
    return {"illumination": illum, "waxing": waxing, "text": f"Moon {illum}% · {text}",
            "up_share": sum(ups) / len(ups) if ups else 0}


def _track(body, lat, lon, start, end, sky):
    """When body is in view tonight: None, or {"hours", "best" (time),
    "alt", "dir", "from", "to"}."""
    o = _observer(lat, lon, start)
    seen = []
    for t in _samples(start, end):
        o.date = _ephem_date(t)
        body.compute(o)
        alt, az = math.degrees(float(body.alt)), math.degrees(float(body.az))
        if in_view(alt, az, sky):
            seen.append((t, alt, az))
    if not seen:
        return None
    t, alt, az = max(seen, key=lambda s: s[1])
    return {"hours": len(seen) * STEP.total_seconds() / 3600, "best": _hhmm(t), "alt": round(alt),
            "dir": "Overhead" if alt >= 80 else compass(az), "from": _hhmm(seen[0][0]),
            "to": _hhmm(min(seen[-1][0] + STEP, end))}


def targets(lat, lon, start, end, sky, bright_moon):
    """Up to SHOWN targets: [{"name", "kind", "best", "alt", "dir", "from",
    "to"}]: the Moon and up to two planets, then the best deep-sky objects
    (longest in view), listed brightest first."""
    solar, deep = [], []
    if "moon" in sky["targets"]:
        found = _track(ephem.Moon(), lat, lon, start, end, sky)
        if found:
            solar.append(({"name": "The Moon", "kind": "moon", "mag": -12.0, **found}, -12.0))
    if "planets" in sky["targets"]:
        for name, cls in PLANETS:
            body = cls()
            found = _track(body, lat, lon, start, end, sky)
            if found and found["hours"] >= 0.5:
                solar.append(({"name": name, "kind": "planet", "mag": float(body.mag), **found}, float(body.mag)))
    for name, what, kind, ra, dec, mag in CATALOGUE:
        if kind not in sky["targets"]:
            continue
        body = ephem.FixedBody()
        body._ra, body._dec, body._epoch = math.radians(ra * 15), math.radians(dec), ephem.J2000
        found = _track(body, lat, lon, start, end, sky)
        if not found or found["hours"] < MIN_DSO_HOURS:
            continue
        # Longer in view and brighter first; a bright Moon favours nebulae
        # (narrowband) over galaxies.
        score = found["hours"] - mag / 4
        if bright_moon:
            score += 2 if kind == "nebulae" else -2 if what == "galaxy" else 0
        deep.append(({"name": name, "kind": what, "mag": mag, **found}, score))
    solar.sort(key=lambda x: x[1])
    deep.sort(key=lambda x: -x[1])
    solar, deep = [s for s, _ in solar], [d for d, _ in deep]
    shown = solar[:2] + deep[:SHOWN - 2]
    for rest in (solar[2:], deep[SHOWN - 2:]):
        shown += rest[:SHOWN - len(shown)]
    shown.sort(key=lambda t: t["mag"])  # brightest first
    for t in shown:
        t.pop("hours")
        t.pop("mag")
    return shown


# ---------------- the display ----------------

def get_sky(settings, now=None):
    """{"title", "items" (targets), "night": {"from", "to", "dark"},
    "verdict", "status", "hours", "details", "moon", "note"}."""
    now = now or clock.local_now()
    sky, loc = settings["sky"], settings["general"]["location"]
    lat, lon = loc["lat"], loc["lon"]
    out = {"title": "Sky tonight", "items": [], "place": loc["name"]}
    found = night(lat, lon, now, sky["until"])
    if not found:
        out.update(verdict="No dark sky tonight", status="cloudy", hours=[], details="",
                   note="The Sun doesn't get far enough below the horizon")
        return out
    start, end, dark = found
    out["night"] = {"from": _hhmm(start), "to": _hhmm(end), "dark": dark}

    c = clouds(fetch_forecast(lat, lon), start, end, sky["clear_below"])
    if c:
        out.update(c)
    else:
        out.update(verdict="No cloud forecast", status="unknown", hours=[], details="")

    m = moon(lat, lon, start, end)
    out["moon"] = {k: m[k] for k in ("illumination", "waxing", "text")}
    bright = m["illumination"] >= 60 and m["up_share"] >= 0.5
    if bright:
        out["note"] = "Bright Moon: a night for narrowband"
    elif dark == "nautical":
        out["note"] = "No full darkness tonight"

    key = (lat, lon, tuple(sky["view"]), sky["overhead"], sky["min_alt"], tuple(sky["targets"]),
           start.strftime("%Y%m%d%H%M") if start != now else start.strftime("%Y%m%d%H"), end, bright)
    hit = _TARGETS.get(key)
    if hit and time.time() - hit["timestamp"] < TARGETS_TTL:
        out["items"] = hit["data"]
    else:
        out["items"] = targets(lat, lon, start, end, sky, bright)
        _TARGETS.clear()  # one night's worth is plenty
        _TARGETS[key] = {"timestamp": time.time(), "data": out["items"]}
    if not out["items"]:
        out["empty"] = "Nothing in your view tonight"
    return out


def sky_led(found, settings):
    """Green: a clear stretch of 2 hours or more tonight; amber: a shorter
    gap; red: cloudy; off without a forecast or when turned off."""
    if settings["sky"]["led"] == "off":
        return "off"
    return {"clear": "green", "partly": "amber", "cloudy": "red"}.get(found.get("status"), "off")
