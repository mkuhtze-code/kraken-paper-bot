"""Tests for the entropy-style asset view and trade feed.

Covers:
  * mark-to-market points recorded on open positions each tick, stamped on close
  * feed card data across bots (newest first, active/closed, marks)
  * old states/trades without marks still load and simply produce no sparkline
  * bot view and feed UI markup, classes and honest-data labels
"""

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

NOW = dt.datetime(2026, 12, 31, 12, 0, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())


def iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_bot(**extra):
    raw = {
        "id": "crypto-xrp", "name": "Crypto XRP", "market": "crypto",
        "symbol": "XRP/USD", "data_source": "kraken", "timeframe": "4h",
        "enabled": True, "wallet": 10000, "profile": "crypto",
        "leverage": 1, "leverage_max": 5,
    }
    raw.update(extra)
    return registry.normalise_bot(raw)


def write_state(paths, bid, state):
    os.makedirs(os.path.dirname(paths.bot_state(bid)), exist_ok=True)
    with open(paths.bot_state(bid), "w", encoding="utf-8") as fh:
        json.dump(state, fh)


class MarkTests(unittest.TestCase):
    def test_marks_recorded_each_tick_and_stamped_on_close(self):
        state = ledger.new_state(iso(NOW), 10000.0)
        pos, msg = ledger.open_position(state, "XRP/USD", 1.0, iso(NOW), 1, "test signal",
                                        stop=0.9, side="long", leverage=1.0)
        self.assertIsNotNone(pos, msg)
        self.assertEqual(pos.get("marks", []), [])

        t1 = NOW + dt.timedelta(minutes=10)
        t2 = NOW + dt.timedelta(minutes=20)
        ledger.mark(state, iso(t1), int(t1.timestamp()), {"XRP/USD": 1.02})
        ledger.mark(state, iso(t2), int(t2.timestamp()), {"XRP/USD": 0.98})
        marks = pos["marks"]
        self.assertEqual(len(marks), 2)
        for m in marks:
            self.assertEqual(set(m.keys()), {"t", "ts", "price", "unrealized_pnl"})
            self.assertIn("t", m)
            self.assertIsInstance(m["ts"], int)
        self.assertEqual(marks[0]["t"], iso(t1))
        self.assertEqual(marks[0]["price"], 1.02)
        self.assertAlmostEqual(marks[0]["unrealized_pnl"], round(pos["qty"] * 0.02, 2), places=2)
        self.assertEqual(marks[1]["price"], 0.98)
        self.assertAlmostEqual(marks[1]["unrealized_pnl"], round(pos["qty"] * -0.02, 2), places=2)

        trade, msg = ledger.close_position(state, "XRP/USD", 1.01, iso(t2), "trend_break", "test exit")
        self.assertIsNotNone(trade, msg)
        self.assertEqual(trade["marks"], marks)
        self.assertEqual(state["positions"], {})

    def test_price_history_recorded_from_real_tick_prices(self):
        state = ledger.new_state(iso(NOW), 10000.0)
        ledger.mark(state, iso(NOW), TS, {"XRP/USD": 1.0})
        ledger.mark(state, iso(NOW + dt.timedelta(minutes=10)), TS + 600, {"XRP/USD": 1.05})
        hist = state["price_history"]["XRP/USD"]
        self.assertEqual([p["p"] for p in hist], [1.0, 1.05])
        self.assertEqual(hist[-1]["ts"], TS + 600)

    def test_old_trade_without_marks_keeps_loading(self):
        state = ledger.new_state(iso(NOW), 10000.0)
        state["trades"] = [{
            "id": "XRP/USD|1|old", "pair": "XRP/USD", "side": "long", "qty": 5.0,
            "leverage": 1.0, "entry_price": 1.0, "entry_time": iso(NOW),
            "exit_price": 1.1, "exit_time": iso(NOW + dt.timedelta(minutes=5)),
            "exit_kind": "trend_break", "exit_reason": "old exit",
            "entry_reason": "old entry", "fees": 0.01, "pnl": 0.49, "pnl_pct": 9.8,
        }]
        tmp = tempfile.mkdtemp(prefix="paperbot-marks-")
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, True))
        paths = runner.Paths(tmp)
        write_state(paths, "crypto-xrp", state)
        snap = runner.bot_snapshot(new_bot(), paths, NOW)
        self.assertEqual(snap["recent_trades"][0]["marks"], [])


class FeedDataTests(unittest.TestCase):
    def _paths(self):
        tmp = tempfile.mkdtemp(prefix="paperbot-feed-")
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, True))
        paths = runner.Paths(tmp)
        os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
        return paths

    def test_feed_has_active_and_closed_cards_newest_first_with_marks(self):
        paths = self._paths()
        bot_a = new_bot(id="crypto-xrp", name="Crypto XRP")
        bot_b = new_bot(id="crypto-btc", name="Crypto BTC", symbol="BTC/USD", profile="crypto-btceth-v2")

        # Bot A: one closed trade with two marks.
        state_a = ledger.new_state(iso(NOW - dt.timedelta(hours=2)), 10000.0)
        pos_a, _ = ledger.open_position(state_a, "XRP/USD", 1.0, iso(NOW - dt.timedelta(hours=2)), 1,
                                        "signal", stop=1.1, side="short", leverage=2.0)
        self.assertIsNotNone(pos_a)
        t1 = NOW - dt.timedelta(hours=1, minutes=30)
        t2 = NOW - dt.timedelta(hours=1)
        ledger.mark(state_a, iso(t1), int(t1.timestamp()), {"XRP/USD": 0.98})
        ledger.mark(state_a, iso(t2), int(t2.timestamp()), {"XRP/USD": 0.95})
        trade, _ = ledger.close_position(state_a, "XRP/USD", 0.94, iso(t2), "trend_break", "exit")
        self.assertIsNotNone(trade)
        state_a["last_check"] = {"time": iso(t2), "ts": int(t2.timestamp()), "ok": True, "errors": []}
        state_a["market"] = {"XRP/USD": {"price": 0.94, "close": 0.94}}
        write_state(paths, bot_a["id"], state_a)

        # Bot B: one active position with two marks, latest mark newest in the feed.
        state_b = ledger.new_state(iso(NOW - dt.timedelta(minutes=40)), 10000.0)
        pos_b, _ = ledger.open_position(state_b, "BTC/USD", 50000.0, iso(NOW - dt.timedelta(minutes=40)), 2,
                                        "signal", stop=48000.0, side="long", leverage=1.0)
        self.assertIsNotNone(pos_b)
        m1 = NOW - dt.timedelta(minutes=20)
        m2 = NOW - dt.timedelta(minutes=5)
        ledger.mark(state_b, iso(m1), int(m1.timestamp()), {"BTC/USD": 50500.0})
        ledger.mark(state_b, iso(m2), int(m2.timestamp()), {"BTC/USD": 51000.0})
        state_b["last_check"] = {"time": iso(m2), "ts": int(m2.timestamp()), "ok": True, "errors": []}
        state_b["market"] = {"BTC/USD": {"price": 51000.0, "close": 51000.0}}
        write_state(paths, bot_b["id"], state_b)

        doc = runner.build_dashboard({"version": 1, "bots": [bot_a, bot_b]}, paths, NOW)
        feed = doc["feed"]
        self.assertEqual(len(feed), 2)
        active, closed = feed[0], feed[1]
        self.assertEqual(active["status"], "active")
        self.assertEqual(active["bot_id"], "crypto-btc")
        self.assertEqual(active["bot_name"], "Crypto BTC")
        self.assertEqual(active["side"], "long")
        self.assertEqual(active["pair"], "BTC/USD")
        self.assertEqual(active["leverage"], 1.0)
        self.assertGreater(active["notional"], 0)
        self.assertEqual(len(active["marks"]), 2)
        self.assertAlmostEqual(active["marks"][-1]["unrealized_pnl"], round(pos_b["qty"] * 1000.0, 2), places=2)
        self.assertGreaterEqual(feed[0]["sort_ts"], feed[1]["sort_ts"])

        self.assertEqual(closed["status"], "closed")
        self.assertEqual(closed["bot_id"], "crypto-xrp")
        self.assertEqual(closed["bot_name"], "Crypto XRP")
        self.assertEqual(closed["side"], "short")
        self.assertEqual(closed["leverage"], 2.0)
        self.assertAlmostEqual(closed["pnl"], round(trade["pnl"], 2), places=2)
        self.assertEqual(len(closed["marks"]), 2)
        self.assertEqual(closed["marks"][0]["price"], 0.98)

        # Snapshots also expose marks and real price history for the UI.
        snap_a = [b for b in doc["bots"] if b["id"] == "crypto-xrp"][0]
        self.assertEqual(snap_a["recent_trades"][0]["marks"], closed["marks"])
        snap_b = [b for b in doc["bots"] if b["id"] == "crypto-btc"][0]
        self.assertEqual(snap_b["open_positions"][0]["marks"], active["marks"])
        self.assertEqual([p["p"] for p in snap_b["price_history"]["BTC/USD"]], [50500.0, 51000.0])

    def test_old_closed_trade_has_empty_marks_and_no_sparkline_data(self):
        paths = self._paths()
        bot = new_bot()
        state = ledger.new_state(iso(NOW), 10000.0)
        state["trades"] = [{
            "id": "XRP/USD|1|old", "pair": "XRP/USD", "side": "long", "qty": 5.0,
            "leverage": 1.0, "entry_price": 1.0, "entry_time": iso(NOW - dt.timedelta(hours=1)),
            "exit_price": 1.1, "exit_time": iso(NOW), "exit_kind": "trend_break",
            "exit_reason": "old exit", "entry_reason": "old entry",
            "fees": 0.01, "pnl": 0.49, "pnl_pct": 9.8,
        }]
        write_state(paths, bot["id"], state)
        doc = runner.build_dashboard({"version": 1, "bots": [bot]}, paths, NOW)
        self.assertEqual(len(doc["feed"]), 1)
        item = doc["feed"][0]
        self.assertEqual(item["status"], "closed")
        self.assertEqual(item["marks"], [])
        self.assertEqual(doc["bots"][0]["recent_trades"][0]["marks"], [])

    def test_bot_with_no_trades_gives_empty_feed_never_a_fake_card(self):
        paths = self._paths()
        bot = new_bot()
        state = ledger.new_state(iso(NOW), 10000.0)
        write_state(paths, bot["id"], state)
        doc = runner.build_dashboard({"version": 1, "bots": [bot]}, paths, NOW)
        self.assertEqual(doc["feed"], [])
        self.assertEqual(doc["bots"][0]["open_positions"], [])
        self.assertEqual(doc["bots"][0]["recent_trades"], [])


class EntropyUiTests(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as fh:
            return fh.read()

    def test_bot_view_has_price_chart_ranges_buttons_and_market_card(self):
        html = self.read("index.html")
        js = self.read("app.js")
        css = self.read("style.css")
        for token in ("bot-pair", "bot-leverage-pill", "bot-switch", "asset-price", "asset-change",
                      "asset-change-label", "asset-chart", "asset-chart-start", "asset-chart-end",
                      "asset-live-selector", "asset-ranges", "data-range=\"Live\"", "data-range=\"1D\"",
                      "data-range=\"1W\"", "data-range=\"1M\"", "data-range=\"1Y\"",
                      "data-asset-mode=\"line\"", "data-asset-mode=\"candles\"",
                      "asset-market-card", "asset-market-pair", "asset-market-bot",
                      "asset-market-status", "asset-market-check", "backtest-engine.js"):
            self.assertIn(token, html, token)
        for token in ("renderAsset", "drawAssetSvg", "priceChangeInfo", "livePricePoints",
                      "setAssetModes", "loadAssetIndex", "chooseAssetSeries", "loadAssetBars",
                      "resampleBars", "goalEnd", "\"now\"", "Past minute", "Since last check",
                      "no live data yet", "Real \" + (meta.tf", "Line only", "real OHLC bars"):
            self.assertIn(token, js, token)
        # Candles are only drawn when every point has real OHLC fields; Live hides the candle button.
        self.assertIn("isCandles = opts.mode === \"candles\" && pts.every", js)
        self.assertIn("isFinite(p.o) && isFinite(p.h) && isFinite(p.l) && isFinite(p.c)", js)
        self.assertIn("setAssetModes(false)", js)
        self.assertIn("candleBtn.classList.toggle(\"hidden\", !canCandles)", js)
        # Honest fallback when there is no minute sample.
        self.assertIn("Since last check (", js)
        self.assertIn("Last checked ", js)
        for token in (".asset-price", ".mono", ".asset-chart-card", ".asset-market-card",
                      ".asset-modes .mode-btn.round", "border-radius: 50%", ".stale-check"):
            self.assertIn(token, css, token)

    def test_feed_has_cards_sparkline_empty_state_and_stale_check(self):
        html = self.read("index.html")
        js = self.read("app.js")
        css = self.read("style.css")
        for token in ("Trade feed", "activity-list", "feed-sub", "href=\"#/feed\""):
            self.assertIn(token, html, token)
        for token in ("renderActivity", "sparklineSvg", "fallbackFeed", "feed-card",
                      "feed-status", "feed-ticker", "side-pill", "feed-size", "feed-pnl",
                      "feed-spark", "sparkline", "Last checked ", "No trades yet",
                      "A bot with no trades stays empty", "data-status", "data-side",
                      "Active", "Closed", "LONG", "SHORT", "MINT", "RED",
                      "pts.length < 2"):
            self.assertIn(token, js, token)
        # A trade with fewer than two marks shows no line, and old panes fall back to no marks.
        self.assertIn("if (pts.length < 2) return \"\";", js)
        self.assertIn("marks: t.marks || []", js)
        self.assertIn("marks: marks", js)
        # Feed route and legacy activity route both work.
        self.assertIn("#/activity", js)
        self.assertIn("#/feed", js)
        # Green up, pink/red down sparkline colour.
        self.assertIn("var color = endV >= 0 ? MINT : RED;", js)
        for token in (".feed-card", ".feed-status.active", ".feed-status.closed",
                      ".side-pill.long", ".side-pill.short", ".feed-pnl", ".sparkline",
                      ".feed-stale"):
            self.assertIn(token, css, token)


if __name__ == "__main__":
    unittest.main()
