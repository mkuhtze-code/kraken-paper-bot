"""Tests for the owner's paper-only $50 to $1,000 challenge bot and card."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import challenge  # noqa: E402
import fees  # noqa: E402
import ledger  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402

BOT_ID = "challenge-50-to-1000"
START = dt.datetime(2027, 1, 2, 12, 0, tzinfo=ZoneInfo("Pacific/Auckland"))
NOW_UTC = START.astimezone(dt.timezone.utc)
TS = int(NOW_UTC.timestamp())


def save_registry(paths, bot):
    os.makedirs(os.path.dirname(paths.registry), exist_ok=True)
    registry.save_registry({"version": 1, "bots": [bot]}, paths.registry)


def challenge_bot():
    doc = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
    return next(b for b in doc["bots"] if b["id"] == BOT_ID)


def trend_candles(n=131, step=1.0):
    bars = []
    for i in range(n):
        c = 100.0 + i * step
        bars.append({"t": TS - 14400 * (n - i), "o": c - 0.5, "h": c + 0.5, "l": c - 0.7,
                     "c": c, "v": 1.0})
    return bars


class FakeBinance:
    name = "binance"

    def __init__(self):
        self.price_now = 230.0
        self.bars = trend_candles()

    def price(self, symbol):
        return self.price_now

    def candles(self, symbol, interval_minutes=15):
        return list(self.bars)


class ChallengeConfigTests(unittest.TestCase):
    def test_challenge_bot_loads_with_50_wallet_2pct_risk_and_binance_fees(self):
        bot = challenge_bot()
        self.assertEqual(bot["name"], "Challenge 50 to 1000")
        self.assertEqual(bot["market"], "crypto")
        self.assertEqual(bot["symbols"], ["BTC/USD"])
        self.assertEqual(bot["data_source"], "binance")
        self.assertEqual(bot["timeframe"], "4h")
        self.assertEqual(bot["strategy"], "trend")
        self.assertEqual(bot["profile"], "crypto")
        self.assertEqual(bot["wallet"], 50.0)
        self.assertEqual(bot["risk_mode"], "pct")
        self.assertEqual(bot["risk_value"], 0.02)
        self.assertEqual(bot["leverage"], 5)
        self.assertEqual(bot["leverage_max"], 5)
        self.assertFalse(bot["maker_entry"])
        self.assertEqual(bot["slippage_mode"], "measured")
        self.assertTrue(bot["enabled"])
        self.assertTrue(bot["scorecard_exempt"])
        self.assertIsNone(bot["loss_cap_usd"])
        self.assertIsNone(bot["duration_days"])
        # BTC/USD 4h trend rule chosen on BTC alone (docs/CHALLENGE_RULE_CHOICE.md).
        for key, value in {
            "ma_period": 100, "exit_ma": 100, "breakout": 55, "slope_lb": 5,
            "stop_mode": "atr", "stop_value": 3, "atr_period": 14,
        }.items():
            self.assertEqual(bot["rule_settings"][key], value)
        self.assertEqual(bot["equity_kill_pct"], 0.2)
        self.assertEqual(bot["strategy_id"], "trend-breakout")
        self.assertEqual(bot["challenge"], {
            "start_date": "2027-01-02", "end_date": "2027-02-01",
            "timezone": "Pacific/Auckland", "start_balance": 50.0,
            "target": 1000.0, "days": 30,
        })
        fm = fees.fee_model_for(bot["data_source"])
        self.assertEqual(fm["key"], "binance")
        self.assertAlmostEqual(fm["maker_fee"], 0.001)
        self.assertAlmostEqual(fm["taker_fee"], 0.001)
        self.assertAlmostEqual(runner._slip_rate(bot, "BTC/USD"), 0.00003)
        amount, note = ledger.risk_amount_for(50.0, bot["risk_mode"], bot["risk_value"])
        self.assertAlmostEqual(amount, 1.0)
        self.assertIn("$1.00", note)

    def test_existing_protected_median_test_is_saved_as_profile(self):
        import saved_profiles
        prof = saved_profiles.get_profile(
            "crypto-day-median", os.path.join(ROOT, "data", "saved_profiles.json"))
        self.assertIsNotNone(prof)
        med = prof["settings"]
        self.assertEqual(med["risk_mode"], "usd")
        self.assertEqual(med["risk_value"], 250.0)
        self.assertEqual(med["data_source"], "binance")
        self.assertEqual(med["profile"], "crypto-daytrade-median")

    def test_registry_roundtrip_keeps_challenge_block(self):
        bot = challenge_bot()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bots.json")
            saved = registry.save_registry({"version": 1, "bots": [bot]}, path)
            self.assertEqual(saved["bots"][0]["challenge"], bot["challenge"])
            back = registry.load_registry(path)["bots"][0]
            self.assertEqual(back["challenge"], bot["challenge"])


class ChallengeCardMathTests(unittest.TestCase):
    def test_start_numbers_zero_days_done_950_to_go_and_about_105pct_a_day(self):
        bot = challenge_bot()
        st = challenge.status(bot["challenge"], bot["wallet"], START)
        self.assertEqual(st["days_total"], 30)
        self.assertEqual(st["days_done"], 0)
        self.assertEqual(st["days_left"], 30)
        self.assertEqual(st["equity"], 50.0)
        self.assertEqual(st["target"], 1000.0)
        self.assertEqual(st["needed_usd"], 950.0)
        self.assertEqual(st["needed_pct"], 1900.0)
        self.assertAlmostEqual(st["per_day_pct"], 10.5014, places=3)
        self.assertAlmostEqual(st["per_day_pct"], ((1000.0 / 50.0) ** (1.0 / 30.0) - 1.0) * 100.0, places=3)
        self.assertFalse(st["down"])
        self.assertFalse(st["reached"])

    def test_snapshot_at_start_has_card_numbers_and_venue_fee(self):
        bot = challenge_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            snap = runner.bot_snapshot(bot, paths, START)
            self.assertEqual(snap["equity"], 50.0)
            self.assertEqual(snap["fee_model"], "0.10% maker / 0.10% taker")
            self.assertEqual(snap["fee_model_label"], "Binance spot Regular User")
            self.assertEqual(snap["entry_mode"], "taker")
            self.assertEqual(snap["slippage_mode"], "measured")
            self.assertIsNone(snap["loss_cap_usd"])
            self.assertIsNone(snap["duration_days"])
            self.assertTrue(snap["scorecard_exempt"])
            self.assertEqual(snap["settings"]["ma_period"], 100)
            self.assertEqual(snap["settings"]["exit_ma"], 100)
            self.assertEqual(snap["settings"]["breakout"], 55)
            self.assertEqual(snap["settings"]["slope_lb"], 5)
            self.assertEqual(snap["settings"]["stop_value"], 3)
            self.assertEqual(snap["settings"]["atr_period"], 14)
            ch = snap["challenge"]
            self.assertEqual(ch["bot_id"], BOT_ID)
            self.assertEqual(ch["bot_name"], "Challenge 50 to 1000")
            self.assertEqual(ch["days_done"], 0)
            self.assertEqual(ch["days_left"], 30)
            self.assertEqual(ch["needed_usd"], 950.0)
            self.assertEqual(ch["needed_pct"], 1900.0)
            self.assertAlmostEqual(ch["per_day_pct"], 10.5014, places=3)

    def test_after_five_simulated_days_card_math_updates(self):
        bot = challenge_bot()
        when = dt.datetime(2027, 1, 7, 12, 0, tzinfo=ZoneInfo("Pacific/Auckland"))
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            state = ledger.new_state("2027-01-01T23:00:00Z", 50.0)
            state["cash"] = 62.5
            runner.save_state(paths.bot_state(BOT_ID), state)
            snap = runner.bot_snapshot(bot, paths, when)
            ch = snap["challenge"]
            self.assertEqual(snap["equity"], 62.5)
            self.assertEqual(ch["days_done"], 5)
            self.assertEqual(ch["days_left"], 25)
            self.assertEqual(ch["needed_usd"], 937.5)
            self.assertAlmostEqual(ch["needed_pct"], 1500.0, places=3)
            self.assertAlmostEqual(ch["per_day_pct"], ((1000.0 / 62.5) ** (1.0 / 25.0) - 1.0) * 100.0, places=3)
            self.assertFalse(ch["down"])

    def test_when_down_the_card_data_says_so(self):
        bot = challenge_bot()
        when = dt.datetime(2027, 1, 5, 12, 0, tzinfo=ZoneInfo("Pacific/Auckland"))
        st = challenge.status(bot["challenge"], 45.0, when)
        self.assertEqual(st["days_done"], 3)
        self.assertEqual(st["days_left"], 27)
        self.assertTrue(st["down"])
        self.assertEqual(st["pnl"], -5.0)
        self.assertLess(st["pnl_pct"], 0)
        self.assertEqual(st["needed_usd"], 955.0)
        self.assertAlmostEqual(st["needed_pct"], 955.0 / 45.0 * 100.0, places=3)
        self.assertAlmostEqual(st["per_day_pct"], ((1000.0 / 45.0) ** (1.0 / 27.0) - 1.0) * 100.0, places=3)


class ChallengeRunTests(unittest.TestCase):
    def test_normal_tick_trades_challenge_bot_with_2_dollars_risked(self):
        bot = challenge_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            recs = runner.tick_bot(bot, paths, NOW_UTC, TS, {"binance": FakeBinance()})
            start = next(r for r in recs if r["action"] == "START")
            self.assertIn("Binance spot Regular User: 0.10% maker / 0.10% taker", start["reason"])
            self.assertIn("2% of equity $50.00 = $1.00", start["reason"])
            self.assertIn("no time limit, no loss cap", start["reason"])
            buy = next(r for r in recs if r["action"] == "BUY")
            self.assertIn("setting: 2% per trade", buy["reason"])
            self.assertIn("Binance spot Regular User", buy["reason"])
            self.assertFalse(any(r["action"] in ("STOP", "AUTO_PAUSE") for r in recs))
            with open(paths.bot_state(BOT_ID), encoding="utf-8") as fh:
                state = json.load(fh)
            self.assertIn("BTC/USD", state["positions"])
            self.assertAlmostEqual(state["positions"]["BTC/USD"]["risk_planned"], 1.0, places=2)
            self.assertFalse(state.get("stopped"))

    def test_challenge_is_not_silently_stopped_by_drawdown_or_auto_pause(self):
        bot = challenge_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            state = ledger.new_state("2027-01-01T23:00:00Z", 50.0)
            state["cash"] = 20.0
            state["peak_equity"] = 50.0
            state["max_drawdown_pct"] = 60.0
            rec = runner.Recorder(BOT_ID, NOW_UTC)
            self.assertFalse(runner._try_auto_pause(bot, state, NOW_UTC, TS, {}, rec, paths))
            self.assertFalse(state.get("stopped", False))
            profile = runner.get_profile(bot["profile"], bot["market"], bot["timeframe"],
                                         overrides=bot.get("rule_settings"))
            state["cash"] = 50.0
            state["peak_equity"] = 100.0
            state["max_drawdown_pct"] = 40.0
            rec2 = runner.Recorder(BOT_ID, NOW_UTC)
            entry = {"ok": True, "atr": 1.0, "reason": "test entry signal"}
            opened = runner._try_entry(state, bot, profile, "BTC/USD", 50.0, 123, runner.iso(NOW_UTC),
                                       entry, rec2, runner.iso(NOW_UTC), {"BTC/USD": 50.0}, False, TS)
            self.assertTrue(opened)
            self.assertIn("BTC/USD", state["positions"])
            self.assertFalse(any("kill switch" in r["reason"] for r in rec2.records))

    def test_restart_keeps_5x_2pct_and_sizes_new_trade_at_5x_2pct(self):
        bot = challenge_bot()
        bot["restart_token"] = "restart-check-1"
        # A stale level label must not silently drop the saved 5x / 2% settings.
        bot["aggressiveness"] = "balanced"
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            state = ledger.new_state("2027-01-01T23:00:00Z", 50.0)
            state["run_started_at"] = "2027-01-01T23:00:00Z"
            state["run_started_ts"] = TS - 3600
            state["config"] = {"leverage": 1, "leverage_max": 1, "risk_mode": "pct",
                               "risk_value": 0.01, "aggressiveness": "balanced"}
            runner.save_state(paths.bot_state(BOT_ID), state)
            recs = runner.tick_bot(bot, paths, NOW_UTC, TS, {"binance": FakeBinance()})
            start = next(r for r in recs if r["action"] == "START")
            self.assertIn("Leverage: 5x", start["reason"])
            self.assertIn("Risk per trade: 2% of equity", start["reason"])
            with open(paths.bot_state(BOT_ID), encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["config"]["leverage"], 5)
            self.assertEqual(saved["config"]["leverage_max"], 5)
            self.assertEqual(saved["config"]["risk_value"], 0.02)
            pos = saved["positions"]["BTC/USD"]
            self.assertEqual(pos["leverage_set"], 5)
            self.assertAlmostEqual(pos["risk_setting"], 0.02)
            self.assertAlmostEqual(pos["risk_pct_of_equity"], 2.0, places=2)
            self.assertAlmostEqual(pos["risk_planned"], 1.0, places=2)

    def test_quiet_last_rule_skips_only_last_candle_before_weekend(self):
        import datetime
        import rules
        bot = challenge_bot()
        self.assertTrue(bot["rule_settings"]["quiet_last"])
        profile = runner.get_profile(bot["profile"], bot["market"], bot["timeframe"],
                                     overrides=bot.get("rule_settings"))
        fri = int(datetime.datetime(2027, 1, 1, 20, 0, tzinfo=datetime.timezone.utc).timestamp())
        thu = int(datetime.datetime(2026, 12, 31, 20, 0, tzinfo=datetime.timezone.utc).timestamp())
        self.assertTrue(rules.last_before_quiet_stretch(fri, 14400))
        self.assertFalse(rules.last_before_quiet_stretch(thu, 14400))
        self.assertTrue(runner._quiet_last_blocked(bot, {"t": fri}, profile))
        self.assertFalse(runner._quiet_last_blocked(bot, {"t": thu}, profile))

    def test_dashboard_html_and_js_have_compact_challenge_card(self):
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        css = open(os.path.join(ROOT, "docs", "style.css"), encoding="utf-8").read()
        for token in ('id="challenge-card"', "app.js?v=36", "style.css?v=28"):
            self.assertIn(token, html)
        for token in ("function renderChallengeCard(", "renderChallengeCard(d);", "Needed per day from here",
                      "Still needed", "Days left", "Target", "Equity", "Down "):
            self.assertIn(token, js)
        for token in (".challenge-card", ".challenge-grid", ".challenge-card.down"):
            self.assertIn(token, css)


if __name__ == "__main__":
    unittest.main()
