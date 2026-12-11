#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PORT="${BOOK_SHELF_PORT:-18766}"
BASE_URL="http://127.0.0.1:${PORT}"
URL="${BASE_URL}/?v=$(date +%s)"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/book-shelf"

is_ready() {
  curl -fsS --max-time 1 -o /dev/null "$BASE_URL/api/books" 2>/dev/null
}

if ! is_ready; then
  mkdir -p "$STATE_DIR"
  (
    cd "$ROOT"
    setsid nohup env BOOK_SHELF_PORT="$PORT" python3 "$ROOT/app.py" \
      >>"$STATE_DIR/server.log" 2>&1 </dev/null &
  )
  for _ in $(seq 1 40); do
    is_ready && break
    sleep 0.25
  done
fi

if ! is_ready; then
  if command -v zenity >/dev/null 2>&1; then
    zenity --error --title="本棚" --text="本棚アプリを起動できませんでした。\n\nログ: $STATE_DIR/server.log"
  fi
  exit 1
fi

BOOK_SHELF_WINDOW_SIZE="${BOOK_SHELF_WINDOW_SIZE:-1440,960}"
WINDOW_WIDTH="${BOOK_SHELF_WINDOW_SIZE%,*}"
WINDOW_HEIGHT="${BOOK_SHELF_WINDOW_SIZE#*,}"
USE_WAYLAND=false
if [[ "${XDG_SESSION_TYPE:-}" == "wayland" && -n "${WAYLAND_DISPLAY:-}" ]]; then
  USE_WAYLAND=true
fi

CHROME_PROFILE="${BOOK_SHELF_CHROME_PROFILE:-$STATE_DIR/chrome-profile}"
mkdir -p "$CHROME_PROFILE"

CHROME_FLAGS=(
  --app="$URL"
  --class=book-shelf
  --window-size="$BOOK_SHELF_WINDOW_SIZE"
  --user-data-dir="$CHROME_PROFILE"
  --no-first-run
)
if [[ "$USE_WAYLAND" == true ]]; then
  CHROME_FLAGS+=(--ozone-platform=wayland)
fi

for browser in google-chrome google-chrome-stable chromium chromium-browser; do
  if command -v "$browser" >/dev/null 2>&1; then
    setsid nohup "$browser" "${CHROME_FLAGS[@]}" >/dev/null 2>&1 &
    exit 0
  fi
done

FIREFOX_FLAGS=(
  --new-window
  --width "$WINDOW_WIDTH"
  --height "$WINDOW_HEIGHT"
  "$URL"
)
if command -v firefox >/dev/null 2>&1; then
  if [[ "$USE_WAYLAND" == true ]]; then
    setsid nohup env MOZ_ENABLE_WAYLAND=1 firefox "${FIREFOX_FLAGS[@]}" >/dev/null 2>&1 &
  else
    setsid nohup firefox "${FIREFOX_FLAGS[@]}" >/dev/null 2>&1 &
  fi
else
  setsid nohup xdg-open "$URL" >/dev/null 2>&1 &
fi
