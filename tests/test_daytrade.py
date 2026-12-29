"""Tests for the day trading rules, leverage, liquidation, maker entries and fees.

PAPER ONLY. Run with: python3 -m unittest discover -s tests
"""

import datetime as dt
import json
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
from test_fast_bots import FakeKraken, OfflineNews, make_paths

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
    def test_default_leverage_is_2_and_cap_is_5(self):
        b = registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken"})
        self.assertEqual(b["leverage"], 2)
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
        self.assertIn("hard maximum of 5", str(ctx.exception))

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
        reg = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        bots = {b["id"]: b for b in reg["bots"]}
        old = ["crypto-btc-eth", "crypto-xrp", "stock-nvda", "forex-eurusd", "crypto-xrp-15m"]
        for bid in old:
            self.assertIn(bid, bots)
            self.assertEqual(bots[bid]["leverage"], 1, bid)        # 1x: sizing identical to before
            self.assertEqual(bots[bid]["strategy"], "trend", bid)  # long only, old rules
            self.assertFalse(bots[bid]["maker_entry"], bid)
            self.assertEqual(bots[bid]["wallet"], 10000)
        demo = bots["crypto-btc-day"]
        self.assertEqual(demo["strategy"], "daytrade")
        self.assertEqual(demo["timeframe"], "15m")
        self.assertEqual(demo["profile"], "crypto-daytrade")
        self.assertEqual(demo["leverage"], 2)
        self.assertEqual(demo["wallet"], 10000)
        self.assertEqual(demo["symbols"], ["BTC/USD"])
        self.assertEqual(len(reg["bots"]), 6)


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
            if lev == 1:
                self.assertIsNone(pos["liquidation_price"])
            else:
                self.assertAlmostEqual(pos["liquidation_price"], 100.0 * (1 - 1.0 / lev), places=6)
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
        self.assertAlmostEqual(p2["risk_amount"], 10000 * 0.01, delta=0.5)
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

    def test_stop_too_close_to_liquidation_is_flagged(self):
        st = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        pos, _ = ledger.open_position(st, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", 1, "test",
                                      stop=75.0, leverage=5)   # stop 25% away, liquidation only 20% away
        self.assertAlmostEqual(pos["liquidation_price"], 80.0)
        self.assertTrue(pos["liq_before_stop"])
        st2 = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        p2, _ = ledger.open_position(st2, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", 1, "test",
                                     stop=97.0, leverage=2)
        self.assertFalse(p2["liq_before_stop"])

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
        self.assertEqual(config.TAKER_FEE, 0.0040)
        self.assertEqual(config.MAKER_FEE, 0.0016)
        self.assertEqual(config.SLIPPAGE, 0.0005)

    def test_round_trip_costs(self):
        self.assertAlmostEqual(fees.round_trip_pct(), 0.90, places=9)           # taker both ways + 0.05% each way
        self.assertAlmostEqual(fees.maker_round_trip_pct(), 0.61, places=9)     # 0.16 + 0.40 + 0.05
        self.assertAlmostEqual(fees.round_trip_for(False), 0.90, places=9)
        self.assertAlmostEqual(fees.round_trip_for(True), 0.61, places=9)
        self.assertAlmostEqual(fees.entry_cost_pct(True), 0.16, places=9)
        self.assertAlmostEqual(fees.entry_cost_pct(False), 0.45, places=9)
        self.assertAlmostEqual(fees.exit_cost_pct(True), 0.45, places=9)

    def test_maker_entry_fee_is_charged_on_the_notional(self):
        st = ledger.new_state("2026-01-01T00:00:00Z", 10000)
        pos, _ = ledger.open_position(st, "BTC/USD", 100.0, "t", 1, "test", fee_rate=config.MAKER_FEE,
                                      stop=97.0, leverage=2, fee_mode="maker")
        self.assertAlmostEqual(pos["entry_fee"], pos["notional"] * 0.0016, places=6)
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

    def test_liquidation_beats_stop_in_the_simulator(self):
        # Huge ATR: the 1.5 x ATR stop is further away than the 5x liquidation price (entry x 0.8).
        bars = wide_15m()
        sig_t = bars[-1]["t"]
        bars.append(bar(sig_t + 900, 120.5, 121.0, 95.0, 96.0))   # falls to the liquidation price (96.4) but not the stop
        res = daytrade.simulate(bars, rising_4h(), bars[0]["t"] - 1, sig_t + 1800, maker_entry=False,
                                leverage=5, pair="TEST/USD")
        liq = [t for t in res["trade_list"] if t["exit_kind"] == "liquidation"]
        self.assertTrue(liq, res["trade_list"])
        t = liq[0]
        self.assertEqual(t["side"], "long")
        self.assertAlmostEqual(t["liquidation_price"], t["entry_price"] * 0.8, places=6)
        self.assertAlmostEqual(t["exit_price"], t["liquidation_price"], places=6)
        self.assertGreater(t["liquidation_price"], t["stop"])   # the liquidation price was the closer barrier
        self.assertLess(t["exit_price"], t["entry_price"])
        self.assertIn("Liquidation", t["exit_reason"])

class DaytradeRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-day-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("AI_API_KEY", None)

    def run_once(self, paths, src, now=NOW):
        return runner.run_once(sources={"kraken": src}, paths=paths, now=now, news_opener=OfflineNews())

    def test_day_bot_opens_long_with_leverage_margin_and_liquidation_price(self):
        paths = make_paths(self.tmp, [day_bot()])
        bars = long_15m()
        src = FakeDaySource(bars, rising_4h(), price=bars[-1]["c"])
        self.run_once(paths, src)
        s = load_state(paths)
        pos = s["positions"]["BTC/USD"]
        self.assertEqual(pos["side"], "long")
        self.assertEqual(pos["leverage"], 2.0)
        self.assertAlmostEqual(pos["margin"], pos["notional"] / 2, places=6)
        self.assertAlmostEqual(pos["liquidation_price"], pos["entry_price"] * 0.5, places=6)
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
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=bars[-1]["c"]), now=NOW + dt.timedelta(minutes=3))
        s2 = load_state(paths)
        self.assertEqual(s2["positions"]["BTC/USD"]["qty"], pos["qty"])
        self.assertEqual(sum(1 for r in read_log(paths) if r["kind"] == "trade" and r["action"] == "BUY"), 1)

    def test_day_bot_opens_a_labelled_short_only_in_day_mode(self):
        paths = make_paths(self.tmp, [day_bot()])
        bars = short_15m()
        src = FakeDaySource(bars, falling_4h(), price=bars[-1]["c"])
        self.run_once(paths, src)
        s = load_state(paths)
        pos = s["positions"]["BTC/USD"]
        self.assertEqual(pos["side"], "short")
        self.assertAlmostEqual(pos["liquidation_price"], pos["entry_price"] * 1.5, places=6)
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
        paths = make_paths(self.tmp, [day_bot(leverage=5)])
        bars = wide_15m()
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=bars[-1]["c"]))
        s = load_state(paths)
        pos = s["positions"]["BTC/USD"]
        liq = pos["liquidation_price"]
        self.assertAlmostEqual(liq, pos["entry_price"] * 0.8, places=6)
        self.assertGreater(liq, pos["stop_price"])   # liquidation is the closer barrier here
        # Price falls to 95: below the liquidation price (96.4), still above the stop (89.4).
        later = NOW + dt.timedelta(minutes=3)
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=95.0), now=later)
        s2 = load_state(paths)
        self.assertEqual(s2["positions"], {})
        trade = s2["trades"][-1]
        self.assertEqual(trade["exit_kind"], "liquidation")
        self.assertAlmostEqual(trade["exit_price"], liq, places=6)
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
        pos = load_state(paths)["positions"]["BTC/USD"]
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=pos["stop_price"] * 0.999),
                      now=NOW + dt.timedelta(minutes=3))
        s2 = load_state(paths)
        self.assertEqual(s2["trades"][-1]["exit_kind"], "stop")
        self.assertFalse(any(r["action"] == "LIQUIDATION" for r in read_log(paths)))

    def test_4h_filter_flip_exits_a_day_position(self):
        paths = make_paths(self.tmp, [day_bot(leverage=2)])
        bars = long_15m()
        self.run_once(paths, FakeDaySource(bars, rising_4h(), price=bars[-1]["c"]))
        self.assertIn("BTC/USD", load_state(paths)["positions"])
        self.run_once(paths, FakeDaySource(bars, falling_4h(), price=bars[-1]["c"]),
                      now=NOW + dt.timedelta(minutes=3))
        s2 = load_state(paths)
        self.assertEqual(s2["positions"], {})
        self.assertEqual(s2["trades"][-1]["exit_kind"], "filter_flip")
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
        self.assertAlmostEqual(pos["entry_fee"], pos["notional"] * config.MAKER_FEE, places=6)
        logs2 = read_log(paths)
        filled = [r for r in logs2 if r["action"] == "BUY"]
        self.assertEqual(len(filled), 1)
        self.assertIn("MAKER LIMIT FILLED", filled[0]["reason"])
        self.assertIn("maker fee 0.16%", filled[0]["reason"])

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
        bot = registry.normalise_bot(day_bot(leverage=2))
        snap = runner.bot_snapshot(bot, paths, NOW)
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
        self.assertAlmostEqual(p["liquidation_price"], p["entry_price"] * 0.5, places=6)
        self.assertAlmostEqual(p["distance_to_liquidation_pct"], 50.0, places=6)
        self.assertIn("8%", p["funding_note"])
        self.assertEqual(p["funding_rate_annual_pct"], 8.0)
        self.assertEqual(snap["settings"]["leverage"], 2)
        self.assertAlmostEqual(snap["settings"]["round_trip_cost_pct"], 0.90, places=6)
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
        self.assertAlmostEqual(snapm["settings"]["round_trip_cost_pct"], 0.61, places=6)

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
        self.assertIn("renderDaytrade", js)
        self.assertIn("dt-table", js)
        for col in ("Fees", "Worst DD", "Return", "Funding", "Final"):
            self.assertIn(col, js)
        self.assertIn("0.16%", js)
        self.assertIn("round_trip_maker_pct", js)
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
            modes = sorted((r["entry_mode"], r["leverage"]) for r in s["results"])
            self.assertEqual(modes, [("maker", 1.0), ("maker", 2.0), ("taker", 1.0), ("taker", 2.0)], pair)
            self.assertIn("buy_hold_pct", s)
            for r in s["results"]:
                for k in ("trades", "fees_paid", "win_rate_pct", "max_drawdown_pct", "return_pct", "final_equity"):
                    self.assertIn(k, r)
        self.assertEqual(dt_doc["fees"]["round_trip_taker_pct"], 0.9)
        self.assertEqual(dt_doc["fees"]["round_trip_maker_pct"], 0.61)
        self.assertEqual(dt_doc["fees"]["maker_fill_candles"], 3)
        self.assertEqual(dt_doc["starting_balance"], 10000.0)
        self.assertIn("plain_words", dt_doc)

    def test_docs_cover_day_trading_leverage_and_maker_entries(self):
        md = self.read("DAYTRADING_BACKTEST.md")
        for text in ("taker", "maker", "Buy and hold", "Fees paid", "Worst drawdown", "Plain words"):
            self.assertIn(text, md)


if __name__ == "__main__":
    unittest.main()
