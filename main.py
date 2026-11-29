import os
import time
import requests
from flask import Flask, jsonify

TFL_APP_ID = os.getenv("TFL_APP_ID")
TFL_APP_KEY = os.getenv("TFL_APP_KEY")
STOP_ID = os.getenv("TFL_STOP_ID")

URL = f"https://api.tfl.gov.uk/StopPoint/{STOP_ID}/Arrivals"

app = Flask(__name__)

CACHE_SECONDS = 20
_CACHE = {"timestamp": 0, "data": []}

# Tube line status: comma-separated TfL line ids, shown in this order.
TUBE_LINES = [
    l.strip().lower()
    for l in os.getenv("TFL_TUBE_LINES", "northern,victoria,district").split(",")
    if l.strip()
]
TUBE_URL = f"https://api.tfl.gov.uk/Line/{','.join(TUBE_LINES)}/Status"
TUBE_CACHE_SECONDS = 60
_TUBE_CACHE = {"timestamp": 0, "data": []}

# New: default number of results, configurable via env var TFL_RESULTS_LIMIT (defaults to 5)
try:
    DEFAULT_LIMIT = int(os.getenv("TFL_RESULTS_LIMIT", "5"))
except ValueError:
    DEFAULT_LIMIT = 5


def _truncate_destination(name):
    """Return destination text up to the first comma (trimmed)."""
    if not isinstance(name, str):
        return name
    return name.split(',', 1)[0].strip()


def get_next_buses(limit=None):
    if limit is None:
        limit = DEFAULT_LIMIT

    now = time.time()
    if now - _CACHE["timestamp"] < CACHE_SECONDS:
        return _CACHE["data"]

    params = {"app_id": TFL_APP_ID, "app_key": TFL_APP_KEY}

    try:
        r = requests.get(URL, params=params, timeout=5)
        r.raise_for_status()
        arrivals = r.json()
    except requests.RequestException as e:
        print(f"TfL API error: {e}")
        return _CACHE["data"]

    arrivals.sort(key=lambda x: x["timeToStation"])
    seen_routes = set()
    buses = []

    for a in arrivals:
        route = a["lineName"]
        if route in seen_routes:
            continue
        seen_routes.add(route)
        buses.append({
            "route": route,
            "destination": _truncate_destination(a["destinationName"]),
            "due_in_minutes": max(a["timeToStation"] // 60, 0),
        })
        if len(buses) == limit:
            break

    _CACHE["timestamp"] = now
    _CACHE["data"] = buses
    return buses


def summarise_line_status(line):
    """Turn one TfL Line/Status entry into {line, status, severity, reason}.

    A line can report several statuses at once (e.g. "Minor Delays" and
    "Part Closure"). Descriptions are joined in TfL's order without
    duplicates; `severity` is the worst (lowest) TfL statusSeverity, where
    10 is "Good Service" and 20 is "Service Closed" (overnight).
    """
    name = line.get("name", line.get("id"))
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


def get_tube_status():
    now = time.time()
    if now - _TUBE_CACHE["timestamp"] < TUBE_CACHE_SECONDS:
        return _TUBE_CACHE["data"]

    params = {"app_id": TFL_APP_ID, "app_key": TFL_APP_KEY}

    try:
        r = requests.get(TUBE_URL, params=params, timeout=5)
        r.raise_for_status()
        lines = r.json()
    except requests.RequestException as e:
        print(f"TfL API error: {e}")
        return _TUBE_CACHE["data"]

    # Keep the order the lines were configured in, not TfL's (alphabetical).
    order = {line_id: i for i, line_id in enumerate(TUBE_LINES)}
    lines.sort(key=lambda l: order.get(l.get("id"), len(order)))

    data = [summarise_line_status(l) for l in lines]
    _TUBE_CACHE["timestamp"] = now
    _TUBE_CACHE["data"] = data
    return data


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
