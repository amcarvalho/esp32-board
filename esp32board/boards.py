"""Boards: registration, authenticating their requests, pairing with an
owner, and who can open each board.

A board makes its own 8-character ID and 256-bit secret on first boot.
It registers them once; from then on every request carries both, and the
server only ever stores a hash of the secret. A board without an owner
shows a pairing code; claiming it with that code makes you its owner.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import time

from . import db, secretbox, settings

BOARD_ID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{8}$")  # Crockford base32, as the board makes them
SECRET_RE = re.compile(r"^[0-9a-f]{64}$")
PAIR_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"  # no 0/O, 1/I/L, U
PAIR_SECONDS = 15 * 60  # a pairing code lasts 15 minutes, then changes
UNPAIRED_DAYS = 30      # an unowned board not seen for this long is cleaned up
SAVED_DAYS = 90         # an owner can copy a gone board's settings for this long


def _hash(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


def format_id(board_id):
    return f"{board_id[:4]}-{board_id[4:]}"


def _initial_settings(conn):
    """Defaults, or, for the very first board, the old single-board
    settings (and the Immich details that used to come from the server's
    environment), so the original board keeps its configuration."""
    first = conn.execute("SELECT COUNT(*) FROM boards").fetchone()[0] == 0
    legacy = settings.legacy_settings() if first else None
    s = settings.normalize(legacy)
    if first:
        url = os.getenv("IMMICH_URL", "").rstrip("/")
        key = os.getenv("IMMICH_API_KEY", "")
        if url and key and not s["photo"]["immich_url"]:
            s["photo"]["immich_url"] = url
            s["photo"]["immich_key"] = secretbox.encrypt(key)
    return s, bool(legacy)


def register(board_id, secret):
    """"created", "ok" (already registered with this secret), or
    "invalid" / "taken" (someone else's ID, wrong secret)."""
    if not BOARD_ID_RE.match(board_id or "") or not SECRET_RE.match(secret or ""):
        return "invalid"
    with db.connect() as conn:
        row = conn.execute("SELECT secret_hash FROM boards WHERE id = ?", (board_id,)).fetchone()
        if row:
            return "ok" if hmac.compare_digest(row["secret_hash"], _hash(secret)) else "taken"
        initial, imported = _initial_settings(conn)
        conn.execute(
            "INSERT INTO boards (id, secret_hash, settings, created_at) VALUES (?, ?, ?, ?)",
            (board_id, _hash(secret), json.dumps(initial), time.time()))
    if imported:
        print(f"Board {format_id(board_id)}: imported the previous settings")
    print(f"Board {format_id(board_id)} registered")
    return "created"


def authenticate(board_id, secret):
    """True if this is a registered board and the secret matches."""
    if not board_id or not secret:
        return False
    with db.connect() as conn:
        row = conn.execute("SELECT secret_hash FROM boards WHERE id = ?", (board_id,)).fetchone()
    return bool(row) and hmac.compare_digest(row["secret_hash"], _hash(secret))


def get(board_id):
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM boards WHERE id = ?", (board_id,)).fetchone()
    return dict(row) if row else None


def seen(board_id, via):
    """Record a check-in (when, and over which address)."""
    with db.connect() as conn:
        conn.execute("UPDATE boards SET last_seen_at = ?, last_via = ?, offline_alerted = NULL WHERE id = ?",
                     (time.time(), via if via in ("home", "public") else None, board_id))


def rename(board_id, name):
    with db.connect() as conn:
        conn.execute("UPDATE boards SET name = ? WHERE id = ?", (name.strip()[:40], board_id))


# ---------- ownership ----------

def has_owner(board_id):
    with db.connect() as conn:
        return conn.execute("SELECT 1 FROM members WHERE board_id = ?", (board_id,)).fetchone() is not None


def role(board_id, user_id):
    """"owner", "member" or None."""
    with db.connect() as conn:
        row = conn.execute("SELECT role FROM members WHERE board_id = ? AND user_id = ?",
                           (board_id, user_id)).fetchone()
    return row["role"] if row else None


def for_user(user_id):
    """The boards a person can open, with their role, newest first."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT b.id, b.name, b.settings, b.last_seen_at, b.last_via, m.role FROM boards b "
            "JOIN members m ON m.board_id = b.id WHERE m.user_id = ? ORDER BY m.added_at DESC",
            (user_id,)).fetchall()
    return [dict(r) for r in rows]


def members(board_id):
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT u.id, u.email, m.role FROM members m JOIN users u ON u.id = m.user_id "
            "WHERE m.board_id = ? ORDER BY m.role DESC, u.email", (board_id,)).fetchall()
    return [dict(r) for r in rows]


def add_member(board_id, user_id, member_role="member"):
    with db.connect() as conn:
        conn.execute("INSERT OR IGNORE INTO members (board_id, user_id, role, added_at) VALUES (?, ?, ?, ?)",
                     (board_id, user_id, member_role, time.time()))


def make_owner(board_id, user_id):
    """Hand the board to someone it's shared with; the old owner stays
    on as a member. False if they aren't a member."""
    with db.connect() as conn:
        row = conn.execute("SELECT role FROM members WHERE board_id = ? AND user_id = ?",
                           (board_id, user_id)).fetchone()
        if not row or row["role"] != "member":
            return False
        conn.execute("UPDATE members SET role = 'member' WHERE board_id = ? AND role = 'owner'", (board_id,))
        conn.execute("UPDATE members SET role = 'owner' WHERE board_id = ? AND user_id = ?", (board_id, user_id))
    print(f"Board {format_id(board_id)}: new owner", flush=True)
    return True


def release(board_id):
    """Give the board up: no owner or members, default settings (so no
    Immich key), no name. It shows the pairing screen at its next
    check-in, ready for its next owner."""
    with db.connect() as conn:
        _keep_for_owner(conn, board_id)
        conn.execute("DELETE FROM members WHERE board_id = ?", (board_id,))
        conn.execute("UPDATE boards SET name = '', settings = ?, pair_code = NULL, pair_expires = NULL, flight = NULL "
                     "WHERE id = ?", (json.dumps(settings.normalize(None)), board_id))
    print(f"Board {format_id(board_id)} removed by its owner: back to pairing", flush=True)


def delete(board_id, why):
    """Forget the board entirely: its record, owner, members and settings.
    If it's still running it gets 401 at its next request, registers again
    with the same ID and shows the pairing screen."""
    with db.connect() as conn:
        _keep_for_owner(conn, board_id)
        conn.execute("DELETE FROM members WHERE board_id = ?", (board_id,))
        gone = conn.execute("DELETE FROM boards WHERE id = ?", (board_id,)).rowcount
    if gone:
        print(f"Board {format_id(board_id)} deleted ({why})", flush=True)
    return bool(gone)


def request_reset(board_id):
    """Ask the board to reset itself completely at its next check-in."""
    with db.connect() as conn:
        conn.execute("UPDATE boards SET reset_requested = ? WHERE id = ?", (time.time(), board_id))
    print(f"Board {format_id(board_id)}: factory reset requested", flush=True)


def stale_unpaired(days=UNPAIRED_DAYS):
    """IDs of boards nobody owns that haven't checked in for `days`: most
    likely reset on the board while it was offline, so it has a new ID."""
    cutoff = time.time() - days * 86400
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id FROM boards b WHERE COALESCE(last_seen_at, created_at) < ? "
            "AND NOT EXISTS (SELECT 1 FROM members m WHERE m.board_id = b.id)", (cutoff,)).fetchall()
    return [r["id"] for r in rows]


# ---------- copying settings between boards ----------

def _keep_for_owner(conn, board_id):
    """Before a board is deleted or given away: keep its name and settings
    for its owner, who may want them on a replacement board."""
    row = conn.execute(
        "SELECT m.user_id, b.name, b.settings FROM boards b JOIN members m "
        "ON m.board_id = b.id AND m.role = 'owner' WHERE b.id = ?", (board_id,)).fetchone()
    if row:
        conn.execute("INSERT OR REPLACE INTO saved_settings (user_id, board_id, name, settings, saved_at) "
                     "VALUES (?, ?, ?, ?, ?)", (row["user_id"], board_id, row["name"],
                                                without_invest_key(row["settings"]), time.time()))


def without_invest_key(text):
    """Settings JSON without the owner's own keys (Trading 212's key and
    secret, the Garmin key): they aren't kept after a board goes, nor
    copied to another board."""
    try:
        saved = json.loads(text)
    except (TypeError, ValueError):
        return text
    if not isinstance(saved, dict):
        return text
    if isinstance(saved.get("invest"), dict):
        saved["invest"]["key"] = saved["invest"]["secret"] = ""
    if isinstance(saved.get("running"), dict):
        saved["running"]["key"] = ""
    return json.dumps(saved)


def copy_sources(user_id, board_id):
    """Where this person can copy settings from onto board_id: the other
    boards they own, and their boards that were reset, deleted or given
    away in the last SAVED_DAYS. [{"key", "label", "note"}]; a key is
    "b:<board id>" or "s:<saved id>". Only their own, so nobody copies
    someone else's Immich key."""
    with db.connect() as conn:
        conn.execute("DELETE FROM saved_settings WHERE saved_at < ?", (time.time() - SAVED_DAYS * 86400,))
        owned = conn.execute(
            "SELECT b.id, b.name FROM boards b JOIN members m ON m.board_id = b.id "
            "WHERE m.user_id = ? AND m.role = 'owner' AND b.id != ? ORDER BY m.added_at DESC",
            (user_id, board_id)).fetchall()
        saved = conn.execute("SELECT id, board_id, name, saved_at FROM saved_settings WHERE user_id = ? "
                             "ORDER BY saved_at DESC", (user_id,)).fetchall()
    sources = [{"key": f"b:{r['id']}", "label": r["name"] or f"Board {format_id(r['id'])}", "note": ""}
               for r in owned]
    sources += [{"key": f"s:{r['id']}", "label": r["name"] or f"Board {format_id(r['board_id'])}",
                 "note": "reset or removed " + time.strftime("%-d %b", time.localtime(r["saved_at"]))}
                for r in saved]
    return sources


def source_settings(user_id, key):
    """The saved settings (JSON text) behind a copy_sources key, if it's
    this person's; else None."""
    kind, _, ref = (key or "").partition(":")
    with db.connect() as conn:
        if kind == "b":
            row = conn.execute("SELECT b.settings FROM boards b JOIN members m ON m.board_id = b.id "
                               "WHERE b.id = ? AND m.user_id = ? AND m.role = 'owner'", (ref, user_id)).fetchone()
        elif kind == "s" and ref.isdigit():
            row = conn.execute("SELECT settings FROM saved_settings WHERE id = ? AND user_id = ? AND saved_at >= ?",
                               (int(ref), user_id, time.time() - SAVED_DAYS * 86400)).fetchone()
        else:
            row = None
    return row["settings"] if row else None


def every_board():
    """All boards with their owner, for the admin page."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT b.*, u.email AS owner, "
            "(SELECT COUNT(*) FROM members m2 WHERE m2.board_id = b.id) AS people "
            "FROM boards b LEFT JOIN members m ON m.board_id = b.id AND m.role = 'owner' "
            "LEFT JOIN users u ON u.id = m.user_id ORDER BY b.last_seen_at DESC").fetchall()
    return [dict(r) for r in rows]


def remove_member(board_id, user_id):
    with db.connect() as conn:
        conn.execute("DELETE FROM members WHERE board_id = ? AND user_id = ? AND role != 'owner'",
                     (board_id, user_id))


# ---------- pairing ----------

def format_code(code):
    return f"{code[:4]}-{code[4:]}"


def clean_code(text):
    """What someone typed (any case, dashes, spaces) -> the stored form."""
    return re.sub(r"[^0-9A-Z]", "", (text or "").upper())


def pairing_code(board_id):
    """The code an unowned board shows, made (or renewed) when needed."""
    now = time.time()
    with db.connect() as conn:
        row = conn.execute("SELECT pair_code, pair_expires FROM boards WHERE id = ?", (board_id,)).fetchone()
        if row and row["pair_code"] and (row["pair_expires"] or 0) > now + 60:
            return row["pair_code"]
        code = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(8))
        conn.execute("UPDATE boards SET pair_code = ?, pair_expires = ? WHERE id = ?",
                     (code, now + PAIR_SECONDS, board_id))
    return code


def board_for_code(code):
    """The unowned board showing this code right now, or None."""
    code = clean_code(code)
    if len(code) != 8:
        return None
    with db.connect() as conn:
        row = conn.execute("SELECT id FROM boards WHERE pair_code = ? AND pair_expires > ?",
                           (code, time.time())).fetchone()
    if not row or has_owner(row["id"]):
        return None
    return row["id"]


def claim(code, user_id):
    """Make the person the owner of the board showing this code. Returns
    the board ID, or None if the code is wrong, expired or already used."""
    board_id = board_for_code(code)
    if not board_id:
        return None
    with db.connect() as conn:
        conn.execute("INSERT INTO members (board_id, user_id, role, added_at) VALUES (?, ?, 'owner', ?)",
                     (board_id, user_id, time.time()))
        conn.execute("UPDATE boards SET pair_code = NULL, pair_expires = NULL WHERE id = ?", (board_id,))
    print(f"Board {format_id(board_id)} paired")
    return board_id
