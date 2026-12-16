#!/usr/bin/env python3
"""Append one reply (or a JSON array of replies) to the outbox.

Reads JSON from stdin, validates the basic shape, and appends under
the reply lock. The monitor does the final validation and sending.
This is the worker's one write; see PROTOCOL.md.

Example:
  echo '{"item":"123","chat_id":456,"text":"hello"}' | python3 bin/outbox-append.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import OUTBOX_PATH, atomic_write_json, read_json, reply_lock  # noqa: E402


def shape_problem(item) -> str | None:
    if not isinstance(item, dict):
        return "item is not a JSON object"
    if item.get("chat_id") is None:
        return "chat_id is required"
    if not item.get("standalone") and not item.get("item"):
        return "item (the queue message_id being answered) is required"
    if (not item.get("silent") and not item.get("text")
            and not item.get("parts") and not item.get("attachments")):
        return "nothing to send: give text, parts, attachments, or silent:true"
    if item.get("attachments") is not None and not isinstance(item["attachments"], list):
        return "attachments must be a list of file paths"
    return None


def main() -> int:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"refused: stdin is not valid JSON ({exc})", file=sys.stderr)
        return 2
    items = data if isinstance(data, list) else [data]
    for item in items:
        problem = shape_problem(item)
        if problem:
            print(f"refused: {problem}", file=sys.stderr)
            return 2
    with reply_lock():
        outbox = read_json(OUTBOX_PATH, [])
        outbox.extend(items)
        atomic_write_json(OUTBOX_PATH, outbox)
    print(f"appended {len(items)} item(s) to the outbox")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
