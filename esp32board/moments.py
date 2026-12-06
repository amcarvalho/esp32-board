"""Moments: times when one display takes over the screen.

Two kinds:
- times set on the settings page, for any display (Tube status on weekdays
  07:00-09:00, Bin day on Mondays 17:00-22:00), each of which can also
  turn the screen on;
- automatic ones: a favourite team's match day, its kick-off (a moment of
  its own, from a few minutes before if you like, which can turn the screen on), the day of a countdown event,
  the start of a Formula 1 race, and an ISS pass when the sky should be
  clear (both turning the screen on).

The rules:
1. During a moment, its display shows whenever the screen is on.
2. BOOT dismisses it until the screen next comes on, or a new moment starts.
3. Overlaps: the newest shows first and BOOT steps back through the others
   still on, then to the normal display. Moments already on when the screen
   comes on count as starting then; all-day ones (match day, event day) go
   before set times.
4. Moments follow the screen schedule unless they turn the screen on.
Notes beat all of this (app.api_display).

State (one gunicorn worker): per board, whether the screen was on at the
last check-in, since when, and the moments dismissed since."""

from datetime import datetime, timedelta

from . import bins, clock, countdown, f1, football, iss
from .clock import LOCAL_TZ
from .schedule import _minutes, in_window

MATCH_LENGTH = timedelta(hours=2, minutes=15)   # kick-off moment: until about full time
F1_BEFORE, F1_LENGTH = timedelta(minutes=5), timedelta(hours=2)  # F1 race moment
_state = {}  # board id -> {"on": bool, "woke": timestamp, "dismissed": set of keys}


def _board(board_id):
    return _state.setdefault(board_id, {"on": False, "woke": 0.0, "dismissed": set()})


def reset():
    _state.clear()


def _midnight(now):
    return datetime(now.year, now.month, now.day, tzinfo=LOCAL_TZ)


def _window_start(w, now):
    """When the window `now` is in started (yesterday's, if it crosses midnight)."""
    start = _minutes(w["start"])
    day = _midnight(now)
    if now.hour * 60 + now.minute < start:
        day -= timedelta(days=1)  # 22:00-01:00, now 00:30: started yesterday
    return day + timedelta(minutes=start)


def _usable(display, settings):
    """A display with nothing set up isn't worth taking over for."""
    if display == "bins":
        return any(bins.valid_collection(c) for c in settings["bins"]["collections"])
    return True


def _todays_matches(settings, now, screen_on):
    """Kick-off times of the favourite teams' matches today: [(id, kickoff)]."""
    teams = [t for t in settings["football"]["teams"] if football.valid_team(t)]
    found = {}
    for t in teams:
        for m in football.fixtures(t, now, screen_on):
            if m["kickoff"].date() == now.date():
                found[m["id"]] = m["kickoff"]
    return sorted(found.items(), key=lambda x: x[1])


def active(settings, now=None, fetch=True):
    """The moments on now: [{"key", "display", "start", "wake", "all_day"}].
    `fetch=False` (the screen is off): fixtures from a cache up to 12 hours
    old (football.OFF_TTL), the only outside call then."""
    now = now or clock.local_now()
    cfg = settings["moments"]
    out = []
    for i, w in enumerate(cfg["times"]):
        if in_window(w, now) and _usable(w["display"], settings):
            start = _window_start(w, now)
            out.append({"key": f"time:{i}:{w['display']}:{start:%Y%m%d%H%M}", "display": w["display"],
                        "start": start, "wake": w["wake"], "all_day": False})
    if cfg["match_day"] or cfg["kick_off"]:
        for mid, kickoff in _todays_matches(settings, now, fetch):
            if now >= kickoff + MATCH_LENGTH:
                continue
            starts = kickoff - timedelta(minutes=cfg["kick_off_before"])
            if cfg["kick_off"] and now >= starts:
                out.append({"key": f"kickoff:{mid}", "display": "football", "start": starts,
                            "wake": cfg["kick_off_wake"], "all_day": False})
            elif cfg["match_day"]:
                out.append({"key": f"matchday:{mid}", "display": "football", "start": _midnight(now),
                            "wake": False, "all_day": True})
    if cfg["f1_race"]:
        start = f1.race_today(now, fetch=True)  # the calendar, at most every 12 hours
        if start and start - F1_BEFORE <= now < start + F1_LENGTH:
            out.append({"key": f"f1:{start:%Y%m%d}", "display": "f1", "start": start - F1_BEFORE,
                        "wake": True, "all_day": False})
    if cfg["iss_pass"]:
        found = iss.moment(settings, now, fetch)  # the orbit at most every 12 hours
        if found and (cfg["iss_night"] or not 0 <= found[1].hour < 6):
            out.append({"key": found[0], "display": "iss", "start": found[1], "wake": True, "all_day": False})
    if cfg["event_day"]:
        for e in countdown.upcoming(settings, now):
            if e["days"] == 0:
                out.append({"key": f"event:{e['name']}:{now:%Y%m%d}", "display": "countdown",
                            "start": _midnight(now), "wake": False, "all_day": True})
    return out


def _order(moments, woke):
    """Newest first; those on before the screen came on count from then,
    all-day ones first among equals."""
    def key(m):
        start = max(m["start"].timestamp(), woke)
        return (-start, not m["all_day"], m["key"])
    return sorted(moments, key=key)


def check_in(board_id, settings, scheduled, woken=False, now=None):
    """At each check-in: (display to show or None for the normal one,
    whether the screen is on: by schedule or a moment turning it on, and
    whether it's showing: that or a button wake)."""
    now = now or clock.local_now()
    st = _board(board_id)
    screen_on = scheduled or woken
    moments = active(settings, now, fetch=st["on"] or screen_on)
    keys = {m["key"] for m in moments}
    st["dismissed"] &= keys  # ended moments are forgotten
    waking = [m for m in moments if m["wake"] and m["key"] not in st["dismissed"]]
    # Switched back (BOOT) to the display of a moment that turns the screen on: stays on.
    back = any(m["wake"] and m["display"] == settings["mode"] for m in moments)
    on = scheduled or bool(waking) or (st["on"] and back)
    visible = on or woken
    if visible and not st["on"]:
        st["woke"] = now.timestamp()  # the screen comes on: dismissals end
        st["dismissed"] = set()
    st["on"] = visible
    shown = showing(board_id, moments, st)
    return (shown["display"] if shown else None), on, visible


def showing(board_id, moments, st=None):
    """The moment on screen: the first not dismissed, or None."""
    st = st or _board(board_id)
    for m in _order(moments, st["woke"]):
        if m["key"] not in st["dismissed"]:
            return m
    return None


def boot(board_id, settings, now=None):
    """BOOT while a moment shows: dismiss it (and any other moment for the
    same display). Returns the display to show next (the next moment's, or
    the normal one), or None if no moment was showing (rotate as usual)."""
    now = now or clock.local_now()
    st = _board(board_id)
    moments = active(settings, now, fetch=st["on"])
    shown = showing(board_id, moments, st)
    if not shown:
        return None
    st["dismissed"] |= {m["key"] for m in moments if m["display"] == shown["display"]}
    nxt = showing(board_id, moments, st)
    if nxt:
        return nxt["display"]
    if settings["mode"] != shown["display"]:
        return settings["mode"]  # back to the normal display
    return None  # the normal display is the one dismissed: rotate on
