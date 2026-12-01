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
    meteo[Open-Meteo]
    immich[Immich]

    board -- "GET /display every 15s<br/>POST /mode/next, /photo/next<br/>POST /preview" --> server
    browser -- "GET/POST /<br/>/preview/*" --> server
    server --> tfl
    server --> meteo
    server --> immich
```

The **server does the thinking, the board just draws.** Every 15 seconds
the board asks `GET /display` what to show. The reply names the display,
carries ready-to-draw items, and says what colour the LED should be and
whether the screen should be on. All settings live on the server, so
changing anything on the settings page never needs a reflash.

## Repository layout

| Path | What it is |
|---|---|
| `main.py` | Entry point (what Docker runs); the code is in `esp32board/` |
| `esp32board/app.py` | The Flask app: settings page and every route |
| `esp32board/settings.py` | Displays (`MODES`), lines, `DEFAULT_SETTINGS`, loading/saving and migrations |
| `esp32board/forms.py` | Parsing and validating the settings form |
| `esp32board/schedule.py` · `clock.py` | Screen schedule; UK time (`clock.local_now()`) |
| `esp32board/tfl.py` · `bus.py` · `tube.py` | TfL client and cache; bus and tube displays |
| `esp32board/weather.py` · `photo.py` · `preview.py` | Weather, photo (Immich) and screenshots |
| `templates/settings.html` | The settings page (Jinja; plain CSS and a little JavaScript, no build step) |
| `static/` | Favicon and touch icon |
| `tests/` | pytest suite for the server (all external APIs are faked) |
| `board/board.ino` | Firmware entry: pins, fonts, colours, shared state, helpers, setup, loop, buttons |
| `board/network.ino` | Check-ins, button actions, offline notice, LED |
| `board/bus.ino` · `tube.ino` · `weather.ino` · `photo.ino` | One display each |
| `board/drawing.ino` | Themes, bottom row, small canvases, screenshot upload |
| `board/provisioning.ino` | First boot: board ID and secret, saved Wi-Fi, setup hotspot with QR code and setup page |
| `board/config.example.h` | Template for `board/config.h`: server addresses, the same for every board (git-ignored) |
| `board.sh` | Build, flash and monitor the board with arduino-cli |
| `Dockerfile`, `requirements.txt` | The server image; dependencies pinned to exact versions |
| `requirements-dev.txt` | Adds pytest for tests and local development |
| `.github/workflows/docker-build-and-push.yml` | Tests, then builds and pushes the image to GHCR |

## The board ↔ server contract

### `GET /display`

```json
{
  "mode": "bus | tube | weather | photo",
  "screen": "on | off",
  "wake_minutes": 5,
  "items": [ ... ],
  "led": "green | amber | red | blue | off",
  "title": "London",
  "screenshot": true
}
```

- `screen` is the schedule. When it's `off`, the reply has no `items` or
  `led`, and the server makes no outside calls, unless the board asks
  `/display?wake=1` because its button woke it.
- `items` depends on `mode`: bus rows (`route`, `destination`,
  `due_in_minutes`), tube lines (`line`, `colour`, `headline`, `severity`,
  `reason`; one item means the 1-line layout), weather days (`label`,
  `day`, `icon`, `high`, `low`, `rain_chance`, `wind`, `parts`, `wear`,
  `focus`), or one photo (`id`, `url`, `taken`, `ago`, `width`, `height`).
- `title` is only sent for weather (the place name, for the bottom row).
- `screenshot: true` asks the board to upload its screen to `POST /preview`.

### Other endpoints

| Endpoint | Used by | Does |
|---|---|---|
| `GET /` · `POST /` | Browser | Settings page; saving validates everything and writes the settings file |
| `POST /mode/next` | Board (BOOT press) | Next display in the rotation; it becomes the display showing |
| `GET /mode` | Anyone | `{"mode": "..."}` |
| `POST /photo/next` | Board (BOOT hold) | Skip to another photo |
| `GET /photo/<id>.rgb565` | Board | The photo cropped to 320×155, raw RGB565 little-endian, row by row |
| `POST /preview/request` | Settings page | Ask the board for a screenshot |
| `POST /preview` | Board | Upload the screen: 320×170 raw RGB565 little-endian, header `X-Screen: on/off` |
| `GET /preview.png` · `GET /preview/status` | Settings page | The latest screenshot, and when it was taken |
| `GET /buses` · `GET /tube` · `GET /weather` | Debugging | Each display's items on their own |
| `GET /health` | Monitoring | `{"status": "ok"}` |

## Settings

Everything configurable is saved by the settings page to
`BOARD_SETTINGS_FILE` (default `/data/settings.json`):

```text
mode                         display showing
general.screen               "always" | "schedule"
general.windows[]            {start, end, days[0-6]}  (UK time, may cross midnight)
general.wake_minutes         BOOT wake time
general.displays[]           displays in the BOOT rotation
bus.stop_id / results / led_route / red_within / amber_within
tube.layout (1|3) / lines[3] / led_slot
weather.location {name, region, country, lat, lon} / switch_hour / rain_threshold / led
photo.source / album_id / interval (seconds)
```

`settings.load_settings()` merges the file over `DEFAULT_SETTINGS`, drops unknown
or wrongly typed keys, and repairs anything inconsistent (for example, a
display outside the rotation). Environment variables only provide
first-run defaults:

| Variable | Purpose |
|---|---|
| `TFL_APP_ID`, `TFL_APP_KEY` | TfL API credentials |
| `TFL_STOP_ID` | First-run bus stop |
| `TFL_RESULTS_LIMIT` | First-run number of buses (default 5) |
| `TFL_TUBE_LINES` | First-run tube lines (default `northern,victoria,district`) |
| `BOARD_LED_ROUTE` | First-run bus LED route |
| `BOARD_SETTINGS_FILE` | Where settings are saved (default `/data/settings.json`) |
| `IMMICH_URL`, `IMMICH_API_KEY` | Immich server for the photo display |

## Working on the server

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/pytest -q
```

Run it locally (it serves on port 8000) with Flask's development server:

```bash
TFL_STOP_ID=490007938F BOARD_SETTINGS_FILE=/tmp/settings.json .venv/bin/python main.py
```

The image runs it with gunicorn instead: **one worker with 4 threads**.
Keep it to one worker: the current photo, the caches, the latest screenshot
and the board's last check-in are held in memory, and separate worker
processes wouldn't share them. To try that locally:

```bash
.venv/bin/gunicorn --bind 127.0.0.1:8000 --workers 1 --threads 4 --access-logfile - main:app
```

- Flask caches templates, so restart it after editing `settings.html`.
- Tests fake `requests.get` / `requests.request` and pin the clock by
  patching `clock.local_now`; follow the existing fixtures (`client`, `immich_client`,
  `FakeTfl`, `FakeImmich`) for new tests.
- TfL, Open-Meteo and Immich responses are cached in memory (arrivals 20s,
  line status 60s, weather 10 min). Keep any new outside call behind a
  cache, and skip it while the screen is off.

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
| LCD backlight | 15 | **Active-low** (LOW = on), through a P-channel MOSFET |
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
  changes don't trigger a build. Then on the server:

  ```bash
  ssh m 'cd ~/Containers/esp32-board && ./update.sh'
  ```

- **Firmware:** flash over USB with `./board.sh flash`. There's no
  over-the-air update yet.
- **Public address (optional):** the settings page can be published
  through a Cloudflare Tunnel route (a "Published application" pointing at
  the server's port 8008). Cloudflare provides HTTPS; Cloudflare Access
  would add a login, but would also block the board when it uses the
  public address.

## Adding a display

1. **Server:** add it to `MODES` and its defaults to `DEFAULT_SETTINGS`
   (`settings.py`), write a module that returns its items and LED colour,
   add a branch in `display()` (`app.py`) and form parsing in
   `_parse_form()` (`forms.py`).
2. **Settings page:** add a `<section data-for="<mode>">` with its fields
   inside the Configuration tab. The display picker and rotation boxes pick
   up the new mode by themselves.
3. **Firmware:** add a `Mode` value (`board.ino`), map the name in
   `fetchAndDisplay()` (`network.ino`), write `show<Display>()` in a new
   `<display>.ino` that draws into `gfx` and redraws only on change, and set
   its colours in `screenBg()` / `footerColour()` (`drawing.ino`). Until the
   firmware knows it, the board shows "needs a firmware update".
4. **Tests:** cover the items, the LED rule, and saving and loading its
   settings.
5. Check it on the Screenshot tab.
