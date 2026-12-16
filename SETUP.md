# SETUP.md: installing muse-telegram

## 1. Get the code and install

```bash
git clone https://github.com/longtrieu889/Muse2telegr ~/muse-telegram
cd ~/muse-telegram
bash bin/install.sh
```

`install.sh` creates `.venv`, installs `requests`, and — when run
in an interactive terminal with no `config.json` yet — immediately
walks you through connecting the bot (section 3): it prompts for
your BOT_TOKEN and ALLOWED_CHAT_ID, then offers to start the bot in
tmux and send a test message. Create the bot first (section 2) so
you have the token ready.

Requires Python 3.10+. Scripts below say `python3`; if `.venv` exists
(the normal case), use `.venv/bin/python3`.

## 2. Create the Telegram bot (owner, ~2 minutes)

1. Open Telegram, chat with **@BotFather**, send `/newbot`, pick a
   name and username. BotFather replies with the **bot token**.
2. Open your new bot and send it `/start` (so it is allowed to message
   you back).
3. Give the token to your Muse (or paste it into a file yourself).
   It is the bot's password: it must never go in a shell argument,
   a commit, or a chat log beyond the paste itself.

## 3. Connect

The guided way (what `install.sh` runs for you): just run the
connect script with no arguments and answer its prompts.

```bash
.venv/bin/python3 bin/connect-telegram.py
```

It asks for your **BOT_TOKEN** first (hidden input — the characters
don't show, and the token never travels in a shell argument), checks
it with `getMe`, then asks for your **ALLOWED_CHAT_ID**. Don't know
your chat ID? Press Enter, send `/start` to your bot on Telegram,
and the script picks the ID up automatically and finishes setup in
the same run. It writes `config.json` (mode 600, gitignored) and
checks the chat is reachable.

Automation modes (for Muse setting this up for you) still work.
Write the token, exactly as pasted, into a file with a file-writing
tool (never `echo` it in a shell command — commands show in the
process list), then:

```bash
# don't know your chat id yet? This waits for you to message the bot
# and prints the chat id:
.venv/bin/python3 bin/connect-telegram.py --token-file /tmp/token --discover-chat

# write the token to the file again (connect deletes it after reading):
.venv/bin/python3 bin/connect-telegram.py --token-file /tmp/token --chat-id <your chat id>
```

`--verify` re-checks an existing config without changing it.

## 4. Start it (watchdog keeps it alive)

Pick one:

```bash
# tmux (simplest; survives logout, not reboot):
tmux new-session -d -s muse-telegram 'cd ~/muse-telegram && bash watchdog.sh'

# nohup:
cd ~/muse-telegram && nohup bash watchdog.sh >/dev/null 2>&1 &

# systemd user service (survives reboot; edit paths in the unit first):
cp systemd/muse-telegram.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now muse-telegram
loginctl enable-linger "$USER"   # optional: run without login
```

`watchdog.sh` restarts `monitor.py` with backoff whenever it dies.
Logs: `state/monitor.log`. Stop: `tmux kill-session -t muse-telegram`
(or `systemctl --user stop muse-telegram`).

## 5. Prove it

```bash
.venv/bin/python3 bin/doctor.py             # checks everything, sends nothing
.venv/bin/python3 bin/doctor.py --send-test # also sends "Muse Telegram online!"
```

Fix any `PROBLEM:` line and rerun until it ends with "All good."

## 6. Connect the Muse worker (one manual step)

The monitor alone only queues messages and sends replies; a Muse
worker session must answer them. This step is manual because it
depends on your agent runtime:

Register a poll/hook in your runtime:

| Script | Every | Deliver to | Wake prompt |
| --- | --- | --- | --- |
| `hooks/mention-watch.sh` | 5 s | a dedicated worker chat (not the main chat) | `You are muse-telegram's reply worker. Read <pkg>/worker-prompt.md and follow it exactly; the wake payload below is this run's work.` |

The hook prints a JSON payload `{"count": n, "items": [...]}` only
when messages are waiting (and revives a dead watchdog/monitor). A
runtime without hooks can poll `state/reply_queue.json` itself and
follow PROTOCOL.md — the files are the contract.

Until this step is done, messages you send the bot are queued safely
in `state/reply_queue.json` but nobody answers them.

## Using it on another machine

Clone the repo there, run `bash bin/install.sh`, then step 3 with
that machine's token/chat (use a **separate bot per machine** — two
monitors polling one bot token will steal each other's updates).
`config.json` is never in git; each machine writes its own.

## Troubleshooting

- `doctor.py` says the allowed chat is unreachable: open the bot in
  Telegram and send `/start`, then rerun.
- Bot silent but doctor is green: the worker hook (step 6) is not
  registered, or the worker is not appending to the outbox. Check
  `state/reply_queue.json` (waiting work) and
  `state/reply_outbox.rejected.json` (refused replies, with reasons).
- Monitor keeps restarting: read `state/monitor.log`. Exit code 3 =
  Telegram rejected the token (reset it in @BotFather and reconnect).
- A file reply was refused as too large: `sendDocument` caps at
  50MB. muse-telegram never compresses to fit; send a smaller file
  or a link instead.
- Incoming files over 20MB cannot be downloaded through the Bot API;
  the queue item records the error instead of a path.
