"""Parsing and validating the settings form."""

import copy
import re
from collections import namedtuple
from datetime import datetime

import requests

from .bus import stop_exists
from . import bins as bins_mod
from . import countdown, exchange, football, headlines, history, presence, rail, worldclock
from . import photo as photo_mod, secretbox
from .photo import PHOTO_INTERVALS, PHOTO_SOURCES
from .settings import CLOCK_BRIGHTNESS, KICK_OFF_BEFORE, ROTATE_EVERY, LINES, MAX_TUBE_LINES, MAX_WINDOWS, MODES, THEMED, THEMES, TUBE_LAYOUTS, full_order
from .game import GAMES
from .weather import describe_location, geocode


# What a form part may need besides the form and the new settings: the
# settings before (to see what changed), whether private Immich addresses
# are allowed, and whether the person is the owner.
Context = namedtuple("Context", "current allow_private owner")


def _parse_form(form, current, allow_private=False, owner=True):
    """Settings from a submitted form, plus a list of problems. Each part
    of the page has its own function below, run in this order (so the
    problems are listed in page order). Only the owner can change the
    Trading 212 and Garmin keys."""
    s = copy.deepcopy(current)
    errors = []
    ctx = Context(current, allow_private, owner)
    for part in _PARTS:
        part(form, s, errors, ctx)
    return s, errors


def _displays(form, s, errors, ctx):
    """The display showing, the order, and the rotation."""
    mode = form.get("mode", s["mode"])
    if mode in MODES:
        s["mode"] = mode
    else:
        errors.append("Pick a display.")
    if "display_order" in form:  # every display, as dragged on the page
        s["general"]["order"] = full_order(form.getlist("display_order"))
        s["general"]["displays"] = [m for m in s["general"]["order"] if m in s["general"]["displays"]]
    if "displays_shown" in form:  # the rotation tick boxes were on the page
        chosen = [m for m in s["general"]["order"] if m in form.getlist("displays")]
        if not chosen:
            errors.append("Tick at least one display for the rotation.")
        else:
            s["general"]["displays"] = chosen
            if s["mode"] not in chosen:
                errors.append(f"The display showing ({MODES[s['mode']]['name']}) must be ticked for the rotation.")


def _bus(form, s, errors, ctx):
    """Bus: the stop (checked with TfL when it changes), LED route and
    limits."""
    bus = s["bus"]
    stop_id = form.get("stop_id", bus["stop_id"]).strip().upper()
    if not stop_id:
        if s["mode"] == "bus":
            errors.append("Enter a bus stop ID.")
    elif stop_id != ctx.current["bus"]["stop_id"]:
        exists = stop_exists(stop_id)
        if exists is False:
            errors.append(f"TfL doesn't know a stop with ID {stop_id}.")
    bus["stop_id"] = stop_id
    bus["led_route"] = form.get("led_route", bus["led_route"]).strip().upper()

    for key, label, lo, hi in (
        ("red_within", "Red", 0, 60),
        ("amber_within", "Amber", 0, 60),
        ("results", "Number of buses", 1, 5),
    ):
        raw = form.get(key, str(bus[key])).strip()
        try:
            value = int(raw)
            if not lo <= value <= hi:
                raise ValueError
            bus[key] = value
        except ValueError:
            errors.append(f"{label} must be a whole number from {lo} to {hi}.")
    if bus["amber_within"] < bus["red_within"]:
        errors.append("Amber should be at least as many minutes as red.")


def _tube(form, s, errors, ctx):
    """Tube: 1 or 3 lines and the one the LED follows."""
    tube = s["tube"]
    try:
        layout = int(form.get("tube_layout", tube["layout"]))
    except ValueError:
        layout = 0
    if layout in TUBE_LAYOUTS:
        tube["layout"] = layout
    else:
        errors.append("Pick 1 or 3 tube lines.")
    # All three pickers are always submitted (two are just hidden with 1
    # line), so switching back to 3 keeps your choices.
    lines = [form.get(f"line{i}", tube["lines"][i]).strip() for i in range(MAX_TUBE_LINES)]
    if any(l not in LINES for l in lines):
        errors.append("Pick a tube line for every slot.")
    elif tube["layout"] == 3 and len(set(lines)) < MAX_TUBE_LINES:
        errors.append("Pick three different tube lines.")
    else:
        tube["lines"] = lines
    try:
        slot = int(form.get("led_slot", tube["led_slot"]))
        if not 0 <= slot < MAX_TUBE_LINES:
            raise ValueError
        tube["led_slot"] = slot
    except ValueError:
        errors.append("Pick which line the LED follows.")


def _themes(form, s, errors, ctx):
    """Each display's dark or light screen."""
    for mode in THEMED:
        theme = form.get(f"{mode}_theme", s[mode]["theme"])
        if theme in THEMES:
            s[mode]["theme"] = theme


def _bins(form, s, errors, ctx):
    """Bin day: the collections and the LED."""
    bins = s["bins"]
    if "bins_shown" in form:
        collections = []
        for i in range(bins_mod.MAX_BINS):
            name = " ".join(form.get(f"bin{i}_name", "").split())[:24]
            if not name:
                continue
            c = {"name": name, "colour": form.get(f"bin{i}_colour", ""), "next": form.get(f"bin{i}_next", "").strip()}
            try:
                c["every"] = int(form.get(f"bin{i}_every", "1"))
            except ValueError:
                c["every"] = 0
            if bins_mod.valid_collection(c):
                collections.append(c)
            else:
                errors.append(f"{name}: pick a colour, how often, and the date of a collection.")
        bins["collections"] = collections
    led = form.get("bins_led", bins["led"])
    if led in ("colour", "off"):
        bins["led"] = led


def _train(form, s, errors, ctx):
    """Trains: the station and calling-at station (checked with National
    Rail), platform and LED."""
    train = s["train"]
    for key, label in (("crs", "station"), ("to_crs", "calling-at station")):
        name_key = "station" if key == "crs" else "to_station"
        if f"train_{key}" not in form:
            continue
        crs = form.get(f"train_{key}", "").strip().upper()
        if crs == train[key] or not crs:
            if not crs:
                train[key], train[name_key] = "", ""
            continue
        info = rail.station_info(crs)
        if info is None:
            errors.append(f"National Rail doesn't know a station with code {crs}.")
        elif info is False:
            errors.append(f"Couldn't check the {label} with National Rail right now; try again.")
        else:
            train[key], train[name_key] = info["crs"], info["name"]
    if train["to_crs"] and train["to_crs"] == train["crs"]:
        errors.append("The calling-at station should be different from the station.")
    platform = form.get("train_platform", train["platform"]).strip()
    if len(platform) > 4 or not all(c.isalnum() for c in platform):
        errors.append("A platform is a short number or letter, like 3 or 10A.")
    else:
        train["platform"] = platform.upper()
    if "train_platform" in form:
        train["whole_station"] = bool(train["platform"]) and form.get("train_whole_station") == "1"
    led = form.get("train_led", train["led"])
    if led in ("next", "off"):
        train["led"] = led
    if s["mode"] == "train" and not train["crs"]:
        errors.append("Choose a station for the train display.")


def _football(form, s, errors, ctx):
    """Football: the teams (checked with ESPN) and the LED."""
    fb = s["football"]
    if "football_shown" in form:
        known = {t["id"]: t for t in fb["teams"]}
        teams = []
        for i in range(football.MAX_TEAMS):
            tid = form.get(f"team{i}", "").strip()
            if not tid or tid in (t["id"] for t in teams):
                continue
            info = known.get(tid) or football.team_info(tid)
            if info is None:
                errors.append("That team couldn't be found; search for it again.")
            elif info is False:
                errors.append("Couldn't check the team with ESPN right now; try again.")
            else:
                teams.append(info)
        fb["teams"] = teams
    led = form.get("football_led", fb["led"])
    if led in ("result", "off"):
        fb["led"] = led
    if s["mode"] == "football" and not fb["teams"]:
        errors.append("Choose a team for the football display.")


def _countdown(form, s, errors, ctx):
    """Countdown: the events and the LED."""
    cd = s["countdown"]
    if "countdown_shown" in form:
        events = []
        rows = sorted({int(m.group(1)) for k in form for m in [re.fullmatch(r"cd(\d{1,4})_(?:name|date)", k)] if m})
        for i in rows:  # as many as were added on the page
            name = " ".join(form.get(f"cd{i}_name", "").split())[:countdown.MAX_NAME]
            when = form.get(f"cd{i}_date", "").strip()
            if not name and not when:
                continue
            e = {"name": name, "date": when, "yearly": form.get(f"cd{i}_yearly") == "1"}
            if countdown.valid_event(e):
                events.append(e)
            else:
                errors.append(f"{name or 'Countdown ' + str(i + 1)}: needs a name and a date.")
        cd["events"] = events
    led = form.get("countdown_led", cd["led"])
    if led in ("today", "off"):
        cd["led"] = led
    if s["mode"] == "countdown" and "countdown_shown" in form and not cd["events"]:
        errors.append("Add an event for the countdown display.")


def _history(form, s, errors, ctx):
    """History: how often the event changes."""
    interval = form.get("history_interval", "")
    if interval.isdigit() and int(interval) in history.INTERVALS:
        s["history"]["interval"] = int(interval)


def _headlines(form, s, errors, ctx):
    """Headlines: the BBC News section and how often it changes."""
    if form.get("headlines_section") in headlines.SECTIONS:
        s["headlines"]["section"] = form["headlines_section"]
    interval = form.get("headlines_interval", "")
    if interval.isdigit() and int(interval) in headlines.INTERVALS:
        s["headlines"]["interval"] = int(interval)


def _presence(form, s, errors, ctx):
    """Phone nearby: the mode, how close and how long away."""
    if "presence_mode" not in form:
        return
    p = s["presence"]
    if form["presence_mode"] in presence.MODES:
        p["mode"] = form["presence_mode"]
    if form.get("presence_close") in presence.CLOSE:
        p["close"] = form["presence_close"]
    away = form.get("presence_away", "")
    if away.isdigit() and int(away) in presence.AWAY:
        p["away"] = int(away)


def _worldclock(form, s, errors, ctx):
    """World clocks: up to four cities and 24 or 12-hour."""
    if "worldclock_city_1" not in form:
        return
    cities = []
    for i in range(1, worldclock.MAX_CITIES + 1):
        c = form.get(f"worldclock_city_{i}", "")
        if c in worldclock.CITIES and c not in cities:
            cities.append(c)
    if cities:
        s["worldclock"]["cities"] = cities
    else:
        errors.append("Pick at least one city for the world clocks")
    hours = form.get("worldclock_hours", "")
    if hours.isdigit() and int(hours) in worldclock.HOURS:
        s["worldclock"]["hours"] = int(hours)


def _exchange(form, s, errors, ctx):
    """Exchange rate: the two currencies."""
    base, quote = form.get("exchange_base"), form.get("exchange_quote")
    if base not in exchange.CURRENCIES or quote not in exchange.CURRENCIES:
        return
    if base == quote:
        errors.append("Pick two different currencies for the exchange rate")
        return
    s["exchange"]["base"], s["exchange"]["quote"] = base, quote


def _games(form, s, errors, ctx):
    """Games tab: the games ticked, the screen and resetting bests."""
    if "games_shown" in form:  # the Games tab was on the page
        chosen = [gid for gid in GAMES if gid in form.getlist("games")]
        if chosen:
            s["game"]["enabled"] = chosen
        else:
            errors.append("Tick at least one game.")
        if form.get("game_theme") in THEMES:
            s["game"]["theme"] = form["game_theme"]
        for gid in GAMES:
            if form.get(f"game_reset_{gid}"):
                s["game"]["scores"][gid] = {"best": -1, "extra": 0}
                s["game"]["history"][gid] = []


def _cycling(form, s, errors, ctx):
    """Cycling: the LED."""
    if form.get("cycling_led") in ("jersey", "off"):
        s["cycling"]["led"] = form["cycling_led"]


def _f1(form, s, errors, ctx):
    """Formula 1: drivers' or teams' standings."""
    if form.get("f1_standings") in ("drivers", "teams"):
        s["f1"]["standings"] = form["f1_standings"]


def _clock(form, s, errors, ctx):
    """Clock: the face, 12 or 24 hours, brightness and the date."""
    clk = s["clock"]
    hours, level = form.get("clock_hours", ""), form.get("clock_brightness", "")
    if form.get("clock_face") in ("digits", "words", "weather"):
        clk["face"] = form["clock_face"]
    if hours in ("12", "24"):
        clk["hours"] = int(hours)
    if level.isdigit() and int(level) in CLOCK_BRIGHTNESS:
        clk["brightness"] = int(level)
    if "clock_shown" in form:
        clk["date"] = form.get("clock_date") == "1"


def _weather(form, s, errors, ctx):
    """The board's location (General), the second place, and weather's
    limits and LED."""
    weather = s["weather"]
    place = form.get("location", "").strip()
    if place and place.lower() != describe_location(s["general"]["location"]).lower():
        try:
            found = geocode(place)
        except requests.RequestException:
            found = False
            errors.append("Couldn't look up the board's location right now; try again.")
        if found is None:
            errors.append(f"Couldn't find a place called {place}.")
        elif found:
            s["general"]["location"] = found
    if "weather_second" in form:
        second = form.get("weather_second", "").strip()
        if not second:
            weather["second"], weather["showing"] = {}, "home"
        elif second.lower() != describe_location(weather["second"]).lower():
            try:
                found = geocode(second)
            except requests.RequestException:
                found = False
                errors.append("Couldn't look up the second place right now; try again.")
            if found is None:
                errors.append(f"Couldn't find a place called {second}.")
            elif found:
                weather["second"] = found
    for key, label, lo, hi in (
        ("switch_hour", "The hour to switch to tomorrow", 0, 23),
        ("rain_threshold", "Umbrella rain chance", 0, 100),
    ):
        raw = form.get(key, str(weather[key])).strip()
        try:
            value = int(raw)
            if not lo <= value <= hi:
                raise ValueError
            weather[key] = value
        except ValueError:
            errors.append(f"{label} must be a whole number from {lo} to {hi}.")
    led = form.get("weather_led", weather["led"])
    if led in ("rain", "off"):
        weather["led"] = led


def _sky(form, s, errors, ctx):
    """Sky tonight."""
    if "sky_shown" in form:
        from .sky import CLEAR_BELOW, DIRECTIONS, KINDS, MIN_ALTS, UNTIL
        k = s["sky"]
        k["view"] = [d for d in DIRECTIONS if d in form.getlist("sky_view")]
        k["targets"] = [t for t in KINDS if t in form.getlist("sky_targets")]
        k["overhead"] = form.get("sky_overhead") == "1"
        k["night_vision"] = form.get("sky_night_vision") == "1"
        for key, choices in (("min_alt", MIN_ALTS), ("clear_below", CLEAR_BELOW), ("brightness", CLOCK_BRIGHTNESS)):
            raw = form.get(f"sky_{key}", "")
            if raw.isdigit() and int(raw) in choices:
                k[key] = int(raw)
        if form.get("sky_until") in UNTIL:
            k["until"] = form["sky_until"]
        if form.get("sky_led") in ("clear", "off"):
            k["led"] = form["sky_led"]


def _iss(form, s, errors, ctx):
    """ISS passes: the lowest pass and the LED."""
    if form.get("iss_min_alt", "").isdigit() and int(form["iss_min_alt"]) in (10, 20, 30, 40):
        s["iss"]["min_alt"] = int(form["iss_min_alt"])
    if form.get("iss_led") in ("pass", "off"):
        s["iss"]["led"] = form["iss_led"]


def _air(form, s, errors, ctx):
    """Pollen and air: the LED."""
    if form.get("air_led") in ("air", "off"):
        s["air"]["led"] = form["air_led"]


def _photo(form, s, errors, ctx):
    """Photos: the source, album and interval."""
    photo = s["photo"]
    source = form.get("photo_source", photo["source"])
    if source in PHOTO_SOURCES:
        photo["source"] = source
    else:
        errors.append("Pick where photos come from.")
    photo["album_id"] = form.get("photo_album", photo["album_id"]).strip()
    if photo["source"] == "album" and not photo["album_id"]:
        errors.append("Pick an album for the photos.")
    try:
        value = int(form.get("photo_interval", photo["interval"]))
        if value not in PHOTO_INTERVALS:
            raise ValueError
        photo["interval"] = value
    except ValueError:
        errors.append("Pick how often the photo changes.")


def _immich(form, s, errors, ctx):
    """Immich: the address, and the API key (blank keeps the stored
    one)."""
    photo = s["photo"]
    if "immich_url" in form:
        url = form.get("immich_url", "").strip().rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            errors.append("The Immich address should start with http:// or https://.")
        elif (url and url != ctx.current["photo"]["immich_url"] and not ctx.allow_private
              and photo_mod.private_address(url)):
            # The server would be reaching into its own network for whoever asked.
            errors.append("Use your Immich server's internet address: this server can't reach "
                          "addresses on a private network.")
        else:
            photo["immich_url"] = url
        new_key = form.get("immich_key", "").strip()
        if new_key:
            photo["immich_key"] = secretbox.encrypt(new_key)
        if not url:
            photo["immich_key"] = ""
        changed = (photo["immich_url"] != ctx.current["photo"]["immich_url"] or bool(new_key))
        if changed and photo_mod.immich_ready(photo) and photo_mod.immich_albums(photo) is None:
            errors.append("Couldn't connect to Immich with that address and API key.")


def _invest(form, s, errors, ctx):
    """Trading 212 (owner only): key and secret (blank keeps the stored
    ones), live or demo, amounts hidden, the LED."""
    if ctx.owner and "invest_shown" in form:
        from . import invest as invest_mod
        inv = s["invest"]
        if form.get("invest_env") in ("live", "demo"):
            inv["env"] = form["invest_env"]
        inv["hide"] = form.get("invest_hide") == "1"
        if form.get("invest_led") in ("today", "off"):
            inv["led"] = form["invest_led"]
        new_key, new_secret = form.get("invest_key", "").strip(), form.get("invest_secret", "").strip()
        if form.get("invest_remove") == "1":
            inv["key"] = inv["secret"] = ""
        elif new_key or new_secret:
            if not new_key and not inv["key"]:
                errors.append("Add the Trading 212 API key too, not just its secret.")
            elif len(new_key) > 200 or len(new_secret) > 200:
                errors.append("That doesn't look like a Trading 212 API key.")
            else:
                # A new key without a secret is an older, key-only one.
                if new_key:
                    inv["key"], inv["secret"] = secretbox.encrypt(new_key), ""
                if new_secret:
                    inv["secret"] = secretbox.encrypt(new_secret)
        if invest_mod.ready(inv) and (new_key or new_secret or inv["env"] != ctx.current["invest"]["env"]):
            problem = invest_mod.check(inv)
            if problem:
                errors.append(f"Trading 212: {problem}.")


def _running(form, s, errors, ctx):
    """Garmin Connect (owner only): the personal API key (blank keeps
    it)."""
    if ctx.owner and "running_shown" in form:
        from . import garmin as garmin_mod
        run = s["running"]
        new_key = form.get("running_key", "").strip()
        if form.get("running_remove") == "1":
            run["key"] = ""
        elif new_key:
            if len(new_key) > 4000 or any(c.isspace() for c in new_key):
                errors.append("That doesn't look like a Garmin personal API key.")
            else:
                run["key"] = secretbox.encrypt(new_key)
                problem = garmin_mod.check(run)
                if problem:
                    errors.append(f"Garmin: {problem}.")


def _moments(form, s, errors, ctx):
    """Moments."""
    mom = s["moments"]
    if "moments_shown" in form:
        rows = sorted({int(m.group(1)) for k in form for m in [re.fullmatch(r"mt(\d{1,4})_(?:start|end)", k)] if m})
        times = []
        for n, i in enumerate(rows):
            display = form.get(f"mt{i}_display", "")
            found = _parse_windows(form, f"mt{i}_", 1, f"Moment {n + 1} ({MODES.get(display, {}).get('name', '?')})", errors,
                                   index=False)
            if found and display in MODES:
                times.append({"display": display, **found[0], "wake": form.get(f"mt{i}_wake") == "1"})
        mom["times"] = times
        for key in ("match_day", "kick_off", "kick_off_wake", "event_day", "f1_race", "iss_pass", "iss_night"):
            mom[key] = form.get(f"moment_{key}") == "1"
        before = form.get("moment_kick_off_before", "0")
        if before.isdigit() and int(before) in KICK_OFF_BEFORE:
            mom["kick_off_before"] = int(before)


def _general(form, s, errors, ctx):
    """General: when the screen is on, the wake time, auto-rotate, the
    offline email."""
    general = s["general"]
    screen = form.get("screen", general["screen"])
    if screen in ("always", "schedule"):
        general["screen"] = screen
    else:
        errors.append("Pick when the screen is on.")
    if "win0_start" in form:  # the schedule fields were on the page
        general["windows"] = _parse_windows(form, "win", MAX_WINDOWS, "Time window", errors)
    if general["screen"] == "schedule" and not general["windows"]:
        errors.append("Add at least one time window, or choose Always on.")
    raw = form.get("wake_minutes", str(general["wake_minutes"])).strip()
    try:
        value = int(raw)
        if not 1 <= value <= 60:
            raise ValueError
        general["wake_minutes"] = value
    except ValueError:
        errors.append("Button wake time must be a whole number of minutes from 1 to 60.")
    if form.get("flip") in ("0", "1"):
        general["flip"] = form["flip"] == "1"
    rotate = form.get("rotate", "")
    if rotate == "0":
        general["rotate"] = False
    elif rotate.isdigit() and int(rotate) in ROTATE_EVERY:
        general.update(rotate=True, rotate_every=int(rotate))
    if "offline_email_shown" in form:  # the owner's checkbox was on the page
        general["offline_email"] = form.get("offline_email") == "on"


_PARTS = (_displays, _bus, _tube, _themes, _bins, _train, _football, _countdown, _history, _headlines, _worldclock, _exchange, _games, _cycling, _f1, _clock, _weather, _sky, _iss, _air, _photo, _immich, _invest, _running, _moments, _presence, _general)


def _parse_windows(form, prefix, count, title, errors, index=True):
    """Time windows from fields <prefix><i>_start / _end / _days (without
    <i> when index is False: one window)."""
    windows = []
    for i in range(count):
        p = f"{prefix}{i}" if index else prefix.rstrip("_")
        start = form.get(f"{p}_start", "").strip()
        end = form.get(f"{p}_end", "").strip()
        days = sorted({int(d) for d in form.getlist(f"{p}_days") if d.isdigit() and 0 <= int(d) <= 6})
        if not start and not end:
            continue
        label = f"{title} {i + 1}" if count > 1 else title
        try:
            datetime.strptime(start, "%H:%M")
            datetime.strptime(end, "%H:%M")
        except ValueError:
            errors.append(f"{label} needs a start and end time.")
            continue
        if start == end:
            errors.append(f"{label} starts and ends at the same time.")
        elif not days:
            errors.append(f"{label} needs at least one day.")
        else:
            windows.append({"start": start, "end": end, "days": days})
    return windows
