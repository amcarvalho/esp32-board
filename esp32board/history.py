"""This day in history: an event that happened on today's date, from
Wikipedia's "On this day" (the events its editors picked for the date).
One at a time, a different one every few minutes, in a shuffled order
that stays the same all day.

Data: the Wikimedia REST feed (no key), cached per date."""

import random
import re
import time

import requests

from . import clock
from .notes import clean

FEED = "https://en.wikipedia.org/api/rest_v1/feed/onthisday/selected/{month:02d}/{day:02d}"
HEADERS = {"User-Agent": "esp32-board/1.0", "Accept": "application/json"}
INTERVALS = (1, 2, 5, 15)   # minutes between events
MAX_TEXT = 220              # longer ones don't fit the screen
TTL = 6 * 3600

# "(pictured)", "(depicted)": about Wikipedia's picture, not shown here.
PICTURE_NOTE = re.compile(r"\s*\((?:[^()]*\b)?(?:pictured|depicted|shown|illustrated|photographed)\b[^()]*\)", re.I)

_CACHE = {}  # (month, day) -> {"timestamp", "events"}
_SKIPS = {}  # board id -> {"day": date ordinal, "skips": events skipped today (holding BOOT)}


def events_for(month, day):
    """[{"year", "text"}] for a date, or None if Wikipedia can't be reached."""
    key = (month, day)
    hit = _CACHE.get(key)
    if hit and time.time() - hit["timestamp"] < TTL:
        return hit["events"]
    try:
        r = requests.get(FEED.format(month=month, day=day), headers=HEADERS, timeout=8)
        r.raise_for_status()
        raw = r.json().get("selected") or []
    except (requests.RequestException, ValueError, AttributeError) as e:
        print(f"Wikipedia error: {e}")
        return hit["events"] if hit else None
    events = []
    for e in raw:
        if not isinstance(e, dict) or not isinstance(e.get("year"), int):
            continue
        text = clean(PICTURE_NOTE.sub("", str(e.get("text") or "")), MAX_TEXT + 1)
        if text and len(text) <= MAX_TEXT and {"year": e["year"], "text": text} not in events:  # the feed repeats some
            events.append({"year": e["year"], "text": text})
    _CACHE[key] = {"timestamp": time.time(), "events": events}
    return events


def _ago(years):
    if years <= 0:
        return "This year"
    return "1 year ago" if years == 1 else f"{years} years ago"


def skip(board_id, now=None):
    """Holding BOOT: on to the next event (for the rest of the day)."""
    now = now or clock.local_now()
    st = _SKIPS.setdefault(board_id, {"day": 0, "skips": 0})
    if st["day"] != now.date().toordinal():
        st.update(day=now.date().toordinal(), skips=0)
    st["skips"] += 1


def _skips(board_id, now):
    st = _SKIPS.get(board_id)
    return st["skips"] if st and st["day"] == now.date().toordinal() else 0


def get_history(settings, now=None, board_id=None):
    """{"items": [{"year", "text", "ago"}], "title", "position", "note"}."""
    now = now or clock.local_now()
    out = {"items": [], "title": f"{now.day} {now:%B}", "position": ""}
    events = events_for(now.month, now.day)
    if events is None:
        out["note"] = "Couldn't reach Wikipedia just now"
        return out
    if not events:
        out["note"] = "Nothing for today"
        return out
    order = list(range(len(events)))
    random.Random(now.date().toordinal()).shuffle(order)  # same order all day
    step = (now.hour * 60 + now.minute) // settings["history"]["interval"] + _skips(board_id, now)
    i = order[step % len(order)]
    e = events[i]
    out["items"] = [{"year": str(e["year"]), "text": e["text"], "ago": _ago(now.year - e["year"])}]
    out["position"] = f"{step % len(order) + 1} of {len(order)}"
    return out
