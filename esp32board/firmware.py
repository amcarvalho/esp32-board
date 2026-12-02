"""Firmware updates over Wi-Fi.

GitHub builds and signs each release (tag fw-v1.2.3) and uploads it here
(POST /api/firmware/<version>, with the upload token). A new release goes
to the beta channel; promoting it puts it on stable. Boards report their
version on every check-in (X-Firmware) and the display reply offers them
the release for their channel at a quiet moment. The board checks the
signature itself, so the server only stores and hands out the files.

Command line (on the server):
    python -m esp32board.firmware list
    python -m esp32board.firmware promote 1.2.3      # beta release -> stable
    python -m esp32board.firmware channel K7M29QX4 beta
"""

import hashlib
import os
import re
import sys
import time

from . import clock, db

VERSION_RE = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")
CHANNELS = ("beta", "stable")
# The app partition of the default 8 MB layout; anything bigger can't be installed.
MAX_SIZE = 0x330000
# With the screen always on, updates wait for this local hour.
QUIET_HOUR = 3


def firmware_dir():
    return os.path.join(os.path.dirname(os.path.abspath(db.DB_FILE)), "firmware")


def path_for(version):
    return os.path.join(firmware_dir(), f"{version}.bin")


def parse(version):
    """"1.2.3" or "1.2.3-dev" -> (1, 2, 3); anything else -> None."""
    base = (version or "").removesuffix("-dev")
    return tuple(int(x) for x in base.split(".")) if VERSION_RE.match(base) else None


# ---------- releases and channels ----------

def store(version, data):
    """Save an uploaded build and put it on the beta channel.
    Returns an error message, or None."""
    if not VERSION_RE.match(version):
        return "version must look like 1.2.3"
    if not data or len(data) > MAX_SIZE:
        return f"firmware must be 1 to {MAX_SIZE} bytes"
    if data[0] != 0xE9:  # every ESP32 app image starts with this byte
        return "that isn't an ESP32 firmware image"
    os.makedirs(firmware_dir(), exist_ok=True)
    tmp = path_for(version) + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path_for(version))
    with db.connect() as conn:
        conn.execute("INSERT OR REPLACE INTO firmware_releases (version, size, sha256, created_at) "
                     "VALUES (?, ?, ?, ?)", (version, len(data), hashlib.sha256(data).hexdigest(), time.time()))
        conn.execute("INSERT OR REPLACE INTO firmware_channels (name, version) VALUES ('beta', ?)", (version,))
    print(f"Firmware {version} uploaded ({len(data)} bytes), now on beta", flush=True)
    return None


def promote(version, channel="stable"):
    """Put a release on a channel. Returns False if there's no such release."""
    with db.connect() as conn:
        if not conn.execute("SELECT 1 FROM firmware_releases WHERE version = ?", (version,)).fetchone():
            return False
        conn.execute("INSERT OR REPLACE INTO firmware_channels (name, version) VALUES (?, ?)", (channel, version))
    print(f"Firmware {version} now on {channel}", flush=True)
    return True


def channels():
    with db.connect() as conn:
        return {r["name"]: r["version"] for r in conn.execute("SELECT name, version FROM firmware_channels")}


def release(version):
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM firmware_releases WHERE version = ?", (version,)).fetchone()
    return dict(row) if row else None


def set_channel(board_id, channel):
    if channel not in CHANNELS:
        return False
    with db.connect() as conn:
        return conn.execute("UPDATE boards SET channel = ? WHERE id = ?", (channel, board_id)).rowcount == 1


# ---------- what a board should run ----------

def report(board_id, version, failed):
    """Record what the board says it runs (X-Firmware) and which update
    it couldn't install or start (X-Firmware-Failed)."""
    if not version:
        return
    with db.connect() as conn:
        conn.execute("UPDATE boards SET firmware = ?, firmware_failed = ? WHERE id = ?",
                     (version[:20], (failed or None) and failed[:20], board_id))


def wanted(board):
    """The version this board should move to, or None to leave it alone.

    - Old firmware that doesn't report a version can't update itself.
    - A beta board gets the beta release (or stable, before any beta).
    - A release the board couldn't install or start isn't offered again.
    - A development build (USB-flashed, "1.2.3-dev") only moves to a newer
      release, so it isn't overwritten while you work on it; a release
      build follows its channel, which also allows going back."""
    current = board.get("firmware")
    if not current:
        return None
    ch = channels()
    target = (ch.get("beta") or ch.get("stable")) if board.get("channel") == "beta" else ch.get("stable")
    if not target or target == current or target == board.get("firmware_failed"):
        return None
    if current.endswith("-dev"):
        mine = parse(current)
        return target if mine is not None and parse(target) > mine else None
    return target


def good_time(settings, screen_on, paired):
    """Updates restart the board, so they happen when nobody is looking:
    while the screen is off, while it's waiting to be paired, or at
    QUIET_HOUR for a screen that's always on."""
    if not paired or not screen_on:
        return True
    return settings["general"]["screen"] == "always" and clock.local_now().hour == QUIET_HOUR


def offer(board, settings, screen_on, paired):
    """The "update" part of the display reply, or None."""
    version = wanted(board)
    if not version or not good_time(settings, screen_on, paired):
        return None
    rel = release(version)
    if not rel or not os.path.exists(path_for(version)):
        return None
    return {"version": version, "url": f"/api/board/firmware/{version}.bin", "size": rel["size"]}


# ---------- command line ----------

def main(argv):
    if argv[:1] == ["list"]:
        ch = channels()
        with db.connect() as conn:
            for r in conn.execute("SELECT version, size, created_at FROM firmware_releases ORDER BY created_at"):
                on = [name for name, v in ch.items() if v == r["version"]]
                stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["created_at"]))
                print(f"{r['version']:<10} {r['size']:>8} bytes  {stamp}  {' '.join(on)}")
            print()
            for r in conn.execute("SELECT id, name, channel, firmware, firmware_failed FROM boards ORDER BY id"):
                failed = f"  (couldn't install {r['firmware_failed']})" if r["firmware_failed"] else ""
                print(f"{r['id']}  {r['channel']:<6} {r['firmware'] or '?':<12} {r['name']}{failed}")
        return 0
    if len(argv) == 2 and argv[0] == "promote":
        return 0 if promote(argv[1]) else (print(f"no release {argv[1]}") or 1)
    if len(argv) == 3 and argv[0] == "channel":
        return 0 if set_channel(argv[1], argv[2]) else (print("unknown board or channel") or 1)
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
