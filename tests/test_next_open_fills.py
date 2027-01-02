"""Next-open fill rule for live paper bots: pending orders, parity, late fills.

PAPER ONLY. These tests cover the rule that a signal on a closed candle is a
pending order filled at the first open after the signal candle, never on the
signal candle itself, for entries and rule-based exits.
"""

import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bt_engine  # noqa: E402
import ledger  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402
import scorecard  # noqa: E402
import tests.test_runner as tr  # noqa: E402
import tests.test_volume_breakout as tv  # noqa: E402

NOW = tr.NOW
OFFLINE = tr.OfflineNews()


class NextOpenFillTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-next-open-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = __import__("unittest.mock", fromlist=["patch"]).patch.dict(os.environ, {}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop("AI_API_KEY", None)

    def run_bots(self, paths, sources, now=NOW):
        return runner.run_once(sources=sources, paths=paths, now=now, news_opener=OFFLINE)

    def test_no_self_candle_fill_no_double_fill_and_next_open_price(self):
        paths = tr.make_paths(self.tmp, [tr.bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken",
                                                "crypto-btceth-v2")])
        k = tr.FakeKraken()
        k.prices = {"BTC/USD": 230.0}
        bars = tr.uptrend4h()
        k.candles_by = {"BTC/USD": bars}
        self.run_bots(paths, {"kraken": k})
        s = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertEqual(s["positions"], {})
        self.assertIn("BTC/USD", s["pending_entry"])
        self.assertEqual(sum(1 for r in tr.read_jsonl(paths.bot_log("crypto-btc-eth"))
                             if r["action"] == "BUY"), 0)
        # Rerun on the same signal candle: still no fill and no duplicate order.
        self.run_bots(paths, {"kraken": k})
        s = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertEqual(s["positions"], {})
        self.assertEqual(list(s["pending_entry"]), ["BTC/USD"])
        # Next candle opens: fill at that open plus measured slippage, once.
        nxt = tr.next_4h_bar(bars[-1], open_=230.5, close=231.5)
        k.candles_by["BTC/USD"] = bars + [nxt]
        k.prices["BTC/USD"] = 231.5
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        s = json.load(open(paths.bot_state("crypto-btc-eth")))
        pos = s["positions"]["BTC/USD"]
        self.assertEqual(pos["entry_candle"], nxt["t"])
        self.assertAlmostEqual(pos["entry_price"], 230.5 * (1.0 + 0.30 / 10000.0), places=6)
        self.assertEqual(pos["entry_fill_rule"], "next_open")
        self.assertNotIn("BTC/USD", s.get("pending_entry") or {})
        qty, cash = pos["qty"], s["cash"]
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        s = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertEqual(s["positions"]["BTC/USD"]["qty"], qty)
        self.assertEqual(s["cash"], cash)
        self.assertEqual(sum(1 for r in tr.read_jsonl(paths.bot_log("crypto-btc-eth"))
                             if r["action"] == "BUY"), 1)

    def test_parity_with_bt_engine_next_open_entry_on_the_same_candles(self):
        rows = tv.tight_rows() + [(112.0, 200.0, 110.0, 112.0, 109.9),   # signal day
                                  (113.0, 120.0, 112.5, 114.0, 111.8)]   # next open
        bars = tv.daily_bars(rows)
        bot = {"id": "volume-breakout-btc", "name": "Volume Breakout BTC", "market": "crypto",
               "symbol": "BTC/USD", "data_source": "binance", "timeframe": "1d",
               "profile": "crypto-volume-breakout", "strategy_id": "crypto-volume-breakout",
               "wallet": 10000, "enabled": True, "leverage": 1, "leverage_max": 1,
               "slippage_mode": "measured"}
        paths = tr.make_paths(self.tmp, [bot])
        source = tv.FakeBinance({"BTC/USD": list(bars)})
        # First run sees only the signal candle: pending, no fill.
        source.bars_by["BTC/USD"] = list(bars[:-1])
        self.run_bots(paths, {"binance": source})
        self.assertEqual(registry.load_registry(paths.registry)["bots"][0]["id"], "volume-breakout-btc")
        state_path = paths.bot_state("volume-breakout-btc")
        state = json.load(open(state_path))
        self.assertEqual(state["positions"], {})
        self.assertIn("BTC/USD", state["pending_entry"])
        # Next run has the next closed candle: fills at its open.
        source.bars_by["BTC/USD"] = list(bars)
        self.run_bots(paths, {"binance": source}, now=NOW + dt.timedelta(days=1))
        state = json.load(open(state_path))
        pos = state["positions"]["BTC/USD"]
        params = {"strategy": "volume-breakout", "breakout": 55, "volume_lookback": 20,
                  "volume_factor": 1.5, "exit_ma": 20, "stop_mode": "atr", "stop_atr": 1.5,
                  "atr_period": 14, "risk_pct": 0.01, "fee": 0.001, "slippage": 0.00003,
                  "starting_balance": 10000.0, "allow_shorts": False}
        res = bt_engine.simulate([{"key": "BTCUSD", "label": "BTC", "pair": "BTC/USD", "bars": bars}],
                                 params, bars[58]["t"], bars[-1]["t"])
        self.assertEqual(len(res["trades"]), 1)
        expected = res["trades"][0]
        self.assertEqual(pos["entry_candle"], bars[61]["t"])
        self.assertEqual(pos["entry_candle"], expected["entry_t"])
        self.assertAlmostEqual(pos["entry_price"], expected["entry_price"], places=6)

    def test_missed_tick_fills_first_open_after_signal_and_logs_late(self):
        paths = tr.make_paths(self.tmp, [tr.bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken",
                                                "crypto-btceth-v2")])
        k = tr.FakeKraken()
        k.prices = {"BTC/USD": 230.0}
        bars = tr.uptrend4h()
        k.candles_by = {"BTC/USD": list(bars)}
        self.run_bots(paths, {"kraken": k})
        # Two candles have already closed when the bot next runs.
        b1 = tr.next_4h_bar(bars[-1], open_=230.5, close=231.0)
        b2 = tr.next_4h_bar(b1, open_=231.2, close=232.0)
        k.candles_by["BTC/USD"] = bars + [b1, b2]
        k.prices["BTC/USD"] = 232.0
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=8))
        s = json.load(open(paths.bot_state("crypto-btc-eth")))
        pos = s["positions"]["BTC/USD"]
        self.assertEqual(pos["entry_candle"], b1["t"])
        self.assertAlmostEqual(pos["entry_price"], 230.5 * (1.0 + 0.30 / 10000.0), places=6)
        logs = tr.read_jsonl(paths.bot_log("crypto-btc-eth"))
        buy = next(r for r in logs if r["action"] == "BUY")
        self.assertTrue(buy.get("late"))
        self.assertIn("late", buy["reason"].lower())
        self.assertIn("first", buy["reason"].lower())
        self.assertNotAlmostEqual(pos["entry_price"], 231.2 * (1.0 + 0.30 / 10000.0), places=6)

    def test_stop_priority_skips_pending_entry_when_open_gaps_through_stop(self):
        paths = runner.Paths(self.tmp)
        os.makedirs(os.path.join(self.tmp, "data"), exist_ok=True)
        bot = {"id": "pinbar-btc", "name": "Pinbar BTC", "market": "crypto", "symbol": "BTC/USD",
               "data_source": "binance", "timeframe": "1d", "strategy": "pinbar",
               "strategy_id": "crypto-pinbar", "profile": "crypto-pinbar", "wallet": 10000,
               "enabled": True, "leverage": 1, "leverage_max": 1, "slippage_mode": "measured",
               "risk_value": 0.01, "allow_shorts": True}
        registry.save_registry({"version": 1, "bots": [registry.normalise_bot(bot)]}, paths.registry)
        import tests.test_pinbar as tp
        bars = tp.pin_history()
        src = tp.FakeBinanceDaily(list(bars))
        self.run_bots(paths, {"binance": src})
        state = json.load(open(paths.bot_state("pinbar-btc")))
        self.assertIn("BTC/USD", state["pending_entry"])
        stop = float(state["pending_entry"]["BTC/USD"]["stop"])
        # Next candle opens below the stop: the stop wins, no position is opened.
        gap = {"t": bars[-1]["t"] + 86400, "o": stop - 5.0, "h": stop - 4.0,
               "l": stop - 8.0, "c": stop - 6.0, "v": 100.0}
        src.bars = list(bars) + [gap]
        recs = self.run_bots(paths, {"binance": src}, now=NOW + dt.timedelta(days=1))
        state = json.load(open(paths.bot_state("pinbar-btc")))
        self.assertEqual(state["positions"], {})
        self.assertNotIn("BTC/USD", state.get("pending_entry") or {})
        self.assertTrue(any(r["action"] == "SKIP" and "priority" in r["reason"].lower() for r in recs))
        self.assertFalse(any(r["action"] == "BUY" for r in recs))

    def test_crypto_trend_rule_exit_fills_at_next_open_not_on_signal_close(self):
        paths = tr.make_paths(self.tmp, [tr.bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken",
                                                "crypto-btceth-v2")])
        flat = tr.bars4h([100.0] * 130)
        sig = {"t": flat[-1]["t"] + 4 * 3600, "o": 100.0, "h": 102.2, "l": 99.8, "c": 102.0, "v": 1.0}
        fill = {"t": sig["t"] + 4 * 3600, "o": 102.0, "h": 102.5, "l": 101.5, "c": 102.0, "v": 1.0}
        k = tr.FakeKraken()
        k.candles_by = {"BTC/USD": flat + [sig]}
        k.prices = {"BTC/USD": 102.0}
        self.run_bots(paths, {"kraken": k})
        k.candles_by["BTC/USD"] = flat + [sig, fill]
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        state = json.load(open(paths.bot_state("crypto-btc-eth")))
        pos = state["positions"]["BTC/USD"]
        stop = pos["stop_price"]
        self.assertLess(stop, 99.0)
        # A close below the 100-bar average but above the hard stop queues the exit.
        exit_sig = {"t": fill["t"] + 4 * 3600, "o": 102.0, "h": 102.1, "l": 99.2, "c": 99.5, "v": 1.0}
        k.candles_by["BTC/USD"] = flat + [sig, fill, exit_sig]
        k.prices["BTC/USD"] = 99.5
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=8))
        state = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertIn("BTC/USD", state["positions"])
        self.assertIn("BTC/USD", state["pending_exit"])
        self.assertEqual(state["trades"], [])
        # Next candle open executes the rule-based exit with slippage.
        exit_fill = {"t": exit_sig["t"] + 4 * 3600, "o": 99.8, "h": 100.2, "l": 99.4, "c": 100.0, "v": 1.0}
        k.candles_by["BTC/USD"] = flat + [sig, fill, exit_sig, exit_fill]
        k.prices["BTC/USD"] = 100.0
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=12))
        state = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertEqual(state["positions"], {})
        trade = state["trades"][-1]
        self.assertEqual(trade["exit_kind"], "trend_break")
        self.assertEqual(trade["exit_fill_rule"], "next_open")
        self.assertAlmostEqual(trade["exit_price"], 99.8 * (1.0 - 0.30 / 10000.0), places=6)

    def test_restart_with_pending_order_fills_once(self):
        paths = tr.make_paths(self.tmp, [tr.bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken",
                                                "crypto-btceth-v2")])
        k = tr.FakeKraken()
        k.prices = {"BTC/USD": 230.0}
        bars = tr.uptrend4h()
        k.candles_by = {"BTC/USD": list(bars)}
        self.run_bots(paths, {"kraken": k})
        saved = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertIn("BTC/USD", saved["pending_entry"])
        signal_ts = saved["pending_entry"]["BTC/USD"]["signal_ts"]
        # Workflow restart: reload from the state file on the next tick.
        nxt = tr.next_4h_bar(bars[-1], open_=230.5, close=231.5)
        k.candles_by["BTC/USD"] = bars + [nxt]
        k.prices["BTC/USD"] = 231.5
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        fresh = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertEqual(fresh["positions"]["BTC/USD"]["entry_candle"], nxt["t"])
        self.assertNotIn("BTC/USD", fresh.get("pending_entry") or {})
        self.assertEqual(fresh["last_processed_candle"]["BTC/USD"], nxt["t"])
        self.assertNotEqual(signal_ts, nxt["t"])
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        again = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertEqual(again["positions"]["BTC/USD"]["qty"], fresh["positions"]["BTC/USD"]["qty"])
        self.assertEqual(sum(1 for r in tr.read_jsonl(paths.bot_log("crypto-btc-eth"))
                             if r["action"] == "BUY"), 1)

    def test_positions_view_snapshot_exposes_pending_with_fill_rule(self):
        paths = tr.make_paths(self.tmp, [tr.bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken",
                                                "crypto-btceth-v2")])
        k = tr.FakeKraken()
        k.prices = {"BTC/USD": 230.0}
        k.candles_by = {"BTC/USD": tr.uptrend4h()}
        self.run_bots(paths, {"kraken": k})
        reg = registry.load_registry(paths.registry)
        snap = runner.bot_snapshot(reg["bots"][0], paths, NOW)
        orders = snap["pending_orders"]
        self.assertEqual(len(orders), 1)
        self.assertEqual(orders[0]["order_type"], "next_open_entry")
        self.assertEqual(orders[0]["fill_rule"], "fills at next open")
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        self.assertIn("fills at next open", js)

    def test_scorecard_has_next_open_fill_comparison_note(self):
        bot = tr.bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken", "crypto-btceth-v2")
        bot = registry.normalise_bot(bot)
        state = ledger.new_state("2026-12-01T00:00:00Z", 10000.0)
        state["run_started_at"] = "2026-12-01T00:00:00Z"
        state["run_started_ts"] = int(dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc).timestamp())
        state["trades"] = [
            {"pair": "BTC/USD", "pnl": 50.0, "fees": 1.0, "slippage_usd": 0.5, "exit_time": "2026-12-20T00:00:00Z",
             "exit_kind": "stop", "entry_fill_rule": "same_candle", "exit_fill_rule": "same_candle"},
            {"pair": "BTC/USD", "pnl": 25.0, "fees": 1.0, "slippage_usd": 0.5, "exit_time": "2027-01-02T12:00:00Z",
             "exit_kind": "trend_break", "entry_fill_rule": "next_open", "exit_fill_rule": "next_open"},
        ]
        now = dt.datetime(2027, 1, 2, 13, 0, tzinfo=dt.timezone.utc)
        m = scorecard.build_scorecard(bot, state, 10075.0, now)
        self.assertEqual(m["next_open_fills"], 1)
        self.assertEqual(m["same_candle_fills"], 1)
        self.assertIn("next-open fills", m["fill_rule_note"])
        self.assertIn("next candle open", m["fill_rule_note"])


if __name__ == "__main__":
    unittest.main()
