"""Games: one-button games the board plays on its own (the timing has to be
on the board). They aren't a display: a triple-click on BOOT switches the
board between its displays and the games (toggle), and it goes back to the
displays by itself when the screen goes off. In the games a short press
shows the next game ticked on the settings page's Games tab (next_game),
and holding BOOT plays it. When a game ends the board sends its score here
(record), and the board's best for each game is kept in its settings
(game.scores, game.current: the one showing).

Firmware 1.0.126 had the reaction game as a display: it sends ?avg=&fastest=,
which still works."""

import time

ROUNDS = 5   # reaction game goes

# id: name, how to play (the board's Game screen), whether a lower score is
# better, the score's valid range, and how the page and board word a best.
GAMES = {
    "reaction": {"name": "Reaction", "lower": True, "range": (100, 2000),
                 "how": "Press BOOT the moment it turns green",
                 "desc": "Wait for the screen to turn green, then press BOOT as fast as you can. Five goes, then your average."},
    "stack": {"name": "Stack", "lower": False, "range": (0, 500),
              "how": "Press BOOT to drop each block on the tower",
              "desc": "A block slides back and forth: press to drop it on the tower. Whatever sticks out past the tower is cut off, and it speeds up as you climb."},
    "clock": {"name": "Stop the clock", "lower": True, "range": (0, 60000),
              "how": "Stop it at exactly 10.00 s: the numbers vanish at 3",
              "desc": "Stop the timer at exactly 10.00 seconds. The numbers disappear after 3 seconds, so you count in your head."},
    "sweet": {"name": "Sweet spot", "lower": False, "range": (0, 500),
              "how": "Press BOOT when the needle's in the green",
              "desc": "A needle swings across a gauge: press when it's in the green. Each hit makes the green smaller and the needle faster, until you miss."},
    "rhythm": {"name": "Copy the rhythm", "lower": False, "range": (0, 100),
               "how": "Watch the beat, then tap it back on BOOT",
               "desc": "The screen and LED flash a beat; tap it back on BOOT. Each round adds a beat, until you get one wrong."},
    "jumper": {"name": "Jumper", "lower": False, "range": (0, 100000),
               "how": "Press BOOT to jump over what's coming",
               "desc": "The runner keeps running: press to jump over what's in the way. It gets faster and faster."},
    "flutter": {"name": "Flutter", "lower": False, "range": (0, 10000),
                "how": "Tap BOOT to flap through the gaps",
                "desc": "Tap to flap a little bird up through the gaps between the columns. Let go and it drops; touch a column and it's over."},
    "fishing": {"name": "Fishing", "lower": False, "range": (0, 200000),
                "how": "Press when the float dips, then tap to reel in",
                "desc": "Five casts. When the float dips, press quickly to hook the fish, then tap to reel it in: too fast and the line snaps, too slow and it swims off. Your catch is weighed."},
    "golf": {"name": "Mini golf", "lower": True, "range": (9, 200),
             "how": "Press to aim, press again for power",
             "desc": "Nine holes. Press to stop the spinning arrow, then press again to set the power. Fewest strokes wins."},
    "catapult": {"name": "Catapult", "lower": False, "range": (0, 1000000),
                 "how": "Press to aim, press again to launch",
                 "desc": "Knock the targets off the wooden towers. Press to set the angle, then again for the power. Three stones a level; clear a level and the next is harder."},
    "penalty": {"name": "Penalty shootout", "lower": False, "range": (0, 1000),
                "how": "Press BOOT to shoot as the marker crosses the goal",
                "desc": "A marker sweeps across the goal: press to shoot at it. The keeper guesses better as you score; outside the posts is wide. Three misses and it's over."},
    "snake": {"name": "Snake", "lower": False, "range": (0, 500),
              "how": "Each press turns the snake right",
              "desc": "Each press turns the snake a quarter turn to the right. Eat the dots to grow, and don't hit the walls or yourself. It speeds up as it grows."},
    "darts": {"name": "Darts", "lower": True, "range": (1, 99),
              "how": "Press to fix the line, press again to throw",
              "desc": "301 down to exactly zero. A line sweeps across the board: press to fix it, then press again as the second line crosses where you want to throw. Going below zero is a bust. Fewest darts wins."},
    "lander": {"name": "Lander", "lower": False, "range": (0, 1000000),
               "how": "Hold BOOT to fire the engine; land gently",
               "desc": "Hold BOOT to fire the engine and touch down on the pad slower than the safe speed before the fuel runs out. Each landing is harder; one crash and it's over."},
}

HISTORY = 40   # scores kept per game for the Games tab's chart
# The games before game.known was kept: a board saved then knows these.
FIRST_GAMES = ("reaction", "stack", "clock", "sweet", "rhythm", "jumper")


def best_text(game_id, score):
    """How a best reads ("Best average 197 ms"), or "" for none yet."""
    best, extra = score["best"], score["extra"]
    if best < 0:
        return "", ""
    if game_id == "reaction":
        return f"Best average {best} ms", (f"Fastest single go {extra} ms" if extra > 0 else "")
    if game_id == "clock":
        return f"Closest {best / 1000:.2f} s off", ""
    if game_id == "stack":
        return f"Highest tower {best}", ""
    if game_id == "sweet":
        return f"Most hits {best}", ""
    if game_id == "rhythm":
        return f"Longest rhythm {best} beats", ""
    if game_id == "flutter":
        return f"Most gaps {best}", ""
    if game_id == "fishing":
        return f"Biggest catch {best / 1000:.1f} kg", ""
    if game_id == "golf":
        return f"Best round {best} strokes", ""
    if game_id == "catapult":
        return f"Best {best:,} points", ""
    if game_id == "penalty":
        return f"Most goals {best}", ""
    if game_id == "snake":
        return f"Most eaten {best}", ""
    if game_id == "darts":
        return f"Fewest darts {best}", ""
    if game_id == "lander":
        return f"Best {best:,} points", ""
    return f"Best {best} jumps", ""


def chart(game_id, entries, w=280, h=56, pad=6):
    """The Games tab's chart of a game's recent scores: {"points" (an SVG
    polyline, oldest left; a better score is higher up), "dots", "low",
    "high", "count", "last"}, or None for fewer than two scores."""
    if len(entries) < 2:
        return None
    scores = [score for _, score in entries]
    lo, hi = min(scores), max(scores)
    span = (hi - lo) or 1
    lower = GAMES[game_id]["lower"]
    pts = []
    for i, v in enumerate(scores):
        x = pad + i * (w - 2 * pad) / (len(scores) - 1)
        frac = (v - lo) / span
        y = pad + (frac if lower else 1 - frac) * (h - 2 * pad)
        pts.append((round(x, 1), round(y, 1)))
    return {"points": " ".join(f"{x},{y}" for x, y in pts), "dots": pts, "count": len(scores),
            "low": lo, "high": hi, "first": entries[0][0], "last": entries[-1][0]}


_IN_GAMES = {}   # board_id -> when it switched to the games (in memory: a restart ends it)


def toggle(board_id):
    """Triple-click: to the games, or back. Returns whether in the games."""
    if _IN_GAMES.pop(board_id, None) is None:
        _IN_GAMES[board_id] = time.time()
        return True
    return False


def in_games(board_id):
    return board_id in _IN_GAMES


def leave(board_id):
    _IN_GAMES.pop(board_id, None)


def next_game(settings):
    """BOOT in the games: the next game ticked (settings changed, not saved)."""
    games = enabled(settings)
    cur = settings["game"]["current"]
    settings["game"]["current"] = games[(games.index(cur) + 1) % len(games)] if cur in games else games[0]
    return settings["game"]["current"]


def enabled(settings):
    return [g for g in settings["game"]["enabled"] if g in GAMES]


def get_game(settings):
    """The board's reply in the games: "games" (the ones ticked, in order)
    and "current" (the one showing)."""
    cfg = settings["game"]
    games = []
    for gid in enabled(settings):
        score = cfg["scores"][gid]
        best, extra = best_text(gid, score)
        games.append({"id": gid, "name": GAMES[gid]["name"], "how": GAMES[gid]["how"],
                      "lower": GAMES[gid]["lower"], "score": score["best"], "best": best, "extra": extra})
    current = cfg["current"] if cfg["current"] in cfg["enabled"] else games[0]["id"]
    return {"items": [], "title": "Games", "games": games, "current": current, "rounds": ROUNDS}


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def record(board_id, game_id, score, extra=None):
    """A finished game from the board. Returns {"best", "record"} (a new
    best for that game), or None if it makes no sense."""
    info = GAMES.get(game_id)
    score = _int(score)
    if not info or score is None or not info["range"][0] <= score <= info["range"][1]:
        return None
    if game_id == "reaction":
        extra = _int(extra)
        if extra is None or not 100 <= extra <= score:
            return None
    from . import settings as settings_mod  # settings imports this module
    s = settings_mod.load_settings(board_id)
    mine = s["game"]["scores"][game_id]
    new = mine["best"] < 0 or (score < mine["best"] if info["lower"] else score > mine["best"])
    if new:
        mine["best"] = score
    from . import clock
    log = s["game"]["history"].setdefault(game_id, [])
    log.append([clock.local_now().date().isoformat(), score])
    del log[:-HISTORY]
    if game_id == "reaction" and (mine["extra"] <= 0 or extra < mine["extra"]):
        mine["extra"] = extra
    settings_mod.save_settings(board_id, s)
    return {"best": mine["best"], "record": new}


def fix(cfg, saved):
    """Keep game settings valid: known games ticked (at least one), a score
    for each game in range (-1: none yet). Before there were several games
    the reaction game's bests were game.best / game.fastest (0: none)."""
    old = saved.get("game") if isinstance(saved, dict) else None
    if isinstance(old, dict) and "scores" not in old:
        best, fastest = old.get("best"), old.get("fastest")
        if isinstance(best, int) and best > 0:
            cfg["scores"]["reaction"] = {"best": best, "extra": fastest if isinstance(fastest, int) and fastest > 0 else 0}
    scores = {}
    for gid, info in GAMES.items():
        mine = cfg["scores"].get(gid) if isinstance(cfg["scores"], dict) else None
        mine = mine if isinstance(mine, dict) else {}
        best, extra = mine.get("best"), mine.get("extra")
        best = best if type(best) is int and info["range"][0] <= best <= info["range"][1] else -1
        extra = extra if type(extra) is int and 0 <= extra <= info["range"][1] else 0
        scores[gid] = {"best": best, "extra": extra}
    cfg["scores"] = scores
    history = {}
    raw = cfg.get("history") if isinstance(cfg.get("history"), dict) else {}
    for gid, info in GAMES.items():
        entries = raw.get(gid) if isinstance(raw.get(gid), list) else []
        lo, hi = info["range"]
        history[gid] = [[d, v] for d, v in (e for e in entries if isinstance(e, list) and len(e) == 2)
                        if isinstance(d, str) and type(v) is int and lo <= v <= hi][-HISTORY:]
    cfg["history"] = history
    # A game added since the board's settings were saved is ticked once.
    known = cfg.get("known") if isinstance(cfg.get("known"), list) else list(FIRST_GAMES)
    if isinstance(old, dict) and "known" not in old:
        known = list(FIRST_GAMES)
    enabled = [g for g in cfg["enabled"] if g in GAMES]
    enabled = enabled + [g for g in GAMES if g not in known] if enabled else list(GAMES)
    cfg["enabled"] = [g for g in GAMES if g in enabled]
    cfg["known"] = list(GAMES)
    if cfg["current"] not in cfg["enabled"]:
        cfg["current"] = cfg["enabled"][0]
    if cfg["theme"] not in ("dark", "light"):
        cfg["theme"] = "dark"
