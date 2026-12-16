#!/usr/bin/env python3
"""Send a standalone message/file to the allowed Telegram chat.

Goes through the outbox (the monitor sends it), so the token stays
with the monitor. Owner/manual use; the worker answers queue items
with bin/outbox-append.py instead.

  python3 bin/telegram-send.py "hello"
  python3 bin/telegram-send.py --file /path/to/video.mp4 "caption text"

Files are sent with sendDocument (original quality). Files over
50MB are refused here with a clear error; nothing is compressed.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import (  # noqa: E402
    OUTBOX_PATH, atomic_write_json, load_config, read_json, reply_lock,
)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("text", nargs="*", help="message text")
    ap.add_argument("--file", action="append", default=[],
                    help="file to send as a document (repeatable)")
    args = ap.parse_args()
    text = " ".join(args.text).strip()
    if not text and not args.file:
        ap.error("give message text and/or --file")
    cfg = load_config()
    limit = int(cfg.get("max_document_mb") or 50) * 1024 * 1024
    attachments = []
    for path in args.file:
        p = Path(os.path.expanduser(path))
        if not p.is_file():
            print(f"error: file not found: {path}", file=sys.stderr)
            return 2
        if p.stat().st_size > limit:
            print(f"error: {path} is {p.stat().st_size} bytes, over the "
                  f"{limit} byte (50MB) sendDocument limit; not sent, "
                  "not compressed", file=sys.stderr)
            return 2
        attachments.append(str(p.resolve()))
    item = {"standalone": True, "chat_id": cfg["allowed_chat_id"],
            "text": text, "attachments": attachments}
    with reply_lock():
        outbox = read_json(OUTBOX_PATH, [])
        outbox.append(item)
        atomic_write_json(OUTBOX_PATH, outbox)
    print("queued for the monitor to send")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
