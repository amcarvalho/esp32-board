"""Games: switching to them (triple-click), the next game, scores from the
board, best scores and the Games tab."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from unittest import mock

import requests
from werkzeug.datastructures import MultiDict

from esp32board import clock, game, settings
from test_settings import AUTH, BOARD, PAGE, FakeTfl, _form, client, fresh  # noqa: F401


def show_game(client=None):
    s = settings.load_settings(BOARD)
    s["general"]["screen"] = "always"
    settings.save_settings(BOARD, s)
    if client and not game.in_games(BOARD):
        assert client.post("/api/board/games", headers=AUTH).get_json() == {"games": True}


import pytest


@pytest.fixture(autouse=True)
def _out_of_games():
    game._IN_GAMES.clear()
    yield
    game._IN_GAMES.clear()


def display(client):
    return client.get("/api/board/display", headers=AUTH).get_json()


def post(client, query):
    return client.post(f"/api/board/game?{query}", headers=AUTH)


def test_triple_click_switches_to_the_games_and_back(client):
    show_game()
    assert display(client)["mode"] == "bus"
    assert client.post("/api/board/games", headers=AUTH).get_json() == {"games": True}
    body = display(client)
    assert body["mode"] == "game" and body["items"] == [] and body["led"] == "off" and body["theme"] == "dark"
    assert [g["id"] for g in body["games"]] == list(game.GAMES) and body["current"] == "reaction" and body["rounds"] == 5
    assert body["games"][1] == {"id": "stack", "name": "Stack", "how": game.GAMES["stack"]["how"], "lower": False,
                                "score": -1, "best": "", "extra": ""}
    # BOOT: the next game, saved; the displays stay as they were.
    for want in ("stack", "clock"):
        assert client.post("/api/board/mode/next", headers=AUTH).get_json() == {"mode": "game"}
        assert display(client)["current"] == want
    assert settings.load_settings(BOARD)["mode"] == "bus"
    assert client.post("/api/board/games", headers=AUTH).get_json() == {"games": False}
    assert display(client)["mode"] == "bus"
    show_game(client)
    assert display(client)["current"] == "clock"                       # where you left off


def test_the_games_end_when_the_screen_goes_off(client):
    show_game(client)
    s = settings.load_settings(BOARD)
    s["general"]["screen"] = "schedule"                                 # Monday 07:30 is in the default window
    settings.save_settings(BOARD, s)
    assert display(client)["mode"] == "game"
    from datetime import datetime
    with mock.patch.object(clock, "local_now", return_value=datetime(2026, 11, 30, 12, 0, tzinfo=clock.LOCAL_TZ)):
        assert display(client)["screen"] == "off"
    assert not game.in_games(BOARD) and display(client)["mode"] == "bus"


def test_a_note_still_comes_first(client):
    show_game(client)
    client.post(f"{PAGE}/note", data={"note_text": "Dinner!", "note_wake": "1"})
    assert display(client)["mode"] == "note"
    client.post("/api/board/mode/next", headers=AUTH)                  # BOOT clears it
    assert display(client)["mode"] == "game"


def test_scores_keep_the_best_of_each_game(client):
    show_game(client)
    assert post(client, "game=reaction&score=260&extra=231").get_json() == {"best": 260, "record": True}
    assert post(client, "game=reaction&score=280&extra=199").get_json() == {"best": 260, "record": False}
    assert post(client, "game=stack&score=12").get_json() == {"best": 12, "record": True}
    assert post(client, "game=stack&score=9").get_json() == {"best": 12, "record": False}   # higher is better
    assert post(client, "game=clock&score=0").get_json() == {"best": 0, "record": True}     # spot on
    assert post(client, "game=clock&score=40").get_json() == {"best": 0, "record": False}
    assert post(client, "game=sweet&score=0").get_json() == {"best": 0, "record": True}     # a first go counts
    games = {g["id"]: g for g in display(client)["games"]}
    assert (games["reaction"]["best"], games["reaction"]["extra"]) == ("Best average 260 ms", "Fastest single go 199 ms")
    assert (games["stack"]["score"], games["stack"]["best"]) == (12, "Highest tower 12")
    assert games["clock"]["best"] == "Closest 0.00 s off" and games["rhythm"]["best"] == ""


def test_firmware_1_0_126_still_saves_the_reaction_game(client):
    assert post(client, "avg=250&fastest=210").get_json() == {"best": 250, "record": True}
    assert settings.load_settings(BOARD)["game"]["scores"]["reaction"] == {"best": 250, "extra": 210}


def test_nonsense_scores_are_refused(client):
    for query in ("game=reaction&score=50&extra=40", "game=reaction&score=300&extra=310", "game=reaction&score=300",
                  "game=stack&score=x", "game=stack&score=-1", "game=chess&score=3", "avg=3000&fastest=200", ""):
        assert post(client, query).status_code == 400, query
    assert all(s["best"] == -1 for s in settings.load_settings(BOARD)["game"]["scores"].values())
    assert client.post("/api/board/game?game=stack&score=3").status_code == 401   # boards only


def games_form(ticked, **more):
    return MultiDict(list(_form(games_shown="1", **more).items()) + [("games", g) for g in ticked])


def test_the_games_tab_picks_games_and_resets_bests(client):
    post(client, "game=stack&score=7")
    post(client, "game=jumper&score=30")
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
        assert "Highest tower 7" in html and 'name="game_reset_stack"' in html and 'name="game_reset_clock"' not in html
        assert client.post(PAGE, data=games_form(["jumper", "stack"], game_reset_stack="1")).status_code == 302
        s = settings.load_settings(BOARD)["game"]
        assert s["enabled"] == ["stack", "jumper"] and s["scores"]["stack"]["best"] == -1 and s["scores"]["jumper"]["best"] == 30
        assert "Tick at least one game" in client.post(PAGE, data=games_form([])).get_data(as_text=True)
        client.post(PAGE, data=games_form(["stack", "jumper"], game_theme="light"))
        client.post(PAGE, data=_form())                      # a page without the tab changes nothing
    show_game(client)
    body = display(client)
    assert [g["id"] for g in body["games"]] == ["stack", "jumper"] and body["current"] == "stack" and body["theme"] == "light"


def test_old_settings_keep_the_reaction_bests():
    s = settings.normalize({"game": {"best": 197, "fastest": 166, "theme": "light"}})["game"]
    assert s["scores"]["reaction"] == {"best": 197, "extra": 166} and s["theme"] == "light"
    assert s["enabled"] == list(game.GAMES)
    s = settings.normalize({"game": {"enabled": ["nope"], "scores": {"stack": {"best": 99999}, "clock": "x"}}})["game"]
    assert s["enabled"] == list(game.GAMES) and s["scores"]["stack"]["best"] == -1 and s["scores"]["clock"]["best"] == -1
    # Boards that had the reaction game as a display (1.0.126) lose it from the rotation.
    s = settings.normalize({"mode": "game", "general": {"displays": ["bus", "game", "clock"], "order": ["game", "bus"],
                                                              "known_displays": list(settings.MODES) + ["game"]}})
    assert s["mode"] == "bus" and s["general"]["displays"] == ["bus", "clock"] and "game" not in s["general"]["order"]


def test_new_games_are_ticked_once_on_boards_saved_before_them():
    s = settings.normalize({"game": {"enabled": ["reaction", "stack"], "scores": {}}})["game"]
    assert s["enabled"] == ["reaction", "stack", "flutter", "fishing", "golf", "catapult", "penalty", "snake", "darts", "lander"]
    assert s["known"] == list(game.GAMES)
    # Saved after the last games were added: only the newest are ticked.
    ten = ["reaction", "stack", "clock", "sweet", "rhythm", "jumper", "flutter", "fishing", "golf", "catapult"]
    s = settings.normalize({"game": {"enabled": ["golf"], "known": ten}})["game"]
    assert s["enabled"] == ["golf", "penalty", "snake", "darts", "lander"]
    # Unticked afterwards: stays unticked.
    s = settings.normalize({"game": {"enabled": ["reaction"], "known": list(game.GAMES)}})["game"]
    assert s["enabled"] == ["reaction"]


def test_scores_build_the_chart_on_the_games_tab(client):
    for score in (5, 9, 7):
        post(client, f"game=flutter&score={score}")
    post(client, "game=golf&score=40")
    post(client, "game=golf&score=31")
    s = settings.load_settings(BOARD)["game"]
    assert [v for _, v in s["history"]["flutter"]] == [5, 9, 7]
    assert s["history"]["flutter"][0][0] == clock.local_now().date().isoformat()
    c = game.chart("flutter", s["history"]["flutter"])
    assert c["count"] == 3 and (c["low"], c["high"]) == (5, 9)
    ys = [y for _, y in c["dots"]]
    assert ys[1] < ys[2] < ys[0]                          # higher is better: 9 at the top
    g = game.chart("golf", s["history"]["golf"])
    assert g["dots"][1][1] < g["dots"][0][1]              # lower is better: 31 above 40
    assert game.chart("stack", []) is None
    for _ in range(game.HISTORY + 5):
        post(client, "game=catapult&score=100")
    assert len(settings.load_settings(BOARD)["game"]["history"]["catapult"]) == game.HISTORY
    with mock.patch.object(requests, "get", FakeTfl()):
        html = client.get(PAGE).get_data(as_text=True)
        assert 'class="game-chart"' in html and "Your last 3 games" in html
        client.post(PAGE, data=games_form(list(game.GAMES), game_reset_flutter="1"))
    assert settings.load_settings(BOARD)["game"]["history"]["flutter"] == []


def test_new_games_keep_their_bests(client):
    assert post(client, "game=fishing&score=4200").get_json() == {"best": 4200, "record": True}
    assert post(client, "game=golf&score=30").get_json() == {"best": 30, "record": True}
    assert post(client, "game=golf&score=35").get_json() == {"best": 30, "record": False}   # fewer strokes win
    assert post(client, "game=golf&score=5").status_code == 400                             # under 9 holes' worth
    show_game(client)
    games = {g["id"]: g for g in display(client)["games"]}
    assert games["fishing"]["best"] == "Biggest catch 4.2 kg" and games["golf"]["best"] == "Best round 30 strokes"
    post(client, "game=catapult&score=12500")
    assert {g["id"]: g for g in display(client)["games"]}["catapult"]["best"] == "Best 12,500 points"
