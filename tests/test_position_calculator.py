"""Tests for the position calculator page and its shared bot maths."""

import json
import os
import stat
import subprocess
import sys
import unittest

import config
import fees
import ledger
import position_calculator as pc
import rules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = None
for _cand in ("/usr/bin/node", "/usr/local/bin/node", "/opt/node/bin/node"):
    if os.path.isfile(_cand) and os.access(_cand, os.X_OK):
        NODE = _cand
        break
if NODE is None:
    for _dir in os.environ.get("PATH", "").split(os.pathsep):
        _cand = os.path.join(_dir, "node")
        if os.path.isfile(_cand) and os.access(_cand, os.X_OK):
            NODE = _cand
            break


def node_json(script, payload):
    proc = subprocess.run([NODE, script], input=json.dumps(payload), capture_output=True,
                          text=True, timeout=60, cwd=ROOT)
    if proc.returncode != 0:
        raise AssertionError("node helper failed: " + proc.stderr[-2000:])
    return json.loads(proc.stdout)


class MarketCostTests(unittest.TestCase):
    def test_market_fee_and_slippage_follow_the_series_venue(self):
        for market, source, bps in (("BTC", "btc-4h", 0.30), ("ETH", "eth-4h", 0.75),
                                    ("XRP", "xrp-15m", 1.55), ("SOL", "sol-15m", 1.32)):
            d = pc.market_details(market)
            model = fees.fee_model_for_series(source)
            self.assertEqual(d["taker_fee"], model["taker_fee"])
            self.assertEqual(d["maker_fee"], model["maker_fee"])
            self.assertEqual(d["fee_model_label"], model["label"])
            self.assertEqual(d["slippage_bps"], bps)
            self.assertEqual(d["slippage_bps"], config.SLIPPAGE_BY_SYMBOL_BPS[d["name"]])
            self.assertAlmostEqual(d["slippage"], bps / 10000.0, places=12)
        # BTC/ETH/XRP cached series are Coinbase Exchange; SOL 15m is Binance.
        self.assertEqual(pc.market_details("BTC")["taker_fee"], 0.0060)
        self.assertEqual(pc.market_details("ETH")["taker_fee"], 0.0060)
        self.assertEqual(pc.market_details("XRP")["taker_fee"], 0.0060)
        self.assertEqual(pc.market_details("SOL")["taker_fee"], 0.0010)


class SizingTests(unittest.TestCase):
    def test_sizing_matches_engine_and_stop_out_loses_risk_after_costs(self):
        # $10,000, 1% risk = $100, entry 50,000, stop 49,000, 2x, BTC.
        r = pc.calculate(balance=10000, risk_pct=1, entry=50000, stop=49000,
                         take_profit=55000, leverage=2, market="BTC")
        self.assertTrue(r["ok"], r["reason"])
        fee = pc.market_details("BTC")["taker_fee"]
        slip = pc.market_details("BTC")["slippage"]
        entry_fill = 50000 * (1 + slip)
        stop_fill = 49000 * (1 - slip)
        # Same inputs straight into ledger.calc_trade (the bot loss calculator).
        engine = ledger.calc_trade(10000, 10000, entry_fill, 49000, fee_rate=fee, side="long",
                                   leverage=2, leverage_max=config.LEVERAGE_CAP_DEFAULT,
                                   risk_mode="pct", risk_value=0.01, exit_slippage=slip,
                                   exit_fee_rate=fee, pair="BTC/USD")
        self.assertFalse(engine["skip"], engine["reason"])
        for key in ("qty", "notional", "margin", "borrowed", "risk_after",
                    "leverage_used", "liq_distance_pct"):
            self.assertAlmostEqual(r[key], engine[key], places=9, msg=key)
        self.assertAlmostEqual(r["entry_fill"], entry_fill, places=9)
        self.assertAlmostEqual(r["stop_fill"], stop_fill, places=9)
        # Stop-out total loss after fees and slippage on both fills equals risk_after.
        loss = r["qty"] * (entry_fill - stop_fill) + r["entry_fee"] + r["exit_fee"]
        self.assertAlmostEqual(r["stop_loss_usd"], loss, places=9)
        self.assertAlmostEqual(r["risk_after"], loss, places=9)
        self.assertAlmostEqual(r["entry_fee"], r["qty"] * entry_fill * fee, places=9)
        self.assertAlmostEqual(r["exit_fee"], r["qty"] * stop_fill * fee, places=9)
        self.assertLessEqual(r["stop_loss_usd"], 100.0 + 1e-9)
        self.assertGreater(r["stop_loss_usd"], 99.8)
        # Costs: fees in + out, slippage both ways, total cost both ways.
        self.assertAlmostEqual(r["fees_total"], r["entry_fee"] + r["exit_fee"], places=9)
        self.assertAlmostEqual(r["slippage_usd"],
                               r["qty"] * (entry_fill - 50000) + r["qty"] * (49000 - stop_fill),
                               places=9)
        self.assertAlmostEqual(r["total_cost"],
                               r["fees_total"] + r["slippage_usd"], places=9)
        self.assertGreater(r["total_cost"], r["fees_total"])

    def test_take_profit_and_cost_outputs(self):
        r = pc.calculate(balance=10000, risk_pct=1, entry=100, stop=98, take_profit=105,
                         leverage=2, market="SOL")
        self.assertTrue(r["ok"], r["reason"])
        fee = pc.market_details("SOL")["taker_fee"]
        slip = pc.market_details("SOL")["slippage"]
        tp_fill = 105 * (1 - slip)
        gross = r["qty"] * (tp_fill - r["entry_fill"])
        exit_fee = r["qty"] * tp_fill * fee
        self.assertAlmostEqual(r["take_profit_gross_usd"], gross, places=9)
        self.assertAlmostEqual(r["take_profit_exit_fee"], exit_fee, places=9)
        self.assertAlmostEqual(r["take_profit_usd"], gross - r["entry_fee"] - exit_fee, places=9)
        self.assertAlmostEqual(r["take_profit_pct"], r["take_profit_usd"] / 10000 * 100, places=9)
        self.assertAlmostEqual(r["take_profit_move_pct"], 5.0, places=9)
        self.assertGreater(r["take_profit_usd"], 0)
        self.assertGreater(r["entry_fee"], 0)
        self.assertGreater(r["exit_fee"], 0)

    def test_atr_stop_matches_live_rule_stop_for(self):
        r = pc.calculate(balance=10000, risk_pct=1, entry=3000, stop_atr=2, atr=50,
                         leverage=2, market="ETH")
        self.assertTrue(r["ok"], r["reason"])
        profile = {"stop_mode": "atr", "stop_value": 2.0}
        self.assertAlmostEqual(r["stop"], rules.stop_for(profile, r["entry_fill"], 50.0), places=9)
        self.assertAlmostEqual(r["stop"], r["entry_fill"] - 100.0, places=9)


class CapAndWarningTests(unittest.TestCase):
    def test_leverage_cap_uses_5x_and_warns(self):
        r = pc.calculate(balance=1000, risk_pct=10, entry=100, stop=99.9, leverage=10, market="BTC")
        self.assertTrue(r["ok"], r["reason"])
        self.assertEqual(r["leverage_used"], 5.0)
        self.assertTrue(r["leverage_capped"])
        self.assertIn("5x leverage cap", r["cap_bound"])
        self.assertTrue(any("5x cap" in w for w in r["warnings"]))
        self.assertLessEqual(r["notional"], 1000 * 5 + 1e-6)
        self.assertLessEqual(r["margin"] + r["entry_fee"], 1000 + 1e-6)

    def test_margin_cap_uses_only_the_cash_available(self):
        r = pc.calculate(balance=1000, risk_pct=10, entry=100, stop=99.9, leverage=2, market="SOL")
        self.assertTrue(r["ok"], r["reason"])
        fee = pc.market_details("SOL")["taker_fee"]
        max_notional = 1000 / (1.0 / 2.0 + fee)
        self.assertLessEqual(r["notional"], max_notional + 1e-6)
        self.assertLessEqual(r["margin"] + r["entry_fee"], 1000 + 1e-6)
        self.assertIn("available margin", r["cap_bound"])
        self.assertLess(r["qty"], 1000 * 2 / 100.0)

    def test_risk_above_account_limit_is_cut_to_10_percent(self):
        r = pc.calculate(balance=10000, risk_pct=25, entry=100, stop=99, leverage=2, market="BTC")
        self.assertTrue(r["ok"], r["reason"])
        self.assertAlmostEqual(r["risk_planned"], 1000.0, places=9)
        self.assertLessEqual(r["stop_loss_usd"], 1000.0 + 1e-9)
        self.assertIn("risk limit", r["cap_bound"])
        self.assertTrue(any("10% account loss limit" in w for w in r["warnings"]))

    def test_wrong_side_stop_warns_and_gives_no_size(self):
        r = pc.calculate(balance=10000, risk_pct=1, entry=100, stop=101, leverage=2, market="BTC")
        self.assertFalse(r["ok"])
        self.assertEqual(r["qty"], 0.0)
        self.assertTrue(any("wrong side of entry" in w for w in r["warnings"]))

    def test_tiny_risk_warns_under_venue_minimum_order_size(self):
        r = pc.calculate(balance=1000, risk_pct=0.001, entry=50000, stop=49000,
                         leverage=2, market="BTC")
        self.assertTrue(r["under_min_order"])
        self.assertTrue(any("minimum order size" in w for w in r["warnings"]))
        # A normal risk on the same inputs does not warn about the minimum.
        ok = pc.calculate(balance=10000, risk_pct=1, entry=50000, stop=49000,
                          leverage=2, market="BTC")
        self.assertFalse(ok["under_min_order"])
        self.assertFalse(any("minimum order size" in w for w in ok["warnings"]))


class PageTests(unittest.TestCase):
    def test_page_matches_engine_sizing_for_same_inputs(self):
        cases = [
            dict(balance=10000, riskPct=1, market="BTC", entry=50000, stop=49000,
                 takeProfit=55000, leverage=2),
            dict(balance=1000, riskPct=10, market="BTC", entry=100, stop=99.9,
                 takeProfit=105, leverage=10),
            dict(balance=1000, riskPct=10, market="SOL", entry=100, stop=99.9,
                 takeProfit=105, leverage=2),
            dict(balance=1000, riskPct=0.001, market="BTC", entry=50000, stop=49000,
                 takeProfit=55000, leverage=2),
            dict(balance=10000, riskPct=1, market="ETH", entry=3000, stop=None,
                 stopAtr=2, atr=50, takeProfit=3300, leverage=2),
        ]
        if not NODE:
            self.skipTest("node is not installed")
        js = node_json(os.path.join(ROOT, "tests", "calculator_parity.js"), {"cases": cases})
        fields = ("qty", "notional", "position_value", "margin", "borrowed", "risk_after",
                  "stop_loss_usd", "risk_planned", "entry_fee", "exit_fee", "fees_total",
                  "entry_slippage_usd", "exit_slippage_usd", "slippage_usd", "total_cost",
                  "take_profit_usd", "take_profit_pct", "leverage_used", "stop_distance",
                  "stop_distance_pct", "liq_distance_pct")
        for i, c in enumerate(cases):
            py = pc.calculate(
                balance=c["balance"], risk_pct=c["riskPct"], entry=c["entry"],
                stop=c.get("stop"), stop_atr=c.get("stopAtr"), atr=c.get("atr"),
                take_profit=c.get("takeProfit"), leverage=c["leverage"], market=c["market"])
            j = js[i]
            self.assertEqual(j["ok"], py["ok"], f"case {i} ok")
            self.assertEqual(j["under_min_order"], py["under_min_order"], f"case {i} min")
            self.assertEqual(j["cap_bound"], py["cap_bound"], f"case {i} cap")
            self.assertEqual(j["warnings"], py["warnings"], f"case {i} warnings")
            if not py["ok"]:
                continue
            for key in fields:
                self.assertAlmostEqual(j[key], py[key], places=9, msg=f"case {i} {key}")
            self.assertAlmostEqual(j["entry_fill"], py["entry_fill"], places=9)
            self.assertAlmostEqual(j["stop_fill"], py["stop_fill"], places=9)
            # And the page result equals the bot engine's own sizing.
            fee = py["taker_fee"]
            slip = py["slippage"]
            if c.get("stop") is not None:
                engine = ledger.calc_trade(c["balance"], c["balance"], py["entry_fill"], c["stop"],
                                           fee_rate=fee, leverage=c["leverage"],
                                           leverage_max=config.LEVERAGE_CAP_DEFAULT,
                                           risk_mode="pct", risk_value=min(c["riskPct"], 10) / 100.0,
                                           exit_slippage=slip, exit_fee_rate=fee)
                self.assertAlmostEqual(j["qty"], engine["qty"], places=9)
                self.assertAlmostEqual(j["notional"], engine["notional"], places=9)
                self.assertAlmostEqual(j["margin"], engine["margin"], places=9)
                self.assertAlmostEqual(j["risk_after"], engine["risk_after"], places=9)

    def test_page_layout_info_toggle_and_nav_link(self):
        with open(os.path.join(ROOT, "docs", "calculator.html"), encoding="utf-8") as fh:
            html = fh.read()
        with open(os.path.join(ROOT, "docs", "calculator.css"), encoding="utf-8") as fh:
            css = fh.read()
        with open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8") as fh:
            index = fh.read()
        for i in ("calc-balance", "calc-risk", "calc-market", "calc-entry", "calc-stop",
                  "calc-stop-atr", "calc-atr", "calc-tp", "calc-leverage", "out-qty",
                  "out-notional", "out-margin", "out-risk", "out-tp", "out-entry-fee",
                  "out-exit-fee", "out-slippage", "out-total-cost", "calc-warnings", "out-cap"):
            self.assertIn('id="' + i + '"', html)
        self.assertLess(html.index('calc-inputs'), html.index('calc-results'))
        self.assertIn('<details class="calc-info">', html)
        self.assertNotIn('<details class="calc-info" open', html)
        self.assertIn("minmax(0, 1fr)", css)
        self.assertIn("@media (min-width: 720px)", css)
        self.assertIn("overflow-x: hidden", css)
        self.assertIn("loss-calculator.js", html)
        self.assertIn("calculator.js", html)
        with open(os.path.join(ROOT, "docs", "calculator.js"), encoding="utf-8") as fh:
            calc_js = fh.read()
        self.assertIn("If the stop is hit you lose", html)
        self.assertIn("largest position", calc_js)
        self.assertIn("Your setting is", calc_js)
        self.assertIn('href="calculator.html"', index)
        self.assertIn('aria-label="Position calculator"', index)
        # The page maths is the shared core used by the backtester.
        with open(os.path.join(ROOT, "research", "core.js"), encoding="utf-8") as fh:
            core = fh.read()
        self.assertIn("docs', 'loss-calculator.js'", core)
        self.assertIn("const { floorQty, liquidationPrice, riskAmountFor, calcTrade } = LC;", core)

    def test_javascript_unit_suite_passes(self):
        if not NODE:
            self.skipTest("node is not installed")
        proc = subprocess.run([NODE, os.path.join(ROOT, "tests", "calculator_unit.js")],
                              capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(proc.returncode, 0, proc.stdout[-3000:] + proc.stderr[-3000:])
        self.assertIn("failures: none", proc.stdout)


if __name__ == "__main__":
    unittest.main()
