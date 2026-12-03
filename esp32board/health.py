"""Board health: what each board reports in X-Board-Health on every
check-in ("rssi=-58;heap=141000;up=3600;reset=power"), and emailing the
owner when a board stops checking in.

The offline check runs in a background thread (start(), called by
main.py, so not in tests). It waits OFFLINE_AFTER after the server
starts, so a server restart doesn't look like every board going offline.
"""

import json
import threading
import time

from . import boards, db, mailer, settings

OFFLINE_AFTER = 15 * 60
RESETS = {"power": "plugged in", "restart": "restarted itself", "usb": "flashed over USB", "crash": "crashed",
          "watchdog": "froze (watchdog)", "brownout": "power dip", "sleep": "woke from sleep", "other": "other"}
TROUBLE = {"crash", "watchdog", "brownout"}  # worth a second look on the admin page


def parse(header):
    """The header as {"rssi", "heap", "up", "reset"}, keeping only sane values."""
    out = {}
    for part in (header or "").split(";")[:8]:
        key, _, value = part.partition("=")
        key, value = key.strip(), value.strip()
        if key in ("rssi", "heap", "up"):
            try:
                out[key] = int(value)
            except ValueError:
                pass
        elif key == "reset" and value in RESETS:
            out[key] = value
    return out


def record(board_id, header):
    health = parse(header)
    if health:
        with db.connect() as conn:
            conn.execute("UPDATE boards SET health = ? WHERE id = ?", (json.dumps(health), board_id))


def signal(rssi):
    if rssi is None or rssi == 0:
        return None
    return "excellent" if rssi >= -55 else "good" if rssi >= -67 else "fair" if rssi >= -75 else "weak"


def _duration(seconds):
    if seconds < 3600:
        return f"{seconds // 60} min"
    if seconds < 172800:
        return f"{seconds // 3600} h"
    return f"{seconds // 86400} days"


def details(health_json):
    """For the admin page: {"signal", "rssi", "bars" (0-4), "free_kb",
    "uptime", "started", "trouble"}; keys missing when not reported."""
    try:
        h = json.loads(health_json or "{}")
    except ValueError:
        return {}
    out = {}
    if signal(h.get("rssi")):
        out.update(signal=signal(h["rssi"]).capitalize(), rssi=h["rssi"],
                   bars={"excellent": 4, "good": 3, "fair": 2, "weak": 1}[signal(h["rssi"])])
    if "heap" in h:
        out["free_kb"] = h["heap"] // 1024
    if "up" in h:
        out["uptime"] = _duration(h["up"])
    if "reset" in h:
        out.update(started=RESETS[h["reset"]], trouble=h["reset"] in TROUBLE)
    return out


def describe(health_json):
    """One line for the admin page, or ""."""
    try:
        h = json.loads(health_json or "{}")
    except ValueError:
        return ""
    parts = []
    if signal(h.get("rssi")):
        parts.append(f"Wi-Fi {signal(h['rssi'])} ({h['rssi']} dBm)")
    if "heap" in h:
        parts.append(f"{h['heap'] // 1024} KB free")
    if "up" in h:
        parts.append(f"up {_duration(h['up'])}")
    if "reset" in h:
        parts.append(f"last start: {RESETS[h['reset']]}")
    return " · ".join(parts)


def wifi_signal(health_json):
    """"good" etc. for the owner's settings page, or None."""
    try:
        return signal(json.loads(health_json or "{}").get("rssi"))
    except ValueError:
        return None


# ---------- offline alerts ----------

def check(now, started_at, link_for):
    """Email the owner of each board that stopped checking in OFFLINE_AFTER
    ago (once; cleared when it's back). link_for(board_id) -> its page."""
    if now - started_at < OFFLINE_AFTER:
        return []
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT b.id, b.name, b.settings, b.last_seen_at, u.email FROM boards b "
            "JOIN members m ON m.board_id = b.id AND m.role = 'owner' JOIN users u ON u.id = m.user_id "
            "WHERE b.last_seen_at IS NOT NULL AND b.last_seen_at < ? AND b.offline_alerted IS NULL",
            (now - OFFLINE_AFTER,)).fetchall()
    sent = []
    for r in rows:
        with db.connect() as conn:
            conn.execute("UPDATE boards SET offline_alerted = ? WHERE id = ?", (now, r["id"]))
        try:
            wanted = settings.normalize(json.loads(r["settings"]))["general"]["offline_email"]
        except ValueError:
            wanted = True
        label = r["name"] or f"Board {boards.format_id(r['id'])}"
        if not wanted:
            continue
        since = time.strftime("%H:%M on %-d %b", time.localtime(r["last_seen_at"]))
        if mailer.configured():
            mailer.send_offline(r["email"], label, since, link_for(r["id"]))
        else:
            print(f"{label} offline since {since} (email not set up, so the owner isn't told)", flush=True)
        sent.append(r["id"])
    return sent


def start(link_for, interval=60):
    """Run check() every `interval` seconds in a background thread."""
    started_at = time.time()

    def loop():
        while True:
            time.sleep(interval)
            try:
                check(time.time(), started_at, link_for)
            except Exception as e:  # keep the thread alive whatever happens
                print(f"Offline check failed: {e!r}", flush=True)

    threading.Thread(target=loop, name="offline-alerts", daemon=True).start()
