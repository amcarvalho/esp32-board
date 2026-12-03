"""Board health reports and offline alerts."""
import os
import sys
import time
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import boards, health, mailer, settings
from test_settings import AUTH, BOARD, OWNER, PAGE, FakeTfl, _form, client, fresh  # noqa: F401

HEALTH = "rssi=-61;heap=141312;up=7300;reset=brownout"
EMAIL = {"RESEND_API_KEY": "k", "EMAIL_FROM": "Board <b@example.com>", "ADMIN_EMAILS": OWNER}


def check_in(c, header=HEALTH):
    with mock.patch.object(requests, "get", FakeTfl()):
        return c.get("/api/board/display", headers={**AUTH, "X-Board-Health": header})


def test_parse_keeps_only_sane_values():
    assert health.parse(HEALTH) == {"rssi": -61, "heap": 141312, "up": 7300, "reset": "brownout"}
    assert health.parse("rssi=x;heap=;reset=<script>;evil=1") == {}
    assert health.parse(None) == {}


def test_admin_and_owner_see_it(client):
    check_in(client)
    with mock.patch.dict(os.environ, {"ADMIN_EMAILS": OWNER}):
        page = client.get("/admin").get_data(as_text=True)
    assert 'class="pill online">Online' in page and "bars bars-3" in page and "Good" in page
    assert "-61 dBm" in page and "138 KB free" in page
    assert '2 h <span class="err-text">· power dip' in page   # a power dip is worth a look
    with mock.patch.object(requests, "get", FakeTfl()):
        assert "Wi-Fi signal: good." in client.get(PAGE).get_data(as_text=True)


def test_offline_owner_emailed_once_until_back(client):
    check_in(client)
    now = time.time()
    link = lambda b: f"https://example.test/b/{b}"  # noqa: E731
    sent = mock.Mock(return_value=mock.Mock(status_code=200))
    with mock.patch.dict(os.environ, EMAIL), mock.patch.object(requests, "post", sent):
        assert health.check(now + 60, now - 3600, link) == []                 # seen a minute ago
        assert health.check(now + 16 * 60, now + 10 * 60, link) == []         # server only just started
        assert health.check(now + 16 * 60, now - 3600, link) == [BOARD]
        assert health.check(now + 30 * 60, now - 3600, link) == []            # only once
        check_in(client)                                                     # back
        assert health.check(time.time() + 16 * 60, now - 3600, link) == [BOARD]
    body = sent.call_args_list[0].kwargs["json"]
    assert body["to"] == [OWNER] and body["subject"] == "Board K7M2-9QX4 is offline"
    assert f"https://example.test/b/{BOARD}" in body["text"]


def test_owner_can_turn_alerts_off(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        assert 'name="offline_email" checked' in client.get(PAGE).get_data(as_text=True)
        assert client.post(PAGE, data=_form(offline_email_shown="1")).status_code == 302
    assert settings.load_settings(BOARD)["general"]["offline_email"] is False
    check_in(client)
    sent = mock.Mock()
    with mock.patch.dict(os.environ, EMAIL), mock.patch.object(requests, "post", sent):
        health.check(time.time() + 16 * 60, 0, lambda b: "")
    sent.assert_not_called()


def test_unpaired_boards_never_alert(fresh):
    fresh.post("/api/board/register", json={"id": BOARD, "secret": AUTH["Authorization"][7:]})
    check_in(fresh)
    assert health.check(time.time() + 3600, 0, lambda b: "") == []
