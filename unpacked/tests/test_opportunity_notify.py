"""Tests for Telegram opportunity report visibility and cooldown behavior."""
# Regression coverage: unavailable freshness and untruncated multipart Telegram diagnostics.
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from live.cycle import ArbitrageOpportunity
from live.opportunity_notify import notify_opportunities


class OpportunityNotifyTests(unittest.TestCase):
    def test_corrupt_telegram_state_fails_closed_without_sending(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "history.json"
            state_path.write_text("{broken-json", encoding="utf-8")
            opportunity = ArbitrageOpportunity(
                "BTCUSDT", "wallex", "nobitex", 100.0, 102.0, 2.0, 2.0,
            )
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(state_path),
            }), patch("live.opportunity_notify.send_message") as send:
                self.assertEqual(notify_opportunities([opportunity]), 0)
            send.assert_not_called()
            self.assertEqual(state_path.read_text(encoding="utf-8"), "{broken-json")

    def test_non_object_telegram_state_fails_closed_without_sending(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "history.json"
            state_path.write_text("[]", encoding="utf-8")
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(state_path),
            }), patch("live.opportunity_notify.send_message") as send:
                self.assertEqual(notify_opportunities([]), 0)
            send.assert_not_called()

    def test_cooldown_suppresses_repeat_alert_but_lists_each_opportunity(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "history.json"
            opportunities = [
                ArbitrageOpportunity("BTCUSDT", "wallex", "nobitex", 100.0, 101.0, 0.55, 0.055),
                ArbitrageOpportunity("ETHUSDT", "nobitex", "wallex", 200.0, 202.0, 0.62, 0.062),
                ArbitrageOpportunity("XRPUSDT", "wallex", "nobitex", 1.0, 1.02, 0.71, 0.071),
                ArbitrageOpportunity("ONEUSDT", "nobitex", "wallex", 0.01, 0.0102, 0.81, 0.081),
            ]
            history = {
                "|".join((opp.symbol, opp.buy_exchange, opp.sell_exchange)): 9500
                for opp in opportunities
            }
            state_path.write_text(json.dumps(history), encoding="utf-8")
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(state_path),
                "TELEGRAM_ALERT_COOLDOWN_SECONDS": "3600",
            }), patch("live.opportunity_notify.time.time", return_value=10000), patch(
                "live.opportunity_notify.send_message"
            ) as send:
                fresh_count = notify_opportunities(opportunities, usdt_toman_rate=100000.0)

            self.assertEqual(fresh_count, 0)
            message = send.call_args.args[0]
            for symbol in ("BTCUSDT", "ETHUSDT", "XRPUSDT", "ONEUSDT"):
                self.assertIn(symbol, message)
            self.assertIn("در بازه جلوگیری از تکرار", message)
            self.assertIn("سود خالص تخمینی", message)
            self.assertIn("0.055000 USDT ≈ 5,500 تومان", message)
            self.assertIn("مجموع سود خالص تخمینی: 0.269000 USDT", message)
            self.assertIn("مجموع سود تخمینی به تومان: 26,900 تومان", message)
            self.assertIn("نرخ تبدیل زنده: هر تتر ≈ 100,000 تومان", message)
            self.assertIn("سود تحقق‌یافته نیست", message)


    def test_paper_cooldown_is_reported_without_hiding_the_opportunity(self):
        opportunity = ArbitrageOpportunity(
            "COPXONTMN", "nobitex", "wallex", 17350209, 18000007, 2.5283, 8849.16,
            quote_currency="TOMAN",
        )
        key = "COPXONTMN|nobitex|wallex"
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(Path(tmp) / "history.json"),
            }), patch("live.opportunity_notify.PUBLIC_SCAN_ONLY", False), patch(
                "live.opportunity_notify.send_message"
            ) as send:
                notify_opportunities(
                    [opportunity],
                    balance_results={key: (True, "free balances sufficient")},
                    paper_results={key: "NOT_RECORDED: FIAT_PAPER_COOLDOWN (59s)"},
                )
        message = "\\n".join(call.args[0] for call in send.call_args_list)
        self.assertIn("COPXONTMN", message)
        self.assertIn("2.528", message)
        self.assertIn("PAPER_NOT_RECORDED", message)
        self.assertIn("FIAT_PAPER_COOLDOWN (59s)", message)

    def test_more_than_twenty_qualifying_opportunities_are_all_reported(self):
        opportunities = [
            ArbitrageOpportunity(
                f"COIN{i:02d}TMN", "nobitex", "wallex", 100.0, 103.0, 2.5, 2500.0,
                quote_currency="TOMAN",
            ) for i in range(27)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(Path(tmp) / "history.json"),
            }), patch("live.opportunity_notify.send_message") as send:
                notify_opportunities(opportunities)
        combined = "\\n".join(call.args[0] for call in send.call_args_list)
        self.assertGreater(send.call_count, 1)
        for i in range(27):
            self.assertIn(f"COIN{i:02d}TMN", combined)
        self.assertNotIn("فرصت دیگر؛ برای جلوگیری", combined)

    def test_balance_results_are_reflected_per_opportunity(self):
        opportunities = [
            ArbitrageOpportunity("TOSHITMN", "wallex", "nobitex", 19.2, 19.87, 2.274, 7959,
                                 quote_currency="TOMAN"),
            ArbitrageOpportunity("BTCTMN", "wallex", "nobitex", 100000, 101000, 2.0, 7000,
                                 quote_currency="TOMAN"),
        ]
        balance_results = {
            "TOSHITMN|wallex|nobitex": (True, "free balances sufficient"),
            "BTCTMN|wallex|nobitex": (False, "insufficient BTC on nobitex"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(Path(tmp) / "history.json"),
            }), patch("live.opportunity_notify.PUBLIC_SCAN_ONLY", False), patch(
                "live.opportunity_notify.send_message"
            ) as send:
                notify_opportunities(opportunities, balance_results=balance_results)

        message = send.call_args.args[0]
        self.assertIn("کنترل موجودی آزاد: تأییدشده برای PAPER=1 | رد/مسدود=1 | نامشخص=0", message)
        self.assertIn("BALANCE_READY_PAPER_ONLY", message)
        self.assertIn("THEORETICAL_ONLY — insufficient BTC on nobitex", message)
        self.assertNotIn("ACCOUNT_STATUS_NOT_INCLUDED", message)

    def test_missing_balance_result_is_marked_unknown_not_approved(self):
        opportunity = ArbitrageOpportunity(
            "XYZTMN", "wallex", "nobitex", 10.0, 10.5, 2.0, 500.0,
            quote_currency="TOMAN",
        )
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(Path(tmp) / "history.json"),
            }), patch("live.opportunity_notify.PUBLIC_SCAN_ONLY", False), patch(
                "live.opportunity_notify.send_message"
            ) as send:
                notify_opportunities([opportunity], balance_results={})
        message = send.call_args.args[0]
        self.assertIn("نامشخص=1", message)
        self.assertIn("BALANCE_STATUS_UNKNOWN", message)
        self.assertNotIn("BALANCE_READY_PAPER_ONLY", message)

    def test_positive_rejected_scenario_shows_direction_and_separate_toman_total(self):
        diagnostic = [{
            "symbol": "XPLTMN",
            "reason": "فعالیت معاملاتی والکس قدیمی است",
            "age_seconds": 2029.6,
            "estimated_net_pct": 3.9587,
            "estimated_net_quote": 13855.537,
            "quote_currency": "TOMAN",
            "buy_exchange": "wallex",
            "sell_exchange": "nobitex",
            "buy_price": 100.0,
            "sell_price": 104.0,
        }]
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(Path(tmp) / "history.json"),
            }), patch("live.opportunity_notify.send_message") as send:
                notify_opportunities([], rejected_diagnostics=diagnostic)

        message = send.call_args.args[0]
        self.assertIn("سناریوهای دارای سود مثبت اما ردشده در کنترل ایمنی: 1", message)
        self.assertIn("جمع برآورد سناریوهای تومانی ردشده: 13,856 تومان", message)
        self.assertIn("XPLTMN | خرید wallex → فروش nobitex", message)
        self.assertIn("VWAP خرید 100 / فروش 104", message)
        self.assertIn("تا رفع علت رد، قابل اجرا نیستند", message)

    def test_rejected_stale_candidate_is_reported_as_not_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "history.json"
            diagnostic = [{
                "symbol": "TESTTMN",
                "reason": "آخرین معامله والکس بیش از ۵ دقیقه قبل بوده",
                "age_seconds": 900,
                "estimated_net_pct": 4.2,
                "estimated_net_quote": 14700,
                "quote_currency": "TOMAN",
            }]
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(state_path),
            }), patch("live.opportunity_notify.send_message") as send:
                notify_opportunities([], rejected_diagnostics=diagnostic)
            message = send.call_args.args[0]
            self.assertIn("موارد ردشده در کنترل ایمنی", message)
            self.assertIn("TESTTMN", message)
            self.assertIn("14,700 تومان", message)
            self.assertIn("قابل معامله یا سود قطعی محسوب نمی‌شوند", message)


    def test_unavailable_trade_timestamp_is_explicitly_reported(self):
        diagnostic = [{
            "symbol": "NOAGEUSDT",
            "reason": "زمان آخرین معامله والکس قابل تأیید نیست",
            "estimated_net_pct": 3.1,
            "estimated_net_quote": 0.31,
            "quote_currency": "USDT",
            "freshness_status": "unavailable",
        }]
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(Path(tmp) / "history.json"),
            }), patch("live.opportunity_notify.send_message") as send:
                notify_opportunities([], rejected_diagnostics=diagnostic)
        message = send.call_args.args[0]
        self.assertIn("NOAGEUSDT", message)
        self.assertIn("زمان آخرین معامله والکس قابل تأیید نیست", message)
        self.assertIn("عمر آخرین معامله: نامشخص (timestamp دریافت نشد)", message)
        self.assertIn("0.310000 USDT", message)

    def test_all_safety_rejections_are_sent_across_multiple_telegram_parts(self):
        diagnostics = [{
            "symbol": f"STALE{i:03d}USDT",
            "reason": "فعالیت معاملاتی والکس قدیمی است",
            "age_seconds": 600 + i,
            "estimated_net_pct": 3.0,
            "estimated_net_quote": 0.3,
            "quote_currency": "USDT",
            "buy_exchange": "wallex",
            "sell_exchange": "nobitex",
        } for i in range(35)]
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(Path(tmp) / "history.json"),
            }), patch("live.opportunity_notify.send_message") as send:
                notify_opportunities([], rejected_diagnostics=diagnostics)
        self.assertGreater(send.call_count, 1)
        combined = "\\n".join(call.args[0] for call in send.call_args_list)
        for i in range(30):
            self.assertIn(f"STALE{i:03d}USDT", combined)
        for i in range(30, 35):
            self.assertNotIn(f"STALE{i:03d}USDT", combined)
        self.assertIn("عمر آخرین معامله:", combined)
        self.assertIn("جزئیات 5 مورد ردشده دیگر", combined)
        self.assertNotIn("مورد ردشده دیگر ثبت شد", combined)



    def test_multipart_chunks_are_rate_limited(self):
        diagnostics = [{
            "symbol": f"PACE{i:03d}USDT",
            "reason": "فعالیت معاملاتی والکس قدیمی است",
            "age_seconds": 600 + i,
            "estimated_net_pct": 3.0,
            "estimated_net_quote": 0.3,
            "quote_currency": "USDT",
            "buy_exchange": "wallex",
            "sell_exchange": "nobitex",
        } for i in range(45)]
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", {
            "TELEGRAM_BOT_TOKEN": "test-token",
            "TELEGRAM_CHAT_ID": "test-chat",
            "TELEGRAM_ALERT_STATE": str(Path(tmp) / "history.json"),
            "TELEGRAM_MULTIPART_INTERVAL_SECONDS": "1.1",
        }), patch("live.opportunity_notify.send_message") as send, patch(
            "live.opportunity_notify.time.sleep"
        ) as sleep:
            self.assertEqual(notify_opportunities([], rejected_diagnostics=diagnostics), 0)
        self.assertGreater(len(send.call_args_list), 1)
        self.assertEqual(sleep.call_count, len(send.call_args_list) - 1)
        self.assertTrue(all(call.args == (1.1,) for call in sleep.call_args_list))

    def test_empty_multipart_outbox_fails_closed_and_preserves_alert_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "history.json"
            original = {
                "__telegram_outbox_v1__": {
                    "alert_keys": ["BTCUSDT|wallex|nobitex"],
                    "chunks": [],
                    "next_part": 0,
                    "report_id": "empty",
                    "sent_at": 1234,
                }
            }
            state_path.write_text(json.dumps(original), encoding="utf-8")
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(state_path),
            }), patch("live.opportunity_notify.send_message") as send:
                self.assertEqual(notify_opportunities([]), 0)
            send.assert_not_called()
            self.assertEqual(json.loads(state_path.read_text(encoding="utf-8")), original)

    def test_multipart_failure_resumes_from_last_confirmed_chunk(self):
        diagnostics = [{
            "symbol": f"RESUME{i:03d}USDT",
            "reason": "فعالیت معاملاتی والکس قدیمی است",
            "age_seconds": 600 + i,
            "estimated_net_pct": 3.0,
            "estimated_net_quote": 0.3,
            "quote_currency": "USDT",
            "buy_exchange": "wallex",
            "sell_exchange": "nobitex",
        } for i in range(45)]
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "history.json"
            env = {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(state_path),
            }
            with patch.dict("os.environ", env), patch(
                "live.opportunity_notify.send_message",
                side_effect=[None, RuntimeError("simulated second-part failure")],
            ) as first_send:
                self.assertEqual(notify_opportunities([], rejected_diagnostics=diagnostics), 0)

            saved = json.loads(state_path.read_text(encoding="utf-8"))
            outbox = saved["__telegram_outbox_v1__"]
            self.assertEqual(outbox["next_part"], 1)
            self.assertGreater(len(outbox["chunks"]), 1)
            self.assertRegex(outbox["report_id"], r"^[0-9a-f]{10}$")
            for index, chunk in enumerate(outbox["chunks"], start=1):
                self.assertTrue(chunk.startswith(
                    f"📄 گزارش {outbox['report_id']} | بخش {index} از {len(outbox['chunks'])}\n"
                ))
                self.assertLessEqual(len(chunk), 4000)
            first_confirmed_chunk = outbox["chunks"][0]

            with patch.dict("os.environ", env), patch(
                "live.opportunity_notify.send_message"
            ) as resumed_send:
                self.assertEqual(notify_opportunities([]), 0)

            resumed_chunks = [call.args[0] for call in resumed_send.call_args_list]
            # Resume every unconfirmed part of the previous report first.
            self.assertEqual(resumed_chunks[:len(outbox["chunks"]) - 1], outbox["chunks"][1:])
            self.assertNotIn(first_confirmed_chunk, resumed_chunks)
            # Then send this scan's own report instead of returning after recovery.
            self.assertIn("گزارش خودکار اسکن آربیتراژ", resumed_chunks[-1])
            self.assertIn("فرصت‌های واجد شرایط: 0", resumed_chunks[-1])
            final_state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertNotIn("__telegram_outbox_v1__", final_state)
            self.assertEqual(first_send.call_count, 2)

    def test_large_rejected_diagnostics_are_capped_but_qualified_opportunities_remain_complete(self):
        diagnostics = [
            {
                "symbol": f"REJECT{i}TMN",
                "reason": "wide spread",
                "estimated_net_pct": 1.0 - i / 1000,
                "estimated_net_quote": 1000 - i,
                "quote_currency": "TOMAN",
                "buy_exchange": "wallex",
                "sell_exchange": "nobitex",
            }
            for i in range(75)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "telegram-state.json"
            with patch.dict("os.environ", {
                "TELEGRAM_REJECTED_DIAGNOSTIC_LIMIT": "30",
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(path),
            }), patch("live.opportunity_notify.send_message") as send:
                notify_opportunities([], rejected_diagnostics=diagnostics)
            sent = "\\n".join(call.args[0] for call in send.call_args_list)
            self.assertIn("REJECT0TMN", sent)
            self.assertIn("REJECT29TMN", sent)
            self.assertNotIn("REJECT30TMN", sent)
            self.assertIn("جزئیات 45 مورد ردشده دیگر", sent)
            self.assertLessEqual(len(send.call_args_list), 3)

    def test_multipart_failure_at_late_part_resumes_from_checkpoint(self):
        chunks = [f"📄 گزارش late | بخش {i} از 29" for i in range(1, 30)]
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "history.json"
            state_path.write_text(json.dumps({
                "__telegram_outbox_v1__": {
                    "alert_keys": [],
                    "chunks": chunks,
                    "next_part": 0,
                    "report_id": "late",
                    "sent_at": 1234,
                }
            }, ensure_ascii=False), encoding="utf-8")
            env = {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(state_path),
            }
            with patch.dict("os.environ", env), patch(
                "live.opportunity_notify.send_message",
                side_effect=[None] * 25 + [RuntimeError("simulated connection reset")],
            ) as first_send, patch("live.opportunity_notify.time.sleep"):
                self.assertEqual(notify_opportunities([]), 0)

            self.assertEqual(first_send.call_count, 26)
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["__telegram_outbox_v1__"]["next_part"], 25)

            with patch.dict("os.environ", env), patch(
                "live.opportunity_notify.send_message"
            ) as resumed_send, patch("live.opportunity_notify.time.sleep"):
                self.assertEqual(notify_opportunities([]), 0)

            resumed_messages = [call.args[0] for call in resumed_send.call_args_list]
            self.assertEqual(resumed_messages[:4], chunks[25:])
            self.assertIn("گزارش خودکار اسکن آربیتراژ", resumed_messages[4])
            final_state = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertNotIn("__telegram_outbox_v1__", final_state)

if __name__ == "__main__":
    unittest.main(verbosity=2)
