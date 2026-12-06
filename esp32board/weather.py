"""Weather display: Open-Meteo forecast, what to wear, and the LED rule."""

import time
from datetime import datetime, timedelta, timezone

import requests


# ================= WEATHER =================
WEATHER_API = "https://api.open-meteo.com/v1/forecast"
GEOCODING_API = "https://geocoding-api.open-meteo.com/v1/search"
_WEATHER_CACHE = {}  # (lat, lon) -> {"timestamp", "data"}
WEATHER_CACHE_SECONDS = 600

# WMO weather code -> (summary, icon). Icons the firmware draws:
# sun, partly, cloud, fog, drizzle, rain, snow, storm.
WMO = {
    0: ("Sunny", "sun"), 1: ("Mostly sunny", "partly"), 2: ("Partly cloudy", "partly"),
    3: ("Cloudy", "cloud"), 45: ("Fog", "fog"), 48: ("Freezing fog", "fog"),
    51: ("Light drizzle", "drizzle"), 53: ("Drizzle", "drizzle"), 55: ("Heavy drizzle", "drizzle"),
    56: ("Freezing drizzle", "drizzle"), 57: ("Freezing drizzle", "drizzle"),
    61: ("Light rain", "rain"), 63: ("Rain", "rain"), 65: ("Heavy rain", "rain"),
    66: ("Freezing rain", "rain"), 67: ("Freezing rain", "rain"),
    71: ("Light snow", "snow"), 73: ("Snow", "snow"), 75: ("Heavy snow", "snow"), 77: ("Snow grains", "snow"),
    80: ("Showers", "rain"), 81: ("Showers", "rain"), 82: ("Heavy showers", "rain"),
    85: ("Snow showers", "snow"), 86: ("Snow showers", "snow"),
    95: ("Thunderstorms", "storm"), 96: ("Thunderstorms", "storm"), 99: ("Thunderstorms", "storm"),
}

# Parts of the day shown on each card: (label, first hour, last hour).
DAY_PARTS = (("Morning", 7, 11), ("Afternoon", 12, 17), ("Evening", 18, 22))
WAKING_HOURS = (7, 22)


def wmo(code):
    return WMO.get(code, ("Unknown", "cloud"))


def geocode(query):
    """Look up a place by name. "London" or "London, Ontario" (the part
    after the comma picks between places of the same name). Returns a
    location dict, None if not found; raises RequestException if the
    service can't be reached."""
    name, _, hint = (p.strip() for p in query.partition(","))
    if not name:
        return None
    r = requests.get(GEOCODING_API, params={"name": name, "count": 10, "language": "en", "format": "json"}, timeout=5)
    r.raise_for_status()
    results = r.json().get("results") or []
    if hint:
        h = hint.lower()
        results = [x for x in results
                   if any(str(x.get(k, "")).lower().startswith(h) for k in ("admin1", "country", "country_code"))]
    if not results:
        return None
    x = results[0]
    return {
        "name": x["name"],
        "region": x.get("admin1", ""),
        "country": x.get("country", ""),
        "lat": round(x["latitude"], 5),
        "lon": round(x["longitude"], 5),
    }


def describe_location(loc):
    return ", ".join(p for p in (loc.get("name"), loc.get("region"), loc.get("country")) if p)


def fetch_forecast(lat, lon):
    key = (lat, lon)
    now = time.time()
    hit = _WEATHER_CACHE.get(key)
    if hit and now - hit["timestamp"] < WEATHER_CACHE_SECONDS:
        return hit["data"]
    params = {
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 2,
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                 "precipitation_sum,wind_speed_10m_max,wind_gusts_10m_max,uv_index_max",
        "hourly": "temperature_2m,apparent_temperature,precipitation_probability,precipitation,weather_code",
    }
    try:
        r = requests.get(WEATHER_API, params=params, timeout=5)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        print(f"Weather API error: {e}")
        return hit["data"] if hit else None
    _WEATHER_CACHE[key] = {"timestamp": now, "data": data}
    return data


def what_to_wear(coldest_feel, rain_chance, rain_mm, snow, uv, gusts, rain_threshold):
    """Short clothing tip from the waking-hours forecast."""
    if coldest_feel <= 4:
        base = "Warm coat"
    elif coldest_feel <= 10:
        base = "Coat"
    elif coldest_feel <= 15:
        base = "Jacket"
    elif coldest_feel <= 19:
        base = "Light layer"
    else:
        base = "T-shirt"

    extras = []
    if snow:
        extras.append("boots")
    if rain_chance >= rain_threshold or rain_mm >= 1:
        extras.append("umbrella")
    if uv >= 5:
        extras.append("sunscreen")
    if gusts >= 50 and "umbrella" not in extras:
        extras.append("windproof")
    return " + ".join([base] + extras[:2])


def _round(x):
    return int(round(x)) if x is not None else None


def summarise_day(data, index, label, cfg):
    daily, hourly = data["daily"], data["hourly"]
    date = daily["time"][index]
    hours = [i for i, t in enumerate(hourly["time"]) if t.startswith(date)]

    def window(first, last):
        return [i for i in hours if first <= int(hourly["time"][i][11:13]) <= last]

    def values(key, idx):
        return [hourly[key][i] for i in idx if hourly[key][i] is not None]

    parts = []
    for part_label, first, last in DAY_PARTS:
        idx = window(first, last)
        temps = values("temperature_2m", idx)
        codes = values("weather_code", idx)
        chances = values("precipitation_probability", idx)
        parts.append({
            "label": part_label,
            "temp": _round(sum(temps) / len(temps)) if temps else None,
            "rain_chance": max(chances) if chances else 0,
            # The worst weather in the window (WMO codes rise with severity).
            "icon": wmo(max(codes))[1] if codes else "cloud",
        })

    waking = window(*WAKING_HOURS)
    feels = values("apparent_temperature", waking)
    chances = values("precipitation_probability", waking)
    code = daily["weather_code"][index]
    summary, icon = wmo(code)
    rain_chance = max(chances) if chances else (daily["precipitation_probability_max"][index] or 0)
    # Rain while you're out and about, not overnight.
    rain_mm = sum(values("precipitation", waking))
    gusts = daily["wind_gusts_10m_max"][index] or 0
    uv = daily["uv_index_max"][index] or 0
    coldest_feel = min(feels) if feels else daily["temperature_2m_min"][index]

    return {
        "label": label,
        "day": datetime.strptime(date, "%Y-%m-%d").strftime("%a %-d"),
        "summary": summary,
        "icon": icon,
        "high": _round(daily["temperature_2m_max"][index]),
        "low": _round(daily["temperature_2m_min"][index]),
        "rain_chance": rain_chance,
        "rain_mm": round(rain_mm, 1),
        "wind": _round(daily["wind_speed_10m_max"][index]),
        "gusts": _round(gusts),
        "uv": round(uv, 1),
        "parts": parts,
        "wear": what_to_wear(coldest_feel, rain_chance, rain_mm, icon == "snow", uv, gusts,
                             cfg["rain_threshold"]),
        "umbrella": rain_chance >= cfg["rain_threshold"] or rain_mm >= 1,
    }


def _local_hour(data):
    offset = timedelta(seconds=data.get("utc_offset_seconds", 0))
    return (datetime.now(timezone.utc) + offset).hour


def place(settings):
    """The place the weather screen shows: the board's location, or the
    second place once BOOT has been held."""
    cfg = settings["weather"]
    return cfg["second"] if cfg["showing"] == "second" and cfg["second"] else settings["general"]["location"]


def other_place(settings):
    """The name of the place holding BOOT switches to, or None."""
    cfg = settings["weather"]
    if not cfg["second"]:
        return None
    return settings["general"]["location"]["name"] if cfg["showing"] == "second" else cfg["second"]["name"]


def toggle_place(settings):
    """Hold BOOT: switch between the two places; False without a second."""
    cfg = settings["weather"]
    if not cfg["second"]:
        return False
    cfg["showing"] = "home" if cfg["showing"] == "second" else "second"
    return True


def get_weather(settings):
    """[today, tomorrow] cards for place(settings); the one to look at now
    has focus=True (today until switch_hour, then tomorrow)."""
    cfg = settings["weather"]
    loc = place(settings)
    data = fetch_forecast(loc["lat"], loc["lon"])
    if not data or len(data.get("daily", {}).get("time", [])) < 2:
        return []
    days = [summarise_day(data, 0, "Today", cfg), summarise_day(data, 1, "Tomorrow", cfg)]
    focus = 1 if _local_hour(data) >= cfg["switch_hour"] else 0
    for i, d in enumerate(days):
        d["focus"] = i == focus
    return days


def weather_led(days, settings):
    cfg = settings["weather"]
    if cfg["led"] == "off" or not days:
        return "off"
    focus = next((d for d in days if d["focus"]), days[0])
    return "blue" if focus["umbrella"] else "green"
