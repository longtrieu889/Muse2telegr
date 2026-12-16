#!/usr/bin/env bash
# Wake hook entry point (poll every ~5s from the agent runtime).
# Prints a JSON payload when Telegram messages are waiting for the
# Muse worker; prints nothing when there is no work. See SETUP.md.
set -u
cd "$(dirname "$0")/.."
PY="python3"
if [ -x ".venv/bin/python3" ]; then
  PY=".venv/bin/python3"
fi
exec "$PY" hooks/mention_watch.py
