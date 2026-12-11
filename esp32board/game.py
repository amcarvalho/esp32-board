"""Reaction game: how fast you press BOOT when the screen turns green.

The board plays it on its own (the timing has to be on the board): holding
BOOT on the game display starts ROUNDS goes, and at the end it sends the
average and the fastest go here. This keeps the board's best of each in its
settings (game.best, game.fastest; 0 = none yet), shown on the game screen
and the settings page."""

from . import settings as settings_mod

ROUNDS = 5
# A press under FASTEST_MS can't be a reaction (the board counts it as too
# soon); over SLOWEST_MS the board calls it a miss.
FASTEST_MS = 100
SLOWEST_MS = 2000


def get_game(settings):
    cfg = settings["game"]
    return {"items": [], "title": "Reaction game", "rounds": ROUNDS,
            "best": cfg["best"], "fastest": cfg["fastest"]}


def _ms(value):
    try:
        ms = int(value)
    except (TypeError, ValueError):
        return None
    return ms if FASTEST_MS <= ms <= SLOWEST_MS else None


def record(board_id, avg, fastest):
    """A finished game from the board. Returns what the board shows:
    {"best", "fastest", "record" (a new best average)}, or None if the
    numbers make no sense."""
    avg, fastest = _ms(avg), _ms(fastest)
    if avg is None or fastest is None or fastest > avg:
        return None
    s = settings_mod.load_settings(board_id)
    cfg = s["game"]
    new = not cfg["best"] or avg < cfg["best"]
    if new:
        cfg["best"] = avg
    if not cfg["fastest"] or fastest < cfg["fastest"]:
        cfg["fastest"] = fastest
    settings_mod.save_settings(board_id, s)
    return {"best": cfg["best"], "fastest": cfg["fastest"], "record": new}
