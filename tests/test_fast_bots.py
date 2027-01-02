"""Tests for fast bots (timeframes), fee maths, the 5-minute tick schedule and
the 360 px dashboard/backtest wording."""

import datetime as dt
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import config  # noqa: E402
import fees  # noqa: E402
import profiles  # noqa: E402
import registry  # noqa: E402
import rules  # noqa: E402
import runner  # noqa: E402

NOW = dt.datetime(2026, 12, 29, 10, 0, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())
STEP_15M = 15 * 60
T0 = TS - 400 * STEP_15M  # long ago, 15m bars


def bars_15m(closes, start=T0):
    return [{"t": start + i * STEP_15M, "o": c, "h": c * 1.001, "l": c * 0.999, "c": c, "v": 1.0}
            for i, c in enumerate(closes)]


def uptrend_15m(n=130):
    """Rising closes so the average is rising; the last bar is a fresh high."""
    closes = [100.0 + i * 0.05 for i in range(n - 1)]
    closes.append(round(closes[-1] * 1.01, 4))
    return bars_15m(closes)


def next_bar_15m(prev, close):
    return {"t": prev["t"] + STEP_15M, "o": prev["c"], "h": close * 1.001, "l": close * 0.999,
            "c": close, "v": 1.0}


class FakeKraken:
    def __init__(self):
        self.prices = {}
        self.candles_by = {}
        self.intervals = []

    def price(self, symbol):
        return self.prices[symbol]

    def candles(self, symbol, interval=240):
        self.intervals.append((symbol, interval))
        return list(self.candles_by[symbol])


class OfflineNews:
    def __call__(self, req, timeout=15):
        raise OSError("offline in tests")


def make_paths(tmp, bots):
    wr = runner.Paths(tmp)
    os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
    doc = {"version": 1, "bots": [registry.normalise_bot(b) for b in bots]}
    registry.save_registry(doc, wr.registry)
    return wr


def fast_bot(**extra):
    entry = {"id": "crypto-xrp-15m", "name": "Crypto XRP 15m", "market": "crypto", "symbol": "XRP/USD",
             "data_source": "kraken", "timeframe": "15m", "enabled": True, "wallet": 10000, "profile": "crypto",
             "leverage": 1, "maker_entry": False}
    entry.update(extra)
    return entry


def read_jsonl(path):
    with open(path, "r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


class TimeframeTests(unittest.TestCase):
    def test_defaults_keep_existing_bots_the_same(self):
        crypto = registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken"})
        stock = registry.normalise_bot({"id": "s-x", "market": "stock", "symbol": "NVDA", "data_source": "yahoo"})
        forex = registry.normalise_bot({"id": "f-x", "market": "forex", "symbol": "EUR/USD", "data_source": "yahoo"})
        self.assertEqual(crypto["timeframe"], "4h")
        self.assertEqual(stock["timeframe"], "1d")
        self.assertEqual(forex["timeframe"], "1d")

    def test_crypto_accepts_all_four_timeframes(self):
        for tf in ("15m", "1h", "4h", "1d"):
            b = registry.normalise_bot({"id": "c-x", "market": "crypto", "symbol": "XRP/USD",
                                        "data_source": "kraken", "timeframe": tf})
            self.assertEqual(b["timeframe"], tf)

    def test_bad_or_unavailable_timeframes_are_rejected(self):
        bad = [
            {"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken", "timeframe": "5m"},
            {"id": "c-x", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken", "timeframe": "30m"},
            {"id": "s-x", "market": "stock", "symbol": "NVDA", "data_source": "yahoo", "timeframe": "15m"},
            {"id": "s-x", "market": "stock", "symbol": "NVDA", "data_source": "yahoo", "timeframe": "1h"},
            {"id": "f-x", "market": "forex", "symbol": "EUR/USD", "data_source": "yahoo", "timeframe": "4h"},
        ]
        for entry in bad:
            with self.assertRaises(registry.RegistryError):
                registry.normalise_bot(entry)

    def test_profile_timeframe_sets_candles_and_keeps_rules_and_risk_cap(self):
        base = profiles.get_profile("crypto")
        p = profiles.get_profile("crypto", "crypto", "15m")
        self.assertEqual(p["timeframe"], "15m")
        self.assertEqual(p["candle_minutes"], 15)
        self.assertIn("15m", p["label"])
        self.assertEqual((p["ma_period"], p["breakout"], p["exit_ma"]), (base["ma_period"], base["breakout"], base["exit_ma"]))
        self.assertEqual((p["stop_mode"], p["stop_value"]), (base["stop_mode"], base["stop_value"]))
        self.assertEqual(p["risk_pct"], 0.01)
        self.assertFalse(p["daily_only"])
        one_h = profiles.get_profile("crypto", "crypto", "1h")
        self.assertEqual(one_h["candle_minutes"], 60)
        self.assertEqual(profiles.get_profile("crypto", "crypto", "1d")["candle_minutes"], 1440)
        bot1 = profiles.get_profile("crypto-btceth-v2", "crypto", "15m")
        self.assertEqual(bot1["stop_mode"], "pct")
        self.assertEqual(bot1["stop_value"], 0.05)
        self.assertEqual(bot1["candle_minutes"], 15)
        with self.assertRaises(profiles.ProfileError):
            profiles.get_profile("stock", "stock", "15m")
        with self.assertRaises(profiles.ProfileError):
            profiles.get_profile("crypto", "crypto", "7m")

    def test_snapshot_reports_timeframe_fast_flag_fee_warning_and_trades_per_day(self):
        tmp = tempfile.mkdtemp(prefix="paperbot-fast-")
        self.addCleanup(shutil.rmtree, tmp, True)
        paths = make_paths(tmp, [
            fast_bot(),
            {"id": "crypto-xrp", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken",
             "enabled": True, "wallet": 10000, "profile": "crypto"},
        ])
        k = FakeKraken()
        k.prices = {"XRP/USD": 108.0}
        k.candles_by = {"XRP/USD": uptrend_15m()}
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AI_API_KEY", None)
            runner.run_once(sources={"kraken": k}, paths=paths, now=NOW, news_opener=OfflineNews())
        d = json.load(open(paths.dashboard))
        bots = {b["id"]: b for b in d["bots"]}
        fast = bots["crypto-xrp-15m"]
        self.assertEqual(fast["timeframe"], "15m")
        self.assertEqual(fast["settings"]["timeframe"], "15m")
        self.assertEqual(fast["settings"]["candle_minutes"], 15)
        self.assertTrue(fast["settings"]["fast"])
        # XRP/USD is priced by Kraken, so the fee is Kraken Pro Tier 1:
        # 0.40% maker / 0.80% taker plus measured 1.55 bps slippage.
        self.assertIn("1.631%", fast["fee_warning"])
        self.assertIn("8.16%", fast["fee_warning"])
        self.assertIn("0.80%", fast["fee_warning"])
        self.assertIn("Kraken", fast["fee_warning"])
        self.assertGreaterEqual(fast["trades_per_day"], 0.0)
        self.assertEqual(fast["fee_warning"], fees.fee_warning_text("15m", "kraken"))
        self.assertAlmostEqual(fast["settings"]["round_trip_cost_pct"], 1.631, places=6)
        self.assertEqual(fast["fee_model"], "0.40% maker / 0.80% taker")
        self.assertIn("Kraken", fast["fee_source"])
        self.assertEqual(fast["slippage_mode"], "measured")
        slow = bots["crypto-xrp"]
        self.assertEqual(slow["timeframe"], "4h")
        self.assertFalse(slow["settings"]["fast"])
        self.assertEqual(slow["fee_warning"], "")
        self.assertIn("trades_per_day", slow)
        with open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8") as fh:
            html = fh.read()
        for i in ("bot-tpd", "bot-tf", "bot-fee-warn", "bot-status-state", "status-state"):
            self.assertIn('id="' + i + '"', html)


class FastBotRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-15m-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("AI_API_KEY", None)

    def run_once(self, paths, k, now=NOW):
        return runner.run_once(sources={"kraken": k}, paths=paths, now=now, news_opener=OfflineNews())

    def test_asks_kraken_for_the_bots_own_interval(self):
        paths = make_paths(self.tmp, [fast_bot()])
        k = FakeKraken()
        k.prices = {"XRP/USD": uptrend_15m()[-1]["c"]}
        k.candles_by = {"XRP/USD": uptrend_15m()}
        self.run_once(paths, k)
        self.assertEqual(k.intervals, [("XRP/USD", 15)])
        logs = read_jsonl(paths.bot_log("crypto-xrp-15m"))
        self.assertTrue(any("Timeframe: 15m closed candles" in r["reason"] for r in logs))
        self.assertTrue(any("Latest closed 15m candle" in r["reason"] for r in logs))

    def test_one_trade_per_closed_15m_candle(self):
        paths = make_paths(self.tmp, [fast_bot()])
        k = FakeKraken()
        bars = uptrend_15m()
        k.candles_by = {"XRP/USD": bars}
        k.prices = {"XRP/USD": bars[-1]["c"]}
        self.run_once(paths, k)
        s = json.load(open(paths.bot_state("crypto-xrp-15m")))
        # The signal candle only queues the entry: no self-candle fill.
        self.assertEqual(s["positions"], {})
        self.assertIn("XRP/USD", s["pending_entry"])
        self.assertEqual(s["timeframe"], "15m")
        self.assertEqual(s["last_processed_candle"]["XRP/USD"], bars[-1]["t"])
        # The next closed 15m candle fills the entry at its open.
        fill_bar = next_bar_15m(bars[-1], bars[-1]["c"] + 0.5)
        bars_fill = list(bars) + [fill_bar]
        k.candles_by["XRP/USD"] = bars_fill
        k.prices["XRP/USD"] = fill_bar["c"]
        self.run_once(paths, k, now=NOW + dt.timedelta(minutes=15))
        s = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertIn("XRP/USD", s["positions"])
        pos = s["positions"]["XRP/USD"]
        self.assertEqual(pos["entry_candle"], fill_bar["t"])
        # The stop and the size come from the 15m ATR at the signal, with the 1% risk cap kept.
        p = profiles.get_profile("crypto", "crypto", "15m")
        atr15 = rules.atr(bars, p["atr_period"])
        slip = 1.55 / 10000.0
        entry_fill = fill_bar["o"] * (1.0 + slip)
        self.assertAlmostEqual(pos["entry_price"], entry_fill, places=9)
        self.assertAlmostEqual(pos["entry_slippage_usd"], pos["qty"] * entry_fill * slip, places=9)
        self.assertAlmostEqual(pos["stop_price"], entry_fill - p["stop_value"] * atr15, places=9)
        self.assertLessEqual(pos["risk_pct_of_equity"], 1.0 + 1e-9)
        self.assertGreater(pos["risk_pct_of_equity"], 0.90)
        # Reruns on the same closed 15m candle (a late burst of ticks) do nothing.
        later = NOW + dt.timedelta(minutes=18)
        self.run_once(paths, k, now=later)
        self.run_once(paths, k, now=later + dt.timedelta(minutes=2))
        s2 = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertEqual(s2["positions"]["XRP/USD"]["qty"], pos["qty"])
        self.assertEqual(s2["cash"], s["cash"])
        logs = read_jsonl(paths.bot_log("crypto-xrp-15m"))
        self.assertEqual(sum(1 for r in logs if r["action"] == "BUY"), 1)
        self.assertTrue(any("No new closed 15m candle" in r["reason"] for r in logs))
        # A stop-out on the same candle is not re-bought by a rerun on that candle.
        k.prices["XRP/USD"] = pos["stop_price"] * 0.99
        self.run_once(paths, k, now=later + dt.timedelta(minutes=4))
        s3 = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertNotIn("XRP/USD", s3["positions"])
        self.assertEqual(s3["trades"][-1]["exit_kind"], "stop")
        k.prices["XRP/USD"] = fill_bar["c"]
        self.run_once(paths, k, now=later + dt.timedelta(minutes=5))
        logs = read_jsonl(paths.bot_log("crypto-xrp-15m"))
        self.assertEqual(sum(1 for r in logs if r["action"] == "BUY"), 1)
        # A new closed 15m candle queues the next signal; the one after that fills it.
        sig_bar = next_bar_15m(fill_bar, fill_bar["c"] + 1.0)
        bars2 = list(bars_fill) + [sig_bar]
        k.candles_by["XRP/USD"] = bars2
        k.prices["XRP/USD"] = sig_bar["c"]
        self.run_once(paths, k, now=later + dt.timedelta(minutes=16))
        s4 = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertEqual(s4["positions"], {})
        self.assertIn("XRP/USD", s4["pending_entry"])
        fill_bar2 = next_bar_15m(sig_bar, sig_bar["c"] + 0.5)
        bars3 = bars2 + [fill_bar2]
        k.candles_by["XRP/USD"] = bars3
        k.prices["XRP/USD"] = fill_bar2["c"]
        self.run_once(paths, k, now=later + dt.timedelta(minutes=31))
        s5 = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertIn("XRP/USD", s5["positions"])
        self.assertEqual(s5["positions"]["XRP/USD"]["entry_candle"], fill_bar2["t"])
        self.assertEqual(s5["last_processed_candle"]["XRP/USD"], fill_bar2["t"])
        logs = read_jsonl(paths.bot_log("crypto-xrp-15m"))
        self.assertEqual(sum(1 for r in logs if r["action"] == "BUY"), 2)

    def test_changing_timeframe_resets_the_last_candle_guard_only(self):
        paths = make_paths(self.tmp, [fast_bot(timeframe="4h")])
        k = FakeKraken()
        k.prices = {"XRP/USD": uptrend_15m()[-1]["c"]}
        k.candles_by = {"XRP/USD": uptrend_15m()}
        self.run_once(paths, k)
        s = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertEqual(s["timeframe"], "4h")
        self.assertEqual(k.intervals[0], ("XRP/USD", 240))
        keys_before = list(s["entry_keys"])
        # The same bot is switched to 15m candles.
        paths = make_paths(self.tmp, [fast_bot(timeframe="15m")])
        self.run_once(paths, k)
        s2 = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertEqual(s2["timeframe"], "15m")
        self.assertEqual(s2["last_processed_candle"]["XRP/USD"], uptrend_15m()[-1]["t"])
        self.assertEqual(s2["entry_keys"][:len(keys_before)], keys_before)
        logs = read_jsonl(paths.bot_log("crypto-xrp-15m"))
        self.assertTrue(any(r["action"] == "TIMEFRAME" and "from 4h to 15m" in r["reason"] for r in logs))


class FeeMathsTests(unittest.TestCase):
    def test_fee_assumptions_are_not_lowered(self):
        self.assertEqual(config.TAKER_FEE, 0.0010)
        self.assertEqual(config.SLIPPAGE, 0.000155)
        self.assertEqual(config.MAKER_FEE, 0.0010)
        self.assertEqual(config.SLIPPAGE, 0.000155)

    def test_fee_model_by_data_source(self):
        k = fees.fee_model_for("kraken")
        self.assertEqual((k["maker_fee"], k["taker_fee"]), (0.0040, 0.0080))
        b = fees.fee_model_for("binance")
        self.assertEqual((b["maker_fee"], b["taker_fee"]), (0.0010, 0.0010))
        c = fees.fee_model_for_venue("Coinbase Exchange public candles API")
        self.assertEqual((c["maker_fee"], c["taker_fee"]), (0.0040, 0.0060))
        # Kraken round trip: 2 x (0.80% + 0.0155%) = 1.631%; maker entry 1.2155%.
        self.assertAlmostEqual(fees.source_round_trip_pct("kraken"), 1.631, places=9)
        self.assertAlmostEqual(fees.source_round_trip_pct("kraken", maker_entry=True), 1.2155, places=9)
        self.assertIn("Kraken", fees.fee_warning_text("15m", "kraken"))

    def test_round_trip_and_five_round_trips_a_day(self):
        self.assertAlmostEqual(fees.round_trip_pct(), 0.231, places=9)         # 2 x (0.10% + 0.0155%)
        self.assertAlmostEqual(fees.round_trip_pct(0.004, 0.0), 0.80, places=9)  # old paper fills: no slippage
        self.assertAlmostEqual(fees.daily_cost_pct(5), 1.155, places=9)         # 5 round trips a day
        self.assertAlmostEqual(fees.maker_round_trip_pct(), 0.2155, places=9)   # 0.10 + 0.10 + 0.0155
        self.assertAlmostEqual(fees.round_trip_for(True), 0.2155, places=9)
        self.assertAlmostEqual(fees.round_trip_for(False), 0.231, places=9)

    def test_fee_warning_only_for_fast_bots(self):
        for tf in ("15m", "1h"):
            text = fees.fee_warning_text(tf)
            self.assertIn("0.231%", text)
            self.assertIn("1.16%", text)
            self.assertIn(tf, text)
            self.assertIn("0.10%", text)
        self.assertEqual(fees.fee_warning_text("4h"), "")
        self.assertEqual(fees.fee_warning_text("1d"), "")
        self.assertIn("maker entry mode", fees.maker_note_text().lower())
        self.assertIn("0.10%", fees.maker_note_text())
        self.assertIn("0.216%", fees.maker_note_text())

    def test_trades_per_day(self):
        day = 86400
        self.assertAlmostEqual(fees.trades_per_day(10, TS - 5 * day, TS), 2.0)
        self.assertAlmostEqual(fees.trades_per_day(0, TS - 5 * day, TS), 0.0)
        # A brand new bot counts over one day at least, so 1 trade is 1.0 a day, not 100.
        self.assertAlmostEqual(fees.trades_per_day(1, TS - 3600, TS), 1.0)
        self.assertAlmostEqual(fees.trades_per_day(3, 0, TS), 3.0)


class ScheduleGuardTests(unittest.TestCase):
    """No time-based skip: every dispatch runs the full check, queued one at a time."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-guard-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.paths = runner.Paths(self.tmp)
        os.makedirs(os.path.dirname(self.paths.dashboard), exist_ok=True)

    def test_workflow_has_no_due_skip_and_queues_runs(self):
        path = os.path.join(ROOT, ".github", "workflows", "bot.yml")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn('cron: "*/5 * * * *"', text)
        self.assertNotIn('cron: "*/15 * * * *"', text)
        # The 10-minute "last tick finished less than N seconds ago" skip is gone.
        self.assertNotIn("due-check", text)
        self.assertNotIn("steps.guard", text)
        self.assertNotIn("outputs.due", text)
        self.assertIn("python runner.py", text)
        # Pause and resume still work from a manual dispatch.
        self.assertIn('"$MODE" = "pause"', text)
        self.assertIn("--resume", text)
        # A second dispatch waits in the queue instead of colliding with the running tick.
        self.assertIn("concurrency:", text)
        self.assertIn("group: paper-bot-tick", text)
        self.assertIn("cancel-in-progress: false", text)
        # The old 10-minute guard code is removed from the runner too.
        self.assertFalse(hasattr(runner, "due_for_schedule"))
        self.assertFalse(hasattr(runner, "DUE_SKIP_EXIT"))
        self.assertFalse(hasattr(config, "MIN_TICK_INTERVAL_SECONDS"))

    def test_next_closed_15m_candle_is_processed_on_the_next_5_minute_tick(self):
        paths = make_paths(self.tmp, [fast_bot()])
        k = FakeKraken()
        flat = bars_15m([100.0] * 130)
        k.candles_by = {"XRP/USD": flat}
        k.prices = {"XRP/USD": flat[-1]["c"]}
        runner.run_once(sources={"kraken": k}, paths=paths, now=NOW, news_opener=OfflineNews())
        s = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertNotIn("XRP/USD", s["positions"])
        self.assertEqual(s["last_processed_candle"]["XRP/USD"], flat[-1]["t"])
        log_path = paths.bot_log("crypto-xrp-15m")
        before = len(read_jsonl(log_path))
        # The 5-minute tick before the next 15m candle closes is idle: one short
        # skip line, no CANDLE or SIGNAL detail, no trade.
        runner.run_once(sources={"kraken": k}, paths=paths, now=NOW + dt.timedelta(minutes=5),
                        news_opener=OfflineNews())
        idle = read_jsonl(log_path)[before:]
        skips = [r for r in idle if r["action"] == "SKIP" and "No new closed 15m candle" in r["reason"]]
        self.assertEqual(len(skips), 1)
        self.assertFalse(any(r["action"] in ("SIGNAL", "CANDLE", "BUY") for r in idle))
        s2 = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertEqual(s2["last_processed_candle"]["XRP/USD"], flat[-1]["t"])
        # The next 15m candle closes. The very next 5-minute tick must process it,
        # but the signal only queues a pending entry for the following open.
        new_bar = {"t": flat[-1]["t"] + STEP_15M, "o": 100.0, "h": 101.2, "l": 100.0, "c": 101.0, "v": 1.0}
        bars2 = list(flat) + [new_bar]
        k.candles_by["XRP/USD"] = bars2
        k.prices["XRP/USD"] = new_bar["c"]
        before2 = len(read_jsonl(log_path))
        runner.run_once(sources={"kraken": k}, paths=paths, now=NOW + dt.timedelta(minutes=10),
                        news_opener=OfflineNews())
        s3 = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertEqual(s3["last_processed_candle"]["XRP/USD"], new_bar["t"])
        self.assertEqual(s3["positions"], {})
        self.assertIn("XRP/USD", s3["pending_entry"])
        fresh = read_jsonl(log_path)[before2:]
        self.assertTrue(any(r["action"] == "CANDLE" and r.get("candle_time") for r in fresh))
        self.assertTrue(any(r["action"] == "NEXT_OPEN" for r in fresh))
        # The following 15m candle opens and the pending entry fills at its open.
        fill_bar = next_bar_15m(new_bar, new_bar["c"] + 0.5)
        bars3 = bars2 + [fill_bar]
        k.candles_by["XRP/USD"] = bars3
        k.prices["XRP/USD"] = fill_bar["c"]
        before3 = len(read_jsonl(log_path))
        runner.run_once(sources={"kraken": k}, paths=paths, now=NOW + dt.timedelta(minutes=25),
                        news_opener=OfflineNews())
        s4 = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertIn("XRP/USD", s4["positions"])
        self.assertEqual(s4["positions"]["XRP/USD"]["entry_candle"], fill_bar["t"])
        fresh2 = read_jsonl(log_path)[before3:]
        self.assertTrue(any(r["action"] == "BUY" for r in fresh2))


class GapTests(unittest.TestCase):
    """When a bot wakes after a long gap it records the gap and does not catch up trades."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-gap-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("AI_API_KEY", None)

    def run_once(self, paths, k, now=NOW):
        return runner.run_once(sources={"kraken": k}, paths=paths, now=now, news_opener=OfflineNews())

    def test_gap_is_recorded_in_state_log_and_dashboard_and_no_missed_trades_are_caught_up(self):
        paths = make_paths(self.tmp, [fast_bot()])
        k = FakeKraken()
        flat = [100.0] * 130
        k.candles_by = {"XRP/USD": bars_15m(flat)}
        k.prices = {"XRP/USD": 100.0}
        self.run_once(paths, k)
        s = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertEqual(s["trades"], [])
        self.assertNotIn("last_gap", s)
        self.assertEqual(s["last_processed_candle"]["XRP/USD"], bars_15m(flat)[-1]["t"])
        # Three hours pass with no check (12 closed 15m candles missed).
        after = bars_15m(flat + [100.5 * i for i in range(1, 13)])
        k.candles_by = {"XRP/USD": after}
        k.prices = {"XRP/USD": after[-1]["c"]}
        later = NOW + dt.timedelta(hours=3)
        self.run_once(paths, k, now=later)
        s = json.load(open(paths.bot_state("crypto-xrp-15m")))
        gap = s["last_gap"]
        self.assertEqual(gap["start"], runner.iso(NOW))
        self.assertEqual(gap["end"], runner.iso(later))
        self.assertEqual(gap["seconds"], 3 * 3600)
        self.assertEqual(gap["minutes"], 180)
        logs = read_jsonl(paths.bot_log("crypto-xrp-15m"))
        gap_logs = [r for r in logs if r["action"] == "GAP"]
        self.assertEqual(len(gap_logs), 1)
        self.assertIn("asleep from", gap_logs[0]["reason"])
        self.assertIn("180 minutes", gap_logs[0]["reason"])
        self.assertIn("did not catch up missed trades", gap_logs[0]["reason"])
        # Only one entry signal, on the newest closed candle. The 12 missed candles were never replayed.
        buys = [r for r in logs if r["action"] == "BUY"]
        self.assertEqual(len(buys), 0)
        self.assertIn("XRP/USD", s["pending_entry"])
        self.assertEqual(s["last_processed_candle"]["XRP/USD"], after[-1]["t"])
        # The next candle fills that pending entry at its open.
        fill_bar = next_bar_15m(after[-1], after[-1]["c"] + 0.5)
        k.candles_by = {"XRP/USD": list(after) + [fill_bar]}
        k.prices = {"XRP/USD": fill_bar["c"]}
        self.run_once(paths, k, now=later + dt.timedelta(minutes=15))
        s2 = json.load(open(paths.bot_state("crypto-xrp-15m")))
        logs = read_jsonl(paths.bot_log("crypto-xrp-15m"))
        buys = [r for r in logs if r["action"] == "BUY"]
        self.assertEqual(len(buys), 1)
        self.assertEqual(buys[0].get("candle_time"), runner.iso_from_ts(fill_bar["t"]))
        self.assertEqual(s2["positions"]["XRP/USD"]["entry_candle"], fill_bar["t"])
        # The dashboard carries the gap for the home page and the bot page.
        doc = json.load(open(paths.dashboard))
        self.assertEqual(doc["last_gap"]["minutes"], 180)
        bot_snap = [b for b in doc["bots"] if b["id"] == "crypto-xrp-15m"][0]
        self.assertEqual(bot_snap["last_gap"]["start"], gap["start"])
        self.assertEqual(bot_snap["last_gap"]["end"], gap["end"])

    def test_a_short_delay_is_not_a_gap(self):
        paths = make_paths(self.tmp, [fast_bot()])
        k = FakeKraken()
        bars = bars_15m([100.0] * 130)
        k.candles_by = {"XRP/USD": bars}
        k.prices = {"XRP/USD": 100.0}
        self.run_once(paths, k)
        self.run_once(paths, k, now=NOW + dt.timedelta(minutes=10))
        s = json.load(open(paths.bot_state("crypto-xrp-15m")))
        self.assertNotIn("last_gap", s)
        logs = read_jsonl(paths.bot_log("crypto-xrp-15m"))
        self.assertFalse(any(r["action"] == "GAP" for r in logs))


class ExternalTickTests(unittest.TestCase):
    """The external ticker is the primary tick; the in-repo cron is a backup."""

    def read(self, *parts):
        with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
            return fh.read()

    def test_worker_calls_dispatch_every_5_minutes_with_a_worker_secret(self):
        worker = self.read("tools", "external_tick", "worker.js")
        wrangler = self.read("tools", "external_tick", "wrangler.toml")
        self.assertIn("https://api.github.com/repos/mkuhtze-code/kraken-paper-bot/actions/workflows/bot.yml/dispatches", worker)
        self.assertIn('method: "POST"', worker)
        self.assertIn('JSON.stringify({ ref: "main" })', worker)
        self.assertIn("env.GITHUB_TOKEN", worker)
        self.assertNotIn("ghp_", worker)
        self.assertNotIn("github_pat_", worker)
        self.assertIn('crons = ["*/5 * * * *"]', wrangler)
        self.assertIn('name = "paper-bot-tick"', wrangler)
        self.assertIn("wrangler secret put GITHUB_TOKEN", wrangler)

    def test_platform_docs_give_the_owner_plain_steps_for_both_tickers(self):
        doc = self.read("docs", "PLATFORM.md")
        url = "https://api.github.com/repos/mkuhtze-code/kraken-paper-bot/actions/workflows/bot.yml/dispatches"
        for text in (url, '{"ref":"main"}', "Actions: Read and write", "Actions: write", "Fine-grained tokens",
                     "kraken-paper-bot", "wrangler secret put GITHUB_TOKEN", "npx wrangler deploy",
                     "cron-job.org", "Test run", "paper-bot tick", "Never put the token in this repo",
                     "primary", "backup", "HTTP 204", "every 5 minutes"):
            self.assertIn(text, doc)
        # The in-repo cron stays as the backup.
        wf = self.read(".github", "workflows", "bot.yml")
        self.assertIn('cron: "*/5 * * * *"', wf)
        self.assertIn("backup", wf)


class PhonePagesTests(unittest.TestCase):
    """The dashboard and backtest page at 360 px: honest wording, touch sizes, no overflow."""

    def read(self, name):
        with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as fh:
            return fh.read()

    def test_dashboard_says_schedule_may_be_delayed_and_shows_state_separately(self):
        js = self.read("app.js")
        self.assertIn("the schedule may be delayed", js)
        self.assertIn("No check since ", js)
        self.assertNotIn("No check for over 90 minutes", js)
        self.assertNotIn("The schedule may be paused", js)
        self.assertIn("Bot state: ", js)
        self.assertIn("hhmm", js)
        self.assertIn("Refresh now", self.read("index.html"))
        # Refresh still fetches the dashboard data with cache busting.
        self.assertIn('fetch(DATA_URL + "?t=" + Date.now()', js)

    def test_refresh_now_bypasses_cache_shows_checking_and_a_plain_result(self):
        js = self.read("app.js")
        html = self.read("index.html")
        self.assertIn("https://api.github.com/repos/mkuhtze-code/kraken-paper-bot/contents/docs/data/dashboard.json", js)
        self.assertIn('"Accept": "application/vnd.github.raw+json"', js)
        self.assertIn('cache: "no-store"', js)
        self.assertIn("Checking...", js)
        self.assertIn("No new check since ", js)
        self.assertIn("New check: last check ", js)
        self.assertIn("Data time: ", js)
        self.assertIn("refreshNow", js)
        self.assertIn("Could not get fresh data", js)
        self.assertIn('id="refresh-result"', html)
        self.assertIn('id="bot-refresh-result"', html)
        self.assertIn('id="status-gap"', html)
        self.assertIn('id="bot-status-gap"', html)

    def test_warning_says_the_ticker_is_not_running_and_bots_are_alive_but_idle(self):
        js = self.read("app.js")
        self.assertIn("The automatic ticker is not running", js)
        self.assertIn("The bots are alive but idle", js)
        self.assertIn("the schedule may be delayed", js)
        self.assertIn("Last gap: ", js)

    def test_backtest_page_shows_fast_bot_fee_warning_and_maker_comparison(self):
        js = self.read("backtest.js")
        html = self.read("backtest.html")
        self.assertIn('id="fee-warn"', html)
        self.assertIn('id="fee-note"', html)
        self.assertIn("use maker fee", js.lower())
        self.assertIn("for comparison only", js)
        self.assertIn("Trades a day", js)
        self.assertIn("range_note", js)

    def test_pages_fit_360px_with_44px_touch_targets(self):
        style = self.read("style.css")
        bt = self.read("backtest.css")
        index = self.read("index.html")
        backtest = self.read("backtest.html")
        for html in (index, backtest):
            self.assertIn('name="viewport" content="width=device-width, initial-scale=1"', html)
        self.assertIn("overflow-x: hidden", style)
        self.assertIn("overflow-x: hidden", bt)
        # Buttons and inputs are at least 44 px tall (xs/small btn class kept at 48).
        for css, sel in ((style, ".btn"), (bt, ".input"), (bt, ".tabbtn"), (bt, ".cmp-rm"),
                         (bt, ".btn.smallbtn"), (bt, ".bt .banner .btn")):
            self.assertIn(sel, css)
        def min_height(css, sel):
            m = re.search(re.escape(sel) + r"\s*\{[^}]*min-height:\s*(\d+)px", css)
            self.assertIsNotNone(m, sel)
            return int(m.group(1))
        self.assertGreaterEqual(min_height(style, ".btn"), 44)
        self.assertGreaterEqual(min_height(bt, ".input"), 44)
        self.assertGreaterEqual(min_height(bt, ".tabbtn"), 44)
        self.assertGreaterEqual(min_height(bt, ".cmp-rm"), 44)
        self.assertGreaterEqual(min_height(bt, ".btn.smallbtn"), 44)
        self.assertGreaterEqual(min_height(bt, ".bt .banner .btn"), 44)
        # Grids and cards never force a width wider than the phone.
        for name in ("style.css", "backtest.css"):
            css = self.read(name)
            for width in re.findall(r"(?<![a-z-])(?:min-width|width):\s*(\d+)px", css):
                self.assertLessEqual(int(width), 360, name)


if __name__ == "__main__":
    unittest.main()
