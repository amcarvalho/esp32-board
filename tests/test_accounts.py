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
    assert resp.status_code == 302 and resp.headers["Location"].endswith(PAGE + "/welcome")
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


# ---------- sending the link by email ----------

class FakeResend:
    def __init__(self, status=200):
        self.status, self.calls = status, []

    def __call__(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json})
        return mock.Mock(status_code=self.status, text="")


RESEND_ENV = {"RESEND_API_KEY": "re_test", "EMAIL_FROM": "Board <board@example.com>"}


def test_link_emailed_when_resend_is_set_up(fresh, capsys):
    fake = FakeResend()
    with mock.patch.dict(os.environ, {**RESEND_ENV, "PUBLIC_BASE_URL": "https://board.example.com"}), \
         mock.patch.object(requests, "post", fake):
        resp = fresh.post("/signin", data={"email": OWNER})
    page = resp.get_data(as_text=True)
    assert resp.status_code == 200 and "written to the server" not in page
    call = fake.calls[0]
    assert call["url"] == "https://api.resend.com/emails"
    assert call["headers"]["Authorization"] == "Bearer re_test"
    assert call["json"]["to"] == [OWNER] and call["json"]["from"] == "Board <board@example.com>"
    assert "https://board.example.com/auth/" in call["json"]["text"]
    log = capsys.readouterr().out
    assert "/auth/" not in log and f"emailed to {OWNER}" in log   # the link isn't logged


def test_failed_email_says_so(fresh):
    with mock.patch.dict(os.environ, RESEND_ENV), mock.patch.object(requests, "post", FakeResend(status=422)):
        resp = fresh.post("/signin", data={"email": OWNER})
    assert resp.status_code == 502 and "Couldn" in resp.get_data(as_text=True)


def test_sign_in_links_are_rate_limited(fresh):
    for _ in range(3):
        assert fresh.post("/signin", data={"email": OWNER}).status_code == 200
    assert fresh.post("/signin", data={"email": OWNER}).status_code == 429          # same address
    for i in range(7):
        assert fresh.post("/signin", data={"email": f"p{i}@example.com"}).status_code == 200
    assert fresh.post("/signin", data={"email": "more@example.com"}).status_code == 429  # same visitor
    other = {"CF-Connecting-IP": "203.0.113.9"}
    assert fresh.post("/signin", data={"email": "more@example.com"}, headers=other).status_code == 200


# ---------- giving a board away ----------

def _share_with_partner(c):
    c.post(PAGE + "/share", data={"email": "partner@example.com"})
    return accounts.user_for_email("partner@example.com", create=False)


def test_owner_hands_the_board_over(client):
    partner = _share_with_partner(client)
    owner = accounts.user_for_email(OWNER, create=False)
    assert client.post(f"{PAGE}/members/{partner}/owner").status_code == 302
    assert boards.role(BOARD, partner) == "owner" and boards.role(BOARD, owner) == "member"
    # The old owner can't take it back or remove anyone now.
    assert client.post(f"{PAGE}/members/{partner}/owner").status_code == 404
    assert client.post(PAGE + "/remove").status_code == 404


def test_only_members_can_be_made_owner(client):
    stranger = accounts.user_for_email("stranger@example.com")
    assert client.post(f"{PAGE}/members/{stranger}/owner").status_code == 404
    sign_in(client, "stranger@example.com")
    assert client.post(f"{PAGE}/members/{stranger}/owner").status_code == 404


def test_remove_board_forgets_everything(client):
    partner = _share_with_partner(client)
    with mock.patch.object(requests, "request", FakeImmich()), mock.patch.object(requests, "get", FakeTfl()):
        client.post(PAGE, data=_immich_form(board_name="Kitchen", mode="tube"))
    client.post(PAGE + "/preview/request")
    resp = client.post(PAGE + "/remove")
    assert resp.status_code == 200 and "pairing" in resp.get_data(as_text=True)
    assert boards.role(BOARD, partner) is None and not boards.has_owner(BOARD)
    s = settings.load_settings(BOARD)
    assert s["photo"]["immich_key"] == "" and s["mode"] == "bus" and boards.get(BOARD)["name"] == ""
    assert not preview.state(BOARD)["requested"]
    assert client.get("/api/board/display", headers=AUTH).get_json()["mode"] == "pair"
    assert client.get(PAGE).status_code == 404


def test_members_cant_remove_the_board(client):
    _share_with_partner(client)
    sign_in(client, "partner@example.com")
    assert client.post(PAGE + "/remove").status_code == 404
    assert boards.has_owner(BOARD)


# ---------- admin ----------

def test_admin_page_only_for_admins(client):
    assert client.get("/admin").status_code == 404
    with mock.patch.dict(os.environ, {"ADMIN_EMAILS": f"x@example.com, {OWNER.upper()}"}):
        page = client.get("/admin").get_data(as_text=True)
        assert "K7M2-9QX4" in page and OWNER in page
        assert 'href="/admin"' in client.get("/").get_data(as_text=True)
    client.post("/signout")
    assert client.get("/admin").status_code == 302  # to sign in


def test_admin_can_switch_firmware(client):
    from esp32board import firmware
    image = b"\xe9" + b"\x00" * 99
    firmware.store("1.0.10", image)
    firmware.store("1.0.11", image)
    assert client.post("/admin/firmware/1.0.10/use").status_code == 404
    with mock.patch.dict(os.environ, {"ADMIN_EMAILS": OWNER}):
        assert "1.0.11" in client.get("/admin").get_data(as_text=True)
        assert client.post("/admin/firmware/1.0.10/use").status_code == 302
        assert client.post("/admin/firmware/9.9.9/use").status_code == 404
    assert firmware.current() == "1.0.10"


# ---------- deleting and resetting boards ----------

ADMIN = {"ADMIN_EMAILS": OWNER}


def check_in(c, headers=AUTH):
    with mock.patch.object(requests, "get", FakeTfl()):
        return c.get("/api/board/display", headers=headers)


def test_admin_delete_sends_the_board_back_to_pairing(client):
    assert client.post(f"/admin/boards/{BOARD}/delete").status_code == 404   # not an admin
    with mock.patch.dict(os.environ, ADMIN):
        assert client.post(f"/admin/boards/{BOARD}/delete").status_code == 302
        assert "K7M2-9QX4" not in client.get("/admin").get_data(as_text=True)
    assert boards.get(BOARD) is None
    assert client.get(PAGE).status_code == 404
    # The board, still running: 401, registers again, shows a pairing code.
    assert check_in(client).status_code == 401
    assert register(client).status_code == 201
    body = check_in(client).get_json()
    assert body["mode"] == "pair" and not boards.has_owner(BOARD)


def test_admin_reset_tells_the_board_once(client):
    assert client.post(f"/admin/boards/{BOARD}/reset").status_code == 404
    with mock.patch.dict(os.environ, ADMIN):
        assert client.post(f"/admin/boards/{BOARD}/reset").status_code == 302
        assert "Factory reset at its next check-in" in client.get("/admin").get_data(as_text=True)
        assert client.post("/admin/boards/ZZZZZZZZ/reset").status_code == 404
    assert boards.get(BOARD)  # kept until the board hears about it
    assert check_in(client).get_json() == {"reset": True}
    assert boards.get(BOARD) is None
    assert check_in(client).status_code == 401


def test_board_forgets_itself_before_a_factory_reset(client):
    assert client.post("/api/board/forget").status_code == 401
    assert client.post("/api/board/forget", headers=AUTH).get_json() == {"result": "forgotten"}
    assert boards.get(BOARD) is None
    assert client.get("/").get_data(as_text=True).count("K7M2-9QX4") == 0


def test_unowned_boards_not_seen_for_30_days_are_cleaned_up(client):
    register(client, OTHER_BOARD, OTHER_SECRET)
    long_ago = time.time() - 31 * 86400
    with sqlite3.connect(db.DB_FILE) as conn:
        conn.execute("UPDATE boards SET last_seen_at = ?", (long_ago,))  # both, but BOARD has an owner
    # A new board registering (perhaps the old one, reset while offline) tidies up.
    assert register(client, "33333333", "ef" * 32).status_code == 201
    assert boards.get(OTHER_BOARD) is None
    assert boards.get(BOARD) and boards.get("33333333")


# ---------- copying settings between boards ----------

def pair_other(c):
    """OTHER_BOARD, registered and paired to the signed-in person."""
    register(c, OTHER_BOARD, OTHER_SECRET)
    assert c.post("/pair", data={"code": boards.pairing_code(OTHER_BOARD)}).status_code == 302


def weather_settings(board):
    s = settings.load_settings(board)
    s["mode"] = "weather"
    s["general"]["displays"] = ["weather", "bus"]
    s["photo"]["immich_key"] = secretbox.encrypt("immich-key")
    settings.save_settings(board, s)


def test_copy_settings_from_another_board(client):
    weather_settings(BOARD)
    boards.rename(BOARD, "Kitchen")
    pair_other(client)
    page = client.get(f"/b/{OTHER_BOARD}").get_data(as_text=True)
    assert "Copy settings from another board" in page and 'value="b:K7M29QX4">Kitchen<' in page
    assert client.post(f"/b/{OTHER_BOARD}/copy", data={"source": f"b:{BOARD}"}).status_code == 302
    copied = settings.load_settings(OTHER_BOARD)
    assert copied["mode"] == "weather" and secretbox.decrypt(copied["photo"]["immich_key"]) == "immich-key"
    assert boards.get(OTHER_BOARD)["name"] == ""  # not the name


def test_settings_of_a_reset_board_are_kept_for_its_owner(client):
    weather_settings(BOARD)
    client.post("/api/board/forget", headers=AUTH)   # BOOT held 20 s
    pair_other(client)                               # it comes back as a new board
    page = client.get(f"/b/{OTHER_BOARD}").get_data(as_text=True)
    assert "Board K7M2-9QX4 (reset or removed" in page
    key = boards.copy_sources(accounts.user_for_email(OWNER), OTHER_BOARD)[0]["key"]
    assert key.startswith("s:")
    assert client.post(f"/b/{OTHER_BOARD}/copy", data={"source": key}).status_code == 302
    assert settings.load_settings(OTHER_BOARD)["mode"] == "weather"
    # Kept for 90 days, then gone.
    with mock.patch.object(time, "time", return_value=time.time() + 91 * 86400):
        assert boards.copy_sources(accounts.user_for_email(OWNER), OTHER_BOARD) == []


def test_only_your_own_boards_can_be_copied(client):
    weather_settings(BOARD)
    pair_other(client)
    client.post("/signout")
    sign_in(client, "partner@example.com")
    assert client.post(PAGE + "/copy", data={"source": f"b:{OTHER_BOARD}"}).status_code == 404  # not their board
    client.post("/signout")
    sign_in(client, OWNER)
    boards.add_member(OTHER_BOARD, accounts.user_for_email("partner@example.com"))
    client.post("/signout")
    sign_in(client, "partner@example.com")
    # A member can open OTHER_BOARD but can't copy onto it, nor copy the owner's boards elsewhere.
    assert client.post(f"/b/{OTHER_BOARD}/copy", data={"source": f"b:{BOARD}"}).status_code == 404
    assert boards.source_settings(accounts.user_for_email("partner@example.com"), f"b:{BOARD}") is None
    for bad in ("", "x:1", "s:abc", "s:999", f"b:{BOARD}"):
        assert boards.source_settings(accounts.user_for_email("partner@example.com"), bad) is None


# ---------- public endpoints: limits and hardening ----------

def test_wrong_pairing_codes_are_limited(client):
    register(client, OTHER_BOARD, OTHER_SECRET)
    for _ in range(10):
        assert client.post("/pair", data={"code": "WRONG123"}).status_code == 400
    # Even the right code is refused for a while now.
    good = boards.pairing_code(OTHER_BOARD)
    assert client.post("/pair", data={"code": good}).status_code == 429
    assert client.get(f"/pair?code={good}").status_code == 429
    assert not boards.has_owner(OTHER_BOARD)


def test_new_boards_are_limited_per_visitor(fresh):
    for i in range(10):
        assert register(fresh, f"3333333{i}", "ef" * 32).status_code == 201
    assert register(fresh, "44444444", "ef" * 32).status_code == 429
    assert register(fresh, "33333330", "ef" * 32).status_code == 200   # known boards still check in
    assert register(fresh, "44444444", "ef" * 32,).status_code == 429
    assert fresh.post("/api/board/register", json={"id": "55555555", "secret": "ef" * 32},
                      headers={"CF-Connecting-IP": "203.0.113.9"}).status_code == 201


def test_private_immich_addresses_only_for_admins(client):
    def save(url):
        form = _form(mode="photo", immich_url=url, immich_key="test-key", photo_source="memories")
        albums = mock.Mock(status_code=200, ok=True, **{"json.return_value": []})
        with mock.patch.object(requests, "request", return_value=albums):
            return client.post(PAGE, data=form)
    for url in ("http://192.168.1.78:2283", "http://127.0.0.1", "http://localhost:2283", "http://[::1]",
                "http://169.254.169.254", "http://10.0.0.5"):
        resp = save(url)
        assert resp.status_code == 400 and "private network" in resp.get_data(as_text=True), url
    with mock.patch.dict(os.environ, {"ADMIN_EMAILS": OWNER}):
        assert save("http://192.168.1.78:2283").status_code == 302
    assert settings.load_settings(BOARD)["photo"]["immich_url"] == "http://192.168.1.78:2283"
    # Saving other settings later, as a member who isn't an admin, keeps it.
    assert save("http://192.168.1.78:2283").status_code == 302


def test_safe_next_stays_on_this_site():
    for bad in ("//evil.com", "/\\evil.com", "/\\/evil.com", "https://evil.com", "", None):
        assert accounts.safe_next(bad) == "/"
    assert accounts.safe_next("/b/K7M29QX4?x=1") == "/b/K7M29QX4?x=1"


def test_security_headers_and_size_limit(client):
    resp = client.get("/signin")
    assert resp.headers["X-Frame-Options"] == "DENY" and resp.headers["Referrer-Policy"] == "same-origin"
    assert client.post("/api/board/preview", data=b"\0" * (5 * 1024 * 1024), headers=AUTH).status_code == 413
    assert client.get("/api/board/photo/..%2F..%2Fx.rgb565", headers=AUTH).status_code == 404


# ---------- first-run page after pairing ----------

def test_first_run_page_sets_the_basics(client):
    page = client.get(PAGE + "/welcome").get_data(as_text=True)
    assert "Set up your board" in page and "07:15-08:00, Monday to Friday" in page
    assert "Set it up like another board" not in page  # nothing to copy yet
    with mock.patch.object(requests, "get", FakeTfl()):
        resp = client.post(PAGE + "/welcome", data={"board_name": "Hall", "mode": "tube", "screen": "always",
                                                    "location": ""})
    assert resp.status_code == 302 and resp.headers["Location"].endswith(PAGE + "?saved=1")
    s = settings.load_settings(BOARD)
    assert s["mode"] == "tube" and s["general"]["screen"] == "always" and boards.get(BOARD)["name"] == "Hall"


def test_first_run_page_looks_up_the_town(client):
    def geo(url, params=None, timeout=None):
        found = [{"name": "Leeds", "admin1": "England", "country": "United Kingdom",
                  "latitude": 53.8, "longitude": -1.55}] if params["name"] == "Leeds" else []
        return mock.Mock(status_code=200, **{"json.return_value": {"results": found}})
    with mock.patch.object(requests, "get", geo):
        bad = client.post(PAGE + "/welcome", data={"mode": "weather", "screen": "schedule", "location": "Nowhereville"})
        assert bad.status_code == 400 and "Couldn&#39;t find" in bad.get_data(as_text=True)
        assert client.post(PAGE + "/welcome", data={"mode": "weather", "location": "Leeds"}).status_code == 302
    assert settings.load_settings(BOARD)["weather"]["location"]["name"] == "Leeds"


def test_first_run_page_is_for_the_owner_only(client):
    client.post("/signout")
    sign_in(client, "partner@example.com")
    assert client.get(PAGE + "/welcome").status_code == 404
