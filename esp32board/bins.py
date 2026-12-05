"""Bin day: which bins are collected next, from collections entered on the
settings page (a bin, its colour, every N weeks, one collection date).

Its reminder (e.g. Mondays 17:00-22:00) is a moment (moments.py)."""

from datetime import date, timedelta

from . import clock

MAX_BINS = 4
# name -> (label, colour on the screen, LED colour)
COLOURS = {
    "black":  ("Black",  "#3A3A3A", "#FFFFFF"),
    "grey":   ("Grey",   "#8A8F98", "#FFFFFF"),
    "green":  ("Green",  "#2E9E44", "#00FF00"),
    "blue":   ("Blue",   "#1F6FD1", "#0050FF"),
    "brown":  ("Brown",  "#8B5A2B", "#FF5000"),
    "purple": ("Purple", "#7B3FB5", "#A000FF"),
    "red":    ("Red",    "#D33A2C", "#FF0000"),
    "yellow": ("Yellow", "#E8B800", "#FFB000"),
}
DAY_LONG = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def valid_collection(c):
    try:
        date.fromisoformat(c["next"])
        return (isinstance(c.get("name"), str) and c["name"].strip() and c.get("colour") in COLOURS
                and isinstance(c.get("every"), int) and 1 <= c["every"] <= 4)
    except (KeyError, TypeError, ValueError):
        return False


def next_date(c, on_or_after):
    """The first collection of `c` on or after a date (the pattern runs
    both ways from the date entered)."""
    first, step = date.fromisoformat(c["next"]), 7 * c["every"]
    k = -(-(on_or_after - first).days // step)  # whole steps, rounded up
    return first + timedelta(days=k * step)


def _when(day, today):
    if day == today:
        return "Today"
    if day == today + timedelta(days=1):
        return "Tomorrow"
    if day < today + timedelta(days=7):
        return DAY_LONG[day.weekday()]
    return f"{day:%a} {day.day} {day:%b}"


def get_bins(settings, now=None):
    """{"items", "title", "date", "next", "note"}: the bins out at the next
    collection, when that is, and the collection after it."""
    now = now or clock.local_now()
    today = now.date()
    collections = [c for c in settings["bins"]["collections"] if valid_collection(c)]
    out = {"items": [], "title": "Bin day", "date": "", "next": ""}
    if not collections:
        out["note"] = "Add your bins on the settings page"
        return out
    dates = sorted({next_date(c, today) for c in collections})
    soonest = dates[0]

    def due(day):
        return [c for c in collections if next_date(c, day) == day]

    out["items"] = [{"name": c["name"], "colour": COLOURS[c["colour"]][1], "led": COLOURS[c["colour"]][2]}
                    for c in due(soonest)]
    out["title"] = _when(soonest, today)
    out["date"] = f"{soonest:%a} {soonest.day} {soonest:%b}"
    after = min(next_date(c, soonest + timedelta(days=1)) for c in collections)
    out["next"] = "Then " + " + ".join(c["name"] for c in due(after)) + " · " + _when(after, today)
    return out


def bins_led(found, settings):
    """The LED in the colour of the (first) bin going out next."""
    if settings["bins"]["led"] != "colour" or not found["items"]:
        return "off"
    return found["items"][0]["led"]
