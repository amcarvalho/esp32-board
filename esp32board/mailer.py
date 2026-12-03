"""Sending sign-in links by email, through Resend's API.

Set RESEND_API_KEY and EMAIL_FROM (e.g. "ESP32 Board <board@example.com>",
on a domain verified with Resend). Without them the link goes to the
server log instead, as before.

The sign-in page is public, so sending is rate-limited per address and
per visitor: otherwise anyone could use the server to send mail.
"""

import os
from html import escape

import requests

from . import limits

RESEND_URL = "https://api.resend.com/emails"

# (limit, window in seconds)
PER_EMAIL = (3, 15 * 60)
PER_IP = (10, 60 * 60)


def configured():
    return bool(os.getenv("RESEND_API_KEY") and os.getenv("EMAIL_FROM"))


def allow(email, ip, now=None):
    """Record a sign-in request; False if this address or visitor has
    asked for too many links recently."""
    return limits.hit((f"email:{email}", *PER_EMAIL), (f"ip:{ip}", *PER_IP), now=now)


def reset():
    """Forget the rate-limit history (tests)."""
    limits.reset()


def send_sign_in(email, link):
    """Email the sign-in link. Returns True if Resend accepted it."""
    text = (f"Here's your link to sign in to ESP32 Board:\n\n{link}\n\n"
            "It works once, for 15 minutes. If you didn't ask for it, you can ignore this email.")
    html = (f"<p>Here's your link to sign in to ESP32 Board:</p>"
            f'<p><a href="{link}" style="font-size:16px">Sign in</a></p>'
            "<p style=\"color:#666\">It works once, for 15 minutes. "
            "If you didn't ask for it, you can ignore this email.</p>")
    return _send(email, "Your sign-in link", text, html, "Sign-in link")


def send_offline(email, label, since, link):
    """Tell an owner their board stopped checking in."""
    label = escape(label)
    text = (f"{label} hasn't checked in since {since}. It may be unplugged, or its Wi-Fi may be down.\n\n"
            f"Its settings: {link}\n\nYou can turn these emails off on its General tab.")
    html = (f"<p><strong>{label}</strong> hasn't checked in since {since}. "
            "It may be unplugged, or its Wi-Fi may be down.</p>"
            f'<p><a href="{link}">Open its settings</a></p>'
            '<p style="color:#666">You can turn these emails off on its General tab.</p>')
    return _send(email, f"{label} is offline", text, html, "Offline alert")


def _send(email, subject, text, html, what):
    try:
        resp = requests.post(
            RESEND_URL,
            headers={"Authorization": f"Bearer {os.getenv('RESEND_API_KEY')}"},
            json={"from": os.getenv("EMAIL_FROM"), "to": [email], "subject": subject, "text": text, "html": html},
            timeout=10,
        )
    except requests.RequestException as e:
        print(f"Email to {email} failed: {e.__class__.__name__}", flush=True)
        return False
    if resp.status_code >= 300:
        print(f"Email to {email} failed: Resend answered {resp.status_code} {resp.text[:200]}", flush=True)
        return False
    print(f"{what} emailed to {email}", flush=True)
    return True
