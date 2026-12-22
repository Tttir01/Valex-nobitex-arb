import os
import unittest
from unittest.mock import patch

from live.single_exchange_scan import _send_empty_status_enabled


class EmptySingleScanTelegramStatusTests(unittest.TestCase):
    def test_disabled_by_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(_send_empty_status_enabled())

    def test_accepts_explicit_true_values(self):
        for value in ("1", "true", "YES", "on"):
            with self.subTest(value=value), patch.dict(
                os.environ, {"TELEGRAM_SEND_EMPTY_SINGLE_SCAN_STATUS": value}, clear=True
            ):
                self.assertTrue(_send_empty_status_enabled())

    def test_rejects_false_or_unrecognized_values(self):
        for value in ("0", "false", "off", "enabled", ""):
            with self.subTest(value=value), patch.dict(
                os.environ, {"TELEGRAM_SEND_EMPTY_SINGLE_SCAN_STATUS": value}, clear=True
            ):
                self.assertFalse(_send_empty_status_enabled())


if __name__ == "__main__":
    unittest.main()
