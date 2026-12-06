"""Running: the owner's runs from Garmin Connect, as distance and moving
time this week (from Monday), this month and this year.

Uses Garmin Connect's Personal API: the owner creates a personal API key
(Garmin Connect › Settings › Personal API Key) and pastes it on the
settings page. The key is exchanged for an access token (a JWT, valid up
to 24 hours), which is sent as a Bearer token.

Security: the key is the owner's. It's stored encrypted with secretbox,
never shown again (only its last 4 characters), never logged, and sent
only to Garmin over HTTPS. Handing the board to someone else or removing
it deletes it; it's never copied to another board. The Personal API is
read-only. The access token stays in memory.

Calls: only while the display is on the screen, cached CACHE_SECONDS per
board."""

import base64
import hashlib
import json
import time
from datetime import datetime, timedelta

import requests

from . import clock, secretbox

HOST = "https://personal.connectapi.garmin.com"
TOKEN = "/personalapitoken-service/personal-api/personal-api-key/token"
SEARCH = "/activitylist-service/activities/search/activities"
HEADERS = {"User-Agent": "esp32-board/1.0", "Accept": "application/json"}
CACHE_SECONDS = 15 * 60
ERROR_RETRY = 5 * 60
PAGE = 100
MAX_PAGES = 20
TOKEN_MARGIN = 60 * 60   # get a new access token an hour before it expires

_CACHE = {}    # board_id -> {"timestamp", "fingerprint", "since", "data" | "error"}
_ACCESS = {}   # board_id -> {"fingerprint", "token", "expires"}


class GarminError(Exception):
    """A problem to show on the board or the settings page (never holds
    the key)."""


def ready(cfg):
    return bool(cfg.get("key"))


def _fingerprint(cfg):
    return hashlib.sha256(cfg["key"].encode()).hexdigest()


def _expiry(jwt):
    """The token's "exp" (Unix time), or an hour from now if unreadable."""
    try:
        part = jwt.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return float(claims["exp"])
    except (IndexError, ValueError, KeyError, TypeError):
        return time.time() + 3600


def _token(board_id, cfg):
    fp = _fingerprint(cfg)
    hit = _ACCESS.get(board_id)
    if hit and hit["fingerprint"] == fp and hit["expires"] - time.time() > TOKEN_MARGIN:
        return hit["token"]
    key = secretbox.decrypt(cfg["key"])
    if not key:
        raise GarminError("Add your Garmin personal API key on the settings page")
    try:
        r = requests.post(HOST + TOKEN, headers={**HEADERS, "Accept": "*/*", "Authorization": f"ApiKey {key}"},
                          timeout=8, allow_redirects=False)
    except requests.RequestException as e:
        print(f"Garmin: {type(e).__name__}")  # never the request (it has the key)
        raise GarminError("Can't reach Garmin just now") from None
    if r.status_code in (400, 401, 403):
        raise GarminError("Garmin didn't accept the API key (deleted or expired?)")
    if r.status_code == 429:
        raise GarminError("Garmin asked to slow down; trying again soon")
    if r.status_code != 200:
        print(f"Garmin: HTTP {r.status_code} for the token")
        raise GarminError("Garmin isn't answering just now")
    token = r.text.strip()
    if token.count(".") != 2:
        raise GarminError("Garmin sent something unexpected")
    _ACCESS[board_id] = {"fingerprint": fp, "token": token, "expires": _expiry(token)}
    return token


def check(cfg):
    """None if the key works, else what's wrong (for the settings page)."""
    try:
        _token("check", cfg)
    except GarminError as e:
        return str(e)
    finally:
        _ACCESS.pop("check", None)
    return None


def _start_local(a):
    text = str(a.get("startTimeLocal") or "")[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def fetch(board_id, cfg, since, until):
    """Runs from `since` to `until` (dates, inclusive):
    [{"date", "distance" (m), "time" (s)}]."""
    token = _token(board_id, cfg)
    runs = []
    for page in range(MAX_PAGES):
        params = {"start": page * PAGE, "limit": PAGE, "activityType": "running",
                  "startDate": since.isoformat(), "endDate": until.isoformat()}
        try:
            r = requests.get(HOST + SEARCH, params=params, timeout=10, allow_redirects=False,
                             headers={**HEADERS, "Authorization": f"Bearer {token}"})
        except requests.RequestException as e:
            print(f"Garmin: {type(e).__name__}")
            raise GarminError("Can't reach Garmin just now") from None
        if r.status_code == 401:
            _ACCESS.pop(board_id, None)  # a new token next time
            raise GarminError("Garmin isn't answering just now")
        if r.status_code == 429:
            raise GarminError("Garmin asked to slow down; trying again soon")
        if r.status_code != 200:
            print(f"Garmin: HTTP {r.status_code} for activities")
            raise GarminError("Garmin isn't answering just now")
        try:
            items = r.json()
        except ValueError:
            items = None
        if not isinstance(items, list):
            raise GarminError("Garmin sent something unexpected")
        for a in items:
            day = _start_local(a) if isinstance(a, dict) else None
            if day is None:
                continue
            moving = a.get("movingDuration")
            runs.append({"date": day, "distance": _num(a.get("distance")),
                         "time": _num(moving if moving is not None else a.get("duration"))})
        if len(items) < PAGE:
            break
    return runs


def cached(board_id, cfg, since, until):
    """fetch(), cached per board; a changed key or a new day starts afresh."""
    fp = _fingerprint(cfg)
    hit = _CACHE.get(board_id)
    if hit and hit["fingerprint"] == fp and hit["span"] == (since, until):
        age = time.time() - hit["timestamp"]
        if "data" in hit and age < CACHE_SECONDS:
            return hit["data"]
        if "error" in hit and age < ERROR_RETRY:
            raise GarminError(hit["error"])
    try:
        data = fetch(board_id, cfg, since, until)
    except GarminError as e:
        if hit and hit["fingerprint"] == fp and "data" in hit and "key" not in str(e):
            return hit["data"]  # a blip: keep showing the last figures
        _CACHE[board_id] = {"timestamp": time.time(), "fingerprint": fp, "span": (since, until), "error": str(e)}
        raise
    _CACHE[board_id] = {"timestamp": time.time(), "fingerprint": fp, "span": (since, until), "data": data}
    return data


def forget(board_id):
    _CACHE.pop(board_id, None)
    _ACCESS.pop(board_id, None)


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else 0.0


def km(metres):
    """"12.4", "523", "1,204" (kilometres)."""
    k = metres / 1000
    return f"{k:.1f}" if k < 100 else f"{round(k):,}"


def duration(seconds):
    """"42m", "1h 05m", "123h"."""
    h, m = divmod(int(seconds // 60), 60)
    if h >= 100:
        return f"{h}h"
    return f"{h}h {m:02d}m" if h else f"{m}m"


def pace(seconds, metres):
    """Average pace from total time and distance: "5:14 /km", or "-"."""
    if metres < 10 or seconds <= 0:
        return "-"
    per_km = round(seconds / (metres / 1000))
    m, s = divmod(per_km, 60)
    return f"{m}:{s:02d} /km"


def periods(today):
    """(label, first day) for this week (from Monday), month and year."""
    return [("This week", today - timedelta(days=today.weekday())),
            ("This month", today.replace(day=1)),
            ("This year", today.replace(month=1, day=1))]


def get_running(board_id, settings, now=None):
    """For the board: {"title", "unit", "items": [{"label", "distance",
    "time", "pace", "runs"}], "note"}."""
    now = now or clock.local_now()
    cfg = settings["running"]
    out = {"title": "Garmin Connect", "unit": "km", "items": []}
    if not ready(cfg):
        out["note"] = "Add your Garmin personal API key on the settings page"
        return out
    today = now.date()
    spans = periods(today)
    try:
        runs = cached(board_id, cfg, min(day for _, day in spans), today)
    except GarminError as e:
        out["note"] = str(e)
        return out
    for label, first in spans:
        chosen = [r for r in runs if first <= r["date"] <= today]
        metres, seconds = sum(r["distance"] for r in chosen), sum(r["time"] for r in chosen)
        out["items"].append({"label": label, "distance": km(metres), "time": duration(seconds),
                             "pace": pace(seconds, metres), "runs": len(chosen)})
    return out
