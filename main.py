import copy
import json
import os
import time

import requests
from flask import Flask, jsonify, redirect, render_template, request, url_for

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
        "desc": "Status of up to 3 lines",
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
][:MAX_TUBE_LINES] or ["northern", "victoria", "district"]

DEFAULT_SETTINGS = {
    "mode": "bus",
    "bus": {
        "stop_id": os.getenv("TFL_STOP_ID", ""),
        "results": _env_int("TFL_RESULTS_LIMIT", 5),
        "led_route": os.getenv("BOARD_LED_ROUTE", ""),
        "red_within": 3,
        "amber_within": 5,
    },
    "tube": {
        "lines": _env_lines,
        "led_line": _env_lines[0],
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
        for section in ("bus", "tube"):
            if isinstance(saved.get(section), dict):
                for key, value in saved[section].items():
                    if key in settings[section] and type(value) is type(settings[section][key]):
                        settings[section][key] = value
    return settings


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
    return [l for l in cfg["lines"] if l in LINES][:MAX_TUBE_LINES]


def get_tube_status(settings=None):
    """Status of the configured lines, in the configured order."""
    cfg = (settings or load_settings())["tube"]
    shown = _tube_line_ids(cfg)
    # Fetch the LED line in the same request, even if it isn't shown.
    statuses = get_line_statuses(shown + [cfg["led_line"]])
    return [statuses[l] for l in shown if l in statuses]


def tube_led(settings=None):
    """Green if the LED line is running normally, red if not, off if its
    status is unknown."""
    cfg = (settings or load_settings())["tube"]
    shown = _tube_line_ids(cfg)
    status = get_line_statuses(shown + [cfg["led_line"]]).get(cfg["led_line"])
    if not status or status["severity"] is None:
        return "off"
    return "green" if status["severity"] in GOOD_SEVERITIES else "red"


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
    chosen = []
    for i in range(MAX_TUBE_LINES):
        line = form.get(f"line{i}", "").strip()
        if line and line in LINES and line not in chosen:
            chosen.append(line)
    if not chosen:
        errors.append("Pick at least one tube line.")
    else:
        tube["lines"] = chosen
    led_line = form.get("led_line", tube["led_line"])
    if led_line in LINES:
        tube["led_line"] = led_line
    else:
        errors.append("Pick a line for the LED.")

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
    {"mode", "items", "led": "green" | "amber" | "red" | "off"}."""
    _BOARD_SEEN["timestamp"] = time.time()
    settings = load_settings()
    if settings["mode"] == "tube":
        items, led = get_tube_status(settings), tube_led(settings)
    else:
        items, led = get_next_buses(settings), bus_led(settings)
    return jsonify({"mode": settings["mode"], "items": items, "led": led})


@app.route("/mode", methods=["GET"])
def mode():
    return jsonify({"mode": get_mode()})


@app.route("/mode/next", methods=["POST"])
def next_mode():
    """Step to the next display (the board's button calls this)."""
    order = list(MODES)
    current = get_mode()
    new = order[(order.index(current) + 1) % len(order)]
    set_mode(new)
    return jsonify({"mode": new})


@app.route("/buses")
def buses():
    return jsonify(get_next_buses())


@app.route("/tube")
def tube():
    return jsonify(get_tube_status())


@app.route("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
