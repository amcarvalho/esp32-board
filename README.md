# esp32-board

Flask service and ESP32 firmware for a small desk display that shows
upcoming TfL bus arrivals at a stop, tube line status, today's and
tomorrow's weather, or a photo from an Immich library. Which one it shows is picked on a web form served by
the backend, or with the board's BOOT button.

Project contents
- main.py — Flask service:
  - GET / — web form for everything configurable. General (all
    displays): screen always on, or on a schedule of up to 3 time windows
    with chosen days (default weekdays 07:15-08:00, UK time), and how long
    a BOOT press wakes the screen (default 5 min). Which displays the BOOT
    button rotates through (default all). Then which display, bus
    stop, number of buses, which bus route drives the LED and its
    red/amber minute thresholds, whether the tube display shows 1 line
    (bigger text; the LED follows it) or 3 (you pick which one the LED
    follows), weather location (looked up by name),
    the hour from which tomorrow is highlighted, the umbrella rain-chance
    threshold and the weather LED. Saved to BOARD_SETTINGS_FILE
    (default /data/settings.json).
  - GET /display — what the board fetches every 15s. Includes
    `"screen": "on" | "off"` (the schedule) and `"wake_minutes"`; while
    off it returns only that and calls no outside APIs, unless the board
    asks with `?wake=1` after a button press. Otherwise:
    `{"mode": "bus" | "tube" | "weather", "items": [...], "led": "green" | "amber" | "red" | "blue" | "off"}`
    (weather adds `"title"`, the place name).
    The server works out the LED colour from the form's LED settings.
  - POST /mode/next — step to the next display in the rotation (the
    board's BOOT button); it becomes the display showing
  - GET /mode — the current display, `{"mode": "bus"}`
  - GET /buses — next arrival of each route at the configured stop
  - GET /tube — the configured lines as `{line, colour, status,
    headline, severity, reason}`. `status` lists every current status,
    `headline` is the worst one, and `severity` is its TfL statusSeverity
    (10 = Good Service, 20 = Service Closed, lower = worse). Cached 60s.
  - GET /weather — today and tomorrow from Open-Meteo (no key needed):
    summary, icon, high/low, rain chance and mm (7am-10pm), wind, UV,
    morning/afternoon/evening, a "what to wear" tip, whether an umbrella
    is needed, and which day to focus on. Cached 10 min.
  - GET /photo/<id>.rgb565 — the current photo, cropped to 320x155 and
    converted to raw RGB565 (little-endian) for the board. A new photo
    every 30s by default (set on the form), and each time the screen
    comes on.
  - POST /photo/next — skip to another photo (holding the BOOT button)
  - GET /health — simple health check
- templates/settings.html — the web form
- board/
  - board.ino — the firmware, with both displays (smooth Helvetica fonts
    from U8g2). Bus: route, destination and minutes on black. Tube: a
    card per line with its TfL colour, a status pill and scrolling
    disruption details, on white; with 1 line, one big card with the
    details in large wrapped text. Weather: today and tomorrow cards with
    drawn icons and the what-to-wear tip, on white. All share the clock / countdown /
    last-fetch bottom row and show the LED colour the server sends.
    Screen and LED follow the schedule. BOOT button: wakes the screen
    when it's off, otherwise next display; hold it on the photo display
    for the next photo. RST button: reboot (the screen
    then shows for the wake time).
  - secrets.example.h — copy to secrets.h (git-ignored): Wi-Fi and
    SERVER_URL only
- board.sh — `./board.sh flash` builds and flashes the board;
  `./board.sh build`, `./board.sh monitor` (serial output),
  `./board.sh setup` (one-off: arduino-cli esp32 core and libraries)
- Dockerfile — container image build (if present)
- .github/workflows/ — CI workflow(s) (if present)

Key behavior
- Settings live on the web form; environment variables only give first-run defaults.
- TfL responses are cached in memory (arrivals 20s, line status 60s, stop names 1 day).
- TfL credentials are read from environment variables:
  - TFL_APP_ID, TFL_APP_KEY, TFL_STOP_ID

Configuration

Environment variables (runtime)
- TFL_APP_ID — TfL app id (if required)
- TFL_APP_KEY — TfL app key (if required)
- TFL_STOP_ID — first-run default bus stop (then set on the form)
- TFL_RESULTS_LIMIT — optional first-run default number of buses; default 5
- TFL_TUBE_LINES — optional first-run default tube lines; default northern,victoria,district
- BOARD_SETTINGS_FILE — optional, where the form's settings are saved; default /data/settings.json (mount a volume on /data to keep it)
- BOARD_LED_ROUTE — optional first-run default for the bus LED route
- IMMICH_URL — Immich server for the photo display, e.g. http://192.168.1.78:2283
- IMMICH_API_KEY — Immich API key (keep it in a .env file next to the
  compose file, not in git)
- PORT — optional, defaults to 8000 (main.py default)

ESP32 secrets (board/)
- Copy `board/secrets.example.h` → `board/secrets.h` and fill WiFi / API constants.
- Do NOT commit `board/secrets.h` with real credentials.

Recommended .gitignore additions
```text
# filepath: /Users/amcarvalho/Documents/esp32-board/.gitignore
.env
board/secrets.h
```

Run locally (Python)
```bash
# Install deps
pip install Flask requests

export TFL_APP_ID=...
export TFL_APP_KEY=...
export TFL_STOP_ID=490008660N
# optional
export TFL_RESULTS_LIMIT=5

python main.py
# then:
curl http://localhost:8000/buses
```

Docker (recommended: pass secrets at runtime)
```bash
# build
docker build -t esp32-board .

# run with runtime env (do not COPY .env into image)
docker run -e TFL_APP_ID="$TFL_APP_ID" -e TFL_APP_KEY="$TFL_APP_KEY" \
  -e TFL_STOP_ID="$TFL_STOP_ID" -e TFL_RESULTS_LIMIT=5 -p 8000:8000 esp32-board
```
