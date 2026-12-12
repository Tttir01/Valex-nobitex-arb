import unittest
from tools.wallex_trade_ws_diagnostic import WallexTradeSocketIODiagnostic


class Clock:
    def __init__(self): self.value = 10.0
    def __call__(self): return self.value
    def sleep(self, seconds): self.value += seconds


class FakeSocketIO:
    def __init__(self): self.handlers = {}; self.emitted = []; self.connected = False; self.disconnected = False
    def on(self, event, handler): self.handlers[event] = handler
    def connect(self, url, **kwargs):
        self.connected = True
        self.handlers["connect"]()
        self.handlers["Broadcaster"]("FETTMN@trade", {"price": "123", "private": "never-output"})
        self.handlers["Broadcaster"]("FILTMN@trade", {"price": "456"})
        self.handlers["Broadcaster"]("ETHTMN@trade", {"price": "ignored"})
    def emit(self, event, data): self.emitted.append((event, data))
    def disconnect(self): self.disconnected = True; self.connected = False


class WallexTradeSocketIODiagnosticTests(unittest.TestCase):
    def test_documented_socketio_subscription_and_safe_counting(self):
        clock = Clock()
        client = FakeSocketIO()
        diagnostic = WallexTradeSocketIODiagnostic(
            ["FETTMN", "FILTMN", "XPLTMN"],
            client_factory=lambda: client, clock=clock, sleeper=clock.sleep)
        result = diagnostic.run(1.0)
        self.assertEqual(client.emitted, [
            ("subscribe", {"channel": "FETTMN@trade"}),
            ("subscribe", {"channel": "FILTMN@trade"}),
            ("subscribe", {"channel": "XPLTMN@trade"}),
        ])
        self.assertEqual(result["symbols"]["FETTMN"]["trade_messages"], 1)
        self.assertEqual(result["symbols"]["FILTMN"]["trade_messages"], 1)
        self.assertEqual(result["symbols"]["XPLTMN"]["trade_messages"], 0)
        self.assertTrue(client.disconnected)
        self.assertEqual(result["protocol"], "DOCUMENTED_SOCKET_IO_BROADCASTER")
        self.assertNotIn("private", str(result))
        self.assertEqual(result["orders_submitted"], 0)
        self.assertFalse(result["payloads_logged"])

    def test_rejects_malformed_unknown_and_non_trade(self):
        diagnostic = WallexTradeSocketIODiagnostic(["FETTMN"])
        self.assertFalse(diagnostic.handle_broadcaster("FETTMN@buyDepth", {}))
        self.assertFalse(diagnostic.handle_broadcaster("ETHTMN@trade", {}))
        self.assertFalse(diagnostic.handle_broadcaster(None, {}))
        self.assertTrue(diagnostic.handle_broadcaster("FETTMN@trade", {}))


    def test_reports_sanitized_connection_exception(self):
        class FailingSocketIO:
            def on(self, event, handler):
                pass
            def connect(self, url, **kwargs):
                try:
                    raise OSError("TLS handshake failed")
                except OSError as cause:
                    raise ConnectionError("handshake rejected\\napi_key=secret-value") from cause
            def disconnect(self):
                pass

        diagnostic = WallexTradeSocketIODiagnostic(
            ["FETTMN"], client_factory=FailingSocketIO)
        result = diagnostic.run(1.0)
        self.assertFalse(result["connected"])
        self.assertEqual(result["socket_errors"], 1)
        self.assertEqual(result["socket_error_type"], "ConnectionError")
        self.assertIn("handshake rejected", result["socket_error_message"])
        self.assertNotIn("secret-value", result["socket_error_message"])
        self.assertEqual(result["socket_error_stage"], "connect_or_receive")
        self.assertEqual(result["socket_error_chain"][1]["type"], "OSError")
        self.assertIn("TLS handshake failed", result["socket_error_chain"][1]["message"])
        self.assertEqual(result["orders_submitted"], 0)

    def test_rejects_invalid_duration(self):
        diagnostic = WallexTradeSocketIODiagnostic(["FETTMN"])
        with self.assertRaises(ValueError):
            diagnostic.run(301)


if __name__ == "__main__":
    unittest.main()
