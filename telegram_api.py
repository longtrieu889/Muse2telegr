"""Minimal Telegram Bot API client for muse-telegram.

Written from scratch for this project. The bot token is only ever read
from the private config file by callers and passed in here; this module
never prints it and sanitizes network errors so the token (which is part
of the API URL) cannot leak into logs or tracebacks.
"""
from __future__ import annotations

import os
from typing import Any, BinaryIO, Optional

import requests

API_BASE = "https://api.telegram.org"
DEFAULT_CHUNK_CHARS = 4000
MAX_DOCUMENT_BYTES = 50 * 1024 * 1024  # Telegram Bot API sendDocument cap


class TelegramError(Exception):
    """A Telegram API or network failure. Messages never contain the token."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def chunk_text(text: str, limit: int = DEFAULT_CHUNK_CHARS) -> list[str]:
    """Split text into chunks of at most `limit` chars.

    Prefers splitting at a newline, then at a space, near the limit so
    messages stay readable. A single over-long word is hard-split.
    """
    if limit <= 0:
        raise ValueError("chunk limit must be positive")
    text = text or ""
    if len(text) <= limit:
        return [text] if text else []
    chunks: list[str] = []
    rest = text
    while len(rest) > limit:
        window = rest[:limit]
        cut = window.rfind("\n")
        if cut < limit // 2:
            cut = window.rfind(" ")
        if cut < limit // 2:
            cut = limit
            chunks.append(rest[:cut])
            rest = rest[cut:]
        else:
            chunks.append(rest[:cut].rstrip())
            rest = rest[cut + 1 :].lstrip("\n")
    if rest:
        chunks.append(rest)
    return [c for c in chunks if c != ""]


def is_allowed_chat(chat_id: Any, allowed_chat_id: Any) -> bool:
    """True only for a configured chat. Everything else is ignored.

    allowed_chat_id may be one id, a comma-separated string "111,222",
    or a list of ids.
    """
    try:
        cid = int(chat_id)
    except (TypeError, ValueError):
        return False
    if isinstance(allowed_chat_id, (list, tuple)):
        parts: list[Any] = list(allowed_chat_id)
    elif isinstance(allowed_chat_id, str):
        parts = [p for p in allowed_chat_id.replace(";", ",").split(",")
                 if p.strip()]
    else:
        parts = [allowed_chat_id]
    for part in parts:
        try:
            if cid == int(str(part).strip()):
                return True
        except (TypeError, ValueError):
            continue
    return False


class TelegramClient:
    def __init__(self, token: str, timeout: float = 35.0):
        if not token or ":" not in token:
            raise TelegramError("bot token is missing or malformed")
        self._token = token
        self.timeout = timeout
        self.session = requests.Session()

    # -- low level -----------------------------------------------------
    def _call(self, method: str, *, data: Optional[dict] = None,
               files: Optional[dict] = None, timeout: Optional[float] = None) -> Any:
        url = f"{API_BASE}/bot{self._token}/{method}"
        try:
            resp = self.session.post(url, data=data or {}, files=files,
                                     timeout=timeout or self.timeout)
        except requests.RequestException as exc:
            # Never include the URL: it contains the token.
            raise TelegramError(f"network error calling {method}: {type(exc).__name__}") from None
        try:
            payload = resp.json()
        except ValueError:
            raise TelegramError(f"{method}: non-JSON response (HTTP {resp.status_code})",
                                status=resp.status_code) from None
        if not payload.get("ok"):
            desc = str(payload.get("description") or "unknown error")
            # Descriptions come from Telegram and never contain our token,
            # but strip it defensively anyway.
            desc = desc.replace(self._token, "<redacted>")
            raise TelegramError(f"{method} failed: {desc}",
                                status=int(payload.get("error_code") or resp.status_code))
        return payload.get("result")

    # -- Bot API methods ------------------------------------------------
    def get_me(self) -> dict:
        return self._call("getMe")

    def get_chat(self, chat_id: int) -> dict:
        return self._call("getChat", data={"chat_id": chat_id})

    def get_updates(self, offset: Optional[int], timeout: int = 25) -> list[dict]:
        data: dict[str, Any] = {"timeout": timeout,
                                "allowed_updates": '["message"]'}
        if offset is not None:
            data["offset"] = offset
        return self._call("getUpdates", data=data, timeout=timeout + 10) or []

    def send_message(self, chat_id: int, text: str,
                     reply_to_message_id: Optional[int] = None) -> dict:
        data: dict[str, Any] = {"chat_id": chat_id, "text": text}
        if reply_to_message_id:
            data["reply_parameters"] = '{"message_id": %d}' % int(reply_to_message_id)
        return self._call("sendMessage", data=data)

    def send_text_chunked(self, chat_id: int, text: str,
                          reply_to_message_id: Optional[int] = None,
                          chunk_chars: int = DEFAULT_CHUNK_CHARS) -> list[dict]:
        """Send text, splitting anything over the chunk limit.

        Only the first chunk threads under the replied-to message.
        """
        results = []
        for i, part in enumerate(chunk_text(text, chunk_chars)):
            results.append(self.send_message(
                chat_id, part,
                reply_to_message_id=reply_to_message_id if i == 0 else None))
        return results

    def send_document(self, chat_id: int, path: str,
                      caption: Optional[str] = None,
                      reply_to_message_id: Optional[int] = None,
                      max_bytes: int = MAX_DOCUMENT_BYTES) -> dict:
        """Send a file as a document so Telegram does not recompress it.

        Used for photos and videos too, to keep original quality.
        Raises TelegramError before sending if the file is over the cap;
        it never falls back to a compressed send.
        """
        size = os.path.getsize(path)
        if size > max_bytes:
            raise TelegramError(
                f"file too large for sendDocument: {size} bytes "
                f"(limit {max_bytes} bytes / 50MB); not sent")
        data: dict[str, Any] = {"chat_id": chat_id}
        if caption:
            data["caption"] = caption[:1024]
        if reply_to_message_id:
            data["reply_parameters"] = '{"message_id": %d}' % int(reply_to_message_id)
        with open(path, "rb") as fh:
            files = {"document": (os.path.basename(path), fh)}
            return self._call("sendDocument", data=data, files=files,
                              timeout=max(self.timeout, 120.0))

    def send_chat_action(self, chat_id: int, action: str = "typing") -> None:
        try:
            self._call("sendChatAction", data={"chat_id": chat_id, "action": action},
                       timeout=10)
        except TelegramError:
            pass  # typing indicator is best-effort only

    def get_file(self, file_id: str) -> dict:
        return self._call("getFile", data={"file_id": file_id})

    def download_file(self, file_path: str, dest_path: str) -> str:
        """Download a file Telegram hosts (Bot API caps this at 20MB)."""
        url = f"{API_BASE}/file/bot{self._token}/{file_path}"
        try:
            with self.session.get(url, stream=True, timeout=120) as resp:
                if resp.status_code != 200:
                    raise TelegramError(
                        f"file download failed: HTTP {resp.status_code}",
                        status=resp.status_code)
                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                with open(dest_path, "wb") as out:
                    for block in resp.iter_content(chunk_size=1 << 16):
                        out.write(block)
        except requests.RequestException as exc:
            raise TelegramError(
                f"network error downloading file: {type(exc).__name__}") from None
        return dest_path
