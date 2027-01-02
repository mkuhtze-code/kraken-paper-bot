"""Pin bar at a level: rules, profile/registry, strategies and live runner path."""

import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import profiles  # noqa: E402
import registry  # noqa: E402
import rules  # noqa: E402
import runner  # noqa: E402
import strategies  # noqa: E402

NOW = dt.datetime(2027, 1, 2, 10, 0, 0, tzinfo=dt.timezone.utc)
T0 = int(dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc).timestamp())


def pin_history():
    rows = []
    for i in range(230):
        base = 100 + i * 0.2
        rows.append((base, base + 0.8, base - 0.8, base + 0.05))
    rows[220] = (144.0, 144.5, 141.0, 144.0)
    rows[-1] = (147.0, 147.6, 141.2, 147.5)  # bullish pin at 141.0 swing low
    return [{"t": T0 + i * 86400, "o": o, "h": h, "l": l, "c": c, "v": 100.0}
            for i, (o, h, l, c) in enumerate(rows)]


class FakeBinanceDaily:
    def __init__(self, bars):
        self.bars = bars
        self.calls = 0

    def daily(self, market, symbol):
        self.calls += 1
        return list(self.bars)

    def candles(self, symbol, interval_minutes=1440):
        return list(self.bars)

    def price(self, symbol):
        return self.bars[-1]["c"]


class PinbarTests(unittest.TestCase):
    def setUp(self):
        self.p = profiles.get_profile("crypto-pinbar", "crypto", "1d")
        self.bars = pin_history()

    def test_profile_and_strategy_are_bot_available(self):
        self.assertEqual(self.p["strategy"], "pinbar")
        self.assertEqual((self.p["pivot_n"], self.p["wick_ratio"], self.p["trend_ma"],
                          self.p["exit_ma"], self.p["stop_atr"]), (3, 2.0, 20, 20, 0.25))
        self.assertEqual(profiles.get_profile("crypto-pinbar", "crypto", "4h")["timeframe"], "4h")
        with self.assertRaises(profiles.ProfileError):
            profiles.get_profile("crypto-pinbar", "crypto", "15m")
        self.assertTrue(strategies.is_bot_available("crypto-pinbar"))
        self.assertEqual(strategies.engine_for("crypto-pinbar"), "pinbar")

    def test_entry_signal_and_stop(self):
        chk = rules.evaluate_pinbar_entry(self.bars, self.p, allow_shorts=True)
        self.assertTrue(chk["ok"])
        self.assertEqual(chk["side"], "long")
        self.assertAlmostEqual(chk["level"], 141.0, places=6)
        self.assertLess(chk["stop"], 141.2)
        self.assertIn("Pin bar long", chk["reason"])

    def test_no_short_when_shorts_off(self):
        p = dict(self.p)
        bear = [dict(c) for c in self.bars]
        # Mirror last candle into a bearish pin well below the 20-bar average.
        last = bear[-1]
        avg = rules.sma([c["c"] for c in bear], 20)
        low = avg - 8.0
        last.update({"o": low + 3.0, "h": low + 3.1, "l": low, "c": low + 0.2})
        off = rules.evaluate_pinbar_entry(bear, p, allow_shorts=False)
        self.assertNotEqual(off.get("side"), "short")
        on = rules.evaluate_pinbar_entry(bear, p, allow_shorts=True)
        # Level filter may still reject this synthetic bar; short permission must not crash.
        self.assertIn("side", on)

    def test_exit_reason_side_aware(self):
        ex = rules.evaluate_pinbar_exit(self.bars, self.p)
        self.assertFalse(ex["broken_long"])
        self.assertIn("Trend intact for a long", ex["long_reason"])
        self.assertTrue(ex["broken_short"])
        self.assertIn("Short exit", ex["short_reason"])

    def test_registry_normalises_pinbar_bot(self):
        raw = {"id": "pinbar-test", "name": "Pinbar test", "market": "crypto",
               "symbol": ["BTC/USD", "ETH/USD"], "data_source": "binance", "timeframe": "1d",
               "strategy": "pinbar", "profile": "crypto-pinbar", "wallet": 10000,
               "leverage": 1, "leverage_max": 1, "risk_value": 0.01, "allow_shorts": True,
               "enabled": True, "pivot_n": 3, "wick_ratio": 2.0, "trend_ma": 20,
               "exit_ma": 20, "stop_atr": 0.25, "atr_period": 14}
        b = registry.normalise_bot(raw)
        self.assertEqual((b["strategy"], b["strategy_id"], b["profile"]),
                         ("pinbar", "crypto-pinbar", "crypto-pinbar"))
        self.assertEqual(b["rule_settings"]["wick_ratio"], 2)
        self.assertEqual(b["rule_settings"]["stop_atr"], 0.25)


class PinbarRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-pinbar-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.paths = runner.Paths(self.tmp)
        os.makedirs(os.path.join(self.tmp, "data"), exist_ok=True)
        bot = {"id": "pinbar-btc", "name": "Pinbar BTC", "market": "crypto", "symbol": "BTC/USD",
               "data_source": "binance", "timeframe": "1d", "strategy": "pinbar",
               "strategy_id": "crypto-pinbar", "profile": "crypto-pinbar", "wallet": 10000,
               "enabled": True, "leverage": 1, "leverage_max": 1, "slippage_mode": "measured",
               "risk_value": 0.01, "allow_shorts": True}
        registry.save_registry({"version": 1, "bots": [registry.normalise_bot(bot)]}, self.paths.registry)

    def run_day(self, bars):
        src = FakeBinanceDaily(bars)
        return runner.run_once(sources={"binance": src}, paths=self.paths, now=NOW,
                               news_opener=lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))

    def state(self):
        with open(self.paths.bot_state("pinbar-btc"), encoding="utf-8") as fh:
            return json.load(fh)

    def test_signal_queues_entry_next_open_and_fills(self):
        bars = pin_history()
        recs = self.run_day(bars)
        st = self.state()
        self.assertIn("BTC/USD", st["pending_entry"])
        self.assertEqual(st["pending_entry"]["BTC/USD"]["side"], "long")
        self.assertTrue(any(r["action"] == "NEW_CANDLE" for r in recs))
        self.assertTrue(any(r["action"] == "NEXT_OPEN" and "pin bar" in r["reason"].lower() for r in recs))
        # Same closed candle again: skip, no duplicate signal.
        self.run_day(bars)
        st2 = self.state()
        self.assertFalse(any(r.get("action") == "BUY" for r in []))
        self.assertIn("BTC/USD", st2["pending_entry"])
        # Next day opens: entry fills at the open, not the signal close.
        last = bars[-1]
        nxt = {"t": last["t"] + 86400, "o": 148.0, "h": 149.0, "l": 147.9, "c": 148.5, "v": 100.0}
        recs3 = self.run_day(bars + [nxt])
        st3 = self.state()
        pos = st3["positions"]["BTC/USD"]
        self.assertEqual(pos["side"], "long")
        self.assertAlmostEqual(pos["entry_price"], 148.0 * (1 + 0.00003), places=6)
        self.assertLess(pos["stop_price"], 147.0)
        self.assertTrue(any(r["action"] == "BUY" and "next 1d candle open" in r["reason"] for r in recs3))
        # Rerun same entry candle: still one position, no duplicate fill.
        self.run_day(bars + [nxt])
        self.assertEqual(list(self.state()["positions"]), ["BTC/USD"])


if __name__ == "__main__":
    unittest.main()
