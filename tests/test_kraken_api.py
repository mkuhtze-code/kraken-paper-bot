"""Tests for the Kraken public data client: retries, bad responses, parsing."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kraken_api import KrakenClient, KrakenError, parse_ohlc, parse_ticker, request_json  # noqa: E402


class FakeResponse:
    def __init__(self, body):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


OHLC_RESULT = {
    "XXBTZUSD": [
        [1700006400, "1.0", "2.0", "0.5", "1.5", "1.2", "10.0", 5],
        [1700020800, "1.5", "3.0", "1.0", "2.5", "2.2", "20.0", 8],
        [1700035200, "2.5", "3.5", "2.0", "3.0", "2.9", "30.0", 9],  # still open -> dropped
    ],
    "last": 1700020800,
}

TICKER_RESULT = {"XXBTZUSD": {"a": ["48812.1", "2", "2.0"], "b": ["48812.0", "1", "1.0"], "c": ["48812.0", "0.00006"]}}


class RequestTests(unittest.TestCase):
    def test_retries_then_succeeds(self):
        calls = {"n": 0}

        def opener(req, timeout=None):
            calls["n"] += 1
            if calls["n"] < 3:
                raise OSError("connection reset")
            return FakeResponse({"error": [], "result": TICKER_RESULT})

        data = request_json("https://example.invalid/Ticker", {"pair": "XBTUSD"}, opener=opener, sleep=lambda s: None, retries=3)
        self.assertEqual(calls["n"], 3)
        self.assertIn("result", data)

    def test_gives_up_with_kraken_error(self):
        def opener(req, timeout=None):
            raise OSError("no route to host")

        with self.assertRaises(KrakenError):
            request_json("https://example.invalid", opener=opener, sleep=lambda s: None, retries=2)
        with self.assertRaises(KrakenError):
            request_json("https://example.invalid", opener=lambda req, timeout=None: FakeResponse({"error": ["EGeneral:Temporary lockout"], "result": {}}), sleep=lambda s: None, retries=1)

    def test_bad_json_becomes_kraken_error(self):
        with self.assertRaises(KrakenError):
            request_json("https://example.invalid", opener=lambda req, timeout=None: FakeResponse(b"<html>502 Bad Gateway</html>"), sleep=lambda s: None, retries=0)

    def test_api_error_retried_then_ok(self):
        calls = {"n": 0}

        def opener(req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                return FakeResponse({"error": ["EService:Busy"], "result": {}})
            return FakeResponse({"error": [], "result": OHLC_RESULT})

        data = request_json("https://example.invalid/OHLC", opener=opener, sleep=lambda s: None, retries=2)
        self.assertEqual(calls["n"], 2)
        self.assertEqual(data["result"]["last"], 1700020800)


class ParseTests(unittest.TestCase):
    def test_parse_ohlc_drops_open_candle(self):
        candles = parse_ohlc(OHLC_RESULT, "XBTUSD")
        self.assertEqual(len(candles), 2)
        self.assertEqual([c["t"] for c in candles], [1700006400, 1700020800])
        self.assertEqual(candles[0], {"t": 1700006400, "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5, "v": 10.0})

    def test_parse_ohlc_short_result_is_an_error(self):
        with self.assertRaises(ValueError):
            parse_ohlc({"XXBTZUSD": [[1700006400, "1", "1", "1", "1", "1", "1", 1]]}, "XBTUSD")

    def test_parse_ticker(self):
        self.assertEqual(parse_ticker(TICKER_RESULT, "XBTUSD"), 48812.0)
        with self.assertRaises(ValueError):
            parse_ticker({"XXBTZUSD": {"c": ["0"]}}, "XBTUSD")

    def test_client_maps_pairs_and_wraps_errors(self):
        seen = []

        def fake_request(url, params=None):
            seen.append((url, params))
            if "OHLC" in url:
                return {"error": [], "result": OHLC_RESULT}
            return {"error": [], "result": TICKER_RESULT}

        client = KrakenClient(request=fake_request)
        self.assertEqual(len(client.candles("BTC/USD")), 2)
        self.assertEqual(client.price("BTC/USD"), 48812.0)
        self.assertEqual(seen[0][1], {"pair": "XBTUSD", "interval": 240})
        self.assertEqual(seen[1][1], {"pair": "XBTUSD"})

    def test_client_turns_bad_data_into_kraken_error(self):
        def bad_request(url, params=None):
            return {"error": [], "result": {"weird": "shape"}}

        client = KrakenClient(request=bad_request)
        with self.assertRaises(KrakenError):
            client.candles("ETH/USD")
        with self.assertRaises(KrakenError):
            client.price("ETH/USD")


if __name__ == "__main__":
    unittest.main()
