"""Photo display: picking photos from Immich and converting them for the board."""

import io
import ipaddress
import random
import re
import socket
import time
import urllib.parse
from datetime import datetime

import requests
from PIL import Image, ImageOps

from . import clock, secretbox

# ================= PHOTO (IMMICH) =================
# Each board uses its owner's Immich server (address + API key in the
# board's photo settings; the key is stored encrypted). A future photo
# source (e.g. Google Photos) would sit next to Immich here.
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
_PHOTOS = {}        # board id -> current photo state
_PHOTO_PIXELS = {}  # (board id, asset id) -> RGB565 bytes (last few only)


def forget(board_id):
    """Drop a board's photo state and cached pixels (when it's removed)."""
    _PHOTOS.pop(board_id, None)
    for key in [k for k in _PHOTO_PIXELS if k[0] == board_id]:
        del _PHOTO_PIXELS[key]


def state(board_id):
    """This board's photo state (created on first use)."""
    return _PHOTOS.setdefault(board_id, {"id": None, "taken": None, "chosen_at": 0, "served_at": 0,
                                         "key": None, "recent": []})


def immich_ready(cfg):
    """True when this board's photo settings have an Immich address and key."""
    return bool(cfg.get("immich_url") and cfg.get("immich_key"))


ASSET_ID_RE = re.compile(r"^[0-9A-Za-z-]{1,64}$")  # Immich asset IDs are UUIDs; nothing that changes the path


def private_address(url):
    """True if the URL's host is, or resolves to, a private, loopback,
    link-local or otherwise non-public address. Unresolvable: False (the
    connection check then fails anyway)."""
    host = urllib.parse.urlsplit(url).hostname
    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    return any(not ipaddress.ip_address(info[4][0].split("%")[0]).is_global for info in infos)


class ImmichError(Exception):
    pass


def immich(cfg, method, path, **kwargs):
    """A request to this board's Immich server."""
    url = cfg.get("immich_url", "").rstrip("/")
    key = secretbox.decrypt(cfg.get("immich_key", ""))
    if not (url and key):
        raise ImmichError("Immich isn't set up: add its address and API key in the Photo settings.")
    try:
        r = requests.request(method, url + path, headers={"x-api-key": key},
                             timeout=10, **kwargs)
    except requests.RequestException as e:
        raise ImmichError(f"Can't reach Immich: {e}") from e
    if r.status_code in (401, 403):
        raise ImmichError("Immich rejected the API key.")
    if not r.ok:
        raise ImmichError(f"Immich error {r.status_code}.")
    return r


def immich_albums(cfg):
    """[(id, "Name (N)")], or None if Immich isn't set up or reachable."""
    try:
        albums = immich(cfg, "GET", "/api/albums").json()
    except (ImmichError, ValueError):
        return None
    albums.sort(key=lambda a: a.get("albumName", "").lower())
    return [(a["id"], f'{a.get("albumName", "Untitled")} ({a.get("assetCount", 0)})') for a in albums]


def _images(assets):
    return [a for a in assets or [] if a.get("type") == "IMAGE" and not a.get("isTrashed")]


def _random_photo(cfg, **filters):
    body = {"size": 1, "type": "IMAGE", **filters}
    found = _images(immich(cfg, "POST", "/api/search/random", json=body).json())
    return found[0] if found else None


def _memory_photo(cfg, today):
    memories = immich(cfg, "GET", "/api/memories", params={"for": today.isoformat()}).json()
    candidates = [a for m in memories or [] for a in _images(m.get("assets"))]
    return random.choice(candidates) if candidates else None


def pick_photo(cfg, today=None):
    """An Immich asset dict for the configured source, or None."""
    today = today or clock.local_now().date()
    if cfg["source"] == "album" and cfg["album_id"]:
        return _random_photo(cfg, albumIds=[cfg["album_id"]])
    if cfg["source"] == "memories":
        return _memory_photo(cfg, today) or _random_photo(cfg, isFavorite=True)
    return _random_photo(cfg, isFavorite=True)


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


def _choose_photo(st, cfg, key, now):
    """Pick a new photo, avoiding the last few shown."""
    asset = None
    try:
        for _ in range(4):
            asset = pick_photo(cfg)
            if not asset or asset["id"] not in st["recent"]:
                break
    except (ImmichError, ValueError) as e:
        print(f"Photo: {e}")
        asset = None
    if asset:
        recent = (st["recent"] + [asset["id"]])[-10:]
        st.update(id=asset["id"], taken=_taken(asset), chosen_at=now, key=key, recent=recent)
    elif st["key"] != key:
        st.update(id=None, taken=None, chosen_at=now, key=key)


def _key(cfg):
    return (cfg["source"], cfg["album_id"], cfg["immich_url"], cfg["immich_key"])


def next_photo(board_id, settings):
    """Move on to another photo now (the board's long BOOT press)."""
    cfg = settings["photo"]
    _choose_photo(state(board_id), cfg, _key(cfg), time.time())


def get_photo(board_id, settings):
    """[{id, taken, ago, url}] for this board's current photo. A new one
    every `interval` seconds, whenever the screen comes back on (the board
    stopped asking for a while), or when the settings change. [] if none
    is available."""
    cfg = settings["photo"]
    st = state(board_id)
    key = _key(cfg)
    now = time.time()
    if (st["id"] is None or st["key"] != key
            or now - st["chosen_at"] >= cfg["interval"]
            or now - st["served_at"] >= PHOTO_ABSENT_SECONDS):
        _choose_photo(st, cfg, key, now)
    st["served_at"] = now
    if not st["id"]:
        return []
    taken = st["taken"]
    return [{
        "id": st["id"],
        "taken": datetime.strptime(taken, "%Y-%m-%d").strftime("%-d %b %Y") if taken else "",
        "ago": years_ago(taken, clock.local_now().date()),
        "url": f"/api/board/photo/{st['id']}.rgb565",
        "width": PHOTO_W,
        "height": PHOTO_H,
    }]


def photo_pixels(board_id, settings, asset_id):
    """The photo as RGB565 for the board, cached for the last few."""
    cache_key = (board_id, asset_id)
    if cache_key not in _PHOTO_PIXELS:
        preview = immich(settings["photo"], "GET", f"/api/assets/{asset_id}/thumbnail",
                         params={"size": "preview"}).content
        pixels = to_rgb565(preview)
        while len(_PHOTO_PIXELS) >= 4:
            _PHOTO_PIXELS.pop(next(iter(_PHOTO_PIXELS)))
        _PHOTO_PIXELS[cache_key] = pixels
    return _PHOTO_PIXELS[cache_key]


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
