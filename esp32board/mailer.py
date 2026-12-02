"""Sending sign-in links by email, through Resend's API.

Set RESEND_API_KEY and EMAIL_FROM (e.g. "ESP32 Board <board@example.com>",
on a domain verified with Resend). Without them the link goes to the
server log instead, as before.

The sign-in page is public, so sending is rate-limited per address and
per visitor: otherwise anyone could use the server to send mail.
"""

import os
import threading
import time

import requests

RESEND_URL = "https://api.resend.com/emails"

# (limit, window in seconds)
PER_EMAIL = (3, 15 * 60)
PER_IP = (10, 60 * 60)

_sent = {}  # key -> list of send times; one worker, so in memory is fine
_lock = threading.Lock()


def configured():
    return bool(os.getenv("RESEND_API_KEY") and os.getenv("EMAIL_FROM"))


def allow(email, ip, now=None):
    """Record a sign-in request; False if this address or visitor has
    asked for too many links recently."""
    now = time.time() if now is None else now
    keys = [(f"email:{email}", PER_EMAIL), (f"ip:{ip}", PER_IP)]
    with _lock:
        for key, (limit, window) in keys:
            recent = [t for t in _sent.get(key, []) if now - t < window]
            _sent[key] = recent
            if len(recent) >= limit:
                return False
        for key, _ in keys:
            _sent[key].append(now)
    return True


def reset():
    """Forget the rate-limit history (tests)."""
    with _lock:
        _sent.clear()


def send_sign_in(email, link):
    """Email the sign-in link. Returns True if Resend accepted it."""
    text = (f"Here's your link to sign in to ESP32 Board:\n\n{link}\n\n"
            "It works once, for 15 minutes. If you didn't ask for it, you can ignore this email.")
    html = (f"<p>Here's your link to sign in to ESP32 Board:</p>"
            f'<p><a href="{link}" style="font-size:16px">Sign in</a></p>'
            "<p style=\"color:#666\">It works once, for 15 minutes. "
            "If you didn't ask for it, you can ignore this email.</p>")
    try:
        resp = requests.post(
            RESEND_URL,
            headers={"Authorization": f"Bearer {os.getenv('RESEND_API_KEY')}"},
            json={"from": os.getenv("EMAIL_FROM"), "to": [email], "subject": "Your sign-in link",
                  "text": text, "html": html},
            timeout=10,
        )
    except requests.RequestException as e:
        print(f"Email to {email} failed: {e.__class__.__name__}", flush=True)
        return False
    if resp.status_code >= 300:
        print(f"Email to {email} failed: Resend answered {resp.status_code} {resp.text[:200]}", flush=True)
        return False
    print(f"Sign-in link emailed to {email}", flush=True)
    return True
