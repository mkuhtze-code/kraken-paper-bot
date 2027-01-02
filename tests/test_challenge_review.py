"""Tests for the challenge trade review MFE/MAE maths and exit plan replays."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tools import challenge_trade_review as ctr  # noqa: E402


def candles(prices, start=1_800_000_000, step=900):
    out = []
    for i, p in enumerate(prices):
        if isinstance(p, tuple):
            o, h, l, c = p
        else:
            o = h = l = c = p
        out.append({"t": start + i * step, "o": o, "h": h, "l": l, "c": c, "samples": 1})
    return out


def trade(side="short", entry=100.0, stop=102.0, exit_price=99.5, qty=1.0,
          entry_time="2027-01-02T00:00:00Z", exit_time="2027-01-02T01:00:00Z"):
    return {"side": side, "entry_price": entry, "stop_price": stop,
            "entry_time": entry_time, "exit_time": exit_time,
            "exit_price": exit_price, "qty": qty, "pnl": 0.0, "risk_amount": 1.0}


class ExcursionMathsTests(unittest.TestCase):
    def test_short_mfe_mae_in_atr_and_r(self):
        # entry 100, stop 102 => stop distance 2, entry ATR 1
        cs = [
            {"t": ctr.ts("2027-01-02T00:00:00Z"), "o": 100, "h": 101, "l": 99.5, "c": 100},
            {"t": ctr.ts("2027-01-02T00:15:00Z"), "o": 100, "h": 100.5, "l": 98.5, "c": 99},
            {"t": ctr.ts("2027-01-02T00:30:00Z"), "o": 99, "h": 100.2, "l": 99.0, "c": 100},
        ]
        tr = trade(side="short", entry=100.0, stop=102.0, exit_price=99.5,
                   entry_time="2027-01-02T00:00:00Z", exit_time="2027-01-02T01:00:00Z")
        rows, best_fav, worst_adv = ctr.mfe_mae_rows(tr, cs, {}, 1.0, 2.0)
        self.assertEqual(len(rows), 3)
        # best favourable = entry - lowest low 98.5 = 1.5; worst adverse = high 101 - 100 = 1.0
        self.assertAlmostEqual(best_fav, 1.5)
        self.assertAlmostEqual(worst_adv, 1.0)
        # final cumulative row in ATR (entry ATR 1) and R (stop distance 2)
        self.assertAlmostEqual(rows[-1]["mfe_atr"], 1.5)
        self.assertAlmostEqual(rows[-1]["mae_atr"], 1.0)
        self.assertAlmostEqual(rows[-1]["mfe_r"], 0.75)
        self.assertAlmostEqual(rows[-1]["mae_r"], 0.5)

    def test_long_mfe_mae_mirror(self):
        cs = [
            {"t": ctr.ts("2027-01-02T00:00:00Z"), "o": 100, "h": 101.5, "l": 99.5, "c": 101},
            {"t": ctr.ts("2027-01-02T00:15:00Z"), "o": 101, "h": 102, "l": 98.0, "c": 100},
        ]
        tr = trade(side="long", entry=100.0, stop=98.0, exit_price=100.5,
                   entry_time="2027-01-02T00:00:00Z", exit_time="2027-01-02T01:00:00Z")
        rows, best_fav, worst_adv = ctr.mfe_mae_rows(tr, cs, {}, 1.0, 2.0)
        self.assertAlmostEqual(best_fav, 2.0)   # high 102 - 100
        self.assertAlmostEqual(worst_adv, 2.0)  # entry 100 - low 98
        self.assertAlmostEqual(rows[-1]["mfe_atr"], 2.0)
        self.assertAlmostEqual(rows[-1]["mae_r"], 1.0)


class ExitPlanTests(unittest.TestCase):
    def setUp(self):
        start = ctr.ts("2027-01-02T00:00:00Z")
        self.start = start
        self.candles = candles([
            (100, 100.2, 99.8, 100.0),      # entry candle
            (100.0, 100.1, 99.0, 99.2),     # falls towards target
            (99.2, 99.4, 97.8, 98.0),       # reaches -1R and below
            (98.0, 99.9, 97.9, 99.8),       # rebounds through 10-bar average
            (99.8, 102.5, 99.5, 102.4),     # stop / adverse extreme
        ], start=start)
        # Build indicators on the synthetic path.
        self.sma5 = ctr.sma_series(self.candles, 2)
        self.sma10 = ctr.sma_series(self.candles, 2)
        self.sma_maps = {"5": self.sma5, "10": self.sma10}
        self.atr = ctr.atr_series(self.candles, 2)
        self.trade = trade(side="short", entry=100.0, stop=102.0, exit_price=99.8,
                           qty=1.0,
                           entry_time="2027-01-02T00:00:00Z",
                           exit_time="2027-01-02T01:15:00Z")

    def test_baseline_uses_trend_exit_and_fees(self):
        res = ctr.simulate_plan(self.trade, self.candles, self.sma_maps, self.atr, "baseline")
        self.assertEqual(res["exit"], "trend_break")
        self.assertLess(res["pnl"], 100.0 - 99.0)  # fees and carry reduce gross

    def test_tighter_exit_uses_5_bar_average_and_differs(self):
        # Different 5/10 maps prove the plan chooses its own average.
        sma10 = {c["t"]: 0.0 for c in self.candles}   # never breaks for short
        sma5 = {c["t"]: (101.0 if i == 0 else 99.0) for i, c in enumerate(self.candles)}  # breaks on candle 2 close 99.2
        res = ctr.simulate_plan(self.trade, self.candles, {"5": sma5, "10": sma10}, self.atr, "tighter_exit")
        self.assertEqual(res["exit"], "trend_break")
        self.assertAlmostEqual(res["exit_price"], 99.2)

    def test_break_even_after_1r_moves_stop_to_fee_cover(self):
        res = ctr.simulate_plan(self.trade, self.candles, self.sma_maps, self.atr, "break_even_1r")
        self.assertIn(res["exit"], ("moved_stop", "trend_break"))
        # The stop was moved after +1R and the next candle reached it.
        self.assertEqual(res["exit"], "moved_stop")

    def test_break_even_stop_is_hit_when_price_returns(self):
        cs = candles([
            (100, 100.2, 99.8, 100.0),
            (99.0, 99.2, 97.5, 98.0),      # +1R reached (low 97.5 <= 98)
            (98.0, 101.0, 98.0, 100.0),    # returns above fee-cover stop
        ], start=self.start)
        sma = {"5": {c["t"]: 200.0 for c in cs}, "10": {c["t"]: 200.0 for c in cs}}
        res = ctr.simulate_plan(self.trade, cs, sma, {}, "break_even_1r")
        self.assertEqual(res["exit"], "moved_stop")
        self.assertAlmostEqual(res["exit_price"], round(100.0 * (1 - 2 * ctr.FEE), 2))

    def test_atr_trailing_stop(self):
        cs = candles([
            (100, 100.2, 99.8, 100.0),
            (99.0, 99.2, 97.5, 98.0),      # arms after +1R
            (98.0, 98.2, 96.0, 96.5),      # best 96, trail stop = 96 + 1 ATR
            (96.5, 100.5, 96.4, 99.8),     # hits trailing stop
        ], start=self.start)
        sma = {"5": {c["t"]: 200.0 for c in cs}, "10": {c["t"]: 200.0 for c in cs}}
        atr = ctr.atr_series(cs, 2)
        res = ctr.simulate_plan(self.trade, cs, sma, atr, "trail_atr_1r")
        self.assertEqual(res["exit"], "moved_stop")
        self.assertGreater(res["pnl"], 0.0)

    def test_partial_sell_at_1r_books_half_and_runs_remainder(self):
        res = ctr.simulate_plan(self.trade, self.candles, self.sma_maps, self.atr, "partial_1r")
        self.assertIn("partial at +1R", res["note"])
        # Half sold at 98 (deep target), remainder exited later; PnL must exceed baseline.
        base = ctr.simulate_plan(self.trade, self.candles, self.sma_maps, self.atr, "baseline")
        self.assertGreater(res["pnl"], base["pnl"])

    def test_structure_target_uses_next_swing_beyond_fees(self):
        # Previous swing low at 97.5 (confirmed by higher lows around it);
        # target is below fee cover for a short and fills on candle 3.
        cs = candles([
            (104, 104.5, 103.5, 104),
            (103.5, 104.0, 97.5, 102.0),   # pivot low? need neighbours lower than 97.5
            (102, 102.5, 101.0, 101.5),
            (101.5, 102.0, 100.5, 101.0),
            (101.0, 101.2, 100.2, 100.0),  # signal/entry candle
            (100, 100.1, 98.0, 98.5),
            (98.5, 99.0, 97.0, 97.4),      # hits 97.5
        ], start=self.start)
        tr = trade(side="short", entry=100.0, stop=102.0, exit_price=98.5,
                   entry_time=ctr.iso(self.start + 4 * 900),
                   exit_time=ctr.iso(self.start + 7 * 900))
        # Make 97.5 a true 2-bar pivot low by giving it lower neighbours? The
        # structure scan takes the swing extreme; ensure a level below entry.
        sma = {"5": {c["t"]: 200.0 for c in cs}, "10": {c["t"]: 200.0 for c in cs}}
        # Use a path where a prior 2-bar pivot low is 98.0 (below fee-cover 99.8).
        cs[1] = {"t": cs[1]["t"], "o": 103.5, "h": 104.0, "l": 98.0, "c": 102.0, "samples": 1}
        cs[2] = {"t": cs[2]["t"], "o": 102, "h": 102.5, "l": 99.0, "c": 101.5, "samples": 1}
        tr2 = dict(tr)
        res = ctr.simulate_plan(tr2, cs, sma, {}, "structure_target")
        self.assertEqual(res["exit"], "structure_target")
        # Limit target has no exit slippage but pays fees.
        self.assertAlmostEqual(res["exit_price"], 99.0)


if __name__ == "__main__":
    unittest.main()
