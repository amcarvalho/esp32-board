"""SQLite storage: boards, owners, sign-in tokens and sessions.

One file (BOARD_DB_FILE, default /data/board.db), opened per call; WAL
mode so the board's check-ins and the settings page don't block each
other. The schema is created on first use and extended in place.
"""

import os
import sqlite3
import threading
from contextlib import contextmanager

DB_FILE = os.getenv("BOARD_DB_FILE", "/data/board.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS boards (
    id            TEXT PRIMARY KEY,          -- 8 characters, made by the board
    secret_hash   TEXT NOT NULL,             -- sha256 of the board's secret
    name          TEXT NOT NULL DEFAULT '',
    settings      TEXT NOT NULL,             -- JSON, see settings.DEFAULT_SETTINGS
    pair_code     TEXT,                      -- while unowned: the code it shows
    pair_expires  REAL,
    created_at    REAL NOT NULL,
    last_seen_at  REAL,
    last_via      TEXT,                      -- "home" | "public"
    firmware      TEXT,                      -- version it reported last
    firmware_failed TEXT                     -- an update it couldn't install or start
);
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY,
    email       TEXT NOT NULL UNIQUE,        -- lower-case
    created_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS members (           -- who can open a board
    board_id  TEXT NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role      TEXT NOT NULL,                 -- "owner" | "member"
    added_at  REAL NOT NULL,
    PRIMARY KEY (board_id, user_id)
);
CREATE TABLE IF NOT EXISTS login_tokens (      -- emailed sign-in links
    token_hash  TEXT PRIMARY KEY,
    email       TEXT NOT NULL,
    next_url    TEXT NOT NULL DEFAULT '/',
    expires_at  REAL NOT NULL,
    used        INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS firmware_releases (  -- signed builds in <data>/firmware/
    version     TEXT PRIMARY KEY,            -- "1.2.3"
    size        INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    created_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS firmware_current (   -- the release boards should run
    id       INTEGER PRIMARY KEY CHECK (id = 1),
    version  TEXT NOT NULL REFERENCES firmware_releases(version)
);
CREATE TABLE IF NOT EXISTS saved_settings (     -- an owner's board that was reset, deleted or given away
    id        INTEGER PRIMARY KEY,
    user_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    board_id  TEXT NOT NULL,                     -- the board they came from (gone, or someone else's now)
    name      TEXT NOT NULL DEFAULT '',
    settings  TEXT NOT NULL,                     -- as in boards.settings (Immich key still encrypted)
    saved_at  REAL NOT NULL,
    UNIQUE (user_id, board_id)
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at  REAL NOT NULL
);
"""

# Columns added after the first release: (table, column, definition).
# CREATE TABLE IF NOT EXISTS leaves an existing table alone, so these are
# added in place on databases made before them.
COLUMNS = [
    ("boards", "firmware", "TEXT"),
    ("boards", "firmware_failed", "TEXT"),
    ("boards", "reset_requested", "REAL"),   # an admin asked for a factory reset
    ("boards", "health", "TEXT"),            # the board's last X-Board-Health, as JSON
    ("boards", "offline_alerted", "REAL"),   # when its owner was told it went offline
    ("boards", "note", "TEXT"),              # a note on its screen (notes.py), as JSON
    ("boards", "riddle", "TEXT"),            # where it is in the riddles (riddle.py), as JSON
    ("boards", "flight", "TEXT"),            # the flight it's following (flight.py), as JSON
]

_init_lock = threading.Lock()
_initialised = set()  # DB files whose schema has been created


@contextmanager
def connect():
    """A connection that commits on success and closes afterwards."""
    path = DB_FILE  # read at call time, so tests can point it elsewhere
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        if path not in _initialised:
            with _init_lock:
                if path not in _initialised:
                    conn.execute("PRAGMA journal_mode = WAL")
                    conn.executescript(SCHEMA)
                    for table, column, definition in COLUMNS:
                        have = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
                        if column not in have:
                            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                    _initialised.add(path)
        yield conn
        conn.commit()
    finally:
        conn.close()
