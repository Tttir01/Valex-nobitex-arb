import unittest
import time
import io
from urllib.error import HTTPError
from unittest.mock import patch

from live.exchanges import WallexClient, NobitexClient, normalize_order_state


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

    def test_nobitex_uses_official_token_header_for_spot_api(self):
        client = NobitexClient()
        client.spot_token = "test-token"
        self.assertEqual(client._headers()["Authorization"], "Token test-token")
    
    def test_nobitex_spot_order_requires_separate_legacy_token(self):
        client = NobitexClient()
        client.spot_token = ""
        with patch("live.exchanges.ENABLE_LIVE_TRADING", True):
            with self.assertRaisesRegex(RuntimeError, "NOBITEX_SPOT_TOKEN"):
                client._request("POST", "/market/orders/add", {})

    def test_nobitex_public_orderbook_sets_user_agent_and_reports_safe_http_details(self):
        client = NobitexClient()
        error = HTTPError(
            "https://apiv2.nobitex.ir/v3/orderbook/USDTIRT",
            400, "Bad Request",
            {"Server": "cloudflare", "CF-Ray": "ray-test", "Content-Type": "application/json"},
            io.BytesIO(b'{"error":"invalid market"}'),
        )
        with patch("live.exchanges.urlopen", side_effect=error) as request:
            with self.assertRaisesRegex(RuntimeError, "HTTP 400") as raised:
                client.get_depth("USDTIRT")
        req = request.call_args.args[0]
        self.assertIn("WallexNobitexArbitrageMonitor/1.0", req.get_header("User-agent"))
        self.assertIn("ray-test", str(raised.exception))
        self.assertIn("invalid market", str(raised.exception))

    def test_nobitex_usdt_rate_falls_back_to_documented_bulk_orderbook_on_403(self):
        client = NobitexClient()
        denied = RuntimeError(
            "Nobitex public orderbook HTTP 403; response_headers={'Server': 'ArvanCloud'}"
        )
        now_ms = int(time.time() * 1000)
        bulk = {
            "USDTTMN": {
                "status": "ok", "lastUpdate": now_ms,
                "bids": [["600000", "10"]], "asks": [["602000", "12"]],
            },
        }
        with patch.object(client, "get_depth", side_effect=denied) as depth, patch.object(
            client, "get_all_depths", return_value=bulk
        ) as bulk_depth:
            self.assertEqual(client.get_usdt_toman_rate(), 60100.0)
        depth.assert_called_once_with("USDTIRT")
        bulk_depth.assert_called_once_with()


    def test_nobitex_fiat_symbol_aliases_map_to_rial_quote(self):
        self.assertEqual(NobitexClient._split_symbol("BTC-TMN"), ("btc", "rls"))
        self.assertEqual(NobitexClient._split_symbol("BTCIRT"), ("btc", "rls"))
        self.assertEqual(NobitexClient._split_symbol("BTCUSDT"), ("btc", "usdt"))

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

    def test_nobitex_toman_market_price_is_converted_to_rial_once(self):
        client = NobitexClient()
        response = {"status": "ok", "order": {"id": 12346, "status": "Active"}}
        with patch("live.exchanges.ENABLE_LIVE_TRADING", True), patch.object(
            client, "_request", return_value=response
        ) as request:
            result = client.place_order("buy", "BTC-TMN", 510000, 0.002)
        request.assert_called_once_with("POST", "/market/orders/add", {
            "type": "buy", "execution": "limit", "srcCurrency": "btc",
            "dstCurrency": "rls", "amount": "0.002", "price": "5100000",
        })
        self.assertTrue(result.ok)
        self.assertEqual(result.order_id, "12346")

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

    def test_wallex_order_status_is_available_to_recovery(self):
        client = WallexClient()
        response = {"success": True, "result": {"status": "FILLED", "origQty": "1", "executedQty": "1"}}
        with patch.object(client, "_request", return_value=response) as request:
            self.assertEqual(client.order_status("wallex-client-1"), response)
        request.assert_called_once_with("GET", "/v1/account/orders/wallex-client-1")

    def test_nobitex_order_status_accepts_exactly_one_known_identifier(self):
        client = NobitexClient()
        with patch.object(client, "_request", return_value={
            "status": "ok", "order": {"id": 12345, "status": "Done"}
        }) as request:
            self.assertEqual(client.order_status(order_id=12345), {"id": 12345, "status": "Done"})
        request.assert_called_once_with("POST", "/market/orders/status", {"id": 12345})
        with patch.object(client, "_request", return_value={
            "status": "ok", "order": {"id": 12345}
        }) as request:
            self.assertEqual(client.order_status(client_order_id="nobi-client-1"), {"id": 12345})
        request.assert_called_once_with(
            "POST", "/market/orders/status", {"clientOrderId": "nobi-client-1"}
        )
        with self.assertRaisesRegex(ValueError, "exactly one"):
            client.order_status()
        with self.assertRaisesRegex(ValueError, "exactly one"):
            client.order_status(order_id=12345, client_order_id="nobi-client-1")

    def test_nobitex_client_order_status_falls_back_to_all_status_history(self):
        client = NobitexClient()
        terminal = {
            "id": 998877, "clientOrderId": "arb-recovery-1",
            "status": "Done", "amount": "2", "matchedAmount": "2",
            "unmatchedAmount": "0",
        }
        with patch.object(client, "_request", side_effect=[
            {"status": "failed", "code": "NotFound"},
            {"status": "ok", "orders": [terminal]},
        ]) as request:
            result = client.order_status(client_order_id="arb-recovery-1")
        self.assertEqual(result, terminal)
        self.assertEqual(request.call_args_list[0].args,
                         ("POST", "/market/orders/status", {"clientOrderId": "arb-recovery-1"}))
        method, path = request.call_args_list[1].args
        self.assertEqual(method, "GET")
        self.assertTrue(path.startswith("/market/orders/list?"))
        self.assertIn("status=all", path)
        self.assertIn("details=2", path)

    def test_nobitex_order_history_fallback_never_treats_not_found_as_retry_permission(self):
        client = NobitexClient()
        with patch.object(client, "_request", side_effect=[
            {"status": "failed"},
            {"status": "ok", "orders": []},
        ]):
            result = client.order_status(client_order_id="unknown-order")
        self.assertEqual(result["status"], "unresolved")
        self.assertEqual(result["clientOrderId"], "unknown-order")

    def test_nobitex_recent_trades_are_read_only_and_preserve_actual_fee(self):
        client = NobitexClient()
        client.spot_token = "test-token"
        trades = [{
            "id": 123, "orderId": 456, "market": "USDT-RLS",
            "type": "sell", "amount": "10", "total": "3000000",
            "fee": "4500", "timestamp": "2026-12-14T10:00:00+00:00",
        }]
        with patch.object(client, "_request", return_value={
            "status": "ok", "trades": trades, "hasNext": False
        }) as request:
            result = client.list_trades("USDT-TMN")
        self.assertEqual(result, trades)
        request.assert_called_once_with(
            "GET", "/market/trades/list?srcCurrency=usdt&dstCurrency=rls"
        )

    def test_nobitex_recent_trades_supports_explicit_from_id_cursor(self):
        client = NobitexClient()
        client.spot_token = "test-token"
        with patch.object(client, "_request", return_value={
            "status": "ok", "trades": [], "hasNext": False
        }) as request:
            self.assertEqual(client.list_trades("USDT-TMN", from_id=1234), [])
        request.assert_called_once_with(
            "GET", "/market/trades/list?srcCurrency=usdt&dstCurrency=rls&fromId=1234"
        )

    def test_nobitex_recent_trades_rejects_invalid_from_id(self):
        client = NobitexClient()
        client.spot_token = "test-token"
        for value in (0, -1, True, 1.5, "12"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "positive integer"):
                    client.list_trades(from_id=value)

    def test_nobitex_recent_trades_rejects_malformed_payload(self):
        client = NobitexClient()
        client.spot_token = "test-token"
        with patch.object(client, "_request", return_value={
            "status": "ok", "trades": {"fee": "1"}
        }):
            with self.assertRaisesRegex(RuntimeError, "malformed"):
                client.list_trades("BTCUSDT")

    def test_nobitex_recent_trades_requires_success_status(self):
        client = NobitexClient()
        client.spot_token = "test-token"
        with patch.object(client, "_request", return_value={"status": "failed"}):
            with self.assertRaisesRegex(RuntimeError, "lookup failed"):
                client.list_trades()

    def test_nobitex_get_requests_are_allowlisted_even_with_query_strings(self):
        client = NobitexClient()
        client.spot_token = "test-token"
        with self.assertRaisesRegex(RuntimeError, "not allow-listed"):
            client._request("GET", "/private/unexpected")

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


    def test_market_metadata_methods_are_attached_to_correct_exchange_clients(self):
        self.assertTrue(hasattr(WallexClient, "get_market_constraints"))
        self.assertFalse(hasattr(WallexClient, "get_withdrawal_networks"))
        self.assertTrue(hasattr(NobitexClient, "get_market_constraints"))
        self.assertTrue(hasattr(NobitexClient, "get_withdrawal_networks"))

    def test_nobitex_minimum_order_converts_rial_to_toman(self):
        client = NobitexClient()
        client._public_options_cache = {
            "status": "ok",
            "nobitex": {"minOrders": {"rls": 3000000, "usdt": 11}},
            "coins": [],
        }
        self.assertEqual(client.get_market_constraints("BTCTMN")["min_notional"], 300000)
        self.assertEqual(client.get_market_constraints("BTCUSDT")["min_notional"], 11)

    def test_nobitex_unknown_minimum_fails_closed(self):
        client = NobitexClient()
        client._public_options_cache = {"status": "ok", "nobitex": {"minOrders": {}}, "coins": []}
        with self.assertRaisesRegex(RuntimeError, "minimum order is unknown"):
            client.get_market_constraints("BTCTMN")


    def test_wallex_order_passes_optional_idempotency_client_id(self):
        client = WallexClient()
        response = {"success": True, "result": {"clientOrderId": "wallex-client-123"}}
        with patch("live.exchanges.ENABLE_LIVE_TRADING", True), patch.object(
            client, "_request", return_value=response
        ) as request:
            result = client.place_order("buy", "BTCUSDT", 50000, 0.001,
                                        client_order_id="wallex-client-123")
        self.assertEqual(request.call_args.args[2]["client_id"], "wallex-client-123")
        self.assertTrue(result.ok)
        self.assertEqual(result.order_id, "wallex-client-123")

    def test_nobitex_order_passes_documented_client_order_id(self):
        client = NobitexClient()
        response = {"status": "ok", "order": {"id": 12345}}
        with patch("live.exchanges.ENABLE_LIVE_TRADING", True), patch.object(
            client, "_request", return_value=response
        ) as request:
            result = client.place_order("buy", "BTCUSDT", 50000, 0.001,
                                        client_order_id="arb-cycle-123")
        self.assertEqual(request.call_args.args[2]["clientOrderId"], "arb-cycle-123")
        self.assertTrue(result.ok)

    def test_nobitex_status_and_cancel_accept_client_order_id(self):
        client = NobitexClient()
        with patch.object(client, "_request", return_value={"status": "ok", "order": {"id": 1}}) as request:
            client.get_order("arb-cycle-123")
        request.assert_called_once_with(
            "POST", "/market/orders/status", {"clientOrderId": "arb-cycle-123"}
        )
        with patch("live.exchanges.ENABLE_LIVE_TRADING", True), patch.object(
            client, "_request", return_value={"status": "ok"}
        ) as request:
            self.assertTrue(client.cancel_order("arb-cycle-123"))
        request.assert_called_once_with(
            "POST", "/market/orders/update-status",
            {"clientOrderId": "arb-cycle-123", "status": "canceled"}
        )

    def test_nobitex_client_order_id_is_limited_to_32_characters(self):
        client = NobitexClient()
        with self.assertRaisesRegex(ValueError, "1 to 32"):
            client.place_order("buy", "BTCUSDT", 1, 1,
                               client_order_id="x" * 33)


    def test_wallex_partial_fill_is_preserved(self):
        state = normalize_order_state("wallex", {"success": True, "result": {
            "status": "NEW", "origQty": "1.0", "executedQty": "0.4",
            "executedPrice": "250.5"
        }})
        self.assertEqual(state["status"], "partially_filled")
        self.assertEqual(state["filled_quantity"], 0.4)
        self.assertAlmostEqual(state["remaining_quantity"], 0.6)
        self.assertTrue(state["has_partial_fill"])
        self.assertFalse(state["is_terminal"])

    def test_wallex_canceled_order_keeps_prior_fills(self):
        state = normalize_order_state("wallex", {"result": {
            "status": "CANCELED", "origQty": "2", "executedQty": "0.5"
        }})
        self.assertEqual(state["status"], "canceled")
        self.assertEqual(state["filled_quantity"], 0.5)
        self.assertTrue(state["has_partial_fill"])
        self.assertTrue(state["is_terminal"])

    def test_nobitex_active_partial_fill_is_preserved(self):
        state = normalize_order_state("nobitex", {"status": "ok", "order": {
            "status": "Active", "amount": "3", "matchedAmount": "1.25",
            "unmatchedAmount": "1.75", "averagePrice": "100"
        }})
        self.assertEqual(state["status"], "partially_filled")
        self.assertEqual(state["filled_quantity"], 1.25)
        self.assertEqual(state["remaining_quantity"], 1.75)

    def test_nobitex_canceled_order_keeps_matched_amount(self):
        state = normalize_order_state("nobitex", {"order": {
            "status": "Canceled", "amount": "3", "matchedAmount": "0.75",
            "unmatchedAmount": "2.25"
        }})
        self.assertEqual(state["status"], "canceled")
        self.assertEqual(state["filled_quantity"], 0.75)
        self.assertTrue(state["has_partial_fill"])

    def test_nobitex_new_and_inactive_states_remain_nonterminal(self):
        for raw_status in ("New", "Inactive"):
            with self.subTest(status=raw_status):
                state = normalize_order_state("nobitex", {"order": {
                    "status": raw_status, "amount": "2",
                    "matchedAmount": "0", "unmatchedAmount": "2",
                }})
                self.assertEqual(state["status"], "open")
                self.assertFalse(state["is_terminal"])

    def test_unknown_order_status_fails_closed(self):
        state = normalize_order_state("nobitex", {"order": {
            "status": "SomethingNew", "amount": "1", "matchedAmount": "0"
        }})
        self.assertEqual(state["status"], "unknown")
        self.assertFalse(state["is_terminal"])

    def test_order_fill_greater_than_original_is_rejected(self):
        state = normalize_order_state("wallex", {"result": {
            "status": "NEW", "origQty": "1", "executedQty": "1.5"
        }})
        self.assertEqual(state["status"], "unknown")

    def test_invalid_exchange_name_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "wallex or nobitex"):
            normalize_order_state("unknown", {})



    def test_wallex_success_envelope_without_order_id_is_not_accepted(self):
        client = WallexClient()
        with patch("live.exchanges.ENABLE_LIVE_TRADING", True), patch.object(
            client, "_request", return_value={"success": True, "result": {"status": "NEW"}}
        ):
            result = client.place_order("buy", "BTCUSDT", 50000, 0.001)
        self.assertFalse(result.ok)
        self.assertIsNone(result.order_id)

    def test_wallex_accepts_exchange_order_id_when_client_order_id_is_absent(self):
        client = WallexClient()
        with patch("live.exchanges.ENABLE_LIVE_TRADING", True), patch.object(
            client, "_request", return_value={"success": True, "result": {"id": 9876}}
        ):
            result = client.place_order("buy", "BTCUSDT", 50000, 0.001)
        self.assertTrue(result.ok)
        self.assertEqual(result.order_id, "9876")

    def test_non_finite_or_non_positive_order_values_are_rejected_before_request(self):
        for client in (WallexClient(), NobitexClient()):
            for bad_value in (float("nan"), float("inf"), float("-inf"), 0, -1):
                with self.subTest(exchange=type(client).__name__, value=bad_value):
                    with patch.object(client, "_request") as request:
                        with self.assertRaisesRegex(ValueError, "finite positive"):
                            client.place_order("buy", "BTCUSDT", bad_value, 1)
                    request.assert_not_called()

    def test_invalid_order_market_code_is_rejected_before_request(self):
        for client in (WallexClient(), NobitexClient()):
            with self.subTest(exchange=type(client).__name__):
                with patch.object(client, "_request") as request:
                    with self.assertRaisesRegex(ValueError, "symbol"):
                        client.place_order("buy", "BTC USDT", 1, 1)
                request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
