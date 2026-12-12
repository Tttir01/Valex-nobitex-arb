import json
import unittest

from tools.wallex_trade_ws_diagnostic import WallexTradeWsDiagnostic


class Clock:
    def __init__(self):
        self.value = 10.0

    def __call__(self):
        return self.value


class FakeSocket:
    def __init__(self, messages):
        self.messages = list(messages)
        self.sent = []
        self.closed = False

    def send(self, message):
        self.sent.append(message)

    def recv(self):
        if self.messages:
            return self.messages.pop(0)
        raise ConnectionError("mock socket end")

    def close(self):
        self.closed = True


class WallexTradeWsDiagnosticTests(unittest.TestCase):
    def test_subscribes_only_trade_channels_and_counts_without_exposing_payload(self):
        clock = Clock()
        sock = FakeSocket([
            json.dumps(["FETTMN@trade", {"price": "123", "secret": "must-not-be-returned"}]),
            json.dumps(["XPLTMN@trade", [{"price": "456"}]]),
            json.dumps(["FETTMN@buyDepth", [[100, 1]]]),
        ])
        diagnostic = WallexTradeWsDiagnostic(
            ["FETTMN", "FILTMN", "XPLTMN"],
            ws_factory=lambda *_: sock,
            clock=clock,
        )
        result = diagnostic.run(20)
        self.assertEqual(
            [json.loads(x) for x in sock.sent],
            [["subscribe", {"channel": "FETTMN@trade"}],
             ["subscribe", {"channel": "FILTMN@trade"}],
             ["subscribe", {"channel": "XPLTMN@trade"}]],
        )
        self.assertTrue(sock.closed)
        self.assertEqual(result["symbols"]["FETTMN"]["trade_messages"], 1)
        self.assertEqual(result["symbols"]["XPLTMN"]["trade_messages"], 1)
        self.assertEqual(result["symbols"]["FILTMN"]["trade_messages"], 0)
        self.assertNotIn("secret", json.dumps(result))
        self.assertEqual(result["orders_submitted"], 0)
        self.assertFalse(result["payloads_logged"])

    def test_ignores_malformed_unknown_and_non_trade_messages(self):
        diagnostic = WallexTradeWsDiagnostic(["FETTMN"], clock=Clock())
        self.assertFalse(diagnostic.handle_message("not-json"))
        self.assertFalse(diagnostic.handle_message(
            json.dumps(["ETHTMN@trade", {"price": 1}])
        ))
        self.assertFalse(diagnostic.handle_message(
            json.dumps(["FETTMN@buyDepth", [[100, 1]]])
        ))
        self.assertTrue(diagnostic.handle_message(
            json.dumps(["FETTMN@trade", {"price": 1}]).encode()
        ))
        self.assertEqual(diagnostic.stats["FETTMN"]["messages"], 1)

    def test_rejects_invalid_duration(self):
        diagnostic = WallexTradeWsDiagnostic(["FETTMN"], clock=Clock())
        with self.assertRaises(ValueError):
            diagnostic.run(301)


if __name__ == "__main__":
    unittest.main()
