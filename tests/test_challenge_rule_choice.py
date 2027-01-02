"""Focused tests for the BTC/USD 4h challenge rule, size, stop, exit and kill rule."""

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

BOT_ID = "challenge-50-to-1000"
NOW = dt.datetime(2027, 1, 2, 12, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())


def challenge_bot():
    doc = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
    return next(b for b in doc["bots"] if b["id"] == BOT_ID)


def rising_4h(n=131, start_ts=1798000000):
    bars = []
    for i in range(n):
        c = 100.0 + i
        bars.append({"t": start_ts + i * 14400, "o": c - 0.5, "h": c + 0.5, "l": c - 0.7,
                     "c": c, "v": 1.0})
    return bars


class FakeSource:
    name = "binance"

    def __init__(self, bars_4h=None, bars_15m=None):
        self.bars_4h = bars_4h if bars_4h is not None else rising_4h()
        self.bars_15m = bars_15m
        self.price_now = self.bars_4h[-1]["c"]

    def price(self, symbol):
        return self.price_now

    def candles(self, symbol, interval_minutes=240):
        if int(interval_minutes) == 15 and self.bars_15m is not None:
            return list(self.bars_15m)
        return list(self.bars_4h)


class ChallengeRuleConfigTests(unittest.TestCase):
    def test_bot_is_switched_to_btc_4h_trend_and_keeps_challenge_terms(self):
        bot = challenge_bot()
        self.assertEqual(bot["id"], BOT_ID)
        self.assertEqual(bot["timeframe"], "4h")
        self.assertEqual(bot["strategy"], "trend")
        self.assertEqual(bot["strategy_id"], "trend-breakout")
        self.assertEqual(bot["wallet"], 50.0)
        self.assertEqual(bot["leverage"], 5)
        self.assertEqual(bot["leverage_max"], 5)
        self.assertEqual(bot["risk_mode"], "pct")
        self.assertEqual(bot["risk_value"], 0.02)
        self.assertTrue(bot["allow_shorts"])
        self.assertEqual(bot["challenge"], {
            "start_date": "2027-01-02", "end_date": "2027-02-01",
            "timezone": "Pacific/Auckland", "start_balance": 50.0,
            "target": 1000.0, "days": 30,
        })
        self.assertEqual(bot["equity_kill_pct"], 0.2)
        for key, value in {
            "ma_period": 100, "exit_ma": 100, "breakout": 55, "slope_lb": 5,
            "stop_mode": "atr", "stop_value": 3, "atr_period": 14,
        }.items():
            self.assertEqual(bot["rule_settings"][key], value)

    def test_dashboard_js_shows_kill_rule_reason(self):
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        for token in ("b.kill_triggered", "KILL RULE", "b.kill_reason", "No new entries"):
            self.assertIn(token, js)

    def test_open_position_keeps_its_old_exit_rule_in_state(self):
        state = json.load(open(os.path.join(
            ROOT, "data", "bots", BOT_ID, "state.json"), encoding="utf-8"))
        self.assertEqual(state["config"]["timeframe"], "4h")
        self.assertEqual(state["config"]["leverage"], 5)
        self.assertEqual(state["config"]["risk_value"], 0.02)
        pos = state["positions"].get("BTC/USD")
        if pos:
            self.assertEqual(pos["exit_rule"]["timeframe"], "15m")
            self.assertEqual(pos["exit_rule"]["exit_ma"], 10)


class ChallengeRuleRunnerTests(unittest.TestCase):
    def _run(self, bot, state=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        paths = runner.Paths(tmp.name)
        os.makedirs(os.path.dirname(paths.registry), exist_ok=True)
        registry.save_registry({"version": 1, "bots": [bot]}, paths.registry)
        if state is not None:
            runner.save_state(paths.bot_state(BOT_ID), state)
        return paths

    def test_new_rule_enters_4h_sizes_5x_2pct_and_sets_3atr_stop(self):
        bot = challenge_bot()
        src = FakeSource()
        paths = self._run(bot)
        recs = runner.tick_bot(bot, paths, NOW, TS, {"binance": src})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        pos = saved["positions"]["BTC/USD"]
        self.assertEqual(pos["side"], "long")
        self.assertEqual(pos["exit_rule"]["timeframe"], "4h")
        self.assertEqual(pos["exit_rule"]["exit_ma"], 100)
        self.assertEqual(pos["leverage_set"], 5)
        self.assertAlmostEqual(pos["risk_setting"], 0.02)
        self.assertAlmostEqual(pos["risk_pct_of_equity"], 2.0, places=2)
        self.assertAlmostEqual(pos["risk_planned"], 1.0, places=2)
        # Rising 1-point bars have TR 1.5, so ATR(14) = 1.5 and 3 x ATR = 4.5.
        self.assertAlmostEqual(pos["entry_price"] - pos["stop_price"], 4.5, places=4)
        start = next(r for r in recs if r["action"] == "START")
        self.assertIn("Timeframe: 4h", start["reason"])
        self.assertIn("Leverage: 5x", start["reason"])
        self.assertIn("Risk per trade: 2% of equity", start["reason"])

    def test_exit_is_close_below_100_bar_average_on_4h(self):
        bot = challenge_bot()
        src = FakeSource()
        paths = self._run(bot)
        runner.tick_bot(bot, paths, NOW, TS, {"binance": src})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        pos = saved["positions"]["BTC/USD"]
        # Keep the stop far away so the trend exit is tested, not the stop.
        pos["stop_price"] = 50.0
        pos["liquidation_price"] = None
        runner.save_state(paths.bot_state(BOT_ID), saved)
        bars = rising_4h()
        # A new 4h candle closes below the 100-bar average but above the stop.
        last_t = bars[-1]["t"] + 14400
        bars.append({"t": last_t, "o": 230.0, "h": 230.2, "l": 149.0, "c": 150.0, "v": 1.0})
        src2 = FakeSource(bars_4h=bars)
        src2.price_now = 150.0
        runner.tick_bot(bot, paths, NOW + dt.timedelta(hours=4), TS + 14400, {"binance": src2})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        self.assertNotIn("BTC/USD", saved["positions"])
        trade = saved["trades"][-1]
        self.assertEqual(trade["exit_kind"], "trend_break")
        self.assertIn("100-bar average", trade["exit_reason"])

    def test_open_15m_position_closes_under_old_rule_before_new_entry(self):
        bot = challenge_bot()
        state = ledger.new_state("2027-01-02T00:00:00Z", 50.0)
        pos, msg = ledger.open_position(
            state, "BTC/USD", 200.0, "2027-01-02T01:00:00Z", TS - 7200, "old 15m signal",
            fee_rate=0.001, stop=50.0, side="long", leverage=5, fee_mode="taker", ts=TS - 7200,
            risk_mode="pct", risk_value=0.02, leverage_max=5, exit_fee_rate=0.001,
            exit_slippage=0.00003)
        self.assertIsNotNone(pos, msg)
        pos["exit_rule"] = {"timeframe": "15m", "candle_minutes": 15, "exit_ma": 10,
                            "strategy": "trend", "label": "old 15m rule"}
        # 15m bars fall below their 10-bar average; 4h bars are flat (no new signal).
        bars_15 = []
        for i in range(20):
            c = 190.0 - i * 0.5
            bars_15.append({"t": TS - 900 * (20 - i), "o": c + 0.2, "h": c + 0.4,
                            "l": c - 0.4, "c": c, "v": 1.0})
        bars_4h = []
        for i in range(120):
            c = 190.0 - i * 0.05
            bars_4h.append({"t": TS - 14400 * (120 - i), "o": c + 0.2, "h": c + 0.3,
                            "l": c - 0.3, "c": c, "v": 1.0})
        src = FakeSource(bars_4h=bars_4h, bars_15m=bars_15)
        src.price_now = bars_15[-1]["c"]
        paths = self._run(bot, state)
        recs = runner.tick_bot(bot, paths, NOW, TS, {"binance": src})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        self.assertNotIn("BTC/USD", saved["positions"])
        trade = saved["trades"][-1]
        self.assertEqual(trade["exit_kind"], "trend_break")
        self.assertIn("10-bar average", trade["exit_reason"])
        # No new 4h entry happened in the same tick because the 4h rule has no signal.
        actions = [r["action"] for r in recs]
        self.assertNotIn("BUY", actions)

    def test_kill_rule_stops_new_entries_at_20pct_below_start_and_shows_why(self):
        bot = challenge_bot()
        state = ledger.new_state("2027-01-02T00:00:00Z", 50.0)
        state["cash"] = 39.0
        state["run_started_at"] = "2027-01-02T00:00:00Z"
        state["run_started_ts"] = TS - 3600
        state["run_start_equity"] = 50.0
        src = FakeSource()
        paths = self._run(bot, state)
        recs = runner.tick_bot(bot, paths, NOW, TS, {"binance": src})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        self.assertTrue(saved["kill_triggered"])
        self.assertIn("KILL RULE", saved["kill_reason"])
        self.assertIn("$40.00", saved["kill_reason"])
        self.assertEqual(saved["positions"], {})
        skips = [r for r in recs if r["action"] == "SKIP" and "KILL RULE" in r["reason"]]
        self.assertTrue(skips)
        snap = runner.bot_snapshot(bot, paths, NOW)
        self.assertTrue(snap["kill_triggered"])
        self.assertIn("KILL RULE", snap["kill_reason"])
        self.assertEqual(snap["kill_floor"], 40.0)
        self.assertEqual(snap["kill_start_equity"], 50.0)
        # At $40.01 the kill rule is not triggered yet (threshold is $40.00 or less).
        state2 = ledger.new_state("2027-01-02T00:00:00Z", 50.0)
        state2["cash"] = 40.01
        killed, reason, floor, start, pct = runner._kill_info(bot, state2)
        self.assertFalse(killed)
        self.assertAlmostEqual(floor, 40.0)
        self.assertAlmostEqual(start, 50.0)
        self.assertAlmostEqual(pct, 0.2)


if __name__ == "__main__":
    unittest.main()
