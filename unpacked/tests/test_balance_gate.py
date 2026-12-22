import unittest
from types import SimpleNamespace
from live.balance_gate import free_balance, check_opportunity_balance, BalanceDataError

class BalanceGateTests(unittest.TestCase):
    def test_quote_insufficiency_blocks(self):
        o=SimpleNamespace(symbol="BTCUSDT",buy_exchange="wallex",sell_exchange="nobitex",buy_price=50000)
        ok,why=check_opportunity_balance(o,{"USDT":{"value":"1","locked":"0"}},[{"currency":"btc","activeBalance":"1"}],10)
        self.assertFalse(ok); self.assertIn("insufficient USDT",why)
    def test_base_insufficiency_blocks(self):
        o=SimpleNamespace(symbol="BTCUSDT",buy_exchange="wallex",sell_exchange="nobitex",buy_price=50000)
        ok,why=check_opportunity_balance(o,{"USDT":{"value":"20","locked":"0"}},[{"currency":"btc","activeBalance":"0.0001"}],10)
        self.assertFalse(ok); self.assertIn("insufficient BTC",why)
    def test_missing_wallet_fails_closed(self):
        with self.assertRaises(BalanceDataError):
            free_balance("nobitex",[{"currency":"rls","balance":"1000"}],"USDT")
    def test_locked_balance_is_not_spendable(self):
        self.assertEqual(free_balance("wallex",{"BTC":{"value":"2","locked":"1.5"}},"BTC"),0.5)
        self.assertEqual(free_balance("nobitex",[{"currency":"btc","balance":"2","blocked":"1.5"}],"BTC"),0.5)
    def test_rial_converts_to_toman(self):
        self.assertEqual(free_balance("nobitex",[{"currency":"rls","activeBalance":"9970000"}],"TMN"),997000)
    def test_unknown_wallet_schema_blocks(self):
        o=SimpleNamespace(symbol="BTCUSDT",buy_exchange="wallex",sell_exchange="nobitex",buy_price=50000)
        ok,why=check_opportunity_balance(o,{"USDT":{"total":"100"}},[{"currency":"btc","available":"1"}],1)
        self.assertFalse(ok); self.assertIn("unknown/invalid",why)
    def test_account_data_failure_is_not_executable(self):
        o=SimpleNamespace(symbol="BTCUSDT",buy_exchange="wallex",sell_exchange="nobitex",buy_price=50000)
        ok,_=check_opportunity_balance(o,{},[],1)
        self.assertFalse(ok)

    def test_readonly_balance_snapshot_logs_free_and_locked_without_raw_payload(self):
        from live.balance_gate import log_balance_snapshot
        with self.assertLogs("live.balance", level="INFO") as captured:
            count = log_balance_snapshot("wallex", {
                "USDT": {"value": "12.5", "locked": "2.5", "availableBalance": "10"}
            })
        self.assertEqual(count, 1)
        output = "\n".join(captured.output)
        self.assertIn("asset=USDT", output)
        self.assertIn("status=readable_schema", output)
        self.assertNotIn("free=10", output)
        self.assertNotIn("locked=2.5", output)
        self.assertNotIn("12.5", output)
        self.assertNotIn("availableBalance", output)

    def test_readonly_nobitex_rial_snapshot_converts_to_toman(self):
        from live.balance_gate import log_balance_snapshot
        with self.assertLogs("live.balance", level="INFO") as captured:
            count = log_balance_snapshot("nobitex", [
                {"currency": "rls", "balance": "12000000", "blocked": "2000000"}
            ])
        self.assertEqual(count, 1)
        output = "\n".join(captured.output)
        self.assertIn("unit=TMN", output)
        self.assertNotIn("raw_unit=RLS", output)
        self.assertIn("status=readable_schema", output)
        self.assertNotIn("1000000", output)
        self.assertNotIn("200000", output)


    def test_zero_balance_is_schema_readable_not_claimed_available(self):
        from live.balance_gate import log_balance_snapshot
        with self.assertLogs("live.balance", level="INFO") as captured:
            count = log_balance_snapshot("nobitex", [
                {"currency": "meme", "activeBalance": "0"}
            ])
        self.assertEqual(count, 1)
        output = "\\n".join(captured.output)
        self.assertIn("status=readable_schema", output)
        self.assertNotIn("status=available", output)

if __name__=="__main__": unittest.main()
