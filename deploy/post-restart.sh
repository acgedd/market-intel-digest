#!/bin/sh
# Run after the sandbox boots (or by hand): starts run.sh in the background, then says whether the
# server is up. Returns after a few seconds. Safe to run again: a second server is not started.
# MIR_APP_DIR and MIR_START_WAIT are for testing. Defaults: ~/mir, 5 seconds.
set -u

APP_DIR="${MIR_APP_DIR:-$HOME/mir}"
WAIT="${MIR_START_WAIT:-5}"
LOG_FILE="$APP_DIR/server.log"

if [ ! -f "$APP_DIR/run.sh" ]; then
    echo "post-restart.sh: 找不到 $APP_DIR/run.sh" >&2
    exit 1
fi

nohup sh "$APP_DIR/run.sh" >> "$LOG_FILE" 2>&1 < /dev/null &
sleep "$WAIT"

pid=$(cat "$APP_DIR/server.pid" 2>/dev/null)
args=""
if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    if [ -r "/proc/$pid/cmdline" ]; then
        args=$(tr '\000' ' ' < "/proc/$pid/cmdline")
    else
        args=$(ps -p "$pid" -o args= 2>/dev/null)
    fi
fi
# A server that already exited has no command line any more.
case "$args" in
    *"-m mir api"*)
        echo "post-restart.sh: 伺服器在執行（PID $pid），紀錄在 $LOG_FILE"
        exit 0
        ;;
esac

echo "post-restart.sh: 伺服器沒有啟動。$LOG_FILE 最後 20 行：" >&2
tail -n 20 "$LOG_FILE" >&2
exit 1
