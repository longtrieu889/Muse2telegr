#!/usr/bin/env python3
"""Health check for muse-telegram. Prints OK / NOTE / PROBLEM lines.

  python3 bin/doctor.py              # full check (network, no message sent)
  python3 bin/doctor.py --no-network # local checks only
  python3 bin/doctor.py --send-test  # also send "Muse Telegram online!"
"""
from __future__ import annotations

import argparse
import os
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import (  # noqa: E402
    CONFIG_PATH, MONITOR_PID_PATH, OUTBOX_PATH, QUEUE_PATH, STATE_DIR,
    WATCHDOG_PID_PATH, heartbeat_age, load_config, pid_alive, read_json,
)
from telegram_api import TelegramClient, TelegramError  # noqa: E402

problems = 0


def ok(msg: str) -> None:
    print(f"OK: {msg}")


def note(msg: str) -> None:
    print(f"NOTE: {msg}")


def problem(msg: str) -> None:
    global problems
    problems += 1
    print(f"PROBLEM: {msg}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-network", action="store_true")
    ap.add_argument("--send-test", action="store_true",
                    help='send exactly one "Muse Telegram online!" message')
    args = ap.parse_args()

    if sys.version_info >= (3, 10):
        ok(f"Python {sys.version.split()[0]}")
    else:
        problem(f"Python {sys.version.split()[0]} is too old; need 3.10+")
    try:
        import requests  # noqa: F401
        ok("requests is installed")
    except ImportError:
        problem("requests is missing; run bash bin/install.sh")

    cfg = None
    if not CONFIG_PATH.exists():
        problem(f"no config at {CONFIG_PATH}; run bin/connect-telegram.py")
    else:
        mode = stat.S_IMODE(CONFIG_PATH.stat().st_mode)
        if mode == 0o600:
            ok("config.json exists with mode 600")
        else:
            problem(f"config.json mode is {oct(mode)}, must be 600 "
                    f"(chmod 600 {CONFIG_PATH})")
        try:
            cfg = load_config()
            ok("config has bot_token and allowed_chat_id")
        except Exception as exc:
            problem(f"config invalid: {exc}")

    for path, label in ((QUEUE_PATH, "reply_queue.json"),
                        (OUTBOX_PATH, "reply_outbox.json")):
        if not path.exists():
            note(f"{label} does not exist yet (monitor creates it on start)")
        elif isinstance(read_json(path, None), list):
            ok(f"{label} parses ({len(read_json(path, []))} item(s))")
        else:
            problem(f"{label} does not parse as a JSON array")

    pid = pid_alive(MONITOR_PID_PATH)
    if pid:
        ok(f"monitor is running (pid {pid})")
    else:
        problem("monitor is not running; start it with bash watchdog.sh "
                "(see SETUP.md for tmux/systemd)")
    wpid = pid_alive(WATCHDOG_PID_PATH)
    if wpid:
        ok(f"watchdog is running (pid {wpid})")
    else:
        note("watchdog pid not found; if you run the monitor directly, "
             "nothing restarts it after a crash")
    age = heartbeat_age()
    if age is None:
        note("no monitor heartbeat yet")
    elif age < 30:
        ok(f"monitor heartbeat is fresh ({age:.0f}s old)")
    else:
        problem(f"monitor heartbeat is stale ({age:.0f}s old); "
                "the monitor may be stuck — check state/monitor.log")

    if cfg and not args.no_network:
        client = TelegramClient(cfg["bot_token"])
        try:
            me = client.get_me()
            ok(f"Telegram accepts the token (bot @{me.get('username')})")
        except TelegramError as exc:
            problem(f"getMe failed: {exc}")
            me = None
        if me:
            for cid in cfg["allowed_chat_ids"]:
                try:
                    chat = client.get_chat(cid)
                    ok(f"allowed chat {cid} is reachable "
                       f"(type={chat.get('type')})")
                except TelegramError as exc:
                    problem(f"allowed chat {cid} unreachable: {exc}. Open "
                            "the bot in Telegram and send /start, then "
                            "rerun doctor.")
            if args.send_test:
                try:
                    sent = client.send_message(cfg["allowed_chat_id"],
                                               "Muse Telegram online!")
                    ok(f'test message sent: "Muse Telegram online!" '
                       f"(message_id {sent.get('message_id')})")
                except TelegramError as exc:
                    problem(f"test message failed: {exc}")
    elif args.send_test:
        problem("--send-test needs a valid config and network")

    if problems:
        print(f"{problems} problem(s) found.")
        return 1
    print("All good.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
