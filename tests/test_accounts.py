"""Boards, owners and the settings site: registration, board
authentication, pairing, sign-in links, access control, sharing and
per-board Immich details."""
import os
import sqlite3
import sys
import time
from unittest import mock

import pytest

# Ensure repository root is on sys.path so `import esp32board` works in CI
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import accounts, boards, db, preview, secretbox, settings
from test_settings import (AUTH, BOARD, IMMICH, OWNER, PAGE, SECRET, FakeImmich, FakeTfl,  # noqa: F401
                           _form, client, fresh, sign_in)

OTHER_BOARD, OTHER_SECRET = "22222222", "cd" * 32
OTHER_AUTH = {"X-Board-Id": OTHER_BOARD, "Authorization": "Bearer " + OTHER_SECRET}


def register(c, board=BOARD, secret=SECRET):
    return c.post("/api/board/register", json={"id": board, "secret": secret})


# ---------- board registration and authentication ----------

def test_register_create_then_ok_then_taken(fresh):
    assert register(fresh).status_code == 201
    assert register(fresh).status_code == 200                      # same board again (every boot)
    assert register(fresh, secret="ef" * 32).status_code == 403    # someone else claiming the ID


@pytest.mark.parametrize("board,secret", [("short", SECRET), ("K7M29QXI", SECRET), (BOARD, "nothex"), (BOARD, "ab" * 31)])
def test_register_rejects_malformed(fresh, board, secret):
    assert register(fresh, board, secret).status_code == 400


def test_secret_stored_only_as_a_hash(fresh):
    register(fresh)
    with sqlite3.connect(db.DB_FILE) as conn:
        stored = conn.execute("SELECT secret_hash FROM boards").fetchone()[0]
    assert stored != SECRET and len(stored) == 64


@pytest.mark.parametrize("headers", [
    {},                                                        # nothing
    {"X-Board-Id": BOARD},                                     # no secret
    {"X-Board-Id": BOARD, "Authorization": "Bearer " + "ef" * 32},  # wrong secret
    {"X-Board-Id": OTHER_BOARD, "Authorization": "Bearer " + SECRET},  # unknown board
])
def test_board_api_needs_the_right_secret(fresh, headers):
    register(fresh)
    for method, path in (("get", "/api/board/display"), ("post", "/api/board/mode/next"),
                         ("post", "/api/board/photo/next"), ("post", "/api/board/preview")):
        assert getattr(fresh, method)(path, headers=headers).status_code == 401


# ---------- pairing ----------

def test_unowned_board_shows_pairing_code(fresh):
    register(fresh)
    with mock.patch.dict(os.environ, {"PUBLIC_BASE_URL": "https://board.example.com"}):
        body = fresh.get("/api/board/display", headers=AUTH).get_json()
    code = boards.pairing_code(BOARD)
    assert body["mode"] == "pair" and body["screen"] == "on" and body["led"] == "off"
    assert body["pair"] == {"code": f"{code[:4]}-{code[4:]}",
                            "url": f"https://board.example.com/pair?code={code}",
                            "site": "https://board.example.com/pair"}


def test_pairing_code_stays_then_renews(fresh):
    register(fresh)
    first = boards.pairing_code(BOARD)
    assert boards.pairing_code(BOARD) == first
    with mock.patch.object(boards.time, "time", return_value=time.time() + boards.PAIR_SECONDS):
        assert boards.pairing_code(BOARD) != first


def test_pair_flow_makes_you_the_owner(fresh):
    register(fresh)
    code = boards.pairing_code(BOARD)
    # Signed out: sent to sign in, then back to the pairing page.
    resp = fresh.get(f"/pair?code={code}")
    assert resp.status_code == 302 and "/signin?next=" in resp.headers["Location"]
    uid = sign_in(fresh, OWNER)
    page = fresh.get(f"/pair?code={code[:4].lower()}-{code[4:].lower()}").get_data(as_text=True)
    assert "Board K7M2-9QX4" in page and "Add this board" in page
    resp = fresh.post("/pair", data={"code": code})
    assert resp.status_code == 302 and resp.headers["Location"].endswith(PAGE)
    assert boards.role(BOARD, uid) == "owner"
    # Now it shows its display instead of the pairing screen, and the code is gone.
    with mock.patch.object(requests, "get", FakeTfl()):
        assert fresh.get("/api/board/display", headers=AUTH).get_json()["mode"] == "bus"
    assert boards.board_for_code(code) is None


def test_code_cant_be_reused_or_guessed(client):
    sign_in(client, "someone@example.com")
    assert client.post("/pair", data={"code": "ABCDEFGH"}).status_code == 400
    assert "didn" in client.get("/pair?code=ABCDEFGH").get_data(as_text=True)


def test_expired_code_rejected(fresh):
    register(fresh)
    code = boards.pairing_code(BOARD)
    sign_in(fresh, OWNER)
    with mock.patch.object(boards.time, "time", return_value=time.time() + boards.PAIR_SECONDS + 1):
        assert fresh.post("/pair", data={"code": code}).status_code == 400
    assert not boards.has_owner(BOARD)


# ---------- signing in ----------

def test_sign_in_link_flow(fresh, capsys):
    resp = fresh.post("/signin", data={"email": "  Owner@Example.com ", "next": "/pair"})
    assert resp.status_code == 200 and "Check your email" in resp.get_data(as_text=True)
    log = capsys.readouterr().out
    assert "Sign-in link for owner@example.com:" in log
    link = log.split("owner@example.com: ")[1].split()[0]
    path = link[link.index("/auth/"):]
    resp = fresh.get(path)
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/pair")
    cookie = resp.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert "Your boards" in fresh.get("/").get_data(as_text=True)
    # The link works once.
    assert fresh.get(path).status_code == 400


def test_expired_link_rejected(fresh):
    token = accounts.make_login_token(OWNER)
    with mock.patch.object(accounts.time, "time", return_value=time.time() + accounts.LINK_SECONDS + 1):
        assert fresh.get(f"/auth/{token}").status_code == 400


def test_bad_email_rejected(fresh):
    assert fresh.post("/signin", data={"email": "not-an-email"}).status_code == 400


@pytest.mark.parametrize("next_url", ["https://evil.example", "//evil.example", "javascript:alert(1)"])
def test_no_redirects_off_site(fresh, next_url):
    token = accounts.make_login_token(OWNER, next_url)
    assert fresh.get(f"/auth/{token}").headers["Location"].endswith("/")


def test_sign_out(client):
    client.post("/signout")
    resp = client.get(PAGE)
    assert resp.status_code == 302 and "/signin" in resp.headers["Location"]


# ---------- who can open a board ----------

def test_others_cant_open_your_board(client):
    sign_in(client, "stranger@example.com")
    for path in (PAGE, PAGE + "/preview/status", PAGE + "/preview.png"):
        assert client.get(path).status_code == 404
    assert client.post(PAGE, data={"mode": "tube"}).status_code == 404
    assert client.post(PAGE + "/preview/request").status_code == 404
    assert "No boards yet" in client.get("/").get_data(as_text=True)


def test_boards_list_and_rename(client):
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=_form(board_name="Kitchen")).status_code == 302
    page = client.get("/").get_data(as_text=True)
    assert "Kitchen" in page and f'href="{PAGE}"' in page
    assert "<title>Kitchen · ESP32 Board</title>" in client.get(PAGE).get_data(as_text=True)


# ---------- sharing ----------

def test_owner_shares_and_removes(client):
    assert client.post(PAGE + "/share", data={"email": "Partner@Example.com"}).status_code == 302
    partner = accounts.user_for_email("partner@example.com", create=False)
    assert boards.role(BOARD, partner) == "member"
    page = client.get(PAGE).get_data(as_text=True)
    assert "partner@example.com" in page and "Remove" in page

    # The partner sees and can change it, but can't share it.
    owner_cookie_client = client
    sign_in(client, "partner@example.com")
    assert "shared with you" in client.get("/").get_data(as_text=True)
    with mock.patch.object(requests, "get", FakeTfl()):
        assert client.get(PAGE).status_code == 200
    assert client.post(PAGE + "/share", data={"email": "x@example.com"}).status_code == 404

    sign_in(owner_cookie_client, OWNER)
    assert client.post(f"{PAGE}/members/{partner}/remove").status_code == 302
    assert boards.role(BOARD, partner) is None


def test_owner_cant_be_removed(client):
    owner = accounts.user_for_email(OWNER, create=False)
    client.post(f"{PAGE}/members/{owner}/remove")
    assert boards.role(BOARD, owner) == "owner"


# ---------- boards are kept apart ----------

def test_boards_have_their_own_settings_and_screenshots(client):
    register(client, OTHER_BOARD, OTHER_SECRET)
    boards.claim(boards.pairing_code(OTHER_BOARD), accounts.user_for_email(OWNER))
    client.post("/api/board/mode/next", headers=AUTH)  # only the first board moves on
    assert settings.load_settings(BOARD)["mode"] == "tube"
    assert settings.load_settings(OTHER_BOARD)["mode"] == "bus"
    client.post(PAGE + "/preview/request")
    assert preview.state(BOARD)["requested"] and not preview.state(OTHER_BOARD)["requested"]
    with mock.patch.object(requests, "get", FakeTfl()):
        assert "screenshot" not in client.get("/api/board/display", headers=OTHER_AUTH).get_json()


# ---------- Immich per board ----------

def _immich_form(**extra):
    return _form(**{"immich_url": IMMICH, "immich_key": "test-key", **extra})


def test_immich_details_saved_encrypted_and_checked(client):
    with mock.patch.object(requests, "request", FakeImmich()), mock.patch.object(requests, "get", FakeTfl()):
        assert client.post(PAGE, data=_immich_form()).status_code == 302
        page = client.get(PAGE).get_data(as_text=True)
    p = settings.load_settings(BOARD)["photo"]
    assert p["immich_url"] == IMMICH
    assert p["immich_key"] != "test-key" and secretbox.decrypt(p["immich_key"]) == "test-key"
    with sqlite3.connect(db.DB_FILE) as conn:
        raw = conn.execute("SELECT settings FROM boards WHERE id = ?", (BOARD,)).fetchone()[0]
    assert "test-key" not in raw                      # not in the database in plain text
    assert "test-key" not in page and "••••-key" in page  # never shown back, only a hint


def test_blank_key_keeps_the_stored_one(client):
    with mock.patch.object(requests, "request", FakeImmich()), mock.patch.object(requests, "get", FakeTfl()):
        client.post(PAGE, data=_immich_form())
        assert client.post(PAGE, data=_immich_form(immich_key="", mode="photo")).status_code == 302
    assert secretbox.decrypt(settings.load_settings(BOARD)["photo"]["immich_key"]) == "test-key"


def test_bad_immich_details_not_saved(client):
    with mock.patch.object(requests, "request", FakeImmich(status=401)), mock.patch.object(requests, "get", FakeTfl()):
        resp = client.post(PAGE, data=_immich_form())
    assert resp.status_code == 400 and "connect to Immich" in resp.get_data(as_text=True)
    assert settings.load_settings(BOARD)["photo"]["immich_url"] == ""


def test_first_board_gets_the_old_server_immich_details(fresh):
    with mock.patch.dict(os.environ, {"IMMICH_URL": IMMICH + "/", "IMMICH_API_KEY": "old-key"}):
        register(fresh)
        register(fresh, OTHER_BOARD, OTHER_SECRET)
    first = settings.load_settings(BOARD)["photo"]
    assert first["immich_url"] == IMMICH and secretbox.decrypt(first["immich_key"]) == "old-key"
    assert settings.load_settings(OTHER_BOARD)["photo"]["immich_url"] == ""


def test_sign_in_link_uses_the_public_address(fresh, capsys):
    with mock.patch.dict(os.environ, {"PUBLIC_BASE_URL": "https://board.example.com/"}):
        fresh.post("/signin", data={"email": OWNER})
    assert f"Sign-in link for {OWNER}: https://board.example.com/auth/" in capsys.readouterr().out
