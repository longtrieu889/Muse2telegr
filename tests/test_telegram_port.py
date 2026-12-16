"""Offline unit tests for muse-telegram (no network, no real token)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from monitor import Monitor  # noqa: E402
from telegram_api import TelegramClient, TelegramError, chunk_text, is_allowed_chat  # noqa: E402

FAKE_CFG = {
    "bot_token": "123456:fake-token-for-tests",
    "allowed_chat_id": 111,
    "chunk_chars": 4000,
    "max_document_mb": 50,
    "poll_timeout_seconds": 3,
}


class ChunkingTests(unittest.TestCase):
    def test_short_text_unchanged(self):
        self.assertEqual(chunk_text("hello", 4000), ["hello"])
        self.assertEqual(chunk_text("", 4000), [])

    def test_long_text_split_under_limit(self):
        text = ("word " * 3000).strip()  # ~15k chars
        chunks = chunk_text(text, 4000)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 4000 for c in chunks))
        self.assertEqual(" ".join(chunks).split(), text.split())

    def test_prefers_newline_boundary(self):
        text = "a" * 3000 + "\n" + "b" * 3000
        chunks = chunk_text(text, 4000)
        self.assertEqual(chunks[0], "a" * 3000)
        self.assertEqual(chunks[1], "b" * 3000)

    def test_single_huge_word_hard_split(self):
        chunks = chunk_text("x" * 9000, 4000)
        self.assertEqual([len(c) for c in chunks], [4000, 4000, 1000])


class AllowlistTests(unittest.TestCase):
    def test_only_allowed_chat(self):
        self.assertTrue(is_allowed_chat(111, 111))
        self.assertTrue(is_allowed_chat("111", 111))
        self.assertFalse(is_allowed_chat(222, 111))
        self.assertFalse(is_allowed_chat(None, 111))
        self.assertFalse(is_allowed_chat("nope", 111))

    def test_multiple_allowed_chats_comma_and_list(self):
        self.assertTrue(is_allowed_chat(111, "111,222"))
        self.assertTrue(is_allowed_chat(222, "111, 222,333"))
        self.assertTrue(is_allowed_chat(333, [111, 222, 333]))
        self.assertFalse(is_allowed_chat(444, "111,222"))
        self.assertFalse(is_allowed_chat(444, [111, 222]))

    def test_parse_chat_ids_forms(self):
        from common import parse_chat_ids
        self.assertEqual(parse_chat_ids(111), [111])
        self.assertEqual(parse_chat_ids("111,222"), [111, 222])
        self.assertEqual(parse_chat_ids("111, 222,111"), [111, 222])
        self.assertEqual(parse_chat_ids([111, "222"]), [111, 222])
        self.assertEqual(parse_chat_ids(None), [])


class OutboxValidationTests(unittest.TestCase):
    def setUp(self):
        self.monitor = Monitor(dict(FAKE_CFG))
        self.queue = [{"message_id": "42", "chat_id": 111}]

    def test_valid_reply(self):
        item = {"item": "42", "chat_id": 111, "text": "hi"}
        self.assertIsNone(self.monitor.validate_outbox_item(item, self.queue))

    def test_other_chat_refused(self):
        item = {"item": "42", "chat_id": 999, "text": "hi"}
        self.assertIn("allowed chat",
                      self.monitor.validate_outbox_item(item, self.queue))

    def test_unknown_item_refused(self):
        item = {"item": "77", "chat_id": 111, "text": "hi"}
        self.assertIn("open queue item",
                      self.monitor.validate_outbox_item(item, self.queue))

    def test_standalone_allowed(self):
        item = {"standalone": True, "chat_id": 111, "text": "hi"}
        self.assertIsNone(self.monitor.validate_outbox_item(item, []))

    def test_empty_refused_silent_ok(self):
        self.assertIsNotNone(self.monitor.validate_outbox_item(
            {"item": "42", "chat_id": 111}, self.queue))
        self.assertIsNone(self.monitor.validate_outbox_item(
            {"item": "42", "chat_id": 111, "silent": True}, self.queue))

    def test_token_in_payload_refused(self):
        item = {"item": "42", "chat_id": 111,
                "text": "oops " + FAKE_CFG["bot_token"]}
        self.assertIn("bot token",
                      self.monitor.validate_outbox_item(item, self.queue))

    def test_oversize_attachment_refused_clearly(self):
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(b"x" * 2048)
            path = fh.name
        try:
            small = Monitor({**FAKE_CFG, "max_document_mb": 0})
            small.max_document_bytes = 1024
            item = {"item": "42", "chat_id": 111, "attachments": [path]}
            reason = small.validate_outbox_item(item, self.queue)
            self.assertIn("too large", reason)
            self.assertIn("not compressed", reason)
        finally:
            os.unlink(path)

    def test_missing_attachment_refused(self):
        item = {"item": "42", "chat_id": 111,
                "attachments": ["/nonexistent/file.mp4"]}
        self.assertIn("not found",
                      self.monitor.validate_outbox_item(item, self.queue))


class DocumentSizeTests(unittest.TestCase):
    def test_send_document_refuses_over_cap_before_network(self):
        client = TelegramClient(FAKE_CFG["bot_token"])
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(b"x" * 2048)
            path = fh.name
        try:
            with self.assertRaises(TelegramError) as ctx:
                client.send_document(111, path, max_bytes=1024)
            self.assertIn("too large", str(ctx.exception))
            self.assertNotIn(FAKE_CFG["bot_token"], str(ctx.exception))
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
