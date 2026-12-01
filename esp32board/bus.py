"""Bus display: next arrivals at the stop and the LED rule."""

import requests

from .settings import load_settings
from .tfl import TFL_API, TFL_APP_ID, TFL_APP_KEY, tfl_get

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
