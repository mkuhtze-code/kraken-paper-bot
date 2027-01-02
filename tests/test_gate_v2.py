"""Gate V2: pooled-trade pass test, no median condition, fixed at every level."""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import gate_v2  # noqa: E402
import importlib.util  # noqa: E402


def metrics(**kw):
    base = {
        "trades": 30, "symbols_with_trades": 2, "profit_factor": 1.21,
        "net_return_pct": 0.01, "avg_trade_usd": 0.01,
        "worst_drawdown_pct": 24.99, "median_trade_usd": -99.0,
    }
    base.update(kw)
    return base


class GateV2Tests(unittest.TestCase):
    def test_pass_with_negative_median(self):
        r = gate_v2.evaluate(metrics())
        self.assertTrue(r["passed"])
        self.assertEqual(r["median_trade_usd"], -99.0)
        self.assertIn("does not decide", r["median_note"])

    def test_minimum_pooled_trades(self):
        self.assertFalse(gate_v2.passes(metrics(trades=29)))
        self.assertTrue(gate_v2.passes(metrics(trades=30)))

    def test_minimum_symbols(self):
        self.assertFalse(gate_v2.passes(metrics(symbols_with_trades=1)))
        self.assertFalse(gate_v2.passes(metrics(symbols_with_trades=["BTC"])))
        self.assertTrue(gate_v2.passes(metrics(symbols_with_trades=["BTC", "ETH"])))

    def test_profit_factor_strictly_above_1_2(self):
        self.assertFalse(gate_v2.passes(metrics(profit_factor=1.2)))
        self.assertFalse(gate_v2.passes(metrics(profit_factor=None)))
        self.assertTrue(gate_v2.passes(metrics(profit_factor=1.2001)))

    def test_net_return_and_avg_trade_strictly_above_zero(self):
        self.assertFalse(gate_v2.passes(metrics(net_return_pct=0)))
        self.assertFalse(gate_v2.passes(metrics(net_return_pct=-0.01)))
        self.assertFalse(gate_v2.passes(metrics(avg_trade_usd=0)))
        self.assertFalse(gate_v2.passes(metrics(avg_trade_usd=-0.01)))

    def test_drawdown_strictly_under_25(self):
        self.assertFalse(gate_v2.passes(metrics(worst_drawdown_pct=25.0)))
        self.assertFalse(gate_v2.passes(metrics(worst_drawdown_pct=25.01)))
        self.assertTrue(gate_v2.passes(metrics(worst_drawdown_pct=24.999)))

    def test_no_level_or_size_argument_changes_the_test(self):
        self.assertEqual(gate_v2.RISK_LEVELS, ("conservative", "balanced", "aggressive"))
        self.assertEqual(gate_v2.evaluate(metrics())["thresholds"], gate_v2.THRESHOLDS)
        # The function signature has no level/risk/leverage input.
        self.assertEqual(list(gate_v2.evaluate.__code__.co_varnames[:gate_v2.evaluate.__code__.co_argcount]),
                         ["metrics"])

    def test_old_gate_code_is_kept(self):
        path = os.path.join(ROOT, "tools", "price_action_research.py")
        spec = importlib.util.spec_from_file_location("par_old", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        old_pass = {"trades": 10, "profit_factor": 1.01, "net_return_pct": 0.1,
                    "median_trade_usd": 0.1}
        self.assertTrue(mod.passes_gate(old_pass))
        self.assertFalse(mod.passes_gate(dict(old_pass, trades=9)))
        self.assertFalse(mod.passes_gate(dict(old_pass, median_trade_usd=-0.01)))
        # Gate V2 differs: 10 trades is too few, negative median is allowed.
        self.assertFalse(gate_v2.passes(dict(old_pass, symbols_with_trades=2,
                                             avg_trade_usd=0.1, worst_drawdown_pct=5)))
        self.assertTrue(gate_v2.passes(metrics(trades=10 + 20, median_trade_usd=-1)))


if __name__ == "__main__":
    unittest.main()
