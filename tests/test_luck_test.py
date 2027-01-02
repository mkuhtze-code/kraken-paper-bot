"""Luck permutation test, multiple-testing correction and forward promotion checks."""
import json
import os
import random
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import edge_hunt as eh  # noqa: E402
import gate_v2  # noqa: E402
import luck_test as lt  # noqa: E402
import multiple_testing as mt  # noqa: E402


def make_bars(start=1000, n=30, step=1.0):
    t = [start + 86400 * i for i in range(n)]
    o = [100.0 + step * i for i in range(n)]
    h = [x + 0.5 for x in o]
    l = [x - 0.5 for x in o]
    c = [x + 0.2 for x in o]
    return {"t": t, "o": o, "h": h, "l": l, "c": c, "v": [10.0] * n}


class LuckPermutationTests(unittest.TestCase):
    def test_trade_specs_preserve_symbol_side_hold_and_size(self):
        bars = {"BTC": make_bars()}
        bounds = {"BTC": (0, 30)}
        real = [{
            "symbol": "BTC", "side": "long", "entry_i": 2, "exit_i": 5,
            "entry_price": 102.0, "qty": 2.0,
        }]
        specs = lt.trade_specs_from_real(real, bars, bounds, {"BTC": 30})
        self.assertEqual(len(specs), 1)
        s = specs[0]
        self.assertEqual((s["symbol"], s["side"], s["hold"], s["notional"]),
                         ("BTC", "long", 3, 204.0))
        self.assertAlmostEqual(s["slip"], 0.003)
        self.assertEqual((s["start_i"], s["end_i"]), (0, 30))

    def test_random_trial_uses_fee_slippage_and_hold(self):
        bars = {"BTC": make_bars(step=1.0)}
        spec = [{
            "symbol": "BTC", "side": "long", "hold": 3, "notional": 1000.0,
            "slip": 0.0, "bar_seconds": 86400, "start_i": 0, "end_i": 30,
        }]
        rng = random.Random(0)
        # Pick a seed whose first choice is known, then compute by hand.
        r = rng.randint(0, 26)
        rng = random.Random(0)
        net, pf = lt.random_trial(spec, bars, rng)
        entry = bars["BTC"]["o"][r]
        exit_ = bars["BTC"]["c"][r + 3]
        qty = 1000.0 / entry
        pnl = qty * (exit_ - entry) - 1000.0 * lt.FEE - qty * exit_ * lt.FEE
        self.assertAlmostEqual(net, pnl / lt.START * 100.0, places=6)
        self.assertEqual(pf, float("inf"))  # profitable random trade

    def test_trials_are_seeded_and_reproducible(self):
        bars = {"BTC": make_bars(step=0.5)}
        specs = [{
            "symbol": "BTC", "side": "long", "hold": 2, "notional": 500.0,
            "slip": 0.0003, "bar_seconds": 86400, "start_i": 0, "end_i": 25,
        }] * 4
        a = lt.run_trials(specs, bars, trials=20, seed=7)
        b = lt.run_trials(specs, bars, trials=20, seed=7)
        c = lt.run_trials(specs, bars, trials=20, seed=8)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_summarize_share_rank_and_five_percent_rule(self):
        trials = [(-1.0, 0.5), (0.0, 1.0), (1.0, 1.5), (2.0, 2.0), (3.0, 2.5)]
        s = lt.summarize(1.0, 1.5, trials)
        # match or beat includes equal: net 3/5, PF 3/5; rank counts strictly greater.
        self.assertAlmostEqual(s["share_match_or_beat_net"], 0.6)
        self.assertEqual(s["rank_net"], 3)
        self.assertEqual(s["verdict"], "REJECTED_LUCK")
        self.assertEqual(s["status"], "REJECTED_LUCK")
        self.assertEqual(s["luck_verdict"], "luck-suspect")
        # Exactly 5% is not "more than 5%": use 40 trials with 2 matches.
        trials40 = [(-1.0, 0.5)] * 38 + [(1.0, 1.0), (1.1, 1.1)]
        s2 = lt.summarize(1.0, 1.0, trials40)
        self.assertAlmostEqual(s2["share_match_or_beat_net"], 0.05)
        self.assertEqual(s2["verdict"], "holds vs random")
        trials41 = trials40 + [(1.0, 1.0)]
        s3 = lt.summarize(1.0, 1.0, trials41)
        self.assertGreater(s3["share_match_or_beat_net"], 0.05)
        self.assertEqual(s3["verdict"], "REJECTED_LUCK")


class MultipleTestingMathTests(unittest.TestCase):
    def test_bonferroni_multiplies_and_caps_at_one(self):
        self.assertAlmostEqual(mt.adjust_bonferroni(0.01, 5), 0.05)
        self.assertEqual(mt.adjust_bonferroni(0.03, 1440), 1.0)
        self.assertEqual(mt.adjust_bonferroni(0.0, 481), 0.0)
        self.assertEqual(mt.adjust_bonferroni(0.2, 0), 0.2)  # at least one try
        self.assertEqual(mt.adjust_bonferroni(-0.1, 10), 0.0)

    def test_benjamini_hochberg_values(self):
        p = [0.01, 0.04, 0.03, 0.002]
        q = mt.benjamini_hochberg(p)
        # sorted p: .002(rank1)->.008, .01(2)->.02, .03(3)->.04, .04(4)->.04
        expected = [0.02, 0.04, 0.04, 0.008]
        for got, want in zip(q, expected):
            self.assertAlmostEqual(got, want)
        self.assertEqual(mt.benjamini_hochberg([]), [])

    def test_committed_passes_carry_line_and_forward_pending(self):
        ledger = json.load(open(os.path.join(ROOT, "data", "edge_hunt", "ledger.json"),
                                encoding="utf-8"))
        passes = [e for e in ledger["tested"].values() if e["verdict"] == "PASS"]
        rejected = [e for e in ledger["tested"].values()
                    if e["verdict"] == gate_v2.REJECTED_LUCK_LABEL]
        # Pass counts updated: 7 old ledger passes -> 5 valid + 2 REJECTED_LUCK.
        self.assertEqual(len(passes), 5)
        self.assertEqual(len(rejected), 2)
        for e in passes:
            self.assertIn("forward_test", e)
            self.assertIn("promotion", e)
            self.assertEqual(e["promotion"], gate_v2.FORWARD_PENDING_LABEL)
            line = e["multiple_testing"]["line"]
            self.assertIn("tried ", line)
            self.assertIn("settings in this family, chance-adjusted chance this is luck is", line)
            self.assertIn("luck_test", e)
        for e in rejected:
            self.assertEqual(e["status"], gate_v2.REJECTED_LUCK_LABEL)
            self.assertEqual(e["promotion"], gate_v2.REJECTED_LUCK_LABEL)
            self.assertFalse(e["eligible_for_promotion"])
            self.assertIn("rejection", e)
            self.assertIn("multiple_testing", e)
            self.assertEqual(e["luck_test"]["luck_verdict"], "luck-suspect")
        # Latest rollup carries the same fields and matches the served copy.
        latest = json.load(open(os.path.join(ROOT, "data", "edge_hunt", "latest.json"),
                                encoding="utf-8"))
        page = json.load(open(os.path.join(ROOT, "docs", "data", "edge_hunt", "latest.json"),
                              encoding="utf-8"))
        self.assertEqual(latest, page)
        self.assertEqual(len(latest["passes"]), 5)
        self.assertEqual(latest["pass_count"], 5)
        self.assertEqual(latest["rejected_luck_count"], 2)
        self.assertIn("forward_policy", latest)
        self.assertTrue(latest["forward_policy"]["luck_test_required"])
        for p in latest["passes"]:
            self.assertEqual(p["promotion"], gate_v2.FORWARD_PENDING_LABEL)
            self.assertIn("chance-adjusted chance this is luck is", p["multiple_testing"]["line"])
        rejected_keys = {e["setting_key"] for e in rejected}
        self.assertFalse(any(p.get("setting_key") in rejected_keys for p in latest["passes"]))
        self.assertTrue(all(p["status"] == gate_v2.REJECTED_LUCK_LABEL
                            for p in latest["rejected_luck"]))
        # Registry replacement flags show for families with no valid pass left.
        registry = eh.load_registry(os.path.join(ROOT, "data", "edge_hunt", "registry.json"))
        repl = eh.needs_replacement_families(registry)
        repl_ids = {r["family"] for r in repl}
        self.assertEqual(repl_ids, {"volume_breakout_daily",
                                    "volatility_scaled_breakout_b55", "daily_20_10"})
        self.assertEqual(latest["families_needing_replacement_count"], 3)
        self.assertEqual({r["family"] for r in latest["families_needing_replacement"]}, repl_ids)
        # Grid selected rows: 10 historical sealed passes -> 6 valid + 4 rejected.
        grid = json.load(open(os.path.join(ROOT, "data", "gate_v2_grid_20270102.json"),
                              encoding="utf-8"))
        selected_passes = [s for fam in ("volume_breakout", "pinbar")
                           for obj in grid["results"][fam].values()
                           for s in obj["selected"] if s["gate_v2"]["passed"]]
        self.assertEqual(len(selected_passes), 10)
        valid_selected = [s for fam in ("volume_breakout", "pinbar")
                          for obj in grid["results"][fam].values()
                          for s in obj.get("passing_selected", [])]
        rejected_selected = [s for fam in ("volume_breakout", "pinbar")
                             for obj in grid["results"][fam].values()
                             for s in obj.get("rejected_luck_selected", [])]
        self.assertEqual(len(valid_selected), 6)
        self.assertEqual(len(rejected_selected), 4)
        self.assertEqual(len(grid["passing_selected"]), 6)
        self.assertEqual(len(grid["rejected_luck_selected"]), 4)
        for s in valid_selected:
            self.assertIn("multiple_testing", s)
            self.assertEqual(s["promotion"], gate_v2.FORWARD_PENDING_LABEL)
            self.assertEqual(s["status"], "PASS")
            self.assertTrue(s["gate_v2"]["passed"])
        for s in rejected_selected:
            self.assertEqual(s["status"], gate_v2.REJECTED_LUCK_LABEL)
            self.assertEqual(s["promotion"], gate_v2.REJECTED_LUCK_LABEL)
            self.assertFalse(s["eligible_for_promotion"])
            self.assertIn("rejection", s)
        # Re-judge rows: 4 sealed Gate V2 rows -> 2 valid + 2 rejected.
        rej = json.load(open(os.path.join(ROOT, "data", "gate_v2_rejudge_20270102.json"),
                             encoding="utf-8"))
        rej_passes = [c for c in rej["candidates"].values()
                      if c["splits"]["sealed"]["gate_v2"]["passed"]]
        self.assertEqual(len(rej_passes), 4)
        rej_valid = [c for c in rej_passes
                     if c["splits"]["sealed"].get("status") == "PASS"]
        rej_rejected = [c for c in rej_passes
                        if c["splits"]["sealed"].get("status") == gate_v2.REJECTED_LUCK_LABEL]
        self.assertEqual(len(rej_valid), 2)
        self.assertEqual(len(rej_rejected), 2)
        for c in rej_valid:
            self.assertIn("multiple_testing", c["splits"]["sealed"])
            self.assertEqual(c["splits"]["sealed"]["promotion"],
                             gate_v2.FORWARD_PENDING_LABEL)
            self.assertTrue(c["splits"]["sealed"]["gate_v2"]["passed"])
        for c in rej_rejected:
            self.assertEqual(c["splits"]["sealed"]["promotion"],
                             gate_v2.REJECTED_LUCK_LABEL)
            self.assertFalse(c["splits"]["sealed"]["eligible_for_promotion"])
        # Rejected rows stay in JSON history and ledger, not in passing lists.
        self.assertEqual(len(rej["candidates"]), 20)
        self.assertEqual(len(ledger["tested"]), 34)


class ForwardCheckTests(unittest.TestCase):
    def passing(self, **kw):
        base = {
            "trades": 30, "symbols_with_trades": 2, "profit_factor": 1.5,
            "net_return_pct": 2.0, "avg_trade_usd": 2.0, "worst_drawdown_pct": 10.0,
        }
        base.update(kw)
        return base

    def holds_luck(self):
        return {"verdict": "holds vs random", "status": "PASS",
                "luck_verdict": "holds vs random"}

    def suspect_luck(self):
        return {"verdict": "REJECTED_LUCK", "status": "REJECTED_LUCK",
                "luck_verdict": "luck-suspect"}

    def test_pending_until_30_forward_trades(self):
        ft = gate_v2.evaluate_forward(self.passing(trades=29), self.holds_luck())
        self.assertEqual(ft["status"], "pending")
        self.assertFalse(ft["promoted"])
        self.assertEqual(ft["label"], "sealed-block pass, forward test pending")
        ft30 = gate_v2.evaluate_forward(self.passing(trades=30), self.holds_luck())
        self.assertEqual(ft30["status"], "promoted")
        self.assertTrue(ft30["promoted"])
        self.assertEqual(ft30["label"], "PROMOTED")
        # Without a luck-test result the row cannot be promoted.
        no_luck = gate_v2.evaluate_forward(self.passing(trades=30))
        self.assertEqual(no_luck["status"], "pending")
        self.assertFalse(no_luck["promoted"])
        self.assertFalse(no_luck["luck_test_passed"])

    def test_luck_suspect_cannot_promote_even_if_forward_passes(self):
        ft = gate_v2.evaluate_forward(self.passing(trades=30), self.suspect_luck())
        self.assertEqual(ft["status"], "rejected_luck")
        self.assertFalse(ft["promoted"])
        self.assertEqual(ft["label"], gate_v2.REJECTED_LUCK_LABEL)
        m = self.passing()
        m["forward"] = self.passing(trades=30)
        m["luck_test"] = self.suspect_luck()
        r = gate_v2.evaluate(m)
        self.assertTrue(r["passed"])  # historical sealed Gate V2 result unchanged
        self.assertEqual(r["promotion"], gate_v2.REJECTED_LUCK_LABEL)
        self.assertFalse(r["eligible_for_promotion"])
        self.assertFalse(r["luck_test_passed"])
        # The same forward pass with a holds luck test is promoted.
        m["luck_test"] = self.holds_luck()
        r2 = gate_v2.evaluate(m)
        self.assertEqual(r2["promotion"], "PROMOTED")
        self.assertTrue(r2["eligible_for_promotion"])

    def test_forward_fail_keeps_sealed_pass_label(self):
        m = self.passing()
        m["forward"] = self.passing(profit_factor=0.9)
        m["luck_test"] = self.holds_luck()
        r = gate_v2.evaluate(m)
        self.assertTrue(r["passed"])  # sealed Gate V2 unchanged
        self.assertEqual(r["promotion"], "sealed-block pass, forward test failed")
        self.assertEqual(r["forward_test"]["status"], "failed")

    def test_gate_thresholds_unchanged_and_forward_optional(self):
        self.assertEqual(gate_v2.evaluate(self.passing())["thresholds"], gate_v2.THRESHOLDS)
        self.assertEqual(gate_v2.THRESHOLDS["min_pooled_trades"], 30)
        self.assertEqual(gate_v2.THRESHOLDS["min_profit_factor"], 1.2)
        self.assertEqual(gate_v2.THRESHOLDS["max_worst_drawdown_pct"], 25.0)
        self.assertEqual(gate_v2.evaluate(self.passing())["promotion"],
                         gate_v2.FORWARD_PENDING_LABEL)
        # Forward pass without luck test stays pending, not PROMOTED.
        m = self.passing()
        m["forward"] = self.passing(trades=30)
        self.assertEqual(gate_v2.evaluate(m)["promotion"],
                         gate_v2.FORWARD_PENDING_LABEL)
        self.assertFalse(gate_v2.evaluate(self.passing(trades=29))["passed"])

    def test_paper_live_trades_count_toward_forward(self):
        with tempfile.TemporaryDirectory() as td:
            bot_dir = os.path.join(td, "challenge-50-to-1000")
            os.makedirs(bot_dir)
            trades = []
            for i in range(30):
                day = "2026-12-%02d" % (2 + (i % 25))
                trades.append({
                    "pair": ("BTC/USD" if i % 2 == 0 else "ETH/USD"),
                    "side": "long", "pnl": 50.0,
                    "entry_time": day + "T01:00:00Z",
                    "exit_time": day + "T05:00:00Z",
                })
            # 2 old trades before the forward start must not count.
            for i in range(2):
                trades.append({
                    "pair": "BTC/USD", "side": "long", "pnl": 1000.0,
                    "entry_time": "2026-11-%02dT01:00:00Z" % (10 + i),
                    "exit_time": "2026-11-%02dT05:00:00Z" % (10 + i),
                })
            state = {"starting_balance": 10000.0, "trades": trades,
                     "max_drawdown_pct": 5.0}
            json.dump(state, open(os.path.join(bot_dir, "state.json"), "w"))
            fwd = eh.forward_metrics_for_setting(
                "session_filtered_1h_entry", {"session": "europe_08_16"},
                cache=None, bots_dir=td)
            self.assertEqual(fwd["trades"], 30)
            self.assertEqual(fwd["sources"]["paper_trades"], 30)
            self.assertGreater(fwd["profit_factor"], 1.2)
            ft = gate_v2.evaluate_forward(fwd, self.holds_luck())
            self.assertEqual(ft["status"], "promoted")
            self.assertEqual(ft["label"], "PROMOTED")
            # Wrong session setting does not borrow the Europe bot's trades.
            fwd_other = eh.forward_metrics_for_setting(
                "session_filtered_1h_entry", {"session": "asia_00_08"},
                cache=None, bots_dir=td)
            self.assertEqual(fwd_other["trades"], 0)
            self.assertEqual(gate_v2.evaluate_forward(fwd_other)["status"], "pending")
            # 29 matching trades stays pending.
            state["trades"] = [t for t in trades if not t["entry_time"].startswith("2026-11-")][:29]
            json.dump(state, open(os.path.join(bot_dir, "state.json"), "w"))
            fwd29 = eh.forward_metrics_for_setting(
                "session_filtered_1h_entry", {"session": "europe_08_16"},
                cache=None, bots_dir=td)
            self.assertEqual(fwd29["trades"], 29)
            self.assertEqual(gate_v2.evaluate_forward(fwd29)["status"], "pending")

    def test_make_entry_marks_pass_pending_and_keeps_verdict(self):
        fam = {"id": "session_filtered_1h_entry", "label": "Session",
               "universe": ["BTC", "ETH"]}
        e = eh.make_entry(fam, {"session": "europe_08_16"}, self.passing(),
                          "2027-01-02T00:00:00Z", "2027-01-02")
        self.assertEqual(e["verdict"], "PASS")
        self.assertEqual(e["promotion"], gate_v2.FORWARD_PENDING_LABEL)
        self.assertEqual(e["forward_test"]["status"], "pending")


if __name__ == "__main__":
    unittest.main()
