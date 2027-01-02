"""Focused tests for the exit plans and day-trader rules in the backtest study."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tools import challenge_daytrader_study as cds  # noqa: E402

START = 1_800_000_000


def mk(prices, start=START, step=900):
    s = {"t": [], "o": [], "h": [], "l": [], "c": [], "v": []}
    for i, p in enumerate(prices):
        if isinstance(p, (tuple, list)):
            o, h, l, c = p
        else:
            o = h = l = c = p
        s["t"].append(start + i * step)
        s["o"].append(float(o)); s["h"].append(float(h))
        s["l"].append(float(l)); s["c"].append(float(c)); s["v"].append(1.0)
    atr = [1.0 for _ in prices]
    ind = {"atr": atr}
    return s, ind


def flat_ma(level, n):
    return [level] * n


CFG = {"risk_pct": 0.01, "leverage": 1.0, "leverage_max": 1.0}


class ExitPlanTests(unittest.TestCase):
    def setUp(self):
        # long entry at bar 1 open 100; stop 98; bars fall then trend exit.
        self.s, self.ind = mk([
            (100, 100.2, 99.8, 100.0),      # signal bar 0? signal at bar 0 -> entry bar 1
            (100, 100.2, 99.8, 100.0),      # entry bar 1
            (100, 100.1, 99.2, 99.5),
            (99.5, 102.5, 99.4, 101.0),     # +1R reached, closes above exit MA
            (101.0, 102.0, 100.5, 101.5),
        ])
        n = len(self.s["t"])
        self.en_l = [None] * n
        self.en_s = [None] * n
        self.en_l[0] = {"stop": 98.0, "atr": 1.0}
        self.exit_ma = flat_ma(99.0, n)     # close 101 breaks above? for long exit close < ma; use 102
        self.exit_ma = flat_ma(102.0, n)    # long exit when close < 102 -> bar1 already? avoid
        self.exit_ma = [None, None, None, 102.0, 102.0]
        self.tight_ma = [None, None, 102.0, 102.0, 102.0]
        self.tight_ma = [None, 100.5, 102.0, 102.0, 102.0]

    def run_plan(self, plan, discipline=None, ma=None, tight=None):
        return cds.simulate(self.s, self.ind, self.en_l, self.en_s,
                            ma or self.exit_ma, tight or self.tight_ma,
                            0.0003, 0, len(self.s["t"]), CFG, plan=plan,
                            discipline=discipline, symbol="TEST")

    def test_baseline_enters_and_exits(self):
        r = self.run_plan("baseline")
        self.assertEqual(len(r["trades"]), 1)
        self.assertEqual(r["trades"][0]["exit_kind"], "trend_break")

    def test_tighter_exit_uses_its_own_average(self):
        # tight average breaks at bar 2 close while baseline waits for bar 3.
        r = self.run_plan("tighter_exit", tight=[None, 0.0, 101.0, 0.0, 0.0],
                          ma=[None, None, None, 102.0, 102.0])
        self.assertEqual(r["trades"][0]["exit_kind"], "trend_break")
        self.assertEqual(r["trades"][0]["exit_ts"], self.s["t"][3])  # queued at bar2 close, filled bar3 open

    def test_break_even_after_1r(self):
        # bar 3 reaches +1R (high 101.5, entry ~100): stop moves to fee cover;
        # bar 4 closes below stop? make bar 4 hit the moved stop.
        s, ind = mk([
            (100, 100.2, 99.8, 100.0),
            (100, 100.2, 99.8, 100.0),
            (100, 100.1, 99.2, 99.5),
            (99.5, 102.5, 99.4, 101.0),
            (101.0, 101.2, 100.0, 100.1),
        ])
        n = len(s["t"])
        en_l = [None] * n; en_s = [None] * n; en_l[0] = {"stop": 98.0, "atr": 1.0}
        r = cds.simulate(s, ind, en_l, en_s, [None] * n, [None] * n, 0.0003, 0, n, CFG,
                         plan="break_even_1r", symbol="TEST")
        self.assertEqual(r["trades"][0]["exit_kind"], "moved_stop")

    def test_trail_atr_1r(self):
        s, ind = mk([
            (100, 100.2, 99.8, 100.0),
            (100, 100.2, 99.8, 100.0),
            (100, 100.1, 99.2, 99.5),
            (99.5, 102.5, 99.4, 102.0),   # best 102.5, trail = 101.5
            (102.0, 102.5, 100.0, 100.5), # hits trail stop
        ])
        n = len(s["t"])
        en_l = [None] * n; en_s = [None] * n; en_l[0] = {"stop": 98.0, "atr": 1.0}
        r = cds.simulate(s, ind, en_l, en_s, [None] * n, [None] * n, 0.0003, 0, n, CFG,
                         plan="trail_atr_1r", symbol="TEST")
        self.assertEqual(r["trades"][0]["exit_kind"], "moved_stop")

    def test_partial_1r_sells_half(self):
        r = self.run_plan("partial_1r", ma=[None, None, 0.0, 102.0, 102.0],
                          tight=[None, None, 0.0, 102.0, 102.0])
        self.assertEqual(len(r["trades"]), 1)
        # half booked at +1R plus remainder exit; total should beat baseline on this path.
        base = self.run_plan("baseline", ma=[None, None, 0.0, 102.0, 102.0],
                             tight=[None, None, 0.0, 102.0, 102.0])
        self.assertGreater(r["trades"][0]["pnl"], base["trades"][0]["pnl"])

    def test_structure_target(self):
        # Prior confirmed swing high at 105; +1R target is 102. Use a small
        # swing level at 102.5 just beyond fees; target fills at 102.5.
        s, ind = mk([
            (100, 101.5, 99.5, 101.0),
            (101, 102.8, 100.5, 102.0),   # pivot high candidate
            (102, 102.2, 101.0, 101.5),
            (101.5, 101.8, 100.2, 101.0),
            (101, 101.2, 100.2, 100.5),   # signal bar
            (100.5, 101.0, 100.0, 100.8), # entry bar
            (100.8, 103.2, 100.7, 103.0), # hits structure target
        ])
        n = len(s["t"])
        en_l = [None] * n; en_s = [None] * n; en_l[4] = {"stop": 99.0, "atr": 1.0}
        sma = [None] * n
        r = cds.simulate(s, ind, en_l, en_s, sma, sma, 0.0003, 0, n, CFG,
                         plan="structure_target", symbol="TEST")
        self.assertEqual(r["trades"][0]["exit_kind"], "structure_target")


class DisciplineTests(unittest.TestCase):
    def test_quiet_last_skips_friday_last_candle(self):
        import datetime as dt
        fri = int(dt.datetime(2027, 1, 1, 23, 45, tzinfo=dt.timezone.utc).timestamp())
        s, ind = mk([
            (100, 100.2, 99.8, 100.0),
            (100, 100.2, 99.8, 100.0),
        ], start=fri)
        # Make the first bar Friday 23:45 (end Saturday) and signal there.
        en_l = [{"stop": 98.0, "atr": 1.0}, None]
        en_s = [None, None]
        base = cds.simulate(s, ind, en_l, en_s, [None, None], [None, None],
                            0.0, 0, 2, CFG, plan="baseline", symbol="TEST")
        blocked = cds.simulate(s, ind, en_l, en_s, [None, None], [None, None],
                               0.0, 0, 2, CFG, plan="baseline",
                               discipline={"quiet_last": True}, symbol="TEST")
        self.assertEqual(len(base["trades"]), 1)
        self.assertEqual(len(blocked["trades"]), 0)

    def test_daily_loss_blocks_after_two_stop_outs(self):
        # Two long signals on the same UTC day, each stops out.
        s, ind = mk([
            (100, 100.1, 99.9, 100.0),  # 0 signal 1
            (100, 100.1, 97.5, 98.0),   # 1 entry then stop hit at 98
            (98, 98.1, 97.9, 98.0),     # 2 signal 2
            (98, 98.1, 95.5, 96.0),     # 3 entry then stop hit at 96
            (96, 96.1, 95.9, 96.0),     # 4 signal 3 (blocked by rule)
            (96, 96.2, 95.8, 96.0),
        ])
        n = len(s["t"])
        en_l = [None] * n; en_s = [None] * n
        en_l[0] = {"stop": 98.0, "atr": 1.0}
        en_l[2] = {"stop": 96.0, "atr": 1.0}
        en_l[4] = {"stop": 94.0, "atr": 1.0}
        base = cds.simulate(s, ind, en_l, en_s, [None] * n, [None] * n,
                            0.0, 0, n, CFG, plan="baseline", symbol="TEST")
        rule = cds.simulate(s, ind, en_l, en_s, [None] * n, [None] * n,
                            0.0, 0, n, CFG, plan="baseline",
                            discipline={"daily_loss": True}, symbol="TEST")
        self.assertEqual(len(base["trades"]), 3)
        self.assertEqual(len(rule["trades"]), 2)

    def test_reentry_reclaim_adds_one_entry_after_stop(self):
        s, ind = mk([
            (100, 100.1, 99.9, 100.0),  # 0 signal
            (100, 100.1, 97.5, 99.0),   # 1 entry, stop hit at 98, close reclaims 98
            (99, 99.2, 98.8, 99.1),     # 2 reclaim bar -> queue re-entry
            (99.1, 99.5, 99.0, 99.3),   # 3 re-entry fills at open
            (99.3, 101.0, 99.2, 100.8), # 4 holds
        ])
        n = len(s["t"])
        en_l = [None] * n; en_s = [None] * n
        en_l[0] = {"stop": 98.0, "atr": 1.0}
        base = cds.simulate(s, ind, en_l, en_s, [None] * n, [None] * n,
                            0.0, 0, n, CFG, plan="baseline", symbol="TEST")
        rule = cds.simulate(s, ind, en_l, en_s, [None] * n, [None] * n,
                            0.0, 0, n, CFG, plan="baseline",
                            discipline={"reentry_reclaim": True}, symbol="TEST")
        self.assertEqual(len(base["trades"]), 1)
        self.assertGreaterEqual(len(rule["trades"]), 2)


if __name__ == "__main__":
    unittest.main()
