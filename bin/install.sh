#!/usr/bin/env bash
# Install muse-telegram's Python environment into .venv
set -eu
cd "$(dirname "$0")/.."
python3 -c 'import sys; assert sys.version_info >= (3, 10), "Python 3.10+ required"'
if [ ! -x ".venv/bin/python3" ]; then
  python3 -m venv .venv
fi
.venv/bin/python3 -m pip install --upgrade pip >/dev/null
.venv/bin/python3 -m pip install -r requirements.txt
mkdir -p state/incoming generated
echo "OK: installed. Next: python3 bin/connect-telegram.py (see SETUP.md)"
