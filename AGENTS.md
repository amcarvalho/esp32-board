# AGENTS.md

Guidance for AI coding agents working in this repository. Human docs:
[README.md](README.md) (users) and [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)
(architecture, API, adding a display). Read DEVELOPMENT.md before
non-trivial changes.

## What this is

An ESP32-C6 desk display (the sketch in `board/`) driven by a Flask server
(the `esp32board/` package, started by `main.py`, Docker on the home server
`m`). The server decides everything
(display, items, LED colour, screen on/off); the board polls
`GET /display` every 15 s and draws. Settings live in the server's
settings file and are edited on the settings page; never hard-code them in
the firmware.

## Commands

```bash
.venv/bin/pytest -q                 # server tests; must pass before any commit
./board.sh build                    # firmware compile check
./board.sh flash                    # flash over USB (board on /dev/cu.usbmodem*)
./board.sh monitor                  # serial log
ssh m 'cd ~/Containers/esp32-board && ./update.sh'   # deploy the latest image
ssh m '~/Containers/esp32-board/backup.sh --force'   # back up now (cron does it nightly; target in .env)
```

Set up the venv with `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`.

## Rules

- **Keep the contract in sync.** A change to `/api/board/display` (or any
  board endpoint) needs the matching change in the firmware (`board/`),
  which must ignore unknown fields and show a message for unknown modes.
  Keep server changes backward compatible: boards still on the previous
  firmware must keep working. (New firmware waits for its server: the
  firmware workflow holds the upload until `/health` shows the commit.)
- **Everything is per board.** Settings live in the database
  (`settings.load_settings(board_id)` / `save_settings(board_id, …)`);
  photo and screenshot state are keyed by board (`photo.state`,
  `preview.state`). Board endpoints use `@board_api`; owner pages use
  `@signed_in` plus `board_for_person()` (404 for boards you can't open).
- **Never store secrets in plain text:** board secrets as SHA-256, Immich
  Trading 212 and Garmin keys via `secretbox`; never render a stored key back
  (only `hint`), never log one. Only the owner sets the Trading 212 and
  Garmin keys; they're cleared on Make owner / Remove and never copied
  between boards.
  The Resend API key lives in the server's `.env`, never in git.
- **Settings must load old files.** `settings.load_settings()` merges over
  `DEFAULT_SETTINGS`; add migrations (see `_migrate_tube`, `_fix_displays`)
  rather than breaking saved settings on the server.
- **Patchable names are read through their module:** call
  `clock.local_now()`, `photo.immich_ready()`, `settings.load_settings()`;
  don't copy them into other modules with `from x import y` if tests patch
  them.
- **Dependencies are pinned** in `requirements.txt` (runtime) and
  `requirements-dev.txt` (adds pytest). Upgrade deliberately: change the
  version, run the tests.
- **One gunicorn worker only** (threads are fine): state such as the
  current photo, caches, the latest screenshot, the board's last
  check-in, dismissed moments, auto-rotate positions, the last football scores sent, the football table or match stats on show, whether a riddle's answer is showing, whether a board is in the games, the day's first look at a Trading 212 account, Garmin access tokens, flight searches and statuses, the plane found for a followed flight, and what each board hears of its paired phones live in memory. Shared dicts are mutated in place; keep it
  that way.
- **No outside calls while the screen is off** (exceptions: favourite
  teams' fixtures and, with the F1 race moment ticked, the F1 calendar, each
  at most every 12 hours, so a kick-off or race-start moment can turn the
  screen on; with the ISS moment ticked, the ISS orbit at most every 12
  hours and, only around a pass, the cloud forecast at most every 3 hours),
  and keep every TfL / National Rail / Open-Meteo / Immich /
  ESPN / Wikipedia / BBC News / Frankfurter (ECB) / Jolpica / CelesTrak / Trading 212 / Garmin / AeroDataBox / adsb.lol call behind a cache.
- **Tests for server changes:** use the `fresh` (empty server) or `client`
  (registered, paired board `BOARD` with its owner signed in) fixtures,
  board requests with `headers=AUTH`, owner pages under `PAGE`; fake HTTP
  with `FakeTfl` / `FakeImmich` and pin time by patching `clock.local_now`.
- **Secrets never in git or in output:** `board/config.h` (server addresses), the
  server's `.env` on `m` (TfL keys, public address, admin emails, Resend
  key); `docker-compose.yml` in git holds no values. Print
  variable names, not values.
- **A push to `main` that touches `board/` ships firmware** to every
  board within a few minutes (signed, rolled back if it can't check
  in). Never commit the signing key or upload token (`~/.esp32-board/`).
  If the board is on USB (`ls /dev/cu.usbmodem*`), run `./board.sh flash`
  right after the push: it installs the same version in about 30 seconds,
  and the board then skips GitHub's upload of it.
- **Ask before pushing to `main`.** A push builds and publishes the
  server image (deploying is a separate `update.sh` on `m`) and, for
  firmware changes, updates every board. Docs-only changes trigger nothing.
- Keep README.md, docs/DEVELOPMENT.md and this file accurate when behaviour
  changes.

## Firmware gotchas (all learned the hard way)

- **The sketch is several `.ino` files** joined by Arduino (`board.ino`
  first, then alphabetically). Keep shared state and every `enum`/`struct`
  in `board.ino`. Functions returning `std::vector` get no generated
  prototype: declare them in `board.ino` (see `wrapText`).
- **No per-board or personal data in the firmware.** Wi-Fi is set up on
  the board (provisioning.ino); the ID and secret are generated on it.
- **Arduino generates function prototypes** and inserts them before the
  first function in the file. Declare every `enum`/`struct` used in a
  function signature near the top, before any function definition, or the
  build fails with "does not name a type". A one-line empty function
  (`void f() {}`) can also throw the prototypes out: give it a body.
- **Measure text with `textWidth()`,** never raw `getTextBounds()`: with
  text wrapping on (the library default) widths are capped at the canvas
  width, so long text "fits" and never wraps or scrolls.
- **Server addresses live only in `board/config.h`** (git-ignored):
  `SERVER_URL` (home) and optional `PUBLIC_SERVER_URL`. Build every request
  URL from `serverRoot` and open it with `beginRequest()` (HTTPS
  verification + the `X-Board-Via` header).
- **Backlight is GPIO15 and active-low** (`BL_ON` = LOW), on LEDC PWM:
  set it with `setBacklight(percent)`, never `digitalWrite`. Only the
  clock and Sky tonight dim it. GPIO10 is not connected.
- **Draw into `gfx`, then call `showScreen()`.** `gfx` is a full-screen
  RAM canvas (what screenshots upload). Small scrolling canvases flush to
  `tft` directly and must go through `flushSub()` to be copied into `gfx`.
  `strip.show()` is the LED strip, not the screen.
- **One `screenKey` is every display's redraw key** (only one shows at a
  time; the display switch clears it). Don't add a per-display key.
- **Build a screen's redraw key with `jsonKey(doc, {...})`,** never
  repeated `serializeJson(x, key)`: ArduinoJson 7 replaces the String's
  content, so only the last field counted and screens stopped updating.
- **U8g2 fonts** put the cursor at the baseline and need `setTextSize(1)`;
  `_tr` fonts are ASCII only, so use `_tf` for `°` or `·`.
- Memory: about 200 KB is free after the screen buffers. Avoid more
  full-screen buffers. Bluetooth (phone nearby) takes about 100 KB more,
  so it only starts on a board with a phone paired; with it on, about
  45 KB stays free. That's too little for HTTPS (it needs a ~20 KB block
  and ~50 KB in all), so `beginRequest()` pauses Bluetooth (`BLE.end(false)`)
  for any https:// request and updates pause it too; `presenceLoop()`
  restarts it a second later. Listen through NimBLE's `ble_gap_disc()`, not
  the library's `BLEScan`: that keeps every device it hears and scattered
  the memory until HTTPS failed. Reports arrive as `BLE_GAP_EVENT_EXT_DISC`.
- **A locked Android sends no Bluetooth adverts,** so listening isn't
  enough: the board advertises until each paired phone connects, then
  reads the connection's signal (`prFollow()`). Don't disconnect a phone
  after pairing. Test phone changes with the phone locked for minutes.
- **While a game is on, `loop()` runs only `gameLoop()`** (game.ino):
  no check-ins, auto-rotate or `checkButton()`. Anything that must keep
  working during a game goes there; `endGame()` hands BOOT back without the
  ending press counting.
- **Updates must be able to check in.** A new firmware that can't make a
  successful `/api/board/display` call within 5 minutes is rolled back;
  keep `otaCheckedIn()` on that path. `board/build_opt.h` (`-DUPDATE_SIGN`)
  is needed for signed updates; don't delete it.

## Verifying changes

- **Server:** `pytest -q`, plus run it locally and look at the settings
  page in a browser. Flask caches templates, so restart after editing
  `settings.html`.
- **Firmware:** you can't see the screen, so take a screenshot: once
  deployed, `curl -X POST http://192.168.1.78:8008/preview/request`, wait
  for `/preview/status` to show a new `taken_at` (up to 15 s), then fetch
  `/preview.png`. The board must be awake: a reboot (flash) wakes it for
  5 minutes.
- Check the serial log for `Guru Meditation` / panics after flashing.
- The server may also be published on the internet (Cloudflare Tunnel, no
  login). Treat everything it serves as public: never add secrets or
  personal data to pages or endpoints without asking, and never write the
  public address into the repository.

## Conventions

- Times are UK local (`Europe/London`) on both sides, except Flight's
  departure and arrival times, which are each airport's local time.
- Plain CSS and vanilla JavaScript in the template; no build tooling.
- The server image is ARM-only (the server is aarch64).
