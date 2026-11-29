#!/bin/sh
# Start the MIR server (dashboard + API) in the foreground. Output is appended to ~/mir/server.log.
# Running it again while the server is up does nothing. post-restart.sh runs it in the background.
#   To stop the server use the "stop the server" block of the deployment steps (section 6): it kills
#   the process in server.pid only when its command line shows it is this server.
# One worker. "python -m mir api" starts uvicorn with proxy_headers=False: only TRUSTED_PROXIES in .env
# decides when X-Real-IP is believed (X-Forwarded-For never is).
#
# Never two servers, also when two run.sh start at the same moment:
#   - A lock lets only one run.sh at a time past the check of server.pid.
#     With flock (normal on Linux) the lock is the open file server.lock. It stays open across "exec",
#     so the server holds it while it runs, and the system frees it when the server stops, crashes or
#     the machine reboots. Nothing to clean up.
#     Without flock, the folder server.lock.d is the lock (mkdir succeeds for one caller only). It is
#     held only from the check until server.pid is written. A folder older than a minute is left over
#     from an interrupted start and is removed.
#   - server.pid is checked in both cases.
# MIR_APP_DIR, MIR_HOST, MIR_PORT and MIR_LOCK_WAIT are for testing. Defaults: ~/mir, 0.0.0.0, 8000, 10.
set -u

APP_DIR="${MIR_APP_DIR:-$HOME/mir}"
HOST="${MIR_HOST:-0.0.0.0}"
PORT="${MIR_PORT:-8000}"
PYTHON="$APP_DIR/.venv/bin/python"
PID_FILE="$APP_DIR/server.pid"
LOG_FILE="$APP_DIR/server.log"
LOCK_FILE="$APP_DIR/server.lock"          # with flock
LOCK_DIR="$APP_DIR/server.lock.d"         # without flock
LOCK_WAIT="${MIR_LOCK_WAIT:-10}"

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
        # the server, or this run.sh just before it becomes the server (not another folder's run.sh)
        *"-m mir api"* | *"$APP_DIR/run.sh"*) return 0 ;;
    esac
    return 1
}

cd "$APP_DIR" || fail "找不到資料夾 $APP_DIR"
# is_mir_server looks for the full path, so a "sh run.sh" typed by hand starts again under that path.
if [ "$0" != "$APP_DIR/run.sh" ] && [ -f "$APP_DIR/run.sh" ]; then
    exec sh "$APP_DIR/run.sh"
fi
[ -x "$PYTHON" ] || fail "找不到虛擬環境的 python：$PYTHON（見部署步驟「建立虛擬環境」）"
[ -f "$APP_DIR/.env" ] || fail "找不到 $APP_DIR/.env（把 .env.server.example 複製成 .env 後填寫）"

use_flock=no
if command -v flock >/dev/null 2>&1; then
    use_flock=yes
    exec 9>> "$LOCK_FILE" || fail "打不開 $LOCK_FILE"
    if ! flock -n 9; then
        echo "run.sh: 伺服器已經在執行（或另一個 run.sh 正在啟動它），不再啟動第二個。"
        exit 0
    fi
else
    waited=0
    until mkdir "$LOCK_DIR" 2>/dev/null; do
        if [ -n "$(find "$LOCK_DIR" -maxdepth 0 -mmin +1 2>/dev/null)" ] && rmdir "$LOCK_DIR" 2>/dev/null; then
            echo "run.sh: 清掉上次啟動中斷留下的 $LOCK_DIR"
            continue
        fi
        [ "$waited" -lt "$LOCK_WAIT" ] ||
            fail "另一個啟動一直沒有放開 $LOCK_DIR。確認沒有其他 run.sh 在跑，再刪掉這個資料夾"
        sleep 1
        waited=$((waited + 1))
    done
    trap 'rmdir "$LOCK_DIR" 2>/dev/null' EXIT
fi

if [ -f "$PID_FILE" ]; then
    old=$(cat "$PID_FILE")
    if [ -n "$old" ] && [ "$old" != "$$" ] && is_mir_server "$old"; then
        echo "run.sh: 伺服器已經在執行（PID $old），不再啟動第二個。"
        exit 0
    fi
fi
echo "$$" > "$PID_FILE" || fail "寫不進 $PID_FILE"
if [ "$use_flock" = no ]; then
    # from here on server.pid stops a second start; "exec" below would not run the EXIT trap
    rmdir "$LOCK_DIR" || fail "刪不掉 $LOCK_DIR"
    trap - EXIT
fi

export PYTHONPATH="$APP_DIR/src" PYTHONUNBUFFERED=1 PYTHONUTF8=1
echo "run.sh: 啟動伺服器（PID $$，$HOST:$PORT），紀錄寫在 $LOG_FILE"
exec >> "$LOG_FILE" 2>&1
echo "==== $(date -u '+%Y-%m-%dT%H:%M:%SZ') start (PID $$, $HOST:$PORT) ===="
# exec keeps the same process number, so server.pid points at the server itself.
exec "$PYTHON" -m mir api --host "$HOST" --port "$PORT"
