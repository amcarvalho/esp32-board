"""People: email sign-in links and sessions. No passwords anywhere.

Signing in: enter your email, get a one-use link valid for 15 minutes,
and opening it starts a 30-day session (an HttpOnly cookie). Until email
sending exists, the link is written to the server log.
"""

import hashlib
import re
import secrets
import time

from . import db

LINK_SECONDS = 15 * 60
SESSION_SECONDS = 30 * 24 * 3600
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def clean_email(email):
    email = (email or "").strip().lower()
    return email if EMAIL_RE.match(email) and len(email) <= 254 else None


def user_for_email(email, create=True):
    """The person's user ID (created on first use when create=True)."""
    email = clean_email(email)
    if not email:
        return None
    with db.connect() as conn:
        row = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if row:
            return row["id"]
        if not create:
            return None
        return conn.execute("INSERT INTO users (email, created_at) VALUES (?, ?)",
                            (email, time.time())).lastrowid


def email_of(user_id):
    with db.connect() as conn:
        row = conn.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()
    return row["email"] if row else None


def safe_next(url):
    """Only redirect within this site."""
    # Browsers treat a backslash after the first slash as a slash: another site.
    ok = url and url.startswith("/") and not url.startswith("//") and "\\" not in url
    return url if ok else "/"


def make_login_token(email, next_url="/"):
    token = secrets.token_urlsafe(32)
    with db.connect() as conn:
        conn.execute("INSERT INTO login_tokens (token_hash, email, next_url, expires_at) VALUES (?, ?, ?, ?)",
                     (_hash(token), clean_email(email), safe_next(next_url), time.time() + LINK_SECONDS))
    return token


def use_login_token(token):
    """(user_id, next_url) for a valid, unused, unexpired link, else None.
    The link works once."""
    with db.connect() as conn:
        row = conn.execute("SELECT email, next_url, expires_at, used FROM login_tokens WHERE token_hash = ?",
                           (_hash(token or ""),)).fetchone()
        if not row or row["used"] or row["expires_at"] < time.time():
            return None
        conn.execute("UPDATE login_tokens SET used = 1 WHERE token_hash = ?", (_hash(token),))
    return user_for_email(row["email"]), row["next_url"]


def start_session(user_id):
    token = secrets.token_urlsafe(32)
    with db.connect() as conn:
        conn.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                     (_hash(token), user_id, time.time() + SESSION_SECONDS))
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
    return token


def user_for_session(token):
    if not token:
        return None
    with db.connect() as conn:
        row = conn.execute("SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?",
                           (_hash(token), time.time())).fetchone()
    return row["user_id"] if row else None


def end_session(token):
    with db.connect() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash(token or ""),))
