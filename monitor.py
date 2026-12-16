#!/usr/bin/env python3
"""muse-telegram monitor: the always-on, deterministic half.

Long-polls the Telegram Bot API (getUpdates, no webhook), accepts
messages only from the one configured chat, downloads attachments,
and appends work items to state/reply_queue.json for a Muse worker.
It sends whatever the worker appends to state/reply_outbox.json.
The monitor alone holds the bot token; the worker never sees it.
See PROTOCOL.md for the file contract.
"""
from __future__ import annotations

import logging
import os
import re
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    INCOMING_DIR, MONITOR_PID_PATH, OUTBOX_PATH, QUEUE_PATH, REJECTED_PATH,
    STATE_DIR, STATE_PATH, atomic_write_json, load_config, read_json,
    reply_lock, touch_heartbeat,
)
from telegram_api import TelegramClient, TelegramError, is_allowed_chat  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("monitor")

MAX_RETRIES = 3
_stop = False


def _handle_signal(signum, _frame):  # noqa: ANN001
    global _stop
    log.info("received signal %s, stopping", signum)
    _stop = True


def safe_filename(name: str, fallback: str) -> str:
    base = os.path.basename(name or "") or fallback
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._") or fallback
    return base[:120]


class Monitor:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.allowed_chat_ids = list(
            cfg.get("allowed_chat_ids") or [cfg["allowed_chat_id"]])
        self.allowed_chat_id = int(self.allowed_chat_ids[0])
        self.client = TelegramClient(cfg["bot_token"])
        self.chunk_chars = int(cfg.get("chunk_chars") or 4000)
        self.max_document_bytes = int(cfg.get("max_document_mb") or 50) * 1024 * 1024
        self.poll_timeout = max(1, int(cfg.get("poll_timeout_seconds") or 3))
        self.state: dict[str, Any] = read_json(STATE_PATH, {})
        self.state.setdefault("offset", None)
        self.state.setdefault("processed_message_ids", [])
        self.state.setdefault("replied_message_ids", [])
        self.state.setdefault("history", [])
        self._last_typing = 0.0

    # -- state ----------------------------------------------------------
    def save_state(self) -> None:
        # Keep id lists bounded.
        for key in ("processed_message_ids", "replied_message_ids"):
            self.state[key] = self.state[key][-1000:]
        atomic_write_json(STATE_PATH, self.state)

    # -- incoming -------------------------------------------------------
    def extract_attachments(self, msg: dict) -> list[dict]:
        """Describe attachments on a message (not yet downloaded)."""
        found: list[dict] = []
        if msg.get("photo"):
            largest = max(msg["photo"], key=lambda p: p.get("file_size") or 0)
            found.append({"kind": "photo", "file_id": largest["file_id"],
                          "file_name": "photo.jpg", "content_type": "image/jpeg",
                          "file_size": largest.get("file_size")})
        for kind in ("video", "animation", "document", "audio", "voice",
                     "video_note", "sticker"):
            obj = msg.get(kind)
            if not obj:
                continue
            ext = {"video": "mp4", "animation": "mp4", "audio": "mp3",
                   "voice": "ogg", "video_note": "mp4",
                   "sticker": "webp"}.get(kind, "bin")
            found.append({
                "kind": kind,
                "file_id": obj["file_id"],
                "file_name": obj.get("file_name") or f"{kind}.{ext}",
                "content_type": obj.get("mime_type"),
                "file_size": obj.get("file_size"),
            })
        return found

    def download_attachments(self, message_id: int,
                             attachments: list[dict]) -> list[dict]:
        media: list[dict] = []
        if not self.cfg.get("download_media", True):
            return [{**a, "path": None} for a in attachments]
        dest_dir = INCOMING_DIR / str(message_id)
        for att in attachments:
            entry = {k: att.get(k) for k in
                     ("kind", "file_name", "content_type", "file_size")}
            entry["path"] = None
            try:
                info = self.client.get_file(att["file_id"])
                file_path = info.get("file_path")
                if not file_path:
                    raise TelegramError("getFile returned no file_path")
                name = safe_filename(att["file_name"], f"{att['kind']}.bin")
                dest = dest_dir / name
                if dest.exists():
                    stem, suffix = dest.stem, dest.suffix
                    dest = dest_dir / f"{stem}-{att['file_id'][-6:]}{suffix}"
                self.client.download_file(file_path, str(dest))
                entry["path"] = str(dest)
                entry["file_size"] = dest.stat().st_size
            except TelegramError as exc:
                # e.g. files over the Bot API's 20MB download cap.
                entry["error"] = str(exc)
                log.warning("attachment download failed for message %s: %s",
                            message_id, exc)
            media.append(entry)
        return media

    def handle_message(self, msg: dict) -> None:
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        if not is_allowed_chat(chat_id, self.allowed_chat_ids):
            # Strict allowlist: ignore every other chat completely.
            log.info("ignored message from non-allowed chat")
            return
        message_id = int(msg["message_id"])
        if message_id in self.state["processed_message_ids"]:
            return
        author = msg.get("from") or {}
        content = msg.get("text") or msg.get("caption") or ""
        attachments = self.extract_attachments(msg)
        media = self.download_attachments(message_id, attachments) if attachments else []
        reply_to = None
        if msg.get("reply_to_message"):
            r = msg["reply_to_message"]
            reply_to = {
                "message_id": r.get("message_id"),
                "author": (r.get("from") or {}).get("first_name"),
                "content": r.get("text") or r.get("caption") or "",
            }
        item = {
            "message_id": str(message_id),
            "chat_id": int(chat_id),
            "kind": "dm",
            "author": author.get("first_name") or author.get("username") or "owner",
            "author_id": author.get("id"),
            "content": content,
            "timestamp": datetime.fromtimestamp(
                msg.get("date") or time.time(), tz=timezone.utc).isoformat(),
            "media": media,
            "reply_to": reply_to,
            "history": list(self.state["history"])[-int(self.cfg.get("history_size") or 8):],
            "queued_at": time.time(),
        }
        with reply_lock():
            queue = read_json(QUEUE_PATH, [])
            if not any(q.get("message_id") == item["message_id"] for q in queue):
                queue.append(item)
                atomic_write_json(QUEUE_PATH, queue)
        self.state["processed_message_ids"].append(message_id)
        self.state["history"].append({
            "message_id": message_id, "author": item["author"],
            "text": content[:300], "ts": item["timestamp"],
        })
        self.state["history"] = self.state["history"][-50:]
        self.save_state()
        log.info("queued message %s (text %d chars, %d attachment(s))",
                 message_id, len(content), len(media))
        if self.cfg.get("send_typing", True):
            self.client.send_chat_action(int(chat_id), "typing")
            self._last_typing = time.time()

    def poll_once(self) -> None:
        updates = self.client.get_updates(self.state.get("offset"),
                                          timeout=self.poll_timeout)
        for update in updates:
            self.state["offset"] = int(update["update_id"]) + 1
            msg = update.get("message")
            if msg:
                try:
                    self.handle_message(msg)
                except Exception:  # keep polling; one bad update must not kill us
                    log.exception("failed handling an update; skipping it")
            self.save_state()

    # -- outgoing -------------------------------------------------------
    def validate_outbox_item(self, item: Any, queue: list[dict]) -> Optional[str]:
        """Return a rejection reason, or None if the item may be sent."""
        if not isinstance(item, dict):
            return "outbox item is not an object"
        if not is_allowed_chat(item.get("chat_id"), self.allowed_chat_ids):
            return "chat_id is not an allowed chat"
        text = item.get("text") or ""
        parts = item.get("parts") or []
        attachments = item.get("attachments") or []
        if not item.get("silent") and not text and not parts and not attachments:
            return "nothing to send (no text, parts or attachments)"
        if not item.get("standalone"):
            open_ids = {q.get("message_id") for q in queue}
            if str(item.get("item")) not in open_ids:
                return "item does not name an open queue item"
        for path in attachments:
            p = Path(os.path.expanduser(str(path)))
            if not p.is_file():
                return f"attachment not found: {path}"
            if p.stat().st_size > self.max_document_bytes:
                return (f"attachment too large: {path} is {p.stat().st_size} bytes, "
                        f"limit is {self.max_document_bytes} bytes (50MB); "
                        "not sent, and not compressed")
        token = self.cfg["bot_token"]
        blob = "\n".join([str(text)] + [str(p) for p in parts]
                         + [str(a) for a in attachments])
        if token and token in blob:
            return "refused: payload contains the bot token"
        return None

    def send_outbox_item(self, item: dict) -> None:
        chat_id = int(item["chat_id"])
        reply_to = item.get("reply_to_message_id") or (
            int(item["item"]) if item.get("item") and not item.get("standalone")
            else None)
        attachments = [str(a) for a in (item.get("attachments") or [])]
        texts: list[str] = []
        if item.get("parts"):
            texts = [str(p) for p in item["parts"]]
        elif item.get("text"):
            texts = [str(item["text"])]
        # One attachment + short text: use it as the document caption.
        caption = None
        if len(attachments) == 1 and len(texts) == 1 and len(texts[0]) <= 1024:
            caption = texts[0]
            texts = []
        for i, text in enumerate(texts):
            self.client.send_text_chunked(
                chat_id, text,
                reply_to_message_id=reply_to if i == 0 else None,
                chunk_chars=self.chunk_chars)
        for i, path in enumerate(attachments):
            # sendDocument for everything: original quality, no recompression.
            self.client.send_document(
                chat_id, os.path.expanduser(path),
                caption=caption if i == 0 else None,
                reply_to_message_id=reply_to if (i == 0 and not texts) else None,
                max_bytes=self.max_document_bytes)
        if texts or attachments:
            self.state["history"].append({
                "message_id": None, "author": self.cfg.get("bot_name") or "Muse",
                "text": (texts[0] if texts else f"[{len(attachments)} file(s)]")[:300],
                "ts": datetime.now(tz=timezone.utc).isoformat(),
            })
            self.state["history"] = self.state["history"][-50:]

    def process_outbox(self) -> None:
        with reply_lock():
            outbox = read_json(OUTBOX_PATH, [])
            if not outbox:
                return
            atomic_write_json(OUTBOX_PATH, [])
            queue = read_json(QUEUE_PATH, [])
        settled_items: set[str] = set()
        retry: list[dict] = []
        rejected = read_json(REJECTED_PATH, [])
        for item in outbox:
            reason = self.validate_outbox_item(item, queue)
            if reason:
                log.warning("refused outbox item: %s", reason)
                rejected.append({"item": item, "reason": reason,
                                 "at": datetime.now(tz=timezone.utc).isoformat()})
                continue
            try:
                if not item.get("silent"):
                    self.send_outbox_item(item)
                if item.get("item"):
                    settled_items.add(str(item["item"]))
                    self.state["replied_message_ids"].append(int(item["item"]))
                log.info("sent outbox item for queue item %s", item.get("item"))
            except TelegramError as exc:
                tries = int(item.get("_retry") or 0) + 1
                log.warning("send failed (try %d): %s", tries, exc)
                if tries <= MAX_RETRIES and (exc.status is None or exc.status >= 500
                                             or exc.status == 429):
                    item["_retry"] = tries
                    retry.append(item)
                else:
                    rejected.append({"item": item, "reason": f"send failed: {exc}",
                                     "at": datetime.now(tz=timezone.utc).isoformat()})
                    if item.get("item"):
                        settled_items.add(str(item["item"]))
        with reply_lock():
            if retry:
                current = read_json(OUTBOX_PATH, [])
                atomic_write_json(OUTBOX_PATH, retry + current)
            if settled_items:
                queue = read_json(QUEUE_PATH, [])
                queue = [q for q in queue
                         if str(q.get("message_id")) not in settled_items]
                atomic_write_json(QUEUE_PATH, queue)
            atomic_write_json(REJECTED_PATH, rejected[-100:])
        self.save_state()

    def maybe_typing(self) -> None:
        if not self.cfg.get("send_typing", True):
            return
        queue = read_json(QUEUE_PATH, [])
        if queue and time.time() - self._last_typing > 4:
            target = queue[0].get("chat_id")
            if not is_allowed_chat(target, self.allowed_chat_ids):
                target = self.allowed_chat_id
            self.client.send_chat_action(int(target), "typing")
            self._last_typing = time.time()

    # -- main loop --------------------------------------------------------
    def run(self) -> int:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        MONITOR_PID_PATH.write_text(str(os.getpid()), encoding="utf-8")
        for path, default in ((QUEUE_PATH, []), (OUTBOX_PATH, [])):
            if not path.exists():
                atomic_write_json(path, default)
        try:
            me = self.client.get_me()
            log.info("monitor online as @%s; only the configured chat is answered",
                     me.get("username"))
        except TelegramError as exc:
            log.error("cannot reach Telegram / token rejected: %s", exc)
            return 3
        backoff = 1.0
        while not _stop:
            touch_heartbeat()
            try:
                self.poll_once()
                self.process_outbox()
                self.maybe_typing()
                backoff = 1.0
            except TelegramError as exc:
                if exc.status in (401, 403):
                    log.error("Telegram rejected the bot token (%s); exiting", exc)
                    return 3
                log.warning("Telegram error: %s (retry in %.0fs)", exc, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
            except Exception:
                log.exception("unexpected monitor error; continuing")
                time.sleep(2)
        log.info("monitor stopped")
        return 0


def main() -> int:
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    try:
        cfg = load_config()
    except Exception as exc:
        log.error("config error: %s", exc)
        return 2
    return Monitor(cfg).run()


if __name__ == "__main__":
    raise SystemExit(main())
