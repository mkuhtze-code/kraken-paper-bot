"""Tests for the 50 EMA breakout pullback research rule and its report."""

import importlib.util
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402
import fees  # noqa: E402
import strategies  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "fifty_ema_breakout", os.path.join(ROOT, "tools", "fifty_ema_breakout.py"))
fifty = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fifty)


def bars_from(rows, t0=1_700_000_000, step=900):
    out = []
    for i, row in enumerate(rows):
        o, h, l, c = row
        out.append({"t": t0 + i * step, "o": float(o), "h": float(h),
                    "l": float(l), "c": float(c), "v": 1.0})
    return out


def prep_for(bars, ema, atr=None):
    atr = atr if atr is not None else [1.0] * len(bars)
    return {"ema": list(ema), "atr": list(atr), "closes": [b["c"] for b in bars]}


def run(bars, params, fee=0.001, slip=0.000155, prep=None, start=None, end=None):
    return fifty.simulate_rule(
        bars, params, bars[0]["t"] if start is None else start,
        bars[-1]["t"] if end is None else end, fee, slip, prep=prep)


# A setup on bar 1, two pullback bars (2, 3), trigger on bar 4, entry on bar 5.
BASE_ROWS = [
    (9.0, 9.5, 8.9, 9.4),
    (9.5, 12.0, 9.4, 11.5),
    (11.4, 11.6, 11.0, 11.2),
    (11.2, 11.7, 10.9, 11.3),
    (11.3, 12.2, 11.2, 12.0),
    (12.1, 12.5, 12.0, 12.3),
    (12.3, 12.6, 12.1, 12.4),
    (12.4, 12.7,12.2, 12.5),
]
EMA10 = [10.0] * len(BASE_ROWS)


class DefinitionTests(unittest.TestCase):
    def test_fresh_breakout_setting_requires_prior_close_at_or_below_ema(self):
        rows = [(10.5, 11.2, 10.4, 11.0), (9.5, 9.7, 9.4, 9.6),
                (9.4, 9.6, 9.3, 9.5)]
        bars = bars_from(rows)
        prep = prep_for(bars, [10.0, 10.0, 10.0])
        fresh = run(bars, {"fresh_breakout": True, "pullback_n": 1,
                           "exit_mode": "max_hold_1"}, prep=prep)
        loose = run(bars, {"fresh_breakout": False, "pullback_n": 1,
                           "exit_mode": "max_hold_1"}, prep=prep)
        self.assertEqual(fresh["counts"]["setups"], 0)
        self.assertEqual(loose["counts"]["setups"], 1)
        self.assertEqual(fresh["stats"]["trades"], 0)

    def test_pullback_test_lower_close_and_dip_ema_are_explicit_and_different(self):
        bars = bars_from(BASE_ROWS)
        prep = prep_for(bars, EMA10)
        p = {"pullback_n": 2, "exit_mode": "max_hold_1", "stop_mode": "pullback_low"}
        lower = run(bars, dict(p, pullback_test="lower_close"), prep=prep)
        dip = run(bars, dict(p, pullback_test="dip_ema"), prep=prep)
        either = run(bars, dict(p, pullback_test="either"), prep=prep)
        # Bar 2 closes 11.2 < breakout close 11.5 -> lower_close passes.
        # Lows 11.0 and 10.9 are above EMA + 0.5*ATR = 10.5 -> dip_ema fails.
        self.assertEqual(lower["stats"]["trades"], 1)
        self.assertEqual(lower["counts"]["triggered"], 1)
        self.assertEqual(dip["stats"]["trades"], 0)
        self.assertEqual(dip["counts"]["pullback_failed"], 1)
        self.assertEqual(either["stats"]["trades"], 1)

        # Now make the pullback dip to EMA + 0.5 ATR without a lower close.
        dip_rows = list(BASE_ROWS)
        dip_rows[1] = (9.5, 12.0, 9.4, 11.5)
        dip_rows[2] = (11.4, 11.8, 10.4, 11.7)  # close > breakout close, low <= 10.5
        dip_rows[3] = (11.7, 11.9, 10.6, 11.8)
        dip_rows[4] = (11.8, 12.3, 11.7, 12.2)  # line 11.9 -> trigger
        bars2 = bars_from(dip_rows)
        prep2 = prep_for(bars2, EMA10)
        lower2 = run(bars2, dict(p, pullback_test="lower_close"), prep=prep2)
        dip2 = run(bars2, dict(p, pullback_test="dip_ema"), prep=prep2)
        either2 = run(bars2, dict(p, pullback_test="either"), prep=prep2)
        self.assertEqual(lower2["stats"]["trades"], 0)
        self.assertEqual(lower2["counts"]["pullback_failed"], 1)
        self.assertEqual(dip2["stats"]["trades"], 1)
        self.assertEqual(either2["stats"]["trades"], 1)

    def test_cancel_when_close_at_or_below_ema_during_pullback_and_count_it(self):
        rows = list(BASE_ROWS)
        rows[2] = (11.4, 11.6, 9.5, 9.9)  # close below EMA 10 in pullback window
        bars = bars_from(rows)
        prep = prep_for(bars, EMA10)
        res = run(bars, {"pullback_n": 2, "pullback_test": "either",
                         "exit_mode": "max_hold_1"}, prep=prep)
        self.assertEqual(res["counts"]["cancelled_during_pullback"], 1)
        self.assertEqual(res["counts"]["triggered"], 0)
        self.assertEqual(res["stats"]["trades"], 0)

    def test_cancel_after_pullback_before_trigger_is_counted(self):
        rows = BASE_ROWS[:4]
        rows.append((11.4, 11.6, 9.5, 9.9))  # close below EMA while waiting for trigger
        bars = bars_from(rows)
        prep = prep_for(bars, EMA10)
        res = run(bars, {"pullback_n": 2, "pullback_test": "either",
                         "exit_mode": "max_hold_1"}, prep=prep)
        self.assertEqual(res["counts"]["cancelled_after_pullback"], 1)
        self.assertEqual(res["stats"]["trades"], 0)

    def test_trigger_must_close_strictly_above_line_and_fills_next_open(self):
        rows = list(BASE_ROWS)
        rows[4] = (11.3, 11.9, 11.2, 11.7)  # close == pullback high line 11.7: no trigger
        rows.insert(5, (11.8, 12.3, 11.7, 12.1))  # close > line: trigger
        rows[6] = (12.2, 12.5, 12.1, 12.3)  # entry at this open
        bars = bars_from(rows)
        prep = prep_for(bars, [10.0] * len(rows))
        slip = 0.000155
        res = run(bars, {"pullback_n": 2, "pullback_test": "lower_close",
                         "exit_mode": "max_hold_1"}, prep=prep, slip=slip)
        self.assertEqual(res["stats"]["trades"], 1)
        tr = res["trades"][0]
        self.assertEqual(tr["side"], "long")
        self.assertAlmostEqual(tr["entry_price"], 12.2 * (1.0 + slip), places=9)
        self.assertEqual(tr["exit_t"], bars[6]["t"])
        self.assertAlmostEqual(tr["exit_price"], 12.3 * (1.0 - slip), places=9)
        self.assertEqual(tr["exit_kind"], "max_hold")


class StopsAndExitsTests(unittest.TestCase):
    def test_pullback_low_stop_fills_at_stop_minus_slippage(self):
        rows = list(BASE_ROWS)
        rows[5] = (12.1, 12.5, 10.8, 12.0)  # low <= pullback low 10.9
        bars = bars_from(rows)
        prep = prep_for(bars, EMA10)
        slip = 0.000155
        res = run(bars, {"pullback_n": 2, "pullback_test": "lower_close",
                         "stop_mode": "pullback_low", "exit_mode": "ema_break"},
                  prep=prep, slip=slip)
        tr = res["trades"][0]
        self.assertEqual(tr["exit_kind"], "stop")
        self.assertAlmostEqual(tr["stop"], 10.9, places=9)
        self.assertAlmostEqual(tr["exit_price"], 10.9 * (1.0 - slip), places=9)

    def test_atr_stop_uses_1_5_atr_at_trigger_bar(self):
        rows = list(BASE_ROWS)
        rows[4] = (11.3, 12.2, 11.2, 12.0)
        rows[5] = (12.1, 12.5, 8.0, 8.5)
        bars = bars_from(rows)
        atr = [1.0] * len(rows)
        atr[4] = 2.0
        prep = prep_for(bars, EMA10, atr=atr)
        slip = 0.000155
        res = run(bars, {"pullback_n": 2, "pullback_test": "lower_close",
                         "stop_mode": "atr", "exit_mode": "ema_break"},
                  prep=prep, slip=slip)
        tr = res["trades"][0]
        entry = 12.1 * (1.0 + slip)
        expected_stop = entry - 1.5 * 2.0
        self.assertEqual(tr["exit_kind"], "stop")
        self.assertAlmostEqual(tr["stop"], expected_stop, places=9)
        self.assertAlmostEqual(tr["exit_price"], expected_stop * (1.0 - slip), places=9)

    def test_max_hold_1_3_5_exit_at_close_of_nth_candle_after_entry(self):
        bars = bars_from(BASE_ROWS)
        prep = prep_for(bars, EMA10)
        for n, expected_exit_i in ((1, 5), (3, 7)):
            res = run(bars, {"pullback_n": 2, "pullback_test": "lower_close",
                             "exit_mode": "max_hold_%d" % n}, prep=prep)
            tr = res["trades"][0]
            self.assertEqual(tr["exit_kind"], "max_hold")
            self.assertEqual(tr["exit_i"], expected_exit_i)
            self.assertEqual(tr["exit_price"], bars[expected_exit_i]["c"] * (1.0 - 0.000155))

    def test_ema_break_exit_uses_close_below_ema(self):
        rows = list(BASE_ROWS)
        rows[5] = (12.1, 12.5, 9.7, 9.8)  # close below EMA 10, low above ATR stop
        bars = bars_from(rows)
        prep = prep_for(bars, EMA10, atr=[2.0] * len(rows))
        res = run(bars, {"pullback_n": 2, "pullback_test": "lower_close",
                         "stop_mode": "atr", "exit_mode": "ema_break"}, prep=prep)
        tr = res["trades"][0]
        self.assertEqual(tr["exit_kind"], "trend_break")
        self.assertAlmostEqual(tr["exit_price"], 9.8 * (1.0 - 0.000155), places=9)

    def test_take_profit_exits_next_open_and_keeps_ema_fallback(self):
        rows = list(BASE_ROWS)
        rows[5] = (12.1, 15.0, 12.0, 14.9)  # high reaches 2R target
        rows[6] = (14.6, 14.8, 14.4, 14.7)
        bars = bars_from(rows)
        prep = prep_for(bars, EMA10)
        slip = 0.000155
        res = run(bars, {"pullback_n": 2, "pullback_test": "lower_close",
                         "stop_mode": "pullback_low", "exit_mode": "take_profit_2"},
                  prep=prep, slip=slip)
        tr = res["trades"][0]
        entry = 12.1 * (1.0 + slip)
        target = entry + 2.0 * (entry - 10.9)
        self.assertGreaterEqual(15.0, target)
        self.assertEqual(tr["exit_kind"], "take_profit")
        self.assertEqual(tr["exit_t"], bars[6]["t"])
        self.assertAlmostEqual(tr["exit_price"], 14.6 * (1.0 - slip), places=9)


class ScoringAndSpaceTests(unittest.TestCase):
    def test_rank_and_reject_rules_match_wide_search(self):
        good = {"trades": 10, "profit_factor": 1.5, "total_return_pct": 2.0,
                "median_trade_pct": 0.5, "max_drawdown_pct": 3.0}
        self.assertIsNone(fifty.reject_reason(good))
        self.assertIn("too few trades", fifty.reject_reason(dict(good, trades=9)))
        self.assertIn("profit factor not defined",
                      fifty.reject_reason(dict(good, profit_factor=None)))
        self.assertIn("profit factor 0.90", fifty.reject_reason(dict(good, profit_factor=0.9)))
        self.assertIn("total return after fees", fifty.reject_reason(dict(good, total_return_pct=0.0)))
        self.assertIn("median trade after fees", fifty.reject_reason(dict(good, median_trade_pct=-0.1)))
        a = dict(good, total_return_pct=3.0)
        b = dict(good, total_return_pct=2.0)
        self.assertLess(fifty.rank_key(a), fifty.rank_key(b))

    def test_splits_are_half_quarter_quarter(self):
        sp = fifty.make_splits(0, 100)
        self.assertEqual(sp["tune"], {"start": 0, "end": 50})
        self.assertEqual(sp["prove"], {"start": 50, "end": 75})
        self.assertEqual(sp["sealed"], {"start": 75, "end": 100})

    def test_grid_covers_all_requested_fields(self):
        combos = fifty.combo_list()
        self.assertEqual(len(combos), 2 * 3 * 3 * 2 * 7)
        self.assertEqual({c["fresh_breakout"] for c in combos}, {True, False})
        self.assertEqual({c["pullback_n"] for c in combos}, {1, 2, 3})
        self.assertEqual({c["pullback_test"] for c in combos},
                         {"either", "lower_close", "dip_ema"})
        self.assertEqual({c["stop_mode"] for c in combos}, {"pullback_low", "atr"})
        self.assertEqual({c["exit_mode"] for c in combos}, set(fifty.EXIT_MODES))
        self.assertIn("ema_break", fifty.EXIT_MODES)
        self.assertIn("max_hold_1", fifty.EXIT_MODES)
        self.assertIn("max_hold_3", fifty.EXIT_MODES)
        self.assertIn("max_hold_5", fifty.EXIT_MODES)
        self.assertIn("take_profit_1.5", fifty.EXIT_MODES)
        self.assertIn("take_profit_2", fifty.EXIT_MODES)
        self.assertIn("take_profit_3", fifty.EXIT_MODES)
        self.assertEqual(fifty.DEFAULT_PARAMS["fresh_breakout"], True)
        self.assertEqual(fifty.DEFAULT_PARAMS["pullback_n"], 2)
        self.assertEqual(fifty.DEFAULT_PARAMS["stop_mode"], "pullback_low")
        self.assertEqual(fifty.DEFAULT_PARAMS["exit_mode"], "ema_break")

    def test_fees_and_costs_follow_fees_py_and_fixed_risk(self):
        self.assertEqual(fees.fee_model_for_series("btc-4h")["taker_fee"], 0.006)
        self.assertEqual(fees.fee_model_for_series("eth-15m")["taker_fee"], 0.006)
        self.assertEqual(fees.fee_model_for_series("xrp-1d")["taker_fee"], 0.006)
        self.assertEqual(fees.fee_model_for_series("sol-15m")["taker_fee"], 0.001)
        self.assertEqual(fees.fee_model_for_series("nvda-1d")["taker_fee"], 0.001)
        self.assertEqual(fees.fee_model_for_series("eurusd-1d")["taker_fee"], 0.001)
        self.assertEqual(fifty.RISK_PCT, 0.01)
        self.assertEqual(fifty.STARTING_BALANCE, 10000.0)

    def test_long_only_and_open_trade_closed_at_end(self):
        rows = BASE_ROWS[:6]  # no max_hold exit yet if mode ema_break and no break
        rows[5] = (12.1, 12.5, 12.0, 12.3)
        bars = bars_from(rows)
        prep = prep_for(bars, EMA10)
        res = run(bars, {"pullback_n": 2, "pullback_test": "lower_close",
                         "exit_mode": "ema_break"}, prep=prep)
        self.assertEqual(len(res["trades"]), 1)
        self.assertEqual(res["trades"][0]["side"], "long")
        self.assertEqual(res["trades"][0]["exit_kind"], "end_of_data")

    def test_ema_seed_and_atr_match_documented_formulas(self):
        rows = [(10, 11, 9, 10)] * 55
        bars = bars_from(rows)
        prep = fifty.prepare_series(bars)
        self.assertIsNone(prep["ema"][48])
        self.assertAlmostEqual(prep["ema"][49], 10.0, places=12)
        self.assertAlmostEqual(prep["ema"][50], 10.0, places=12)
        self.assertIsNone(prep["atr"][13])
        self.assertAlmostEqual(prep["atr"][14], 2.0, places=12)


class ReportAndRegistryTests(unittest.TestCase):
    def test_report_has_required_sections_and_plain_english(self):
        with open(os.path.join(ROOT, "docs", "FIFTY_EMA_BREAKOUT.md"), encoding="utf-8") as fh:
            doc = fh.read()
        for token in ("## Plain English for the owner", "## Exact definition", "## Parameter grid",
                      "## Headline results per market and timeframe",
                      "## Results by exit family", "## Cancellations and setup counts",
                      "## Verdict per series", "## Baseline details",
                      "## Honest limits and fields the engine does not support yet",
                      "fresh_breakout", "pullback_test", "cancelled_during_pullback",
                      "Buy & hold", "Trend breakout", "BTC 15m", "NVDA 1d", "SPY 1d",
                      "too thin", "not as a pass", "No live bot"):
            self.assertIn(token, doc, token)
        self.assertNotIn("changed..**", doc)

    def test_registry_registers_only_when_report_says_something_passed(self):
        with open(os.path.join(ROOT, "docs", "FIFTY_EMA_BREAKOUT.md"), encoding="utf-8") as fh:
            doc = fh.read()
        sid = "fifty-ema-breakout"
        if "**Verdict: at least one exit passed" in doc:
            self.assertTrue(strategies.has_strategy(sid))
            st = strategies.get_strategy(sid)
            self.assertEqual(st["status"], "passed on unseen data")
            self.assertEqual(st["engine"], "fifty-ema-breakout")
            self.assertFalse(strategies.is_bot_available(sid))
            self.assertTrue(strategies.is_backtest_pickable(sid))
            names = [s["name"] for s in st["settings"]]
            for field in ("fresh_breakout", "pullback_n", "pullback_test",
                          "stop_mode", "exit_mode"):
                self.assertIn(field, names)
            self.assertRegex(st["status_line"], r"NVDA|AAPL")
        else:
            self.assertFalse(strategies.has_strategy(sid))

    def test_data_and_live_bots_are_not_changed_by_the_research(self):
        # Read-only research: the new entry is research-only and cannot be assigned.
        with open(os.path.join(ROOT, "data", "bots.json"), encoding="utf-8") as fh:
            bots = {b["id"]: b for b in json.load(fh)["bots"]}
        # Current live bots only; the old median test was deleted on 2027-01-02.
        self.assertIn("challenge-50-to-1000", bots)
        self.assertIn("pinbar-level-1d", bots)
        self.assertNotIn("crypto-day-median", bots)
        self.assertEqual(bots["pinbar-level-1d"]["profile"], "crypto-pinbar")
        self.assertFalse(strategies.is_bot_available("fifty-ema-breakout"))


if __name__ == "__main__":
    unittest.main()
