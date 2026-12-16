"""Phone nearby: the screen on only when a paired phone is near.

The board pairs with phones over Bluetooth (the keys stay on the board),
stays connected to them to read their signal, and reports at each check-in: ?phones=2&near=12&seen=
12:-61,340:-80 (seconds since any phone was heard at least as strong as
the threshold, -1 never; then when each phone was last heard and its signal). The
server decides: with phones paired, the screen is on when the schedule says
so and a phone was near within the last few minutes ("and", the default),
or either ("or"), or near alone ("only"). Without phones, or with this
off, the schedule alone, as before. All in memory: a restart waits for the
board's next check-in (15 s)."""

import time

# How strong a phone's signal must be (dBm) to count as near.
CLOSE = {"desk": ("At the desk", -70),
         "room": ("Same room", -82),
         "next": ("Next room too", -90)}
MODES = {"and": "Schedule and phone",
         "or": "Schedule or phone",
         "only": "Phone only",
         "off": "Schedule only"}
AWAY = (2, 5, 10, 15, 30)   # minutes without a phone before the screen goes off
PAIR_SECONDS = 180          # how long the board waits for a phone to pair
STALE = 120                 # a report older than this (s) is ignored: the schedule alone

_REPORTS = {}   # board id -> {"phones", "near", "seen": [(seconds, dBm)], "at"}
_PAIR = {}      # board id -> "pair" or "forget", sent with the next check-in
_PAIRING = {}   # board id -> until when (time.time()) the board is pairing


def fix(cfg):
    if cfg.get("mode") not in MODES:
        cfg["mode"] = "and"
    if cfg.get("close") not in CLOSE:
        cfg["close"] = "room"
    if cfg.get("away") not in AWAY:
        cfg["away"] = 5


def report(board_id, args, now=None):
    """Keep what the board says it hears (boards without Bluetooth say nothing)."""
    phones = args.get("phones", "")
    if not phones.isdigit():
        return
    try:
        near = int(args.get("near", "-1"))
    except ValueError:
        near = -1
    seen = []
    for part in args.get("seen", "").split(",")[:int(phones)]:
        try:
            s, dbm = (int(x) for x in part.split(":"))
        except ValueError:
            continue
        seen.append((s, dbm))
    _REPORTS[board_id] = {"phones": int(phones), "near": near, "seen": seen, "at": now or time.time()}


def _report(board_id, now):
    r = _REPORTS.get(board_id)
    return r if r and now - r["at"] <= STALE else None


def near(board_id, settings, now=None):
    """A paired phone heard strongly within the away time, or None when
    there's nothing to go on (no phones, off, or no recent report)."""
    now = now or time.time()
    cfg = settings["presence"]
    r = _report(board_id, now)
    if cfg["mode"] == "off" or not r or not r["phones"]:
        return None
    return r["near"] >= 0 and r["near"] + (now - r["at"]) <= cfg["away"] * 60


def screen_on(board_id, settings, scheduled, now=None):
    """The schedule, combined with whether a phone is near."""
    n = near(board_id, settings, now)
    if n is None:
        return scheduled
    mode = settings["presence"]["mode"]
    if mode == "only":
        return n
    if mode == "or":
        return scheduled or n
    return scheduled and n


def reply(board_id, settings, body, now=None):
    """The check-in's phone fields: how strong is near, and a pairing or
    forgetting asked for on the settings page (once)."""
    body["phone_rssi"] = CLOSE[settings["presence"]["close"]][1]
    ask = _PAIR.pop(board_id, None)
    if ask == "pair":
        body["phone_pair"] = PAIR_SECONDS
        _PAIRING[board_id] = (now or time.time()) + PAIR_SECONDS
    elif ask == "forget":
        body["phone_forget"] = True
        _PAIRING.pop(board_id, None)
        _REPORTS.pop(board_id, None)


def ask(board_id, what):
    """"pair" or "forget", from the settings page."""
    _PAIR[board_id] = what


def _ago(seconds):
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86400:
        return f"{seconds // 3600} h ago"
    return "over a day ago"


def _signal(dbm):
    return "strong signal" if dbm >= -70 else "fair signal" if dbm >= -82 else "weak signal"


def status(board_id, now=None):
    """For the settings page: {"known": the board has reported (has the
    firmware), "phones", "lines": one per phone, "pairing": waiting for a
    phone now, "asked": a pairing or forgetting not yet sent}."""
    now = now or time.time()
    r = _report(board_id, now)
    out = {"known": bool(r), "phones": r["phones"] if r else 0, "lines": [],
           "pairing": _PAIRING.get(board_id, 0) > now, "asked": _PAIR.get(board_id)}
    if r:
        late = int(now - r["at"])
        for i, (s, dbm) in enumerate(r["seen"]):
            if s < 0:
                out["lines"].append(f"Phone {i + 1}: not heard since the board started")
            else:
                out["lines"].append(f"Phone {i + 1}: heard {_ago(s + late)}, {_signal(dbm)}")
    return out
