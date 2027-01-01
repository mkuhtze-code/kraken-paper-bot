"""Tests for configurable bot settings, the two automatic stops and the dashboard fields."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402
import data_sources  # noqa: E402
import ledger  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402

NOW = dt.datetime(2026, 12, 30, 10, 0, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())


def iso(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def example_bot(**extra):
    entry = {
        "id": "crypto-xrp-15m",
        "name": "Crypto XRP 15m",
        "market": "crypto",
        "symbol": "XRP/USD",
        "data_source": "kraken",
        "timeframe": "15m",
        "enabled": True,
        "wallet": 10000,
        "profile": "crypto",
        "leverage": 1,
        "maker_entry": False,
        "duration_days": 2,
        "loss_cap_usd": 500,
    }
    entry.update(extra)
    return registry.normalise_bot(entry)


def make_paths(tmp, bot):
    paths = runner.Paths(tmp)
    os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
    registry.save_registry({"version": 1, "bots": [bot]}, paths.registry)
    return paths


class MarketSettingsTests(unittest.TestCase):
    def test_all_supported_symbols_and_timeframes_are_accepted(self):
        cases = [
            ("crypto", config.SUPPORTED_SYMBOLS["crypto"], ["15m", "1h", "4h", "1d"], "kraken"),
            ("forex", config.SUPPORTED_SYMBOLS["forex"], ["15m", "1h", "4h", "1d"], None),
            ("stock", config.SUPPORTED_SYMBOLS["stock"], ["1d"], "yahoo"),
        ]
        for market, symbols, timeframes, source in cases:
            for symbol in symbols:
                for tf in timeframes:
                    bot = registry.normalise_bot(
                        {"id": "b-%s-%s-%s" % (market, symbol.replace("/", "").lower(), tf),
                         "name": "Test", "market": market, "symbol": symbol, "timeframe": tf})
                    self.assertEqual(bot["market"], market)
                    self.assertEqual(bot["timeframe"], tf)
                    self.assertEqual(bot["strategy"], "trend")
                    if source:
                        self.assertEqual(bot["data_source"], source)
        for tf in ("15m", "1h", "4h"):
            bot = registry.normalise_bot({"id": "fx-" + tf, "market": "forex", "symbol": "EUR/USD", "timeframe": tf})
            self.assertEqual(bot["data_source"], "histdata")
            self.assertEqual(bot["profile"], "forex")
        daily = registry.normalise_bot({"id": "fx-1d", "market": "forex", "symbol": "EUR/USD", "timeframe": "1d"})
        self.assertEqual(daily["data_source"], "yahoo")

    def test_stocks_alias_and_symbol_validation(self):
        stock = registry.normalise_bot({"id": "stocks-nvda", "market": "stocks", "symbol": "nvda", "timeframe": "1d"})
        self.assertEqual((stock["market"], stock["symbols"], stock["profile"]), ("stock", ["NVDA"], "stock"))
        with self.assertRaises(registry.RegistryError) as ctx:
            registry.normalise_bot({"id": "stock-bad", "market": "stock", "symbol": "AMD"})
        self.assertIn("no data for symbol", str(ctx.exception))
        with self.assertRaises(registry.RegistryError) as ctx:
            registry.normalise_bot({"id": "stock-fast", "market": "stock", "symbol": "NVDA", "timeframe": "15m"})
        self.assertIn("stock bots can only use timeframe 1d", str(ctx.exception))
        with self.assertRaises(registry.RegistryError) as ctx:
            registry.normalise_bot({"id": "fx-bad", "market": "forex", "symbol": "EUR/USD",
                                    "data_source": "yahoo", "timeframe": "4h"})
        self.assertIn("histdata", str(ctx.exception))

    def test_duration_and_loss_cap_validation(self):
        bot = example_bot()
        self.assertEqual((bot["duration_days"], bot["loss_cap_usd"]), (2.0, 500.0))
        none = registry.normalise_bot({"id": "crypto-none", "market": "crypto", "symbol": "XRP/USD",
                                       "duration_days": None, "loss_cap_usd": None})
        self.assertIsNone(none["duration_days"])
        self.assertIsNone(none["loss_cap_usd"])
        for field, bad in (("duration_days", 0), ("duration_days", -2), ("duration_days", True),
                           ("loss_cap_usd", 0), ("loss_cap_usd", -50), ("loss_cap_usd", "lots")):
            with self.assertRaises(registry.RegistryError):
                registry.normalise_bot({"id": "crypto-bad", "market": "crypto", "symbol": "XRP/USD", field: bad})

    def test_forex_intraday_file_resamples_cleanly(self):
        source = data_sources.HistDataSource(max_bars=100000)
        bars15 = source.candles("EUR/USD", 15)
        self.assertGreater(len(bars15), 100)
        prev_len = len(bars15)
        for minutes in (60, 240, 1440):
            bars = source.candles("EUR/USD", minutes)
            self.assertGreater(len(bars), 0)
            self.assertLess(len(bars), prev_len)
            for bar in bars[:30]:
                self.assertEqual(bar["t"] % (minutes * 60), 0)
                self.assertGreaterEqual(bar["h"], bar["l"])
                self.assertGreaterEqual(bar["h"], bar["o"])
                self.assertGreaterEqual(bar["h"], bar["c"])
                self.assertLessEqual(bar["l"], bar["o"])
                self.assertLessEqual(bar["l"], bar["c"])
        self.assertEqual(source.price("EUR/USD"), bars15[-1]["c"])


class StopTests(unittest.TestCase):
    def test_time_up_stops_and_stays_stopped_until_restart(self):
        bot = example_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, bot)
            runner.tick_bot(bot, paths, NOW, TS, {})
            state = runner.load_state(paths.bot_state(bot["id"]), iso(NOW), bot["wallet"])
            self.assertEqual(state["run_started_ts"], TS)
            self.assertFalse(state.get("stopped"))

            later = NOW + dt.timedelta(days=2, seconds=1)
            recs = runner.tick_bot(bot, paths, later, int(later.timestamp()), {})
            state = runner.load_state(paths.bot_state(bot["id"]), iso(later), bot["wallet"])
            self.assertTrue(state["stopped"])
            self.assertEqual(state["stop_kind"], "duration")
            self.assertEqual(state["stop_reason"], "Stopped: 2 day run ended")
            self.assertTrue(any(r["action"] == "STOP" for r in recs))

            # A later tick keeps it stopped and does not trade or reopen.
            even_later = later + dt.timedelta(hours=1)
            recs2 = runner.tick_bot(bot, paths, even_later, int(even_later.timestamp()), {})
            state = runner.load_state(paths.bot_state(bot["id"]), iso(even_later), bot["wallet"])
            self.assertTrue(state["stopped"])
            self.assertEqual(state["stop_reason"], "Stopped: 2 day run ended")
            self.assertTrue(any(r["action"] == "STOPPED" for r in recs2))

            # Restart starts a fresh duration from the restart tick.
            restarted = dict(bot, restart_token="restart-1")
            recs3 = runner.tick_bot(restarted, paths, even_later, int(even_later.timestamp()), {})
            state = runner.load_state(paths.bot_state(bot["id"]), iso(even_later), bot["wallet"])
            self.assertFalse(state["stopped"])
            self.assertEqual(state["stop_reason"], "")
            self.assertEqual(state["run_started_ts"], int(even_later.timestamp()))
            self.assertTrue(any(r["action"] == "RESTART" for r in recs3))
            snap = runner.bot_snapshot(restarted, paths, even_later)
            self.assertEqual(snap["time_left_seconds"], 2 * 86400)
            self.assertEqual(snap["stop_reason"], "")

    def test_loss_cap_uses_mark_to_market_and_restart_resets_baseline(self):
        bot = example_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, bot)
            st = ledger.new_state(iso(NOW - dt.timedelta(hours=1)), 10000)
            st.update({
                "cash": 9000.0,
                "positions": {"XRP/USD": {
                    "qty": 10.0, "entry_price": 100.0, "margin": 1000.0, "notional": 1000.0,
                    "side": "long", "leverage": 1.0, "stop_price": 90.0, "liquidation_price": None,
                    "entry_fee": 10.0, "entry_time": iso(NOW - dt.timedelta(hours=1)),
                    "last_price": 40.0, "risk_amount": 100.0, "risk_pct_of_equity": 1.0,
                    "entry_reason": "test fixture",
                }},
                "market": {"XRP/USD": {"price": 40.0}},
                "run_started_at": iso(NOW - dt.timedelta(hours=1)),
                "run_started_ts": TS - 3600,
                "run_start_equity": 10000.0,
            })
            runner.save_state(paths.bot_state(bot["id"]), st)

            recs = runner.tick_bot(bot, paths, NOW, TS, {})
            state = runner.load_state(paths.bot_state(bot["id"]), iso(NOW), bot["wallet"])
            self.assertTrue(state["stopped"])
            self.assertEqual(state["stop_kind"], "loss_cap")
            self.assertEqual(state["stop_reason"], "Stopped: loss cap $500 reached")
            self.assertTrue(any(r["action"] == "STOP_CHECK" for r in recs))
            # Open position is down $600: 9000 cash + 1000 margin - 600 unrealised = 9400 equity.
            snap = runner.bot_snapshot(bot, paths, NOW)
            self.assertTrue(snap["stopped"])
            self.assertEqual(snap["stop_reason"], "Stopped: loss cap $500 reached")
            self.assertAlmostEqual(snap["loss_cap_used_usd"], 600.0, places=2)
            self.assertAlmostEqual(snap["loss_cap_remaining_usd"], 0.0, places=2)
            self.assertGreater(snap["time_left_seconds"], 0)

            # Restart at equity 9400: the fresh cap baseline is 9400, so it runs again.
            restarted = dict(bot, restart_token="restart-cap")
            later = NOW + dt.timedelta(minutes=1)
            runner.tick_bot(restarted, paths, later, int(later.timestamp()), {})
            state = runner.load_state(paths.bot_state(bot["id"]), iso(later), bot["wallet"])
            self.assertFalse(state["stopped"])
            self.assertAlmostEqual(state["run_start_equity"], 9400.0, places=2)

            # A new loss of 500 from the fresh baseline stops it again.
            state["cash"] = 8500.0
            runner.save_state(paths.bot_state(bot["id"]), state)
            later2 = later + dt.timedelta(minutes=1)
            runner.tick_bot(restarted, paths, later2, int(later2.timestamp()), {})
            state = runner.load_state(paths.bot_state(bot["id"]), iso(later2), bot["wallet"])
            self.assertTrue(state["stopped"])
            self.assertEqual(state["stop_reason"], "Stopped: loss cap $500 reached")

    def test_running_snapshot_shows_time_left_and_cap_room(self):
        bot = example_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, bot)
            runner.tick_bot(bot, paths, NOW, TS, {})
            snap = runner.bot_snapshot(bot, paths, NOW + dt.timedelta(days=1))
            self.assertEqual(snap["duration_days"], 2.0)
            self.assertEqual(snap["loss_cap_usd"], 500.0)
            self.assertFalse(snap["stopped"])
            self.assertEqual(snap["time_left_seconds"], 86400)
            self.assertAlmostEqual(snap["loss_cap_used_usd"], 0.0, places=2)
            self.assertAlmostEqual(snap["loss_cap_remaining_usd"], 500.0, places=2)


class ExampleBotAndDashboardTests(unittest.TestCase):
    def test_owner_example_bot_is_in_registry_and_on(self):
        with open(os.path.join(ROOT, "data", "bots.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        bot = [b for b in doc["bots"] if b["id"] == "crypto-xrp-15m"][0]
        self.assertEqual(bot["name"], "Crypto XRP 15m")
        self.assertEqual(bot["market"], "crypto")
        self.assertEqual(bot["symbol"], "XRP/USD")
        self.assertEqual(bot["timeframe"], "15m")
        self.assertEqual(bot["wallet"], 10000)
        self.assertTrue(bot["enabled"])
        self.assertIsNone(bot.get("duration_days"))
        self.assertEqual(bot["loss_cap_usd"], 100)
        # Existing bots keep their rules and defaults.
        reg = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        by_id = {b["id"]: b for b in reg["bots"]}
        for bid in ("crypto-btc-eth", "crypto-xrp", "stock-nvda", "forex-eurusd"):
            self.assertEqual(by_id[bid]["strategy"], "trend")
            self.assertEqual(by_id[bid]["maker_entry"], False)
            self.assertIsNone(by_id[bid]["duration_days"])
            self.assertIsNone(by_id[bid]["loss_cap_usd"])

    def test_dashboard_has_create_edit_restart_fields_and_token_storage(self):
        with open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8") as fh:
            html = fh.read()
        with open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8") as fh:
            js = fh.read()
        for token in ("new-name", "new-market", "new-symbol", "new-timeframe", "new-wallet",
                      "new-duration", "new-cap", "bot-edit-duration", "bot-edit-cap",
                      "bot-restart", "gh-token", "bot-stopped", "bot-fee-model"):
            self.assertIn(token, html, token)
        for token in ("paperbot_github_token", "api.github.com", "duration_days", "loss_cap_usd",
                      "restart_token", "feeSourceLine", "loss_cap_remaining_usd", "time_left_seconds"):
            self.assertIn(token, js, token)

    def test_docs_label_fee_rate_and_source(self):
        for name in ("PLATFORM.md", "MCP.md"):
            with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as fh:
                doc = fh.read()
            self.assertIn("0.10%", doc, name)
            self.assertIn("DAILY_PROFIT_FEASIBILITY.md", doc, name)
            self.assertIn("EXECUTION_EDGE.md", doc, name)
            self.assertIn("duration_days", doc, name)
            self.assertIn("loss_cap_usd", doc, name)


if __name__ == "__main__":
    unittest.main()
