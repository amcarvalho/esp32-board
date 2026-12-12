"""Headlines: BBC News, one at a time, holding BOOT skips."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from datetime import datetime
from unittest import mock

import pytest
import requests

from esp32board import clock, headlines, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401

FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>BBC News</title>
<item><title><![CDATA[Storm brings snow to the north]]></title>
  <description><![CDATA[Up to 20cm is expected on higher ground.]]></description>
  <pubDate>Mon, 30 Nov 2026 07:00:00 GMT</pubDate></item>
<item><title>Bank holds rates</title><description>Rates stay at 3.5%.</description>
  <pubDate>Sun, 29 Nov 2026 09:30:00 GMT</pubDate></item>
<item><title>Bank holds rates</title><description>The same story again.</description></item>
<item><title>Museum reopens</title><description></description><pubDate>nonsense</pubDate></item>
</channel></rss>"""


class FakeBBC:
    def __init__(self, body=FEED, fail=False):
        self.body, self.fail, self.urls = body, fail, []

    def __call__(self, url, **kw):
        self.urls.append(url)
        if self.fail:
            raise requests.ConnectionError("down")
        r = mock.Mock(status_code=200, content=self.body)
        r.raise_for_status = lambda: None
        return r


@pytest.fixture(autouse=True)
def _empty():
    headlines._CACHE.clear()
    headlines._SKIPS.clear()
    yield


def show(client, **cfg):
    s = settings.load_settings(BOARD)
    s["mode"], s["general"]["screen"] = "headlines", "always"
    s["headlines"].update(cfg)
    settings.save_settings(BOARD, s)


def test_one_headline_at_a_time_with_how_long_ago(client):
    show(client)
    fake = FakeBBC()
    with mock.patch.object(requests, "get", fake):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "headlines" and body["led"] == "off" and body["theme"] == "dark"
    assert body["title"] == "BBC News" and body["position"] == "1 of 3"   # 07:30, every 2 min: step 225
    assert body["items"] == [{"title": "Storm brings snow to the north", "text": "Up to 20cm is expected on higher ground.",
                              "ago": "30 min ago"}]
    assert fake.urls == [headlines.SECTIONS["top"][1]]


def test_holding_boot_skips_and_the_feed_is_cached(client):
    show(client, section="uk")
    fake = FakeBBC()
    with mock.patch.object(requests, "get", fake):
        assert client.post("/api/board/hold?mode=headlines", headers=AUTH).status_code == 200
        body = client.get("/api/board/display", headers=AUTH).get_json()
        assert body["title"] == "BBC UK" and body["position"] == "2 of 3"
        assert body["items"][0]["ago"] == "22 h ago"
        client.post("/api/board/hold?mode=headlines", headers=AUTH)
        third = client.get("/api/board/display", headers=AUTH).get_json()["items"][0]
        assert third == {"title": "Museum reopens", "text": "", "ago": ""}
    assert fake.urls == [headlines.SECTIONS["uk"][1]]


def test_bbc_down_says_so_and_keeps_old_headlines(client):
    show(client)
    with mock.patch.object(requests, "get", FakeBBC(fail=True)):
        assert client.get("/api/board/display", headers=AUTH).get_json()["note"] == "Couldn't reach BBC News just now"
    with mock.patch.object(requests, "get", FakeBBC(body=b"<not xml")):
        assert "note" in client.get("/api/board/display", headers=AUTH).get_json()
    with mock.patch.object(requests, "get", FakeBBC()):
        client.get("/api/board/display", headers=AUTH)
    headlines._CACHE["top"]["timestamp"] = 0           # stale
    with mock.patch.object(requests, "get", FakeBBC(fail=True)):
        assert client.get("/api/board/display", headers=AUTH).get_json()["items"][0]["title"] == "Storm brings snow to the north"


def test_settings_page_saves_the_section_and_interval(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
        assert 'name="headlines_section"' in html and ">Technology<" in html
        assert client.post(PAGE, data=_form(headlines_section="technology", headlines_interval="5")).status_code == 302
    h = settings.load_settings(BOARD)["headlines"]
    assert (h["section"], h["interval"]) == ("technology", 5)
    assert settings.normalize({"headlines": {"section": "gossip", "interval": 7}})["headlines"] == \
        {"section": "top", "interval": 2, "theme": "dark"}
