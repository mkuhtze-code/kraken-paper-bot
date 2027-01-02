"""Focused tests for the deterministic brain engine step 1 (shadow mode).

Covers determinism, guard borders, trade-manager Gate V2 gating, decision log
format, shadow byte-identity of state/log/config, dashboard read-out and
backtest parity between the shared managed-exit code and shadow mode.
"""

import copy
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import brain  # noqa: E402
import gate_v2  # noqa: E402
import ledger  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402

NOW = dt.datetime(2027, 1, 2, 12, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())


def state_with(equity=100.0, start=100.0, peak=100.0, trades=None, curve=None, positions=None):
    return {
        "starting_balance": start, "cash": equity, "equity": equity,
        "peak_equity": peak, "positions": positions or {}, "trades": trades or [],
        "equity_curve": curve if curve is not None else [{"t": "2027-01-01T00:00:00Z", "e": start}],
        "market": {},
    }


def make_bot(bid="test-trend", strategy="trend", timeframe="4h", brain_cfg=None):
    raw = {
        "id": bid, "name": bid, "market": "crypto", "symbol": "BTC/USD",
        "data_source": "binance", "timeframe": timeframe, "profile": "crypto",
        "strategy": strategy,
    }
    if brain_cfg is not None:
        raw["brain"] = brain_cfg
    return registry.normalise_bot(raw)


def guard_brain(**guard):
    g = {"daily_loss_pct": 0.04, "losing_streak": 2, "drawdown_pct": 0.10,
         "resume_drawdown_pct": 0.05, "allowed_hours_utc": "00:00-24:00"}
    g.update(guard)
    return {"mode": "shadow", "guard": g,
            "trade_manager": {"break_even_after_r": None, "trail_atr": None,
                              "partial_at_r": None, "take_recorded_target": False}}


class BrainConfigTests(unittest.TestCase):
    def test_defaults_are_shadow_and_old_bots_stay_backward_compatible(self):
        old = make_bot("old-bot", "trend", "4h")
        self.assertEqual(old["brain"]["mode"], "shadow")
        self.assertEqual(old["brain"]["guard"]["daily_loss_pct"], 0.04)
        self.assertEqual(old["brain"]["guard"]["losing_streak"], 2)
        self.assertEqual(old["brain"]["guard"]["allowed_hours_utc"], "00:00-24:00")
        self.assertIsNone(old["brain"]["trade_manager"]["break_even_after_r"])
        # A bot dict from an old state/config with no brain at all still works.
        bare = {"id": "bare", "strategy": "pinbar", "timeframe": "1d"}
        self.assertEqual(brain.config_for(bare)["mode"], "shadow")
        self.assertEqual(brain.config_for(bare)["guard"]["losing_streak"], 3)

    def test_registry_round_trip_keeps_brain_and_rejects_bad_modes(self):
        raw = {"id": "b-rt", "name": "RT", "market": "crypto", "symbol": "BTC/USD",
               "data_source": "binance", "brain": guard_brain()}
        bot = registry.normalise_bot(raw)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bots.json")
            registry.save_registry({"version": 1, "bots": [bot]}, path)
            back = registry.load_registry(path)["bots"][0]
            self.assertEqual(back["brain"], bot["brain"])
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot(dict(raw, brain={"mode": "live"}))
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot(dict(raw, brain={"mode": "shadow", "guard": {"daily_loss_pct": 2}}))
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot(dict(raw, brain={"mode": "shadow", "guard": {"allowed_hours_utc": "16:00-09:00"}}))
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot(dict(raw, brain={"mode": "shadow", "guard": {"losing_streak": -1}}))

    def test_repo_bots_have_shadow_brain_and_exact_defaults(self):
        doc = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        by_id = {b["id"]: b for b in doc["bots"]}
        ch = by_id["challenge-50-to-1000"]
        self.assertEqual(ch["brain"]["mode"], "shadow")
        self.assertEqual(ch["brain"]["guard"]["daily_loss_pct"], 0.04)
        self.assertEqual(ch["brain"]["guard"]["losing_streak"], 2)
        self.assertEqual(ch["brain"]["guard"]["drawdown_pct"], 0.10)
        self.assertEqual(ch["brain"]["guard"]["allowed_hours_utc"], "00:00-24:00")
        self.assertEqual(brain.allowed_manager_rules(ch), [])
        self.assertEqual(ch["equity_kill_pct"], 0.6)
        self.assertEqual(ch["leverage"], 5)
        self.assertEqual(ch["risk_value"], 0.05)
        pb = by_id["pinbar-level-1d"]
        self.assertEqual(pb["brain"]["mode"], "shadow")
        self.assertEqual(pb["brain"]["guard"]["daily_loss_pct"], 0.03)
        self.assertEqual(pb["brain"]["guard"]["losing_streak"], 3)
        self.assertEqual(pb["brain"]["trade_manager"]["break_even_after_r"], 1.0)
        self.assertEqual(brain.allowed_manager_rules(pb), ["break_even_after_r"])


class GuardBorderTests(unittest.TestCase):
    def test_daily_loss_border_at_four_percent(self):
        bot = make_bot(brain_cfg=guard_brain(daily_loss_pct=0.04))
        st = state_with(equity=96.0001)
        self.assertEqual(brain.guard_check(bot, st, NOW, equity=96.0001), [])
        trig = brain.guard_check(bot, st, NOW, equity=96.0)
        self.assertEqual([t["rule"] for t in trig], ["GUARD_DAILY_LOSS"])
        self.assertAlmostEqual(trig[0]["inputs"]["loss_pct"], 0.04)
        self.assertEqual(trig[0]["would_do"], "PAUSE_NEW_ENTRIES")
        trig = brain.guard_check(bot, st, NOW, equity=95.99)
        self.assertEqual([t["rule"] for t in trig], ["GUARD_DAILY_LOSS"])
        self.assertIn("00:00 UTC next day", trig[0]["reason"])

    def test_losing_streak_border_and_daily_reset(self):
        bot = make_bot(brain_cfg=guard_brain(losing_streak=2))
        today = NOW.strftime("%Y-%m-%d")
        one = state_with(trades=[{"pnl": -1.0, "exit_time": today + "T09:00:00Z"}])
        self.assertEqual(brain.guard_check(bot, one, NOW, equity=100.0), [])
        two = state_with(trades=[
            {"pnl": -1.0, "exit_time": today + "T09:00:00Z"},
            {"pnl": -0.5, "exit_time": today + "T10:00:00Z"},
        ])
        trig = brain.guard_check(bot, two, NOW, equity=100.0)
        self.assertEqual([t["rule"] for t in trig], ["GUARD_LOSING_STREAK"])
        self.assertEqual(trig[0]["inputs"]["losing_streak"], 2)
        self.assertEqual(trig[0]["inputs"]["threshold"], 2)
        self.assertIn("00:00 UTC next day", trig[0]["reason"])
        # A win resets the streak.
        win = state_with(trades=two["trades"] + [{"pnl": 2.0, "exit_time": today + "T10:30:00Z"}])
        self.assertEqual(brain.guard_check(bot, win, NOW, equity=100.0), [])
        # Losses from yesterday do not block after the UTC day reset.
        yday = state_with(trades=[
            {"pnl": -1.0, "exit_time": "2027-01-01T09:00:00Z"},
            {"pnl": -0.5, "exit_time": "2027-01-01T10:00:00Z"},
        ])
        self.assertEqual(brain.guard_check(bot, yday, NOW, equity=100.0), [])

    def test_drawdown_border_at_ten_percent_and_resume_level(self):
        bot = make_bot(brain_cfg=guard_brain(daily_loss_pct=0, drawdown_pct=0.10, resume_drawdown_pct=0.05))
        st = state_with(peak=100.0)
        self.assertEqual(brain.guard_check(bot, st, NOW, equity=90.01), [])
        trig = brain.guard_check(bot, st, NOW, equity=90.0)
        self.assertEqual([t["rule"] for t in trig], ["GUARD_DRAWDOWN"])
        self.assertAlmostEqual(trig[0]["inputs"]["drawdown_pct"], 0.10)
        self.assertEqual(trig[0]["inputs"]["resume_drawdown_pct"], 0.05)
        self.assertIn("5% or less", trig[0]["reason"])
        # At the resume level the drawdown check no longer triggers.
        self.assertEqual(brain.guard_check(bot, st, NOW, equity=95.0), [])

    def test_allowed_hours_start_inclusive_end_exclusive_utc(self):
        bot = make_bot(brain_cfg=guard_brain(allowed_hours_utc="09:30-16:00"))
        st = state_with()
        cases = [("09:29", ["GUARD_HOURS"]), ("09:30", []), ("15:59", []), ("16:00", ["GUARD_HOURS"])]
        for hhmm, expect in cases:
            h, m = [int(x) for x in hhmm.split(":")]
            when = dt.datetime(2027, 1, 2, h, m, tzinfo=dt.timezone.utc)
            got = [t["rule"] for t in brain.guard_check(bot, st, when, equity=100.0)]
            self.assertEqual(got, expect, hhmm)
        all_day = make_bot("all-day", brain_cfg=guard_brain(allowed_hours_utc="00:00-24:00"))
        late = dt.datetime(2027, 1, 2, 23, 59, tzinfo=dt.timezone.utc)
        self.assertEqual(brain.guard_check(all_day, st, late, equity=100.0), [])


class TradeManagerGateTests(unittest.TestCase):
    def test_pinbar_1d_break_even_has_gate_v2_evidence_and_is_on(self):
        pb = make_bot("pb", "pinbar", "1d", brain_cfg={
            "mode": "shadow", "guard": guard_brain()["guard"],
            "trade_manager": {"break_even_after_r": 1.0, "trail_atr": None,
                              "partial_at_r": None, "take_recorded_target": False}})
        self.assertEqual(brain.allowed_manager_rules(pb), ["break_even_after_r"])
        ev = brain.TRADE_MANAGER_EVIDENCE["break_even_after_r"]["approved"][0]
        self.assertEqual(ev["managed_profit_factor"], 2.877)
        self.assertEqual(ev["plain_profit_factor"], 2.201)
        metrics = {"trades": ev["trades"], "symbols_with_trades": ev["symbols"],
                   "profit_factor": ev["managed_profit_factor"],
                   "net_return_pct": ev["managed_net_return_pct"],
                   "avg_trade_usd": 1.0,
                   "worst_drawdown_pct": ev["managed_worst_drawdown_pct"]}
        self.assertTrue(gate_v2.passes(metrics))
        self.assertGreater(ev["managed_profit_factor"], ev["plain_profit_factor"])
        self.assertLess(ev["managed_worst_drawdown_pct"], ev["plain_worst_drawdown_pct"])
        self.assertGreater(ev["managed_net_return_pct"], ev["plain_net_return_pct"])

    def test_unproven_trade_manager_rules_stay_off_even_when_configured(self):
        tm = {"break_even_after_r": 1.0, "trail_atr": 1.0, "partial_at_r": 1.0,
              "take_recorded_target": True}
        pos = {"pair": "BTC/USD", "side": "long", "entry_price": 100.0, "stop_price": 90.0,
               "qty": 2.0, "take_profit": 101.0, "take_profit_r": 1.0}
        # Challenge/trend: none approved, even with all rules configured.
        trend = make_bot("ch", "trend", "4h", brain_cfg={"mode": "shadow", "guard": guard_brain()["guard"],
                                                         "trade_manager": tm})
        self.assertEqual(brain.allowed_manager_rules(trend), [])
        self.assertEqual(brain.evaluate_trade_manager(trend, pos, 110.0, atr=2.0, best_price=110.0), [])
        # Pinbar 4h: BE evidence is only for 1d.
        pb4 = make_bot("pb4", "pinbar", "4h", brain_cfg={"mode": "shadow", "guard": guard_brain()["guard"],
                                                         "trade_manager": tm})
        self.assertEqual(brain.allowed_manager_rules(pb4), [])
        self.assertEqual(brain.evaluate_trade_manager(pb4, pos, 110.0, atr=2.0, best_price=110.0), [])
        # Pinbar 1d: only break-even is approved; trail, partial and target stay off.
        pb1 = make_bot("pb1", "pinbar", "1d", brain_cfg={"mode": "shadow", "guard": guard_brain()["guard"],
                                                         "trade_manager": tm})
        self.assertEqual(brain.allowed_manager_rules(pb1), ["break_even_after_r"])
        out = brain.evaluate_trade_manager(pb1, pos, 101.0, atr=2.0, best_price=101.0)
        # At mark 101 the BE trigger (+1R = 110) is not reached; no other rule acts.
        self.assertEqual(out, [])
        out = brain.evaluate_trade_manager(pb1, pos, 110.0, atr=2.0, best_price=110.0)
        self.assertEqual([d["rule"] for d in out], ["TM_BREAK_EVEN_1R"])

    def test_break_even_border_and_fee_cover_price_long_and_short(self):
        pb = make_bot("pb1", "pinbar", "1d", brain_cfg={
            "mode": "shadow", "guard": guard_brain()["guard"],
            "trade_manager": {"break_even_after_r": 1.0, "trail_atr": None,
                              "partial_at_r": None, "take_recorded_target": False}})
        long_pos = {"pair": "BTC/USD", "side": "long", "entry_price": 100.0,
                    "stop_price": 90.0, "qty": 1.0}
        # Just under +1R: no move.
        self.assertEqual(brain.evaluate_trade_manager(pb, long_pos, 109.99, best_price=109.99), [])
        # Exactly +1R: move to fee-covering break-even (0.10% taker x 2 fills = +0.20%).
        out = brain.evaluate_trade_manager(pb, long_pos, 110.0, best_price=110.0,
                                           fee_rate=0.0010)
        self.assertEqual(len(out), 1)
        d = out[0]
        self.assertEqual(d["would_do"], "MOVE_STOP_TO_BREAK_EVEN")
        self.assertAlmostEqual(d["inputs"]["new_stop"], 100.2)
        self.assertAlmostEqual(d["inputs"]["trigger_price"], 110.0)
        self.assertAlmostEqual(brain.fee_covering_break_even("long", 100.0, 0.0010), 100.2)
        # Already better than break-even: no loosening.
        already = dict(long_pos, stop_price=101.0)
        self.assertEqual(brain.evaluate_trade_manager(pb, already, 110.0, best_price=110.0), [])
        short_pos = {"pair": "BTC/USD", "side": "short", "entry_price": 100.0,
                     "stop_price": 110.0, "qty": 1.0}
        out_s = brain.evaluate_trade_manager(pb, short_pos, 90.0, best_price=90.0)
        self.assertEqual(len(out_s), 1)
        self.assertAlmostEqual(out_s[0]["inputs"]["new_stop"], 99.8)
        self.assertAlmostEqual(brain.fee_covering_break_even("short", 100.0, 0.0010), 99.8)


class DecisionLogTests(unittest.TestCase):
    def test_decision_record_format_and_dedupe(self):
        bot = make_bot("ch", "trend", "4h", brain_cfg=guard_brain(losing_streak=2))
        st = state_with(trades=[
            {"pnl": -1.0, "exit_time": "2027-01-02T09:00:00Z"},
            {"pnl": -0.5, "exit_time": "2027-01-02T10:00:00Z"},
        ])
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            os.makedirs(paths.bot_dir("ch"), exist_ok=True)
            recs = brain.shadow_run(bot, paths, st, [], NOW, equity=100.0)
            self.assertEqual(len(recs), 1)
            path = paths.bot_brain_log("ch")
            lines = [json.loads(line) for line in open(path, encoding="utf-8")]
            self.assertEqual(len(lines), 1)
            r = lines[0]
            for key in ("time", "bot", "mode", "rule", "inputs", "would_do", "reason", "key"):
                self.assertIn(key, r)
            self.assertEqual(r["time"], "2027-01-02T12:00:00Z")
            self.assertEqual(r["bot"], "ch")
            self.assertEqual(r["mode"], "shadow")
            self.assertEqual(r["rule"], "GUARD_LOSING_STREAK")
            self.assertEqual(r["would_do"], "PAUSE_NEW_ENTRIES")
            self.assertEqual(r["inputs"]["losing_streak"], 2)
            self.assertEqual(r["inputs"]["threshold"], 2)
            self.assertIsInstance(r["inputs"], dict)
            # Same input -> same decision, and the log does not grow twice.
            recs2 = brain.shadow_run(bot, paths, st, [], NOW, equity=100.0)
            self.assertEqual(recs2, [])
            self.assertEqual(len(open(path, encoding="utf-8").readlines()), 1)

    def test_would_block_entry_is_logged_with_the_entry_numbers(self):
        bot = make_bot("ch", "trend", "4h", brain_cfg=guard_brain(losing_streak=2))
        st = state_with(trades=[
            {"pnl": -1.0, "exit_time": "2027-01-02T09:00:00Z"},
            {"pnl": -0.5, "exit_time": "2027-01-02T10:00:00Z"},
        ])
        tick_records = [{"kind": "trade", "action": "BUY", "pnl": None, "risk": 1.0,
                         "pair": "BTC/USD", "side": "long", "price": 101.0, "qty": 1.0,
                         "stop": 90.0, "candle_time": "2027-01-02T12:00:00Z"}]
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            recs = brain.shadow_run(bot, paths, st, tick_records, NOW, equity=100.0)
            blocked = [r for r in recs if r["would_do"] == "BLOCK_ENTRY"]
            self.assertEqual(len(blocked), 1)
            self.assertEqual(blocked[0]["inputs"]["entry"]["pair"], "BTC/USD")
            self.assertEqual(blocked[0]["inputs"]["entry"]["side"], "long")

    def test_off_mode_writes_nothing_and_snapshot_shows_last_decisions(self):
        bot = make_bot("ch", "trend", "4h", brain_cfg=dict(guard_brain(losing_streak=2), mode="off"))
        st = state_with(trades=[
            {"pnl": -1.0, "exit_time": "2027-01-02T09:00:00Z"},
            {"pnl": -1.0, "exit_time": "2027-01-02T10:00:00Z"},
        ])
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            self.assertEqual(brain.shadow_run(bot, paths, st, [], NOW, equity=100.0), [])
            self.assertFalse(os.path.exists(paths.bot_brain_log("ch")))
            snap = brain.snapshot(bot, paths)
            self.assertEqual(snap["mode"], "off")
            self.assertEqual(snap["decisions"], [])
        bot["brain"]["mode"] = "shadow"
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            brain.shadow_run(bot, paths, st, [], NOW, equity=100.0)
            snap = brain.snapshot(bot, paths)
            self.assertEqual(snap["mode"], "shadow")
            self.assertTrue(snap["shadow_only"])
            self.assertEqual(len(snap["decisions"]), 1)
            self.assertEqual(snap["decisions"][0]["rule"], "GUARD_LOSING_STREAK")


class ShadowNeverChangesLiveTests(unittest.TestCase):
    def _make_tree(self, root, mode):
        os.makedirs(os.path.join(root, "data", "bots", "challenge-50-to-1000"), exist_ok=True)
        doc = json.loads(open(os.path.join(ROOT, "data", "bots.json"), encoding="utf-8").read())
        # Frozen old challenge bot, matching the archived old state fixture.
        raw_bot = {
            "id": "challenge-50-to-1000", "name": "Challenge 50 to 1000",
            "market": "crypto", "symbol": "BTC/USD", "data_source": "binance",
            "timeframe": "4h", "strategy": "trend", "strategy_id": "trend-breakout",
            "profile": "crypto", "wallet": 50, "leverage": 5, "leverage_max": 5,
            "risk_mode": "pct", "risk_value": 0.02, "maker_entry": False,
            "slippage_mode": "measured", "allow_shorts": True, "scorecard_exempt": True,
            "enabled": True,
            "challenge": {"start_date": "2027-01-02", "end_date": "2027-02-01",
                          "timezone": "Pacific/Auckland", "start_balance": 50,
                          "target": 1000, "days": 30},
            "ma_period": 100, "exit_ma": 100, "breakout": 55, "slope_lb": 5,
            "stop_mode": "atr", "stop_value": 3.0, "atr_period": 14,
            "entry_type": "breakout", "quiet_last": True,
            "brain": {"mode": mode, "guard": guard_brain()["guard"],
                      "trade_manager": {"break_even_after_r": None, "trail_atr": None,
                                        "partial_at_r": None, "take_recorded_target": False}},
        }
        bot = registry.normalise_bot(raw_bot)
        paths = runner.Paths(root)
        registry.save_registry({"version": 1, "bots": [bot]}, paths.registry)
        arc = os.path.join(ROOT, "data", "archive", "challenge-50-to-1000-20270102")
        for name in ("state.json", "log.jsonl"):
            shutil.copy2(os.path.join(arc, name),
                         os.path.join(paths.bot_dir("challenge-50-to-1000"), name))
        # The live leftover position was closed by the owner on 2027-01-02.
        # Build this fixture's own open long so the shadow/off tick comparison
        # still covers an existing position with its old 15m exit rule.
        state_path = paths.bot_state("challenge-50-to-1000")
        with open(state_path, encoding="utf-8") as fh:
            st = json.load(fh)
        if "BTC/USD" not in (st.get("positions") or {}):
            pos, msg = ledger.open_position(
                st, "BTC/USD", 47001.43, "2027-01-02T09:15:47Z", 1798894800, "fixture entry",
                fee_rate=0.001, risk_pct=0.02, stop=46678.15, side="long", leverage=5.0,
                leverage_max=5.0, fee_mode="taker", risk_mode="pct", risk_value=0.02)
            assert pos is not None, msg
            pos["stop_price"] = 46678.152857742854
            pos["exit_rule"] = {"timeframe": "15m", "exit_ma": 10}
            with open(state_path, "w", encoding="utf-8") as fh:
                json.dump(st, fh)
        return paths, bot

    def test_shadow_tick_is_byte_identical_to_off_tick(self):
        class FakeSource:
            name = "binance"
            def __init__(self):
                self.price_now = 47143.46
                self.bars4 = []
                self.bars15 = []
                start = TS - 150 * 14400
                for i in range(150):
                    c = 47000.0 + (i % 20)
                    self.bars4.append({"t": start + i * 14400, "o": c, "h": c + 30, "l": c - 30, "c": c, "v": 1.0})
                start15 = TS - 150 * 900
                for i in range(150):
                    c = 47140.0 + (i % 5)
                    self.bars15.append({"t": start15 + i * 900, "o": c, "h": c + 10, "l": c - 10, "c": c, "v": 1.0})
            def price(self, symbol):
                return self.price_now
            def candles(self, symbol, interval_minutes=240):
                return list(self.bars15 if int(interval_minutes) == 15 else self.bars4)
            def daily(self, market, symbol):
                return list(self.bars4)

        def offline(req, timeout=15):
            raise OSError("offline")

        with tempfile.TemporaryDirectory() as t_shadow, tempfile.TemporaryDirectory() as t_off:
            paths_s, bot_s = self._make_tree(t_shadow, "shadow")
            paths_o, bot_o = self._make_tree(t_off, "off")
            reg_s_before = open(paths_s.registry, "rb").read()
            reg_o_before = open(paths_o.registry, "rb").read()
            runner.tick_bot(bot_s, paths_s, NOW, TS, {"binance": FakeSource()}, news_opener=offline)
            runner.tick_bot(bot_o, paths_o, NOW, TS, {"binance": FakeSource()}, news_opener=offline)
            # The shadow tick changes no bot config/registry file.
            self.assertEqual(open(paths_s.registry, "rb").read(), reg_s_before)
            self.assertEqual(open(paths_o.registry, "rb").read(), reg_o_before)
            # State and log after shadow are byte-identical to the off run.
            self.assertEqual(open(paths_s.bot_state("challenge-50-to-1000"), "rb").read(),
                             open(paths_o.bot_state("challenge-50-to-1000"), "rb").read())
            self.assertEqual(open(paths_s.bot_log("challenge-50-to-1000"), "rb").read(),
                             open(paths_o.bot_log("challenge-50-to-1000"), "rb").read())
            # The open position keeps its old 15m exit rule.
            state = json.loads(open(paths_s.bot_state("challenge-50-to-1000"), encoding="utf-8").read())
            pos = state["positions"]["BTC/USD"]
            self.assertEqual(pos["exit_rule"]["timeframe"], "15m")
            self.assertEqual(pos["exit_rule"]["exit_ma"], 10)
            self.assertAlmostEqual(pos["stop_price"], 46678.152857742854)
            # The shadow run wrote only its separate decision log.
            self.assertTrue(os.path.exists(paths_s.bot_brain_log("challenge-50-to-1000")))
            self.assertFalse(os.path.exists(paths_o.bot_brain_log("challenge-50-to-1000")))

    def test_shadow_run_never_mutates_state_or_bot_objects(self):
        bot = self._make_tree(tempfile.mkdtemp(), "shadow")[1]
        state = json.loads(open(os.path.join(ROOT, "data", "archive", "challenge-50-to-1000-20270102",
                                             "state.json"), encoding="utf-8").read())
        before_state = copy.deepcopy(state)
        before_bot = copy.deepcopy(bot)
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            brain.shadow_run(bot, paths, state, [], NOW)
        self.assertEqual(state, before_state)
        self.assertEqual(bot, before_bot)

    def test_dashboard_snapshot_and_ui_have_brain_readout(self):
        paths = runner.Paths(tempfile.mkdtemp())
        bot = self._make_tree(paths.root, "shadow")[1]
        snap = runner.bot_snapshot(bot, paths, NOW)
        self.assertEqual(snap["brain"]["mode"], "shadow")
        self.assertIn("guard", snap["brain"])
        self.assertIn("decisions", snap["brain"])
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        for token in ("bot-brain-card", "bot-brain-body", "bot-brain-mode", "renderBrain(b)",
                      "b.brain", "brain-decisions"):
            self.assertIn(token, js if token != "bot-brain-card" and token != "bot-brain-body" and token != "bot-brain-mode" else html + js)


class BacktestParityTests(unittest.TestCase):
    def test_backtest_replay_and_shadow_use_the_same_break_even_code(self):
        pb = make_bot("pb1", "pinbar", "1d", brain_cfg={
            "mode": "shadow", "guard": guard_brain()["guard"],
            "trade_manager": {"break_even_after_r": 1.0, "trail_atr": None,
                              "partial_at_r": None, "take_recorded_target": False}})
        pos = {"pair": "BTC/USD", "side": "long", "entry_price": 100.0,
               "stop_price": 90.0, "qty": 1.0}
        bars = [
            {"o": 100.0, "h": 111.0, "l": 99.0, "c": 108.0},
            {"o": 108.0, "h": 109.0, "l": 89.0, "c": 90.0},
        ]
        managed = brain.simulate_managed_position(pb, pos, bars, fee_rate=0.0010)
        self.assertEqual(len(managed["actions"]), 1)
        act = managed["actions"][0]
        self.assertEqual(act["rule"], "TM_BREAK_EVEN_1R")
        self.assertAlmostEqual(act["new_stop"], 100.2)
        self.assertEqual(managed["exit"]["reason"], "moved_stop")
        self.assertAlmostEqual(managed["exit"]["price"], 100.2)
        # The live shadow decision on the same inputs returns the same numbers.
        live = brain.evaluate_trade_manager(pb, pos, 108.0, best_price=111.0, fee_rate=0.0010)
        self.assertEqual([d["rule"] for d in live], ["TM_BREAK_EVEN_1R"])
        self.assertEqual(live[0]["inputs"]["new_stop"], act["new_stop"])
        self.assertEqual(live[0]["inputs"]["break_even_price"], act["inputs"]["break_even_price"])
        # Baseline with all managed exits off keeps the original stop and takes the loss.
        base_bot = copy.deepcopy(pb)
        base_bot["brain"]["trade_manager"] = dict(brain.DEFAULT_TRADE_MANAGER)
        base = brain.simulate_managed_position(base_bot, pos, bars, fee_rate=0.0010)
        self.assertEqual(base["actions"], [])
        self.assertEqual(base["exit"]["reason"], "stop")
        self.assertAlmostEqual(base["exit"]["price"], 90.0)
        # Round-trip fee parity: managed exit at fee-covering price is ~flat after both 0.10% fees.
        fees = 0.0010 * 100.0 + 0.0010 * 100.2
        pnl = (100.2 - 100.0) - fees
        # The study's fee-cover price is entry x (1 + 2 x fee): 0.20% for 0.10% taker.
        # It covers both fills to within the tiny fee on the higher exit price.
        self.assertLess(abs(pnl), 0.001)


if __name__ == "__main__":
    unittest.main()
