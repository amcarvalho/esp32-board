"""The Flask app: the owners' site (sign-in, boards, each board's settings
page) and the API the boards use."""

import copy
import functools
import hashlib
import hmac
import json
import os
import re
import threading
import time
from datetime import timedelta
from pathlib import Path

import requests
from flask import Flask, Response, abort, g, jsonify, redirect, render_template, request, send_file, url_for

from . import accounts, air, bins, clock, exchange, flight, garmin, headlines, invest, presence, iss, sky, boards, clockface, countdown, cycling, f1, game, firmware, football, history, limits, moments, mailer, notes, photo, preview, rail, riddle, rotation, secretbox, worldclock
from . import health as board_health
from .bus import bus_led, get_next_buses, get_stop, get_stop_name, stops_near
from .forms import _parse_form
from .photo import PHOTO_INTERVALS, PHOTO_SOURCES, ImmichError, get_photo, immich_albums, next_photo
from .preview import SCREEN_H, SCREEN_W, preview_status_body, rgb565_to_png
from .preview import state as preview_state
from .schedule import schedule_on, screen_summary
from .settings import CLOCK_BRIGHTNESS, DAY_NAMES, ROTATE_EVERY, KICK_OFF_BEFORE, LINES, MAX_TUBE_LINES, MAX_WINDOWS, MODES, THEMED, load_settings, normalize, save_settings
from .tube import get_tube_status, tube_led
from . import weather
from .weather import describe_location, geocode, get_weather, weather_led

# templates/ and static/ sit at the repository root, next to this package.
ROOT = Path(__file__).resolve().parent.parent

app = Flask(__name__, template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))

SESSION_COOKIE = "session"


def public_base():
    """Where people reach this site from their phones (for the pairing QR
    code): PUBLIC_BASE_URL if set, else the address this request came to."""
    return (os.getenv("PUBLIC_BASE_URL") or request.host_url).rstrip("/")


def email_configured():
    return mailer.configured()


def client_ip():
    """The visitor's address: Cloudflare's header behind the tunnel."""
    return request.headers.get("CF-Connecting-IP") or request.remote_addr or ""


# ================= PEOPLE =================
# Nothing bigger than a firmware image (3.2 MB) is ever sent here.
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024

# Public endpoints, per visitor: (limit, window in seconds).
PAIR_WRONG = (10, 15 * 60)     # wrong pairing codes
REGISTER_NEW = (10, 60 * 60)   # new board IDs (a household registers one or two)


@app.after_request
def security_headers(resp):
    """No framing (the pages have buttons that remove boards), no MIME
    sniffing, and no sign-in link in the Referer."""
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    return resp


def current_user():
    if "user_id" not in g:
        g.user_id = accounts.user_for_session(request.cookies.get(SESSION_COOKIE))
    return g.user_id


def is_admin():
    """Signed in with one of the emails in ADMIN_EMAILS (comma-separated)."""
    uid = current_user()
    admins = {e.strip().lower() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()}
    return bool(uid) and accounts.email_of(uid) in admins


@app.context_processor
def template_globals():
    uid = current_user()
    return {"user_email": accounts.email_of(uid) if uid else None, "is_admin": is_admin(), "css_version": CSS_VERSION}


def _file_version(path):
    """A short fingerprint of a static file, for its URL (?v=...): browsers
    and Cloudflare may keep static files for hours, but a changed file
    gets a new URL, so a new release's styles show straight away."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:10]
    except OSError:
        return "0"


CSS_VERSION = _file_version(ROOT / "static" / "site.css")


def signed_in(view):
    """Pages for signed-in people; others go to sign-in and come back."""
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if not current_user():
            return redirect(url_for("signin", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapper


def board_for_person(board_id, owner_only=False):
    """The board, if the signed-in person may open it (404 otherwise, so
    other people's board IDs aren't confirmed)."""
    role = boards.role(board_id, current_user())
    if not role or (owner_only and role != "owner"):
        abort(404)
    return role


@app.route("/signin", methods=["GET", "POST"])
def signin():
    next_url = accounts.safe_next(request.values.get("next", "/"))
    if request.method == "POST":
        email = accounts.clean_email(request.form.get("email"))
        if not email:
            return render_template("signin.html", next_url=next_url, email=request.form.get("email"),
                                   error="That doesn't look like an email address."), 400
        if not mailer.allow(email, client_ip()):
            return render_template("signin.html", next_url=next_url, email=email,
                                   error="Too many sign-in links asked for. Try again in a few minutes."), 429
        token = accounts.make_login_token(email, next_url)
        link = f"{public_base()}/auth/{token}"
        if not email_configured():
            print(f"Sign-in link for {email}: {link}", flush=True)  # no email set up: the log
        elif not mailer.send_sign_in(email, link):
            return render_template("signin.html", next_url=next_url, email=email,
                                   error="Couldn't send the email just now. Try again in a minute."), 502
        return render_template("check_email.html", email=email, email_configured=email_configured())
    if current_user():
        return redirect(next_url)
    return render_template("signin.html", next_url=next_url, email=None, error=None)


@app.route("/auth/<token>")
def auth(token):
    used = accounts.use_login_token(token)
    if not used:
        return render_template("message.html", heading="That link has expired",
                               text="Sign-in links work once, for 15 minutes. Ask for a new one.",
                               link="/signin", link_text="Sign in"), 400
    user_id, next_url = used
    resp = redirect(next_url)
    secure = request.headers.get("X-Forwarded-Proto", request.scheme) == "https"
    resp.set_cookie(SESSION_COOKIE, accounts.start_session(user_id), max_age=accounts.SESSION_SECONDS,
                    httponly=True, secure=secure, samesite="Lax")
    return resp


@app.route("/signout", methods=["POST"])
def signout():
    accounts.end_session(request.cookies.get(SESSION_COOKIE))
    resp = redirect(url_for("signin"))
    resp.delete_cookie(SESSION_COOKIE)
    return resp


def _ago(ts):
    """"12s ago", "5 min ago", "3 h ago", "2 Dec 14:05", or "never"."""
    if not ts:
        return "never"
    ago = int(time.time() - ts)
    if ago < 60:
        return f"{ago}s ago"
    if ago < 3600:
        return f"{ago // 60} min ago"
    if ago < 86400:
        return f"{ago // 3600} h ago"
    return time.strftime("%-d %b %H:%M", time.localtime(ts))


def _seen_text(ts, via):
    if not ts:
        return "never checked in"
    ago = int(time.time() - ts)
    where = {"home": ", home network", "public": ", internet"}.get(via, "")
    if ago < 60:
        return f"checked in {ago}s ago{where}"
    if ago < 3600:
        return f"checked in {ago // 60} min ago{where}"
    return f"last seen {time.strftime('%d %b %H:%M', time.localtime(ts))}"


@app.route("/")
def home():
    if not current_user():
        return render_template("signin.html", next_url="/", email=None, error=None)
    rows = []
    for b in boards.for_user(current_user()):
        mode = load_settings(b["id"])["mode"]
        rows.append({
            "id": b["id"], "role": b["role"],
            "label": b["name"] or f"Board {boards.format_id(b['id'])}",
            "icon": MODES[mode]["icon"], "display": MODES[mode]["name"],
            "seen": _seen_text(b["last_seen_at"], b["last_via"]),
        })
    return render_template("boards.html", boards=rows)


@app.route("/pair", methods=["GET", "POST"])
@signed_in
def pair():
    code = boards.clean_code(request.values.get("code"))
    wrong_key = f"pair:{client_ip()}"
    if code and limits.blocked(wrong_key, *PAIR_WRONG):
        return render_template("pair.html", code="", board_label=None,
                               error="Too many wrong codes. Try again in a few minutes."), 429
    if request.method == "POST":
        board_id = boards.claim(code, current_user())
        if not board_id:
            limits.note(wrong_key)
            return render_template("pair.html", code=boards.format_code(code) if code else "", board_label=None,
                                   error="That code didn't work: it may have expired. Check the board's screen for the current one."), 400
        return redirect(url_for("welcome", board_id=board_id))
    board_label, error = None, None
    if code:
        board_id = boards.board_for_code(code)
        if board_id:
            board_label = f"Board {boards.format_id(board_id)}"
        else:
            limits.note(wrong_key)
            error = "That code didn't work: it may have expired. Check the board's screen for the current one."
    return render_template("pair.html", code=boards.format_code(code) if len(code) == 8 else code,
                           board_label=board_label, error=error)


# ================= ADMIN =================

@app.route("/admin")
@signed_in
def admin():
    """Every board, its owner, firmware and last check-in; firmware releases."""
    if not is_admin():
        abort(404)
    clean_up_stale_boards()
    rows = []
    now = time.time()
    for b in boards.every_board():
        seen = b["last_seen_at"]
        mode = json.loads(b["settings"]).get("mode", "?")
        rows.append({
            "status": ("resetting" if b["reset_requested"] else "never" if not seen
                       else "online" if now - seen < 120 else "offline"),
            "display": MODES[mode]["icon"] + " " + MODES[mode]["name"] if mode in MODES else mode,
            "details": board_health.details(b["health"]),
            "last": _ago(seen),
            "via": {"home": "home network", "public": "internet"}.get(b["last_via"], ""),
            "id": b["id"], "code": boards.format_id(b["id"]), "name": b["name"],
            "owner": b["owner"], "people": b["people"],
            "mode": json.loads(b["settings"]).get("mode", "?"),
            "firmware": b["firmware"], "failed": b["firmware_failed"],
            "seen": _seen_text(b["last_seen_at"], b["last_via"]),
            "resetting": bool(b["reset_requested"]),
            "health": board_health.describe(b["health"]),
        })
    return render_template("admin.html", boards=rows, releases=firmware.releases(), current=firmware.current())


@app.route("/admin/firmware/<version>/use", methods=["POST"])
@signed_in
def admin_use_firmware(version):
    """Make an older (or newer) release the one every board runs."""
    if not is_admin():
        abort(404)
    if not firmware.use(version):
        abort(404)
    return redirect(url_for("admin"))


@app.route("/admin/boards/<board_id>/delete", methods=["POST"])
@signed_in
def admin_delete_board(board_id):
    """Forget a board. If it's still running it registers again at its
    next check-in and shows the pairing screen (Wi-Fi and ID unchanged)."""
    if not is_admin():
        abort(404)
    forget_board(board_id, "by an admin")
    return redirect(url_for("admin"))


@app.route("/admin/boards/<board_id>/reset", methods=["POST"])
@signed_in
def admin_reset_board(board_id):
    """Factory reset a board: at its next check-in it's told to erase its
    Wi-Fi, ID and settings, and its record here is deleted. It restarts
    in Wi-Fi setup as a new board, so someone has to be there to set it up."""
    if not is_admin():
        abort(404)
    if not boards.get(board_id):
        abort(404)
    boards.request_reset(board_id)
    return redirect(url_for("admin"))


def forget_board(board_id, why):
    """Delete a board and everything kept in memory for it."""
    gone = boards.delete(board_id, why)
    photo.forget(board_id)
    invest.forget(board_id)
    garmin.forget(board_id)
    flight.forget(board_id)
    preview.forget(board_id)
    return gone


def board_link(board_id):
    """A board's settings page, for emails (no request, so no url_for)."""
    return f"{public_base_url()}/b/{board_id}"


def public_base_url():
    return os.getenv("PUBLIC_BASE_URL", "").rstrip("/") or "http://localhost:8000"


def clean_up_stale_boards():
    for board_id in boards.stale_unpaired():
        forget_board(board_id, f"unpaired and not seen for {boards.UNPAIRED_DAYS} days")


# ================= A BOARD'S SETTINGS PAGE =================
def _render_board(board_id, settings, errors=(), saved=False, status=200):
    board = boards.get(board_id)
    is_owner = boards.role(board_id, current_user()) == "owner"
    cfg = settings["photo"]
    seen_ago = int(time.time() - board["last_seen_at"]) if board["last_seen_at"] else None
    return render_template(
        "settings.html",
        base=f"/b/{board_id}",
        board_code=boards.format_id(board_id),
        board_name=board["name"],
        board_firmware=board.get("firmware"),
        wifi_signal=board_health.wifi_signal(board.get("health")),
        board_label=board["name"] or f"Board {boards.format_id(board_id)}",
        is_owner=is_owner,
        members=boards.members(board_id) if is_owner else [],
        copy_sources=boards.copy_sources(current_user(), board_id) if is_owner else [],
        s=settings,
        modes={m: MODES[m] for m in settings["general"]["order"]},
        themed=THEMED,
        games=game.GAMES,
        game_best=game.best_text,
        game_chart=game.chart,
        lines=LINES,
        max_lines=MAX_TUBE_LINES,
        stop_name=get_stop_name(settings["bus"]["stop_id"]),
        stop=get_stop(settings["bus"]["stop_id"]),
        map_centre=_map_centre(settings),
        rail_ready=rail.rail_ready(),
        note=notes.current(board_id),
        tracked_flight=flight.current(board_id),
        flight_ready=flight.ready(),
        flight_status=request.args.get("flight"),
        bin_colours=bins.COLOURS,
        max_bins=bins.MAX_BINS,
        max_teams=football.MAX_TEAMS,
        kick_off_before=KICK_OFF_BEFORE,
        countdown_preview=countdown.upcoming(settings),
        history_intervals=history.INTERVALS,
        headline_sections=headlines.SECTIONS,
        headline_intervals=headlines.INTERVALS,
        world_cities=worldclock.CITIES,
        world_max=worldclock.MAX_CITIES,
        currencies=exchange.CURRENCIES,
        clock_brightness=CLOCK_BRIGHTNESS,
        sky_options=sky,
        rotate_every=ROTATE_EVERY,
        bins_preview=bins.get_bins(settings),
        note_status=request.args.get("note"),
        note_max=notes.MAX_TEXT,
        note_from_max=notes.MAX_FROM,
        **_train_page(settings),
        place=describe_location(settings["general"]["location"]),
        weather_second=describe_location(settings["weather"]["second"]),
        day_names=DAY_NAMES,
        max_windows=MAX_WINDOWS,
        screen_summary=screen_summary(settings),
        phone=presence.status(board_id),
        phone_name="Desk board " + board_id[4:],  # what the board calls itself over Bluetooth
        phone_asked=request.args.get("phones"),
        presence_modes=presence.MODES,
        presence_close=presence.CLOSE,
        presence_away=presence.AWAY,
        photo_sources=PHOTO_SOURCES,
        photo_intervals=PHOTO_INTERVALS,
        albums=immich_albums(cfg) if photo.immich_ready(cfg) else None,
        immich_ready=photo.immich_ready(cfg),
        immich_key_hint=secretbox.hint(cfg["immich_key"]),
        invest_key_hint=secretbox.hint(settings["invest"]["key"]) if is_owner else "",
        invest_ready=invest.ready(settings["invest"]),
        garmin_key_hint=secretbox.hint(settings["running"]["key"]) if is_owner else "",
        garmin_ready=garmin.ready(settings["running"]),
        preview_has_image=preview_state(board_id)["png"] is not None,
        preview_taken_at=preview_state(board_id)["taken_at"],
        preview_status=preview_status_body(board_id),
        errors=list(errors),
        saved=saved,
        seen_ago=seen_ago,
        seen_via=board["last_via"],
    ), status


@app.route("/b/<board_id>", methods=["GET", "POST"])
@signed_in
def board_page(board_id):
    board_for_person(board_id)
    current = load_settings(board_id)
    if request.method == "POST":
        new, errors = _parse_form(request.form, current, allow_private=is_admin(),
                                  owner=boards.role(board_id, current_user()) == "owner")
        if errors:
            return _render_board(board_id, new, errors=errors, status=400)
        save_settings(board_id, new)
        if "board_name" in request.form:
            boards.rename(board_id, request.form["board_name"])
        return redirect(url_for("board_page", board_id=board_id, saved=1))
    return _render_board(board_id, current, saved=request.args.get("saved") == "1")


# What each display still needs after the first-run page.
SET_UP_LATER = {"bus": "choose your stop next", "tube": "choose your lines next", "train": "choose your station next",
                "bins": "add your bins next", "football": "choose your teams next",
                "countdown": "add your events next",
                "photo": "connect Immich next"}


def windows_text(windows):
    """"07:15-08:00, Monday to Friday", for the first-run page."""
    parts = []
    for w in windows:
        days = w["days"]
        if days == [0, 1, 2, 3, 4]:
            when = "Monday to Friday"
        elif days == list(range(7)) or not days:
            when = "every day"
        else:
            when = ", ".join(DAY_NAMES[d] for d in days)
        parts.append(f"{w['start']}-{w['end']}, {when}")
    return "; ".join(parts) or "no times set yet"


@app.route("/b/<board_id>/welcome", methods=["GET", "POST"])
@signed_in
def welcome(board_id):
    """First run, straight after pairing: name, display, town, screen."""
    board_for_person(board_id, owner_only=True)
    current = load_settings(board_id)
    board = boards.get(board_id)
    values = {"name": board["name"], "mode": current["mode"],
              "location": describe_location(current["general"]["location"]), "screen": current["general"]["screen"]}
    error = None
    if request.method == "POST":
        form = request.form
        values.update(name=form.get("board_name", "").strip(), location=form.get("location", "").strip(),
                      mode=form.get("mode") if form.get("mode") in MODES else current["mode"],
                      screen="always" if form.get("screen") == "always" else "schedule")
        new = copy.deepcopy(current)
        new["mode"] = values["mode"]
        if values["mode"] not in new["general"]["displays"]:
            new["general"]["displays"].append(values["mode"])
        new["general"]["screen"] = values["screen"]
        if values["location"] and values["location"].lower() != describe_location(current["general"]["location"]).lower():
            try:
                found = geocode(values["location"])
            except Exception:
                found, error = None, "Couldn't look up that town right now; try again, or skip it."
            if found:
                new["general"]["location"] = found
            elif not error:
                error = f"Couldn't find \"{values['location']}\". Try a nearby town or city."
        if not error:
            save_settings(board_id, normalize(new))
            boards.rename(board_id, values["name"])
            return redirect(url_for("board_page", board_id=board_id, saved=1))
    return render_template(
        "welcome.html", base=f"/b/{board_id}", board_label=board["name"] or f"Board {boards.format_id(board_id)}",
        modes=MODES, later=SET_UP_LATER, copy_sources=boards.copy_sources(current_user(), board_id),
        schedule_text=windows_text(current["general"]["windows"]), error=error, **values), (400 if error else 200)


@app.route("/b/<board_id>/copy", methods=["POST"])
@signed_in
def copy_settings(board_id):
    """Replace this board's settings (displays, schedule, places, Immich)
    with those of another board the person owns, or owned. Not the name."""
    board_for_person(board_id, owner_only=True)
    text = boards.source_settings(current_user(), request.form.get("source"))
    if text is None:
        abort(404)
    try:
        saved = json.loads(boards.without_invest_key(text))
    except ValueError:
        saved = None
    save_settings(board_id, normalize(saved))
    invest.forget(board_id)
    garmin.forget(board_id)
    photo.forget(board_id)  # start the photo display afresh with the new album
    return redirect(url_for("board_page", board_id=board_id, saved=1))


def _map_centre(settings):
    """Where the bus stop map opens: the stop, else the weather town."""
    stop = get_stop(settings["bus"]["stop_id"])
    if stop:
        return [stop["lat"], stop["lon"]]
    loc = settings["general"]["location"]
    return [loc["lat"], loc["lon"]]


def _train_page(settings):
    """The chosen station's live info (for its platform list); only looked
    up when the train display is in use, to spare National Rail calls."""
    cfg = settings["train"]
    info = None
    if cfg["crs"] and "train" in settings["general"]["displays"]:
        info = rail.station_info(cfg["crs"]) or None
    return {"train_info": info, "train_platforms": info["platforms"] if info else []}


@app.route("/b/<board_id>/note", methods=["POST"])
@signed_in
def send_note(board_id):
    """Put a note on the board's screen (anyone it's shared with)."""
    board_for_person(board_id)
    text = notes.clean(request.form.get("note_text", ""), notes.MAX_TEXT)
    if not text:
        return redirect(f"/b/{board_id}?note=empty#note")
    if not limits.hit((f"note:{current_user()}", *notes.PER_PERSON)):
        return redirect(f"/b/{board_id}?note=limit#note")
    notes.send(board_id, text, notes.clean(request.form.get("note_from", ""), notes.MAX_FROM),
               wake=request.form.get("note_wake") == "1")
    return redirect(f"/b/{board_id}?note=sent#note")


@app.route("/b/<board_id>/note/clear", methods=["POST"])
@signed_in
def clear_note(board_id):
    board_for_person(board_id)
    notes.clear(board_id)
    return redirect(f"/b/{board_id}?note=cleared#note")


def _theme(settings):
    """The display's screen: "dark" or "light" (photo and notes: dark)."""
    mode = settings["mode"]
    if mode == "flight":
        return "dark"
    return settings[mode]["theme"] if mode in THEMED else "dark"


@app.route("/b/<board_id>/train/stations")
@signed_in
def train_stations(board_id):
    """Stations matching ?q= (the station search): JSON list."""
    board_for_person(board_id)
    q = request.args.get("q", "")[:60]
    if not rail.rail_ready():
        return jsonify({"error": "Train times aren't set up on this server."})
    return jsonify(rail.search_stations(q))


@app.route("/b/<board_id>/train/station")
@signed_in
def train_station(board_id):
    """A station's name and the platforms it's using: JSON."""
    board_for_person(board_id)
    info = rail.station_info(request.args.get("crs", ""))
    if info is None:
        abort(404)
    if info is False:
        return jsonify({"error": "Couldn't reach National Rail just now."}), 502
    return jsonify(info)


@app.route("/b/<board_id>/football/teams")
@signed_in
def football_teams(board_id):
    """Teams matching ?q= (the team search): JSON list."""
    board_for_person(board_id)
    return jsonify(football.search_teams(request.args.get("q", "")[:40]))


@app.route("/b/<board_id>/bus/stops")
@signed_in
def bus_stops(board_id):
    """Bus stops near a point on the map (the stop picker): JSON list."""
    board_for_person(board_id)
    try:
        lat, lon = float(request.args["lat"]), float(request.args["lon"])
    except (KeyError, ValueError):
        abort(400)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        abort(400)
    stops = stops_near(lat, lon)
    if stops is None:
        return jsonify({"error": "Couldn't reach TfL just now."}), 502
    return jsonify(stops)


@app.route("/b/<board_id>/share", methods=["POST"])
@signed_in
def share(board_id):
    board_for_person(board_id, owner_only=True)
    user_id = accounts.user_for_email(request.form.get("email"))
    if not user_id:
        return _render_board(board_id, load_settings(board_id),
                             errors=["To share the board, enter the person's email address."], status=400)
    boards.add_member(board_id, user_id)
    return redirect(url_for("board_page", board_id=board_id, saved=1))


@app.route("/b/<board_id>/members/<int:user_id>/remove", methods=["POST"])
@signed_in
def remove_member(board_id, user_id):
    board_for_person(board_id, owner_only=True)
    boards.remove_member(board_id, user_id)
    return redirect(url_for("board_page", board_id=board_id, saved=1))


@app.route("/b/<board_id>/members/<int:user_id>/owner", methods=["POST"])
@signed_in
def make_owner(board_id, user_id):
    """Hand the board to someone it's shared with (you stay on as a member)."""
    board_for_person(board_id, owner_only=True)
    if not boards.make_owner(board_id, user_id):
        abort(404)
    # The Trading 212 and Garmin keys were the old owner's: they go with them.
    s = load_settings(board_id)
    if s["invest"]["key"] or s["invest"]["secret"] or s["running"]["key"]:
        s["invest"]["key"] = s["invest"]["secret"] = s["running"]["key"] = ""
        save_settings(board_id, s)
    invest.forget(board_id)
    garmin.forget(board_id)
    return redirect(url_for("board_page", board_id=board_id, saved=1))


@app.route("/b/<board_id>/remove", methods=["POST"])
@signed_in
def remove_board(board_id):
    """Give the board up: forget its owners, settings and Immich key. It
    shows the pairing screen again for its next owner."""
    board_for_person(board_id, owner_only=True)
    boards.release(board_id)
    photo.forget(board_id)
    invest.forget(board_id)
    garmin.forget(board_id)
    preview.forget(board_id)
    return render_template(
        "message.html", heading="Board removed",
        text=(f"Board {boards.format_id(board_id)} has forgotten its settings and now shows a pairing "
              "screen for its next owner. To clear its Wi-Fi too, hold its BOOT button for 10 seconds; "
              "hold it for 20 seconds to reset it completely."),
        link="/", link_text="Your boards")


# ================= FLIGHT =================
@app.route("/b/<board_id>/flight/search")
@signed_in
def flight_search(board_id):
    """Flights between two airports on a day (?from=&to=&day=0|1): JSON."""
    board_for_person(board_id)
    if not flight.ready():
        return jsonify({"error": "Flight data isn't set up on this server."})
    dep, arr = (request.args.get(k, "").strip().upper()[:8] for k in ("from", "to"))
    if not flight.AIRPORT.match(dep) or not flight.AIRPORT.match(arr):
        return jsonify({"error": "Use the airports' 3-letter codes, like LHR or OPO."})
    day = clock.local_now().date() + timedelta(days=1 if request.args.get("day") == "1" else 0)
    if not limits.hit((f"flight:{current_user()}", *flight.SEARCHES)):
        return jsonify({"error": "That's a lot of searches: try again in a while."})
    try:
        found = flight.search(dep, arr, day)
    except flight.FlightError as e:
        return jsonify({"error": str(e) + "."})
    return jsonify({"flights": found, "date": day.isoformat()})


@app.route("/b/<board_id>/flight/track", methods=["POST"])
@signed_in
def flight_track(board_id):
    """Follow a flight (picked from the search, or typed in)."""
    board_for_person(board_id)
    number = re.sub(r"\s+", "", request.form.get("number", "")).upper()
    today = clock.local_now().date()
    day = today + timedelta(days=1 if request.form.get("day") == "1" else 0)
    if not flight.NUMBER.match(number):
        return redirect(f"/b/{board_id}?flight=bad#flight")
    dep, arr = (request.form.get(k, "").strip().upper()[:8] for k in ("from", "to"))
    flight.track(board_id, number, day, dep if flight.AIRPORT.match(dep) else "",
                 arr if flight.AIRPORT.match(arr) else "")
    flight.first_look(board_id)
    return redirect(f"/b/{board_id}?flight=tracking#flight")


@app.route("/b/<board_id>/flight/screen", methods=["POST"])
@signed_in
def flight_screen(board_id):
    """Keep the screen on while following a flight, or not."""
    board_for_person(board_id)
    settings = load_settings(board_id)
    settings["general"]["flight_screen"] = request.form.get("on") == "1"
    save_settings(board_id, settings)
    return redirect(f"/b/{board_id}?flight=screen#flight")


@app.route("/b/<board_id>/phones/<what>", methods=["POST"])
@signed_in
def phones(board_id, what):
    """Pair a phone (the board waits for one for 3 minutes) or forget them all."""
    board_for_person(board_id)
    if what not in ("pair", "forget"):
        abort(404)
    presence.ask(board_id, what)
    return redirect(f"/b/{board_id}?phones={what}#phones")


@app.route("/b/<board_id>/flight/stop", methods=["POST"])
@signed_in
def flight_stop(board_id):
    board_for_person(board_id)
    flight.stop(board_id)
    return redirect(f"/b/{board_id}?flight=stopped#flight")


@app.route("/b/<board_id>/preview/request", methods=["POST"])
@signed_in
def preview_request(board_id):
    board_for_person(board_id)
    preview_state(board_id).update(requested=True, requested_at=time.time())
    return jsonify(preview_status_body(board_id))


@app.route("/b/<board_id>/preview/status")
@signed_in
def preview_status(board_id):
    board_for_person(board_id)
    return jsonify(preview_status_body(board_id))


@app.route("/b/<board_id>/preview.png")
@signed_in
def preview_png(board_id):
    board_for_person(board_id)
    png = preview_state(board_id)["png"]
    if not png:
        abort(404)
    resp = Response(png, mimetype="image/png")
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ================= BOARD API =================
# Every request (except registering) carries X-Board-Id and
# "Authorization: Bearer <the board's secret>".
def board_api(view):
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        board_id = request.headers.get("X-Board-Id", "")
        auth = request.headers.get("Authorization", "")
        secret = auth[7:] if auth.startswith("Bearer ") else ""
        if not boards.authenticate(board_id, secret):
            return jsonify({"error": "unknown board or wrong secret: register first"}), 401
        g.board_id = board_id
        return view(*args, **kwargs)
    return wrapper


@app.route("/api/board/register", methods=["POST"])
def api_register():
    data = request.get_json(silent=True) or {}
    board_id = str(data.get("id", ""))
    if not boards.get(board_id) and not limits.hit((f"register:{client_ip()}", *REGISTER_NEW)):
        return jsonify({"error": "too many new boards from here: try again later"}), 429
    result = boards.register(board_id, str(data.get("secret", "")))
    status = {"created": 201, "ok": 200, "invalid": 400, "taken": 403}[result]
    if result == "created":
        clean_up_stale_boards()  # a new board may be an old one that was reset offline
    return jsonify({"result": result}), status


@app.route("/api/board/forget", methods=["POST"])
@board_api
def api_forget():
    """The board is about to factory reset (BOOT held for 20 s) and will
    come back with a new ID: delete this one."""
    forget_board(g.board_id, "factory reset on the board")
    return jsonify({"result": "forgotten"})


@app.route("/api/board/display")
@board_api
def api_display():
    """What the board should show right now, in one request:
    {"mode", "screen": "on" | "off", "wake_minutes",
     "items", "led": "green" | "amber" | "red" | "blue" | "off"},
    plus "title" for weather, "pair" for a board without an owner, and
    "update" ({"version", "url", "size"}) when it should install a release.
    {"reset": true} alone means "factory reset now" (asked for on the admin
    page); the record is deleted as it's sent.

    "screen" is the schedule. When it's off, items and led are left out
    (and TfL / Open-Meteo / Immich aren't called) unless the board says it
    has been woken by its button: ?wake=1."""
    board_id = g.board_id
    if boards.get(board_id)["reset_requested"]:
        forget_board(board_id, "factory reset by an admin")
        # Old firmware ignores this, gets 401 next time and comes back unpaired.
        return jsonify({"reset": True})
    boards.seen(board_id, request.headers.get("X-Board-Via"))
    firmware.report(board_id, request.headers.get("X-Firmware"), request.headers.get("X-Firmware-Failed"))
    board_health.record(board_id, request.headers.get("X-Board-Health"))
    settings = load_settings(board_id)
    body = {"wake_minutes": settings["general"]["wake_minutes"],
            "flip": settings["general"]["flip"]}  # the picture upside down
    presence.report(board_id, request.args)
    presence.reply(board_id, settings, body)  # phone_rssi, and pairing asked for on the page
    if preview_state(board_id)["requested"]:
        body["screenshot"] = True  # the board uploads its screen to /api/board/preview

    update = firmware.offer(boards.get(board_id))
    if update:
        body["update"] = update  # straight away: a new build reaches boards within 15s

    if not boards.has_owner(board_id):
        code = boards.pairing_code(board_id)
        body.update(mode="pair", screen="on", led="off", items=[], pair={
            "code": boards.format_code(code),
            "url": f"{public_base()}/pair?code={code}",
            "site": f"{public_base()}/pair",
        })
        return jsonify(body)

    # Moments (moments.py): a display taking over the screen for a while,
    # some turning the screen on.
    # The schedule, and (with a phone paired) whether a phone is nearby.
    # A flight being followed keeps it on without one.
    tracked = flight.current(board_id)
    in_hours = schedule_on(settings)
    scheduled = presence.screen_on(board_id, settings, in_hours) or in_hours and flight.keeps_on(tracked, settings)
    moment, on, visible = moments.check_in(board_id, settings, scheduled, request.args.get("wake") == "1")
    note = notes.current(board_id)
    if note and (note["wake"] or visible):
        # A note takes over the screen (turning it on if it asked to) until
        # BOOT is pressed (/api/board/mode/next) or it's removed or expires.
        body.update(mode="note", screen="on", led="note", items=[], message=notes.for_board(note),
                    theme=_theme(settings))
        return jsonify(body)
    if game.in_games(board_id):
        if visible:
            # Switched to the games (triple-click): "games" ({"id", "name",
            # "how", "lower", "score" (-1: none yet), "best", "extra": how
            # the best reads}), "current", "rounds". Nothing else shows.
            rotation.stop(board_id)
            body.update(mode="game", screen="on", theme=settings["game"]["theme"], led="off", **game.get_game(settings))
            return jsonify(body)
        game.leave(board_id)  # the screen went off: back to the displays
    if moment:
        settings = {**settings, "mode": moment}  # shown, not saved
    elif visible and rotation.on(settings):
        # Auto-rotate (rotation.py): the display due now, and when the next
        # is, so the board checks in right then. A flight being followed
        # joins the rotation.
        turn = settings
        if tracked:
            turn = {**settings, "general": {**settings["general"],
                                             "displays": settings["general"]["displays"] + ["flight"]}}
        due, body["rotate_in"] = rotation.due(board_id, turn)
        settings = {**settings, "mode": due}  # shown, not saved
    elif tracked and tracked.get("showing"):
        # A flight being followed (flight.py), until BOOT moves on.
        settings = {**settings, "mode": "flight"}
    if not visible or not rotation.on(settings):
        rotation.stop(board_id)  # starts afresh from the usual display
    body.update(mode=settings["mode"], screen="on" if on else "off", theme=_theme(settings))
    if settings["mode"] != "football":
        football.reset_view(board_id)  # back on football: the matches first
    if not visible:  # a button wake still gets data
        football.reset_view(board_id)  # and to the matches
        return jsonify(body)
    # Each display's data and LED (the _reply_* functions below; anything
    # else, such as "bus", gets the buses).
    _REPLIES.get(settings["mode"], _reply_bus)(body, settings, board_id, tracked)
    return jsonify(body)


# ---- what each display sends (api_display) ----
# Each adds its fields and "led" to body; board_id and tracked (a flight
# being followed, or None) are there for the displays that need them.

def _reply_tube(body, settings, board_id, tracked):
    body["items"], body["led"] = get_tube_status(settings), tube_led(settings)


def _reply_train(body, settings, board_id, tracked):
    # Also "layout" (board | platform), "title" (the station),
    # "platform" and "note" (shown when there are no trains).
    trains = rail.get_trains(settings, board_id)
    body["led"] = rail.train_led(trains, settings)
    body.update(trains)


def _reply_bins(body, settings, board_id, tracked):
    found = bins.get_bins(settings)
    body["led"] = bins.bins_led(found, settings)
    body.update(found)


def _reply_football(body, settings, board_id, tracked):
    # Also "layout" (one | two), "title" and "note" (no teams/matches).
    found = football.get_football(settings)
    body["led"] = football.football_led(found, settings)
    body.update(found)
    scored = football.goal(board_id, found)
    if scored:
        body["goal"] = scored  # the LEDs flash the scorer's colour
    table = football.get_table(board_id, settings)
    if table:
        # BOOT held: the match's stats ("layout": "stats") or a league
        # table ("layout": "table") in place of the matches; the LED
        # and goal flashes carry on.
        for k in ("note", "logo_size"):
            body.pop(k, None)
        body.update(table)


def _reply_countdown(body, settings, board_id, tracked):
    # Also "title" and "note" (no events).
    found = countdown.get_countdown(settings)
    body["led"] = countdown.countdown_led(found, settings)
    body.update(found)


def _reply_cycling(body, settings, board_id, tracked):
    # Also "layout" (next | race | result), "title", "race", "stage",
    # "last", "rest", "upcoming", "also", "colour" and "note".
    found = cycling.get_cycling(settings)
    body["led"] = cycling.cycling_led(found, settings)
    body.update(found)


def _reply_f1(body, settings, board_id, tracked):
    # Also "layout" (weekend | result), "title", "next", "standings",
    # "standings_title" and "note".
    found = f1.get_f1(settings)
    body["led"] = f1.f1_led(found)
    body.update(found)


def _reply_invest(body, settings, board_id, tracked):
    # Also "title", "value", "return", "return_pct", "up", "today",
    # "today_pct", "today_up", "today_label", "cash", "hidden", "note".
    found = invest.get_invest(board_id, settings)
    body["led"] = invest.invest_led(found, settings)
    body.update(found)


def _reply_running(body, settings, board_id, tracked):
    # Also "title", "unit" and "note"; items are this week, month and
    # year: {"label", "distance", "time"}.
    body.update(garmin.get_running(board_id, settings))
    body["led"] = "off"


def _reply_flight(body, settings, board_id, tracked):
    # "title", "number", "airline", "status", "kind", "from"/"to"
    # ({"code", "city"}), "dep"/"arr" ({"label", "time", "late",
    # "sched"}), "progress" (0-100), "countdown", "info"; or "note".
    found = flight.get_flight(board_id, tracked) if tracked else {"items": [], "note": "No flight to follow"}
    body["led"] = flight.flight_led(found)
    body.update(found)


def _reply_riddle(body, settings, board_id, tracked):
    # Also "title" and "hint"; items[0]["answer"] once BOOT was held.
    body.update(riddle.get_riddle(board_id))
    body["led"] = "off"


def _reply_headlines(body, settings, board_id, tracked):
    # Also "title" (BBC News, or the section), "position" ("3 of 10") and
    # "note"; items[0] is {"title", "text", "ago"}.
    body.update(headlines.get_headlines(settings, board_id=board_id))
    body["led"] = "off"


def _reply_worldclock(body, settings, board_id, tracked):
    # items: [{"name", "offset" (minutes east of UTC), "diff" (from the UK),
    # "sunrise", "sunset" ("HH:MM" there)}]; also "hours". The board keeps the time.
    body.update(worldclock.get_worldclock(settings))
    body["led"] = "off"


def _reply_wifi(body, settings, board_id, tracked):
    # Nothing to send: the board draws the QR code from the Wi-Fi details
    # it has saved, so the password never comes here.
    body["items"], body["led"] = [], "off"


def _reply_exchange(body, settings, board_id, tracked):
    # Also "base", "quote", "rate", "change", "pct", "up", "date", "example",
    # "chart", "low", "high" and "note" (exchange.get_exchange).
    body.update(exchange.get_exchange(settings))
    body["led"] = "off"


def _reply_history(body, settings, board_id, tracked):
    # Also "title" (the date), "position" ("3 of 17") and "note".
    body.update(history.get_history(settings, board_id=board_id))
    body["led"] = "off"


def _reply_clock(body, settings, board_id, tracked):
    # The board keeps the time; this says how to show it.
    c = settings["clock"]
    body.update(items=[], led="off", hours=c["hours"], date=c["date"], brightness=c["brightness"])
    body.update(clockface.get_face(settings))  # "face"; words: "quip", "sunrise", "sunset"; weather: "weather"


def _reply_weather(body, settings, board_id, tracked):
    days = get_weather(settings)
    body["items"], body["led"] = days, weather_led(days, settings)
    body["title"] = weather.place(settings)["name"]
    other = weather.other_place(settings)
    if other:
        body["other"] = other  # holding BOOT switches to it


def _reply_iss(body, settings, board_id, tracked):
    # Also "title", "place", "next" ({"in", "status"}), "red" and "note".
    found = iss.get_iss(settings)
    body["led"] = iss.iss_led(found, settings)
    body.update(found)


def _reply_sky(body, settings, board_id, tracked):
    # "title", "place", "night", "verdict", "status", "hours",
    # "details", "moon", "note", "empty"; items are the targets.
    found = sky.get_sky(settings)
    body["led"] = sky.sky_led(found, settings)
    body.update(found, red=settings["sky"]["night_vision"], brightness=settings["sky"]["brightness"])


def _reply_air(body, settings, board_id, tracked):
    # "title" (the place), "aqi", "hours", "start", "peak", "pollen";
    # or "note" when there's no forecast.
    found = air.get_air(settings)
    body["led"] = air.air_led(found, settings)
    body.update(found)


def _reply_photo(body, settings, board_id, tracked):
    body["items"], body["led"] = get_photo(board_id, settings), "off"


def _reply_bus(body, settings, board_id, tracked):
    body["items"], body["led"] = get_next_buses(settings), bus_led(settings)


_REPLIES = {
    "tube": _reply_tube,
    "train": _reply_train,
    "bins": _reply_bins,
    "football": _reply_football,
    "countdown": _reply_countdown,
    "cycling": _reply_cycling,
    "f1": _reply_f1,
    "invest": _reply_invest,
    "running": _reply_running,
    "flight": _reply_flight,
    "riddle": _reply_riddle,
    "history": _reply_history,
    "worldclock": _reply_worldclock,
    "exchange": _reply_exchange,
    "wifi": _reply_wifi,
    "headlines": _reply_headlines,
    "clock": _reply_clock,
    "weather": _reply_weather,
    "iss": _reply_iss,
    "sky": _reply_sky,
    "air": _reply_air,
    "photo": _reply_photo,
}


@app.route("/api/board/mode/next", methods=["POST"])
@board_api
def api_next_mode():
    """Step to the next display in the rotation (the board's button). The
    new one is saved as the display showing."""
    settings = load_settings(g.board_id)
    if notes.current(g.board_id):
        # BOOT on a note clears it; the display stays as it was.
        notes.clear(g.board_id)
        return jsonify({"mode": settings["mode"]})
    if game.in_games(g.board_id):
        # In the games: the next game ticked.
        game.next_game(settings)
        save_settings(g.board_id, settings)
        return jsonify({"mode": "game"})
    after = moments.boot(g.board_id, settings)
    if after:
        # BOOT on a moment dismisses it: the next moment still on, or back
        # to the display that was showing.
        return jsonify({"mode": after})
    # A flight being followed sits at the end of the rotation.
    tracked = flight.current(g.board_id)
    order = settings["general"]["displays"] + (["flight"] if tracked else [])
    # Auto-rotating: on from the display on screen, which restarts the
    # rotation there with a full interval.
    current = rotation.shown(g.board_id) or ("flight" if tracked and tracked.get("showing") else settings["mode"])
    rotation.stop(g.board_id)
    new = order[(order.index(current) + 1) % len(order)] if current in order else order[0]
    if tracked:
        flight.set_showing(g.board_id, new == "flight")
    if new == "flight":
        return jsonify({"mode": "flight"})
    settings["mode"] = new
    save_settings(g.board_id, settings)
    return jsonify({"mode": new})


@app.route("/api/board/game", methods=["POST"])
@board_api
def api_game():
    """A finished game: ?game=&score= (and &extra=, the reaction game's
    fastest go). Firmware 1.0.126 sends the reaction game as ?avg=&fastest=.
    Keeps the board's best in each."""
    args = request.args
    if "avg" in args:
        done = game.record(g.board_id, "reaction", args.get("avg"), args.get("fastest"))
    else:
        done = game.record(g.board_id, args.get("game", ""), args.get("score"), args.get("extra"))
    if done is None:
        return jsonify({"error": "bad times"}), 400
    return jsonify(done)


@app.route("/api/board/games", methods=["POST"])
@board_api
def api_games():
    """Triple-click on BOOT: switch to the games, or back to the displays.
    Returns {"games": true | false}."""
    return jsonify({"games": game.toggle(g.board_id)})


@app.route("/api/board/rotate", methods=["POST"])
@board_api
def api_rotate():
    """Double-click on BOOT: auto-rotate on or off (saved: the settings page
    shows it)."""
    settings = load_settings(g.board_id)
    settings["general"]["rotate"] = not settings["general"]["rotate"]
    save_settings(g.board_id, settings)
    rotation.stop(g.board_id)  # on: starts from the display showing
    return jsonify({"rotate": settings["general"]["rotate"], "every": settings["general"]["rotate_every"]})


@app.route("/api/board/football/logo/<team_id>.rgb565")
@board_api
def api_football_logo(team_id):
    """A club's logo for the football display: raw RGB565, `size` square."""
    size = request.args.get("size", type=int)
    theme = request.args.get("theme", "dark")
    if not team_id.isdigit() or size not in football.LOGO_SIZES.values() or theme not in football.LOGO_BG:
        abort(404)
    pixels = football.logo_pixels(team_id, size, theme)
    if pixels is None:
        abort(502)
    return Response(pixels, mimetype="application/octet-stream")


@app.route("/api/board/photo/next", methods=["POST"])
@board_api
def api_photo_next():
    next_photo(g.board_id, load_settings(g.board_id))
    return jsonify({"id": photo.state(g.board_id)["id"]})


@app.route("/api/board/hold", methods=["POST"])
@board_api
def api_hold():
    """Holding BOOT on a display (?mode=, the one the board shows): the next
    photo, the next clock face (saved: the settings page shows it), tube
    between 1 and 3 lines (saved too), the next event in history, trains
    between the chosen platform and the whole station (saved too), weather
    between the board's place and the second place (saved too), or
    football's match stats (`stats=1`: firmware that can show them) and
    league tables in turn (not saved). Other displays: nothing."""
    mode = request.args.get("mode", "")
    settings = load_settings(g.board_id)
    if mode == "photo":
        next_photo(g.board_id, settings)
    elif mode == "clock":
        settings["clock"]["face"] = clockface.next_face(settings["clock"]["face"])
        save_settings(g.board_id, settings)
        return jsonify({"mode": mode, "face": settings["clock"]["face"]})
    elif mode == "tube":
        settings["tube"]["layout"] = 1 if settings["tube"]["layout"] == 3 else 3
        save_settings(g.board_id, settings)
        return jsonify({"mode": mode, "layout": settings["tube"]["layout"], "done": True})
    elif mode == "history":
        history.skip(g.board_id)
    elif mode == "headlines":
        headlines.skip(g.board_id)
    elif mode == "riddle":
        riddle.hold(g.board_id)
    elif mode == "football":
        if not football.hold(g.board_id, settings, stats=request.args.get("stats") == "1"):
            return jsonify({"mode": mode, "done": False})
    elif mode == "weather":
        if not weather.toggle_place(settings):
            return jsonify({"mode": mode, "done": False})
        save_settings(g.board_id, settings)
        return jsonify({"mode": mode, "showing": settings["weather"]["showing"], "done": True})
    elif mode == "train":
        if not rail.toggle_view(settings):
            return jsonify({"mode": mode, "done": False})
        save_settings(g.board_id, settings)
        return jsonify({"mode": mode, "whole_station": settings["train"]["whole_station"], "done": True})
    else:
        return jsonify({"mode": mode, "done": False})
    return jsonify({"mode": mode, "done": True})


@app.route("/api/board/photo/<asset_id>.rgb565")
@board_api
def api_photo_pixels(asset_id):
    if not photo.ASSET_ID_RE.match(asset_id):
        abort(404)
    try:
        pixels = photo.photo_pixels(g.board_id, load_settings(g.board_id), asset_id)
    except (ImmichError, OSError) as e:
        print(f"Photo {asset_id}: {e}")
        abort(502)
    return Response(pixels, mimetype="application/octet-stream")


@app.route("/api/board/preview", methods=["POST"])
@board_api
def api_preview_upload():
    raw = request.get_data()
    if len(raw) != SCREEN_W * SCREEN_H * 2:
        return jsonify({"error": f"expected {SCREEN_W * SCREEN_H * 2} bytes"}), 400
    preview_state(g.board_id).update(png=rgb565_to_png(raw), taken_at=time.time(), requested=False,
                                     screen=request.headers.get("X-Screen", "on"))
    return jsonify({"ok": True})


@app.route("/favicon.ico")
def favicon():
    """Browsers ask for this by default; the pages link the SVG."""
    return app.send_static_file("favicon-32.png")


@app.route("/api/board/firmware/<version>.bin")
@board_api
def api_firmware_download(version):
    """A signed release, for the board to install (it checks the signature)."""
    if not firmware.VERSION_RE.match(version) or not firmware.release(version):
        abort(404)
    return send_file(firmware.path_for(version), mimetype="application/octet-stream")


# ---------- firmware releases (GitHub's firmware workflow) ----------

def release_token_ok():
    """The upload token from GitHub, checked against the hash in
    FIRMWARE_UPLOAD_TOKEN_SHA256 (the server never holds the token)."""
    expected = os.getenv("FIRMWARE_UPLOAD_TOKEN_SHA256", "").strip().lower()
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else ""
    if not expected or not token:
        return False
    return hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), expected)


@app.route("/api/firmware/<version>", methods=["POST"])
def api_firmware_upload(version):
    """Upload a signed build (raw body); it becomes the current release."""
    if not release_token_ok():
        return jsonify({"error": "wrong or missing upload token"}), 401
    error = firmware.store(version, request.get_data())
    if error:
        return jsonify({"error": error}), 400
    return jsonify({"version": version, "current": True}), 201


@app.route("/api/deploy", methods=["POST"])
def api_deploy():
    """GitHub, straight after pushing a new image (same token as firmware
    uploads): ask What's Up Docker to check this container now instead of
    at its next scheduled check, so the server updates within seconds.
    WUD_URL is WUD's address on the home network (e.g. http://192.168.1.78:4000);
    WUD_CONTAINER the container's name (default esp32-board)."""
    if not release_token_ok():
        return jsonify({"error": "missing or wrong upload token"}), 401
    wud = os.getenv("WUD_URL", "").rstrip("/")
    if not wud:
        return jsonify({"error": "WUD_URL isn't set: What's Up Docker finds the image on its own schedule"}), 503
    name = os.getenv("WUD_CONTAINER", "esp32-board")
    try:
        found = [c["id"] for c in requests.get(f"{wud}/api/containers", timeout=5).json()
                 if name in c.get("name", "")]
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        return jsonify({"error": f"couldn't reach What's Up Docker: {e.__class__.__name__}"}), 502
    if not found:
        return jsonify({"error": f"What's Up Docker doesn't watch a container named {name}"}), 404

    def watch():
        # After this reply has gone: WUD may replace this very container.
        time.sleep(1)
        try:
            requests.post(f"{wud}/api/containers/{found[0]}/watch", timeout=30)
        except requests.RequestException as e:
            print(f"Deploy: What's Up Docker didn't answer: {e.__class__.__name__}", flush=True)

    threading.Thread(target=watch, daemon=True).start()
    print("Deploy: asked What's Up Docker to check for the new image now", flush=True)
    return jsonify({"result": "checking"}), 202


def running_commit():
    """The commit this image was built from (written to COMMIT by the
    Dockerfile), or "" when running from a checkout."""
    try:
        return (ROOT / "COMMIT").read_text().strip()
    except OSError:
        return ""


@app.route("/health")
def health():
    """Up, and which commit it runs."""
    return {"status": "ok", "commit": running_commit()}
