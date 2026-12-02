#!/usr/bin/env bash
# Build and flash the ESP32 board. The firmware has every display (bus,
# tube, weather, photo); which one shows is chosen on the settings page
# (http://<server>:8008/) or with the BOOT button, not here.
#
#   ./board.sh flash              # build and flash (finds the board on USB)
#   ./board.sh flash --port /dev/cu.usbmodem1101
#   ./board.sh build              # build only
#   ./board.sh release 1.0.42 KEY # build and sign a release (GitHub does this)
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
  sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'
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

# The version the firmware reports (X-Firmware): 1.0.<commit count>.
# GitHub's builds pass it. A local build of a commit that's pushed, with
# no local changes, gets that same version: it's what GitHub is about to
# upload, so the board doesn't download it again. Anything else is
# "1.0.<count>-dev". The server leaves both alone until a newer release.
write_version() {
  local v="${1:-}"
  if [[ -z "$v" ]]; then
    v="1.0.$(git -C "$ROOT" rev-list --count HEAD 2>/dev/null || echo 0)"
    if [[ -n "$(git -C "$ROOT" status --porcelain 2>/dev/null)" ]] ||
       [[ "$(git -C "$ROOT" rev-parse HEAD 2>/dev/null)" != "$(git -C "$ROOT" rev-parse origin/main 2>/dev/null)" ]]; then
      v="$v-dev"
    fi
  fi
  printf '#define FW_VERSION "%s"\n' "$v" > "$SKETCH/version.h"
  echo "==> Firmware version $v"
}

# Compiled core and libraries are kept here between builds, so only the
# sketch is rebuilt: about 10 seconds instead of a minute or more.
BUILD_CACHE="${BOARD_BUILD_PATH:-${XDG_CACHE_HOME:-$HOME/.cache}/esp32-board-build}"

build() {
  echo "==> Building firmware"
  mkdir -p "$BUILD_CACHE"
  arduino-cli compile --fqbn "$FQBN" --build-path "$BUILD_CACHE" --output-dir "$BUILD" "$SKETCH" \
    | grep -E 'Sketch uses|Global variables' || true
  [[ -f "$BUILD/board.ino.bin" ]] || die "build failed"
}

[[ $# -ge 1 ]] || usage 1
CMD="$1"; shift

PORT=""
POSITIONAL=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --port) PORT="${2:?--port needs a value}"; shift 2 ;;
    -*) die "unknown option: $1" ;;
    *) POSITIONAL+=("$1"); shift ;;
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
    write_version
    build
    if [[ "$CMD" == flash ]]; then
      [[ -n "$PORT" ]] || PORT="$(find_port)"
      echo "==> Flashing to $PORT"
      arduino-cli upload --fqbn "$FQBN" -p "$PORT" --input-dir "$BUILD" "$SKETCH" \
        | grep -E 'Hash of data verified|Hard resetting|rror' | tail -2
      echo "==> Done."
    fi
    ;;
  release)
    # ./board.sh release <version> <signing key> -> build/firmware-<version>.bin
    need_cli
    check_secrets
    VERSION="${POSITIONAL[0]:-}"; KEY="${POSITIONAL[1]:-}"
    [[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "release needs a version like 1.0.42"
    [[ -f "$KEY" ]] || die "release needs the signing key file"
    "${PYTHON:-python3}" -c "import cryptography" 2>/dev/null || die "signing needs Python's cryptography package (or set PYTHON)"
    BUILD="$(mktemp -d "${TMPDIR:-/tmp}/board-build.XXXXXX")"
    trap 'rm -rf "$BUILD"' EXIT
    write_version "$VERSION"
    build
    mkdir -p "$ROOT/build"
    OUT="$ROOT/build/firmware-$VERSION.bin"
    SIGNER="$(ls -d "$(arduino-cli config get directories.data)"/packages/esp32/hardware/esp32/*/tools/bin_signing.py | tail -1)"
    "${PYTHON:-python3}" "$SIGNER" --bin "$BUILD/board.ino.bin" --key "$KEY" --out "$OUT" >/dev/null
    echo "==> Signed $OUT ($(wc -c < "$OUT" | tr -d ' ') bytes)"
    ;;
  *) echo "unknown command: $CMD" >&2; usage 1 ;;
esac
