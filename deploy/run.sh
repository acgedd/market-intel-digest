#!/bin/sh
# Start the MIR server (dashboard + API) in the foreground. Output is appended to ~/mir/server.log.
# Running it again while the server is up does nothing. post-restart.sh runs it in the background.
#   Stop the server:  kill "$(cat ~/mir/server.pid)"
# One worker. "python -m mir api" starts uvicorn with proxy_headers=False: only TRUSTED_PROXIES in .env
# decides when X-Forwarded-For is believed.
# MIR_APP_DIR, MIR_HOST and MIR_PORT are for testing. Defaults: ~/mir, 0.0.0.0, 8000.
set -u

APP_DIR="${MIR_APP_DIR:-$HOME/mir}"
HOST="${MIR_HOST:-0.0.0.0}"
PORT="${MIR_PORT:-8000}"
PYTHON="$APP_DIR/.venv/bin/python"
PID_FILE="$APP_DIR/server.pid"
LOG_FILE="$APP_DIR/server.log"

fail() {
    echo "run.sh: $1" >&2
    exit 1
}

# True if process $1 is alive and is this server (after a reboot the number may belong to another program).
is_mir_server() {
    kill -0 "$1" 2>/dev/null || return 1
    if [ -r "/proc/$1/cmdline" ]; then
        args=$(tr '\000' ' ' < "/proc/$1/cmdline")
    else
        args=$(ps -p "$1" -o args= 2>/dev/null)
    fi
    case "$args" in
        *"-m mir api"* | */run.sh* | *" run.sh"*) return 0 ;;
    esac
    return 1
}

cd "$APP_DIR" || fail "找不到資料夾 $APP_DIR"
[ -x "$PYTHON" ] || fail "找不到虛擬環境的 python：$PYTHON（見部署步驟「建立虛擬環境」）"
[ -f "$APP_DIR/.env" ] || fail "找不到 $APP_DIR/.env（把 .env.server.example 複製成 .env 後填寫）"

if [ -f "$PID_FILE" ]; then
    old=$(cat "$PID_FILE")
    if [ -n "$old" ] && [ "$old" != "$$" ] && is_mir_server "$old"; then
        echo "run.sh: 伺服器已經在執行（PID $old），不再啟動第二個。"
        exit 0
    fi
    rm -f "$PID_FILE"
fi
# noclobber: if two copies start at the same moment, only one can create the pid file.
(set -C; echo "$$" > "$PID_FILE") 2>/dev/null || fail "寫不進 $PID_FILE（可能另一個 run.sh 同時啟動），這次不啟動"

export PYTHONPATH="$APP_DIR/src" PYTHONUNBUFFERED=1 PYTHONUTF8=1
echo "run.sh: 啟動伺服器（PID $$，$HOST:$PORT），紀錄寫在 $LOG_FILE"
exec >> "$LOG_FILE" 2>&1
echo "==== $(date -u '+%Y-%m-%dT%H:%M:%SZ') start (PID $$, $HOST:$PORT) ===="
# exec keeps the same process number, so server.pid points at the server itself.
exec "$PYTHON" -m mir api --host "$HOST" --port "$PORT"
