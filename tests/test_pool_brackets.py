"""Tests for the fixed $50,000 pool, Binance bracket leverage and shared maths."""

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

import brackets  # noqa: E402
import bt_engine  # noqa: E402
import ledger  # noqa: E402
import pool  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402
import tests.test_runner as tr  # noqa: E402

NOW = tr.NOW


def make_pool_paths(tmp, bots, allocations):
    paths = tr.make_paths(tmp, bots)
    doc = {"version": 1, "total": 50000.0, "allocations": allocations}
    pool.save_pool(doc, paths.pool)
    return paths


def open_btc_bot(bid="crypto-btc-eth", **extra):
    return tr.bot(bid, "crypto", "BTC/USD", "kraken", "crypto-btceth-v2", **extra)


class PoolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-pool-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop("AI_API_KEY", None)

    def _source(self):
        k = tr.FakeKraken()
        k.prices = {"BTC/USD": 230.0}
        k.candles_by = {"BTC/USD": tr.uptrend4h()}
        return {"kraken": k}

    def _advance_and_fill(self, sources, paths):
        k = sources["kraken"]
        for sym in list(k.candles_by):
            bars = list(k.candles_by[sym])
            k.candles_by[sym] = bars + [tr.next_4h_bar(bars[-1])]
            k.prices[sym] = k.candles_by[sym][-1]["c"]
        return runner.run_once(sources=sources, paths=paths, now=NOW + dt.timedelta(hours=4),
                               news_opener=tr.OfflineNews())

    def test_two_bots_draw_from_one_pool_and_totals_add_to_50000(self):
        bots = [open_btc_bot("bot-one"), open_btc_bot("bot-two")]
        paths = make_pool_paths(self.tmp, bots, {"bot-one": 5000.0, "bot-two": 7000.0})
        sources = self._source()
        runner.run_once(sources=sources, paths=paths, now=NOW, news_opener=tr.OfflineNews())
        self._advance_and_fill(sources, paths)
        reg = registry.load_registry(paths.registry)
        d = runner.build_dashboard(reg, paths, NOW)
        p = d["pool"]
        self.assertEqual(p["total"], 50000.0)
        self.assertEqual(p["allocated"], 12000.0)
        self.assertEqual(p["free_cash"], 38000.0)
        self.assertTrue(p["invariant_ok"])
        self.assertAlmostEqual(p["allocated"] + p["free_cash"], 50000.0)
        self.assertNotIn("challenge-50-to-1000", p["allocations"])
        by_id = {b["id"]: b for b in d["bots"]}
        one, two = by_id["bot-one"], by_id["bot-two"]
        self.assertEqual(one["pool_slice"], 5000.0)
        self.assertEqual(two["pool_slice"], 7000.0)
        self.assertTrue(one["pool_member"] and two["pool_member"])
        # Both bots opened from their own slice; equity = slice + own P/L.
        self.assertTrue(one["open_positions"])
        self.assertTrue(two["open_positions"])
        for b in (one, two):
            self.assertAlmostEqual(b["equity"], b["pool_slice"] + b["carried_pnl"], places=2)
            self.assertLessEqual(b["slice_cash"], b["pool_slice"] + 0.01)

    def test_move_money_between_bots_and_invariant_holds(self):
        bots = [open_btc_bot("bot-one"), open_btc_bot("bot-two")]
        paths = make_pool_paths(self.tmp, bots, {"bot-one": 5000.0, "bot-two": 7000.0})
        doc = pool.load_pool(paths.pool)
        doc = pool.move_allocation(doc, "bot-one", "bot-two", 1500.0)
        pool.save_pool(doc, paths.pool)
        p = pool.summary(pool.load_pool(paths.pool), bots)
        self.assertEqual(p["allocations"]["bot-one"], 3500.0)
        self.assertEqual(p["allocations"]["bot-two"], 8500.0)
        self.assertEqual(p["free_cash"], 38000.0)
        self.assertEqual(p["allocated"], 12000.0)
        self.assertTrue(p["invariant_ok"])
        with self.assertRaises(pool.PoolError):
            pool.set_allocation(pool.load_pool(paths.pool), "bot-one", 50000.0)

    def test_bot_blocked_by_slice_sits_idle(self):
        bots = [open_btc_bot("bot-one"), open_btc_bot("bot-empty")]
        paths = make_pool_paths(self.tmp, bots, {"bot-one": 5000.0, "bot-empty": 0.0})
        sources = self._source()
        recs = runner.run_once(sources=sources, paths=paths, now=NOW, news_opener=tr.OfflineNews())
        recs = recs + self._advance_and_fill(sources, paths)
        s_empty = json.load(open(paths.bot_state("bot-empty")))
        self.assertEqual(s_empty["positions"], {})
        refusals = [r for r in recs if r["bot"] == "bot-empty" and "pool slice" in r["reason"].lower()]
        self.assertTrue(refusals, "an entry must be refused with a clear pool-slice reason")
        self.assertTrue(any("idle" in r["reason"].lower() for r in refusals))
        # A lost slice (negative carried P/L) also blocks the bot.
        bot = registry.normalise_bot(open_btc_bot("bot-lost"))
        bot["_pool_slice_amount"] = 100.0
        state = ledger.new_state("2026-01-01T00:00:00Z", 10000.0)
        state["cash"] = 0.0
        pos, msg = runner._open_bot_position(state, bot, "BTC/USD", 100.0, "2026-01-01T00:00:00Z", 1, "test",
                                             stop=99.0, leverage=2)
        self.assertIsNone(pos)
        self.assertIn("idle", msg.lower())
        self.assertIn("pool slice", msg.lower())

    def test_repo_dashboard_pool_totals_and_challenge_separate(self):
        paths = runner.Paths()
        reg = registry.load_registry(paths.registry)
        d = runner.build_dashboard(reg, paths, NOW)
        p = d["pool"]
        self.assertIsNotNone(p)
        self.assertEqual(p["total"], 50000.0)
        self.assertAlmostEqual(p["allocated"] + p["free_cash"], 50000.0)
        self.assertTrue(p["invariant_ok"])
        self.assertNotIn("challenge-50-to-1000", p["allocations"])
        self.assertEqual(sum(p["allocations"].values()), p["allocated"])
        challenge = [b for b in d["bots"] if b["id"] == "challenge-50-to-1000"][0]
        self.assertFalse(challenge["pool_member"])
        self.assertIsNone(challenge["pool_slice"])
        self.assertEqual(challenge["starting_balance"], 100.0)
        for b in d["bots"]:
            if b["pool_member"]:
                self.assertAlmostEqual(b["equity"], b["pool_slice"] + b["carried_pnl"], places=2)


class BracketTests(unittest.TestCase):
    def test_bracket_cap_cuts_leverage_and_size(self):
        base = ledger.calc_trade(100000, 7000, 100, 99.9, leverage=75, leverage_max=75,
                                 risk_mode="pct", risk_value=0.01, fee_rate=0.001)
        capped = ledger.calc_trade(100000, 7000, 100, 99.9, leverage=75, leverage_max=75,
                                   risk_mode="pct", risk_value=0.01, fee_rate=0.001, pair="BNB/USD")
        self.assertFalse(base["skip"])
        self.assertFalse(capped["skip"])
        self.assertTrue(capped["bracket_capped"])
        self.assertLess(capped["leverage_used"], 75.0)
        self.assertLessEqual(capped["leverage_used"], capped["bracket"]["max_leverage"])
        self.assertLess(capped["notional"], base["notional"])
        self.assertGreater(capped["maintenance_margin_rate"], 0.0)
        # Effective cap is the lower of bot setting and bracket max for the size.
        b = brackets.bracket_for_notional("BNB/USD", capped["notional"])
        self.assertLessEqual(capped["effective_leverage_cap"], b["max_leverage"])
        # Liquidation uses the bracket maintenance margin rate.
        expected = ledger.liquidation_price("long", 100.0, capped["leverage_used"],
                                            mmr=capped["maintenance_margin_rate"])
        self.assertAlmostEqual(capped["liquidation_price"], expected, places=9)

    def test_missing_margin_skips_with_a_clear_code(self):
        r = ledger.calc_trade(10000, 0.0, 100, 99, leverage=2, risk_mode="pct", risk_value=0.01, pair="BTC/USD")
        self.assertTrue(r["skip"])
        self.assertEqual(r["skip_code"], "margin_short")
        self.assertIn("margin", r["reason"].lower())

    def test_pair_bracket_table_and_effective_cap_in_snapshot(self):
        # Self-contained fixture bot: the old volume bot is no longer in the live registry.
        tmp = tempfile.mkdtemp(prefix="paperbot-brackets-")
        self.addCleanup(shutil.rmtree, tmp, True)
        vol = tr.bot("vol-btc", "crypto", "BTC/USD", "binance", "crypto-volume-breakout",
                     strategy="crypto-volume-breakout", timeframe="1d", leverage=5, leverage_max=5)
        paths = tr.make_paths(tmp, [vol])
        reg = registry.load_registry(paths.registry)
        d = runner.build_dashboard(reg, paths, NOW)
        b = [x for x in d["bots"] if x["id"] == "vol-btc"][0]
        self.assertTrue(b["brackets"])
        info = b["brackets"][0]
        self.assertEqual(info["pair"], "BTC/USD")
        self.assertGreaterEqual(info["effective_leverage_cap"], 1.0)
        self.assertGreaterEqual(len(info["table"]), 2)
        self.assertIn("maintenance_margin_pct", info["table"][0])


class SharedMathsTests(unittest.TestCase):
    def test_calculator_and_backtester_agree_on_a_trade(self):
        bars = tr.uptrend4h(120, 100.0)
        # Add a pullback so the trend entry fires with a real stop.
        bars = bars + tr.bars4h([100.0, 99.0], start=bars[-1]["t"] + 4 * 3600)
        series = [{"key": "BTC/USD", "label": "BTC/USD", "bars": bars}]
        params = dict(bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=18, breakout=10, slope_lb=3,
                      stop_mode="pct", stop_value=0.01, risk_pct=0.01, leverage=20, leverage_max=50,
                      fee=0.001, slippage=0.000155, starting_balance=10000.0)
        res = bt_engine.simulate(series, params, bars[1]["t"], bars[-1]["t"])
        self.assertGreater(res["stats"]["trades"], 0)
        t = res["trades"][0]
        c = ledger.calc_trade(10000.0, 10000.0, t["entry_price"], t["stop"], fee_rate=0.001,
                              side="long", leverage=20, leverage_max=50, risk_mode="pct",
                              risk_value=0.01, exit_slippage=0.000155, exit_fee_rate=0.001,
                              pair="BTC/USD")
        self.assertFalse(c["skip"])
        self.assertAlmostEqual(t["qty"], c["qty"], places=8)
        self.assertAlmostEqual(t["margin"], c["margin"], places=8)
        self.assertAlmostEqual(t["notional"], c["notional"], places=8)
        self.assertGreaterEqual(t["fees"], c["entry_fee"])
        self.assertAlmostEqual(t["liquidation_price"], c["liquidation_price"], places=8)
        self.assertAlmostEqual(t["effective_leverage_cap"], c["effective_leverage_cap"], places=8)
        self.assertAlmostEqual(t["calculator"]["entry_fee"], c["entry_fee"], places=8)

    @unittest.skipUnless(shutil.which("node"), "node is not installed here")
    def test_browser_backtester_matches_python_with_leverage(self):
        import subprocess
        bars1 = tr.bars4h([100 + i for i in range(1, 121)])
        series = [{"key": "BTC/USD", "label": "BTC/USD", "bars": bars1}]
        params = dict(bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=18, breakout=10, slope_lb=3,
                      stop_mode="pct", stop_value=0.01, risk_pct=0.01, leverage=20, leverage_max=50,
                      fee=0.001, slippage=0.000155, starting_balance=10000.0)
        start, end = bars1[1]["t"], bars1[-1]["t"]
        py = bt_engine.simulate(series, params, start, end)
        code = (
            'const BT=require("./docs/backtest-engine.js");'
            'let s="";process.stdin.on("data",c=>s+=c);process.stdin.on("end",()=>{'
            'const r=JSON.parse(s);const x=BT.simulate(r.series,r.params,r.start,r.end);'
            'process.stdout.write(JSON.stringify({stats:x.stats,first:x.trades[0]||null}));});'
        )
        out = subprocess.run(["node", "-e", code], cwd=ROOT,
                             input=json.dumps({"series": series, "params": params, "start": start, "end": end}),
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr[-1000:])
        js = json.loads(out.stdout)
        for k in ("trades", "final_equity", "total_return_pct", "fees_paid", "funding_paid", "max_drawdown_pct"):
            self.assertAlmostEqual(py["stats"][k], js["stats"][k], places=6, msg=k)
        if py["trades"]:
            self.assertAlmostEqual(py["trades"][0]["qty"], js["first"]["qty"], places=8)
            self.assertAlmostEqual(py["trades"][0]["liquidation_price"], js["first"]["liquidation_price"], places=8)


if __name__ == "__main__":
    unittest.main()
