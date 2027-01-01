"""Displays, settings defaults, and loading/saving each board's settings."""

import copy
import json
import os

from . import db
from . import game as game_mod
from . import exchange as exchange_mod
from . import headlines as headlines_mod
from . import presence as presence_mod
from . import worldclock as worldclock_mod

def _env_int(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


# ================= DISPLAYS =================
# What the board can show. Order matters: the board's button steps
# through them in this order. Adding a display here also needs firmware
# that knows how to draw it.
MODES = {
    "bus": {
        "name": "Bus arrivals",
        "icon": "🚌",
        "desc": "Next buses from a stop",
    },
    "tube": {
        "name": "Tube status",
        "icon": "🚇",
        "desc": "Status of 1 or 3 lines",
    },
    "train": {
        "name": "Train departures",
        "icon": "🚆",
        "desc": "National Rail departures, or one platform's indicator",
    },
    "weather": {
        "name": "Weather",
        "icon": "🌤️",
        "desc": "Today and tomorrow, to decide what to wear",
    },
    "air": {
        "name": "Pollen",
        "icon": "🌼",
        "desc": "Today's grass, tree and weed pollen",
    },
    "sky": {
        "name": "Sky tonight",
        "icon": "🔭",
        "desc": "Clear skies tonight, the Moon, and what to photograph in the directions you can see",
    },
    "iss": {
        "name": "ISS passes",
        "icon": "🛰️",
        "desc": "When you can see the space station, and whether the sky will be clear",
    },
    "bins": {
        "name": "Bin day",
        "icon": "🗑️",
        "desc": "Which bins go out next",
    },
    "countdown": {
        "name": "Countdown",
        "icon": "⏳",
        "desc": "Days until the events you add: birthdays, holidays, anything",
    },
    "football": {
        "name": "Football",
        "icon": "⚽",
        "desc": "Your teams' next match, or the live score while they play",
    },
    "cycling": {
        "name": "Cycling",
        "icon": "🚴",
        "desc": "Road cycling's WorldTour: the next race, today's stage and the standings, or the result",
    },
    "f1": {
        "name": "Formula 1",
        "icon": "🏎️",
        "desc": "The next race weekend with a countdown, or the last result, and the standings",
    },
    "invest": {
        "name": "Investments",
        "icon": "📈",
        "desc": "Your Trading 212 account: its value, return, today's change and biggest holdings",
    },
    "exchange": {
        "name": "Exchange rate",
        "icon": "💱",
        "desc": "One currency in another: today's rate, its change and the last 30 days",
    },
    "running": {
        "name": "Running",
        "icon": "🏃",
        "desc": "Your Garmin runs: distance, time, pace and count this week, this month and this year",
    },
    "history": {
        "name": "This day in history",
        "icon": "📜",
        "desc": "Something that happened on today's date, from Wikipedia",
    },
    "headlines": {
        "name": "Headlines",
        "icon": "📰",
        "desc": "The latest BBC News headlines, one at a time; hold BOOT for the next",
    },
    "riddle": {
        "name": "Riddle of the day",
        "icon": "🧩",
        "desc": "A riddle a day; hold BOOT for the answer",
    },
    "clock": {
        "name": "Clock",
        "icon": "⏰",
        "desc": "A big clock with the date, dimmed for the bedroom",
    },
    "worldclock": {
        "name": "World clocks",
        "icon": "🌍",
        "desc": "The time in up to four cities, day or night in each",
    },
    "photo": {
        "name": "Photo",
        "icon": "🖼️",
        "desc": "A photo from your Immich library",
    },
    "wifi": {
        "name": "Wi-Fi code",
        "icon": "📶",
        "desc": "A QR code that visitors scan to join the Wi-Fi the board is on",
    },
}
# Displays that don't join the rotation by themselves: they need a key
# first, or (wifi) show something you may not want on the screen all day.
_NOT_AUTO = ("invest", "running", "wifi")

# Lines that can be shown on the tube display: TfL line id -> (name, colour).
LINES = {
    "bakerloo": ("Bakerloo", "#B36305"),
    "central": ("Central", "#E32017"),
    "circle": ("Circle", "#FFD300"),
    "district": ("District", "#00782A"),
    "hammersmith-city": ("Hammersmith & City", "#F3A9BB"),
    "jubilee": ("Jubilee", "#A0A5A9"),
    "metropolitan": ("Metropolitan", "#9B0056"),
    "northern": ("Northern", "#000000"),
    "piccadilly": ("Piccadilly", "#003688"),
    "victoria": ("Victoria", "#0098D4"),
    "waterloo-city": ("Waterloo & City", "#95CDBA"),
    "elizabeth": ("Elizabeth", "#6950A1"),
    "dlr": ("DLR", "#00A4A7"),
    "liberty": ("Liberty", "#61686B"),
    "lioness": ("Lioness", "#FAA61A"),
    "mildmay": ("Mildmay", "#006FE6"),
    "suffragette": ("Suffragette", "#18A95D"),
    "weaver": ("Weaver", "#9B0058"),
    "windrush": ("Windrush", "#DC241F"),
}
MAX_TUBE_LINES = 3  # what fits on the screen
TUBE_LAYOUTS = (1, 3)  # lines shown: one big card, or three cards

# TfL statusSeverity values that count as running normally:
# 10 Good Service, 18 No Step Free Access, 19 Information.
GOOD_SEVERITIES = {10, 18, 19}

# ================= SETTINGS =================
# Everything configurable lives here and is edited on the form at /.
# Environment variables only provide the first-run defaults.
_env_lines = [
    l.strip().lower()
    for l in os.getenv("TFL_TUBE_LINES", "northern,victoria,district").split(",")
    if l.strip().lower() in LINES
][:MAX_TUBE_LINES]
if len(_env_lines) != MAX_TUBE_LINES:
    _env_lines = ["northern", "victoria", "district"]

# Displays with a dark or light screen (settings[<mode>]["theme"]).
THEMES = ("dark", "light")
THEMED = ("bus", "tube", "train", "weather", "air", "sky", "iss", "bins", "countdown", "football", "cycling", "f1", "invest", "exchange", "running",
          "history", "headlines", "riddle", "clock", "worldclock", "wifi")
CLOCK_BRIGHTNESS = (100, 50, 25, 10)
ROTATE_EVERY = (5, 10, 15, 30, 60, 120, 300, 600)  # auto-rotate choices, seconds  # backlight %, while the clock shows

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MAX_WINDOWS = 3

DEFAULT_SETTINGS = {
    "mode": "bus",
    # Applies to every display.
    "general": {
        # "always", or "schedule": on only during the windows below.
        "screen": "schedule",
        # Times are UK local time; days are 0 = Monday .. 6 = Sunday.
        # A window may cross midnight (start later than end).
        "windows": [{"start": "07:15", "end": "08:00", "days": [0, 1, 2, 3, 4]}],
        # The BOOT button (or a reboot) turns the screen on for this long.
        "wake_minutes": 5,
        # The picture turned 180 degrees, for a board the other way up.
        "flip": False,
        # Following a flight keeps the screen on around it, whatever the
        # schedule and phone say, except overnight (flight.keeps_on).
        "flight_screen": True,
        # Every display, in the order the board steps through them (MODES
        # order until it's changed on the settings page).
        "order": list(MODES),
        # Displays the BOOT button rotates through (in that order). The
        # one showing ("mode") is always one of these.
        "displays": [m for m in MODES if m not in _NOT_AUTO],
        # Displays that existed when these settings were last saved: one
        # added since joins the rotation by itself (_add_new_displays).
        "known_displays": list(MODES),
        # Email the owner if the board stops checking in for 15 minutes.
        "offline_email": True,
        # Auto-rotate through the displays above every rotate_every seconds
        # (ROTATE_EVERY) while the screen is on. Double-clicking BOOT
        # switches it on and off.
        "rotate": False,
        "rotate_every": 5,
        # Where the board is: Weather, Pollen, Sky tonight and the clock's
        # sun and weather use it. (Before, it was weather["location"].)
        "location": {
            "name": "London",
            "region": "England",
            "country": "United Kingdom",
            "lat": 51.50853,
            "lon": -0.12574,
        },
    },
    "bus": {
        "stop_id": os.getenv("TFL_STOP_ID", ""),
        "results": _env_int("TFL_RESULTS_LIMIT", 5),
        "led_route": os.getenv("BOARD_LED_ROUTE", ""),
        "red_within": 3,
        "amber_within": 5,
        "theme": "dark",
    },
    "tube": {
        # 1: one line, big text, the LED follows it. 3: three lines and
        # led_slot (0-2) says which of them the LED follows.
        "layout": 3,
        "lines": _env_lines,
        "led_slot": 0,
        "theme": "light",
    },
    "train": {
        # National Rail station by its three-letter code, e.g. "CLJ".
        "crs": "",
        "station": "",
        # Optional: only trains that call at this station.
        "to_crs": "",
        "to_station": "",
        # "" shows the station's departures; a platform ("3") shows that
        # platform's indicator: the next train, where it calls, then two more.
        "platform": "",
        # With a platform chosen: show the whole station instead (holding
        # BOOT on the board switches, and saves it here).
        "whole_station": False,
        # "next": the LED shows the next train (green on time, amber late,
        # red cancelled). "off": LED off.
        "led": "next",
        "theme": "dark",
    },
    "weather": {
        # From this hour the board highlights tomorrow instead of today.
        "switch_hour": 18,
        # Rain chance (%) from which an umbrella is suggested.
        "rain_threshold": 50,
        # "rain": LED blue if an umbrella is needed on the highlighted day,
        # green if not. "off": LED off.
        "led": "rain",
        "theme": "light",
        # A second place ({} for none, else like general["location"]) and
        # which one the screen shows: "home" or "second" (holding BOOT).
        "second": {},
        "showing": "home",
    },
    "bins": {
        # Up to 4: {"name", "colour" (bins.COLOURS), "every" (weeks, 1-4),
        # "next" (a collection date, "YYYY-MM-DD"; the pattern runs from it)}.
        "collections": [],
        # "colour": the LED in the colour of the bin going out next. "off".
        "led": "colour",
        "theme": "dark",
    },
    "moments": {
        # Times when a display takes over the screen (moments.py):
        # {"display", "start", "end", "days" (as general.windows), "wake"
        # (turn the screen on, even outside the schedule)}.
        "times": [],
        # Automatic ones: a favourite team's match day and its kick-off
        # (which can turn the screen on), the day of a countdown event.
        "match_day": True,
        "kick_off": True,
        "kick_off_wake": True,
        "kick_off_before": 0,    # minutes before kick-off it starts (KICK_OFF_BEFORE)
        "event_day": True,
        # The Formula 1 race: from 5 minutes before the start, turning the
        # screen on, for about two hours.
        "f1_race": False,
        # An ISS pass when the sky should be clear: from 5 minutes before,
        # turning the screen on; between midnight and 6am only if iss_night.
        "iss_pass": False,
        "iss_night": False,
    },
    "countdown": {
        # No limit: {"name", "date" ("YYYY-MM-DD"), "yearly" (comes round
        # every year, like a birthday)}.
        "events": [],
        # "today": the LED lights up on the day of an event. "off".
        "led": "today",
        "theme": "dark",
    },
    "football": {
        # Up to 2 favourite teams, from ESPN: {"id", "name", "short",
        # "abbr", "colour", "league"} (football.team_info).
        "teams": [],
        # "result": while a team plays, green winning, amber drawing, red
        # losing. "off": LED off.
        "led": "result",
        "theme": "dark",
    },
    "cycling": {
        # "jersey": LED in the leader's jersey colour during a stage race. "off".
        "led": "jersey",
        "theme": "dark",
    },
    "f1": {
        # Standings beside the weekend or result: "drivers" or "teams".
        "standings": "drivers",
        "theme": "dark",
    },
    "invest": {
        # Trading 212: the API key and secret, encrypted (secretbox); "live"
        # or "demo" (practice account).
        "key": "",
        "secret": "",
        "env": "live",
        # Percentages only, no amounts.
        "hide": False,
        # "today": LED green when up today, red when down. "off".
        "led": "today",
        "theme": "dark",
    },
    "running": {
        # Garmin Connect: the personal API key, encrypted (secretbox).
        "key": "",
        "theme": "dark",
    },
    "presence": {
        # Phone nearby (presence.py): how it combines with the schedule
        # (presence.MODES), how close counts (presence.CLOSE) and the
        # minutes without a phone before the screen goes off (presence.AWAY).
        # Only applies once a phone is paired with the board.
        "mode": "and",
        "close": "room",
        "away": 5,
    },
    "worldclock": {
        # Up to four cities (worldclock.CITIES), top to bottom; 24 or 12-hour.
        "cities": ["london", "dubai", "bangalore"],
        "hours": 24,
        "theme": "dark",
    },
    "wifi": {
        # Nothing else: the board makes the code from its own saved Wi-Fi
        # details, which the server never sees.
        "theme": "dark",
    },
    "exchange": {
        # One currency in another (exchange.CURRENCIES).
        "base": "GBP",
        "quote": "EUR",
        "theme": "dark",
    },
    "headlines": {
        # The BBC News section (headlines.SECTIONS) and minutes between
        # headlines (headlines.INTERVALS).
        "section": "top",
        "interval": 2,
        "theme": "dark",
    },
    "riddle": {
        "theme": "light",
    },
    "game": {
        # Games (not a display: a triple-click on BOOT switches the board
        # to them, game.py). The ones ticked on the settings page's Games
        # tab, the one showing, and the board's best in each: {"best", "extra"}
        # (-1: none yet; extra: the reaction game's fastest single go).
        # The board sends scores after a game (game.fix keeps them valid).
        "enabled": list(game_mod.GAMES),
        "current": "reaction",
        "scores": {gid: {"best": -1, "extra": 0} for gid in game_mod.GAMES},
        # The last game.HISTORY scores in each: [["2026-12-12", 14], ...],
        # for the Games tab's chart.
        "history": {gid: [] for gid in game_mod.GAMES},
        # The games there were when last saved: one added since is ticked.
        "known": list(game_mod.GAMES),
        "theme": "dark",
    },
    "sky": {
        # For the weather display's place. Directions you can see (each
        # covers 45°), and whether high overhead counts too (60°+).
        "view": ["SW", "W"],
        "overhead": True,
        # A target must be at least this high (sky.MIN_ALTS).
        "min_alt": 20,
        # What to suggest (sky.KINDS).
        "targets": ["moon", "planets", "deep_sky", "nebulae"],
        # The night ends at dawn, or earlier at this hour (sky.UNTIL).
        "until": "dawn",
        # An hour is clear with at most this much cloud, % (sky.CLEAR_BELOW).
        "clear_below": 30,
        # "clear": LED green for a clear stretch tonight, amber for a gap,
        # red for cloud. "off".
        "led": "clear",
        # Red on black, to keep your eyes dark-adapted, and the backlight
        # (CLOCK_BRIGHTNESS choices) while it shows.
        "night_vision": False,
        "brightness": 100,
        "theme": "dark",
    },
    "iss": {
        # Passes at least this high (iss.MIN_ALTS). Clear and night vision
        # follow Sky tonight's settings.
        "min_alt": 20,
        # "pass": LED amber in the minutes before a pass, green during it. "off".
        "led": "pass",
        "theme": "dark",
    },
    "air": {
        # The pollen display, for the weather display's place. "air": LED
        # green (no or low pollen), amber (moderate), red (high). "off".
        "led": "air",
        "theme": "light",
    },
    "history": {
        # Minutes between events (history.INTERVALS).
        "interval": 2,
        "theme": "light",
    },
    "clock": {
        # "digits" (big gradient digits) or "words" (the time in words,
        # with a line for the time of day and the sun or moon) or "weather"
        # (the time with today's weather).
        "face": "digits",
        # 24 or 12 (with am/pm; digits only).
        "hours": 24,
        "date": True,
        # Backlight % while the clock shows (CLOCK_BRIGHTNESS).
        "brightness": 100,
        "theme": "dark",
    },
    "photo": {
        # "memories": on this day in past years (falls back to favourites),
        # "favorites": any favourite, "album": any photo in album_id.
        "source": "memories",
        "album_id": "",
        # A new photo every this many seconds (the board checks in every
        # 15s, so changes land within 15s of this).
        "interval": 30,
        # The owner's Immich server; the API key is stored encrypted
        # (secretbox), never shown back in full.
        "immich_url": "",
        "immich_key": "",
    },
}

# Before boards had their own settings, the one board's settings lived in
# this file. It's imported once, into the first board that registers.
SETTINGS_FILE = os.getenv("BOARD_SETTINGS_FILE", "/data/settings.json")


def _legacy_mode_file():
    # Before settings.json, only the mode was saved, in mode.json.
    return os.path.join(os.path.dirname(SETTINGS_FILE), "mode.json")


def normalize(saved):
    """Settings from a saved dict: merged over the defaults, unknown or
    wrongly typed keys dropped, old formats migrated, rotation repaired."""
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    if isinstance(saved, dict):
        if saved.get("mode") in MODES:
            settings["mode"] = saved["mode"]
        for section in (k for k in settings if k != "mode"):
            if isinstance(saved.get(section), dict):
                for key, value in saved[section].items():
                    if key in settings[section] and type(value) is type(settings[section][key]):
                        settings[section][key] = value
        _migrate_location(settings["general"], saved)
        _add_new_displays(settings["general"], saved)
        _migrate_tube(settings["tube"], saved.get("tube"))
        _fix_bins(settings["bins"])
        _fix_football(settings["football"])
        _fix_countdown(settings["countdown"])
        _migrate_moments(settings["moments"], saved)
        _fix_moments(settings["moments"])
        if settings["history"]["interval"] not in (1, 2, 5, 15):
            settings["history"]["interval"] = 2
        if settings["headlines"]["section"] not in headlines_mod.SECTIONS:
            settings["headlines"]["section"] = "top"
        if settings["headlines"]["interval"] not in headlines_mod.INTERVALS:
            settings["headlines"]["interval"] = 2
        worldclock_mod.fix(settings["worldclock"])
        presence_mod.fix(settings["presence"])
        ex = settings["exchange"]
        if ex["base"] not in exchange_mod.CURRENCIES:
            ex["base"] = "GBP"
        if ex["quote"] not in exchange_mod.CURRENCIES or ex["quote"] == ex["base"]:
            ex["quote"] = "EUR" if ex["base"] != "EUR" else "GBP"
        _fix_sky(settings["sky"])
        _fix_weather(settings["weather"])
        if settings["iss"]["min_alt"] not in (10, 20, 30, 40):
            settings["iss"]["min_alt"] = 20
        if settings["iss"]["led"] not in ("pass", "off"):
            settings["iss"]["led"] = "pass"
        if settings["invest"]["env"] not in ("live", "demo"):
            settings["invest"]["env"] = "live"
        if settings["invest"]["led"] not in ("today", "off"):
            settings["invest"]["led"] = "today"
        if settings["air"]["led"] not in ("air", "off"):
            settings["air"]["led"] = "air"
        if settings["cycling"]["led"] not in ("jersey", "off"):
            settings["cycling"]["led"] = "jersey"
        if settings["f1"]["standings"] not in ("drivers", "teams"):
            settings["f1"]["standings"] = "drivers"
        settings["general"]["flip"] = settings["general"]["flip"] is True
        settings["general"]["flight_screen"] = settings["general"]["flight_screen"] is not False
        if settings["general"]["rotate_every"] not in ROTATE_EVERY:
            settings["general"]["rotate_every"] = 5
        if settings["clock"]["face"] not in ("digits", "words", "weather"):
            settings["clock"]["face"] = "digits"
        if settings["clock"]["hours"] not in (12, 24):
            settings["clock"]["hours"] = 24
        if settings["clock"]["brightness"] not in CLOCK_BRIGHTNESS:
            settings["clock"]["brightness"] = 100
        for mode in THEMED:
            if settings[mode]["theme"] not in THEMES:
                settings[mode]["theme"] = DEFAULT_SETTINGS[mode]["theme"]
    game_mod.fix(settings["game"], saved)
    _fix_displays(settings)
    return settings


def legacy_settings():
    """The old single-board settings file (or mode.json), or None."""
    for path, wrap in ((SETTINGS_FILE, False), (_legacy_mode_file(), True)):
        try:
            with open(path) as f:
                data = json.load(f)
            return {"mode": data.get("mode")} if wrap else data
        except (OSError, ValueError, AttributeError):
            continue
    return None


def load_settings(board_id):
    with db.connect() as conn:
        row = conn.execute("SELECT settings FROM boards WHERE id = ?", (board_id,)).fetchone()
    if row is None:
        raise KeyError(board_id)
    try:
        saved = json.loads(row["settings"])
    except ValueError:
        saved = None
    return normalize(saved)


def save_settings(board_id, settings):
    with db.connect() as conn:
        conn.execute("UPDATE boards SET settings = ? WHERE id = ?", (json.dumps(settings), board_id))


def _valid_location(loc):
    return (isinstance(loc, dict) and isinstance(loc.get("name"), str) and loc["name"]
            and all(isinstance(loc.get(k), (int, float)) and not isinstance(loc.get(k), bool) for k in ("lat", "lon"))
            and -90 <= loc["lat"] <= 90 and -180 <= loc["lon"] <= 180)


# Settings saved before known_displays was added knew every display but these.
_BEFORE_KNOWN = ("iss",)


def _add_new_displays(general, saved):
    """A display added since the settings were saved joins the BOOT
    rotation (unticking it afterwards sticks)."""
    known = (saved.get("general") or {}).get("known_displays")
    if not isinstance(known, list):
        known = [m for m in MODES if m not in _BEFORE_KNOWN]
    new = [m for m in MODES if m not in known and m not in _NOT_AUTO]
    general["displays"] = general["displays"] + [m for m in new if m not in general["displays"]]
    general["known_displays"] = list(MODES)


def _migrate_location(general, saved):
    """The board's place moved from weather["location"] to
    general["location"]; keep a valid one, else the default."""
    if _valid_location((saved.get("general") or {}).get("location") if isinstance(saved.get("general"), dict) else None):
        loc = saved["general"]["location"]
    elif isinstance(saved.get("weather"), dict) and _valid_location(saved["weather"].get("location")):
        loc = saved["weather"]["location"]
    else:
        loc = DEFAULT_SETTINGS["general"]["location"]
    general["location"] = {"name": loc["name"], "region": str(loc.get("region", "")),
                           "country": str(loc.get("country", "")), "lat": loc["lat"], "lon": loc["lon"]}


def _fix_weather(cfg):
    if not _valid_location(cfg["second"]):
        cfg["second"] = {}
    else:
        loc = cfg["second"]
        cfg["second"] = {"name": loc["name"], "region": str(loc.get("region", "")),
                         "country": str(loc.get("country", "")), "lat": loc["lat"], "lon": loc["lon"]}
    if cfg["showing"] not in ("home", "second") or not cfg["second"]:
        cfg["showing"] = "home"


def _fix_sky(cfg):
    from .sky import CLEAR_BELOW, DIRECTIONS, KINDS, MIN_ALTS, UNTIL
    cfg["view"] = [d for d in DIRECTIONS if d in cfg["view"]]
    cfg["targets"] = [k for k in KINDS if k in cfg["targets"]]
    if cfg["min_alt"] not in MIN_ALTS:
        cfg["min_alt"] = 20
    if cfg["until"] not in UNTIL:
        cfg["until"] = "dawn"
    if cfg["clear_below"] not in CLEAR_BELOW:
        cfg["clear_below"] = 30
    if cfg["led"] not in ("clear", "off"):
        cfg["led"] = "clear"
    if cfg["brightness"] not in CLOCK_BRIGHTNESS:
        cfg["brightness"] = 100


def _fix_countdown(cfg):
    from .countdown import valid_event
    cfg["events"] = [e for e in cfg["events"] if valid_event(e)]
    if cfg["led"] not in ("today", "off"):
        cfg["led"] = "today"


def _fix_football(cfg):
    from .football import MAX_TEAMS, valid_team
    cfg["teams"] = [t for t in cfg["teams"] if valid_team(t)][:MAX_TEAMS]
    if cfg["led"] not in ("result", "off"):
        cfg["led"] = "result"


def _valid_time(t):
    try:
        h, m = t.split(":")
        return len(h) == 2 and len(m) == 2 and 0 <= int(h) < 24 and 0 <= int(m) < 60
    except (AttributeError, ValueError):
        return False


def _valid_window(w):
    return (isinstance(w, dict) and _valid_time(w.get("start")) and _valid_time(w.get("end"))
            and w["start"] != w["end"] and isinstance(w.get("days"), list) and w["days"]
            and all(isinstance(d, int) and 0 <= d <= 6 for d in w["days"]))


def _migrate_moments(cfg, saved):
    """Bin day's own reminder times (bins.windows, before moments) become
    Bin day moments that turn the screen on."""
    if not isinstance(saved, dict) or "moments" in saved or not isinstance(saved.get("bins"), dict):
        return
    old = saved["bins"].get("windows")
    if isinstance(old, list):
        cfg["times"] = [{"display": "bins", "start": w["start"], "end": w["end"], "days": w["days"], "wake": True}
                        for w in old if _valid_window(w)]


KICK_OFF_BEFORE = (0, 5, 10, 15, 30)


def _fix_moments(cfg):
    if cfg["kick_off_before"] not in KICK_OFF_BEFORE:
        cfg["kick_off_before"] = 0
    cfg["times"] = [t for t in cfg["times"] if _valid_window(t) and t.get("display") in MODES
                    and isinstance(t.get("wake"), bool)]


def _fix_bins(cfg):
    """Drop malformed collections."""
    from .bins import valid_collection  # bins imports schedule, which imports this module
    cfg["collections"] = [c for c in cfg["collections"] if isinstance(c, dict) and valid_collection(c)][:4]
    if cfg["led"] not in ("colour", "off"):
        cfg["led"] = "colour"


def full_order(order):
    """`order` with every display in it once: unknown names dropped, and a
    display it doesn't have (a new one) after its neighbour in MODES."""
    full = list(dict.fromkeys(m for m in order if isinstance(m, str) and m in MODES))
    before = None
    for mode in MODES:
        if mode not in full:
            full.insert(full.index(before) + 1 if before else 0, mode)
        before = mode
    return full


def _fix_displays(settings):
    """Keep the rotation list valid (known displays, in the board's order,
    at least one) and the display showing inside it."""
    general = settings["general"]
    general["order"] = full_order(general["order"])
    chosen = [m for m in general["order"] if m in general["displays"]] or list(general["order"])
    general["displays"] = chosen
    if settings["mode"] not in chosen:
        settings["mode"] = chosen[0]


def _migrate_tube(tube, saved):
    """Keep tube settings valid: always 3 known lines, a valid layout and
    LED slot. Older settings had 1-3 lines and an LED line by name."""
    lines = [l for l in tube["lines"] if l in LINES][:MAX_TUBE_LINES]
    for fallback in DEFAULT_SETTINGS["tube"]["lines"] + list(LINES):
        if len(lines) == MAX_TUBE_LINES:
            break
        if fallback not in lines:
            lines.append(fallback)
    tube["lines"] = lines
    if tube["layout"] not in TUBE_LAYOUTS:
        tube["layout"] = 3
    if isinstance(saved, dict) and "led_slot" not in saved and saved.get("led_line") in lines:
        tube["led_slot"] = lines.index(saved["led_line"])
    if not 0 <= tube["led_slot"] < MAX_TUBE_LINES:
        tube["led_slot"] = 0
