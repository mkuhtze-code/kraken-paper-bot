"""Tests for the opt-in trend short rule (allow_shorts)."""
import datetime as dt
import json
import os
import stat
import subprocess
import tempfile
import unittest

import bt_engine
import ledger
import registry
import rules
import runner
from tests.test_challenge import FakeBinance, challenge_bot

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def bars_from(closes, start_ts, step=900):
    out = []
    t = start_ts
    for c in closes:
        out.append({"t": t, "o": c + 0.5, "h": c + 1.0, "l": c - 1.0, "c": c, "v": 1.0})
        t += step
    return out


def short_bot():
    """A simple short-capable trend bot on one symbol, 15m bars."""
    return registry.normalise_bot({
        "id": "short-test", "name": "Short test", "market": "crypto", "symbol": "BTC/USD",
        "data_source": "binance", "timeframe": "15m", "strategy": "trend",
        "profile": "crypto", "wallet": 50, "leverage": 5, "leverage_max": 5,
        "risk_mode": "pct", "risk_value": 0.02, "slippage_mode": "measured",
        "allow_shorts": True, "ma_period": 10, "exit_ma": 10, "breakout": 3,
        "slope_lb": 2, "stop_mode": "atr", "stop_value": 2.0, "atr_period": 14,
    }, 0)


class AllowShortsConfigTests(unittest.TestCase):
    def test_default_is_false_and_current_live_bots_enabled(self):
        doc = json.load(open(os.path.join(ROOT, "data", "bots.json"), encoding="utf-8"))
        bots = doc["bots"] if isinstance(doc, dict) else doc
        by_id = {b["id"]: b for b in bots}
        # Current live bots: challenge and pinbar both allow shorting (paper only).
        self.assertIs(by_id["challenge-50-to-1000"].get("allow_shorts"), True)
        self.assertIs(by_id["pinbar-level-1d"].get("allow_shorts"), True)
        for bid, b in by_id.items():
            if bid not in ("challenge-50-to-1000", "pinbar-level-1d"):
                self.assertFalse(b.get("allow_shorts"), bid)
        self.assertIs(by_id["challenge-50-to-1000"].get("scorecard_exempt"), True)
        self.assertNotIn("crypto-day-median", by_id)

    def test_registry_round_trip_default_and_validation(self):
        base = {"id": "t1", "name": "T", "market": "crypto", "symbol": "BTC/USD",
                "data_source": "binance", "timeframe": "15m", "strategy": "trend",
                "wallet": 100}
        self.assertFalse(registry.normalise_bot(dict(base), 0).get("allow_shorts"))
        self.assertTrue(registry.normalise_bot(dict(base, allow_shorts=True), 0).get("allow_shorts"))
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot(dict(base, allow_shorts="yes"), 0)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bots.json")
            saved = registry.normalise_bot(dict(base, allow_shorts=True), 0)
            registry.save_registry({"version": 1, "bots": [saved]}, path)
            loaded = registry.load_registry(path)
            bots = loaded["bots"] if isinstance(loaded, dict) else loaded
            self.assertTrue(bots[0]["allow_shorts"])


class ShortRuleTests(unittest.TestCase):
    def profile(self):
        return {"ma_period": 10, "exit_ma": 10, "breakout": 3, "slope_lb": 2,
                "stop_mode": "atr", "stop_value": 2.0, "atr_period": 14, "risk_pct": 0.04}

    def test_short_entry_and_exit_mirror_long(self):
        p = self.profile()
        ts = 1700000000
        down = bars_from([100 - i * 2 for i in range(25)], ts)
        chk = rules.evaluate_short_entry(down, p)
        self.assertTrue(chk["ok"], chk)
        self.assertTrue(chk["below_ma"] and chk["fresh_low"] and chk["ma_falling"])
        self.assertIn("SHORT signal", chk["reason"])
        self.assertTrue(rules.evaluate_entry(down, p)["reason"].startswith("No entry: "))
        up = bars_from([100 + i * 2 for i in range(25)], ts)
        chk_up = rules.evaluate_short_entry(up, p)
        self.assertFalse(chk_up["ok"])
        self.assertTrue(chk_up["reason"].startswith("No short: "))
        # exit: short exits on close above exit average
        self.assertTrue(rules.evaluate_exit(up, p, side="short")["broken"])
        self.assertFalse(rules.evaluate_exit(up, p, side="long")["broken"])

    def test_stop_above_entry_for_short(self):
        p = self.profile()
        stop = rules.stop_for(p, 100.0, 2.0, side="short")
        self.assertAlmostEqual(stop, 104.0)
        self.assertEqual(rules.stop_for(p, 100.0, 0.0, side="short"), None)


class ShortLedgerTests(unittest.TestCase):
    def test_borrow_cost_accrues_daily_on_short_notional(self):
        state = {"wallet": 1000.0, "cash": 1000.0, "positions": {}, "peak_equity": 1000.0,
                 "max_drawdown_pct": 0.0, "trades": [], "equity_curve": [], "fees_paid": 0.0,
                 "funding_paid": 0.0, "entry_keys": [], "realized_pnl": 0.0}
        pos, msg = ledger.open_position(
            state, "BTC/USD", 100.0, "2027-01-01T00:00:00Z", 1798761600, "short test",
            fee_rate=0.0, risk_pct=0.04, stop=104.0, side="short", leverage=1,
            fee_mode="taker", ts=1798761600, risk_mode="pct", risk_value=0.04,
            leverage_max=1, exit_fee_rate=0.0, exit_slippage=0.0, short_borrow=True)
        self.assertIsNotNone(pos, msg)
        self.assertEqual(pos["side"], "short")
        self.assertEqual(pos["borrow_rate_daily"], 0.0003)
        notional = pos["notional"]
        # one day later at same price, borrow = 0.03% of short notional
        t2 = 1798848000
        ledger.mark(state, "2027-01-02T00:00:00Z", t2, {"BTC/USD": 100.0})
        self.assertAlmostEqual(pos["borrow_paid"], notional * 0.0003, places=9)
        trade, msg = ledger.close_position(state, "BTC/USD", 100.0, "2027-01-02T00:00:00Z", "test", "done", fee_rate=0.0)
        self.assertIsNotNone(trade, msg)
        self.assertEqual(trade["side"], "short")
        self.assertAlmostEqual(trade["borrow"], notional * 0.0003, places=9)
        self.assertAlmostEqual(trade["pnl"], -notional * 0.0003, places=9)

    def test_daytrade_style_short_keeps_no_borrow_when_not_opted_in(self):
        state = ledger.new_state("2027-01-01T00:00:00Z", 10000)
        pos, msg = ledger.open_position(
            state, "BTC/USD", 100.0, "2027-01-01T00:00:00Z", 1798761600, "day short",
            stop=104.0, side="short", leverage=2)
        self.assertIsNotNone(pos, msg)
        self.assertEqual(pos["borrow_rate_daily"], 0.0)
        ledger.mark(state, "2027-01-02T00:00:00Z", 1798848000, {"BTC/USD": 100.0})
        self.assertEqual(pos["borrow_paid"], 0.0)


class ShortRunnerTests(unittest.TestCase):
    def _paths(self, tmp, bot):
        p = runner.Paths(tmp)
        os.makedirs(os.path.dirname(p.registry), exist_ok=True)
        registry.save_registry({"version": 1, "bots": [bot]}, p.registry)
        return p

    def test_runner_opens_short_logs_and_snapshot(self):
        bot = short_bot()
        now = dt.datetime(2027, 1, 2, 1, 0, tzinfo=dt.timezone.utc)
        ts = int(now.timestamp())
        f = FakeBinance()
        f.price_now = 80.0
        f.bars = bars_from([300 - i for i in range(129)] + [150], ts - 900 * 130)
        with tempfile.TemporaryDirectory() as tmp:
            p = self._paths(tmp, bot)
            recs = runner.tick_bot(bot, p, now, ts, {"binance": f})
            self.assertFalse(any(r.get("action") == "SHORT" for r in recs))
            # Next closed 15m candle opens: the short pending order fills at its open.
            nxt = {"t": ts, "o": 145.5, "h": 146.0, "l": 144.5, "c": 145.0, "v": 1.0}
            f.bars = f.bars + [nxt]
            f.price_now = 145.0
            recs = recs + runner.tick_bot(bot, p, now + dt.timedelta(minutes=15), ts + 900,
                                          {"binance": f})
            opens = [r for r in recs if r.get("action") == "SHORT"]
            self.assertEqual(len(opens), 1, [r.get("action") for r in recs])
            self.assertIn("SELL SHORT", opens[0]["reason"])
            self.assertIn("paper assumption", opens[0]["reason"])
            self.assertIn("above entry", opens[0]["reason"])
            snap = runner.bot_snapshot(bot, p, now)
            self.assertTrue(snap["short_allowed"])
            self.assertTrue(snap["allow_shorts"])
            self.assertAlmostEqual(snap["short_borrow_rate_daily_pct"], 0.03)
            self.assertIn("paper assumption", snap["short_borrow_note"].lower())
            self.assertEqual(snap["open_positions"][0]["side"], "short")
            self.assertAlmostEqual(snap["open_positions"][0]["borrow_rate_daily_pct"], 0.03)
            self.assertIn("above entry", snap["open_positions"][0]["stop_desc"])

    def test_runner_waiting_line_explains_both_sides(self):
        bot = short_bot()
        now = dt.datetime(2027, 1, 2, 1, 0, tzinfo=dt.timezone.utc)
        ts = int(now.timestamp())
        f = FakeBinance()
        f.price_now = 100.0
        f.bars = bars_from([100.0] * 130, ts - 900 * 130)
        with tempfile.TemporaryDirectory() as tmp:
            p = self._paths(tmp, bot)
            recs = runner.tick_bot(bot, p, now, ts, {"binance": f})
            sig = [r for r in recs if r.get("action") == "SIGNAL"]
            self.assertEqual(len(sig), 1)
            self.assertIn("No entry:", sig[0]["reason"])
            self.assertIn("No short:", sig[0]["reason"])
            self.assertFalse(any(r.get("action") in ("BUY", "SHORT") for r in recs))

    def test_long_only_bot_does_not_short(self):
        bot = short_bot()
        bot["id"] = "long-only-test"
        bot["allow_shorts"] = False
        now = dt.datetime(2027, 1, 2, 1, 0, tzinfo=dt.timezone.utc)
        ts = int(now.timestamp())
        f = FakeBinance()
        f.price_now = 80.0
        f.bars = bars_from([300 - i for i in range(129)] + [150], ts - 900 * 130)
        with tempfile.TemporaryDirectory() as tmp:
            p = self._paths(tmp, bot)
            recs = runner.tick_bot(bot, p, now, ts, {"binance": f})
            self.assertFalse(any(r.get("action") == "SHORT" for r in recs))
            sig = [r for r in recs if r.get("action") == "SIGNAL"][0]
            self.assertIn("No entry:", sig[0] if isinstance(sig, list) else sig["reason"])
            self.assertNotIn("No short:", sig["reason"])


class ShortBacktestParityTests(unittest.TestCase):
    def _series(self):
        import random
        t0, step = 1700000000, 14400
        rnd = random.Random(4)
        p = 200.0
        t = t0
        bars = []
        for i in range(400):
            o = p
            drift = -0.006 if (i // 60) % 2 == 0 else 0.004
            c = max(1.0, o * (1 + drift + rnd.uniform(-0.02, 0.02)))
            h = max(o, c) * (1 + rnd.uniform(0, 0.01))
            l = min(o, c) * (1 - rnd.uniform(0, 0.01))
            bars.append({"t": t, "o": o, "h": h, "l": l, "c": c})
            p = c
            t += step
        return bars, t0 + 60 * step, bars[-1]["t"]

    def test_python_and_js_short_parity_and_borrow(self):
        if not shutil_which("node"):
            self.skipTest("node not installed")
        bars, start, end = self._series()
        params = dict(bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=20, breakout=10, slope_lb=3,
                      stop_mode="atr", stop_value=2.0, atr_period=5, allow_shorts=True,
                      fee=0.001, slippage=0.0003, starting_balance=10000.0)
        py = bt_engine.simulate([{"key": "X", "label": "X", "bars": bars}], params, start, end)
        shorts = [t for t in py["trades"] if t.get("side") == "short"]
        self.assertTrue(shorts, "expected at least one short trade")
        self.assertGreater(py["stats"]["borrow_paid"], 0)
        for t in shorts:
            self.assertGreater(t["borrow"], 0)
        js_code = ("const BT=require('./docs/backtest-engine.js');"
                   "const req=JSON.parse(require('fs').readFileSync(0,'utf8'));"
                   "const r=BT.simulate([{key:'X',label:'X',bars:req.bars}],req.params,req.start,req.end);"
                   "process.stdout.write(JSON.stringify(r));")
        out = subprocess.run(["node", "-e", js_code], input=json.dumps(
            {"bars": bars, "params": params, "start": start, "end": end}),
            capture_output=True, text=True, cwd=ROOT, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        js = json.loads(out.stdout)
        for k in ("trades", "total_return_pct", "fees_paid", "borrow_paid", "max_drawdown_pct"):
            pv, jv = py["stats"][k], js["stats"][k]
            if isinstance(pv, (int, float)):
                self.assertAlmostEqual(pv, jv, places=6, msg=k)
            else:
                self.assertEqual(pv, jv, k)
        for a, b in zip(py["trades"], js["trades"]):
            self.assertEqual(a.get("side"), b.get("side"))
            self.assertAlmostEqual(a["pnl"], b["pnl"], places=6)

    def test_shorts_off_matches_long_only(self):
        bars, start, end = self._series()
        base = dict(bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=20, breakout=10, slope_lb=3,
                    stop_mode="atr", stop_value=2.0, atr_period=5, fee=0.001, slippage=0.0003,
                    starting_balance=10000.0)
        off = bt_engine.simulate([{"key": "X", "label": "X", "bars": bars}], base, start, end)
        self.assertEqual(off["stats"]["borrow_paid"], 0.0)
        self.assertTrue(all(t.get("side") == "long" for t in off["trades"]))
        base_on = dict(base, allow_shorts=True)
        on = bt_engine.simulate([{"key": "X", "label": "X", "bars": bars}], base_on, start, end)
        self.assertGreater(on["stats"]["borrow_paid"], 0)


def shutil_which(name):
    import shutil
    return shutil.which(name)


if __name__ == "__main__":
    unittest.main()
