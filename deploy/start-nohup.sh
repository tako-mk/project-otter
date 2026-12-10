#!/usr/bin/env bash
set -euo pipefail
umask 077
RESTART=false
if (( $# > 1 )); then echo "Usage: bash deploy/start-nohup.sh [--restart]" >&2; exit 1; fi
if (( $# == 1 )) && [[ "$1" != "--restart" ]]; then echo "Usage: bash deploy/start-nohup.sh [--restart]" >&2; exit 1; fi
if [[ "${1:-}" == "--restart" ]]; then RESTART=true; fi
APP_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
case "$APP_DIR/" in */public_html/*) echo "Keep Python and .env outside public_html." >&2; exit 1;; esac
cd -- "$APP_DIR"
export APP_ENV=production
PYTHON="${SUPPORTTER_PYTHON:-$APP_DIR/.venv/bin/python}"
PORT="${SUPPORTTER_PORT:-18421}"
if [[ ! "$PORT" =~ ^[0-9]+$ ]] || (( PORT < 1024 || PORT > 65535 )); then echo "Choose an unprivileged port 1024..65535." >&2; exit 1; fi
if [[ ! -x "$PYTHON" || ! -f .env ]]; then echo "Create .venv and configure the private .env first." >&2; exit 1; fi
mkdir -p .run
# Validate the new app/config before stopping the existing process.
"$PYTHON" -c 'from app.main import app; from app.services.deployment import validate_production; validate_production()'
if [[ -f .run/api.pid ]]; then
    OLD_PID="$(cat .run/api.pid)"
    if [[ ! "$OLD_PID" =~ ^[0-9]+$ ]] || (( OLD_PID <= 1 )); then echo "Invalid recorded PID; inspect .run/api.pid." >&2; exit 1; fi
    if kill -0 "$OLD_PID" 2>/dev/null; then
        if [[ "$RESTART" != true ]]; then echo "Already running. Use --restart to reload this app's configuration." >&2; exit 1; fi
        OLD_CWD="$(readlink -f "/proc/$OLD_PID/cwd" 2>/dev/null || true)"
        OLD_COMMAND="$(tr '\0' ' ' <"/proc/$OLD_PID/cmdline" 2>/dev/null || true)"
        OLD_OWNER="$(stat -c %u "/proc/$OLD_PID" 2>/dev/null || true)"
        if [[ "$OLD_CWD" != "$APP_DIR" || "$OLD_OWNER" != "$(id -u)" || "$OLD_COMMAND" != *" -m uvicorn app.main:app --host 127.0.0.1 --port $PORT --workers 1"* ]]; then
            echo "Recorded PID is not this user's matching API process. Refusing to stop it." >&2; exit 1
        fi
        kill -TERM "$OLD_PID"
        for attempt in {1..40}; do
            if ! kill -0 "$OLD_PID" 2>/dev/null; then break; fi
            sleep 0.25
        done
        if kill -0 "$OLD_PID" 2>/dev/null; then echo "Previous API has not stopped. Inspect it before retrying." >&2; exit 1; fi
    fi
fi
nohup "$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --workers 1 >.run/api.log 2>&1 </dev/null &
API_PID=$!
printf '%s\n' "$API_PID" >.run/api.pid
sleep 2
if ! kill -0 "$API_PID" 2>/dev/null; then echo "Startup failed. Read .run/api.log locally." >&2; exit 1; fi
printf 'Started PID %s at http://127.0.0.1:%s/ (private loopback only).\n' "$API_PID" "$PORT"
echo "Publish the matching PHP gateway (or configure an approved HTTPS proxy) for browser access."
