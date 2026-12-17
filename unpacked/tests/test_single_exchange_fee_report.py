"""Tests for transparent per-leg fee details in Telegram paper reports."""
import unittest

from live.single_exchange_scan import _paper_fee_report_lines


class PaperFeeReportTests(unittest.TestCase):
    def test_reports_each_leg_fee_rate_amount_and_asset_as_simulated(self):
        result = {
            "legs": [
                {"market": "BTCUSDT", "side": "buy", "fee_rate": 0.0013,
                 "fee_amount": 0.00013, "fee_asset": "BTC"},
                {"market": "BTCTMN", "side": "sell", "fee_rate": 0.0025,
                 "fee_amount": 875.0, "fee_asset": "TMN"},
                {"market": "USDTMN", "side": "sell", "fee_rate": 0.0025,
                 "fee_amount": 2.5, "fee_asset": "TMN"},
            ]
        }

        lines = _paper_fee_report_lines(result)
        report = "\\n".join(lines)

        self.assertIn("برآورد شبیه‌سازی است، نه کارمزد واقعی معامله", report)
        self.assertIn("مرحله 1 | BTCUSDT | buy | نرخ کارمزد: 0.1300٪ | مبلغ: 0.00013 BTC", report)
        self.assertIn("مرحله 2 | BTCTMN | sell | نرخ کارمزد: 0.2500٪ | مبلغ: 875 TMN", report)
        self.assertIn("مرحله 3 | USDTMN | sell | نرخ کارمزد: 0.2500٪ | مبلغ: 2.5 TMN", report)

    def test_invalid_or_non_finite_fee_values_are_not_reported_as_numbers(self):
        result = {
            "legs": [
                {"market": "BADUSDT", "side": "buy", "fee_rate": float("nan"),
                 "fee_amount": 1.0, "fee_asset": "BAD"},
                {"market": "MISSUSDT", "side": "sell", "fee_rate": "invalid",
                 "fee_amount": 2.0, "fee_asset": "USDT"},
            ]
        }

        lines = _paper_fee_report_lines(result)
        report = "\\n".join(lines)

        self.assertEqual(sum("نامعتبر/ناموجود" in line for line in lines), 2)
        self.assertNotIn("nan", report.lower())
        self.assertNotIn("invalid", report.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
