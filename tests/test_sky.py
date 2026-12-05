"""Sky tonight: darkness, the cloud verdict, the Moon, targets in the
directions you can see, the LED, settings and the display reply."""
import os
import sys
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from esp32board import clock, settings, sky
from test_settings import AUTH, BOARD, client, fresh  # noqa: F401

LAT, LON = 51.50853, -0.12574
AFTERNOON = datetime(2026, 12, 5, 15, tzinfo=clock.LOCAL_TZ)


def forecast(cloud=lambda h: 10, rain=0, temp=5, dew=1, wind=8):
    """Hourly forecast for 5-7 Dec; cloud is a function of the local hour."""
    start = datetime(2026, 12, 5)
    times = [start + timedelta(hours=i) for i in range(72)]
    return {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in times],
            "cloud_cover": [cloud(t.hour) for t in times],
            "precipitation_probability": [rain] * 72, "temperature_2m": [temp] * 72,
            "dew_point_2m": [dew] * 72, "wind_speed_10m": [wind] * 72}


def board_settings(**over):
    s = settings.normalize({"sky": over})
    return s


def get(now=AFTERNOON, data=None, **over):
    sky._TARGETS.clear()
    with mock.patch.object(sky, "fetch_forecast", return_value=data if data is not None else forecast()):
        found = sky.get_sky(board_settings(**over), now)
    return found


def test_tonight_is_dusk_to_dawn_and_already_dark_counts_from_now():
    start, end, kind = sky.night(LAT, LON, AFTERNOON)
    assert (start.hour, start.date().day, end.hour, end.date().day, kind) == (17, 5, 5, 6, "astronomical")
    late = AFTERNOON.replace(hour=23)
    assert sky.night(LAT, LON, late)[0] == late
    morning = AFTERNOON.replace(hour=9)
    assert sky.night(LAT, LON, morning)[0].day == 5   # after dawn: tonight
    assert sky.night(LAT, LON, AFTERNOON, until="01")[1].hour == 1


def test_midsummer_london_gets_nautical_darkness_only():
    start, end, kind = sky.night(LAT, LON, datetime(2026, 6, 21, 15, tzinfo=clock.LOCAL_TZ))
    assert kind == "nautical" and start.hour == 23 and end.hour == 2
    assert get(datetime(2026, 6, 21, 15, tzinfo=clock.LOCAL_TZ))["night"]["dark"] == "nautical"
    assert sky.night(78.2, 15.6, datetime(2026, 6, 21, 15, tzinfo=clock.LOCAL_TZ)) is None  # Svalbard


def test_cloud_verdicts_and_led():
    found = get()
    assert found["verdict"] == "Clear all night" and found["status"] == "clear"
    assert sky.sky_led(found, board_settings()) == "green"
    found = get(data=forecast(cloud=lambda h: 10 if h in (22, 23, 0) else 90))
    assert found["verdict"] == "Clear 22:00-01:00" and found["status"] == "clear"
    found = get(data=forecast(cloud=lambda h: 10 if h == 2 else 90))
    assert found["verdict"] == "Brief gap 02:00-03:00" and sky.sky_led(found, board_settings()) == "amber"
    found = get(data=forecast(cloud=lambda h: 95))
    assert found["verdict"] == "Cloudy all night" and sky.sky_led(found, board_settings()) == "red"
    assert get(data=forecast(cloud=lambda h: 50))["verdict"] == "Mostly cloudy"
    assert get(data=forecast(cloud=lambda h: 50), clear_below=50)["verdict"] == "Clear all night"
    assert get(data=forecast(rain=80))["verdict"] == "Mostly cloudy"  # clear-ish, but rain likely
    assert sky.sky_led(get(), board_settings(led="off")) == "off"


def test_details_and_hours():
    found = get(data=forecast(temp=3, dew=2, wind=20))
    assert found["details"] == "Low 3° · wind 20 km/h · dew likely"
    assert found["hours"][0]["h"] == "17" and found["hours"][-1]["h"] == "05"
    assert found["night"]["from"].startswith("17:") and found["night"]["to"].startswith("05:")


def test_no_forecast_still_shows_the_sky():
    sky._TARGETS.clear()
    with mock.patch.object(sky, "fetch_forecast", return_value=None):
        found = sky.get_sky(board_settings(), AFTERNOON)
    assert found["verdict"] == "No cloud forecast" and found["items"]
    assert sky.sky_led(found, board_settings()) == "off"


def test_moon():
    found = get()
    assert found["moon"]["illumination"] < 20 and found["moon"]["text"].startswith("Moon ")
    full = get(datetime(2026, 12, 24, 15, tzinfo=clock.LOCAL_TZ))   # full moon 24 Dec 2026
    assert full["moon"]["illumination"] > 95 and full["note"] == "Bright Moon: a night for narrowband"


def test_targets_follow_the_view():
    west = get(view=["W", "SW"], overhead=False)
    assert west["items"] and all(t["dir"] in ("W", "SW") for t in west["items"])
    assert "Saturn" in [t["name"] for t in west["items"]]
    east = get(view=["E", "SE"], overhead=False)
    assert all(t["dir"] in ("E", "SE") for t in east["items"])
    assert {t["name"] for t in east["items"]} != {t["name"] for t in west["items"]}
    nothing = get(view=[], overhead=False)
    assert nothing["items"] == [] and nothing["empty"]


def test_targets_kinds_altitude_and_limit():
    found = get(view=list(sky.DIRECTIONS))
    assert len(found["items"]) == sky.SHOWN
    assert all(set(t) == {"name", "kind", "best", "alt", "dir", "from", "to"} for t in found["items"])
    planets_only = get(view=list(sky.DIRECTIONS), targets=["planets"])
    assert planets_only["items"] and all(t["kind"] == "planet" for t in planets_only["items"])
    nebulae = get(view=list(sky.DIRECTIONS), targets=["nebulae"])
    names = {n for n, *_ in sky.CATALOGUE if _[1] == "nebulae"}
    assert all(t["name"] in names for t in nebulae["items"])
    high = get(view=list(sky.DIRECTIONS), min_alt=40)
    assert all(t["alt"] >= 40 for t in high["items"])


def test_settings_are_validated():
    s = settings.normalize({"sky": {"view": ["W", "X", "N"], "targets": ["planets", "comets"], "min_alt": 7,
                                    "until": "noon", "clear_below": 99, "led": "x", "brightness": 3}})["sky"]
    assert s["view"] == ["N", "W"] and s["targets"] == ["planets"]
    assert (s["min_alt"], s["until"], s["clear_below"], s["led"], s["brightness"]) == (20, "dawn", 30, "clear", 100)


def test_settings_page_and_display(client):
    import requests
    from test_settings import PAGE, FakeTfl, _form
    assert "Sky tonight" in client.get(PAGE).get_data(as_text=True)
    form = _form(sky_shown="1", sky_view=["S", "SW"], sky_targets=["planets"], sky_min_alt="30",
                 sky_until="02", sky_clear_below="20", sky_brightness="25", sky_night_vision="1", sky_led="off")
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=form).status_code == 302
    s = settings.load_settings(BOARD)
    assert s["sky"]["view"] == ["S", "SW"] and s["sky"]["targets"] == ["planets"] and not s["sky"]["overhead"]
    assert (s["sky"]["min_alt"], s["sky"]["until"], s["sky"]["clear_below"], s["sky"]["brightness"]) == (30, "02", 20, 25)
    assert s["sky"]["night_vision"] and s["sky"]["led"] == "off"

    s["mode"], s["general"]["screen"] = "sky", "always"
    settings.save_settings(BOARD, s)
    sky._TARGETS.clear()
    with mock.patch.object(sky, "fetch_forecast", return_value=forecast()), \
            mock.patch.object(clock, "local_now", return_value=AFTERNOON):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "sky" and body["theme"] == "dark" and body["red"] is True and body["brightness"] == 25
    assert body["verdict"] and body["led"] == "off" and isinstance(body["items"], list)


def test_brightest_first():
    mags = {name: mag for name, *_, mag in sky.CATALOGUE}
    found = get(view=list(sky.DIRECTIONS), targets=["deep_sky", "nebulae"])
    shown = [mags[t["name"]] for t in found["items"]]
    assert len(shown) == sky.SHOWN and shown == sorted(shown)
    with_planets = get(view=list(sky.DIRECTIONS))["items"]
    assert with_planets[0]["kind"] in ("moon", "planet")  # the Moon and planets outshine the rest
