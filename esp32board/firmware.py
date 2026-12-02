"""Firmware updates over Wi-Fi.

Every push to main that changes the firmware makes GitHub build and sign
it and upload it here (POST /api/firmware/<version>, with the upload
token). The newest upload becomes the current release, and every board
is offered it at its next check-in (within 15 seconds). Boards report
their version on every check-in (X-Firmware). The board checks the
signature itself, so the server only stores and hands out the files.

Versions are 1.0.<number of commits>, so a later commit is a higher
version. A USB build of a pushed commit reports that same version (so the
upload that follows changes nothing); one with local changes reports
"1.0.<n>-dev". Neither is replaced until a newer release arrives.

Command line (on the server):
    python -m esp32board.firmware list
    python -m esp32board.firmware use 1.0.42     # go back to an older release
"""

import hashlib
import os
import re
import sys
import time

from . import db

VERSION_RE = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,6}$")
# The app partition of the default 8 MB layout; anything bigger can't be installed.
MAX_SIZE = 0x330000


def firmware_dir():
    return os.path.join(os.path.dirname(os.path.abspath(db.DB_FILE)), "firmware")


def path_for(version):
    return os.path.join(firmware_dir(), f"{version}.bin")


def parse(version):
    """"1.0.42" or "1.0.42-dev" -> (1, 0, 42); anything else -> None."""
    base = (version or "").removesuffix("-dev")
    return tuple(int(x) for x in base.split(".")) if VERSION_RE.match(base) else None


# ---------- releases ----------

def store(version, data):
    """Save an uploaded build and make it the current release.
    Returns an error message, or None."""
    if not VERSION_RE.match(version):
        return "version must look like 1.0.42"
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
        _set_current(conn, version)
    print(f"Firmware {version} uploaded ({len(data)} bytes): boards update at their next check-in", flush=True)
    return None


def _set_current(conn, version):
    conn.execute("INSERT OR REPLACE INTO firmware_current (id, version) VALUES (1, ?)", (version,))


def use(version):
    """Make an uploaded release the current one (to go back). False if unknown."""
    with db.connect() as conn:
        if not conn.execute("SELECT 1 FROM firmware_releases WHERE version = ?", (version,)).fetchone():
            return False
        _set_current(conn, version)
    print(f"Firmware {version} is now the current release", flush=True)
    return True


def current():
    with db.connect() as conn:
        row = conn.execute("SELECT version FROM firmware_current WHERE id = 1").fetchone()
    return row["version"] if row else None


def releases():
    """Every uploaded release, newest first."""
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM firmware_releases ORDER BY created_at DESC")]


def release(version):
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM firmware_releases WHERE version = ?", (version,)).fetchone()
    return dict(row) if row else None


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
    - A release the board couldn't install or start isn't offered again.
    - A board ahead of the current release keeps what it has: a USB build
      with local changes ("1.0.42-dev"), or one flashed over USB from a
      commit GitHub hasn't uploaded yet ("1.0.42", not a known release).
    - Otherwise it follows the current release, which also allows going
      back with `use` (an older release it has run before)."""
    have = board.get("firmware")
    target = current()
    if not have or not target or target == have or target == board.get("firmware_failed"):
        return None
    mine, theirs = parse(have), parse(target)
    if mine is None or theirs is None:
        return target
    ahead = mine >= theirs if have.endswith("-dev") else (mine > theirs and not release(have))
    return None if ahead else target


def offer(board):
    """The "update" part of the display reply, or None."""
    version = wanted(board)
    if not version:
        return None
    rel = release(version)
    if not rel or not os.path.exists(path_for(version)):
        return None
    return {"version": version, "url": f"/api/board/firmware/{version}.bin", "size": rel["size"]}


# ---------- command line ----------

def main(argv):
    if argv[:1] == ["list"]:
        now = current()
        with db.connect() as conn:
            for r in conn.execute("SELECT version, size, created_at FROM firmware_releases ORDER BY created_at"):
                stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["created_at"]))
                mark = "  current" if r["version"] == now else ""
                print(f"{r['version']:<10} {r['size']:>8} bytes  {stamp}{mark}")
            print()
            for r in conn.execute("SELECT id, name, firmware, firmware_failed FROM boards ORDER BY id"):
                failed = f"  (couldn't install {r['firmware_failed']})" if r["firmware_failed"] else ""
                print(f"{r['id']}  {r['firmware'] or '?':<12} {r['name']}{failed}")
        return 0
    if len(argv) == 2 and argv[0] == "use":
        return 0 if use(argv[1]) else (print(f"no release {argv[1]}") or 1)
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
