"""Unit tests for fail-closed routing to the durable paper store."""
import unittest
from unittest.mock import patch

from live.cycle import ArbitrageOpportunity, execute_fiat_paper_opportunity


class PostgresPaperRoutingTests(unittest.TestCase):
    def test_missing_required_database_blocks_without_local_fallback(self):
        opp = ArbitrageOpportunity("BTC TMN".replace(" ", ""), "wallex", "nobitex",
                                   100.0, 101.0, 0.0, quote_currency="TOMAN")
        with patch.dict("os.environ", {
            "PAPER_DB_REQUIRED": "true",
            "SUPABASE_DB_URL": "",
            "FIAT_PAPER_LEDGER_PATH": "/tmp/should-not-be-created-paper-ledger.json",
        }, clear=False):
            result = execute_fiat_paper_opportunity(opp, 2000.0, execution_id="db-required-test")
        self.assertFalse(result["executed"])
        self.assertIn("SUPABASE_DB_URL", result["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
