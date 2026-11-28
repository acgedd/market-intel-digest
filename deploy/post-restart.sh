#!/bin/sh
# Run after the sandbox boots (or by hand): starts run.sh in the background, then asks
# http://127.0.0.1:8000/api/health until the server answers, for at most about 20 seconds. Returns as
# soon as it does. Safe to run again: a second server is not started.
# MIR_APP_DIR, MIR_PORT and MIR_START_WAIT are for testing. Defaults: ~/mir, 8000, 20 seconds.
set -u

APP_DIR="${MIR_APP_DIR:-$HOME/mir}"
PORT="${MIR_PORT:-8000}"
WAIT="${MIR_START_WAIT:-20}"
PYTHON="$APP_DIR/.venv/bin/python"
PID_FILE="$APP_DIR/server.pid"
LOG_FILE="$APP_DIR/server.log"
HEALTH_URL="http://127.0.0.1:$PORT/api/health"

# True when the health address answers 200. Uses the server's own Python (curl may be missing), and no
# http proxy for this local address.
health_ok() {
    "$PYTHON" -c 'import sys, urllib.request as u; u.build_opener(u.ProxyHandler({})).open(sys.argv[1], timeout=2)' \
        "$HEALTH_URL" >/dev/null 2>&1
}

# True when server.pid names a live process.
pid_alive() {
    pid=$(cat "$PID_FILE" 2>/dev/null)
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

# True when that process is the server itself (not run.sh still preparing, not some other program).
server_running() {
    pid_alive || return 1
    if [ -r "/proc/$pid/cmdline" ]; then
        args=$(tr '\000' ' ' < "/proc/$pid/cmdline")
    else
        args=$(ps -p "$pid" -o args= 2>/dev/null)
    fi
    case "$args" in
        *"-m mir api"*) return 0 ;;
    esac
    return 1
}

report_failure() {
    echo "post-restart.sh: $1 $LOG_FILE 最後 20 行：" >&2
    tail -n 20 "$LOG_FILE" >&2
    exit 1
}

report_success() {
    echo "post-restart.sh: 伺服器在執行（PID $pid），$HEALTH_URL 有回應。紀錄在 $LOG_FILE"
    exit 0
}

if [ ! -f "$APP_DIR/run.sh" ]; then
    echo "post-restart.sh: 找不到 $APP_DIR/run.sh" >&2
    exit 1
fi

# An answer before we start anything must come from our own server. If it does not, another program
# holds the port, and its answers must not count as ours.
if health_ok; then
    server_running && report_success
    echo "post-restart.sh: $HEALTH_URL 有回應，但不是這個資料夾的伺服器（連接埠被別的程式占用）。沒有啟動。" >&2
    exit 1
fi

nohup sh "$APP_DIR/run.sh" >> "$LOG_FILE" 2>&1 < /dev/null &
starter=$!
began=$(date +%s)
while :; do
    sleep 1
    if server_running && health_ok && server_running; then
        report_success
    fi
    # run.sh ended and server.pid names nothing alive: nothing is going to come up
    if ! kill -0 "$starter" 2>/dev/null && ! pid_alive; then
        report_failure "伺服器沒有啟動。"
    fi
    if [ $(($(date +%s) - began)) -ge "$WAIT" ]; then
        report_failure "伺服器沒有回應：等了 $WAIT 秒，$HEALTH_URL 沒有回應。"
    fi
done
