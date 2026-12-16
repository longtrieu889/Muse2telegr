#!/usr/bin/env python3
"""Connect muse-telegram to a Telegram bot.

The token never travels in a shell argument (arguments show in the
process list) and is never printed. Put it in a file and pass the
file; this script reads it, deletes the file, validates the bot with
getMe, and writes config.json with mode 600.

Examples:
  # first setup (token pasted into a file by your Muse / editor):
  python3 bin/connect-telegram.py --token-file /tmp/token --chat-id 123456789

  # or one JSON setup file {"bot_token": "...", "allowed_chat_id": 123}:
  python3 bin/connect-telegram.py --setup-file /tmp/setup.json

  # don't know your chat id? Message the bot once, then:
  python3 bin/connect-telegram.py --token-file /tmp/token --discover-chat

  # re-validate an existing config without changing it:
  python3 bin/connect-telegram.py --verify
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import CONFIG_PATH, load_config, write_config  # noqa: E402
from telegram_api import TelegramClient, TelegramError  # noqa: E402


def read_and_delete(path: str) -> str:
    p = Path(os.path.expanduser(path))
    try:
        return p.read_text(encoding="utf-8")
    finally:
        try:
            p.unlink()
        except FileNotFoundError:
            pass


def discover_chat(client: TelegramClient, seconds: int = 60) -> int:
    print("Message your bot on Telegram now (send /start). Waiting...")
    offset = None
    deadline = time.time() + seconds
    seen: dict[int, str] = {}
    while time.time() < deadline:
        updates = client.get_updates(offset, timeout=10)
        for update in updates:
            offset = int(update["update_id"]) + 1
            msg = update.get("message") or {}
            chat = msg.get("chat") or {}
            if chat.get("id") is not None:
                who = (msg.get("from") or {}).get("first_name") or "?"
                seen[int(chat["id"])] = who
        if seen:
            break
    if not seen:
        print("PROBLEM: no message arrived. Open the bot in Telegram, "
              "send /start, then run this again.")
        return 5
    for chat_id, who in seen.items():
        print(f"chat_id {chat_id} (from {who})")
    print("Re-run with --chat-id <the id above> to finish setup.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--token-file", help="file containing only the bot token (deleted after reading)")
    ap.add_argument("--setup-file", help='JSON file {"bot_token": ..., "allowed_chat_id": ...} (deleted after reading)')
    ap.add_argument("--chat-id", type=int, help="the one chat id the bot answers")
    ap.add_argument("--bot-name", default="Muse", help="display name used in history/settings")
    ap.add_argument("--discover-chat", action="store_true",
                    help="wait for a message to the bot and print its chat id")
    ap.add_argument("--verify", action="store_true",
                    help="validate the existing config.json and exit")
    args = ap.parse_args()

    if args.verify:
        try:
            cfg = load_config()
            client = TelegramClient(cfg["bot_token"])
            me = client.get_me()
            chat = client.get_chat(cfg["allowed_chat_id"])
        except Exception as exc:
            print(f"PROBLEM: {exc}")
            return 3
        print(f"OK: bot @{me.get('username')} connected; "
              f"allowed chat type={chat.get('type')}")
        return 0

    token = None
    chat_id = args.chat_id
    if args.setup_file:
        raw = read_and_delete(args.setup_file)
        try:
            data = json.loads(raw)
            token = str(data["bot_token"]).strip()
            chat_id = int(data["allowed_chat_id"])
        except Exception:
            print("PROBLEM: setup file must be JSON with bot_token and allowed_chat_id")
            return 2
    elif args.token_file:
        token = read_and_delete(args.token_file).strip()
    else:
        ap.error("give --token-file, --setup-file, or --verify")

    if not token or ":" not in token:
        print("PROBLEM: that does not look like a bot token. "
              "Copy it again from @BotFather and retry.")
        return 2

    client = TelegramClient(token)
    try:
        me = client.get_me()
    except TelegramError as exc:
        print(f"PROBLEM: Telegram rejected the token or is unreachable: {exc}")
        return 3
    print(f"OK: token belongs to bot @{me.get('username')}")

    if args.discover_chat:
        return discover_chat(client)
    if chat_id is None:
        print("PROBLEM: --chat-id is required (or use --discover-chat). "
              "Nothing was saved.")
        return 2

    cfg: dict = {}
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    cfg.update({
        "bot_token": token,
        "allowed_chat_id": int(chat_id),
        "bot_name": args.bot_name,
    })
    cfg.setdefault("chunk_chars", 4000)
    cfg.setdefault("max_document_mb", 50)
    cfg.setdefault("poll_timeout_seconds", 3)
    cfg.setdefault("download_media", True)
    cfg.setdefault("send_typing", True)
    write_config(cfg)
    print(f"OK: wrote {CONFIG_PATH} (mode 600). It is gitignored; never commit it.")
    try:
        chat = client.get_chat(int(chat_id))
        print(f"OK: allowed chat is reachable (type={chat.get('type')}).")
    except TelegramError as exc:
        print(f"NOTE: getChat failed ({exc}). If you have never messaged "
              "the bot, open it in Telegram and send /start first.")
    print("Next: bash watchdog.sh   (or see SETUP.md for tmux/systemd)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
