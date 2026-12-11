"""Reaction game: the display, results from the board and the best times."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from unittest import mock

import requests

from esp32board import game, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401


def show_game():
    s = settings.load_settings(BOARD)
    s["mode"], s["general"]["screen"] = "game", "always"
    settings.save_settings(BOARD, s)


def test_the_display_says_how_to_play_and_the_best_so_far(client):
    show_game()
    body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "game" and body["items"] == [] and body["led"] == "off" and body["theme"] == "dark"
    assert (body["title"], body["rounds"], body["best"], body["fastest"]) == ("Reaction game", 5, 0, 0)


def test_results_keep_the_best_of_each(client):
    show_game()
    post = lambda avg, fastest: client.post(f"/api/board/game?avg={avg}&fastest={fastest}", headers=AUTH)
    assert post(260, 231).get_json() == {"best": 260, "fastest": 231, "record": True}
    assert post(280, 199).get_json() == {"best": 260, "fastest": 199, "record": False}   # a faster go, not average
    assert post(240, 220).get_json() == {"best": 240, "fastest": 199, "record": True}
    body = client.get("/api/board/display", headers=AUTH).get_json()
    assert (body["best"], body["fastest"]) == (240, 199)


def test_nonsense_times_are_refused(client):
    for query in ("avg=50&fastest=40", "avg=300&fastest=310", "avg=x&fastest=200", "avg=3000&fastest=200", ""):
        assert client.post(f"/api/board/game?{query}", headers=AUTH).status_code == 400
    assert settings.load_settings(BOARD)["game"]["best"] == 0
    assert client.post("/api/board/game?avg=250&fastest=200").status_code == 401   # boards only


def test_the_settings_page_shows_and_resets_them(client):
    client.post("/api/board/game?avg=250&fastest=210", headers=AUTH)
    with mock.patch.object(requests, "get", FakeTfl()):
        assert "This board's best: 250 ms" in client.get(PAGE).get_data(as_text=True)
        client.post(PAGE, data=_form())
        assert settings.load_settings(BOARD)["game"]["best"] == 250       # saving keeps them
        client.post(PAGE, data=_form(game_reset="1"))
    assert settings.load_settings(BOARD)["game"] == {"best": 0, "fastest": 0, "theme": "dark"}


def test_saved_times_are_checked_and_old_boards_get_the_game():
    assert settings.normalize({"game": {"best": -5, "fastest": 99999}})["game"]["best"] == 0
    old = [m for m in settings.MODES if m != "game"]
    s = settings.normalize({"general": {"displays": ["bus", "riddle", "clock"], "order": old, "known_displays": old}})
    assert s["general"]["displays"] == ["bus", "riddle", "game", "clock"]      # joins the rotation, after the riddle
    assert game.ROUNDS <= 10                                                   # the firmware's GAME_MAX_ROUNDS
