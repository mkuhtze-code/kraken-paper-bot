"""Hand-built fixtures proving the backtest maths in Python and on the page.

Every expected trade below is worked out on paper from the fixture candles
(the formulas are written out in the test), then asserted against BOTH
bt_engine.py and docs/backtest-engine.js with identical settings.

Rules covered: trend, volume-breakout, orb, pinbar, fifty-ema-breakout.
"""

import base64
import datetime as dt
import json
import math
import os
import struct
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bt_engine  # noqa: E402
import ledger  # noqa: E402
import rules  # noqa: E402

DAY = 86400
BAR = 900
T0 = 1700000000
NODE = "node"


# ---------------------------------------------------------------------------
# Paper maths helpers (independent of the engines)
# ---------------------------------------------------------------------------

def floor8(x):
    return math.floor(x * 1e8 + 1e-9) / 1e8


def paper_long_qty(entry, stop, cash=10000.0, risk_pct=0.01, fee=0.001,
                   slip=0.000155, leverage=1.0):
    """Risk % of equity / loss per unit, capped by margin at leverage."""
    planned = cash * min(risk_pct, 0.01)
    stop_fill = stop * (1.0 - slip)
    loss_unit = (entry - stop_fill) + entry * fee + stop_fill * fee
    qty_risk = planned / loss_unit
    max_notional = cash / (1.0 / leverage + fee)
    notional = min(qty_risk * entry, max_notional)
    return floor8(notional / entry), loss_unit


def paper_long_trade(entry_open, stop, exit_fill, cash=10000.0, risk_pct=0.01,
                     fee=0.001, slip=0.000155, leverage=1.0):
    entry = entry_open * (1.0 + slip)
    qty, loss_unit = paper_long_qty(entry, stop, cash, risk_pct, fee, slip, leverage)
    fees = qty * entry * fee + qty * exit_fill * fee
    pnl = qty * (exit_fill - entry) - fees
    return {"entry": entry, "qty": qty, "exit": exit_fill, "fees": fees,
            "pnl": pnl, "loss_unit": loss_unit, "notional": qty * entry}


def approx(test, got, want, places=8, msg=""):
    test.assertAlmostEqual(got, want, places=places, msg=msg)


def same_numbers(test, a, b, path="", tol=1e-7):
    """Recursive equality for parity: numbers within tol, other values exact."""
    if isinstance(a, dict) and isinstance(b, dict):
        test.assertEqual(set(a), set(b), f"key mismatch at {path}: {set(a) ^ set(b)}")
        for k in a:
            same_numbers(test, a[k], b[k], f"{path}.{k}", tol)
    elif isinstance(a, list) and isinstance(b, list):
        test.assertEqual(len(a), len(b), f"length mismatch at {path}")
        for i, (x, y) in enumerate(zip(a, b)):
            same_numbers(test, x, y, f"{path}[{i}]", tol)
    elif isinstance(a, bool) or isinstance(b, bool):
        test.assertEqual(a, b, path)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if isinstance(a, int) and isinstance(b, int):
            test.assertEqual(a, b, path)
        else:
            test.assertAlmostEqual(float(a), float(b), delta=tol, msg=path)
    else:
        test.assertEqual(a, b, path)


JS_RUNNER = r"""
const BT = require('./docs/backtest-engine.js');
const req = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = req.kind === 'orb'
  ? BT.simulateOrb(req.series, req.params, req.start, req.end)
  : BT.simulate(req.series, req.params, req.start, req.end);
process.stdout.write(JSON.stringify(out));
"""


def js_simulate(series, params, start=0, end=10 ** 12, kind="simulate"):
    payload = json.dumps({"kind": kind, "series": series, "params": params,
                          "start": start, "end": end})
    proc = subprocess.run([NODE, "-e", JS_RUNNER], input=payload, text=True,
                          capture_output=True, cwd=ROOT)
    if proc.returncode != 0:
        raise AssertionError("node engine failed: " + proc.stderr[-2000:])
    return json.loads(proc.stdout)


TRADE_KEYS = ("side", "entry_t", "exit_t", "entry_i", "exit_i", "entry_price",
              "exit_price", "stop", "target", "qty", "exit_kind", "pnl", "fees",
              "borrow", "notional", "leverage")


def check_trade(test, trade, paper, entry_bar, entry_i, exit_bar, exit_kind,
                stop, target=None, side="long"):
    test.assertEqual(trade["side"], side)
    test.assertEqual(trade["entry_t"], entry_bar["t"])
    test.assertEqual(trade["entry_i"], entry_i)
    test.assertEqual(trade["exit_t"], exit_bar["t"])
    test.assertEqual(trade["exit_kind"], exit_kind)
    approx(test, trade["entry_price"], paper["entry"], 8, "entry fill")
    approx(test, trade["exit_price"], paper["exit"], 8, "exit fill")
    approx(test, trade["stop"], stop, 8, "stop")
    approx(test, trade["qty"], paper["qty"], 8, "qty")
    approx(test, trade["pnl"], paper["pnl"], 6, "pnl")
    if target is not None:
        approx(test, trade["target"], target, 8, "target")
    if paper.get("fees") is not None:
        approx(test, trade["fees"], paper["fees"], 8, "fees")


def series_of(bars, key="TESTUSD", label="TST/USD", **extra):
    s = {"key": key, "label": label, "bars": bars}
    s.update(extra)
    return [s]


def make_bars(rows, step=DAY, t0=T0, vols=None):
    out = []
    for i, (o, h, l, c) in enumerate(rows):
        b = {"t": t0 + i * step, "o": o, "h": h, "l": l, "c": c}
        if vols is not None:
            b["v"] = vols[i]
        out.append(b)
    return out


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def trend_rows(gap_stop=False):
    rows = []
    for i in range(11):
        o = 100.0 + i * 0.01
        rows.append((o, o + 0.5, o - 0.5, o + 0.2))
    rows.append((102.10, 106.0, 102.0, 105.0))          # 11 signal (breakout)
    rows.append((105.0, 105.8, 104.0, 104.5))            # 12 entry at open 105.0
    if gap_stop:
        rows.append((98.0, 98.5, 97.0, 98.2))            # 13 gaps below stop
    else:
        rows.append((104.5, 105.0, 98.0, 99.0))          # 13 low crosses stop
    rows.append((99.0, 99.5, 98.0, 99.0))
    return rows


TREND_PARAMS = {
    "strategy": "trend", "entry_ma": 5, "breakout": 4, "slope_lb": 1,
    "exit_ma": 5, "atr_period": 3, "stop_mode": "pct", "stop_value": 0.05,
    "fee": 0.001, "slippage": 0.000155, "starting_balance": 10000.0,
    "risk_pct": 0.01,
}

VOL_ROWS = []
for i in range(8):
    o = 100.0 + i * 0.01
    VOL_ROWS.append((o, o + 0.5, o - 0.5, o + 0.2))
VOL_ROWS.append((101.0, 106.0, 100.5, 105.0))   # 8 signal, volume 300 > 1.5 * 140
VOL_ROWS.append((105.5, 106.0, 104.8, 105.2))   # 9 entry at 105.5
VOL_ROWS.append((105.2, 105.5, 98.0, 99.0))     # 10 low crosses stop
VOL_ROWS.append((99.0, 99.5, 98.0, 98.5))
VOLUMES = [100.0] * 8 + [300.0] + [100.0] * 4

VOLUME_PARAMS = {
    "strategy": "volume-breakout", "breakout": 4, "exit_ma": 5,
    "atr_period": 3, "volume_lookback": 5, "volume_factor": 1.5,
    "volume_direction": False, "volume_gate": False, "stop_mode": "pct",
    "stop_value": 0.05, "fee": 0.001, "slippage": 0.000155,
    "starting_balance": 10000.0, "risk_pct": 0.01,
}


def fifty_rows():
    rows = [(100.0, 100.5, 99.5, 100.0) for _ in range(52)]
    rows.append((100.5, 105.5, 100.5, 105.0))       # 52 breakout above 50 EMA
    rows.append((104.5, 104.8, 100.0, 101.0))       # 53 pullback 1
    rows.append((101.0, 104.6, 99.5, 102.0))        # 54 pullback 2 (low 99.5 = stop)
    rows.append((102.0, 105.8, 101.5, 105.5))       # 55 trigger close > line 104.8
    rows.append((106.0, 106.5, 104.0, 104.5))       # 56 entry at open 106.0
    rows.append((104.5, 104.8, 98.0, 98.5))         # 57 low crosses stop 99.5
    rows.append((98.5, 99.0, 97.0, 97.5))
    return rows


FIFTY_PARAMS = {
    "strategy": "fifty-ema-breakout", "fresh_breakout": True, "pullback_n": 2,
    "pullback_test": "either", "stop_mode": "pullback_low",
    "exit_mode": "ema_break", "atr_period": 3, "fee": 0.001,
    "slippage": 0.000155, "starting_balance": 10000.0, "risk_pct": 0.01,
}


def pinbar_bars():
    rows = []
    for i in range(230):
        base = 100.0 + i * 0.2
        rows.append((base, base + 0.8, base - 0.8, base + 0.05))
    rows[220] = (144.0, 144.5, 141.0, 144.0)        # signal pin; low 141 is swing low
    rows[-1] = (147.0, 147.6, 141.2, 147.5)
    bars = make_bars(rows)
    bars.append({"t": T0 + 230 * DAY, "o": 148.0, "h": 148.5, "l": 146.0, "c": 147.0})
    bars.append({"t": T0 + 231 * DAY, "o": 147.0, "h": 147.2, "l": 135.0, "c": 136.0})
    return bars


PINBAR_PARAMS = {
    "strategy": "pinbar", "pivot_n": 3, "wick_ratio": 2.0, "trend_ma": 20,
    "exit_ma": 20, "stop_atr": 0.25, "atr_period": 14, "fee": 0.001,
    "slippage": 0.000155, "starting_balance": 10000.0, "risk_pct": 0.01,
    "allow_shorts": True,
}

# ORB synthetic session, Monday 22:00 UTC open.
ORB_D = int(dt.datetime(2024, 1, 1, 22, 0, tzinfo=dt.timezone.utc).timestamp())
ORB_START = ORB_D - 4 * 3600 - 6 * 3600
ORB_LAST = ORB_D + DAY - BAR


def orb_bars(breakout_side="long", gap_stop=False, both=False):
    bars = []
    t = ORB_START
    while t <= ORB_LAST:
        o, h, l, c = 1.0990, 1.0995, 1.0985, 1.0990
        if ORB_D - 1800 <= t < ORB_D:
            o, h, l, c = 1.0992, 1.1000, 1.0980, 1.0990   # band high 1.1000 low 1.0980
        elif t == ORB_D:
            o, h, l, c = 1.0990, 1.0995, 1.0985, 1.0995
        elif t == ORB_D + BAR:
            if breakout_side == "long":
                o, h, l, c = 1.0995, 1.1008, 1.0990, 1.1005
            else:
                o, h, l, c = 1.0990, 1.0992, 1.0970, 1.0965
        elif t == ORB_D + 2 * BAR:  # entry bar: open is the fill
            if breakout_side == "long":
                if gap_stop:
                    o, h, l, c = 1.0970, 1.0975, 1.0960, 1.0972
                elif both:
                    o, h, l, c = 1.1010, 1.1200, 1.0900, 1.1025
                else:
                    o, h, l, c = 1.1010, 1.1028, 1.1000, 1.1025
            else:
                if gap_stop:
                    o, h, l, c = 1.1020, 1.1030, 1.1012, 1.1018
                elif both:
                    o, h, l, c = 1.0968, 1.1100, 1.0850, 1.0952
                else:
                    o, h, l, c = 1.0968, 1.0972, 1.0950, 1.0952
        elif t > ORB_D + 2 * BAR:
            if breakout_side == "short":
                o, h, l, c = 1.0968, 1.0972, 1.0950, 1.0952
            else:
                o, h, l, c = 1.1010, 1.1028, 1.1000, 1.1025
        bars.append({"t": t, "o": o, "h": h, "l": l, "c": c})
        t += BAR
    return bars


def orb_series(bars):
    return series_of(bars, key="EURUSD", label="EUR/USD", pair="EUR/USD", spread_pips=0.8)


def orb_params(**kw):
    p = dict(bt_engine.ORB_DEFAULT_PARAMS)
    p["band_candle_minutes"] = 15
    p.update(kw)
    return p


# ---------------------------------------------------------------------------
# Core hand-built trade per rule
# ---------------------------------------------------------------------------

class CoreRuleFixtures(unittest.TestCase):
    def assert_parity(self, series, params, kind="simulate", start=0, end=10 ** 12):
        py = (bt_engine.simulate_orb(series, params, start, end) if kind == "orb"
              else bt_engine.simulate(series, params, start, end))
        js = js_simulate(series, params, start, end, kind)
        self.assertEqual(len(py["trades"]), len(js["trades"]))
        for a, b in zip(py["trades"], js["trades"]):
            for k in TRADE_KEYS:
                if k in a or k in b:
                    same_numbers(self, a.get(k), b.get(k), f"trade.{k}")
        # Stats, excluding free-text skip notes if any, must match numerically.
        same_numbers(self, py["stats"], js["stats"], "stats")
        return py, js

    def test_trend_hand_built_trade_and_parity(self):
        bars = make_bars(trend_rows())
        series = series_of(bars)
        # Signal: bar 11 close 105.0 > prior high 102.0 and above rising 5-day MA.
        # Entry: bar 12 open 105.0, +0.0155% slippage = 105.016275.
        # Stop: 5% below entry = 99.76546125. Bar 13 low 98 hits it; fill
        # stop - slippage = 99.76546125 * (1 - 0.000155) = 99.74999760...
        # Qty = 1% * 10000 / [ (entry - stop fill) + entry*0.1% + stop fill*0.1% ]
        #     = 100 / 5.470921... = 18.27804822 (rounded down to 8 decimals).
        entry_open = 105.0
        entry = entry_open * (1.0 + 0.000155)
        stop = entry * 0.95
        stop_fill = stop * (1.0 - 0.000155)
        paper = paper_long_trade(entry_open, stop, stop_fill)
        approx(self, paper["entry"], 105.016275, 9)
        approx(self, paper["qty"], 18.27804822, 8)
        approx(self, paper["pnl"], -100.0, 5)  # risk is exactly 1% of 10,000
        res, _ = self.assert_parity(series, TREND_PARAMS)
        self.assertEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        check_trade(self, t, paper, bars[12], 12, bars[13], "stop", stop)
        self.assertNotEqual(t["entry_price"], 105.0)  # never the signal close
        self.assertEqual(t["entry_t"], bars[12]["t"])
        self.assertEqual(t["entry_t"], bars[11]["t"] + DAY)
        approx(self, t["fees"], paper["fees"], 8)

    def test_volume_breakout_hand_built_trade_and_parity(self):
        bars = make_bars(VOL_ROWS, vols=VOLUMES)
        series = series_of(bars)
        # Signal bar 8: close 105.0 > prior high, volume 300 > 1.5 * avg(5)=210.
        # Entry bar 9 open 105.5 -> fill 105.5163525; 5% stop 100.240534875.
        # Bar 10 low 98 crosses stop; fill 100.22499759...
        entry = 105.5 * (1.0 + 0.000155)
        stop = entry * 0.95
        paper = paper_long_trade(105.5, stop, stop * (1.0 - 0.000155))
        res, _ = self.assert_parity(series, VOLUME_PARAMS)
        self.assertEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        check_trade(self, t, paper, bars[9], 9, bars[10], "stop", stop)
        self.assertEqual(t["entry_t"], bars[8]["t"] + DAY)

    def test_fifty_ema_hand_built_trade_and_parity(self):
        bars = make_bars(fifty_rows())
        series = series_of(bars)
        # Breakout at 52, two-bar pullback (line 104.8, low 99.5), trigger at
        # 55 close 105.5. Entry bar 56 open 106.0 -> fill 106.01643.
        # Stop = pullback low 99.5; bar 57 low 98 hits stop; fill 99.4845775.
        entry = 106.0 * (1.0 + 0.000155)
        paper = paper_long_trade(106.0, 99.5, 99.5 * (1.0 - 0.000155))
        res, _ = self.assert_parity(series, FIFTY_PARAMS)
        self.assertEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        check_trade(self, t, paper, bars[56], 56, bars[57], "stop", 99.5)
        self.assertEqual(t["entry_t"], bars[55]["t"] + DAY)

    def test_pinbar_hand_built_trade_and_parity(self):
        bars = pinbar_bars()
        series = series_of(bars)
        # Signal bar 220: bullish pin at swing low 141.0. ATR(14) ending at bar
        # 220 is the plain mean of true ranges 207..220. Stop = 141.0 - 0.25*ATR.
        trs = []
        for i in range(207, 221):
            h, l, pc = bars[i]["h"], bars[i]["l"], bars[i - 1]["c"]
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        atr = sum(trs) / 14.0
        stop = 141.0 - 0.25 * atr
        approx(self, stop, 140.56607142857143, 8)
        entry_open = bars[221]["o"]  # 144.2
        paper = paper_long_trade(entry_open, stop, stop * (1.0 - 0.000155))
        res, _ = self.assert_parity(series, PINBAR_PARAMS)
        self.assertEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        check_trade(self, t, paper, bars[221], 221, bars[231], "stop", stop)
        self.assertEqual(t["entry_t"], bars[220]["t"] + DAY)

    def test_orb_hand_built_trade_and_parity(self):
        bars = orb_bars()
        series = orb_series(bars)
        # Band high 1.1000, low 1.0980. First bar close 1.0995 inside; next bar
        # closes 1.1005 > band -> signal. Fill at the NEXT bar open 1.1010:
        # (1.1010 + 0.8 pip) * 1.0005 = 1.10163054.
        # Stop is band low 1.0980; exit at day close 1.1025 * 0.9995.
        spread = 0.8 * 0.0001
        entry = (1.1010 + spread) * 1.0005
        stop = 1.0980
        stop_fill = stop * 0.9995
        loss_unit = entry - stop_fill
        qty = floor8(min(100.0 / loss_unit, floor8(10000.0 / entry)))
        exit_fill = 1.1025 * 0.9995
        pnl = qty * (exit_fill - entry)
        paper = {"entry": entry, "exit": exit_fill, "qty": qty, "pnl": pnl,
                 "fees": None}
        res, _ = self.assert_parity(series, orb_params(), kind="orb",
                                    start=ORB_D - 3600, end=ORB_D + DAY)
        self.assertEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        # ORB_START is 10h (40 bars) before D; D is bar 40, entry is bar 42.
        check_trade(self, t, paper, bars[42], 42, bars[-1], "day_close", stop)
        self.assertEqual(t["entry_t"], ORB_D + 2 * BAR)
        self.assertEqual(t["entry_t"], ORB_D + BAR + BAR)
        approx(self, qty, 9077.45349906, 8)




# ---------------------------------------------------------------------------
# JS calculator bridge (same calculator the page uses)
# ---------------------------------------------------------------------------

def js_calc_trade(**opts):
    script = ("const pc=require('./docs/loss-calculator.js');"
              "const o=JSON.parse(require('fs').readFileSync(0,'utf8'));"
              "process.stdout.write(JSON.stringify(pc.calcTrade(o)));")
    proc = subprocess.run([NODE, "-e", script], input=json.dumps(opts), text=True,
                          capture_output=True, cwd=ROOT)
    if proc.returncode != 0:
        raise AssertionError("node calculator failed: " + proc.stderr[-2000:])
    return json.loads(proc.stdout)


def paper_short_trade(entry_open, stop, exit_fill, cash=10000.0, risk_pct=0.01,
                      fee=0.001, slip=0.000155, borrow_days=0.0, rate=0.0003,
                      leverage=1.0):
    entry = entry_open * (1.0 - slip)
    planned = cash * min(risk_pct, 0.01)
    stop_fill = stop * (1.0 + slip)
    loss_unit = (stop_fill - entry) + entry * fee + stop_fill * fee
    qty_risk = planned / loss_unit
    max_notional = cash / (1.0 / leverage + fee)
    notional = min(qty_risk * entry, max_notional)
    qty = floor8(notional / entry)
    notional = qty * entry
    fees = qty * entry * fee + qty * exit_fill * fee
    borrow = notional * rate * borrow_days
    pnl = qty * (entry - exit_fill) - fees - borrow
    return {"entry": entry, "qty": qty, "exit": exit_fill, "fees": fees,
            "borrow": borrow, "pnl": pnl, "notional": notional}


class StopLossTests(unittest.TestCase):
    def test_gap_through_stop_fills_at_open_worse_than_stop_every_rule(self):
        # trend: gap open 98 below stop 99.765 -> fill 98*(1-slip), worse than stop fill.
        bars = make_bars(trend_rows(gap_stop=True))
        res = bt_engine.simulate(series_of(bars), TREND_PARAMS)
        entry = 105.0 * (1.0 + 0.000155)
        stop = entry * 0.95
        exit_fill = 98.0 * (1.0 - 0.000155)
        paper = paper_long_trade(105.0, stop, exit_fill)
        approx(self, res["trades"][0]["exit_price"], exit_fill, 9)
        self.assertLess(exit_fill, stop * (1.0 - 0.000155))
        check_trade(self, res["trades"][0], paper, bars[12], 12, bars[13], "stop_gap", stop)
        js = js_simulate(series_of(bars), TREND_PARAMS)
        approx(self, js["trades"][0]["exit_price"], exit_fill, 9)

        # volume-breakout: same gap at bar 10.
        rows = list(VOL_ROWS)
        rows[10] = (98.0, 98.5, 97.0, 98.2)
        vbars = make_bars(rows, vols=VOLUMES)
        vres = bt_engine.simulate(series_of(vbars), VOLUME_PARAMS)
        vstop = 105.5 * (1.0 + 0.000155) * 0.95
        vexit = 98.0 * (1.0 - 0.000155)
        vpaper = paper_long_trade(105.5, vstop, vexit)
        check_trade(self, vres["trades"][0], vpaper, vbars[9], 9, vbars[10], "stop_gap", vstop)
        js = js_simulate(series_of(vbars), VOLUME_PARAMS)
        approx(self, js["trades"][0]["exit_price"], vexit, 9)

        # fifty-ema: pullback low stop 99.5, bar 57 gaps open 98.
        frows = fifty_rows()
        frows[57] = (98.0, 98.5, 97.0, 98.2)
        fbars = make_bars(frows)
        fres = bt_engine.simulate(series_of(fbars), FIFTY_PARAMS)
        fexit = 98.0 * (1.0 - 0.000155)
        fpaper = paper_long_trade(106.0, 99.5, fexit)
        check_trade(self, fres["trades"][0], fpaper, fbars[56], 56, fbars[57], "stop_gap", 99.5)
        js = js_simulate(series_of(fbars), FIFTY_PARAMS)
        approx(self, js["trades"][0]["exit_price"], fexit, 9)

        # pinbar: stop 141 - 0.25*ATR; bar 231 gaps open 130 below it.
        pbars = pinbar_bars()
        pbars[231].update({"o": 130.0, "h": 130.5, "l": 129.0, "c": 129.5})
        trs = []
        for i in range(207, 221):
            h, l, pc = pbars[i]["h"], pbars[i]["l"], pbars[i - 1]["c"]
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        pstop = 141.0 - 0.25 * (sum(trs) / 14.0)
        pexit = 130.0 * (1.0 - 0.000155)
        ppaper = paper_long_trade(pbars[221]["o"], pstop, pexit)
        pres = bt_engine.simulate(series_of(pbars), PINBAR_PARAMS)
        check_trade(self, pres["trades"][0], ppaper, pbars[221], 221, pbars[231], "stop_gap", pstop)
        js = js_simulate(series_of(pbars), PINBAR_PARAMS)
        approx(self, js["trades"][0]["exit_price"], pexit, 9)

        # ORB: entry bar 42 at open 1.1010; the NEXT bar (43) gaps open 1.0970
        # below the band-low stop 1.0980 -> fills at that worse open.
        obars = orb_bars()
        for b in obars:
            if b["t"] == ORB_D + 3 * BAR:
                b.update({"o": 1.0970, "h": 1.0975, "l": 1.0960, "c": 1.0972})
        oseries = orb_series(obars)
        ores = bt_engine.simulate_orb(oseries, orb_params(), ORB_D - 3600, ORB_D + DAY)
        oentry = (1.1010 + 0.00008) * 1.0005
        oexit = 1.0970 * 0.9995
        ostop = 1.0980
        oloss = oentry - ostop * 0.9995
        oqty = floor8(min(100.0 / oloss, floor8(10000.0 / oentry)))
        self.assertEqual(ores["trades"][0]["exit_kind"], "stop_gap")
        self.assertEqual(ores["trades"][0]["entry_t"], ORB_D + 2 * BAR)
        self.assertEqual(ores["trades"][0]["exit_t"], ORB_D + 3 * BAR)
        approx(self, ores["trades"][0]["exit_price"], oexit, 9)
        self.assertLess(oexit, ostop * 0.9995)
        approx(self, ores["trades"][0]["qty"], oqty, 8)
        js = js_simulate(oseries, orb_params(), ORB_D - 3600, ORB_D + DAY, kind="orb")
        approx(self, js["trades"][0]["exit_price"], oexit, 9)

    def test_stop_equal_to_entry_is_refused_and_no_stop_means_nothing(self):
        p = {"stop_mode": "pct", "stop_value": 0.0}
        self.assertIsNone(rules.stop_for(p, 100.0, 1.0))
        self.assertIsNone(rules.stop_for({"stop_mode": "atr", "stop_value": 1.5}, 100.0, 0.0))
        py = ledger.calc_trade(10000, 10000, 100.0, 100.0, fee_rate=0.001,
                               side="long", leverage=1, leverage_max=1, risk_mode="pct",
                               risk_value=0.01, exit_slippage=0.000155, exit_fee_rate=0.001)
        self.assertTrue(py["skip"])
        self.assertEqual(py["skip_code"], "invalid_stop")
        js = js_calc_trade(equity=10000, cash=10000, entry=100.0, stop=100.0,
                           feeRate=0.001, side="long", leverage=1, leverageMax=1,
                           riskMode="pct", riskValue=0.01, exitSlippage=0.000155,
                           exitFeeRate=0.001)
        self.assertTrue(js["skip"])
        self.assertEqual(js["skip_code"], "invalid_stop")
        # No recorded stop -> the exit plan shows no stop line and no stop number.
        plan = rules.exit_plan({"exit_ma": 10}, side="long", timeframe="15m", stop=None, entry=100.0)
        self.assertEqual(plan["stop_line"], "stop not set yet")
        self.assertNotIn("stop at", plan["text"])
        self.assertIsNone(plan["break_even_price"])
        # Every trade produced by every engine carries a real stop; there is no stop exit without one.
        for res in (bt_engine.simulate(series_of(make_bars(trend_rows())), TREND_PARAMS),
                    bt_engine.simulate(series_of(make_bars(fifty_rows())), FIFTY_PARAMS)):
            for t in res["trades"]:
                self.assertIsNotNone(t["stop"])
                self.assertGreater(t["stop"], 0)
                self.assertNotEqual(t["stop"], t["entry_price"])

    def test_long_and_short_are_mirrored_at_zero_cost(self):
        # Same entry 105. Long stop 5% below (99.75), short stop 5% above (110.25).
        long_rows = [(95.0, 95.5, 94.5, 95.2) for _ in range(11)]
        long_rows += [(99.0, 104.0, 98.5, 104.0), (105.0, 106.0, 104.0, 104.5),
                      (104.5, 105.0, 99.0, 99.0), (99.0, 99.5, 98.0, 98.5)]
        short_rows = [(115.0, 115.5, 114.5, 114.8) for _ in range(11)]
        short_rows += [(111.0, 111.5, 106.0, 106.0), (105.0, 106.0, 104.0, 105.5),
                       (105.5, 111.0, 105.0, 111.0), (111.0, 112.0, 110.5, 111.5)]
        params = dict(TREND_PARAMS, fee=0.0, slippage=0.0, allow_shorts=True,
                      starting_balance=10000.0, risk_pct=0.01)
        lres = bt_engine.simulate(series_of(make_bars(long_rows)), params)
        sres = bt_engine.simulate(series_of(make_bars(short_rows)), params)
        lt, st = lres["trades"][0], sres["trades"][0]
        self.assertEqual((lt["side"], st["side"]), ("long", "short"))
        approx(self, lt["entry_price"], 105.0, 9)
        approx(self, st["entry_price"], 105.0, 9)
        approx(self, 105.0 - lt["stop"], 5.25, 9)
        approx(self, st["stop"] - 105.0, 5.25, 9)
        approx(self, lt["exit_price"], 99.75, 9)
        approx(self, st["exit_price"], 110.25, 9)
        approx(self, lt["exit_price"] + st["exit_price"], 210.0, 9)
        self.assertEqual((lt["exit_kind"], st["exit_kind"]), ("stop", "stop"))
        approx(self, lt["qty"], st["qty"], 8)
        approx(self, lt["pnl"], -100.0, 6)
        # Short also pays one day of paper borrow at 0.03% of notional.
        borrow = st["notional"] * 0.0003
        approx(self, st["borrow"], borrow, 8)
        approx(self, st["pnl"], -100.0 - borrow, 6)
        js_l = js_simulate(series_of(make_bars(long_rows)), params)
        js_s = js_simulate(series_of(make_bars(short_rows)), params)
        approx(self, js_l["trades"][0]["exit_price"], 99.75, 9)
        approx(self, js_s["trades"][0]["exit_price"], 110.25, 9)
        approx(self, js_s["trades"][0]["borrow"], borrow, 8)


def orbs_t(bars, t):
    return t  # timestamps are the session grid; helper documents intent


class TakeProfitTests(unittest.TestCase):
    def _trend_tp_bars(self, stop_hit_too):
        rows = list(trend_rows())
        rows[12] = (105.0, 114.0, (99.0 if stop_hit_too else 104.0), 104.5)
        rows[13] = (108.0, 109.0, 107.0, 108.5)
        return make_bars(rows)

    def test_trend_take_profit_fills_next_open_and_stop_wins_same_candle(self):
        # take_profit_r=1: target = entry + 1*(entry-stop) = 105.016275+5.25081375 = 110.26708875.
        params = dict(TREND_PARAMS, take_profit_r=1.0)
        bars = self._trend_tp_bars(False)
        res = bt_engine.simulate(series_of(bars), params)
        t = res["trades"][0]
        entry = 105.0 * (1.0 + 0.000155)
        stop = entry * 0.95
        target = entry + 1.0 * (entry - stop)
        approx(self, t["target"], target, 8)
        self.assertEqual(t["exit_kind"], "take_profit")
        self.assertEqual(t["exit_t"], bars[13]["t"])  # next open after target candle
        approx(self, t["exit_price"], 108.0 * (1.0 - 0.000155), 9)
        paper = paper_long_trade(105.0, stop, 108.0 * (1.0 - 0.000155))
        check_trade(self, t, paper, bars[12], 12, bars[13], "take_profit", stop, target)
        js = js_simulate(series_of(bars), params)
        approx(self, js["trades"][0]["exit_price"], 108.0 * (1.0 - 0.000155), 9)

        # Same candle touches both stop (low 99 <= 99.765) and target (high 114): stop first.
        both = self._trend_tp_bars(True)
        res2 = bt_engine.simulate(series_of(both), params)
        t2 = res2["trades"][0]
        self.assertEqual(t2["exit_kind"], "stop")  # conservative: stop checked first
        approx(self, t2["exit_price"], stop * (1.0 - 0.000155), 9)
        js2 = js_simulate(series_of(both), params)
        self.assertEqual(js2["trades"][0]["exit_kind"], "stop")

    def test_fifty_take_profit_fills_next_open_and_stop_wins_same_candle(self):
        params = dict(FIFTY_PARAMS, exit_mode="take_profit_1.5")
        rows = fifty_rows()
        rows[56] = (106.0, 120.0, 104.0, 104.5)   # target touched, stop safe
        rows[57] = (108.0, 109.0, 107.0, 108.5)
        bars = make_bars(rows)
        res = bt_engine.simulate(series_of(bars), params)
        t = res["trades"][0]
        entry = 106.0 * (1.0 + 0.000155)
        target = entry + 1.5 * (entry - 99.5)
        approx(self, t["target"], target, 8)
        self.assertEqual(t["exit_kind"], "take_profit")
        self.assertEqual(t["exit_t"], bars[57]["t"])
        approx(self, t["exit_price"], 108.0 * (1.0 - 0.000155), 9)
        paper = paper_long_trade(106.0, 99.5, 108.0 * (1.0 - 0.000155))
        check_trade(self, t, paper, bars[56], 56, bars[57], "take_profit", 99.5, target)
        js = js_simulate(series_of(bars), params)
        self.assertEqual(js["trades"][0]["exit_kind"], "take_profit")

        rows2 = fifty_rows()
        rows2[56] = (106.0, 120.0, 98.0, 99.0)    # stops (99.5) and target (118+) both touched
        bars2 = make_bars(rows2)
        res2 = bt_engine.simulate(series_of(bars2), params)
        t2 = res2["trades"][0]
        self.assertEqual(t2["exit_kind"], "stop")
        approx(self, t2["exit_price"], 99.5 * (1.0 - 0.000155), 9)
        js2 = js_simulate(series_of(bars2), params)
        self.assertEqual(js2["trades"][0]["exit_kind"], "stop")

    def test_orb_target_and_stop_first_conservative(self):
        # Target 2R: risk = entry - stop*(1-slip); target bid = (entry + 2*loss)/(1-slip).
        slip = 0.0005
        entry = (1.1010 + 0.00008) * 1.0005
        stop = 1.0980
        loss = entry - stop * (1.0 - slip)
        target_bid = (entry + 2.0 * loss) / (1.0 - slip)
        # Entry bar high reaches target; low stays above stop.
        bars = orb_bars()
        for b in bars:
            if b["t"] == ORB_D + 2 * BAR:
                b.update({"o": 1.1010, "h": 1.1200, "l": 1.1000, "c": 1.1025})
        res = bt_engine.simulate_orb(orb_series(bars), orb_params(exit_mode="target_2"),
                                     ORB_D - 3600, ORB_D + DAY)
        t = res["trades"][0]
        self.assertEqual(t["exit_kind"], "target")
        self.assertEqual(t["exit_t"], ORB_D + 2 * BAR)
        self.assertEqual(t["exit_t"], t["entry_t"])
        approx(self, t["exit_price"], target_bid * (1.0 - slip), 9)
        js = js_simulate(orb_series(bars), orb_params(exit_mode="target_2"),
                         ORB_D - 3600, ORB_D + DAY, kind="orb")
        approx(self, js["trades"][0]["exit_price"], target_bid * (1.0 - slip), 9)

        # Same candle touches both stop (low 1.09) and target (high 1.12): stop first.
        bars2 = orb_bars(both=True)
        res2 = bt_engine.simulate_orb(orb_series(bars2), orb_params(exit_mode="target_2"),
                                      ORB_D - 3600, ORB_D + DAY)
        t2 = res2["trades"][0]
        self.assertEqual(t2["exit_kind"], "stop")
        approx(self, t2["exit_price"], stop * (1.0 - slip), 9)
        js2 = js_simulate(orb_series(bars2), orb_params(exit_mode="target_2"),
                          ORB_D - 3600, ORB_D + DAY, kind="orb")
        self.assertEqual(js2["trades"][0]["exit_kind"], "stop")

    def test_pinbar_has_no_take_profit_and_break_even_plan_is_words_only(self):
        pbars = pinbar_bars()
        res = bt_engine.simulate(series_of(pbars), PINBAR_PARAMS)
        self.assertIsNone(res["trades"][0]["target"])
        # Break-even/trailing is shown in the exit plan; the engines do not move a stop.
        plan = rules.exit_plan({"exit_ma": 20}, side="long", stop=95.0, entry=100.0,
                               fee_rate=0.001, take_profit_r=2.0, break_even=True,
                               trail_atr=1.5)
        self.assertIn("stop moves to 100.20 once the gain covers fees", plan["text"])
        self.assertIn("take profit at 2R (110.00)", plan["text"])
        approx(self, plan["break_even_price"], 100.0 * 1.002, 9)
        for t in res["trades"]:
            self.assertAlmostEqual(t["stop"], 141.0 - 0.25 * (
                sum(max(pbars[i]["h"] - pbars[i]["l"],
                        abs(pbars[i]["h"] - pbars[i - 1]["c"]),
                        abs(pbars[i]["l"] - pbars[i - 1]["c"])) for i in range(207, 221)) / 14.0), places=8)

class PositionSizingTests(unittest.TestCase):
    def test_leverage_ceiling_caps_size_not_risk(self):
        # 0.01% stop with 2x: risk sizing wants ~$45.8k notional, but cash at 2x
        # plus fee only supports cash/(1/2+0.001) = $19,960.08 notional.
        params = dict(TREND_PARAMS, stop_value=0.0001, leverage=2.0, leverage_max=2.0)
        bars = make_bars(trend_rows())
        res = bt_engine.simulate(series_of(bars), params)
        t = res["trades"][0]
        entry = 105.0 * (1.0 + 0.000155)
        cap_notional = 10000.0 / (1.0 / 2.0 + 0.001)
        cap_qty = floor8(cap_notional / entry)
        approx(self, t["qty"], cap_qty, 8)
        approx(self, t["notional"], cap_qty * entry, 6)
        self.assertEqual(t["leverage"], 2.0)
        self.assertLess(t["notional"], 20000.0)  # capped by 2x cash ceiling
        self.assertLessEqual(t["calculator"]["risk_after"], 100.0 + 1e-6)
        js = js_simulate(series_of(bars), params)
        approx(self, js["trades"][0]["qty"], cap_qty, 8)
        self.assertEqual(js["trades"][0]["leverage"], 2.0)

    def test_liquidation_gap_caps_leverage_with_bracket(self):
        # BTC/USD bracket MMR 0.4%, 5% stop, 20x asked: leverage must fall to
        # floor(1/(1.6*0.05 + 0.004)*100)/100 = 11.90 so liquidation sits at
        # least 1.6 stop distances away.
        params = dict(TREND_PARAMS, stop_value=0.05, leverage=20.0, leverage_max=20.0)
        bars = make_bars(trend_rows())
        s = series_of(bars, key="BTCUSD", label="BTC/USD", pair="BTC/USD")
        res = bt_engine.simulate(s, params)
        t = res["trades"][0]
        c = t["calculator"]
        self.assertTrue(c["liq_capped"])
        self.assertEqual(c["leverage_used"], 11.9)
        self.assertEqual(t["leverage"], 11.9)
        self.assertLess(c["liquidation_price"], t["stop"])
        gap = t["entry_price"] - c["liquidation_price"]
        self.assertGreaterEqual(gap, 1.6 * abs(t["entry_price"] - t["stop"]) - 1e-6)
        self.assertLessEqual(c["risk_after"], 100.0 + 1e-6)
        # One day of funding on the borrowed part is charged on top of the stop loss.
        funding = (t["notional"] - t["margin"]) * 0.08 * DAY / (365.0 * DAY)
        approx(self, t["funding"], funding, 8)
        approx(self, t["pnl"], -c["risk_after"] - funding, 5)
        js = js_simulate(s, params)
        jt = js["trades"][0]
        self.assertTrue(jt["calculator"]["liq_capped"])
        self.assertEqual(jt["calculator"]["leverage_used"], 11.9)
        approx(self, jt["funding"], funding, 8)

    def test_quantity_rounds_down_and_price_is_not_rounded(self):
        rows = list(trend_rows())
        rows[12] = (100.123456789, 101.0, 99.0, 100.5)
        rows[13] = (100.5, 101.0, 90.0, 90.5)
        bars = make_bars(rows)
        params = dict(TREND_PARAMS, leverage=1.0, leverage_max=1.0)
        res = bt_engine.simulate(series_of(bars), params)
        t = res["trades"][0]
        entry = 100.123456789 * (1.0 + 0.000155)
        stop = entry * 0.95
        exit_fill = stop * (1.0 - 0.000155)
        paper = paper_long_trade(100.123456789, stop, exit_fill)
        # price keeps full precision; qty is floored to 8 decimals.
        self.assertNotEqual(t["entry_price"], round(t["entry_price"], 2))
        approx(self, t["entry_price"], entry, 9)
        approx(self, t["qty"], paper["qty"], 9)
        self.assertEqual(t["qty"], math.floor(paper["qty"] * 1e8) / 1e8)
        js = js_simulate(series_of(bars), params)
        approx(self, js["trades"][0]["entry_price"], entry, 9)
        approx(self, js["trades"][0]["qty"], paper["qty"], 9)

    def test_smallest_unit_and_zero_size_are_labelled(self):
        # Scale the fixture so risk/qty lands on the smallest whole unit (1e-8).
        small_rows = [(o * 1e4, h * 1e4, l * 1e4, c * 1e4) for o, h, l, c in trend_rows()]
        p = dict(TREND_PARAMS, starting_balance=10.0, risk_pct=0.0001)
        bars = make_bars(small_rows)
        res = bt_engine.simulate(series_of(bars), p)
        self.assertEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        entry = bars[12]["o"] * (1.0 + 0.000155)
        stop = entry * 0.95
        stop_fill = stop * (1.0 - 0.000155)
        loss_unit = (entry - stop_fill) + entry * 0.001 + stop_fill * 0.001
        want_qty = floor8((10.0 * 0.0001 / loss_unit) * entry / entry)
        self.assertEqual(want_qty, 1e-8)
        approx(self, t["qty"], 1e-8, 10)
        js = js_simulate(series_of(bars), p)
        approx(self, js["trades"][0]["qty"], 1e-8, 10)

        # 100x larger price again: even 1e-8 units would exceed the risk -> no trade.
        zero_rows = [(o * 1e6, h * 1e6, l * 1e6, c * 1e6) for o, h, l, c in trend_rows()]
        zbars = make_bars(zero_rows)
        zres = bt_engine.simulate(series_of(zbars), p)
        self.assertEqual(zres["trades"], [])
        zjs = js_simulate(series_of(zbars), p)
        self.assertEqual(zjs["trades"], [])
        calc = ledger.calc_trade(10.0, 10.0, zbars[12]["o"] * (1 + 0.000155),
                                 zbars[12]["o"] * (1 + 0.000155) * 0.95, fee_rate=0.001,
                                 side="long", leverage=1.0, leverage_max=1.0,
                                 risk_mode="pct", risk_value=0.0001,
                                 exit_slippage=0.000155, exit_fee_rate=0.001)
        self.assertTrue(calc["skip"])
        self.assertEqual(calc["skip_code"], "min_unit")
        js_calc = js_calc_trade(equity=10.0, cash=10.0,
                                entry=zbars[12]["o"] * (1 + 0.000155),
                                stop=zbars[12]["o"] * (1 + 0.000155) * 0.95,
                                feeRate=0.001, side="long", leverage=1.0, leverageMax=1.0,
                                riskMode="pct", riskValue=0.0001, exitSlippage=0.000155,
                                exitFeeRate=0.001)
        self.assertTrue(js_calc["skip"])
        self.assertEqual(js_calc["skip_code"], "min_unit")

        # Cash too small for one whole unit is a different reason: margin_short.
        py_m = ledger.calc_trade(10000.0, 1e-7, 100.0, 95.0, fee_rate=0.001, side="long",
                                 leverage=1.0, leverage_max=1.0, risk_mode="pct",
                                 risk_value=0.01, exit_slippage=0.000155, exit_fee_rate=0.001)
        self.assertEqual(py_m["skip_code"], "margin_short")
        js_m = js_calc_trade(equity=10000.0, cash=1e-7, entry=100.0, stop=95.0, feeRate=0.001,
                             side="long", leverage=1.0, leverageMax=1.0, riskMode="pct",
                             riskValue=0.01, exitSlippage=0.000155, exitFeeRate=0.001)
        self.assertEqual(js_m["skip_code"], "margin_short")


class RunningCostsTests(unittest.TestCase):
    def test_short_borrow_per_day_and_parity(self):
        # Mirror the trend fixture around 200; hold a short two days before stop.
        orig = []
        for i in range(11):
            o = 100.0 + i * 0.01
            orig.append((o, o + 0.5, o - 0.5, o + 0.2))
        orig.append((102.10, 106.0, 102.0, 105.0))   # 11 short signal
        orig.append((105.0, 105.8, 104.0, 104.5))    # 12 entry open 95
        orig.append((103.5, 104.0, 103.0, 103.8))    # 13 hold (no stop)
        orig.append((104.5, 105.0, 98.0, 99.0))      # 14 high 102 hits short stop
        mirror = [(200.0 - o, 200.0 - l, 200.0 - h, 200.0 - c) for o, h, l, c in orig]
        bars = make_bars(mirror)
        params = dict(TREND_PARAMS, allow_shorts=True)
        res = bt_engine.simulate(series_of(bars), params)
        self.assertEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        self.assertEqual(t["side"], "short")
        self.assertEqual(t["entry_i"], 12)
        self.assertEqual(t["exit_i"], 14)  # two daily accruals
        entry = bars[12]["o"] * (1.0 - 0.000155)
        stop = entry * 1.05
        exit_fill = stop * (1.0 + 0.000155)
        paper = paper_short_trade(bars[12]["o"], stop, exit_fill, borrow_days=2.0)
        self.assertEqual(paper["entry"], entry)
        approx(self, t["entry_price"], entry, 9)
        approx(self, t["stop"], stop, 9)
        approx(self, t["exit_price"], exit_fill, 9)
        approx(self, t["qty"], paper["qty"], 8)
        approx(self, t["fees"], paper["fees"], 8)
        approx(self, t["borrow"], paper["borrow"], 8)
        self.assertGreater(t["borrow"], 0.0)
        approx(self, t["borrow"], t["notional"] * 0.0003 * 2.0, 8)
        approx(self, t["pnl"], paper["pnl"], 6)
        js = js_simulate(series_of(bars), params)
        jt = js["trades"][0]
        approx(self, jt["borrow"], paper["borrow"], 8)
        approx(self, jt["pnl"], paper["pnl"], 6)

    def test_one_position_per_pair_no_pyramiding(self):
        rows = list(trend_rows())
        rows[13] = (105.0, 111.0, 104.5, 110.5)  # fresh breakout while position is open
        rows.append((110.5, 111.0, 109.0, 109.5))
        # Stop is not hit on bar 13; make bar 14 gap down through stop 99.765.
        rows[14] = (95.0, 95.5, 94.0, 94.5)
        bars = make_bars(rows)
        res = bt_engine.simulate(series_of(bars), TREND_PARAMS)
        self.assertEqual(len(res["trades"]), 1)
        self.assertEqual(res["trades"][0]["entry_i"], 12)
        self.assertEqual(res["trades"][0]["exit_i"], 14)
        self.assertEqual(res["trades"][0]["exit_kind"], "stop_gap")
        js = js_simulate(series_of(bars), TREND_PARAMS)
        self.assertEqual(len(js["trades"]), 1)

    def test_orb_no_reentry_after_stop_same_day(self):
        bars = orb_bars()
        for b in bars:
            if b["t"] == ORB_D + 2 * BAR:  # entry bar low crosses the band-low stop
                b["l"] = 1.0970
            if b["t"] > ORB_D + 2 * BAR:   # later bars break out again
                b.update({"o": 1.1010, "h": 1.1035, "l": 1.1000, "c": 1.1030})
        res = bt_engine.simulate_orb(orb_series(bars), orb_params(),
                                     ORB_D - 3600, ORB_D + DAY)
        self.assertEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        self.assertEqual(t["exit_kind"], "stop")
        self.assertEqual(t["exit_t"], ORB_D + 2 * BAR)
        self.assertEqual(t["entry_t"] // DAY, t["exit_t"] // DAY)
        js = js_simulate(orb_series(bars), orb_params(), ORB_D - 3600, ORB_D + DAY, kind="orb")
        self.assertEqual(len(js["trades"]), 1)

    def test_warmup_bars_are_skipped_and_missing_candles_use_next_open(self):
        bars = make_bars(trend_rows())
        start_t = bars[11]["t"]  # bars 0..10 are warm-up only
        res = bt_engine.simulate(series_of(bars), TREND_PARAMS, start_t, 10 ** 12)
        self.assertEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        self.assertEqual(t["entry_t"], bars[12]["t"])
        self.assertGreaterEqual(t["entry_t"], start_t)
        self.assertGreaterEqual(res["curve"][0][0], start_t)
        self.assertEqual(res["stats"]["bars_in_range"], 4)  # bars 11..14
        # No entry can come from a warm-up bar.
        for tr in res["trades"]:
            self.assertGreaterEqual(tr["entry_i"], 11)

        # Missing entry candle (bar 12 removed): signal at 11 fills at bar 13 open 104.5.
        sparse = [b for i, b in enumerate(bars) if i != 12]
        sres = bt_engine.simulate(series_of(sparse), TREND_PARAMS)
        self.assertEqual(len(sres["trades"]), 1)
        st = sres["trades"][0]
        entry = 104.5 * (1.0 + 0.000155)
        stop = entry * 0.95
        exit_fill = stop * (1.0 - 0.000155)
        paper = paper_long_trade(104.5, stop, exit_fill)
        self.assertEqual(st["entry_t"], bars[13]["t"])
        self.assertEqual(st["exit_t"], bars[13]["t"])  # same bar low crosses stop
        approx(self, st["entry_price"], entry, 9)
        approx(self, st["qty"], paper["qty"], 8)
        js = js_simulate(series_of(sparse), TREND_PARAMS)
        self.assertEqual(js["trades"][0]["entry_t"], bars[13]["t"])
        approx(self, js["trades"][0]["entry_price"], entry, 9)

        # ORB missing next 15m candle: signal at D+BAR fills at D+3BAR open 1.1010.
        obars = [b for b in orb_bars() if b["t"] != ORB_D + 2 * BAR]
        ores = bt_engine.simulate_orb(orb_series(obars), orb_params(), ORB_D - 3600, ORB_D + DAY)
        self.assertEqual(len(ores["trades"]), 1)
        self.assertEqual(ores["trades"][0]["entry_t"], ORB_D + 3 * BAR)
        approx(self, ores["trades"][0]["entry_price"], (1.1010 + 0.00008) * 1.0005, 9)
        js = js_simulate(orb_series(obars), orb_params(), ORB_D - 3600, ORB_D + DAY, kind="orb")
        self.assertEqual(js["trades"][0]["entry_t"], ORB_D + 3 * BAR)

    def test_trend_break_exit_uses_closed_candle_boundary(self):
        rows = list(trend_rows())
        rows[13] = (104.5, 105.0, 103.0, 99.0)  # closes below 5-bar average; low > stop
        bars = make_bars(rows)
        entry = 105.0 * (1.0 + 0.000155)
        stop = entry * 0.95
        exit_fill = 99.0 * (1.0 - 0.000155)
        paper = paper_long_trade(105.0, stop, exit_fill)
        res = bt_engine.simulate(series_of(bars), TREND_PARAMS)
        self.assertEqual(len(res["trades"]), 1)
        t = res["trades"][0]
        self.assertEqual(t["exit_kind"], "trend_break")
        self.assertEqual(t["exit_t"], bars[13]["t"])
        self.assertEqual(t["exit_i"], 13)
        approx(self, t["exit_price"], exit_fill, 9)
        approx(self, t["pnl"], paper["pnl"], 6)
        js = js_simulate(series_of(bars), TREND_PARAMS)
        self.assertEqual(js["trades"][0]["exit_kind"], "trend_break")
        approx(self, js["trades"][0]["exit_price"], exit_fill, 9)


class OwnerStatsTests(unittest.TestCase):
    def test_longest_streak_avg_win_loss_and_worst_losing_days(self):
        # Exit-day buckets (UTC): day 1: -10, -5 (losing); day 2: -4 (losing);
        # day 3: +20 (winning); day 4: -3, -2 (losing). Longest losing streak 3,
        # worst run of losing days 2, avg win 20, avg loss 24/5=4.8.
        trades = [
            {"exit_t": 86400 * 1 + 10, "entry_t": 1, "pnl": -10.0},
            {"exit_t": 86400 * 1 + 20, "entry_t": 2, "pnl": -5.0},
            {"exit_t": 86400 * 2 + 10, "entry_t": 3, "pnl": -4.0},
            {"exit_t": 86400 * 3 + 10, "entry_t": 4, "pnl": 20.0},
            {"exit_t": 86400 * 4 + 10, "entry_t": 5, "pnl": -3.0},
            {"exit_t": 86400 * 4 + 20, "entry_t": 6, "pnl": -2.0},
        ]
        py = bt_engine.trade_extra_stats(trades)
        self.assertEqual(py["longest_losing_streak"], 3)
        self.assertEqual(py["worst_losing_days"], 2)
        approx(self, py["avg_win"], 20.0, 9)
        approx(self, py["avg_loss"], 4.8, 9)
        approx(self, py["avg_win_loss_ratio"], 20.0 / 4.8, 9)
        approx(self, py["avg_trade_usd"], -4.0 / 6.0, 9)
        script = ("const BT=require('./docs/backtest-engine.js');"
                  "const tr=JSON.parse(require('fs').readFileSync(0,'utf8'));"
                  "process.stdout.write(JSON.stringify(BT.tradeExtraStats(tr)));")
        js = json.loads(subprocess.run([NODE, "-e", script], input=json.dumps(trades),
                                       text=True, capture_output=True, cwd=ROOT, check=True).stdout)
        same_numbers(self, py, js, "extra")
        # Empty trades and all wins edge cases.
        empty = bt_engine.trade_extra_stats([])
        self.assertEqual(empty["longest_losing_streak"], 0)
        self.assertEqual(empty["worst_losing_days"], 0)
        self.assertIsNone(empty["avg_win_loss_ratio"])
        wins = bt_engine.trade_extra_stats([
            {"exit_t": 86400, "pnl": 5.0}, {"exit_t": 172800, "pnl": 5.0}])
        self.assertEqual(wins["longest_losing_streak"], 0)
        self.assertEqual(wins["avg_loss"], 0.0)
        self.assertIsNone(wins["avg_win_loss_ratio"])

    def test_every_rule_stats_include_owner_quality_fields(self):
        cases = [
            (series_of(make_bars(trend_rows())), TREND_PARAMS, "simulate"),
            (series_of(make_bars(VOL_ROWS, vols=VOLUMES)), VOLUME_PARAMS, "simulate"),
            (series_of(make_bars(fifty_rows())), FIFTY_PARAMS, "simulate"),
            (series_of(pinbar_bars()), PINBAR_PARAMS, "simulate"),
            (orb_series(orb_bars()), orb_params(), "orb"),
        ]
        fields = ("longest_losing_streak", "worst_losing_days", "avg_win",
                  "avg_loss", "avg_win_loss_ratio", "avg_trade_usd")
        for series, params, kind in cases:
            py = (bt_engine.simulate_orb(series, params, ORB_D - 3600, ORB_D + DAY)
                  if kind == "orb" else bt_engine.simulate(series, params))
            for f in fields:
                self.assertIn(f, py["stats"], f"{params['strategy']} missing {f}")
            losing = 1 if py["trades"] and py["trades"][0]["pnl"] <= 0 else 0
            self.assertEqual(py["stats"]["longest_losing_streak"], losing)
            self.assertEqual(py["stats"]["worst_losing_days"], losing)
            js = (js_simulate(series, params, ORB_D - 3600, ORB_D + DAY, kind="orb")
                  if kind == "orb" else js_simulate(series, params))
            for f in fields:
                self.assertIn(f, js["stats"], f"page {params['strategy']} missing {f}")
            same_numbers(self, py["stats"], js["stats"], params["strategy"])


# ---------------------------------------------------------------------------
# Real cached assets: one run per rule, Python == page
# ---------------------------------------------------------------------------

def _b64_u32(s):
    raw = base64.b64decode(s)
    return struct.unpack("<%dI" % (len(raw) // 4), raw)


def _b64_f32(s):
    raw = base64.b64decode(s)
    return struct.unpack("<%df" % (len(raw) // 4), raw)


def load_cached_series(name):
    path = os.path.join(ROOT, "docs", "data", "backtest", name + ".json")
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    n = d["n"]
    scale = 10.0 ** d["dec"]
    if d.get("t_mode") == "array":
        ts = list(_b64_u32(d["t"]))[:n]
    else:
        ts = [d["t0"] + i * d["step"] for i in range(n)]
        for k in range(0, len(d.get("overrides") or []), 2):
            ts[d["overrides"][k]] = d["overrides"][k + 1]
    co, ch, cl, cc = (_b64_u32(d[x]) for x in ("o", "h", "l", "c"))
    vols = _b64_f32(d["v"]) if d.get("v") else None
    bars = []
    for i in range(n):
        b = {"t": ts[i], "o": co[i] / scale, "h": ch[i] / scale,
             "l": cl[i] / scale, "c": cc[i] / scale}
        if vols:
            b["v"] = vols[i]
        bars.append(b)
    s = {"key": d["key"], "label": d["label"], "bars": bars}
    if d.get("spread_pips") is not None:
        s["spread_pips"] = d["spread_pips"]
    if d.get("pair"):
        s["pair"] = d["pair"]
    return s


class RealAssetParityTests(unittest.TestCase):
    def _check(self, series, params, start_t, end_t, kind="simulate"):
        py = (bt_engine.simulate_orb(series, params, start_t, end_t) if kind == "orb"
              else bt_engine.simulate(series, params, start_t, end_t))
        js = js_simulate(series, params, start_t, end_t, kind)
        self.assertGreater(py["stats"]["trades"], 0, params["strategy"] + " should trade")
        self.assertEqual(len(py["trades"]), len(js["trades"]))
        for a, b in zip(py["trades"], js["trades"]):
            for k in TRADE_KEYS:
                if k in a or k in b:
                    same_numbers(self, a.get(k), b.get(k), f"trade.{k}")
        same_numbers(self, py["stats"], js["stats"], "stats")
        for f in ("longest_losing_streak", "worst_losing_days", "avg_win",
                  "avg_loss", "avg_win_loss_ratio"):
            self.assertIn(f, py["stats"])
        return py

    def test_real_asset_run_every_rule(self):
        btc = load_cached_series("btc-1d")
        bars = btc["bars"]
        start_t = bars[-900]["t"]
        end_t = bars[-1]["t"]
        fee = 0.006  # Coinbase taker fee for these cached candles
        slip = 0.00003
        self._check([btc], {
            "strategy": "trend", "entry_ma": 50, "breakout": 20, "slope_lb": 5,
            "exit_ma": 50, "stop_mode": "atr", "stop_value": 2.0, "atr_period": 14,
            "fee": fee, "slippage": slip, "starting_balance": 10000.0, "risk_pct": 0.01,
        }, start_t, end_t)
        self._check([btc], {
            "strategy": "volume-breakout", "breakout": 20, "exit_ma": 20,
            "atr_period": 14, "volume_lookback": 20, "volume_factor": 1.5,
            "stop_mode": "atr", "stop_value": 2.0, "fee": fee, "slippage": slip,
            "starting_balance": 10000.0, "risk_pct": 0.01,
        }, start_t, end_t)
        self._check([btc], {
            "strategy": "pinbar", "pivot_n": 3, "wick_ratio": 2.0, "trend_ma": 20,
            "exit_ma": 20, "stop_atr": 0.25, "atr_period": 14, "fee": fee,
            "slippage": slip, "starting_balance": 10000.0, "risk_pct": 0.01,
            "allow_shorts": True,
        }, start_t, end_t)

        nvda = load_cached_series("nvda-1d")
        nb = nvda["bars"]
        self._check([nvda], {
            "strategy": "fifty-ema-breakout", "fresh_breakout": True, "pullback_n": 2,
            "pullback_test": "either", "stop_mode": "pullback_low", "exit_mode": "ema_break",
            "atr_period": 14, "fee": 0.001, "slippage": 0.000155,
            "starting_balance": 10000.0, "risk_pct": 0.01,
        }, nb[-700]["t"], nb[-1]["t"])

        eurusd = load_cached_series("eurusd-15m")
        eb = eurusd["bars"]
        p = orb_params(slippage=0.0005)
        self._check([eurusd], p, eb[-20000]["t"], eb[-1]["t"], kind="orb")


class PerSymbolSlippageTests(unittest.TestCase):
    def test_slippage_by_symbol_applies_per_fill_and_parity(self):
        bars = make_bars(trend_rows())
        series = [
            {"key": "AAAUSD", "label": "AAA/USD", "bars": [dict(b) for b in bars]},
            {"key": "BBBUSD", "label": "BBB/USD", "bars": [dict(b) for b in bars]},
        ]
        params = dict(TREND_PARAMS, slippage=0.001,
                      slippage_by_symbol={"AAAUSD": 0.002, "BBBUSD": 0.0005})
        res = bt_engine.simulate(series, params)
        by_key = {t["symbol"]: t for t in res["trades"]}
        self.assertEqual(set(by_key), {"AAAUSD", "BBBUSD"})
        approx(self, by_key["AAAUSD"]["entry_price"], 105.0 * 1.002, 9)
        approx(self, by_key["BBBUSD"]["entry_price"], 105.0 * 1.0005, 9)
        approx(self, by_key["AAAUSD"]["exit_price"], by_key["AAAUSD"]["stop"] * (1.0 - 0.002), 9)
        approx(self, by_key["BBBUSD"]["exit_price"], by_key["BBBUSD"]["stop"] * (1.0 - 0.0005), 9)
        # Qty is sized with that symbol's own slippage in the loss per unit.
        a_entry = 105.0 * 1.002
        a_stop = a_entry * 0.95
        a_loss = (a_entry - a_stop * 0.998) + a_entry * 0.001 + a_stop * 0.998 * 0.001
        approx(self, by_key["AAAUSD"]["qty"], floor8(100.0 / a_loss), 8)
        js = js_simulate(series, params)
        same_numbers(self, res["stats"], js["stats"], "stats")
        for a, b in zip(res["trades"], js["trades"]):
            approx(self, b["entry_price"], a["entry_price"], 9)
            approx(self, b["exit_price"], a["exit_price"], 9)
        # Fallback: missing key uses the single slippage rate; clamped at 5%.
        p2 = dict(TREND_PARAMS, slippage=0.001, slippage_by_symbol={"OTHER": 0.5})
        self.assertEqual(bt_engine.normalise_params(p2)["slippage_by_symbol"], {"OTHER": 0.05})
        res2 = bt_engine.simulate(series[:1], p2)
        approx(self, res2["trades"][0]["entry_price"], 105.0 * 1.001, 9)


class ResultFeeLineTests(unittest.TestCase):
    def test_result_fee_line_uses_the_selected_instrument_not_the_select_element(self):
        js = open(os.path.join(ROOT, "docs", "backtest.js"), encoding="utf-8").read()
        start = js.index("var firstSeries =")
        line = js[start:js.index("\n", start)]
        self.assertIn("fi.series", line)
        self.assertIn("state.index.series", line)
        # A DOM element with id="inst" is a global named element in browsers;
        # using bare inst.series there silently produced 'venue not listed'.
        self.assertNotIn("inst.series", line)


if __name__ == "__main__":
    unittest.main()
