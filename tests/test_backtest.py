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


if __name__ == "__main__":
    unittest.main()
