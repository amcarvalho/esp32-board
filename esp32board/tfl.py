"""TfL API client with a small in-memory cache."""

import os
import time

import requests

TFL_APP_ID = os.getenv("TFL_APP_ID")
TFL_APP_KEY = os.getenv("TFL_APP_KEY")
TFL_API = "https://api.tfl.gov.uk"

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
