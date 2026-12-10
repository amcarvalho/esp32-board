"""Road cycling: the men's UCI WorldTour and the World Championships (elite
men). Between races, the next one with a countdown and those after it;
during a stage race, today's stage and the overall standings; for two
days after a race, its result. When races overlap, the biggest is shown
(Grand Tour, then Monument or Worlds, then the rest) and another gets a
line.

Data: Wikipedia's race pages (no key), read as wikitext: the season's
calendar, each race's infobox, stage table and results. Volunteers write
them, so results can be late and any part can be missing: everything here
does without what it can't find. Cached 6 hours, or 15 minutes for a race
that's on or just finished."""

import re
import time
import unicodedata
from datetime import date, timedelta

import requests

from . import clock

WIKI = "https://en.wikipedia.org/w/index.php"
HEADERS = {"User-Agent": "esp32-board/1.0"}
CALENDAR_TTL = 6 * 3600
RACE_TTL = 15 * 60
RETRY = 60                      # after a failed call, seconds before the next try
RESULT_DAYS = 2                 # a result shows on the day and this many after
SHOWN = 5                       # rows in a result or the standings
LOOK_BACK = 3                   # stages to go back for the overall standings
UPCOMING = 4                    # races after the next one

GRAND_TOURS = {"Giro d'Italia": "#FF4FA0", "Tour de France": "#FFD500", "Vuelta a Espana": "#FF0000"}  # leader's jersey
MONUMENTS = ("Milan-San Remo", "Tour of Flanders", "Paris-Roubaix", "Liege-Bastogne-Liege", "Il Lombardia")
JERSEYS = {"Tour Down Under": "#FF8000", "Tirreno-Adriatico": "#3070FF", "Volta a Catalunya": "#00A050",
           "UAE Tour": "#FF0000", "Renewi Tour": "#3070FF", "Tour of Guangxi": "#FF0000"}
JERSEY = "#FFD500"              # most races: yellow
# Names too long for the screen.
SHORT = {"Cadel Evans Great Ocean Road Race": "Cadel Evans Race", "Tour of the Basque Country": "Basque Country",
         "Grand Prix Cycliste de Quebec": "GP de Quebec", "Grand Prix Cycliste de Montreal": "GP de Montreal",
         "Tour Auvergne-Rhone-Alpes": "Auvergne-Rhone-Alpes", "Clasica de San Sebastian": "San Sebastian",
         "Classic Brugge-De Panne": "Brugge-De Panne", "World Championships road race": "Worlds road race",
         "World Championships time trial": "Worlds time trial"}
# Before Wikipedia has a page for them: (start, end, where).
WORLDS = {2027: (date(2027, 8, 24), date(2027, 9, 5), "Haute-Savoie")}
# A team time trial's winner is a team, by its UCI code.
TEAMS = {"TVL": "Visma", "UAD": "UAE", "UEX": "UAE", "IGD": "Ineos", "SOQ": "Soudal", "LTK": "Lidl-Trek",
         "RBH": "Red Bull", "EFE": "EF", "MOV": "Movistar", "TBV": "Bahrain", "APT": "Alpecin", "DCT": "Decathlon"}

MONTHS = {m: i + 1 for i, m in enumerate(("January", "February", "March", "April", "May", "June", "July", "August",
                                          "September", "October", "November", "December"))}
_MONTH = "|".join(MONTHS)
_DATE = re.compile(rf"(\d{{1,2}})(?:\s+({_MONTH}))?(?:\s*-\s*(\d{{1,2}})\s+({_MONTH}))?")
NAT = "\x1e"                    # between a rider's name and country in cleaned text

_CACHE = {}  # page title -> {"timestamp", "ok", "text" (None: no such page)}


def _page(title, ttl):
    """A page's wikitext, cached for `ttl`; "" if it doesn't exist or
    Wikipedia can't be reached (the last copy if there is one)."""
    hit = _CACHE.get(title)
    if hit and time.time() - hit["timestamp"] < (ttl if hit["ok"] else RETRY):
        return hit["text"]
    text, ok = hit["text"] if hit else "", False
    try:
        r = requests.get(WIKI, params={"title": title, "action": "raw"}, headers=HEADERS, timeout=8)
        if r.status_code == 404:
            text, ok = "", True
        else:
            r.raise_for_status()
            text, ok = r.text, True
    except requests.RequestException as e:
        print(f"Cycling error: {e}")
    _CACHE[title] = {"timestamp": time.time(), "ok": ok, "text": text}
    return text


# ================= WIKITEXT =================
_LETTERS = str.maketrans({"ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ß": "ss", "æ": "ae", "Æ": "Ae",
                          "œ": "oe", "ı": "i", "ð": "d", "þ": "th", "–": "-", "—": "-", "−": "-", "’": "'", "‘": "'",
                          "′": "'", "″": '"', " ": " "})


def _fold(s):
    """The board's fonts are ASCII: "Pogačar" -> "Pogacar"."""
    s = unicodedata.normalize("NFKD", (s or "").translate(_LETTERS))
    return "".join(c for c in s if c == NAT or not unicodedata.combining(c)).encode("ascii", "ignore").decode()


def _template(m):
    """What a template (no others inside) reads as."""
    args = [a.strip() for a in m.group(1).split("|")]
    name = args[0].lower().replace(" ", "").replace("_", "")
    plain = [a for a in args[1:] if not re.match(r"[\w ]+=", a)]
    if name in ("flagathlete", "flagmedalist", "flagcyclist") and plain:
        return plain[0] + NAT + (plain[1] if len(plain) > 1 else "")
    if name in ("convert", "cvt") and len(plain) > 1:
        return f"{plain[0]} {plain[1]}"
    if name == "uciteamcode" and plain:
        return plain[0].split()[0]
    if name in ("nowrap", "nobr", "small", "center") and plain:
        return plain[0]
    if name in ("fontcolor", "fontcolour") and plain:
        return plain[-1]
    if name == "flagicon" and plain:
        return f"<flag {plain[0]}>"
    return ""


def _strip(text):
    """Wikitext without comments, references and struck-out text."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<ref[^>/]*/>", "", text, flags=re.I)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.S | re.I)
    return re.sub(r"<(s|del|strike)>.*?</\1>", "", text, flags=re.S | re.I)


def _clean(text):
    """Stripped wikitext -> plain ASCII text, tables and headings kept."""
    text = re.sub(r"\[\[(?:File|Image):[^\[\]]*\]\]", "", text, flags=re.I)
    text = re.sub(r"\[\[(?:[^\[\]|]*\|)?([^\[\]|]*)\]\]", r"\1", text)
    for _ in range(6):  # innermost first
        text, n = re.subn(r"\{\{([^{}]*)\}\}", _template, text)
        if not n:
            break
    text = re.sub(r"\{\{\s*(?:nowrap|nobr|small)\s*\|", "", text, flags=re.I)  # never closed
    text = re.sub(r"<br\s*/?\s*>", " ", text, flags=re.I).replace("&nbsp;", " ").replace("'''", "").replace("''", "")
    return _fold(text)


def _cell(s):
    """A table cell's text: its attributes ("style=... |") dropped."""
    head, bar, rest = s.partition("|")
    attrs = head if bar and "=" in head else ""
    span = {k: int(v) for k, v in re.findall(r'(rowspan|colspan)\s*=\s*"?\s*(\d+)', attrs, re.I)}
    return (rest if bar and ("=" in head or not head.strip()) else s).strip(), \
        min(span.get("rowspan", 1), 60), min(span.get("colspan", 1), 20)


def _tables(text):
    """The tables in cleaned wikitext: [(heading above it, [[cell text]])],
    cells spanning rows or columns repeated in each."""
    out, heading, rows, cells = [], "", None, None
    for line in text.split("\n"):
        line = line.strip()
        if rows is None:
            if line.startswith("=="):
                heading = line.strip("= ")
            elif line.startswith("{|"):
                rows, cells = [], []
            continue
        if line.startswith("|}"):
            if cells:
                rows.append(cells)
            out.append((heading, _grid(rows)))
            rows = None
        elif line.startswith("|-"):
            if cells:
                rows.append(cells)
            cells = []
        elif line.startswith("|+") or line.startswith("{|"):
            continue
        elif line.startswith("|") or line.startswith("!"):
            parts = re.split(r"\|\||!!", line[1:]) if line[0] == "!" else line[1:].split("||")
            cells += [list(_cell(p)) for p in parts]
        elif cells and line:
            cells[-1][0] = f"{cells[-1][0]} {line}".strip()
    return out


def _grid(rows):
    grid, held = [], {}  # held: column -> [rows left, text]
    for cells in rows:
        row, todo = [], list(cells)
        while todo or len(row) in held:
            col = len(row)
            if col in held:
                row.append(held[col][1])
                held[col][0] -= 1
                if not held[col][0]:
                    del held[col]
                continue
            text, down, across = todo.pop(0)
            for _ in range(across):
                if down > 1:
                    held[len(row)] = [down - 1, text]
                row.append(text)
        grid.append(row)
    return grid


def _rider(text):
    """{"name", "country"} from a cell, or None if it's empty."""
    name, _, country = re.sub(r"<[^>]*>", "", text or "").partition(NAT)
    name = re.sub(r"\(.*?\)", "", name).strip()
    if not name or name.lower().startswith(("not awarded", "tbd", "tba", "stage cancelled", "cancelled")):
        return None
    return {"name": TEAMS.get(name, name), "country": re.sub(r"[^A-Z].*", "", country.strip())}


def _surname(name):
    """Without the first name, if there's more: "van der Poel"."""
    return name.split(" ", 1)[1] if " " in name and name not in TEAMS.values() else name


def _dates(text, year):
    """(start, end) from "19-24 January", "27 April - 2 May" or "6 March"."""
    m = _DATE.search(text or "")
    if not m or not (m.group(2) or m.group(4)):
        return None
    d1, m1, d2, m2 = m.groups()
    try:
        start = date(year, MONTHS[m1 or m2], int(d1))
        return start, date(year, MONTHS[m2], int(d2)) if d2 else start
    except ValueError:
        return None


# ================= THE CALENDAR =================
def _race(name, page, country, start, end, podium=(), **extra):
    rank = 3 if name in GRAND_TOURS else 2 if name in MONUMENTS or name.startswith("World Champ") else 1
    return {"name": name, "page": page, "country": country, "start": start, "end": end, "rank": rank,
            "podium": list(podium), **extra}


def calendar(year, ttl=CALENDAR_TTL):
    """A season's races in date order, the Worlds among them: [{"name",
    "page", "country", "start", "end", "rank", "podium"}]; [] when there's
    no page for it yet."""
    raw = _strip(_page(f"{year} UCI World Tour", ttl))
    pages = {_fold(label): page for page, label in re.findall(r"\[\[(" + str(year) + r" [^\[\]|]+)\|([^\[\]|]+)\]\]", raw)}
    races = []
    for _, grid in _tables(_clean(raw)):
        if not grid or [c.lower() for c in grid[0][:2]] != ["race", "date"]:
            continue
        for row in grid[1:]:
            when = _dates(row[1], year) if len(row) > 1 else None
            flag = re.search(r"<flag (\w+)>", row[0])
            name = re.sub(r"<[^>]*>", "", row[0]).strip(" /")
            if when and name:
                races.append(_race(name, pages.get(name, f"{year} {name}"), flag.group(1) if flag else "", *when,
                                   [r for r in map(_rider, row[2:5]) if r]))
        break
    if races:
        races += worlds(year, ttl)
    races.sort(key=lambda r: (r["start"], -r["rank"]))
    return races


def worlds(year, ttl=CALENDAR_TTL):
    """The elite men's time trial and road race at the World Championships;
    one entry for the whole event until their days are known."""
    page = f"{year} UCI Road World Championships"
    raw = _strip(_page(page, ttl))
    if not raw:
        if year not in WORLDS:
            return []
        start, end, where = WORLDS[year]
        return [_race("World Championships", page, "", start, end, where=where, whole=True)]
    box = _infobox(raw)
    out, medals, tables = [], {}, _tables(_clean(raw))
    for _, grid in tables:
        for row in grid:
            # A medallist's cell, then their time.
            riders = [{**r, "gap": _gap(t)} for c, t in zip(row[1:], row[2:] + [""]) if NAT in c for r in [_rider(c)] if r]
            for kind in ("time trial", "road race"):
                if row and row[0].startswith(f"Men's {kind}") and len(riders) >= 3:
                    medals.setdefault(kind, riders[:3])
    for heading, grid in tables:
        kind = "time trial" if "time trial" in heading.lower() else "road race" if "road race" in heading.lower() else ""
        for row in grid:
            if kind and any(c == "Elite men" for c in row) and _dates(row[0], year):
                km = next((c for c in row if re.match(r"[\d.]+ km", c)), "")
                out.append(_race(f"World Championships {kind}", page, "", *_dates(row[0], year), medals.get(kind, ()),
                                 km=_km(km), worlds=True))
                break
    if out:
        return out
    when = _dates(box.get("date"), year)
    return [_race("World Championships", page, "", *when, where=box.get("venue", "").split(",")[0], whole=True)] if when else []


# ================= A RACE'S PAGE =================
def _infobox(raw):
    """The race infobox: {field: cleaned text}."""
    at = raw.find("{{Infobox cycling")
    if at < 0:
        return {}
    depth, end = 0, len(raw)
    for m in re.finditer(r"\{\{|\}\}", raw[at:]):
        depth += 1 if m.group() == "{{" else -1
        if not depth:
            end = at + m.start()
            break
    return {k: re.sub(r"<[^>]*>", "", v).strip()
            for k, v in re.findall(r"^\s*\|\s*(\w+)\s*=[ \t]*(.*)$", _clean(raw[at + 2:end]), re.M)}


def _km(text):
    m = re.search(r"([\d.]+) km", text or "")
    try:
        return f"{float(m.group(1)):.0f}" if m else ""
    except ValueError:
        return ""


def _kind(text):
    t = text.lower()
    if "team time" in t:
        return "ttt", "Team time trial"
    if "time trial" in t or "prologue" in t:
        return "itt", "Time trial"
    if "medium" in t or "hilly" in t or "intermediate" in t:
        return "hilly", "Medium mountains" if "medium" in t else "Hilly"
    if "mountain" in t:
        return "mountain", "Mountains"
    return ("flat", "Flat") if "flat" in t or "plain" in t else ("", "")


def _places(course):
    """"Tarragona (Spain) to Barcelona (Spain)" -> the two towns."""
    course = re.sub(r"\(.*?\)|<[^>]*>", "", course)
    start, _, end = re.sub(r"\s+", " ", course).strip().partition(" to ")
    return start.strip(), end.strip()


def stages(raw, year):
    """The stage table: [{"n" ("1", "P"), "date", "rest", "from", "to",
    "km", "kind", "label", "winner"}] in order."""
    for _, grid in _tables(_clean(raw)):
        head = [c.lower() for c in grid[0]] if grid else []
        if not head or not head[0].startswith("stage") or "distance" not in head or "date" not in head:
            continue

        def col(*names):
            return next((i for i, c in reversed(list(enumerate(head))) if c.startswith(names)), None)

        c_date, c_course, c_km, c_type, c_win = col("date"), col("course", "route"), col("distance"), col("type"), \
            col("winner", "stage winner")
        out = []
        for row in grid[1:]:
            row = row + [""] * (len(head) - len(row))
            when = _dates(row[c_date], year)
            if not when:
                continue
            rest = any("rest day" in c.lower() for c in row)
            n = re.match(r"(\d+[a-z]?|P)\b", row[0])
            if not rest and not n:
                continue
            start, end = _places(row[c_course]) if c_course is not None else ("", "")
            kind, label = _kind(row[c_type]) if c_type is not None else ("", "")
            out.append({"n": n.group(1) if n else "", "date": when[0], "rest": rest, "from": start, "to": end,
                        "km": _km(row[c_km]), "kind": kind, "label": label,
                        "winner": None if rest or c_win is None else _rider(row[c_win])})
        return out
    return []


def _gap(t):
    """"+ 4' 23"" -> "+4:23"; "+ 0"" -> "s.t." (the same time as the
    winner); a total time "25h 25' 11"" -> "25h 25m"."""
    h, m, s = (re.search(rf"(\d+)(?:\.\d+)?\s*{u}", t or "") for u in ("h", "'(?!')", '"'))
    h, m, s = (int(x.group(1)) if x else 0 for x in (h, m, s))
    if "+" not in (t or ""):
        return f"{h}h {m:02d}m" if h else f"{m}:{s:02d}" if m or s else ""
    return f"+{h}:{m:02d}:{s:02d}" if h else f"+{m}:{s:02d}" if m or s else "s.t."


def results(raw):
    """The results boxes on a page: [(title, [{"name", "country", "gap"}])]."""
    out = []
    for chunk in re.split(r"\{\{\s*cyclingresult start", raw, flags=re.I)[1:]:
        body = re.split(r"\{\{\s*cyclingresult end", chunk, flags=re.I)[0]
        title = re.search(r"title\s*=\s*([^|}\n]*)", body)
        rows = []
        for line in re.findall(r"\{\{\s*cyclingresult\s*\|(.*)\}\}", _clean_rows(body)):
            a = [x.strip() for x in line.split("|")]
            rider = _rider(a[1] + NAT + a[2]) if len(a) > 2 else None
            if rider:
                rows.append({**rider, "gap": _gap(next((x for x in a[3:] if re.search(r"\d\s*[\"'h]", x)), ""))})
        if rows:
            out.append((_fold(title.group(1)).strip() if title else "", rows))
    return out


def _clean_rows(body):
    """A results box with its inner links and templates read, its own rows
    ({{cyclingresult|...}}) left as they are."""
    marked = re.sub(r"\{\{\s*cyclingresult\s*\|", "\x01", body, flags=re.I)
    lines = []
    for line in marked.split("\n"):
        if "\x01" in line:
            inner = _clean(line.split("\x01", 1)[1].rstrip().removesuffix("}}"))
            lines.append("{{cyclingresult|" + inner + "}}")
    return "\n".join(lines)


def standings(raw, done, total, ttl):
    """The overall standings after stage `done` (one of `stages`), from the
    race's page or the stage page its table links to; [] if not in yet."""
    n = done["n"]
    after = re.compile(rf"general classification after (?:the )?(?:stage {n}\b" +
                       (r"|prologue" if n == "P" else r"") + (r"|final" if n == total else "") + ")", re.I)
    sub = re.search(rf"\[\[([^\[\]|#]+)#(?:Stage )?{'Prologue' if n == 'P' else n}\|", raw)
    for text in (raw, _strip(_page(sub.group(1), ttl)) if sub else ""):
        for title, rows in results(text):
            if after.search(title) or (n == total and title.lower().startswith("final general classification")):
                return rows
        if n == total:
            final = _final_table(text)
            if final:
                return final
    return []


def _leader(raw, n):
    """The overall leader after stage `n`, alone, from the leadership table."""
    for _, grid in _tables(_clean(raw)):
        head = [c.lower() for c in grid[0]] if grid else []
        col = next((i for i, c in enumerate(head) if c.startswith("general")), None)
        if col is None or not head[0].startswith("stage"):
            continue
        for row in grid[1:]:
            if row[0] == n and len(row) > col:
                leader = _rider(row[col])
                return [{**leader, "gap": ""}] if leader else []
    return []


def _final_table(raw):
    """The final general classification as a plain table (Rank, Rider, ..., Time)."""
    for heading, grid in _tables(_clean(raw)):
        head = [c.lower() for c in grid[0]] if grid else []
        if "general classification" not in heading.lower() or "rider" not in head or "time" not in head:
            continue
        rows = []
        for row in grid[1:]:
            rider = _rider(row[head.index("rider")]) if len(row) == len(head) else None
            if rider:
                rows.append({**rider, "gap": _gap(row[head.index("time")])})
        return rows
    return []


def look_up(race, today):
    """What the race's page says: {"stages", "done" (the last stage with a
    winner), "standings" and "after" (the stage they're after: an earlier
    one until the latest are in), "result" (rows, once it's over),
    "from", "to", "km"}."""
    near = race["start"] <= today <= race["end"] + timedelta(days=RESULT_DAYS)
    ttl = RACE_TTL if near else CALENDAR_TTL
    out = {"stages": [], "done": None, "standings": [], "after": None, "result": [], "from": "", "to": race.get("where", ""),
           "km": race.get("km", "")}
    podium = [{"gap": "", **r} for r in race["podium"]]
    if race.get("worlds") or race.get("whole"):
        out["result"] = podium if len(podium) == 3 and race["end"] <= today else []
        return out
    raw = _strip(_page(race["page"], ttl))
    box = _infobox(raw)
    if race["start"] == race["end"]:
        out["km"] = _km(f'{box.get("distance", "")} km')
        out["from"], out["to"] = _course(raw)
        if race["end"] <= today:
            found = results(raw)
            out["result"] = (found[0][1] if found else []) or podium or _box_podium(box)
        return out
    out["stages"] = stages(raw, race["start"].year)
    riding = [s for s in out["stages"] if not s["rest"]]
    total = riding[-1]["n"] if riding else ""
    done = next((s for s in reversed(riding) if s["winner"] and s["date"] <= today), None)
    out["done"] = done
    if done:
        # The winner often goes in before the standings: the last ones until then.
        for s in reversed(riding[:riding.index(done) + 1][-LOOK_BACK:]):
            out["standings"], out["after"] = standings(raw, s, total, ttl), s
            if out["standings"]:
                break
        else:
            out["standings"], out["after"] = _leader(raw, done["n"]), done
    if race["end"] <= today and (not riding or done is riding[-1] or len(podium) == 3):
        # Only now: during the race the infobox can hold the leaders so far.
        full = out["standings"] if done and out["after"] is riding[-1] else []
        out["result"] = full if len(full) >= 3 else podium or _box_podium(box) or full
    return out


def _box_podium(box):
    riders = [_rider(box.get(k, "") + NAT + box.get(f"{k}_nat", "")) for k in ("first", "second", "third")]
    return [{**r, "gap": ""} for r in riders if r] if all(riders) else []


def _course(raw):
    """A one-day race's start and finish, from "started in [[X]] and
    finished ... in [[Y]]" where its page says so."""
    text = re.sub(r"\s+", " ", _clean(raw))
    m = re.search(r"(?:start(?:ed|s|ing)?|depart(?:ed|s|ing)?) (?:in|from) ([A-Z][\w' -]{2,28}?)"
                  r"(?:,[^.]{0,30})? (?:and|to|before|with)\b[^.]{0,60}?\b(?:finish(?:ed|es|ing)?|end(?:ed|s|ing)?)"
                  r"\b[^.]{0,40}? in ([A-Z][\w'-]+(?: [A-Z][\w'-]+)*)", text)
    return (m.group(1).strip(), m.group(2).strip()) if m else ("", "")


# ================= FOR THE BOARD =================
def _short(name):
    return SHORT.get(name, name)


def _span(race):
    """"19-24 Jan", "27 Apr - 2 May", "Sat 6 Mar"."""
    a, b = race["start"], race["end"]
    if a == b:
        return f"{a:%a} {a.day} {a:%b}"
    return f"{a.day}-{b.day} {b:%b}" if a.month == b.month else f"{a.day} {a:%b} - {b.day} {b:%b}"


def _until(day, today):
    n = (day - today).days
    return "Today" if n <= 0 else "Tomorrow" if n == 1 else f"in {n} days"


def _type(race):
    if race["name"] in GRAND_TOURS:
        return "Grand Tour"
    if race["name"].startswith("World Champ"):
        return "Championships" if race.get("whole") else "Elite men"
    if race["name"] in MONUMENTS:
        return "Monument"
    return "One-day race" if race["start"] == race["end"] else "Stage race"


def _rows(rows):
    return [{"pos": i + 1, "name": _surname(r["name"]), "country": r["country"], "gap": r["gap"]}
            for i, r in enumerate(rows[:SHOWN])]


def _jersey(race):
    return GRAND_TOURS.get(race["name"]) or JERSEYS.get(race["name"], JERSEY)


def _stage(s, stages_, today):
    riding = [x for x in stages_ if not x["rest"]]
    title = "Prologue" if s["n"] == "P" else f'Stage {s["n"]}'
    return {"title": title, "of": riding[-1]["n"], "when": _until(s["date"], today), "from": s["from"], "to": s["to"],
            "km": s["km"], "kind": s["kind"], "label": s["label"],
            "winner": _surname(s["winner"]["name"]) if s["winner"] and s["date"] <= today else ""}


def get_cycling(settings, now=None):
    """{"layout": "next" | "race" | "result", "title", "items", ...}:
    next: "race" ({"name", "type", "when", "dates", "info"}), items the
    races after it; race: "stage", "last", "colour" (the leader's jersey),
    items the overall standings ("items_title"); result: items the top five. All but next
    have "upcoming" (the next races); "also" another race on, "note" when
    there's nothing to show."""
    today = (now or clock.local_now()).date()
    out = {"layout": "next", "title": "Cycling", "items": [], "upcoming": []}
    races = calendar(today.year)
    soon = any(r["start"] <= today <= r["end"] + timedelta(days=RESULT_DAYS) for r in races)
    if soon:
        races = calendar(today.year, RACE_TTL * 2)  # the winners' names go in here too
    later = [r for r in races if r["start"] > today]
    if len(later) <= UPCOMING:
        later += calendar(today.year + 1)
    out["upcoming"] = [_item(r) for r in later[:UPCOMING]]

    on = sorted((r for r in races if r["start"] <= today <= r["end"]), key=lambda r: (-r["rank"], r["start"]))
    just = sorted((r for r in races if r["end"] < today <= r["end"] + timedelta(days=RESULT_DAYS)),
                  key=lambda r: (-r["end"].toordinal(), -r["rank"]))
    if on:
        race = on[0]
        _current(out, race, look_up(race, today), today)
        others = on[1:] + [r for r in just if r["podium"]]
        if others:
            o = others[0]
            out["also"] = (f'{_short(o["name"])}: {_surname(o["podium"][0]["name"])} won' if o["podium"] and o["end"] <= today
                           else f'Also on: {_short(o["name"])}')
        return out
    for race in just:
        found = look_up(race, today)
        if found["result"]:
            _result(out, race, found)
            return out
    if not later:
        out["note"] = f"{today.year + 1} calendar not out yet" if races else "Couldn't get the race calendar just now"
        return out
    race = later[0]
    out["upcoming"] = []
    out["items"] = [_item(r) for r in later[1:UPCOMING + 1]]
    _next(out, race, look_up(race, today), today)
    return out


def _item(r):
    return {"name": _short(r["name"]), "dates": _span(r), "big": r["rank"] > 1}


def _info(race, found):
    """One line about a race: "258 km, Compiegne to Roubaix" or "8 stages"."""
    n = sum(not s["rest"] for s in found["stages"])
    if n:
        return f"{n} stages"
    places = " to ".join(p for p in (found["from"], found["to"]) if p)
    return ", ".join(p for p in (f'{found["km"]} km' if found["km"] else "", places) if p)


def _next(out, race, found, today):
    out["title"] = f'WorldTour {race["start"].year}'
    out["race"] = {"name": _short(race["name"]), "type": _type(race), "when": _until(race["start"], today),
                   "dates": _span(race), "info": _info(race, found)}


def _result(out, race, found):
    out.update(layout="result", title=f'{_short(race["name"])} · Result', items=_rows(found["result"]),
               colour="" if race["start"] == race["end"] else _jersey(race))


def _current(out, race, found, today):
    """A race that's on today."""
    if found["result"]:
        _result(out, race, found)
        return
    todays = next((s for s in found["stages"] if s["date"] == today and not s["rest"]), None)
    coming = todays or next((s for s in found["stages"] if s["date"] > today and not s["rest"]), None)
    if not coming:  # a one-day race, or no stage table yet
        _next(out, race, found, today)
        out["title"] = "Race day" if race["start"] == race["end"] else "On now"
        if race["start"] != race["end"]:
            out["race"]["when"] = f'Day {(today - race["start"]).days + 1}'
        out["items"], out["upcoming"] = out["upcoming"], []
        return
    out.update(layout="race", title=_short(race["name"]), colour=_jersey(race), items=_rows(found["standings"]),
               stage=_stage(coming, found["stages"], today), rest=not todays)
    done, after = found["done"], found["after"]
    if out["items"]:
        out["items_title"] = "Overall after " + ("prologue" if after["n"] == "P" else f'stage {after["n"]}')
    if done and done is not coming:
        what = "Prologue" if done["n"] == "P" else f'Stage {done["n"]}'
        out["last"] = f'{what}: {_surname(done["winner"]["name"])}'


def cycling_led(found, settings):
    """The leader's jersey colour while a stage race is on (or its result
    shows), otherwise off."""
    return found.get("colour") or "off" if settings["cycling"]["led"] == "jersey" else "off"
