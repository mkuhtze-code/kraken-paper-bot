"""Tests for the restarted paper-only $100 to $1,000 challenge bot and card.

The old $50 run is archived; these tests cover the new EDGE HUNT rule config,
card numbers, session entries, sizing and the fresh start. Field-by-field
match with the tested EDGE HUNT setting, reset and kill floor live in
tests/test_challenge_restart.py.
"""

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
NOW_UTC = dt.datetime(2027, 1, 3, 10, 0, tzinfo=dt.timezone.utc)
TS = int(NOW_UTC.timestamp())
START = NOW_UTC.astimezone(ZoneInfo("Pacific/Auckland"))


def save_registry(paths, bot):
    os.makedirs(os.path.dirname(paths.registry), exist_ok=True)
    registry.save_registry({"version": 1, "bots": [bot]}, paths.registry)


def challenge_bot():
    doc = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
    return next(b for b in doc["bots"] if b["id"] == BOT_ID)


def trend_candles(n=131, step=1.0, end_ts=None):
    """Closed 1h candles rising one point per bar; last bar closes at end_ts."""
    end_ts = TS if end_ts is None else end_ts
    bars = []
    for i in range(n):
        c = 100.0 + i * step
        bars.append({"t": end_ts - 3600 * (n - i), "o": c - 0.5, "h": c + 0.5, "l": c - 0.7,
                     "c": c, "v": 1.0})
    return bars


def next_hour_bar(prev, close=None):
    """One more closed 1h candle after `prev`. Next-open entries fill at its open."""
    o = prev["c"]
    c = o + 1.0 if close is None else close
    return {"t": prev["t"] + 3600, "o": o, "h": max(o, c) + 0.5, "l": min(o, c) - 0.7,
            "c": c, "v": 1.0}


class FakeBinance:
    name = "binance"

    def __init__(self, bars=None, price_now=None):
        self.price_now = 230.0 if price_now is None else price_now
        self.bars = trend_candles() if bars is None else list(bars)

    def price(self, symbol):
        return self.price_now

    def candles(self, symbol, interval_minutes=60):
        return list(self.bars)


class ChallengeConfigTests(unittest.TestCase):
    def test_challenge_bot_loads_with_100_wallet_5pct_risk_and_1h_session_rule(self):
        bot = challenge_bot()
        self.assertEqual(bot["name"], "Challenge 100 to 1000")
        self.assertEqual(bot["market"], "crypto")
        self.assertEqual(bot["symbols"], ["BTC/USD", "ETH/USD", "XRP/USD", "SOL/USD"])
        self.assertEqual(bot["data_source"], "binance")
        self.assertEqual(bot["timeframe"], "1h")
        self.assertEqual(bot["strategy"], "trend")
        self.assertEqual(bot["strategy_id"], "trend-breakout")
        self.assertEqual(bot["profile"], "crypto-session-1h")
        self.assertEqual(bot["wallet"], 100.0)
        self.assertEqual(bot["risk_mode"], "pct")
        self.assertEqual(bot["risk_value"], 0.05)
        self.assertEqual(bot["leverage"], 5)
        self.assertEqual(bot["leverage_max"], 5)
        self.assertFalse(bot["maker_entry"])
        self.assertEqual(bot["slippage_mode"], "measured")
        self.assertTrue(bot["enabled"])
        self.assertTrue(bot["scorecard_exempt"])
        self.assertTrue(bot["allow_shorts"])
        self.assertIsNone(bot["loss_cap_usd"])
        self.assertIsNone(bot["duration_days"])
        # New rule: EDGE HUNT pass session_filtered_1h_entry / europe_08_16.
        for key, value in {
            "ma_period": 100, "exit_ma": 100, "breakout": 55, "slope_lb": 5,
            "stop_mode": "atr", "stop_value": 3, "atr_period": 14,
            "entry_type": "breakout", "session": "europe_08_16", "break_even_after_r": 1.0,
        }.items():
            self.assertEqual(bot["rule_settings"][key], value)
        self.assertNotIn("quiet_last", bot["rule_settings"])
        self.assertEqual(bot["equity_kill_pct"], 0.6)
        self.assertEqual(bot["challenge"], {
            "start_date": "2027-01-03", "end_date": "2027-02-02",
            "timezone": "Pacific/Auckland", "start_balance": 100.0,
            "target": 1000.0, "days": 30,
        })
        fm = fees.fee_model_for(bot["data_source"])
        self.assertEqual(fm["key"], "binance")
        self.assertAlmostEqual(fm["maker_fee"], 0.001)
        self.assertAlmostEqual(fm["taker_fee"], 0.001)
        self.assertAlmostEqual(runner._slip_rate(bot, "BTC/USD"), 0.00003)
        amount, note = ledger.risk_amount_for(100.0, bot["risk_mode"], bot["risk_value"])
        self.assertAlmostEqual(amount, 5.0)
        self.assertIn("$5.00", note)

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
            self.assertEqual(back["rule_settings"]["session"], "europe_08_16")
            self.assertEqual(back["rule_settings"]["break_even_after_r"], 1.0)


class ChallengeCardMathTests(unittest.TestCase):
    def test_start_numbers_zero_days_done_900_to_go(self):
        bot = challenge_bot()
        st = challenge.status(bot["challenge"], bot["wallet"], START)
        self.assertEqual(st["days_total"], 30)
        self.assertEqual(st["days_done"], 0)
        self.assertEqual(st["days_left"], 30)
        self.assertEqual(st["end_date"], "2027-02-02")
        self.assertEqual(st["equity"], 100.0)
        self.assertEqual(st["target"], 1000.0)
        self.assertEqual(st["needed_usd"], 900.0)
        self.assertEqual(st["needed_pct"], 900.0)
        self.assertAlmostEqual(st["per_day_pct"], ((1000.0 / 100.0) ** (1.0 / 30.0) - 1.0) * 100.0, places=3)
        self.assertFalse(st["down"])
        self.assertFalse(st["reached"])

    def test_snapshot_at_start_has_card_numbers_and_old_run_link(self):
        bot = challenge_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            snap = runner.bot_snapshot(bot, paths, START)
            self.assertEqual(snap["equity"], 100.0)
            self.assertEqual(snap["fee_model"], "0.10% maker / 0.10% taker")
            self.assertEqual(snap["fee_model_label"], "Binance spot Regular User")
            self.assertEqual(snap["entry_mode"], "taker")
            self.assertEqual(snap["slippage_mode"], "measured")
            self.assertIsNone(snap["loss_cap_usd"])
            self.assertIsNone(snap["duration_days"])
            self.assertTrue(snap["scorecard_exempt"])
            self.assertEqual(snap["symbols"], ["BTC/USD", "ETH/USD", "XRP/USD", "SOL/USD"])
            self.assertEqual(snap["settings"]["ma_period"], 100)
            self.assertEqual(snap["settings"]["exit_ma"], 100)
            self.assertEqual(snap["settings"]["breakout"], 55)
            self.assertEqual(snap["settings"]["slope_lb"], 5)
            self.assertEqual(snap["settings"]["stop_value"], 3)
            self.assertEqual(snap["settings"]["atr_period"], 14)
            self.assertEqual(snap["settings"]["session"], "europe_08_16")
            self.assertEqual(snap["settings"]["break_even_after_r"], 1.0)
            self.assertEqual(snap["scorecard"]["trades"], 0)
            self.assertEqual(snap["scorecard"]["return_pct"], 0.0)
            ch = snap["challenge"]
            self.assertEqual(ch["bot_id"], BOT_ID)
            self.assertEqual(ch["bot_name"], "Challenge 100 to 1000")
            self.assertEqual(ch["days_done"], 0)
            self.assertEqual(ch["days_left"], 30)
            self.assertEqual(ch["equity"], 100.0)
            self.assertEqual(ch["needed_usd"], 900.0)
            self.assertEqual(ch["needed_pct"], 900.0)
            self.assertIn("Europe session", ch["rule_line"])
            self.assertIn("break-even", ch["rule_line"])
            self.assertEqual(ch["floor"], 40.0)
            self.assertEqual(ch["distance_to_floor_usd"], 60.0)
            self.assertEqual(ch["distance_to_floor_pct"], 60.0)
            self.assertEqual(ch["trades"], 0)
            self.assertIsNone(ch["win_rate_pct"])
            self.assertFalse(ch["dead"])
            self.assertEqual(ch["old_run"]["href"], "archive/challenge-50-to-1000-20270102.html")
            self.assertEqual(ch["old_run"]["owner_closed_long"], {
                "exit_time": "2027-01-02T14:53:38Z", "pnl": -0.93})

    def test_after_five_simulated_days_card_math_updates(self):
        bot = challenge_bot()
        when = dt.datetime(2027, 1, 8, 10, 0, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            state = ledger.new_state("2027-01-02T15:05:00Z", 100.0)
            state["cash"] = 125.0
            runner.save_state(paths.bot_state(BOT_ID), state)
            snap = runner.bot_snapshot(bot, paths, when)
            ch = snap["challenge"]
            self.assertEqual(snap["equity"], 125.0)
            self.assertEqual(ch["days_done"], 5)
            self.assertEqual(ch["days_left"], 25)
            self.assertEqual(ch["needed_usd"], 875.0)
            self.assertAlmostEqual(ch["needed_pct"], 700.0, places=3)
            self.assertAlmostEqual(ch["per_day_pct"], ((1000.0 / 125.0) ** (1.0 / 25.0) - 1.0) * 100.0, places=3)
            self.assertFalse(ch["down"])
            self.assertEqual(ch["distance_to_floor_usd"], 85.0)

    def test_when_down_the_card_data_says_so(self):
        bot = challenge_bot()
        when = dt.datetime(2027, 1, 6, 10, 0, tzinfo=dt.timezone.utc)
        st = challenge.status(bot["challenge"], 90.0, when)
        self.assertEqual(st["days_done"], 3)
        self.assertEqual(st["days_left"], 27)
        self.assertTrue(st["down"])
        self.assertEqual(st["pnl"], -10.0)
        self.assertLess(st["pnl_pct"], 0)
        self.assertEqual(st["needed_usd"], 910.0)
        self.assertAlmostEqual(st["needed_pct"], 910.0 / 90.0 * 100.0, places=3)
        self.assertAlmostEqual(st["per_day_pct"], ((1000.0 / 90.0) ** (1.0 / 27.0) - 1.0) * 100.0, places=3)


class ChallengeRunTests(unittest.TestCase):
    def test_normal_tick_trades_challenge_bot_with_5_dollars_risked_in_session(self):
        bot = challenge_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            bars = FakeBinance().bars
            recs = runner.tick_bot(bot, paths, NOW_UTC, TS, {"binance": FakeBinance()})
            start = next(r for r in recs if r["action"] == "START")
            self.assertIn("Binance spot Regular User: 0.10% maker / 0.10% taker", start["reason"])
            self.assertIn("5% of equity $100.00 = $5.00", start["reason"])
            self.assertIn("Timeframe: 1h", start["reason"])
            self.assertIn("Session filter: europe_08_16", start["reason"])
            self.assertIn("Break-even after +1R", start["reason"])
            signals = [r for r in recs if r["action"] == "SIGNAL"]
            self.assertEqual({r["pair"] for r in signals}, set(bot["symbols"]))
            # Signal candles only queue next-open pending entries.
            with open(paths.bot_state(BOT_ID), encoding="utf-8") as fh:
                pending_state = json.load(fh)
            self.assertEqual(pending_state["positions"], {})
            self.assertIn("BTC/USD", pending_state["pending_entry"])
            self.assertFalse(any(r["action"] == "BUY" for r in recs))
            # Next closed 1h candle opens: entries fill at its open.
            bars2 = list(bars) + [next_hour_bar(bars[-1], close=bars[-1]["c"] + 1.0)]
            recs2 = runner.tick_bot(bot, paths, NOW_UTC + dt.timedelta(hours=1), TS + 3600,
                                    {"binance": FakeBinance(bars=bars2, price_now=bars2[-1]["c"])})
            recs = recs + recs2
            buy = next(r for r in recs if r["action"] == "BUY")
            self.assertIn("setting: 5% per trade", buy["reason"])
            self.assertIn("Binance spot Regular User", buy["reason"])
            self.assertFalse(any(r["action"] in ("STOP", "AUTO_PAUSE") for r in recs))
            with open(paths.bot_state(BOT_ID), encoding="utf-8") as fh:
                state = json.load(fh)
            self.assertIn("BTC/USD", state["positions"])
            pos = state["positions"]["BTC/USD"]
            self.assertAlmostEqual(pos["risk_planned"], 5.0, places=2)
            self.assertEqual(pos["leverage_set"], 5)
            self.assertAlmostEqual(pos["risk_setting"], 0.05)
            self.assertEqual(pos["exit_rule"]["timeframe"], "1h")
            self.assertEqual(pos["exit_rule"]["session"], "europe_08_16")
            self.assertEqual(pos["exit_rule"]["break_even_after_r"], 1.0)
            self.assertFalse(state.get("stopped"))

    def test_challenge_is_not_silently_stopped_by_drawdown_or_auto_pause(self):
        bot = challenge_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            state = ledger.new_state("2027-01-02T15:05:00Z", 100.0)
            state["cash"] = 50.0
            state["peak_equity"] = 100.0
            state["max_drawdown_pct"] = 60.0
            rec = runner.Recorder(BOT_ID, NOW_UTC)
            self.assertFalse(runner._try_auto_pause(bot, state, NOW_UTC, TS, {}, rec, paths))
            self.assertFalse(state.get("stopped", False))
            profile = runner.get_profile(bot["profile"], bot["market"], bot["timeframe"],
                                         overrides=bot.get("rule_settings"))
            state["cash"] = 100.0
            state["peak_equity"] = 200.0
            state["max_drawdown_pct"] = 40.0
            rec2 = runner.Recorder(BOT_ID, NOW_UTC)
            entry = {"ok": True, "atr": 1.0, "reason": "test entry signal"}
            opened = runner._try_entry(state, bot, profile, "BTC/USD", 50.0, 123, runner.iso(NOW_UTC),
                                       entry, rec2, runner.iso(NOW_UTC), {"BTC/USD": 50.0}, False, TS)
            # The signal queues a next-open order; it does not fill on this candle.
            self.assertFalse(opened)
            self.assertIn("BTC/USD", state["pending_entry"])
            self.assertNotIn("BTC/USD", state["positions"])
            self.assertFalse(any("kill switch" in r["reason"] for r in rec2.records))

    def test_restart_keeps_5x_5pct_and_sizes_new_trade_at_5x_5pct(self):
        bot = challenge_bot()
        bot["restart_token"] = "restart-check-1"
        # A stale level label must not silently drop the saved 5x / 5% settings.
        bot["aggressiveness"] = "balanced"
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            state = ledger.new_state("2027-01-02T15:05:00Z", 100.0)
            state["run_started_at"] = "2027-01-02T15:05:00Z"
            state["run_started_ts"] = TS - 3600
            state["config"] = {"leverage": 1, "leverage_max": 1, "risk_mode": "pct",
                               "risk_value": 0.01, "aggressiveness": "balanced"}
            runner.save_state(paths.bot_state(BOT_ID), state)
            recs = runner.tick_bot(bot, paths, NOW_UTC, TS, {"binance": FakeBinance()})
            start = next(r for r in recs if r["action"] == "START")
            self.assertIn("Leverage: 5x", start["reason"])
            self.assertIn("Risk per trade: 5% of equity", start["reason"])
            bars = FakeBinance().bars
            bars2 = list(bars) + [next_hour_bar(bars[-1], close=bars[-1]["c"] + 1.0)]
            runner.tick_bot(bot, paths, NOW_UTC + dt.timedelta(hours=1), TS + 3600,
                            {"binance": FakeBinance(bars=bars2, price_now=bars2[-1]["c"])})
            with open(paths.bot_state(BOT_ID), encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["config"]["leverage"], 5)
            self.assertEqual(saved["config"]["leverage_max"], 5)
            self.assertEqual(saved["config"]["risk_value"], 0.05)
            pos = saved["positions"]["BTC/USD"]
            self.assertEqual(pos["leverage_set"], 5)
            self.assertAlmostEqual(pos["risk_setting"], 0.05)
            self.assertAlmostEqual(pos["risk_pct_of_equity"], 5.0, places=1)
            self.assertAlmostEqual(pos["risk_planned"], 5.0, places=2)

    def test_outside_europe_session_skips_new_entry(self):
        bot = challenge_bot()
        # Last closed 1h candle closes at 17:00 UTC, outside 08:00-16:00.
        close_ts = int(dt.datetime(2027, 1, 3, 17, 0, tzinfo=dt.timezone.utc).timestamp())
        bars = trend_candles(end_ts=close_ts)
        now = dt.datetime(2027, 1, 3, 17, 5, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            recs = runner.tick_bot(bot, paths, now, int(now.timestamp()),
                                   {"binance": FakeBinance(bars=bars)})
            self.assertTrue(any(r["action"] == "SKIP" and "outside the europe_08_16 session" in r["reason"]
                                for r in recs))
            self.assertFalse(any(r["action"] in ("BUY", "SHORT") for r in recs))
            with open(paths.bot_state(BOT_ID), encoding="utf-8") as fh:
                state = json.load(fh)
            self.assertEqual(state["positions"], {})
            self.assertFalse(state["market"]["BTC/USD"]["in_session"])

    def test_inside_europe_session_allows_entry(self):
        bot = challenge_bot()
        # Last closed 1h candle closes at 09:00 UTC, inside 08:00-16:00.
        close_ts = int(dt.datetime(2027, 1, 3, 9, 0, tzinfo=dt.timezone.utc).timestamp())
        bars = trend_candles(end_ts=close_ts)
        now = dt.datetime(2027, 1, 3, 9, 5, tzinfo=dt.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            save_registry(paths, bot)
            recs = runner.tick_bot(bot, paths, now, int(now.timestamp()),
                                   {"binance": FakeBinance(bars=bars)})
            self.assertTrue(any(r["action"] == "NEXT_OPEN" for r in recs))
            self.assertFalse(any(r["action"] == "BUY" for r in recs))
            bars2 = list(bars) + [next_hour_bar(bars[-1], close=bars[-1]["c"] + 1.0)]
            later = now + dt.timedelta(hours=1)
            recs2 = runner.tick_bot(bot, paths, later, int(later.timestamp()),
                                    {"binance": FakeBinance(bars=bars2, price_now=bars2[-1]["c"])})
            self.assertTrue(any(r["action"] == "BUY" for r in recs2))
            with open(paths.bot_state(BOT_ID), encoding="utf-8") as fh:
                state = json.load(fh)
            self.assertTrue(state["market"]["BTC/USD"]["in_session"])

    def test_dashboard_html_and_js_have_compact_challenge_card(self):
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        css = open(os.path.join(ROOT, "docs", "style.css"), encoding="utf-8").read()
        for token in ('id="challenge-card"', "app.js?v=41", "style.css?v=31"):
            self.assertIn(token, html)
        for token in ("function renderChallengeCard(", "renderChallengeCard(d);",
                      "Days left", "Target", "Equity", "Down ",
                      "Trades", "Win rate", "Distance to ", " floor", "challenge-old", "ARCHIVED",
                      "Old run", "DEAD", "No closed trades yet"):
            self.assertIn(token, js)
        for token in (".challenge-card", ".challenge-grid", ".challenge-card.down",
                      ".challenge-rule", ".challenge-old", ".old-badge"):
            self.assertIn(token, css)


if __name__ == "__main__":
    unittest.main()
