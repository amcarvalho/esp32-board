"""Auto-rotate: while the screen is on, step through the displays in the
rotation every few seconds or minutes, like a slideshow.

- Notes and moments come first: rotation pauses while one shows and
  carries on after (app.api_display decides that).
- Each time the screen comes on, rotation starts from the display showing
  (settings["mode"]). A BOOT press saves a new one, which restarts the
  rotation from it with a full interval.
- Displays with nothing set up are skipped.
- The Wi-Fi code is skipped too, and stopping on it with BOOT holds the
  rotation until the next press: there has to be time to scan it.
- The steps aren't saved: the server works out which display is due from
  the time, and tells the board how long until the next switch.

State (one gunicorn worker): per board, the display rotation started from,
when, and the one last shown."""

import time

from . import photo
from .settings import ROTATE_EVERY as EVERY  # seconds; the settings page's choices
_state = {}  # board id -> {"start": mode, "since": timestamp, "shown": mode or None}


def reset():
    _state.clear()


def _clock():
    return time.time()  # tests patch this


def on(settings):
    """Whether to step through the displays now: auto-rotate is on, and
    the display chosen isn't the Wi-Fi code."""
    return settings["general"]["rotate"] and settings["mode"] != "wifi"


def _usable(mode, settings):
    """A display with nothing set up is skipped, and so is the Wi-Fi code."""
    if mode == "wifi":
        return False
    if mode == "bus":
        return bool(settings["bus"]["stop_id"])
    if mode == "train":
        return bool(settings["train"]["crs"])
    if mode == "bins":
        return bool(settings["bins"]["collections"])
    if mode == "countdown":
        return bool(settings["countdown"]["events"])
    if mode == "football":
        return bool(settings["football"]["teams"])
    if mode == "photo":
        return photo.immich_ready(settings["photo"])
    return True


def order(settings):
    """The displays rotated through: the rotation, minus the empty ones."""
    shown = [m for m in settings["general"]["displays"] if _usable(m, settings)]
    return shown or [settings["mode"]]


def stop(board_id):
    """The screen went off (or rotation is off): start afresh next time."""
    _state.pop(board_id, None)


def shown(board_id):
    """The display rotation last showed, or None."""
    st = _state.get(board_id)
    return st["shown"] if st else None


def due(board_id, settings, now=None):
    """(display to show, seconds until the next one), rotation being on and
    nothing else showing. Restarts from settings["mode"] when that changes
    (BOOT) or the screen has just come on."""
    now = now if now is not None else _clock()
    every = settings["general"]["rotate_every"]
    st = _state.get(board_id)
    if not st or st["start"] != settings["mode"]:
        st = _state[board_id] = {"start": settings["mode"], "since": now, "shown": None}
    modes = order(settings)
    first = modes.index(st["start"]) if st["start"] in modes else 0
    elapsed = max(0.0, now - st["since"])
    mode = modes[(first + int(elapsed // every)) % len(modes)]
    st["shown"] = mode
    return mode, max(1, int(round(every - elapsed % every)))
