"""Focused tests for the live EDGE HUNT challenge rule: session, break-even and kill floor."""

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
NOW = dt.datetime(2027, 1, 3, 10, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())


def challenge_bot():
    doc = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
    return next(b for b in doc["bots"] if b["id"] == BOT_ID)


def rising_1h(n=131, end_ts=None):
    end_ts = TS if end_ts is None else end_ts
    bars = []
    for i in range(n):
        c = 100.0 + i
        bars.append({"t": end_ts - 3600 * (n - i), "o": c - 0.5, "h": c + 0.5, "l": c - 0.7,
                     "c": c, "v": 1.0})
    return bars


class FakeSource:
    name = "binance"

    def __init__(self, bars=None, price_now=None):
        self.bars = bars if bars is not None else rising_1h()
        self.price_now = self.bars[-1]["c"] if price_now is None else price_now

    def price(self, symbol):
        return self.price_now

    def candles(self, symbol, interval_minutes=60):
        return list(self.bars)


class ChallengeRuleConfigTests(unittest.TestCase):
    def test_dashboard_js_shows_kill_floor_dead_state(self):
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        for token in ("b.kill_triggered", "DEAD (kill floor)", "b.kill_reason", "marked dead"):
            self.assertIn(token, js)

    def test_archive_page_and_fresh_live_state(self):
        live = json.load(open(os.path.join(ROOT, "data", "bots", "challenge-50-to-1000", "state.json"),
                              encoding="utf-8"))
        self.assertEqual(live["starting_balance"], 100.0)
        self.assertEqual(live["cash"], 100.0)
        self.assertEqual(live["trades"], [])
        self.assertEqual(live["positions"], {})
        arc = os.path.join(ROOT, "data", "archive", "challenge-50-to-1000-20270102")
        self.assertTrue(os.path.exists(os.path.join(arc, "state.json")))
        self.assertTrue(os.path.exists(os.path.join(arc, "log.jsonl")))
        self.assertTrue(os.path.exists(os.path.join(arc, "README.md")))
        page = os.path.join(ROOT, "docs", "archive", "challenge-50-to-1000-20270102.html")
        self.assertTrue(os.path.exists(page))
        html = open(page, encoding="utf-8").read()
        self.assertIn("2027-01-02T14:53:38Z", html)
        self.assertIn("-$0.93", html)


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

    def test_new_rule_enters_1h_in_session_and_sets_3atr_stop(self):
        bot = challenge_bot()
        src = FakeSource()
        paths = self._run(bot)
        recs = runner.tick_bot(bot, paths, NOW, TS, {"binance": src})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        self.assertEqual(saved["positions"], {})
        self.assertIn("BTC/USD", saved["pending_entry"])
        # Next closed 1h candle opens: the pending entry fills at its open.
        nxt = {"t": TS, "o": 230.0, "h": 231.5, "l": 229.8, "c": 231.0, "v": 1.0}
        src.bars = src.bars + [nxt]
        src.price_now = 231.0
        recs = recs + runner.tick_bot(bot, paths, NOW + dt.timedelta(hours=1), TS + 3600, {"binance": src})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        pos = saved["positions"]["BTC/USD"]
        self.assertEqual(pos["side"], "long")
        self.assertEqual(pos["exit_rule"]["timeframe"], "1h")
        self.assertEqual(pos["exit_rule"]["exit_ma"], 100)
        self.assertEqual(pos["exit_rule"]["session"], "europe_08_16")
        self.assertEqual(pos["exit_rule"]["break_even_after_r"], 1.0)
        self.assertEqual(pos["leverage_set"], 5)
        self.assertAlmostEqual(pos["risk_setting"], 0.05)
        self.assertAlmostEqual(pos["risk_pct_of_equity"], 5.0, places=1)
        self.assertAlmostEqual(pos["risk_planned"], 5.0, places=2)
        # Rising 1-point bars have TR 1.5, so ATR(14) = 1.5 and 3 x ATR = 4.5.
        self.assertAlmostEqual(pos["entry_price"] - pos["stop_price"], 4.5, places=3)
        start = next(r for r in recs if r["action"] == "START")
        self.assertIn("Timeframe: 1h", start["reason"])
        self.assertIn("Leverage: 5x", start["reason"])
        self.assertIn("Risk per trade: 5% of equity", start["reason"])
        self.assertIn("Session filter: europe_08_16", start["reason"])
        self.assertIn("Break-even after +1R", start["reason"])

    def test_long_break_even_after_1r_moves_stop_to_fee_cover(self):
        bot = challenge_bot()
        src = FakeSource()
        paths = self._run(bot)
        runner.tick_bot(bot, paths, NOW, TS, {"binance": src})
        nxt = {"t": TS, "o": 230.0, "h": 231.5, "l": 229.8, "c": 231.0, "v": 1.0}
        src.bars = src.bars + [nxt]
        src.price_now = 231.0
        runner.tick_bot(bot, paths, NOW + dt.timedelta(hours=1), TS + 3600, {"binance": src})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        pos = saved["positions"]["BTC/USD"]
        entry = pos["entry_price"]
        r_dist = abs(entry - pos["stop_price"])
        src.price_now = entry + r_dist + 0.05
        recs = runner.tick_bot(bot, paths, NOW + dt.timedelta(hours=1, minutes=5), TS + 3900,
                               {"binance": src})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        pos = saved["positions"]["BTC/USD"]
        self.assertTrue(pos.get("break_even_armed"))
        self.assertAlmostEqual(pos["stop_price"], entry * 1.002, places=6)
        self.assertTrue(any(r["action"] == "BREAK_EVEN" for r in recs))

    def test_short_break_even_after_1r_moves_stop_to_fee_cover(self):
        bot = challenge_bot()
        profile = runner.get_profile(bot["profile"], bot["market"], bot["timeframe"],
                                     overrides=bot.get("rule_settings"))
        pos = {"side": "short", "entry_price": 100.0, "stop_price": 110.0,
               "stop_distance": 10.0}
        rec = runner.Recorder(BOT_ID, NOW)
        self.assertTrue(runner._maybe_arm_break_even(pos, profile, 89.5, bot, "BTC/USD",
                                                     runner.iso(NOW), rec))
        self.assertTrue(pos["break_even_armed"])
        self.assertAlmostEqual(pos["stop_price"], 99.8, places=6)

    def test_exit_is_close_below_100_bar_average_on_1h(self):
        bot = challenge_bot()
        # Small test position so a drop to 150 does not hit the $40 kill floor first.
        state = ledger.new_state("2027-01-02T15:05:00Z", 100.0)
        pos, msg = ledger.open_position(
            state, "BTC/USD", 230.0, "2027-01-03T09:00:00Z", TS - 3600, "test entry",
            fee_rate=0.001, stop=50.0, side="long", leverage=5, fee_mode="taker", ts=TS - 3600,
            risk_mode="usd", risk_value=0.5, leverage_max=5, exit_fee_rate=0.001,
            exit_slippage=0.00003)
        self.assertIsNotNone(pos, msg)
        pos["exit_rule"] = {"timeframe": "1h", "candle_minutes": 60, "exit_ma": 100,
                            "ma_period": 100, "breakout": 55, "slope_lb": 5,
                            "strategy": "trend", "session": "europe_08_16",
                            "break_even_after_r": 1.0, "label": "trend 1h"}
        bars = rising_1h()
        last_t = bars[-1]["t"] + 3600
        bars.append({"t": last_t, "o": 230.0, "h": 230.2, "l": 149.0, "c": 150.0, "v": 1.0})
        src2 = FakeSource(bars=bars, price_now=150.0)
        paths = self._run(bot, state)
        runner.tick_bot(bot, paths, NOW + dt.timedelta(hours=1), TS + 3600, {"binance": src2})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        # The close below the average queues a next-open exit; the position stays open.
        self.assertIn("BTC/USD", saved["positions"])
        self.assertIn("BTC/USD", saved["pending_exit"])
        self.assertEqual(saved["trades"], [])
        # Next closed 1h candle opens: the rule-based exit fills at that open.
        exit_bar = {"t": last_t + 3600, "o": 150.0, "h": 151.0, "l": 149.5, "c": 150.5, "v": 1.0}
        src2.bars = bars + [exit_bar]
        src2.price_now = 150.5
        runner.tick_bot(bot, paths, NOW + dt.timedelta(hours=2), TS + 7200, {"binance": src2})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        self.assertNotIn("BTC/USD", saved["positions"])
        trade = next(t for t in reversed(saved["trades"]) if t["pair"] == "BTC/USD")
        self.assertEqual(trade["exit_kind"], "trend_break")
        self.assertEqual(trade["exit_fill_rule"], "next_open")
        self.assertIn("100-bar average", trade["exit_reason"])

    def test_kill_floor_at_40_stops_and_marks_dead_then_stays_stopped(self):
        bot = challenge_bot()
        state = ledger.new_state("2027-01-02T15:05:00Z", 100.0)
        state["cash"] = 40.0
        state["run_started_at"] = "2027-01-02T15:05:00Z"
        state["run_started_ts"] = TS - 3600
        state["run_start_equity"] = 100.0
        src = FakeSource()
        paths = self._run(bot, state)
        recs = runner.tick_bot(bot, paths, NOW, TS, {"binance": src})
        saved = json.load(open(paths.bot_state(BOT_ID), encoding="utf-8"))
        self.assertTrue(saved["kill_triggered"])
        self.assertTrue(saved["dead"])
        self.assertTrue(saved["stopped"])
        self.assertEqual(saved["stop_kind"], "kill_floor")
        self.assertIn("KILL RULE", saved["kill_reason"])
        self.assertIn("$40.00", saved["kill_reason"])
        self.assertIn("marked dead", saved["kill_reason"])
        self.assertEqual(saved["positions"], {})
        self.assertFalse(any(r["action"] in ("BUY", "SHORT") for r in recs))
        snap = runner.bot_snapshot(bot, paths, NOW)
        self.assertTrue(snap["kill_triggered"])
        self.assertTrue(snap["dead"])
        self.assertTrue(snap["challenge"]["dead"])
        self.assertEqual(snap["kill_floor"], 40.0)
        self.assertEqual(snap["kill_start_equity"], 100.0)
        self.assertEqual(snap["challenge"]["distance_to_floor_usd"], 0.0)
        # A following tick stays stopped and opens no trade.
        recs2 = runner.tick_bot(bot, paths, NOW + dt.timedelta(minutes=5), TS + 300, {"binance": src})
        self.assertTrue(any(r["action"] == "STOPPED" for r in recs2))
        self.assertFalse(any(r["action"] in ("BUY", "SHORT") for r in recs2))
        # At $40.01 the kill floor is not triggered yet (threshold is $40.00 or less).
        state2 = ledger.new_state("2027-01-02T15:05:00Z", 100.0)
        state2["cash"] = 40.01
        killed, reason, floor, start, pct = runner._kill_info(bot, state2)
        self.assertFalse(killed)
        self.assertAlmostEqual(floor, 40.0)
        self.assertAlmostEqual(start, 100.0)
        self.assertAlmostEqual(pct, 0.6)


if __name__ == "__main__":
    unittest.main()
