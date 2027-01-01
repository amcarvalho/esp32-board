# Developing esp32-board

This covers how the project fits together, how to run and test it, how it
ships, and how to add a display. For what it does and how to set it up as a
user, see the [README](../README.md).

## How it fits together

```mermaid
flowchart LR
    subgraph home[Home network]
        board[ESP32 board<br/>board/board.ino]
        browser[Browser<br/>settings page]
        server[Flask server<br/>main.py in Docker]
    end
    tfl[TfL API]
    rail[National Rail<br/>Rail Data Marketplace]
    meteo[Open-Meteo]
    immich[Immich]

    board -- "GET /api/board/display every 15s<br/>POST /api/board/mode/next, hold, preview" --> server
    browser -- "sign in, /pair, /b/&lt;id&gt;" --> server
    server --> tfl
    server --> rail
    server --> meteo
    server --> immich
```

The **server does the thinking, the board just draws.** Every 15 seconds
the board asks `GET /api/board/display` what to show. The reply names the display,
carries ready-to-draw items, and says what colour the LED should be and
whether the screen should be on. All settings live on the server, so
changing anything on the settings page never needs a reflash.

## Repository layout

| Path | What it is |
|---|---|
| `main.py` | Entry point (what Docker runs); the code is in `esp32board/` |
| `esp32board/app.py` | The Flask app: owners' site and board API routes |
| `esp32board/db.py` | SQLite storage: boards, users, members, sign-in tokens, sessions |
| `esp32board/boards.py` · `accounts.py` | Board registration, auth and pairing; people, sign-in links and sessions |
| `esp32board/secretbox.py` | Encrypting stored secrets (Immich API keys) |
| `esp32board/mailer.py` | Emailing sign-in links and offline alerts (Resend) |
| `esp32board/limits.py` | In-memory rate limits for the public endpoints (sign-in, pairing, registering) |
| `esp32board/health.py` | Board health (`X-Board-Health`) and the offline-alert thread (started by `main.py`) |
| `esp32board/settings.py` | Displays (`MODES`), lines, `DEFAULT_SETTINGS`, loading/saving and migrations |
| `esp32board/forms.py` | Parsing and validating the settings form: one function per part of the page (`_PARTS`) |
| `esp32board/schedule.py` · `clock.py` | Screen schedule; UK time (`clock.local_now()`) |
| `esp32board/presence.py` | Phone nearby: what the board hears over Bluetooth, combined with the schedule; pairing and forgetting phones |
| `esp32board/tfl.py` · `bus.py` · `tube.py` | TfL client and cache; bus and tube displays |
| `esp32board/bins.py` | Bin day: next collections |
| `esp32board/moments.py` | Moments: displays taking over the screen (set times, match day, kick-off, event days), BOOT dismissing them, the order when they overlap |
| `esp32board/countdown.py` | Countdown: days until the events entered on the settings page |
| `esp32board/football.py` | Football: team search, next match / live score / result from ESPN's public API |
| `esp32board/clockface.py` | The clock's faces: the words face's line for the time of day and sunrise/sunset; the weather face's today |
| `esp32board/cycling.py` | Road cycling from Wikipedia's wikitext: the WorldTour calendar and the Worlds, stages, overall standings, results |
| `esp32board/f1.py` | Formula 1 from Jolpica: the next weekend's sessions and countdown, the last result, standings; the race-start moment's calendar; the live running order from ESPN |
| `esp32board/air.py` | Pollen (mode `air`): today's pollen from Open-Meteo, and the UK DAQI for the first firmware with this display |
| `esp32board/sky.py` | Sky tonight: darkness, the cloud verdict, the Moon and targets in view (PyEphem, built-in catalogue) |
| `esp32board/garmin.py` | Running: the owner's Garmin runs, as distance, moving time, average pace and count this week, month and year |
| `esp32board/invest.py` | Investments: a Trading 212 account's value, return, today's change and biggest holdings |
| `esp32board/iss.py` | ISS passes: visible passes from CelesTrak's orbit (PyEphem), cloud for each, the pass moment |
| `esp32board/game.py` | Games (not a display): the list (`GAMES`), switching to them and back (triple-click, in memory), the next game, the reply, and the board's best scores |
| `esp32board/riddle.py` | Riddle of the day: the built-in riddles (300+), one a day, BOOT-hold reveals and skips, no repeats per board |
| `esp32board/history.py` | This day in history: Wikipedia's "On this day" events, one every few minutes |
| `esp32board/headlines.py` | Headlines: BBC News RSS feeds per section, one headline every few minutes, BOOT skips |
| `esp32board/worldclock.py` | World clocks: each city's offset from UTC and from UK time, and its sunrise and sunset (no outside calls) |
| `esp32board/exchange.py` | Exchange rate: the ECB's rates via the Frankfurter API, the day's change and the last 30 days |
| `esp32board/flight.py` | Flight: searching AeroDataBox, the flight a board follows (`boards.flight`), what the board draws |
| `esp32board/planes.py` | Flight: finding and following the plane in adsb.lol's live positions when AeroDataBox is behind |
| `esp32board/notes.py` | Notes on the screen: cleaning, storing (`boards.note`), expiry |
| `esp32board/rail.py` | Train display: National Rail departures (LDBWS via the Rail Data Marketplace), platform filter, LED, station search |
| `esp32board/weather.py` · `photo.py` · `preview.py` | Weather, photo (Immich) and screenshots |
| `esp32board/firmware.py` | Firmware releases, which board gets which update; a small command line |
| `templates/` | Pages (Jinja, extending `base.html`): sign-in, boards, pairing, first run (`welcome.html`), a board's settings, admin |
| `static/site.css` | Shared styles (plain CSS, no build step) |
| `static/` | Favicon, touch icon, styles |
| `tests/` | pytest suite for the server (all external APIs are faked) |
| `board/board.ino` | Firmware entry: pins, fonts, colours, shared state, helpers, setup, loop, buttons |
| `board/network.ino` | Check-ins, button actions, offline notice, LED |
| `board/bus.ino` · `tube.ino` · `train.ino` · `weather.ino` · `air.ino` · `sky.ino` · `iss.ino` · `bins.ino` · `countdown.ino` · `football.ino` · `cycling.ino` · `f1.ino` · `invest.ino` · `running.ino` · `flight.ino` · `history.ino` · `headlines.ino` · `worldclock.ino` · `exchange.ino` · `wificode.ino` · `riddle.ino` · `clock.ino` · `photo.ino` · `note.ino` | One display each |
| `board/game.ino` · `game_*.ino` | Games: the picker, what every game shares and the reaction game in game.ino; each other game in its own file (a start, a tick and a press) |
| `board/drawing.ino` | Dark/light palettes (`applyTheme()`), backgrounds, bottom row, small canvases, screenshot upload |
| `board/provisioning.ino` | First boot: board ID and secret, saved Wi-Fi, setup hotspot with QR code and setup page |
| `board/presence.ino` | Phone nearby: Bluetooth (NimBLE) pairing as an input device, staying connected to paired phones to read their signal, recognising their adverts' private addresses with their IRKs, the check-in report |
| `board/ota.ino` · `ota_key.h` · `build_opt.h` | Updates over Wi-Fi: signed download, probation and rollback; the release public key; `-DUPDATE_SIGN` |
| `board/config.example.h` | Template for `board/config.h`: server addresses, the same for every board (git-ignored) |
| `board.sh` | Build, flash and monitor the board with arduino-cli; `release` builds and signs |
| `Dockerfile`, `requirements.txt` | The server image; dependencies pinned to exact versions |
| `docker-compose.yml`, `update.sh`, `backup.sh`, `.env.example` | Running it on the server: no values in git, settings in `.env` there |
| `requirements-dev.txt` | Adds pytest for tests and local development |
| `.github/workflows/docker-build-and-push.yml` | Tests, then builds and pushes the image to GHCR |
| `.github/workflows/firmware.yml` | On firmware changes in `main`: builds, signs and uploads firmware to the server |

## People, boards and access

- **Boards** register themselves (`POST /api/board/register` with the ID
  and secret they made on first boot). The server stores a SHA-256 of the
  secret; every later board request sends `X-Board-Id` and
  `Authorization: Bearer <secret>` (`boards.authenticate`). The very first
  board to register gets the old single-board `settings.json` (and the
  server's old `IMMICH_URL`/`IMMICH_API_KEY`).
- **Pairing:** a board with no owner gets `"mode": "pair"` with an
  8-character code (15 minutes, renewed) and a `/pair?code=…` address on
  `PUBLIC_BASE_URL`. A signed-in person who opens it becomes the owner.
- **People** sign in with an emailed one-use link (15 minutes) that starts
  a 30-day session cookie (HttpOnly, SameSite=Lax, Secure over HTTPS). No
  passwords. Links are sent through Resend (`mailer.py`) when
  `RESEND_API_KEY` and `EMAIL_FROM` are set, otherwise printed to the log.
  The sign-in page is public, so requests are rate-limited in memory: 3
  per address per 15 minutes, 10 per visitor (`CF-Connecting-IP`) per hour.
- **Access:** `members` holds `owner` or `member` per board. Members can
  change settings; only the owner shares, removes people, hands the board
  to a member (`make_owner`) or removes the board (`release`: no members,
  default settings, back to pairing). People in `ADMIN_EMAILS` also see
  `/admin`: every board, its owner and firmware, and the releases (with
  "use this" to go back).
- **Board reset:** BOOT held 20 s clears the board's Wi-Fi, ID and secret.
  First, if it's online, it calls `POST /api/board/forget`, which deletes
  its record (owner, people, settings); it then registers as a new board.
  A board reset offline leaves its record behind: unowned boards not seen
  for 30 days are deleted whenever a new board registers or the admin
  page opens (`boards.stale_unpaired`). Owned ones stay in the owner's
  list as not seen, for them to remove. Pages for boards you can't open
  answer 404.
- **Admin actions** (`/admin`): **Delete** removes a board's record; a
  board that's still running gets 401, registers again (after 2 s) with
  the same ID and Wi-Fi and shows a pairing screen. **Reset** sets
  `reset_requested`; the next check-in answers `{"reset": true}` and
  deletes the record, and the board erases everything and restarts in
  Wi-Fi setup, so someone has to be there.
- **First run:** pairing redirects the owner to `/b/<id>/welcome`: name,
  display, town (geocoded), screen always on or on the schedule, or "set
  it up like another board". Skipping keeps the defaults.
- **Copying settings:** `/b/<id>/copy` (owner) replaces a board's settings
  (not its name or people) with those of another board the person owns,
  or of one they owned that was reset, deleted or given away: before any
  of those, `boards._keep_for_owner` saves its name and settings in
  `saved_settings` for its owner, kept 90 days. Only your own boards are
  sources, so nobody copies someone else's Immich key.
- **Public endpoints are limited** per visitor (`CF-Connecting-IP`, else
  the connection; `limits.py`): sign-in links (3 per address per 15
  minutes, 10 per visitor per hour), wrong pairing codes (10 per 15
  minutes, then even the right one waits) and new board IDs (10 per hour;
  known boards always get through). Requests are capped at 4 MB; pages
  send `X-Frame-Options: DENY`, `nosniff` and `Referrer-Policy:
  same-origin`.
- **Immich addresses on private networks** (`192.168.x`, `10.x`,
  `localhost`, link-local…; the host is resolved) can only be saved by
  people in `ADMIN_EMAILS`. Anyone can register a board and pair it, so
  otherwise the server would fetch addresses inside its own network for
  strangers (SSRF). A hosted server can't reach customers' home networks
  anyway. Saved addresses aren't re-checked, so existing boards keep
  working.
- **Health and offline alerts:** every board request carries
  `X-Board-Health: rssi=-58;heap=141000;up=3600;reset=power` (reset:
  power, restart, crash, watchdog, brownout, sleep, other). The admin page
  shows it; the owner sees the Wi-Fi signal. A thread checks every minute
  and emails the owner once when a board hasn't checked in for 15 minutes
  (`offline_alerted`, cleared at its next check-in); not in the first 15
  minutes after the server starts, and not if the owner turned it off
  (`general.offline_email`, General tab).
- **Secrets at rest:** Immich API keys are encrypted with Fernet
  (`secretbox`), using `BOARD_SECRET_KEY` or a key file created next to
  the database.

## The board ↔ server contract

### `GET /api/board/display`

```json
{
  "mode": "bus | tube | train | weather | air | sky | iss | bins | countdown | football | cycling | f1 | invest | exchange | running | flight | history | headlines | riddle | clock | worldclock | photo | wifi | pair | note | game",
  "screen": "on | off",
  "wake_minutes": 5,
  "flip": false,
  "items": [ ... ],
  "led": "green | amber | red | blue | off | note | #RRGGBB",
  "theme": "dark | light",
  "title": "London",
  "pair": {"code": "W5Q9-7EVF", "url": "https://…/pair?code=W5Q97EVF", "site": "https://…/pair"},
  "rotate_in": 5,
  "goal": "#E20520",
  "screenshot": true,
  "update": {"version": "1.2.3", "url": "/api/board/firmware/1.2.3.bin", "size": 1486176},
  "phone_rssi": -82,
  "phone_pair": 180,
  "phone_forget": true
}
```

- **Phone nearby** (`presence.py`, `board/presence.ino`). A board with
  Bluetooth on (a phone paired, or pairing) adds to every check-in
  `?phones=2&near=12&seen=12:-61,340:-80`: phones paired, seconds since
  any of them was heard at least as strong as `phone_rssi` (-1 never; the
  strongest readings count, not an average), and when each phone was
  last heard, with its smoothed signal. The server keeps it in memory; with phones paired
  and a report under 2 minutes old, `presence.screen_on()` combines the
  schedule with "near within `presence.away` minutes" (`presence.mode`:
  `and`, `or`, `only`; `off`, no phones or no report: the schedule alone),
  before moments. `phone_rssi` (always sent) is the threshold for
  `presence.close`; `phone_pair` (seconds, once) makes the board advertise
  as an input device named "Desk board XXXX" until a phone pairs, showing the
  steps (and waking the screen); `phone_forget` (once) deletes every bond.
  Phones hide behind resolvable private addresses; the IRK each one hands
  over when pairing (kept in NimBLE's NVS bond store, never sent anywhere)
  recognises them (Core spec Vol 3 Part H 2.2.2, AES via tinycrypt). 
  Adverts alone miss a locked Android, which sends none for up to an hour,
  so the board keeps advertising while a paired phone isn't connected. The
  phone reconnects by itself, even locked (as to any Bluetooth input
  device), and `prFollow()` reads the connection's signal every 2 s,
  slowing it to 400-500 ms after 15 s for the phone's battery. It's a
  remote with one volume key, never pressed: a phone hides its on-screen
  keyboard while a real keyboard is connected. Outside the pairing window
  bonding is off and anyone not paired is dropped after 10 s. Bluetooth takes ~100 KB of RAM, so it starts
  only when the bond store has something in it, or to pair. With it on,
  ~45 KB is left, too little for HTTPS: a request to an https:// address
  (the public server) or an update pauses Bluetooth, and it restarts a
  second after, keeping what it had heard (a pairing in progress carries
  on, and phones reconnect in seconds). It listens with NimBLE's `ble_gap_disc()` directly, as the library
  scan's list of every device heard fragmented the memory.

- `flip` (always sent): the picture turned 180°. The board turns it in the
  display's controller (`setFlip()`, `tft->setRotation`), keeps it in
  flash for start-up messages, and leaves it alone when the field is
  missing (the pairing screen). Screenshots stay upright.
- `goal` (football display, a match live or just finished): a goal since
  the board's last check-in, by either side; the LEDs flash that colour
  (the scoring club's, white for near-black ones) for 10 s, then go back
  to `led`. `football.goal` keeps each board's last score per match in
  memory; a match not seen for 2 minutes only records the score.
- `rotate_in` (auto-rotate on, nothing else showing): seconds until the
  next display is due; the board checks in just after, instead of waiting
  15 s. `rotation.py` works the display out from the time since rotation
  started (from `mode`, when the screen came on or BOOT moved it); the
  steps aren't saved. Notes and moments come first (no `rotate_in` then).
- `screen` is the schedule. When it's `off`, the reply has no `items` or
  `led`, and the server makes no outside calls, unless the board asks
  `?wake=1` because its button woke it. Pairing ignores the schedule.
- `items` depends on `mode`: bus rows (`route`, `destination`,
  `due_in_minutes`), tube lines (`line`, `colour`, `headline`, `severity`,
  `reason`; one item means the 1-line layout), trains (`time`, `dest`,
  `plat`, `status` such as "On time", "Exp 08:15", "Delayed" or
  "Cancelled", `state`: `ok | late | cancelled`, and `calling` on the
  first train of the platform layout), weather days (`label`,
  `day`, `icon`, `high`, `low`, `rain_chance`, `wind`, `parts`, `wear`,
  `focus`), or one photo (`id`, `url`, `taken`, `ago`, `width`, `height`).
- `theme` is the display's screen colours (`settings[<mode>].theme`);
  notes follow the display showing, photo is always dark. Firmware that
  doesn't get one uses each display's usual look.
- Bin day (`mode: "bins"`) sends `items` (`name`, `colour` and `led` as
  `#RRGGBB`), `title` ("Tomorrow", "Wednesday", "Wed 9 Dec"), `date`,
  `next` ("Then General waste · Wed 9 Dec") and `note` when no bins are
  set.
- **Moments** (`moments.py`) change `mode` (shown, never saved as the
  display showing) and can set `screen: "on"`; the board needs nothing
  special. Each check-in calls `moments.check_in()`, which keeps per board
  in memory whether the screen was on, when it came on, and the moments
  dismissed since (cleared when it comes on). The order: newest first, a
  moment already on when the screen came on counting from then, all-day ones
  first among equals. BOOT (`/api/board/mode/next`) on a moment dismisses
  every moment for that display and returns the next one's display, or the
  display showing (or rotates on, when that is the dismissed display).
  Choosing a display with a screen-on moment during it keeps the screen on.
  While the screen is off, kick-off times come from fixtures refreshed at
  most every 12 hours (`football.OFF_TTL`), the one outside call made then. Notes still come first. The old Bin day reminder
  (`bins.windows`) is migrated into `moments.times` on load.
- Countdown (`mode: "countdown"`) sends up to 3 `items`, soonest first
  (`name`, `days`, `when`: "Today" | "Tomorrow" | "23 days", `date`: "Fri
  25 Dec", with the year when it's next year), and `note` when there are
  none. Yearly events (29 February: the 28th in other years) come round;
  one-off events drop off after their day. `led` is `#FFB000` on the day of
  the first one (`countdown.led: "today"`).
- Football (`mode: "football"`) sends `layout` ("one" | "two"), `note`
  (no teams or no matches) and `items`, one match per team: `status`
  ("next" | "live" | "result"), `comp`, `home` / `away` (`name`, `abbr`,
  `colour` `#RRGGBB`, `score`), `side` (the favourite's), `day`, `time`,
  `clock` ("67'", "HT", "FT"; live and result), `outcome` ("win" | "draw" |
  "lose") and `last` ("Last: Brentford 1-1 Arsenal"; next only). Each
  side also has `logo`, a path to its club logo as raw RGB565
  (`/api/board/football/logo/<id>.rgb565?size=&theme=`, a board endpoint),
  `logo_size` pixels square (64 for one match, 40 for two) on the screen's
  background; the board falls back to the colour badge without one. When a team
  is playing (from 5 minutes before kick-off to 4 hours after), only the
  matches on are sent. Data is ESPN's unofficial site API (no key), cached:
  team lists a day, fixtures 30 min, results 15 min, a live match 30 s,
  logos a week. Holding BOOT (`/api/board/hold?mode=football`) steps
  through each match's stats (only with `&stats=1`, which firmware from
  1.0.118 sends, and only while a team is playing or just finished; the
  match on top first, `page` "1/2" when both teams are playing), the
  favourite teams' leagues (`football.table_leagues`, once each) and back.
  On the stats the reply has `layout: "stats"`, `items: []`, `title` (the
  competition) and `stats` (`home` / `away`: `abbr`, `name`, `colour`,
  `score`; `clock`, `status` live | result; `rows`: `[label, home text,
  away text, home value, away value]` for possession, shots, on target,
  corners, fouls, yellow cards and red cards (only if any); `goals`:
  `home` / `away` lists like "Saka 12'" or "Romero 27' (og)", an own goal
  under the side it counts for), or `note` when ESPN has no stats yet;
  from the same cached match summary as the live score, so no extra calls.
  It goes back to the matches when the match drops off. While on a table the reply has `layout: "table"`,
  `items: []`, `title` (the league), `page` ("1/2") and `table` (`rows`:
  seven around the team, each `rank`, `id`, `abbr`, `name` (ASCII),
  `played`, `gd`, `points`, `zone` colour or ""; `team` id, `colour`,
  `size`; `all`: the whole table (20 rows around the team at most) as
  `[id, rank, name, played, points, zone]`, which firmware from 1.0.102
  draws in two columns; `rows` stays for 1.0.101), or `note`. ESPN's standings (`/apis/v2/.../standings`), cached
  30 min. The view is in memory (`football._VIEW`) and goes back to the
  matches when the screen goes off or another display shows. Old firmware
  never sends the hold, so never gets a table.
- Cycling (`mode: "cycling"`): `layout`, `title`, and:
  "next": `race` (`name`, `type`, `when` "in 40 days", `dates`, `info`),
  items the four races after it (`name`, `dates`, `big`); "race" (a stage
  race on today): `stage` (`title`, `of`, `when`, `from`, `to`, `km`,
  `kind` flat | hilly | mountain | itt | ttt, `label`, `winner`; on a
  rest day tomorrow's, with `rest` true), `last` ("Stage 5: Kooij"),
  items the overall top five (`pos`, `name`, `country`, `gap`)
  under `items_title` ("Overall after stage 5": the last standings in,
  which can be a stage behind the winner), empty before the first ones; "result" (the day of a race and two
  after): items the top five. Also `upcoming` (as the items of "next"),
  `also` (another race on or just won), `colour` (the leader's jersey, a
  stage race only: the LED too) or `note`. Text is ASCII. Data:
  Wikipedia's wikitext (`index.php?action=raw`, keyless): "<year> UCI
  World Tour" (the calendar and podiums), each race's page (infobox,
  stage table, `{{cyclingresult}}` boxes; a Grand Tour's standings are on
  the stage page its table links to) and "<year> UCI Road World
  Championships" (`cycling.WORLDS` has the dates until that page
  exists). Cached 6 h, or 15 min for a race that's on or just finished; a
  failed call waits a minute. During a race the infobox can hold the
  leaders so far, so it only counts as the result once the last stage has
  a winner. Overlaps: Grand Tour, then Monument or Worlds, then the rest.
- Formula 1 (`mode: "f1"`): `layout` "weekend" (items: `day`, `label`,
  `time`, `state` done | next | live | later; `next`: `{label, when}`) or
  "result" (items: `pos`, `code`, `team`, `colour`, `gap`), `title`,
  `standings` (`pos`, `code`, `points`, `colour`), `standings_title`,
  `note`; LED green while a session is on. Jolpica (keyless), calendar
  cached 12 h, results and standings 30 min; a result shows for 2 days
  after a race, once Jolpica has that round. From 5 minutes before a race
  start to 4 hours after, also `live` (`title` "Abu Dhabi GP · Lap 31" or
  "· Finished", `state` live | finished, `lap`, `rows`: up to 20 of `pos`,
  `code`, `name` (ASCII), `colour`) from ESPN's scoreboard (no key,
  cached 30 s; codes and team colours by surname from Jolpica's driver
  standings), until Jolpica has the official result. Firmware from
  1.0.103 draws it in place of the rest (two columns); older firmware
  ignores it. Off-season (2 days after the last race, `f1._off_season`):
  next season's calendar (`<year+1>.json`, cached 12 h) if it's out (its
  round 1 weekend, title "2027 · Round 1 · …"), else `title` "2026 ·
  Season over", no items, `note` "2027 calendar not out yet" and
  `champion` (`season`, `name`, `surname`, `team`, `colour`, `points`,
  `teams`: `name`, `colour`, `points`), drawn by firmware from 1.0.111
  (older firmware shows the note). Standings are then the finished
  season's ("2026 Drivers"). In January before the new calendar is out,
  `current.json` is empty, so last year's is used.
- Pollen (`mode: "air"`, named Air quality at first): `items` empty;
  `title` (the weather place), `pollen` (Grass, Trees, Weeds: `name`,
  `level` 0-4, `word`; null where it isn't forecast), `level` (the day's
  highest), `headline` ("High grass pollen", "No pollen today"); or just
  `note` without data. LED green (none or low), amber (moderate), red
  (high). Also `aqi`, `hours`, `start` and `peak` (the UK DAQI, worked out
  from the pollutants with DEFRA's bands), which only the first firmware
  with this display draws. Open-Meteo's air-quality API (keyless), cached
  30 min.
- Sky tonight (`mode: "sky"`): items are up to 5 targets, brightest first
  (the board shows only `name`, with a dot in its `kind`'s colour) (`name`, `kind`
  moon | planet | galaxy | cluster | globular | nebula | planetary |
  double, `best` time, `alt` and `dir` then, `from`, `to`); `place`,
  `night` (`from`, `to`, `dark` astronomical | nautical), `verdict`,
  `status` clear | partly | cloudy | unknown, `hours` (`h`, `cloud` %,
  `clear`), `details`, `moon` (`illumination`, `waxing`, `text`), `note`
  (bright Moon, no full darkness), `empty` (nothing in view), `red` (night
  vision) and `brightness` (the backlight, as for the clock). Darkness and
  positions come from PyEphem (`ephem`, pinned) on the server; targets are
  the Moon, planets and `sky.CATALOGUE`, sampled every 15 minutes and kept
  while above `min_alt` in a ticked direction (45° each) or above 60° with
  overhead ticked; cached 10 min. Clouds: Open-Meteo's hourly forecast,
  cached 30 min. LED green for 2+ clear hours, amber for 1, red otherwise.
- ISS passes (`mode: "iss"`): items are up to 4 visible passes, the next
  first (`day` Today | Tonight | Tomorrow | Mon.., `date` "Wed 9 Dec"
  (the next pass shows `day` while it's a word, else `date`), `time`, `end`, `from`,
  `to` (compass), `alt` (°), `mag` ("-3.4" or ""), `cloud` (% at the peak's
  hour, or null), `clear` (below Sky tonight's `clear_below`, or null));
  `next` (`in` "In 12 min" | "Now", `status` now | soon | later), `place`,
  `red` (Sky tonight's night vision) or `note`. Passes: the station sunlit,
  the Sun 6°+ down, at least `iss.min_alt`; brightness from range and
  phase. Orbit: CelesTrak's TLE, cached 12 h; passes cached 10 min. The
  `iss_pass` moment (off by default) turns the screen on from 5 minutes
  before a clear pass to its end; `iss_night` allows 00:00-06:00. LED amber
  before (15 min), green during.
- Investments (`mode: "invest"`): `title` ("Trading 212", "Trading 212
  demo"), `value` (holdings + cash), `return` / `return_pct` / `up`
  (unrealised), `today` / `today_pct` / `today_up` (null when flat) /
  `today_label` ("Today" | "Since 09:05"), `cash`, `hidden`, `count`,
  items (the 4 biggest holdings: `name`, `value`, `weight`, `return_pct`,
  `up`) or `note`. Amounts are formatted on the server ("£1,234.56",
  "EUR 10.00": the fonts have no €) and "" when `invest.hide` is ticked.
  From Trading 212's public API (`/equity/account/summary`,
  `/equity/positions`, HTTP Basic with the key and secret, or an older
  key on its own as the `Authorization` header), cached 60 s
  per board, a rejected key for 5 min. "Today" is the change in realised +
  unrealised profit since the day's first look (`invest._BASE`, in
  memory). The key and secret are secretbox-encrypted, set only by the
  owner, cleared on Make owner and Remove, and stripped from saved and
  copied settings (`boards.without_invest_key`). LED green up today, red
  down.
- Running (`mode: "running"`): `title` ("Garmin Connect"), `unit` ("km"),
  items (this week from Monday, this month, this year: `label`,
  `distance` ("12.4", "523", "1,204"), `time` (moving time: "42m",
  "1h 05m", "123h"), `pace` (total time over total distance: "5:14 /km",
  "-" with no distance), `runs` (a number)), or `note` (no key, or Garmin's error) with no items.
  From Garmin Connect's Personal API: the key is exchanged for a JWT
  (`POST /personalapitoken-service/personal-api/personal-api-key/token`,
  `Authorization: ApiKey <key>`, plain-text reply, up to 24 h, kept in
  memory and renewed an hour before its `exp`), then
  `/activitylist-service/activities/search/activities` with
  `activityType=running` (subtypes included) from the earliest of those
  days to today, 100 a page; `movingDuration` (else `duration`), bucketed
  by `startTimeLocal`. Cached 15 min per board, an error for 5 min. The key
  is secretbox-encrypted, set only by the owner, cleared on Make owner and
  Remove, and stripped from saved and copied settings
  (`boards.without_invest_key`). LED off.
- Flight (`mode: "flight"`, not in `MODES`: it isn't a setting): shown
  while a board follows a flight (`boards.flight`: `number`, `date`, `dep`,
  `arr`, `showing`, `since`), picked on the Flight tab
  (`/b/<id>/flight/search` JSON, `/flight/track`, `/flight/stop`; any
  member; searches limited per person, `flight.SEARCHES`). Following one
  sets `showing`: the board shows it in place of `settings["mode"]` until
  BOOT, which steps through the rotation plus "flight" at its end
  (auto-rotate includes it too). Sends `title`, `number`, `airline`,
  `status` / `kind` (ok | late | air | landed | bad), `from` / `to`
  (`code`, `city`), `dep` / `arr` (`label`, `time`, `late`, `sched`, each
  airport's local time), `progress` (0-100, from the times),
  `countdown`, `info` (height and speed, else the aircraft), or `note`.
  AeroDataBox (`AERODATABOX`, `AERODATABOX_VIA`): the airport's departures
  in two 12-hour halves (`/flights/airports/iata/...`, cached 30 min,
  shared; tried twice, and a timeout is forgotten after 15 s), the flight by number and date (`/flights/number/...`,
  `withLocation`), cached per board 10 min near take-off, landing and in
  the air, else 30 min (a failed refresh waits 5 min). Once it's due out
  and AeroDataBox doesn't know it left, `flight.with_plane()` looks for its
  plane (`planes.find()`, every 3 min, in a background thread) and then
  follows it (every 2 min), filling in the take-off, arrival estimate,
  height, speed and landing until AeroDataBox catches up. The plane must be
  the airline's, have a recorded path that starts at the departure airport,
  and not fit another of its departures (that list is an AeroDataBox search,
  2 units, cached); callsign-to-route databases are too often wrong to use.
  Ten minutes past a time with no news, `countdown` is "Due out 12:40" and
  `info` "No update since 12:48". With `general.flight_screen` (the
  Flight tab's tick box, on by default; `/flight/screen`) a followed flight
  keeps the screen on, whatever the schedule and the phone say, from an
  hour before it leaves to an hour after it lands (`flight.keeps_on()`);
  between midnight and 6am only if the schedule has it on.
  Its times (`leaves`, `lands` in `boards.flight`) are fetched once when
  it's followed, as the screen may be off, then kept up to date whenever
  the board shows it. Stops itself an hour after landing, 3 h after a
  cancellation, or two days after the date. Theme dark. LED blue in the
  air, amber delayed, green landed, red cancelled.
- Games (`mode: "game"`): not a display. A triple-click sends
  `POST /api/board/games`, which switches the board to the games or back
  (kept in memory; it goes back by itself when the screen is off). While in
  them every check-in answers `mode: "game"` (screen on, LED off, theme
  `game.theme`) with `games` (the ones ticked, in order: `id`, `name`,
  `how`, `lower` (lower is better), `score` (the board's best, -1 = none),
  `best` and `extra` (how the best reads)), `current` (the one showing) and
  `rounds` (reaction goes, 5). Notes still come first; moments and
  auto-rotate wait. BOOT (`/api/board/mode/next`) shows the next game
  (saved in `game.current`); holding BOOT plays it on the board (game.ino:
  while a game is on, loop() runs only the game: no check-ins, no
  auto-rotate, BOOT read directly and timed from the press). At the end
  `POST /api/board/game?game=&score=` (and `&extra=`, the reaction game's
  fastest go) keeps the board's best. A game id the firmware doesn't know
  shows "Needs a board update". Firmware 1.0.126 had the reaction game as a
  display and sends `?avg=&fastest=`, which still works.
- Riddle (`mode: "riddle"`): one item (`text`, and `answer` once BOOT was
  held), `title`, `hint`. Built in (`riddle.RIDDLES`). Each board steps
  through one fixed shuffle (`riddle.ORDER`), one a day and one per skip, so
  none repeats until all have shown; where it is is saved in `boards.riddle`.
  `riddle.hold` reveals (in memory), then skips.
- This day in history (`mode: "history"`) sends one item (`year`, `text`,
  `ago`: "68 years ago"), `title` (the date, "5 December"), `position`
  ("3 of 17") and `note` when there's nothing. The events are Wikipedia's
  "selected" ones for the date (REST feed, no key, cached 6 h; longer than
  220 characters dropped), in an order shuffled once per day; a new one
  every `history.interval` minutes.
- Headlines (`mode: "headlines"`) sends one item (`title`, `text`: the
  summary, `ago`: "35 min ago", "" without a date), `title` ("BBC News", or
  "BBC UK" for a section), `position` ("3 of 10") and `note` when there's
  nothing. The first 10 stories of the section's BBC RSS feed
  (`headlines.SECTIONS`, no key, cached 15 min per section), a new one
  every `headlines.interval` minutes; holding BOOT (`/api/board/hold?mode=headlines`)
  skips one (in memory). LED off.
- World clocks (`mode: "worldclock"`) sends `items` (`name`, `offset`:
  minutes east of UTC, `diff`: "+4 h", "+5 h 30", "Same as UK",
  `sunrise` and `sunset`: "HH:MM" that city's time, from
  `clockface.sun_times`, choosing the sun or moon) and `hours` (24 or 12). The board keeps the time and redraws each minute;
  offsets come from the server's time-zone data, so daylight saving needs
  no firmware change. No outside calls. LED off.
- Exchange rate (`mode: "exchange"`) sends `base`, `quote`, `rate`
  ("1.1834": four decimals under 10, two under 1000, none above),
  `change` and `pct` (since the working day before, signed), `up` (true,
  false, or absent for no change), `date` ("11 Dec", the rate's day),
  `example` ("100 GBP = 118.34 EUR"), `chart` (0-100 per working day over
  the last 30 days, oldest first), `low`, `high`, and `note` instead when
  there are no rates. The ECB's reference rates from the Frankfurter API
  (no key, cached 3 h per pair; the last ones kept if it's down). LED off.
- Wi-Fi code (`mode: "wifi"`) sends `items: []` and `led: "off"`, nothing
  else: the board makes the QR code from the Wi-Fi details saved on it,
  so the password never reaches the server. `uploadScreenshot()` covers
  the code in the buffer before sending it. Auto-rotate skips it, and
  holds while it's the display chosen (`rotation.on()`).
- The clock (`mode: "clock"`) sends `items: []`, `led: "off"`, `hours`
  (24 or 12), `date` (show it), `brightness` (backlight %, 100, 50, 25
  or 10) and `face` ("digits" or "words"). The words face also gets `quip`
  (a line for the time of day, `clockface.quip`) and `sunrise`/`sunset`
  ("HH:MM", computed in `clockface.sun_times` for the board location; no
  outside call). The weather face gets `weather`: `{now, high, low, icon,
  summary, rain, night}` for today (`clockface.today_weather`, from the
  weather display's cached forecast; missing when there's none). Older
  firmware ignores `face` and shows digits. The board draws the time from its own NTP clock, redrawn when
  the minute changes, and dims the backlight (PWM on GPIO15,
  `setBacklight()`) only while the clock shows; the bottom row is empty
  unless the board is offline or awake on a button press.
- `mode: "note"` (a note from the board's page) comes with `message`
  (`{"text", "from", "time"}`), `items: []` and `led: "note"` (blink). It
  overrides the schedule when the note asked to wake the screen, otherwise
  shows only while the screen is on. BOOT (`/api/board/mode/next`) clears
  it and keeps the display; older firmware shows "needs a firmware update"
  for it and BOOT still clears it.
- `title` is sent for weather (the place) and trains (the station); `pair`
  only for a board without an owner.
- Trains also send `layout` (`board`: the station's departures, up to 5;
  `platform`: one platform's next 3 trains), `platform`, and `note`
  (shown instead when there are no trains, e.g. National Rail's message).
- `screenshot: true` asks the board to upload its screen to `POST /api/board/preview`.
- `update` asks the board to install that release (see Firmware updates).
- `{"reset": true}`, alone, tells the board to factory reset now (asked
  for on the admin page). The server deletes the record as it sends it;
  firmware that ignores it gets 401 next and comes back unpaired.
- Every board request carries `X-Board-Health` (see People, boards and
  access) and `X-Firmware: <version>`, and
  `X-Firmware-Failed: <version>` after an update that couldn't be
  installed or didn't start.

### Other endpoints

| Endpoint | Used by | Does |
|---|---|---|
| `POST /api/board/register` | Board (start-up, after a 401) | `{"id", "secret"}`: 201 created, 200 known, 403 ID taken, 400 malformed |
| `POST /api/board/forget` | Board (factory reset) | Delete this board's record before it resets |
| `POST /api/board/mode/next` | Board (BOOT press) | Clears the note if there is one; otherwise the next display in the rotation (after the one auto-rotate shows), which becomes the display showing |
| `POST /api/board/games` | Board (BOOT triple-click) | To the games or back to the displays; returns `{"games": true \| false}` |
| `POST /api/board/game?game=&score=&extra=` | Board (end of a game) | Keeps the board's best in that game (range per game in `game.GAMES`; `extra` is the reaction game's fastest go); returns `{"best", "record"}`, 400 for nonsense. `?avg=&fastest=` (firmware 1.0.126) is the reaction game |
| `POST /api/board/rotate` | Board (BOOT double-click) | Auto-rotate on or off (saved); returns `{"rotate", "every"}` |
| `GET /api/board/football/logo/<id>.rgb565?size=&theme=` | Board | A club logo as raw RGB565 (ESPN's PNG, shrunk, on the theme's background; cached a week) |
| `POST /api/board/hold?mode=` | Board (BOOT hold) | On the display shown: photo, the next photo; clock, the next face (saved); tube, 1 or 3 lines (saved, `layout` in the reply); history, the next event (skips kept in memory for the day); riddle, the answer then another riddle; train, the chosen platform or the whole station (saved as `train.whole_station`, `whole_station` in the reply); weather, home or the second place (saved as `weather.showing`, `showing` in the reply; nothing without a second place); football, each playing match's stats (with `&stats=1`) then the next league table (in memory). Others: nothing |
| `POST /api/board/photo/next` | Board (BOOT hold, firmware before 1.0.87) | Skip to another photo |
| `GET /api/board/photo/<id>.rgb565` | Board | The photo cropped to 320×155, raw RGB565 little-endian, row by row |
| `POST /api/board/preview` | Board | Upload the screen: 320×170 raw RGB565 little-endian, header `X-Screen: on/off` |
| `GET /api/board/firmware/<version>.bin` | Board | A signed release to install |
| `POST /api/firmware/<version>` | GitHub (upload token) | Upload a signed build; it becomes the current release |
| `POST /api/deploy` | GitHub (upload token) | Ask What's Up Docker to check for the new image now (202) |
| `GET /` | Browser | Your boards (or sign in) |
| `GET/POST /signin` · `GET /auth/<token>` · `POST /signout` | Browser | Email sign-in link, session |
| `GET/POST /pair` | Browser | Claim a board with its code |
| `GET /b/<id>/bus/stops?lat=&lon=` | Browser (bus stop map) | Bus stops within 400 m: `[{"id", "name", "letter", "towards", "lat", "lon", "routes"}]`; the point is rounded to ~100 m and cached a day |
| `POST /b/<id>/note` · `POST /b/<id>/note/clear` | Browser (anyone it's shared with) | Send a note (`note_text` ≤ 140, `note_from` ≤ 24, `note_wake=1`; 20 an hour per person) or remove it |
| `GET /b/<id>/train/stations?q=` | Browser (station search) | `[{"crs", "name"}]` from the Knowledgebase stations list (cached a week); without it, a three-letter code is looked up on the live board |
| `GET /b/<id>/train/station?crs=` | Browser (platform list) | `{"crs", "name", "platforms", "platforms_shown"}`: the platforms used in the next two hours |
| `GET/POST /b/<id>` | Browser | A board's settings page; saving validates everything |
| `POST /b/<id>/share` · `POST /b/<id>/members/<user>/remove` · `…/owner` | Browser (owner) | Sharing; handing the board over |
| `POST /b/<id>/remove` | Browser (owner) | Give the board up: back to pairing |
| `GET/POST /b/<id>/welcome` | Browser (owner) | First run after pairing |
| `POST /b/<id>/copy` | Browser (owner) | Copy settings from another of your boards (`source`: `b:<id>` or `s:<saved id>`) |
| `GET /admin` · `POST /admin/firmware/<version>/use` | Browser (`ADMIN_EMAILS`) | All boards; switch firmware release |
| `POST /admin/boards/<id>/delete` · `…/reset` | Browser (`ADMIN_EMAILS`) | Delete a board's record; factory reset it at its next check-in |
| `POST /b/<id>/preview/request` · `GET /b/<id>/preview/status` · `GET /b/<id>/preview.png` | Browser | Screenshots |
| `GET /health` | Monitoring, firmware workflow | `{"status": "ok", "commit": "<git sha of the image>"}` (from `/app/COMMIT`, written at build) |

## Settings

Each board's settings are a JSON document in the `boards` table:

```text
mode                         display showing
general.screen               "always" | "schedule"
general.windows[]            {start, end, days[0-6]}  (UK time, may cross midnight)
general.wake_minutes         BOOT wake time
general.flip                 the picture turned 180° (bool)
presence.mode (and, or, only, off) / close (desk -70, room -82, next -90 dBm) / away (minutes: 2, 5, 10, 15, 30)
general.location             {name, region, country, lat, lon}: weather, pollen, sky, clock (moved from weather.location by _migrate_location)
general.order[]              every display, in the board's order (dragged on the settings page); full_order() adds a new display after its neighbour in MODES
general.displays[]           displays in the BOOT rotation, in that order
general.known_displays[]     MODES when last saved: a display added since joins the rotation once (_add_new_displays), except _NOT_AUTO: invest and running (they need a key first) and wifi
general.rotate / rotate_every   auto-rotate on, and every how many seconds (5, 10, 15, 30, 60, 120, 300, 600)
bus.stop_id / results / led_route / red_within / amber_within / theme ("dark" | "light", also for tube, train, weather)
tube.layout (1|3) / lines[3] / led_slot
train.crs / station / to_crs / to_station / platform ("" = whole station) / whole_station (with a platform: show the station instead; BOOT hold toggles) / led ("next" | "off")
weather.switch_hour / rain_threshold / led / second ({} or {name, region, country, lat, lon}) / showing ("home" | "second": BOOT hold toggles; the display sends "title" (the place) and "other" (what a hold switches to))
running.key (Garmin personal API key, secretbox-encrypted, owner only) / theme
invest.key / secret ("" for an older key-only one; secretbox-encrypted, owner only) / env ("live" | "demo") / hide / led ("today" | "off") / theme
bins.collections[] {name, colour, every (weeks), next (a collection date)} / led ("colour" | "off")
moments.times[] {display, start, end, days, wake} / match_day / kick_off / kick_off_wake / kick_off_before (minutes: 0, 5, 10, 15, 30) / event_day
countdown.events[] {name, date, yearly} (no limit; form rows cd<N>_name/_date/_yearly) / led ("today" | "off")
football.teams[] {id, name, short, abbr, colour, league} (up to 2, ESPN ids) / led ("result" | "off")
history.interval (minutes: 1, 2, 5, 15)
worldclock.cities[] (worldclock.CITIES, 1-4, top to bottom) / hours (24 or 12)
exchange.base / quote (exchange.CURRENCIES, different)
headlines.section (headlines.SECTIONS: top, uk, world, business, technology, science, sport) / interval (minutes: 1, 2, 5)
cycling.led ("jersey" | "off")
game.enabled[] (game ids, the Games tab; at least one) / current (the one showing) / scores {id: {best, extra}} (-1 = none; set by the board after a game, reset on the Games tab) / theme / history {id: [[date, score], ...]} (the last 40, for the Games tab's chart; cleared with a reset) / known[] (the games when last saved: one added since is ticked once)
f1.standings ("drivers" | "teams")
moments.f1_race (the race-start moment, off by default) / iss_pass / iss_night (both off by default)
iss.min_alt (10, 20, 30, 40) / led ("pass" | "off") / theme
clock.face ("digits" | "words" | "weather") / hours (24 | 12) / date / brightness (%: 100, 50, 25, 10)
photo.source / album_id / interval (seconds) / immich_url / immich_key (encrypted)
```

`settings.load_settings(board_id)` merges the stored settings over
`DEFAULT_SETTINGS` (`settings.normalize`), drops unknown or wrongly typed
keys, and repairs anything inconsistent (for example, a display outside
the rotation). Environment variables:

| Variable | Purpose |
|---|---|
| `TFL_APP_ID`, `TFL_APP_KEY` | TfL API credentials |
| `TFL_STOP_ID`, `TFL_RESULTS_LIMIT`, `TFL_TUBE_LINES`, `BOARD_LED_ROUTE` | Defaults for new boards |
| `RAIL_LDBWS_URL`, `RAIL_API_KEY` | National Rail Live Departure Board (Rail Data Marketplace): the address up to `/LDBWS`, and the key (sent as `x-apikey`); unset = no train times |
| `RAIL_STATIONS_URL`, `RAIL_STATIONS_KEY` | Knowledgebase Stations, for the station search (key defaults to `RAIL_API_KEY`); optional |
| `PUBLIC_BASE_URL` | The address people use, for pairing QR codes and sign-in links (else the request's own) |
| `BOARD_DB_FILE` | SQLite database (default `/data/board.db`) |
| `BOARD_SECRET_KEY` | Fernet key for secrets at rest (default: a key file next to the database) |
| `BOARD_SETTINGS_FILE` | Old single-board settings, imported into the first board |
| `IMMICH_URL`, `IMMICH_API_KEY` | Old server-wide Immich details, copied into the first board |
| `FIRMWARE_UPLOAD_TOKEN_SHA256` | SHA-256 (hex) of the token GitHub uploads firmware with; unset = no uploads |
| `RESEND_API_KEY`, `EMAIL_FROM` | Send sign-in links through Resend; unset = links go to the log |
| `AERODATABOX`, `AERODATABOX_VIA` | Flight data: an AeroDataBox key, and its gateway (`rapidapi`, the default, `apimarket` or `direct`); unset = no Flight |
| `ADMIN_EMAILS` | Comma-separated emails that can open `/admin` |
| `WUD_URL` · `WUD_CONTAINER` | What's Up Docker's address on the home network, for instant deploys (`/api/deploy`); the container name to look for (default `esp32-board`) |

## Working on the server

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/pytest -q
```

Run it locally (it serves on port 8000) with Flask's development server:

```bash
TFL_STOP_ID=490007938F BOARD_DB_FILE=/tmp/board.db BOARD_SETTINGS_FILE=/tmp/settings.json .venv/bin/python main.py
```

The image runs it with gunicorn instead: **one worker with 4 threads**.
Keep it to one worker: the current photo, the caches, the latest screenshot
and the board's last check-in are held in memory, and separate worker
processes wouldn't share them. To try that locally:

```bash
.venv/bin/gunicorn --bind 127.0.0.1:8000 --workers 1 --threads 4 --access-logfile - main:app
```

- The settings page's tabs (Apps, Games, Note, Flight, Screenshot,
  General) are one form. General has a second row (`.subtabs`: Screen,
  Moments, This board): parts marked `.sub-only data-sub="…"` show for
  their tab. Hidden parts still post with "Update board"; a link to an
  element (`#location`, `#phones`) opens its tab and part.
- Flask caches templates, so restart it after editing `settings.html` or
  `displays/*.html`.
- Tests fake `requests.get` / `requests.request` and pin the clock by
  patching `clock.local_now`. Use the fixtures: `fresh` (empty server with
  a temporary database), `client` (board `BOARD` registered, paired and its
  owner signed in; board requests take `headers=AUTH`, owner pages live
  under `PAGE`), `immich_client`, plus `FakeTfl` and `FakeImmich`.
- To sign in locally, request a link on `/signin` and copy it from the
  server's output.
- TfL, National Rail, Open-Meteo and Immich responses are cached in memory
  (arrivals 20s, line status and departures 60s, weather 10 min).
- Trains: LDBWS gives at most 10 services "with details" per call, so for
  one platform at a busy station `rail.get_trains()` asks again further
  ahead (`timeOffset`, up to 4 calls) until it has 3 trains. Platforms
  aren't published in advance at some big stations (`platformAvailable`).
  Data from National Rail Enquiries, under the NRE open licence:
  credit it where train times are shown. Keep any new outside call behind a
  cache, and skip it while the screen is off.
- The bus stop map loads Leaflet 1.9.4 from unpkg (pinned, with SRI
  hashes) and OpenStreetMap tiles in the visitor's browser, only when
  **Choose on map** is opened. Stops come from our server
  (`/b/<id>/bus/stops`, TfL behind the cache). TfL answers
  `/StopPoint/<stop>` with the whole station area; `bus._find` picks the
  stop itself out of its children.

## Working on the firmware

```bash
./board.sh setup     # once: esp32 core + GFX Library for Arduino, ArduinoJson, Adafruit NeoPixel, U8g2
./board.sh build     # compile only
./board.sh flash     # compile and flash (finds the board on USB)
./board.sh monitor   # serial log
```

Target: `esp32:esp32:esp32c6` with the 8 MB partition scheme (3 MB for the
program; it uses about 40%).

The sketch is several `.ino` files in `board/`. Arduino joins them
(`board.ino` first, then the rest alphabetically) before compiling, so they
share globals. Keep shared state and every type in `board.ino`.

### First boot and identity

Every board runs the same firmware; nothing personal is compiled in.

- On first boot the board creates an 8-character ID (Crockford base32,
  shown as `K7M2-9QX4`) and a 256-bit secret, stored in NVS
  (`Preferences` namespace `board`). Requests send the ID as
  `X-Board-Id`; the secret isn't used until phase 2.
- With no saved Wi-Fi (namespace `wifi`), `runSetupPortal()` scans for
  networks, starts a WPA2 hotspot `ESP32-Board-<last 4 of ID>` with a new
  random password, and draws a `WIFI:` QR code that joins it. A DNS
  catch-all and redirects make phones open the setup page (captive
  portal). On success the board saves the Wi-Fi and restarts.
- Holding BOOT for 10 s (countdown from 3 s) forgets the Wi-Fi and
  restarts into setup. Holding BOOT at power-on can't be used: GPIO9 is a
  strapping pin, so the chip would enter its flashing mode.
- QR codes come from ESP-IDF's `qrcode` component (`esp_qrcode_generate`),
  which ships with the core.

### Hardware

| Part | Pin | Notes |
|---|---|---|
| ST7789 LCD (320×170) | MOSI 4, SCLK 5, CS 7, DC 6, RST 14 | Rotation 1, colours inverted |
| LCD backlight | 15 | **Active-low** (LOW = on), through a P-channel MOSFET; driven by LEDC PWM (20 kHz) so the clock can dim it |
| 2× WS2812 RGB LED | 3 | `NEO_RGB` order |
| BOOT button | 9 | Active-low with pull-up |
| RST button | EN | Hardware reset; not readable from code |
| Blue LED | — | Battery charger status; not controllable |

The pins come from Waveshare's schematic for the ESP32-C6-LCD-1.9.

### How drawing works

- Everything is drawn into `gfx`, a full-screen `Arduino_Canvas` in RAM
  (about 108 KB), and pushed to the panel (`tft`) with `showScreen()`.
  That buffer is what the live preview uploads.
- Scrolling text uses small canvases that flush straight to the panel for
  smoothness, then `flushSub()` copies them into `gfx` so screenshots stay
  accurate.
- Text uses U8g2 Helvetica fonts. The baseline is at the cursor; use
  `drawTextCentredY()` / `textWidth()` / `fitText()` rather than raw
  `getTextBounds`.
- Each display keeps a small "last drawn" state and only redraws when its
  data changes.
- **Server addresses:** `SERVER_URL` (home network) and the optional
  `PUBLIC_SERVER_URL` (a `#define`, HTTPS). `chooseServer()` picks home if
  `/health` answers, else public; after `OFFLINE_AFTER` failures
  `switchServer()` tries the other one before declaring offline; on public
  it re-checks home every 10 minutes. HTTPS uses the core's built-in CA
  bundle (`useBuiltinCACertBundle()`). Every request sends
  `X-Board-Via: home | public`, shown in the settings page footer.
- **Offline:** after `OFFLINE_AFTER` (2) failed check-ins in a row,
  `isOffline()` is true: the bottom row shows `offlineText()` in red
  ("No Wi-Fi since…" / "Server offline since…", from `lastFetchTime`), the
  LED turns off and `httpRequest()` makes one attempt instead of three. The
  next good check-in clears it.

## Shipping

- **Server:** every push to `main` that touches server files (`main.py`,
  `esp32board/`, `templates/`, `static/`, the requirements files,
  `Dockerfile`, `tests/` or the workflow) runs the tests, then builds an ARM-only image on GitHub's
  native ARM runner (with layer caching, about 45 seconds) and pushes
  `ghcr.io/amcarvalho/esp32-board:latest` and `:<sha>`. Firmware and docs
  changes don't trigger an image build (firmware has its own workflow).
  The workflow's last step calls `POST /api/deploy` (upload token), and
  the server asks What's Up Docker (`WUD_URL`, its address on the home
  network) to check this container now (`POST /api/containers/<id>/watch`),
  so the new version is live seconds after the build, about 1.5 minutes
  after the push. As a fallback, What's Up Docker (label `wud.watch=true`, digest
  watching, `WUD_WATCHER_LOCAL_CRON=*/5 * * * *`) checks `latest` every 5 minutes anyway and redeploys the container by
  itself. It reuses the running container's settings, so after changing
  `.env` run `update.sh` once. To deploy by hand:

  ```bash
  ssh m 'cd ~/Containers/esp32-board && ./update.sh'
  ```

  On `m` the folder holds `docker-compose.yml` and `update.sh` (both from
  this repository; `update.sh` refreshes the compose file from GitHub)
  and `.env` with every setting and secret (see `.env.example`).

- **Backups:** `backup.sh` (copied to the folder on `m` by hand;
  `update.sh` doesn't refresh it) runs from `m`'s crontab every 15
  minutes in an evening window when the backup machine is usually on,
  e.g.:

  ```
  */15 20-21 * * * ~/Containers/esp32-board/backup.sh >> ~/Containers/esp32-board/backup.log 2>&1
  ```

  It does nothing if today's backup is done (`.last-backup`) or the
  backup machine doesn't answer, so one backup a day lands whenever it's
  on. It copies `board.db` with SQLite's backup API inside the container
  (the files there belong to root), plus `secret.key` (needed to decrypt
  the Immich keys), the current firmware release and `.env`, and sends
  one `display-YYYY-MM-DD.tar.gz` over SSH to `BACKUP_FOLDER` on
  `BACKUP_TARGET` (both in `.env`; key login from `m`), owner-only,
  keeping the last `BACKUP_KEEP` (30). The archives hold secrets. Keep
  the target's address and folder out of git. `./backup.sh --force`
  backs up again today. To restore: stop the server, unpack the archive,
  put `board.db`, `secret.key` and `firmware/` in `data/` and `.env`
  beside `docker-compose.yml`, then `./update.sh`. Older firmware
  releases aren't kept, so `firmware use` can only go back to the
  current one.

- **Firmware:** see Firmware updates below. During development, flash
  over USB with `./board.sh flash`.
- **Public address (optional):** the settings page can be published
  through a Cloudflare Tunnel route (a "Published application" pointing at
  the server's port 8008). Cloudflare provides HTTPS; Cloudflare Access
  would add a login, but would also block the board when it uses the
  public address.

## Firmware updates

Boards update themselves over Wi-Fi; only the very first install needs
USB. **Push to `main` and every board runs the new firmware within a
minute or two** (asking first, as for any push to `main`):

1. A push that changes `board/`, `board.sh` or the workflow runs the
   *Firmware* workflow. It builds with version `1.0.<commit count>`,
   signs it with `FIRMWARE_SIGNING_KEY` and uploads it to the server
   (`POST /api/firmware/<version>` on the public address). The build
   contains the server addresses, so it's never published on GitHub.
   If the push also changed the server, the upload first waits (up to
   20 minutes) until the live server's `/health` reports that commit or
   a later one, so boards never get firmware ahead of the server it
   needs.
2. The newest upload is the current release. Every board is offered it
   at its next check-in (15 seconds), whatever it's showing.
3. To go back, on the server:
   `docker compose exec esp32-board python -m esp32board.firmware use 1.0.42`
   (`… firmware list` shows the releases and what each board runs).

**Faster with the board on USB:** after pushing, `./board.sh flash`
builds the pushed commit locally (about 10 seconds once the build cache
in `~/.cache/esp32-board-build` is warm) and flashes it. A clean,
pushed checkout gets the same version GitHub will upload, so the board
doesn't download it again; the server never moves a board that's ahead
of the current release back down. GitHub's build keeps the compiled core
in its cache too (never the sketch, which contains the server
addresses), so its build is quick after the first one.

How a board updates:

- It downloads the release into the spare app slot, showing "Updating…"
  if the screen is on; `Update` checks the ECDSA signature against
  `board/ota_key.h` and refuses anything else. Then it restarts.
- The new firmware is on probation (`verifyRollbackLater()`): its first
  successful check-in keeps it. If it doesn't check in within 5 minutes,
  or crashes before, the bootloader goes back to the previous firmware.
  The board remembers the version and reports it (`X-Firmware-Failed`);
  the server doesn't offer that version again.
- A USB build reports `1.0.<commit count>-dev`. The server only replaces
  it with a newer release, so what you're trying out over USB isn't
  overwritten; your next push to `main` brings the board back to
  releases. Release builds follow the current release exactly, so `use`
  rolls boards back.

Keys: the private signing key and the upload token live in
`~/.esp32-board/` on the Mac and as GitHub secrets; the server keeps
only the token's SHA-256. **Keep a backup of the signing key:** without
it, boards accept no more updates until they're reflashed over USB with
a new `ota_key.h`. To make a signed build by hand:
`./board.sh release 1.0.42 ~/.esp32-board/firmware-signing.pem`.

## Adding a display

1. **Server:** add it to `MODES` and its defaults to `DEFAULT_SETTINGS`
   (`settings.py`), write a module that returns its items and LED colour,
   add a `_reply_<mode>()` to `_REPLIES` (`app.py`: it adds the display's
   fields and `led` to the reply), and a function for its form fields to
   `_PARTS` (`forms.py`: each part reads its fields and appends problems
   to `errors`; they run in page order).
2. **Settings page:** add `templates/displays/<mode>.html` with its fields
   (the page includes one per display, folded under its card). The card, its
   place in the order, the rotation box and the dark/light choice (modes in
   `THEMED`) come by themselves.
3. **Firmware:** add a `Mode` value (`board.ino`), map the name in
   `fetchAndDisplay()` (`network.ino`), write `show<Display>()` in a new
   `<display>.ino` that draws into `gfx` and redraws only on change (build
   a key with `jsonKey()`, return if it equals `screenKey`, else store it:
   one `screenKey` serves every display and is cleared on a switch), and set
   its colours in `screenBg()` / `footerColour()` (`drawing.ino`), using
   the palettes `applyTheme()` sets for dark and light. Until the
   firmware knows it, the board shows "needs a firmware update".
4. **Tests:** cover the items, the LED rule, and saving and loading its
   settings.
5. Check it on the Screenshot tab.
