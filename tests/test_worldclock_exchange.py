"""World clocks (offsets from the server, time on the board) and the
exchange rate (ECB rates via Frankfurter, cached)."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from datetime import datetime
from unittest import mock

import pytest
import requests

from esp32board import clock, exchange, settings, worldclock
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401


def show(mode, **cfg):
    s = settings.load_settings(BOARD)
    s["mode"], s["general"]["screen"] = mode, "always"
    s[mode].update(cfg)
    settings.save_settings(BOARD, s)


def at(*args):
    return mock.patch.object(clock, "local_now", return_value=datetime(*args, tzinfo=clock.LOCAL_TZ))


# ---------- world clocks ----------

def test_world_clocks_send_each_citys_offset_in_winter_and_summer(client):
    show("worldclock")
    with at(2026, 12, 14, 9, 0):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "worldclock" and body["led"] == "off" and body["theme"] == "dark" and body["hours"] == 24
    assert [{k: i[k] for k in ("name", "offset", "diff")} for i in body["items"]] == [{"name": "London", "offset": 0, "diff": "Same as UK"},
                             {"name": "Dubai", "offset": 240, "diff": "+4 h"},
                             {"name": "Bangalore", "offset": 330, "diff": "+5 h 30"}]
    show("worldclock", cities=["new_york", "london"], hours=12)
    with at(2026, 7, 1, 9, 0):  # British Summer Time and US daylight time
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["hours"] == 12
    assert [{k: i[k] for k in ("name", "offset", "diff")} for i in body["items"]] == [{"name": "New York", "offset": -240, "diff": "-5 h"},
                             {"name": "London", "offset": 60, "diff": "Same as UK"}]


def test_world_clocks_send_sunrise_and_sunset_there():
    def mins(t):
        return int(t[:2]) * 60 + int(t[3:])

    def sun(city, *when):
        s = settings.normalize({"worldclock": {"cities": [city]}})
        item = worldclock.get_worldclock(s, datetime(*when, tzinfo=clock.LOCAL_TZ))["items"][0]
        return mins(item["sunrise"]), mins(item["sunset"])

    def near(got, rise, sett):
        return abs(got[0] - mins(rise)) <= 4 and abs(got[1] - mins(sett)) <= 4

    assert near(sun("london", 2026, 12, 21, 12), "08:04", "15:53")
    assert near(sun("london", 2026, 6, 21, 12), "04:43", "21:21")
    for city in worldclock.CITIES:  # always a morning and an evening, either side of the date line
        for month in (1, 4, 7, 10):
            for hour in (1, 12, 23):
                rise, sett = sun(city, 2026, month, 1, hour)
                assert 4 * 60 < rise < 9 * 60 and 15 * 60 < sett < 22 * 60 + 30, (city, month, rise, sett)


def test_world_clocks_settings(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
        assert 'name="worldclock_city_4"' in html and ">Bangalore<" in html
        form = _form(worldclock_city_1="tokyo", worldclock_city_2="", worldclock_city_3="tokyo",
                     worldclock_city_4="sydney", worldclock_hours="12")
        assert client.post(PAGE, data=form).status_code == 302
        assert settings.load_settings(BOARD)["worldclock"]["cities"] == ["tokyo", "sydney"]
        assert settings.load_settings(BOARD)["worldclock"]["hours"] == 12
        r = client.post(PAGE, data=_form(worldclock_city_1="", worldclock_city_2=""))
        assert "Pick at least one city" in r.get_data(as_text=True)
    assert settings.normalize({"worldclock": {"cities": ["atlantis", "paris", "paris", "rome", "lisbon", "tokyo", "sydney", "london"],
                                              "hours": 13}})["worldclock"] == \
        {"cities": ["paris", "lisbon", "tokyo", "sydney"], "hours": 24, "theme": "dark"}
    assert settings.normalize({"worldclock": {"cities": []}})["worldclock"]["cities"] == ["london"]


# ---------- exchange rate ----------

RATES = {"amount": 1.0, "base": "GBP", "start_date": "2026-11-06", "end_date": "2026-12-11",
         "rates": {"2026-11-06": {"EUR": 1.1500},    # before the 30 days: not in the chart
                   "2026-11-13": {"EUR": 1.1600},
                   "2026-12-01": {"EUR": 1.1900},
                   "2026-12-10": {"EUR": 1.1813},
                   "2026-12-11": {"EUR": 1.1834}}}


class FakeECB:
    def __init__(self, body=RATES, fail=False):
        self.body, self.fail, self.urls = body, fail, []

    def __call__(self, url, **kw):
        self.urls.append(url)
        if self.fail:
            raise requests.ConnectionError("down")
        r = mock.Mock(status_code=200)
        r.json = lambda: self.body
        r.raise_for_status = lambda: None
        return r


@pytest.fixture(autouse=True)
def _empty():
    exchange._CACHE.clear()
    yield


def test_exchange_rate_with_change_and_chart(client):
    show("exchange")
    fake = FakeECB()
    with at(2026, 12, 13, 10, 0), mock.patch.object(requests, "get", fake):
        body = client.get("/api/board/display", headers=AUTH).get_json()
        client.get("/api/board/display", headers=AUTH)
    assert body["mode"] == "exchange" and body["led"] == "off"
    assert (body["base"], body["quote"], body["rate"], body["date"]) == ("GBP", "EUR", "1.1834", "11 Dec")
    assert (body["change"], body["pct"], body["up"]) == ("+0.0021", "+0.18%", True)
    assert body["example"] == "100 GBP = 118.34 EUR"
    assert body["chart"] == [0, 100, 71, 78] and (body["low"], body["high"]) == ("1.1600", "1.1900")
    assert len(fake.urls) == 1 and "2026-11-06..?base=GBP&symbols=EUR" in fake.urls[0]


def test_exchange_rate_down_and_unreachable(client):
    show("exchange", base="EUR", quote="JPY")
    down = {"rates": {"2026-12-10": {"JPY": 182.40}, "2026-12-11": {"JPY": 181.95}}}
    with at(2026, 12, 13, 10, 0), mock.patch.object(requests, "get", FakeECB(down)):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert (body["rate"], body["change"], body["pct"], body["up"]) == ("181.95", "-0.45", "-0.25%", False)
    exchange._CACHE.clear()
    with at(2026, 12, 13, 10, 0), mock.patch.object(requests, "get", FakeECB(fail=True)):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["note"] == "Couldn't reach the exchange rates just now" and "rate" not in body


def test_exchange_settings(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
        assert 'name="exchange_base"' in html and "INR · Indian rupee" in html
        assert client.post(PAGE, data=_form(exchange_base="USD", exchange_quote="INR")).status_code == 302
        ex = settings.load_settings(BOARD)["exchange"]
        assert (ex["base"], ex["quote"]) == ("USD", "INR")
        r = client.post(PAGE, data=_form(exchange_base="USD", exchange_quote="USD"))
        assert "Pick two different currencies" in r.get_data(as_text=True)
    assert settings.normalize({"exchange": {"base": "XXX", "quote": "GBP"}})["exchange"] == \
        {"base": "GBP", "quote": "EUR", "theme": "dark"}
