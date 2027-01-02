"""Multi-bot runner tests: isolation, pause, risk cap, one trade per candle, migration, news/AI."""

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

import ai  # noqa: E402
import ledger  # noqa: E402
import news  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402
from config import AI_MAX_HEADLINES_PER_CALL, RULES_VERSION  # noqa: E402

NOW = dt.datetime(2026, 12, 29, 10, 0, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())
T0 = TS - 200 * 4 * 3600  # long ago, 4h bars


def bars4h(closes, start=T0):
    return [{"t": start + i * 4 * 3600, "o": c, "h": c + 0.5, "l": c - 0.5, "c": c, "v": 1.0} for i, c in enumerate(closes)]


def uptrend4h(n=130, start=100.0):
    return bars4h([start + i for i in range(1, n + 1)])


def downtrend4h(n=130):
    return bars4h([300.0 - i for i in range(n)])


def daily_bars(closes, last_day=dt.date(2026, 12, 28)):
    n = len(closes)
    out = []
    for i, c in enumerate(closes):
        t = int(dt.datetime.combine(last_day - dt.timedelta(days=n - 1 - i), dt.time(0, 0), tzinfo=dt.timezone.utc).timestamp())
        out.append({"t": t, "o": c, "h": c * 1.001, "l": c * 0.999, "c": c, "v": 1.0})
    return out


def next_4h_bar(prev, close=None, open_=None, high=None, low=None):
    """One more 4h candle after `prev`. Crypto entries now fill at this bar's open."""
    c = prev["c"] if close is None else close
    o = prev["c"] if open_ is None else open_
    return {"t": prev["t"] + 4 * 3600, "o": o, "h": (max(o, c) + 0.5 if high is None else high),
            "l": (min(o, c) - 0.5 if low is None else low), "c": c, "v": 1.0}


def next_daily_bar(prev, close=None, open_=None, high=None, low=None):
    """One more daily candle after `prev`. Entries now fill at this bar's open."""
    c = prev["c"] if close is None else close
    o = prev["c"] if open_ is None else open_
    return {"t": prev["t"] + 86400, "o": o, "h": (max(o, c) * 1.001 if high is None else high),
            "l": (min(o, c) * 0.999 if low is None else low), "c": c, "v": 1.0}


class FakeKraken:
    def __init__(self):
        self.prices = {}
        self.candles_by = {}
        self.fail = set()
        self.intervals = []

    def price(self, symbol):
        if symbol in self.fail:
            raise RuntimeError("kraken down")
        return self.prices[symbol]

    def candles(self, symbol, interval=240):
        self.intervals.append((symbol, interval))
        if symbol in self.fail:
            raise RuntimeError("kraken down")
        return list(self.candles_by[symbol])


class FakeYahoo:
    def __init__(self):
        self.daily_by = {}
        self.calls = 0

    def daily(self, market, symbol):
        self.calls += 1
        if symbol not in self.daily_by:
            raise RuntimeError("no data")
        return list(self.daily_by[symbol])


class FakeAI:
    def __init__(self, ok=True, error=""):
        self.ok = ok
        self.error = error
        self.calls = []

    def note(self, name, symbols, headlines):
        self.calls.append({"name": name, "symbols": symbols, "headlines": list(headlines)})
        if self.ok:
            return {"ok": True, "note": "Short AI note.", "tokens": 42, "error": "", "model": "fake-model"}
        return {"ok": False, "note": "", "tokens": 0, "error": self.error, "model": "fake-model"}


class OfflineNews:
    """News opener that always fails, so tests never touch the network."""

    def __call__(self, req, timeout=15):
        raise OSError("offline in tests")


RSS_HEAD = '<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>'


def rss(items):
    body = "".join(f"<item><title>{t}</title><link>http://n/{i}</link><source>Test</source></item>" for i, t in enumerate(items))
    return RSS_HEAD + body + "</channel></rss>"


class RssOpener:
    def __init__(self, items):
        self.body = rss(items).encode("utf-8")

    def __call__(self, req, timeout=15):
        body = self.body

        class Resp:
            def read(self_inner):
                return body

            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *a):
                return False
        return Resp()


def make_paths(tmp, bots):
    wr = runner.Paths(tmp)
    os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
    doc = {"version": 1, "bots": [registry.normalise_bot(b) for b in bots]}
    registry.save_registry(doc, wr.registry)
    return wr


def bot(bid, market, symbol, source, profile, wallet=10000, enabled=True, **extra):
    entry = {"id": bid, "name": bid, "market": market, "symbol": symbol, "data_source": source,
             "enabled": enabled, "wallet": wallet, "profile": profile}
    entry.update(extra)
    return entry


def read_jsonl(path):
    with open(path, "r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


class RunnerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop("AI_API_KEY", None)

    def run_bots(self, paths, sources, now=NOW, ai_client=None, opener=None):
        return runner.run_once(sources=sources, paths=paths, now=now, ai_client=ai_client,
                               news_opener=opener or OfflineNews())


class IsolationTests(RunnerTestCase):
    def test_two_bots_run_independently_without_sharing_state(self):
        paths = make_paths(self.tmp, [
            bot("crypto-btc-eth", "crypto", ["BTC/USD", "ETH/USD"], "kraken", "crypto-btceth-v2"),
            bot("crypto-xrp", "crypto", "XRP/USD", "kraken", "crypto"),
        ])
        k = FakeKraken()
        k.prices = {"BTC/USD": 230.0, "ETH/USD": 230.0, "XRP/USD": 0.50}
        k.candles_by = {"BTC/USD": uptrend4h(), "ETH/USD": downtrend4h(), "XRP/USD": downtrend4h()}
        recs = self.run_bots(paths, {"kraken": k})
        # Signal candles queue next-open entries; the next 4h candle fills them.
        for sym in ("BTC/USD", "XRP/USD"):
            bars = list(k.candles_by[sym])
            k.candles_by[sym] = bars + [next_4h_bar(bars[-1])]
            k.prices[sym] = k.candles_by[sym][-1]["c"]
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))

        s1 = json.load(open(paths.bot_state("crypto-btc-eth")))
        s2 = json.load(open(paths.bot_state("crypto-xrp")))
        self.assertIn("BTC/USD", s1["positions"])
        self.assertNotIn("ETH/USD", s1["positions"])
        self.assertEqual(s2["positions"], {})
        self.assertEqual(s2["cash"], 10000.0)
        self.assertLess(s1["cash"], 10000.0)
        self.assertNotEqual(s1["positions"]["BTC/USD"]["qty"], s2["cash"])
        # each bot has its own log, and only its own records
        l1 = read_jsonl(paths.bot_log("crypto-btc-eth"))
        l2 = read_jsonl(paths.bot_log("crypto-xrp"))
        self.assertTrue(l1 and l2)
        self.assertTrue(all(r["bot"] == "crypto-btc-eth" for r in l1))
        self.assertTrue(all(r["bot"] == "crypto-xrp" for r in l2))
        self.assertEqual({r["bot"] for r in recs}, {"crypto-btc-eth", "crypto-xrp"})
        # each bot's equity curve is its own
        self.assertGreaterEqual(len(s2["equity_curve"]), 1)
        self.assertEqual(s2["equity_curve"][0]["e"], 10000.0)
        self.assertNotEqual(s1["equity_curve"][-1]["e"], s2["equity_curve"][-1]["e"])

    def test_disabled_bot_is_not_ticked(self):
        paths = make_paths(self.tmp, [
            bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken", "crypto-btceth-v2"),
            bot("crypto-xrp", "crypto", "XRP/USD", "kraken", "crypto", enabled=False),
        ])
        k = FakeKraken()
        k.prices = {"BTC/USD": 230.0, "XRP/USD": 230.0}
        k.candles_by = {"BTC/USD": uptrend4h(), "XRP/USD": uptrend4h()}
        self.run_bots(paths, {"kraken": k})
        self.assertFalse(os.path.exists(paths.bot_state("crypto-xrp")))
        d = json.load(open(paths.dashboard))
        xrp = [b for b in d["bots"] if b["id"] == "crypto-xrp"][0]
        self.assertFalse(xrp["enabled"])

    def test_one_broken_bot_does_not_stop_the_others(self):
        paths = make_paths(self.tmp, [
            bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken", "crypto-btceth-v2"),
            bot("crypto-xrp", "crypto", "XRP/USD", "kraken", "crypto"),
        ])
        k = FakeKraken()
        k.prices = {"BTC/USD": 230.0, "XRP/USD": 230.0}
        k.candles_by = {"BTC/USD": uptrend4h(), "XRP/USD": uptrend4h()}
        k.fail = {"BTC/USD"}
        self.run_bots(paths, {"kraken": k})
        bars = list(k.candles_by["XRP/USD"])
        k.candles_by["XRP/USD"] = bars + [next_4h_bar(bars[-1])]
        k.prices["XRP/USD"] = k.candles_by["XRP/USD"][-1]["c"]
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        s1 = json.load(open(paths.bot_state("crypto-btc-eth")))
        s2 = json.load(open(paths.bot_state("crypto-xrp")))
        self.assertFalse(s1["last_check"]["ok"])          # bot 1 saw API errors
        self.assertEqual(s1["positions"], {})
        self.assertIn("XRP/USD", s2["positions"])         # bot 2 still traded
        self.assertTrue(s2["last_check"]["ok"])


class PauseTests(RunnerTestCase):
    def _two_bots(self):
        paths = make_paths(self.tmp, [
            bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken", "crypto-btceth-v2"),
            bot("crypto-xrp", "crypto", "XRP/USD", "kraken", "crypto"),
        ])
        k = FakeKraken()
        k.prices = {"BTC/USD": 230.0, "XRP/USD": 230.0}
        k.candles_by = {"BTC/USD": uptrend4h(), "XRP/USD": uptrend4h()}
        return paths, k

    def test_paused_bot_does_not_trade_while_other_bot_does(self):
        paths, k = self._two_bots()
        runner.set_pause(paths, True, "testing pause", bot_id="crypto-btc-eth", now=NOW)
        self.run_bots(paths, {"kraken": k})
        s1 = json.load(open(paths.bot_state("crypto-btc-eth")))
        s2 = json.load(open(paths.bot_state("crypto-xrp")))
        self.assertEqual(s1["positions"], {})
        self.assertTrue(s1["paused"])
        # XRP queued its entry on the signal candle; fill at the next 4h open.
        self.assertIn("XRP/USD", s2["pending_entry"])
        bars = list(k.candles_by["XRP/USD"])
        k.candles_by["XRP/USD"] = bars + [next_4h_bar(bars[-1])]
        k.prices["XRP/USD"] = k.candles_by["XRP/USD"][-1]["c"]
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        s2 = json.load(open(paths.bot_state("crypto-xrp")))
        self.assertIn("XRP/USD", s2["positions"])
        self.assertFalse(s2["paused"])
        actions = [r["action"] for r in read_jsonl(paths.bot_log("crypto-btc-eth"))]
        self.assertIn("PAUSED", actions)
        self.assertNotIn("BUY", actions)
        # Resume: the bot signals on a closed candle, then fills at the next open.
        runner.set_pause(paths, False, bot_id="crypto-btc-eth", now=NOW + dt.timedelta(hours=4))
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        s1 = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertIn("BTC/USD", s1["pending_entry"])
        nb = k.candles_by["BTC/USD"]
        k.candles_by["BTC/USD"] = nb + [next_4h_bar(nb[-1])]
        k.prices["BTC/USD"] = k.candles_by["BTC/USD"][-1]["c"]
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=8))
        s1 = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertIn("BTC/USD", s1["positions"])

    def test_global_kill_switch_stops_every_bot(self):
        paths, k = self._two_bots()
        runner.set_pause(paths, True, "big news", now=NOW)
        self.run_bots(paths, {"kraken": k})
        for bid in ("crypto-btc-eth", "crypto-xrp"):
            s = json.load(open(paths.bot_state(bid)))
            self.assertEqual(s["positions"], {})
            self.assertIn("PAUSED", [r["action"] for r in read_jsonl(paths.bot_log(bid))])
        d = json.load(open(paths.dashboard))
        self.assertTrue(d["global_paused"])
        self.assertEqual(d["total"]["open_positions"], 0)
        runner.set_pause(paths, False, now=NOW)
        self.run_bots(paths, {"kraken": k})
        self.assertIn("BTC/USD", json.load(open(paths.bot_state("crypto-btc-eth")))["pending_entry"])
        nb = k.candles_by["BTC/USD"]
        k.candles_by["BTC/USD"] = nb + [next_4h_bar(nb[-1])]
        k.prices["BTC/USD"] = k.candles_by["BTC/USD"][-1]["c"]
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        self.assertIn("BTC/USD", json.load(open(paths.bot_state("crypto-btc-eth")))["positions"])


class RiskTests(RunnerTestCase):
    def test_risk_is_never_over_1pct_per_bot(self):
        paths = make_paths(self.tmp, [
            bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken", "crypto-btceth-v2", wallet=10000),
            bot("crypto-xrp", "crypto", "XRP/USD", "kraken", "crypto", wallet=2500),
            bot("stock-nvda", "stock", "NVDA", "yahoo", "stock", wallet=4000),
            bot("forex-eurusd", "forex", "EUR/USD", "yahoo", "forex", wallet=1500),
        ])
        k = FakeKraken()
        k.prices = {"BTC/USD": 230.0, "XRP/USD": 230.0}
        k.candles_by = {"BTC/USD": uptrend4h(), "XRP/USD": uptrend4h()}
        y = FakeYahoo()
        y.daily_by = {"NVDA": daily_bars([100.0 + i for i in range(1, 71)]),
                      "EUR/USD": daily_bars([1.00 + i * 0.004 for i in range(1, 71)])}
        self.run_bots(paths, {"kraken": k, "yahoo": y})
        # Crypto, stock and forex signals now fill at the NEXT candle open.
        for sym in ("BTC/USD", "XRP/USD"):
            bars = list(k.candles_by[sym])
            k.candles_by[sym] = bars + [next_4h_bar(bars[-1])]
            k.prices[sym] = k.candles_by[sym][-1]["c"]
        for sym in ("NVDA", "EUR/USD"):
            bars = list(y.daily_by[sym])
            y.daily_by[sym] = bars + [next_daily_bar(bars[-1], close=bars[-1]["c"] * 1.01)]
        self.run_bots(paths, {"kraken": k, "yahoo": y}, now=NOW + dt.timedelta(days=1))
        for bid, wallet in (("crypto-btc-eth", 10000), ("crypto-xrp", 2500), ("stock-nvda", 4000), ("forex-eurusd", 1500)):
            s = json.load(open(paths.bot_state(bid)))
            self.assertEqual(len(s["positions"]), 1, bid)
            pos = list(s["positions"].values())[0]
            self.assertLessEqual(pos["risk_pct_of_equity"], 1.0 + 1e-9, bid)
            self.assertLessEqual(pos["risk_amount"], wallet * 0.01 + 1e-6, bid)
            self.assertGreater(pos["risk_amount"], 0.0)
            self.assertLess(pos["stop_price"], pos["entry_price"], bid)
            # loss if the stop is hit (fees included) stays below 1% of equity
            loss = (pos["entry_price"] - pos["stop_price"]) * pos["qty"]
            self.assertLessEqual(loss, wallet * 0.01 + 1e-6, bid)
        # bot 1 keeps its own 5% fixed stop; XRP uses an ATR stop
        s1 = json.load(open(paths.bot_state("crypto-btc-eth")))
        p1 = s1["positions"]["BTC/USD"]
        self.assertAlmostEqual(p1["stop_price"], p1["entry_price"] * 0.95, places=6)
        self.assertGreater(p1["entry_price"], 230.0)  # measured 0.30 bps entry slippage added cost
        sx = json.load(open(paths.bot_state("crypto-xrp")))
        px = sx["positions"]["XRP/USD"]
        self.assertNotAlmostEqual(px["stop_price"] / px["entry_price"], 0.95, places=2)

    def test_25pct_drawdown_blocks_new_entries_for_that_bot_only(self):
        paths = make_paths(self.tmp, [
            bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken", "crypto-btceth-v2"),
            bot("crypto-xrp", "crypto", "XRP/USD", "kraken", "crypto"),
        ])
        # give bot 1 a 30% drawdown in its saved state
        st = ledger.new_state("2026-12-01T00:00:00Z", 10000.0)
        st["peak_equity"] = 10000.0
        st["max_drawdown_pct"] = 30.0
        st["cash"] = 7000.0
        runner.save_state(paths.bot_state("crypto-btc-eth"), st)
        k = FakeKraken()
        k.prices = {"BTC/USD": 230.0, "XRP/USD": 230.0}
        k.candles_by = {"BTC/USD": uptrend4h(), "XRP/USD": uptrend4h()}
        self.run_bots(paths, {"kraken": k})
        s1 = json.load(open(paths.bot_state("crypto-btc-eth")))
        s2 = json.load(open(paths.bot_state("crypto-xrp")))
        self.assertEqual(s1["positions"], {})
        self.assertTrue(any("kill switch" in r["reason"] for r in read_jsonl(paths.bot_log("crypto-btc-eth"))))
        self.assertIn("XRP/USD", s2["pending_entry"])
        bars = list(k.candles_by["XRP/USD"])
        k.candles_by["XRP/USD"] = bars + [next_4h_bar(bars[-1])]
        k.prices["XRP/USD"] = k.candles_by["XRP/USD"][-1]["c"]
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        s2 = json.load(open(paths.bot_state("crypto-xrp")))
        self.assertIn("XRP/USD", s2["positions"])


class CandleTests(RunnerTestCase):
    def test_no_duplicate_trade_for_the_same_candle_on_rerun(self):
        paths = make_paths(self.tmp, [bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken", "crypto-btceth-v2")])
        k = FakeKraken()
        k.prices = {"BTC/USD": 230.0}
        k.candles_by = {"BTC/USD": uptrend4h()}
        self.run_bots(paths, {"kraken": k})
        s = json.load(open(paths.bot_state("crypto-btc-eth")))
        # The signal candle only queues the entry: no self-candle fill.
        self.assertEqual(s["positions"], {})
        self.assertIn("BTC/USD", s["pending_entry"])
        logs = read_jsonl(paths.bot_log("crypto-btc-eth"))
        self.assertEqual(sum(1 for r in logs if r["action"] == "BUY"), 0)
        # rerun at the same candle (and an overlapping run at the same moment): no fill, no duplicate
        self.run_bots(paths, {"kraken": k})
        self.run_bots(paths, {"kraken": k})
        s = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertEqual(s["positions"], {})
        self.assertEqual(list(s["pending_entry"]), ["BTC/USD"])
        self.assertEqual(sum(1 for r in read_jsonl(paths.bot_log("crypto-btc-eth")) if r["action"] == "BUY"), 0)
        # a new candle arrives: the pending entry fills at its open, once.
        new_candle = list(k.candles_by["BTC/USD"]) + [{"t": uptrend4h()[-1]["t"] + 4 * 3600, "o": 230.5, "h": 232.0, "l": 230.0, "c": 231.5, "v": 1.0}]
        k.candles_by["BTC/USD"] = new_candle
        k.prices["BTC/USD"] = 231.5
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        s = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertEqual(len(s["positions"]), 1)
        qty = s["positions"]["BTC/USD"]["qty"]
        cash = s["cash"]
        self.assertAlmostEqual(s["positions"]["BTC/USD"]["entry_price"], 230.5 * (1.0 + 0.30 / 10000.0), places=6)
        logs = read_jsonl(paths.bot_log("crypto-btc-eth"))
        self.assertEqual(sum(1 for r in logs if r["action"] == "BUY"), 1)
        self.assertTrue(any("No new closed 4h candle" in r["reason"] for r in logs))
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        s = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertEqual(s["positions"]["BTC/USD"]["qty"], qty)
        self.assertEqual(s["cash"], cash)
        self.assertEqual(sum(1 for r in read_jsonl(paths.bot_log("crypto-btc-eth")) if r["action"] == "BUY"), 1)

    def test_trade_is_logged_once_per_candle(self):
        paths = make_paths(self.tmp, [bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken", "crypto-btceth-v2")])
        k = FakeKraken()
        k.prices = {"BTC/USD": 230.0}
        # candle 1: no signal yet (short history). Build 130 flat bars then one breakout candle.
        flat = bars4h([100.0] * 130)
        breakout = flat + [{"t": flat[-1]["t"] + 4 * 3600, "o": 100.0, "h": 101.0, "l": 99.0, "c": 100.8, "v": 1.0}]
        k.candles_by["BTC/USD"] = breakout
        k.prices["BTC/USD"] = 100.8
        self.run_bots(paths, {"kraken": k})
        self.run_bots(paths, {"kraken": k})
        self.assertEqual([r for r in read_jsonl(paths.bot_log("crypto-btc-eth")) if r["action"] == "BUY"], [])
        # Next closed candle: fill at its open, not at the signal close.
        nxt = next_4h_bar(breakout[-1], open_=100.8, close=101.0)
        k.candles_by["BTC/USD"] = breakout + [nxt]
        k.prices["BTC/USD"] = nxt["c"]
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4))
        logs = read_jsonl(paths.bot_log("crypto-btc-eth"))
        buys = [r for r in logs if r["action"] == "BUY"]
        self.assertEqual(len(buys), 1)
        self.assertEqual(buys[0]["candle_time"], runner.iso_from_ts(nxt["t"]))


class DailyTests(RunnerTestCase):
    def _paths(self):
        return make_paths(self.tmp, [bot("stock-nvda", "stock", "NVDA", "yahoo", "stock")])

    def test_stock_bot_acts_only_on_a_new_trading_day(self):
        paths = self._paths()
        y = FakeYahoo()
        y.daily_by = {"NVDA": daily_bars([100.0 + i for i in range(1, 71)])}
        self.run_bots(paths, {"yahoo": y})
        s = json.load(open(paths.bot_state("stock-nvda")))
        # The signal day only queues the entry: no fill at the signal close.
        self.assertNotIn("NVDA", s["positions"])
        self.assertIn("NVDA", s.get("pending_entry") or {})
        logs = read_jsonl(paths.bot_log("stock-nvda"))
        self.assertTrue(any(r["action"] == "NEW_DAY" and "New trading day" in r["reason"] for r in logs))
        self.assertTrue(any(r["action"] == "NEXT_OPEN" for r in logs))
        self.assertEqual(sum(1 for r in logs if r["action"] == "BUY"), 0)
        # The next daily candle opens: the entry fills at that open.
        bars = list(y.daily_by["NVDA"])
        nxt = next_daily_bar(bars[-1], close=bars[-1]["c"] * 1.01)
        y.daily_by["NVDA"] = bars + [nxt]
        later = NOW + dt.timedelta(days=1)
        self.run_bots(paths, {"yahoo": y}, now=later)
        s = json.load(open(paths.bot_state("stock-nvda")))
        self.assertIn("NVDA", s["positions"])
        self.assertAlmostEqual(s["positions"]["NVDA"]["entry_price"], nxt["o"], places=9)
        self.assertEqual(s["positions"]["NVDA"]["entry_candle"], nxt["t"])
        logs = read_jsonl(paths.bot_log("stock-nvda"))
        self.assertEqual(sum(1 for r in logs if r["action"] == "BUY"), 1)
        # same day, later run: nothing happens and the log says why
        later = later + dt.timedelta(hours=3)
        self.run_bots(paths, {"yahoo": y}, now=later)
        logs = read_jsonl(paths.bot_log("stock-nvda"))
        self.assertEqual(sum(1 for r in logs if r["action"] == "BUY"), 1)
        skips = [r for r in logs if r["action"] == "SKIP"]
        self.assertTrue(any("No new trading day for NVDA" in r["reason"] and "market days" in r["reason"] for r in skips))
        # next trading day with a gap down through the stop -> stop exit at the open
        bars = list(y.daily_by["NVDA"])
        stop = s["positions"]["NVDA"]["stop_price"]
        gap_bar = {"t": bars[-1]["t"] + 86400, "o": stop * 0.95, "h": stop, "l": stop * 0.9, "c": stop * 0.97, "v": 1.0}
        y.daily_by["NVDA"] = bars + [gap_bar]
        self.run_bots(paths, {"yahoo": y}, now=later + dt.timedelta(days=1))
        s = json.load(open(paths.bot_state("stock-nvda")))
        self.assertEqual(s["positions"].get("NVDA"), None)
        self.assertEqual(s["trades"][-1]["exit_kind"], "stop_gap")
        self.assertAlmostEqual(s["trades"][-1]["exit_price"], stop * 0.95, places=2)
        self.assertTrue(any(r["action"] == "SELL" and "gap" in r["reason"] for r in read_jsonl(paths.bot_log("stock-nvda"))))

    def test_stock_trend_break_exit_fills_at_the_next_daily_open(self):
        paths = self._paths()
        y = FakeYahoo()
        # long flat stretch, then two up days: price sits just above the 50-bar average,
        # so a small drop below the average comes before the hard stop.
        closes = [100.0] * 60 + [101.0, 102.0]
        flat = [{"t": int(dt.datetime.combine(dt.date(2026, 12, 28) - dt.timedelta(days=len(closes) - 1 - i),
                                             dt.time(0, 0), tzinfo=dt.timezone.utc).timestamp()),
                 "o": c, "h": c + 0.5, "l": c - 0.5, "c": c, "v": 1.0} for i, c in enumerate(closes)]
        y.daily_by = {"NVDA": flat}
        self.run_bots(paths, {"yahoo": y})
        s = json.load(open(paths.bot_state("stock-nvda")))
        self.assertIn("NVDA", s.get("pending_entry") or {})
        bars = list(y.daily_by["NVDA"])
        close = 99.5
        # Next daily candle: entry fills at its open (102.0); its close breaks the
        # 50-bar average, so the exit is queued for the NEXT daily open.
        bars.append({"t": bars[-1]["t"] + 86400, "o": 102.0, "h": 102.0, "l": close - 0.1, "c": close, "v": 1.0})
        y.daily_by["NVDA"] = bars
        self.run_bots(paths, {"yahoo": y}, now=NOW + dt.timedelta(days=1))
        s = json.load(open(paths.bot_state("stock-nvda")))
        self.assertIn("NVDA", s["positions"])
        self.assertIn("NVDA", s.get("pending_exit") or {})
        self.assertEqual(s["trades"], [])
        # Next daily open fills the rule-based exit, never on the signal close.
        exit_open = 99.0
        bars.append({"t": bars[-1]["t"] + 86400, "o": exit_open, "h": 100.5, "l": exit_open - 0.5, "c": 100.0, "v": 1.0})
        y.daily_by["NVDA"] = bars
        self.run_bots(paths, {"yahoo": y}, now=NOW + dt.timedelta(days=2))
        s = json.load(open(paths.bot_state("stock-nvda")))
        self.assertNotIn("NVDA", s["positions"])
        self.assertEqual(s["trades"][-1]["exit_kind"], "trend_break")
        self.assertAlmostEqual(s["trades"][-1]["entry_price"], 102.0, places=9)
        self.assertAlmostEqual(s["trades"][-1]["exit_price"], exit_open, places=9)

    def test_forex_bot_uses_its_own_profile_and_reports_no_dollar_sign(self):
        paths = make_paths(self.tmp, [bot("forex-eurusd", "forex", "EUR/USD", "yahoo", "forex")])
        y = FakeYahoo()
        y.daily_by = {"EUR/USD": daily_bars([1.00 + i * 0.004 for i in range(1, 71)])}
        self.run_bots(paths, {"yahoo": y})
        bars = list(y.daily_by["EUR/USD"])
        nxt = next_daily_bar(bars[-1], close=bars[-1]["c"] * 1.01)
        y.daily_by["EUR/USD"] = bars + [nxt]
        self.run_bots(paths, {"yahoo": y}, now=NOW + dt.timedelta(days=1))
        s = json.load(open(paths.bot_state("forex-eurusd")))
        self.assertIn("EUR/USD", s["positions"])
        self.assertAlmostEqual(s["positions"]["EUR/USD"]["entry_price"], nxt["o"], places=9)
        logs = read_jsonl(paths.bot_log("forex-eurusd"))
        buy = [r for r in logs if r["action"] == "BUY"][0]
        self.assertIn("Hard stop at 1.", buy["reason"])
        self.assertNotIn("$1.", buy["reason"])


class MigrationTests(RunnerTestCase):
    def test_old_account_migrates_as_bot1_without_losing_history(self):
        paths = make_paths(self.tmp, [
            bot("crypto-btc-eth", "crypto", ["BTC/USD", "ETH/USD"], "kraken", "crypto-btceth-v2"),
        ])
        legacy = ledger.new_state("2026-12-01T00:00:00Z", 10000.0)
        legacy["cash"] = 9000.0
        legacy["peak_equity"] = 10500.0
        legacy["equity_curve"] = [{"t": "2026-12-01T00:00:00Z", "ts": 1_796_083_200, "e": 10000.0},
                                  {"t": "2026-12-20T00:00:00Z", "ts": 1_797_724_800, "e": 10400.0}]
        legacy["market"] = {"BTC/USD": {"price": 230.0, "candle_time": "2026-12-28T00:00:00Z"}}
        pos, _ = ledger.open_position(legacy, "ETH/USD", 2000.0, "2026-12-28T00:00:00Z", 1_796_000_000, "old buy reason")
        legacy["fees_paid"] = 12.5 + pos["entry_fee"]
        legacy["trades"] = [{"pair": "BTC/USD", "qty": 0.1, "entry_price": 100.0, "entry_time": "2026-12-02T00:00:00Z",
                             "exit_price": 110.0, "exit_time": "2026-12-05T00:00:00Z", "exit_kind": "trend_break",
                             "exit_reason": "old reason", "entry_reason": "old entry", "stop_price": 95.0,
                             "pnl": 0.98, "pnl_pct": 9.8, "fees": 0.2}]
        legacy["last_processed_candle"] = {"BTC/USD": T0 + 129 * 4 * 3600, "ETH/USD": T0 + 129 * 4 * 3600}
        os.makedirs(os.path.join(self.tmp, "data"), exist_ok=True)
        with open(paths.legacy_state, "w", encoding="utf-8") as fh:
            json.dump(legacy, fh)
        old_log = [{"ts": "2026-12-28T00:00:00Z", "pair": "BTC/USD", "kind": "check", "action": "CANDLE", "reason": "old log line 1"},
                   {"ts": "2026-12-28T00:05:00Z", "pair": "ALL", "kind": "system", "action": "DONE", "reason": "old log line 2"}]
        with open(paths.legacy_log, "w", encoding="utf-8") as fh:
            for r in old_log:
                fh.write(json.dumps(r) + "\n")

        k = FakeKraken()
        k.prices = {"BTC/USD": 230.0, "ETH/USD": 2100.0}
        k.candles_by = {"BTC/USD": downtrend4h(), "ETH/USD": uptrend4h()}  # same candles as before: no new signal
        self.run_bots(paths, {"kraken": k})

        new_state = json.load(open(paths.bot_state("crypto-btc-eth")))
        self.assertEqual(new_state["starting_balance"], 10000.0)
        self.assertEqual(new_state["created_at"], "2026-12-01T00:00:00Z")
        self.assertEqual(new_state["rules_version"], RULES_VERSION)
        self.assertEqual(new_state["trades"], legacy["trades"])
        self.assertAlmostEqual(new_state["fees_paid"], legacy["fees_paid"], places=6)
        self.assertIn("ETH/USD", new_state["positions"])
        self.assertEqual(new_state["positions"]["ETH/USD"]["entry_price"], pos["entry_price"])
        self.assertEqual(new_state["positions"]["ETH/USD"]["entry_time"], pos["entry_time"])
        self.assertEqual(new_state["equity_curve"][0]["e"], 10000.0)
        self.assertEqual(new_state["equity_curve"][1]["e"], 10400.0)
        self.assertEqual(new_state["peak_equity"], 10500.0)
        # the old log lines are still there, followed by the new run
        lines = read_jsonl(paths.bot_log("crypto-btc-eth"))
        self.assertEqual(lines[0]["reason"], "old log line 1")
        self.assertEqual(lines[1]["reason"], "old log line 2")
        self.assertTrue(any(r["action"] == "MIGRATED" for r in lines))
        self.assertFalse(any(r["action"] == "RESET" for r in lines))
        # no new trade for the already-processed candle, and the open position was kept
        self.assertFalse(any(r["action"] == "BUY" for r in lines))
        # the old files stay on disk untouched
        self.assertTrue(os.path.exists(paths.legacy_state))
        self.assertEqual(json.load(open(paths.legacy_state))["trades"], legacy["trades"])
        # a second run does not migrate again or duplicate the log prefix
        self.run_bots(paths, {"kraken": k})
        lines2 = read_jsonl(paths.bot_log("crypto-btc-eth"))
        self.assertEqual(sum(1 for r in lines2 if r["action"] == "MIGRATED"), 1)
        self.assertEqual(lines2[0]["reason"], "old log line 1")

    def test_old_rules_version_is_archived_and_reset_for_that_bot_only(self):
        paths = make_paths(self.tmp, [
            bot("crypto-btc-eth", "crypto", "BTC/USD", "kraken", "crypto-btceth-v2"),
            bot("crypto-xrp", "crypto", "XRP/USD", "kraken", "crypto"),
        ])
        for bid in ("crypto-btc-eth", "crypto-xrp"):
            st = ledger.new_state("2026-12-01T00:00:00Z", 10000.0)
            st["rules_version"] = 1
            st["cash"] = 5000.0
            st["positions"] = {"OLD/USD": {"pair": "OLD/USD", "qty": 1.0, "entry_price": 100.0, "entry_time": "2026-12-02T00:00:00Z",
                                           "stop_price": 90.0, "risk_pct_of_equity": 1.0, "risk_amount": 50.0,
                                           "entry_fee": 1.0, "entry_reason": "old", "equity_at_entry": 10000.0,
                                           "last_price": 100.0, "candle_time": 0, "candle_time_iso": ""}}
            runner.save_state(paths.bot_state(bid), st)
        k = FakeKraken()
        k.prices = {"BTC/USD": 230.0, "XRP/USD": 230.0}
        k.candles_by = {"BTC/USD": uptrend4h(), "XRP/USD": uptrend4h()}
        self.run_bots(paths, {"kraken": k})
        for bid in ("crypto-btc-eth", "crypto-xrp"):
            s = json.load(open(paths.bot_state(bid)))
            self.assertEqual(s["rules_version"], RULES_VERSION)
            self.assertNotIn("OLD/USD", s["positions"])
            self.assertEqual(s["starting_balance"], 10000.0)
            self.assertTrue(any(r["action"] == "RESET" for r in read_jsonl(paths.bot_log(bid))))
            archives = os.listdir(os.path.join(paths.bot_dir(bid), "archive"))
            self.assertEqual(len(archives), 1)
            archived = json.load(open(os.path.join(paths.bot_dir(bid), "archive", archives[0])))
            self.assertEqual(archived["rules_version"], 1)


class NewsAndAITests(RunnerTestCase):
    def _paths(self):
        return make_paths(self.tmp, [bot("crypto-xrp", "crypto", "XRP/USD", "kraken", "crypto")])

    def _source(self):
        k = FakeKraken()
        k.prices = {"XRP/USD": 1.0}
        k.candles_by = {"XRP/USD": downtrend4h()}
        return k

    def test_ai_off_when_key_missing_shows_raw_headlines_and_logs_it(self):
        paths = self._paths()
        opener = RssOpener(["XRP jumps on Ripple news", "Rain expected tomorrow", "XRP ETF sees inflows"])
        fake = FakeAI()
        self.run_bots(paths, {"kraken": self._source()}, ai_client=fake, opener=opener)
        self.assertEqual(fake.calls, [])  # no key -> AI is never called
        logs = read_jsonl(paths.bot_log("crypto-xrp"))
        off = [r for r in logs if r["action"] == "AI_OFF"]
        self.assertEqual(len(off), 1)
        self.assertIn("AI_API_KEY", off[0]["reason"])
        doc = json.load(open(paths.bot_news("crypto-xrp")))
        self.assertEqual(doc["ai"].get("note", ""), "")
        titles = sorted(i["title"] for i in doc["items"])
        self.assertEqual(titles, ["XRP ETF sees inflows", "XRP jumps on Ripple news"])  # rain filtered out
        self.assertTrue(all(i["matched"] == "XRP/USD" for i in doc["items"]))
        # the bot still ran its normal tick
        s = json.load(open(paths.bot_state("crypto-xrp")))
        self.assertTrue(s["last_check"]["ok"])

    def test_news_is_not_fetched_more_than_every_20_minutes(self):
        paths = self._paths()
        calls = {"n": 0}
        inner = RssOpener(["XRP jumps on Ripple news"])

        def opener(req, timeout=15):
            calls["n"] += 1
            return inner(req, timeout)

        k = self._source()
        self.run_bots(paths, {"kraken": k}, opener=opener)
        first = calls["n"]
        self.assertGreater(first, 0)
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(minutes=5), opener=opener)
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(minutes=19), opener=opener)
        self.assertEqual(calls["n"], first)  # rate limited by last_fetch_ts
        self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(minutes=21), opener=opener)
        self.assertGreater(calls["n"], first)

    def test_ai_note_on_new_headlines_once_per_candle_with_token_log(self):
        paths = self._paths()
        many = ["XRP headline number %d about Ripple" % i for i in range(20)]
        opener = RssOpener(many)
        fake = FakeAI()
        k = self._source()
        with mock.patch.dict(os.environ, {"AI_API_KEY": "test-key"}):
            self.run_bots(paths, {"kraken": k}, ai_client=fake, opener=opener)
            self.assertEqual(len(fake.calls), 1)
            self.assertEqual(len(fake.calls[0]["headlines"]), AI_MAX_HEADLINES_PER_CALL)
            doc = json.load(open(paths.bot_news("crypto-xrp")))
            self.assertEqual(doc["ai"]["note"], "Short AI note.")
            self.assertEqual(doc["ai"]["tokens"], 42)
            self.assertEqual(doc["ai"]["headlines"], AI_MAX_HEADLINES_PER_CALL)
            note = [r for r in read_jsonl(paths.bot_log("crypto-xrp")) if r["action"] == "AI_NOTE"]
            self.assertEqual(len(note), 1)
            self.assertIn("42 tokens", note[0]["reason"])
            self.assertEqual(note[0]["tokens"], 42)
            self.assertLessEqual(len(doc["items"]), 30)

            # same candle, new headlines arrive after the fetch window: no second AI call
            opener2 = RssOpener(many + ["XRP fresh headline one"])
            self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(minutes=21), ai_client=fake, opener=opener2)
            self.assertEqual(len(fake.calls), 1)
            logs = read_jsonl(paths.bot_log("crypto-xrp"))
            self.assertTrue(any(r["action"] == "AI_SKIP" for r in logs))
            doc = json.load(open(paths.bot_news("crypto-xrp")))
            self.assertEqual(doc["items"][0]["title"], "XRP fresh headline one")

            # next candle: one more AI call is allowed
            self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4, minutes=5), ai_client=fake,
                          opener=RssOpener(many + ["XRP fresh headline one", "XRP fresh headline two"]))
            self.assertEqual(len(fake.calls), 2)

    def test_no_ai_call_when_no_new_headlines(self):
        paths = self._paths()
        fake = FakeAI()
        k = self._source()
        with mock.patch.dict(os.environ, {"AI_API_KEY": "test-key"}):
            opener = RssOpener(["XRP jumps on Ripple news"])
            self.run_bots(paths, {"kraken": k}, ai_client=fake, opener=opener)
            self.assertEqual(len(fake.calls), 1)
            self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(minutes=25), ai_client=fake, opener=opener)
            self.assertEqual(len(fake.calls), 1)

    def test_ai_failure_never_fails_the_tick(self):
        paths = self._paths()
        fake = FakeAI(ok=False, error="HTTP 429 quota")
        with mock.patch.dict(os.environ, {"AI_API_KEY": "test-key"}):
            recs = self.run_bots(paths, {"kraken": self._source()}, ai_client=fake,
                                 opener=RssOpener(["XRP jumps on Ripple news"]))
        self.assertEqual(len(fake.calls), 1)
        self.assertTrue(any(r["action"] == "AI_ERROR" and "429" in r["reason"] for r in recs))
        s = json.load(open(paths.bot_state("crypto-xrp")))
        self.assertTrue(s["last_check"]["ok"])
        self.assertEqual(s["last_check"]["errors"], [])
        doc = json.load(open(paths.bot_news("crypto-xrp")))
        self.assertEqual(doc["ai"].get("note", ""), "")
        self.assertEqual(doc["items"][0]["title"], "XRP jumps on Ripple news")

    def test_news_failure_never_fails_the_tick(self):
        paths = self._paths()
        recs = self.run_bots(paths, {"kraken": self._source()}, opener=OfflineNews())
        self.assertTrue(any(r["action"] == "NEWS_ERROR" for r in recs))
        s = json.load(open(paths.bot_state("crypto-xrp")))
        self.assertTrue(s["last_check"]["ok"])

    def test_news_does_not_change_buy_or_sell_decisions(self):
        # Same market data, one run with scary headlines and AI, one without any news: same trades.
        results = []
        for use_news in (False, True):
            tmp = tempfile.mkdtemp(prefix="paperbot-news-")
            self.addCleanup(shutil.rmtree, tmp, True)
            paths = runner.Paths(tmp)
            os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
            registry.save_registry({"version": 1, "bots": [registry.normalise_bot(
                bot("crypto-xrp", "crypto", "XRP/USD", "kraken", "crypto"))]}, paths.registry)
            k = FakeKraken()
            k.prices = {"XRP/USD": 230.0}
            k.candles_by = {"XRP/USD": uptrend4h()}
            with mock.patch.dict(os.environ, {"AI_API_KEY": "test-key"} if use_news else {}, clear=False):
                if not use_news:
                    os.environ.pop("AI_API_KEY", None)
                self.run_bots(paths, {"kraken": k}, ai_client=FakeAI() if use_news else None,
                              opener=RssOpener(["XRP crashes: warning of total collapse", "XRP panic selling"]) if use_news else OfflineNews())
                bars = list(k.candles_by["XRP/USD"])
                k.candles_by["XRP/USD"] = bars + [next_4h_bar(bars[-1])]
                k.prices["XRP/USD"] = k.candles_by["XRP/USD"][-1]["c"]
                self.run_bots(paths, {"kraken": k}, now=NOW + dt.timedelta(hours=4),
                              ai_client=FakeAI() if use_news else None,
                              opener=RssOpener(["XRP crashes: warning of total collapse", "XRP panic selling"]) if use_news else OfflineNews())
            s = json.load(open(paths.bot_state("crypto-xrp")))
            results.append((list(s["positions"].keys()), {k2: (v["qty"], v["stop_price"]) for k2, v in s["positions"].items()}, s["cash"]))
        self.assertEqual(results[0], results[1])
        self.assertEqual(len(results[0][0]), 1)


class DashboardTests(RunnerTestCase):
    def test_dashboard_snapshot(self):
        paths = make_paths(self.tmp, [
            bot("crypto-btc-eth", "crypto", ["BTC/USD", "ETH/USD"], "kraken", "crypto-btceth-v2"),
            bot("crypto-xrp", "crypto", "XRP/USD", "kraken", "crypto"),
            bot("stock-nvda", "stock", "NVDA", "yahoo", "stock"),
        ])
        k = FakeKraken()
        k.prices = {"BTC/USD": 230.0, "ETH/USD": 230.0, "XRP/USD": 230.0}
        k.candles_by = {"BTC/USD": uptrend4h(), "ETH/USD": uptrend4h(), "XRP/USD": uptrend4h()}
        y = FakeYahoo()
        y.daily_by = {"NVDA": daily_bars([100.0 + i for i in range(1, 71)])}
        self.run_bots(paths, {"kraken": k, "yahoo": y}, opener=RssOpener(["NVDA beats estimates again", "XRP jumps"]))
        # Crypto entries fill on the next 4h candle open; stock fills on the next daily candle open.
        for sym in ("BTC/USD", "ETH/USD", "XRP/USD"):
            bars = list(k.candles_by[sym])
            k.candles_by[sym] = bars + [next_4h_bar(bars[-1])]
            k.prices[sym] = k.candles_by[sym][-1]["c"]
        bars = list(y.daily_by["NVDA"])
        y.daily_by["NVDA"] = bars + [next_daily_bar(bars[-1], close=bars[-1]["c"] * 1.01)]
        self.run_bots(paths, {"kraken": k, "yahoo": y}, now=NOW + dt.timedelta(days=1),
                      opener=RssOpener(["NVDA beats estimates again", "XRP jumps"]))
        d = json.load(open(paths.dashboard))
        self.assertTrue(d["paper_only"])
        self.assertFalse(d["global_paused"])
        self.assertEqual([b["id"] for b in d["bots"]], ["crypto-btc-eth", "crypto-xrp", "stock-nvda"])
        self.assertAlmostEqual(d["total"]["equity"], sum(b["equity"] for b in d["bots"]), places=2)
        self.assertAlmostEqual(d["total"]["starting"], 30000.0)
        self.assertEqual(d["total"]["bots_on"], 3)
        self.assertEqual(d["total"]["open_positions"], 4)
        self.assertEqual(len(d["curve"]), len(d["bots"][0]["curve"]))
        self.assertAlmostEqual(d["curve"][-1]["e"], d["total"]["equity"], places=2)
        for b in d["bots"]:
            for key in ("equity", "pnl", "pnl_pct", "today_pnl", "today_pnl_pct", "paused", "enabled", "last_check",
                        "open_positions", "recent_trades", "market", "market_checks", "curve", "news", "ai", "settings", "recent_log", "stats"):
                self.assertIn(key, b)
            self.assertTrue(b["last_check"]["ts"])
            self.assertTrue(b["curve"])
            self.assertEqual(len(b["open_positions"]), 2 if b["id"] == "crypto-btc-eth" else 1)
            if b["market"] == "crypto":
                self.assertEqual(b["fee_model"], "0.40% maker / 0.80% taker")
                self.assertIn("Kraken", b["fee_source"])
                self.assertEqual(b["slippage_mode"], "measured")
            else:
                self.assertEqual(b["fee_model"], "0.10% maker / 0.10% taker")
                self.assertEqual(b["slippage_mode"], "none")
            pos = b["open_positions"][0]
            self.assertGreater(pos["distance_to_stop_pct"], 0)
            self.assertLess(pos["stop_price"], pos["entry_price"])
            self.assertIsInstance(pos["risk_amount"], float)
            self.assertTrue(b["settings"]["stop"])
            self.assertEqual(b["settings"]["risk_pct"], 1.0)
            if b["id"] == "crypto-btc-eth":
                self.assertEqual(b["news"], [])
            else:
                self.assertTrue(b["news"])  # only headlines about this bot's own symbol
            self.assertIn("news", [r["kind"] for r in b["recent_log"]])
            self.assertEqual(b["ai"].get("note", ""), "")
        xrp = [b for b in d["bots"] if b["id"] == "crypto-xrp"][0]
        self.assertTrue(xrp["settings"]["daily_only"] is False)
        self.assertFalse(xrp["ai"]["enabled"])
        self.assertTrue(all("matched" in n for n in xrp["news"]))
        stock = [b for b in d["bots"] if b["id"] == "stock-nvda"][0]
        self.assertTrue(stock["settings"]["daily_only"])
        self.assertEqual(stock["market"], "stock")
        self.assertEqual(stock["market_checks"][0]["pair"], "NVDA")
        self.assertEqual(stock["market_checks"][0]["candle_time"], "2026-12-29")

    def test_today_change_uses_last_point_before_today(self):
        paths = make_paths(self.tmp, [bot("crypto-xrp", "crypto", "XRP/USD", "kraken", "crypto")])
        k = FakeKraken()
        k.prices = {"XRP/USD": 1.0}
        k.candles_by = {"XRP/USD": downtrend4h()}
        self.run_bots(paths, {"kraken": k}, now=NOW - dt.timedelta(days=1))
        k.prices["XRP/USD"] = 1.1
        self.run_bots(paths, {"kraken": k}, now=NOW)
        d = json.load(open(paths.dashboard))
        b = d["bots"][0]
        # flat bot (no position): today's change is 0; equity stays at the starting balance
        self.assertAlmostEqual(b["today_pnl"], 0.0)
        self.assertAlmostEqual(b["pnl"], 0.0)
        self.assertTrue(b["last_check"]["ok"])


if __name__ == "__main__":
    unittest.main()
