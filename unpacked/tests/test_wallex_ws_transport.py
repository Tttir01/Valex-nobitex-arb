import json
import unittest

from live.wallex_ws_rest_adapter import WallexWsRestAdapter
from live.wallex_ws_transport import WallexWsTransport


class FakeClock:
    def __init__(self):
        self.value = 100.0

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
        raise ConnectionError("mock disconnect")

    def close(self):
        self.closed = True


class WallexWsTransportTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.adapter = WallexWsRestAdapter(
            lambda _: {"result": {"bids": [[99, 1]], "asks": [[101, 1]]}},
            "BTCTMN", 10, self.clock,
        )

    def test_subscribes_both_sides_and_ingests_depth(self):
        sock = FakeSocket([
            json.dumps(["BTCTMN@buyDepth", [[100, 1, 1]]]),
            json.dumps(["BTCTMN@sellDepth", [[102, 1, 1]]]),
        ])
        transport = WallexWsTransport(
            self.adapter, "btctmn",
            ws_factory=lambda url, timeout: sock,
        )
        with self.assertRaisesRegex(ConnectionError, "mock disconnect"):
            transport.run_once()
        self.assertEqual(
            [json.loads(item) for item in sock.sent],
            [
                ["subscribe", {"channel": "BTCTMN@buyDepth"}],
                ["subscribe", {"channel": "BTCTMN@sellDepth"}],
            ],
        )
        self.assertTrue(sock.closed)
        # Session teardown invalidates cached WS prices immediately.
        result = self.adapter.snapshot()
        self.assertEqual(result["sources"], {"buyDepth": "REST", "sellDepth": "REST"})

    def test_ignores_malformed_and_wrong_symbol_messages(self):
        transport = WallexWsTransport(self.adapter, "BTCTMN", ws_factory=lambda *_: None)
        self.adapter.mark_connected()
        self.assertFalse(transport._handle_message("not-json"))
        self.assertFalse(transport._handle_message(
            json.dumps(["ETHTMN@buyDepth", [[100, 1]]])
        ))
        self.assertFalse(transport._handle_message(
            json.dumps(["BTCTMN@buyDepth", ["invalid"]])
        ))

    def test_bytes_payload_is_supported(self):
        transport = WallexWsTransport(self.adapter, "BTCTMN", ws_factory=lambda *_: None)
        self.adapter.mark_connected()
        self.assertTrue(transport._handle_message(
            json.dumps(["BTCTMN@buyDepth", [[100, 1]]]).encode()
        ))


if __name__ == "__main__":
    unittest.main()
