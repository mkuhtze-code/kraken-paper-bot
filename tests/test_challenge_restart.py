"""Field-by-field EDGE HUNT match, fresh reset and kill-floor tests for the restarted challenge."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from tools import edge_hunt as eh  # noqa: E402
from tools import multi_timeframe_study as mt  # noqa: E402
import fees  # noqa: E402
import ledger  # noqa: E402
import profiles  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402

BOT_ID = "challenge-50-to-1000"
NOW = dt.datetime(2027, 1, 3, 10, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())


def challenge_bot():
    doc = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
    return next(b for b in doc["bots"] if b["id"] == BOT_ID)


def edge_family():
    reg = eh.load_registry(os.path.join(ROOT, "data", "edge_hunt", "registry.json"))
    return next(f for f in reg["families"] if f["id"] == "session_filtered_1h_entry")


def europe_pass():
    latest = json.load(open(os.path.join(ROOT, "data", "edge_hunt", "latest.json"), encoding="utf-8"))
    return next(p for p in latest["passes"]
                if p["family"] == "session_filtered_1h_entry"
                and p["settings"] == {"session": "europe_08_16"})


class EdgeHuntConfigMatchTests(unittest.TestCase):
    def test_bot_rule_matches_tested_edge_hunt_setting_field_by_field(self):
        fam = edge_family()
        fixed = fam["fixed"]
        study = mt.trend_params("slow_4h_style", "1h", [], "break_even_1r")
        bot = challenge_bot()
        rs = bot["rule_settings"]
        profile = profiles.get_profile(bot["profile"], bot["market"], bot["timeframe"],
                                       overrides=rs)

        # Registry family <-> multi-timeframe study setting.
        self.assertEqual(study["entry_ma"], fixed["entry_ma"])
        self.assertEqual(study["breakout"], fixed["breakout"])
        self.assertEqual(study["slope_lb"], fixed["slope_lb"])
        self.assertEqual(study["exit_ma"], fixed["exit_ma"])
        self.assertEqual(study["stop_mode"], "atr")
        self.assertEqual(study["stop_value"], fixed["stop_atr"])
        self.assertEqual(study["atr_period"], fixed["atr_period"])
        self.assertEqual(study["break_even_after_r"], fixed["break_even_after_r"])
        self.assertEqual(study["timeframe"], fixed["timeframe"])
        self.assertEqual(study["confirm_timeframes"], fixed["confirm_timeframes"])
        self.assertEqual(study["entry_type"], "breakout")
        self.assertTrue(study["allow_shorts"])
        self.assertEqual(study["strategy"], "trend")

        # Bot config, rule settings and live profile <-> tested setting.
        self.assertEqual(bot["profile"], "crypto-session-1h")
        self.assertEqual(bot["timeframe"], "1h")
        self.assertEqual(profile["timeframe"], "1h")
        self.assertEqual(profile["candle_minutes"], 60)
        self.assertEqual(rs["ma_period"], fixed["entry_ma"])
        self.assertEqual(profile["ma_period"], fixed["entry_ma"])
        self.assertEqual(rs["breakout"], fixed["breakout"])
        self.assertEqual(profile["breakout"], fixed["breakout"])
        self.assertEqual(rs["slope_lb"], fixed["slope_lb"])
        self.assertEqual(profile["slope_lb"], fixed["slope_lb"])
        self.assertEqual(rs["exit_ma"], fixed["exit_ma"])
        self.assertEqual(profile["exit_ma"], fixed["exit_ma"])
        self.assertEqual(rs["stop_mode"], "atr")
        self.assertEqual(rs["stop_value"], fixed["stop_atr"])
        self.assertEqual(profile["stop_value"], fixed["stop_atr"])
        self.assertEqual(rs["atr_period"], fixed["atr_period"])
        self.assertEqual(profile["atr_period"], fixed["atr_period"])
        self.assertEqual(rs["entry_type"], study["entry_type"])
        self.assertEqual(profile["entry_type"], study["entry_type"])
        self.assertEqual(rs["break_even_after_r"], fixed["break_even_after_r"])
        self.assertEqual(profile["break_even_after_r"], fixed["break_even_after_r"])
        self.assertEqual(rs["session"], "europe_08_16")
        self.assertEqual(profile["session"], "europe_08_16")
        self.assertIn("europe_08_16", fam["params"]["session"])
        self.assertTrue(bot["allow_shorts"])
        self.assertEqual(profile.get("strategy", "trend"), "trend")
        # No extra entry filter (quiet_last) leaked from the old challenge.
        self.assertNotIn("quiet_last", rs)
        self.assertNotIn("quiet_last", profile)
        self.assertEqual(profile.get("confirm_timeframes", []), fixed["confirm_timeframes"])

        # Session filter is the same UTC session table and signal-close maths.
        self.assertEqual(runner.SESSIONS, eh.SESSIONS)
        self.assertEqual(runner.SESSIONS["europe_08_16"], (8, 16))
        for name in eh.SESSIONS:
            for hour in range(24):
                bar_start = int(dt.datetime(2027, 1, 3, hour, 0, tzinfo=dt.timezone.utc).timestamp())
                close_ts = bar_start + 3600   # closed 1h signal bar close time
                self.assertEqual(runner._session_allows(close_ts, name), eh.session_allows(close_ts, name),
                                 (name, hour))
        # 07:59 UTC is blocked, 08:00 UTC included, 15:59 included, 16:00 blocked.
        for close_hour, allowed in ((7, False), (8, True), (15, True), (16, False)):
            close_ts = int(dt.datetime(2027, 1, 3, close_hour, 0, tzinfo=dt.timezone.utc).timestamp())
            self.assertEqual(runner._session_allows(close_ts, "europe_08_16"), allowed)

        # Universe is the tested 4 symbols exactly (not the 7-coin universe of other families).
        self.assertEqual(fam["universe"], ["BTC", "ETH", "XRP", "SOL"])
        self.assertEqual(list(mt.SYMBOLS), ["BTC", "ETH", "XRP", "SOL"])
        self.assertEqual(bot["symbols"], [c + "/USD" for c in fam["universe"]])
        self.assertEqual(bot["symbols"], [c + "/USD" for c in mt.SYMBOLS])
        for coin in ("BNB", "DOGE", "ADA"):
            self.assertNotIn(coin + "/USD", bot["symbols"])
        self.assertEqual(europe_pass()["metrics"]["symbols_with_trades"], 4)
        self.assertEqual(europe_pass()["settings"], {"session": "europe_08_16"})
        self.assertEqual(europe_pass()["verdict"], "PASS")

        # Fees, slippage and borrow are unchanged and match the tested cost model.
        fm = fees.fee_model_for(bot["data_source"])
        self.assertEqual(bot["data_source"], "binance")
        self.assertAlmostEqual(fm["maker_fee"], study["fee"])
        self.assertAlmostEqual(fm["taker_fee"], study["fee"])
        self.assertEqual(bot["slippage_mode"], "measured")
        for coin in fam["universe"]:
            pair = coin + "/USD"
            self.assertAlmostEqual(runner._slip_rate(bot, pair), study["slippage_by_symbol"][coin])
        self.assertAlmostEqual(ledger.SHORT_BORROW_RATE_DAILY, mt.BORROW_RATE)
        self.assertAlmostEqual(ledger.FUNDING_RATE_ANNUAL, 0.08)

        # Owner sizing is explicit and separate from the tested rule fields.
        self.assertEqual(study["risk_pct"], 0.01)
        self.assertEqual(study["leverage"], 1.0)
        self.assertEqual(bot["risk_mode"], "pct")
        self.assertEqual(bot["risk_value"], 0.05)
        self.assertEqual(bot["leverage"], 5)
        self.assertEqual(bot["leverage_max"], 5)


class ResetAndArchiveTests(unittest.TestCase):
    def test_old_run_archived_with_three_trades_and_new_run_starts_clean(self):
        arc_dir = os.path.join(ROOT, "data", "archive", "challenge-50-to-1000-20270102")
        old = json.load(open(os.path.join(arc_dir, "state.json"), encoding="utf-8"))
        self.assertEqual(len(old["trades"]), 3)
        self.assertEqual(sum(1 for t in old["trades"] if t["exit_kind"] != "owner_close"), 2)
        owner = next(t for t in old["trades"] if t["exit_kind"] == "owner_close")
        self.assertEqual(owner["side"], "long")
        self.assertEqual(owner["exit_time"], "2027-01-02T14:53:38Z")
        self.assertAlmostEqual(owner["pnl"], -0.93, places=2)
        readme = open(os.path.join(arc_dir, "README.md"), encoding="utf-8").read()
        for token in ("BTC/USD 4h", "2027-01-02T14:53:38Z", "-$0.93", "Two closed short trades",
                      "owner-closed long"):
            self.assertIn(token, readme)
        self.assertTrue(os.path.exists(os.path.join(arc_dir, "log.jsonl")))
        self.assertTrue(os.path.exists(os.path.join(
            ROOT, "docs", "archive", "challenge-50-to-1000-20270102.html")))

        # The live repo state starts at $100 and does not carry the old trades.
        live = json.load(open(os.path.join(ROOT, "data", "bots", BOT_ID, "state.json"),
                              encoding="utf-8"))
        self.assertEqual(live["starting_balance"], 100.0)
        self.assertNotIn("2027-01-02T14:53:38Z", [t.get("exit_time") for t in live.get("trades", [])])

        # Fresh reset in an isolated tree: equity $100, empty trade log, scorecard at zero.
        bot = challenge_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            os.makedirs(os.path.dirname(paths.registry), exist_ok=True)
            registry.save_registry({"version": 1, "bots": [bot]}, paths.registry)
            fresh = ledger.new_state("2027-01-02T15:05:00Z", 100.0)
            runner.save_state(paths.bot_state(BOT_ID), fresh)
            snap = runner.bot_snapshot(bot, paths, NOW)
            self.assertEqual(snap["equity"], 100.0)
            self.assertEqual(snap["scorecard"]["trades"], 0)
            self.assertEqual(snap["scorecard"]["return_pct"], 0.0)
            self.assertIn(snap["scorecard"]["grade"], ("ok", "OK"))
            ch = snap["challenge"]
            self.assertEqual(ch["trades"], 0)
            self.assertIsNone(ch["win_rate_pct"])
            self.assertEqual(ch["days_total"], 30)
            self.assertEqual(ch["days_left"], 30)
            self.assertEqual(ch["floor"], 40.0)
            self.assertEqual(ch["distance_to_floor_usd"], 60.0)
            self.assertEqual(ch["old_run"]["href"], "archive/challenge-50-to-1000-20270102.html")


class KillFloorTests(unittest.TestCase):
    def test_touching_40_stops_marks_dead_and_blocks_new_entries(self):
        bot = challenge_bot()
        state = ledger.new_state("2027-01-02T15:05:00Z", 100.0)
        state["cash"] = 40.0
        rec = runner.Recorder(BOT_ID, NOW)
        self.assertTrue(runner._enforce_kill_floor(bot, state, {}, runner.iso(NOW), TS, rec))
        self.assertTrue(state["kill_triggered"])
        self.assertTrue(state["dead"])
        self.assertTrue(state["stopped"])
        self.assertEqual(state["stop_kind"], "kill_floor")
        self.assertIn("$40.00", state["kill_reason"])
        # New entry attempt is blocked.
        profile = runner.get_profile(bot["profile"], bot["market"], bot["timeframe"],
                                     overrides=bot.get("rule_settings"))
        rec2 = runner.Recorder(BOT_ID, NOW)
        opened = runner._try_entry(state, bot, profile, "BTC/USD", 100.0, TS, runner.iso(NOW),
                                   {"ok": True, "atr": 1.0, "reason": "test"}, rec2,
                                   runner.iso(NOW), {"BTC/USD": 100.0}, False, TS)
        self.assertFalse(opened)
        self.assertNotIn("BTC/USD", state["positions"])
        self.assertTrue(any("KILL RULE" in r["reason"] for r in rec2.records))

    def test_above_40_is_not_killed_and_floor_maths_is_explicit(self):
        bot = challenge_bot()
        state = ledger.new_state("2027-01-02T15:05:00Z", 100.0)
        state["cash"] = 40.01
        killed, reason, floor, start, pct = runner._kill_info(bot, state)
        self.assertFalse(killed)
        self.assertEqual(reason, "")
        self.assertAlmostEqual(floor, 40.0)
        self.assertAlmostEqual(start, 100.0)
        self.assertAlmostEqual(pct, 0.6)
        self.assertEqual(bot["equity_kill_pct"], 0.6)


if __name__ == "__main__":
    unittest.main()
