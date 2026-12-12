import unittest

from live.wallex_ws_rest_adapter import WallexWsRestAdapter


class FakeClock:
    def __init__(self):
        self.value = 100.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class WallexWsRestAdapterTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.rest_calls = []
        def rest(symbol):
            self.rest_calls.append(symbol)
            return {"result": {"bids": [[99, 2]], "asks": [[101, 3]]}}
        self.adapter = WallexWsRestAdapter(rest, "btctmn", 10, self.clock)

    def test_fresh_ws_both_sides_selected(self):
        self.adapter.mark_connected()
        self.assertTrue(self.adapter.ingest("BTCTMN@buyDepth", [[100, 1]]))
        self.assertTrue(self.adapter.ingest("BTCTMN@sellDepth", [[102, 1]]))
        result = self.adapter.snapshot()
        self.assertEqual((result["bid"], result["ask"]), (100, 102))
        self.assertEqual(result["sources"], {"buyDepth": "WS", "sellDepth": "WS"})
        self.assertEqual(self.rest_calls, [])

    def test_stale_ws_side_falls_back_to_rest(self):
        self.adapter.mark_connected()
        self.adapter.ingest("BTCTMN@buyDepth", [[100, 1]])
        self.adapter.ingest("BTCTMN@sellDepth", [[102, 1]])
        self.clock.advance(11)
        result = self.adapter.snapshot()
        self.assertEqual(result["sources"], {"buyDepth": "REST", "sellDepth": "REST"})
        self.assertEqual(self.rest_calls, ["BTCTMN"])

    def test_disconnect_invalidates_cached_ws_immediately(self):
        self.adapter.mark_connected()
        self.adapter.ingest("BTCTMN@buyDepth", [[100, 1]])
        self.adapter.ingest("BTCTMN@sellDepth", [[102, 1]])
        self.adapter.mark_disconnected()
        result = self.adapter.snapshot()
        self.assertEqual(result["sources"], {"buyDepth": "REST", "sellDepth": "REST"})
        self.assertFalse(self.adapter.ingest("BTCTMN@buyDepth", [[100, 1]]))

    def test_partial_ws_uses_rest_for_missing_side(self):
        self.adapter.mark_connected()
        self.adapter.ingest("BTCTMN@buyDepth", [[100, 1]])
        result = self.adapter.snapshot()
        self.assertEqual(result["sources"], {"buyDepth": "WS", "sellDepth": "REST"})

    def test_bad_channel_and_invalid_rows_rejected(self):
        self.adapter.mark_connected()
        self.assertFalse(self.adapter.ingest("ETHTMN@buyDepth", [[100, 1]]))
        self.assertFalse(self.adapter.ingest("BTCTMN@buyDepth", [["bad", 1]]))

    def test_missing_rest_fallback_fails_closed(self):
        self.adapter = WallexWsRestAdapter(lambda _: {"result": {}}, "BTCTMN", 10, self.clock)
        with self.assertRaisesRegex(RuntimeError, "no fresh WS or valid REST"):
            self.adapter.snapshot()

    def test_crossed_combined_book_fails_closed(self):
        self.adapter = WallexWsRestAdapter(
            lambda _: {"result": {"bids": [[102, 1]], "asks": [[101, 1]]}},
            "BTCTMN", 10, self.clock,
        )
        with self.assertRaisesRegex(RuntimeError, "invalid/crossed"):
            self.adapter.snapshot()


if __name__ == "__main__":
    unittest.main()
