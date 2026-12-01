"""Photo display: picking photos from Immich and converting them for the board."""

import io
import os
import random
import time
from datetime import datetime

import requests
from PIL import Image, ImageOps

from . import clock
from .settings import load_settings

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


def immich_ready():
    """Read at call time, so tests (and env changes) take effect."""
    return bool(IMMICH_URL and IMMICH_API_KEY)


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
    today = today or clock.local_now().date()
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
        "ago": years_ago(taken, clock.local_now().date()),
        "url": f"/photo/{_PHOTO['id']}.rgb565",
        "width": PHOTO_W,
        "height": PHOTO_H,
    }]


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
