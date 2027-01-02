"""Tests for the slow momentum research tool (AQR TSMOM, ACFR, Risk Mgmt)."""

import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import time_series_momentum_study as tsm  # noqa: E402

NODE = shutil.which("node")
T0 = 1609459200  # 2021-01-01 UTC
DAY = 86400


def make_bars(closes, opens=None, start=T0):
    out = []
    for i, c in enumerate(closes):
        o = c if opens is None or opens[i] is None else opens[i]
        out.append({"t": start + i * DAY, "o": o, "h": max(o, c),
                    "l": min(o, c), "c": c, "v": 1.0})
    return out


class MomentumRuleTests(unittest.TestCase):
    def test_monthly_rebalance_and_lookback_no_lookahead(self):
        # Jan 31 2021 is index 30 (month end). Close 110 vs close 100 30 days
        # earlier gives a positive 30-day return. The fill must be Feb 1 open.
        closes = [100.0] * 70
        closes[30] = 110.0
        for i in range(31, 59):
            closes[i] = 121.0
        opens = [None] * 70
        opens[31] = 110.0
        opens[59] = 132.0
        bars = make_bars(closes, opens)
        self.assertTrue(tsm.is_rebalance_day(bars[30]["t"], bars[31]["t"], "monthly"))
        self.assertFalse(tsm.is_rebalance_day(bars[31]["t"], bars[32]["t"], "monthly"))
        # 2021-01-31 is a Sunday; weekly rebalance day is UTC Sunday.
        self.assertTrue(tsm.is_rebalance_day(bars[30]["t"], bars[31]["t"], "weekly"))

        defs = tsm.simulate_momentum(
            bars, bars[0]["t"], bars[-1]["t"], "monthly", [30], "long_only", "raw",
            slip=0.0, fee=0.0)
        self.assertGreaterEqual(len(defs["trades"]), 1)
        first = defs["trades"][0]
        self.assertEqual(first["entry_i"], 31)  # next bar open after Jan 31 close
        self.assertAlmostEqual(first["entry_t"], bars[31]["t"])
        self.assertEqual(first["exit_i"], 59)   # next month-end fill, Mar 1 open
        # Hand check: 10,000 / 110 units, sold at 132 = +2,000.
        self.assertAlmostEqual(first["pnl"], 2000.0, places=6)

        # Changing future bars after the signal cannot change the Jan 31 signal
        # or the equity curve through the Feb 1 fill.
        mutated = [dict(b) for b in bars]
        for b in mutated[32:]:
            b["o"] = b["h"] = b["l"] = b["c"] = 9999.0
        mm = tsm.simulate_momentum(
            mutated, bars[0]["t"], bars[-1]["t"], "monthly", [30], "long_only", "raw",
            slip=0.0, fee=0.0)
        self.assertAlmostEqual(mm["curve"][31][1], defs["curve"][31][1], places=9)
        self.assertEqual(mm["trades"][0]["entry_i"], 31)

        # Lookback window: 30d down, 90d and 365d up = equal-weight 1/3.
        c = [100.0] * 401
        c[400 - 30] = 110.0  # 30d return negative
        c[400 - 90] = 90.0   # 90d return positive
        c[400 - 365] = 90.0  # 365d return positive
        self.assertAlmostEqual(tsm.momentum_signal(c, 400, [30, 90, 365]), 1.0 / 3.0)
        # Not enough history for the 365-day lookback before index 365.
        self.assertIsNone(tsm.momentum_signal([100.0] * 365, 364, [30, 90, 365]))
        self.assertEqual(tsm.momentum_signal([100.0] * 400, 399, [30, 90, 365]), 0.0)

    def test_hand_checked_acfr_signals_and_five_day_hold(self):
        closes = [100.0] * 37
        for i, v in ((29, 110.0), (30, 121.0), (31, 100.0), (32, 99.0),
                     (33, 110.0), (34, 120.0), (35, 130.0), (36, 140.0)):
            closes[i] = v
        bars = make_bars(closes)
        sig = tsm.acfr_signals(bars, 28)
        self.assertEqual(sig[28:37], [0, 1, 1, -1, -1, 1, 1, 1, 1])

        res = tsm.simulate_acfr(bars, bars[0]["t"], bars[-1]["t"], mode="long_only",
                                slip=0.0, fee=0.0, borrow=0.0)
        trades = res["trades"]
        self.assertEqual(len(trades), 5)  # entries at 30, 31, 34, 35, 36
        self.assertEqual(trades[0]["entry_i"], 30)  # one bar after signal day 29
        self.assertEqual(trades[0]["exit_i"], 35)   # exactly 5 days later
        self.assertEqual(trades[0]["exit_kind"], "hold_5d")
        # Hand check with zero costs: 1/5 of 10,000 = 2,000 at open 121, sold at 130.
        self.assertAlmostEqual(trades[0]["pnl"], 2000.0 * (130.0 / 121.0 - 1.0), places=6)
        self.assertEqual(trades[1]["entry_i"], 31)
        self.assertEqual(trades[1]["exit_i"], 36)

        # Expanding rank uses only earlier 28-day returns: future bars do not
        # change signals up to day 32, and no trade fills on the signal day.
        mutated = [dict(b) for b in bars]
        for b in mutated[33:]:
            b["o"] = b["h"] = b["l"] = b["c"] = 200.0
        self.assertEqual(tsm.acfr_signals(mutated, 28)[:33], sig[:33])
        self.assertTrue(all(t["entry_i"] > 29 for t in trades))

    def test_volatility_sizing_scalar(self):
        bars = make_bars([100.0] * 60)
        closes = [b["c"] for b in bars]
        self.assertEqual(tsm.vol_scalar(bars, closes, 50, "raw", 0.01), 1.0)
        # Flat prices have zero realized vol; the scalar is undefined, not infinite.
        self.assertIsNone(tsm.vol_scalar(bars, closes, 50, "rv", 0.01))
        self.assertIsNone(tsm.vol_scalar(bars, closes, 50, "atr", 0.01))
        # 1% realized daily vol with a 1% target gives 1x (under the 3x cap).
        import math
        closes2 = [100.0]
        for i in range(1, 60):
            closes2.append(closes2[-1] * math.exp(0.01 if i % 2 == 0 else -0.01))
        bars2 = make_bars(closes2)
        sc = tsm.vol_scalar(bars2, closes2, 59, "rv", 0.01)
        self.assertIsNotNone(sc)
        self.assertGreater(sc, 0.5)
        self.assertLessEqual(sc, 3.0)

    def test_node_check_page_engine(self):
        # The page engine is not changed by this study; node --check still passes.
        if not NODE:
            self.skipTest("node not installed")
        proc = subprocess.run([NODE, "--check", os.path.join(ROOT, "docs", "backtest-engine.js")],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr[-1000:])


if __name__ == "__main__":
    unittest.main()
