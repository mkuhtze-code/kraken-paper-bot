"""Tests for dashboard auto-tuning: pure assign/keep logic, fallbacks, UI lines,
profile overrides and registry preservation."""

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

import profiles  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


class AutoTuneUiAndUnitTests(unittest.TestCase):
    def test_node_auto_tune_unit_suite(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        proc = subprocess.run(
            [node, os.path.join(ROOT, "tests", "auto_tune_unit.js")],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("auto-tune tests finished", proc.stdout)

    def test_dashboard_loads_auto_tune_and_shows_status_lines(self):
        html = read("docs/index.html")
        js = read("docs/app.js")
        tune = read("docs/auto-tune.js")
        worker = read("docs/auto-tune-worker.js")
        # Script order: engine, search, auto-tune, app.
        engine = html.index("backtest-engine.js?v=5")
        search = html.index("backtest-search.js?v=4")
        auto = html.index("auto-tune.js?v=4")
        app = html.index("app.js?v=32")
        self.assertLess(engine, search)
        self.assertLess(search, auto)
        self.assertLess(auto, app)
        # Status lines required by the owner.
        for line in (
            "Tuning settings on history...",
            "Assigned tuned settings:",
            "Kept your settings, nothing beat them on unseen data.",
            "No history file for ",
            "The search did not finish (",
            "so the search was skipped and your values were used.",
        ):
            self.assertIn(line, js + "\n" + tune, line)
        # UI elements and both paths wired.
        for token in (
            'id="bot-auto-tune"', 'id="bot-edit-result"', 'id="create-result"',
            "runAutoTuneFor", "runAutoTuneWorker", "auto-tune-worker.js",
            "recordForCreate", "recordForEdit", "Tuning settings on history...",
            "New Worker", "terminate()", "keep all honesty rules",
        ):
            if token == "New Worker":
                self.assertIn("new Worker(", js)
            elif token == "keep all honesty rules":
                continue
            else:
                self.assertIn(token, html + "\n" + js, token)
        self.assertIn("importScripts", worker)
        self.assertIn("backtest-search.js?v=4", worker)
        self.assertIn("auto-tune.js?v=4", worker)
        self.assertIn("AutoTune.runSearchAndDecide", worker)
        self.assertIn("auto-tune-worker.js?v=2", js)
        # Edit card explains auto-tuning and fixed test is guarded.
        self.assertIn("unseen newest 30%", html)
        self.assertIn("crypto-daytrade-median", js)
        self.assertIn("fixed paper test cannot be changed", js)
        self.assertIn("No history file for", tune)


class ProfileAndRegistryTests(unittest.TestCase):
    def test_profile_overrides_apply_safe_rule_changes_only(self):
        base = profiles.get_profile("crypto", "crypto", "4h")
        tuned = profiles.get_profile(
            "crypto", "crypto", "4h",
            overrides={"ma_period": 75, "exit_ma": 80, "breakout": 40, "slope_lb": 7,
                       "atr_period": 10, "stop_mode": "atr", "stop_value": 1.5, "risk_pct": 0.5,
                       "fee": 0.0001, "slippage": 0.0},
        )
        self.assertEqual(tuned["ma_period"], 75)
        self.assertEqual(tuned["exit_ma"], 80)
        self.assertEqual(tuned["breakout"], 40)
        self.assertEqual(tuned["slope_lb"], 7)
        self.assertEqual(tuned["atr_period"], 10)
        self.assertEqual(tuned["stop_value"], 1.5)
        # Risk, fee and slippage cannot be loosened by an override.
        self.assertEqual(tuned["risk_pct"], base["risk_pct"])
        self.assertEqual(tuned.get("fee"), base.get("fee"))
        self.assertEqual(tuned.get("slippage"), base.get("slippage"))
        self.assertNotIn("fee", tuned)
        self.assertNotIn("slippage", tuned)
        self.assertIn("Auto-tuned", tuned["label"])
        self.assertIn("stop 1.5 x ATR", tuned["label"])
        self.assertIn("slope lookback 7", tuned["label"])

    def test_profile_overrides_ignore_invalid_values_and_unknown_keys(self):
        base = profiles.get_profile("crypto", "crypto", "4h")
        bad = profiles.get_profile(
            "crypto", "crypto", "4h",
            overrides={"ma_period": 1, "breakout": 9999, "stop_value": 500,
                       "stop_mode": "loose", "atr_period": "x", "unknown": 12},
        )
        self.assertEqual(bad, base)
        # ORB stop mode and ATR wording.
        orb = profiles.get_profile("forex-orb", "forex", "15m",
                                   overrides={"band_candle_minutes": 15, "stop_mode": "atr",
                                              "stop_atr": 1.5, "atr_period": 14})
        self.assertEqual(orb["band_candle_minutes"], 15)
        self.assertEqual(orb["stop_mode"], "atr")
        self.assertEqual(orb["stop_atr"], 1.5)
        self.assertEqual(orb["atr_period"], 14)
        self.assertIn("Auto-tuned", orb["label"])

    def test_daytrade_profile_is_not_changed_by_rule_overrides(self):
        base = profiles.get_profile("crypto-daytrade-median", "crypto", "15m")
        tuned = profiles.get_profile("crypto-daytrade-median", "crypto", "15m",
                                     overrides={"ma_period": 10, "stop_value": 0.01})
        self.assertEqual(tuned["ma_period"], base["ma_period"])
        self.assertEqual(tuned["stop_value"], base["stop_value"])
        self.assertNotIn("Auto-tuned", tuned["label"])

    def test_registry_keeps_auto_tune_and_cleans_odd_values(self):
        raw = {
            "id": "crypto-xrp-tuned", "name": "Crypto XRP tuned", "market": "crypto",
            "symbol": "XRP/USD", "data_source": "kraken", "timeframe": "1h",
            "enabled": True, "wallet": 10000, "profile": "crypto", "leverage": 1,
            "auto_tune": {
                "source": "dashboard-auto-tune", "at": "2027-01-01T00:00:00Z",
                "action": "assigned", "summary": "Assigned tuned settings: Fast average 75 bars",
                "verdict": "beat",
                "assigned": {"ma_period": 75, "stop_mode": "atr", "stop_value": 1.5, "bad": True, "s": "x"},
            },
        }
        bot = registry.normalise_bot(raw)
        self.assertEqual(bot["auto_tune"]["action"], "assigned")
        self.assertEqual(bot["auto_tune"]["assigned"]["ma_period"], 75)
        self.assertEqual(bot["auto_tune"]["assigned"]["stop_value"], 1.5)
        self.assertNotIn("bad", bot["auto_tune"]["assigned"])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bots.json")
            registry.save_registry({"version": 1, "bots": [bot]}, path)
            saved = registry.load_registry(path)["bots"][0]
            self.assertEqual(saved["auto_tune"]["assigned"]["ma_period"], 75)
            self.assertEqual(saved["auto_tune"]["summary"],
                             "Assigned tuned settings: Fast average 75 bars")

    def test_runner_snapshot_uses_auto_tuned_rules_and_shows_record(self):
        now = dt.datetime(2027, 1, 1, 12, 0, 0, tzinfo=dt.timezone.utc)
        bot = registry.normalise_bot({
            "id": "crypto-xrp-tuned", "name": "Tuned XRP", "market": "crypto",
            "symbol": "XRP/USD", "data_source": "kraken", "timeframe": "1h",
            "enabled": True, "wallet": 10000, "profile": "crypto",
            "auto_tune": {"action": "assigned", "assigned": {"ma_period": 75, "stop_value": 1.5},
                          "summary": "Assigned tuned settings: Fast average 75 bars"},
        })
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
            paths = runner.Paths(tmp)
            registry.save_registry({"version": 1, "bots": [bot]}, paths.registry)
            bot = registry.load_registry(paths.registry)["bots"][0]
            runner.tick_bot(bot, paths, now, int(now.timestamp()), {})
            snap = runner.bot_snapshot(bot, paths, now)
        self.assertEqual(snap["settings"]["ma_period"], 75)
        self.assertEqual(snap["settings"]["stop_value"], 1.5)
        self.assertEqual(snap["auto_tune"]["assigned"]["ma_period"], 75)
        self.assertIn("Auto-tuned", snap["profile_label"])
        self.assertIn("fast avg 75", snap["profile_label"])

    def test_registry_preserves_existing_bots_without_auto_tune(self):
        with open(os.path.join(ROOT, "data", "bots.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        for raw in doc["bots"]:
            bot = registry.normalise_bot(raw)
            if raw["id"] == "crypto-day-median":
                self.assertNotIn("auto_tune", bot)
                self.assertTrue(bot["scorecard_exempt"])
                self.assertEqual(bot["profile"], "crypto-daytrade-median")


if __name__ == "__main__":
    unittest.main()
