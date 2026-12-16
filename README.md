# muse-telegram

Put your Muse on Telegram: a private bot that only answers **one**
configured chat, receives text / photos / videos / files, queues each
message for a Muse worker session, and sends the worker's replies back
(files as documents, original quality, up to 50MB).

Architecture mirrors the muse-discord idea — a deterministic,
always-on **monitor** holding the bot token, a JSON **queue/outbox**
file contract, a **wake hook** that hands work to an LLM worker, a
**watchdog** that restarts the monitor, and a **doctor** health check —
but the transport is the Telegram Bot API with long-polling
(`getUpdates`, no webhook), and there is no Discord code at all.

```
Telegram  <--getUpdates/sendMessage/sendDocument-->  monitor.py
                                                        |  ^
                                          reply_queue.json  reply_outbox.json
                                                        v  |
                              hooks/mention-watch.sh -> Muse worker
```

## Quick start

First create a bot with @BotFather on Telegram (`/newbot`) and keep
the token it gives you. Then:

```bash
git clone https://github.com/longtrieu889/Muse2telegr ~/muse-telegram
cd ~/muse-telegram
bash bin/install.sh
```

`install.sh` sets up the Python environment, then walks you through
connecting the bot: it prompts for your **BOT_TOKEN** (hidden input)
and your **ALLOWED_CHAT_ID** — don't know your chat ID? Just press
Enter, send `/start` to your bot, and it picks the ID up
automatically. Finally it offers to start the bot in tmux and send a
"Muse Telegram online!" test message (default: yes).

Already installed, or need to reconnect? Run the guided setup any
time with `.venv/bin/python3 bin/connect-telegram.py` (no arguments).

Full guide: [SETUP.md](SETUP.md). Settings: [SETTINGS.md](SETTINGS.md).
File contract: [PROTOCOL.md](PROTOCOL.md). Worker instructions:
[worker-prompt.md](worker-prompt.md).

## Security

- The bot answers **only** the chat id(s) in `allowed_chat_id` from
  `config.json` — one id, or several accounts separated by commas
  (`"111,222"`) / as a JSON list;
  every other chat is ignored completely.
- `config.json` holds the bot token: mode 600, listed in `.gitignore`,
  never commit it. The token is never printed or logged, and outgoing
  payloads containing it are refused.
- The worker never holds the token; it only appends replies to the
  outbox, and the monitor validates chat, queue item, and file size
  (over 50MB is refused with a clear error, never compressed).
- Long texts are split into ≤4,000-character messages automatically.
