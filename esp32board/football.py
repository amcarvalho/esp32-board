"""Football: one or two favourite teams. The display shows a team's match
while it's on (live score), its result for a while after the final
whistle, and otherwise its next match. Holding BOOT steps through the
match's stats (while a team is playing or just finished), the league
table of each favourite team's league, then back to the matches.

Data: ESPN's public site API (no key). Unofficial, so every call is
cached and a failure falls back to the last good answer."""

import io
import time
import unicodedata
from datetime import datetime, timedelta

import requests
from PIL import Image

from . import clock

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
HEADERS = {"User-Agent": "esp32-board/1.0", "Accept": "application/json"}
MAX_TEAMS = 2
# Leagues whose teams the search looks through (ESPN slug -> name).
LEAGUES = {
    "eng.1": "Premier League", "eng.2": "Championship", "eng.3": "League One", "eng.4": "League Two",
    "sco.1": "Scottish Premiership", "esp.1": "LaLiga", "ger.1": "Bundesliga", "ita.1": "Serie A",
    "fra.1": "Ligue 1", "por.1": "Primeira Liga", "ned.1": "Eredivisie", "usa.1": "MLS",
    "bra.1": "Brasileirão", "eng.w.1": "Women's Super League",
}
LIVE_FROM = timedelta(minutes=5)     # before kick-off: start checking the score
RESULT_FOR = timedelta(hours=4)      # after kick-off: show the match (live, then the result)
TEAMS_TTL, FIXTURES_TTL, RESULTS_TTL, LIVE_TTL = 24 * 3600, 1800, 900, 30
OFF_TTL = 12 * 3600  # fixtures while the screen is off (moments: kick-off can turn it on)
WIN, DRAW, LOSE = "#00FF00", "#FFB000", "#FF0000"
# Club logos: ESPN's PNGs (a version for dark backgrounds too), shrunk and
# sent to the board as RGB565 on the screen's background colour.
LOGO_URL = "https://a.espncdn.com/i/teamlogos/soccer/{variant}/{id}.png"
LOGO_SIZES = {"one": 64, "two": 40}
LOGO_BG = {"dark": (0, 0, 0), "light": (255, 255, 255)}
LOGO_TTL = 7 * 24 * 3600

STANDINGS = "https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings"
STANDINGS_TTL = 1800
TABLE_ROWS = 7  # rows for firmware 1.0.101, the team's in the middle where it can be
FULL_ROWS = 20  # the whole table in two columns (a longer league: 20 around the team)

_CACHE = {}  # url -> {"timestamp", "data"}
_VIEW = {}  # board id -> 0 (the matches), -1.. (a playing match's stats: -1 the first) or 1.. (a team's league table); not saved
_LOGOS = {}  # (team id, size, theme) -> {"timestamp", "pixels"}
_SCORES = {}  # board id -> {match id: {"home", "away", "seen"}}: the score last sent, for goal flashes
GOAL_FRESH = 120  # seconds: a score seen longer ago than this (another display was on) doesn't flash


def _get(path, ttl, params=None, fetch=True):
    """GET JSON from ESPN, cached for `ttl` seconds; on error the last good
    answer, or None. `fetch=False`: only what's cached, however old."""
    url = path if path.startswith("https://") else f"{BASE}/{path}"
    key = (url, tuple(sorted((params or {}).items())))
    hit = _CACHE.get(key)
    if hit and (not fetch or time.time() - hit["timestamp"] < ttl):
        return hit["data"]
    if not fetch:
        return None
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=8)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        print(f"ESPN error: {e}")
        return hit["data"] if hit else None
    _CACHE[key] = {"timestamp": time.time(), "data": data}
    return data


def _colour(hex_):
    hex_ = (hex_ or "").strip().lstrip("#")
    try:
        int(hex_, 16)
    except ValueError:
        return ""
    return "#" + hex_.upper() if len(hex_) == 6 else ""


def _team(t, league=""):
    """A team as stored in settings and sent to the board."""
    return {"id": str(t.get("id", "")), "name": t.get("displayName") or t.get("name") or "",
            "short": t.get("shortDisplayName") or t.get("displayName") or "",
            "abbr": t.get("abbreviation") or "", "colour": _colour(t.get("color")), "league": league}


def valid_team(t):
    return (isinstance(t, dict) and isinstance(t.get("id"), str) and t["id"].isdigit()
            and all(isinstance(t.get(k), str) for k in ("name", "short", "abbr", "colour", "league")))


# ================= TEAMS =================
def league_teams(slug):
    """Teams in a league (cached a day), or [] if ESPN can't be reached."""
    data = _get(f"{slug}/teams", TEAMS_TTL)
    try:
        return [_team(t["team"], slug) for t in data["sports"][0]["leagues"][0]["teams"]]
    except (KeyError, IndexError, TypeError):
        return []


def _fold(s):
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def search_teams(q, limit=10):
    """Teams whose name or code contains `q`, with their league's name."""
    q = _fold(q.strip())
    if len(q) < 2:
        return []
    found = []
    for slug, league in LEAGUES.items():
        for t in league_teams(slug):
            if q in _fold(t["name"]) or q in _fold(t["short"]) or q == _fold(t["abbr"]):
                found.append({**t, "league_name": league})
    found.sort(key=lambda t: (not _fold(t["name"]).startswith(q), not _fold(t["short"]).startswith(q), t["name"]))
    return found[:limit]


def team_info(team_id):
    """A team by its ESPN id, or None if unknown (False if ESPN can't be reached)."""
    if not str(team_id).isdigit():
        return None
    data = _get(f"all/teams/{team_id}", TEAMS_TTL)
    if data is None:
        return False
    t = data.get("team") if isinstance(data, dict) else None
    if not t or not t.get("id"):
        return None
    return _team(t, (t.get("defaultLeague") or {}).get("slug") or "")


def _known_colours(teams):
    """Team id -> colour, from the favourites' leagues (for opponents)."""
    colours = {}
    for slug in {t["league"] for t in teams if t["league"]}:
        colours.update({t["id"]: t["colour"] for t in league_teams(slug)})
    colours.update({t["id"]: t["colour"] for t in teams if t["colour"]})
    return colours


# ================= MATCHES =================
def _kickoff(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(clock.LOCAL_TZ)
    except (AttributeError, ValueError):
        return None


def _score(x):
    s = x.get("score")
    if isinstance(s, dict):
        s = s.get("displayValue")
    return str(s) if s not in (None, "") else ""


def _match(e, colours):
    """An ESPN event (schedule or summary header) as a plain dict."""
    try:
        c = e["competitions"][0]
        sides = {x["homeAway"]: x for x in c["competitors"]}
        home, away = sides["home"], sides["away"]
    except (KeyError, IndexError, TypeError):
        return None
    kickoff = _kickoff(e.get("date") or c.get("date"))
    if kickoff is None:
        return None
    status = c.get("status") or e.get("status") or {}
    kind = status.get("type") or {}
    league = e.get("league") or {}

    def side(x):
        t = x.get("team") or {}
        tid = str(t.get("id") or x.get("id") or "")
        return {"id": tid, "name": t.get("shortDisplayName") or t.get("displayName") or "",
                "abbr": t.get("abbreviation") or "", "colour": _colour(t.get("color")) or colours.get(tid, ""),
                "score": _score(x)}

    return {"id": str(e.get("id") or c.get("id")), "kickoff": kickoff, "home": side(home), "away": side(away),
            "comp": league.get("shortName") or league.get("abbreviation") or league.get("name") or "",
            "state": kind.get("state") or "pre", "completed": bool(kind.get("completed")),
            "detail": kind.get("shortDetail") or "", "clock": status.get("displayClock") or "",
            "postponed": kind.get("name") in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_ABANDONED")}


def _schedule(team_id, colours, fixtures):
    data = _get(f"all/teams/{team_id}/schedule", FIXTURES_TTL if fixtures else RESULTS_TTL,
                {"fixture": "true"} if fixtures else None)
    events = data.get("events") if isinstance(data, dict) else None
    return [m for m in (_match(e, colours) for e in events or []) if m]


def fixtures(team, now=None, screen_on=True):
    """A team's matches, coming and played (for moments: match day,
    kick-off; a match moves to the results once it has started or ended).
    With the screen off, refreshed at most every OFF_TTL: the one outside
    call made then, so a kick-off can still turn the screen on."""
    events = []
    for params, ttl in (({"fixture": "true"}, FIXTURES_TTL), (None, RESULTS_TTL)):
        data = _get(f"all/teams/{team['id']}/schedule", ttl if screen_on else OFF_TTL, params)
        events += (data.get("events") if isinstance(data, dict) else None) or []
    found = {}
    for m in (_match(e, {}) for e in events):
        if m and not m["postponed"]:
            found[m["id"]] = m
    return list(found.values())


def _live(match, colours):
    """The match's latest state (score, clock) from its summary."""
    data = _get("all/summary", LIVE_TTL, {"event": match["id"]})
    header = data.get("header") if isinstance(data, dict) else None
    if not header:
        return match
    fresh = _match({**header, "league": header.get("league") or {}}, colours)
    if not fresh:
        return match
    fresh["comp"] = fresh["comp"] or match["comp"]
    return fresh


def _when(kickoff, now):
    day = kickoff.date()
    if day == now.date():
        d = "Today"
    elif day == now.date() + timedelta(days=1):
        d = "Tomorrow"
    elif day < now.date() + timedelta(days=7):
        d = f"{kickoff:%a}"
    else:
        d = f"{kickoff:%a} {kickoff.day} {kickoff:%b}"
    return d, f"{kickoff:%H:%M}"


def _outcome(m, team_id):
    """"win", "draw" or "lose" for the favourite (by the score so far)."""
    try:
        h, a = int(m["home"]["score"]), int(m["away"]["score"])
    except ValueError:
        return ""
    mine, theirs = (h, a) if m["home"]["id"] == team_id else (a, h)
    return "win" if mine > theirs else "lose" if mine < theirs else "draw"


def _for_team(team, colours, now):
    """The match to show for a team: on now / just finished, else next."""
    fixtures = [m for m in _schedule(team["id"], colours, True) if not m["postponed"]]
    results = _schedule(team["id"], colours, False)
    recent = [m for m in fixtures + results if m["kickoff"] - LIVE_FROM <= now <= m["kickoff"] + RESULT_FOR]
    if recent:
        m = _live(min(recent, key=lambda m: m["kickoff"]), colours)
        if m["state"] in ("in", "post") and not m["postponed"]:
            m["status"] = "result" if m["completed"] or m["state"] == "post" else "live"
            return m
    upcoming = sorted((m for m in fixtures if m["kickoff"] > now and m["state"] == "pre"), key=lambda m: m["kickoff"])
    if upcoming:
        m = upcoming[0]
        m["status"] = "next"
        last = max((r for r in results if r["completed"] and r["kickoff"] < now), key=lambda r: r["kickoff"],
                   default=None)
        if last:
            m["last"] = f"Last: {last['home']['name']} {last['home']['score']}-{last['away']['score']} {last['away']['name']}"
        return m
    return None


def _for_board(m, team, now):
    day, time_ = _when(m["kickoff"], now)
    out = {"id": m["id"], "status": m["status"], "comp": m["comp"], "home": m["home"], "away": m["away"],
           "side": "home" if m["home"]["id"] == team["id"] else "away", "day": day, "time": time_}
    if m["status"] == "live":
        clock_ = m["detail"] or m["clock"]
        out["clock"] = clock_ if clock_ not in ("", "0'") else "LIVE"
    elif m["status"] == "result":
        out["clock"] = "FT" if m["detail"] in ("", "FT") else m["detail"]
    if m["status"] != "next":
        out["outcome"] = _outcome(m, team["id"])
    if m.get("last"):
        out["last"] = m["last"]
    return out


def _goals(x):
    try:
        return int(x["score"])
    except (KeyError, ValueError, TypeError):
        return None


def _led_colour(colour):
    """A club colour that shows on the LEDs (black or near-black: white)."""
    try:
        v = int(colour.lstrip("#"), 16)
    except (AttributeError, ValueError):
        return "#FFFFFF"
    return colour.upper() if (v >> 16) + ((v >> 8) & 0xFF) + (v & 0xFF) >= 90 else "#FFFFFF"


def goal(board_id, found, clock_now=None):
    """A goal since this board's last check-in, in any match it shows (either
    side): the scoring club's colour for the LEDs to flash, else None. A
    match seen for the first time, or not for GOAL_FRESH seconds, only
    records the score."""
    t = clock_now if clock_now is not None else time.time()
    seen = _SCORES.setdefault(board_id, {})
    flash = None
    for m in found.get("items", []):
        if m.get("status") not in ("live", "result") or "id" not in m:
            continue
        h, a = _goals(m["home"]), _goals(m["away"])
        if h is None or a is None:
            continue
        before = seen.get(m["id"])
        if before and t - before["seen"] <= GOAL_FRESH and flash is None:
            if h > before["home"]:
                flash = _led_colour(m["home"]["colour"])
            elif a > before["away"]:
                flash = _led_colour(m["away"]["colour"])
        seen[m["id"]] = {"home": h, "away": a, "seen": t}
    return flash


def get_football(settings, now=None):
    """{"items", "layout", "title", "note"}: a match for each team, the
    soonest first (live ones only, when any team is playing)."""
    now = now or clock.local_now()
    teams = [t for t in settings["football"]["teams"] if valid_team(t)]
    out = {"items": [], "layout": "one", "title": "Football"}
    if not teams:
        out["note"] = "Choose your teams on the settings page"
        return out
    colours = _known_colours(teams)
    seen, found = set(), []
    for team in teams:
        m = _for_team(team, colours, now)
        if m and m["id"] not in seen:  # both teams in the same match: once
            seen.add(m["id"])
            found.append((m, team))
    found.sort(key=lambda x: x[0]["kickoff"])  # the next match first, on top
    items = [_for_board(m, team, now) for m, team in found]
    playing = [i for i in items if i["status"] in ("live", "result")]
    items = playing or items
    out["items"] = items
    out["layout"] = "two" if len(items) > 1 else "one"
    out["logo_size"] = _add_logos(items, out["layout"], settings["football"]["theme"])
    if not items:
        out["note"] = "No matches coming up"
    return out


# ================= LEAGUE TABLES =================
def _ascii(s):
    """The board's fonts are ASCII: "Académico" -> "Academico"."""
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).encode("ascii", "ignore").decode().strip()


def table_leagues(settings):
    """The favourite teams' leagues, in order, once each: [(slug, team)]."""
    out, seen = [], set()
    for t in settings["football"]["teams"]:
        if valid_team(t) and t["league"] and t["league"] not in seen:
            seen.add(t["league"])
            out.append((t["league"], t))
    return out


def hold(board_id, settings, stats=False):
    """Holding BOOT: each playing (or just finished) match's stats (boards
    that can show them), then each league table, then back to the
    matches. False when there's nothing else to show."""
    playing = len(_playing(settings)) if stats else 0
    order = [-1 - i for i in range(playing)] + list(range(1, len(table_leagues(settings)) + 1))
    if not order:
        return False
    order.append(0)
    at = _VIEW.get(board_id, 0)
    _VIEW[board_id] = order[(order.index(at) + 1) % len(order)] if at in order else order[0]
    return True


def reset_view(board_id):
    _VIEW.pop(board_id, None)  # the matches again next time the screen comes on


def standings(slug, team_id):
    """A league's table: (league name, [{"rank", "id", "abbr", "name",
    "played", "gd", "points", "zone"}]), the group with `team_id` in it
    where a league has several; None if ESPN can't be reached."""
    data = _get(STANDINGS.format(slug=slug), STANDINGS_TTL)
    try:
        groups = data["children"] if data.get("children") else [data]
        rows_by_group = []
        for g in groups:
            rows = []
            for e in g["standings"]["entries"]:
                st = {x["name"]: x.get("displayValue") for x in e.get("stats", [])}
                t = e["team"]
                rows.append({"rank": int(st.get("rank") or 0), "id": str(t.get("id", "")),
                             "abbr": _ascii(t.get("abbreviation")),
                             "name": _ascii(t.get("shortDisplayName") or t.get("displayName")),
                             "played": int(st.get("gamesPlayed") or 0), "gd": st.get("pointDifferential") or "0",
                             "points": int(st.get("points") or 0),
                             "zone": _colour((e.get("note") or {}).get("color"))})
            rows.sort(key=lambda r: r["rank"] or 999)
            rows_by_group.append(rows)
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    rows = next((r for r in rows_by_group if any(x["id"] == team_id for x in r)), rows_by_group[0] if rows_by_group else [])
    return LEAGUES.get(slug) or _ascii(data.get("abbreviation") or data.get("name")), rows


def get_table(board_id, settings):
    """The league table the board is on ({"layout": "table", "title",
    "table": {"rows", "team"}}), the match's stats ({"layout": "stats"},
    see get_stats), or None while it shows the matches."""
    view = _VIEW.get(board_id, 0)
    if view < 0:
        found = get_stats(settings, -view - 1)
        if found is None:
            _VIEW.pop(board_id, None)  # the match is over: back to the matches
        return found
    leagues = table_leagues(settings)
    if not view or view > len(leagues):
        _VIEW.pop(board_id, None)
        return None
    slug, team = leagues[view - 1]
    found = standings(slug, team["id"])
    out = {"layout": "table", "items": [], "title": LEAGUES.get(slug, "League table"),
           "page": f"{view}/{len(leagues)}"}
    if not found or not found[1]:
        out["note"] = "Couldn't get the league table just now"
        return out
    name, rows = found
    at = next((i for i, r in enumerate(rows) if r["id"] == team["id"]), 0)
    start = max(0, min(at - TABLE_ROWS // 2, len(rows) - TABLE_ROWS))
    out["title"] = name
    full = max(0, min(at - FULL_ROWS // 2, len(rows) - FULL_ROWS))
    out["table"] = {"rows": rows[start:start + TABLE_ROWS], "team": team["id"],
                    "colour": team["colour"], "size": len(rows),
                    # The whole table, for two columns: [id, rank, name, played, points, zone].
                    "all": [[r["id"], r["rank"], r["name"], r["played"], r["points"], r["zone"]]
                            for r in rows[full:full + FULL_ROWS]]}
    return out


# ================= MATCH STATS =================
# (ESPN name, label, show it when both are 0) in the order they're shown.
STAT_ROWS = (("possessionPct", "Possession", True), ("totalShots", "Shots", True),
             ("shotsOnTarget", "On target", True), ("wonCorners", "Corners", True),
             ("foulsCommitted", "Fouls", True), ("yellowCards", "Yellow cards", True),
             ("redCards", "Red cards", False))
GOAL_SHORT = {"own-goal": "og", "penalty---scored": "pen"}


def _playing(settings):
    """The favourite teams' matches on now or just finished, as sent to the
    board (the one on top first)."""
    found = get_football(settings)
    return [m for m in found["items"] if m["status"] in ("live", "result") and m.get("id")]


def _number(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _surname(name):
    name = _ascii(name)
    return name.split()[-1] if name else ""


def match_stats(event_id, home_id):
    """From the match's summary (the one the live score comes from):
    ([[label, home, away, home value, away value]], {"home": [goal],
    "away": [goal]}) with goals like "Barry 19'"; None without stats."""
    data = _get("all/summary", LIVE_TTL, {"event": event_id})
    try:
        teams = data["boxscore"]["teams"]
        by_side = {}
        for t in teams:
            side = t.get("homeAway") or ("home" if str(t["team"]["id"]) == home_id else "away")
            by_side[side] = {s["name"]: s.get("displayValue") for s in t.get("statistics") or []}
        home, away = by_side["home"], by_side["away"]
    except (KeyError, TypeError, AttributeError):
        return None
    rows = []
    for name, label, always in STAT_ROWS:
        h, a = _number(home.get(name)), _number(away.get(name))
        if h is None or a is None or (not always and h == a == 0):
            continue
        if name == "possessionPct":
            h = round(h)
            a = 100 - h
            rows.append([label, f"{h}%", f"{a}%", h, a])
        else:
            rows.append([label, str(int(h)), str(int(a)), int(h), int(a)])
    if not rows:
        return None
    goals = {"home": [], "away": []}
    for k in data.get("keyEvents") or []:
        if not k.get("scoringPlay"):
            continue
        kind = (k.get("type") or {}).get("type") or ""
        who = (k.get("participants") or [{}])[0].get("athlete", {}).get("displayName", "")
        team = str((k.get("team") or {}).get("id") or "")
        side = "home" if team == home_id else "away"  # an own goal: the team it counts for
        minute = (k.get("clock") or {}).get("displayValue") or ""
        extra = f" ({GOAL_SHORT[kind]})" if kind in GOAL_SHORT else ""
        goals[side].append(f"{_surname(who)} {minute}{extra}".strip())
    return rows, goals


def get_stats(settings, which=0):
    """A playing match's stats (`which`: 0 the one on top, 1 the other)
    ({"layout": "stats", "items": [], "title", "page" ("1/2" with two),
    "stats": {"home", "away" (as in the match), "clock", "status", "rows",
    "goals"}}), a note if ESPN has none yet, or None when that match isn't
    playing."""
    playing = _playing(settings)
    if which >= len(playing):
        return None
    m = playing[which]
    out = {"layout": "stats", "items": [], "title": m["comp"] or "Match stats",
           "stats": {"home": {k: m["home"].get(k, "") for k in ("abbr", "name", "colour", "score")},
                     "away": {k: m["away"].get(k, "") for k in ("abbr", "name", "colour", "score")},
                     "clock": m.get("clock", ""), "status": m["status"], "rows": [], "goals": {"home": [], "away": []}}}
    if len(playing) > 1:
        out["page"] = f"{which + 1}/{len(playing)}"
    found = match_stats(m["id"], m["home"]["id"])
    if found is None:
        out["note"] = "No stats for this match yet"
    else:
        out["stats"]["rows"], out["stats"]["goals"] = found
    return out


# ================= LOGOS =================
def logo_path(team_id, size, theme):
    return f"/api/board/football/logo/{team_id}.rgb565?size={size}&theme={theme}"


def _add_logos(items, layout, theme):
    size = LOGO_SIZES[layout]
    for m in items:
        for side in (m["home"], m["away"]):
            if side["id"].isdigit():
                side["logo"] = logo_path(side["id"], size, theme)
    return size


def logo_pixels(team_id, size, theme):
    """A club's logo, `size` pixels square on the theme's background, as
    raw RGB565 (little-endian, row by row); None if there isn't one."""
    key = (team_id, size, theme)
    hit = _LOGOS.get(key)
    if hit and time.time() - hit["timestamp"] < LOGO_TTL:
        return hit["pixels"]
    variant = "500-dark" if theme == "dark" else "500"
    try:
        r = requests.get(LOGO_URL.format(variant=variant, id=team_id), headers=HEADERS, timeout=8)
        r.raise_for_status()
        img = Image.open(io.BytesIO(r.content)).convert("RGBA")
    except (requests.RequestException, OSError, ValueError) as e:
        print(f"Logo {team_id}: {e}")
        return hit["pixels"] if hit else None
    img.thumbnail((size, size), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (size, size), LOGO_BG[theme] + (255,))
    canvas.alpha_composite(img, ((size - img.width) // 2, (size - img.height) // 2))
    rgb = canvas.convert("RGB").tobytes()
    out = bytearray(size * size * 2)
    for p in range(size * size):
        v = ((rgb[3 * p] & 0xF8) << 8) | ((rgb[3 * p + 1] & 0xFC) << 3) | (rgb[3 * p + 2] >> 3)
        out[2 * p], out[2 * p + 1] = v & 0xFF, v >> 8
    _LOGOS[key] = {"timestamp": time.time(), "pixels": bytes(out)}
    return _LOGOS[key]["pixels"]


def football_led(found, settings):
    """While a team is playing (or just finished): green winning, amber
    drawing, red losing. Otherwise off."""
    if settings["football"]["led"] != "result":
        return "off"
    for i in found["items"]:
        if i["status"] in ("live", "result") and i.get("outcome"):
            return {"win": WIN, "draw": DRAW, "lose": LOSE}[i["outcome"]]
    return "off"
