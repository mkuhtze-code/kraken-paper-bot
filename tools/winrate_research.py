"""Win-rate research harness (research only; the live bot does not import this).

Tests whether win-rate levers add a real edge after fees, or only lift win
rate by taking small profits and holding losses.  One lever grid at a time
against the SAME baseline (no levers), on cached CSV candles only.

Rules
-----
* Trend entry: close above its 50-bar average, above the prior 20-bar high,
  and the 50-bar average is rising versus 5 bars ago.
* Exit: close below the 20-bar average, or a stop at 1.5 x ATR(14) from the
  entry (baseline).  Fill at the NEXT candle open after the signal, plus
  slippage.  Stops and take profits are checked with the bar's low/high only
  after entry; when both stop and take profit could fill in the same bar the
  stop fills first (conservative).  No lookahead: every check uses bars closed
  at or before the signal bar.
* Costs: Coinbase Exchange taker 0.60% per fill (config.FEE_MODELS, the venue
  of the cached backtest series) and 0.0155% slippage per fill, always
  against us.  No maker fill is assumed.
* Sizing: 1% of current equity risked to the initial stop, no leverage,
  $10,000 start per series run.

Levers (one at a time)
----------------------
* take_profit: exit at 1.0 / 1.5 / 2 / 3 times the initial stop distance
* trail: trailing stop at 0.5 or 1.0 times the initial stop distance, from
  the highest close since entry
* time_exit: exit at the close after 4 / 8 / 16 / 32 bars (entry bar = bar 1)
* confirm2: two consecutive closes that both meet the entry condition
* volume: signal bar volume above the 20-bar average volume (factor 1.0,
  direction agreement off; the documented gate from docs/VOLUME_SIGNAL.md)
* htf: higher-timeframe trend agreement on (15m uses 4h, 4h uses 1d, 1d uses
  its own 200-day average), measured on closed higher-timeframe bars only
* cooldown: no new entry for 1 / 3 / 5 bars after a losing trade
* atr_mult: stop distance 1.0 / 1.5 / 2.0 times ATR(14)

Blocks
------
* 4h and 1d: tune 2016-06-01..2022-12-31, prove 2023-01-01..2025-06-30,
  sealed 2025-07-01..2026-12-29.
* 15m files start 2023-12-01: tune 2023-12-01..2024-12-31, prove
  2025-01-01..2025-12-31, sealed 2026-01-01..2026-12-29.

Usage: python3 tools/winrate_research.py  (writes /tmp/winrate_results.json)
"""

import csv
import json
import math
import os
import sys
import bisect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data", "backtest")
sys.path.insert(0, ROOT)
from config import FEE_MODELS  # noqa: E402
from fees import fee_model_for_venue  # noqa: E402

FEE = fee_model_for_venue("Coinbase Exchange")["taker_fee"]
SLIP = 0.000155
START_BALANCE = 10000.0
RISK = 0.01

BLOCKS_4H = {
    "tune": (1464739200, 1672531200),
    "prove": (1672531200, 1751328000),
    "sealed": (1751328000, 1798502400),
}
BLOCKS_15M = {
    "tune": (1701388800, 1735689600),
    "prove": (1735689600, 1767225600),
    "sealed": (1767225600, 1798502400),
}

SERIES = [
    ("BTCUSD", 240, "4h"), ("ETHUSD", 240, "4h"), ("XRPUSD", 240, "4h"),
    ("BTCUSD", 1440, "1d"), ("ETHUSD", 1440, "1d"), ("XRPUSD", 1440, "1d"),
] + [(p, 15, "15m") for p in ("ADAUSD", "AVAXUSD", "BCHUSD", "DOGEUSD",
                               "DOTUSD", "LINKUSD", "LTCUSD", "SOLUSD")]

BASE = {"tp": None, "trail": None, "time": None, "confirm": False,
        "volume": False, "htf": False, "cooldown": 0, "atr_mult": 1.5}

GRID = [
    ("baseline", {}),
    ("take profit 1.0x stop", {"tp": 1.0}),
    ("take profit 1.5x stop", {"tp": 1.5}),
    ("take profit 2.0x stop", {"tp": 2.0}),
    ("take profit 3.0x stop", {"tp": 3.0}),
    ("trailing 0.5x stop", {"trail": 0.5}),
    ("trailing 1.0x stop", {"trail": 1.0}),
    ("time exit 4 bars", {"time": 4}),
    ("time exit 8 bars", {"time": 8}),
    ("time exit 16 bars", {"time": 16}),
    ("time exit 32 bars", {"time": 32}),
    ("two-candle confirm", {"confirm": True}),
    ("volume gate on", {"volume": True}),
    ("higher-timeframe filter on", {"htf": True}),
    ("cooldown 1 bar", {"cooldown": 1}),
    ("cooldown 3 bars", {"cooldown": 3}),
    ("cooldown 5 bars", {"cooldown": 5}),
    ("stop 1.0x ATR", {"atr_mult": 1.0}),
    ("stop 2.0x ATR", {"atr_mult": 2.0}),
]

LEVER_OF = {
    "take profit 1.0x stop": "take_profit", "take profit 1.5x stop": "take_profit",
    "take profit 2.0x stop": "take_profit", "take profit 3.0x stop": "take_profit",
    "trailing 0.5x stop": "trail", "trailing 1.0x stop": "trail",
    "time exit 4 bars": "time_exit", "time exit 8 bars": "time_exit",
    "time exit 16 bars": "time_exit", "time exit 32 bars": "time_exit",
    "two-candle confirm": "confirm2", "volume gate on": "volume",
    "higher-timeframe filter on": "htf", "cooldown 1 bar": "cooldown",
    "cooldown 3 bars": "cooldown", "cooldown 5 bars": "cooldown",
    "stop 1.0x ATR": "atr_stop", "stop 2.0x ATR": "atr_stop",
}


def load_csv(pair, minutes):
    path = os.path.join(DATA_DIR, f"{pair}_{minutes}.csv")
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out.append({"t": int(row["t"]), "o": float(row["o"]), "h": float(row["h"]),
                        "l": float(row["l"]), "c": float(row["c"]), "v": float(row["v"])})
    out.sort(key=lambda b: b["t"])
    return out


def sma(vals, i, n):
    if i + 1 < n:
        return None
    return sum(vals[i - n + 1:i + 1]) / n


def precompute(bars, tf):
    n = len(bars)
    c = [b["c"] for b in bars]
    v = [b["v"] for b in bars]
    ma50 = [sma(c, i, 50) for i in range(n)]
    ma20 = [sma(c, i, 20) for i in range(n)]
    vma20 = [sma(v, i, 20) for i in range(n)]
    atr = [None] * n
    s = 0.0
    for i in range(1, n):
        tr = max(bars[i]["h"] - bars[i]["l"], abs(bars[i]["h"] - c[i - 1]), abs(bars[i]["l"] - c[i - 1]))
        if i < 14:
            s += tr
            if i == 13:
                atr[i] = s / 14
        else:
            atr[i] = (atr[i - 1] * 13 + tr) / 14
    prior_high = [None] * n
    for i in range(20, n):
        prior_high[i] = max(bars[k]["h"] for k in range(i - 20, i))
    # higher-timeframe agreement on closed HTF bars only
    htf_ok = [True] * n
    if tf == "1d":
        ma200 = [sma(c, i, 200) for i in range(n)]
        htf_ok = [bool(ma200[i] is not None and c[i] > ma200[i]) for i in range(n)]
    else:
        step = 14400 if tf == "15m" else 86400
        buckets = {}
        order = []
        for b in bars:
            key = (b["t"] // step) * step
            if key not in buckets:
                buckets[key] = {"t": key, "c": b["c"]}
                order.append(key)
            else:
                buckets[key]["c"] = b["c"]
        hc = [buckets[k]["c"] for k in order]
        hma = [sma(hc, i, 50) for i in range(len(order))]
        ends = [k + step for k in order]
        flags = [bool(hma[i] is not None and hc[i] > hma[i]) for i in range(len(order))]
        for i, b in enumerate(bars):
            tc = b["t"] + (900 if tf == "15m" else (14400 if tf == "4h" else 86400))
            k = bisect.bisect_right(ends, tc) - 1
            htf_ok[i] = flags[k] if k >= 0 else False
    return {"ma50": ma50, "ma20": ma20, "vma20": vma20, "atr": atr,
            "prior_high": prior_high, "htf_ok": htf_ok, "c": c, "v": v}


def base_signal(pre, bars, i):
    if i < 55 or i + 1 >= len(bars):
        return False
    ma = pre["ma50"][i]
    ma_prev = pre["ma50"][i - 5]
    ph = pre["prior_high"][i]
    if ma is None or ma_prev is None or ph is None or pre["atr"][i] is None:
        return False
    return pre["c"][i] > ma and pre["c"][i] > ph and ma > ma_prev


def simulate(bars, pre, block, params, fee=FEE, slip=SLIP):
    start, end = block
    n = len(bars)
    idxs = [i for i, b in enumerate(bars) if start <= b["t"] < end]
    if not idxs:
        return None
    p = dict(BASE)
    p.update(params)
    cash = START_BALANCE
    peak_eq = START_BALANCE
    max_dd = 0.0
    trades = []
    pos = None
    pending = None
    cooldown_until = -1
    last_i = idxs[-1]

    def close_pos(exit_price, i, kind):
        nonlocal cash
        qty = pos["qty"]
        proceeds = qty * exit_price * (1.0 - fee)
        cash += proceeds
        pnl = proceeds - pos["entry_fee"] - pos["cost"]
        trades.append({"pnl": pnl, "kind": kind, "entry_i": pos["entry_i"], "exit_i": i})
        return pnl

    for i in idxs:
        bar = bars[i]
        # 1. fill a pending signal from the previous closed bar at this open
        if pending is not None and pos is None:
            sig_i = pending
            atr_v = pre["atr"][sig_i]
            entry = bar["o"] * (1.0 + slip)
            stop_dist = p["atr_mult"] * atr_v
            stop = entry - stop_dist
            if stop > 0 and stop_dist > 0:
                eq = cash
                qty = math.floor((eq * RISK / stop_dist) * 1e8) / 1e8
                qty = min(qty, math.floor((cash / (entry * (1.0 + fee))) * 1e8) / 1e8)
                if qty > 0:
                    cost = qty * entry
                    entry_fee = cost * fee
                    cash -= cost + entry_fee
                    pos = {"qty": qty, "entry": entry, "entry_fee": entry_fee, "cost": cost,
                           "stop": stop, "risk_dist": stop_dist, "peak": entry,
                           "tp": entry + p["tp"] * stop_dist if p["tp"] else None,
                           "entry_i": i, "bars": 0}
            pending = None

        # 2. manage an open position on this bar
        if pos is not None:
            if p["trail"]:
                pos["stop"] = max(pos["stop"], pos["peak"] - p["trail"] * pos["risk_dist"])
            exit_price = kind = None
            if bar["o"] <= pos["stop"]:
                exit_price, kind = bar["o"] * (1.0 - slip), "stop_gap"
            elif pos["tp"] is not None and bar["o"] >= pos["tp"]:
                exit_price, kind = bar["o"] * (1.0 + slip), "tp_gap"
            elif bar["l"] <= pos["stop"]:
                exit_price, kind = pos["stop"] * (1.0 - slip), "stop"
            elif pos["tp"] is not None and bar["h"] >= pos["tp"]:
                exit_price, kind = pos["tp"] * (1.0 - slip), "take_profit"
            else:
                pos["bars"] += 1
                if p["time"] and pos["bars"] >= p["time"]:
                    exit_price, kind = bar["c"] * (1.0 - slip), "time_exit"
                elif pre["ma20"][i] is not None and bar["c"] < pre["ma20"][i]:
                    exit_price, kind = bar["c"] * (1.0 - slip), "trend_break"
                else:
                    pos["peak"] = max(pos["peak"], bar["c"])
            if exit_price is not None:
                pnl = close_pos(exit_price, i, kind)
                if pnl < 0 and p["cooldown"]:
                    cooldown_until = i + p["cooldown"]
                pos = None
            else:
                # mark equity for drawdown
                eq = cash + pos["qty"] * bar["c"]
                peak_eq = max(peak_eq, eq)
                max_dd = max(max_dd, (peak_eq - eq) / peak_eq * 100.0)
                continue

        # 3. look for a signal at this bar's close (fills next bar's open)
        if pos is None and pending is None and i >= cooldown_until and i < last_i:
            ok = base_signal(pre, bars, i)
            if ok and p["confirm"]:
                ok = i >= 1 and base_signal(pre, bars, i - 1)
            if ok and p["volume"]:
                vma = pre["vma20"][i]
                ok = bool(vma is not None and pre["v"][i] > vma * 1.0)
            if ok and p["htf"]:
                ok = bool(pre["htf_ok"][i])
            if ok:
                pending = i

        eq = cash + (pos["qty"] * bar["c"] if pos is not None else 0.0)
        peak_eq = max(peak_eq, eq)
        max_dd = max(max_dd, (peak_eq - eq) / peak_eq * 100.0)

    if pos is not None:
        close_pos(bars[last_i]["c"] * (1.0 - slip), last_i, "end_of_data")

    pnls = [t["pnl"] for t in trades]
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x <= 0]
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0
    return {
        "trades": len(pnls),
        "win_rate": (100.0 * len(wins) / len(pnls)) if pnls else None,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "payoff": (avg_win / abs(avg_loss)) if losses and avg_loss != 0 else None,
        "expectancy": (sum(pnls) / len(pnls)) if pnls else 0.0,
        "return_pct": (cash / START_BALANCE - 1.0) * 100.0,
        "max_dd": max_dd,
    }


def main():
    data = {}
    data_check = []
    for pair, minutes, tf in SERIES:
        bars = load_csv(pair, minutes)
        zeros = sum(1 for b in bars if b["v"] <= 0)
        usable = zeros == 0 and any(b["v"] > 0 for b in bars)
        data_check.append({"pair": pair, "tf": tf, "bars": len(bars),
                           "zero_volume": zeros, "usable_volume": usable})
        if not usable:
            continue
        data[(pair, minutes, tf)] = (bars, precompute(bars, tf))

    results = []
    for key, (bars, pre) in data.items():
        pair, minutes, tf = key
        blocks = BLOCKS_4H if tf != "15m" else BLOCKS_15M
        for label, overrides in GRID:
            for blk_name, block in blocks.items():
                r = simulate(bars, pre, block, overrides)
                if r is None:
                    continue
                r.update({"pair": pair, "tf": tf, "lever": label,
                          "block": blk_name})
                results.append(r)

    with open("/tmp/winrate_results.json", "w") as fh:
        json.dump({"cost": {"fee": FEE, "slip": SLIP}, "data_check": data_check,
                   "results": results}, fh, indent=1)
    print("fee", FEE, "series", len(data), "rows", len(results))


if __name__ == "__main__":
    main()
