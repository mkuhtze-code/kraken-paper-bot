"""Tests for the multi-timeframe trend confirmation research rule."""

import base64
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bt_engine  # noqa: E402
import rules  # noqa: E402

NODE = shutil.which("node")
T0 = 1_700_000_000 - (1_700_000_000 % 3600)


def flat_bars(closes, step=900, t0=T0, spread=0.5):
    bars = []
    prev = closes[0]
    for i, c in enumerate(closes):
        o = prev
        h = max(o, c) + spread
        l = min(o, c) - spread
        bars.append({"t": t0 + i * step, "o": o, "h": h, "l": l, "c": c, "v": 10.0 + i})
        prev = c
    return bars


def confirmation_fixture():
    """48 15m bars. Last six 30m closes: 50, 60, 40, 100, 40, 75.

    With entry_ma 3 and slope_lb 1:
      * 30m agrees: last three closes 100, 40, 75 average 71.67 (above
        previous average 60) and the last close 75 is above 71.67.
      * 1h disagrees: last three hourly closes 60, 100, 75 average 78.33,
        and the last close 75 is below that average.
      * 15m fires a fresh 2-bar high on the last bar (70 -> 75), with its
        3-bar average rising.
    """
    closes = []
    for i in range(36):
        closes.append(100.0 + i * 0.05)
    for pair in ((49.0, 50.0), (59.0, 60.0), (39.0, 40.0),
                 (99.0, 100.0), (39.0, 40.0), (70.0, 75.0)):
        closes.extend(pair)
    bars = flat_bars(closes, spread=0.3)
    # One extra bar for the next-open fill after the signal at bar 47.
    bars.append({"t": T0 + 48 * 900, "o": 75.0, "h": 75.8, "l": 74.2, "c": 75.0, "v": 20.0})
    return bars


def trend_params(**extra):
    p = {
        "entry_ma": 2, "breakout": 2, "slope_lb": 1, "exit_ma": 2,
        "stop_mode": "atr", "stop_value": 1.0, "atr_period": 2,
        "risk_pct": 0.01, "fee": 0.0, "slippage": 0.0,
        "starting_balance": 10000.0, "allow_shorts": False,
        "timeframe": "15m", "confirm_timeframes": [],
    }
    p.update(extra)
    return p


def pack_ints(values):
    return base64.b64encode(struct.pack("<" + "I" * len(values), *values)).decode("ascii")


def page_doc(key, label, bars, dec=2, step=900):
    scale = 10 ** dec
    doc = {
        "format": "btpage-1", "key": key, "label": label, "step": step, "n": len(bars), "dec": dec,
        "t_mode": "grid", "t0": bars[0]["t"],
        "o": pack_ints([int(round(b["o"] * scale)) for b in bars]),
        "h": pack_ints([int(round(b["h"] * scale)) for b in bars]),
        "l": pack_ints([int(round(b["l"] * scale)) for b in bars]),
        "c": pack_ints([int(round(b["c"] * scale)) for b in bars]),
    }
    return doc


def walk_bars(seed, n, start=100.0):
    rnd = random.Random(seed)
    bars, price = [], start
    for i in range(n):
        o = price
        drift = 0.002 if (i // 50) % 3 != 2 else -0.003
        c = max(1.0, o * (1.0 + drift + rnd.uniform(-0.02, 0.022)))
        h = max(o, c) * (1.0 + rnd.uniform(0.0, 0.008))
        l = min(o, c) * (1.0 - rnd.uniform(0.0, 0.008))
        bars.append({"t": T0 + i * 900, "o": o, "h": h, "l": l, "c": c})
        price = c
    return bars


class ResampleAndConfirmationTests(unittest.TestCase):
    def test_hand_checked_resample_and_slope_borders(self):
        closes = [100.0, 102.0, 101.0, 105.0, 104.0, 108.0, 107.0, 110.0]
        fast = flat_bars(closes, spread=0.0)
        for i, b in enumerate(fast):
            b["h"] = b["c"] + 1.0 + i
            b["l"] = b["c"] - 1.0 - i
            b["o"] = b["c"] - 0.5
            b["v"] = float(i + 1)
        slow30 = rules.resample_closed(fast, 15, 30)
        self.assertEqual(len(slow30), 4)
        self.assertEqual([b["t"] for b in slow30],
                         [T0, T0 + 1800, T0 + 3600, T0 + 5400])
        # First 30m bar: opens at first open, high/low cover both bars, close last close, volume sum.
        self.assertEqual(slow30[0]["o"], 99.5)
        self.assertEqual(slow30[0]["c"], 102.0)
        self.assertEqual(slow30[0]["h"], max(102.0, 103.0 + 1.0))
        self.assertEqual(slow30[0]["l"], min(99.0, 101.0 - 1.0 - 1))
        self.assertEqual(slow30[0]["v"], 3.0)
        slow60 = rules.resample_closed(fast, 15, 60)
        self.assertEqual(len(slow60), 2)
        self.assertEqual(slow60[0]["c"], 105.0)
        self.assertEqual(slow60[1]["c"], 110.0)

        p = {"ma_period": 2, "slope_lb": 1}
        up = [{"c": 1.0}, {"c": 2.0}, {"c": 3.0}]
        self.assertTrue(rules.trend_agrees(up, p, "long")["ok"])
        self.assertFalse(rules.trend_agrees(up, p, "short")["ok"])
        down = [{"c": 3.0}, {"c": 2.0}, {"c": 1.0}]
        self.assertTrue(rules.trend_agrees(down, p, "short")["ok"])
        self.assertFalse(rules.trend_agrees(down, p, "long")["ok"])
        # Close equal to the average is not on the trend side.
        self.assertFalse(rules.trend_agrees([{"c": 1.0}, {"c": 3.0}], p, "long")["ok"])
        # Rising average but close below it is not an agreement.
        self.assertFalse(rules.trend_agrees([{"c": 1.0}, {"c": 5.0}, {"c": 2.0}], p, "long")["ok"])
        # Too few closed slower candles cannot confirm.
        self.assertFalse(rules.trend_agrees([{"c": 1.0}, {"c": 2.0}], p, "long")["ok"])

    def test_no_lookahead_slower_candle_closes_at_or_before_signal_close(self):
        # 15m bars 09:00..11:15. A 1h candle starting 10:00 closes at 11:00.
        closes = [100 + i * 0.1 for i in range(10)]
        fast = flat_bars(closes, t0=9 * 3600)
        # Signal from the 10:30 15m bar closes at 10:45: 10:00-11:00 1h is NOT closed.
        as_of_1045 = 10 * 3600 + 45 * 60
        slow_before = rules.resample_closed(fast, 15, 60, as_of=as_of_1045)
        self.assertTrue(all(b["t"] + 3600 <= as_of_1045 for b in slow_before))
        self.assertNotIn(10 * 3600, [b["t"] for b in slow_before])
        # Signal from the 10:45 15m bar closes at 11:00: the 10:00 1h candle IS closed and used.
        as_of_1100 = 11 * 3600
        slow_at = rules.resample_closed(fast, 15, 60, as_of=as_of_1100)
        self.assertIn(10 * 3600, [b["t"] for b in slow_at])
        last = [b for b in slow_at if b["t"] == 10 * 3600][0]
        self.assertEqual(last["c"], fast[7]["c"])  # 10:45 bar, not 11:00 or later
        # Future 15m bars after 11:00 must not change the 11:00 resample.
        changed = [dict(b) for b in fast]
        for b in changed:
            if b["t"] >= as_of_1100:
                b["o"] = b["h"] = b["l"] = b["c"] = 999999.0
        self.assertEqual(rules.resample_closed(changed, 15, 60, as_of=as_of_1100), slow_at)
        # The same check through confirm_trend: change future bars after the signal.
        p = {"ma_period": 2, "slope_lb": 1}
        # Use a small fixture where the 10:00-11:00 1h bar is rising and above its MA.
        up = flat_bars([1 + i for i in range(12)], t0=9 * 3600, spread=0.0)
        for b in up:
            b["c"] = float((b["t"] - 9 * 3600) // 900 + 1)
            b["o"] = b["c"] - 0.1
        # Make the last closed 1h bucket clearly long: closes 1..4 then 5..8.
        verdict = rules.confirm_trend(up, p, "long", "15m", ["1h"])
        self.assertTrue(verdict["ok"], verdict)
        self.assertEqual(verdict["signal_close"], 9 * 3600 + 12 * 900)
        # A 1h bucket closing after the signal close is ignored, so no lookahead.
        verdict_early = rules.confirm_trend(up[:-1], p, "long", "15m", ["1h"])
        self.assertEqual(verdict_early["checks"][0]["closed_slow_candles"], 2)
        self.assertFalse(verdict_early["ok"])

    def test_confirmation_normalisation_defaults_and_rejects_bad_values(self):
        p = bt_engine.normalise_params({})
        self.assertEqual(p["timeframe"], "15m")
        self.assertEqual(p["confirm_timeframes"], [])
        self.assertEqual(p["break_even_after_r"], 0.0)
        self.assertEqual(bt_engine.normalise_params({"confirm_timeframes": "both"})["confirm_timeframes"],
                         ["30m", "1h"])
        self.assertEqual(bt_engine.normalise_params({"confirm_timeframes": "30m, 1h"})["confirm_timeframes"],
                         ["30m", "1h"])
        with self.assertRaises(bt_engine.ParamError):
            bt_engine.normalise_params({"confirm_timeframes": ["15m"]})
        with self.assertRaises(bt_engine.ParamError):
            bt_engine.normalise_params({"timeframe": "1h", "confirm_timeframes": ["30m"]})
        with self.assertRaises(bt_engine.ParamError):
            bt_engine.normalise_params({"confirm_timeframes": ["7m"]})

    def test_hand_fixture_15m_signal_is_blocked_only_by_1h_confirmation(self):
        bars = confirmation_fixture()
        p_fix = trend_params(entry_ma=3, exit_ma=3, breakout=2, slope_lb=1)
        rp = bt_engine.rule_profile(p_fix)
        ev = rules.evaluate_entry(bars[36:48], rp)
        self.assertTrue(ev["ok"], ev)
        start, end = bars[47]["t"], bars[48]["t"]

        base = bt_engine.simulate([{"key": "X", "bars": bars}], p_fix, start, end)
        c30 = bt_engine.simulate([{"key": "X", "bars": bars}],
                                 dict(p_fix, confirm_timeframes=["30m"]), start, end)
        c60 = bt_engine.simulate([{"key": "X", "bars": bars}],
                                 dict(p_fix, confirm_timeframes=["1h"]), start, end)
        both = bt_engine.simulate([{"key": "X", "bars": bars}],
                                  dict(p_fix, confirm_timeframes=["both"]), start, end)
        self.assertEqual(base["stats"]["signals_raw"], 1)
        self.assertEqual(base["stats"]["signals_confirmed"], 1)
        self.assertEqual(len(base["trades"]), 1)
        self.assertEqual(c30["stats"]["signals_blocked"], 0)
        self.assertEqual(len(c30["trades"]), 1)
        self.assertEqual(c60["stats"]["signals_blocked"], 1)
        self.assertEqual(c60["stats"]["signals_blocked_by_tf"], {"1h": 1})
        self.assertEqual(len(c60["trades"]), 0)
        self.assertEqual(both["stats"]["signals_blocked"], 1)
        self.assertEqual(len(both["trades"]), 0)


class EngineParityTests(unittest.TestCase):
    def test_python_and_node_engines_match_with_confirmation_and_break_even(self):
        self.assertIsNotNone(NODE, "node is required for the engine parity test")
        bars = walk_bars(7, 700)
        doc = page_doc("BTC/USD", "BTC/USD", bars)
        series = [bt_engine.decode_series(doc)]
        params = {
            "entry_ma": 6, "breakout": 3, "slope_lb": 2, "exit_ma": 6,
            "stop_mode": "atr", "stop_value": 2.0, "atr_period": 14,
            "risk_pct": 0.01, "fee": 0.001, "slippage": 0.0,
            "starting_balance": 10000.0, "allow_shorts": True,
            "timeframe": "15m", "confirm_timeframes": "both", "break_even_after_r": 1.0,
        }
        start, end = bars[0]["t"], bars[-1]["t"]
        py = bt_engine.simulate(series, params, start, end)
        helper = os.path.join(ROOT, "tests", "bt_parity.js")
        payload = json.dumps({"docs": [doc], "params": params, "start": start, "end": end})
        proc = subprocess.run([NODE, helper], input=payload, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        js = json.loads(proc.stdout)
        self.assertGreater(len(py["trades"]), 0)
        self.assertEqual(js["stats"]["trades"], py["stats"]["trades"])
        self.assertEqual(js["stats"]["signals_raw"], py["stats"]["signals_raw"])
        self.assertEqual(js["stats"]["signals_blocked"], py["stats"]["signals_blocked"])
        self.assertEqual(js["stats"]["signals_confirmed"], py["stats"]["signals_confirmed"])
        self.assertEqual(js["stats"]["exit_kinds"], py["stats"]["exit_kinds"])
        self.assertAlmostEqual(js["stats"]["total_return_pct"], py["stats"]["total_return_pct"], places=9)
        self.assertAlmostEqual(js["stats"]["max_drawdown_pct"], py["stats"]["max_drawdown_pct"], places=9)
        self.assertEqual(len(js["trades"]), len(py["trades"]))
        for a, b in zip(js["trades"], py["trades"]):
            self.assertEqual(a["entry_t"], b["entry_t"])
            self.assertEqual(a["exit_t"], b["exit_t"])
            self.assertEqual(a["exit_kind"], b["exit_kind"])
            self.assertAlmostEqual(a["entry_price"], b["entry_price"], places=9)
            self.assertAlmostEqual(a["exit_price"], b["exit_price"], places=9)
            self.assertAlmostEqual(a["pnl"], b["pnl"], places=6)


if __name__ == "__main__":
    unittest.main()
