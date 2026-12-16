"""Shared config and state-file helpers for muse-telegram."""
from __future__ import annotations

import fcntl
import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

ROOT = Path(__file__).resolve().parent
STATE_DIR = ROOT / "state"
CONFIG_PATH = Path(os.environ.get("MUSE_TELEGRAM_CONFIG", ROOT / "config.json"))

DEFAULTS: dict[str, Any] = {
    "bot_name": "Muse",
    "chunk_chars": 4000,
    "max_document_mb": 50,
    "poll_timeout_seconds": 3,
    "download_media": True,
    "send_typing": True,
    "history_size": 8,
}


def parse_chat_ids(value: Any) -> list[int]:
    """Accept one chat id, a comma-separated string "111,222", or a list."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        parts: list[Any] = list(value)
    elif isinstance(value, str):
        parts = [p for p in value.replace(";", ",").split(",") if p.strip()]
    else:
        parts = [value]
    ids: list[int] = []
    for part in parts:
        cid = int(str(part).strip())
        if cid not in ids:
            ids.append(cid)
    return ids


def load_config(path: Optional[Path] = None) -> dict:
    """Load config.json (token + allowed chat + settings). Never logs it."""
    path = path or CONFIG_PATH
    if not path.exists():
        raise FileNotFoundError(
            f"config not found at {path}; run bin/connect-telegram.py first")
    with open(path, "r", encoding="utf-8") as fh:
        cfg = json.load(fh)
    merged = dict(DEFAULTS)
    merged.update(cfg)
    if not merged.get("bot_token"):
        raise ValueError("config is missing bot_token")
    raw_ids = merged.get("allowed_chat_ids", merged.get("allowed_chat_id"))
    try:
        ids = parse_chat_ids(raw_ids)
    except (TypeError, ValueError):
        raise ValueError(
            "allowed_chat_id must be a chat id, a comma-separated list "
            'like "111,222", or a JSON list of ids')
    if not ids:
        raise ValueError("config is missing allowed_chat_id")
    merged["allowed_chat_ids"] = ids
    merged["allowed_chat_id"] = ids[0]
    return merged


def write_config(cfg: dict, path: Optional[Path] = None) -> Path:
    """Write config atomically with mode 600 (it holds the bot token)."""
    path = path or CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".config-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        os.chmod(path, 0o600)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return path


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_json(path: Path, default: Any) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


@contextmanager
def reply_lock() -> Iterator[None]:
    """Exclusive lock for read-modify-write of queue/outbox files."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = STATE_DIR / "reply.lock"
    with open(lock_path, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


QUEUE_PATH = STATE_DIR / "reply_queue.json"
OUTBOX_PATH = STATE_DIR / "reply_outbox.json"
REJECTED_PATH = STATE_DIR / "reply_outbox.rejected.json"
STATE_PATH = STATE_DIR / "state.json"
HEARTBEAT_PATH = STATE_DIR / "monitor.heartbeat"
MONITOR_PID_PATH = STATE_DIR / "monitor.pid"
WATCHDOG_PID_PATH = STATE_DIR / "watchdog.pid"
LEASES_PATH = STATE_DIR / "leases.json"
INCOMING_DIR = STATE_DIR / "incoming"


def touch_heartbeat() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    HEARTBEAT_PATH.write_text(str(time.time()), encoding="utf-8")


def heartbeat_age() -> Optional[float]:
    try:
        return time.time() - float(HEARTBEAT_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


def pid_alive(pid_path: Path) -> Optional[int]:
    """Return the pid if the pid file names a live process, else None."""
    try:
        pid = int(pid_path.read_text(encoding="utf-8").strip())
        os.kill(pid, 0)
        return pid
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        return None
