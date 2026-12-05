"""This day in history: events from Wikipedia, one every few minutes."""
import os
import sys
from datetime import datetime
from unittest import mock

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import clock, history, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401

DEC5 = datetime(2026, 12, 5, 10, 0, tzinfo=clock.LOCAL_TZ)
EVENTS = [{"year": 1958, "text": "Britain’s first motorway, the Preston Bypass (pictured in 1960), opened to the public."},
          {"year": 1914, "text": "The Imperial Trans-Antarctic Expedition began."},
          {"year": 1914, "text": "The Imperial Trans-Antarctic Expedition began."},  # the feed repeats some
          {"year": 2000, "text": "x" * 300},            # too long for the screen
          {"year": "?", "text": "no year"}]


class FakeWiki:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls.append(url)
        if self.fail:
            raise requests.ConnectionError("down")
        resp = mock.Mock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {"selected": EVENTS}
        return resp


@pytest.fixture(autouse=True)
def clean():
    history._CACHE.clear()
    yield


def get(now, interval=2, fake=None):
    s = settings.normalize({"history": {"interval": interval}})
    with mock.patch.object(requests, "get", fake or FakeWiki()):
        return history.get_history(s, now)


def test_one_event_with_how_long_ago():
    found = get(DEC5)
    [e] = found["items"]
    assert found["title"] == "5 December" and found["position"].endswith("of 2")
    assert (e["year"], e["ago"]) in {("1958", "68 years ago"), ("1914", "112 years ago")}


def test_events_cleaned_and_filtered():
    with mock.patch.object(requests, "get", FakeWiki()) as fake:
        events = history.events_for(12, 5)
        history.events_for(12, 5)
    assert [e["year"] for e in events] == [1958, 1914]
    # Curly quote to ASCII; the note about Wikipedia's picture dropped.
    assert events[0]["text"] == "Britain's first motorway, the Preston Bypass, opened to the public."
    assert fake.calls == ["https://en.wikipedia.org/api/rest_v1/feed/onthisday/selected/12/05"]  # cached


def test_changes_every_interval_and_comes_back_round():
    a, b, c = (get(DEC5.replace(minute=m))["items"][0]["year"] for m in (0, 2, 4))
    assert a != b and a == c
    assert get(DEC5.replace(minute=1))["items"][0]["year"] == a  # same within the interval


def test_wikipedia_down():
    assert get(DEC5, fake=FakeWiki(fail=True))["note"] == "Couldn't reach Wikipedia just now"


def test_display_endpoint(client):
    s = settings.load_settings(BOARD)
    s["mode"] = "history"
    s["general"]["windows"] = [{"start": "00:00", "end": "23:59", "days": list(range(7))}]
    settings.save_settings(BOARD, s)
    with mock.patch.object(clock, "local_now", return_value=DEC5), mock.patch.object(requests, "get", FakeWiki()):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "history" and body["theme"] == "light" and body["led"] == "off"
    assert body["title"] == "5 December" and len(body["items"]) == 1


def test_interval_from_the_form(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=_form(history_interval="5")).status_code == 302
        assert settings.load_settings(BOARD)["history"]["interval"] == 5
        client.post(PAGE, data=_form(history_interval="7"))
    assert settings.load_settings(BOARD)["history"]["interval"] == 5


def test_bad_saved_interval():
    assert settings.normalize({"history": {"interval": 7}})["history"]["interval"] == 2


def test_holding_boot_skips_to_the_next_event(client):
    s = settings.load_settings(BOARD)
    s["mode"] = "history"
    s["general"]["windows"] = [{"start": "00:00", "end": "23:59", "days": list(range(7))}]
    settings.save_settings(BOARD, s)
    history._SKIPS.clear()

    def shown(now):
        with mock.patch.object(clock, "local_now", return_value=now), mock.patch.object(requests, "get", FakeWiki()):
            return client.get("/api/board/display", headers=AUTH).get_json()["items"][0]["year"]

    first = shown(DEC5)
    with mock.patch.object(clock, "local_now", return_value=DEC5):
        assert client.post("/api/board/hold?mode=history", headers=AUTH).get_json()["done"]
    assert shown(DEC5) != first
    assert shown(DEC5.replace(day=6)) == shown(DEC5.replace(day=6))  # a new day: no skips carried over
    assert history._skips(BOARD, DEC5.replace(day=6)) == 0
