# busboard-esp32

Flask service and ESP32 firmware for a small desk display that shows
either upcoming TfL bus arrivals at a stop or tube line status. Which one
it shows is picked on a web form served by the backend.

Project contents
- main.py — Flask service:
  - GET / — web form to choose what the board shows (bus or tube).
    The choice is saved to BOARD_MODE_FILE (default /data/mode.json).
  - GET /display — what the board fetches every 15s:
    `{"mode": "bus" | "tube", "items": [...]}`, items being the /buses
    or /tube data
  - GET /mode — the current choice, `{"mode": "bus"}`
  - GET /buses — returns next N unique routes (default 5, configurable)
  - GET /tube — status of the tube lines in TFL_TUBE_LINES (default
    northern,victoria,district), as `{line, status, headline, severity,
    reason}`. `status` lists every current status, `headline` is the worst
    one, and `severity` is its TfL statusSeverity (10 = Good Service,
    20 = Service Closed, lower = worse). Cached for 60s.
  - GET /health — simple health check
- templates/settings.html — the web form
- board/
  - board.ino — the firmware, with both displays. Bus: route,
    destination and minutes, LEDs for TARGET_ROUTE. Tube: a card per line
    with its TfL colour, a status badge (green/amber/red/grey), scrolling
    disruption details, LEDs for the worst status. Both share the
    clock / countdown / last-fetch bottom row. It fetches SERVER_URL with
    /buses replaced by /display (or DISPLAY_URL if secrets.h defines it).
  - secrets.example.h — copy to secrets.h (git-ignored) and fill in
- board.sh — `./board.sh flash` builds and flashes the board;
  `./board.sh build`, `./board.sh monitor` (serial output),
  `./board.sh setup` (one-off: arduino-cli esp32 core and libraries)
- Dockerfile — container image build (if present)
- .github/workflows/ — CI workflow(s) (if present)

Key behavior
- Default number of results returned by /buses is 5. Override with environment variable TFL_RESULTS_LIMIT.
- Simple in-memory cache in main.py: CACHE_SECONDS = 20 to avoid frequent API calls.
- TfL credentials are read from environment variables:
  - TFL_APP_ID, TFL_APP_KEY, TFL_STOP_ID

Configuration

Environment variables (runtime)
- TFL_APP_ID — TfL app id (if required)
- TFL_APP_KEY — TfL app key (if required)
- TFL_STOP_ID — TfL StopPoint id (required)
- TFL_RESULTS_LIMIT — optional integer; default 5
- TFL_TUBE_LINES — optional, comma-separated TfL line ids; default northern,victoria,district
- BOARD_MODE_FILE — optional, where the chosen display is saved; default /data/mode.json (mount a volume on /data to keep it)
- PORT — optional, defaults to 8000 (main.py default)

ESP32 secrets (board/)
- Copy `board/secrets.example.h` → `board/secrets.h` and fill WiFi / API constants.
- Do NOT commit `board/secrets.h` with real credentials.

Recommended .gitignore additions
```text
# filepath: /Users/amcarvalho/Documents/busboard-esp32/.gitignore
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
docker build -t busboard-esp32 .

# run with runtime env (do not COPY .env into image)
docker run -e TFL_APP_ID="$TFL_APP_ID" -e TFL_APP_KEY="$TFL_APP_KEY" \
  -e TFL_STOP_ID="$TFL_STOP_ID" -e TFL_RESULTS_LIMIT=5 -p 8000:8000 busboard-esp32
```
