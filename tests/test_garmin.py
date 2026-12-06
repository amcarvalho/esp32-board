"""Running (Garmin Connect's Personal API): the key's safety and the totals."""
import base64
import json
import os
import sys
import time
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest
import requests

from esp32board import accounts, boards, garmin, secretbox, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh, london, sign_in  # noqa: F401

KEY = "gcp-personal-key-abcd1234"


def jwt(exp):
    part = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJIUzI1NiJ9.{part}.signature"


TOKEN = jwt(time.time() + 24 * 3600)


def run(day, km, minutes, moving=True):
    a = {"activityId": 1, "startTimeLocal": f"{day} 08:00:00", "distance": km * 1000,
         "duration": minutes * 60 + 120, "activityType": {"typeKey": "running"}}
    if moving:
        a["movingDuration"] = minutes * 60
    return a


# Monday 30 Nov 2026 is "now" (the fixture's clock).
RUNS = [run("2026-11-30", 5.2, 27), run("2026-11-29", 10, 55), run("2026-11-14", 21.1, 115),
        run("2026-10-01", 8, 44, moving=False), run("2025-12-31", 99, 600)]


class FakeGarmin:
    def __init__(self, token_status=200, runs=None, page=None):
        self.token_status, self.runs, self.page = token_status, RUNS if runs is None else runs, page
        self.posts, self.gets = [], []

    def post(self, url, headers=None, timeout=None, allow_redirects=True, **kw):
        self.posts.append(url)
        resp = mock.Mock()
        resp.status_code = self.token_status if headers.get("Authorization") == f"ApiKey {KEY}" else 401
        resp.text = TOKEN + "\n"
        return resp

    def get(self, url, params=None, headers=None, timeout=None, allow_redirects=True, **kw):
        if "garmin" not in url:
            return FakeTfl()(url, params=params, timeout=timeout)
        self.gets.append(dict(params))
        resp = mock.Mock()
        resp.status_code = 200 if headers.get("Authorization") == f"Bearer {TOKEN}" else 401
        found = [a for a in self.runs if params["startDate"] <= a["startTimeLocal"][:10] <= params["endDate"]]
        size = self.page or params["limit"]
        resp.json.return_value = found[params["start"]:params["start"] + size] if self.page is None else \
            found[(params["start"] // params["limit"]) * size:(params["start"] // params["limit"] + 1) * size]
        return resp


@pytest.fixture(autouse=True)
def _clean():
    garmin._CACHE.clear()
    garmin._ACCESS.clear()
    yield


def _patched(fake):
    return mock.patch.multiple(requests, get=fake.get, post=fake.post)


def _with_key(screen_always=True):
    s = settings.load_settings(BOARD)
    s["running"]["key"] = secretbox.encrypt(KEY)
    s["mode"] = "running"
    s["general"]["displays"].append("running")
    if screen_always:
        s["general"]["screen"] = "always"
    settings.save_settings(BOARD, s)


# ---------- the key on the settings page ----------

def test_key_is_saved_encrypted_and_never_shown(client):
    fake = FakeGarmin()
    with _patched(fake):
        assert client.post(PAGE, data=_form(running_shown="1", running_key=KEY)).status_code == 302
    stored = settings.load_settings(BOARD)["running"]["key"]
    assert stored and secretbox.decrypt(stored) == KEY
    assert fake.posts == [garmin.HOST + garmin.TOKEN]
    with boards.db.connect() as conn:
        raw = conn.execute("SELECT settings FROM boards WHERE id = ?", (BOARD,)).fetchone()["settings"]
    assert KEY not in raw
    html = client.get(PAGE).get_data(as_text=True)
    assert KEY not in html and "••••1234" in html


def test_a_rejected_key_is_not_saved(client):
    with _patched(FakeGarmin()):
        resp = client.post(PAGE, data=_form(running_shown="1", running_key="wrong-key"))
    assert resp.status_code == 400 and "didn&#39;t accept the API key" in resp.get_data(as_text=True)
    assert settings.load_settings(BOARD)["running"]["key"] == ""


def test_blank_keeps_and_remove_deletes(client):
    _with_key()
    assert client.post(PAGE, data=_form(running_shown="1")).status_code == 302
    assert secretbox.decrypt(settings.load_settings(BOARD)["running"]["key"]) == KEY
    assert client.post(PAGE, data=_form(running_shown="1", running_remove="1")).status_code == 302
    assert settings.load_settings(BOARD)["running"]["key"] == ""


def test_only_the_owner_can_set_the_key(client):
    client.post(PAGE + "/share", data={"email": "partner@example.com"})
    sign_in(client, "partner@example.com")
    html = client.get(PAGE).get_data(as_text=True)
    assert 'name="running_key"' not in html and "Only the board's owner can add or change the Garmin key" in html
    with _patched(FakeGarmin()):
        assert client.post(PAGE, data=_form(running_shown="1", running_key=KEY)).status_code == 302
    assert settings.load_settings(BOARD)["running"]["key"] == ""


def test_handing_over_or_removing_deletes_the_key(client):
    _with_key()
    client.post(PAGE + "/share", data={"email": "partner@example.com"})
    partner = accounts.user_for_email("partner@example.com", create=False)
    assert client.post(f"{PAGE}/members/{partner}/owner").status_code == 302
    assert settings.load_settings(BOARD)["running"]["key"] == ""


def test_removed_board_keeps_no_key_for_copying(client):
    _with_key()
    assert client.post(PAGE + "/remove").status_code == 200
    with boards.db.connect() as conn:
        for row in conn.execute("SELECT settings FROM saved_settings"):
            assert json.loads(row["settings"])["running"]["key"] == ""


def test_not_in_the_rotation_by_default(client):
    assert "running" not in settings.load_settings(BOARD)["general"]["displays"]
    old = {"general": {"displays": ["bus"], "known_displays": [m for m in settings.MODES if m != "running"]}}
    assert settings.normalize(old)["general"]["displays"] == ["bus"]


# ---------- the display ----------

def test_week_month_and_year(client):
    _with_key()
    fake = FakeGarmin()
    with _patched(fake):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "running" and body["title"] == "Garmin Connect" and body["unit"] == "km"
    assert body["items"] == [
        {"label": "This week", "distance": "5.2", "time": "27m", "pace": "5:12 /km", "runs": 1},   # Monday only
        {"label": "This month", "distance": "36.3", "time": "3h 17m", "pace": "5:26 /km", "runs": 3},
        {"label": "This year", "distance": "44.3", "time": "4h 03m", "pace": "5:29 /km", "runs": 4},  # no moving time: the duration
    ]
    assert fake.gets[0]["activityType"] == "running"
    assert (fake.gets[0]["startDate"], fake.gets[0]["endDate"]) == ("2026-01-01", "2026-11-30")
    assert body["led"] == "off" and KEY not in json.dumps(body) and TOKEN not in json.dumps(body)


def test_pages_through_and_caches(client):
    _with_key()
    many = [run("2026-11-02", 1, 6) for _ in range(250)]
    fake = FakeGarmin(runs=many)
    with _patched(fake):
        body = client.get("/api/board/display", headers=AUTH).get_json()
        client.get("/api/board/display", headers=AUTH)
    assert [g["start"] for g in fake.gets] == [0, 100, 200]  # then cached
    assert len(fake.posts) == 1 and body["items"][1]["distance"] == "250"


def test_no_calls_while_the_screen_is_off(client):
    _with_key(screen_always=False)
    s = settings.load_settings(BOARD)
    s["general"]["windows"] = [{"start": "06:00", "end": "07:00", "days": [0, 1, 2, 3, 4, 5, 6]}]
    settings.save_settings(BOARD, s)
    fake = FakeGarmin()
    with _patched(fake):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["screen"] == "off" and not fake.gets and not fake.posts


def test_expired_key(client):
    _with_key()
    with _patched(FakeGarmin(token_status=401)):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["items"] == [] and "didn't accept the API key" in body["note"]


def test_without_a_key(client):
    s = settings.load_settings(BOARD)
    s["mode"] = "running"
    s["general"]["displays"].append("running")
    settings.save_settings(BOARD, s)
    body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["note"].startswith("Add your Garmin personal API key") and body["items"] == []


def test_new_year_week_counts_last_years_days(fresh):
    fake = FakeGarmin(runs=[run("2025-12-29", 6, 30), run("2026-01-01", 4, 20)])
    cfg = {"key": secretbox.encrypt(KEY)}
    with _patched(fake):
        body = garmin.get_running("X", {"running": cfg}, now=london(2026, 1, 1, 9, 0))
    assert [i["distance"] for i in body["items"]] == ["10.0", "4.0", "4.0"]
    assert fake.gets[0]["startDate"] == "2025-12-29"


def test_token_reused_until_near_expiry(fresh):
    cfg = {"key": secretbox.encrypt(KEY)}
    fake = FakeGarmin()
    with _patched(fake):
        garmin._token("X", cfg)
        garmin._token("X", cfg)
    assert len(fake.posts) == 1 and garmin._ACCESS["X"]["expires"] > time.time() + 23 * 3600


def test_formats():
    assert garmin.km(5230) == "5.2" and garmin.km(523400) == "523" and garmin.km(1204000) == "1,204"
    assert garmin.duration(42 * 60) == "42m" and garmin.duration(65 * 60) == "1h 05m"
    assert garmin.duration(123 * 3600 + 59) == "123h" and garmin.duration(0) == "0m"
    assert garmin.pace(27 * 60, 5200) == "5:12 /km" and garmin.pace(0, 0) == "-"
    assert garmin.pace(3599, 10000) == "6:00 /km"  # 359.9 s rounds up to the minute
