"""Tests for manual paper buy/sell/close on every bot."""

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

import ledger  # noqa: E402
import manual_trade  # noqa: E402
import pool  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402
import tests.test_runner as tr  # noqa: E402

NOW = dt.datetime(2026, 12, 30, 12, 0, tzinfo=dt.timezone.utc)
NOW_ISO = runner.iso(NOW)
TS = int(NOW.timestamp())
T0 = NOW - dt.timedelta(hours=4)
T1 = NOW - dt.timedelta(hours=2)


def pool_paths(tmp, bots, allocations):
    paths = tr.make_paths(tmp, bots)
    pool.save_pool({"version": 1, "total": 50000.0, "allocations": allocations}, paths.pool)
    return paths


def seed_state(paths, bid, wallet=10000.0):
    """A fresh paper account with one closed automatic trade for stats checks."""
    state = ledger.new_state(runner.iso(T0), wallet)
    state["created_at"] = runner.iso(T0)
    state["run_started_at"] = runner.iso(T0)
    state["run_started_ts"] = int(T0.timestamp())
    state["run_start_equity"] = float(wallet)
    t0, t1 = int(T0.timestamp()), int(T1.timestamp())
    ledger.open_position(state, "BTC/USD", 100.0, runner.iso(T0), t0 - 100, "auto signal",
                         fee_rate=0.001, stop=99.0, side="long", leverage=2.0,
                         risk_mode="pct", risk_value=0.01, ts=t0)
    ledger.mark(state, runner.iso(T0), t0, {"BTC/USD": 100.0})
    ledger.close_position(state, "BTC/USD", 105.0, runner.iso(T1), "stop", "target",
                          fee_rate=0.001)
    ledger.mark(state, runner.iso(T1), t1, {"BTC/USD": 105.0})
    state["market"] = {"BTC/USD": {"price": 105.0}}
    runner.save_state(paths.bot_state(bid), state)
    return state


def read_state(paths, bid):
    with open(paths.bot_state(bid)) as fh:
        return json.load(fh)


class ManualTradeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-manual-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop("AI_API_KEY", None)

    def make_bot_paths(self, allocations=None, extra_bot=None):
        bots = [tr.bot("manual-bot", "crypto", "BTC/USD", "kraken", "crypto", leverage=2,
                       leverage_max=5)]
        if extra_bot:
            bots.append(extra_bot)
        alloc = {"manual-bot": 5000.0} if allocations is None else allocations
        return pool_paths(self.tmp, bots, alloc)

    def bot_snapshot(self, paths, bid="manual-bot"):
        reg = registry.load_registry(paths.registry)
        bot = next(b for b in reg["bots"] if b["id"] == bid)
        return runner.bot_snapshot(bot, paths, NOW)

    def test_manual_long_and_close_separate_from_strategy_and_pool(self):
        paths = self.make_bot_paths()
        seed_state(paths, "manual-bot")
        before = self.bot_snapshot(paths)
        pool_before = pool.load_pool(paths.pool)
        trades_before = len(read_state(paths, "manual-bot")["trades"])

        res = manual_trade.open_manual_trade(
            "manual-bot", "long", risk_pct=1.0, stop=95.0, target=120.0,
            price=100.0, paths=paths, now=NOW)
        self.assertTrue(res["ok"], res.get("message"))
        self.assertFalse(res["skip"])
        self.assertGreater(res["size"], 0)
        self.assertGreater(res["margin"], 0)
        self.assertGreater(res["expected_loss"], 0)
        self.assertGreater(res["entry_fee"], 0)
        self.assertIsNotNone(res["liquidation_price"])
        self.assertIn("calculator", res)
        self.assertTrue(res["calculator"]["manual"])

        state = read_state(paths, "manual-bot")
        self.assertEqual(state["positions"], {})
        self.assertEqual(len(state["trades"]), trades_before)
        self.assertIn("BTC/USD", state["manual_positions"])
        pos = state["manual_positions"]["BTC/USD"]
        self.assertTrue(pos["manual"])
        self.assertEqual(pos["entry_reason"], "manual")
        self.assertEqual(pos["side"], "long")
        self.assertIn("calculator", pos)
        self.assertTrue(pos["calculator"]["manual"])
        self.assertAlmostEqual(pos["stop_price"], 95.0)

        # One manual trade per bot at a time.
        again = manual_trade.open_manual_trade(
            "manual-bot", "long", risk_pct=1.0, stop=95.0, price=100.0, paths=paths, now=NOW)
        self.assertFalse(again["ok"])
        self.assertIn("already open", again["reason"].lower())

        mid = self.bot_snapshot(paths)
        self.assertTrue(mid["manual_open"])
        self.assertEqual(mid["stats"], before["stats"])
        self.assertEqual(mid["manual_stats"]["open_positions"], 1)
        self.assertEqual(mid["manual_stats"]["trades"], 0)
        for key in ("trades", "wins", "losses", "win_rate_pct", "return_pct", "max_drawdown_pct"):
            self.assertEqual(mid["scorecard"].get(key), before["scorecard"].get(key),
                             f"scorecard {key} changed by an open manual trade")
        self.assertEqual(mid["scorecard"]["fees_usd"], before["scorecard"]["fees_usd"])

        # Pool allocations and the $50,000 invariant never change.
        doc_after_open = pool.load_pool(paths.pool)
        self.assertEqual(doc_after_open["allocations"], pool_before["allocations"])
        summ = pool.summary(doc_after_open)
        self.assertAlmostEqual(summ["allocated"] + summ["free_cash"], 50000.0)
        self.assertTrue(summ["invariant_ok"])

        closed = manual_trade.close_manual_trade(
            "manual-bot", price=110.0, paths=paths, now=NOW + dt.timedelta(minutes=5))
        self.assertTrue(closed["ok"], closed.get("message"))
        self.assertEqual(closed["exit_reason"], "manual")
        self.assertGreater(closed["pnl"], 0)
        after_state = read_state(paths, "manual-bot")
        self.assertEqual(after_state["manual_positions"], {})
        self.assertEqual(len(after_state["manual_trades"]), 1)
        trade = after_state["manual_trades"][0]
        self.assertTrue(trade["manual"])
        self.assertEqual(trade["entry_reason"], "manual")
        self.assertEqual(trade["exit_reason"], "manual")
        self.assertIn("calculator", trade)
        self.assertEqual(len(after_state["trades"]), trades_before)

        after = self.bot_snapshot(paths, "manual-bot")
        self.assertEqual(after["stats"], before["stats"])
        self.assertEqual(after["manual_stats"]["trades"], 1)
        self.assertEqual(after["manual_stats"]["wins"], 1)
        self.assertEqual(after["manual_stats"]["win_rate_pct"], 100.0)
        self.assertAlmostEqual(after["manual_stats"]["net_pnl"], round(trade["pnl"], 2), places=2)
        for key in ("trades", "wins", "losses", "win_rate_pct", "return_pct", "max_drawdown_pct"):
            self.assertEqual(after["scorecard"].get(key), before["scorecard"].get(key),
                             f"scorecard {key} changed by manual trades")
        self.assertEqual(after["scorecard"]["fees_usd"], before["scorecard"]["fees_usd"])
        self.assertEqual(read_state(paths, "manual-bot")["trades"], read_state(paths, "manual-bot")["trades"])

        # Trade feed has a Manual entry with exit reason manual.
        dash = runner.build_dashboard(registry.load_registry(paths.registry), paths, NOW)
        manual_feed = [x for x in dash["feed"] if x["bot_id"] == "manual-bot" and x.get("manual")]
        self.assertTrue(any(x["status"] == "closed" and x["exit_reason"] == "manual" for x in manual_feed))
        self.assertEqual(dash["pool"]["allocations"], pool_before["allocations"])
        self.assertAlmostEqual(dash["pool"]["allocated"] + dash["pool"]["free_cash"], 50000.0)
        self.assertTrue(dash["pool"]["invariant_ok"])

    def test_manual_short_and_target_close(self):
        paths = self.make_bot_paths()
        seed_state(paths, "manual-bot")
        before = self.bot_snapshot(paths)
        res = manual_trade.open_manual_trade(
            "manual-bot", "short", risk_pct=1.0, stop=105.0, target=90.0,
            price=100.0, paths=paths, now=NOW)
        self.assertTrue(res["ok"], res.get("message"))
        state = read_state(paths, "manual-bot")
        pos = state["manual_positions"]["BTC/USD"]
        self.assertEqual(pos["side"], "short")
        self.assertTrue(pos["manual"])
        self.assertEqual(pos["entry_reason"], "manual")
        self.assertGreater(pos["borrow_rate_daily"], 0)

        # Simulate the runner tick hitting the optional target.
        hits = manual_trade.monitor_manual_positions(
            next(b for b in registry.load_registry(paths.registry)["bots"] if b["id"] == "manual-bot"),
            state, {"BTC/USD": 89.0}, runner.iso(NOW + dt.timedelta(minutes=10)), TS + 600)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["trigger"], "target")
        trd = hits[0]["trade"]
        self.assertTrue(trd["manual"])
        self.assertEqual(trd["entry_reason"], "manual")
        self.assertEqual(trd["exit_reason"], "manual")
        self.assertEqual(pos["take_profit"], 90.0)
        runner.save_state(paths.bot_state("manual-bot"), state)
        snap = self.bot_snapshot(paths)
        self.assertEqual(snap["stats"], before["stats"])
        self.assertEqual(snap["manual_stats"]["trades"], 1)
        self.assertGreater(snap["manual_stats"]["net_pnl"], 0)

    def test_trade_blocked_by_slice(self):
        paths = self.make_bot_paths(allocations={"manual-bot": 0.0})
        state = ledger.new_state(runner.iso(T0), 10000.0)
        state["created_at"] = runner.iso(T0)
        state["market"] = {"BTC/USD": {"price": 100.0}}
        runner.save_state(paths.bot_state("manual-bot"), state)
        res = manual_trade.open_manual_trade(
            "manual-bot", "long", risk_pct=1.0, stop=95.0, price=100.0, paths=paths, now=NOW)
        self.assertFalse(res["ok"])
        self.assertIn("slice", res["reason"].lower())
        state = read_state(paths, "manual-bot")
        self.assertEqual(state["manual_positions"], {})
        self.assertEqual(state["manual_trades"], [])
        summ = pool.summary(pool.load_pool(paths.pool))
        self.assertAlmostEqual(summ["allocated"] + summ["free_cash"], 50000.0)
        self.assertEqual(summ["allocated"], 0.0)

    def test_trade_blocked_by_bracket_cap(self):
        bot = tr.bot("bracket-bot", "crypto", "XRP/USD", "kraken", "crypto", leverage=50,
                     leverage_max=50)
        paths = self.make_bot_paths(allocations={"manual-bot": 5000.0, "bracket-bot": 5000.0},
                                    extra_bot=bot)
        seed_state(paths, "bracket-bot")
        reg = registry.load_registry(paths.registry)
        b = next(x for x in reg["bots"] if x["id"] == "bracket-bot")
        state = read_state(paths, "bracket-bot")
        state["market"] = {"XRP/USD": {"price": 1.0}}
        calc = manual_trade.calculate_manual_trade(
            b, state, paths, "long", pair="XRP/USD", notional=200_000.0, price=1.0, now=NOW)
        self.assertFalse(calc["ok"])
        self.assertIn("bracket cap", calc["reason"].lower())
        self.assertEqual(calc.get("blocked_by"), "bracket_cap")
        res = manual_trade.open_manual_trade(
            "bracket-bot", "long", pair="XRP/USD", notional=200_000.0, price=1.0, paths=paths, now=NOW)
        self.assertFalse(res["ok"])
        self.assertIn("bracket cap", res["reason"].lower())
        state = read_state(paths, "bracket-bot")
        self.assertEqual(state["manual_positions"], {})

    def test_challenge_bot_allows_manual_trade_from_its_own_wallet(self):
        raw = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        challenge = next(b for b in raw["bots"] if b["id"] == "challenge-50-to-1000")
        paths = pool_paths(self.tmp, [tr.bot("manual-bot", "crypto", "BTC/USD", "kraken", "crypto")],
                           {"manual-bot": 5000.0})
        reg = registry.load_registry(paths.registry)
        doc = {"version": 1, "bots": reg["bots"] + [challenge]}
        registry.save_registry(doc, paths.registry)
        state = ledger.new_state(runner.iso(T0), 50.0)
        state["created_at"] = runner.iso(T0)
        state["market"] = {"BTC/USD": {"price": 50000.0}}
        runner.save_state(paths.bot_state("challenge-50-to-1000"), state)
        pool_before = pool.load_pool(paths.pool)

        res = manual_trade.open_manual_trade(
            "challenge-50-to-1000", "long", risk_pct=2.0, stop=49000.0, target=52000.0,
            price=50000.0, paths=paths, now=NOW)
        self.assertTrue(res["ok"], res.get("message"))
        self.assertGreater(res["size"], 0)
        self.assertLessEqual(res["margin"], 50.0)
        self.assertGreater(res["expected_loss"], 0)
        self.assertLessEqual(res["expected_loss"], 1.05)
        st = read_state(paths, "challenge-50-to-1000")
        self.assertFalse(st["positions"])
        self.assertIn("BTC/USD", st["manual_positions"])
        self.assertTrue(st["manual_positions"]["BTC/USD"]["manual"])
        self.assertEqual(pool.load_pool(paths.pool)["allocations"], pool_before["allocations"])
        self.assertNotIn("challenge-50-to-1000", pool.load_pool(paths.pool)["allocations"])
        summ = pool.summary(pool.load_pool(paths.pool))
        self.assertAlmostEqual(summ["allocated"] + summ["free_cash"], 50000.0)

    def test_manual_trade_does_not_change_bot_automatic_rule(self):
        paths = self.make_bot_paths()
        seed_state(paths, "manual-bot")
        raw_bot = next(b for b in registry.load_registry(paths.registry)["bots"]
                       if b["id"] == "manual-bot")
        rule_before = json.dumps({k: raw_bot.get(k) for k in (
            "leverage", "leverage_max", "risk_mode", "risk_value", "allow_shorts",
            "profile", "strategy", "rule_settings", "maker_entry", "slippage_mode")}, sort_keys=True)
        manual_trade.open_manual_trade("manual-bot", "long", risk_pct=1.0, stop=95.0,
                                       price=100.0, paths=paths, now=NOW)
        raw_after = next(b for b in registry.load_registry(paths.registry)["bots"]
                         if b["id"] == "manual-bot")
        rule_after = json.dumps({k: raw_after.get(k) for k in (
            "leverage", "leverage_max", "risk_mode", "risk_value", "allow_shorts",
            "profile", "strategy", "rule_settings", "maker_entry", "slippage_mode")}, sort_keys=True)
        self.assertEqual(rule_before, rule_after)


if __name__ == "__main__":
    unittest.main()
