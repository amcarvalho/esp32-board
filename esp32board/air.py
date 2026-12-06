"""Pollen: today's grass, tree and weed pollen for the weather display's
place (the display is called Pollen; its mode is still "air"). The UK
Daily Air Quality Index (DAQI, 1-10) is still worked out and sent, for the
board's first firmware with this display, which drew it.

Data: Open-Meteo's air-quality API (CAMS forecasts, keyless), cached 30
minutes. Open-Meteo gives pollutant concentrations, so the DAQI is worked
out here with DEFRA's bands:

- PM2.5 and PM10: 24-hour running mean;
- ozone: 8-hour running mean;
- nitrogen dioxide and sulphur dioxide: the hourly value (DEFRA uses a
  15-minute mean for SO2; hourly is what there is).

The index is the highest of the pollutants'. Pollen is only forecast in
Europe, in season; elsewhere it's left out."""

import time
from datetime import timedelta

import requests

from . import clock

API = "https://air-quality-api.open-meteo.com/v1/air-quality"
HEADERS = {"User-Agent": "esp32-board/1.0"}
TTL = 30 * 60
HOURS = 24  # the forecast bars
_CACHE = {}  # (lat, lon) -> {"timestamp", "data"}

# DEFRA DAQI: the upper limit (µg/m³) of indices 1-9 for each pollutant;
# above the last, 10. (name on the board, Open-Meteo key, hours averaged)
POLLUTANTS = (
    ("PM2.5", "pm2_5", 24, (11, 23, 35, 41, 47, 53, 58, 64, 70)),
    ("PM10", "pm10", 24, (16, 33, 50, 58, 66, 75, 83, 91, 100)),
    ("NO2", "nitrogen_dioxide", 1, (67, 134, 200, 267, 334, 400, 467, 534, 600)),
    ("Ozone", "ozone", 8, (33, 66, 100, 120, 140, 160, 187, 213, 240)),
    ("SO2", "sulphur_dioxide", 1, (88, 177, 266, 354, 443, 532, 710, 887, 1064)),
)
BANDS = ((3, "Low"), (6, "Moderate"), (9, "High"), (10, "Very high"))
ADVICE = {
    "Low": "Good day to be outside",
    "Moderate": "Sensitive? Take it easy",
    "High": "Ease off hard exercise",
    "Very high": "Avoid hard exercise outside",
}

# Pollen (grains/m³): the lowest count for Low, Moderate, High and Very
# high, after the Met Office's grass and birch bands.
POLLEN = (
    ("Grass", ("grass_pollen",), (1, 30, 50, 150)),
    ("Trees", ("birch_pollen", "alder_pollen", "olive_pollen"), (1, 40, 80, 200)),
    ("Weeds", ("mugwort_pollen", "ragweed_pollen"), (1, 10, 50, 200)),
)
POLLEN_WORDS = ("None", "Low", "Moderate", "High", "Very high")


def fetch(lat, lon):
    """Open-Meteo's hourly data (yesterday to tomorrow), cached; None if
    unreachable and nothing is cached."""
    key = (lat, lon)
    hit = _CACHE.get(key)
    if hit and time.time() - hit["timestamp"] < TTL:
        return hit["data"]
    params = {
        "latitude": lat, "longitude": lon, "timezone": "Europe/London", "past_days": 1, "forecast_days": 2,
        "hourly": ",".join([p[1] for p in POLLUTANTS] + [k for _, keys, _ in POLLEN for k in keys]),
    }
    try:
        r = requests.get(API, params=params, headers=HEADERS, timeout=8)
        r.raise_for_status()
        data = r.json()["hourly"]
        if not isinstance(data.get("time"), list):
            raise ValueError("no hourly times")
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        print(f"Air quality error: {e}")
        return hit["data"] if hit else None
    _CACHE[key] = {"timestamp": time.time(), "data": data}
    return data


def band(index):
    return next(name for top, name in BANDS if index <= top)


def _sub_index(value, limits):
    return next((i + 1 for i, top in enumerate(limits) if value <= top), 10)


def daqi(hourly, i):
    """(index, main pollutant) for hour i, or None without data."""
    best = None
    for name, key, hours, limits in POLLUTANTS:
        values = [v for v in (hourly.get(key) or [])[max(0, i - hours + 1):i + 1] if v is not None]
        if not values:
            continue
        index = _sub_index(sum(values) / len(values), limits)
        if best is None or index > best[0]:
            best = (index, name)
    return best


def pollen_today(hourly, today):
    """[{"name", "level" 0-4, "word"}] (today's highest), or None where
    pollen isn't forecast."""
    hours = [i for i, t in enumerate(hourly["time"]) if t.startswith(today)]
    out, seen = [], False
    for name, keys, limits in POLLEN:
        values = [v for k in keys for v in (hourly.get(k) or [])[hours[0]:hours[-1] + 1] if v is not None] \
            if hours else []
        seen = seen or bool(values)
        top = max(values, default=0)
        level = sum(1 for low in limits if top >= low)
        out.append({"name": name, "level": level, "word": POLLEN_WORDS[level]})
    return out if seen else None


def headline(pollen):
    """(the day's level 0-4, a line for it): "High grass pollen", "Low tree
    and weed pollen", "No pollen today"."""
    top = max((p["level"] for p in pollen), default=0)
    if not top:
        return 0, "No pollen today"
    names = [{"Trees": "tree", "Weeds": "weed"}.get(p["name"], p["name"].lower()) for p in pollen if p["level"] == top]
    return top, f'{POLLEN_WORDS[top]} {" and ".join(names)} pollen'


def get_air(settings, now=None):
    """The pollen display: {"title", "items": [], "pollen": [{"name",
    "level", "word"}] or None, "level" (the day's highest), "headline"},
    or "note" without a forecast. Also "aqi", "hours", "start", "peak" (the
    air quality index), which only the board's first firmware with this
    display draws."""
    now = now or clock.local_now()
    loc = settings["general"]["location"]
    out = {"title": loc["name"], "items": []}
    hourly = fetch(loc["lat"], loc["lon"])
    stamp = now.strftime("%Y-%m-%dT%H:00")
    if not hourly or stamp not in hourly["time"]:
        out["note"] = "No pollen forecast just now"
        return out
    pollen = pollen_today(hourly, now.strftime("%Y-%m-%d"))
    out["pollen"] = pollen
    if pollen is None:
        out["headline"], out["level"] = "Pollen isn't forecast here", 0
    else:
        out["level"], out["headline"] = headline(pollen)

    i = hourly["time"].index(stamp)
    current = daqi(hourly, i)
    if current:
        index, main = current
        hours = []
        for j in range(i, min(i + HOURS, len(hourly["time"]))):
            found = daqi(hourly, j)
            hours.append(found[0] if found else 0)
        peak = max(range(len(hours)), key=lambda j: (hours[j], -j))
        advice = ADVICE[band(index)]
        if out["level"] >= 3 and index <= 3:
            advice = "Hay fever likely today"
        out.update(aqi={"index": index, "band": band(index), "main": main, "advice": advice},
                   hours=hours, start=now.hour,
                   peak={"index": hours[peak], "at": f'{(now + timedelta(hours=peak)):%H}:00' if peak else "now"})
    return out


def air_led(found, settings):
    """By today's pollen: green (none or low), amber (moderate), red (high
    or very high); off without a pollen forecast."""
    if settings["air"]["led"] == "off" or not found.get("pollen"):
        return "off"
    level = found.get("level", 0)
    return "red" if level >= 3 else "amber" if level == 2 else "green"
