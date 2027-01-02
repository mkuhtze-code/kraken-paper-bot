"""Tests for the Percoco change-of-character + fair-value-gap research rule."""

import base64
import json
import os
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
T0 = 1_700_000_000

ROWS = [
    (98, 100, 96, 97),        # 0
    (97, 99, 95, 96),         # 1
    (99, 105, 98, 100),       # 2  swing high 105
    (97, 98, 92, 94),         # 3
    (94, 97, 90, 91),         # 4  swing low 90
    (91, 94, 91, 92),         # 5
    (92, 95, 92, 94),         # 6
    (96, 103, 94, 98),        # 7
    (98, 102, 93, 96),        # 8
    (96, 101, 91, 95),        # 9
    (95, 99, 88, 92),         # 10 swing low 88
    (92, 96, 89, 94),         # 11
    (94, 97, 90, 95),         # 12
    (98, 100, 91, 96),        # 13 swing high 100 (lower high)
    (96, 97, 91.5, 92),       # 14
    (92, 96, 91, 93),         # 15 first gap candle, high 96
    (94, 105, 93.5, 104),     # 16 downward structure, displacement up closes 104 > 100
    (105, 110, 101, 108),     # 17 third candle, low 101 -> bullish gap 96..101, mid 98.5
    (100, 102, 98, 101),      # 18 touches midpoint 98.5 -> limit fill
    (104, 108, 103, 108),     # 19
    (108, 110, 106, 109),     # 20 new swing high 110
    (109, 108, 105, 106),     # 21
    (106, 107, 104, 105),     # 22 swing high 110 confirmed -> stop to break even
    (105, 106, 98, 99),       # 23 trades through entry -> break-even exit
]


def hand_bars(rows=ROWS, reverse=False):
    out = []
    for i, (o, h, l, c) in enumerate(rows):
        if reverse:
            o, h, l, c = 200 - o, 200 - l, 200 - h, 200 - c
        out.append({"t": T0 + i * 900, "o": o, "h": h, "l": l, "c": c, "v": 1.0})
    return out


def percoco_params(**extra):
    p = {
        "strategy": "percoco", "pivot_n": 2, "atr_period": 14,
        "gap_age_limit": 16, "min_gap_atr": 0.25, "session": "all_day",
        "target_r": 4.0, "stop_type": "gap", "stop_buffer_atr": 0.1,
        "fee_mode": "taker", "fee": 0.001, "maker_fee": 0.0002, "taker_fee": 0.00055,
        "slippage": 0.0, "risk_pct": 0.01, "starting_balance": 10000.0,
        "leverage": 1.0, "leverage_max": 1.0, "allow_shorts": True,
    }
    p.update(extra)
    return p


def pack_ints(values):
    return base64.b64encode(struct.pack("<" + "I" * len(values), *values)).decode("ascii")


def page_doc(key, label, bars, dec=3, step=900):
    scale = 10 ** dec
    return {
        "format": "btpage-1", "key": key, "label": label, "step": step,
        "n": len(bars), "dec": dec, "t_mode": "grid", "t0": bars[0]["t"],
        "o": pack_ints([int(round(b["o"] * scale)) for b in bars]),
        "h": pack_ints([int(round(b["h"] * scale)) for b in bars]),
        "l": pack_ints([int(round(b["l"] * scale)) for b in bars]),
        "c": pack_ints([int(round(b["c"] * scale)) for b in bars]),
    }


class PercocoRuleTests(unittest.TestCase):
    def test_hand_checked_break_of_structure_and_gap_long_and_short(self):
        bars = hand_bars()
        ev = rules.percoco_setups(bars, 2, 14, 0.1)
        self.assertEqual(len(ev), 1)
        e = ev[0]
        self.assertEqual(e["side"], "long")
        self.assertEqual(e["d"], 16)
        self.assertEqual(e["c"], 17)
        self.assertAlmostEqual(e["gap_bottom"], 96.0)
        self.assertAlmostEqual(e["gap_top"], 101.0)
        self.assertAlmostEqual(e["mid"], 98.5)
        self.assertAlmostEqual(e["choch_level"], 100.0)
        self.assertAlmostEqual(e["swing_level"], 88.0)
        self.assertAlmostEqual(e["atr"], rules.atr(bars[:18], 14))
        self.assertAlmostEqual(e["stop_gap"], 91.0 - 0.1 * e["atr"])
        self.assertAlmostEqual(e["stop_swing"], 88.0 - 0.1 * e["atr"])
        self.assertAlmostEqual(e["size_atr"], 5.0 / e["atr"])

        # Mirrored prices give the exact short setup.
        sev = rules.percoco_setups(hand_bars(reverse=True), 2, 14, 0.1)
        self.assertEqual(len(sev), 1)
        s = sev[0]
        self.assertEqual(s["side"], "short")
        self.assertEqual((s["d"], s["c"]), (16, 17))
        self.assertAlmostEqual(s["gap_top"], 104.0)
        self.assertAlmostEqual(s["gap_bottom"], 99.0)
        self.assertAlmostEqual(s["mid"], 101.5)
        self.assertAlmostEqual(s["choch_level"], 100.0)
        self.assertAlmostEqual(s["swing_level"], 112.0)
        self.assertAlmostEqual(s["stop_gap"], 109.0 + 0.1 * s["atr"])
        self.assertAlmostEqual(s["stop_swing"], 112.0 + 0.1 * s["atr"])

    def test_fvg_wick_touch_is_rejected_and_no_lookahead(self):
        bars = hand_bars()
        # Strict gap: the third candle low touches the first candle high at 96.
        touched = [dict(b) for b in bars]
        touched[17]["l"] = 96.0
        self.assertEqual(rules.percoco_setups(touched, 2, 14, 0.1), [])
        # Before the third candle closes at bar 17, there is no setup.
        self.assertEqual(rules.percoco_setups(bars[:17], 2, 14, 0.1), [])
        full = rules.percoco_setups(bars, 2, 14, 0.1)
        at_close = rules.percoco_setups(bars[:18], 2, 14, 0.1)
        self.assertEqual(full, at_close)
        # Future bars after the event cannot change the event.
        changed = [dict(b) for b in bars]
        for b in changed[18:]:
            b["o"] = b["h"] = b["l"] = b["c"] = 9999.0
        later = [e for e in rules.percoco_setups(changed, 2, 14, 0.1) if e["c"] <= 17]
        self.assertEqual(later, full)

    def test_engine_limit_fill_break_even_and_no_confirmation_bar_entry(self):
        bars = hand_bars()
        events = rules.percoco_setups(bars, 2, 14, 0.1)
        params = percoco_params(target_r=4.0, stop_type="gap")
        res = bt_engine.simulate(
            [{"key": "X", "bars": bars}], params, bars[0]["t"], bars[-1]["t"],
            events_by_key={"X": events})
        self.assertEqual(res["stats"]["setups"], 1)
        self.assertEqual(res["stats"]["trades"], 1)
        trade = res["trades"][0]
        self.assertEqual(trade["side"], "long")
        self.assertEqual(trade["entry_i"], 18)  # first bar after gap confirmation at 17
        self.assertEqual(trade["exit_i"], 23)
        self.assertEqual(trade["exit_kind"], "break_even")
        self.assertTrue(trade["be_armed"])
        self.assertAlmostEqual(trade["entry_price"], 98.5)
        self.assertAlmostEqual(trade["exit_price"], 98.5)
        self.assertLess(trade["r_multiple"], 0.0)  # fees make a break-even stop a small loss

        # Minimum gap filter can remove the setup; a 0.5R target is reached on bar 19.
        filtered = bt_engine.simulate(
            [{"key": "X", "bars": bars}], percoco_params(min_gap_atr=1.0), bars[0]["t"], bars[-1]["t"],
            events_by_key={"X": events})
        self.assertEqual(filtered["stats"]["trades"], 0)
        target_hit = bt_engine.simulate(
            [{"key": "X", "bars": bars}], percoco_params(target_r=0.5), bars[0]["t"], bars[-1]["t"],
            events_by_key={"X": events})
        self.assertEqual(target_hit["trades"][0]["exit_kind"], "target")

    def test_param_validation_and_maker_taker_fees(self):
        p = bt_engine.normalise_params({"strategy": "percoco"})
        self.assertEqual((p["gap_age_limit"], p["min_gap_atr"], p["session"], p["target_r"],
                          p["stop_type"], p["fee_mode"]),
                         (16, 0.25, "all_day", 4.0, "gap", "taker"))
        with self.assertRaises(bt_engine.ParamError):
            bt_engine.normalise_params({"strategy": "percoco", "session": "london"})
        with self.assertRaises(bt_engine.ParamError):
            bt_engine.normalise_params({"strategy": "percoco", "stop_type": "trail"})
        with self.assertRaises(bt_engine.ParamError):
            bt_engine.normalise_params({"strategy": "percoco", "fee_mode": "rebate"})
        # Maker mode charges maker fee on limit entry/target and taker fee on stop exits.
        self.assertEqual(bt_engine._percoco_entry_fee(p), 0.0010)
        self.assertEqual(bt_engine._percoco_exit_fee(p, "target"), 0.0010)
        m = bt_engine.normalise_params({"strategy": "percoco", "fee_mode": "maker"})
        self.assertAlmostEqual(bt_engine._percoco_entry_fee(m), 0.0002)
        self.assertAlmostEqual(bt_engine._percoco_exit_fee(m, "target"), 0.0002)
        self.assertAlmostEqual(bt_engine._percoco_exit_fee(m, "stop"), 0.00055)


class PercocoParityTests(unittest.TestCase):
    def test_python_and_node_parity(self):
        self.assertIsNotNone(NODE, "node is required for the parity test")
        bars = hand_bars()
        doc = page_doc("X", "X", bars)
        series = [bt_engine.decode_series(doc)]
        params = percoco_params(target_r=4.0, stop_type="gap", fee_mode="taker")
        start, end = bars[0]["t"], bars[-1]["t"]
        py = bt_engine.simulate(series, params, start, end)
        helper = os.path.join(ROOT, "tests", "bt_parity.js")
        payload = json.dumps({"docs": [doc], "params": params, "start": start, "end": end})
        proc = subprocess.run([NODE, helper], input=payload, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        js = json.loads(proc.stdout)
        self.assertGreater(len(py["trades"]), 0)
        for key in ("trades", "wins", "exit_kinds", "setups", "entries"):
            self.assertEqual(js["stats"][key], py["stats"][key], key)
        self.assertAlmostEqual(js["stats"]["total_return_pct"], py["stats"]["total_return_pct"], places=9)
        self.assertAlmostEqual(js["stats"]["max_drawdown_pct"], py["stats"]["max_drawdown_pct"], places=9)
        self.assertAlmostEqual(js["stats"]["avg_trade_r"], py["stats"]["avg_trade_r"], places=9)
        self.assertEqual(len(js["trades"]), len(py["trades"]))
        for a, b in zip(js["trades"], py["trades"]):
            self.assertEqual(a["entry_t"], b["entry_t"])
            self.assertEqual(a["exit_t"], b["exit_t"])
            self.assertEqual(a["exit_kind"], b["exit_kind"])
            self.assertAlmostEqual(a["entry_price"], b["entry_price"], places=9)
            self.assertAlmostEqual(a["exit_price"], b["exit_price"], places=9)
            self.assertAlmostEqual(a["pnl"], b["pnl"], places=6)

        # Also check maker fee mode on the same fixture.
        params_m = dict(params, fee_mode="maker")
        py_m = bt_engine.simulate(series, params_m, start, end)
        payload_m = json.dumps({"docs": [doc], "params": params_m, "start": start, "end": end})
        proc_m = subprocess.run([NODE, helper], input=payload_m, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc_m.returncode, 0, proc_m.stderr[-2000:])
        js_m = json.loads(proc_m.stdout)
        self.assertEqual(js_m["stats"]["trades"], py_m["stats"]["trades"])
        self.assertAlmostEqual(js_m["stats"]["total_return_pct"], py_m["stats"]["total_return_pct"], places=9)
        for a, b in zip(js_m["trades"], py_m["trades"]):
            self.assertAlmostEqual(a["pnl"], b["pnl"], places=6)


if __name__ == "__main__":
    unittest.main()
