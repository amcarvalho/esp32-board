"""Firmware updates: uploads from GitHub, and which boards are offered
which release."""
import hashlib
import os
import sqlite3
import sys
from unittest import mock

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import db, firmware
from test_settings import AUTH, BOARD, FakeTfl, client, fresh  # noqa: F401

TOKEN = "upload-token"
ENV = {"FIRMWARE_UPLOAD_TOKEN_SHA256": hashlib.sha256(TOKEN.encode()).hexdigest()}
UPLOAD = {"Authorization": "Bearer " + TOKEN}
IMAGE = b"\xe9" + b"\x00" * 999


def upload(c, version, data=IMAGE, headers=UPLOAD):
    with mock.patch.dict(os.environ, ENV):
        return c.post(f"/api/firmware/{version}", data=data, headers=headers)


def display(c, version="1.0.10", failed=None):
    headers = {**AUTH, "X-Firmware": version, **({"X-Firmware-Failed": failed} if failed else {})}
    with mock.patch.object(requests, "get", FakeTfl()):
        return c.get("/api/board/display", headers=headers).get_json()


# ---------- uploads ----------

def test_upload_needs_the_token(fresh):
    assert upload(fresh, "1.0.10", headers={}).status_code == 401
    assert upload(fresh, "1.0.10", headers={"Authorization": "Bearer wrong"}).status_code == 401
    # No token configured on the server: nobody can upload.
    assert fresh.post("/api/firmware/1.0.10", data=IMAGE, headers=UPLOAD).status_code == 401
    assert firmware.current() is None


@pytest.mark.parametrize("version,data", [("1.0", IMAGE), ("1.0.10-dev", IMAGE), ("../x", IMAGE),
                                          ("1.0.10", b""), ("1.0.10", b"\x00" * 10),
                                          ("1.0.10", b"\xe9" * (firmware.MAX_SIZE + 1))])
def test_upload_rejects_bad_builds(fresh, version, data):
    assert upload(fresh, version, data).status_code in (400, 404)
    assert firmware.current() is None


def test_newest_upload_is_current(fresh):
    assert upload(fresh, "1.0.10").status_code == 201
    assert upload(fresh, "1.0.11").status_code == 201
    assert firmware.current() == "1.0.11"
    with open(firmware.path_for("1.0.11"), "rb") as f:
        assert f.read() == IMAGE
    assert firmware.use("1.0.10") and firmware.current() == "1.0.10"
    assert not firmware.use("9.9.9")


# ---------- reporting ----------

def test_board_reports_its_version(client):
    display(client, "1.0.10", failed="1.0.11")
    with sqlite3.connect(db.DB_FILE) as conn:
        assert conn.execute("SELECT firmware, firmware_failed FROM boards").fetchone() == ("1.0.10", "1.0.11")


def test_old_database_gets_the_new_columns(tmp_path):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE boards (id TEXT PRIMARY KEY, secret_hash TEXT NOT NULL, name TEXT NOT NULL "
                     "DEFAULT '', settings TEXT NOT NULL, pair_code TEXT, pair_expires REAL, created_at REAL "
                     "NOT NULL, last_seen_at REAL, last_via TEXT)")
        conn.execute("INSERT INTO boards (id, secret_hash, settings, created_at) VALUES ('A', 'h', '{}', 0)")
    with mock.patch.object(db, "DB_FILE", path), db.connect() as conn:
        assert dict(conn.execute("SELECT firmware, firmware_failed FROM boards").fetchone()) == \
            {"firmware": None, "firmware_failed": None}


# ---------- who gets what ----------

def test_new_release_offered_at_the_next_check_in(client):
    assert "update" not in display(client)
    upload(client, "1.0.11")
    # Straight away, even with the screen on (07:30 Monday is in the schedule).
    body = display(client)
    assert body["screen"] == "on"
    assert body["update"] == {"version": "1.0.11", "url": "/api/board/firmware/1.0.11.bin", "size": len(IMAGE)}
    assert "update" not in display(client, "1.0.11")  # already there


def test_failed_release_not_offered_again(client):
    upload(client, "1.0.11")
    assert "update" not in display(client, "1.0.10", failed="1.0.11")
    upload(client, "1.0.12")
    assert display(client, "1.0.10", failed="1.0.11")["update"]["version"] == "1.0.12"


def test_old_firmware_without_a_version_left_alone(client):
    upload(client, "1.0.11")
    with mock.patch.object(requests, "get", FakeTfl()):
        assert "update" not in client.get("/api/board/display", headers=AUTH).get_json()


def test_usb_build_only_moves_forward(client):
    upload(client, "1.0.11")
    assert display(client, "1.0.10-dev")["update"]["version"] == "1.0.11"
    assert "update" not in display(client, "1.0.11-dev")   # same commit, maybe with local changes
    assert "update" not in display(client, "1.0.12-dev")   # newer work: leave it


def test_release_build_can_go_back(client):
    upload(client, "1.0.10")
    upload(client, "1.0.11")
    firmware.use("1.0.10")
    assert display(client, "1.0.11")["update"]["version"] == "1.0.10"


def test_unpaired_board_gets_it_too(fresh):
    fresh.post("/api/board/register", json={"id": BOARD, "secret": AUTH["Authorization"][7:]})
    upload(fresh, "1.0.11")
    body = display(fresh)
    assert body["mode"] == "pair" and body["update"]["version"] == "1.0.11"


# ---------- download ----------

def test_download_needs_a_board(client):
    upload(client, "1.0.11")
    assert client.get("/api/board/firmware/1.0.11.bin").status_code == 401
    resp = client.get("/api/board/firmware/1.0.11.bin", headers=AUTH)
    assert resp.status_code == 200 and resp.data == IMAGE
    assert client.get("/api/board/firmware/9.9.9.bin", headers=AUTH).status_code == 404


def test_settings_page_shows_the_firmware(client):
    display(client, "1.0.12")
    with mock.patch.object(requests, "get", FakeTfl()):
        page = client.get(f"/b/{BOARD}").get_data(as_text=True)
    assert 'firmware <span class="mono">1.0.12</span>' in page


def test_usb_flash_ahead_of_the_upload_is_kept(client):
    upload(client, "1.0.10")
    # Flashed over USB from commit 12 before GitHub uploaded it: not pushed back to 10.
    assert "update" not in display(client, "1.0.12")
    upload(client, "1.0.12")
    assert "update" not in display(client, "1.0.12")      # the upload is what it already runs
    upload(client, "1.0.13")
    assert display(client, "1.0.12")["update"]["version"] == "1.0.13"


# ---------- instant deploys ----------

def test_deploy_asks_wud_to_check_now(fresh):
    env = {**ENV, "WUD_URL": "http://wud.test:4000/"}
    listed = mock.Mock(**{"json.return_value": [{"id": "other", "name": "immich"},
                                                {"id": "abc", "name": "esp32-board-esp32-board-1"}]})
    with mock.patch.dict(os.environ, env), mock.patch.object(requests, "get", return_value=listed) as get, \
            mock.patch.object(requests, "post") as post, mock.patch("time.sleep"), \
            mock.patch("threading.Thread", lambda target, daemon: mock.Mock(start=target)):
        assert fresh.post("/api/deploy").status_code == 401
        assert fresh.post("/api/deploy", headers={"Authorization": "Bearer wrong"}).status_code == 401
        resp = fresh.post("/api/deploy", headers=UPLOAD)
    assert resp.status_code == 202
    get.assert_called_once_with("http://wud.test:4000/api/containers", timeout=5)
    post.assert_called_once_with("http://wud.test:4000/api/containers/abc/watch", timeout=30)


def test_deploy_without_wud(fresh):
    with mock.patch.dict(os.environ, ENV):
        assert fresh.post("/api/deploy", headers=UPLOAD).status_code == 503
    with mock.patch.dict(os.environ, {**ENV, "WUD_URL": "http://wud.test:4000"}), \
            mock.patch.object(requests, "get", side_effect=requests.ConnectionError):
        assert fresh.post("/api/deploy", headers=UPLOAD).status_code == 502
