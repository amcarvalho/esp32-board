"""Road cycling: the calendar, a stage day, rest days, results and overlaps,
from pages written the way Wikipedia's are."""
import os
import sys
from datetime import datetime
from unittest import mock

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import requests
from esp32board import clock, cycling, settings
from test_settings import AUTH, BOARD, PAGE, _form, client, fresh  # noqa: F401

CALENDAR = """
{| class="wikitable plainrowheaders"
|+ Races in the 2026 UCI World Tour
! scope="col" | Race
! scope="col" | Date
! scope="col" | Winner
! scope="col" | Second
! scope="col" | Third
|-
! scope="row" |{{flagicon|BEL}} [[2026 Tour of Flanders (men's race)|Tour of Flanders]]
|5 April<ref>{{cite web|title=x|date=1 May 2025}}</ref>
|%s
|-
! scope="row" |{{Flagicon|FRA}} [[2026 Tour de France|Tour de France]]
|4–8 July
|
|
|
|-
! scope="row" |{{flagicon|CAN}} [[2026 Grand Prix Cycliste de Québec|Grand Prix Cycliste de Québec]]
|7 July
|
|
|
|-
! scope="row" |{{flagicon|SUI}} [[2026 Tour de Romandie|Tour de Romandie]]
|30 September – 2 October
|
|
|
|}
"""
FLANDERS_PODIUM = ("{{flagathlete|[[Tadej Pogačar]]|SLO}}\n|{{flagathlete|[[Mathieu van der Poel]]|NED}}\n"
                   "|{{flagathlete|[[Daniel Martínez (cyclist)|Daniel Martínez]]|COL}}")
FLANDERS = """{{Infobox cycling race report
| name = 2026 Tour of Flanders
| distance = 278.2
| first = [[Tadej Pogačar]]
| first_nat = SLO
}}
It started in [[Antwerp]] and finished in [[Oudenaarde]].
{{cyclingresult start|title=Result}}
{{cyclingresult|1|[[Tadej Pogačar]]|SLO|{{UCI team code|UAD men|2026}}|6h 20' 07"}}
{{cyclingresult|2|[[Mathieu van der Poel]]|NED|{{UCI team code|APT|2026}}|+ 0"}}
{{cyclingresult|3|[[Remco Evenepoel]]|BEL|{{UCI team code|RBH|2026}}|+ 1' 11"}}
{{cyclingresult end}}
"""


def tour(done=2):
    """A five-day Tour (rest day on the 7th), raced up to stage `done`."""
    won = ["{{flagicon|NED}} {{UCI team code|TVL men|2026}}", "{{Flag athlete|[[Isaac del Toro]]|MEX}}",
           "{{Flagathlete|[[Olav Kooij]]|NED}}", "{{Flagathlete|[[Mathieu van der Poel]]|NED}}"]
    won = [w if i < done else "" for i, w in enumerate(won)]
    leaders = "".join(f"""|-
! scope="row" | {i + 1}
| x
| style="background:yellow;" | [[Jonas Vingegaard]]
""" for i in range(done))
    return """{{Infobox cycling race report
| name = 2026 Tour de France
| date = 4–8 July 2026
| first = [[Jonas Vingegaard]]
| first_nat = DEN
| second = [[Tadej Pogačar]]
| second_nat = SLO
| third = [[Isaac del Toro]]
| third_nat = MEX
}}
== Route and stages ==
{| class="wikitable"
! scope="col" |Stage
! scope="col" |Date
! scope="col" |Course
! scope="col" |Distance
! colspan="2" scope="col" |Type
! scope="col" | Winner
|-
! scope="row" |[[2026 Tour de France, Stage 1 to Stage 11#Stage 1|1]]
| style="text-align:center;" | 4 July
| [[Barcelona]] (Spain)
| {{convert|19.6|km|abbr=on}}
| [[File:Team Time Trial Stage.svg|20px|alt=|link=]]
| [[Team time trial]]
| """ + won[0] + """
|-
! scope="row" |[[2026 Tour de France, Stage 1 to Stage 11#Stage 2|2]]
| 5 July
| [[Tarragona]] (Spain) to <s>[[Lyon]]</s> [[Les Angles, Pyrénées-Orientales|Les Angles]]
| <s>{{convert|300|km|abbr=on}}</s> {{convert|168.5|km|abbr=on}}
| [[File:Hillystage.svg|link=|alt=|20x20px]]
| Hilly stage
| """ + won[1] + """
|-
! scope="row" |[[2026 Tour de France, Stage 1 to Stage 11#Stage 3|3]]
| 6 July
| [[Pau, Pyrénées-Atlantiques|Pau]] to [[Gavarnie-Gèdre]]
| {{convert|186.2|km|abbr=on}}
| [[File:Mountainstage.svg|link=|alt=|20x20px]]
| Mountain stage
| """ + won[2] + """
|-
! scope="row" |
| 7 July
| [[Cantal]]
| colspan="5" |Rest day
|-
! scope="row" |[[2026 Tour de France, Stage 1 to Stage 11#Stage 4|4]]
| 8 July
| [[Paris]] to Paris
| {{convert|100|km|abbr=on}}
| [[File:Plainstage.svg|link=|alt=|20x20px]]
| Flat stage
| """ + won[3] + """
|}
== Classification leadership ==
{| class="wikitable"
! Stage
! Winner
! [[General classification in the Tour de France|General classification]]<br />{{cjersey|yellow}}
""" + leaders + "|}\n"


SUBPAGE = """
{{cyclingresult start|title=General classification after Stage 1<ref name="a" />}}
{{cyclingresult|1|[[Filippo Ganna]]|ITA|{{UCI team code|IGD|2026}}|21' 47"}}
{{cyclingresult end}}
{{cyclingresult start|title=General classification after Stage 2<ref name="a" />}}
{{cyclingresult|1|[[Jonas Vingegaard]]|DEN|{{UCI team code|TVL men|2026}}|3h 45' 07"|{{cjersey|yellow}}}}
{{cyclingresult|2|[[Tadej Pogačar]]|SLO|{{UCI team code|UAD men|2026}}|+ 12"}}
{{cyclingresult|3|[[Søren Wærenskjold]]|NOR|{{UCI team code|UXM men|2026}}|+ 1h 02' 03"}}
{{cyclingresult end}}
"""
WORLDS = """{{Infobox cycling championship
| venue = [[Montreal]], [[Canada]]
| date = 20–27 September 2026
}}
=== Individual time trials ===
{| class="wikitable"
|-
! Date
!colspan=2| Timings
! Event
! Distance
|-
|rowspan=2| 20 September
| 10:00
| 12:00
| [[x|Elite women]]
| {{convert|39|km|abbr=on}}
|-
| 13:00
| 16:00
| [[x|Elite men]]
| {{convert|39.2|km|abbr=on}}
|}
=== Road races ===
{| class="wikitable"
|-
! Date
!colspan=2| Timings
! Event
! Distance
|-
| 27 September
| 09:00
| 15:40
| [[2026 UCI Road World Championships – Men's road race|Elite men]]
| {{convert|273.4|km|abbr=on}}
|}
== Medal summary ==
{| {{MedalistTable|type=Event|columns=2}}
|-
|{{nowrap|[[x|Men's road race]]<br>{{DetailsLink|y}}
| {{flag medalist|[[Brandon McNulty]]|USA}}
| 6h 17'04"
| {{flag medalist|[[Michael Matthews (cyclist)|Michael Matthews]]|AUS}}
| +13"
| {{flag medalist|[[Mathieu van der Poel]]|NED}}
| +13"
|}
"""


class FakeWiki:
    def __init__(self, pages=None, fail=False):
        self.pages = pages or {}
        self.fail, self.calls = fail, []

    def __call__(self, url, params=None, headers=None, timeout=None):
        assert url == cycling.WIKI
        self.calls.append(params["title"])
        if self.fail:
            raise requests.ConnectionError("down")
        text = self.pages.get(params["title"])
        resp = mock.Mock(status_code=200 if text is not None else 404, text=text or "")
        resp.raise_for_status.return_value = None
        return resp


def pages(done=2, flanders=True, **more):
    return {"2026 UCI World Tour": CALENDAR % (FLANDERS_PODIUM if flanders else "\n|\n|"), "2026 Tour de France": tour(done),
            "2026 Tour of Flanders (men's race)": FLANDERS, "2026 Tour de France, Stage 1 to Stage 11": SUBPAGE,
            "2026 UCI Road World Championships": WORLDS, **more}


def at(month, day, wiki=None, hour=12, year=2026):
    cycling._CACHE.clear()
    now = datetime(year, month, day, hour, tzinfo=clock.LOCAL_TZ)
    with mock.patch.object(requests, "get", wiki or FakeWiki(pages())):
        return cycling.get_cycling(settings.normalize({}), now)


@pytest.fixture(autouse=True)
def clean():
    cycling._CACHE.clear()
    yield
    cycling._CACHE.clear()


def test_the_next_race_with_a_countdown_and_the_ones_after():
    found = at(4, 3)
    assert found["layout"] == "next" and found["title"] == "WorldTour 2026"
    assert found["race"] == {"name": "Tour of Flanders", "type": "Monument", "when": "in 2 days", "dates": "Sun 5 Apr",
                             "info": "278 km, Antwerp to Oudenaarde"}
    assert [(i["name"], i["dates"], i["big"]) for i in found["items"]] == [
        ("Tour de France", "4-8 Jul", True), ("GP de Quebec", "Tue 7 Jul", False),
        ("Worlds time trial", "Sun 20 Sep", True), ("Worlds road race", "Sun 27 Sep", True)]
    assert at(4, 4)["race"]["when"] == "Tomorrow"
    tour_next = at(7, 3)["race"]
    assert tour_next["type"] == "Grand Tour" and tour_next["info"] == "4 stages"


def test_a_one_day_race_and_its_result_for_two_days():
    no_result = pages(flanders=False, **{"2026 Tour of Flanders (men's race)": FLANDERS.split("It started")[0].replace(
        "[[Tadej Pogačar]]", "").replace("SLO", "")})
    found = at(4, 5, FakeWiki(no_result))
    assert found["layout"] == "next" and found["title"] == "Race day" and found["race"]["when"] == "Today"
    assert found["items"][0]["name"] == "Tour de France"
    for day in (5, 6, 7):
        found = at(4, day, hour=18)
        assert found["layout"] == "result" and found["title"] == "Tour of Flanders · Result"
        assert [(r["pos"], r["name"], r["country"], r["gap"]) for r in found["items"]] == [
            (1, "Pogacar", "SLO", "6h 20m"), (2, "van der Poel", "NED", "s.t."), (3, "Evenepoel", "BEL", "+1:11")]
        assert found["colour"] == "" and found["upcoming"][0]["name"] == "Tour de France"
    assert at(4, 8)["layout"] == "next"


def test_a_stage_day_with_the_overall_standings():
    found = at(7, 6)
    assert found["layout"] == "race" and found["title"] == "Tour de France" and found["rest"] is False
    assert found["stage"] == {"title": "Stage 3", "of": "4", "when": "Today", "from": "Pau", "to": "Gavarnie-Gedre",
                              "km": "186", "kind": "mountain", "label": "Mountains", "winner": ""}
    assert found["last"] == "Stage 2: del Toro"
    # From the stage page its table links to; names in the board's ASCII fonts.
    assert [(r["name"], r["gap"]) for r in found["items"]] == [("Vingegaard", "3h 45m"), ("Pogacar", "+0:12"),
                                                               ("Waerenskjold", "+1:02:03")]
    s = settings.normalize({})
    assert found["colour"] == "#FFD500" == cycling.cycling_led(found, s)
    s["cycling"]["led"] = "off"
    assert cycling.cycling_led(found, s) == "off"


def test_todays_winner_once_it_is_in():
    found = at(7, 6, FakeWiki(pages(done=3)), hour=18)
    assert found["stage"]["winner"] == "Kooij" and "last" not in found
    # Today's standings aren't in yet: the last ones, saying so.
    assert len(found["items"]) == 3 and found["items_title"] == "Overall after stage 2"
    new = SUBPAGE + SUBPAGE.split("{{cyclingresult end}}")[1].replace("Stage 2", "Stage 3") + "{{cyclingresult end}}"
    found = at(7, 6, FakeWiki(pages(done=3, **{"2026 Tour de France, Stage 1 to Stage 11": new})), hour=18)
    assert found["items_title"] == "Overall after stage 3" and len(found["items"]) == 3
    none = at(7, 6, FakeWiki(pages(done=3, **{"2026 Tour de France, Stage 1 to Stage 11": ""})), hour=18)
    assert none["items"] == [{"pos": 1, "name": "Vingegaard", "country": "", "gap": ""}]   # none at all: the leader
    assert none["items_title"] == "Overall after stage 3"


def test_first_day_team_time_trial_and_struck_out_text():
    found = at(7, 4, FakeWiki(pages(done=0)))
    assert found["stage"]["from"] == "Barcelona" and found["stage"]["to"] == "" and found["stage"]["kind"] == "ttt"
    assert found["items"] == [] and "last" not in found and found["upcoming"][0]["name"] == "GP de Quebec"
    assert at(7, 4, FakeWiki(pages(done=1)))["stage"]["winner"] == "Visma"  # a team, by its code
    second = at(7, 5, FakeWiki(pages(done=1)))["stage"]
    assert (second["from"], second["to"], second["km"], second["kind"]) == ("Tarragona", "Les Angles", "168", "hilly")


def test_rest_day_and_another_race_on_at_the_same_time():
    found = at(7, 7, FakeWiki(pages(done=3)))
    assert found["layout"] == "race" and found["rest"] is True and found["stage"]["when"] == "Tomorrow"
    assert found["last"] == "Stage 3: Kooij"
    assert found["also"] == "Also on: GP de Quebec"     # the Grand Tour comes first


def test_infobox_leaders_are_not_the_result_until_the_last_stage():
    assert at(7, 8, FakeWiki(pages(done=3)))["layout"] == "race"
    found = at(7, 8, FakeWiki(pages(done=4)), hour=20)
    assert found["layout"] == "result" and [r["name"] for r in found["items"]] == ["Vingegaard", "Pogacar", "del Toro"]
    assert found["colour"] == "#FFD500"
    # Won, but no final standings or podium yet: the race, not stage 2's standings as the result.
    bare = tour(4)
    for rider in ("Jonas Vingegaard", "Tadej Pogačar", "Isaac del Toro"):
        bare = bare.replace(f"= [[{rider}]]", "=", 1)
    found = at(7, 8, FakeWiki(pages(**{"2026 Tour de France": bare})), hour=18)
    assert found["layout"] == "race" and found["items_title"] == "Overall after stage 2"
    assert found["stage"]["winner"] == "van der Poel"


def test_worlds_time_trial_and_road_race():
    found = at(9, 26)
    assert found["race"]["name"] == "Worlds road race" and found["race"]["info"] == "273 km"
    found = at(9, 27, hour=23)
    assert found["layout"] == "result" and [(r["name"], r["gap"]) for r in found["items"]] == [
        ("McNulty", "6h 17m"), ("Matthews", "+0:13"), ("van der Poel", "+0:13")]
    cycling._CACHE.clear()
    with mock.patch.object(requests, "get", FakeWiki()):    # 2027: no page yet, only the event's dates
        [w] = cycling.worlds(2027)
        assert cycling.worlds(2028) == []
    assert cycling._span(w) == "24 Aug - 5 Sep"


def test_dates_across_months():
    races = {}
    with mock.patch.object(requests, "get", FakeWiki(pages())):
        races = {r["name"]: r for r in cycling.calendar(2026)}
    assert cycling._span(races["Tour de Romandie"]) == "30 Sep - 2 Oct"


def test_after_the_season_next_years_first_race_or_a_note():
    assert at(11, 1)["note"] == "2027 calendar not out yet"
    nxt = CALENDAR.replace("2026", "2027") % "\n|\n|"
    found = at(11, 1, FakeWiki(pages(**{"2027 UCI World Tour": nxt})))
    assert found["title"] == "WorldTour 2027" and found["race"]["when"] == "in 155 days"


def test_wikipedia_down_keeps_the_last_copy_and_waits_before_retrying():
    down = FakeWiki(fail=True)
    assert at(4, 3, down)["note"] == "Couldn't get the race calendar just now"
    with mock.patch.object(requests, "get", down):
        n = len(down.calls)
        cycling.get_cycling(settings.normalize({}), datetime(2026, 4, 3, 12, tzinfo=clock.LOCAL_TZ))
        assert len(down.calls) == n
    cycling._CACHE.clear()
    up = FakeWiki(pages())
    now = datetime(2026, 4, 3, 12, tzinfo=clock.LOCAL_TZ)
    with mock.patch.object(requests, "get", up):
        cycling.get_cycling(settings.normalize({}), now)
        n = len(up.calls)
        cycling.get_cycling(settings.normalize({}), now)
        assert len(up.calls) == n                           # all from the cache
    for hit in cycling._CACHE.values():
        hit["timestamp"] -= cycling.CALENDAR_TTL + 1
    with mock.patch.object(requests, "get", down):
        assert cycling.get_cycling(settings.normalize({}), now)["race"]["name"] == "Tour of Flanders"


def test_broken_pages_do_not_break_the_screen():
    for bad in ("", "{{Infobox cycling", "{|\n! Stage\n! Date\n! Distance\n|-\n| 1\n|}", "{|\n|}", tour().replace("|}", "")):
        found = at(7, 6, FakeWiki(pages(**{"2026 Tour de France": bad})))
        assert found["layout"] == "next" and found["title"] == "On now" and found["race"]["when"] == "Day 3"


def test_on_the_board_and_the_settings_page(client):
    s = settings.load_settings(BOARD)
    s["mode"] = "cycling"
    s["general"]["screen"] = "always"
    settings.save_settings(BOARD, s)
    with mock.patch.object(clock, "local_now", return_value=datetime(2026, 7, 6, 12, tzinfo=clock.LOCAL_TZ)), \
            mock.patch.object(requests, "get", FakeWiki(pages())):
        body = client.get("/api/board/display", headers=AUTH).get_json()
    assert body["mode"] == "cycling" and body["layout"] == "race" and body["led"] == "#FFD500" and body["theme"] == "dark"
    with mock.patch("esp32board.app.photo.immich_ready", return_value=False):
        client.post(PAGE, data=_form(mode="cycling", cycling_led="off"))
    assert settings.load_settings(BOARD)["cycling"]["led"] == "off"


def test_it_sits_between_football_and_f1():
    order = list(settings.MODES)
    assert order.index("cycling") == order.index("football") + 1 == order.index("f1") - 1
