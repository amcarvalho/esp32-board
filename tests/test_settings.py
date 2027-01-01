import json
import os
import sys
from unittest import mock

import pytest
from werkzeug.datastructures import MultiDict

# Ensure repository root is on sys.path so `import esp32board` works in CI
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import (accounts, app as server, boards, bus, clock, db, mailer, photo, preview, schedule, secretbox,
                        settings, tfl, tube, weather)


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
        path = url[len(tfl.TFL_API):]
        resp = mock.Mock()
        resp.raise_for_status.return_value = None
        resp.ok, resp.status_code = True, 200
        if url == weather.WEATHER_API:
            resp.json.return_value = forecast()
        elif url == weather.GEOCODING_API:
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
MONDAY_0730 = datetime(2026, 11, 30, 7, 30, tzinfo=clock.LOCAL_TZ)


def london(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=clock.LOCAL_TZ)


# One registered, paired test board, and its owner signed in (through the
# real sign-in link and pairing flow).
BOARD = "K7M29QX4"
SECRET = "ab" * 32
AUTH = {"X-Board-Id": BOARD, "Authorization": "Bearer " + SECRET}
PAGE = f"/b/{BOARD}"
OWNER = "owner@example.com"
IMMICH = "http://immich.test"


def sign_in(client, email):
    token = accounts.make_login_token(email)
    resp = client.get(f"/auth/{token}")
    assert resp.status_code == 302
    return accounts.user_for_email(email)


@pytest.fixture
def fresh(tmp_path):
    """An empty server: new database, no legacy settings, fixed clock."""
    tfl._TFL_CACHE.clear()
    photo._PHOTOS.clear()
    photo._PHOTO_PIXELS.clear()
    preview._PREVIEWS.clear()
    mailer.reset()
    with mock.patch.object(db, "DB_FILE", str(tmp_path / "data" / "board.db")), \
         mock.patch.object(settings, "SETTINGS_FILE", str(tmp_path / "data" / "settings.json")), \
         mock.patch.object(clock, "local_now", return_value=MONDAY_0730):
        yield server.app.test_client()


@pytest.fixture
def client(fresh):
    assert fresh.post("/api/board/register", json={"id": BOARD, "secret": SECRET}).status_code == 201
    sign_in(fresh, OWNER)
    code = boards.pairing_code(BOARD)
    assert fresh.post("/pair", data={"code": code}).status_code == 302
    yield fresh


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
        "tube_layout": "3", "line0": "northern", "line1": "victoria", "line2": "district", "led_slot": "0",
    }
    form.update(overrides)
    return form


# ---------- settings & form ----------

def test_defaults(client):
    s = settings.load_settings(BOARD)
    assert s["mode"] == "bus"
    assert s["tube"]["lines"] == ["northern", "victoria", "district"]
    assert s["tube"]["layout"] == 3 and s["tube"]["led_slot"] == 0


def test_first_board_imports_legacy_settings(fresh):
    # The old single-board settings file: imported into the first board.
    os.makedirs(os.path.dirname(settings.SETTINGS_FILE))
    with open(settings.SETTINGS_FILE, "w") as f:
        json.dump({"mode": "weather", "bus": {"led_route": "219"}}, f)
    fresh.post("/api/board/register", json={"id": BOARD, "secret": SECRET})
    fresh.post("/api/board/register", json={"id": "22222222", "secret": "cd" * 32})
    first, second = settings.load_settings(BOARD), settings.load_settings("22222222")
    assert (first["mode"], first["bus"]["led_route"]) == ("weather", "219")
    assert second == settings.DEFAULT_SETTINGS  # only the first board


def test_legacy_mode_file_is_read(fresh):
    os.makedirs(os.path.dirname(settings.SETTINGS_FILE))
    with open(os.path.join(os.path.dirname(settings.SETTINGS_FILE), "mode.json"), "w") as f:
        json.dump({"mode": "tube"}, f)
    fresh.post("/api/board/register", json={"id": BOARD, "secret": SECRET})
    assert settings.load_settings(BOARD)["mode"] == "tube"


def test_corrupt_legacy_settings_fall_back_to_defaults(fresh):
    os.makedirs(os.path.dirname(settings.SETTINGS_FILE))
    with open(settings.SETTINGS_FILE, "w") as f:
        f.write("not json")
    fresh.post("/api/board/register", json={"id": BOARD, "secret": SECRET})
    assert settings.load_settings(BOARD) == settings.DEFAULT_SETTINGS


def test_form_renders_all_sections(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
    for needle in ('value="bus"', 'value="tube"', 'name="stop_id"', 'name="led_route"',
                   'name="line0"', 'name="led_slot"', 'name="tube_layout"', "Update board"):
        assert needle in html


def test_saving_form_stores_everything(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        resp = client.post(PAGE, data=_form(mode="tube", led_route="57", line1="jubilee", line2="central",
                                           led_slot="2", red_within="2", amber_within="6"))
        assert resp.status_code == 302
        assert "Saved." in client.get(resp.headers["Location"]).get_data(as_text=True)
    s = settings.load_settings(BOARD)
    assert s["mode"] == "tube"
    assert s["bus"] == {"stop_id": "490007938F", "results": 5, "led_route": "57",
                        "red_within": 2, "amber_within": 6, "theme": "dark"}
    assert s["tube"] == {"layout": 3, "lines": ["northern", "jubilee", "central"], "led_slot": 2, "theme": "light"}


@pytest.mark.parametrize("overrides,message", [
    ({"mode": "tram"}, "Pick a display."),
    ({"red_within": "x"}, "Red must be a whole number"),
    ({"red_within": "6", "amber_within": "5"}, "Amber should be at least"),
    ({"line1": "northern"}, "Pick three different tube lines."),
    ({"tube_layout": "2"}, "Pick 1 or 3 tube lines."),
    ({"line0": "tram"}, "Pick a tube line for every slot."),
    ({"stop_id": ""}, "Enter a bus stop ID."),
])
def test_invalid_form_saves_nothing(client, overrides, message):
    before = settings.load_settings(BOARD)
    with mock.patch.object(requests, "get", FakeTfl()):
        resp = client.post(PAGE, data=_form(**overrides))
    assert resp.status_code == 400
    assert message in resp.get_data(as_text=True)
    assert settings.load_settings(BOARD) == before


def test_unknown_stop_rejected(client):
    with mock.patch.object(requests, "get", FakeTfl(stop_ok=False)):
        resp = client.post(PAGE, data=_form(stop_id="NOPE"))
    assert resp.status_code == 400
    assert "know a stop with ID NOPE" in resp.get_data(as_text=True)


# ---------- board API ----------

def test_next_mode_cycles(client):
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "tube"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "train"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "weather"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "air"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "sky"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "iss"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "bins"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "countdown"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "football"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "cycling"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "f1"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "exchange"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "history"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "headlines"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "riddle"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "clock"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "worldclock"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "photo"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "bus"}
    assert settings.load_settings(BOARD)["mode"] == "bus"


@pytest.mark.parametrize("minutes,led", [(2, "red"), (3, "red"), (5, "amber"), (9, "green")])
def test_bus_led_follows_configured_route(client, minutes, led):
    settings.save_settings(BOARD, {**settings.DEFAULT_SETTINGS,
                        "bus": {**settings.DEFAULT_SETTINGS["bus"], "stop_id": "X", "led_route": "219"}})
    tfl = FakeTfl(arrivals=[_arrival("57", 1), _arrival("219", minutes), _arrival("219", minutes + 10)])
    with mock.patch.object(requests, "get", tfl):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "bus"
    assert body["led"] == led


def test_bus_led_green_when_route_not_coming(client):
    settings.save_settings(BOARD, {**settings.DEFAULT_SETTINGS,
                        "bus": {**settings.DEFAULT_SETTINGS["bus"], "stop_id": "X", "led_route": "219"}})
    with mock.patch.object(requests, "get", FakeTfl(arrivals=[_arrival("57", 1)])):
        assert client.get("/api/board/display", headers=AUTH).get_json()["led"] == "green"


def test_tube_display_order_colour_and_led(client):
    settings.save_settings(BOARD, {**settings.DEFAULT_SETTINGS, "mode": "tube",
                        "tube": {"layout": 3, "lines": ["victoria", "district", "northern"], "led_slot": 2}})
    tfl = FakeTfl(lines=[
        _line("district", "District", 10),
        _line("victoria", "Victoria", 10),
        _line("northern", "Northern", 6, "Severe Delays"),
    ])
    with mock.patch.object(requests, "get", tfl):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert [i["line"] for i in body["items"]] == ["Victoria", "District", "Northern"]
    assert body["items"][0]["colour"] == "#0098D4"
    assert body["led"] == "red"  # slot 3 (Northern) drives the LED


def test_tube_led_green_on_good_service(client):
    settings.save_settings(BOARD, {**settings.DEFAULT_SETTINGS, "mode": "tube"})
    tfl = FakeTfl(lines=[_line(l, l.title(), 10) for l in ("northern", "victoria", "district")])
    with mock.patch.object(requests, "get", tfl):
        assert client.get("/api/board/display", headers=AUTH).get_json()["led"] == "green"


def test_form_loads_saved_values(client):
    settings.save_settings(BOARD, {
        "mode": "tube",
        "bus": {"stop_id": "490000077E", "results": 3, "led_route": "57",
                "red_within": 2, "amber_within": 7},
        "tube": {"layout": 3, "lines": ["central", "jubilee", "bakerloo"], "led_slot": 1},
    })
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
    import re
    flat = re.sub(r"\s+", " ", html)
    assert 'name="mode" value="tube" checked' in flat
    assert 'name="mode" value="bus" checked' not in flat
    for name, value in (("stop_id", "490000077E"), ("results", "3"),
                        ("red_within", "2"), ("amber_within", "7")):
        assert re.search(rf'name="{name}" value="{value}"', flat), name
    assert '<option value="57" selected>57</option>' in flat  # LED route, kept even if TfL is unknown
    # Lines Central, Jubilee, Bakerloo; LED follows slot 2 (Jubilee).
    selects = dict(re.findall(r'<select name="(\w+)"[^>]*>(.*?)</select>', flat))
    assert 'value="central" selected' in selects["line0"]
    assert 'value="jubilee" selected' in selects["line1"]
    assert 'value="bakerloo" selected' in selects["line2"]
    assert 'name="led_slot" value="1" checked' in flat
    assert 'name="tube_layout" value="3" checked' in flat


def test_switching_display_keeps_other_settings(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        client.post(PAGE, data=_form(mode="bus", led_route="57"))
        client.post(PAGE, data=_form(mode="tube", led_route="57"))
    s = settings.load_settings(BOARD)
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
    assert weather.what_to_wear(feel, rain, mm, snow, uv, gusts, rain_threshold=50) == tip


def test_weather_cards(client):
    weather._WEATHER_CACHE.clear()
    with mock.patch.object(requests, "get", FakeTfl()), \
         mock.patch.object(weather, "_local_hour", return_value=9):
        today, tomorrow = weather.get_weather(settings.load_settings(BOARD))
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
    weather._WEATHER_CACHE.clear()
    settings.save_settings(BOARD, {**settings.DEFAULT_SETTINGS, "mode": "weather"})
    with mock.patch.object(requests, "get", FakeTfl()), \
         mock.patch.object(weather, "_local_hour", return_value=hour):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "weather" and body["title"] == "London"
    assert [d["label"] for d in body["items"] if d["focus"]] == [focus]
    assert body["led"] == led


def test_weather_led_off(client):
    weather._WEATHER_CACHE.clear()
    settings.save_settings(BOARD, {**settings.DEFAULT_SETTINGS, "mode": "weather",
                        "weather": {**settings.DEFAULT_SETTINGS["weather"], "led": "off"}})
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.get("/api/board/display", headers=AUTH).get_json()["led"] == "off"


def test_form_sets_weather_location_and_options(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        resp = client.post(PAGE, data=_form(mode="weather", location="London, Ontario",
                                           switch_hour="20", rain_threshold="40", weather_led="off"))
        assert resp.status_code == 302
        html = client.get(PAGE).get_data(as_text=True)
    s = settings.load_settings(BOARD)
    w, loc = s["weather"], s["general"]["location"]
    assert loc["region"] == "Ontario" and loc["lat"] == 42.98339
    assert (w["switch_hour"], w["rain_threshold"], w["led"]) == (20, 40, "off")
    assert 'value="London, Ontario, Canada"' in html
    assert 'value="20" selected' in html


def test_unknown_place_rejected(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        resp = client.post(PAGE, data=_form(location="Nowhereville"))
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
    assert schedule.in_window(WEEKDAY_MORNING, when) is on


def test_utc_clock_converted_to_uk_time():
    # 06:30 UTC in July is 07:30 BST: on. 07:30 UTC in July is 08:30 BST: off.
    w = WEEKDAY_MORNING
    assert schedule.in_window(w, datetime(2026, 7, 6, 6, 30, tzinfo=timezone.utc).astimezone(clock.LOCAL_TZ))
    assert not schedule.in_window(w, datetime(2026, 7, 6, 7, 30, tzinfo=timezone.utc).astimezone(clock.LOCAL_TZ))


@pytest.mark.parametrize("when,on", [
    (london(2026, 12, 4, 23, 0), True),   # Fri 23:00
    (london(2026, 12, 5, 0, 30), True),   # Sat 00:30, carried over from Fri
    (london(2026, 12, 5, 1, 0), False),
    (london(2026, 12, 5, 23, 0), False),  # Sat isn't a start day
])
def test_window_across_midnight(when, on):
    assert schedule.in_window({"start": "22:00", "end": "01:00", "days": [4]}, when) is on


def test_next_on_and_summary():
    defaults = settings.DEFAULT_SETTINGS
    sunday_evening = london(2026, 11, 29, 20, 0)
    assert schedule.next_on(defaults, sunday_evening) == london(2026, 11, 30, 7, 15)
    assert schedule.screen_summary(defaults, sunday_evening) == "Off now. Next on Mon 07:15."
    assert schedule.screen_summary(defaults, MONDAY_0730) == "On now (scheduled)."
    assert schedule.screen_summary(defaults, london(2026, 11, 30, 6, 0)) == "Off now. Next on today 07:15."


def test_display_off_skips_data_and_outside_calls(client):
    tfl = mock.Mock(side_effect=AssertionError("no outside calls while off"))
    with mock.patch.object(clock, "local_now", return_value=london(2026, 11, 29, 20, 0)), \
         mock.patch.object(requests, "get", tfl):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body == {"mode": "bus", "screen": "off", "wake_minutes": 5, "theme": "dark", "phone_rssi": -82, "flip": False}


def test_display_woken_by_button_returns_data(client):
    settings.save_settings(BOARD, {**settings.DEFAULT_SETTINGS,
                        "bus": {**settings.DEFAULT_SETTINGS["bus"], "stop_id": "X"}})
    with mock.patch.object(clock, "local_now", return_value=london(2026, 11, 29, 20, 0)), \
         mock.patch.object(requests, "get", FakeTfl(arrivals=[_arrival("57", 4)])):
        body = client.get("/api/board/display?wake=1", headers=AUTH).get_json()
    assert body["screen"] == "off"
    assert [b["route"] for b in body["items"]] == ["57"]
    assert "led" in body


def test_display_always_on(client):
    settings.save_settings(BOARD, {**settings.DEFAULT_SETTINGS,
                        "general": {**settings.DEFAULT_SETTINGS["general"], "screen": "always"}})
    with mock.patch.object(clock, "local_now", return_value=london(2026, 11, 29, 3, 0)), \
         mock.patch.object(requests, "get", FakeTfl()):
        body = client.get("/api/board/display", headers=AUTH).get_json()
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
    with mock.patch.object(requests, "get", FakeTfl()):
        resp = client.post(PAGE, data=MultiDict(form))
        assert resp.status_code == 302
        html = client.get(PAGE).get_data(as_text=True)
    g = settings.load_settings(BOARD)["general"]
    assert g == {"screen": "schedule", "wake_minutes": 10, "displays": [m for m in settings.MODES if m not in ("invest", "running", "wifi")], "known_displays": list(settings.MODES), "offline_email": True, "flip": False, "flight_screen": True,
                 "order": list(settings.MODES), "rotate": False, "rotate_every": 5, "location": settings.DEFAULT_SETTINGS["general"]["location"], "windows": [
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
    with mock.patch.object(requests, "get", FakeTfl()):
        resp = client.post(PAGE, data=MultiDict(form))
    assert resp.status_code == 400
    assert message in resp.get_data(as_text=True)



# ---------- tube: 1 or 3 lines ----------

def _tube_lines(*severities):
    names = ("northern", "victoria", "district")
    return [_line(l, l.title(), sev, "Good Service" if sev == 10 else "Severe Delays")
            for l, sev in zip(names, severities)]


def test_one_line_layout_shows_one_line_and_led_follows_it(client):
    # LED slot points at District (severe), but with 1 line the LED follows Northern.
    settings.save_settings(BOARD, {**settings.DEFAULT_SETTINGS, "mode": "tube",
                        "tube": {"layout": 1, "lines": ["northern", "victoria", "district"], "led_slot": 2}})
    with mock.patch.object(requests, "get", FakeTfl(lines=_tube_lines(10, 10, 6))):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert [i["line"] for i in body["items"]] == ["Northern"]
    assert body["led"] == "green"


def test_three_line_layout_led_follows_chosen_slot(client):
    settings.save_settings(BOARD, {**settings.DEFAULT_SETTINGS, "mode": "tube",
                        "tube": {"layout": 3, "lines": ["northern", "victoria", "district"], "led_slot": 2}})
    with mock.patch.object(requests, "get", FakeTfl(lines=_tube_lines(10, 10, 6))):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert len(body["items"]) == 3 and body["led"] == "red"


def test_saving_one_line_keeps_other_picks(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        # With 1 line the hidden pickers still submit; duplicates are fine.
        resp = client.post(PAGE, data=_form(tube_layout="1", line0="central", line1="central", line2="district"))
    assert resp.status_code == 302
    assert settings.load_settings(BOARD)["tube"] == {"layout": 1, "lines": ["central", "central", "district"], "led_slot": 0, "theme": "light"}


def test_old_tube_settings_are_migrated():
    t = settings.normalize({"mode": "tube", "tube": {"lines": ["victoria", "central"], "led_line": "central"}})["tube"]
    assert t["layout"] == 3
    assert t["lines"] == ["victoria", "central", "northern"]  # padded to three
    assert t["led_slot"] == 1  # Central



# ---------- photo (Immich) ----------
import io
from datetime import date
from PIL import Image


def _jpeg(colour=(255, 0, 0), size=(64, 48)):
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "JPEG")
    return buf.getvalue()


def _asset(asset_id, when="2019-11-30T10:00:00.000Z", kind="IMAGE"):
    return {"id": asset_id, "type": kind, "localDateTime": when, "isTrashed": False}


class FakeImmich:
    """Stands in for requests.request against Immich."""

    def __init__(self, memories=(), favorites=(), album=(), albums=(), status=200):
        self.memories, self.favorites, self.album = list(memories), list(favorites), list(album)
        self.albums, self.status, self.calls = list(albums), status, []

    def __call__(self, method, url, headers=None, params=None, json=None, timeout=None):
        path = url[len(IMMICH):]
        self.calls.append((method, path, json))
        assert headers == {"x-api-key": "test-key"}
        resp = mock.Mock(status_code=self.status, ok=self.status == 200)
        if path == "/api/memories":
            resp.json.return_value = [{"assets": self.memories}] if self.memories else []
        elif path == "/api/search/random":
            pool = self.album if json.get("albumIds") else self.favorites
            resp.json.return_value = pool[:1]
        elif path == "/api/albums":
            resp.json.return_value = self.albums
        elif path.endswith("/thumbnail"):
            resp.content = _jpeg()
        return resp


def _with_immich(s):
    s["photo"]["immich_url"] = IMMICH
    s["photo"]["immich_key"] = secretbox.encrypt("test-key")
    return s


@pytest.fixture
def immich_client(client):
    settings.save_settings(BOARD, _with_immich(settings.load_settings(BOARD)))
    yield client


def _photo_settings(immich=True, **photo):
    """Photo display settings, with the test Immich server unless immich=False."""
    s = {**settings.DEFAULT_SETTINGS, "mode": "photo", "photo": {**settings.DEFAULT_SETTINGS["photo"], **photo}}
    return _with_immich(s) if immich else s


def test_to_rgb565_crops_and_packs_little_endian():
    pixels = photo.to_rgb565(_jpeg((255, 0, 0), size=(800, 200)))
    assert len(pixels) == 320 * 155 * 2
    assert pixels[0:2] == bytes([0x00, 0xF8])  # pure red = 0xF800


@pytest.mark.parametrize("taken,ago", [
    ("2019-11-30", "7 years ago"), ("2025-11-30", "1 year ago"), ("2025-12-01", "11 months ago"),
    ("2026-11-29", "Yesterday"), ("2026-11-20", "10 days ago"), ("2026-11-30", "Today"), (None, ""),
])
def test_years_ago(taken, ago):
    assert photo.years_ago(taken, date(2026, 11, 30)) == ago


def test_photo_on_this_day_skips_videos(immich_client):
    settings.save_settings(BOARD, _photo_settings())
    fake = FakeImmich(memories=[_asset("vid", kind="VIDEO"), _asset("img1")])
    with mock.patch.object(requests, "request", fake):
        body = immich_client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "photo" and body["led"] == "off"
    item = body["items"][0]
    assert item["id"] == "img1" and item["url"] == "/api/board/photo/img1.rgb565"
    assert (item["taken"], item["ago"]) == ("30 Nov 2019", "7 years ago")


def test_photo_memories_fall_back_to_favourite(immich_client):
    settings.save_settings(BOARD, _photo_settings())
    fake = FakeImmich(memories=[], favorites=[_asset("fav", "2022-06-01T09:00:00.000Z")])
    with mock.patch.object(requests, "request", fake):
        item = immich_client.get("/api/board/display", headers=AUTH).get_json()["items"][0]
    assert item["id"] == "fav"
    assert ("POST", "/api/search/random", {"size": 1, "type": "IMAGE", "isFavorite": True}) in fake.calls


def test_photo_from_album(immich_client):
    settings.save_settings(BOARD, _photo_settings(source="album", album_id="a1"))
    fake = FakeImmich(album=[_asset("alb")])
    with mock.patch.object(requests, "request", fake):
        assert immich_client.get("/api/board/display", headers=AUTH).get_json()["items"][0]["id"] == "alb"
    assert ("POST", "/api/search/random", {"size": 1, "type": "IMAGE", "albumIds": ["a1"]}) in fake.calls


def test_photo_kept_until_interval_passes(immich_client):
    settings.save_settings(BOARD, _photo_settings(source="favorites", interval=600))
    first = FakeImmich(favorites=[_asset("one")])
    second = FakeImmich(favorites=[_asset("two")])
    with mock.patch.object(requests, "request", first):
        assert immich_client.get("/api/board/display", headers=AUTH).get_json()["items"][0]["id"] == "one"
    with mock.patch.object(requests, "request", second):
        assert immich_client.get("/api/board/display", headers=AUTH).get_json()["items"][0]["id"] == "one"
        photo.state(BOARD)["chosen_at"] -= 601
        assert immich_client.get("/api/board/display", headers=AUTH).get_json()["items"][0]["id"] == "two"


def test_photo_pixels_endpoint(immich_client):
    with mock.patch.object(requests, "request", FakeImmich()):
        resp = immich_client.get("/api/board/photo/abc.rgb565", headers=AUTH)
    assert resp.status_code == 200 and len(resp.data) == 320 * 155 * 2


def test_photo_not_configured(client):
    settings.save_settings(BOARD, _photo_settings(immich=False))  # no Immich address or key
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.get("/api/board/display", headers=AUTH).get_json()["items"] == []
        assert "Connect your Immich server" in client.get(PAGE).get_data(as_text=True)


def test_bad_key_shown_on_form(immich_client):
    with mock.patch.object(requests, "request", FakeImmich(status=401)), \
         mock.patch.object(requests, "get", FakeTfl()):
        html = immich_client.get(PAGE).get_data(as_text=True)
    assert "rejected the API key" in html


def test_form_saves_photo_settings_and_lists_albums(immich_client):
    albums = [{"id": "a2", "albumName": "Trips", "assetCount": 40}, {"id": "a1", "albumName": "Family", "assetCount": 12}]
    with mock.patch.object(requests, "request", FakeImmich(albums=albums)), \
         mock.patch.object(requests, "get", FakeTfl()):
        resp = immich_client.post(PAGE, data=_form(mode="photo", photo_source="album", photo_album="a2", photo_interval="120"))
        assert resp.status_code == 302
        html = immich_client.get(PAGE).get_data(as_text=True)
    p = settings.load_settings(BOARD)["photo"]
    assert (p["source"], p["album_id"], p["interval"]) == ("album", "a2", 120)
    assert p["immich_url"] == IMMICH and secretbox.decrypt(p["immich_key"]) == "test-key"  # kept
    assert html.index("Family (12)") < html.index("Trips (40)")
    assert '<option value="a2" selected>Trips (40)</option>' in html


def test_album_source_needs_an_album(immich_client):
    with mock.patch.object(requests, "request", FakeImmich()), \
         mock.patch.object(requests, "get", FakeTfl()):
        resp = immich_client.post(PAGE, data=_form(photo_source="album", photo_album=""))
    assert resp.status_code == 400 and "Pick an album" in resp.get_data(as_text=True)



class SequenceImmich(FakeImmich):
    """Favourites come back in a fixed order, one per random search."""

    def __init__(self, ids):
        super().__init__()
        self.queue = list(ids)

    def __call__(self, method, url, headers=None, params=None, json=None, timeout=None):
        if url.endswith("/api/search/random"):
            resp = mock.Mock(status_code=200, ok=True)
            resp.json.return_value = [_asset(self.queue.pop(0))] if self.queue else []
            return resp
        return super().__call__(method, url, headers, params, json, timeout)


def _shown(client):
    return client.get("/api/board/display", headers=AUTH).get_json()["items"][0]["id"]


def test_default_interval_is_30_seconds():
    assert settings.DEFAULT_SETTINGS["photo"]["interval"] == 30


def test_photo_changes_after_30_seconds(immich_client):
    settings.save_settings(BOARD, _photo_settings(source="favorites"))
    with mock.patch.object(requests, "request", SequenceImmich(["a", "b"])):
        assert _shown(immich_client) == "a"
        photo.state(BOARD)["chosen_at"] -= 29
        assert _shown(immich_client) == "a"
        photo.state(BOARD)["chosen_at"] -= 2
        assert _shown(immich_client) == "b"


def test_new_photo_when_screen_comes_back_on(immich_client):
    settings.save_settings(BOARD, _photo_settings(source="favorites", interval=3600))
    with mock.patch.object(requests, "request", SequenceImmich(["a", "b"])):
        assert _shown(immich_client) == "a"
        # The board stops asking for the photo while the screen is off...
        photo.state(BOARD)["served_at"] -= photo.PHOTO_ABSENT_SECONDS + 1
        # ...and gets a new one when it's back on.
        assert _shown(immich_client) == "b"


def test_next_photo_endpoint(immich_client):
    settings.save_settings(BOARD, _photo_settings(source="favorites", interval=3600))
    with mock.patch.object(requests, "request", SequenceImmich(["a", "b"])):
        assert _shown(immich_client) == "a"
        assert immich_client.post("/api/board/photo/next", headers=AUTH).get_json() == {"id": "b"}
        assert _shown(immich_client) == "b"


def test_recent_photos_not_repeated(immich_client):
    settings.save_settings(BOARD, _photo_settings(source="favorites"))
    with mock.patch.object(requests, "request", SequenceImmich(["a", "a", "a", "c"])):
        assert _shown(immich_client) == "a"
        assert immich_client.post("/api/board/photo/next", headers=AUTH).get_json() == {"id": "c"}


def test_old_minutes_setting_ignored():
    p = settings.normalize({"photo": {"source": "favorites", "album_id": "", "minutes": 10}})["photo"]
    assert (p["source"], p["album_id"], p["interval"]) == ("favorites", "", 30)


# ---------- displays in rotation ----------

def _with_displays(mode, displays):
    s = copy_settings()
    s["mode"] = mode
    s["general"]["displays"] = displays
    return s


def copy_settings():
    import copy
    return copy.deepcopy(settings.DEFAULT_SETTINGS)


def test_all_displays_in_rotation_by_default(client):
    assert settings.load_settings(BOARD)["general"]["displays"] == ["bus", "tube", "train", "weather", "air", "sky", "iss", "bins", "countdown", "football", "cycling", "f1", "exchange", "history", "headlines", "riddle", "clock", "worldclock", "photo"]


def test_button_rotates_only_through_ticked_displays(client):
    settings.save_settings(BOARD, _with_displays("tube", ["tube", "photo"]))
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "photo"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "tube"}
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "photo"}
    assert settings.load_settings(BOARD)["mode"] == "photo"  # where you stop stays as the display


def test_display_outside_rotation_is_corrected(client):
    # E.g. an older settings file: showing bus, but only tube/photo ticked.
    settings.save_settings(BOARD, _with_displays("bus", ["photo", "tube"]))
    s = settings.load_settings(BOARD)
    assert s["mode"] == "tube" and s["general"]["displays"] == ["tube", "photo"]
    assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "photo"}


def test_form_saves_rotation(client):
    form = MultiDict(list(_form(mode="photo", displays_shown="1").items())
                     + [("displays", "tube"), ("displays", "photo")])
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=form).status_code == 302
        html = client.get(PAGE).get_data(as_text=True)
    s = settings.load_settings(BOARD)
    assert s["mode"] == "photo" and s["general"]["displays"] == ["tube", "photo"]
    import re
    flat = re.sub(r"\s+", " ", html)
    assert 'name="displays" value="tube" checked' in flat
    assert 'name="displays" value="bus" >' in flat


@pytest.mark.parametrize("ticked,message", [
    (["tube", "photo"], "must be ticked for the rotation"),  # showing bus, not ticked
    ([], "Tick at least one display"),
])
def test_form_rotation_errors(client, ticked, message):
    form = MultiDict(list(_form(mode="bus", displays_shown="1").items()) + [("displays", d) for d in ticked])
    with mock.patch.object(requests, "get", FakeTfl()):
        resp = client.post(PAGE, data=form)
    assert resp.status_code == 400 and message in resp.get_data(as_text=True)


def _shuffled():
    order = list(settings.MODES)
    order.remove("photo")
    return ["photo"] + order[::-1]


def test_the_display_order_can_be_changed(client):
    order = _shuffled()
    ticked = ["bus", "clock", "photo"]
    form = MultiDict(list(_form(mode="photo", displays_shown="1").items())
                     + [("display_order", m) for m in order] + [("displays", m) for m in ticked])
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=form).status_code == 302
        html = client.get(PAGE).get_data(as_text=True)
    g = settings.load_settings(BOARD)["general"]
    assert g["order"] == order and g["displays"] == ["photo", "clock", "bus"]
    import re
    assert re.findall(r'name="display_order" value="(\w+)"', html) == order     # unticked ones keep their place too
    for mode in ("clock", "bus", "photo"):
        assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": mode}
    # A page opened before this was added sends no order: it stays.
    form = MultiDict(list(_form(mode="photo", displays_shown="1").items()) + [("displays", m) for m in ("bus", "photo")])
    with mock.patch.object(requests, "get", FakeTfl()):
        client.post(PAGE, data=form)
    g = settings.load_settings(BOARD)["general"]
    assert g["order"] == order and g["displays"] == ["photo", "bus"]


def test_the_order_is_always_complete():
    modes = list(settings.MODES)
    assert settings.full_order([]) == modes
    assert settings.full_order(["nope", 3, None, "bus", "bus"]) == modes
    order = _shuffled()
    assert settings.full_order(order) == order
    # A display added later goes after its neighbour, wherever that is now.
    old = [m for m in order if m != "cycling"]
    s = settings.normalize({"general": {"order": old, "displays": [m for m in old if m not in ("invest", "running", "wifi")],
                                        "known_displays": [m for m in modes if m != "cycling"]}})["general"]
    assert s["order"].index("cycling") == s["order"].index("football") + 1
    assert s["displays"].index("cycling") == s["displays"].index("football") + 1
    assert settings.normalize({"general": {"order": "bus"}})["general"]["order"] == modes


def test_every_display_has_its_settings_under_its_card(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
    cards = html.split('<div class="disp" data-display="')[1:]
    assert [c.split('"')[0] for c in cards] == list(settings.MODES)
    for mode, card in zip(settings.MODES, cards):
        assert f'<details class="disp-settings" data-for="{mode}">' in card     # folded
        assert (f'name="{mode}_theme"' in card) == (mode in settings.THEMED)
    assert 'name="stop_id"' in cards[0] and 'name="cycling_led"' in cards[list(settings.MODES).index("cycling")]


# ---------- favicon ----------

def test_favicon_files_served_and_linked(client):
    for path, kind in (("/static/favicon.svg", "image/svg+xml"), ("/static/favicon-32.png", "image/png"),
                       ("/static/apple-touch-icon.png", "image/png"), ("/favicon.ico", "image/png")):
        resp = client.get(path)
        assert resp.status_code == 200 and resp.mimetype == kind, path
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
    assert 'rel="icon" href="/static/favicon.svg"' in html
    assert 'rel="apple-touch-icon" href="/static/apple-touch-icon.png"' in html


# ---------- live preview ----------

@pytest.fixture
def preview_client(client):
    yield client


def _red_screen():
    return bytes([0x00, 0xF8]) * (320 * 170)  # RGB565 0xF800, little-endian


def test_preview_flow(preview_client):
    c = preview_client
    assert c.get(PAGE + "/preview.png").status_code == 404
    assert "screenshot" not in c.get("/api/board/display", headers=AUTH).get_json()

    # The form asks; the board's next /display reply says so.
    assert c.post(PAGE + "/preview/request").get_json()["requested"] is True
    assert c.get("/api/board/display", headers=AUTH).get_json()["screenshot"] is True

    # The board uploads its screen; the request is cleared.
    resp = c.post("/api/board/preview", data=_red_screen(), headers={**AUTH, "X-Screen": "on"},
                  content_type="application/octet-stream")
    assert resp.status_code == 200
    st = c.get(PAGE + "/preview/status").get_json()
    assert st["has_image"] and not st["requested"] and st["screen"] == "on" and st["taken_at"] > 0
    assert "screenshot" not in c.get("/api/board/display", headers=AUTH).get_json()

    png = c.get(PAGE + "/preview.png")
    assert png.mimetype == "image/png" and png.headers["Cache-Control"] == "no-store"
    img = Image.open(io.BytesIO(png.data))
    assert img.size == (320, 170) and img.getpixel((10, 10)) == (255, 0, 0)


def test_preview_request_reaches_board_while_screen_off(preview_client):
    preview_client.post(PAGE + "/preview/request")
    with mock.patch.object(clock, "local_now", return_value=london(2026, 11, 29, 20, 0)):
        body = preview_client.get("/api/board/display", headers=AUTH).get_json()
    assert body["screen"] == "off" and body["screenshot"] is True


def test_preview_wrong_size_rejected(preview_client):
    assert preview_client.post("/api/board/preview", data=b"\x00" * 100, headers=AUTH).status_code == 400


def test_form_shows_preview_card(preview_client):
    with mock.patch.object(requests, "get", FakeTfl()):
        html = preview_client.get(PAGE).get_data(as_text=True)
    assert "On the board now" in html and 'id="preview-refresh"' in html


# ---------- which address the board uses ----------

@pytest.mark.parametrize("header,shown", [
    ("home", "over the home network"),
    ("public", "over the internet"),
    (None, None),
])
def test_footer_says_how_the_board_connects(client, header, shown):
    headers = {"X-Board-Via": header} if header else {}
    with mock.patch.object(requests, "get", FakeTfl()):
        client.get("/api/board/display", headers={**AUTH, **headers})
        html = client.get(PAGE).get_data(as_text=True)
    assert "Board last checked in" in html
    if shown:
        assert shown in html
    else:
        assert "over the" not in html


def test_health_reports_the_commit(fresh, tmp_path):
    assert fresh.get("/health").get_json() == {"status": "ok", "commit": ""}
    (tmp_path / "COMMIT").write_text("abc123\n")
    with mock.patch.object(server, "ROOT", tmp_path):
        assert fresh.get("/health").get_json()["commit"] == "abc123"


def test_stylesheet_url_changes_with_the_file(fresh):
    import hashlib
    with open(os.path.join(ROOT, "static", "site.css"), "rb") as f:
        version = hashlib.sha256(f.read()).hexdigest()[:10]
    assert f'/static/site.css?v={version}"' in fresh.get("/signin").get_data(as_text=True)


# ---------- bus stop map picker ----------

def _stop(naptan, letter, routes, towards="Brixton", lat=51.4615, lon=-0.1382):
    return {"naptanId": naptan, "commonName": "Clapham Common Station", "stopLetter": letter, "lat": lat, "lon": lon,
            "lines": [{"name": r} for r in routes],
            "additionalProperties": [{"key": "Towards", "value": towards}]}


class FakeStops(FakeTfl):
    def __call__(self, url, params=None, timeout=None):
        path = url[len(tfl.TFL_API):]
        resp = mock.Mock(ok=True, status_code=200)
        resp.raise_for_status.return_value = None
        if path.startswith("/StopPoint?"):
            self.asked = path
            resp.json.return_value = {"stopPoints": [_stop("490000050K", "K", ["N137", "137", "35", "88"]),
                                                     _stop("490000050Z", "Z", [])]}  # no routes: out of use
            return resp
        if path.startswith("/StopPoint/490000050K"):
            resp.json.return_value = _stop("490000050K", "K", ["137", "35"])
            return resp
        return super().__call__(url, params, timeout)


def test_stops_near_a_point(client):
    fake = FakeStops()
    with mock.patch.object(requests, "get", fake):
        stops = client.get(PAGE + "/bus/stops?lat=51.46193&lon=-0.13861").get_json()
        assert client.get(PAGE + "/bus/stops?lat=x&lon=1").status_code == 400
        assert client.get(PAGE + "/bus/stops?lat=95&lon=1").status_code == 400
    assert "lat=51.462&lon=-0.139" in fake.asked  # rounded: nearby requests share the cache
    assert stops == [{"id": "490000050K", "name": "Clapham Common Station", "letter": "K", "towards": "Brixton",
                      "lat": 51.4615, "lon": -0.1382, "routes": ["35", "88", "137", "N137"]}]
    client.post("/signout")
    assert client.get(PAGE + "/bus/stops?lat=51.4&lon=-0.1").status_code == 302  # sign in first


def test_led_route_lists_the_stops_routes(client):
    s = settings.load_settings(BOARD)
    s["bus"]["stop_id"], s["bus"]["led_route"] = "490000050K", "35"
    settings.save_settings(BOARD, s)
    with mock.patch.object(requests, "get", FakeStops()):
        page = client.get(PAGE).get_data(as_text=True)
    assert '<option value="35" selected>35</option>' in page and '<option value="137" >137</option>' in page
    assert "towards Brixton" in page and "[51.4615, -0.1382]" in page  # the map opens on the stop


def test_stop_found_inside_its_station_area(client):
    area = {"naptanId": "HUBCHX", "commonName": "Charing Cross", "lat": 51.5, "lon": -0.12, "children": [
        {"naptanId": "940GZZLUCHX", "commonName": "Charing Cross Underground Station", "children": []},
        {"naptanId": "HUBX", "commonName": "Trafalgar Square", "children": [
            {**_stop("490013766G", "G", ["139", "176"], towards="Aldwych"), "indicator": "Stop G"}]}]}
    get = mock.Mock(return_value=mock.Mock(ok=True, status_code=200, **{"json.return_value": area}))
    with mock.patch.object(requests, "get", get):
        stop = bus.get_stop("490013766G")
        assert bus.get_stop_name("490013766G") == "Clapham Common Station (Stop G)"
    assert stop["letter"] == "G" and stop["towards"] == "Aldwych" and stop["routes"] == ["139", "176"]


def test_location_moves_from_weather_to_general():
    old = {"weather": {"location": {"name": "Leeds", "region": "England", "country": "United Kingdom",
                                    "lat": 53.79648, "lon": -1.54785}, "led": "off"}}
    s = settings.normalize(old)
    assert s["general"]["location"]["name"] == "Leeds" and "location" not in s["weather"]
    assert s["weather"]["led"] == "off"
    # Once moved, general wins; a broken one falls back to the default.
    s = settings.normalize({"general": {"location": {"name": "York", "lat": 53.96, "lon": -1.08}}, **old})
    assert s["general"]["location"] == {"name": "York", "region": "", "country": "", "lat": 53.96, "lon": -1.08}
    assert settings.normalize({"general": {"location": {"name": "X", "lat": "a"}}})["general"]["location"]["name"] == "London"


def test_a_new_display_joins_the_rotation_once(client):
    old = [m for m in settings.MODES if m != "iss"]
    s = settings.normalize({"general": {"displays": ["bus", "tube"]}})          # saved before ISS passes
    assert s["general"]["displays"] == ["bus", "tube", "iss"]
    s["general"]["displays"] = ["bus", "tube"]                                   # unticked again: stays off
    assert settings.normalize(s)["general"]["displays"] == ["bus", "tube"]
    assert settings.normalize({"general": {"displays": old}})["general"]["displays"] == list(settings.MODES)



def test_the_general_tab_has_a_second_row_of_tabs(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
    for label in (">Screen<", ">Moments<", ">This board<"):
        assert label in html


def test_the_picture_can_be_turned_upside_down(client):
    def flip():
        with mock.patch.object(requests, "get", FakeTfl()):
            return client.get("/api/board/display", headers=AUTH).get_json()["flip"]
    assert flip() is False
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=_form(flip="1")).status_code == 302
        assert '<option value="1" selected>Upside down' in client.get(PAGE).get_data(as_text=True)
        assert client.post(PAGE, data=_form()).status_code == 302  # a page without the field: kept
    assert flip() is True
    with mock.patch.object(requests, "get", FakeTfl()):
        client.post(PAGE, data=_form(flip="0"))
    assert flip() is False
    assert settings.normalize({"general": {"flip": "yes"}})["general"]["flip"] is False
