import json
import os
import sys
from unittest import mock

import pytest
from werkzeug.datastructures import MultiDict

# Ensure repository root is on sys.path so `import main` works in CI
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import main


def _line(line_id, name, severity, desc="Good Service"):
    return {"id": line_id, "name": name,
            "lineStatuses": [{"statusSeverity": severity, "statusSeverityDescription": desc}]}


def _arrival(route, minutes, dest="Somewhere"):
    return {"lineName": route, "destinationName": dest, "timeToStation": minutes * 60}


class FakeTfl:
    """Stands in for requests.get: answers by URL path."""

    def __init__(self, arrivals=(), lines=(), stop_ok=True):
        self.arrivals, self.lines, self.stop_ok = list(arrivals), list(lines), stop_ok

    def __call__(self, url, params=None, timeout=None):
        path = url[len(main.TFL_API):]
        resp = mock.Mock()
        resp.raise_for_status.return_value = None
        resp.ok, resp.status_code = True, 200
        if url == main.WEATHER_API:
            resp.json.return_value = forecast()
        elif url == main.GEOCODING_API:
            resp.json.return_value = {"results": [
                {"name": "London", "admin1": "England", "country": "United Kingdom",
                 "country_code": "GB", "latitude": 51.50853, "longitude": -0.12574},
                {"name": "London", "admin1": "Ontario", "country": "Canada",
                 "country_code": "CA", "latitude": 42.98339, "longitude": -81.23304},
            ] if params["name"].lower() == "london" else []}
        elif path.endswith("/Arrivals"):
            resp.json.return_value = self.arrivals
        elif path.startswith("/Line/"):
            wanted = path.split("/")[2].split(",")
            resp.json.return_value = [l for l in self.lines if l["id"] in wanted]
        elif path.startswith("/StopPoint/"):
            if self.stop_ok:
                resp.json.return_value = {"commonName": "Clapham Common Station", "indicator": "Stop K"}
            else:
                resp.ok, resp.status_code = False, 404
        return resp


from datetime import datetime, timezone

# Monday 30 Nov 2026, 07:30 in London: inside the default screen window.
MONDAY_0730 = datetime(2026, 11, 30, 7, 30, tzinfo=main.LOCAL_TZ)


def london(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=main.LOCAL_TZ)


@pytest.fixture
def client(tmp_path):
    main._TFL_CACHE.clear()
    with mock.patch.object(main, "SETTINGS_FILE", str(tmp_path / "data" / "settings.json")), \
         mock.patch.object(main, "_local_now", return_value=MONDAY_0730):
        yield main.app.test_client()


def forecast(today_rain=10, tomorrow_rain=80, today_feel=12.0, tomorrow_feel=3.0):
    """Two days of Open-Meteo data: today dry and mild, tomorrow wet and cold."""
    hours = [f"2026-11-{d}T{h:02d}:00" for d in (29, 30) for h in range(24)]
    temp = [10.0 + (h % 24) / 4 for h in range(48)]
    feel = [today_feel] * 24 + [tomorrow_feel] * 24
    rain = [today_rain] * 24 + [tomorrow_rain] * 24
    code = [2] * 24 + [61] * 24
    return {
        "utc_offset_seconds": 0,
        "daily": {
            "time": ["2026-11-29", "2026-11-30"], "weather_code": [2, 61],
            "temperature_2m_max": [15.6, 9.2], "temperature_2m_min": [8.4, 4.0],
            "precipitation_probability_max": [today_rain, tomorrow_rain],
            "precipitation_sum": [0.0, 4.2], "wind_speed_10m_max": [12.0, 30.0],
            "wind_gusts_10m_max": [20.0, 45.0], "uv_index_max": [1.0, 0.5],
        },
        "hourly": {"time": hours, "temperature_2m": temp, "apparent_temperature": feel,
                   "precipitation_probability": rain, "weather_code": code,
                   # Today: 2mm overnight only (shouldn't count); tomorrow: 0.3mm/h all day.
                   "precipitation": [2.0 if h < 5 else 0.0 for h in range(24)] + [0.3] * 24},
    }


def _form(**overrides):
    form = {
        "mode": "bus", "stop_id": "490007938F", "results": "5",
        "led_route": "219", "red_within": "3", "amber_within": "5",
        "line0": "northern", "line1": "victoria", "line2": "district", "led_line": "northern",
    }
    form.update(overrides)
    return form


# ---------- settings & form ----------

def test_defaults(client):
    s = main.load_settings()
    assert s["mode"] == "bus"
    assert s["tube"]["lines"] == ["northern", "victoria", "district"]
    assert s["tube"]["led_line"] == "northern"


def test_legacy_mode_file_is_read(client):
    os.makedirs(os.path.dirname(main.SETTINGS_FILE))
    with open(os.path.join(os.path.dirname(main.SETTINGS_FILE), "mode.json"), "w") as f:
        json.dump({"mode": "tube"}, f)
    assert main.get_mode() == "tube"


def test_corrupt_settings_fall_back_to_defaults(client):
    os.makedirs(os.path.dirname(main.SETTINGS_FILE))
    with open(main.SETTINGS_FILE, "w") as f:
        f.write("not json")
    assert main.load_settings() == main.DEFAULT_SETTINGS


def test_form_renders_all_sections(client):
    with mock.patch.object(main.requests, "get", FakeTfl()):
        html = client.get("/").get_data(as_text=True)
    for needle in ('value="bus"', 'value="tube"', 'name="stop_id"', 'name="led_route"',
                   'name="line0"', 'name="led_line"', "Update board"):
        assert needle in html


def test_saving_form_stores_everything(client):
    with mock.patch.object(main.requests, "get", FakeTfl()):
        resp = client.post("/", data=_form(mode="tube", led_route="57", line1="", line2="central",
                                           led_line="central", red_within="2", amber_within="6"))
        assert resp.status_code == 302
        assert "Saved." in client.get(resp.headers["Location"]).get_data(as_text=True)
    s = main.load_settings()
    assert s["mode"] == "tube"
    assert s["bus"] == {"stop_id": "490007938F", "results": 5, "led_route": "57",
                        "red_within": 2, "amber_within": 6}
    assert s["tube"] == {"lines": ["northern", "central"], "led_line": "central"}


@pytest.mark.parametrize("overrides,message", [
    ({"mode": "tram"}, "Pick a display."),
    ({"red_within": "x"}, "Red must be a whole number"),
    ({"red_within": "6", "amber_within": "5"}, "Amber should be at least"),
    ({"line0": "", "line1": "", "line2": ""}, "Pick at least one tube line."),
    ({"stop_id": ""}, "Enter a bus stop ID."),
])
def test_invalid_form_saves_nothing(client, overrides, message):
    with mock.patch.object(main.requests, "get", FakeTfl()):
        resp = client.post("/", data=_form(**overrides))
    assert resp.status_code == 400
    assert message in resp.get_data(as_text=True)
    assert not os.path.exists(main.SETTINGS_FILE)


def test_unknown_stop_rejected(client):
    with mock.patch.object(main.requests, "get", FakeTfl(stop_ok=False)):
        resp = client.post("/", data=_form(stop_id="NOPE"))
    assert resp.status_code == 400
    assert "know a stop with ID NOPE" in resp.get_data(as_text=True)


# ---------- board API ----------

def test_next_mode_cycles(client):
    assert client.post("/mode/next").get_json() == {"mode": "tube"}
    assert client.post("/mode/next").get_json() == {"mode": "weather"}
    assert client.post("/mode/next").get_json() == {"mode": "bus"}
    assert main.get_mode() == "bus"


@pytest.mark.parametrize("minutes,led", [(2, "red"), (3, "red"), (5, "amber"), (9, "green")])
def test_bus_led_follows_configured_route(client, minutes, led):
    main.save_settings({**main.DEFAULT_SETTINGS,
                        "bus": {**main.DEFAULT_SETTINGS["bus"], "stop_id": "X", "led_route": "219"}})
    tfl = FakeTfl(arrivals=[_arrival("57", 1), _arrival("219", minutes), _arrival("219", minutes + 10)])
    with mock.patch.object(main.requests, "get", tfl):
        body = client.get("/display").get_json()
    assert body["mode"] == "bus"
    assert body["led"] == led


def test_bus_led_green_when_route_not_coming(client):
    main.save_settings({**main.DEFAULT_SETTINGS,
                        "bus": {**main.DEFAULT_SETTINGS["bus"], "stop_id": "X", "led_route": "219"}})
    with mock.patch.object(main.requests, "get", FakeTfl(arrivals=[_arrival("57", 1)])):
        assert client.get("/display").get_json()["led"] == "green"


def test_tube_display_order_colour_and_led(client):
    main.save_settings({**main.DEFAULT_SETTINGS, "mode": "tube",
                        "tube": {"lines": ["victoria", "district"], "led_line": "northern"}})
    tfl = FakeTfl(lines=[
        _line("district", "District", 10),
        _line("victoria", "Victoria", 10),
        _line("northern", "Northern", 6, "Severe Delays"),
    ])
    with mock.patch.object(main.requests, "get", tfl):
        body = client.get("/display").get_json()
    assert [i["line"] for i in body["items"]] == ["Victoria", "District"]
    assert body["items"][0]["colour"] == "#0098D4"
    assert body["led"] == "red"  # Northern isn't shown but drives the LED


def test_tube_led_green_on_good_service(client):
    main.save_settings({**main.DEFAULT_SETTINGS, "mode": "tube"})
    tfl = FakeTfl(lines=[_line(l, l.title(), 10) for l in ("northern", "victoria", "district")])
    with mock.patch.object(main.requests, "get", tfl):
        assert client.get("/display").get_json()["led"] == "green"


def test_form_loads_saved_values(client):
    main.save_settings({
        "mode": "tube",
        "bus": {"stop_id": "490000077E", "results": 3, "led_route": "57",
                "red_within": 2, "amber_within": 7},
        "tube": {"lines": ["central", "jubilee"], "led_line": "jubilee"},
    })
    with mock.patch.object(main.requests, "get", FakeTfl()):
        html = client.get("/").get_data(as_text=True)
    import re
    flat = re.sub(r"\s+", " ", html)
    assert 'value="tube" checked' in flat
    assert 'value="bus" checked' not in flat
    for name, value in (("stop_id", "490000077E"), ("results", "3"), ("led_route", "57"),
                        ("red_within", "2"), ("amber_within", "7")):
        assert re.search(rf'name="{name}" value="{value}"', flat), name
    # Line 1 = Central, Line 2 = Jubilee, Line 3 = None; LED = Jubilee.
    selects = dict(re.findall(r'<select name="(\w+)">(.*?)</select>', flat))
    assert 'value="central" selected' in selects["line0"]
    assert 'value="jubilee" selected' in selects["line1"]
    assert " selected" not in selects["line2"]
    assert 'value="jubilee" selected' in selects["led_line"]


def test_switching_display_keeps_other_settings(client):
    with mock.patch.object(main.requests, "get", FakeTfl()):
        client.post("/", data=_form(mode="bus", led_route="57"))
        client.post("/", data=_form(mode="tube", led_route="57"))
    s = main.load_settings()
    assert s["mode"] == "tube" and s["bus"]["led_route"] == "57"



# ---------- weather ----------

@pytest.mark.parametrize("feel,rain,mm,snow,uv,gusts,tip", [
    (2, 0, 0, False, 0, 0, "Warm coat"),
    (8, 70, 3, False, 0, 0, "Coat + umbrella"),
    (13, 20, 0, False, 0, 60, "Jacket + windproof"),
    (17, 0, 0, False, 6, 0, "Light layer + sunscreen"),
    (24, 60, 0, False, 7, 0, "T-shirt + umbrella + sunscreen"),
    (-1, 40, 0, True, 0, 0, "Warm coat + boots"),
])
def test_what_to_wear(feel, rain, mm, snow, uv, gusts, tip):
    assert main.what_to_wear(feel, rain, mm, snow, uv, gusts, rain_threshold=50) == tip


def test_weather_cards(client):
    main._WEATHER_CACHE.clear()
    with mock.patch.object(main.requests, "get", FakeTfl()), \
         mock.patch.object(main, "_local_hour", return_value=9):
        today, tomorrow = main.get_weather()
    assert today["label"] == "Today" and today["day"] == "Sun 29"
    assert (today["summary"], today["icon"], today["high"], today["low"]) == ("Partly cloudy", "partly", 16, 8)
    assert [p["label"] for p in today["parts"]] == ["Morning", "Afternoon", "Evening"]
    assert today["parts"][0]["temp"] == 12  # mean of 07-11h: 11.75..12.75
    assert today["wear"] == "Jacket" and not today["umbrella"]  # overnight rain ignored
    assert today["rain_mm"] == 0 and tomorrow["rain_mm"] == 4.8
    assert tomorrow["wear"] == "Warm coat + umbrella" and tomorrow["umbrella"]
    assert today["focus"] and not tomorrow["focus"]


@pytest.mark.parametrize("hour,focus,led", [(9, "Today", "green"), (19, "Tomorrow", "blue")])
def test_weather_focus_and_led_follow_switch_hour(client, hour, focus, led):
    main._WEATHER_CACHE.clear()
    main.save_settings({**main.DEFAULT_SETTINGS, "mode": "weather"})
    with mock.patch.object(main.requests, "get", FakeTfl()), \
         mock.patch.object(main, "_local_hour", return_value=hour):
        body = client.get("/display").get_json()
    assert body["mode"] == "weather" and body["title"] == "London"
    assert [d["label"] for d in body["items"] if d["focus"]] == [focus]
    assert body["led"] == led


def test_weather_led_off(client):
    main._WEATHER_CACHE.clear()
    main.save_settings({**main.DEFAULT_SETTINGS, "mode": "weather",
                        "weather": {**main.DEFAULT_SETTINGS["weather"], "led": "off"}})
    with mock.patch.object(main.requests, "get", FakeTfl()):
        assert client.get("/display").get_json()["led"] == "off"


def test_form_sets_weather_location_and_options(client):
    with mock.patch.object(main.requests, "get", FakeTfl()):
        resp = client.post("/", data=_form(mode="weather", location="London, Ontario",
                                           switch_hour="20", rain_threshold="40", weather_led="off"))
        assert resp.status_code == 302
        html = client.get("/").get_data(as_text=True)
    w = main.load_settings()["weather"]
    assert w["location"]["region"] == "Ontario" and w["location"]["lat"] == 42.98339
    assert (w["switch_hour"], w["rain_threshold"], w["led"]) == (20, 40, "off")
    assert 'value="London, Ontario, Canada"' in html
    assert 'value="20" selected' in html


def test_unknown_place_rejected(client):
    with mock.patch.object(main.requests, "get", FakeTfl()):
        resp = client.post("/", data=_form(location="Nowhereville"))
    assert resp.status_code == 400
    assert "find a place called Nowhereville" in resp.get_data(as_text=True)



# ---------- screen schedule ----------

WEEKDAY_MORNING = {"start": "07:15", "end": "08:00", "days": [0, 1, 2, 3, 4]}


@pytest.mark.parametrize("when,on", [
    (london(2026, 11, 30, 7, 14), False),  # Mon, a minute early
    (london(2026, 11, 30, 7, 15), True),   # Mon, starts
    (london(2026, 11, 30, 7, 59), True),
    (london(2026, 11, 30, 8, 0), False),   # ends (end is exclusive)
    (london(2026, 12, 5, 7, 30), False),   # Saturday
    (london(2026, 7, 6, 7, 30), True),     # Monday in summer time (BST)
])
def test_weekday_morning_window(when, on):
    assert main.in_window(WEEKDAY_MORNING, when) is on


def test_utc_clock_converted_to_uk_time():
    # 06:30 UTC in July is 07:30 BST: on. 07:30 UTC in July is 08:30 BST: off.
    w = WEEKDAY_MORNING
    assert main.in_window(w, datetime(2026, 7, 6, 6, 30, tzinfo=timezone.utc).astimezone(main.LOCAL_TZ))
    assert not main.in_window(w, datetime(2026, 7, 6, 7, 30, tzinfo=timezone.utc).astimezone(main.LOCAL_TZ))


@pytest.mark.parametrize("when,on", [
    (london(2026, 12, 4, 23, 0), True),   # Fri 23:00
    (london(2026, 12, 5, 0, 30), True),   # Sat 00:30, carried over from Fri
    (london(2026, 12, 5, 1, 0), False),
    (london(2026, 12, 5, 23, 0), False),  # Sat isn't a start day
])
def test_window_across_midnight(when, on):
    assert main.in_window({"start": "22:00", "end": "01:00", "days": [4]}, when) is on


def test_next_on_and_summary():
    settings = main.DEFAULT_SETTINGS
    sunday_evening = london(2026, 11, 29, 20, 0)
    assert main.next_on(settings, sunday_evening) == london(2026, 11, 30, 7, 15)
    assert main.screen_summary(settings, sunday_evening) == "Off now. Next on Mon 07:15."
    assert main.screen_summary(settings, MONDAY_0730) == "On now (scheduled)."
    assert main.screen_summary(settings, london(2026, 11, 30, 6, 0)) == "Off now. Next on today 07:15."


def test_display_off_skips_data_and_outside_calls(client):
    tfl = mock.Mock(side_effect=AssertionError("no outside calls while off"))
    with mock.patch.object(main, "_local_now", return_value=london(2026, 11, 29, 20, 0)), \
         mock.patch.object(main.requests, "get", tfl):
        body = client.get("/display").get_json()
    assert body == {"mode": "bus", "screen": "off", "wake_minutes": 5}


def test_display_woken_by_button_returns_data(client):
    main.save_settings({**main.DEFAULT_SETTINGS,
                        "bus": {**main.DEFAULT_SETTINGS["bus"], "stop_id": "X"}})
    with mock.patch.object(main, "_local_now", return_value=london(2026, 11, 29, 20, 0)), \
         mock.patch.object(main.requests, "get", FakeTfl(arrivals=[_arrival("57", 4)])):
        body = client.get("/display?wake=1").get_json()
    assert body["screen"] == "off"
    assert [b["route"] for b in body["items"]] == ["57"]
    assert "led" in body


def test_display_always_on(client):
    main.save_settings({**main.DEFAULT_SETTINGS,
                        "general": {**main.DEFAULT_SETTINGS["general"], "screen": "always"}})
    with mock.patch.object(main, "_local_now", return_value=london(2026, 11, 29, 3, 0)), \
         mock.patch.object(main.requests, "get", FakeTfl()):
        body = client.get("/display").get_json()
    assert body["screen"] == "on" and "items" in body


def _schedule_form(**overrides):
    form = _form(screen="schedule", wake_minutes="5",
                 win0_start="07:15", win0_end="08:00", win1_start="", win1_end="",
                 win2_start="", win2_end="")
    form.update(overrides)
    return form


def test_form_saves_and_loads_windows(client):
    data = _schedule_form(win1_start="21:30", win1_end="23:00", wake_minutes="10")
    form = [(k, v) for k, v in data.items()]
    form += [("win0_days", d) for d in ("0", "1", "2", "3", "4")]
    form += [("win1_days", d) for d in ("5", "6")]
    with mock.patch.object(main.requests, "get", FakeTfl()):
        resp = client.post("/", data=MultiDict(form))
        assert resp.status_code == 302
        html = client.get("/").get_data(as_text=True)
    g = main.load_settings()["general"]
    assert g == {"screen": "schedule", "wake_minutes": 10, "windows": [
        {"start": "07:15", "end": "08:00", "days": [0, 1, 2, 3, 4]},
        {"start": "21:30", "end": "23:00", "days": [5, 6]},
    ]}
    import re
    flat = re.sub(r"\s+", " ", html)
    assert 'value="schedule" checked' in flat
    assert 'name="win1_start" value="21:30"' in flat
    assert 'name="win1_days" value="5" checked' in flat
    assert 'name="win1_days" value="0" >' in flat  # Monday not ticked for window 2
    assert "On now (scheduled)." in flat


@pytest.mark.parametrize("overrides,days,message", [
    ({"win0_end": "07:15"}, ["0"], "starts and ends at the same time"),
    ({}, [], "needs at least one day"),
    ({"win0_start": "", "win0_end": ""}, [], "Add at least one time window"),
    ({"win0_end": ""}, ["0"], "needs a start and end time"),
    ({"wake_minutes": "0"}, ["0"], "Button wake time must be"),
])
def test_invalid_schedule_rejected(client, overrides, days, message):
    form = list(_schedule_form(**overrides).items()) + [("win0_days", d) for d in days]
    with mock.patch.object(main.requests, "get", FakeTfl()):
        resp = client.post("/", data=MultiDict(form))
    assert resp.status_code == 400
    assert message in resp.get_data(as_text=True)
