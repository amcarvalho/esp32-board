"""World clocks: the time in up to four cities. The board keeps the time
(NTP); the server sends each city's offset from UTC (kept up to date with
daylight saving, since the board checks in every 15 s), how far it is from
UK time, and today's sunrise and sunset there (for the sun or moon).
No outside calls."""

from datetime import timezone
from zoneinfo import ZoneInfo

from . import clock, clockface

# id -> (name, time zone, latitude, longitude)
CITIES = {
    "london": ("London", "Europe/London", 51.51, -0.13),
    "lisbon": ("Lisbon", "Europe/Lisbon", 38.72, -9.14),
    "paris": ("Paris", "Europe/Paris", 48.86, 2.35),
    "madrid": ("Madrid", "Europe/Madrid", 40.42, -3.70),
    "berlin": ("Berlin", "Europe/Berlin", 52.52, 13.40),
    "athens": ("Athens", "Europe/Athens", 37.98, 23.73),
    "istanbul": ("Istanbul", "Europe/Istanbul", 41.01, 28.98),
    "dubai": ("Dubai", "Asia/Dubai", 25.20, 55.27),
    "bangalore": ("Bangalore", "Asia/Kolkata", 12.97, 77.59),
    "singapore": ("Singapore", "Asia/Singapore", 1.35, 103.82),
    "hong_kong": ("Hong Kong", "Asia/Hong_Kong", 22.32, 114.17),
    "tokyo": ("Tokyo", "Asia/Tokyo", 35.68, 139.69),
    "sydney": ("Sydney", "Australia/Sydney", -33.87, 151.21),
    "auckland": ("Auckland", "Pacific/Auckland", -36.85, 174.76),
    "johannesburg": ("Johannesburg", "Africa/Johannesburg", -26.20, 28.05),
    "sao_paulo": ("São Paulo", "America/Sao_Paulo", -23.55, -46.63),
    "new_york": ("New York", "America/New_York", 40.71, -74.01),
    "toronto": ("Toronto", "America/Toronto", 43.65, -79.38),
    "chicago": ("Chicago", "America/Chicago", 41.88, -87.63),
    "denver": ("Denver", "America/Denver", 39.74, -104.99),
    "los_angeles": ("Los Angeles", "America/Los_Angeles", 34.05, -118.24),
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
    """{"items": [{"name", "offset" (minutes east of UTC), "diff",
    "sunrise" and "sunset" ("HH:MM", that city's time)}], "hours"}."""
    now = (now or clock.local_now()).astimezone(timezone.utc)
    uk = int(now.astimezone(clock.LOCAL_TZ).utcoffset().total_seconds() // 60)
    items = []
    for c in settings["worldclock"]["cities"]:
        if c not in CITIES:
            continue
        name, tz, lat, lon = CITIES[c]
        there = now.astimezone(ZoneInfo(tz))
        offset = int(there.utcoffset().total_seconds() // 60)
        item = {"name": name, "offset": offset, "diff": _diff(offset - uk)}
        times = clockface.sun_times(lat, lon, there.date())
        if times:
            item["sunrise"], item["sunset"] = (t.astimezone(there.tzinfo).strftime("%H:%M") for t in times)
        items.append(item)
    return {"items": items, "hours": settings["worldclock"]["hours"]}
