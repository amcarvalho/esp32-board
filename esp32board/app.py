"""The Flask app: the settings page and the board API."""

import time
from pathlib import Path

from flask import Flask, Response, abort, jsonify, redirect, render_template, request, url_for

from . import photo
from .bus import bus_led, get_next_buses, get_stop_name
from .forms import _parse_form
from .photo import (PHOTO_INTERVALS, PHOTO_SOURCES, ImmichError, _PHOTO, _PHOTO_PIXELS, get_photo,
                    immich, immich_albums, next_photo, to_rgb565)
from .preview import SCREEN_H, SCREEN_W, _PREVIEW, preview_status_body, rgb565_to_png
from .schedule import schedule_on, screen_summary
from .settings import (DAY_NAMES, LINES, MAX_TUBE_LINES, MAX_WINDOWS, MODES, get_mode, load_settings,
                       save_settings)
from .tube import get_tube_status, tube_led
from .weather import describe_location, get_weather, weather_led

# templates/ and static/ sit at the repository root, next to this package.
ROOT = Path(__file__).resolve().parent.parent

app = Flask(__name__, template_folder=str(ROOT / "templates"), static_folder=str(ROOT / "static"))


# ================= WEB FORM =================
# When the board last called /display, for the "last checked in" note.
_BOARD_SEEN = {"timestamp": 0, "via": None}  # via: "home" | "public" (X-Board-Via)


def _seen_ago():
    if not _BOARD_SEEN["timestamp"]:
        return None
    return int(time.time() - _BOARD_SEEN["timestamp"])


def _render_form(settings, errors=(), saved=False, status=200):
    return render_template(
        "settings.html",
        s=settings,
        modes=MODES,
        lines=LINES,
        max_lines=MAX_TUBE_LINES,
        stop_name=get_stop_name(settings["bus"]["stop_id"]),
        place=describe_location(settings["weather"]["location"]),
        day_names=DAY_NAMES,
        max_windows=MAX_WINDOWS,
        screen_summary=screen_summary(settings),
        photo_sources=PHOTO_SOURCES,
        photo_intervals=PHOTO_INTERVALS,
        albums=immich_albums(),
        immich_ready=photo.immich_ready(),
        preview_has_image=_PREVIEW["png"] is not None,
        preview_taken_at=_PREVIEW["taken_at"],
        preview_status=preview_status_body(),
        errors=list(errors),
        saved=saved,
        seen_ago=_seen_ago(),
        seen_via=_BOARD_SEEN["via"],
    ), status


@app.route("/", methods=["GET", "POST"])
def settings_page():
    current = load_settings()
    if request.method == "POST":
        new, errors = _parse_form(request.form, current)
        if errors:
            return _render_form(new, errors=errors, status=400)
        save_settings(new)
        return redirect(url_for("settings_page", saved=1))
    return _render_form(current, saved=request.args.get("saved") == "1")


# ================= BOARD API =================
@app.route("/display")
def display():
    """What the board should show right now, in one request:
    {"mode", "screen": "on" | "off", "wake_minutes",
     "items", "led": "green" | "amber" | "red" | "blue" | "off"},
    plus "title" (the place name) for the weather display.

    "screen" is the schedule. When it's off, items and led are left out
    (and TfL / Open-Meteo aren't called) unless the board says it has been
    woken by its button: /display?wake=1."""
    _BOARD_SEEN["timestamp"] = time.time()
    via = request.headers.get("X-Board-Via")
    _BOARD_SEEN["via"] = via if via in ("home", "public") else None
    settings = load_settings()
    on = schedule_on(settings)
    body = {
        "mode": settings["mode"],
        "screen": "on" if on else "off",
        "wake_minutes": settings["general"]["wake_minutes"],
    }
    if _PREVIEW["requested"]:
        body["screenshot"] = True  # the board uploads its screen to /preview
    if not on and request.args.get("wake") != "1":
        return jsonify(body)
    if settings["mode"] == "tube":
        body["items"], body["led"] = get_tube_status(settings), tube_led(settings)
    elif settings["mode"] == "weather":
        days = get_weather(settings)
        body["items"], body["led"] = days, weather_led(days, settings)
        body["title"] = settings["weather"]["location"]["name"]
    elif settings["mode"] == "photo":
        body["items"], body["led"] = get_photo(settings), "off"
    else:
        body["items"], body["led"] = get_next_buses(settings), bus_led(settings)
    return jsonify(body)


@app.route("/mode", methods=["GET"])
def mode():
    return jsonify({"mode": get_mode()})


@app.route("/mode/next", methods=["POST"])
def next_mode():
    """Step to the next display in the rotation (the board's button calls
    this). The new one is saved as the display showing."""
    settings = load_settings()
    order = settings["general"]["displays"]
    current = settings["mode"]
    new = order[(order.index(current) + 1) % len(order)] if current in order else order[0]
    settings["mode"] = new
    save_settings(settings)
    return jsonify({"mode": new})


@app.route("/buses")
def buses():
    return jsonify(get_next_buses())


@app.route("/tube")
def tube():
    return jsonify(get_tube_status())


@app.route("/weather")
def weather():
    return jsonify(get_weather())


@app.route("/photo/next", methods=["POST"])
def photo_next():
    next_photo()
    return jsonify({"id": _PHOTO["id"]})


@app.route("/photo/<asset_id>.rgb565")
def photo_pixels(asset_id):
    if asset_id not in _PHOTO_PIXELS:
        try:
            preview = immich("GET", f"/api/assets/{asset_id}/thumbnail", params={"size": "preview"}).content
            pixels = to_rgb565(preview)
        except (ImmichError, OSError) as e:
            print(f"Photo {asset_id}: {e}")
            abort(502)
        while len(_PHOTO_PIXELS) >= 2:
            _PHOTO_PIXELS.pop(next(iter(_PHOTO_PIXELS)))
        _PHOTO_PIXELS[asset_id] = pixels
    return Response(_PHOTO_PIXELS[asset_id], mimetype="application/octet-stream")


@app.route("/preview/request", methods=["POST"])
def preview_request():
    _PREVIEW.update(requested=True, requested_at=time.time())
    return jsonify(preview_status_body())


@app.route("/preview", methods=["POST"])
def preview_upload():
    raw = request.get_data()
    if len(raw) != SCREEN_W * SCREEN_H * 2:
        return jsonify({"error": f"expected {SCREEN_W * SCREEN_H * 2} bytes"}), 400
    _PREVIEW.update(png=rgb565_to_png(raw), taken_at=time.time(), requested=False,
                    screen=request.headers.get("X-Screen", "on"))
    return jsonify({"ok": True})


@app.route("/preview/status")
def preview_status():
    return jsonify(preview_status_body())


@app.route("/preview.png")
def preview_png():
    if not _PREVIEW["png"]:
        abort(404)
    resp = Response(_PREVIEW["png"], mimetype="image/png")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/favicon.ico")
def favicon():
    """Browsers ask for this by default; the page links the SVG."""
    return app.send_static_file("favicon-32.png")


@app.route("/health")
def health():
    return {"status": "ok"}
