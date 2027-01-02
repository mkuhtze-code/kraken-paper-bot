"""Volume-backed daily breakout: rule, live runner daily path, bots and parity."""

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bt_engine  # noqa: E402
import profiles  # noqa: E402
import registry  # noqa: E402
import rules  # noqa: E402
import runner  # noqa: E402
import strategies  # noqa: E402
from tests.test_runner import NOW, T0  # noqa: E402

STEP_D = 86400
START_DAY = dt.date(2026, 1, 1)


def daily_bars(rows):
    out = []
    for i, row in enumerate(rows):
        close = row[0]
        vol = row[1] if len(row) > 1 else 100.0
        open_ = row[2] if len(row) > 2 else close
        high = row[3] if len(row) > 3 else max(open_, close) + 1.0
        low = row[4] if len(row) > 4 else min(open_, close) - 1.0
        t = int(dt.datetime.combine(START_DAY + dt.timedelta(days=i), dt.time(0, 0),
                                    tzinfo=dt.timezone.utc).timestamp())
        out.append({"t": t, "o": open_, "h": high, "l": low, "c": close, "v": vol})
    return out


def base_rows(n=60):
    return [(100.0, 100.0, 100.0, 101.0, 99.0) for _ in range(n)]


def tight_rows(n=60):
    # Tight 20-day range near the prior high: the 20-day average stays above
    # the ATR stop, so a close below it can queue a next-open exit.
    return [(110.0, 100.0, 110.0, 111.0, 109.0) for _ in range(n)]


class FakeBinance:
    def __init__(self, bars_by):
        self.bars_by = bars_by
        self.calls = 0

    def daily(self, market, symbol):
        self.calls += 1
        return list(self.bars_by[symbol])


class VolumeBotsRegistryTests(unittest.TestCase):
    def test_two_new_bots_run_only_the_passing_setting(self):
        # Self-contained fixture bots: the volume bots are no longer in the live registry.
        raw = []
        for bid, sym in (("volume-breakout-btc", "BTC/USD"), ("volume-breakout-eth", "ETH/USD")):
            raw.append({"id": bid, "name": bid, "market": "crypto", "symbol": sym,
                        "data_source": "binance", "timeframe": "1d", "enabled": True,
                        "wallet": 10000, "profile": "crypto-volume-breakout", "strategy": "crypto-volume-breakout",
                        "leverage": 1, "leverage_max": 1, "slippage_mode": "measured",
                        "breakout": 55, "volume_lookback": 20, "volume_factor": 1.5,
                        "exit_ma": 20, "stop_atr": 1.5, "atr_period": 14})
        by = {b["id"]: b for b in (registry.normalise_bot(x, i) for i, x in enumerate(raw))}
        for bid, sym in (("volume-breakout-btc", "BTC/USD"), ("volume-breakout-eth", "ETH/USD")):
            b = by[bid]
            self.assertEqual(b["symbols"], [sym])
            self.assertEqual(b["market"], "crypto")
            self.assertEqual(b["timeframe"], "1d")
            self.assertEqual(b["data_source"], "binance")
            self.assertEqual(b["strategy"], "volume-breakout")
            self.assertEqual(b["strategy_id"], "crypto-volume-breakout")
            self.assertEqual(b["profile"], "crypto-volume-breakout")
            self.assertEqual(b["wallet"], 10000.0)
            self.assertEqual(b["leverage"], 1)
            self.assertEqual(b["leverage_max"], 1)
            self.assertEqual(b["slippage_mode"], "measured")
            self.assertEqual(b["enabled"], True)
            self.assertEqual(b["rule_settings"], {
                "breakout": 55, "exit_ma": 20, "atr_period": 14, "stop_atr": 1.5,
                "volume_lookback": 20, "volume_factor": 1.5})
            p = profiles.get_profile(b["profile"], b["market"], b["timeframe"],
                                     overrides=runner._auto_tune_overrides(b))
            self.assertEqual(p["strategy"], "volume-breakout")
            self.assertEqual((p["breakout"], p["volume_lookback"], p["volume_factor"],
                              p["exit_ma"], p["stop_mode"], p["stop_value"], p["atr_period"],
                              p["risk_pct"]), (55, 20, 1.5, 20, "atr", 1.5, 14, 0.01))
            self.assertTrue(p["daily_only"])
        self.assertTrue(strategies.is_bot_available("crypto-volume-breakout"))

    def test_profile_rejects_non_daily(self):
        with self.assertRaises(profiles.ProfileError):
            profiles.get_profile("crypto-volume-breakout", "crypto", "4h")


class VolumeRuleTests(unittest.TestCase):
    def setUp(self):
        self.p = profiles.get_profile("crypto-volume-breakout", "crypto", "1d")

    def test_entry_needs_breakout_and_volume(self):
        rows = base_rows() + [(110.0, 200.0, 100.0, 110.0, 99.0)]
        chk = rules.evaluate_volume_entry(daily_bars(rows), self.p)
        self.assertTrue(chk["ok"])
        self.assertTrue(chk["breakout_ok"])
        self.assertTrue(chk["volume_ok"])
        self.assertIn("Volume breakout", chk["reason"])
        # No volume boost: breakout alone is not enough.
        rows2 = base_rows() + [(110.0, 100.0, 100.0, 110.0, 99.0)]
        chk2 = rules.evaluate_volume_entry(daily_bars(rows2), self.p)
        self.assertFalse(chk2["ok"])
        self.assertTrue(chk2["breakout_ok"])
        self.assertFalse(chk2["volume_ok"])
        self.assertIn("not above 1.5 x the 20-bar average", chk2["reason"])
        # Volume boost with no breakout is not enough either.
        rows3 = base_rows() + [(100.0, 200.0, 100.0, 100.5, 99.0)]
        chk3 = rules.evaluate_volume_entry(daily_bars(rows3), self.p)
        self.assertFalse(chk3["ok"])
        self.assertIn("No entry:", chk3["reason"])

    def test_exit_on_close_below_20_day_average(self):
        bars = daily_bars(base_rows() + [(95.0, 100.0, 96.0, 96.0, 94.0)])
        ex = rules.evaluate_volume_exit(bars, self.p)
        self.assertTrue(ex["broken"])
        self.assertIn("below the 20-bar average", ex["reason"])

    def test_no_lookahead_future_volume_does_not_change_signal(self):
        bars = daily_bars(base_rows() + [(110.0, 200.0, 100.0, 110.0, 99.0)])
        before = rules.evaluate_volume_entry(bars, self.p)
        future = [dict(b) for b in bars]
        future.append({"t": bars[-1]["t"] + STEP_D, "o": 110, "h": 200, "l": 110, "c": 190, "v": 1e12})
        after = rules.evaluate_volume_entry(future[:-1], self.p)
        self.assertEqual(before["ok"], after["ok"])
        self.assertEqual(before["atr"], after["atr"])
        self.assertEqual(before["reason"], after["reason"])


class VolumeEngineTests(unittest.TestCase):
    def setUp(self):
        # 60 quiet days, breakout+volume day, next-open fill, then a close
        # below the 20-day average that exits at the following open.
        rows = tight_rows()
        rows.append((112.0, 200.0, 110.0, 112.0, 109.9))                      # signal day
        rows.append((113.0, 120.0, 112.5, 114.0, 111.8))                      # entry open
        rows.append((111.0, 100.0, 113.0, 113.0, 110.8))
        rows.append((110.0, 100.0, 112.0, 112.0, 109.6))                      # exit signal
        rows.append((110.5, 100.0, 110.5, 111.0, 110.0))                      # exit open
        self.bars = daily_bars(rows)
        self.params = {"strategy": "volume-breakout", "breakout": 55, "volume_lookback": 20,
                       "volume_factor": 1.5, "exit_ma": 20, "stop_mode": "atr", "stop_atr": 1.5,
                       "atr_period": 14, "risk_pct": 0.01, "fee": 0.001, "slippage": 0.00003,
                       "starting_balance": 10000.0, "allow_shorts": False}

    def test_fills_entry_next_open_exits_next_open_and_uses_binance_fee(self):
        start = self.bars[58]["t"]
        res = bt_engine.simulate([{"key": "BTCUSD", "label": "BTC", "bars": self.bars}],
                                 self.params, start, self.bars[-1]["t"])
        self.assertEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        self.assertEqual(t["entry_i"], 61)       # bar after the signal day at index 60
        self.assertAlmostEqual(t["entry_price"], 112.5 * 1.00003, places=6)
        self.assertEqual(t["exit_i"], 64)
        self.assertEqual(t["exit_kind"], "volume_exit")
        self.assertAlmostEqual(t["exit_price"], 110.5 * (1 - 0.00003), places=6)
        self.assertLess(t["stop"], t["entry_price"])
        self.assertEqual(t["side"], "long")

    def test_js_engine_matches_python_for_volume_breakout(self):
        if not shutil.which("node"):
            self.skipTest("node not installed")
        start = self.bars[58]["t"]
        py = bt_engine.simulate([{"key": "BTCUSD", "label": "BTC", "bars": self.bars}],
                                self.params, start, self.bars[-1]["t"])
        js_code = (
            "const BT=require('./docs/backtest-engine.js');"
            "const req=JSON.parse(require('fs').readFileSync(0,'utf8'));"
            "const r=BT.simulate([{key:'BTCUSD',label:'BTC',bars:req.bars}],req.params,req.start,req.end);"
            "process.stdout.write(JSON.stringify(r.trades.map(t=>({entry_t:t.entry_t,exit_t:t.exit_t,"
            "entry_price:t.entry_price,exit_price:t.exit_price,exit_kind:t.exit_kind,pnl:t.pnl}))));"
        )
        payload = json.dumps({"bars": self.bars, "params": self.params, "start": start,
                              "end": self.bars[-1]["t"]})
        proc = subprocess.run(["node", "-e", js_code], input=payload, capture_output=True,
                              text=True, cwd=ROOT, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js = json.loads(proc.stdout)
        self.assertEqual(len(js), len(py["trades"]))
        for j, p in zip(js, py["trades"]):
            self.assertEqual(j["entry_t"], p["entry_t"])
            self.assertEqual(j["exit_t"], p["exit_t"])
            self.assertEqual(j["exit_kind"], p["exit_kind"])
            self.assertAlmostEqual(j["entry_price"], p["entry_price"], places=6)
            self.assertAlmostEqual(j["exit_price"], p["exit_price"], places=6)
            self.assertAlmostEqual(j["pnl"], p["pnl"], places=6)


class VolumeRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-vol-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.paths = runner.Paths(self.tmp)
        os.makedirs(os.path.join(self.tmp, "data"), exist_ok=True)
        bot = {"id": "volume-breakout-btc", "name": "Volume Breakout BTC", "market": "crypto",
               "symbol": "BTC/USD", "data_source": "binance", "timeframe": "1d",
               "profile": "crypto-volume-breakout", "strategy_id": "crypto-volume-breakout",
               "wallet": 10000, "enabled": True, "leverage": 1, "leverage_max": 1,
               "slippage_mode": "measured"}
        registry.save_registry({"version": 1, "bots": [registry.normalise_bot(bot)]}, self.paths.registry)

    def run_day(self, bars):
        src = FakeBinance({"BTC/USD": bars})
        return runner.run_once(sources={"binance": src}, paths=self.paths, now=NOW,
                               news_opener=lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))

    def state(self):
        with open(self.paths.bot_state("volume-breakout-btc"), encoding="utf-8") as fh:
            return json.load(fh)

    def test_daily_path_logs_reason_never_trades_same_candle_twice_and_fills_next_open(self):
        rows = tight_rows() + [(112.0, 200.0, 110.0, 112.0, 109.9)]
        bars = daily_bars(rows)
        recs = self.run_day(bars)
        st = self.state()
        self.assertEqual(st["positions"], {})
        self.assertIn("BTC/USD", st["pending_entry"])
        sig_recs = [r for r in recs if r["action"] in ("SIGNAL", "NEXT_OPEN", "NEW_DAY", "SKIP")]
        self.assertTrue(any(r["action"] == "NEW_DAY" for r in recs))
        self.assertTrue(any("Volume breakout" in r["reason"] for r in recs))
        self.assertTrue(any(r["action"] == "NEXT_OPEN" for r in recs))
        self.assertTrue(any("volume" in r["reason"].lower() and "daily close" in r["reason"].lower()
                            for r in recs))
        self.assertEqual(st["last_processed_candle"]["BTC/USD"], bars[-1]["t"])

        # Rerun on the same closed daily candle: skip and no trade, no second entry.
        recs2 = self.run_day(bars)
        st2 = self.state()
        self.assertEqual(st2["positions"], {})
        self.assertEqual(len(st2.get("trades", [])), 0)
        self.assertTrue(any(r["action"] == "SKIP" and "does not trade the same candle twice" in r["reason"]
                            for r in recs2))
        self.assertFalse(any(r["action"] in ("BUY", "SELL") for r in recs2))
        self.assertIn("BTC/USD", st2["pending_entry"])

        # Next daily candle opens: entry fills at its open with Binance 0.10% fee and measured slippage.
        rows_next = rows + [(113.0, 120.0, 112.5, 114.0, 111.8)]
        recs3 = self.run_day(daily_bars(rows_next))
        st3 = self.state()
        self.assertIn("BTC/USD", st3["positions"])
        pos = st3["positions"]["BTC/USD"]
        slip = 0.00003
        self.assertAlmostEqual(pos["entry_price"], 112.5 * (1 + slip), places=6)
        self.assertAlmostEqual(pos["entry_fee"], pos["qty"] * pos["entry_price"] * 0.001, places=4)
        self.assertEqual(pos["leverage"], 1.0)
        self.assertLessEqual(pos["qty"] * pos["entry_price"], 10000.0 + 1e-6)
        self.assertLess(pos["risk_amount"], 100.01)
        self.assertGreater(pos["risk_amount"], 90.0)
        self.assertTrue(any(r["action"] == "BUY" and "next daily candle open" in r["reason"] for r in recs3))

        # Rerun same entry candle: still one position, no duplicate fill.
        self.run_day(daily_bars(rows_next))
        st4 = self.state()
        self.assertEqual(list(st4["positions"]), ["BTC/USD"])
        self.assertEqual(st4["positions"]["BTC/USD"]["qty"], pos["qty"])

        # Exit signal day: closes below 20-day average, queues next-open exit.
        rows_exit = rows_next + [(111.0, 100.0, 113.0, 113.0, 110.8),
                                 (110.0, 100.0, 112.0, 112.0, 109.6)]
        recs5 = self.run_day(daily_bars(rows_exit))
        st5 = self.state()
        self.assertIn("BTC/USD", st5["positions"])
        self.assertIn("BTC/USD", st5["pending_exit"])
        self.assertTrue(any(r["action"] == "NEXT_OPEN" and "VOLUME EXIT signal" in r["reason"] for r in recs5))

        # Next open executes sale with fee and slippage.
        rows_done = rows_exit + [(110.5, 100.0, 110.5, 111.0, 110.0)]
        recs6 = self.run_day(daily_bars(rows_done))
        st6 = self.state()
        self.assertEqual(st6["positions"], {})
        self.assertTrue(any(r["action"] == "SELL" and r.get("exit_kind") == "volume_exit" for r in recs6))
        closed = [t for t in st6["trades"] if t["pair"] == "BTC/USD"][-1]
        self.assertAlmostEqual(closed["exit_price"], 110.5 * (1 - slip), places=6)
        self.assertEqual(closed["exit_kind"], "volume_exit")

    def test_dashboard_card_has_readable_volume_fields(self):
        bars = daily_bars(tight_rows() + [(112.0, 200.0, 110.0, 112.0, 109.9)])
        self.run_day(bars)
        with open(self.paths.dashboard, encoding="utf-8") as fh:
            dash = json.load(fh)
        card = [b for b in dash["bots"] if b["id"] == "volume-breakout-btc"][0]
        self.assertEqual(card["strategy_id"], "crypto-volume-breakout")
        self.assertEqual(card["strategy"], "volume-breakout")
        m = [x for x in card["market_checks"] if x["pair"] == "BTC/USD"][0]
        self.assertTrue(m["volume_ok"])
        self.assertTrue(m["breakout_ok"])
        self.assertIn("volume_avg", m)
        self.assertIn("prior_high", m)
        self.assertEqual(card["settings"]["volume_factor"], 1.5)
        self.assertEqual(card["settings"]["breakout"], 55)
        self.assertEqual(card["settings"]["exit_ma"], 20)

    def test_insufficient_history_logs_plain_reason(self):
        recs = self.run_day(daily_bars(base_rows(10)))
        self.assertTrue(any("Not enough history" in r["reason"] for r in recs))
        self.assertEqual(self.state()["positions"], {})


if __name__ == "__main__":
    unittest.main()
