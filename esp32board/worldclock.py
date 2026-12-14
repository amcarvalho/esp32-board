"""World clocks: the time in up to four cities. The board keeps the time
(NTP); the server sends each city's offset from UTC (kept up to date with
daylight saving, since the board checks in every 15 s) and how far it is
from UK time. No outside calls."""

from datetime import timezone
from zoneinfo import ZoneInfo

from . import clock

# id -> (name, time zone)
CITIES = {
    "london": ("London", "Europe/London"),
    "lisbon": ("Lisbon", "Europe/Lisbon"),
    "paris": ("Paris", "Europe/Paris"),
    "madrid": ("Madrid", "Europe/Madrid"),
    "berlin": ("Berlin", "Europe/Berlin"),
    "athens": ("Athens", "Europe/Athens"),
    "istanbul": ("Istanbul", "Europe/Istanbul"),
    "dubai": ("Dubai", "Asia/Dubai"),
    "bangalore": ("Bangalore", "Asia/Kolkata"),
    "singapore": ("Singapore", "Asia/Singapore"),
    "hong_kong": ("Hong Kong", "Asia/Hong_Kong"),
    "tokyo": ("Tokyo", "Asia/Tokyo"),
    "sydney": ("Sydney", "Australia/Sydney"),
    "auckland": ("Auckland", "Pacific/Auckland"),
    "johannesburg": ("Johannesburg", "Africa/Johannesburg"),
    "sao_paulo": ("São Paulo", "America/Sao_Paulo"),
    "new_york": ("New York", "America/New_York"),
    "toronto": ("Toronto", "America/Toronto"),
    "chicago": ("Chicago", "America/Chicago"),
    "denver": ("Denver", "America/Denver"),
    "los_angeles": ("Los Angeles", "America/Los_Angeles"),
}
MAX_CITIES = 4
HOURS = (24, 12)


def fix(cfg):
    """Keep known cities, no repeats, at most four; London if none."""
    cities = []
    for c in cfg.get("cities") or []:
        if c in CITIES and c not in cities:
            cities.append(c)
    cfg["cities"] = cities[:MAX_CITIES] or ["london"]
    if cfg.get("hours") not in HOURS:
        cfg["hours"] = 24


def _diff(minutes):
    """"" (same as the UK), "+4 h", "+5 h 30", "-8 h"."""
    if minutes == 0:
        return "Same as UK"
    sign = "+" if minutes > 0 else "-"
    h, m = divmod(abs(minutes), 60)
    return f"{sign}{h} h" + (f" {m:02d}" if m else "")


def get_worldclock(settings, now=None):
    """{"items": [{"name", "offset" (minutes east of UTC), "diff"}], "hours"}."""
    now = (now or clock.local_now()).astimezone(timezone.utc)
    uk = int(now.astimezone(clock.LOCAL_TZ).utcoffset().total_seconds() // 60)
    items = []
    for c in settings["worldclock"]["cities"]:
        if c not in CITIES:
            continue
        name, tz = CITIES[c]
        offset = int(now.astimezone(ZoneInfo(tz)).utcoffset().total_seconds() // 60)
        items.append({"name": name, "offset": offset, "diff": _diff(offset - uk)})
    return {"items": items, "hours": settings["worldclock"]["hours"]}
