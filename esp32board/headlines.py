"""Headlines: the BBC News headlines for a section (top stories, UK,
world...), one at a time with its summary and how long ago it was
published, a new one every few minutes. Holding BOOT skips to the next.

Data: the BBC's public RSS feeds (no key), cached per section."""

import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

import requests

from . import clock
from .notes import clean

# section -> (name, feed)
SECTIONS = {
    "top": ("Top stories", "https://feeds.bbci.co.uk/news/rss.xml"),
    "uk": ("UK", "https://feeds.bbci.co.uk/news/uk/rss.xml"),
    "world": ("World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    "business": ("Business", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    "technology": ("Technology", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    "science": ("Science", "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"),
    "sport": ("Sport", "https://feeds.bbci.co.uk/sport/rss.xml"),
}
INTERVALS = (1, 2, 5)    # minutes between headlines
MAX_HEADLINES = 10       # the first ones in the feed: the BBC's order
MAX_TITLE = 140
MAX_TEXT = 220
MAX_BYTES = 1_000_000    # a feed bigger than this isn't one
TTL = 15 * 60
HEADERS = {"User-Agent": "esp32-board/1.0"}

_CACHE = {}  # section -> {"timestamp", "stories"}
_SKIPS = {}  # board id -> stories skipped (holding BOOT)


def _parse(xml_bytes):
    """[{"title", "text", "at" (UTC datetime or None)}] from an RSS feed."""
    root = ET.fromstring(xml_bytes)
    stories = []
    for item in root.iter("item"):
        title = clean(item.findtext("title") or "", MAX_TITLE)
        if not title or any(s["title"] == title for s in stories):  # the feeds repeat some
            continue
        try:
            at = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError):
            at = None
        stories.append({"title": title, "text": clean(item.findtext("description") or "", MAX_TEXT), "at": at})
        if len(stories) == MAX_HEADLINES:
            break
    return stories


def stories_for(section):
    """The section's stories, or None if the BBC can't be reached (the last
    ones fetched, if any, still count)."""
    hit = _CACHE.get(section)
    if hit and time.time() - hit["timestamp"] < TTL:
        return hit["stories"]
    try:
        r = requests.get(SECTIONS[section][1], headers=HEADERS, timeout=8)
        r.raise_for_status()
        if len(r.content) > MAX_BYTES:
            raise ValueError("feed too big")
        stories = _parse(r.content)
    except (requests.RequestException, ET.ParseError, ValueError) as e:
        print(f"BBC News error: {e}")
        return hit["stories"] if hit else None
    _CACHE[section] = {"timestamp": time.time(), "stories": stories}
    return stories


def _ago(at, now):
    if at is None:
        return ""
    minutes = int((now - at).total_seconds() // 60)
    if minutes < 1:
        return "Just now"
    if minutes < 60:
        return f"{minutes} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // (24 * 60)} days ago"


def skip(board_id):
    """Holding BOOT: on to the next headline."""
    _SKIPS[board_id] = _SKIPS.get(board_id, 0) + 1


def get_headlines(settings, now=None, board_id=None):
    """{"items": [{"title", "text", "ago"}], "title", "position", "note"}."""
    now = now or clock.local_now()
    cfg = settings["headlines"]
    section = cfg["section"] if cfg["section"] in SECTIONS else "top"
    out = {"items": [], "title": "BBC News" if section == "top" else f"BBC {SECTIONS[section][0]}", "position": ""}
    stories = stories_for(section)
    if stories is None:
        out["note"] = "Couldn't reach BBC News just now"
        return out
    if not stories:
        out["note"] = "No headlines just now"
        return out
    step = (now.hour * 60 + now.minute) // cfg["interval"] + _SKIPS.get(board_id, 0)
    i = step % len(stories)
    s = stories[i]
    out["items"] = [{"title": s["title"], "text": s["text"], "ago": _ago(s["at"], now)}]
    out["position"] = f"{i + 1} of {len(stories)}"
    return out
