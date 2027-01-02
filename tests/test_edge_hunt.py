"""Tests for the EDGE HUNT registry, runner, ledger, workflow, report card and docs."""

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
import time_series_momentum_study as tsm  # noqa: E402
import edge_hunt as eh  # noqa: E402

NODE = shutil.which("node")
DAY = 86400
T0 = 1609459200  # 2021-01-01 UTC
SUNDAY = 1609632000  # 2021-01-03 UTC (Sunday)


def passing_metrics(**overrides):
    m = {
        "trades": 40, "symbols_with_trades": 3, "profit_factor": 1.5,
        "net_return_pct": 5.0, "avg_trade_usd": 12.5,
        "worst_drawdown_pct": 10.0,
    }
    m.update(overrides)
    return m


def daily_bars(closes, opens=None, start=T0, highs=None, lows=None, volume=1.0):
    out = []
    for i, c in enumerate(closes):
        o = c if opens is None or opens[i] is None else opens[i]
        h = max(o, c) if highs is None else highs[i]
        l = min(o, c) if lows is None else lows[i]
        out.append({"t": start + i * DAY, "o": o, "h": max(h, o, c),
                    "l": min(l, o, c), "c": c, "v": volume})
    return out


class RegistryAndLedgerTests(unittest.TestCase):
    def test_registry_is_bounded_and_has_required_families(self):
        reg = eh.load_registry()
        fams = {f["id"]: f for f in reg["families"]}
        required = {
            "aqr_momentum_ensemble", "relative_strength_rotation",
            "volatility_scaled_breakout", "session_filtered_1h_entry",
            "acfr_28d_top_third", "risk_slow_fast",
            "volume_breakout_daily", "pinbar_level_daily", "trend_breakout_daily",
        }
        self.assertTrue(required.issubset(set(fams)))
        for fam in reg["families"]:
            self.assertIsInstance(fam["params"], dict)
            self.assertTrue(fam["params"])
            count = 1
            for name, values in fam["params"].items():
                self.assertIsInstance(values, list)
                self.assertTrue(1 <= len(values) <= 6, (fam["id"], name, values))
                count *= len(values)
            self.assertLessEqual(count, 12, fam["id"])
        self.assertEqual(fams["aqr_momentum_ensemble"]["fixed"]["lookbacks"], [30, 90, 365])
        self.assertEqual(set(fams["relative_strength_rotation"]["params"]), {"lookback", "hold"})
        self.assertEqual(set(fams["volatility_scaled_breakout"]["params"]),
                         {"breakout", "exit_ma", "sizing"})
        self.assertNotIn("all_day", fams["session_filtered_1h_entry"]["params"]["session"][1:])
        # Total bounded registry stays small.
        self.assertLessEqual(len(eh.all_settings(reg)), 80)

    def test_ledger_skips_repeated_setting(self):
        with tempfile.TemporaryDirectory() as td:
            reg_path = os.path.join(td, "registry.json")
            ledger_path = os.path.join(td, "ledger.json")
            report_dir = os.path.join(td, "reports")
            latest_path = os.path.join(td, "latest.json")
            page_path = os.path.join(td, "docs", "data", "latest.json")
            reg = {
                "version": 1,
                "families": [{
                    "id": "dummy_family", "label": "Dummy family",
                    "params": {"x": [1, 2]},
                    "fixed": {}, "universe": ["BTC"],
                }],
            }
            with open(reg_path, "w", encoding="utf-8") as fh:
                json.dump(reg, fh)
            calls = []

            def fake_eval(family_id, settings):
                calls.append((family_id, dict(settings)))
                m = passing_metrics(trades=35 + settings["x"])
                return m

            now = dt.datetime(2027, 1, 2, 12, 0, 0, tzinfo=dt.timezone.utc)
            # First chunk: x=1 only.
            r1 = eh.run_hunt(
                registry_path=reg_path, ledger_path=ledger_path, limit=1,
                date_str="2027-01-02", report_dir=report_dir,
                latest_path=latest_path, page_latest_path=page_path,
                evaluator=fake_eval, now=now, verbose=False)
            self.assertEqual(len(r1["rows"]), 1)
            self.assertEqual(r1["rows"][0]["settings"], {"x": 1})
            # Second chunk: x=1 is skipped, only x=2 runs.
            r2 = eh.run_hunt(
                registry_path=reg_path, ledger_path=ledger_path, limit=2,
                date_str="2027-01-02", report_dir=report_dir,
                latest_path=latest_path, page_latest_path=page_path,
                evaluator=fake_eval, now=now, verbose=False)
            self.assertEqual(len(r2["rows"]), 1)
            self.assertEqual(r2["rows"][0]["settings"], {"x": 2})
            # Third run: nothing is untested; no evaluator call, no new row.
            r3 = eh.run_hunt(
                registry_path=reg_path, ledger_path=ledger_path, limit=5,
                date_str="2027-01-02", report_dir=report_dir,
                latest_path=latest_path, page_latest_path=page_path,
                evaluator=fake_eval, now=now, verbose=False)
            self.assertEqual(r3["rows"], [])
            self.assertEqual(len(calls), 2)
            self.assertEqual([s["x"] for _, s in calls], [1, 2])
            with open(ledger_path, encoding="utf-8") as fh:
                ledger = json.load(fh)
            self.assertEqual(len(ledger["tested"]), 2)
            self.assertEqual(ledger["tested"][eh.setting_key("dummy_family", {"x": 1})]["verdict"], "PASS")
            self.assertEqual(r3["latest"]["settings_untested"], 0)
            self.assertEqual(r3["latest"]["pass_count"], 2)
            self.assertTrue(os.path.exists(latest_path))
            self.assertTrue(os.path.exists(page_path))
            for key in ("pooled_trades", "profit_factor", "net_return_pct",
                        "avg_trade_usd", "worst_drawdown_pct", "verdict",
                        "date", "data_window"):
                self.assertIn(key, ledger["tested"][eh.setting_key("dummy_family", {"x": 1})])

    def test_ledger_entry_key_is_stable_to_param_order(self):
        k1 = eh.setting_key("fam", {"b": 2, "a": 1})
        k2 = eh.setting_key("fam", {"a": 1, "b": 2})
        self.assertEqual(k1, k2)
        self.assertNotEqual(k1, eh.setting_key("fam", {"a": 1, "b": 3}))


class GateV2BorderTests(unittest.TestCase):
    def test_verdict_borders_are_strict_where_gate_v2_says(self):
        self.assertTrue(gate_v2.evaluate(passing_metrics(trades=30, symbols_with_trades=2,
                                                         profit_factor=1.2001,
                                                         net_return_pct=0.0001,
                                                         avg_trade_usd=0.0001,
                                                         worst_drawdown_pct=24.999))["passed"])
        fails = [
            ("trades", 29), ("symbols_with_trades", 1),
            ("profit_factor", 1.2), ("net_return_pct", 0.0),
            ("avg_trade_usd", 0.0), ("worst_drawdown_pct", 25.0),
        ]
        for field, value in fails:
            g = gate_v2.evaluate(passing_metrics(**{field: value}))
            self.assertFalse(g["passed"], field)
            self.assertTrue(g["reasons"], field)
        self.assertEqual(gate_v2.evaluate(passing_metrics())["thresholds"], gate_v2.THRESHOLDS)
        # No pool of trades cannot pass.
        self.assertFalse(gate_v2.evaluate({"trades": 0})["passed"])
        # Missing PF/net/avg/DD also cannot pass.
        self.assertFalse(gate_v2.evaluate(passing_metrics(profit_factor=None))["passed"])


class NewFamilyFixtures(unittest.TestCase):
    def test_hand_fixture_aqr_ensemble(self):
        # 30d down, 90d up, 365d up => equal-weight momentum sign = +1/3.
        closes = [100.0] * 401
        closes[400 - 30] = 110.0
        closes[400 - 90] = 90.0
        closes[400 - 365] = 90.0
        self.assertAlmostEqual(tsm.momentum_signal(closes, 400, [30, 90, 365]), 1.0 / 3.0)
        # All three down => -1; all three up => +1; before 365 days => None.
        down = [100.0] * 401
        for lb in (30, 90, 365):
            down[400 - lb] = 110.0
        self.assertAlmostEqual(tsm.momentum_signal(down, 400, [30, 90, 365]), -1.0)
        self.assertIsNone(tsm.momentum_signal([100.0] * 365, 364, [30, 90, 365]))
        bars = daily_bars([100.0] * 40)
        self.assertEqual(tsm.vol_scalar(bars, [100.0] * 40, 39, "raw", 0.01), 1.0)
        # Realized vol of flat prices is zero -> no position size, not a crash.
        self.assertIsNone(tsm.vol_scalar(bars, [100.0] * 40, 39, "rv", 0.01))

    def test_hand_fixture_rotation_targets_and_200d_filter(self):
        coins = ["A", "B", "C", "D", "E", "F", "G"]
        n = 240
        closes = {c: [100.0] * n for c in coins}
        # At bar 239: A +50% over 30d, B +40%, C +30%, D +20%, E +10%, F +5%, G 0%.
        gains = {"A": 0.50, "B": 0.40, "C": 0.30, "D": 0.20, "E": 0.10, "F": 0.05, "G": 0.0}
        for c, g in gains.items():
            closes[c][239 - 30] = 100.0
            closes[c][239] = 100.0 * (1.0 + g)
        index_closes = [100.0 + i * 0.1 for i in range(n)]  # above its 200d average
        self.assertEqual(eh.rotation_targets(closes, index_closes, 239, 30, 1, coins=coins), ["A"])
        self.assertEqual(eh.rotation_targets(closes, index_closes, 239, 30, 2, coins=coins), ["A", "B"])
        self.assertEqual(eh.rotation_targets(closes, index_closes, 239, 30, 3, coins=coins),
                         ["A", "B", "C"])
        # Index below its 200-day average => flat (no targets).
        falling = [200.0 - i * 0.5 for i in range(n)]
        self.assertEqual(eh.rotation_targets(closes, falling, 239, 30, 3, coins=coins), [])
        # Not enough history => no targets.
        self.assertEqual(eh.rotation_targets(closes, index_closes, 150, 30, 3, coins=coins), [])
        # No lookahead: changing bars after 239 cannot change the target.
        mutated = {c: list(v) for c, v in closes.items()}
        for c in coins:
            for k in range(240, 300):
                mutated[c].append(9999.0 if c == "G" else 0.01)
        self.assertEqual(eh.rotation_targets(mutated, index_closes + [1.0] * 60, 239, 30, 3, coins=coins),
                         ["A", "B", "C"])

    def test_hand_checked_rotation_portfolio_trade(self):
        # 220 daily bars starting Sunday 2021-01-03. Start at Sunday bar 210.
        # A is the strongest (flat then rises); B falls. Hold top 1, index rising,
        # 0 fees/slippage: buy A at bar 211 open 100 and liquidate at bar 219 close 110.
        n = 220
        a = daily_bars([100.0] * n, start=SUNDAY)
        for i in range(211, n):
            px = 100.0 + (i - 210) * (10.0 / 9.0)  # bar 219 close = 110
            a[i] = {"t": SUNDAY + i * DAY, "o": 100.0 if i == 211 else px - 1.0,
                    "h": px + 1.0, "l": px - 1.0, "c": px, "v": 1.0}
        # B: falls from 100 to 90 by bar 210, flat afterwards.
        b_closes = [100.0 - min(i, 210) * (10.0 / 210.0) for i in range(n)]
        b = daily_bars(b_closes, start=SUNDAY)
        index = daily_bars([100.0 + i * 0.1 for i in range(n)], start=SUNDAY)
        res = eh.simulate_rotation({"A": a, "B": b}, index, SUNDAY + 210 * DAY,
                                   SUNDAY + 219 * DAY, lookback=5, hold=1,
                                   coins=["A", "B"], fee=0.0, slip_by_coin={"A": 0.0, "B": 0.0},
                                   start_balance=10000.0)
        self.assertEqual(len(res["trades"]), 1)
        tr = res["trades"][0]
        self.assertEqual(tr["symbol"], "A")
        self.assertEqual(tr["entry_i"], 211)
        self.assertEqual(tr["exit_i"], 219)
        self.assertAlmostEqual(tr["entry_price"], 100.0)
        self.assertAlmostEqual(tr["exit_price"], 110.0)
        # Hand check: $10,000 / 100 = 100 units sold at 110 = $11,000.
        self.assertAlmostEqual(res["final_equity"], 11000.0, places=6)
        self.assertAlmostEqual(tr["pnl"], 1000.0, places=6)
        # Flat when the index is below its 200-day average: no trades, cash intact.
        falling = daily_bars([1000.0 - i for i in range(n)], start=SUNDAY)
        flat = eh.simulate_rotation({"A": a, "B": b}, falling, SUNDAY + 210 * DAY,
                                    SUNDAY + 219 * DAY, lookback=5, hold=1,
                                    coins=["A", "B"], fee=0.0,
                                    slip_by_coin={"A": 0.0, "B": 0.0}, start_balance=10000.0)
        self.assertEqual(flat["trades"], [])
        self.assertEqual(flat["final_equity"], 10000.0)

    def test_hand_fixture_volatility_scaled_breakout(self):
        # 60 flat bars (high 101, low 99), breakout bar 60 closes 110 above
        # the prior 20-day high 101 and above the 50-day average 100.
        closes = [100.0] * 64
        highs = [101.0] * 64
        lows = [99.0] * 64
        opens = [None] * 64
        closes[60], highs[60], lows[60], opens[60] = 110.0, 111.0, 100.0, 100.0
        opens[61], highs[61], lows[61], closes[61] = 111.0, 112.0, 110.0, 111.0
        opens[62], highs[62], lows[62], closes[62] = 110.0, 111.0, 106.0, 99.0
        opens[63], highs[63], lows[63], closes[63] = 98.0, 99.0, 97.0, 98.0
        bars = daily_bars(closes, opens, T0, highs, lows)
        self.assertTrue(eh.breakout_signal(bars, 60, breakout=20, entry_ma=50))
        self.assertFalse(eh.breakout_signal(bars, 59, breakout=20, entry_ma=50))
        # ATR(14) at bar 60 = (13 * 2 + 11) / 14; atr1 target = 1% / ATR%.
        atr_pct = tsm.atr_pct(bars, 60, 14)
        self.assertAlmostEqual(atr_pct, ((13 * 2.0 + 11.0) / 14.0) / 110.0)
        self.assertAlmostEqual(eh.vol_breakout_scalar(bars, 60, "raw"), 1.0)
        self.assertAlmostEqual(eh.vol_breakout_scalar(bars, 60, "atr1"), 0.01 / atr_pct)
        self.assertAlmostEqual(eh.vol_breakout_scalar(bars, 60, "atr05"), 0.005 / atr_pct)
        # Use a wide 5x ATR stop here so the close-based exit is the exit being
        # hand-checked (the registry default 2x ATR stop would hit first).
        res = eh.simulate_vol_breakout(
            bars, "TEST", bars[0]["t"], bars[-1]["t"], breakout=20, exit_ma=20,
            sizing="raw", entry_ma=50, stop_atr=5.0, atr_period=14,
            fee=0.0, slip=0.0, start_balance=10000.0)
        self.assertEqual(len(res["trades"]), 1)
        tr = res["trades"][0]
        self.assertEqual(tr["entry_i"], 61)   # fill at next open after signal bar 60
        self.assertEqual(tr["exit_i"], 63)    # close 99 < 20d MA at bar 62 -> exit next open
        self.assertAlmostEqual(tr["entry_price"], 111.0)
        self.assertAlmostEqual(tr["exit_price"], 98.0)
        self.assertEqual(tr["exit_kind"], "trend_break")
        qty = 10000.0 / 111.0
        self.assertAlmostEqual(tr["qty"], qty)
        # Hand check: 10,000 / 111 units sold at 98 = 8,828.83 (loss 1,171.17).
        self.assertAlmostEqual(res["final_equity"], qty * 98.0, places=6)
        self.assertAlmostEqual(tr["pnl"], qty * 98.0 - 10000.0, places=6)
        self.assertAlmostEqual(res["final_equity"], 8828.8288, places=3)

    def test_hand_fixture_session_filter_boundaries(self):
        # Signal close times in UTC hours, start-inclusive / end-exclusive.
        def ts_at(hour, minute=0):
            return T0 + hour * 3600 + minute * 60
        self.assertTrue(eh.session_allows(ts_at(0), "all_day"))
        self.assertTrue(eh.session_allows(ts_at(23, 59), "all_day"))
        self.assertTrue(eh.session_allows(ts_at(0), "asia_00_08"))
        self.assertTrue(eh.session_allows(ts_at(7, 59), "asia_00_08"))
        self.assertFalse(eh.session_allows(ts_at(8), "asia_00_08"))
        self.assertTrue(eh.session_allows(ts_at(8), "europe_08_16"))
        self.assertTrue(eh.session_allows(ts_at(15, 59), "europe_08_16"))
        self.assertFalse(eh.session_allows(ts_at(16), "europe_08_16"))
        self.assertTrue(eh.session_allows(ts_at(16), "us_16_24"))
        self.assertTrue(eh.session_allows(ts_at(23, 59), "us_16_24"))
        self.assertFalse(eh.session_allows(ts_at(0), "us_16_24"))
        self.assertTrue(eh.session_allows(ts_at(13), "us_open_13_21"))
        self.assertTrue(eh.session_allows(ts_at(20, 59), "us_open_13_21"))
        self.assertFalse(eh.session_allows(ts_at(21), "us_open_13_21"))
        self.assertFalse(eh.session_allows(ts_at(12, 59), "us_open_13_21"))
        with self.assertRaises(ValueError):
            eh.session_allows(ts_at(12), "not_a_session")
        # The session wrapper blocks only entries whose signal close is outside
        # the session, and restores rules.evaluate_entry afterwards.
        orig = eh.rules.evaluate_entry
        with eh._SessionFilter("europe_08_16") as flt:
            self.assertEqual(flt.session, "europe_08_16")
            self.assertNotEqual(eh.rules.evaluate_entry, orig)
            # Fake rule returns ok for any window; close 12:00 is inside Europe.
            inside = [{"t": ts_at(11), "o": 1, "h": 1, "l": 1, "c": 1}]
            outside = [{"t": ts_at(15), "o": 1, "h": 1, "l": 1, "c": 1}]  # closes 16:00
            saved = eh.rules.evaluate_entry
            eh.rules.evaluate_entry = lambda win, rp: {"ok": True, "atr": 1.0, "reason": "x"}
            # The wrapper captured the real function at enter; test a fresh
            # wrapper around a fake to check the time logic directly.
            wrapped = None
            orig_long = eh.rules.evaluate_entry
            with eh._SessionFilter("europe_08_16"):
                wrapped = eh.rules.evaluate_entry
            # (The wrapped function closed over the patched fake as orig.)
            self.assertTrue(wrapped(inside, {})["ok"])
            self.assertFalse(wrapped(outside, {})["ok"])
            eh.rules.evaluate_entry = saved
        self.assertEqual(eh.rules.evaluate_entry, orig)


class ReportWorkflowDocsTests(unittest.TestCase):
    def test_report_writer_output(self):
        reg = {
            "version": 1,
            "families": [
                {"id": "fam_a", "label": "Family A", "params": {"x": [1]}, "universe": ["BTC"]},
                {"id": "fam_b", "label": "Family B", "params": {"y": [2]}, "universe": ["ETH"]},
            ],
        }
        pass_metrics = passing_metrics(trades=45, profit_factor=1.42, net_return_pct=8.25,
                                       avg_trade_usd=33.1, worst_drawdown_pct=11.2)
        fail_metrics = {"trades": 12, "symbols_with_trades": 1, "profit_factor": 0.8,
                        "net_return_pct": -4.0, "avg_trade_usd": -5.0,
                        "worst_drawdown_pct": 30.0}
        pass_entry = eh.make_entry(reg["families"][0], {"x": 1}, pass_metrics,
                                   "2027-01-02T12:00:00Z", "2027-01-02")
        fail_entry = eh.make_entry(reg["families"][1], {"y": 2}, fail_metrics,
                                   "2027-01-02T12:00:01Z", "2027-01-02")
        ledger = {"tested": {pass_entry["setting_key"]: pass_entry,
                             fail_entry["setting_key"]: fail_entry}}
        with tempfile.TemporaryDirectory() as td:
            path, text = eh.write_report(
                [pass_entry, fail_entry], ledger, reg, "2027-01-02",
                report_dir=td, generated_at="2027-01-02T12:00:01Z",
                run_info={"elapsed_seconds": 1.5, "limit": 34})
            self.assertTrue(os.path.exists(path))
            self.assertTrue(path.endswith(os.path.join("2027-01-02.md")))
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), text)
            self.assertIn("# EDGE HUNT report — 2027-01-02", text)
            self.assertIn("Tested this run: 2 (1 passed, 1 failed)", text)
            self.assertIn("Gate V2, unchanged", text)
            self.assertIn("Passes this run", text)
            self.assertIn("Family A", text)
            self.assertIn("x=1", text)
            self.assertIn("1.420", text)
            self.assertIn("8.25", text)
            self.assertIn("Failed this run and why", text)
            self.assertIn("Family B", text)
            self.assertIn("Why:", text)
            self.assertIn("fewer than 30 pooled trades (12)", text)
            self.assertIn("worst drawdown is not under 25% (30.0)", text)
            self.assertIn("Still untested", text)
            self.assertIn("Nothing here changes a live bot", text)

    def test_latest_json_shape_and_committed_outputs(self):
        latest_path = os.path.join(ROOT, "data", "edge_hunt", "latest.json")
        ledger_path = os.path.join(ROOT, "data", "edge_hunt", "ledger.json")
        page_path = os.path.join(ROOT, "docs", "data", "edge_hunt", "latest.json")
        self.assertTrue(os.path.exists(latest_path))
        self.assertTrue(os.path.exists(ledger_path))
        self.assertTrue(os.path.exists(page_path))
        with open(latest_path, encoding="utf-8") as fh:
            latest = json.load(fh)
        with open(ledger_path, encoding="utf-8") as fh:
            ledger = json.load(fh)
        with open(page_path, encoding="utf-8") as fh:
            page = json.load(fh)
        self.assertEqual(latest, page)
        for key in ("last_run", "families_untested", "settings_untested", "passes",
                    "families_total", "settings_total", "gate_v2", "latest_report"):
            self.assertIn(key, latest)
        self.assertGreaterEqual(latest["settings_tested"], 1)
        self.assertGreaterEqual(len(ledger["tested"]), latest["settings_tested"])
        for entry in ledger["tested"].values():
            self.assertIn(entry["verdict"], ("PASS", "FAIL", gate_v2.REJECTED_LUCK_LABEL))
            for key in ("date", "data_window", "pooled_trades", "profit_factor",
                        "net_return_pct", "avg_trade_usd", "worst_drawdown_pct"):
                self.assertIn(key, entry)
            self.assertEqual(entry["gate_v2"]["thresholds"], gate_v2.THRESHOLDS)
            if entry["verdict"] == "FAIL":
                self.assertFalse(entry["gate_v2"]["passed"])
            else:
                # PASS keeps historical Gate V2 result; REJECTED_LUCK also keeps it.
                self.assertTrue(entry["gate_v2"]["passed"])
        rejected = [e for e in ledger["tested"].values()
                    if e["verdict"] == gate_v2.REJECTED_LUCK_LABEL]
        self.assertTrue(rejected)
        for e in rejected:
            self.assertEqual(e["status"], gate_v2.REJECTED_LUCK_LABEL)
            self.assertEqual(e["promotion"], gate_v2.REJECTED_LUCK_LABEL)
            self.assertFalse(e["eligible_for_promotion"])
        self.assertFalse(any(p.get("verdict") == gate_v2.REJECTED_LUCK_LABEL
                             for p in latest["passes"]))
        self.assertTrue(latest.get("families_needing_replacement"))
        report = os.path.join(ROOT, latest["latest_report"])
        self.assertTrue(os.path.exists(report))

    def test_workflow_file_is_valid_and_has_manual_weekly_triggers(self):
        path = os.path.join(ROOT, ".github", "workflows", "edge-hunt.yml")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertTrue(text.startswith("name: edge-hunt\n"))
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("schedule:", text)
        self.assertIn("cron:", text)
        self.assertRegex(text, r'cron:\s*"[^"]+"')
        self.assertIn("permissions:", text)
        self.assertIn("contents: write", text)
        self.assertIn("checkout@v4", text)
        self.assertIn("setup-python@v5", text)
        self.assertIn("tools/edge_hunt.py", text)
        self.assertIn("tests.test_edge_hunt", text)
        self.assertIn("data/edge_hunt/ledger.json", text)
        self.assertIn("docs/EDGE_HUNT", text)
        self.assertIn("git push", text)
        # Simple indentation/table sanity: no tabs, every top-level key is known.
        self.assertNotIn("\t", text)
        top = [line.split(":", 1)[0] for line in text.splitlines()
               if line and not line.startswith(" ") and not line.startswith("#")]
        for key in top:
            self.assertIn(key, {"name", "on", "permissions", "concurrency", "jobs"})

    def test_dashboard_hunt_card_and_docs_linked(self):
        with open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn('id="hunt-card"', html)
        self.assertIn("hunt-body", html)
        with open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8") as fh:
            app = fh.read()
        for token in ("HUNT_URL", "data/edge_hunt/latest.json", "renderHunt",
                      "loadHunt", "Families untested", "Last run", "No family has cleared Gate V2"):
            self.assertIn(token, app)
        with open(os.path.join(ROOT, "docs", "style.css"), encoding="utf-8") as fh:
            css = fh.read()
        for token in (".hunt-card", ".hunt-head", ".hunt-grid", ".hunt-pass", "@media (max-width: 420px)"):
            self.assertIn(token, css)
        self.assertIn("max-width: 420px", css)
        with open(os.path.join(ROOT, "docs", "EDGE_HUNT.md"), encoding="utf-8") as fh:
            docs = fh.read()
        for token in ("How the loop works", "How to add a family",
                      "How a pass enters the rule library",
                      "Nothing goes live without the", "owner's explicit say", "gate_v2.py"):
            self.assertIn(token, docs)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        self.assertIn("docs/EDGE_HUNT.md", readme)

    def test_node_check_and_python_compile(self):
        self.assertIsNotNone(NODE, "node is required for the page check")
        for rel in ("docs/app.js", "docs/backtest-engine.js"):
            proc = subprocess.run([NODE, "--check", rel], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = subprocess.run([sys.executable, "-m", "py_compile",
                               "tools/edge_hunt.py", "tests/test_edge_hunt.py"],
                              cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
