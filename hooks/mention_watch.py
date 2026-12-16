#!/usr/bin/env python3
"""Wake hook: hand open queue items to a Muse worker, once each.

Poll this every few seconds from the agent runtime (see SETUP.md).
If there is work, it prints one JSON payload {"count": n, "items": [...]}
to stdout and leases those items for 10 minutes so a second worker
never redoes them; an item still open after its lease is handed out
again. If there is no work it prints nothing and exits 0.

It also revives a dead watchdog/monitor (tmux session) so a crashed
bot comes back even between watchdog checks.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common import (  # noqa: E402
    LEASES_PATH, OUTBOX_PATH, QUEUE_PATH, WATCHDOG_PID_PATH,
    atomic_write_json, pid_alive, read_json, reply_lock,
)

LEASE_SECONDS = 600


def revive_if_dead() -> None:
    if pid_alive(WATCHDOG_PID_PATH):
        return
    # Start the watchdog in a detached tmux session if tmux exists.
    try:
        subprocess.run(
            ["tmux", "new-session", "-d", "-s", "muse-telegram",
             f"cd {ROOT} && bash watchdog.sh"],
            check=False, capture_output=True, timeout=10)
    except Exception:
        pass


def main() -> int:
    revive_if_dead()
    now = time.time()
    with reply_lock():
        queue = read_json(QUEUE_PATH, [])
        outbox = read_json(OUTBOX_PATH, [])
        leases: dict = read_json(LEASES_PATH, {})
        answered = {str(o.get("item")) for o in outbox if o.get("item")}
        open_items = []
        for item in queue:
            mid = str(item.get("message_id"))
            if mid in answered:
                continue
            if leases.get(mid, 0) > now:
                continue
            open_items.append(item)
        if not open_items:
            return 0
        for item in open_items:
            leases[str(item["message_id"])] = now + LEASE_SECONDS
        # Prune leases for items no longer queued.
        queued_ids = {str(q.get("message_id")) for q in queue}
        leases = {k: v for k, v in leases.items() if k in queued_ids}
        atomic_write_json(LEASES_PATH, leases)
    payload = {"count": len(open_items), "items": open_items}
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
