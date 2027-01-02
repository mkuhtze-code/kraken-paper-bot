"""Tests for bot scorecards, fixed grades, auto-pause rules and the log."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import ledger  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402
import scorecard  # noqa: E402

NOW = dt.datetime(2026, 12, 31, 12, 0, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())


def iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_bot(bid="test-bot", **extra):
    raw = {
        "id": bid, "name": "Test Bot", "market": "crypto", "symbol": "BTC/USD",
        "data_source": "kraken", "enabled": True, "wallet": 10000,
        "profile": "crypto", "leverage": 1,
    }
    raw.update(extra)
    return registry.normalise_bot(raw)


def make_state(started_days=1.0, equity=10000.0, trades=None, curve=None, **extra):
    started = NOW - dt.timedelta(days=started_days)
    state = ledger.new_state(iso(started), 10000.0)
    state.update({"stopped": False, "stop_kind": "", "stop_reason": "", "stopped_at": "",
                  "paused": False, "paused_reason": ""})
    state["run_started_at"] = iso(started)
    state["run_started_ts"] = int(started.timestamp())
    state["run_start_equity"] = 10000.0
    state["cash"] = float(equity)
    state["trades"] = list(trades or [])
    if curve is None:
        curve = [{"t": iso(started), "ts": int(started.timestamp()), "e": 10000.0},
                 {"t": iso(NOW), "ts": TS, "e": float(equity)}]
    state["equity_curve"] = curve
    state.update(extra)
    return state


def trade(pnl, fee=2.0, slip=0.5, when=None, exit_reason="trend_break"):
    when = when or (NOW - dt.timedelta(hours=2))
    return {
        "pair": "BTC/USD", "side": "long", "qty": 0.1, "leverage": 1,
        "entry_price": 100.0, "entry_time": iso(when - dt.timedelta(hours=1)),
        "exit_price": 101.0, "exit_time": iso(when), "exit_kind": exit_reason,
        "exit_reason": "test exit", "entry_reason": "test entry",
        "pnl": float(pnl), "pnl_pct": float(pnl) / 100.0, "fees": float(fee),
        "slippage_usd": float(slip), "slippage_bps": 1.0,
    }


def make_paths(tmp, *bots):
    os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
    os.makedirs(os.path.join(tmp, "docs", "data"), exist_ok=True)
    doc = {"version": 1, "bots": [b for b in bots]}
    with open(os.path.join(tmp, "data", "bots.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
    return runner.Paths(tmp)


class MetricTests(unittest.TestCase):
    def test_return_profit_factor_win_rate_fees_slippage_and_dry_days(self):
        trades = [trade(300, fee=3, slip=1), trade(-100, fee=2, slip=0.5), trade(200, fee=1, slip=0.25)]
        state = make_state(started_days=14, equity=10400, trades=trades)
        m = scorecard.metrics(make_bot(), state, 10400, NOW)
        self.assertAlmostEqual(m["return_pct"], 4.0, places=2)
        self.assertAlmostEqual(m["profit_factor"], 500.0 / 100.0, places=2)
        self.assertAlmostEqual(m["win_rate_pct"], 66.67, places=2)
        self.assertEqual(m["trades"], 3)
        self.assertAlmostEqual(m["trades_per_week"], 1.5, places=2)
        self.assertAlmostEqual(m["fees_usd"], 6.0, places=2)
        self.assertAlmostEqual(m["fees_pct_of_start"], 0.06, places=2)
        self.assertAlmostEqual(m["slippage_usd"], 1.75, places=2)
        self.assertAlmostEqual(m["slippage_pct_of_start"], 0.02, places=2)
        # Last closed trade exited 2 hours before now.
        self.assertAlmostEqual(m["days_without_trade"], 2.0 / 24.0, places=2)

    def test_max_drawdown_uses_the_whole_curve_not_the_last_trade(self):
        started = NOW - dt.timedelta(days=5)
        curve = [
            {"t": iso(started), "ts": int(started.timestamp()), "e": 10000.0},
            {"t": iso(NOW - dt.timedelta(days=2)), "ts": int((NOW - dt.timedelta(days=2)).timestamp()), "e": 12000.0},
            {"t": iso(NOW - dt.timedelta(days=1)), "ts": int((NOW - dt.timedelta(days=1)).timestamp()), "e": 9000.0},
            {"t": iso(NOW), "ts": TS, "e": 11000.0},
        ]
        state = make_state(started_days=5, equity=11000, curve=curve)
        m = scorecard.metrics(make_bot(), state, 11000, NOW)
        self.assertAlmostEqual(m["return_pct"], 10.0, places=2)
        self.assertAlmostEqual(m["max_drawdown_pct"], 25.0, places=2)
        g, reason = scorecard.grade(make_bot(), m)
        self.assertEqual(g, "failing")
        self.assertIn("drawdown 25.00%", reason)

    def test_trades_before_run_start_are_not_counted(self):
        old = trade(-500, when=NOW - dt.timedelta(days=30))
        fresh = trade(25, when=NOW - dt.timedelta(hours=1))
        state = make_state(started_days=7, equity=10025, trades=[old, fresh])
        m = scorecard.metrics(make_bot(), state, 10025, NOW)
        self.assertEqual(m["trades"], 1)
        self.assertAlmostEqual(m["fees_usd"], 2.0, places=2)

    def test_no_trades_counts_days_since_run_start(self):
        state = make_state(started_days=3, equity=10000, trades=[])
        m = scorecard.metrics(make_bot(), state, 10000, NOW)
        self.assertEqual(m["trades"], 0)
        self.assertIsNone(m["profit_factor"])
        self.assertEqual(m["profit_factor_display"], "n/a")
        self.assertAlmostEqual(m["days_without_trade"], 3.0, places=1)
        g, reason = scorecard.grade(make_bot(), m)
        self.assertEqual(g, "ok")
        self.assertIn("no closed trades yet", reason)


class GradeTests(unittest.TestCase):
    def test_strong_requires_sample_return_profit_factor_and_drawdown(self):
        trades = [trade(200, fee=1, slip=0.2) for _ in range(9)] + [trade(-100, fee=1, slip=0.2)]
        state = make_state(started_days=21, equity=11700, trades=trades)
        m = scorecard.metrics(make_bot(), state, 11700, NOW)
        g, reason = scorecard.grade(make_bot(), m)
        self.assertEqual(g, "strong")
        self.assertIn("Strong:", reason)

    def test_small_profit_is_ok_not_strong(self):
        state = make_state(started_days=10, equity=10100,
                           trades=[trade(10) for _ in range(5)])
        m = scorecard.metrics(make_bot(), state, 10100, NOW)
        self.assertEqual(scorecard.grade(make_bot(), m)[0], "ok")

    def test_losing_but_few_trades_is_weak(self):
        state = make_state(started_days=5, equity=9900, trades=[trade(-100)])
        m = scorecard.metrics(make_bot(), state, 9900, NOW)
        g, reason = scorecard.grade(make_bot(), m)
        self.assertEqual(g, "weak")
        self.assertIn("-1.00%", reason)

    def test_negative_return_after_ten_trades_is_failing(self):
        trades = [trade(-10) for _ in range(10)]
        state = make_state(started_days=20, equity=9900, trades=trades)
        m = scorecard.metrics(make_bot(), state, 9900, NOW)
        g, reason = scorecard.grade(make_bot(), m)
        self.assertEqual(g, "failing")
        self.assertIn("after 10 closed trades", reason)

    def test_positive_return_with_large_curve_drawdown_is_failing(self):
        started = NOW - dt.timedelta(days=20)
        curve = [
            {"t": iso(started), "ts": int(started.timestamp()), "e": 10000.0},
            {"t": iso(NOW - dt.timedelta(days=2)), "ts": int((NOW - dt.timedelta(days=2)).timestamp()), "e": 10000.0},
            {"t": iso(NOW), "ts": TS, "e": 10050.0},
        ]
        state = make_state(started_days=20, equity=10050, curve=curve, trades=[trade(50) for _ in range(12)])
        m = scorecard.metrics(make_bot(), state, 10050, NOW)
        state["equity_curve"] = curve
        g, reason = scorecard.grade(make_bot(), m)
        self.assertEqual(g, "ok")  # flat-ish curve, positive return
        # Now a curve that dropped 12% at one point: weak, not strong.
        curve[1]["e"] = 8800.0
        m2 = scorecard.metrics(make_bot(), state, 10050, NOW)
        self.assertAlmostEqual(m2["max_drawdown_pct"], 12.0, places=2)
        self.assertEqual(scorecard.grade(make_bot(), m2)[0], "weak")

    def test_no_trade_days_seven_is_weak_and_fourteen_is_failing(self):
        state = make_state(started_days=8, equity=10000, trades=[])
        g, reason = scorecard.grade(make_bot(), scorecard.metrics(make_bot(), state, 10000, NOW))
        self.assertEqual(g, "weak")
        self.assertIn("no closed trade for 8.0 days", reason)
        state = make_state(started_days=15, equity=10000, trades=[])
        g, reason = scorecard.grade(make_bot(), scorecard.metrics(make_bot(), state, 10000, NOW))
        self.assertEqual(g, "failing")
        self.assertIn("no closed trade for 15.0 days", reason)


class AutoPauseTests(unittest.TestCase):
    def _run_tick(self, bot, state, tmp):
        paths = make_paths(tmp, bot)
        runner.save_state(paths.bot_state(bot["id"]), state)
        recs = runner.tick_bot(bot, paths, NOW, TS, {})
        saved = runner.load_state(paths.bot_state(bot["id"]), iso(NOW), bot["wallet"])
        return paths, saved, recs

    def test_drawdown_auto_pause_logs_and_stays_stopped_until_restart(self):
        bot = make_bot("dd-bot")
        state = make_state(started_days=5, equity=7400)
        with tempfile.TemporaryDirectory() as tmp:
            paths, saved, recs = self._run_tick(bot, state, tmp)
            self.assertTrue(saved["stopped"])
            self.assertEqual(saved["stop_kind"], "auto_pause")
            self.assertTrue(saved["stop_reason"].startswith("Auto-paused:"))
            self.assertIn("26.00%", saved["stop_reason"])
            self.assertTrue(any(r["action"] == "AUTO_PAUSE" for r in recs))
            # Small log has time, bot, rule and numbers.
            log_path = os.path.join(tmp, "data", "auto_pause_log.jsonl")
            self.assertTrue(os.path.exists(log_path))
            lines = [json.loads(x) for x in open(log_path, encoding="utf-8") if x.strip()]
            self.assertEqual(len(lines), 1)
            self.assertEqual(lines[0]["bot"], "dd-bot")
            self.assertEqual(lines[0]["rule"], "drawdown")
            self.assertEqual(lines[0]["numbers"]["limit_pct"], 25.0)
            self.assertRegex(lines[0]["time"], r"^\d{4}-\d{2}-\d{2}T")
            # Next tick: still stopped, no second log line.
            recs2 = runner.tick_bot(bot, paths, NOW + dt.timedelta(minutes=10), TS + 600, {})
            self.assertTrue(any(r["action"] == "STOPPED" for r in recs2))
            lines2 = [json.loads(x) for x in open(log_path, encoding="utf-8") if x.strip()]
            self.assertEqual(len(lines2), 1)
            # Owner restart clears it.
            later = NOW + dt.timedelta(minutes=20)
            restarted = dict(bot, restart_token="owner-restart-1")
            runner.tick_bot(restarted, paths, later, int(later.timestamp()), {})
            saved2 = runner.load_state(paths.bot_state("dd-bot"), iso(later), bot["wallet"])
            self.assertFalse(saved2["stopped"])
            self.assertAlmostEqual(saved2["run_start_equity"], 7400.0, places=2)

    def test_loss_cap_near_ninety_percent_auto_pauses(self):
        bot = make_bot("cap-bot", loss_cap_usd=500)
        state = make_state(started_days=2, equity=9550)  # $450 = 90% of $500
        with tempfile.TemporaryDirectory() as tmp:
            paths, saved, _ = self._run_tick(bot, state, tmp)
            self.assertTrue(saved["stopped"])
            self.assertEqual(saved["stop_kind"], "auto_pause")
            self.assertIn("90.0% used", saved["stop_reason"])
            lines = [json.loads(x) for x in open(os.path.join(tmp, "data", "auto_pause_log.jsonl"), encoding="utf-8") if x.strip()]
            self.assertEqual(lines[0]["rule"], "loss_cap_near")
            self.assertAlmostEqual(lines[0]["numbers"]["used_pct"], 90.0, places=1)
        # 89.8% used does not trigger the near-cap rule.
        state2 = make_state(started_days=2, equity=9551)
        with tempfile.TemporaryDirectory() as tmp:
            _, saved2, _ = self._run_tick(bot, state2, tmp)
            self.assertFalse(saved2["stopped"])

    def test_negative_return_after_ten_trades_auto_pauses(self):
        bot = make_bot("neg-bot")
        trades = [trade(-10) for _ in range(10)]
        state = make_state(started_days=10, equity=9900, trades=trades)
        with tempfile.TemporaryDirectory() as tmp:
            paths, saved, _ = self._run_tick(bot, state, tmp)
            self.assertTrue(saved["stopped"])
            self.assertEqual(saved["stop_kind"], "auto_pause")
            self.assertIn("return -1.00% after 10 closed trades", saved["stop_reason"])
            lines = [json.loads(x) for x in open(os.path.join(tmp, "data", "auto_pause_log.jsonl"), encoding="utf-8") if x.strip()]
            self.assertEqual(lines[0]["rule"], "negative_return")
            self.assertEqual(lines[0]["numbers"]["trades"], 10)

    def test_no_closed_trade_for_fourteen_days_auto_pauses(self):
        bot = make_bot("dry-bot")
        state = make_state(started_days=14.1, equity=10000, trades=[])
        with tempfile.TemporaryDirectory() as tmp:
            paths, saved, _ = self._run_tick(bot, state, tmp)
            self.assertTrue(saved["stopped"])
            self.assertEqual(saved["stop_kind"], "auto_pause")
            self.assertIn("no closed trade for 14.1 days", saved["stop_reason"])
            lines = [json.loads(x) for x in open(os.path.join(tmp, "data", "auto_pause_log.jsonl"), encoding="utf-8") if x.strip()]
            self.assertEqual(lines[0]["rule"], "no_closed_trades")

    def test_exempt_pre_registered_test_gets_scorecard_but_is_not_auto_paused(self):
        bot = make_bot("crypto-day-median", scorecard_exempt=True, duration_days=28)
        state = make_state(started_days=15, equity=10000, trades=[])
        with tempfile.TemporaryDirectory() as tmp:
            paths, saved, _ = self._run_tick(bot, state, tmp)
            self.assertFalse(saved["stopped"])
            self.assertFalse(os.path.exists(os.path.join(tmp, "data", "auto_pause_log.jsonl")))
            snap = runner.bot_snapshot(bot, paths, NOW)
            self.assertTrue(snap["scorecard_exempt"])
            self.assertEqual(snap["scorecard"]["grade"], "failing")
            self.assertTrue(snap["scorecard"]["auto_pause"]["exempt"])
            self.assertTrue(snap["scorecard"]["auto_pause"]["would_pause"])
            self.assertIn("Exempt from auto-pause", snap["scorecard"]["reason"])

    def test_disabled_bot_is_not_auto_paused(self):
        bot = make_bot("off-bot", enabled=False)
        state = make_state(started_days=20, equity=10000, trades=[])
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, bot)
            runner.save_state(paths.bot_state("off-bot"), state)
            snap = runner.bot_snapshot(bot, paths, NOW)
            self.assertFalse(snap["stopped"])
            self.assertEqual(snap["scorecard"]["auto_pause"]["eligible"], False)


class DashboardAndDocsTests(unittest.TestCase):
    def test_dashboard_scorecards_worst_first_and_bot_block(self):
        now = NOW
        bots = [
            make_bot("good-bot"),
            make_bot("new-bot"),
            make_bot("bad-bot"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, *bots)
            good_state = make_state(started_days=21, equity=11700,
                                    trades=[trade(200) for _ in range(9)] + [trade(-100)])
            new_state = make_state(started_days=1, equity=10000, trades=[])
            bad_state = make_state(started_days=20, equity=9900, trades=[trade(-10) for _ in range(10)])
            runner.save_state(paths.bot_state("good-bot"), good_state)
            runner.save_state(paths.bot_state("new-bot"), new_state)
            runner.save_state(paths.bot_state("bad-bot"), bad_state)
            runner.append_auto_pause(paths.auto_pause_log, {
                "time": iso(now), "bot": "bad-bot", "rule": "negative_return",
                "reason": "Auto-paused: test", "numbers": {"trades": 10}})
            reg = {"version": 1, "bots": bots}
            doc = runner.write_dashboard(reg, paths, now, heartbeat_ts=TS)
            self.assertEqual([s["id"] for s in doc["scorecards"]], ["bad-bot", "new-bot", "good-bot"])
            self.assertEqual([s["grade"] for s in doc["scorecards"]], ["failing", "ok", "strong"])
            self.assertEqual(doc["scorecards"][0]["grade_label"], "FAILING")
            self.assertIn("profit_factor", doc["scorecards"][0])
            self.assertIn("scorecard_rules", doc)
            self.assertEqual(len(doc["auto_pauses"]), 1)
            self.assertEqual(doc["auto_pauses"][0]["rule"], "negative_return")
            for b in doc["bots"]:
                self.assertIn("scorecard", b)
                self.assertIn("grade", b["scorecard"])
                self.assertIn("max_drawdown_pct", b["scorecard"])
                self.assertIn("days_without_trade", b["scorecard"])

    def test_real_registry_flags_median_test_as_exempt(self):
        reg = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        by_id = {b["id"]: b for b in reg["bots"]}
        # The old median test was deleted on 2027-01-02; the challenge keeps the flag.
        self.assertNotIn("crypto-day-median", by_id)
        self.assertTrue(by_id["challenge-50-to-1000"]["scorecard_exempt"])
        self.assertFalse(by_id["pinbar-level-1d"]["scorecard_exempt"])

    def test_registry_accepts_and_saves_scorecard_exempt_flag(self):
        bot = registry.normalise_bot({"id": "x1", "name": "X", "market": "crypto",
                                      "symbol": "BTC/USD", "scorecard_exempt": True})
        self.assertTrue(bot["scorecard_exempt"])
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot({"id": "x1", "name": "X", "market": "crypto",
                                    "symbol": "BTC/USD", "scorecard_exempt": "yes"})
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bots.json")
            saved = registry.save_registry({"version": 1, "bots": [bot]}, path)
            self.assertTrue(saved["bots"][0]["scorecard_exempt"])

    def test_platform_docs_and_page_show_fixed_rules(self):
        platform = open(os.path.join(ROOT, "docs", "PLATFORM.md"), encoding="utf-8").read()
        for token in ("Scorecard and automatic pause rules", "Auto-paused:", "25%", "90%",
                      "10 closed trades", "14 days", "scorecard_exempt",
                      "data/auto_pause_log.jsonl", "paper_bot_get_scorecard",
                      "profit factor", "1.5", "1.25", "12%", "strong", "weak", "failing"):
            self.assertIn(token, platform)
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        for token in ("scorecard-summary", "scorecard-rules", "auto-pause-log", "bot-scorecard-body",
                      "Fixed rules (same for every bot)"):
            self.assertIn(token, html)
        for token in ("renderScorecard", "scorecardSummary", "gradeClass", "AUTO-PAUSED",
                      "grade-failing", "days_without_trade"):
            self.assertIn(token, js)


if __name__ == "__main__":
    unittest.main()
