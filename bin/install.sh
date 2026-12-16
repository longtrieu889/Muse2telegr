#!/usr/bin/env bash
# Install muse-telegram's Python environment into .venv, then connect
# the bot: if there is no config.json yet and this is an interactive
# terminal, it prompts for BOT_TOKEN + ALLOWED_CHAT_ID right here.
set -eu
cd "$(dirname "$0")/.."
python3 -c 'import sys; assert sys.version_info >= (3, 10), "Python 3.10+ required"'
if [ ! -x ".venv/bin/python3" ]; then
  python3 -m venv .venv
fi
.venv/bin/python3 -m pip install --upgrade pip >/dev/null
.venv/bin/python3 -m pip install -r requirements.txt
mkdir -p state/incoming generated
echo "OK: Python environment installed (.venv)."

if [ -f "config.json" ]; then
  echo "config.json already exists (bot already connected), skipping token prompt."
  echo "Start the bot:  tmux new-session -d -s muse-telegram 'bash watchdog.sh'"
  echo "Health check:   .venv/bin/python3 bin/doctor.py"
  exit 0
fi

if [ ! -t 0 ]; then
  echo "No config.json yet. To connect your bot, run this in a terminal:"
  echo "  .venv/bin/python3 bin/connect-telegram.py"
  echo "It prompts for BOT_TOKEN and ALLOWED_CHAT_ID (press Enter at the"
  echo "chat ID prompt and send /start to the bot to auto-detect it)."
  echo "See SETUP.md."
  exit 0
fi

echo
echo "Now let's connect your Telegram bot:"
.venv/bin/python3 bin/connect-telegram.py --interactive

echo
printf 'Start the bot now in tmux and send a "Muse Telegram online!" test message? [Y/n] '
read -r answer || answer=""
case "$answer" in
  n|N|no|No|NO)
    echo "OK, bot not started. When you're ready:"
    echo "  tmux new-session -d -s muse-telegram 'bash watchdog.sh'"
    echo "  .venv/bin/python3 bin/doctor.py --send-test"
    ;;
  *)
    if tmux has-session -t muse-telegram 2>/dev/null; then
      echo "tmux session muse-telegram is already running."
    else
      tmux new-session -d -s muse-telegram "cd \"$PWD\" && bash watchdog.sh"
      echo "OK: bot is running in the background (tmux session muse-telegram)."
    fi
    sleep 2
    .venv/bin/python3 bin/doctor.py --send-test
    ;;
esac
echo
echo "Last step so Muse answers Telegram messages: register the 5-second"
echo "wake hook as described in SETUP.md section 6."
