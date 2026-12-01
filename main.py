import copy
import io
import json
import os
import random
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from flask import Flask, Response, abort, jsonify, redirect, render_template, request, url_for
from PIL import Image, ImageOps

TFL_APP_ID = os.getenv("TFL_APP_ID")
TFL_APP_KEY = os.getenv("TFL_APP_KEY")
TFL_API = "https://api.tfl.gov.uk"

app = Flask(__name__)


def _env_int(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


# ================= DISPLAYS =================
# What the board can show. Order matters: the board's button steps
# through them in this order. Adding a display here also needs firmware
# that knows how to draw it.
MODES = {
    "bus": {
        "name": "Bus arrivals",
        "icon": "🚌",
        "desc": "Next buses from a stop",
    },
    "tube": {
        "name": "Tube status",
        "icon": "🚇",
        "desc": "Status of 1 or 3 lines",
    },
    "weather": {
        "name": "Weather",
        "icon": "🌤️",
        "desc": "Today and tomorrow, to decide what to wear",
    },
    "photo": {
        "name": "Photo",
        "icon": "🖼️",
        "desc": "A photo from your Immich library",
    },
}

# Lines that can be shown on the tube display: TfL line id -> (name, colour).
LINES = {
    "bakerloo": ("Bakerloo", "#B36305"),
    "central": ("Central", "#E32017"),
    "circle": ("Circle", "#FFD300"),
    "district": ("District", "#00782A"),
    "hammersmith-city": ("Hammersmith & City", "#F3A9BB"),
    "jubilee": ("Jubilee", "#A0A5A9"),
    "metropolitan": ("Metropolitan", "#9B0056"),
    "northern": ("Northern", "#000000"),
    "piccadilly": ("Piccadilly", "#003688"),
    "victoria": ("Victoria", "#0098D4"),
    "waterloo-city": ("Waterloo & City", "#95CDBA"),
    "elizabeth": ("Elizabeth", "#6950A1"),
    "dlr": ("DLR", "#00A4A7"),
    "liberty": ("Liberty", "#61686B"),
    "lioness": ("Lioness", "#FAA61A"),
    "mildmay": ("Mildmay", "#006FE6"),
    "suffragette": ("Suffragette", "#18A95D"),
    "weaver": ("Weaver", "#9B0058"),
    "windrush": ("Windrush", "#DC241F"),
}
MAX_TUBE_LINES = 3  # what fits on the screen
TUBE_LAYOUTS = (1, 3)  # lines shown: one big card, or three cards

# TfL statusSeverity values that count as running normally:
# 10 Good Service, 18 No Step Free Access, 19 Information.
GOOD_SEVERITIES = {10, 18, 19}

# ================= SETTINGS =================
# Everything configurable lives here and is edited on the form at /.
# Environment variables only provide the first-run defaults.
_env_lines = [
    l.strip().lower()
    for l in os.getenv("TFL_TUBE_LINES", "northern,victoria,district").split(",")
    if l.strip().lower() in LINES
][:MAX_TUBE_LINES]
if len(_env_lines) != MAX_TUBE_LINES:
    _env_lines = ["northern", "victoria", "district"]

LOCAL_TZ = ZoneInfo("Europe/London")
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MAX_WINDOWS = 3

DEFAULT_SETTINGS = {
    "mode": "bus",
    # Applies to every display.
    "general": {
        # "always", or "schedule": on only during the windows below.
        "screen": "schedule",
        # Times are UK local time; days are 0 = Monday .. 6 = Sunday.
        # A window may cross midnight (start later than end).
        "windows": [{"start": "07:15", "end": "08:00", "days": [0, 1, 2, 3, 4]}],
        # The BOOT button (or a reboot) turns the screen on for this long.
        "wake_minutes": 5,
        # Displays the BOOT button rotates through (in MODES order). The
        # one showing ("mode") is always one of these.
        "displays": list(MODES),
    },
    "bus": {
        "stop_id": os.getenv("TFL_STOP_ID", ""),
        "results": _env_int("TFL_RESULTS_LIMIT", 5),
        "led_route": os.getenv("BOARD_LED_ROUTE", ""),
        "red_within": 3,
        "amber_within": 5,
    },
    "tube": {
        # 1: one line, big text, the LED follows it. 3: three lines and
        # led_slot (0-2) says which of them the LED follows.
        "layout": 3,
        "lines": _env_lines,
        "led_slot": 0,
    },
    "weather": {
        "location": {
            "name": "London",
            "region": "England",
            "country": "United Kingdom",
            "lat": 51.50853,
            "lon": -0.12574,
        },
        # From this hour the board highlights tomorrow instead of today.
        "switch_hour": 18,
        # Rain chance (%) from which an umbrella is suggested.
        "rain_threshold": 50,
        # "rain": LED blue if an umbrella is needed on the highlighted day,
        # green if not. "off": LED off.
        "led": "rain",
    },
    "photo": {
        # "memories": on this day in past years (falls back to favourites),
        # "favorites": any favourite, "album": any photo in album_id.
        "source": "memories",
        "album_id": "",
        # A new photo every this many seconds (the board checks in every
        # 15s, so changes land within 15s of this).
        "interval": 30,
    },
}

SETTINGS_FILE = os.getenv("BOARD_SETTINGS_FILE", "/data/settings.json")


def _legacy_mode_file():
    # Before settings.json, only the mode was saved, in mode.json.
    return os.path.join(os.path.dirname(SETTINGS_FILE), "mode.json")


def load_settings():
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    saved = None
    try:
        with open(SETTINGS_FILE) as f:
            saved = json.load(f)
    except (OSError, ValueError):
        try:
            with open(_legacy_mode_file()) as f:
                saved = {"mode": json.load(f).get("mode")}
        except (OSError, ValueError, AttributeError):
            pass

    if isinstance(saved, dict):
        if saved.get("mode") in MODES:
            settings["mode"] = saved["mode"]
        for section in (k for k in settings if k != "mode"):
            if isinstance(saved.get(section), dict):
                for key, value in saved[section].items():
                    if key in settings[section] and type(value) is type(settings[section][key]):
                        settings[section][key] = value
        _migrate_tube(settings["tube"], saved.get("tube"))
    _fix_displays(settings)
    return settings


def _fix_displays(settings):
    """Keep the rotation list valid (known displays, in MODES order, at
    least one) and the display showing inside it."""
    general = settings["general"]
    chosen = [m for m in MODES if m in general["displays"]] or list(MODES)
    general["displays"] = chosen
    if settings["mode"] not in chosen:
        settings["mode"] = chosen[0]


def _migrate_tube(tube, saved):
    """Keep tube settings valid: always 3 known lines, a valid layout and
    LED slot. Older settings had 1-3 lines and an LED line by name."""
    lines = [l for l in tube["lines"] if l in LINES][:MAX_TUBE_LINES]
    for fallback in DEFAULT_SETTINGS["tube"]["lines"] + list(LINES):
        if len(lines) == MAX_TUBE_LINES:
            break
        if fallback not in lines:
            lines.append(fallback)
    tube["lines"] = lines
    if tube["layout"] not in TUBE_LAYOUTS:
        tube["layout"] = 3
    if isinstance(saved, dict) and "led_slot" not in saved and saved.get("led_line") in lines:
        tube["led_slot"] = lines.index(saved["led_line"])
    if not 0 <= tube["led_slot"] < MAX_TUBE_LINES:
        tube["led_slot"] = 0


def save_settings(settings):
    os.makedirs(os.path.dirname(SETTINGS_FILE) or ".", exist_ok=True)
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(settings, f, indent=2)
    os.replace(tmp, SETTINGS_FILE)


def get_mode():
    return load_settings()["mode"]


def set_mode(mode):
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode}")
    settings = load_settings()
    settings["mode"] = mode
    save_settings(settings)


# ================= TFL =================
_TFL_CACHE = {}  # path -> {"timestamp", "data"}


def tfl_get(path, ttl):
    """GET a TfL API path, cached for `ttl` seconds. On error, returns the
    last good response (or None if there never was one)."""
    now = time.time()
    hit = _TFL_CACHE.get(path)
    if hit and now - hit["timestamp"] < ttl:
        return hit["data"]

    params = {"app_id": TFL_APP_ID, "app_key": TFL_APP_KEY}
    try:
        r = requests.get(TFL_API + path, params=params, timeout=5)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        print(f"TfL API error: {e}")
        return hit["data"] if hit else None

    _TFL_CACHE[path] = {"timestamp": now, "data": data}
    return data


# ================= BUS =================
def _truncate_destination(name):
    """Return destination text up to the first comma (trimmed)."""
    if not isinstance(name, str):
        return name
    return name.split(',', 1)[0].strip()


def get_arrivals(stop_id):
    if not stop_id:
        return []
    data = tfl_get(f"/StopPoint/{stop_id}/Arrivals", ttl=20)
    return sorted(data or [], key=lambda a: a.get("timeToStation", 0))


def get_next_buses(settings=None):
    """Next arrival of each route at the stop, soonest first."""
    cfg = (settings or load_settings())["bus"]
    seen_routes = set()
    buses = []
    for a in get_arrivals(cfg["stop_id"]):
        route = a.get("lineName")
        if route in seen_routes:
            continue
        seen_routes.add(route)
        buses.append({
            "route": route,
            "destination": _truncate_destination(a.get("destinationName")),
            "due_in_minutes": max(a.get("timeToStation", 0) // 60, 0),
        })
        if len(buses) == cfg["results"]:
            break
    return buses


def bus_led(settings=None):
    """LED for the bus display, from the next arrival of the LED route:
    due within red_within -> red, within amber_within -> amber, later or
    not coming -> green. No LED route set -> green."""
    cfg = (settings or load_settings())["bus"]
    route = cfg["led_route"].strip().lower()
    if not route:
        return "green"
    for a in get_arrivals(cfg["stop_id"]):
        if str(a.get("lineName", "")).lower() == route:
            due = max(a.get("timeToStation", 0) // 60, 0)
            if due <= cfg["red_within"]:
                return "red"
            if due <= cfg["amber_within"]:
                return "amber"
            return "green"
    return "green"


def get_stop_name(stop_id):
    """e.g. "Clapham Common Station (Stop K)", or None if unknown."""
    if not stop_id:
        return None
    data = tfl_get(f"/StopPoint/{stop_id}", ttl=24 * 3600)
    if not isinstance(data, dict):
        return None
    name = data.get("commonName") or stop_id
    indicator = data.get("indicator")
    return f"{name} ({indicator})" if indicator else name


def stop_exists(stop_id):
    """True/False if TfL says so; None if TfL couldn't be reached."""
    params = {"app_id": TFL_APP_ID, "app_key": TFL_APP_KEY}
    try:
        r = requests.get(f"{TFL_API}/StopPoint/{stop_id}", params=params, timeout=5)
    except requests.RequestException:
        return None
    if r.status_code in (400, 404):
        return False
    return r.ok or None


# ================= TUBE =================
def summarise_line_status(line):
    """Turn one TfL Line/Status entry into
    {line, colour, status, headline, severity, reason}.

    A line can report several statuses at once (e.g. "Minor Delays" and
    "Part Closure"). Descriptions are joined in TfL's order without
    duplicates; `headline`/`severity` are the worst (lowest) TfL
    statusSeverity, where 10 is "Good Service" and 20 is "Service Closed"
    (overnight).
    """
    line_id = line.get("id")
    name = line.get("name", line_id)
    statuses = line.get("lineStatuses") or []
    descriptions = []
    reasons = []
    for s in statuses:
        desc = s.get("statusSeverityDescription")
        if desc and desc not in descriptions:
            descriptions.append(desc)
        reason = _strip_line_prefix((s.get("reason") or "").strip(), name)
        if reason and reason not in reasons:
            reasons.append(reason)

    rated = [s for s in statuses if "statusSeverity" in s]
    worst = min(rated, key=lambda s: s["statusSeverity"]) if rated else None
    return {
        "line": name,
        "colour": LINES.get(line_id, (None, "#6A707C"))[1],
        "status": ", ".join(descriptions) or "Unknown",
        # Single worst status, short enough for a badge on the display.
        "headline": (worst or {}).get("statusSeverityDescription") or "Unknown",
        "severity": worst["statusSeverity"] if worst else None,
        "reason": " ".join(reasons),
    }


def _strip_line_prefix(reason, name):
    """TfL reasons start with e.g. "DISTRICT LINE: "; drop that."""
    prefix = f"{name} line:".lower()
    if isinstance(name, str) and reason.lower().startswith(prefix):
        return reason[len(prefix):].strip()
    return reason


def get_line_statuses(line_ids):
    """{line id: summary} for the given lines."""
    ids = sorted(set(line_ids))
    if not ids:
        return {}
    data = tfl_get(f"/Line/{','.join(ids)}/Status", ttl=60) or []
    return {l.get("id"): summarise_line_status(l) for l in data}


def _tube_line_ids(cfg):
    """The lines shown: the first one, or all three."""
    return cfg["lines"][:cfg["layout"]]


def tube_led_line(cfg):
    """With one line the LED follows it; with three, the chosen slot."""
    return cfg["lines"][0] if cfg["layout"] == 1 else cfg["lines"][cfg["led_slot"]]


def get_tube_status(settings=None):
    """Status of the shown lines, in order. One item means the board
    draws the single-line layout."""
    cfg = (settings or load_settings())["tube"]
    shown = _tube_line_ids(cfg)
    statuses = get_line_statuses(shown)
    return [statuses[l] for l in shown if l in statuses]


def tube_led(settings=None):
    """Green if the LED line is running normally, red if not, off if its
    status is unknown."""
    cfg = (settings or load_settings())["tube"]
    led_line = tube_led_line(cfg)
    status = get_line_statuses(_tube_line_ids(cfg)).get(led_line)
    if not status or status["severity"] is None:
        return "off"
    return "green" if status["severity"] in GOOD_SEVERITIES else "red"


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


def get_weather(settings=None):
    """[today, tomorrow] cards; the one to look at now has focus=True
    (today until switch_hour, then tomorrow)."""
    cfg = (settings or load_settings())["weather"]
    loc = cfg["location"]
    data = fetch_forecast(loc["lat"], loc["lon"])
    if not data or len(data.get("daily", {}).get("time", [])) < 2:
        return []
    days = [summarise_day(data, 0, "Today", cfg), summarise_day(data, 1, "Tomorrow", cfg)]
    focus = 1 if _local_hour(data) >= cfg["switch_hour"] else 0
    for i, d in enumerate(days):
        d["focus"] = i == focus
    return days


def weather_led(days, settings=None):
    cfg = (settings or load_settings())["weather"]
    if cfg["led"] == "off" or not days:
        return "off"
    focus = next((d for d in days if d["focus"]), days[0])
    return "blue" if focus["umbrella"] else "green"


# ================= PHOTO (IMMICH) =================
IMMICH_URL = os.getenv("IMMICH_URL", "").rstrip("/")
IMMICH_API_KEY = os.getenv("IMMICH_API_KEY", "")
PHOTO_W, PHOTO_H = 320, 155  # the screen above the bottom row
PHOTO_SOURCES = {
    "memories": "On this day (past years), else a favourite",
    "favorites": "Random favourite",
    "album": "Random from an album",
}
PHOTO_INTERVALS = {15: "15 seconds", 30: "30 seconds", 60: "1 minute", 120: "2 minutes",
                   300: "5 minutes", 600: "10 minutes", 1800: "30 minutes", 3600: "1 hour"}
# If the board hasn't asked for the photo for this long, the screen was
# off: show a new photo when it comes back on.
PHOTO_ABSENT_SECONDS = 45
_PHOTO = {"id": None, "taken": None, "chosen_at": 0, "served_at": 0, "key": None, "recent": []}
_PHOTO_PIXELS = {}  # asset id -> RGB565 bytes (last couple only)


class ImmichError(Exception):
    pass


def immich(method, path, **kwargs):
    if not (IMMICH_URL and IMMICH_API_KEY):
        raise ImmichError("Immich isn't set up (IMMICH_URL / IMMICH_API_KEY).")
    try:
        r = requests.request(method, IMMICH_URL + path, headers={"x-api-key": IMMICH_API_KEY},
                             timeout=10, **kwargs)
    except requests.RequestException as e:
        raise ImmichError(f"Can't reach Immich: {e}") from e
    if r.status_code in (401, 403):
        raise ImmichError("Immich rejected the API key.")
    if not r.ok:
        raise ImmichError(f"Immich error {r.status_code}.")
    return r


def immich_albums():
    """[(id, "Name (N)")], or None if Immich isn't set up or reachable."""
    try:
        albums = immich("GET", "/api/albums").json()
    except (ImmichError, ValueError):
        return None
    albums.sort(key=lambda a: a.get("albumName", "").lower())
    return [(a["id"], f'{a.get("albumName", "Untitled")} ({a.get("assetCount", 0)})') for a in albums]


def _images(assets):
    return [a for a in assets or [] if a.get("type") == "IMAGE" and not a.get("isTrashed")]


def _random_photo(**filters):
    body = {"size": 1, "type": "IMAGE", **filters}
    found = _images(immich("POST", "/api/search/random", json=body).json())
    return found[0] if found else None


def _memory_photo(today):
    memories = immich("GET", "/api/memories", params={"for": today.isoformat()}).json()
    candidates = [a for m in memories or [] for a in _images(m.get("assets"))]
    return random.choice(candidates) if candidates else None


def pick_photo(cfg, today=None):
    """An Immich asset dict for the configured source, or None."""
    today = today or _local_now().date()
    if cfg["source"] == "album" and cfg["album_id"]:
        return _random_photo(albumIds=[cfg["album_id"]])
    if cfg["source"] == "memories":
        return _memory_photo(today) or _random_photo(isFavorite=True)
    return _random_photo(isFavorite=True)


def _taken(asset):
    """The local date the photo was taken, "YYYY-MM-DD", if known."""
    when = asset.get("localDateTime") or asset.get("fileCreatedAt") or ""
    return when[:10] or None


def years_ago(taken, today):
    if not taken:
        return ""
    t = datetime.strptime(taken, "%Y-%m-%d").date()
    years = today.year - t.year - ((today.month, today.day) < (t.month, t.day))
    if years >= 1:
        return "1 year ago" if years == 1 else f"{years} years ago"
    days = (today - t).days
    if days <= 0:
        return "Today"
    if days < 31:
        return "Yesterday" if days == 1 else f"{days} days ago"
    months = (today.year - t.year) * 12 + today.month - t.month - (today.day < t.day)
    return "1 month ago" if months == 1 else f"{months} months ago"


def _choose_photo(cfg, key, now):
    """Pick a new photo, avoiding the last few shown."""
    asset = None
    try:
        for _ in range(4):
            asset = pick_photo(cfg)
            if not asset or asset["id"] not in _PHOTO["recent"]:
                break
    except (ImmichError, ValueError) as e:
        print(f"Photo: {e}")
        asset = None
    if asset:
        recent = (_PHOTO["recent"] + [asset["id"]])[-10:]
        _PHOTO.update(id=asset["id"], taken=_taken(asset), chosen_at=now, key=key, recent=recent)
    elif _PHOTO["key"] != key:
        _PHOTO.update(id=None, taken=None, chosen_at=now, key=key)


def next_photo(settings=None):
    """Move on to another photo now (the board's long BOOT press)."""
    cfg = (settings or load_settings())["photo"]
    _choose_photo(cfg, (cfg["source"], cfg["album_id"]), time.time())


def get_photo(settings=None):
    """[{id, taken, ago, url}] for the current photo. A new one every
    `interval` seconds, whenever the screen comes back on (the board
    stopped asking for a while), or when the settings change. [] if none
    is available."""
    cfg = (settings or load_settings())["photo"]
    key = (cfg["source"], cfg["album_id"])
    now = time.time()
    if (_PHOTO["id"] is None or _PHOTO["key"] != key
            or now - _PHOTO["chosen_at"] >= cfg["interval"]
            or now - _PHOTO["served_at"] >= PHOTO_ABSENT_SECONDS):
        _choose_photo(cfg, key, now)
    _PHOTO["served_at"] = now
    if not _PHOTO["id"]:
        return []
    taken = _PHOTO["taken"]
    return [{
        "id": _PHOTO["id"],
        "taken": datetime.strptime(taken, "%Y-%m-%d").strftime("%-d %b %Y") if taken else "",
        "ago": years_ago(taken, _local_now().date()),
        "url": f"/photo/{_PHOTO['id']}.rgb565",
        "width": PHOTO_W,
        "height": PHOTO_H,
    }]


@app.route("/photo/next", methods=["POST"])
def photo_next():
    next_photo()
    return jsonify({"id": _PHOTO["id"]})


def to_rgb565(image_bytes, width=PHOTO_W, height=PHOTO_H):
    """Crop to fill width x height and return raw RGB565 pixels,
    little-endian, row by row: what the board's display takes."""
    img = Image.open(io.BytesIO(image_bytes))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img = ImageOps.fit(img, (width, height), method=Image.Resampling.LANCZOS)
    rgb = img.tobytes()  # r, g, b, r, g, b, ...
    out = bytearray(width * height * 2)
    for p in range(width * height):
        r, g, b = rgb[3 * p], rgb[3 * p + 1], rgb[3 * p + 2]
        v = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
        out[2 * p] = v & 0xFF
        out[2 * p + 1] = v >> 8
    return bytes(out)


@app.route("/photo/<asset_id>.rgb565")
def photo_pixels(asset_id):
    if asset_id not in _PHOTO_PIXELS:
        try:
            preview = immich("GET", f"/api/assets/{asset_id}/thumbnail", params={"size": "preview"}).content
            pixels = to_rgb565(preview)
        except (ImmichError, OSError) as e:
            print(f"Photo {asset_id}: {e}")
            abort(502)
        while len(_PHOTO_PIXELS) >= 2:
            _PHOTO_PIXELS.pop(next(iter(_PHOTO_PIXELS)))
        _PHOTO_PIXELS[asset_id] = pixels
    return Response(_PHOTO_PIXELS[asset_id], mimetype="application/octet-stream")


# ================= SCREEN SCHEDULE =================
def _local_now():
    return datetime.now(LOCAL_TZ)


def _minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def in_window(window, now):
    """Is local datetime `now` inside the window? Handles windows that
    cross midnight: 22:00-01:00 on Friday covers Fri 22:00 to Sat 01:00."""
    start, end = _minutes(window["start"]), _minutes(window["end"])
    t, day = now.hour * 60 + now.minute, now.weekday()
    days = window["days"]
    if start < end:
        return day in days and start <= t < end
    if start > end:
        return (day in days and t >= start) or ((day - 1) % 7 in days and t < end)
    return False


def schedule_on(settings, now=None):
    cfg = settings["general"]
    if cfg["screen"] != "schedule":
        return True
    now = now or _local_now()
    return any(in_window(w, now) for w in cfg["windows"])


def next_on(settings, now=None):
    """When the screen next turns on by schedule (local datetime), or None."""
    cfg = settings["general"]
    if cfg["screen"] != "schedule":
        return None
    now = now or _local_now()
    best = None
    for offset in range(8):
        date = (now + timedelta(days=offset)).date()
        for w in cfg["windows"]:
            if date.weekday() not in w["days"]:
                continue
            h, m = (int(x) for x in w["start"].split(":"))
            start = datetime(date.year, date.month, date.day, h, m, tzinfo=LOCAL_TZ)
            if start > now and (best is None or start < best):
                best = start
    return best


def screen_summary(settings, now=None):
    """One line for the form, e.g. "Off now. Next on Mon 07:15."."""
    now = now or _local_now()
    if settings["general"]["screen"] != "schedule":
        return "The screen is always on."
    if schedule_on(settings, now):
        return "On now (scheduled)."
    nxt = next_on(settings, now)
    if not nxt:
        return "Off. No time windows set."
    when = "today" if nxt.date() == now.date() else DAY_NAMES[nxt.weekday()]
    return f"Off now. Next on {when} {nxt:%H:%M}."


# ================= WEB FORM =================
# When the board last called /display, for the "last checked in" note.
_BOARD_SEEN = {"timestamp": 0}


def _seen_ago():
    if not _BOARD_SEEN["timestamp"]:
        return None
    return int(time.time() - _BOARD_SEEN["timestamp"])


def _render_form(settings, errors=(), saved=False, status=200):
    return render_template(
        "settings.html",
        s=settings,
        modes=MODES,
        lines=LINES,
        max_lines=MAX_TUBE_LINES,
        stop_name=get_stop_name(settings["bus"]["stop_id"]),
        place=describe_location(settings["weather"]["location"]),
        day_names=DAY_NAMES,
        max_windows=MAX_WINDOWS,
        screen_summary=screen_summary(settings),
        photo_sources=PHOTO_SOURCES,
        photo_intervals=PHOTO_INTERVALS,
        albums=immich_albums(),
        immich_ready=bool(IMMICH_URL and IMMICH_API_KEY),
        preview_has_image=_PREVIEW["png"] is not None,
        preview_taken_at=_PREVIEW["taken_at"],
        preview_status=preview_status_body(),
        errors=list(errors),
        saved=saved,
        seen_ago=_seen_ago(),
    ), status


def _parse_form(form, current):
    """Settings from a submitted form, plus a list of problems."""
    s = copy.deepcopy(current)
    errors = []

    mode = form.get("mode", s["mode"])
    if mode in MODES:
        s["mode"] = mode
    else:
        errors.append("Pick a display.")
    if "displays_shown" in form:  # the rotation tick boxes were on the page
        chosen = [m for m in MODES if m in form.getlist("displays")]
        if not chosen:
            errors.append("Tick at least one display for the rotation.")
        else:
            s["general"]["displays"] = chosen
            if s["mode"] not in chosen:
                errors.append(f"The display showing ({MODES[s['mode']]['name']}) must be ticked for the rotation.")

    bus = s["bus"]
    stop_id = form.get("stop_id", bus["stop_id"]).strip().upper()
    if not stop_id:
        errors.append("Enter a bus stop ID.")
    elif stop_id != current["bus"]["stop_id"]:
        exists = stop_exists(stop_id)
        if exists is False:
            errors.append(f"TfL doesn't know a stop with ID {stop_id}.")
    bus["stop_id"] = stop_id
    bus["led_route"] = form.get("led_route", bus["led_route"]).strip().upper()

    for key, label, lo, hi in (
        ("red_within", "Red", 0, 60),
        ("amber_within", "Amber", 0, 60),
        ("results", "Number of buses", 1, 5),
    ):
        raw = form.get(key, str(bus[key])).strip()
        try:
            value = int(raw)
            if not lo <= value <= hi:
                raise ValueError
            bus[key] = value
        except ValueError:
            errors.append(f"{label} must be a whole number from {lo} to {hi}.")
    if bus["amber_within"] < bus["red_within"]:
        errors.append("Amber should be at least as many minutes as red.")

    tube = s["tube"]
    try:
        layout = int(form.get("tube_layout", tube["layout"]))
    except ValueError:
        layout = 0
    if layout in TUBE_LAYOUTS:
        tube["layout"] = layout
    else:
        errors.append("Pick 1 or 3 tube lines.")
    # All three pickers are always submitted (two are just hidden with 1
    # line), so switching back to 3 keeps your choices.
    lines = [form.get(f"line{i}", tube["lines"][i]).strip() for i in range(MAX_TUBE_LINES)]
    if any(l not in LINES for l in lines):
        errors.append("Pick a tube line for every slot.")
    elif tube["layout"] == 3 and len(set(lines)) < MAX_TUBE_LINES:
        errors.append("Pick three different tube lines.")
    else:
        tube["lines"] = lines
    try:
        slot = int(form.get("led_slot", tube["led_slot"]))
        if not 0 <= slot < MAX_TUBE_LINES:
            raise ValueError
        tube["led_slot"] = slot
    except ValueError:
        errors.append("Pick which line the LED follows.")

    weather = s["weather"]
    place = form.get("location", "").strip()
    if place and place.lower() != describe_location(weather["location"]).lower():
        try:
            found = geocode(place)
        except requests.RequestException:
            found = False
            errors.append("Couldn't look up the weather location right now; try again.")
        if found is None:
            errors.append(f"Couldn't find a place called {place}.")
        elif found:
            weather["location"] = found
    for key, label, lo, hi in (
        ("switch_hour", "The hour to switch to tomorrow", 0, 23),
        ("rain_threshold", "Umbrella rain chance", 0, 100),
    ):
        raw = form.get(key, str(weather[key])).strip()
        try:
            value = int(raw)
            if not lo <= value <= hi:
                raise ValueError
            weather[key] = value
        except ValueError:
            errors.append(f"{label} must be a whole number from {lo} to {hi}.")
    led = form.get("weather_led", weather["led"])
    if led in ("rain", "off"):
        weather["led"] = led

    photo = s["photo"]
    source = form.get("photo_source", photo["source"])
    if source in PHOTO_SOURCES:
        photo["source"] = source
    else:
        errors.append("Pick where photos come from.")
    photo["album_id"] = form.get("photo_album", photo["album_id"]).strip()
    if photo["source"] == "album" and not photo["album_id"]:
        errors.append("Pick an album for the photos.")
    try:
        value = int(form.get("photo_interval", photo["interval"]))
        if value not in PHOTO_INTERVALS:
            raise ValueError
        photo["interval"] = value
    except ValueError:
        errors.append("Pick how often the photo changes.")

    general = s["general"]
    screen = form.get("screen", general["screen"])
    if screen in ("always", "schedule"):
        general["screen"] = screen
    else:
        errors.append("Pick when the screen is on.")
    if "win0_start" in form:  # the schedule fields were on the page
        windows = []
        for i in range(MAX_WINDOWS):
            start = form.get(f"win{i}_start", "").strip()
            end = form.get(f"win{i}_end", "").strip()
            days = sorted({int(d) for d in form.getlist(f"win{i}_days") if d.isdigit() and 0 <= int(d) <= 6})
            if not start and not end:
                continue
            label = f"Time window {i + 1}"
            try:
                datetime.strptime(start, "%H:%M")
                datetime.strptime(end, "%H:%M")
            except ValueError:
                errors.append(f"{label} needs a start and end time.")
                continue
            if start == end:
                errors.append(f"{label} starts and ends at the same time.")
            elif not days:
                errors.append(f"{label} needs at least one day.")
            else:
                windows.append({"start": start, "end": end, "days": days})
        general["windows"] = windows
    if general["screen"] == "schedule" and not general["windows"]:
        errors.append("Add at least one time window, or choose Always on.")
    raw = form.get("wake_minutes", str(general["wake_minutes"])).strip()
    try:
        value = int(raw)
        if not 1 <= value <= 60:
            raise ValueError
        general["wake_minutes"] = value
    except ValueError:
        errors.append("Button wake time must be a whole number of minutes from 1 to 60.")

    return s, errors


@app.route("/", methods=["GET", "POST"])
def settings_page():
    current = load_settings()
    if request.method == "POST":
        new, errors = _parse_form(request.form, current)
        if errors:
            return _render_form(new, errors=errors, status=400)
        save_settings(new)
        return redirect(url_for("settings_page", saved=1))
    return _render_form(current, saved=request.args.get("saved") == "1")


# ================= BOARD API =================
@app.route("/display")
def display():
    """What the board should show right now, in one request:
    {"mode", "screen": "on" | "off", "wake_minutes",
     "items", "led": "green" | "amber" | "red" | "blue" | "off"},
    plus "title" (the place name) for the weather display.

    "screen" is the schedule. When it's off, items and led are left out
    (and TfL / Open-Meteo aren't called) unless the board says it has been
    woken by its button: /display?wake=1."""
    _BOARD_SEEN["timestamp"] = time.time()
    settings = load_settings()
    on = schedule_on(settings)
    body = {
        "mode": settings["mode"],
        "screen": "on" if on else "off",
        "wake_minutes": settings["general"]["wake_minutes"],
    }
    if _PREVIEW["requested"]:
        body["screenshot"] = True  # the board uploads its screen to /preview
    if not on and request.args.get("wake") != "1":
        return jsonify(body)
    if settings["mode"] == "tube":
        body["items"], body["led"] = get_tube_status(settings), tube_led(settings)
    elif settings["mode"] == "weather":
        days = get_weather(settings)
        body["items"], body["led"] = days, weather_led(days, settings)
        body["title"] = settings["weather"]["location"]["name"]
    elif settings["mode"] == "photo":
        body["items"], body["led"] = get_photo(settings), "off"
    else:
        body["items"], body["led"] = get_next_buses(settings), bus_led(settings)
    return jsonify(body)


@app.route("/mode", methods=["GET"])
def mode():
    return jsonify({"mode": get_mode()})


@app.route("/mode/next", methods=["POST"])
def next_mode():
    """Step to the next display in the rotation (the board's button calls
    this). The new one is saved as the display showing."""
    settings = load_settings()
    order = settings["general"]["displays"]
    current = settings["mode"]
    new = order[(order.index(current) + 1) % len(order)] if current in order else order[0]
    settings["mode"] = new
    save_settings(settings)
    return jsonify({"mode": new})


@app.route("/buses")
def buses():
    return jsonify(get_next_buses())


@app.route("/tube")
def tube():
    return jsonify(get_tube_status())


@app.route("/weather")
def weather():
    return jsonify(get_weather())


# ================= LIVE PREVIEW =================
# The form asks for a screenshot; the board sees "screenshot": true in its
# next /display reply (within 15s) and uploads its screen buffer here.
SCREEN_W, SCREEN_H = 320, 170
_PREVIEW = {"requested": False, "requested_at": 0, "png": None, "taken_at": 0, "screen": None}


def rgb565_to_png(raw, width=SCREEN_W, height=SCREEN_H):
    """Raw little-endian RGB565 pixels -> PNG bytes."""
    rgb = bytearray(width * height * 3)
    for p in range(width * height):
        v = raw[2 * p] | (raw[2 * p + 1] << 8)
        r, g, b = (v >> 11) & 0x1F, (v >> 5) & 0x3F, v & 0x1F
        rgb[3 * p] = (r << 3) | (r >> 2)
        rgb[3 * p + 1] = (g << 2) | (g >> 4)
        rgb[3 * p + 2] = (b << 3) | (b >> 2)
    out = io.BytesIO()
    Image.frombytes("RGB", (width, height), bytes(rgb)).save(out, "PNG")
    return out.getvalue()


@app.route("/preview/request", methods=["POST"])
def preview_request():
    _PREVIEW.update(requested=True, requested_at=time.time())
    return jsonify(preview_status_body())


@app.route("/preview", methods=["POST"])
def preview_upload():
    raw = request.get_data()
    if len(raw) != SCREEN_W * SCREEN_H * 2:
        return jsonify({"error": f"expected {SCREEN_W * SCREEN_H * 2} bytes"}), 400
    _PREVIEW.update(png=rgb565_to_png(raw), taken_at=time.time(), requested=False,
                    screen=request.headers.get("X-Screen", "on"))
    return jsonify({"ok": True})


def preview_status_body():
    return {
        "requested": _PREVIEW["requested"],
        "taken_at": _PREVIEW["taken_at"],
        "screen": _PREVIEW["screen"],
        "has_image": _PREVIEW["png"] is not None,
    }


@app.route("/preview/status")
def preview_status():
    return jsonify(preview_status_body())


@app.route("/preview.png")
def preview_png():
    if not _PREVIEW["png"]:
        abort(404)
    resp = Response(_PREVIEW["png"], mimetype="image/png")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/favicon.ico")
def favicon():
    """Browsers ask for this by default; the page links the SVG."""
    return app.send_static_file("favicon-32.png")


@app.route("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
