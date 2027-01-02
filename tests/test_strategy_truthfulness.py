"""Backtest picker truthfulness, page-rule parity and compact profiles list."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

import bt_engine
import registry
import saved_profiles
import strategies
from tools import fifty_ema_breakout as fifty_tool

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_PATH = os.path.join(ROOT, "docs", "data", "backtest", "index.json")
EXPECTED_PICKABLE = [
    "trend-breakout",
    "crypto-volume-breakout",
    "crypto-pinbar",
    "fifty-ema-breakout",
]
REJECTED = [
    "trend-volume-gated", "daytrade", "orb", "crypto-vwap",
    "crypto-funding-extreme", "crypto-oi-extreme", "crypto-rsi-divergence",
    "forex-session-breakout", "forex-support-resistance", "forex-ema-pullback",
]


def load_series(series_id):
    with open(INDEX_PATH, "r", encoding="utf-8") as fh:
        idx = json.load(fh)
    meta = idx["series"][series_id]
    with open(os.path.join(ROOT, "docs", "data", "backtest", meta["file"]), "r", encoding="utf-8") as fh:
        doc = json.load(fh)
    return bt_engine.decode_series(doc)


def run_js_sim(series, params, start, end):
    payload = json.dumps({"bars": series["bars"], "params": params, "start": start, "end": end})
    script = (
        "const BT=require('./docs/backtest-engine.js');"
        "const req=JSON.parse(require('fs').readFileSync(0,'utf8'));"
        "const r=BT.simulate([{key:'X',label:'X',bars:req.bars}],req.params,req.start,req.end);"
        "console.log(JSON.stringify({trades:r.trades,stats:r.stats}));"
    )
    out = subprocess.run(["node", "-e", script], cwd=ROOT, input=payload, text=True,
                         capture_output=True, check=True)
    return json.loads(out.stdout)


class PickerTruthTests(unittest.TestCase):
    def test_exact_pickable_set(self):
        self.assertEqual(list(strategies.BACKTEST_PICKABLE_IDS), EXPECTED_PICKABLE)
        for sid in EXPECTED_PICKABLE:
            st = strategies.get_strategy(sid)
            self.assertEqual(st["status"], strategies.STATUS_PASSED, sid)
            self.assertTrue(strategies.is_backtest_pickable(sid), sid)
        with open(os.path.join(ROOT, "docs", "backtest.js"), "r", encoding="utf-8") as fh:
            js = fh.read()
        self.assertIn("var PICKABLE_IDS = ['trend-breakout', 'crypto-volume-breakout', 'crypto-pinbar', 'fifty-ema-breakout'];", js)
        self.assertIn("isPickableStrategy", js)
        self.assertIn("did not pass the unseen test (Gate V2)", js)

    def test_rejected_and_benchmark_are_not_pickable_or_bot_creatable(self):
        for sid in REJECTED:
            st = strategies.get_strategy(sid)
            self.assertEqual(st["status"], strategies.STATUS_REJECTED, sid)
            self.assertFalse(strategies.is_bot_available(sid), sid)
            self.assertFalse(strategies.is_backtest_pickable(sid), sid)
        self.assertFalse(strategies.is_bot_available("buy-hold"))
        self.assertFalse(strategies.is_backtest_pickable("buy-hold"))
        # fifty EMA passed and is pickable for backtests, but no live bot uses it yet.
        self.assertTrue(strategies.is_backtest_pickable("fifty-ema-breakout"))
        self.assertFalse(strategies.is_bot_available("fifty-ema-breakout"))
        with open(os.path.join(ROOT, "docs", "app.js"), "r", encoding="utf-8") as fh:
            app = fh.read()
        self.assertIn('s.status === "passed on unseen data"', app)
        # The registry rejects every rejected strategy by name.
        for sid in REJECTED:
            market = "forex" if sid.startswith("forex") or sid == "orb" else "crypto"
            symbol = "EUR/USD" if market == "forex" else "BTC/USD"
            source = "histdata" if market == "forex" else "kraken"
            with self.assertRaises(registry.RegistryError, msg=sid):
                registry.normalise_bot({"id": "bad-" + sid[:12], "market": market, "symbol": symbol,
                                        "data_source": source, "timeframe": "15m" if sid in ("daytrade", "orb") else "1d",
                                        "strategy_id": sid})

    def test_page_picker_html_and_help_match(self):
        with open(os.path.join(ROOT, "docs", "backtest.html"), "r", encoding="utf-8") as fh:
            html = fh.read()
        for token in ("pinbar-settings", "fifty-settings", "pb-pivot", "fe-pullback-n"):
            self.assertIn(token, html)
        self.assertIn("only strategies that passed the unseen test (Gate V2)", html)
        self.assertIn("50 EMA breakout pullback", html)
        self.assertIn("Crypto pin bar at a level", html)


class PageRuleParityTests(unittest.TestCase):
    def _assert_parity(self, series, params, n_bars):
        bars = series["bars"][:n_bars]
        s, e = bars[0]["t"], bars[-1]["t"]
        py = bt_engine.simulate([{"key": "X", "label": "X", "bars": bars}], params, s, e)
        js = run_js_sim(series={**series, "bars": bars}, params=params, start=s, end=e)
        self.assertGreater(len(py["trades"]), 0)
        self.assertEqual(len(py["trades"]), len(js["trades"]))
        self.assertAlmostEqual(py["stats"]["total_return_pct"], js["stats"]["total_return_pct"], places=9)
        if py["stats"]["profit_factor"] is None:
            self.assertIsNone(js["stats"]["profit_factor"])
        else:
            self.assertAlmostEqual(py["stats"]["profit_factor"], js["stats"]["profit_factor"], places=9)
        for a, b in zip(py["trades"], js["trades"]):
            self.assertEqual((a["side"], a["entry_t"], a["exit_t"], a["exit_kind"]),
                             (b["side"], b["entry_t"], b["exit_t"], b["exit_kind"]))
            self.assertAlmostEqual(a["entry_price"], b["entry_price"], places=9)
            self.assertAlmostEqual(a["exit_price"], b["exit_price"], places=9)
            self.assertAlmostEqual(a["pnl"], b["pnl"], places=6)
        return py, js

    def test_pinbar_page_engine_matches_python(self):
        params = {"strategy": "crypto-pinbar", "pivot_n": 3, "wick_ratio": 2.0, "trend_ma": 20,
                  "exit_ma": 20, "stop_atr": 0.25, "atr_period": 14, "allow_shorts": True,
                  "risk_pct": 0.01, "fee": 0.006, "slippage": 0.000155, "starting_balance": 10000,
                  "leverage": 1, "leverage_max": 1}
        py, js = self._assert_parity(load_series("btc-1d"), params, 1000)
        self.assertIn("short", {t["side"] for t in py["trades"]})
        # Same rule on 4h candles too.
        self._assert_parity(load_series("btc-4h"), params, 1000)

    def test_fifty_ema_page_engine_matches_python_and_research_rule(self):
        params = {"strategy": "fifty-ema-breakout", "fresh_breakout": True, "pullback_n": 2,
                  "pullback_test": "either", "stop_mode": "pullback_low", "exit_mode": "ema_break",
                  "risk_pct": 0.01, "fee": 0.001, "slippage": 0.000155,
                  "starting_balance": 10000, "leverage": 1, "leverage_max": 1}
        series = load_series("nvda-1d")
        py, js = self._assert_parity(series, params, 1000)
        bars = series["bars"][:1000]
        tool = fifty_tool.simulate_rule(bars, params, bars[0]["t"], bars[-1]["t"],
                                        params["fee"], params["slippage"])
        self.assertEqual(len(py["trades"]), len(tool["trades"]))
        self.assertAlmostEqual(py["stats"]["total_return_pct"], tool["stats"]["total_return_pct"], places=9)
        self.assertAlmostEqual(py["stats"]["profit_factor"], tool["stats"]["profit_factor"], places=9)
        self.assertTrue(all(t["side"] == "long" for t in py["trades"]))

    def test_each_pickable_strategy_runs_on_a_supported_asset(self):
        # Trend breakout: NVDA daily.
        s = load_series("nvda-1d")
        bars = s["bars"][:1000]
        p = {"entry_ma": 50, "exit_ma": 50, "breakout": 20, "slope_lb": 5,
             "stop_mode": "atr", "stop_value": 3.0, "atr_period": 14,
             "risk_pct": 0.01, "fee": 0.001, "slippage": 0.000155, "starting_balance": 10000}
        res = bt_engine.simulate([{"key": "X", "label": "X", "bars": bars}], p, bars[0]["t"], bars[-1]["t"])
        self.assertGreater(res["stats"]["bars_in_range"], 0)
        # Crypto volume breakout: BTC daily with venue volume.
        s = load_series("btc-1d")
        bars = s["bars"][:1000]
        p = {"strategy": "crypto-volume-breakout", "breakout": 55, "volume_lookback": 20,
             "volume_factor": 1.5, "exit_ma": 20, "stop_mode": "atr", "stop_value": 1.5,
             "atr_period": 14, "risk_pct": 0.01, "fee": 0.006, "slippage": 0.000155,
             "starting_balance": 10000}
        res = bt_engine.simulate([{"key": "X", "label": "X", "bars": bars}], p, bars[0]["t"], bars[-1]["t"])
        self.assertGreater(res["stats"]["bars_in_range"], 0)
        # Crypto pin bar: BTC daily and 4h (covered by parity tests too).
        # 50 EMA breakout: NVDA daily (covered by parity test too).
        self.assertEqual(len(strategies.BACKTEST_PICKABLE_IDS), 4)


class CompactProfilesTests(unittest.TestCase):
    def test_dashboard_profiles_are_closed_by_default_with_no_cards(self):
        with open(os.path.join(ROOT, "docs", "index.html"), "r", encoding="utf-8") as fh:
            html = fh.read()
        self.assertNotIn('<section class="card" id="saved-profiles-card">', html)
        start = html.index('<details id="saved-profiles-card"')
        tag = html[start:html.index(">", start) + 1]
        self.assertNotIn(" open", tag)
        self.assertIn('id="profiles-toggle"', html)
        self.assertIn('id="saved-profiles"', html)
        with open(os.path.join(ROOT, "docs", "app.js"), "r", encoding="utf-8") as fh:
            app = fh.read()
        self.assertNotIn('class="pos saved-profile"', app)
        for token in ("profile-row-main", "profile-row-name", "profile-row-meta", "profile-row-date",
                      "data-profile-delete", "data-profile-delete-confirm", "deleteProfileById",
                      "profileListMeta", "profileSavedDate"):
            self.assertIn(token, app)

    def test_profile_list_keeps_name_market_symbol_timeframe_strategy_date(self):
        with open(os.path.join(ROOT, "data", "saved_profiles.json"), "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        self.assertGreaterEqual(len(doc["profiles"]), 1)
        expected = {"crypto-xrp"}
        ids = {p["id"] for p in doc["profiles"]}
        self.assertTrue(expected <= ids)
        for p in doc["profiles"]:
            self.assertTrue(p.get("name"), p.get("id"))
            self.assertTrue(p.get("created_at") or p.get("updated_at"), p.get("id"))
            s = p.get("settings") or {}
            self.assertTrue(s.get("market") is not None, p.get("id"))
            self.assertTrue(s.get("timeframe") is not None, p.get("id"))

    def test_saved_profile_create_and_delete_round_trip(self):
        tmp = tempfile.mkdtemp()
        try:
            with open(os.path.join(ROOT, "data", "bots.json"), "r", encoding="utf-8") as fh:
                bot = json.load(fh)["bots"][0]
            made = saved_profiles.save_bot_as_profile(bot, "Phone test profile", root=tmp,
                                                      now="2027-01-02T00:00:00Z")
            listed = saved_profiles.list_profiles(root=tmp)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["name"], "Phone test profile")
            self.assertEqual(listed[0]["created_at"], "2027-01-02T00:00:00Z")
            saved_profiles.delete_profile(made["id"], root=tmp)
            self.assertEqual(saved_profiles.list_profiles(root=tmp), [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
