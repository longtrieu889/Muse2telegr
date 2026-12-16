#!/usr/bin/env bash
# muse-telegram watchdog: keeps the monitor running, restarting it
# with backoff whenever it dies. Run it in tmux, nohup, or systemd
# (see SETUP.md). Logs go to state/monitor.log.
set -u
cd "$(dirname "$0")"
mkdir -p state
echo $$ > state/watchdog.pid

PY="python3"
if [ -x ".venv/bin/python3" ]; then
  PY=".venv/bin/python3"
fi

child=""
cleanup() {
  if [ -n "$child" ] && kill -0 "$child" 2>/dev/null; then
    kill "$child" 2>/dev/null || true
  fi
  exit 0
}
trap cleanup TERM INT

backoff=2
while true; do
  echo "$(date '+%Y-%m-%d %H:%M:%S') watchdog: starting monitor" >> state/monitor.log
  "$PY" monitor.py >> state/monitor.log 2>&1 &
  child=$!
  started=$(date +%s)
  wait "$child"
  code=$?
  child=""
  ran=$(( $(date +%s) - started ))
  echo "$(date '+%Y-%m-%d %H:%M:%S') watchdog: monitor exited code=$code after ${ran}s; restarting in ${backoff}s" >> state/monitor.log
  if [ "$ran" -ge 60 ]; then
    backoff=2
  fi
  sleep "$backoff"
  if [ "$backoff" -lt 30 ]; then
    backoff=$(( backoff * 2 ))
  fi
done
