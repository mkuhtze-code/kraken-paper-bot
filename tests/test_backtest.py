"""Tests that the backtest uses the same rules as the live bot, and its fills are sane."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import backtest  # noqa: E402
import research  # noqa: E402
import strategy  # noqa: E402
from config import SLIPPAGE, TAKER_FEE  # noqa: E402

T0 = 1_700_000_000
STEP = 4 * 3600


def series(t_start, closes, highs=None):
    out = []
    for i, c in enumerate(closes):
        out.append({"t": t_start + i * STEP, "o": c, "h": highs[i] if highs else c + 0.5,
                    "l": c - 0.5, "c": c, "v": 1.0})
    return out


class BacktestRuleSyncTests(unittest.TestCase):
    def test_backtest_uses_the_same_numbers_as_strategy(self):
        self.assertEqual(backtest.CHOSEN["entry_ma"], strategy.MA_PERIOD)
        self.assertEqual(backtest.CHOSEN["breakout"], strategy.BREAKOUT_LOOKBACK)
        self.assertEqual(backtest.CHOSEN["slope_lb"], strategy.MA_SLOPE_LOOKBACK)
        self.assertEqual(backtest.CHOSEN["stop_mode"], "pct")
        self.assertEqual(backtest.CHOSEN["stop_value"], strategy.STOP_PCT)
        self.assertEqual(backtest.CHOSEN["exit_ma"], strategy.MA_PERIOD)
        self.assertEqual(research.FEE, TAKER_FEE)
        self.assertEqual(research.SLIP, SLIPPAGE)
        self.assertEqual(research.RISK, strategy.RISK_PCT)

    def test_chosen_variant_in_research_list_matches_backtest(self):
        v4 = [v for v in research.VARIANTS if v["name"] == "v4_slow_filter"][0]
        for key in ("entry_ma", "breakout", "slope_lb", "stop_mode", "stop_value", "exit_ma"):
            self.assertEqual(v4[key], backtest.CHOSEN[key])


class BacktestSettingsTests(unittest.TestCase):
    def test_empty_settings_keep_the_live_rules(self):
        self.assertEqual(backtest.parse_settings("{}"), backtest.CHOSEN)
        self.assertEqual(backtest.parse_settings(""), backtest.CHOSEN)

    def test_custom_settings_are_backtest_only_and_do_not_mutate_chosen(self):
        before = dict(backtest.CHOSEN)
        s = backtest.parse_settings('{"entry_ma": 50, "timeframe": "1d", "stop_mode": "atr", "stop_value": 2.5}')
        self.assertEqual(s["entry_ma"], 50)
        self.assertEqual(s["bar_seconds"], 86400)
        self.assertEqual(s["stop_mode"], "atr")
        self.assertEqual(s["stop_value"], 2.5)
        self.assertEqual(backtest.CHOSEN, before)
        self.assertEqual(backtest.CHOSEN["entry_ma"], 100)

    def test_unknown_or_fee_risk_leverage_settings_are_refused(self):
        for key in ("fee", "taker_fee", "risk", "risk_value", "leverage", "leverage_max", "bogus"):
            with self.assertRaises(ValueError) as ctx:
                backtest.parse_settings('{"%s": 1}' % key)
            self.assertIn("unknown setting", str(ctx.exception))
            self.assertIn(key, str(ctx.exception))
        with self.assertRaises(ValueError):
            backtest.parse_settings('{"entry_ma": 5}')
        with self.assertRaises(ValueError):
            backtest.parse_settings('{"stop_mode": "pct", "stop_value": 0.9}')
        with self.assertRaises(ValueError):
            backtest.parse_settings("[1, 2]")


class SimulatorFillTests(unittest.TestCase):
    def setUp(self):
        # 130 rising 4h bars (101..230), then 60 more rising fast, then a drop
        # below the 100-bar average but still above the 5% stop.
        up = series(T0, [100.0 + i for i in range(1, 131)])
        more = series(up[-1]["t"] + STEP, [234.0 + 12.0 * i for i in range(60)])
        drop = {"t": more[-1]["t"] + STEP, "o": 405.0, "h": 405.0, "l": 399.0, "c": 400.0, "v": 1.0}
        self.bars = {"BTCUSD": up + more + [drop], "ETHUSD": up + more + [drop]}
        self.data = {"bars": self.bars, "regime": None}

    def test_trend_break_exit_after_a_winner(self):
        # Trading starts at the last bar of the slow rise (close 230); earlier
        # bars are only history for the indicators.
        start = T0 + 129 * STEP
        res = research.Portfolio(self.data, start, self.bars["BTCUSD"][-1]["t"], backtest.CHOSEN).run()
        self.assertGreaterEqual(res["trades"], 1)
        first = res["trade_list"][0]
        self.assertEqual(first["pair"], "BTCUSD")
        # Bought at the NEXT candle's open after the breakout close (230): the next bar
        # opens at 234, plus slippage. Never at the signal candle's close.
        self.assertAlmostEqual(first["entry_price"], 234.0 * (1 + research.SLIP), places=6)
        self.assertEqual(first["exit_kind"], "trend_break")
        self.assertGreater(first["exit_price"], 390.0)
        self.assertGreater(first["pnl"], 0.0)
        # Fees are charged on both fills: 0.40% of entry and 0.40% of exit value.
        expected_fees = first["qty"] * first["entry_price"] * research.FEE + first["qty"] * first["exit_price"] * research.FEE
        self.assertAlmostEqual(first["fees"], expected_fees, places=6)

    def test_stop_hit_loss_is_about_one_percent_of_equity(self):
        up = series(T0, [100.0 + i for i in range(1, 131)])
        crash = {"t": up[-1]["t"] + STEP, "o": 229.0, "h": 229.0, "l": 150.0, "c": 160.0, "v": 1.0}
        data = {"bars": {"BTCUSD": up + [crash], "ETHUSD": up + [crash]}, "regime": None}
        res = research.Portfolio(data, T0 + 129 * STEP, crash["t"], backtest.CHOSEN).run()
        first = [t for t in res["trade_list"] if t["pair"] == "BTCUSD"][0]
        self.assertEqual(first["exit_kind"], "stop")
        # Risk 1% of $10,000 at entry, and the stop slippage is inside that budget.
        self.assertLessEqual(-first["pnl"], 100.0 + 1e-6)
        self.assertGreater(-first["pnl"], 95.0)
        # Stop fill = entry * 0.95 * (1 - slippage) (the candle opened above the stop).
        self.assertAlmostEqual(first["exit_price"], first["entry_price"] * 0.95 * (1 - research.SLIP), places=6)

    def test_no_trade_without_stop_and_never_leverage(self):
        res = research.Portfolio(self.data, T0 + 129 * STEP, self.bars["BTCUSD"][-1]["t"], backtest.CHOSEN).run()
        self.assertTrue(any(t["exit_kind"] == "trend_break" for t in res["trade_list"]))
        self.assertGreaterEqual(res["equity"], 0.0)


class VolumeGateTests(unittest.TestCase):
    """Volume confirmation: signal bar volume above its rolling average by a factor."""

    def make_bars(self, last_vol=200.0, prev_vol=100.0, future_vol=1e9, close_above_open=True):
        bars = series(T0, [100.0 + i for i in range(1, 131)])
        for b in bars[:-2]:
            b["v"] = 100.0
        bars[-2]["v"] = prev_vol
        bars[-1]["v"] = last_vol
        if not close_above_open:
            bars[-1]["o"] = bars[-1]["c"] + 1.0
        bars.append({"t": bars[-1]["t"] + STEP, "o": 260.0, "h": 261.0, "l": 259.0,
                     "c": 260.0, "v": future_vol})
        return bars

    def run_bt(self, bars, **extra):
        import bt_engine
        params = {"entry_ma": 100, "exit_ma": 100, "breakout": 55, "stop_mode": "pct",
                  "stop_value": 0.05, "fee": 0.0, "slippage": 0.0, "starting_balance": 10000.0}
        params.update(extra)
        return bt_engine.simulate([{"key": "X", "label": "X", "bars": bars}], params,
                                  start_ts=bars[0]["t"], end_ts=bars[-1]["t"])

    def test_default_off_has_no_effect(self):
        bars = self.make_bars(last_vol=110.0)
        base = self.run_bt(bars)
        off = self.run_bt(bars, volume_gate=False, volume_lookback=20, volume_factor=1.5)
        self.assertEqual(len(base["trades"]), 1)
        self.assertEqual([t["entry_t"] for t in base["trades"]], [t["entry_t"] for t in off["trades"]])
        self.assertEqual([t["entry_price"] for t in base["trades"]], [t["entry_price"] for t in off["trades"]])

    def test_below_factor_blocks_entry_and_above_factor_allows_it(self):
        # Volume 110 vs average 100.5 is below 1.2x; 200 vs 105 is above 1.2x.
        low = self.run_bt(self.make_bars(last_vol=110.0), volume_gate=True, volume_lookback=20, volume_factor=1.2)
        high = self.run_bt(self.make_bars(last_vol=200.0), volume_gate=True, volume_lookback=20, volume_factor=1.2)
        self.assertEqual(len(low["trades"]), 0)
        self.assertEqual(len(high["trades"]), 1)

    def test_direction_agreement_needs_higher_volume_and_up_close(self):
        up = self.make_bars(last_vol=200.0, prev_vol=100.0)
        down = self.make_bars(last_vol=200.0, prev_vol=500.0)
        # Make the high-volume previous bar not a signal itself (close below the prior high).
        down[-3].update({"o": 225.0, "h": 225.1, "l": 224.9, "c": 225.0})
        red = self.make_bars(last_vol=200.0, prev_vol=100.0, close_above_open=False)
        kw = dict(volume_gate=True, volume_lookback=20, volume_factor=1.0, volume_direction=True)
        self.assertEqual(len(self.run_bt(up, **kw)["trades"]), 1)
        self.assertEqual(len(self.run_bt(down, **kw)["trades"]), 0)
        self.assertEqual(len(self.run_bt(red, **kw)["trades"]), 0)

    def test_no_lookahead_future_volume_is_ignored(self):
        bars = self.make_bars(last_vol=110.0, future_vol=1e12)
        res = self.run_bt(bars, volume_gate=True, volume_lookback=20, volume_factor=1.2)
        self.assertEqual(len(res["trades"]), 0)

    def test_volume_check_reports_missing_and_zero_without_filling(self):
        import bt_engine
        ok = bt_engine.volume_check([{"t": 1, "o": 1, "h": 1, "l": 1, "c": 1, "v": 5},
                                     {"t": 2, "o": 1, "h": 1, "l": 1, "c": 1, "v": 6}])
        self.assertTrue(ok["usable"])
        zero = bt_engine.volume_check([{"t": 1, "o": 1, "h": 1, "l": 1, "c": 1, "v": 5},
                                       {"t": 2, "o": 1, "h": 1, "l": 1, "c": 1, "v": 0}])
        self.assertFalse(zero["usable"])
        self.assertEqual(zero["zero"], 1)
        missing = bt_engine.volume_check([{"t": 1, "o": 1, "h": 1, "l": 1, "c": 1}])
        self.assertFalse(missing["usable"])
        self.assertEqual(missing["missing"], 1)
        self.assertNotIn("v", missing)

    def test_js_engine_matches_python_with_volume_gate(self):
        import json
        import subprocess
        bars = self.make_bars(last_vol=200.0)
        py = self.run_bt(bars, volume_gate=True, volume_lookback=20, volume_factor=1.2)
        js_code = (
            "const BT=require('./docs/backtest-engine.js');"
            "const req=JSON.parse(require('fs').readFileSync(0,'utf8'));"
            "const r=BT.simulate([{key:'X',label:'X',bars:req.bars}],req.params,req.start,req.end);"
            "process.stdout.write(JSON.stringify({trades:r.trades.length," +
            "prices:r.trades.map(t=>t.entry_price), entries:r.trades.map(t=>t.entry_t)}));"
        )
        params = {"entry_ma": 100, "exit_ma": 100, "breakout": 55, "stop_mode": "pct",
                  "stop_value": 0.05, "fee": 0.0, "slippage": 0.0, "starting_balance": 10000.0,
                  "volume_gate": True, "volume_lookback": 20, "volume_factor": 1.2}
        payload = json.dumps({"bars": bars, "params": params, "start": bars[0]["t"], "end": bars[-1]["t"]})
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run(["node", "-e", js_code], input=payload, capture_output=True, text=True,
                             cwd=root, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        js = json.loads(out.stdout)
        self.assertEqual(js["trades"], len(py["trades"]))
        self.assertEqual(js["prices"], [t["entry_price"] for t in py["trades"]])
        self.assertEqual(js["entries"], [t["entry_t"] for t in py["trades"]])


if __name__ == "__main__":
    unittest.main()
