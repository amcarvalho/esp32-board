"""The clock display's faces. "digits" needs nothing from here; "words"
(the time in words, drawn on the board) gets a line for the time of day
and today's sunrise and sunset, worked out here with no outside call;
"weather" gets today's weather (the weather display's forecast and cache)."""
from datetime import datetime, timedelta, timezone
from math import acos, cos, degrees, radians, sin, tan

from . import clock, countdown, weather
from .clock import LOCAL_TZ

FACES = ("digits", "words", "weather")

# A line for each part of the day: (from hour, to hour, choices). One
# choice per day, so it doesn't flick about.
QUIPS = [
    (0, 2, ["Past midnight. Bold.", "The night owls' hour"]),
    (2, 5, ["Shouldn't you be asleep?", "Even the foxes are in bed"]),
    (5, 7, ["Early bird mode", "Up before the sun"]),
    (7, 9, ["Shoes, keys, phone, go", "Got your keys?"]),
    (9, 11, ["Coffee first, then the world", "Seize the day (gently)"]),
    (11, 12, ["Elevenses, anyone?", "Biscuit o'clock"]),
    (12, 14, ["Lunch o'clock", "Feed the brain"]),
    (14, 15, ["The afternoon slump is real", "Stay awake. You've got this."]),
    (15, 17, ["Kettle on?", "Time for a cuppa"]),
    (17, 19, ["Home time, nearly", "The day's nearly done"]),
    (19, 21, ["Dinner, then the sofa", "Feet up, you've earned it"]),
    (21, 22, ["Wind-down hour", "One more episode?"]),
    (22, 24, ["Bedtime, sleepyhead", "Go to bed. Seriously."]),
]
WEEKEND_MORNING = ["No alarm today. Bliss.", "A slow morning, at last"]


def quip(settings, now=None):
    """A short, cheerful line for now: special days first, then the part
    of the day."""
    now = now or clock.local_now()
    h, wd, pick = now.hour, now.weekday(), now.timetuple().tm_yday
    if (now.month, now.day) == (12, 25):
        return "Merry Christmas!"
    if (now.month, now.day) == (1, 1):
        return "Happy New Year!"
    if (now.month, now.day) == (12, 31) and h >= 18:
        return "Nearly next year..."
    if settings["countdown"]["events"] and 7 <= h < 22:
        today = [e["name"] for e in countdown.upcoming(settings, now) if e["days"] == 0]
        if today:
            return f"Big day: {today[0]}"
    if wd == 0 and 7 <= h < 10:
        return "Monday. Be brave."
    if wd == 4 and h >= 17:
        return "Friday. Finally."
    if wd >= 5 and 7 <= h < 11:
        return WEEKEND_MORNING[pick % len(WEEKEND_MORNING)]
    for start, end, lines in QUIPS:
        if start <= h < end:
            return lines[pick % len(lines)]
    return ""


def sun_times(lat, lon, day):
    """Sunrise and sunset (local datetimes) on `day` (a date), from NOAA's
    approximation (within a minute or two). None where the sun doesn't
    rise or set."""
    g = 2 * 3.141592653589793 / 365 * (day.timetuple().tm_yday - 1)
    eqtime = 229.18 * (0.000075 + 0.001868 * cos(g) - 0.032077 * sin(g)
                       - 0.014615 * cos(2 * g) - 0.040849 * sin(2 * g))
    decl = (0.006918 - 0.399912 * cos(g) + 0.070257 * sin(g) - 0.006758 * cos(2 * g)
            + 0.000907 * sin(2 * g) - 0.002697 * cos(3 * g) + 0.00148 * sin(3 * g))
    x = cos(radians(90.833)) / (cos(radians(lat)) * cos(decl)) - tan(radians(lat)) * tan(decl)
    if not -1 <= x <= 1:
        return None
    ha = degrees(acos(x))
    midnight = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    rise = midnight + timedelta(minutes=720 - 4 * (lon + ha) - eqtime)
    sett = midnight + timedelta(minutes=720 - 4 * (lon - ha) - eqtime)
    return rise.astimezone(LOCAL_TZ), sett.astimezone(LOCAL_TZ)


def today_weather(settings, now=None):
    """Today at the weather location: {"now" (°C this hour), "high", "low",
    "icon" (as the weather display's), "summary", "rain" (% chance),
    "night" (the sun is down: a moon instead of a sun)}, or None."""
    now = now or clock.local_now()
    loc = settings["weather"]["location"]
    data = weather.fetch_forecast(loc["lat"], loc["lon"])
    if not data or not data.get("daily", {}).get("time"):
        return None
    day = weather.summarise_day(data, 0, "Today", settings["weather"])
    hour = f'{data["daily"]["time"][0]}T{weather._local_hour(data):02d}:00'
    hourly = data["hourly"]
    temp = hourly["temperature_2m"][hourly["time"].index(hour)] if hour in hourly["time"] else None
    times = sun_times(loc["lat"], loc["lon"], now.date())
    return {"now": weather._round(temp), "high": day["high"], "low": day["low"], "icon": day["icon"],
            "summary": day["summary"], "rain": day["rain_chance"],
            "night": bool(times) and not times[0] <= now < times[1]}


def next_face(face):
    """Holding BOOT on the clock: the face after this one."""
    return FACES[(FACES.index(face) + 1) % len(FACES)] if face in FACES else FACES[0]


def get_face(settings, now=None):
    """What the board needs for the clock face: {"face"} and, for words,
    "quip", "sunrise" and "sunset" ("HH:MM", for the sun and moon); for
    weather, "weather" (today_weather; missing if there's none)."""
    now = now or clock.local_now()
    face = settings["clock"]["face"]
    out = {"face": face}
    if face == "words":
        out["quip"] = quip(settings, now)
        loc = settings["weather"]["location"]
        times = sun_times(loc["lat"], loc["lon"], now.date())
        if times:
            out["sunrise"], out["sunset"] = (t.strftime("%H:%M") for t in times)
    elif face == "weather":
        today = today_weather(settings, now)
        if today:
            out["weather"] = today
    return out
