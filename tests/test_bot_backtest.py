"""Part B tests: bot manage-page backtest score card, exact settings, stale label, reload."""

import copy
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import gate_v2  # noqa: E402
import profiles  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402
import strategies  # noqa: E402
import bot_tools  # noqa: E402

NOW = dt.datetime(2027, 1, 2, 12, 0, 0, tzinfo=dt.timezone.utc)


def full_result(trades=31, symbols=("BTC/USD", "ETH/USD"), pf=1.5, net=5.0, avg=1.0, dd=10.0):
    tr = []
    for i in range(trades):
        tr.append({"symbol": symbols[i % len(symbols)] if symbols else "BTC/USD",
                   "pnl": 10.0 if i % 2 == 0 else -5.0})
    return {
        "trades": tr,
        "stats": {
            "trades": trades,
            "profit_factor": pf,
            "total_return_pct": net,
            "avg_trade_usd": avg,
            "max_drawdown_pct": dd,
            "longest_losing_streak": 3,
            "worst_losing_days": 4,
            "avg_win": 10.0,
            "avg_loss": -5.0,
            "avg_win_loss_ratio": 2.0,
        },
    }


class GateScoreBorderTests(unittest.TestCase):
    def assertPass(self, res, expected=True, phrase=None):
        v = bot_tools.evaluate_score(res)
        self.assertEqual(v["passed"], expected, v)
        if phrase:
            self.assertTrue(any(phrase in r for r in v["reasons"]), v["reasons"])
        return v

    def test_pass_and_each_border(self):
        v = self.assertPass(full_result())
        self.assertTrue(v["passed"])
        self.assertEqual(v["metrics"]["trades"], 31)
        self.assertEqual(v["metrics"]["symbols_with_trades"], 2)
        self.assertIn("NOT the sealed unseen", v["scope"])
        # min pooled trades: 30 passes, 29 fails
        self.assertPass(full_result(trades=30), True)
        self.assertPass(full_result(trades=29), False, "fewer than 30 pooled trades")
        # min symbols with trades: 2 passes, 1 fails (two symbols still there, only one traded)
        self.assertPass(full_result(symbols=("BTC/USD", "BTC/USD")), False, "fewer than 2 symbols")
        # profit factor must be strictly above 1.2
        self.assertPass(full_result(pf=1.2), False, "profit factor is not above 1.2")
        self.assertPass(full_result(pf=1.2001), True)
        # net return must be strictly above 0
        self.assertPass(full_result(net=0.0), False, "net return is not above 0")
        self.assertPass(full_result(net=0.01), True)
        # average trade must be strictly above 0
        self.assertPass(full_result(avg=0.0), False, "average trade is not above 0")
        self.assertPass(full_result(avg=0.01), True)
        # worst drawdown must be strictly under 25%
        self.assertPass(full_result(dd=25.0), False, "worst drawdown is not under 25")
        self.assertPass(full_result(dd=24.99), True)
        # a missing number fails its check instead of passing silently
        res = full_result()
        res["stats"]["profit_factor"] = None
        self.assertPass(res, False, "profit factor is not above 1.2")

    def test_evaluate_score_uses_stats_and_trade_symbols(self):
        res = full_result(trades=2, symbols=("BTC/USD",), net=-1.0, avg=-0.5, dd=30.0)
        v = bot_tools.evaluate_score(res)
        self.assertFalse(v["passed"])
        self.assertFalse(v["checks"]["min_pooled_trades"])
        self.assertFalse(v["checks"]["min_symbols_with_trades"])
        self.assertFalse(v["checks"]["net_return_above_0"])
        self.assertFalse(v["checks"]["avg_trade_above_0"])
        self.assertFalse(v["checks"]["worst_drawdown_under_25"])
        self.assertEqual(v["metrics"]["symbols"], ["BTC/USD"])

    def test_gate_v2_thresholds_agree_with_module(self):
        self.assertEqual(gate_v2.MIN_POOLED_TRADES, 30)
        self.assertEqual(gate_v2.MIN_SYMBOLS_WITH_TRADES, 2)
        self.assertEqual(gate_v2.MIN_PROFIT_FACTOR, 1.2)
        self.assertEqual(gate_v2.MAX_WORST_DRAWDOWN_PCT, 25.0)
        m = {"trades": 30, "symbols_with_trades": 2, "profit_factor": 1.2001,
             "net_return_pct": 0.01, "avg_trade_usd": 0.01, "worst_drawdown_pct": 24.99}
        self.assertTrue(gate_v2.evaluate(m)["passed"])
        m2 = dict(m, profit_factor=1.2)
        self.assertFalse(gate_v2.evaluate(m2)["passed"])


class ManagePageButtonTests(unittest.TestCase):
    def test_backtest_button_is_in_manage_panel_next_to_settings(self):
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        self.assertEqual(html.count('id="bot-run-backtest"'), 1)
        self.assertEqual(html.count('id="bot-backtest"'), 1)
        self.assertEqual(html.count('id="bot-tool-result"'), 1)
        self.assertEqual(html.count('id="bot-tools-card"'), 1)
        manage = html.index('data-bpanel="manage"')
        score = html.index('data-bpanel="score"')
        positions = html.index('data-bpanel="positions"')
        self.assertLess(score, manage)
        self.assertLess(positions, score)
        tools_pos = html.index('id="bot-tools-card"')
        edit_pos = html.index('id="bot-edit-card"')
        self.assertGreater(tools_pos, manage)
        self.assertGreater(tools_pos, edit_pos)
        self.assertLess(tools_pos, html.index('id="bot-delete-card"'))
        for token in ('id="bot-run-backtest"', 'id="bot-run-check"', 'id="bot-calc-check"',
                      'id="bot-backtest"', 'id="bot-tool-result"'):
            self.assertGreater(html.index(token), manage)
        # Old positions-panel copy is gone.
        self.assertNotIn('id="bot-tools-card"', html[positions:score])

    def test_manage_page_reads_saved_settings_and_is_non_blocking(self):
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        self.assertIn("bot-scorecard.js", html)
        self.assertLess(html.index("bot-scorecard.js"), html.index("app.js"))
        self.assertIn('runServerTool(currentBotId, "backtest", "bot-tool-result")', js)
        self.assertIn("function runServerTool(", js)
        self.assertIn("ghDispatchWorkflow(\"bot-tools.yml\"", js)
        # Score card labels and clear separation from live paper results.
        for token in ("Backtest on saved settings, not live paper results",
                      "Gate V2", "Profit factor", "Net after fees", "Average trade",
                      "Drawdown (worst)", "Longest losing streak", "Avg win vs avg loss",
                      "Last ran", "took", "candles", "Stale backtest", "data-stale",
                      "Not tested because no cached candles exist for"):
            self.assertIn(token, js)
        self.assertIn("window.BotScorecard", js)
        # Running a backtest does not call any save/setting-changing endpoint.
        start = js.index("function runServerTool(")
        end = js.index("function ghDeleteFile(", start)
        body = js[start:end]
        self.assertNotIn("save", body.lower())
        self.assertNotIn("PATCH", body)
        self.assertNotIn("PUT", body)

    def test_bot_page_render_reaches_backtest_card(self):
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        idx = js.index("function renderBot(")
        body = js[idx:idx + 12000]
        self.assertIn("renderBotBacktest(b);", body)
        self.assertIn("b.backtest", js)


class ExactSettingsTests(unittest.TestCase):
    def test_exact_saved_settings_are_passed_for_real_bots(self):
        reg = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        bots = {b["id"]: b for b in reg["bots"]}
        ch = bots["challenge-50-to-1000"]
        prof = bot_tools._effective_profile(ch)
        params, used, note = bot_tools.build_params_from_bot(ch, prof, ch["wallet"])
        self.assertEqual(params["strategy"], "trend")
        self.assertEqual(used["symbols"], "BTC/USD,ETH/USD,XRP/USD,SOL/USD")
        self.assertEqual(used["timeframe"], "1h")
        self.assertEqual(used["strategy"], "trend")
        self.assertEqual(used["ma_period"], 100)
        self.assertEqual(used["breakout"], 55)
        self.assertEqual(used["slope_lb"], 5)
        self.assertEqual(used["exit_ma"], 100)
        self.assertEqual(used["stop_mode"], "atr")
        self.assertEqual(used["stop_value"], 3.0)
        self.assertEqual(used["atr_period"], 14)
        self.assertEqual(params["entry_ma"], 100)
        self.assertEqual(params["breakout"], 55)
        self.assertEqual(params["slope_lb"], 5)
        self.assertEqual(params["exit_ma"], 100)
        self.assertAlmostEqual(params["fee"], 0.001)
        self.assertAlmostEqual(params["risk_pct"], 0.02)  # backtest engine caps risk at 2%
        self.assertEqual(params["leverage"], 5)
        self.assertEqual(params["leverage_max"], 5)
        self.assertAlmostEqual(params["starting_balance"], 100.0)
        self.assertAlmostEqual(params["slippage_by_symbol"]["BTC/USD"], 0.00003)
        self.assertEqual(used["fee_pct_used"], 0.1)
        self.assertEqual(used["slippage_mode"], "measured")

        pb = bots["pinbar-level-1d"]
        prof = bot_tools._effective_profile(pb)
        params, used, note = bot_tools.build_params_from_bot(pb, prof, pb["wallet"])
        self.assertEqual(used["symbols"], "BTC/USD,ETH/USD,SOL/USD,XRP/USD,BNB/USD,DOGE/USD,ADA/USD")
        self.assertEqual(used["timeframe"], "1d")
        self.assertEqual(used["strategy"], "pinbar")
        self.assertEqual(used["pivot_n"], 3)
        self.assertEqual(used["wick_ratio"], 2.0)
        self.assertEqual(used["trend_ma"], 20)
        self.assertEqual(used["stop_atr"], 0.25)
        self.assertEqual(used["exit_ma"], 20)
        self.assertEqual(used["atr_period"], 14)
        self.assertEqual(params["pivot_n"], 3)
        self.assertEqual(params["wick_ratio"], 2.0)
        self.assertEqual(params["trend_ma"], 20)
        self.assertEqual(params["stop_atr"], 0.25)
        self.assertEqual(params["exit_ma"], 20)
        self.assertTrue(params["allow_shorts"])
        self.assertAlmostEqual(params["fee"], 0.001)
        self.assertEqual(used["leverage"], 1)
        self.assertEqual(used["leverage_max"], 1)

    def test_maker_usd_risk_cap_and_unsupported_strategy_are_honest(self):
        bot = {"id": "x", "name": "X", "market": "crypto", "symbols": ["BTC/USD", "ETH/USD"],
               "data_source": "kraken", "timeframe": "15m", "strategy": "trend", "profile": "crypto",
               "wallet": 1000.0, "leverage": 2, "leverage_max": 5, "risk_mode": "usd", "risk_value": 25,
               "maker_entry": True, "slippage_mode": "none", "allow_shorts": True,
               "rule_settings": {"ma_period": 50, "breakout": 10, "slope_lb": 3, "exit_ma": 20,
                                 "stop_mode": "atr", "stop_value": 1.5, "atr_period": 14}}
        prof = bot_tools._effective_profile(bot)
        params, used, note = bot_tools.build_params_from_bot(bot, prof, 1000.0)
        self.assertAlmostEqual(params["fee"], 0.004)  # Kraken maker, from the bot's data_source
        self.assertAlmostEqual(params["risk_pct"], 0.02)  # 2.5% saved is capped to the engine/live 2%
        self.assertIn("maker", note)
        self.assertIn("2.5%", note)
        self.assertIn("2%", note)
        self.assertEqual(params["slippage_by_symbol"], {"BTC/USD": 0.0, "ETH/USD": 0.0})
        self.assertEqual(used["slippage_mode"], "none")
        self.assertEqual(used["ma_period"], 50)
        self.assertEqual(used["breakout"], 10)
        self.assertEqual(used["risk_mode"], "usd")
        self.assertEqual(used["risk_value"], 25.0)
        bad = dict(bot, strategy="daytrade")
        with self.assertRaises(bot_tools.BotBacktestError):
            bot_tools.build_params_from_bot(bad, prof, 1000.0)

    def test_daytrade_gate_is_still_closed_in_production(self):
        self.assertFalse(strategies.is_bot_available("daytrade"))
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot({"id": "c-d", "market": "crypto", "symbol": "BTC/USD",
                                    "data_source": "kraken", "timeframe": "15m", "strategy": "daytrade"})


class RunPersistStaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="paperbot-bt-tool-")
        os.makedirs(os.path.join(cls.tmp, "data"))
        shutil.copy(os.path.join(ROOT, "data", "bots.json"), os.path.join(cls.tmp, "data", "bots.json"))
        cls.paths = runner.Paths(cls.tmp)
        cls.reg_before = open(cls.paths.registry, "rb").read()
        cls.tmp_paths_before = []
        for base, dirs, files in os.walk(os.path.join(cls.tmp, "data")):
            for f in files:
                cls.tmp_paths_before.append(os.path.relpath(os.path.join(base, f), cls.tmp))
        cls.doc = bot_tools.run_backtest("pinbar-level-1d", paths=cls.paths, now=NOW)
        cls.reg_after = open(cls.paths.registry, "rb").read()
        # Build a dashboard snapshot the way the site reloads it.
        reg = registry.load_registry(cls.paths.registry)
        cls.dash = runner.build_dashboard(reg, cls.paths, NOW)
        cls.bot = next(b for b in cls.dash["bots"] if b["id"] == "pinbar-level-1d")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def test_run_uses_exact_settings_and_writes_only_backtest_result(self):
        d = self.doc
        self.assertEqual(d["format"], "bot-backtest-2")
        self.assertEqual(d["settings_used"]["strategy"], "pinbar")
        self.assertEqual(d["settings_used"]["pivot_n"], 3)
        self.assertEqual(d["settings_used"]["wick_ratio"], 2.0)
        self.assertEqual(d["settings_used"]["trend_ma"], 20)
        self.assertEqual(d["settings_used"]["stop_atr"], 0.25)
        self.assertEqual(d["settings_used"]["exit_ma"], 20)
        self.assertEqual(d["settings_used"]["fee_pct_used"], 0.1)
        self.assertEqual(d["params"]["pivot_n"], 3)
        self.assertEqual(d["params"]["wick_ratio"], 2.0)
        self.assertEqual(d["params"]["trend_ma"], 20)
        self.assertEqual(d["params"]["stop_atr"], 0.25)
        # All seven pinbar symbols now have cached daily candles (the four alts were added
        # for the backtest index), so nothing is missing.
        self.assertEqual(set(d["missing_symbols"]), set())
        self.assertEqual(set(d["symbols"]), {"BTC/USD", "ETH/USD", "XRP/USD", "SOL/USD",
                                             "BNB/USD", "DOGE/USD", "ADA/USD"})
        self.assertEqual(d["candle_range"]["last_closed_candle_utc"], "2027-01-01T00:00:00Z")
        self.assertGreater(d["duration_seconds"], 0)
        self.assertTrue(d["started_at"].endswith("Z"))
        self.assertEqual(d["gate_v2"]["metrics"]["trades"], d["stats"]["trades"])
        for k in ("trades", "profit_factor", "total_return_pct", "avg_trade_usd",
                  "max_drawdown_pct", "longest_losing_streak", "avg_win", "avg_loss",
                  "avg_win_loss_ratio", "worst_losing_days"):
            self.assertIn(k, d["stats"], k)
        # No bot settings or state changed: registry bytes identical, only result file added.
        self.assertEqual(self.reg_before, self.reg_after)
        after = []
        for base, dirs, files in os.walk(os.path.join(self.tmp, "data")):
            for f in files:
                after.append(os.path.relpath(os.path.join(base, f), self.tmp))
        added = sorted(set(after) - set(self.tmp_paths_before))
        self.assertEqual(added, [os.path.join("data", "bots", "pinbar-level-1d", "backtest.json")])
        self.assertFalse(os.path.exists(self.paths.bot_state("pinbar-level-1d")))

    def test_result_survives_reload_and_is_scored(self):
        b = self.bot
        self.assertIn("backtest", b)
        self.assertEqual(b["backtest"]["format"], "bot-backtest-2")
        self.assertEqual(b["backtest"]["gate_v2"]["passed"], self.doc["gate_v2"]["passed"])
        self.assertIn("saved settings, kept apart from its live paper results", b["backtest"]["note"])
        self.assertIn("not to a sealed unseen split", b["backtest"]["note"])
        self.assertIsInstance(b["backtest"]["candle_range"]["bars_in_range"], int)

    def test_js_score_headline_and_stale_label(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        script = r"""
const S = require(process.argv[1]);
const docs = JSON.parse(process.argv[2]);
const bot = JSON.parse(process.argv[3]);
const d = docs.doc;
function assert(c, m) { if (!c) { console.error("FAIL " + m); process.exit(1); } }
assert(S.staleKeys(bot, d).length === 0, "fresh run must not be stale: " + S.staleKeys(bot, d));
let b;
b = JSON.parse(JSON.stringify(bot)); b.settings.pivot_n = 4;
assert(S.staleKeys(b, d).indexOf("pivot_n") >= 0, "changed pivot_n must be stale");
b = JSON.parse(JSON.stringify(bot)); b.settings.wick_ratio = 3;
assert(S.isStale(b, d), "changed wick_ratio must be stale");
b = JSON.parse(JSON.stringify(bot)); b.settings.trend_ma = 50;
assert(S.isStale(b, d), "changed trend_ma must be stale");
b = JSON.parse(JSON.stringify(bot)); b.settings.stop_atr = 1.0;
assert(S.isStale(b, d), "changed stop_atr must be stale");
b = JSON.parse(JSON.stringify(bot)); b.settings.exit_ma = 10;
assert(S.isStale(b, d), "changed exit_ma must be stale");
b = JSON.parse(JSON.stringify(bot)); b.settings.taker_fee_pct = 0.2;
assert(S.isStale(b, d), "changed fee must be stale");
b = JSON.parse(JSON.stringify(bot)); b.leverage = 2;
assert(S.isStale(b, d), "changed leverage must be stale");
b = JSON.parse(JSON.stringify(bot)); b.wallet = 5000;
assert(S.isStale(b, d), "changed wallet must be stale");
b = JSON.parse(JSON.stringify(bot)); b.symbols = ["BTC/USD"];
assert(S.isStale(b, d), "changed symbols must be stale");
b = JSON.parse(JSON.stringify(bot)); b.settings.timeframe = "4h";
assert(S.isStale(b, d), "changed timeframe must be stale");
const pass = S.scoreHeadline({gate_v2: {passed: true, reasons: []}});
assert(pass.passed === true && /PASS/.test(pass.label), "pass headline");
const fail = S.scoreHeadline({gate_v2: {passed: false, reasons: ["profit factor is not above 1.2 (1.1)"]}});
assert(fail.passed === false && /FAIL/.test(fail.label) && /profit factor/.test(fail.reason), "fail headline");
console.log("ok");
"""
        payload = json.dumps({"doc": self.doc})
        r = subprocess.run([node, "-e", script, os.path.join(ROOT, "docs", "bot-scorecard.js"),
                            payload, json.dumps(self.bot)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ok", r.stdout)

    def test_unknown_bot_fails_without_writing(self):
        with self.assertRaises(bot_tools.BotBacktestError):
            bot_tools.run_backtest("no-such-bot", paths=self.paths, now=NOW)


if __name__ == "__main__":
    unittest.main()
