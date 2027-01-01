"""Tests for the fixed take-profit setting (take_profit_r) on the trend rule."""

import json
import os
import random
import shutil
import subprocess
import unittest

import bt_engine
import profiles
import registry
import strategies

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
T0 = 1_700_000_000
STEP = 4 * 3600


def take_profit_bars():
    """A trend entry at bar 130 open 234, then gaps/targets for 1.5R, 2R and 3R."""
    bars = []
    for i in range(130):
        c = 101.0 + i
        bars.append({"t": T0 + i * STEP, "o": c, "h": c + 0.5, "l": c - 0.5, "c": c})
    extra = [
        (234.0, 234.0, 233.0, 234.0),
        (240.0, 245.0, 239.0, 244.0),
        (245.0, 252.0, 244.0, 250.0),
        (260.0, 265.0, 259.0, 264.0),
        (270.0, 275.0, 269.0, 274.0),
        (280.0, 281.0, 279.0, 280.0),
    ]
    for j, (o, h, l, c) in enumerate(extra, start=130):
        bars.append({"t": T0 + j * STEP, "o": o, "h": h, "l": l, "c": c})
    return bars


def random_walk(seed, n, start_price=100.0):
    rnd = random.Random(seed)
    bars, price, t = [], start_price, T0
    for i in range(n):
        o = price
        drift = 0.006 if (i // 60) % 3 != 2 else -0.007
        c = max(0.01, o * (1.0 + drift + rnd.uniform(-0.02, 0.022)))
        h = max(o, c) * (1.0 + rnd.uniform(0.0, 0.015))
        l = min(o, c) * (1.0 - rnd.uniform(0.0, 0.015))
        bars.append({"t": t, "o": o, "h": h, "l": l, "c": c})
        price = c
        t += STEP
    return bars


BASE = dict(
    bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=18, breakout=10, slope_lb=3,
    stop_mode="pct", stop_value=0.05, fee=0.001, slippage=0.000155, starting_balance=10000.0,
)


class TakeProfitExitTests(unittest.TestCase):
    def setUp(self):
        self.bars = take_profit_bars()
        self.start = T0 + 129 * STEP
        self.end = self.bars[-1]["t"]

    def run_bt(self, bars=None, **overrides):
        series = [{"key": "X", "label": "X", "bars": bars or self.bars}]
        params = dict(BASE)
        params.update(overrides)
        return bt_engine.simulate(series, params, self.start, self.end)

    def test_take_profit_fills_at_next_open_with_fees_at_1_5_2_and_3_r(self):
        # Entry fills at bar 130 open 234 (plus slippage). With a 5% stop the
        # stop distance is 234 * 0.05 (minus/plus slippage already in stop).
        # Target = entry + r * (entry - stop_initial).
        expected = {
            1.5: (T0 + 133 * STEP, 260.0),
            2.0: (T0 + 134 * STEP, 270.0),
            3.0: (T0 + 135 * STEP, 280.0),
        }
        for r, (exit_t, next_open) in expected.items():
            res = self.run_bt(take_profit_r=r)
            self.assertGreaterEqual(len(res["trades"]), 1, r)
            tr = res["trades"][0]
            self.assertEqual(tr["exit_kind"], "take_profit", r)
            self.assertEqual(tr["exit_t"], exit_t, r)
            self.assertAlmostEqual(tr["entry_price"], 234.0 * (1.0 + BASE["slippage"]), places=9)
            # Target is based on the stop the trade was sized on.
            target = tr["entry_price"] + r * (tr["entry_price"] - tr["stop"])
            self.assertLess(tr["entry_price"], target)
            # Fill is the NEXT candle's open minus slippage, not the target.
            self.assertAlmostEqual(tr["exit_price"], next_open * (1.0 - BASE["slippage"]), places=9)
            self.assertGreater(tr["exit_price"], target)
            expected_fees = (tr["qty"] * tr["entry_price"] * BASE["fee"] +
                             tr["qty"] * tr["exit_price"] * BASE["fee"])
            self.assertAlmostEqual(tr["fees"], expected_fees, places=9)
            self.assertAlmostEqual(
                tr["pnl"],
                tr["qty"] * (tr["exit_price"] - tr["entry_price"]) - expected_fees, places=9)

    def test_take_profit_is_delayed_one_candle_not_filled_at_the_touch(self):
        # The 1.5R target (around 251.6) is touched on bar 132 (high 252).
        # The exit must fill at bar 133 open 260, never at bar 132.
        res = self.run_bt(take_profit_r=1.5)
        tr = res["trades"][0]
        self.assertEqual(tr["exit_t"], T0 + 133 * STEP)
        self.assertNotEqual(tr["exit_t"], T0 + 132 * STEP)
        # A 3R target is not touched until bar 134, so it fills at bar 135.
        tr3 = self.run_bt(take_profit_r=3.0)["trades"][0]
        self.assertEqual(tr3["exit_kind"], "take_profit")
        self.assertEqual(tr3["exit_t"], T0 + 135 * STEP)

    def test_take_profit_zero_matches_current_rule_exactly(self):
        # Missing setting (old behaviour) and explicit 0 must give identical
        # trades, prices, PnL and stats on both a one-cycle and random fixture.
        for bars in (self.bars, random_walk(7, 700)):
            series = [{"key": "X", "label": "X", "bars": bars}]
            start = bars[0]["t"] + 60 * STEP if bars is not self.bars else self.start
            end = bars[-1]["t"]
            old_params = {k: v for k, v in BASE.items() if k != "take_profit_r"}
            old = bt_engine.simulate(series, old_params, start, end)
            zero = bt_engine.simulate(series, dict(BASE, take_profit_r=0.0), start, end)
            self.assertEqual(old["trades"], zero["trades"])
            self.assertEqual(old["stats"], zero["stats"])
            self.assertNotIn("take_profit", old["stats"]["exit_kinds"])
            for tr in zero["trades"]:
                self.assertIn(tr["exit_kind"], ("stop", "stop_gap", "trend_break", "end_of_data"))

    @unittest.skipUnless(NODE, "node is not installed here; the browser engine is not run")
    def test_browser_engine_matches_python_with_take_profit(self):
        js_code = (
            "const BT=require('./docs/backtest-engine.js');"
            "const req=JSON.parse(require('fs').readFileSync(0,'utf8'));"
            "const r=BT.simulate([{key:'X',label:'X',bars:req.bars}],req.params,req.start,req.end);"
            "process.stdout.write(JSON.stringify(r.trades.map(t=>({"
            "entry_t:t.entry_t,exit_t:t.exit_t,entry_price:t.entry_price,exit_price:t.exit_price,"
            "qty:t.qty,pnl:t.pnl,fees:t.fees,exit_kind:t.exit_kind,stop:t.stop}))));"
        )
        for r in (0.0, 1.5, 2.0, 3.0):
            params = dict(BASE, take_profit_r=r)
            py = self.run_bt(take_profit_r=r)["trades"]
            payload = json.dumps({"bars": self.bars, "params": params, "start": self.start, "end": self.end})
            proc = subprocess.run([NODE, "-e", js_code], input=payload, capture_output=True, text=True,
                                  cwd=ROOT, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            js = json.loads(proc.stdout)
            self.assertEqual(len(js), len(py), r)
            for a, b in zip(js, py):
                for key in ("entry_t", "exit_t", "exit_kind"):
                    self.assertEqual(a[key], b[key], (r, key))
                for key in ("entry_price", "exit_price", "qty", "pnl", "fees", "stop"):
                    self.assertAlmostEqual(a[key], b[key], places=9, msg=str((r, key)))


class TakeProfitConfigTests(unittest.TestCase):
    def test_setting_is_in_trend_schema_and_defaults_off(self):
        for sid in ("trend-breakout", "trend-volume-gated"):
            self.assertIn("take_profit_r", strategies.setting_names(sid))
            self.assertEqual(strategies.defaults_for(sid)["take_profit_r"], 0)
        clean = strategies.validate_settings("trend-breakout", {"take_profit_r": 2})
        self.assertEqual(clean["take_profit_r"], 2.0)
        with self.assertRaises(strategies.StrategyError):
            strategies.validate_settings("trend-breakout", {"take_profit_r": 11})

    def test_live_bot_config_can_carry_the_setting_without_changing_defaults(self):
        default = profiles.get_profile("crypto", "crypto", "4h")
        self.assertEqual(default["take_profit_r"], 0.0)
        raw = {
            "id": "tp-carry", "market": "crypto", "symbol": "BTC/USD", "data_source": "kraken",
            "profile": "crypto", "wallet": 1000, "strategy_id": "trend-breakout",
            "settings": {"take_profit_r": 2},
        }
        bot = registry.normalise_bot(raw)
        self.assertEqual(bot["rule_settings"]["take_profit_r"], 2)
        prof = profiles.get_profile("crypto", "crypto", "4h", overrides=bot["rule_settings"])
        self.assertEqual(prof["take_profit_r"], 2.0)
        self.assertIn("take profit 2 x stop", prof["label"])
        # A bot with no take-profit setting keeps the old rule (off).
        raw_old = dict(raw)
        raw_old.pop("settings")
        old = registry.normalise_bot(raw_old)
        self.assertNotIn("rule_settings", old)
        self.assertEqual(profiles.get_profile("crypto", "crypto", "4h")["take_profit_r"], 0.0)


if __name__ == "__main__":
    unittest.main()
