"""Screen schedule: when the screen is on."""

from datetime import datetime, timedelta

from . import clock
from .clock import LOCAL_TZ
from .settings import DAY_NAMES

# ================= SCREEN SCHEDULE =================
def _minutes(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def in_window(window, now):
    """Is local datetime `now` inside the window? Handles windows that
    cross midnight: 22:00-01:00 on Friday covers Fri 22:00 to Sat 01:00."""
    start, end = _minutes(window["start"]), _minutes(window["end"])
    t, day = now.hour * 60 + now.minute, now.weekday()
    days = window["days"]
    if start < end:
        return day in days and start <= t < end
    if start > end:
        return (day in days and t >= start) or ((day - 1) % 7 in days and t < end)
    return False


def schedule_on(settings, now=None):
    cfg = settings["general"]
    if cfg["screen"] != "schedule":
        return True
    now = now or clock.local_now()
    return any(in_window(w, now) for w in cfg["windows"])


def next_on(settings, now=None):
    """When the screen next turns on by schedule (local datetime), or None."""
    cfg = settings["general"]
    if cfg["screen"] != "schedule":
        return None
    now = now or clock.local_now()
    best = None
    for offset in range(8):
        date = (now + timedelta(days=offset)).date()
        for w in cfg["windows"]:
            if date.weekday() not in w["days"]:
                continue
            h, m = (int(x) for x in w["start"].split(":"))
            start = datetime(date.year, date.month, date.day, h, m, tzinfo=LOCAL_TZ)
            if start > now and (best is None or start < best):
                best = start
    return best


def screen_summary(settings, now=None):
    """One line for the form, e.g. "Off now. Next on Mon 07:15."."""
    now = now or clock.local_now()
    if settings["general"]["screen"] != "schedule":
        return "The screen is always on."
    if schedule_on(settings, now):
        return "On now (scheduled)."
    nxt = next_on(settings, now)
    if not nxt:
        return "Off. No time windows set."
    when = "today" if nxt.date() == now.date() else DAY_NAMES[nxt.weekday()]
    return f"Off now. Next on {when} {nxt:%H:%M}."
