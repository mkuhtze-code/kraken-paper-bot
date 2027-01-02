"""Tests for the execution and liquidity edge research.

Checks the compact committed data, the results and report, the manual-only
workflow, the README link, the day-rule hour gate and that the live fee and
risk settings were not changed. No network is used.
"""

import csv
import gzip
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import config  # noqa: E402
import daytrade  # noqa: E402
import registry  # noqa: E402

EXEC_DIR = os.path.join(ROOT, "data", "execution")
DOC = os.path.join(ROOT, "docs", "EXECUTION_EDGE.md")
README = os.path.join(ROOT, "README.md")
WF = os.path.join(ROOT, ".github", "workflows", "execution.yml")


class ExecutionDataTests(unittest.TestCase):
    def test_manifest_and_compact_files(self):
        with open(os.path.join(EXEC_DIR, "manifest.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        self.assertEqual(manifest["format"], "execution-data-manifest-1")
        self.assertEqual(manifest["sampling"]["symbol_days"], 48)
        self.assertFalse(manifest["raw_files"]["stored"])
        self.assertIn("bookTicker", manifest["availability"])
        self.assertIn("ONLY", manifest["availability"]["bookTicker"])
        self.assertIn("does not exist", manifest["availability"]["liquidationSnapshot"])
        picked = manifest["sampling"]["days_selected_per_symbol"]
        self.assertEqual(set(picked), {"BTCUSDT", "ETHUSDT", "XRPUSDT", "SOLUSDT"})
        all_days = []
        for sym, rows in picked.items():
            self.assertEqual(len(rows), 12, sym)
            calms = [r for r in rows if r["tag"] == "calm"]
            stress = [r for r in rows if r["tag"] == "stress"]
            self.assertEqual((len(calms), len(stress)), (6, 6), sym)
            for r in rows:
                self.assertTrue("2025-01-01" <= r["day"] <= "2026-12-28", r)
                all_days.append((sym, r["day"]))
        self.assertEqual(len(all_days), len(set(all_days)))

        with open(os.path.join(EXEC_DIR, "symbol_days.csv"), newline="", encoding="utf-8") as fh:
            days = list(csv.DictReader(fh))
        self.assertEqual(len(days), 48)
        for row in days:
            self.assertIn(row["tag"], ("calm", "stress"))
            self.assertGreater(int(row["trades"]), 0)
            self.assertGreater(float(row["notional_usdt"]), 0)
            self.assertEqual(float(row["bookdepth_bid_1pct_usdt"]) > 0, True)
            self.assertEqual(float(row["metrics_oi_usdt"]) > 0, True)

        # Raw zips are never committed and the compact folder stays small.
        total = 0
        for name in os.listdir(EXEC_DIR):
            path = os.path.join(EXEC_DIR, name)
            self.assertFalse(name.endswith(".zip"), name)
            total += os.path.getsize(path)
        self.assertLess(total, 5 * 1024 * 1024)

    def test_hour_cost_and_calibration_shape(self):
        with open(os.path.join(EXEC_DIR, "hour_cost.csv"), newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 96)  # 4 symbols x 24 UTC hours
        for sym in ("BTCUSDT", "ETHUSDT", "XRPUSDT", "SOLUSDT"):
            hours = sorted(int(r["hour"]) for r in rows if r["symbol"] == sym)
            self.assertEqual(hours, list(range(24)))
            sub = [r for r in rows if r["symbol"] == sym and r["spread_bps_median"]]
            self.assertGreater(len(sub), 12)
            for r in sub:
                sp = float(r["spread_bps_median"])
                self.assertGreaterEqual(sp, 0.0)
                self.assertLess(sp, 50.0)
                self.assertLess(float(r["slip_10000_median"]), 50.0)
        cal_path = os.path.join(EXEC_DIR, "bookticker_calibration.csv")
        with open(cal_path, newline="", encoding="utf-8") as fh:
            cal = list(csv.DictReader(fh))
        self.assertEqual(len(cal), 192)
        self.assertEqual({r["day"] for r in cal}, {"2023-08-17", "2023-12-15"})

    def test_anchor_and_event_samples_are_bounded(self):
        with gzip.open(os.path.join(EXEC_DIR, "anchors.csv.gz"), "rt", encoding="utf-8") as fh:
            anchors = list(csv.DictReader(fh))
        self.assertGreater(len(anchors), 10000)
        self.assertLess(len(anchors), 20000)
        for key in ("buy_fill0_off", "sell_fill0_off", "mid_ret_60", "buy_flow60"):
            self.assertIn(key, anchors[0])
        with open(os.path.join(EXEC_DIR, "cascade_events.csv"), newline="", encoding="utf-8") as fh:
            events = list(csv.DictReader(fh))
        self.assertGreater(len(events), 5000)
        self.assertEqual({e["side"] for e in events}, {"sell", "buy"})
        for key in ("notional_1s", "mid_before", "mid_60"):
            self.assertIn(key, events[0])


class ExecutionResultsTests(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(EXEC_DIR, "results.json"), encoding="utf-8") as fh:
            self.res = json.load(fh)

    def test_all_tests_logged_and_split_respected(self):
        r = self.res
        self.assertEqual(r["tests_counted"], 118)
        expected = {"maker_first": 24, "cascade_reversion": 54,
                    "spread_capture": 16, "hour_gate": 24}
        for name, count in expected.items():
            f = r[name]
            self.assertEqual(f["total_settings"], count, name)
            self.assertEqual(len(f["settings"]), count, name)
            ids = [s["id"] for s in f["settings"]]
            self.assertEqual(len(ids), len(set(ids)), name)
            self.assertIn("tune", f["views"])
            self.assertIn("prove", f["views"])
            self.assertIn("fitness", f["views"])
            # No setting is positive on both tune and prove in the committed run;
            # the sealed block must therefore stay closed.
            self.assertEqual(f["positive_both_count"], 0, name)
            self.assertFalse(f["sealed_opened"], name)
        fees = r["fee_assumptions_bps"]
        self.assertEqual(fees, {"taker": 40.0, "maker": 16.0, "flat_slippage": 5.0})
        self.assertTrue(r["paper_only"])

    def test_verdicts_and_required_report_content(self):
        with open(DOC, encoding="utf-8") as fh:
            doc = fh.read()
        for needle in ("REJECT", "bookTicker", "liquidationSnapshot", "does not exist",
                       "0.05%", "0.40%", "0.16%", "tune", "prove", "sealed",
                       "118", "Maker-first", "cascade", "Spread capture",
                       "Time-of-day", "execution.yml"):
            self.assertIn(needle, doc, needle)
        self.assertIn("REJECT as a profit edge", doc)
        with open(README, encoding="utf-8") as fh:
            readme = fh.read()
        self.assertIn("docs/EXECUTION_EDGE.md", readme)
        self.assertIn("execution_edge_report.py", readme)

    def test_workflow_is_manual_only_and_does_not_touch_live_bots(self):
        with open(WF, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("workflow_dispatch:", text)
        self.assertNotIn("schedule:", text)
        self.assertNotIn("cron:", text)
        self.assertIn("fetch_execution_data.py", text)
        self.assertIn("execution_edge_report.py", text)
        self.assertIn("data/execution", text)
        self.assertIn("docs/EXECUTION_EDGE.md", text)
        self.assertNotIn("data/bots.json", text)
        self.assertNotIn("runner.py", text)

    def test_live_fees_risk_and_bots_unchanged(self):
        self.assertAlmostEqual(config.TAKER_FEE, 0.0010)
        self.assertAlmostEqual(config.MAKER_FEE, 0.0010)
        self.assertAlmostEqual(config.SLIPPAGE, 0.000155)
        self.assertAlmostEqual(config.LEVERAGE_MAX, 50.0)
        self.assertAlmostEqual(config.RISK_PCT_DEFAULT, 0.01)
        # Self-contained fixture bots: the research must not have changed their shape
        # or settings, and the old demo/median bots are no longer in the registry.
        fixture = [
            {"id": "challenge-50-to-1000", "name": "Challenge 50 to 1000", "market": "crypto",
             "symbol": "BTC/USD", "data_source": "binance", "timeframe": "4h", "strategy": "trend",
             "profile": "crypto", "wallet": 50, "leverage": 5, "leverage_max": 5,
             "risk_mode": "pct", "risk_value": 0.02, "enabled": True},
            {"id": "pinbar-level-1d", "name": "Pin Bar Level 1d", "market": "crypto",
             "symbol": ["BTC/USD", "ETH/USD", "SOL/USD", "XRP/USD", "BNB/USD", "DOGE/USD", "ADA/USD"],
             "data_source": "binance", "timeframe": "1d", "strategy": "pinbar",
             "strategy_id": "crypto-pinbar", "profile": "crypto-pinbar", "wallet": 10000,
             "leverage": 1, "leverage_max": 1, "risk_mode": "pct", "risk_value": 0.01,
             "enabled": True},
        ]
        items = [registry.normalise_bot(b, i) for i, b in enumerate(fixture)]
        by_id = {b["id"]: b for b in items}
        self.assertEqual(set(by_id), {"challenge-50-to-1000", "pinbar-level-1d"})
        ch = by_id["challenge-50-to-1000"]
        self.assertEqual((ch["profile"], ch["data_source"], ch["timeframe"], ch["leverage"], ch["risk_value"]),
                         ("crypto", "binance", "4h", 5, 0.02))
        self.assertTrue(ch["enabled"])
        pb = by_id["pinbar-level-1d"]
        self.assertEqual((pb["profile"], pb["data_source"], pb["timeframe"], pb["leverage"], pb["risk_value"]),
                         ("crypto-pinbar", "binance", "1d", 1, 0.01))
        self.assertTrue(pb["enabled"])
        live = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        self.assertNotIn("crypto-day-median", {b["id"] for b in live["bots"]})


class DaytradeHourGateTests(unittest.TestCase):
    def _bars(self, name):
        out = []
        with open(os.path.join(ROOT, "data", "backtest", name), newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                out.append({"t": int(row["t"]), "o": float(row["o"]), "h": float(row["h"]),
                            "l": float(row["l"]), "c": float(row["c"])})
        out.sort(key=lambda b: b["t"])
        return out

    def test_invalid_hours_rejected(self):
        with self.assertRaises(ValueError):
            daytrade.simulate([], [], 0, 1, allowed_hours={24})

    def test_all_hours_matches_default_and_empty_gate_blocks_all(self):
        bars_15 = self._bars("BTCUSD_15.csv")
        bars_4 = self._bars("BTCUSD_240.csv")
        # A short window inside the existing 12-month data (fast enough for tests).
        start_ts = bars_15[-6000]["t"]
        end_ts = bars_15[-3000]["t"]
        base = daytrade.simulate(bars_15, bars_4, start_ts, end_ts, exit_mode="filter_flip",
                                 entry_mode="current", pair="BTC/USD")
        same = daytrade.simulate(bars_15, bars_4, start_ts, end_ts, exit_mode="filter_flip",
                                 entry_mode="current", pair="BTC/USD",
                                 allowed_hours=set(range(24)))
        self.assertEqual(base["trades"], same["trades"])
        self.assertAlmostEqual(base["return_pct"], same["return_pct"], places=9)
        blocked = daytrade.simulate(bars_15, bars_4, start_ts, end_ts, exit_mode="filter_flip",
                                    entry_mode="current", pair="BTC/USD", allowed_hours=set())
        self.assertEqual(blocked["trades"], 0)
        self.assertGreater(blocked["skipped_trades"], 0)
        reasons = {s["reason"] for s in blocked["skip_reasons"]}
        self.assertIn("Entry hour gate (UTC hour not allowed).", reasons)


if __name__ == "__main__":
    unittest.main()
