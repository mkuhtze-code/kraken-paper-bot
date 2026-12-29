"""Tests for the trend-following rules in strategy.py (rules version 2)."""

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


def uptrend(n=130, start=100.0, step=1.0):
    """Steady rising market: every rule should pass at the last candle."""
    closes = [start + step * (i + 1) for i in range(n)]
    highs = [c + 0.5 for c in closes]
    lows = [c - 0.5 for c in closes]
    return candles_from_closes(closes, highs, lows)


class StopTests(unittest.TestCase):
    def test_stop_is_always_5pct_below_entry(self):
        for price in (1.0, 100.0, 61230.55, 0.00012345, 48500.0):
            stop = strategy.stop_price(price)
            self.assertLess(stop, price)
            self.assertAlmostEqual(stop, price * (1 - strategy.STOP_PCT), places=12)

    def test_stop_never_above_entry_for_tiny_prices(self):
        price = 1e-9
        self.assertLess(strategy.stop_price(price), price)

    def test_distance_to_stop(self):
        self.assertAlmostEqual(strategy.distance_to_stop_pct(100.0, 95.0), 5.0)
        self.assertAlmostEqual(strategy.distance_to_stop_pct(102.0, 95.0), 6.8627451, places=5)
        self.assertEqual(strategy.distance_to_stop_pct(0, 95.0), 0.0)

    def test_constants_are_conservative(self):
        # Rules v2: the 1% risk cap stays; the filter is slower and the stop wider.
        self.assertLessEqual(strategy.RISK_PCT, 0.01)
        self.assertEqual(strategy.STOP_PCT, 0.05)
        self.assertEqual(strategy.MA_PERIOD, 100)
        self.assertEqual(strategy.BREAKOUT_LOOKBACK, 55)
        self.assertEqual(strategy.MA_SLOPE_LOOKBACK, 5)
        self.assertEqual(strategy.MIN_CANDLES, 105)

    def test_risk_per_unit_at_5pct_stop_is_about_18pct_of_account(self):
        # 1% risk / (5% stop + fees) -> about 18.5% of equity in the coin.
        price = 100.0
        stop = strategy.stop_price(price)
        loss_per_coin = (price - stop) + price * 0.004 + stop * 0.004
        qty = (10000.0 * strategy.RISK_PCT) / loss_per_coin
        self.assertLess(qty * price, 10000.0 * 0.20)
        self.assertGreater(qty * price, 10000.0 * 0.15)


class EntryRuleTests(unittest.TestCase):
    def test_uptrend_gives_buy_signal(self):
        res = strategy.evaluate_entry(uptrend())
        self.assertTrue(res["ok"], res["reason"])
        self.assertTrue(res["above_ma"])
        self.assertTrue(res["fresh_high"])
        self.assertTrue(res["ma_rising"])
        self.assertIn("Trend up", res["reason"])
        self.assertIn("100-bar average", res["reason"])
        self.assertIn("55-bar higher high", res["reason"])

    def test_flat_market_gives_no_signal(self):
        res = strategy.evaluate_entry(candles_from_closes([100.0] * 130))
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
        res = strategy.evaluate_entry(uptrend(n=60))
        self.assertFalse(res["ok"])
        self.assertIn("Not enough history", res["reason"])

    def test_above_average_but_no_fresh_high_is_rejected(self):
        c = uptrend()
        prior_high = max(x["h"] for x in c[-(strategy.BREAKOUT_LOOKBACK + 1):-1])
        self.assertEqual(prior_high, c[-2]["h"])
        c[-1]["c"] = prior_high - 0.1  # below the last 55-bar high
        c[-1]["h"] = prior_high - 0.1
        res = strategy.evaluate_entry(c)
        self.assertFalse(res["ok"])
        self.assertTrue(res["above_ma"])
        self.assertFalse(res["fresh_high"])
        self.assertTrue(res["ma_rising"])
        self.assertIn("fresh higher high", res["reason"])

    def test_fresh_high_but_average_not_rising_is_rejected(self):
        # Mostly flat bars, one fresh high at the end. Five old bars (inside the
        # old 100-bar window but outside the new one) are a bit higher than the
        # five newest closes, so the 100-bar average falls slightly.
        closes = [100.0] * 130
        for i in range(len(closes) - 105, len(closes) - 100):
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
        # Force the average above the close by lifting the previous 99 closes.
        for bar in c[-100:-1]:
            bar["c"] += 60
            bar["h"] += 60
            bar["l"] += 60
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
        c.append({"t": T0 + len(c) * STEP, "o": 230.0, "h": 230.0, "l": 100.0, "c": 101.0, "v": 1.0})
        res = strategy.evaluate_exit(c)
        self.assertTrue(res["broken"])
        self.assertIn("Trend broken", res["reason"])
        self.assertIn("100-bar average", res["reason"])
        self.assertLess(res["close"], res["ma"])

    def test_not_enough_history_is_not_broken(self):
        res = strategy.evaluate_exit(uptrend(n=10))
        self.assertFalse(res["broken"])


if __name__ == "__main__":
    unittest.main()
