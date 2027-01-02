"""Tests for the 4-week median day-rule paper test on Binance spot."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import data_sources  # noqa: E402
import daytrade  # noqa: E402
import ledger  # noqa: E402
import profiles  # noqa: E402
import registry  # noqa: E402
import strategies  # noqa: E402
import tools.paper_test_report as report  # noqa: E402

NOW = dt.datetime(2026, 12, 30, 10, 0, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())
ISO = NOW.strftime("%Y-%m-%dT%H:%M:%SZ")


class BinanceSourceTests(unittest.TestCase):
    def test_symbol_mapping_and_kline_parse_drops_open_candle(self):
        self.assertEqual(data_sources.binance_spot_symbol("BTC/USD"), "BTCUSDT")
        self.assertEqual(data_sources.binance_spot_symbol("XRP-USD"), "XRPUSDT")
        with self.assertRaises(data_sources.SourceError):
            data_sources.binance_spot_symbol("BTC/EUR")
        now = 1_700_000_000
        closed = [int(now - 900) * 1000, "1", "2", "0.5", "1.5", "10", int(now - 1) * 1000]
        open_bar = [int(now - 450) * 1000, "1.5", "2.5", "1", "2", "5", int(now + 450) * 1000]
        out = data_sources.parse_binance_klines([open_bar, closed], now, 15)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["c"], 1.5)
        self.assertEqual(out[0]["t"], now - 900)
        with self.assertRaises(data_sources.SourceError):
            data_sources.parse_binance_klines({"nope": 1}, now, 15)

    def test_binance_source_fetches_closed_candles_and_price(self):
        calls = []

        class FakeResp:
            def __init__(self, payload):
                self.payload = payload

            def read(self):
                return json.dumps(self.payload).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout=20):
            calls.append(req.full_url)
            if "klines" in req.full_url:
                now = TS
                return FakeResp([
                    [int(now - 900) * 1000, "10", "11", "9", "10.5", "1", int(now - 1) * 1000],
                    [int(now - 450) * 1000, "10.5", "12", "10", "11", "1", int(now + 450) * 1000],
                ])
            return FakeResp({"symbol": "BTCUSDT", "price": "123.45"})

        src = data_sources.BinanceSource(opener=opener, now=lambda: TS, sleep=lambda s: None)
        bars = src.candles("BTC/USD", 15)
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0]["c"], 10.5)
        self.assertEqual(src.price("BTC/USD"), 123.45)
        self.assertIn("data-api.binance.vision/api/v3/klines", calls[0])
        self.assertIn("BTCUSDT", calls[0])


class RegistryAndProfileTests(unittest.TestCase):
    def test_binance_source_is_allowed_for_crypto_and_rejected_for_stock(self):
        bot = registry.normalise_bot({"id": "b-bin", "market": "crypto", "symbol": "XRP/USD",
                                      "data_source": "binance", "timeframe": "15m"})
        self.assertEqual(bot["data_source"], "binance")
        # Crypto bots now default to measured per-symbol slippage (adds cost only).
        self.assertEqual(bot["slippage_mode"], "measured")
        explicit_none = registry.normalise_bot({"id": "b-bin2", "market": "crypto", "symbol": "XRP/USD",
                                                "data_source": "binance", "timeframe": "15m", "slippage_mode": "none"})
        self.assertEqual(explicit_none["slippage_mode"], "none")
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot({"id": "bad", "market": "stock", "symbol": "NVDA",
                                    "data_source": "binance", "timeframe": "1d"})
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot({"id": "bad2", "market": "crypto", "symbol": "BTC/USD",
                                    "slippage_mode": "magic"})

    def test_median_profile_matches_v0022_and_existing_day_profile_is_unchanged(self):
        med = profiles.get_profile("crypto-daytrade-median", "crypto", "15m")
        p = daytrade.params_from_profile(med)
        self.assertEqual(p, {"filter_ma": 70, "filter_slope_lb": 8, "breakout": 15, "pullback": 3,
                             "stop_atr": 1.5, "atr_period": 16, "confirm_candles": 3})
        old = daytrade.params_from_profile(profiles.get_profile("crypto-daytrade", "crypto", "15m"))
        self.assertEqual(old, {"filter_ma": 100, "filter_slope_lb": 5, "breakout": 20, "pullback": 3,
                               "stop_atr": 1.5, "atr_period": 14, "confirm_candles": 2})

    def test_pre_registered_bot_config(self):
        # Fixture of the former pre-registered median test bot. It was deleted from
        # the live registry on 2027-01-02 (see docs/PAPER_TEST_MEDIAN_DAY.md).
        raw = {
            "id": "crypto-day-median", "name": "Crypto Day Median (Binance)",
            "market": "crypto", "symbol": ["BTC/USD", "ETH/USD", "XRP/USD"],
            "data_source": "binance", "timeframe": "15m", "strategy": "daytrade",
            "profile": "crypto-daytrade-median", "day_entry": "confirm2", "day_exit": "filter_flip",
            "wallet": 10000, "duration_days": 28, "loss_cap_usd": None,
            "leverage": 1, "leverage_max": 1, "risk_mode": "usd", "risk_value": 250,
            "maker_entry": False, "slippage_mode": "measured", "enabled": True,
        }
        # Fixture only: the old day-trade strategy gate is bypassed for this deleted test bot.
        with mock.patch.object(strategies, "is_bot_available", return_value=True):
            bot = registry.normalise_bot(raw, 0)
        self.assertEqual(bot["symbols"], ["BTC/USD", "ETH/USD", "XRP/USD"])
        self.assertEqual(bot["market"], "crypto")
        self.assertEqual(bot["data_source"], "binance")
        self.assertEqual(bot["timeframe"], "15m")
        self.assertEqual(bot["strategy"], "daytrade")
        self.assertEqual(bot["profile"], "crypto-daytrade-median")
        self.assertEqual(bot["day_entry"], "confirm2")
        self.assertEqual(bot["day_exit"], "filter_flip")
        self.assertEqual(bot["wallet"], 10000.0)
        self.assertEqual(bot["duration_days"], 28.0)
        self.assertIsNone(bot["loss_cap_usd"])
        self.assertEqual(bot["leverage"], 1)
        self.assertEqual(bot["leverage_max"], 1)
        self.assertEqual(bot["risk_mode"], "usd")
        self.assertEqual(bot["risk_value"], 250.0)
        self.assertFalse(bot["maker_entry"])
        self.assertEqual(bot["slippage_mode"], "measured")
        self.assertTrue(bot["enabled"])
        live = registry.load_registry()
        self.assertNotIn("crypto-day-median", {b["id"] for b in live["bots"]})


class SlippageTests(unittest.TestCase):
    def test_measured_slippage_rate_and_trade_record(self):
        import runner
        bot = {"slippage_mode": "measured"}
        self.assertAlmostEqual(runner._slip_rate(bot, "BTC/USD"), 0.00003, places=10)
        self.assertAlmostEqual(runner._slip_rate(bot, "ETH/USD"), 0.000075, places=10)
        self.assertAlmostEqual(runner._slip_rate(bot, "XRP/USD"), 0.000155, places=10)
        self.assertAlmostEqual(runner._slip_rate(bot, "SOL/USD"), 0.000132, places=10)
        self.assertAlmostEqual(runner._slip_rate(bot, "ADA/USD"), 0.000155, places=10)
        self.assertEqual(runner._slip_rate({"slippage_mode": "none"}, "BTC/USD"), 0.0)
        state = ledger.new_state(ISO, 10000)
        pos, msg = ledger.open_position(state, "BTC/USD", 100.0, ISO, TS, "test", stop=95.0)
        self.assertIsNotNone(pos, msg)
        pos["entry_slippage_usd"] = 0.5
        pos["slippage_bps"] = 0.3
        trade, msg = ledger.close_position(state, "BTC/USD", 105.0, ISO, "filter_flip", "4h flip",
                                           slippage_usd=0.75, slippage_bps=0.3)
        self.assertIsNotNone(trade, msg)
        self.assertAlmostEqual(trade["entry_slippage_usd"], 0.5)
        self.assertAlmostEqual(trade["exit_slippage_usd"], 0.75)
        self.assertAlmostEqual(trade["slippage_usd"], 1.25)
        self.assertEqual(trade["slippage_bps"], 0.3)


class ReportTests(unittest.TestCase):
    def test_docs_and_report_contain_preregistration_and_required_fields(self):
        with open(os.path.join(ROOT, "docs", "PAPER_TEST_MEDIAN_DAY.md"), encoding="utf-8") as fh:
            text = fh.read()
        for phrase in ("Binance spot", "0.10% maker / 0.10% taker", "V0022", "Expected return",
                       "Expected trades per week", "Trades needed to reach the expected result",
                       "Kill criteria at week 2", "Fails on trade count", "docs/EXECUTION_EDGE.md"):
            self.assertIn(phrase, text)
        with open(os.path.join(ROOT, "docs", "PLATFORM.md"), encoding="utf-8") as fh:
            platform = fh.read()
        for phrase in ("data-api.binance.vision", "crypto-daytrade-median", "slippage_mode",
                       "PAPER_TEST_MEDIAN_DAY.md"):
            self.assertIn(phrase, platform)

    def test_report_builds_weekly_and_final_sections_from_state(self):
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "data", "bots", report.BOT_ID))
        with open(os.path.join(tmp, "data", "bots.json"), "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "bots": [{
                "id": report.BOT_ID, "name": "Crypto Day Median (Binance)", "market": "crypto",
                "symbol": ["BTC/USD", "ETH/USD", "XRP/USD"], "data_source": "binance",
                "timeframe": "15m", "profile": "crypto-daytrade-median", "strategy": "daytrade",
                "wallet": 10000, "duration_days": 28, "leverage": 1, "risk_value": 250,
                "slippage_mode": "measured", "enabled": True,
            }]}, fh)
        start = dt.datetime(2026, 12, 30, 10, 0, 0, tzinfo=dt.timezone.utc)
        day = lambda n, h=0: (start + dt.timedelta(days=n, hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
        trades = [
            {"pair": "BTC/USD", "side": "long", "entry_time": day(1), "exit_time": day(2),
             "entry_price": 100.0, "exit_price": 105.0, "exit_kind": "filter_flip",
             "exit_reason": "4h flip", "fees": 2.0, "slippage_usd": 0.5, "slippage_bps": 0.3, "pnl": 10.0},
            {"pair": "ETH/USD", "side": "long", "entry_time": day(3), "exit_time": day(4),
             "entry_price": 100.0, "exit_price": 95.0, "exit_kind": "stop",
             "exit_reason": "stop hit", "fees": 2.0, "slippage_usd": 0.5, "slippage_bps": 0.3, "pnl": -7.0},
        ]
        stopped = start + dt.timedelta(days=28)
        state = {"starting_balance": 10000.0, "run_started_at": day(0), "stopped": True,
                 "stop_reason": "Stopped: 28 day run ended", "stopped_at": stopped.strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "trades": trades,
                 "equity_curve": [
                     {"t": day(0), "ts": int(start.timestamp()), "e": 10000.0},
                     {"t": day(2, 1), "ts": int((start + dt.timedelta(days=2, hours=1)).timestamp()), "e": 10010.0},
                     {"t": day(4, 1), "ts": int((start + dt.timedelta(days=4, hours=1)).timestamp()), "e": 10003.0},
                     {"t": day(28), "ts": int(stopped.timestamp()), "e": 10003.0},
                 ]}
        with open(os.path.join(tmp, "data", "bots", report.BOT_ID, "state.json"), "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        with open(os.path.join(tmp, "data", "bots", report.BOT_ID, "log.jsonl"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": day(0), "kind": "system", "action": "START"}) + "\n")
            fh.write(json.dumps({"ts": day(3), "kind": "system", "action": "GAP", "gap_start": day(2),
                                 "gap_end": day(3), "gap_minutes": 1440}) + "\n")
        old_root = report.ROOT
        try:
            report.ROOT = tmp
            text = report.build_report(now=stopped + dt.timedelta(hours=1))
        finally:
            report.ROOT = old_root
        for phrase in ("## Pre-registration", "### Week-by-week report", "| Week 1 |", "### Final report",
                       "Stopped: 28 day run ended", "FAILED on trade count", "Fees as a share of the result",
                       "Green-day share", "Worst streak", "Gaps over 45 minutes", "4h flip", "stop hit",
                       "$0.50"):
            self.assertIn(phrase, text)
        # two real trades on 2 of 28 days is far below the 14-day gate
        self.assertIn("2 closed trade(s) and a trade on 2 of 28", text)


if __name__ == "__main__":
    unittest.main()
