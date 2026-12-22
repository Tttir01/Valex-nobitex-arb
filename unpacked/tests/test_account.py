import unittest
from unittest.mock import patch
from live.account import (
    WallexAccount, NobitexAccount, AccountAPIError,
    _require_wallex_ok, _require_nobitex_ok, _json_request,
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


    @patch.object(NobitexAccount, "_get")
    def test_wallet_list_survives_optional_summary_endpoint_401(self, get_mock):
        get_mock.side_effect = [
            {"wallets": [{"currency": "tmn", "balance": {"available": "125000"}}]},
            AccountAPIError("HTTP 401"),
        ]
        client = NobitexAccount()
        rows = client.balances()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["currency"], "tmn")
        self.assertEqual(client.last_balance_summary_error, "AccountAPIError")
        self.assertEqual(get_mock.call_args_list[0].args[0], "/users/wallets/list")
        self.assertEqual(get_mock.call_args_list[1].args[0], "/v2/wallets")
        self.assertEqual(get_mock.call_args_list[1].kwargs, {"get_attempts": 1, "get_timeout": 5.0})

    @patch.object(NobitexAccount, "_get")
    def test_wallet_list_still_fails_closed_when_primary_endpoint_fails(self, get_mock):
        get_mock.side_effect = AccountAPIError("HTTP 401")
        client = NobitexAccount()
        with self.assertRaisesRegex(AccountAPIError, "/users/wallets/list"):
            client.balances()

    def test_nobitex_signature_uses_padded_urlsafe_base64(self):
        import base64
        from live.account import _nobitex_signature

        private_seed = base64.urlsafe_b64encode(bytes([1]) * 32).decode("ascii")
        signature = _nobitex_signature(private_seed, b"1700000000GET/users/wallets/list")
        self.assertTrue(signature.endswith("="))
        self.assertEqual(len(base64.urlsafe_b64decode(signature)), 64)

    @patch("live.account.time.sleep")
    @patch("live.account.time.time", side_effect=[1000.0, 1001.0, 1002.0])
    @patch("live.account.urlopen")
    def test_nobitex_get_resigns_after_transient_timeout(self, urlopen_mock, time_mock, sleep_mock):
        import json
        from urllib.error import URLError

        class Response:
            headers = {}
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def read(self):
                return b'{"status":"ok","orders":[]}'

        urlopen_mock.side_effect = [URLError("temporary"), Response()]
        client = NobitexAccount()
        client.api_key = "test-public-key"
        client.private_key = "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE="
        with patch("live.account._nobitex_signature", side_effect=["sig-1", "sig-2"]):
            result = client.open_orders()
        self.assertEqual(result, [])
        self.assertEqual(urlopen_mock.call_count, 2)
        first = urlopen_mock.call_args_list[0].args[0]
        second = urlopen_mock.call_args_list[1].args[0]
        self.assertEqual(first.headers["Nobitex-timestamp"], "1000")
        self.assertEqual(second.headers["Nobitex-timestamp"], "1001")
        self.assertEqual(second.headers["Nobitex-signature"], "sig-2")
        sleep_mock.assert_called_once_with(0.5)

    @patch("live.account.time.time", side_effect=[1000.0, 1001.0, 1002.0])
    @patch("live.account.urlopen")
    def test_nobitex_get_resyncs_clock_from_server_date_on_timestamp_401(self, urlopen_mock, time_mock):
        from email.message import Message
        from urllib.error import HTTPError
        from datetime import datetime, timezone
        import email.utils

        class Response:
            headers = {}
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def read(self):
                return b'{"status":"ok","orders":[]}'

        headers = Message()
        headers["Date"] = email.utils.format_datetime(datetime.fromtimestamp(1060, timezone.utc), usegmt=True)
        error = HTTPError("https://api.nobitex.ir/market/orders/list", 401, "Unauthorized", headers, None)
        error.read = lambda: b'{"message":"timestamp value difference from now is more than 30 seconds"}'
        urlopen_mock.side_effect = [error, Response()]
        client = NobitexAccount()
        client.api_key = "test-public-key"
        client.private_key = "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE="
        with patch("live.account._nobitex_signature", side_effect=["sig-old", "sig-corrected"]):
            result = client.open_orders()
        self.assertEqual(result, [])
        self.assertEqual(urlopen_mock.call_count, 2)
        self.assertEqual(urlopen_mock.call_args_list[1].args[0].headers["Nobitex-timestamp"], "1061")
        self.assertEqual(urlopen_mock.call_args_list[1].args[0].headers["Nobitex-signature"], "sig-corrected")

    def test_nobitex_post_allowlist_is_readonly(self):
        client = NobitexAccount()
        with self.assertRaises(AccountAPIError):
            client._readonly_post("/market/orders/add", {"type": "buy"})

    def test_order_status_requires_identifier(self):
        with self.assertRaises(ValueError):
            NobitexAccount().order_status()

    @patch("live.account.time.sleep")
    @patch("live.account.urlopen")
    def test_read_only_get_retries_http_503(self, urlopen_mock, sleep_mock):
        import io
        from email.message import Message
        from urllib.error import HTTPError

        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def read(self):
                return b'{"status":"ok"}'

        headers = Message()
        error = HTTPError(
            "https://example.invalid/read-only", 503, "Service Unavailable",
            headers, io.BytesIO(b'{"message":"temporary upstream failure"}'),
        )
        urlopen_mock.side_effect = [error, Response()]
        result = _json_request("https://example.invalid/read-only", {}, method="GET")
        self.assertEqual(result, {"status": "ok"})
        self.assertEqual(urlopen_mock.call_count, 2)
        sleep_mock.assert_called_once_with(0.5)

    @patch("live.account.time.sleep")
    @patch("live.account.time.time", side_effect=[1000.0, 1001.0, 1002.0])
    @patch("live.account.urlopen")
    def test_nobitex_get_resigns_after_http_503(self, urlopen_mock, time_mock, sleep_mock):
        import io
        from email.message import Message
        from urllib.error import HTTPError

        class Response:
            headers = {}
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def read(self):
                return b'{"status":"ok","orders":[]}'

        headers = Message()
        error = HTTPError(
            "https://api.nobitex.ir/market/orders/list", 503,
            "Service Unavailable", headers,
            io.BytesIO(b'{"message":"temporary upstream failure"}'),
        )
        urlopen_mock.side_effect = [error, Response()]
        client = NobitexAccount()
        client.api_key = "test-public-key"
        client.private_key = "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE="
        with patch("live.account._nobitex_signature", side_effect=["sig-before", "sig-after"]):
            result = client.open_orders()
        self.assertEqual(result, [])
        self.assertEqual(urlopen_mock.call_count, 2)
        self.assertEqual(urlopen_mock.call_args_list[0].args[0].headers["Nobitex-timestamp"], "1000")
        self.assertEqual(urlopen_mock.call_args_list[1].args[0].headers["Nobitex-timestamp"], "1001")
        self.assertEqual(urlopen_mock.call_args_list[1].args[0].headers["Nobitex-signature"], "sig-after")
        sleep_mock.assert_called_once_with(0.5)

    @patch("live.account.time.sleep")
    @patch("live.account.urlopen")
    def test_read_only_get_retries_transient_timeout(self, urlopen_mock, sleep_mock):
        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def read(self):
                return b'{"status":"ok"}'

        urlopen_mock.side_effect = [TimeoutError("temporary"), Response()]
        result = _json_request("https://example.invalid/read-only", {}, method="GET")
        self.assertEqual(result, {"status": "ok"})
        self.assertEqual(urlopen_mock.call_count, 2)
        sleep_mock.assert_called_once_with(0.5)

    @patch("live.account.time.sleep")
    @patch("live.account.urlopen")
    def test_read_only_get_uses_bounded_exponential_backoff(self, urlopen_mock, sleep_mock):
        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def read(self):
                return b'{"status":"ok"}'

        urlopen_mock.side_effect = [
            TimeoutError("temporary-1"),
            TimeoutError("temporary-2"),
            TimeoutError("temporary-3"),
            Response(),
        ]
        result = _json_request("https://example.invalid/read-only", {}, method="GET")
        self.assertEqual(result, {"status": "ok"})
        self.assertEqual(urlopen_mock.call_count, 4)
        self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [0.5, 1.0, 2.0])
        self.assertTrue(all(call.kwargs["timeout"] >= 15 for call in urlopen_mock.call_args_list))

    @patch("live.account.time.sleep")
    @patch("live.account.urlopen", side_effect=TimeoutError("temporary"))
    def test_optional_get_can_use_single_short_attempt(self, urlopen_mock, sleep_mock):
        with self.assertRaisesRegex(AccountAPIError, "TimeoutError"):
            _json_request(
                "https://example.invalid/optional-summary", {}, method="GET",
                get_attempts=1, get_timeout=5.0,
            )
        self.assertEqual(urlopen_mock.call_count, 1)
        self.assertEqual(urlopen_mock.call_args.kwargs["timeout"], 5.0)
        sleep_mock.assert_not_called()

    @patch("live.account.time.sleep")
    @patch("live.account.urlopen")
    def test_read_only_get_does_not_retry_http_401(self, urlopen_mock, sleep_mock):
        from email.message import Message
        from urllib.error import HTTPError

        headers = Message()
        error = HTTPError(
            "https://example.invalid/private", 401, "Unauthorized",
            headers, None,
        )
        urlopen_mock.side_effect = error
        with self.assertRaisesRegex(AccountAPIError, "HTTP 401"):
            _json_request("https://example.invalid/private", {}, method="GET")
        self.assertEqual(urlopen_mock.call_count, 1)
        sleep_mock.assert_not_called()

    @patch("live.account.time.sleep")
    @patch("live.account.urlopen")
    def test_post_does_not_retry_http_503(self, urlopen_mock, sleep_mock):
        from email.message import Message
        from urllib.error import HTTPError

        headers = Message()
        error = HTTPError(
            "https://example.invalid/read-only-post", 503,
            "Service Unavailable", headers, None,
        )
        urlopen_mock.side_effect = error
        with self.assertRaisesRegex(AccountAPIError, "HTTP 503"):
            _json_request("https://example.invalid/read-only-post", {}, method="POST")
        self.assertEqual(urlopen_mock.call_count, 1)
        sleep_mock.assert_not_called()

    @patch("live.account.time.sleep")
    @patch("live.account.urlopen", side_effect=TimeoutError("temporary"))
    def test_post_does_not_retry_timeout(self, urlopen_mock, sleep_mock):
        with self.assertRaisesRegex(AccountAPIError, "TimeoutError"):
            _json_request("https://example.invalid/read-only-post", {}, method="POST")
        self.assertEqual(urlopen_mock.call_count, 1)
        sleep_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
