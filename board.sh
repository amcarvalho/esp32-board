#!/usr/bin/env bash
# Build and flash the ESP32 board. The firmware has every display (bus,
# tube, weather, photo); which one shows is chosen on the settings page
# (http://<server>:8008/) or with the BOOT button, not here.
#
#   ./board.sh flash              # build and flash (finds the board on USB)
#   ./board.sh flash --port /dev/cu.usbmodem1101
#   ./board.sh build              # build only
#   ./board.sh monitor            # show the board's serial output (Ctrl-C to stop)
#   ./board.sh setup              # one-off: install the esp32 core and libraries
#
# Needs arduino-cli (brew install arduino-cli) and board/config.h; copy
# board/config.example.h to start one. Wi-Fi is set up on the board itself.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKETCH="$ROOT/board"
FQBN="esp32:esp32:esp32c6:CDCOnBoot=cdc,FlashSize=8M,PartitionScheme=default_8MB"
ESP32_INDEX="https://espressif.github.io/arduino-esp32/package_esp32_index.json"

die() { echo "error: $*" >&2; exit 1; }

usage() {
  sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'
  exit "${1:-0}"
}

need_cli() {
  command -v arduino-cli >/dev/null || die "arduino-cli not found (brew install arduino-cli, then ./board.sh setup)"
}

find_port() {
  local port
  port=$(arduino-cli board list 2>/dev/null | awk '/ESP32|usbmodem|usbserial/ {print $1; exit}')
  [[ -n "$port" ]] || die "no ESP32 found on USB; plug the board in or pass --port"
  echo "$port"
}

check_secrets() {
  [[ -f "$SKETCH/config.h" ]] || die "missing board/config.h (copy board/config.example.h and fill it in)"
  if grep -q 'your.server.ip' "$SKETCH/config.h"; then
    die "set SERVER_URL in board/config.h first"
  fi
  if [[ -f "$SKETCH/secrets.h" ]]; then
    echo "note: board/secrets.h is no longer used (Wi-Fi is set up on the board); you can delete it"
  fi
}

build() {
  echo "==> Building firmware"
  arduino-cli compile --fqbn "$FQBN" --output-dir "$BUILD" "$SKETCH" \
    | grep -E 'Sketch uses|Global variables' || true
  [[ -f "$BUILD/board.ino.bin" ]] || die "build failed"
}

[[ $# -ge 1 ]] || usage 1
CMD="$1"; shift

PORT=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --port) PORT="${2:?--port needs a value}"; shift 2 ;;
    *) die "unknown option: $1" ;;
  esac
done

case "$CMD" in
  -h|--help|help) usage 0 ;;
  setup)
    need_cli
    arduino-cli config init >/dev/null 2>&1 || true
    arduino-cli config add board_manager.additional_urls "$ESP32_INDEX" 2>/dev/null || true
    arduino-cli core update-index
    arduino-cli core install esp32:esp32
    arduino-cli lib install "GFX Library for Arduino" ArduinoJson "Adafruit NeoPixel" U8g2
    ;;
  monitor)
    need_cli
    exec arduino-cli monitor -p "${PORT:-$(find_port)}" --config baudrate=115200
    ;;
  build|flash)
    need_cli
    check_secrets
    BUILD="$(mktemp -d "${TMPDIR:-/tmp}/board-build.XXXXXX")"
    trap 'rm -rf "$BUILD"' EXIT
    build
    if [[ "$CMD" == flash ]]; then
      [[ -n "$PORT" ]] || PORT="$(find_port)"
      echo "==> Flashing to $PORT"
      arduino-cli upload --fqbn "$FQBN" -p "$PORT" --input-dir "$BUILD" "$SKETCH" \
        | grep -E 'Hash of data verified|Hard resetting|rror' | tail -2
      echo "==> Done. Pick bus or tube on the backend's web form."
    fi
    ;;
  *) echo "unknown command: $CMD" >&2; usage 1 ;;
esac
