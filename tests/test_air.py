"""Pollen (mode "air"): today's pollen, its headline and the LED; and the
DAQI still sent for the first firmware with this display."""
import os
import sys
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from esp32board import air, clock, settings
from test_settings import AUTH, BOARD, client, fresh  # noqa: F401

NOW = datetime(2026, 5, 20, 9, 30, tzinfo=clock.LOCAL_TZ)
START = datetime(2026, 5, 19)


def hourly(**over):
    """Yesterday to tomorrow (72 hours): clean air and no pollen, unless
    over gives a key a value or a function of the hour index."""
    times = [(START + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(72)]
    data = {"time": times}
    base = {"pm2_5": 5, "pm10": 8, "nitrogen_dioxide": 20, "ozone": 30, "sulphur_dioxide": 2,
            "grass_pollen": 0, "birch_pollen": 0, "alder_pollen": 0, "olive_pollen": 0,
            "mugwort_pollen": 0, "ragweed_pollen": 0}
    base.update(over)
    for key, value in base.items():
        data[key] = [value(i) if callable(value) else value for i in range(72)]
    return data


def get(data, now=NOW, led="air"):
    s = settings.normalize({"air": {"led": led}})
    air._CACHE.clear()
    with mock.patch.object(air, "fetch", return_value=data):
        found = air.get_air(s, now)
    return found, air.air_led(found, s)


def test_no_pollen_is_green():
    found, led = get(hourly())
    assert found["headline"] == "No pollen today" and found["level"] == 0 and led == "green"
    assert found["aqi"] == {"index": 1, "band": "Low", "main": "PM2.5", "advice": "Good day to be outside"}
    assert len(found["hours"]) == 24 and found["start"] == 9 and found["title"] == "London"
    assert found["peak"] == {"index": 1, "at": "now"}


def test_bands_and_main_pollutant():
    # NO2 is hourly: 210 µg/m³ is index 4 (Moderate), amber.
    found, led = get(hourly(nitrogen_dioxide=210))
    assert (found["aqi"]["index"], found["aqi"]["band"], found["aqi"]["main"]) == (4, "Moderate", "NO2")
    assert led == "green"  # the LED follows pollen now
    # PM2.5 is a 24-hour mean: 60 µg/m³ all day is index 8 (High).
    found, led = get(hourly(pm2_5=60))
    assert (found["aqi"]["index"], found["aqi"]["band"]) == (8, "High")
    assert get(hourly(ozone=300))[0]["aqi"]["band"] == "Very high"


def test_running_means_smooth_a_spike():
    # One hour of 80 µg/m³ PM2.5 in an otherwise clean day barely moves the 24-hour mean.
    now_index = 24 + 9
    found, _ = get(hourly(pm2_5=lambda i: 80 if i == now_index else 5))
    assert found["aqi"]["index"] == 1


def test_next_24_hours_and_peak():
    now_index = 24 + 9
    found, _ = get(hourly(nitrogen_dioxide=lambda i: 300 if i == now_index + 5 else 20))
    assert found["hours"][5] == 5 and found["hours"][0] == 1
    assert found["peak"] == {"index": 5, "at": "14:00"}


def test_pollen_levels_and_hay_fever():
    found, led = get(hourly(grass_pollen=lambda i: 60 if 24 <= i < 48 else 0, birch_pollen=10))
    assert found["pollen"] == [{"name": "Grass", "level": 3, "word": "High"},
                               {"name": "Trees", "level": 1, "word": "Low"},
                               {"name": "Weeds", "level": 0, "word": "None"}]
    assert found["level"] == 3 and found["headline"] == "High grass pollen" and led == "red"
    assert found["aqi"]["advice"] == "Hay fever likely today"
    found, led = get(hourly(grass_pollen=35, birch_pollen=50))
    assert found["headline"] == "Moderate grass and tree pollen" and led == "amber"
    assert get(hourly(mugwort_pollen=3))[0]["headline"] == "Low weed pollen"


def test_no_pollen_forecast_outside_europe():
    found, _ = get(hourly(grass_pollen=None, birch_pollen=None, alder_pollen=None, olive_pollen=None,
                          mugwort_pollen=None, ragweed_pollen=None))
    assert found["pollen"] is None and found["headline"] == "Pollen isn't forecast here"
    assert get(hourly(grass_pollen=None, birch_pollen=None, alder_pollen=None, olive_pollen=None,
                      mugwort_pollen=None, ragweed_pollen=None))[1] == "off"


def test_no_data_is_a_note_and_led_off():
    found, led = get(None)
    assert found["note"] and "aqi" not in found and led == "off"
    found, led = get(hourly(), now=NOW + timedelta(days=5))  # the hour isn't in the data
    assert found["note"] and led == "off"
    assert get(hourly(grass_pollen=200), led="off")[1] == "off"


def test_fetch_is_cached_and_falls_back(monkeypatch):
    calls = []

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"hourly": hourly()}

    def fake_get(url, params, headers, timeout):
        calls.append(params)
        return Reply()

    air._CACHE.clear()
    monkeypatch.setattr(air.requests, "get", fake_get)
    assert air.fetch(51.5, -0.1)["time"][0] == "2026-05-19T00:00"
    air.fetch(51.5, -0.1)
    assert len(calls) == 1 and calls[0]["past_days"] == 1 and "grass_pollen" in calls[0]["hourly"]

    def broken(*a, **k):
        raise air.requests.ConnectionError("down")

    monkeypatch.setattr(air.requests, "get", broken)
    air._CACHE[(51.5, -0.1)]["timestamp"] = 0  # stale: tries again, keeps the old data
    assert air.fetch(51.5, -0.1)["time"][0] == "2026-05-19T00:00"
    assert air.fetch(1, 2) is None


def test_display_reply(client):
    s = settings.load_settings(BOARD)
    s["mode"], s["general"]["screen"] = "air", "always"
    settings.save_settings(BOARD, s)
    air._CACHE.clear()
    with mock.patch.object(air, "fetch", return_value=hourly(grass_pollen=35)), \
            mock.patch.object(clock, "local_now", return_value=NOW):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "air" and body["theme"] == "light" and body["items"] == []
    assert body["headline"] == "Moderate grass pollen" and body["led"] == "amber" and body["title"] == "London"


def test_settings_page_saves_the_led(client):
    import requests
    from test_settings import PAGE, FakeTfl, _form
    assert "🌼 Pollen" in client.get(PAGE).get_data(as_text=True)
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=_form(air_led="off", air_theme="dark")).status_code == 302
    s = settings.load_settings(BOARD)
    assert (s["air"]["led"], s["air"]["theme"]) == ("off", "dark")
    assert settings.normalize({"air": {"led": "bogus"}})["air"]["led"] == "air"
