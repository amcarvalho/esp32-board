"""Train display: National Rail departures (Darwin, through the Rail Data
Marketplace), the platform filter, the LED rule and station search.

Data: Live Departure Board (LDBWS, JSON). RAIL_LDBWS_URL is the product's
address up to and including ".../LDBWS"; RAIL_API_KEY goes in the
x-apikey header. Stations for the search come from the Knowledgebase
Stations product (RAIL_STATIONS_URL, RAIL_STATIONS_KEY); without it a
station can still be found by its three-letter code.
Contains information from National Rail Enquiries (NRE OGL)."""

import os
import re
import time

import requests

from . import clock

RAIL_LDBWS_URL = os.getenv("RAIL_LDBWS_URL", "").rstrip("/")
RAIL_API_KEY = os.getenv("RAIL_API_KEY", "")
RAIL_STATIONS_URL = os.getenv("RAIL_STATIONS_URL", "")
RAIL_STATIONS_KEY = os.getenv("RAIL_STATIONS_KEY", "") or RAIL_API_KEY
API = "/api/20220120"

BOARD_ROWS = 5      # departures-board layout: rows that fit on the screen
PLATFORM_ROWS = 3   # platform layout: the next train and two after it
# Boards showing the whole station instead of their platform (holding BOOT
# swaps; not saved, forgotten when the screen goes off).
whole_station = set()
DETAIL_ROWS = 10    # most services LDBWS gives "with details" per call
CRS_RE = re.compile(r"^[A-Z]{3}$")

_CACHE = {}  # key -> {"timestamp", "data"}


def rail_ready():
    return bool(RAIL_LDBWS_URL and RAIL_API_KEY)


def _headers(key):
    # The marketplace's firewall refuses Python's default User-Agent (403).
    return {"x-apikey": key, "Accept": "application/json", "User-Agent": "esp32-board/1.0"}


def _get(url, key, params, ttl):
    """GET JSON, cached for `ttl` seconds; on error the last good answer
    (or None). False means the server said the request was bad (e.g. an
    unknown station)."""
    cache_key = (url, tuple(sorted(params.items())))
    now = time.time()
    hit = _CACHE.get(cache_key)
    if hit and now - hit["timestamp"] < ttl:
        return hit["data"]
    try:
        r = requests.get(url, params=params, headers=_headers(key), timeout=8)
        if r.status_code in (400, 404):
            data = False
        else:
            r.raise_for_status()
            data = r.json()
    except (requests.RequestException, ValueError) as e:
        print(f"Rail API error: {e}")
        return hit["data"] if hit else None
    _CACHE[cache_key] = {"timestamp": now, "data": data}
    return data


def get_board(crs, to_crs="", offset=0, rows=DETAIL_ROWS):
    """The raw departure board with calling points (cached a minute)."""
    if not rail_ready() or not CRS_RE.match(crs or ""):
        return None
    params = {"numRows": rows, "timeOffset": offset, "timeWindow": 120}
    if to_crs:
        params.update(filterCrs=to_crs, filterType="to")
    return _get(f"{RAIL_LDBWS_URL}{API}/GetDepBoardWithDetails/{crs}", RAIL_API_KEY, params, ttl=60)


# ================= ONE SERVICE =================
def _clean(t):
    """LDBWS marks uncertain times with a trailing "*"."""
    return (t or "").strip().rstrip("*").strip()


def _status(svc):
    """(text, state) for the right-hand column: state is ok, late or
    cancelled."""
    etd, std = _clean(svc.get("etd")), _clean(svc.get("std"))
    if svc.get("isCancelled") or etd.lower() == "cancelled":
        return "Cancelled", "cancelled"
    if etd.lower() == "on time" or (etd and etd == std):
        return "On time", "ok"
    if re.match(r"^\d\d:\d\d$", etd):
        return f"Exp {etd}", "late"
    if etd.lower() == "delayed":
        return "Delayed", "late"
    return etd or "On time", "ok"


def _places(locations):
    names = []
    for loc in locations or []:
        name = (loc.get("locationName") or "").strip()
        if loc.get("via"):
            name += " " + loc["via"].strip()
        if name and name not in names:
            names.append(name)
    return " & ".join(names)


def _and_list(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def calling_text(svc):
    """What a station platform indicator scrolls: "Calling at: A, B and
    C.  A Southern service.  This train has 8 coaches." """
    points = []
    for group in svc.get("subsequentCallingPoints") or []:
        for cp in group.get("callingPoint") or []:
            if cp.get("isCancelled") or _clean(cp.get("et")).lower() == "cancelled":
                continue
            name = (cp.get("locationName") or "").strip()
            if name and name not in points:
                points.append(name)
    parts = []
    if points:
        parts.append("Calling at: " + _and_list(points) + ".")
    if svc.get("operator"):
        parts.append(f"A {svc['operator']} service.")
    if isinstance(svc.get("length"), int) and svc["length"] > 0:
        parts.append(f"This train has {svc['length']} coaches.")
    reason = (svc.get("cancelReason") if svc.get("isCancelled") else svc.get("delayReason")) or ""
    if reason.strip():
        parts.append(reason.strip().rstrip(".") + ".")
    return "  ".join(parts)


def _service(svc):
    status, state = _status(svc)
    return {"time": _clean(svc.get("std")), "dest": _places(svc.get("destination")),
            "plat": (svc.get("platform") or "").strip(), "status": status, "state": state}


def _minutes_ahead(hhmm, now):
    """Minutes from now to a "HH:MM" today or just after midnight."""
    try:
        h, m = map(int, hhmm.split(":"))
    except ValueError:
        return None
    diff = h * 60 + m - (now.hour * 60 + now.minute)
    return diff + 1440 if diff < -720 else diff


def _same_platform(a, b):
    return a.strip().upper() == b.strip().upper()


# ================= THE DISPLAY =================
def toggle_view(board_id, settings):
    """Holding BOOT on trains: platform <-> whole station. False when no
    platform is chosen (nothing to swap)."""
    if not settings["train"]["platform"].strip():
        return False
    if board_id in whole_station:
        whole_station.discard(board_id)
    else:
        whole_station.add(board_id)
    return True


def get_trains(settings, board_id=None):
    """{"items", "layout", "title", "platform", "note"} for the board.
    With a platform chosen, the next trains from that platform only
    ("platform" layout: the first has its calling points); otherwise the
    next departures from the station ("board" layout)."""
    cfg = settings["train"]
    platform = "" if board_id in whole_station else cfg["platform"].strip()
    out = {"items": [], "layout": "platform" if platform else "board",
           # The chosen platform even when showing the whole station: the
           # board only offers the swap (holding BOOT) when there is one.
           "title": cfg["station"] or cfg["crs"], "platform": cfg["platform"].strip()}
    if not cfg["crs"]:
        out["note"] = "Choose a station on the settings page"
        return out
    if not rail_ready():
        out["note"] = "Train times aren't set up on this server"
        return out

    data = get_board(cfg["crs"], cfg["to_crs"])
    if not isinstance(data, dict):
        out["note"] = "Can't reach National Rail just now"
        return out
    services = data.get("trainServices") or []
    if not platform:
        out["items"] = [_service(s) for s in services[:BOARD_ROWS]]
    else:
        # Up to 10 services come back per call: at a big station that can
        # be a few minutes' worth, so look further ahead for this platform.
        now, seen, mine = clock.local_now(), set(), []
        for _ in range(4):
            for s in services:
                key = s.get("serviceID") or (s.get("std"), _places(s.get("destination")))
                if key in seen:
                    continue
                seen.add(key)
                if _same_platform(s.get("platform") or "", platform):
                    mine.append(s)
            if len(mine) >= PLATFORM_ROWS or len(services) < DETAIL_ROWS:
                break
            ahead = _minutes_ahead(_clean(services[-1].get("std")), now)
            if ahead is None or not 0 <= ahead < 119:
                break
            more = get_board(cfg["crs"], cfg["to_crs"], offset=ahead + 1)
            services = (more.get("trainServices") or []) if isinstance(more, dict) else []
            if not services:
                break
        out["items"] = [_service(s) for s in mine[:PLATFORM_ROWS]]
        if mine:
            out["items"][0]["calling"] = calling_text(mine[0])
    if not out["items"]:
        messages = [re.sub(r"<[^>]+>", "", m.get("Value") or "").strip() for m in data.get("nrccMessages") or []]
        out["note"] = next((m for m in messages if m), "")
    return out


def train_led(trains, settings):
    """The next train: green on time, amber late, red cancelled; off if
    there's none (or the LED is turned off)."""
    if settings["train"]["led"] != "next" or not trains["items"]:
        return "off"
    return {"ok": "green", "late": "amber", "cancelled": "red"}[trains["items"][0]["state"]]


# ================= STATIONS =================
def station_info(crs):
    """{"crs", "name", "platforms", "platforms_shown"} from the live board
    (the platforms seen in the next couple of hours), None if unknown,
    False if National Rail couldn't be reached."""
    crs = (crs or "").strip().upper()
    if not CRS_RE.match(crs):
        return None
    data = get_board(crs, rows=DETAIL_ROWS)
    if data is False:
        return None
    if not isinstance(data, dict):
        return False
    platforms = {(s.get("platform") or "").strip() for s in data.get("trainServices") or []} - {""}
    return {"crs": crs, "name": data.get("locationName") or crs,
            "platforms": sorted(platforms, key=_platform_order),
            "platforms_shown": data.get("platformAvailable", True) is not False}


def _platform_order(p):
    digits = "".join(c for c in p if c.isdigit())
    return (int(digits) if digits else 9999, p)


def _walk_stations(node, found):
    """The Knowledgebase stations file, whatever its exact nesting: every
    object with a CRS code and a name."""
    if isinstance(node, list):
        for item in node:
            _walk_stations(item, found)
    elif isinstance(node, dict):
        crs = next((node[k] for k in ("CrsCode", "crsCode", "crs", "CRS") if isinstance(node.get(k), str)), None)
        name = next((node[k] for k in ("Name", "name", "stationName", "StationName") if isinstance(node.get(k), str)), None)
        if crs and name and CRS_RE.match(crs.strip().upper()):
            found[crs.strip().upper()] = name.strip()
            return
        for value in node.values():
            if isinstance(value, (dict, list)):
                _walk_stations(value, found)


def all_stations():
    """{crs: name} for every station (cached a week), or {}."""
    if not (RAIL_STATIONS_URL and RAIL_STATIONS_KEY):
        return {}
    data = _get(RAIL_STATIONS_URL, RAIL_STATIONS_KEY, {}, ttl=7 * 24 * 3600)
    found = {}
    _walk_stations(data, found)
    return found


def search_stations(query, limit=12):
    """Stations matching what was typed: a code ("CLJ") or part of the
    name, best first. Falls back to the live board for a bare code."""
    q = " ".join(query.split()).lower()
    if not q:
        return []
    stations = all_stations()
    if not stations and CRS_RE.match(q.upper()):
        info = station_info(q)
        return [{"crs": info["crs"], "name": info["name"]}] if info else []

    def rank(item):
        crs, name = item
        n = name.lower()
        return (crs.lower() != q, not n.startswith(q), not any(w.startswith(q) for w in n.split()), n)

    hits = [(crs, name) for crs, name in stations.items() if q in name.lower() or crs.lower() == q]
    return [{"crs": crs, "name": name} for crs, name in sorted(hits, key=rank)[:limit]]
