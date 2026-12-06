"""Train display: National Rail departures, one platform, the LED and the
station search."""
import os
import sys
from unittest import mock
from urllib.parse import urlparse

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import rail, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401

LDBWS = "https://rail.test/LDBWS"


def svc(std, dest, plat="1", etd="On time", sid=None, calling=(), cancelled=False, operator="Southern", length=None,
        delay_reason=None):
    s = {"std": std, "etd": etd, "platform": plat, "operator": operator, "serviceID": sid or f"{std}-{dest}-{plat}",
         "isCancelled": cancelled, "destination": [{"locationName": dest, "crs": "XXX"}],
         "subsequentCallingPoints": [{"callingPoint": [{"locationName": c, "st": "", "et": "On time"} for c in calling]}]}
    if length:
        s["length"] = length
    if delay_reason:
        s["delayReason"] = delay_reason
    return s


class FakeRail:
    """Stands in for requests.get: departure boards by station and time
    offset, a station list, and TfL for everything else."""

    def __init__(self, boards=None, stations=None, name="Clapham Junction"):
        self.boards = boards or {}  # (crs, offset) -> [services]
        self.stations = stations
        self.name = name
        self.calls = []
        self.tfl = FakeTfl()

    def __call__(self, url, params=None, headers=None, timeout=None):
        if not url.startswith("https://rail.test"):
            return self.tfl(url, params=params, timeout=timeout)
        self.calls.append((url, dict(params or {}), dict(headers or {})))
        resp = mock.Mock()
        resp.raise_for_status = lambda: None
        resp.status_code = 200
        path = urlparse(url).path
        if path.startswith("/stations"):
            resp.json = lambda: self.stations
            return resp
        crs = path.rsplit("/", 1)[-1]
        if crs not in {c for c, _ in self.boards} and self.boards:
            resp.status_code = 400
            return resp
        services = self.boards.get((crs, int((params or {}).get("timeOffset", 0))), [])
        resp.json = lambda: {"locationName": self.name, "crs": crs, "platformAvailable": True,
                             "trainServices": services, "nrccMessages": [{"Value": "<p>Engineering works.</p>"}]}
        return resp


@pytest.fixture(autouse=True)
def rail_env():
    rail._CACHE.clear()
    with mock.patch.object(rail, "RAIL_LDBWS_URL", LDBWS), mock.patch.object(rail, "RAIL_API_KEY", "k"), \
         mock.patch.object(rail, "RAIL_STATIONS_URL", "https://rail.test/stations"), \
         mock.patch.object(rail, "RAIL_STATIONS_KEY", "k"):
        yield


def use_trains(**train):
    s = settings.load_settings(BOARD)
    s["mode"] = "train"
    s["train"].update({"crs": "CLJ", "station": "Clapham Junction"} | train)
    settings.save_settings(BOARD, s)


def display(client, fake):
    with mock.patch.object(requests, "get", fake):
        return client.get("/api/board/display", headers=AUTH).get_json()


# ---------- the display ----------

def test_departures_board(client):
    use_trains()
    fake = FakeRail({("CLJ", 0): [
        svc("07:32", "London Waterloo", "3"),
        svc("07:34", "Guildford", "", etd="07:39*"),
        svc("07:35", "Brighton", "13", cancelled=True, etd="Cancelled"),
        svc("07:36", "Reading", "5", etd="Delayed"),
        svc("07:38", "Dorking", "7", etd="07:38"),
        svc("07:40", "Epsom", "8"),
    ]})
    body = display(client, fake)
    assert body["mode"] == "train" and body["layout"] == "board" and body["title"] == "Clapham Junction"
    assert body["items"] == [
        {"time": "07:32", "dest": "London Waterloo", "plat": "3", "status": "On time", "state": "ok"},
        {"time": "07:34", "dest": "Guildford", "plat": "", "status": "Exp 07:39", "state": "late"},
        {"time": "07:35", "dest": "Brighton", "plat": "13", "status": "Cancelled", "state": "cancelled"},
        {"time": "07:36", "dest": "Reading", "plat": "5", "status": "Delayed", "state": "late"},
        {"time": "07:38", "dest": "Dorking", "plat": "7", "status": "On time", "state": "ok"},
    ]
    assert body["led"] == "green"
    url, params, headers = fake.calls[0]
    assert url == f"{LDBWS}/api/20220120/GetDepBoardWithDetails/CLJ"
    assert headers["x-apikey"] == "k" and "filterCrs" not in params
    assert not headers["User-Agent"].startswith("python-requests")  # refused by the marketplace


@pytest.mark.parametrize("etd,cancelled,led", [("On time", False, "green"), ("07:40", False, "amber"),
                                               ("Cancelled", True, "red")])
def test_led_follows_next_train(client, etd, cancelled, led):
    use_trains()
    assert display(client, FakeRail({("CLJ", 0): [svc("07:32", "Epsom", etd=etd, cancelled=cancelled)]}))["led"] == led


def test_led_off(client):
    use_trains(led="off")
    assert display(client, FakeRail({("CLJ", 0): [svc("07:32", "Epsom")]}))["led"] == "off"


def test_no_trains_shows_the_station_message(client):
    use_trains()
    body = display(client, FakeRail({("CLJ", 0): []}))
    assert body["items"] == [] and body["led"] == "off" and body["note"] == "Engineering works."


def test_calling_at_filter(client):
    use_trains(to_crs="WAT", to_station="London Waterloo")
    fake = FakeRail({("CLJ", 0): [svc("07:32", "London Waterloo")]})
    display(client, fake)
    assert fake.calls[0][1].items() >= {"filterCrs": "WAT", "filterType": "to"}.items()


def test_platform_indicator(client):
    use_trains(platform="3")
    fake = FakeRail({("CLJ", 0): [
        svc("07:32", "London Waterloo", "3", calling=["Vauxhall", "London Waterloo"], length=10,
            operator="South Western Railway"),
        svc("07:33", "Epsom", "8"),
        svc("07:41", "London Waterloo", "3", etd="07:44"),
    ]})
    body = display(client, fake)
    assert body["layout"] == "platform" and body["platform"] == "3"
    assert [i["time"] for i in body["items"]] == ["07:32", "07:41"]
    assert body["items"][0]["calling"] == ("Calling at: Vauxhall and London Waterloo.  "
                                           "A South Western Railway service.  This train has 10 coaches.")
    assert "calling" not in body["items"][1]


def test_platform_looks_further_ahead_at_a_busy_station(client):
    use_trains(platform="3")
    first = [svc(f"07:{m}", "Elsewhere", "9") for m in range(31, 41)]  # 10 services, none on 3
    later = [svc("07:42", "London Waterloo", "3"), svc("07:44", "Woking", "3"), svc("07:47", "Epsom", "3")]
    fake = FakeRail({("CLJ", 0): first, ("CLJ", 11): later})
    body = display(client, fake)
    assert [i["dest"] for i in body["items"]] == ["London Waterloo", "Woking", "Epsom"]
    assert [c[1]["timeOffset"] for c in fake.calls] == [0, 11]


def test_calling_text_skips_cancelled_stops_and_gives_the_reason():
    s = svc("07:32", "X", calling=["A", "B"], delay_reason="This train has been delayed by a signal failure")
    s["subsequentCallingPoints"][0]["callingPoint"][0]["isCancelled"] = True
    assert rail.calling_text(s) == ("Calling at: B.  A Southern service.  "
                                    "This train has been delayed by a signal failure.")


def test_no_station_chosen(client):
    s = settings.load_settings(BOARD)
    s["mode"] = "train"
    settings.save_settings(BOARD, s)
    fake = FakeRail()
    body = display(client, fake)
    assert body["items"] == [] and body["note"] == "Choose a station on the settings page"
    assert fake.calls == []


def test_not_configured_on_the_server(client):
    use_trains()
    with mock.patch.object(rail, "RAIL_API_KEY", ""):
        body = display(client, FakeRail())
    assert body["note"] == "Train times aren't set up on this server"


def test_no_rail_calls_while_screen_off(client):
    use_trains()
    s = settings.load_settings(BOARD)
    s["general"]["windows"] = [{"start": "09:00", "end": "10:00", "days": [0, 1, 2, 3, 4]}]
    settings.save_settings(BOARD, s)
    fake = FakeRail({("CLJ", 0): [svc("07:32", "Epsom")]})
    body = display(client, fake)
    assert body["screen"] == "off" and fake.calls == []


def test_results_are_cached(client):
    use_trains()
    fake = FakeRail({("CLJ", 0): [svc("07:32", "Epsom")]})
    display(client, fake)
    display(client, fake)
    assert len(fake.calls) == 1


# ---------- settings ----------

def test_choosing_a_station_takes_its_name_from_national_rail(client):
    fake = FakeRail({("CLJ", 0): [svc("07:32", "Epsom", "3")], ("WAT", 0): []})
    with mock.patch.object(requests, "get", fake):
        client.post(PAGE, data=_form(mode="train", train_crs="clj", train_to_crs="", train_platform="3",
                                     train_led="next", displays_shown="1",
                                     displays=["bus", "train"]))
    t = settings.load_settings(BOARD)["train"]
    assert (t["crs"], t["station"], t["platform"], settings.load_settings(BOARD)["mode"]) == \
        ("CLJ", "Clapham Junction", "3", "train")


def test_unknown_station_is_refused(client):
    fake = FakeRail({("CLJ", 0): []})
    with mock.patch.object(requests, "get", fake):
        resp = client.post(PAGE, data=_form(mode="train", train_crs="ZZZ"))
    assert "doesn&#39;t know a station with code ZZZ" in resp.get_data(as_text=True)
    assert settings.load_settings(BOARD)["train"]["crs"] == ""


def test_train_display_needs_a_station(client):
    with mock.patch.object(requests, "get", FakeRail()):
        resp = client.post(PAGE, data=_form(mode="train", train_crs=""))
    assert "Choose a station for the train display" in resp.get_data(as_text=True)


def test_bad_platform_is_refused(client):
    use_trains()
    with mock.patch.object(requests, "get", FakeRail({("CLJ", 0): []})):
        resp = client.post(PAGE, data=_form(mode="train", train_platform="3; drop"))
    assert "short number or letter" in resp.get_data(as_text=True)


def test_page_lists_platforms_in_use(client):
    use_trains(platform="3")
    fake = FakeRail({("CLJ", 0): [svc("07:32", "A", "10"), svc("07:33", "B", "3"), svc("07:34", "C", "")]})
    with mock.patch.object(requests, "get", fake):
        html = client.get(PAGE).get_data(as_text=True)
    assert html.index('<option value="3" selected>') < html.index('<option value="10" >')


def test_station_search(client):
    stations = {"Stations": {"Station": [
        {"CrsCode": "CLJ", "Name": "Clapham Junction"},
        {"CrsCode": "CLP", "Name": "Clapham High Street"},
        {"CrsCode": "CLA", "Name": "Clapham (North Yorkshire)"},
        {"CrsCode": "WAT", "Name": "London Waterloo"},
    ]}}
    with mock.patch.object(requests, "get", FakeRail(stations=stations)):
        found = client.get(f"{PAGE}/train/stations?q=clapham").get_json()
        by_code = client.get(f"{PAGE}/train/stations?q=wat").get_json()
    assert [s["crs"] for s in found] == ["CLA", "CLP", "CLJ"]
    assert by_code[0] == {"crs": "WAT", "name": "London Waterloo"}


def test_station_search_by_code_without_a_station_list(client):
    with mock.patch.object(rail, "RAIL_STATIONS_URL", ""), \
         mock.patch.object(requests, "get", FakeRail({("CLJ", 0): []})):
        assert client.get(f"{PAGE}/train/stations?q=clj").get_json() == [{"crs": "CLJ", "name": "Clapham Junction"}]
        assert client.get(f"{PAGE}/train/stations?q=clapham").get_json() == []


def test_station_info_endpoint(client):
    with mock.patch.object(requests, "get", FakeRail({("CLJ", 0): [svc("07:32", "A", "2"), svc("07:33", "B", "2")]})):
        assert client.get(f"{PAGE}/train/station?crs=CLJ").get_json() == {
            "crs": "CLJ", "name": "Clapham Junction", "platforms": ["2"], "platforms_shown": True}
        assert client.get(f"{PAGE}/train/station?crs=12").status_code == 404


def test_old_settings_gain_train_defaults(client):
    s = settings.normalize({"mode": "bus", "general": {"displays": ["bus", "tube"]}})
    assert s["train"] == settings.DEFAULT_SETTINGS["train"]
    assert "train" not in s["general"]["displays"]


def test_holding_boot_swaps_platform_and_whole_station(client):
    use_trains(platform="3")
    fake = FakeRail({("CLJ", 0): [svc("07:32", "London Waterloo", "3"), svc("07:33", "Epsom", "8")]})

    def hold():
        return client.post("/api/board/hold?mode=train", headers=AUTH).get_json()

    reply = hold()
    assert reply["done"] and reply["whole_station"] is True
    body = display(client, fake)
    assert body["layout"] == "board" and len(body["items"]) == 2 and body["platform"] == "3"
    saved = settings.load_settings(BOARD)["train"]
    assert saved["platform"] == "3" and saved["whole_station"] is True      # saved: the settings page follows
    assert 'name="train_whole_station" value="1" checked' in client.get(PAGE).get_data(as_text=True)
    assert hold()["whole_station"] is False and display(client, fake)["layout"] == "platform"   # and back
    assert settings.load_settings(BOARD)["train"]["whole_station"] is False


def test_whole_station_from_the_settings_page(client):
    use_trains(platform="3")
    s = settings.load_settings(BOARD)
    form = _form(mode="train", train_crs="CLJ", train_platform="3", train_whole_station="1")
    with mock.patch.object(rail, "station_info", return_value={"crs": "CLJ", "name": "Clapham Junction"}):
        client.post(PAGE, data=form)
    assert settings.load_settings(BOARD)["train"]["whole_station"] is True
    form.pop("train_whole_station")
    with mock.patch.object(rail, "station_info", return_value={"crs": "CLJ", "name": "Clapham Junction"}):
        client.post(PAGE, data=form)
    assert settings.load_settings(BOARD)["train"]["whole_station"] is False


def test_holding_boot_without_a_platform_does_nothing(client):
    use_trains()
    assert client.post("/api/board/hold?mode=train", headers=AUTH).get_json()["done"] is False
