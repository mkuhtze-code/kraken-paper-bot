"""Tests for the trend-following rules in strategy.py."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import strategy  # noqa: E402

T0 = 1_700_000_000
STEP = 4 * 3600


def candles_from_closes(closes, highs=None, lows=None):
    out = []
    for i, c in enumerate(closes):
        h = highs[i] if highs else c + 0.5
        l = lows[i] if lows else c - 0.5
        out.append({"t": T0 + i * STEP, "o": c, "h": h, "l": l, "c": c, "v": 1.0})
    return out


def uptrend(n=60, start=100.0, step=1.0):
    """Steady rising market: every rule should pass at the last candle."""
    closes = [start + step * (i + 1) for i in range(n)]
    highs = [c + 0.5 for c in closes]
    lows = [c - 0.5 for c in closes]
    return candles_from_closes(closes, highs, lows)


class StopTests(unittest.TestCase):
    def test_stop_is_always_2pct_below_entry(self):
        for price in (1.0, 100.0, 61230.55, 0.00012345, 48500.0):
            stop = strategy.stop_price(price)
            self.assertLess(stop, price)
            self.assertAlmostEqual(stop, price * (1 - strategy.STOP_PCT), places=12)

    def test_stop_never_above_entry_for_tiny_prices(self):
        price = 1e-9
        self.assertLess(strategy.stop_price(price), price)

    def test_distance_to_stop(self):
        self.assertAlmostEqual(strategy.distance_to_stop_pct(100.0, 98.0), 2.0)
        self.assertAlmostEqual(strategy.distance_to_stop_pct(102.0, 98.0), 3.9215686, places=5)
        self.assertEqual(strategy.distance_to_stop_pct(0, 98.0), 0.0)

    def test_constants_are_conservative(self):
        self.assertLessEqual(strategy.RISK_PCT, 0.01)
        self.assertEqual(strategy.STOP_PCT, 0.02)
        self.assertEqual(strategy.MA_PERIOD, 50)
        self.assertEqual(strategy.BREAKOUT_LOOKBACK, 20)


class EntryRuleTests(unittest.TestCase):
    def test_uptrend_gives_buy_signal(self):
        res = strategy.evaluate_entry(uptrend())
        self.assertTrue(res["ok"], res["reason"])
        self.assertTrue(res["above_ma"])
        self.assertTrue(res["fresh_high"])
        self.assertTrue(res["ma_rising"])
        self.assertIn("Trend up", res["reason"])
        self.assertIn("50-bar average", res["reason"])

    def test_flat_market_gives_no_signal(self):
        res = strategy.evaluate_entry(candles_from_closes([100.0] * 60))
        self.assertFalse(res["ok"])
        self.assertFalse(res["above_ma"])
        self.assertFalse(res["fresh_high"])
        self.assertFalse(res["ma_rising"])
        self.assertIn("No entry", res["reason"])

    def test_downtrend_gives_no_signal(self):
        c = uptrend()
        c.reverse()  # falling closes
        c = [dict(x, t=T0 + i * STEP) for i, x in enumerate(c)]
        res = strategy.evaluate_entry(c)
        self.assertFalse(res["ok"])
        self.assertFalse(res["above_ma"])
        self.assertIn("not above", res["reason"])

    def test_not_enough_history(self):
        res = strategy.evaluate_entry(uptrend(n=20))
        self.assertFalse(res["ok"])
        self.assertIn("Not enough history", res["reason"])

    def test_above_average_but_no_fresh_high_is_rejected(self):
        c = uptrend()
        prior_high = c[-2]["h"]
        c[-1]["c"] = prior_high - 0.1  # below the last 20-bar high
        c[-1]["h"] = prior_high - 0.1
        res = strategy.evaluate_entry(c)
        self.assertFalse(res["ok"])
        self.assertTrue(res["above_ma"])
        self.assertFalse(res["fresh_high"])
        self.assertTrue(res["ma_rising"])
        self.assertIn("fresh higher high", res["reason"])

    def test_fresh_high_but_average_not_rising_is_rejected(self):
        # Mostly flat bars, one fresh high at the end. Five old bars are a bit
        # higher than the five newest ones, so the 50-bar average falls slightly.
        closes = [100.0] * 60
        for i in range(5, 10):
            closes[i] = 105.0
        closes[-1] = 120.0
        c = candles_from_closes(closes)
        res = strategy.evaluate_entry(c)
        self.assertFalse(res["ok"])
        self.assertTrue(res["above_ma"])
        self.assertTrue(res["fresh_high"])
        self.assertFalse(res["ma_rising"])
        self.assertIn("not rising", res["reason"])

    def test_exactly_the_breakout_high_is_not_enough(self):
        c = uptrend()
        prior_high = c[-2]["h"]
        c[-1]["c"] = prior_high  # equal is not a higher high
        c[-1]["h"] = prior_high
        res = strategy.evaluate_entry(c)
        self.assertFalse(res["fresh_high"])

    def test_new_high_but_below_average_is_rejected(self):
        c = uptrend()
        c[-1]["c"] = c[-1]["h"] = max(x["h"] for x in c[:-1]) + 1
        # Force the average above the close by lifting older closes.
        for bar in c[-50:-1]:
            bar["c"] += 40
            bar["h"] += 40
            bar["l"] += 40
        res = strategy.evaluate_entry(c)
        self.assertFalse(res["ok"])
        self.assertFalse(res["above_ma"])


class ExitRuleTests(unittest.TestCase):
    def test_uptrend_is_not_broken(self):
        res = strategy.evaluate_exit(uptrend())
        self.assertFalse(res["broken"])
        self.assertIn("Trend intact", res["reason"])

    def test_close_below_average_breaks_the_trend(self):
        c = uptrend()
        c.append({"t": T0 + len(c) * STEP, "o": 160.0, "h": 160.0, "l": 120.0, "c": 121.0, "v": 1.0})
        res = strategy.evaluate_exit(c)
        self.assertTrue(res["broken"])
        self.assertIn("Trend broken", res["reason"])
        self.assertLess(res["close"], res["ma"])

    def test_not_enough_history_is_not_broken(self):
        res = strategy.evaluate_exit(uptrend(n=10))
        self.assertFalse(res["broken"])


if __name__ == "__main__":
    unittest.main()
