"""Regression tests for malformed Telegram outbox delivery metadata."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from live.opportunity_notify import _OUTBOX_KEY, _send_pending_outbox


class TelegramOutboxMetadataTests(unittest.TestCase):
    def _check_rejected(self, pending):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.json"
            state = {_OUTBOX_KEY: pending}
            original = json.dumps(state, sort_keys=True)
            path.write_text(original, encoding="utf-8")
            with patch("live.opportunity_notify.send_message") as send:
                self.assertEqual(_send_pending_outbox(path, state), (True, False))
            send.assert_not_called()
            self.assertEqual(path.read_text(encoding="utf-8"), original)
            self.assertIn(_OUTBOX_KEY, state)

    def test_oversized_chunk_fails_closed_before_send(self):
        self._check_rejected({"chunks": ["x" * 3801], "next_part": 0,
                              "sent_at": 100, "alert_keys": ["BTC|wallex|nobitex"]})

    def test_missing_sent_at_fails_closed_before_send(self):
        self._check_rejected({"chunks": ["part 1"], "next_part": 0, "alert_keys": ["BTC|wallex|nobitex"]})

    def test_non_list_alert_keys_fails_closed_before_send(self):
        self._check_rejected({"chunks": ["part 1"], "next_part": 0, "sent_at": 100, "alert_keys": "BTC"})

    def test_duplicate_or_blank_alert_keys_fails_closed_before_send(self):
        self._check_rejected({"chunks": ["part 1"], "next_part": 0, "sent_at": 100, "alert_keys": ["BTC", "BTC"]})

    def test_string_checkpoint_fails_closed_before_send(self):
        self._check_rejected({"chunks": ["part 1"], "next_part": "0", "sent_at": 100, "alert_keys": ["BTC"]})

    def test_float_checkpoint_fails_closed_before_send(self):
        self._check_rejected({"chunks": ["part 1"], "next_part": 0.0, "sent_at": 100, "alert_keys": ["BTC"]})

    def test_boolean_checkpoint_fails_closed_before_send(self):
        self._check_rejected({"chunks": ["part 1"], "next_part": False, "sent_at": 100, "alert_keys": ["BTC"]})


if __name__ == "__main__":
    unittest.main()
