"""Riddle of the day: the same riddle all day, BOOT held for the answer,
held again for another."""
import os
import sys
from collections import Counter
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from esp32board import clock, riddle, settings
from test_settings import AUTH, BOARD, client, fresh  # noqa: F401

DAY = datetime(2026, 12, 5, 9, tzinfo=clock.LOCAL_TZ)


def test_riddles_are_distinct():
    assert len(riddle.RIDDLES) >= 300
    assert not [a for a, n in Counter(a.lower() for _, a in riddle.RIDDLES).items() if n > 1]
    assert not [q for q, n in Counter(q for q, _ in riddle.RIDDLES).items() if n > 1]
    assert max(len(q) for q, _ in riddle.RIDDLES) <= 110 and max(len(a) for _, a in riddle.RIDDLES) <= 28


def test_no_repeats_until_all_shown_and_kept_over_a_restart(client):
    riddle._STATE.clear()
    seen = []
    for day in range(40):
        now = DAY + timedelta(days=day)
        for _ in range(4):                       # three skips a day
            seen.append(riddle.get_riddle(BOARD, now)["items"][0]["text"])
            riddle.hold(BOARD, now)              # the answer
            riddle.hold(BOARD, now)              # the next one
        if day == 20:
            riddle._STATE.clear()                # the server restarts
    assert len(seen) == 160 and len(set(seen)) == 160


def test_same_riddle_all_day_a_new_one_tomorrow(fresh):
    riddle._STATE.clear()
    a = riddle.get_riddle("B", DAY)
    assert a == riddle.get_riddle("B", DAY.replace(hour=22)) and "answer" not in a["items"][0]
    assert riddle.get_riddle("B", DAY.replace(day=6))["items"][0]["text"] != a["items"][0]["text"]


def test_holding_boot_reveals_then_moves_on(client):
    riddle._STATE.clear()
    s = settings.load_settings(BOARD)
    s["mode"], s["general"]["screen"] = "riddle", "always"
    settings.save_settings(BOARD, s)

    def show():
        with mock.patch.object(clock, "local_now", return_value=DAY):
            return client.get("/api/board/display", headers=AUTH).get_json()

    def hold():
        with mock.patch.object(clock, "local_now", return_value=DAY):
            assert client.post("/api/board/hold?mode=riddle", headers=AUTH).get_json()["done"]

    first = show()
    assert first["theme"] == "light" and first["hint"] == "Hold BOOT for the answer"
    hold()
    revealed = show()
    assert revealed["items"][0]["text"] == first["items"][0]["text"] and revealed["items"][0]["answer"]
    assert revealed["hint"] == "Hold BOOT for another riddle"
    hold()
    nxt = show()
    assert nxt["items"][0]["text"] != first["items"][0]["text"] and "answer" not in nxt["items"][0]
    with mock.patch.object(clock, "local_now", return_value=DAY.replace(day=6)):
        assert "answer" not in riddle.get_riddle(BOARD)["items"][0]   # a new day starts afresh
