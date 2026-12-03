"""Bus display: next arrivals at the stop and the LED rule."""

import requests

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


def get_next_buses(settings):
    """Next arrival of each route at the stop, soonest first."""
    cfg = settings["bus"]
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


def bus_led(settings):
    """LED for the bus display, from the next arrival of the LED route:
    due within red_within -> red, within amber_within -> amber, later or
    not coming -> green. No LED route set -> green."""
    cfg = settings["bus"]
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
    data = _find(tfl_get(f"/StopPoint/{stop_id}", ttl=24 * 3600), stop_id)
    if not isinstance(data, dict):
        return None
    name = data.get("commonName") or stop_id
    indicator = data.get("indicator")
    return f"{name} ({indicator})" if indicator else name


def _towards(stop):
    for p in stop.get("additionalProperties") or []:
        if p.get("key") == "Towards":
            return p.get("value") or ""
    return ""


def _routes(stop):
    """Route names, day routes first, in number order: 35, 88, 137, N137."""
    names = {line.get("name", "") for line in stop.get("lines") or [] if line.get("name")}
    return sorted(names, key=lambda n: (n.startswith("N") and n[1:].isdigit(), int("".join(c for c in n if c.isdigit()) or 0), n))


def _find(data, stop_id):
    """TfL answers /StopPoint/<stop> with the whole station area (e.g.
    "Charing Cross" and all its stops); the stop itself is a child."""
    if not isinstance(data, dict) or data.get("naptanId") in (None, stop_id):
        return data
    for child in data.get("children") or []:
        found = _find(child, stop_id)
        if isinstance(found, dict) and found.get("naptanId") == stop_id:
            return found
    return data


def get_stop(stop_id):
    """{"id", "name", "letter", "towards", "lat", "lon", "routes"} for a
    stop, or None (cached a day, shared with get_stop_name)."""
    if not stop_id:
        return None
    data = _find(tfl_get(f"/StopPoint/{stop_id}", ttl=24 * 3600), stop_id)
    if not isinstance(data, dict) or "lat" not in data:
        return None
    return {"id": stop_id, "name": data.get("commonName") or stop_id, "letter": data.get("stopLetter") or "",
            "towards": _towards(data), "lat": data["lat"], "lon": data["lon"], "routes": _routes(data)}


def stops_near(lat, lon):
    """Bus stops within about 400 m, nearest first, for the map picker.
    The point is rounded to ~100 m so neighbouring requests share a cache
    entry (kept a day: stops rarely change)."""
    lat, lon = round(lat, 3), round(lon, 3)
    data = tfl_get(f"/StopPoint?lat={lat}&lon={lon}&stopTypes=NaptanPublicBusCoachTram&radius=400&modes=bus",
                   ttl=24 * 3600)
    if not isinstance(data, dict):
        return None
    stops = []
    for sp in data.get("stopPoints") or []:
        if not sp.get("naptanId") or "lat" not in sp:
            continue
        routes = _routes(sp)
        if not routes:
            continue  # out of use
        stops.append({"id": sp["naptanId"], "name": sp.get("commonName", ""), "letter": sp.get("stopLetter") or "",
                      "towards": _towards(sp), "lat": sp["lat"], "lon": sp["lon"], "routes": routes})
    return stops[:40]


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
