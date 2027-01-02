"""Tests for the backtest page: one engine for the page, the tool and the live rules.

Checks:
  * bt_engine (Python) gives the same trades as tools/research.Portfolio
    (the backtest tool) on the same candles and settings
  * the browser engine (docs/backtest-engine.js, run under node) gives the
    same numbers as bt_engine
  * entry, exit and stop come from rules.py / strategy.py (no second rule set)
  * the page candle files carry the same prices as the CSVs (rounded) and the
    default settings equal what the live bots run
"""

import base64
import io
import json
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import backtest  # noqa: E402
import bt_engine  # noqa: E402
import build_backtest_page as builder  # noqa: E402
import config  # noqa: E402
import fees  # noqa: E402
import profiles  # noqa: E402
import registry  # noqa: E402
import research  # noqa: E402
import rules  # noqa: E402
import strategy  # noqa: E402

T0 = 1_700_000_000
STEP_4H = 4 * 3600
NODE = shutil.which("node")


def random_walk(seed, n, start_price, step=STEP_4H, t0=T0, gap_at=None):
    """Deterministic candles with up-trends, drops and one off-grid bar."""
    rnd = random.Random(seed)
    bars, price, t = [], start_price, t0
    for i in range(n):
        o = price
        drift = 0.004 if (i // 90) % 3 != 2 else -0.006
        c = max(0.01, o * (1.0 + drift + rnd.uniform(-0.025, 0.028)))
        h = max(o, c) * (1.0 + rnd.uniform(0.0, 0.012))
        l = min(o, c) * (1.0 - rnd.uniform(0.0, 0.012))
        bars.append({"t": t, "o": o, "h": h, "l": l, "c": c})
        price = c
        t += step
        if gap_at is not None and i == gap_at:
            t += step // 2  # one missing bar
    return bars


def curve_prev_t(curve, t):
    """Timestamp of the curve point just before t (the signal bar close)."""
    if isinstance(curve, dict):
        earlier = [stamp for stamp in curve if stamp < t]
        return max(earlier) if earlier else t
    prev = None
    for stamp, _eq in curve:
        if stamp >= t:
            break
        prev = stamp
    return prev if prev is not None else t


def pack_ints(values):
    return base64.b64encode(struct.pack("<" + "I" * len(values), *values)).decode("ascii")


def page_doc(key, label, bars, dec=2, step=STEP_4H):
    scale = 10 ** dec
    t0 = bars[0]["t"]
    overrides = []
    for i, b in enumerate(bars):
        if b["t"] != t0 + i * step:
            overrides += [i, b["t"]]
    doc = {"format": "btpage-1", "key": key, "label": label, "step": step, "n": len(bars), "dec": dec,
           "t_mode": "grid", "t0": t0,
           "o": pack_ints([int(round(b["o"] * scale)) for b in bars]),
           "h": pack_ints([int(round(b["h"] * scale)) for b in bars]),
           "l": pack_ints([int(round(b["l"] * scale)) for b in bars]),
           "c": pack_ints([int(round(b["c"] * scale)) for b in bars])}
    if overrides:
        doc["overrides"] = overrides
    return doc


def fixture_docs():
    btc = page_doc("BTC/USD", "BTC/USD", random_walk(11, 900, 100.0))
    eth = page_doc("ETH/USD", "ETH/USD", random_walk(23, 900, 10.0, gap_at=320))
    return [btc, eth]


def fixture_csv_bars(docs):
    """Decode page docs back to the bars research.Portfolio expects (keyed BTCUSD/ETHUSD)."""
    out = {}
    for d in docs:
        s = bt_engine.decode_series(d)
        key = "BTCUSD" if d["key"] == "BTC/USD" else "ETHUSD"
        out[key] = [dict(b, v=0.0) for b in s["bars"]]
    return out


def run_node(docs, params, start, end):
    payload = json.dumps({"docs": docs, "params": params, "start": start, "end": end})
    helper = os.path.join(ROOT, "tests", "bt_parity.js")
    proc = subprocess.run([NODE, helper], input=payload, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise AssertionError("node engine failed: " + proc.stderr[-2000:])
    return json.loads(proc.stdout)


class EngineMatchesTools(unittest.TestCase):
    """Fixed candles and settings -> same result in the page engine and the backtest tool."""

    def _compare(self, res, mine):
        self.assertEqual(res["trades"], mine["stats"]["trades"])
        self.assertEqual(res["wins"], mine["stats"]["wins"])
        self.assertEqual(res["exit_kinds"], mine["stats"]["exit_kinds"])
        self.assertAlmostEqual(res["return_pct"], mine["stats"]["total_return_pct"], places=9)
        self.assertAlmostEqual(res["max_dd"], mine["stats"]["max_drawdown_pct"], places=9)
        self.assertAlmostEqual(res["fees"], mine["stats"]["fees_paid"], places=6)
        self.assertAlmostEqual(res["equity"], mine["stats"]["final_equity"], places=6)
        for a, b in zip(res["trade_list"], mine["trades"]):
            self.assertEqual(a["pair"], "BTCUSD" if b["symbol"] == "BTC/USD" else "ETHUSD")
            self.assertEqual(a["entry_time"], b["entry_t"])
            self.assertEqual(a["exit_time"], b["exit_t"])
            self.assertEqual(a["exit_kind"], b["exit_kind"])
            self.assertAlmostEqual(a["entry_price"], b["entry_price"], places=9)
            self.assertAlmostEqual(a["exit_price"], b["exit_price"], places=9)
            self.assertAlmostEqual(a["pnl"], b["pnl"], places=6)

    def _run_both(self, params, start, end, docs=None):
        docs = docs or fixture_docs()
        bars = fixture_csv_bars(docs)
        data = {"bars": bars, "regime": None}
        p = {
            "entry_ma": params["entry_ma"], "breakout": params["breakout"], "slope_lb": params["slope_lb"],
            "exit_ma": params["exit_ma"], "stop_mode": params["stop_mode"], "stop_value": params["stop_value"],
            "atr_period": params.get("atr_period", 14),
        }
        res = research.Portfolio(data, start, end, p).run()
        mine = bt_engine.simulate([bt_engine.decode_series(d) for d in docs], params, start, end)
        return res, mine, docs

    def test_percent_stop_settings_match_the_backtest_tool(self):
        params = dict(bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=18, breakout=10, slope_lb=3,
                      stop_mode="pct", stop_value=0.05, risk_pct=0.01, fee=research.FEE,
                      slippage=research.SLIP, starting_balance=research.START_BALANCE)
        start, end = T0 + 60 * STEP_4H, T0 + 880 * STEP_4H
        res, mine, _ = self._run_both(params, start, end)
        self.assertGreater(mine["stats"]["trades"], 3)
        self._compare(res, mine)

    def test_atr_stop_settings_match_the_backtest_tool(self):
        params = dict(bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=18, breakout=10, slope_lb=3,
                      stop_mode="atr", stop_value=2.0, atr_period=5, risk_pct=0.01, fee=research.FEE,
                      slippage=research.SLIP, starting_balance=research.START_BALANCE)
        start, end = T0 + 60 * STEP_4H, T0 + 880 * STEP_4H
        res, mine, _ = self._run_both(params, start, end)
        kinds = mine["stats"]["exit_kinds"]
        self.assertTrue(kinds.get("stop") or kinds.get("trend_break") or kinds.get("stop_gap"))
        self.assertGreater(mine["stats"]["trades"], 3)
        self._compare(res, mine)

    def test_stop_gap_and_end_of_data_match(self):
        # End the test while a trade is open, and make sure a gap-down bar is exercised.
        params = dict(bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=18, breakout=10, slope_lb=3,
                      stop_mode="pct", stop_value=0.03, risk_pct=0.01, fee=research.FEE,
                      slippage=research.SLIP, starting_balance=research.START_BALANCE)
        seen = set()
        for cut in (200, 260, 310, 360, 420):
            start, end = T0 + 60 * STEP_4H, T0 + cut * STEP_4H
            res, mine, _ = self._run_both(params, start, end)
            seen.update(mine["stats"]["exit_kinds"].keys())
            self._compare(res, mine)
        self.assertIn("end_of_data", seen)

    @unittest.skipUnless(os.path.isdir(os.path.join(ROOT, "data", "backtest")), "no backtest data")
    def test_challenge_default_matches_engine_on_repo_data(self):
        with open(os.path.join(ROOT, "docs", "data", "backtest", "index.json"), encoding="utf-8") as fh:
            index = json.load(fh)
        inst = [i for i in index["instruments"] if i["id"] == "challenge-50-to-1000"][0]
        series = [bt_engine.decode_file(os.path.join(ROOT, "docs", "data", "backtest", "btc-4h.json"))]
        mine = bt_engine.simulate(series, inst["default_settings"], inst["range"]["start_ts"], inst["range"]["end_ts"])
        result = inst["default_result"]
        self.assertEqual(result["trades"], mine["stats"]["trades"])
        self.assertAlmostEqual(result["total_return_pct"], mine["stats"]["total_return_pct"], places=6)
        self.assertAlmostEqual(result["max_drawdown_pct"], mine["stats"]["max_drawdown_pct"], places=6)
        self.assertAlmostEqual(result["win_rate_pct"], mine["stats"]["win_rate_pct"], places=6)

    @unittest.skipUnless(NODE, "node is not installed here; the browser engine is not run")
    def test_browser_engine_matches_python_engine(self):
        docs = fixture_docs()
        cases = [
            dict(bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=18, breakout=10, slope_lb=3,
                 stop_mode="pct", stop_value=0.05),
            dict(bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=15, breakout=10, slope_lb=3,
                 stop_mode="atr", stop_value=2.0, atr_period=5, fee=0.002, slippage=0.001),
        ]
        start, end = T0 + 60 * STEP_4H, T0 + 880 * STEP_4H
        for params in cases:
            py = bt_engine.simulate([bt_engine.decode_series(d) for d in docs], params, start, end)
            js = run_node(docs, params, start, end)
            ps, jsst = py["stats"], js["stats"]
            self.assertEqual(ps["trades"], jsst["trades"])
            self.assertEqual(ps["wins"], jsst["wins"])
            self.assertEqual(ps["exit_kinds"], jsst["exit_kinds"])
            for key in ("total_return_pct", "max_drawdown_pct", "fees_paid", "final_equity",
                        "win_rate_pct", "exposure_pct", "cagr_pct", "buy_hold_pct"):
                self.assertAlmostEqual(ps[key], jsst[key], places=7, msg=key)
            if ps["profit_factor"] is not None:
                self.assertAlmostEqual(ps["profit_factor"], jsst["profit_factor"], places=9)
            self.assertEqual(len(py["trades"]), len(js["trades"]))
            for a, b in zip(py["trades"], js["trades"]):
                self.assertEqual((a["symbol"], a["entry_t"], a["exit_t"], a["exit_kind"]),
                                 (b["symbol"], b["entry_t"], b["exit_t"], b["exit_kind"]))
                self.assertAlmostEqual(a["entry_price"], b["entry_price"], places=9)
                self.assertAlmostEqual(a["exit_price"], b["exit_price"], places=9)
                self.assertAlmostEqual(a["pnl"], b["pnl"], places=6)
                self.assertAlmostEqual(a["stop"], b["stop"], places=9)
            self.assertEqual(py["stats"]["biggest_wins"], jsst["biggest_wins"])
            self.assertEqual(py["stats"]["biggest_losses"], jsst["biggest_losses"])
            self.assertAlmostEqual(py["curve"][-1][1], js["curve"][-1][1], places=6)


class LiveRulePath(unittest.TestCase):
    """The page engine must call the live rule functions, not a copy of them."""

    def test_engine_calls_rules_py_for_entry_and_exit(self):
        docs = fixture_docs()
        params = dict(bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=18, breakout=10, slope_lb=3,
                      stop_mode="pct", stop_value=0.05)
        start, end = T0 + 60 * STEP_4H, T0 + 880 * STEP_4H
        calls = {"entry": 0, "exit": 0, "stop": 0}
        real_entry, real_exit, real_stop = rules.evaluate_entry, rules.evaluate_exit, rules.stop_for

        def entry_spy(candles, p):
            calls["entry"] += 1
            return real_entry(candles, p)

        def exit_spy(candles, p):
            calls["exit"] += 1
            return real_exit(candles, p)

        def stop_spy(p, entry, atr_value=None):
            calls["stop"] += 1
            return real_stop(p, entry, atr_value)

        with mock.patch.object(rules, "evaluate_entry", entry_spy), \
                mock.patch.object(rules, "evaluate_exit", exit_spy), \
                mock.patch.object(rules, "stop_for", stop_spy):
            res = bt_engine.simulate([bt_engine.decode_series(d) for d in docs], params, start, end)
        self.assertGreater(calls["entry"], 100)
        self.assertGreater(calls["exit"], 0)
        self.assertEqual(calls["stop"], res["stats"]["trades"])

    def test_bot1_engine_trades_are_the_strategy_v2_signals(self):
        bars_by_key = {"BTC/USD": random_walk(5, 700, 100.0), "ETH/USD": random_walk(9, 700, 10.0)}
        series = [{"key": k, "label": k, "bars": v} for k, v in bars_by_key.items()]
        params = profiles.get_profile("crypto-btceth-v2")
        bt_params = {"entry_ma": params["ma_period"], "exit_ma": params["exit_ma"], "breakout": params["breakout"],
                     "slope_lb": params["slope_lb"], "stop_mode": params["stop_mode"], "stop_value": params["stop_value"],
                     "risk_pct": params["risk_pct"], "atr_period": 14, "fee": config.TAKER_FEE,
                     "slippage": config.SLIPPAGE, "starting_balance": 10000.0}
        start, end = T0 + 60 * STEP_4H, T0 + 690 * STEP_4H
        res = bt_engine.simulate(series, bt_params, start, end)
        self.assertGreater(res["stats"]["trades"], 0)
        rp = bt_engine.rule_profile(bt_params)
        for t in res["trades"]:
            bars = bars_by_key[t["symbol"]]
            i = t["entry_i"]
            # Entry fills at bar i's open; the signal is the previous closed bar
            # (bars[:i] ends with bar i-1).
            self.assertTrue(strategy.evaluate_entry(bars[:i])["ok"])
            self.assertTrue(rules.evaluate_entry(bars[:i], rp)["ok"])
            self.assertAlmostEqual(t["entry_price"], bars[i]["o"] * (1 + bt_params["slippage"]), places=9)
            self.assertAlmostEqual(t["stop"], strategy.stop_price(t["entry_price"]), places=9)
            self.assertAlmostEqual(t["stop"], rules.stop_for(rp, t["entry_price"]), places=9)
            if t["exit_kind"] == "trend_break":
                self.assertTrue(strategy.evaluate_exit(bars[:t["exit_i"] + 1])["broken"])
                self.assertTrue(rules.evaluate_exit(bars[:t["exit_i"] + 1], rp)["broken"])
            elif t["exit_kind"] == "stop":
                self.assertLessEqual(bars[t["exit_i"]]["l"], t["stop"])
                self.assertGreater(bars[t["exit_i"]]["o"], t["stop"])
            elif t["exit_kind"] == "stop_gap":
                self.assertLessEqual(bars[t["exit_i"]]["o"], t["stop"])
            else:
                self.assertEqual(t["exit_i"], len(bars) - 1)


class Limits(unittest.TestCase):
    def test_risk_is_capped_at_two_percent(self):
        p = bt_engine.normalise_params({"risk_pct": 0.25})
        self.assertEqual(p["risk_pct"], 0.02)
        docs = fixture_docs()
        params = dict(bt_engine.DEFAULT_PARAMS, entry_ma=20, exit_ma=18, breakout=10, slope_lb=3,
                      stop_mode="pct", stop_value=0.05, risk_pct=0.25)
        res = bt_engine.simulate([bt_engine.decode_series(d) for d in docs], params,
                                 T0 + 60 * STEP_4H, T0 + 880 * STEP_4H)
        p = res["params"]
        self.assertEqual(p["risk_pct"], 0.02)
        curve = dict(res["curve"])
        stop_trades = [t for t in res["trades"] if t["exit_kind"] == "stop"]
        self.assertGreater(len(stop_trades), 0)
        for t in res["trades"]:
            # Money at risk at entry = what the stop-out costs, fees and stop slippage
            # included. It can never be more than 2% of the equity at entry.
            # The entry fills at the open of bar entry_i; the size uses the closes of
            # the bars before it (the signal bar close for this symbol, and the last
            # close of the other symbol seen at fill time). Curve values at the entry
            # bar close can move with the bar, so compare with the signal bar equity
            # and allow for the other symbol's move on the fill bar.
            equity_at_entry = curve[curve_prev_t(curve, t["entry_t"])]
            stop_fill = t["stop"] * (1.0 - p["slippage"])
            at_risk = t["qty"] * ((t["entry_price"] - stop_fill) + t["entry_price"] * p["fee"] + stop_fill * p["fee"])
            self.assertLessEqual(at_risk, equity_at_entry * 0.02 * 1.05 + 1e-6)
            self.assertGreater(at_risk, equity_at_entry * 0.02 * 0.85)
        for t in stop_trades:
            # A plain stop-out loses about 2% of the equity used for sizing ($200 on
            # $10,000); the curve marks at bar closes, so allow for the move on the
            # fill bar.
            equity_at_entry = curve[curve_prev_t(curve, t["entry_t"])]
            self.assertLess(-t["pnl"], equity_at_entry * 0.02 * 1.05 + 0.01)
        # A gap through the stop can lose more than 2%; the reason says so.
        for t in res["trades"]:
            if t["exit_kind"] == "stop_gap":
                self.assertIn("Hard stop hit at the open", t["exit_reason"])

    def test_entry_fills_next_open_and_stop_gap_fills_at_open(self):
        # Signal on bar 5 (close 105); entry fills at bar 6's open (105.5), not bar 5's
        # close. Bar 7 opens far below the 5% stop: the stop gap must fill at bar 7's
        # open, not at the stop price.
        bars = [{"t": T0 + i * STEP_4H, "o": 100.0 + i, "h": 100.6 + i, "l": 99.8 + i, "c": 100.5 + i}
                for i in range(7)]
        bars.append({"t": T0 + 7 * STEP_4H, "o": 106.5, "h": 107.5, "l": 106.2, "c": 107.0})
        bars.append({"t": T0 + 8 * STEP_4H, "o": 80.0, "h": 82.0, "l": 79.0, "c": 81.0})
        params = dict(bt_engine.DEFAULT_PARAMS, entry_ma=5, exit_ma=5, breakout=3, slope_lb=1,
                      stop_mode="pct", stop_value=0.05, atr_period=2, fee=0.0, slippage=0.0)
        res = bt_engine.simulate([{"key": "X", "label": "X", "bars": bars}], params,
                                 T0 + 6 * STEP_4H, T0 + 8 * STEP_4H)
        self.assertGreaterEqual(res["stats"]["trades"], 1)
        t = res["trades"][0]
        self.assertEqual(t["entry_i"], 7)
        self.assertEqual(t["entry_t"], bars[7]["t"])
        self.assertAlmostEqual(t["entry_price"], bars[7]["o"], places=9)
        self.assertEqual(t["exit_kind"], "stop_gap")
        self.assertEqual(t["exit_i"], 8)
        self.assertAlmostEqual(t["exit_price"], bars[8]["o"], places=9)
        self.assertNotAlmostEqual(t["exit_price"], t["stop"], places=4)

    def test_bad_settings_are_rejected_or_clamped(self):
        with self.assertRaises(bt_engine.ParamError):
            bt_engine.normalise_params({"stop_mode": "magic"})
        with self.assertRaises(bt_engine.ParamError):
            bt_engine.normalise_params({"entry_ma": "abc"})
        p = bt_engine.normalise_params({"entry_ma": 0, "exit_ma": 10000, "fee": -1, "slippage": 5})
        self.assertEqual(p["entry_ma"], 2)
        self.assertEqual(p["exit_ma"], 400)
        self.assertEqual(p["fee"], 0.0)
        self.assertEqual(p["slippage"], 0.05)
        self.assertEqual(bt_engine.normalise_params({"stop_mode": "pct", "stop_value": 2.0})["stop_value"], 0.5)

    def test_empty_range_gives_no_trades(self):
        docs = fixture_docs()
        res = bt_engine.simulate([bt_engine.decode_series(d) for d in docs], bt_engine.DEFAULT_PARAMS,
                                 T0 - 10 ** 6, T0 - 5 * 10 ** 5)
        self.assertEqual(res["stats"]["trades"], 0)
        self.assertEqual(res["trades"], [])
        self.assertIsNone(res["stats"]["win_rate_pct"])


class PageData(unittest.TestCase):
    """The files the page loads: format, prices, live defaults, venue and split dates."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.index, cls.enc = builder.build(out_dir=cls.tmp.name, write=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_index_lists_the_paper_instruments_and_venues(self):
        ids = [i["id"] for i in self.index["instruments"]]
        for want in ("challenge-50-to-1000", "pinbar-level-1d", "forex-orb", "btc-4h", "xrp-15m"):
            self.assertIn(want, ids)
        series = self.index["series"]
        self.assertEqual(series["btc-4h"]["symbol"], "BTC/USD")
        self.assertEqual(series["eth-4h"]["symbol"], "ETH/USD")
        self.assertEqual(series["xrp-4h"]["symbol"], "XRP/USD")
        self.assertEqual(series["nvda-1d"]["symbol"], "NVDA")
        self.assertEqual(series["eurusd-1d"]["symbol"], "EUR/USD")
        for sid, m in series.items():
            self.assertTrue(m["venue"])
            venue_key = fees.venue_for_series(builder.SERIES[sid]["csv"])
            if venue_key == "binance":
                self.assertIn("Binance", m["venue"])
            elif venue_key == "coinbase":
                self.assertIn("Coinbase", m["venue"])
            elif m["market"] == "forex" and m["tf"] == "15m":
                self.assertIn("HistData", m["venue"])
                self.assertIn("spread_pips", m)
            else:
                self.assertIn("Yahoo", m["venue"])
        self.assertEqual(self.index["splits"]["dev_start"], research.START)
        self.assertEqual(self.index["splits"]["holdout_start"], research.HOLDOUT_START)
        self.assertEqual(self.index["splits"]["holdout_end"], research.END)
        self.assertEqual(self.index["costs"]["fee"], config.TAKER_FEE)
        self.assertEqual(self.index["costs"]["slippage"], config.SLIPPAGE)
        # Fast timeframes exist with a stated shorter history.
        for sid in ("xrp-15m", "btc-1h", "eth-1h", "xrp-1h", "btc-1d", "eth-1d", "xrp-1d"):
            self.assertIn(sid, series)
        self.assertIn("12 months", series["xrp-15m"]["range_note"])
        for sid in ("btc-1h", "eth-1h", "xrp-1h"):
            self.assertIn("2 years", series[sid]["range_note"])
        # 15m history is a 12-month window (not 10 years): kept light for a phone.
        span_15m = series["xrp-15m"]["end_ts"] - series["xrp-15m"]["start_ts"]
        span_4h = series["xrp-4h"]["end_ts"] - series["xrp-4h"]["start_ts"]
        self.assertLessEqual(span_15m, 366 * 86400)
        self.assertGreaterEqual(span_15m, 360 * 86400)
        self.assertLess(span_15m, span_4h)
        self.assertLess(series["xrp-15m"]["bars"], 40000)  # far less than 10 years of 15m
        for sid in ("btc-1h", "eth-1h", "xrp-1h"):
            span_1h = series[sid]["end_ts"] - series[sid]["start_ts"]
            self.assertLessEqual(span_1h, 2 * 366 * 86400 + 86400)
            self.assertGreaterEqual(span_1h, 2 * 360 * 86400)
        fast = [i for i in self.index["instruments"] if i["id"] == "xrp-15m"]
        self.assertEqual(len(fast), 1)
        self.assertEqual(fast[0]["timeframe"], "15m")
        self.assertTrue(fast[0]["fast"])
        # Fee matches the series venue: Coinbase Exchange 0.60% taker (0.40% maker).
        self.assertIn("1.231%", fast[0]["fee_warning"])
        self.assertIn("6.15%", fast[0]["fee_warning"])
        self.assertEqual(fast[0]["series"], ["xrp-15m"])
        self.assertIn("maker entry mode", fast[0]["costs"]["maker_note"].lower())
        slow = [i for i in self.index["instruments"] if i["id"] == "challenge-50-to-1000"][0]
        self.assertFalse(slow["fast"])
        self.assertEqual(slow["fee_warning"], "")
        # Owner-approved paper cost model: 0.10% / 0.10% and measured slippage.
        self.assertEqual(self.index["costs"]["fee"], 0.0010)
        self.assertEqual(self.index["costs"]["slippage"], 0.000155)
        self.assertEqual(self.index["costs"]["maker_fee"], 0.0010)
        self.assertAlmostEqual(self.index["costs"]["round_trip_taker_pct"], 0.23, places=2)
        self.assertAlmostEqual(self.index["costs"]["round_trip_maker_pct"], 0.22, places=2)

    def test_default_settings_are_the_live_bot_settings(self):
        reg = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        bots = {b["id"]: b for b in reg["bots"]}
        for inst in self.index["instruments"]:
            s = inst["default_settings"]
            prof = profiles.get_profile(inst["profile"], inst.get("market"), inst.get("timeframe"))
            if prof.get("strategy") == "orb":
                self.assertEqual(s["strategy"], "orb")
                self.assertEqual(s["band_candle_minutes"], prof["band_candle_minutes"])
                self.assertEqual(s["stop_mode"], prof["stop_mode"])
                self.assertEqual(s["exit_mode"], prof["exit_mode"])
                self.assertEqual(s["max_band_atr"], prof["max_band_atr"])
                self.assertEqual(s["risk_pct"], prof["risk_pct"])
                self.assertEqual(s["fee"], 0.0)
                self.assertEqual(s["slippage"], 0.0005)   # ORB keeps the 5 bps FX assumption
                self.assertIn("11:00 NZ", inst["day_open_nz"])
                continue
            if prof.get("strategy") == "pinbar":
                self.assertEqual(s["strategy"], "pinbar")
                self.assertEqual(s["pivot_n"], prof["pivot_n"])
                self.assertEqual(s["wick_ratio"], prof["wick_ratio"])
                self.assertEqual(s["trend_ma"], prof["trend_ma"])
                self.assertEqual(s["exit_ma"], prof["exit_ma"])
                self.assertEqual(s["stop_atr"], prof["stop_atr"])
                self.assertEqual(s["stop_mode"], "atr")
                self.assertEqual(s["stop_value"], prof["stop_atr"])
                self.assertEqual(s["atr_period"], prof["atr_period"])
                self.assertEqual(s["risk_pct"], prof["risk_pct"])
                self.assertEqual(s["fee"], fees.fee_model_for("binance")["taker_fee"])
                self.assertEqual(s["slippage"], config.SLIPPAGE)
                self.assertTrue(s["allow_shorts"])
                self.assertEqual(s["starting_balance"], float(bots[inst["bot_id"]]["wallet"]))
                self.assertEqual(inst["symbols"], bots[inst["bot_id"]]["symbols"])
                self.assertEqual(inst["strategy"], "pinbar")
                self.assertEqual(inst["strategy_id"], "crypto-pinbar")
                continue
            if prof.get("strategy") == "volume-breakout":
                self.assertEqual(s["strategy"], "volume-breakout")
                self.assertEqual(s["breakout"], prof["breakout"])
                self.assertEqual(s["volume_lookback"], prof["volume_lookback"])
                self.assertEqual(s["volume_factor"], prof["volume_factor"])
                self.assertEqual(s["exit_ma"], prof["exit_ma"])
                self.assertEqual(s["stop_mode"], "atr")
                self.assertEqual(s["stop_value"], prof["stop_value"])
                self.assertEqual(s["atr_period"], prof["atr_period"])
                self.assertEqual(s["risk_pct"], prof["risk_pct"])
                self.assertEqual(s["fee"], fees.fee_model_for("binance")["taker_fee"])
                self.assertEqual(s["slippage"], config.SLIPPAGE)
                self.assertEqual(s["starting_balance"], float(bots[inst["bot_id"]]["wallet"]))
                self.assertEqual(inst["symbols"], bots[inst["bot_id"]]["symbols"])
                continue
            self.assertEqual(s["entry_ma"], prof["ma_period"])
            self.assertEqual(s["exit_ma"], prof["exit_ma"])
            self.assertEqual(s["breakout"], prof["breakout"])
            self.assertEqual(s["slope_lb"], prof["slope_lb"])
            self.assertEqual(s["atr_period"], prof["atr_period"])
            self.assertEqual(s["stop_mode"], prof["stop_mode"])
            self.assertEqual(s["stop_value"], prof["stop_value"])
            self.assertEqual(s["risk_pct"], prof["risk_pct"])
            # Fee matches the real venue of the candle series (fees.py lookup).
            csv_name = builder.SERIES[inst["series"][0]]["csv"]
            expected_fee = fees.fee_model_for_series(csv_name)["taker_fee"]
            self.assertAlmostEqual(s["fee"], expected_fee)
            self.assertEqual(s["slippage"], config.SLIPPAGE)
            if inst["bot_id"]:
                self.assertEqual(s["starting_balance"], float(bots[inst["bot_id"]]["wallet"]))
                self.assertEqual(inst["symbols"], bots[inst["bot_id"]]["symbols"])

    def test_candle_files_round_trip_and_match_the_csv_within_rounding(self):
        for sid, doc in self.enc.items():
            decoded = bt_engine.decode_series(doc)
            csv_name = builder.SERIES[sid]["csv"]
            with open(os.path.join(ROOT, "data", "backtest", csv_name), encoding="utf-8") as fh:
                rows = list(__import__("csv").DictReader(fh))
            self.assertEqual(len(decoded["bars"]), len(rows))
            tol = 0.5 / (10 ** doc["dec"]) + 1e-9
            for i in (0, 1, len(rows) // 2, len(rows) - 1):
                b, r = decoded["bars"][i], rows[i]
                self.assertEqual(b["t"], int(r["t"]))
                for name in ("o", "h", "l", "c"):
                    self.assertAlmostEqual(b[name], float(r[name]), delta=tol, msg=f"{sid} bar {i} {name}")
            with open(os.path.join(self.tmp.name, f"{sid}.json"), encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["n"], doc["n"])
            self.assertEqual(saved["format"], "btpage-1")

    def test_committed_page_data_is_current(self):
        out_dir = os.path.join(ROOT, "docs", "data", "backtest")
        path = os.path.join(out_dir, "index.json")
        self.assertTrue(os.path.isfile(path), "run python3 tools/build_backtest_page.py")
        with open(path, encoding="utf-8") as fh:
            committed = json.load(fh)
        self.assertEqual(committed["engine_version"], bt_engine.ENGINE_VERSION)
        self.assertEqual(sorted(committed["series"]), sorted(self.index["series"]))
        for sid, meta in committed["series"].items():
            self.assertTrue(os.path.isfile(os.path.join(out_dir, meta["file"])), sid)
            self.assertEqual(committed["series"][sid]["bars"], self.index["series"][sid]["bars"])
            self.assertEqual(committed["series"][sid]["start_utc"], self.index["series"][sid]["start_utc"])
        # The default result stored in the index is what the engine gives now.
        self.assertEqual(len(committed["instruments"]), len(self.index["instruments"]))
        for c_inst, fresh in zip(committed["instruments"], self.index["instruments"]):
            self.assertEqual(c_inst["id"], fresh["id"])
            self.assertEqual(c_inst["default_settings"], fresh["default_settings"])
            self.assertEqual(c_inst["default_result"]["trades"], fresh["default_result"]["trades"])

    def test_committed_index_bot_instruments_match_the_registry(self):
        """A stale committed index must fail when the registry has changed."""
        reg = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        want = []
        for bot in reg["bots"]:
            if builder.series_for_bot(bot):
                want.append("bot1" if bot["id"] == "crypto-btc-eth" else bot["id"])
        with open(os.path.join(ROOT, "docs", "data", "backtest", "index.json"), encoding="utf-8") as fh:
            committed = json.load(fh)
        got = [i["id"] for i in committed["instruments"] if i.get("bot_id")]
        self.assertEqual(got, want, "run python3 tools/build_backtest_page.py")
        self.assertEqual(sorted(i["id"] for i in committed["instruments"]),
                         sorted(i["id"] for i in self.index["instruments"]))
        bots = {b["id"]: b for b in reg["bots"]}
        for inst in committed["instruments"]:
            bot = bots.get(inst.get("bot_id") or "")
            if not bot:
                continue
            self.assertEqual(inst["timeframe"], bot["timeframe"], inst["id"])
            expected = builder.live_settings(bot, inst["profile"], inst["market"], bot["timeframe"])
            got_settings = dict(inst["default_settings"])
            # The page sets the fee to the candle venue's model after live_settings.
            expected.pop("fee", None)
            got_settings.pop("fee", None)
            self.assertEqual(got_settings, expected, inst["id"] + " default settings are stale")


class WiderAssetList(unittest.TestCase):
    """Every usable candle series is offered, loads on demand and carries its venue fee."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "docs", "data", "backtest", "index.json"), encoding="utf-8") as fh:
            cls.index = json.load(fh)
        cls.out_dir = os.path.join(ROOT, "docs", "data", "backtest")

    def test_every_index_series_loads_and_fee_matches_venue(self):
        self.assertGreaterEqual(len(self.index["series"]), 31)
        for sid, meta in self.index["series"].items():
            path = os.path.join(self.out_dir, meta["file"])
            self.assertTrue(os.path.isfile(path), sid)
            doc = bt_engine.decode_file(path)
            bars = doc["bars"]
            self.assertEqual(len(bars), meta["bars"], sid)
            with open(path, encoding="utf-8") as fh:
                raw_doc = json.load(fh)
            self.assertEqual(raw_doc["n"], meta["bars"], sid)
            self.assertRegex(meta["start_utc"], r"^\d{4}-\d{2}-\d{2}T", sid)
            self.assertRegex(meta["end_utc"], r"^\d{4}-\d{2}-\d{2}T", sid)
            csv_name = builder.SERIES[sid]["csv"]
            fm = fees.fee_model_for_series(csv_name)
            self.assertEqual(meta["venue_key"], fees.venue_for_series(csv_name), sid)
            self.assertEqual(meta["fee_model"], fm["label"], sid)
            self.assertEqual(meta["fee_source"], fm["source"], sid)
            self.assertIn("%.2f%% taker" % (fm["taker_fee"] * 100), meta["fee_label"], sid)
            self.assertEqual(raw_doc.get("fee_label"), meta["fee_label"], sid)
            self.assertEqual(raw_doc.get("fee_source"), fm["source"], sid)

    def test_every_instrument_series_loads_and_fee_matches_venue(self):
        ids = [x["id"] for x in self.index["instruments"]]
        for want in ("challenge-50-to-1000", "pinbar-level-1d", "forex-orb", "ada-15m", "avax-15m",
                     "bch-15m", "doge-15m", "dot-15m", "link-15m", "ltc-15m", "sol-15m",
                     "sol-1d", "bnb-1d", "doge-1d", "ada-1d",
                     "btc-15m", "eth-15m", "aapl-1d", "amzn-1d", "googl-1d", "meta-1d",
                     "msft-1d", "spy-1d"):
            self.assertIn(want, ids)
        for inst in self.index["instruments"]:
            self.assertTrue(inst.get("menu_label"), inst["id"])
            self.assertIn(inst["market"], ("crypto", "stock", "forex"))
            for sid in inst["series"]:
                self.assertIn(sid, self.index["series"], (inst["id"], sid))
            if inst.get("strategy") == "orb":
                continue
            csv_name = builder.SERIES[inst["series"][0]]["csv"]
            fm = fees.fee_model_for("binance") if inst.get("strategy") in ("volume-breakout", "pinbar") else fees.fee_model_for_series(csv_name)
            self.assertAlmostEqual(inst["default_settings"]["fee"], fm["taker_fee"], places=9)
            self.assertAlmostEqual(inst["costs"]["fee"], fm["taker_fee"], places=9)
            self.assertEqual(inst["fee_model"], fm["label"])
            self.assertEqual(inst["fee_source"], fm["source"])
            self.assertIn("%.2f%% taker" % (fm["taker_fee"] * 100), inst["fee_label"])
            self.assertIn("%.2f%% maker" % (fm["maker_fee"] * 100), inst["fee_label"])

    def test_venue_fees_are_not_flat(self):
        insts = {x["id"]: x for x in self.index["instruments"]}
        self.assertEqual(insts["ada-15m"]["default_settings"]["fee"], fees.fee_model_for("binance")["taker_fee"])
        self.assertEqual(insts["btc-4h"]["default_settings"]["fee"], fees.fee_model_for("coinbase")["taker_fee"])
        self.assertEqual(insts["aapl-1d"]["default_settings"]["fee"], fees.fee_model_for("binance")["taker_fee"])
        self.assertNotEqual(insts["ada-15m"]["default_settings"]["fee"], insts["btc-4h"]["default_settings"]["fee"])

    def test_picker_html_css_support_phone_use(self):
        base = os.path.join(ROOT, "docs")
        html = open(os.path.join(base, "backtest.html"), encoding="utf-8").read()
        js = open(os.path.join(base, "backtest.js"), encoding="utf-8").read()
        css = open(os.path.join(base, "backtest.css"), encoding="utf-8").read()
        self.assertIn('id="inst"', html)
        self.assertIn('id="inst-filter"', html)
        self.assertIn("Crypto", js)
        self.assertIn("Stocks", js)
        self.assertIn("Forex", js)
        self.assertIn("optgroup", js)
        self.assertIn("populateInstruments", js)
        self.assertIn("box-sizing: border-box", css)
        self.assertIn("min-height: 44px", css)
        self.assertIn("min-height: 52px", css)
        self.assertIn("@media (max-width: 380px)", css)

    def test_layout_keeps_every_old_control_and_wiring(self):
        base = os.path.join(ROOT, "docs")
        with open(os.path.join(base, "backtest.html"), encoding="utf-8") as fh:
            html = fh.read()
        with open(os.path.join(base, "backtest.js"), encoding="utf-8") as fh:
            js = fh.read()
        old_ids = (
            "inst-filter", "inst", "inst-count", "strategy-pick", "strategy-status",
            "start", "end", "splits-note", "warn", "fee-warn",
            "trend-settings", "entry-ma", "exit-ma", "breakout", "slope-lb",
            "stop-mode", "atr-period", "stop-unit", "stop-value", "stop-hint",
            "volume-settings", "volume-lookback", "volume-factor", "volume-direction",
            "risk", "fee", "slip", "fee-note", "fixed-note",
            "orb-settings", "orb-note", "orb-band", "orb-stop-mode", "orb-stop-atr",
            "orb-atr", "orb-exit", "orb-max-band", "orb-risk", "orb-slip",
            "run", "reset", "add-compare", "clear-compare", "compare-note", "find-best",
            "status", "search-card", "search-split", "search-fields", "search-verdict",
            "search-detail", "search-table-wrap", "search-table", "search-note", "search-status",
            "send-card", "send-source", "send-pick", "send-note", "send-bots", "send-cancel",
            "send-continue", "send-confirm", "send-confirm-title", "send-confirm-note",
            "send-confirm-settings", "send-confirm-costs", "send-back", "send-write", "send-result",
            "daytrade-card", "dt-note", "daytrade", "research-card", "rs-note", "research",
            "results", "meta-line", "stats", "send-result-bot", "sym-tabs", "readout",
            "chart", "zoom-out", "zoom-in", "zoom-reset", "eq", "biggest", "trade-count",
            "trades", "compare-wrap", "compare", "load-note", "gen-note",
        )
        for ident in old_ids:
            self.assertIn('id="%s"' % ident, html, ident)
        # Controls still have their handlers and renderers.
        for token in (
            "'run').addEventListener", "'reset').addEventListener", "'add-compare').addEventListener",
            "'clear-compare').addEventListener", "'find-best').addEventListener",
            "'send-result-bot').addEventListener", "'send-continue').addEventListener",
            "'send-write').addEventListener", "'send-back').addEventListener",
            "'send-cancel').addEventListener", "'zoom-in').addEventListener",
            "'zoom-out').addEventListener", "'zoom-reset').addEventListener",
            "function renderDaytrade", "function renderResearch", "function renderTrades",
            "function renderCompare", "function findBestSettings", "function renderSearch",
        ):
            self.assertIn(token, js, token)

    def test_layout_controls_then_result_and_closed_panels(self):
        base = os.path.join(ROOT, "docs")
        with open(os.path.join(base, "backtest.html"), encoding="utf-8") as fh:
            html = fh.read()
        with open(os.path.join(base, "backtest.js"), encoding="utf-8") as fh:
            js = fh.read()
        with open(os.path.join(base, "backtest.css"), encoding="utf-8") as fh:
            css = fh.read()
        # First screen: pickers and dates, then More settings, then Run, then result.
        order = [html.index('id="inst"'), html.index('id="strategy-pick"'), html.index('id="start"'),
                 html.index('id="end"'), html.index('id="more-settings"'), html.index('id="run"'),
                 html.index('id="results"'), html.index('id="stats"'), html.index('id="chart"'),
                 html.index('id="biggest"'), html.index('id="trades"'), html.index('id="compare-wrap"')]
        self.assertEqual(order, sorted(order))
        # Extra tables, search and help sit after the result, closed by default.
        self.assertLess(html.index('id="compare-wrap"'), html.index('id="daytrade-fold"'))
        self.assertLess(html.index('id="trades"'), html.index('id="search-card"'))
        for ident in ("more-settings", "more-numbers", "daytrade-fold", "research-fold", "help"):
            tag_start = html.index('<' + "details")
            pos = html.index('id="%s"' % ident)
            start = html.rindex("<details", 0, pos + 1)
            end = html.index(">", start)
            self.assertNotIn(" open", html[start:end], ident)
        # Closed panels hold the moved full wording, not the first screen.
        help_html = html[html.index('id="help"'):html.index('id="load-note"')]
        for phrase in ("What a backtest cannot tell you", "8 exits x 3 entry rules",
                       "1.6x liquidation gap", "Strategy search runs", "Find best settings",
                       "Only the candles in view are drawn"):
            self.assertIn(phrase, help_html, phrase)
        self.assertIn('id="compare-wrap" class="hidden"', html)
        self.assertIn('id="send-card"', html)
        self.assertRegex(html, r'<section class="card hidden" id="send-card"')
        # Key numbers come before the chart; other numbers are in a closed fold.
        chart_pos = html.index('id="chart"')
        for label in ("Total return after fees", "Win rate", "Profit factor", "Worst drawdown", "Trades"):
            self.assertIn(label, js, label)
        stats_fn = js[js.index("function renderStats"):js.index("function setupCanvas")]
        key_pos = [stats_fn.index(x) for x in ("Total return after fees", "Win rate", "Profit factor",
                                               "Worst drawdown", "'Trades'")]
        self.assertEqual(key_pos, sorted(key_pos))
        self.assertLess(stats_fn.index("if (more)"), stats_fn.index("'Trades'") + 1)
        self.assertIn('id="stats-more"', html)
        # All trades shows 20 rows at first, with Show all and the count line.
        trades_fn = js[js.index("function renderTrades"):js.index("function renderBiggest")]
        self.assertIn("res.trades.slice(0, 20)", trades_fn)
        self.assertIn("Show all ", trades_fn)
        self.assertIn("trades-show-all", trades_fn)
        self.assertIn("trade-count", trades_fn)
        self.assertIn("state.showAllTrades", trades_fn)
        # Fold summaries are 44 px tap targets and no width goes past a 360 px phone.
        m = re.search(r"\.fold\s*>\s*summary\s*\{[^}]*min-height:\s*(\d+)px", css)
        self.assertIsNotNone(m)
        self.assertGreaterEqual(int(m.group(1)), 44)
        for width in re.findall(r"(?<![a-z-])(?:min-width|width):\s*(\d+)px", css):
            self.assertLessEqual(int(width), 360)

    def test_data_check_reports_skips_and_no_candle_csv_is_left_out(self):
        dc = self.index["data_check"]
        self.assertGreaterEqual(dc["series_loaded"], 31)
        for name in os.listdir(os.path.join(ROOT, "data", "backtest")):
            if not name.endswith(".csv"):
                continue
            self.assertIn(name, {builder.SERIES[sid]["csv"] for sid in builder.SERIES},
                          "candle CSV not in the page list: " + name)


if __name__ == "__main__":
    unittest.main()
