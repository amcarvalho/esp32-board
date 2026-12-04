"""Notes: a short message anyone with the board sends from its page. It
takes over the screen (and flashes the LED) until someone presses BOOT,
it's removed on the page, or NOTE_HOURS pass."""

import json
import time
from datetime import datetime

from . import clock, db

MAX_TEXT = 140
MAX_FROM = 24
NOTE_HOURS = 24
# Per person: plenty for chatting, not for flooding a board.
PER_PERSON = (20, 3600)

# The board's fonts cover Latin-1; swap common typography for plain
# characters and drop the rest (emoji).
_PLAIN = {"‘": "'", "’": "'", "‚": "'", "“": '"', "”": '"', "„": '"', "–": "-", "—": "-",
          "…": "...", "•": "·", "€": "EUR", " ": " "}


def clean(text, limit):
    text = "".join(_PLAIN.get(c, c) for c in text)
    text = "".join(c for c in text if ord(c) < 256 and (c.isprintable() or c == "\n"))
    text = " ".join(text.split())  # one line: the board wraps it
    return text[:limit].strip()


def send(board_id, text, sender="", wake=True, now=None):
    note = {"text": text, "from": sender, "wake": bool(wake), "sent_at": time.time() if now is None else now}
    with db.connect() as conn:
        conn.execute("UPDATE boards SET note = ? WHERE id = ?", (json.dumps(note), board_id))
    return note


def clear(board_id):
    with db.connect() as conn:
        conn.execute("UPDATE boards SET note = NULL WHERE id = ?", (board_id,))


def current(board_id, now=None):
    """The board's note, or None (an expired one is removed)."""
    with db.connect() as conn:
        row = conn.execute("SELECT note FROM boards WHERE id = ?", (board_id,)).fetchone()
    if not row or not row["note"]:
        return None
    try:
        note = json.loads(row["note"])
    except ValueError:
        note = None
    now = time.time() if now is None else now
    if not isinstance(note, dict) or now - note.get("sent_at", 0) > NOTE_HOURS * 3600:
        clear(board_id)
        return None
    return note


def for_board(note):
    """What the board draws: {"text", "from", "time"} (UK time sent)."""
    sent = datetime.fromtimestamp(note["sent_at"], clock.LOCAL_TZ)
    return {"text": note["text"], "from": note.get("from", ""), "time": sent.strftime("%H:%M")}
