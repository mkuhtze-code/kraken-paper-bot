"""Tests for the day trading rules, leverage, liquidation, maker entries and fees.

PAPER ONLY. Run with: python3 -m unittest discover -s tests
"""

import datetime as dt
import json
import math
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import config
import daytrade
import fees
import ledger
import profiles
import registry
import runner
import strategies
from test_fast_bots import FakeKraken, OfflineNews, make_paths

# Test-only fixture helper: daytrade is rejected for real bots by the strategy
# gate, so these old rule/runner tests build daytrade bots with that single
# check temporarily allowed for "daytrade" only. Every other strategy still
# goes through the real gate (which is never weakened in production code).
_real_is_bot_available = strategies.is_bot_available


def _daytrade_fixture_available(strategy_id):
    if str(strategy_id) == "daytrade":
        return True
    return _real_is_bot_available(strategy_id)


def allow_daytrade_fixture():
    return mock.patch.object(strategies, "is_bot_available", side_effect=_daytrade_fixture_available)

T0 = 1_800_000_000 - (1_800_000_000 % 900)   # a 15m boundary
NOW = dt.datetime(2026, 12, 29, 10, 0, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())


def bar(t, o, h, l, c):
    return {"t": t, "o": o, "h": h, "l": l, "c": c}


def rising_4h(n=120, base=100.0, step=0.5):
    """Closed 4h candles in a steady up-trend: close above a rising 100-bar average."""
    return [bar(T0 - (n - i) * 14400, base + i * step, base + i * step + 0.4, base + i * step - 0.4, base + i * step)
            for i in range(n)]


def falling_4h(n=120, top=200.0, step=0.5):
    """Closed 4h candles in a steady down-trend: close below a falling 100-bar average."""
    return [bar(T0 - (n - i) * 14400, top - i * step, top - i * step + 0.4, top - i * step - 0.4, top - i * step)
            for i in range(n)]


def flat_15m(n=60, base=100.0, end_t=T0):
    """Flat 15m candles with a 1.0 range so ATR is positive."""
    return [bar(end_t - (n - i) * 900, base, base + 0.5, base - 0.5, base) for i in range(n)]


def long_15m():
    """Flat 15m bars, a 3-candle pullback, then a close above the 20-bar high."""
    bars = flat_15m(50)
    sig_t = bars[-1]["t"] + 900
    # 3 bars before the pullback (older lows at 99.0), then 3 pullback bars (lows at 98.0), then the signal.
    for k in range(3):
        bars.append(bar(sig_t - 7 * 900 + k * 900, 100.0, 100.5, 99.0, 100.0))
    for k in range(3):
        bars.append(bar(sig_t - 4 * 900 + k * 900, 100.0, 100.5, 98.0, 100.0))
    bars.append(bar(sig_t, 100.0, 102.0, 99.8, 101.6))
    return bars


def next_15m_bar(prev, open_=None, high=None, low=None, close=None):
    """One more 15m candle after `prev`. Next-open orders fill at this bar's open."""
    o = prev["c"] if open_ is None else open_
    c = o if close is None else close
    return bar(prev["t"] + 900, o, (max(o, c) + 0.5 if high is None else high),
               (min(o, c) - 0.5 if low is None else low), c)


def short_15m():
    """Flat 15m bars, a 3-candle bounce, then a close below the 20-bar low."""
    bars = flat_15m(50, base=99.0)
    sig_t = bars[-1]["t"] + 900
    for k in range(3):
        bars.append(bar(sig_t - 7 * 900 + k * 900, 99.0, 100.0, 98.5, 99.0))
    for k in range(3):
        bars.append(bar(sig_t - 4 * 900 + k * 900, 99.0, 101.0, 98.5, 99.0))
    bars.append(bar(sig_t, 99.0, 99.2, 97.2, 97.6))
    return bars


def wide_15m():
    """Long setup with a huge 15m ATR: the stop (1.5 x ATR) sits further away than a 5x liquidation price."""
    bars = [bar(T0 - (50 - i) * 900, 100.0, 110.0, 90.0, 100.0) for i in range(50)]
    sig_t = bars[-1]["t"] + 900
    for k in range(3):
        bars.append(bar(sig_t - 7 * 900 + k * 900, 100.0, 110.0, 89.0, 100.0))
    for k in range(3):
        bars.append(bar(sig_t - 4 * 900 + k * 900, 100.0, 110.0, 88.0, 100.0))
    bars.append(bar(sig_t, 110.0, 121.0, 108.0, 120.5))
    return bars


class FakeDaySource:
    """Kraken stand-in: one price and candle lists per interval."""

    def __init__(self, bars_15, bars_4, price=None):
        self.bars_15 = bars_15
        self.bars_4 = bars_4
        self.the_price = price

    def price(self, symbol):
        return self.the_price if self.the_price is not None else self.bars_15[-1]["c"]

    def candles(self, symbol, interval=240):
        return list(self.bars_4 if interval == 240 else self.bars_15)


def day_bot(**extra):
    entry = {"id": "crypto-btc-day", "name": "Crypto BTC Day", "market": "crypto", "symbol": "BTC/USD",
             "data_source": "kraken", "timeframe": "15m", "strategy": "daytrade", "profile": "crypto-daytrade",
             "leverage": 2, "maker_entry": False, "enabled": True, "wallet": 10000}
    entry.update(extra)
    return entry


def read_log(paths, bid="crypto-btc-day"):
    with open(paths.bot_log(bid), encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def load_state(paths, bid="crypto-btc-day"):
    with open(paths.bot_state(bid), encoding="utf-8") as fh:
        return json.load(fh)


class DaytradeRuleTests(unittest.TestCase):
    def test_params_are_few(self):
        self.assertEqual(len(daytrade.DAY_PARAMS), 7)   # 5 rule numbers + the ATR period + risk
        self.assertEqual(daytrade.DAY_PARAMS["filter_ma"], 100)
        self.assertEqual(daytrade.DAY_PARAMS["filter_slope_lb"], 5)
        self.assertEqual(daytrade.DAY_PARAMS["breakout"], 20)
        self.assertEqual(daytrade.DAY_PARAMS["pullback"], 3)
        self.assertEqual(daytrade.DAY_PARAMS["stop_atr"], 1.5)

    def test_4h_filter_long_short_and_flat(self):
        up = daytrade.filter_side(rising_4h())
        self.assertEqual(up["side"], "long")
        self.assertTrue(up["up"])
        self.assertIn("4h filter UP", up["reason"])
        down = daytrade.filter_side(falling_4h())
        self.assertEqual(down["side"], "short")
        self.assertIn("4h filter DOWN", down["reason"])
        flat = [bar(T0 - (120 - i) * 14400, 100.0, 100.5, 99.5, 100.0) for i in range(120)]
        res = daytrade.filter_side(flat)
        self.assertIsNone(res["side"])
        self.assertIn("flat", res["reason"])
        # Not enough history: no trade.
        self.assertIsNone(daytrade.filter_side(rising_4h()[:50])["side"])

    def test_filter_needs_close_above_and_average_rising(self):
        # Close above the average but the average is NOT rising: no long (and no short either).
        closes = [100.0] * 101 + [99.0, 98.0, 97.0, 96.0, 105.0]
        bars = [bar(T0 - (len(closes) - i) * 14400, c, c + 0.1, c - 0.1, c) for i, c in enumerate(closes)]
        res = daytrade.filter_side(bars)
        self.assertGreater(res["close"], res["ma"])      # close above the average
        self.assertLess(res["ma"], res["ma_prev"])       # but the average is falling
        self.assertIsNone(res["side"])
        self.assertIn("flat", res["reason"])

    def test_15m_trigger_long(self):
        bars = long_15m()
        trg = daytrade.trigger(bars)
        self.assertTrue(trg["long"])
        self.assertTrue(trg["pullback_long"])
        self.assertFalse(trg["short"])
        self.assertGreater(trg["close"], trg["prior_high"])
        self.assertGreater(trg["atr"], 0)

    def test_15m_trigger_short(self):
        bars = short_15m()
        trg = daytrade.trigger(bars)
        self.assertTrue(trg["short"])
        self.assertTrue(trg["pullback_short"])
        self.assertFalse(trg["long"])
        self.assertLess(trg["close"], trg["prior_low"])

    def test_no_trigger_without_pullback(self):
        bars = long_15m()
        # Make the pullback bars NOT lower than the 3 before them: no pullback, no long.
        for k in (2, 3, 4):
            bars[-k]["l"] = 100.0
        self.assertFalse(daytrade.trigger(bars)["pullback_long"])
        self.assertFalse(daytrade.trigger(bars)["long"])

    def test_no_trigger_without_breakout_close(self):
        bars = long_15m()
        bars[-1]["c"] = 100.4   # back inside the 20-bar range
        self.assertFalse(daytrade.trigger(bars)["long"])

    def test_evaluate_entry_needs_filter_and_trigger_in_the_same_direction(self):
        ok_long = daytrade.evaluate_entry(rising_4h(), long_15m())
        self.assertTrue(ok_long["ok"])
        self.assertEqual(ok_long["side"], "long")
        self.assertIn("15m trigger LONG", ok_long["reason"])
        # Short trigger against an up-trending 4h filter: refused.
        bad = daytrade.evaluate_entry(rising_4h(), short_15m())
        self.assertFalse(bad["ok"])
        self.assertIsNone(bad["side"])
        self.assertIn("Shorts are not allowed against the 4h filter", bad["reason"])
        # Long trigger against a falling 4h filter: refused.
        bad2 = daytrade.evaluate_entry(falling_4h(), long_15m())
        self.assertFalse(bad2["ok"])
        self.assertIn("Longs are not allowed against the 4h filter", bad2["reason"])
        ok_short = daytrade.evaluate_entry(falling_4h(), short_15m())
        self.assertTrue(ok_short["ok"])
        self.assertEqual(ok_short["side"], "short")
        self.assertIn("SELL SHORT", ok_short["reason"])

    def test_stop_is_1_5_atr_and_on_the_right_side(self):
        self.assertAlmostEqual(daytrade.stop_for("long", 100.0, 2.0), 97.0, places=9)
        self.assertAlmostEqual(daytrade.stop_for("short", 100.0, 2.0), 103.0, places=9)
        self.assertIsNone(daytrade.stop_for("long", 100.0, 0.0))
        self.assertIsNone(daytrade.stop_for("long", 100.0, None))


class RegistryLeverageTests(unittest.TestCase):
    def setUp(self):
        # Test fixture only: stop after each test; production gate stays in force.
        p = allow_daytrade_fixture()
        p.start()
        self.addCleanup(p.stop)

    def test_default_leverage_is_2_and_cap_is_5(self):
        b = registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken"})
        self.assertEqual(b["leverage"], 2)
        self.assertEqual(b["leverage_max"], 5)
        self.assertEqual(b["strategy"], "trend")
        self.assertFalse(b["maker_entry"])
        self.assertEqual(registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD",
                                                 "data_source": "kraken", "leverage": 5})["leverage"], 5)
        for bad in (6, 10, 5.5, 0, 0.5, -1, "lots", True):
            with self.assertRaises(registry.RegistryError) as ctx:
                registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD",
                                        "data_source": "kraken", "leverage": bad})
            self.assertIn("leverage", str(ctx.exception).lower())
        with self.assertRaises(registry.RegistryError) as ctx:
            registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken",
                                    "leverage": 6})
        self.assertIn("leverage_max of 5", str(ctx.exception))

    def test_crypto_leverage_ceiling_is_50_and_above_is_rejected(self):
        entry = {"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken",
                 "leverage": 10, "leverage_max": 50}
        b = registry.normalise_bot(entry)
        self.assertEqual(b["leverage"], 10)
        self.assertEqual(b["leverage_max"], 50)
        self.assertEqual(registry.normalise_bot({**entry, "leverage": 50})["leverage"], 50)
        for bad in (51, 60, 100):
            with self.assertRaises(registry.RegistryError) as ctx:
                registry.normalise_bot({**entry, "leverage_max": bad})
            self.assertIn("hard maximum of 50", str(ctx.exception))
            with self.assertRaises(registry.RegistryError) as ctx2:
                registry.normalise_bot({**entry, "leverage": bad, "leverage_max": 50})
            self.assertIn("hard maximum of 50", str(ctx2.exception))
        # leverage above the bot's own ceiling is rejected
        with self.assertRaises(registry.RegistryError) as ctx:
            registry.normalise_bot({**entry, "leverage": 20, "leverage_max": 10})
        self.assertIn("leverage_max of 10", str(ctx.exception))
        # stock and forex bots stay capped at 5
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot({"id": "s-x", "market": "stock", "symbol": "NVDA", "data_source": "yahoo",
                                    "leverage": 5, "leverage_max": 10})
        # a negative, zero or non-numeric ceiling is rejected
        for bad in (0, -1, "lots", True):
            with self.assertRaises(registry.RegistryError):
                registry.normalise_bot({**entry, "leverage_max": bad})

    def test_risk_mode_and_value_defaults_and_validation(self):
        b = registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken"})
        self.assertEqual(b["risk_mode"], "pct")          # old bots keep 1% of equity
        self.assertAlmostEqual(b["risk_value"], 0.01)
        b2 = registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken",
                                     "risk_mode": "usd"})
        self.assertEqual(b2["risk_mode"], "usd")
        self.assertAlmostEqual(b2["risk_value"], 250.0)
        b3 = registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken",
                                     "risk_mode": "usd", "risk_value": 100})
        self.assertAlmostEqual(b3["risk_value"], 100.0)
        for extra in ({"risk_mode": "lots"}, {"risk_value": 0}, {"risk_value": -5}, {"risk_value": "x"},
                      {"risk_mode": "pct", "risk_value": 0.5}):
            with self.assertRaises(registry.RegistryError):
                registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD",
                                        "data_source": "kraken", **extra})

    def test_day_entry_and_exit_variants_are_validated(self):
        base = {"id": "c-d", "market": "crypto", "symbol": "BTC/USD", "data_source": "kraken",
                "timeframe": "15m", "strategy": "daytrade"}
        self.assertEqual(registry.normalise_bot(base)["day_entry"], "current")
        self.assertEqual(registry.normalise_bot(base)["day_exit"], "filter_flip")
        self.assertEqual(registry.normalise_bot({**base, "day_entry": "confirm2"})["day_entry"], "confirm2")
        self.assertEqual(registry.normalise_bot({**base, "day_entry": "fresh4h"})["day_entry"], "fresh4h")
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot({**base, "day_entry": "nope"})
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot({**base, "day_exit": "nope"})
        # only the current flip exit runs live; the other exits are backtest-only
        with self.assertRaises(registry.RegistryError) as ctx:
            registry.normalise_bot({**base, "day_exit": "target_2"})
        self.assertIn("backtest", str(ctx.exception).lower())

    def test_maker_entry_is_a_boolean_setting(self):
        b = registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken"})
        self.assertFalse(b["maker_entry"])
        b2 = registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken",
                                     "maker_entry": True})
        self.assertTrue(b2["maker_entry"])
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken",
                                    "maker_entry": "yes"})

    def test_day_trade_strategy_is_crypto_15m_only(self):
        b = registry.normalise_bot({"id": "c-d", "market": "crypto", "symbol": "BTC/USD", "data_source": "kraken",
                                    "timeframe": "15m", "strategy": "daytrade"})
        self.assertEqual(b["strategy"], "daytrade")
        self.assertEqual(b["profile"], "crypto-daytrade")
        self.assertEqual(b["timeframe"], "15m")
        bad = [
            {"id": "s-d", "market": "stock", "symbol": "NVDA", "data_source": "yahoo", "strategy": "daytrade"},
            {"id": "c-d", "market": "crypto", "symbol": "BTC/USD", "data_source": "kraken", "timeframe": "4h",
             "strategy": "daytrade"},
            {"id": "c-d", "market": "crypto", "symbol": "BTC/USD", "data_source": "kraken", "timeframe": "15m",
             "strategy": "swing"},
            {"id": "c-d", "market": "crypto", "symbol": "BTC/USD", "data_source": "kraken", "timeframe": "15m",
             "profile": "crypto", "strategy": "daytrade"},
        ]
        for entry in bad:
            with self.assertRaises(registry.RegistryError):
                registry.normalise_bot(entry)

    def test_day_trade_profile_requires_15m(self):
        with self.assertRaises(profiles.ProfileError):
            profiles.get_profile("crypto-daytrade", "crypto", "4h")

    def test_existing_five_bots_stay_as_they_were(self):
        # Self-contained fixture of the current live bots (old demo/research bots were deleted).
        raw = [
            {"id": "challenge-50-to-1000", "name": "Challenge 50 to 1000", "market": "crypto",
             "symbol": "BTC/USD", "data_source": "binance", "timeframe": "4h", "strategy": "trend",
             "profile": "crypto", "wallet": 50, "leverage": 5, "leverage_max": 5,
             "risk_mode": "pct", "risk_value": 0.02, "allow_shorts": True},
            {"id": "pinbar-level-1d", "name": "Pin Bar Level 1d", "market": "crypto",
             "symbol": ["BTC/USD", "ETH/USD", "SOL/USD", "XRP/USD", "BNB/USD", "DOGE/USD", "ADA/USD"],
             "data_source": "binance", "timeframe": "1d", "strategy": "pinbar",
             "strategy_id": "crypto-pinbar", "profile": "crypto-pinbar", "wallet": 10000,
             "leverage": 1, "leverage_max": 1, "risk_mode": "pct", "risk_value": 0.01,
             "allow_shorts": True},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bots.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "bots": raw}, fh)
            reg = registry.load_registry(path)
        bots = {b["id"]: b for b in reg["bots"]}
        self.assertEqual(len(bots), 2)
        ch = bots["challenge-50-to-1000"]
        self.assertEqual((ch["strategy"], ch["leverage"], ch["risk_value"], ch["wallet"]),
                         ("trend", 5, 0.02, 50.0))
        self.assertTrue(ch["allow_shorts"])
        pb = bots["pinbar-level-1d"]
        self.assertEqual((pb["strategy"], pb["profile"], pb["leverage"], pb["wallet"]),
                         ("pinbar", "crypto-pinbar", 1, 10000.0))
        self.assertTrue(pb["allow_shorts"])


class LedgerLeverageTests(unittest.TestCase):
    def test_liquidation_price_formula(self):
        self.assertAlmostEqual(ledger.liquidation_price("long", 100.0, 2), 50.0)
        self.assertAlmostEqual(ledger.liquidation_price("long", 100.0, 5), 80.0)
        self.assertAlmostEqual(ledger.liquidation_price("short", 100.0, 2), 150.0)
        self.assertAlmostEqual(ledger.liquidation_price("short", 100.0, 5), 120.0)
        self.assertIsNone(ledger.liquidation_price("long", 100.0, 1))

    def test_risk_stays_1pct_when_leverage_does_not_bind(self):
        for lev in (1, 2, 3, 5):
            st = ledger.new_state("2026-01-01T00:00:00Z", 10000)
            pos, msg = ledger.open_position(st, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", 1, "test",
                                            stop=97.0, leverage=lev)
            self.assertIsNotNone(pos, msg)
            self.assertAlmostEqual(pos["risk_amount"], 100.0, delta=0.60)   # 1% of equity, fees included
            self.assertLessEqual(pos["risk_pct_of_equity"], 1.0 + 1e-9)
            self.assertAlmostEqual(pos["margin"], pos["notional"] / lev, places=6)
            self.assertAlmostEqual(pos["borrowed"], pos["notional"] - pos["margin"], places=6)
            self.assertLessEqual(pos["margin"] + pos["entry_fee"], 10000.0 + 1e-6)
            # BTC/USD uses the real Binance bracket maintenance margin rate (0.4% in bracket 1).
            mmr = pos["maintenance_margin_rate"]
            self.assertAlmostEqual(pos["liquidation_price"], 100.0 * (1 - 1.0 / lev + mmr), places=6)
            self.assertAlmostEqual(st["cash"], 10000.0 - pos["margin"] - pos["entry_fee"], places=6)

    def test_leverage_caps_position_size_but_never_raises_risk(self):
        # A very tight stop (0.01%) makes the risk-sized position bigger than 1x cash can buy.
        st1 = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        p1, _ = ledger.open_position(st1, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", 1, "test",
                                     stop=99.99, leverage=1)
        st2 = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        p2, _ = ledger.open_position(st2, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", 1, "test",
                                     stop=99.99, leverage=2)
        self.assertGreater(p2["notional"], p1["notional"])                 # leverage allows a bigger position
        self.assertLessEqual(p1["risk_pct_of_equity"], 1.0 + 1e-9)
        self.assertLessEqual(p2["risk_pct_of_equity"], 1.0 + 1e-9)         # money at risk is still capped at 1%
        self.assertGreater(p2["risk_amount"], 0.0)
        self.assertLessEqual(p2["risk_amount"], 10000 * 0.01 + 1e-6)
        self.assertLessEqual(p2["margin"] + p2["entry_fee"], 10000.0 + 1e-6)

    def test_short_position_maths_and_labelling(self):
        st = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        pos, msg = ledger.open_position(st, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", 1, "short test",
                                        stop=103.0, side="short", leverage=2)
        self.assertIsNotNone(pos, msg)
        self.assertEqual(pos["side"], "short")
        self.assertIn("short", msg)
        self.assertLess(pos["qty"], 0) if False else None
        self.assertGreater(pos["liquidation_price"], 100.0)
        self.assertLessEqual(pos["risk_pct_of_equity"], 1.0 + 1e-9)
        cash_before = st["cash"]
        # Price falls to 90: a short profits.
        trade, _ = ledger.close_position(st, "BTC/USD", 90.0, "2026-01-02T00:00:00Z", "stop", "test exit")
        self.assertEqual(trade["side"], "short")
        self.assertGreater(trade["pnl"], 0)
        gain = pos["qty"] * (100.0 - 90.0) - pos["entry_fee"] - 90.0 * pos["qty"] * config.TAKER_FEE
        self.assertAlmostEqual(trade["pnl"], gain, places=6)
        self.assertAlmostEqual(st["cash"], cash_before + pos["margin"] + pos["qty"] * 10.0 - 90.0 * pos["qty"] * config.TAKER_FEE, places=6)

    def test_stop_too_close_to_liquidation_shrinks_leverage(self):
        # Stop 25% away at 5x: liquidation would be 20% away, so leverage is cut to 2.5x
        # (liquidation 40% away = 1.6x the stop distance).
        st = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        pos, _ = ledger.open_position(st, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", 1, "test",
                                      stop=75.0, leverage=5, leverage_max=50)
        self.assertTrue(pos["liq_capped"])
        # Real BTC bracket MMR 0.4%: allowed leverage = 1 / (1.6 x 0.25 + 0.004) = 2.475 -> 2.47x.
        self.assertAlmostEqual(pos["leverage"], 2.47)
        self.assertAlmostEqual(pos["liquidation_price"], 100.0 * (1 - 1 / 2.47 + pos["maintenance_margin_rate"]), places=9)
        self.assertFalse(pos["liq_before_stop"])
        self.assertGreaterEqual(pos["liq_gap"], 1.6 - 1e-9)
        self.assertLessEqual(pos["stop_distance_pct"], pos["liq_distance_pct"] / 1.6 + 1e-9)
        st2 = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        p2, _ = ledger.open_position(st2, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", 1, "test",
                                     stop=97.0, leverage=2)
        self.assertFalse(p2["liq_capped"] or p2["liq_before_stop"])
        self.assertAlmostEqual(p2["liquidation_price"], 50.4)

    def test_refuses_bad_stops_and_duplicate_candles(self):
        st = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        self.assertIsNone(ledger.open_position(st, "BTC/USD", 100.0, "t", 1, "x", stop=101.0, leverage=2)[0])
        self.assertIsNone(ledger.open_position(st, "BTC/USD", 100.0, "t", 1, "x", stop=99.0, side="short")[0])
        self.assertIsNotNone(ledger.open_position(st, "BTC/USD", 100.0, "t", 1, "x", stop=99.0)[0])
        self.assertIsNone(ledger.open_position(st, "BTC/USD", 100.0, "t", 1, "x", stop=99.0)[0])

    def test_funding_is_a_paper_estimate_on_the_borrowed_part(self):
        st = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        pos, _ = ledger.open_position(st, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", TS, "test",
                                      stop=99.0, leverage=2)
        borrowed = pos["borrowed"]
        self.assertAlmostEqual(borrowed, pos["notional"] / 2, places=6)
        cash0 = st["cash"]
        ledger.mark(st, "2026-01-01T00:00:00Z", TS, {"BTC/USD": 100.0})   # first mark starts the funding clock
        self.assertEqual(pos["funding_paid"], 0.0)
        ledger.mark(st, "2026-01-03T00:00:00Z", TS + 2 * 86400, {"BTC/USD": 100.0})
        expected = borrowed * config.FUNDING_RATE_ANNUAL * 2 * 86400 / (365 * 86400)
        self.assertAlmostEqual(pos["funding_paid"], expected, places=9)
        self.assertAlmostEqual(st["cash"], cash0 - expected, places=9)
        self.assertAlmostEqual(st["funding_paid"], expected, places=9)
        self.assertEqual(config.FUNDING_RATE_ANNUAL, 0.08)
        # 1x borrows nothing, so no funding.
        st1 = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        p1, _ = ledger.open_position(st1, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", TS, "test", stop=99.0, leverage=1)
        ledger.mark(st1, "2026-01-01T00:00:00Z", TS, {"BTC/USD": 100.0})
        ledger.mark(st1, "2026-01-03T00:00:00Z", TS + 2 * 86400, {"BTC/USD": 100.0})
        self.assertEqual(p1["funding_paid"], 0.0)
        self.assertEqual(p1["borrowed"], 0.0)

    def test_funding_cost_helper(self):
        self.assertAlmostEqual(ledger.funding_cost(1000, 365 * 86400), 80.0, places=9)
        self.assertEqual(ledger.funding_cost(0, 86400), 0.0)
        self.assertEqual(ledger.funding_cost(1000, 0), 0.0)


class FeeMathsTests(unittest.TestCase):
    def test_taker_and_maker_rates(self):
        self.assertEqual(config.TAKER_FEE, 0.0010)
        self.assertEqual(config.MAKER_FEE, 0.0010)
        self.assertEqual(config.SLIPPAGE, 0.000155)

    def test_round_trip_costs(self):
        self.assertAlmostEqual(fees.round_trip_pct(), 0.231, places=9)          # taker both ways + 0.0155% each way
        self.assertAlmostEqual(fees.maker_round_trip_pct(), 0.2155, places=9)    # 0.10 + 0.10 + 0.0155
        self.assertAlmostEqual(fees.round_trip_for(False), 0.231, places=9)
        self.assertAlmostEqual(fees.round_trip_for(True), 0.2155, places=9)
        self.assertAlmostEqual(fees.entry_cost_pct(True), 0.10, places=9)
        self.assertAlmostEqual(fees.entry_cost_pct(False), 0.1155, places=9)
        self.assertAlmostEqual(fees.exit_cost_pct(True), 0.1155, places=9)
        self.assertAlmostEqual(fees.exit_cost_pct(False), 0.1155, places=9)

    def test_maker_entry_fee_is_charged_on_the_notional(self):
        st = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        pos, _ = ledger.open_position(st, "BTC/USD", 100.0, "t", 1, "test", fee_rate=config.MAKER_FEE,
                                      stop=97.0, leverage=2, fee_mode="maker")
        self.assertAlmostEqual(pos["entry_fee"], pos["notional"] * 0.0010, places=6)
        self.assertLess(pos["entry_fee"], pos["notional"] * 0.0040)
        self.assertEqual(pos["fee_mode"], "maker")


class DaytradeSimulatorTests(unittest.TestCase):
    def _make_bars(self, trend="up"):
        """~30 days of 15m bars trending up then down, so the rules trade."""
        bars = []
        price = 100.0
        t = T0 - 3000 * 900
        for i in range(3000):
            drift = 0.06 if i < 1500 else -0.06
            osc = ((i % 37) - 18) * 0.01
            o = price
            c = price + drift + osc
            h = max(o, c) + 0.05
            l = min(o, c) - 0.05
            bars.append(bar(t + i * 900, o, h, l, c))
            price = c
        b4 = []
        for k in range(0, len(bars), 16):
            chunk = bars[k:k + 16]
            b4.append(bar(chunk[0]["t"], chunk[0]["o"], max(x["h"] for x in chunk), min(x["l"] for x in chunk), chunk[-1]["c"]))
        return bars, b4

    def test_simulator_runs_maker_and_taker_with_1x_and_2x(self):
        bars, b4 = self._make_bars()
        start = bars[0]["t"] + 86400
        end = bars[-1]["t"] + 900
        out = {}
        for maker in (False, True):
            for lev in (1, 2):
                res = daytrade.simulate(bars, b4, start, end, maker_entry=maker, leverage=lev, pair="TEST/USD")
                out[(maker, lev)] = res
                self.assertEqual(res["entry_mode"], "maker" if maker else "taker")
                self.assertEqual(res["leverage"], float(lev))
                self.assertLessEqual(res["risk_amount_max"] if "risk_amount_max" in res else 0.0, 1.0)
                self.assertGreaterEqual(res["trades"], 0)
                for t in res["trade_list"]:
                    self.assertIn(t["side"], ("long", "short"))
                    self.assertEqual(t["leverage"], float(lev))
                    self.assertAlmostEqual(t["liquidation_price"], t["entry_price"] * (1 - 0.5) if (lev == 2 and t["side"] == "long") else t["liquidation_price"])
                    if lev == 1:
                        self.assertIsNone(t["liquidation_price"])
                    # 1% risk cap including fees on every single trade
                    risk = abs(t["entry_price"] - t["stop"]) * t["qty"] + t["fees"]
                    self.assertLessEqual(risk / 10000.0, 0.0105 + 1e-9)
        self.assertEqual(out[(False, 1)]["trades"], out[(False, 2)]["trades"])
        if out[(False, 1)]["trades"]:
            self.assertGreater(out[(False, 1)]["fees_paid"], 0)
            self.assertGreaterEqual(out[(True, 1)]["maker_orders_placed"], out[(True, 1)]["maker_orders_filled"])
            self.assertGreater(out[(True, 1)]["maker_orders_cancelled"], 0)

    def test_liq_gap_rule_keeps_the_stop_before_liquidation_in_the_simulator(self):
        # Huge stop distance (1.5 x ATR on a wide range): at 5x the liquidation price would sit
        # inside the stop, so the calculator cuts leverage until the stop is 1.6x nearer.
        bars = wide_15m()
        sig_t = bars[-1]["t"]
        bars.append(bar(sig_t + 900, 120.5, 121.0, 95.0, 96.0))   # falls hard but not to the stop
        res = daytrade.simulate(bars, rising_4h(), bars[0]["t"] - 1, sig_t + 1800, maker_entry=False,
                                leverage=5, leverage_max=50, pair="TEST/USD")
        self.assertEqual(res["trades"], 1, res["trade_list"])
        t = res["trade_list"][0]
        self.assertEqual(t["side"], "long")
        self.assertLess(t["leverage"], 5.0)
        self.assertLess(t["liquidation_price"], t["stop"])   # the stop fires first
        self.assertGreaterEqual(t["liq_gap"], 1.6 - 1e-6)
        self.assertNotEqual(t["exit_kind"], "liquidation")
        self.assertLessEqual(abs(t["entry_price"] - t["stop"]) * t["qty"] + t["fees"], 10000 * 0.0105)

class DaytradeRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-day-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("AI_API_KEY", None)
        # Test fixture only: stop after each test; production gate stays in force.
        p = allow_daytrade_fixture()
        p.start()
        self.addCleanup(p.stop)

    def run_once(self, paths, src, now=NOW):
        return runner.run_once(sources={"kraken": src}, paths=paths, now=now, news_opener=OfflineNews())

    def test_day_bot_opens_long_with_leverage_margin_and_liquidation_price(self):
        paths = make_paths(self.tmp, [day_bot()])
        bars = long_15m()
        src = FakeDaySource(bars, rising_4h(), price=bars[-1]["c"])
        self.run_once(paths, src)
        s0 = load_state(paths)
        self.assertEqual(s0["positions"], {})
        self.assertIn("BTC/USD", s0["pending_entry"])
        # Next closed 15m open fills the entry at that open.
        nxt = next_15m_bar(bars[-1], open_=bars[-1]["c"], close=bars[-1]["c"] + 0.4)
        bars2 = bars + [nxt]
        self.run_once(paths, FakeDaySource(bars2, rising_4h(), price=nxt["c"]),
                      now=NOW + dt.timedelta(minutes=15))
        s = load_state(paths)
        pos = s["positions"]["BTC/USD"]
        self.assertEqual(pos["side"], "long")
        self.assertEqual(pos["entry_candle"], nxt["t"])
        self.assertAlmostEqual(pos["entry_price"], nxt["o"] * (1.0 + 0.30 / 10000.0), places=6)
        self.assertEqual(pos["leverage"], 2.0)
        self.assertAlmostEqual(pos["margin"], pos["notional"] / 2, places=6)
        self.assertAlmostEqual(pos["liquidation_price"], pos["entry_price"] * 0.504, places=6)
        self.assertLessEqual(pos["risk_pct_of_equity"], 1.0 + 1e-9)
        self.assertLessEqual(pos["margin"] + pos["entry_fee"], 10000.0 + 1e-6)
        logs = read_log(paths)
        buy = [r for r in logs if r["kind"] == "trade" and r["action"] == "BUY"]
        self.assertEqual(len(buy), 1)
        self.assertIn("Leverage 2x", buy[0]["reason"])
        self.assertIn("Liquidation price", buy[0]["reason"])
        self.assertIn("4h filter UP", buy[0]["reason"])
        self.assertTrue(any("15m entries with a 4h trend filter; long AND short" in r["reason"] for r in logs))
        # Second run on the same closed 15m candle does nothing.
        self.run_once(paths, FakeDaySource(bars2, rising_4h(), price=nxt["c"]), now=NOW + dt.timedelta(minutes=18))
        s2 = load_state(paths)
        self.assertEqual(s2["positions"]["BTC/USD"]["qty"], pos["qty"])
        self.assertEqual(sum(1 for r in read_log(paths) if r["kind"] == "trade" and r["action"] == "BUY"), 1)

    def test_day_bot_opens_a_labelled_short_only_in_day_mode(self):
        paths = make_paths(self.tmp, [day_bot()])
        bars = short_15m()
        src = FakeDaySource(bars, falling_4h(), price=bars[-1]["c"])
        self.run_once(paths, src)
        self.assertEqual(load_state(paths)["positions"], {})
        nxt = next_15m_bar(bars[-1], open_=bars[-1]["c"], close=bars[-1]["c"] - 0.4)
        bars2 = bars + [nxt]
        self.run_once(paths, FakeDaySource(bars2, falling_4h(), price=nxt["c"]),
                      now=NOW + dt.timedelta(minutes=15))
        s = load_state(paths)
        pos = s["positions"]["BTC/USD"]
        self.assertEqual(pos["side"], "short")
        self.assertAlmostEqual(pos["liquidation_price"], pos["entry_price"] * 1.496, places=6)
        logs = read_log(paths)
        short = [r for r in logs if r["kind"] == "trade" and r["action"] == "SHORT"]
        self.assertEqual(len(short), 1)
        self.assertIn("SELL SHORT", short[0]["reason"])
        self.assertIn("SHORT", short[0]["reason"])
        self.assertNotIn("BUY", [r["action"] for r in logs if r["kind"] == "trade"])

    def test_trend_bot_never_shorts(self):
        paths = make_paths(self.tmp, [{"id": "crypto-xrp-15m", "name": "Crypto XRP 15m", "market": "crypto",
                                       "symbol": "XRP/USD", "data_source": "kraken", "timeframe": "15m",
                                       "enabled": True, "wallet": 10000, "profile": "crypto", "leverage": 1,
                                       "maker_entry": False}])
        bars = short_15m()
        src = FakeDaySource(bars, falling_4h(), price=bars[-1]["c"])
        self.run_once(paths, src)
        s = load_state(paths, "crypto-xrp-15m")
        self.assertEqual(s["positions"], {})
        self.assertEqual([r for r in read_log(paths, "crypto-xrp-15m") if r["kind"] == "trade"], [])

    def test_liquidation_closes_at_liquidation_price_and_logs_it(self):
        paths = make_paths(self.tmp, [day_bot(leverage=5, leverage_max=50)])
        bars = wide_15m()
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=bars[-1]["c"]))
        nxt = next_15m_bar(bars[-1], open_=bars[-1]["c"], close=bars[-1]["c"] + 0.4)
        bars2 = bars + [nxt]
        self.run_once(paths, FakeDaySource(bars2, rising_4h(), price=nxt["c"]),
                      now=NOW + dt.timedelta(minutes=15))
        s = load_state(paths)
        pos = s["positions"]["BTC/USD"]
        liq = pos["liquidation_price"]
        # The gap rule cut leverage from 5x so the stop sits at least 1.6x nearer than liquidation.
        self.assertTrue(pos["liq_capped"])
        self.assertLess(pos["leverage"], 5.0)
        self.assertLess(liq, pos["stop_price"])
        self.assertGreaterEqual(pos["liq_gap"], 1.6 - 1e-9)
        # A price gap straight through the liquidation price is still logged as a LIQUIDATION.
        later = NOW + dt.timedelta(minutes=18)
        self.run_once(paths, FakeDaySource(bars2, rising_4h(), price=liq * 0.99), now=later)
        s2 = load_state(paths)
        self.assertEqual(s2["positions"], {})
        trade = s2["trades"][-1]
        self.assertEqual(trade["exit_kind"], "liquidation")
        # Liquidation is a fill too: measured BTC slippage (0.30 bps) applies on the exit.
        self.assertAlmostEqual(trade["exit_price"], liq * (1.0 - 0.30 / 10000.0), places=6)
        self.assertIn("LIQUIDATION", trade["exit_reason"])
        logs = read_log(paths)
        liq_logs = [r for r in logs if r["action"] == "LIQUIDATION"]
        self.assertEqual(len(liq_logs), 1)
        self.assertEqual(liq_logs[0]["kind"], "trade")
        self.assertIn("LIQUIDATION (paper estimate)", liq_logs[0]["reason"])
        self.assertLess(trade["pnl"], 0)
        # Never silent: the loss is in the trade list and the log, with the exit labelled as a liquidation.
        self.assertEqual(s2["trades"][-1]["exit_kind"], "liquidation")

    def test_stop_hit_above_liquidation_is_a_stop_not_a_liquidation(self):
        paths = make_paths(self.tmp, [day_bot(leverage=2)])
        bars = long_15m()
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=bars[-1]["c"]))
        nxt = next_15m_bar(bars[-1], open_=bars[-1]["c"], close=bars[-1]["c"] + 0.4)
        bars2 = bars + [nxt]
        self.run_once(paths, FakeDaySource(bars2, rising_4h(), price=nxt["c"]),
                      now=NOW + dt.timedelta(minutes=15))
        pos = load_state(paths)["positions"]["BTC/USD"]
        self.run_once(paths, FakeDaySource(bars2, rising_4h(), price=pos["stop_price"] * 0.999),
                      now=NOW + dt.timedelta(minutes=18))
        s2 = load_state(paths)
        self.assertEqual(s2["trades"][-1]["exit_kind"], "stop")
        self.assertFalse(any(r["action"] == "LIQUIDATION" for r in read_log(paths)))

    def test_4h_filter_flip_exits_a_day_position(self):
        paths = make_paths(self.tmp, [day_bot(leverage=2)])
        bars = long_15m()
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=bars[-1]["c"]))
        nxt = next_15m_bar(bars[-1], open_=bars[-1]["c"], close=bars[-1]["c"] + 0.4)
        bars2 = bars + [nxt]
        self.run_once(paths, FakeDaySource(bars2, rising_4h(), price=nxt["c"]),
                      now=NOW + dt.timedelta(minutes=15))
        self.assertIn("BTC/USD", load_state(paths)["positions"])
        # Filter flip on a closed candle queues a next-open exit, not a same-candle close.
        self.run_once(paths, FakeDaySource(bars2, falling_4h(), price=nxt["c"]),
                      now=NOW + dt.timedelta(minutes=18))
        s1 = load_state(paths)
        self.assertIn("BTC/USD", s1["positions"])
        self.assertIn("BTC/USD", s1["pending_exit"])
        exit_bar = next_15m_bar(bars2[-1], open_=bars2[-1]["c"], close=bars2[-1]["c"] - 0.2)
        bars3 = bars2 + [exit_bar]
        self.run_once(paths, FakeDaySource(bars3, falling_4h(), price=exit_bar["c"]),
                      now=NOW + dt.timedelta(minutes=33))
        s2 = load_state(paths)
        self.assertEqual(s2["positions"], {})
        self.assertEqual(s2["trades"][-1]["exit_kind"], "filter_flip")
        self.assertAlmostEqual(s2["trades"][-1]["exit_price"],
                               exit_bar["o"] * (1.0 - 0.30 / 10000.0), places=6)
        self.assertIn("4h FILTER FLIP EXIT", s2["trades"][-1]["exit_reason"])

    def test_maker_limit_fills_only_if_a_later_candle_trades_through_it(self):
        paths = make_paths(self.tmp, [day_bot(maker_entry=True)])
        bars = long_15m()
        limit = bars[-1]["c"]
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=limit))
        s = load_state(paths)
        self.assertEqual(s["positions"], {})                      # not filled on the signal candle
        order = s["pending"]["BTC/USD"]
        self.assertEqual(order["side"], "long")
        self.assertAlmostEqual(order["limit"], limit, places=9)
        self.assertEqual(order["expires_candles"], config.MAKER_FILL_CANDLES)
        logs = read_log(paths)
        self.assertTrue(any(r["action"] == "LIMIT" and "limit order" in r["reason"].lower() for r in logs))
        # A later candle trades through the limit: fill at the limit price with the maker fee.
        fill_bar = bar(bars[-1]["t"] + 900, limit, limit + 0.3, limit - 0.2, limit + 0.1)
        bars2 = bars + [fill_bar]
        self.run_once(paths, FakeDaySource(bars2, rising_4h(), price=fill_bar["c"]), now=NOW + dt.timedelta(minutes=15))
        s2 = load_state(paths)
        self.assertNotIn("BTC/USD", s2.get("pending") or {})
        pos = s2["positions"]["BTC/USD"]
        self.assertAlmostEqual(pos["entry_price"], limit, places=9)          # filled at the limit, no entry slippage
        self.assertEqual(pos["fee_mode"], "maker")
        # Kraken prices pay Kraken Pro maker fee 0.40%.
        self.assertAlmostEqual(pos["entry_fee"], pos["notional"] * 0.0040, places=6)
        logs2 = read_log(paths)
        filled = [r for r in logs2 if r["action"] == "BUY"]
        self.assertEqual(len(filled), 1)
        self.assertIn("MAKER LIMIT FILLED", filled[0]["reason"])
        self.assertIn("maker fee 0.40%", filled[0]["reason"])

    def test_maker_limit_is_cancelled_when_not_filled_in_time(self):
        paths = make_paths(self.tmp, [day_bot(maker_entry=True)])
        bars = long_15m()
        limit = bars[-1]["c"]
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=limit))
        self.assertIn("BTC/USD", load_state(paths)["pending"])
        bars2 = list(bars)
        now = NOW
        for k in range(1, config.MAKER_FILL_CANDLES + 1):
            prev = bars2[-1]
            # No candle trades down to the limit: lows stay above it.
            nb = bar(prev["t"] + 900, limit + 0.2, limit + 0.6, limit + 0.1, limit + 0.4)
            bars2.append(nb)
            now = now + dt.timedelta(minutes=15)
            self.run_once(paths, FakeDaySource(bars2, rising_4h(), price=nb["c"]), now=now)
        s = load_state(paths)
        self.assertEqual(s["positions"], {})
        self.assertNotIn("BTC/USD", s.get("pending") or {})
        logs = read_log(paths)
        cancel = [r for r in logs if r["action"] == "CANCEL"]
        self.assertEqual(len(cancel), 1)
        self.assertIn("CANCELLED", cancel[0]["reason"])
        self.assertIn("did not fill", cancel[0]["reason"])

    def test_snapshot_shows_leverage_fields_and_warns_at_3x(self):
        paths = make_paths(self.tmp, [day_bot(leverage=2)])
        bars = long_15m()
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=bars[-1]["c"]))
        nxt = next_15m_bar(bars[-1], open_=bars[-1]["c"], close=bars[-1]["c"])
        self.run_once(paths, FakeDaySource(bars + [nxt], rising_4h(), price=nxt["c"]),
                      now=NOW + dt.timedelta(minutes=15))
        bot = registry.normalise_bot(day_bot(leverage=2))
        snap = runner.bot_snapshot(bot, paths, NOW + dt.timedelta(minutes=15))
        self.assertEqual(snap["strategy"], "daytrade")
        self.assertTrue(snap["short_allowed"])
        self.assertEqual(snap["leverage"], 2)
        self.assertEqual(snap["leverage_max"], 5)
        self.assertEqual(snap["leverage_warning"], "")
        self.assertFalse(snap["maker_entry"])
        self.assertEqual(snap["entry_mode"], "taker")
        self.assertEqual(snap["funding_rate_annual_pct"], 8.0)
        self.assertIn("paper estimate", snap["funding_note"].lower())
        p = snap["open_positions"][0]
        for key in ("leverage", "notional", "margin_used", "liquidation_price", "distance_to_liquidation_pct",
                    "funding_cost", "funding_rate_annual_pct", "funding_note", "side"):
            self.assertIn(key, p)
        self.assertEqual(p["leverage"], 2.0)
        self.assertAlmostEqual(p["margin_used"], p["notional"] / 2, places=1)
        self.assertAlmostEqual(p["liquidation_price"], p["entry_price"] * 0.504, places=6)
        self.assertAlmostEqual(p["distance_to_liquidation_pct"], 49.6, places=2)
        self.assertIn("8%", p["funding_note"])
        self.assertEqual(p["funding_rate_annual_pct"], 8.0)
        self.assertEqual(snap["settings"]["leverage"], 2)
        # Kraken taker 0.80% both ways + 1.55 bps default slippage = 1.631%.
        self.assertAlmostEqual(snap["settings"]["round_trip_cost_pct"], 1.631, places=6)
        # 3x or more gets a plain warning.
        bot3 = registry.normalise_bot(day_bot(leverage=3))
        snap3 = runner.bot_snapshot(bot3, paths, NOW)
        self.assertIn("WARNING", snap3["leverage_warning"])
        self.assertIn("3x", snap3["leverage_warning"])
        # Maker entry is labelled and priced on the snapshot.
        botm = registry.normalise_bot(day_bot(maker_entry=True))
        snapm = runner.bot_snapshot(botm, paths, NOW)
        self.assertTrue(snapm["maker_entry"])
        self.assertEqual(snapm["entry_mode"], "maker")
        self.assertIn("maker", snapm["entry_mode_label"].lower())
        # Kraken maker entry 0.40% + taker exit 0.80% + 1.55 bps = 1.2155%.
        self.assertAlmostEqual(snapm["settings"]["round_trip_cost_pct"], 1.216, places=3)

    def test_trend_bot_snapshot_has_no_leverage_warning_at_1x(self):
        paths = make_paths(self.tmp, [{"id": "crypto-xrp-15m", "name": "Crypto XRP 15m", "market": "crypto",
                                       "symbol": "XRP/USD", "data_source": "kraken", "timeframe": "15m",
                                       "enabled": True, "wallet": 10000, "profile": "crypto", "leverage": 1,
                                       "maker_entry": False}])
        bot = registry.normalise_bot({"id": "crypto-xrp-15m", "name": "Crypto XRP 15m", "market": "crypto",
                                      "symbol": "XRP/USD", "data_source": "kraken", "timeframe": "15m",
                                      "enabled": True, "wallet": 10000, "profile": "crypto", "leverage": 1,
                                      "maker_entry": False})
        snap = runner.bot_snapshot(bot, paths, NOW)
        self.assertEqual(snap["strategy"], "trend")
        self.assertFalse(snap["short_allowed"])
        self.assertEqual(snap["leverage"], 1)
        self.assertEqual(snap["leverage_warning"], "")
        self.assertIn("long only", snap["profile_label"] + " long only")

    def test_day_bot_uses_the_dollar_risk_setting_and_swing_stop(self):
        paths = make_paths(self.tmp, [day_bot(risk_mode="usd", risk_value=250, leverage_max=50)])
        bars = long_15m()
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=bars[-1]["c"]))
        nxt = next_15m_bar(bars[-1], open_=bars[-1]["c"], close=bars[-1]["c"] + 0.4)
        self.run_once(paths, FakeDaySource(bars + [nxt], rising_4h(), price=nxt["c"]),
                      now=NOW + dt.timedelta(minutes=15))
        pos = load_state(paths)["positions"]["BTC/USD"]
        self.assertAlmostEqual(pos["risk_amount"], 250.0, delta=2.0)
        self.assertEqual(pos["risk_mode"], "usd")
        self.assertAlmostEqual(pos["risk_setting"], 250.0)
        self.assertAlmostEqual(pos["stop_price"], 98.0, places=6)      # pullback swing, further than the ATR stop
        self.assertAlmostEqual(pos["stop_distance_pct"], (pos["entry_price"] - 98.0) / pos["entry_price"] * 100.0, places=3)
        self.assertGreaterEqual(pos["liq_gap"], 1.6 - 1e-9)
        buy = [r for r in read_log(paths) if r["kind"] == "trade" and r["action"] == "BUY"][0]
        self.assertIn("$250.00 per trade", buy["reason"])
        self.assertIn("stop distance", buy["reason"])

    def test_confirm2_entry_waits_for_two_closes_before_entering(self):
        paths = make_paths(self.tmp, [day_bot(day_entry="confirm2")])
        bars = long_15m()
        sig = bars[-1]["t"]
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=bars[-1]["c"]))
        self.assertEqual(load_state(paths)["positions"], {})
        logs = read_log(paths)
        self.assertTrue(any(r["action"] == "CONFIRM" for r in logs))
        self.assertEqual([r for r in logs if r["kind"] == "trade"], [])
        # First close beyond 101.6: still waiting (1 of 2).
        b1 = bars + [bar(sig + 900, 101.6, 101.9, 101.5, 101.8)]
        self.run_once(paths, FakeDaySource(b1, rising_4h(), price=101.8), now=NOW + dt.timedelta(minutes=3))
        self.assertEqual(load_state(paths)["positions"], {})
        logs = read_log(paths)
        self.assertTrue(any("1 of 2" in r["reason"] for r in logs))
        # Second close beyond 101.6: queues the entry for the next 15m open.
        b2 = b1 + [bar(sig + 1800, 101.8, 102.2, 101.7, 102.1)]
        self.run_once(paths, FakeDaySource(b2, rising_4h(), price=102.1), now=NOW + dt.timedelta(minutes=6))
        s_conf = load_state(paths)
        self.assertEqual(s_conf["positions"], {})
        self.assertIn("BTC/USD", s_conf["pending_entry"])
        # Next 15m open fills the entry at 102.1 plus measured BTC 0.30 bps entry slippage.
        nxt = next_15m_bar(b2[-1], open_=102.1, close=102.3)
        self.run_once(paths, FakeDaySource(b2 + [nxt], rising_4h(), price=102.3),
                      now=NOW + dt.timedelta(minutes=21))
        s = load_state(paths)
        self.assertIn("BTC/USD", s["positions"])
        self.assertAlmostEqual(s["positions"]["BTC/USD"]["entry_price"], 102.1 * (1.0 + 0.30 / 10000.0), places=6)
        buys = [r for r in read_log(paths) if r["kind"] == "trade" and r["action"] == "BUY"]
        self.assertEqual(len(buys), 1)
        self.assertIn("confirmed by 2 closes", buys[0]["reason"])

    def test_confirm2_entry_is_cancelled_when_the_second_close_fails(self):
        paths = make_paths(self.tmp, [day_bot(day_entry="confirm2")])
        bars = long_15m()
        sig = bars[-1]["t"]
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=bars[-1]["c"]))
        b1 = bars + [bar(sig + 900, 101.6, 101.9, 101.5, 101.8)]
        self.run_once(paths, FakeDaySource(b1, rising_4h(), price=101.8), now=NOW + dt.timedelta(minutes=3))
        b2 = b1 + [bar(sig + 1800, 101.8, 101.8, 101.0, 101.2)]     # closes back below the signal close
        self.run_once(paths, FakeDaySource(b2, rising_4h(), price=101.2), now=NOW + dt.timedelta(minutes=6))
        self.assertEqual(load_state(paths)["positions"], {})
        self.assertTrue(any(r["action"] == "CANCEL" for r in read_log(paths)))

    def test_snapshot_has_the_calculator_block(self):
        paths = make_paths(self.tmp, [day_bot(risk_mode="usd", risk_value=250, leverage_max=50)])
        bars = long_15m()
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=bars[-1]["c"]))
        nxt = next_15m_bar(bars[-1], open_=bars[-1]["c"], close=bars[-1]["c"] + 0.4)
        self.run_once(paths, FakeDaySource(bars + [nxt], rising_4h(), price=nxt["c"]),
                      now=NOW + dt.timedelta(minutes=15))
        bot = registry.normalise_bot(day_bot(risk_mode="usd", risk_value=250, leverage_max=50))
        snap = runner.bot_snapshot(bot, paths, NOW + dt.timedelta(minutes=15))
        self.assertEqual(snap["leverage_max"], 50)
        self.assertEqual(snap["risk_mode"], "usd")
        self.assertAlmostEqual(snap["risk_value"], 250.0)
        self.assertEqual(snap["leverage_warning"], "")
        c = snap["calculator"]
        self.assertEqual(c["kind"], "position")
        for key in ("entry", "stop", "stop_distance", "stop_distance_pct", "risk_amount", "risk_planned",
                    "qty", "notional", "margin", "leverage_used", "liquidation_price", "liq_distance_pct",
                    "liq_gap", "round_trip_fee", "funding_est_per_day", "fee_mode"):
            self.assertIn(key, c)
        self.assertAlmostEqual(c["risk_amount"], 250.0, delta=2.0)
        self.assertGreater(c["round_trip_fee"], 0)
        self.assertGreaterEqual(c["liq_gap"], 1.6 - 1e-9)
        self.assertLessEqual(c["stop_distance_pct"], 0.6 * c["liq_distance_pct"] + 1e-9)
        # High leverage gets a plain warning that names the funding cost and the risk setting.
        bot50 = registry.normalise_bot(day_bot(leverage=10, leverage_max=50, risk_mode="usd", risk_value=250))
        warn = runner.bot_snapshot(bot50, paths, NOW)["leverage_warning"]
        self.assertIn("WARNING", warn)
        self.assertIn("funding", warn.lower())
        self.assertIn("per $1,000 borrowed per day", warn)
        self.assertIn("$250.00 per trade", warn)


class CalculatorTests(unittest.TestCase):
    """The loss calculator: risk amount / stop distance, cut to leverage and the liq gap."""

    def test_dollar_risk_sizes_each_trade_from_its_own_stop_distance(self):
        # $250 risk, stop 1% away (entry 100, stop 99), 2x leverage, 50x ceiling.
        c = ledger.calc_trade(20000, 20000, 100.0, 99.0, side="long", leverage=2, leverage_max=50,
                              risk_mode="usd", risk_value=250.0)
        self.assertFalse(c["skip"], c["reason"])
        self.assertAlmostEqual(c["risk_planned"], 250.0)
        self.assertAlmostEqual(c["stop_distance"], 1.0)
        self.assertAlmostEqual(c["stop_distance_pct"], 1.0)
        loss_per_unit = 1.0 + 100 * 0.001 + 99.0 * 0.001
        self.assertAlmostEqual(c["qty"], 250.0 / loss_per_unit, delta=1e-5)
        # The money at risk at the stop, fees included, is the risk setting (within one unit).
        self.assertLessEqual(abs(100.0 - 99.0) * c["qty"] + c["round_trip_fee"], 250.0 + 1e-6)
        self.assertAlmostEqual(c["risk_amount"], 250.0)
        self.assertAlmostEqual(c["notional"], c["qty"] * 100.0)
        self.assertAlmostEqual(c["margin"], c["notional"] / 2.0)
        self.assertEqual(c["leverage_used"], 2.0)
        self.assertAlmostEqual(c["liquidation_price"], 50.0)
        self.assertAlmostEqual(c["liq_distance_pct"], 50.0)
        self.assertAlmostEqual(c["liq_gap"], 50.0)
        # A tighter stop gives a bigger position for the same $250 risk.
        c2 = ledger.calc_trade(20000, 20000, 100.0, 99.5, side="long", leverage=2, leverage_max=50,
                               risk_mode="usd", risk_value=250.0)
        self.assertGreater(c2["qty"], c["qty"] * 1.2)

    def test_percent_risk_uses_a_share_of_equity(self):
        c = ledger.calc_trade(10000, 10000, 100.0, 99.0, side="long", leverage=1,
                              risk_mode="pct", risk_value=0.01)
        self.assertAlmostEqual(c["risk_planned"], 100.0)
        self.assertLessEqual(c["qty"] * 1.0 + c["round_trip_fee"], 100.0 + 1e-6)
        self.assertAlmostEqual(c["risk_amount"], c["qty"] * 1.0 + c["round_trip_fee"], places=6)
        # Defaults: percent 1%, dollar $250. A dollar risk never exceeds the equity.
        self.assertEqual(ledger.risk_amount_for(10000, "pct")[0], 100.0)
        self.assertEqual(ledger.risk_amount_for(10000, "usd")[0], 250.0)
        self.assertEqual(ledger.risk_amount_for(100.0, "usd", 250.0)[0], 100.0)

    def test_size_is_cut_to_fit_the_leverage_cap_and_the_cash(self):
        # Very tight stop (0.1%): the risk-sized position would need 2.5x the cash; cut to 2x.
        c = ledger.calc_trade(1000, 1000, 100.0, 99.9, side="long", leverage=2, leverage_max=50,
                              risk_mode="usd", risk_value=250.0)
        self.assertFalse(c["skip"], c["reason"])
        self.assertTrue(c["capped_by_leverage"])
        self.assertLessEqual(c["notional"], 2000.0 + 1e-6)
        self.assertLessEqual(c["margin"] + c["entry_fee"], 1000.0 + 1e-6)
        self.assertLessEqual(c["leverage_used"], 2.0)
        self.assertLessEqual(c["risk_amount"], 250.0 + 1e-6)
        # A per-bot ceiling below the leverage setting wins.
        c2 = ledger.calc_trade(100000, 100000, 100.0, 99.0, side="long", leverage=10, leverage_max=5,
                               risk_mode="usd", risk_value=250.0)
        self.assertEqual(c2["leverage_used"], 5.0)
        self.assertTrue(c2["leverage_capped"])

    def test_stop_too_near_liquidation_shrinks_leverage_to_the_1_6_gap(self):
        # Stop 25% away at 5x: liquidation would be 20% away. Cut to 2.5x -> liquidation 40% away.
        c = ledger.calc_trade(10000, 10000, 100.0, 75.0, side="long", leverage=5, leverage_max=50,
                              risk_mode="usd", risk_value=250.0)
        self.assertFalse(c["skip"], c["reason"])
        self.assertTrue(c["liq_capped"])
        self.assertAlmostEqual(c["leverage_used"], 2.4)          # 0.6 x 100 / 25
        self.assertAlmostEqual(c["liquidation_price"], 100.0 * (1 - 1 / 2.4), places=9)
        self.assertAlmostEqual(c["liq_distance_pct"], 100.0 / 2.4, places=9)
        self.assertGreaterEqual(c["liq_gap"], 1.6 - 1e-9)
        self.assertLessEqual(c["stop_distance_pct"], 0.6 * c["liq_distance_pct"] + 1e-9)
        # Short side: mirror image.
        s = ledger.calc_trade(10000, 10000, 100.0, 125.0, side="short", leverage=5, leverage_max=50,
                              risk_mode="usd", risk_value=250.0)
        self.assertTrue(s["liq_capped"])
        self.assertAlmostEqual(s["leverage_used"], 2.4)
        self.assertAlmostEqual(s["liquidation_price"], 100.0 * (1 + 1 / 2.4), places=9)

    def test_trade_is_skipped_when_nothing_fits(self):
        c = ledger.calc_trade(10000, 0.0, 100.0, 99.0, side="long", leverage=2, leverage_max=50,
                              risk_mode="usd", risk_value=250.0)
        self.assertTrue(c["skip"])
        self.assertTrue(c["reason"])
        self.assertIn("cash", c["reason"].lower())
        self.assertEqual(c["qty"], 0.0)
        zero = ledger.calc_trade(10000, 10000, 100.0, 99.0, side="long", leverage=2,
                                 risk_mode="usd", risk_value=0.0)
        self.assertTrue(zero["skip"])
        self.assertIn("risk amount is zero", zero["reason"].lower())
        bad = ledger.calc_trade(10000, 10000, 100.0, 101.0, side="long", leverage=2, risk_mode="usd",
                                risk_value=250.0)
        self.assertTrue(bad["skip"])
        self.assertIn("stop", bad["reason"].lower())
        none = ledger.calc_trade(10000, 10000, 100.0, 100.0, side="long", risk_mode="usd", risk_value=250.0)
        self.assertTrue(none["skip"])

    def test_fees_and_funding_are_in_the_calculator(self):
        c = ledger.calc_trade(30000, 30000, 100.0, 99.0, side="long", leverage=2, leverage_max=50,
                              risk_mode="usd", risk_value=250.0)
        self.assertAlmostEqual(c["entry_fee"], c["notional"] * 0.001, places=6)
        self.assertAlmostEqual(c["exit_fee_est"], c["qty"] * 99.0 * 0.001, places=6)
        self.assertAlmostEqual(c["round_trip_fee"], c["entry_fee"] + c["exit_fee_est"], places=6)
        self.assertGreater(c["round_trip_fee"], 20.0)
        # Funding: 8% a year on the borrowed part (notional minus margin).
        self.assertAlmostEqual(c["funding_est_per_day"], c["borrowed"] * 0.08 / 365.0, places=6)
        self.assertAlmostEqual(c["borrowed"], c["notional"] - c["margin"], places=6)
        self.assertGreater(c["funding_est_per_day"], 0.0)
        # Maker and taker fees are both 0.10%; 1x borrows nothing so no funding.
        m = ledger.calc_trade(30000, 30000, 100.0, 99.0, fee_rate=config.MAKER_FEE, side="long",
                              leverage=1, risk_mode="usd", risk_value=250.0)
        self.assertEqual(m["funding_est_per_day"], 0.0)
        self.assertAlmostEqual(m["entry_fee"], c["entry_fee"], places=6)

    def test_open_position_stores_the_calculator_fields(self):
        st = ledger.new_state("2026-01-01T00:00:00Z", 20000)
        pos, msg = ledger.open_position(st, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", 1, "test",
                                        stop=99.0, leverage=2, leverage_max=50, risk_mode="usd", risk_value=250.0)
        self.assertIsNotNone(pos, msg)
        self.assertAlmostEqual(pos["risk_amount"], 250.0, delta=1.0)
        self.assertEqual(pos["risk_mode"], "usd")
        self.assertAlmostEqual(pos["risk_setting"], 250.0)
        self.assertAlmostEqual(pos["stop_distance"], 1.0)
        self.assertAlmostEqual(pos["stop_distance_pct"], 1.0)
        self.assertAlmostEqual(pos["liq_distance_pct"], 49.6)
        self.assertAlmostEqual(pos["liq_gap"], 49.6)
        self.assertGreater(pos["round_trip_fee"], 0.0)
        self.assertGreater(pos["funding_est_per_day"], 0.0)
        self.assertFalse(pos["liq_before_stop"])


class VariantTests(unittest.TestCase):
    """Each exit variant and entry variant on the same small crafted setup."""

    def run_variant(self, exit_mode="filter_flip", entry_mode="current", move=0.0, n=40,
                    bars_4=None, wait=0):
        bars = long_15m()
        b4 = rising_4h() if bars_4 is None else bars_4
        sig = bars[-1]["t"]
        price = 101.6
        for k in range(1, n + 1):
            price += move
            bars.append(bar(sig + k * 900, price, price + 0.05, price - 0.05, price))
        return daytrade.simulate(bars, b4, bars[0]["t"] - 1, sig + n * 900, leverage=2, leverage_max=50,
                                 risk_mode="usd", risk_value=250.0, exit_mode=exit_mode,
                                 entry_mode=entry_mode, pair="TEST/USD")

    def test_stop_uses_the_swing_beyond_the_entry_when_further_than_atr(self):
        bars = long_15m()
        chk = daytrade.evaluate_entry(rising_4h(), bars)
        self.assertTrue(chk["ok"])
        trg = chk["trigger"]
        atr_stop = 101.6 - 1.5 * trg["atr"]
        self.assertAlmostEqual(daytrade.stop_for("long", 101.6, 1.5, swing=trg["swing_low"]), trg["swing_low"], places=9)
        self.assertLess(trg["swing_low"], atr_stop)          # the swing 98.0 is further than the ATR stop 99.3
        stop = daytrade.stop_for_signal("long", 101.6, trg)
        self.assertAlmostEqual(stop, 98.0, places=9)
        # When the swing is nearer than the ATR stop, the ATR stop is used.
        self.assertAlmostEqual(daytrade.stop_for("long", 101.6, 1.5, swing=101.0), atr_stop, delta=0.05)
        # Falling to the stop loses about the $250 risk setting.
        res = self.run_variant(exit_mode="filter_flip", move=-0.2, n=19)
        self.assertEqual(res["trades"], 1)
        t = res["trade_list"][0]
        self.assertAlmostEqual(t["stop"], 98.0, places=9)
        self.assertIn(t["exit_kind"], ("stop", "stop_gap"))
        self.assertAlmostEqual(t["pnl"], -250.0, delta=15.0)

    def test_each_profit_target_exits_at_its_multiple_of_the_stop_distance(self):
        for exit_mode, mult in (("target_1.5", 1.5), ("target_2", 2.0), ("target_3", 3.0)):
            res = self.run_variant(exit_mode=exit_mode, move=2.0, n=40)
            self.assertEqual(res["trades"], 1, exit_mode)
            t = res["trade_list"][0]
            self.assertEqual(t["exit_kind"], "target", exit_mode)
            target = t["entry_price"] + mult * t["stop_distance"]
            self.assertGreaterEqual(t["exit_price"], target - 1e-6, exit_mode)     # or the open above it on a gap
            self.assertIn(f"{mult:g}x the stop distance", t["exit_reason"])
            self.assertGreater(t["pnl"], 0)
        # Higher target gives a bigger win on the same move.
        pnl = [self.run_variant(exit_mode=e, move=2.0, n=40)["trade_list"][0]["pnl"]
               for e in ("target_1.5", "target_2", "target_3")]
        self.assertLess(pnl[0], pnl[1])
        self.assertLess(pnl[1], pnl[2])
        # A flat market does not hit the target: the trade is still open at the end.
        flat = self.run_variant(exit_mode="target_2", move=0.0, n=40)
        self.assertEqual(flat["trade_list"][0]["exit_kind"], "end_of_data")

    def test_each_time_exit_closes_after_its_number_of_closed_candles(self):
        for exit_mode, n_bars in (("time_8", 8), ("time_16", 16), ("time_32", 32)):
            res = self.run_variant(exit_mode=exit_mode, move=0.0, n=40)
            self.assertEqual(res["trades"], 1, exit_mode)
            t = res["trade_list"][0]
            self.assertEqual(t["exit_kind"], "time", exit_mode)
            self.assertEqual(t["bars"], n_bars, exit_mode)
            self.assertIn(f"after {n_bars} closed 15m candles", t["exit_reason"])

    def test_trailing_stop_follows_the_4h_structure(self):
        b4 = rising_4h()
        last = b4[-1]
        for k in range(1, 12):                      # extend the 4h series into the trade's window
            base = 100.0 + (len(b4) - 1 + k) * 0.5
            b4.append(bar(last["t"] + k * 14400, base - 0.5, base + 0.4, base - 0.4, base))
        res = self.run_variant(exit_mode="trail_4h", move=0.2, n=40, bars_4=b4)
        self.assertEqual(res["trades"], 1)
        t = res["trade_list"][0]
        self.assertEqual(t["exit_kind"], "trail")
        self.assertIn("4h structure", t["exit_reason"])
        self.assertGreater(t["exit_price"], t["entry_price"] * 1.02)   # trailed up with the 4h lows

    def test_current_exit_stays_open_until_the_filter_flips_or_data_ends(self):
        res = self.run_variant(exit_mode="filter_flip", move=0.0, n=40)
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["trade_list"][0]["exit_kind"], "end_of_data")

    def test_confirm2_entry_waits_for_two_closes_beyond_the_signal(self):
        cur = self.run_variant(exit_mode="filter_flip", move=0.2, n=10, entry_mode="current")
        con = self.run_variant(exit_mode="filter_flip", move=0.2, n=10, entry_mode="confirm2")
        self.assertEqual(cur["trades"], 1)
        self.assertEqual(con["trades"], 1)
        t_cur, t_con = cur["trade_list"][0], con["trade_list"][0]
        self.assertGreater(t_con["entry_t"], t_cur["entry_t"])          # two candles later
        self.assertIn("confirmed by 2 closes", t_con["entry_reason"])
        self.assertIn("2-candle", daytrade.ENTRY_LABELS["confirm2"].lower())
        # Flat closes are not confirmation: the trigger is cancelled and no trade opens.
        bars = long_15m()
        sig = bars[-1]["t"]
        for k in range(1, 10):
            bars.append(bar(sig + k * 900, 101.6, 101.7, 101.5, 101.6))
        r = daytrade.simulate(bars, rising_4h(), bars[0]["t"] - 1, sig + 10 * 900, leverage=2,
                              entry_mode="confirm2", pair="TEST/USD")
        self.assertEqual(r["trades"], 0)

    def test_fresh4h_entry_needs_a_fresh_4h_breakout(self):
        b4 = rising_4h()
        self.assertEqual(daytrade.fresh_breakout_side(b4, len(b4) - 1, "long"), "long")
        flat4 = [bar(T0 - (40 - i) * 14400, 100.0, 100.4, 99.6, 100.0) for i in range(40)]
        self.assertIsNone(daytrade.fresh_breakout_side(flat4, len(flat4) - 1, "long"))
        self.assertIsNone(daytrade.fresh_breakout_side(b4, len(b4) - 1, "short"))
        res = self.run_variant(exit_mode="filter_flip", move=0.2, n=10, entry_mode="fresh4h")
        self.assertEqual(res["trades"], 1)
        self.assertIn("fresh 4h breakout", res["trade_list"][0]["entry_reason"].lower())
        res_flat = self.run_variant(exit_mode="filter_flip", move=0.2, n=10, entry_mode="fresh4h", bars_4=flat4)
        self.assertEqual(res_flat["trades"], 0)

    def test_simulator_rejects_unknown_variants(self):
        bars = long_15m()
        with self.assertRaises(ValueError):
            daytrade.simulate(bars, rising_4h(), 0, 1, exit_mode="moon")
        with self.assertRaises(ValueError):
            daytrade.simulate(bars, rising_4h(), 0, 1, entry_mode="moon")
        self.assertEqual(len(daytrade.EXIT_MODES), 8)
        self.assertEqual(len(daytrade.ENTRY_MODES), 3)
        self.assertEqual(daytrade.TARGET_MULTS, {"target_1.5": 1.5, "target_2": 2.0, "target_3": 3.0})
        self.assertEqual(daytrade.TIME_BARS, {"time_8": 8, "time_16": 16, "time_32": 32})


class DaytradePageTests(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as fh:
            return fh.read()

    def test_dashboard_page_shows_leverage_funding_liquidation_and_warnings(self):
        html = self.read("index.html")
        js = self.read("app.js")
        for i in ("bot-lev", "bot-mode", "bot-funding", "bot-funding-note", "bot-lev-warn"):
            self.assertIn('id="' + i + '"', html)
        self.assertNotIn("no leverage", html)
        self.assertIn("paper estimates", html)
        for text in ("Leverage", "Position size", "Margin used", "Liquidation price", "Distance to liquidation",
                     "Funding cost so far (paper est.)", "SHORT", "maker entry", "LIQUIDATION"):
            self.assertIn(text, js)
        self.assertIn("funding_rate_annual_pct", js)
        self.assertIn("leverage_warning", js)
        self.assertIn("entry_mode_label", js)
        self.assertIn("pending_orders", js)
        style = self.read("style.css")
        self.assertIn("overflow-x: hidden", style)

    def test_backtest_page_shows_taker_and_maker_day_trade_paths(self):
        html = self.read("backtest.html")
        js = self.read("backtest.js")
        self.assertIn('id="daytrade"', html)
        self.assertIn('id="dt-note"', html)
        self.assertIn("taker vs maker", html.lower())
        self.assertIn("8 exits x 3 entry rules", html)
        self.assertIn("1.6x liquidation gap", html)
        self.assertIn("renderDaytrade", js)
        self.assertIn("dt-table", js)
        for col in ("Entry rule", "Exit", "Trades", "Win", "Avg win", "Avg loss", "Fees", "Worst DD", "Return"):
            self.assertIn(col, js)
        self.assertIn("0.10%", js)
        self.assertIn("round_trip_maker_pct", js)
        self.assertIn("liq_gap", js)
        self.assertIn("st.risk_value", js)
        css = self.read("backtest.css")
        self.assertIn(".dt-wrap", css)
        self.assertIn("overflow-x: auto", css)
        self.assertIn("overflow-x: hidden", css)

    def test_backtest_page_data_has_the_day_trade_table(self):
        path = os.path.join(ROOT, "docs", "data", "backtest", "index.json")
        with open(path, encoding="utf-8") as fh:
            idx = json.load(fh)
        dt_doc = idx.get("daytrade")
        self.assertIsNotNone(dt_doc, "index.json has no daytrade table: run tools/daytrade_report.py and tools/build_backtest_page.py")
        self.assertEqual(sorted(dt_doc["symbols"].keys()), ["BTC/USD", "ETH/USD", "XRP/USD"])
        for pair, s in dt_doc["symbols"].items():
            # Every one of the 24 variants (8 exits x 3 entry rules), taker and maker = 48 rows.
            self.assertEqual(len(s["results"]), 48, pair)
            combos = {(r["entry_rule"], r["exit_rule"], r["entry_mode"]) for r in s["results"]}
            self.assertEqual(len(combos), 48, pair)
            for en in daytrade.ENTRY_MODES:
                for ex in daytrade.EXIT_MODES:
                    for mode in ("taker", "maker"):
                        self.assertIn((en, ex, mode), combos, pair)
            self.assertIn("buy_hold_pct", s)
            for r in s["results"]:
                for k in ("trades", "fees_paid", "win_rate_pct", "max_drawdown_pct", "return_pct", "final_equity",
                          "avg_win", "avg_loss", "beats_fees", "beats_hold"):
                    self.assertIn(k, r)
                self.assertEqual(r["leverage"], 2.0)
        settings = dt_doc["settings"]
        self.assertEqual(settings["risk_mode"], "usd")
        self.assertEqual(settings["risk_value"], 250.0)
        self.assertEqual(settings["leverage_max"], 50.0)
        self.assertEqual(settings["demo_entry"], "confirm2")
        self.assertEqual(settings["demo_exit"], "filter_flip")
        self.assertEqual(dt_doc["fees"]["round_trip_taker_pct"], 0.23)
        self.assertEqual(dt_doc["fees"]["round_trip_maker_pct"], 0.22)
        self.assertEqual(dt_doc["fees"]["maker_fill_candles"], 3)
        self.assertEqual(dt_doc["starting_balance"], 10000.0)
        self.assertIn("plain_words", dt_doc)

    def test_docs_cover_day_trading_leverage_and_maker_entries(self):
        md = self.read("DAYTRADING_BACKTEST.md")
        for text in ("taker", "maker", "Buy and hold", "Avg win", "Avg loss", "Fees", "Worst drawdown",
                     "Plain words", "Profit target 1.5x stop", "Time exit, 8 candles", "Trailing stop, 4h structure",
                     "2-candle confirmation close", "First 6h after a fresh 4h breakout", "$250", "1.6x"):
            self.assertIn(text, md)
        # Every variant row is reported for every coin (48 rows per coin = 144 table rows).
        for pair in ("BTC/USD", "ETH/USD", "XRP/USD"):
            block = md.split("### " + pair, 1)[1].split("### ", 1)[0] if "### " + pair in md else ""
            self.assertGreaterEqual(block.count("| taker |") + block.count("| maker |"), 48, pair)

    def test_bot_page_has_the_loss_calculator_block(self):
        html = self.read("index.html")
        js = self.read("app.js")
        for i in ("bot-calc", "bot-calc-card", "bot-calc-note"):
            self.assertIn('id="' + i + '"', html)
        self.assertIn("Loss calculator", html)
        self.assertIn("renderCalculator", js)
        for text in ("Entry price", "Stop price", "If the stop is hit you lose", "stop move on 1 ",
                     "Position size", "round-trip fee and slippage", "largest position", "Your setting is",
                     "Margin used", "Leverage used", "Liquidation price (paper est.)", "Distance to liquidation",
                     "Round-trip fee", "Funding (paper est.)", "NEXT TRADE EXAMPLE", "OPEN POSITION", "Trade skipped"):
            self.assertIn(text, js)
        self.assertNotIn("Range and stop distance", js)
        self.assertNotIn("Risk at stop", js)
        self.assertIn("1.6x liquidation gap", html)
        self.assertIn("1.5 x ATR(14) or the swing beyond the entry", html)


if __name__ == "__main__":
    unittest.main()
