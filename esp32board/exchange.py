"""Exchange rate: one currency in another, today's rate with its change
and the last 30 days as a chart.

Data: the European Central Bank's reference rates (one a working day,
about 16:00 CET), from the Frankfurter API (no key), cached 3 hours per
pair."""

import time
from datetime import date, timedelta

import requests

from . import clock

API = "https://api.frankfurter.dev/v1/{start}..?base={base}&symbols={quote}"
HEADERS = {"User-Agent": "esp32-board/1.0", "Accept": "application/json"}
TTL = 3 * 3600
DAYS = 30

# The currencies the ECB publishes.
CURRENCIES = {
    "GBP": "British pound", "EUR": "Euro", "USD": "US dollar", "INR": "Indian rupee",
    "AUD": "Australian dollar", "BRL": "Brazilian real", "CAD": "Canadian dollar",
    "CHF": "Swiss franc", "CNY": "Chinese yuan", "CZK": "Czech koruna", "DKK": "Danish krone",
    "HKD": "Hong Kong dollar", "HUF": "Hungarian forint", "IDR": "Indonesian rupiah",
    "ILS": "Israeli shekel", "ISK": "Icelandic krona", "JPY": "Japanese yen",
    "KRW": "South Korean won", "MXN": "Mexican peso", "MYR": "Malaysian ringgit",
    "NOK": "Norwegian krone", "NZD": "New Zealand dollar", "PHP": "Philippine peso",
    "PLN": "Polish zloty", "RON": "Romanian leu", "SEK": "Swedish krona",
    "SGD": "Singapore dollar", "THB": "Thai baht", "TRY": "Turkish lira", "ZAR": "South African rand",
}

_CACHE = {}  # (base, quote) -> {"timestamp", "rates": [(date, rate)]}


def rates_for(base, quote, today=None):
    """[(date, rate)] oldest first over the last DAYS days, or None if the
    rates can't be fetched (the last ones fetched if there are any)."""
    key = (base, quote)
    hit = _CACHE.get(key)
    if hit and time.time() - hit["timestamp"] < TTL:
        return hit["rates"]
    today = today or clock.local_now().date()
    start = today - timedelta(days=DAYS + 7)  # a week more: there's always a rate before the 30 days
    try:
        r = requests.get(API.format(start=start.isoformat(), base=base, quote=quote), headers=HEADERS, timeout=8)
        r.raise_for_status()
        raw = r.json().get("rates") or {}
        rates = sorted((date.fromisoformat(d), float(v[quote])) for d, v in raw.items()
                       if isinstance(v, dict) and isinstance(v.get(quote), (int, float)))
    except (requests.RequestException, ValueError, AttributeError, TypeError, KeyError) as e:
        print(f"Exchange rate error: {e}")
        return hit["rates"] if hit else None
    _CACHE[key] = {"timestamp": time.time(), "rates": rates}
    return rates


def _fmt(value, like=None):
    """As many decimals as the rate (or like) needs: four under 10, two under
    1000, none above (1.1834, 106.52, 20,431)."""
    size = value if like is None else like
    if size < 10:
        return f"{value:.4f}"
    if size < 1000:
        return f"{value:.2f}"
    return f"{value:,.0f}"


def get_exchange(settings, today=None):
    """{"base", "quote", "rate", "change", "pct", "up" (true, false or
    absent: no change), "date", "example", "chart" (0-100 per working day,
    oldest first), "low", "high", "note"}."""
    cfg = settings["exchange"]
    base, quote = cfg["base"], cfg["quote"]
    out = {"items": [], "base": base, "quote": quote}
    rates = rates_for(base, quote, today)
    if rates is None:
        out["note"] = "Couldn't reach the exchange rates just now"
        return out
    if not rates:
        out["note"] = "No rates just now"
        return out
    last_day, rate = rates[-1]
    since = last_day - timedelta(days=DAYS)
    recent = [v for d, v in rates if d >= since]
    out.update(rate=_fmt(rate), date=f"{last_day.day} {last_day.strftime('%b')}",
               example=f"100 {base} = {rate * 100:,.2f} {quote}")
    if len(rates) >= 2:
        prev = rates[-2][1]
        diff = rate - prev
        out["change"] = ("+" if diff >= 0 else "-") + _fmt(abs(diff), like=rate)
        out["pct"] = f"{'+' if diff >= 0 else '-'}{abs(diff) / prev * 100:.2f}%"
        if abs(diff) > 1e-9:
            out["up"] = diff > 0
    lo, hi = min(recent), max(recent)
    span = (hi - lo) or 1
    out["chart"] = [round((v - lo) / span * 100) for v in recent]
    out["low"], out["high"] = _fmt(lo), _fmt(hi)
    return out
