"""Investments: the value of a Trading 212 account (Invest or Stocks ISA)
and its biggest holdings, from Trading 212's public API.

Keys: a key with its secret (Trading 212's current keys: HTTP Basic auth),
or a key on its own (older keys, as used by Homepage's Trading 212 widget:
sent as the Authorization header).

Security: the API key and secret are the owner's. They are entered on the
settings page (owner only), stored encrypted with secretbox, never shown
again (only their last 4 characters), never logged, and sent only to
Trading 212's own address over HTTPS. Handing the board to someone else
or removing it deletes them. Ask for a key with only the "account" and
"portfolio" permissions (it can't place orders) and, if you can,
restrict it to the server's IP address in Trading 212's settings.

Calls: only while the display is on the screen, cached CACHE_SECONDS per
board (Trading 212 allows the summary once every 5 seconds).

"Today" is the change in the account's profit (realised + unrealised) since
the first look of the day, so buying, selling, deposits and withdrawals
don't count as gains or losses. It's kept in memory: after a server
restart it starts again from that moment ("since 10:42")."""

import hashlib
import time
import unicodedata

import requests

from . import clock, secretbox

HOSTS = {"live": "https://live.trading212.com", "demo": "https://demo.trading212.com"}
SUMMARY = "/api/v0/equity/account/summary"
POSITIONS = "/api/v0/equity/positions"
HEADERS = {"User-Agent": "esp32-board/1.0", "Accept": "application/json"}
CACHE_SECONDS = 60
ERROR_RETRY = 5 * 60   # after a rejected key, don't ask again for a while
SHOWN = 4              # holdings sent to the board
MARKETS_OPEN = 8       # "Today" without "since" when first seen before 08:00
SYMBOLS = {"GBP": "£", "USD": "$"}  # the board's fonts have no €

_CACHE = {}  # board_id -> {"timestamp", "fingerprint", "data" | "error"}
_BASE = {}   # board_id -> {"date", "profit", "at"}: the day's first look


class InvestError(Exception):
    """A problem to show on the board or the settings page (never holds
    the key)."""


class NoPermission(InvestError):
    """The key lacks a permission (403): an account-only key can't see the
    holdings."""


def ready(cfg):
    return bool(cfg.get("key"))


def _fingerprint(cfg):
    return hashlib.sha256(f"{cfg['env']}|{cfg['key']}|{cfg['secret']}".encode()).hexdigest()


def _get(cfg, path):
    key, secret = secretbox.decrypt(cfg["key"]), secretbox.decrypt(cfg["secret"])
    if not key:
        raise InvestError("Add your Trading 212 API key on the settings page")
    # Key + secret: HTTP Basic. A key on its own (older keys): the header itself.
    headers, auth = (HEADERS, (key, secret)) if secret else ({**HEADERS, "Authorization": key}, None)
    try:
        r = requests.get(HOSTS.get(cfg["env"], HOSTS["live"]) + path, headers=headers,
                         auth=auth, timeout=8, allow_redirects=False)
    except requests.RequestException as e:
        print(f"Trading 212: {type(e).__name__}")  # never the request (it has the key)
        raise InvestError("Can't reach Trading 212 just now") from None
    if r.status_code == 401:
        raise InvestError("Trading 212 didn't accept the API key")
    if r.status_code == 403:
        raise NoPermission("The API key needs the Account data and Portfolio permissions")
    if r.status_code == 429:
        raise InvestError("Trading 212 asked to slow down; trying again soon")
    if r.status_code != 200:
        print(f"Trading 212: HTTP {r.status_code} for {path}")
        raise InvestError("Trading 212 isn't answering just now")
    try:
        return r.json()
    except ValueError:
        raise InvestError("Trading 212 sent something unexpected") from None


def fetch(cfg):
    """{"summary", "positions"} straight from Trading 212; raises InvestError.
    positions is None when the key can't see them (no Portfolio permission:
    the account is still shown)."""
    summary = _get(cfg, SUMMARY)
    try:
        positions = _get(cfg, POSITIONS)
    except NoPermission:
        positions = None
    if not isinstance(summary, dict) or not (positions is None or isinstance(positions, list)):
        raise InvestError("Trading 212 sent something unexpected")
    return {"summary": summary, "positions": positions}


def check(cfg):
    """None if the key works, else what's wrong (for the settings page)."""
    try:
        _get(cfg, SUMMARY)
    except InvestError as e:
        return str(e)
    return None


def cached(board_id, cfg):
    """fetch(), cached per board; a changed key starts afresh."""
    fp = _fingerprint(cfg)
    hit = _CACHE.get(board_id)
    if hit and hit["fingerprint"] == fp:
        age = time.time() - hit["timestamp"]
        if "data" in hit and age < CACHE_SECONDS:
            return hit["data"]
        if "error" in hit and age < (ERROR_RETRY if hit.get("permanent") else CACHE_SECONDS):
            raise InvestError(hit["error"])
    try:
        data = fetch(cfg)
    except InvestError as e:
        if hit and hit["fingerprint"] == fp and "data" in hit and "key" not in str(e):
            return hit["data"]  # a blip: keep showing the last figures
        _CACHE[board_id] = {"timestamp": time.time(), "fingerprint": fp, "error": str(e),
                            "permanent": "key" in str(e)}
        raise
    _CACHE[board_id] = {"timestamp": time.time(), "fingerprint": fp, "data": data}
    return data


def forget(board_id):
    _CACHE.pop(board_id, None)
    _BASE.pop(board_id, None)


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else 0.0


def money(amount, currency, sign=False):
    """"£12,345.67", "+£45.10", "-$3.20", "EUR 1,000.00"."""
    symbol = SYMBOLS.get(currency, f"{currency} " if currency else "")
    text = f"{symbol}{abs(amount):,.2f}"
    if sign:
        return ("+" if amount >= 0 else "-") + text
    return ("-" if amount < 0 else "") + text


def pct(value, base):
    if not base:
        return ""
    p = 100 * value / base
    return f"{'+' if p >= 0 else '-'}{abs(p):.1f}%"


def _ascii(s):
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).encode("ascii", "ignore").decode().strip()


def _name(position):
    inst = position.get("instrument") or {}
    name = _ascii(inst.get("name") or "")
    for tail in (" Inc.", " Inc", " Corporation", " Corp.", " Corp", " plc", " PLC", " Ltd", " Limited",
                 " Holdings", " Group", " N.V.", " SE", " S.A.", " AG", " Co."):
        if name.endswith(tail):
            name = name[: -len(tail)].rstrip(" ,")
    return name or (inst.get("ticker") or "?").split("_")[0]


def _today(board_id, profit, now):
    base = _BASE.get(board_id)
    if not base or base["date"] != now.date():
        base = _BASE[board_id] = {"date": now.date(), "profit": profit, "at": now}
    return profit - base["profit"], base["at"]


def get_invest(board_id, settings, now=None):
    """For the board: {"title", "value", "return", "return_pct", "up",
    "today", "today_pct", "today_up", "today_label", "cash", "hidden",
    "items": [{"name", "value", "return_pct", "up"}], "note"}. With
    "hide amounts" ticked every amount is "" (percentages only)."""
    now = now or clock.local_now()
    cfg = settings["invest"]
    out = {"title": "Trading 212" + (" demo" if cfg["env"] == "demo" else ""), "items": [],
           "hidden": cfg["hide"]}
    if not ready(cfg):
        out["note"] = "Add your Trading 212 API key on the settings page"
        return out
    try:
        data = cached(board_id, cfg)
    except InvestError as e:
        out["note"] = str(e)
        return out
    s = data["summary"]
    cur = str(s.get("currency") or "")
    inv, cash = s.get("investments") or {}, s.get("cash") or {}
    value, cost = _num(inv.get("currentValue")), _num(inv.get("totalCost"))
    unrealised, realised = _num(inv.get("unrealizedProfitLoss")), _num(inv.get("realizedProfitLoss"))
    free = _num(cash.get("availableToTrade")) + _num(cash.get("inPies")) + _num(cash.get("reservedForOrders"))
    change, since = _today(board_id, realised + unrealised, now)
    show = (lambda a, sign=False: "") if cfg["hide"] else (lambda a, sign=False: money(a, cur, sign))
    out.update({
        "value": show(value + free),
        "return": show(unrealised, True), "return_pct": pct(unrealised, cost), "up": unrealised >= 0,
        "today": show(change, True), "today_pct": pct(change, value - change),
        "today_up": None if abs(change) < 0.005 else change > 0,
        "today_label": "Today" if since.hour < MARKETS_OPEN else f"Since {since:%H:%M}",
        "cash": show(free),
    })
    if data["positions"] is None:
        out["note"] = "Needs Portfolio access"  # the key's Portfolio permission
        return out
    rows = []
    for p in data["positions"]:
        if not isinstance(p, dict):
            continue
        w = p.get("walletImpact") or {}
        v, c, pl = _num(w.get("currentValue")), _num(w.get("totalCost")), _num(w.get("unrealizedProfitLoss"))
        rows.append((v, {"name": _name(p), "value": show(v), "weight": pct(v, value).lstrip("+"),
                         "return_pct": pct(pl, c), "up": pl >= 0}))
    rows.sort(key=lambda r: -r[0])
    out["items"] = [r[1] for r in rows[:SHOWN]]
    out["count"] = len(rows)
    if not rows:
        out["note"] = "No holdings yet"
    return out


def invest_led(found, settings):
    """Green when up today, red when down; else off."""
    if settings["invest"]["led"] == "off" or found.get("today_up") is None:
        return "off"
    return "green" if found["today_up"] else "red"
