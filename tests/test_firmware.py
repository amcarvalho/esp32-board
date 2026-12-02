"""Firmware updates: uploads from GitHub, channels, and which boards are
offered which release, when."""
import hashlib
import os
import sqlite3
import sys
from datetime import datetime
from unittest import mock

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import clock, db, firmware, settings
from test_settings import AUTH, BOARD, MONDAY_0730, FakeTfl, client, fresh  # noqa: F401

TOKEN = "upload-token"
ENV = {"FIRMWARE_UPLOAD_TOKEN_SHA256": hashlib.sha256(TOKEN.encode()).hexdigest()}
UPLOAD = {"Authorization": "Bearer " + TOKEN}
IMAGE = b"\xe9" + b"\x00" * 999
EVENING = MONDAY_0730.replace(hour=20)  # outside the default schedule: screen off


def upload(c, version, data=IMAGE, headers=UPLOAD):
    with mock.patch.dict(os.environ, ENV):
        return c.post(f"/api/firmware/{version}", data=data, headers=headers)


def display(c, version="1.0.0", failed=None, wake=False):
    headers = {**AUTH, "X-Firmware": version, **({"X-Firmware-Failed": failed} if failed else {})}
    with mock.patch.object(requests, "get", FakeTfl()):
        return c.get("/api/board/display" + ("?wake=1" if wake else ""), headers=headers).get_json()


def at(when):
    return mock.patch.object(clock, "local_now", return_value=when)


# ---------- uploads ----------

def test_upload_needs_the_token(fresh):
    assert upload(fresh, "1.0.0", headers={}).status_code == 401
    assert upload(fresh, "1.0.0", headers={"Authorization": "Bearer wrong"}).status_code == 401
    # No token configured on the server: nobody can upload.
    assert fresh.post("/api/firmware/1.0.0", data=IMAGE, headers=UPLOAD).status_code == 401
    assert firmware.channels() == {}


@pytest.mark.parametrize("version,data", [("1.0", IMAGE), ("1.0.0-dev", IMAGE), ("../x", IMAGE),
                                          ("1.0.0", b""), ("1.0.0", b"\x00" * 10),
                                          ("1.0.0", b"\xe9" * (firmware.MAX_SIZE + 1))])
def test_upload_rejects_bad_builds(fresh, version, data):
    assert upload(fresh, version, data).status_code in (400, 404)
    assert firmware.channels() == {}


def test_upload_goes_to_beta_then_promote_to_stable(fresh):
    assert upload(fresh, "1.0.0").status_code == 201
    assert firmware.channels() == {"beta": "1.0.0"}
    with open(firmware.path_for("1.0.0"), "rb") as f:
        assert f.read() == IMAGE
    with mock.patch.dict(os.environ, ENV):
        assert fresh.post("/api/firmware/1.0.0/promote", headers=UPLOAD).status_code == 200
        assert fresh.post("/api/firmware/9.9.9/promote", headers=UPLOAD).status_code == 404
        assert fresh.post("/api/firmware/1.0.0/promote").status_code == 401
    assert firmware.channels() == {"beta": "1.0.0", "stable": "1.0.0"}


# ---------- reporting ----------

def test_board_reports_its_version(client):
    display(client, "1.0.0", failed="1.1.0")
    with sqlite3.connect(db.DB_FILE) as conn:
        assert conn.execute("SELECT firmware, firmware_failed, channel FROM boards").fetchone() == \
            ("1.0.0", "1.1.0", "stable")


def test_old_database_gets_the_new_columns(tmp_path):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE boards (id TEXT PRIMARY KEY, secret_hash TEXT NOT NULL, name TEXT NOT NULL "
                     "DEFAULT '', settings TEXT NOT NULL, pair_code TEXT, pair_expires REAL, created_at REAL "
                     "NOT NULL, last_seen_at REAL, last_via TEXT)")
        conn.execute("INSERT INTO boards (id, secret_hash, settings, created_at) VALUES ('A', 'h', '{}', 0)")
    with mock.patch.object(db, "DB_FILE", path), db.connect() as conn:
        assert dict(conn.execute("SELECT channel, firmware FROM boards").fetchone()) == \
            {"channel": "stable", "firmware": None}


# ---------- who gets what ----------

def test_stable_board_waits_for_promotion(client):
    upload(client, "1.1.0")
    with at(EVENING):
        assert "update" not in display(client)          # beta only
        firmware.promote("1.1.0")
        assert display(client)["update"] == {"version": "1.1.0", "url": "/api/board/firmware/1.1.0.bin",
                                             "size": len(IMAGE)}
        assert "update" not in display(client, "1.1.0")  # already there


def test_beta_board_gets_new_releases_first(client):
    firmware.set_channel(BOARD, "beta")
    upload(client, "1.1.0")
    with at(EVENING):
        assert display(client)["update"]["version"] == "1.1.0"


def test_failed_release_not_offered_again(client):
    firmware.set_channel(BOARD, "beta")
    upload(client, "1.1.0")
    with at(EVENING):
        assert "update" not in display(client, "1.0.0", failed="1.1.0")
        upload(client, "1.1.1")
        assert display(client, "1.0.0", failed="1.1.0")["update"]["version"] == "1.1.1"


def test_old_firmware_without_a_version_left_alone(client):
    firmware.set_channel(BOARD, "beta")
    upload(client, "1.1.0")
    with at(EVENING), mock.patch.object(requests, "get", FakeTfl()):
        assert "update" not in client.get("/api/board/display", headers=AUTH).get_json()


def test_dev_build_only_moves_forward(client):
    firmware.set_channel(BOARD, "beta")
    upload(client, "1.1.0")
    with at(EVENING):
        assert display(client, "1.0.0-dev")["update"]["version"] == "1.1.0"
        assert "update" not in display(client, "1.1.0-dev")   # working on it: leave it
        assert "update" not in display(client, "1.2.0-dev")


def test_release_build_can_go_back(client):
    upload(client, "1.0.0")
    firmware.promote("1.0.0")
    with at(EVENING):
        assert display(client, "1.1.0")["update"]["version"] == "1.0.0"


# ---------- when ----------

def test_not_while_someone_is_looking(client):
    firmware.set_channel(BOARD, "beta")
    upload(client, "1.1.0")
    assert "update" not in display(client)                         # 07:30 Monday: screen on
    with at(EVENING):
        assert "update" not in display(client, wake=True)          # woken by its button
        assert "update" in display(client)                         # screen off


def test_always_on_screen_updates_at_the_quiet_hour(client):
    firmware.set_channel(BOARD, "beta")
    upload(client, "1.1.0")
    s = settings.load_settings(BOARD)
    s["general"]["screen"] = "always"
    settings.save_settings(BOARD, s)
    with at(EVENING):
        assert "update" not in display(client)
    with at(datetime(2026, 11, 30, firmware.QUIET_HOUR, 10, tzinfo=MONDAY_0730.tzinfo)):
        assert "update" in display(client)


def test_unpaired_board_updates_straight_away(fresh):
    fresh.post("/api/board/register", json={"id": BOARD, "secret": AUTH["Authorization"][7:]})
    upload(fresh, "1.1.0")
    firmware.promote("1.1.0")
    body = display(fresh)
    assert body["mode"] == "pair" and body["update"]["version"] == "1.1.0"


# ---------- download ----------

def test_download_needs_a_board(client):
    upload(client, "1.1.0")
    assert client.get("/api/board/firmware/1.1.0.bin").status_code == 401
    resp = client.get("/api/board/firmware/1.1.0.bin", headers=AUTH)
    assert resp.status_code == 200 and resp.data == IMAGE
    assert client.get("/api/board/firmware/9.9.9.bin", headers=AUTH).status_code == 404


def test_settings_page_shows_the_firmware(client):
    firmware.set_channel(BOARD, "beta")
    display(client, "1.2.0")
    with mock.patch.object(requests, "get", FakeTfl()):
        page = client.get(f"/b/{BOARD}").get_data(as_text=True)
    assert "firmware <span class=\"mono\">1.2.0</span> (beta)" in page
