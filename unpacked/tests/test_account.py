import unittest
from unittest.mock import patch
from live.account import (
    WallexAccount, NobitexAccount, AccountAPIError,
    _require_wallex_ok, _require_nobitex_ok,
)


class AccountReadOnlyTests(unittest.TestCase):
    def test_wallex_balance_response(self):
        self.assertEqual(
            _require_wallex_ok({"success": True, "result": {"balances": {"USDT": {"value": "12"}}}})["balances"]["USDT"]["value"],
            "12",
        )

    def test_wallex_rejects_failed_response(self):
        with self.assertRaises(AccountAPIError):
            _require_wallex_ok({"success": False, "message": "denied"})

    def test_nobitex_wallet_response(self):
        self.assertEqual(
            _require_nobitex_ok({"status": "ok", "wallets": [{"currency": "btc"}]})["wallets"][0]["currency"],
            "btc",
        )

    def test_nobitex_rejects_failed_response(self):
        with self.assertRaises(AccountAPIError):
            _require_nobitex_ok({"status": "failed", "message": "denied"})

    def test_nobitex_post_allowlist_is_readonly(self):
        client = NobitexAccount()
        with self.assertRaises(AccountAPIError):
            client._readonly_post("/market/orders/add", {"type": "buy"})

    def test_order_status_requires_identifier(self):
        with self.assertRaises(ValueError):
            NobitexAccount().order_status()


if __name__ == "__main__":
    unittest.main()
