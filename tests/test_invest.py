"""Investments (Trading 212) and the weather screen's second place."""
import json
import os
import sys
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest
import requests
from werkzeug.datastructures import MultiDict

from esp32board import accounts, boards, clock, forms, invest, secretbox, settings, weather
from test_settings import AUTH, BOARD, OWNER, PAGE, FakeTfl, _form, client, fresh, london, sign_in  # noqa: F401

KEY, SECRET = "t212-key-abcd1234", "t212-secret-wxyz9876"
LEGACY = "20554501ZxLegacyKeyOnly9q8w"

SUMMARY = {"id": 1, "currency": "GBP", "totalValue": 11000,
           "cash": {"availableToTrade": 120.5, "inPies": 0, "reservedForOrders": 0},
           "investments": {"currentValue": 11000.0, "totalCost": 10000.0,
                           "realizedProfitLoss": 50.0, "unrealizedProfitLoss": 1000.0}}


def position(name, ticker, value, cost):
    return {"instrument": {"ticker": ticker, "name": name, "isin": "X", "currency": "USD"},
            "quantity": 1, "averagePricePaid": 1, "currentPrice": 1,
            "walletImpact": {"currency": "GBP", "currentValue": value, "totalCost": cost,
                             "unrealizedProfitLoss": value - cost, "fxImpact": None}}


POSITIONS = [position("Apple Inc.", "AAPL_US_EQ", 3000, 2000), position("Nestlé S.A.", "NESN_SW_EQ", 500, 600),
             position("Vanguard S&P 500", "VUSA_EQ", 6000, 5600), position("Tiny plc", "TINY_EQ", 100, 100),
             position("Smallest", "SMOL_EQ", 50, 40)]


class FakeT212:
    """Stands in for requests.get for Trading 212: checks the Basic auth."""

    def __init__(self, status=200, summary=None, positions_status=200):
        self.status, self.summary, self.calls = status, summary or SUMMARY, []
        self.positions_status = positions_status

    def __call__(self, url, headers=None, auth=None, timeout=None, allow_redirects=True, params=None):
        if "trading212" not in url:
            return FakeTfl()(url, params=params, timeout=timeout)
        self.calls.append((url, auth or headers.get("Authorization")))
        resp = mock.Mock()
        ok = auth == (KEY, SECRET) or (auth is None and headers.get("Authorization") == LEGACY)
        resp.status_code = self.status if ok else 401
        if url.endswith(invest.SUMMARY):
            resp.json.return_value = self.summary
        elif url.endswith(invest.POSITIONS):
            resp.json.return_value = POSITIONS
            if ok:
                resp.status_code = self.positions_status
        return resp


@pytest.fixture(autouse=True)
def _clean():
    invest._CACHE.clear()
    invest._BASE.clear()
    yield


def _with_key(env="live", hide=False):
    s = settings.load_settings(BOARD)
    s["invest"].update(key=secretbox.encrypt(KEY), secret=secretbox.encrypt(SECRET), env=env, hide=hide)
    s["mode"] = "invest"
    s["general"]["displays"].append("invest")
    settings.save_settings(BOARD, s)
    return s


def _invest_form(**extra):
    return _form(invest_shown="1", **extra)


# ---------- the key on the settings page ----------

def test_key_is_saved_encrypted_and_never_shown(client):
    fake = FakeT212()
    with mock.patch.object(requests, "get", fake):
        resp = client.post(PAGE, data=_invest_form(invest_key=KEY, invest_secret=SECRET, invest_env="live"))
    assert resp.status_code == 302
    stored = settings.load_settings(BOARD)["invest"]
    assert stored["key"] and stored["key"] != KEY and secretbox.decrypt(stored["key"]) == KEY
    assert secretbox.decrypt(stored["secret"]) == SECRET
    assert fake.calls[0][0] == "https://live.trading212.com/api/v0/equity/account/summary"
    with boards.db.connect() as conn:
        raw = conn.execute("SELECT settings FROM boards WHERE id = ?", (BOARD,)).fetchone()["settings"]
    assert KEY not in raw and SECRET not in raw
    html = client.get(PAGE).get_data(as_text=True)
    assert KEY not in html and SECRET not in html and "••••1234" in html


def test_a_rejected_key_is_not_saved(client):
    with mock.patch.object(requests, "get", FakeT212()):
        resp = client.post(PAGE, data=_invest_form(invest_key="wrong", invest_secret=SECRET))
    assert resp.status_code == 400 and "didn&#39;t accept the API key" in resp.get_data(as_text=True)
    assert settings.load_settings(BOARD)["invest"]["key"] == ""


def test_missing_permission_is_explained(client):
    with mock.patch.object(requests, "get", FakeT212(status=403)):
        resp = client.post(PAGE, data=_invest_form(invest_key=KEY, invest_secret=SECRET))
    assert resp.status_code == 400 and "Portfolio permissions" in resp.get_data(as_text=True)


def test_secret_needs_a_key(client):
    resp = client.post(PAGE, data=_invest_form(invest_secret=SECRET))
    assert resp.status_code == 400 and "not just its secret" in resp.get_data(as_text=True)


def test_an_older_key_on_its_own(client):
    _with_key()  # a key with a secret, replaced by a key-only one
    fake = FakeT212()
    with mock.patch.object(requests, "get", fake):
        assert client.post(PAGE, data=_invest_form(invest_key=LEGACY)).status_code == 302
        stored = settings.load_settings(BOARD)["invest"]
        assert secretbox.decrypt(stored["key"]) == LEGACY and stored["secret"] == ""
        invest._CACHE.clear()
        body = invest.get_invest(BOARD, settings.load_settings(BOARD))
    assert body["value"] == "£11,120.50"
    assert all(cred == LEGACY for _, cred in fake.calls)  # the header itself, not Basic auth


def test_blank_keeps_and_remove_deletes(client):
    _with_key()
    with mock.patch.object(requests, "get", FakeT212()):
        assert client.post(PAGE, data=_invest_form(invest_hide="1")).status_code == 302
    s = settings.load_settings(BOARD)["invest"]
    assert secretbox.decrypt(s["key"]) == KEY and s["hide"]
    assert client.post(PAGE, data=_invest_form(invest_remove="1")).status_code == 302
    s = settings.load_settings(BOARD)["invest"]
    assert s["key"] == "" and s["secret"] == ""


def test_only_the_owner_can_set_the_key(client):
    client.post(PAGE + "/share", data={"email": "partner@example.com"})
    sign_in(client, "partner@example.com")
    html = client.get(PAGE).get_data(as_text=True)
    assert 'name="invest_key"' not in html and "Only the board's owner" in html
    with mock.patch.object(requests, "get", FakeT212()):
        assert client.post(PAGE, data=_invest_form(invest_key=KEY, invest_secret=SECRET)).status_code == 302
    assert settings.load_settings(BOARD)["invest"]["key"] == ""


def test_handing_over_or_removing_the_board_deletes_the_key(client):
    _with_key()
    client.post(PAGE + "/share", data={"email": "partner@example.com"})
    partner = accounts.user_for_email("partner@example.com", create=False)
    assert client.post(f"{PAGE}/members/{partner}/owner").status_code == 302
    assert settings.load_settings(BOARD)["invest"]["key"] == ""


def test_removed_board_keeps_no_key_for_copying(client):
    _with_key()
    assert client.post(PAGE + "/remove").status_code == 200
    with boards.db.connect() as conn:
        for row in conn.execute("SELECT settings FROM saved_settings"):
            assert json.loads(row["settings"])["invest"]["key"] == ""


def test_not_in_the_rotation_by_default(client):
    assert "invest" not in settings.load_settings(BOARD)["general"]["displays"]
    old = {"general": {"displays": ["bus"], "known_displays": [m for m in settings.MODES if m != "invest"]}}
    assert settings.normalize(old)["general"]["displays"] == ["bus"]


# ---------- the display ----------

def test_display_shows_the_account(client):
    _with_key()
    fake = FakeT212()
    with mock.patch.object(requests, "get", fake), \
         mock.patch.object(clock, "local_now", return_value=london(2026, 11, 30, 7, 30)):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "invest" and body["title"] == "Trading 212"
    assert body["value"] == "£11,120.50" and body["cash"] == "£120.50"
    assert (body["return"], body["return_pct"], body["up"]) == ("+£1,000.00", "+10.0%", True)
    assert body["today"] == "+£0.00" and body["today_up"] is None and body["today_label"] == "Today"
    assert body["led"] == "off"
    names = [i["name"] for i in body["items"]]
    assert names == ["Vanguard S&P 500", "Apple", "Nestle", "Tiny"] and body["count"] == 5
    assert body["items"][1] == {"name": "Apple", "value": "£3,000.00", "weight": "27.3%",
                                "return_pct": "+50.0%", "up": True}
    assert body["items"][2]["return_pct"] == "-16.7%" and not body["items"][2]["up"]
    assert all(auth == (KEY, SECRET) for _, auth in fake.calls)
    assert KEY not in json.dumps(body) and SECRET not in json.dumps(body)


def test_today_change_and_led(client):
    s = _with_key()
    s["general"]["screen"] = "always"
    settings.save_settings(BOARD, s)
    with mock.patch.object(requests, "get", FakeT212()), \
         mock.patch.object(clock, "local_now", return_value=london(2026, 11, 30, 9, 5)):
        client.get("/api/board/display", headers=AUTH)
    up = {**SUMMARY, "investments": {**SUMMARY["investments"], "currentValue": 11110.0, "unrealizedProfitLoss": 1110.0}}
    invest._CACHE.clear()
    with mock.patch.object(requests, "get", FakeT212(summary=up)), \
         mock.patch.object(clock, "local_now", return_value=london(2026, 11, 30, 15, 0)):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert (body["today"], body["today_pct"], body["today_up"]) == ("+£110.00", "+1.0%", True)
    assert body["today_label"] == "Since 09:05" and body["led"] == "green"


def test_hidden_amounts(client):
    _with_key(hide=True)
    with mock.patch.object(requests, "get", FakeT212()):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["hidden"] and body["value"] == "" and body["return"] == "" and body["cash"] == ""
    assert body["return_pct"] == "+10.0%" and all(i["value"] == "" for i in body["items"])
    assert "£" not in json.dumps(body, ensure_ascii=False)


def test_cached_between_check_ins(client):
    _with_key()
    fake = FakeT212()
    with mock.patch.object(requests, "get", fake):
        client.get("/api/board/display", headers=AUTH)
        client.get("/api/board/display", headers=AUTH)
    assert len(fake.calls) == 2  # summary + positions, once


def test_no_calls_while_the_screen_is_off(client):
    _with_key()
    s = settings.load_settings(BOARD)
    s["general"]["screen"] = "schedule"
    s["general"]["windows"] = [{"start": "06:00", "end": "07:00", "days": [0, 1, 2, 3, 4, 5, 6]}]
    settings.save_settings(BOARD, s)
    fake = FakeT212()
    with mock.patch.object(requests, "get", fake):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["screen"] == "off" and not fake.calls


def test_bad_key_on_the_board(client):
    s = _with_key()
    s["invest"]["key"] = secretbox.encrypt("old")
    settings.save_settings(BOARD, s)
    with mock.patch.object(requests, "get", FakeT212()):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["note"] == "Trading 212 didn't accept the API key" and body["items"] == []


def test_without_a_key(client):
    s = settings.load_settings(BOARD)
    s["mode"] = "invest"
    s["general"]["displays"].append("invest")
    settings.save_settings(BOARD, s)
    body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["note"].startswith("Add your Trading 212 API key") and body["led"] == "off"


def test_money_format():
    assert invest.money(1234.5, "GBP") == "£1,234.50"
    assert invest.money(-3.2, "USD", sign=True) == "-$3.20"
    assert invest.money(1000, "EUR") == "EUR 1,000.00"


# ---------- weather: the second place ----------

PORTO = {"name": "Porto", "region": "Porto", "country": "Portugal", "lat": 41.14961, "lon": -8.61099}


def test_second_place_from_the_form(client):
    with mock.patch.object(forms, "geocode", return_value=PORTO), \
         mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=_form(weather_second="Porto")).status_code == 302
    assert settings.load_settings(BOARD)["weather"]["second"] == PORTO
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=_form(weather_second="")).status_code == 302
    assert settings.load_settings(BOARD)["weather"]["second"] == {}


def test_hold_switches_between_the_places(client):
    weather._WEATHER_CACHE.clear()
    s = settings.load_settings(BOARD)
    s["mode"], s["weather"]["second"] = "weather", PORTO
    settings.save_settings(BOARD, s)
    with mock.patch.object(requests, "get", FakeTfl()):
        body = client.get("/api/board/display", headers=AUTH).get_json()
        assert (body["title"], body["other"]) == ("London", "Porto")
        assert client.post("/api/board/hold?mode=weather", headers=AUTH).get_json() == \
            {"mode": "weather", "showing": "second", "done": True}
        body = client.get("/api/board/display", headers=AUTH).get_json()
        assert (body["title"], body["other"]) == ("Porto", "London")
        client.post("/api/board/hold?mode=weather", headers=AUTH)
        assert client.get("/api/board/display", headers=AUTH).get_json()["title"] == "London"


def test_hold_without_a_second_place(client):
    s = settings.load_settings(BOARD)
    s["mode"] = "weather"
    settings.save_settings(BOARD, s)
    with mock.patch.object(requests, "get", FakeTfl()):
        assert "other" not in client.get("/api/board/display", headers=AUTH).get_json()
    assert client.post("/api/board/hold?mode=weather", headers=AUTH).get_json()["done"] is False


def test_bad_second_place_is_dropped():
    s = settings.normalize({"weather": {"second": {"name": "X"}, "showing": "second"}})
    assert s["weather"]["second"] == {} and s["weather"]["showing"] == "home"


def test_an_account_only_key_still_shows_the_account(client):
    _with_key()
    with mock.patch.object(requests, "get", FakeT212(positions_status=403)):
        body = invest.get_invest(BOARD, settings.load_settings(BOARD))
    assert body["value"] == "£11,120.50" and body["return_pct"] == "+10.0%"
    assert body["items"] == [] and body["note"] == "Needs Portfolio access"
