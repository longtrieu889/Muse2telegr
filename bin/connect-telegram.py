#!/usr/bin/env python3
"""Connect muse-telegram to a Telegram bot.

Run with no arguments (or --interactive) for the guided setup: it
prompts for the BOT_TOKEN (hidden input, never a shell argument)
and the ALLOWED_CHAT_ID. Don't know your chat ID? Just press Enter
and it waits for you to message /start to the bot, picks the chat
ID up automatically, and finishes setup in the same run.

The token never travels in a shell argument (arguments show in the
process list) and is never printed. Automation modes for Muse are
unchanged:

  # token pasted into a file (deleted after reading):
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
import getpass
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


def wait_for_first_chat(client: TelegramClient, seconds: int = 180) -> int | None:
    """Wait for the first message to the bot; return its chat_id."""
    offset = None
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            updates = client.get_updates(offset, timeout=10)
        except TelegramError:
            time.sleep(2)
            continue
        for update in updates:
            offset = int(update["update_id"]) + 1
            msg = update.get("message") or {}
            chat = msg.get("chat") or {}
            if chat.get("id") is not None:
                return int(chat["id"])
    return None


def discover_chat(client: TelegramClient, seconds: int = 60) -> int:
    print("Message your bot on Telegram now (send /start). Waiting...")
    chat_id = wait_for_first_chat(client, seconds=seconds)
    if chat_id is None:
        print("PROBLEM: no message arrived. Open the bot in Telegram, "
              "send /start, then run this again.")
        return 5
    print(f"chat_id {chat_id}")
    print("Re-run with --chat-id <the id above> to finish setup.")
    return 0


def save_config(token: str, chat_id: int, bot_name: str,
                client: TelegramClient) -> int:
    cfg: dict = {}
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    cfg.update({
        "bot_token": token,
        "allowed_chat_id": int(chat_id),
        "bot_name": bot_name,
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


def prompt_token() -> str:
    prompt = "Enter BOT_TOKEN (paste the token @BotFather gave you, input is hidden): "
    if sys.stdin.isatty():
        return getpass.getpass(prompt).strip()
    # No terminal (pipe/test): read straight from stdin.
    return input(prompt).strip()


def interactive(bot_name: str) -> int:
    print("=== Connect a Telegram bot to muse-telegram ===")
    print("No bot yet? Open Telegram, chat with @BotFather, send /newbot,")
    print("pick a name and username, and BotFather replies with the BOT_TOKEN.")
    print("Use a separate bot per machine/Muse; never share one token.\n")
    try:
        token = prompt_token()
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled, nothing was saved.")
        return 2
    if not token or ":" not in token:
        print("PROBLEM: that does not look like a bot token. "
              "Copy it again from @BotFather and retry. Nothing was saved.")
        return 2

    client = TelegramClient(token)
    try:
        me = client.get_me()
    except TelegramError as exc:
        print(f"PROBLEM: Telegram rejected the token or is unreachable: {exc}")
        print("Check the token from @BotFather and retry. Nothing was saved.")
        return 3
    username = me.get("username")
    print(f"OK: token belongs to bot @{username}")

    chat_id: int | None = None
    while chat_id is None:
        try:
            raw = input(
                "Enter ALLOWED_CHAT_ID (your chat ID; if you don't know it, "
                "just press Enter and I'll wait for you to send /start to "
                "the bot and pick it up automatically): "
            ).strip()
        except (EOFError, KeyboardInterrupt):
            print("\nCancelled, nothing was saved.")
            return 2
        if not raw:
            print(f"Open Telegram and send /start to @{username}. "
                  "Waiting (up to 180 seconds)...")
            chat_id = wait_for_first_chat(client, seconds=180)
            if chat_id is None:
                print("PROBLEM: no message arrived at the bot. "
                      "Send /start to the bot, then run this again. "
                      "Nothing was saved.")
                return 5
            print(f"OK: picked up your chat ID: {chat_id}")
        else:
            try:
                chat_id = int(raw)
            except ValueError:
                print("Chat ID must be a whole number, please try again.")
    return save_config(token, chat_id, bot_name, client)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--interactive", action="store_true",
                    help="guided setup: prompt for token and chat ID "
                         "(also the default when run with no arguments)")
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

    if args.interactive or not (args.token_file or args.setup_file):
        return interactive(args.bot_name)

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
        print("PROBLEM: --chat-id is required (or use --discover-chat, or run "
              "with no arguments for guided setup). Nothing was saved.")
        return 2
    return save_config(token, chat_id, args.bot_name, client)


if __name__ == "__main__":
    raise SystemExit(main())
