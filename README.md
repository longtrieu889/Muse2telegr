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

```bash
bash bin/install.sh
# create a bot with @BotFather, message it once, then:
python3 bin/connect-telegram.py --token-file /tmp/token --discover-chat
python3 bin/connect-telegram.py --token-file /tmp/token --chat-id <your chat id>
tmux new-session -d -s muse-telegram 'bash watchdog.sh'
.venv/bin/python3 bin/doctor.py --send-test
```

Full guide: [SETUP.md](SETUP.md). Settings: [SETTINGS.md](SETTINGS.md).
File contract: [PROTOCOL.md](PROTOCOL.md). Worker instructions:
[worker-prompt.md](worker-prompt.md).

## Security

- The bot answers **only** `allowed_chat_id` from `config.json`;
  every other chat is ignored completely.
- `config.json` holds the bot token: mode 600, listed in `.gitignore`,
  never commit it. The token is never printed or logged, and outgoing
  payloads containing it are refused.
- The worker never holds the token; it only appends replies to the
  outbox, and the monitor validates chat, queue item, and file size
  (over 50MB is refused with a clear error, never compressed).
- Long texts are split into ≤4,000-character messages automatically.
