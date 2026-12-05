"""Countdown: days until events entered on the settings page (a name, a
date, and whether it comes round every year, like a birthday). The
display shows the next one big and the two after it below. Past one-off
events drop off by themselves."""

from datetime import date, timedelta

from . import clock

MAX_EVENTS = 6
MAX_NAME = 28
SHOWN = 3            # the next one, and two more below it
TODAY_LED = "#FFB000"


def valid_event(e):
    try:
        date.fromisoformat(e["date"])
        return (isinstance(e.get("name"), str) and 0 < len(e["name"].strip()) <= MAX_NAME
                and isinstance(e.get("yearly"), bool))
    except (KeyError, TypeError, ValueError):
        return False


def next_date(e, today):
    """The event's next day on or after today, or None if it's passed."""
    d = date.fromisoformat(e["date"])
    if not e["yearly"]:
        return d if d >= today else None
    for year in (today.year, today.year + 1):
        try:
            nd = d.replace(year=year)
        except ValueError:  # 29 February in a year that hasn't one
            nd = date(year, 2, 28)
        if nd >= today:
            return nd
    return None


def _when(days):
    return "Today" if days == 0 else "Tomorrow" if days == 1 else f"{days} days"


def upcoming(settings, now=None):
    """[{"name", "days", "date", "when", "years"}], soonest first."""
    today = (now or clock.local_now()).date()
    out = []
    for e in settings["countdown"]["events"]:
        if not valid_event(e):
            continue
        d = next_date(e, today)
        if d is None:
            continue
        item = {"name": e["name"], "days": (d - today).days, "date": f"{d:%a} {d.day} {d:%b}",
                "when": _when((d - today).days)}
        if d.year != today.year and (d - today).days > 300:
            item["date"] += f" {d.year}"
        out.append(item)
    out.sort(key=lambda i: (i["days"], i["name"]))
    return out


def get_countdown(settings, now=None):
    """{"items", "title", "note"} for the board: the next few events."""
    items = upcoming(settings, now)[:SHOWN]
    out = {"items": items, "title": "Countdown"}
    if not items:
        out["note"] = "Add events on the settings page" if not settings["countdown"]["events"] else "No events coming up"
    return out


def countdown_led(found, settings):
    """On the day of an event: the LED lights up. Otherwise off."""
    if settings["countdown"]["led"] == "today" and found["items"] and found["items"][0]["days"] == 0:
        return TODAY_LED
    return "off"
