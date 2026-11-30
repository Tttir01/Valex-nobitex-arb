import unittest
from unittest.mock import patch

from live.exchanges import WallexClient, NobitexClient


class ExchangeOrderAdapterTests(unittest.TestCase):
    def test_wallex_limit_order_uses_documented_contract(self):
        client = WallexClient()
        response = {
            "success": True,
            "result": {"clientOrderId": "w-order-1", "status": "NEW"},
        }
        with patch("live.exchanges.ENABLE_LIVE_TRADING", True), patch.object(
            client, "_request", return_value=response
        ) as request:
            result = client.place_order("buy", "BTCUSDT", 50000, 0.001)
        request.assert_called_once_with("POST", "/v1/account/orders", {
            "symbol": "BTCUSDT", "type": "LIMIT", "side": "BUY",
            "price": "50000", "quantity": "0.001",
        })
        self.assertTrue(result.ok)
        self.assertEqual(result.order_id, "w-order-1")

    def test_wallex_cancel_uses_documented_delete_query(self):
        client = WallexClient()
        with patch("live.exchanges.ENABLE_LIVE_TRADING", True), patch.object(
            client, "_request", return_value={"success": True}
        ) as request:
            self.assertTrue(client.cancel_order("w-order-1"))
        request.assert_called_once_with(
            "DELETE", "/v1/account/orders?clientOrderId=w-order-1"
        )

    def test_nobitex_order_splits_symbol_and_uses_token_api_contract(self):
        client = NobitexClient()
        response = {"status": "ok", "order": {"id": 12345, "status": "Active"}}
        with patch("live.exchanges.ENABLE_LIVE_TRADING", True), patch.object(
            client, "_request", return_value=response
        ) as request:
            result = client.place_order("sell", "BTCUSDT", 51000, 0.002)
        request.assert_called_once_with("POST", "/market/orders/add", {
            "type": "sell", "execution": "limit", "srcCurrency": "btc",
            "dstCurrency": "usdt", "amount": "0.002", "price": "51000",
        })
        self.assertTrue(result.ok)
        self.assertEqual(result.order_id, "12345")

    def test_nobitex_cancel_uses_update_status(self):
        client = NobitexClient()
        with patch("live.exchanges.ENABLE_LIVE_TRADING", True), patch.object(
            client, "_request", return_value={"status": "ok"}
        ) as request:
            self.assertTrue(client.cancel_order("12345"))
        request.assert_called_once_with(
            "POST", "/market/orders/update-status",
            {"order": 12345, "status": "canceled"},
        )

    def test_nobitex_status_uses_documented_readonly_post(self):
        client = NobitexClient()
        with patch.object(
            client, "_request", return_value={"status": "ok", "order": {"id": 12345}}
        ) as request:
            self.assertEqual(client.get_order("12345"), {"id": 12345})
        request.assert_called_once_with(
            "POST", "/market/orders/status", {"id": 12345}
        )

    def test_live_mutations_remain_locked_by_default(self):
        client = WallexClient()
        with patch("live.exchanges.ENABLE_LIVE_TRADING", False):
            with self.assertRaisesRegex(RuntimeError, "LIVE_LOCKED"):
                client._request("POST", "/v1/account/orders", {})
        client = NobitexClient()
        with patch("live.exchanges.ENABLE_LIVE_TRADING", False):
            with self.assertRaisesRegex(RuntimeError, "LIVE_LOCKED"):
                client._request("POST", "/market/orders/add", {})

    def test_only_limit_orders_are_supported(self):
        with self.assertRaisesRegex(ValueError, "Only LIMIT"):
            WallexClient().place_order("buy", "BTCUSDT", 1, 1, "market")
        with self.assertRaisesRegex(ValueError, "Only limit"):
            NobitexClient().place_order("buy", "BTCUSDT", 1, 1, "market")


if __name__ == "__main__":
    unittest.main()
