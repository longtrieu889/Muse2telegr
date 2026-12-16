# SETTINGS.md: muse-telegram configuration

All settings live in `config.json` in the package dir (mode 600,
gitignored — it contains the bot token). Edit it, then restart the
monitor (`tmux kill-session -t muse-telegram` and start it again, or
`systemctl --user restart muse-telegram`). `config.example.json`
shows the shape with placeholder values; never put a real token in it.

| Key | Default | Meaning |
| --- | --- | --- |
| `bot_token` | — (required) | Telegram bot token from @BotFather. Secret. |
| `allowed_chat_id` | — (required) | The chat(s) the bot answers: one id, several separated by commas (`"111,222"`), or a JSON list. Every other chat is ignored. |
| `bot_name` | `"Muse"` | Name recorded for the bot's own messages in history. |
| `chunk_chars` | `4000` | Outgoing texts longer than this are split into multiple messages (Telegram's own cap is 4096). |
| `max_document_mb` | `50` | Files larger than this are refused with a clear error. 50 is the Bot API `sendDocument` cap; raising it will not make Telegram accept bigger files. |
| `poll_timeout_seconds` | `3` | `getUpdates` long-poll timeout. Small values make outbox replies snappier; the monitor also processes the outbox between polls. |
| `download_media` | `true` | Download incoming photos/videos/files to `state/incoming/<message_id>/` for the worker. Bot API download cap is 20MB. |
| `send_typing` | `true` | Show "typing…" in the chat while a message waits for the worker. |
| `history_size` | `8` | How many recent messages each queue item carries as context. |

Environment override: `MUSE_TELEGRAM_CONFIG=/path/to/config.json`
points every script at a different config file (useful for tests or
running a second bot from one checkout — with its own token and chat).

Changing the token or chat: rerun
`bin/connect-telegram.py --token-file <file> --chat-id <id>`; it
validates and rewrites `config.json` safely. One bot token must be
polled by exactly one monitor — use a separate bot per machine.
