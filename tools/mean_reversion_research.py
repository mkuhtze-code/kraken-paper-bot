"""Mean reversion research harness (research only; the live bot does not import this).

Tests mean reversion rules honestly against the trend baseline on the same
blocks, series and costs. Long-only spot-style (no short model); no lookahead;
fill at the NEXT candle open plus slippage; stop/TP checked on the bar after
entry (stop first when both could fill).

Signals (closed bars at or before the signal bar only)
  stretch ATR : close < ma(lookback) - k * ATR(14)
  stretch pct : close < ma(lookback) * (1 - k/100)
  band        : previous close below lower Bollinger band (N, M sigma) and
                this close back inside the band
  rsi         : RSI(14) below 20 or 30
  lookbacks 10/20/50; k = 1.0/1.5/2.0 ATR or 1/2/3 percent; band 20/50 x
  2.0/2.5 sigma; RSI 20/30.

Exits (one at a time, against the back-to-average exit)
  back to average : close >= ma(lookback)
  take profit     : 1.0 / 1.5 / 2.0 times the initial stop distance
  time exit       : 4 / 8 / 16 / 32 bars
  stop            : 1.0 / 1.5 / 2.0 times ATR(14) (default 1.5)

Costs: Coinbase Exchange taker 0.60% per fill (config.FEE_MODELS via
fees.fee_model_for_venue, the venue of the cached series) and 0.0155%
slippage per fill.  Sizing: 1% of equity risked to the initial stop, no
leverage, $10,000 start.

Blocks: 4h/1d tune 2016-06-01..2022-12-31, prove 2023-01-01..2025-06-30,
sealed 2025-07-01..2026-12-29.  15m files start 2023-12-01: tune
2023-12-01..2024-12-31, prove 2025-01-01..2025-12-31, sealed 2026-01-01..
2026-12-29.

Usage: python3 tools/mean_reversion_research.py  (writes /tmp/mean_reversion_results.json)
"""

import json
import math
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import research as R  # noqa: E402
import winrate_research as W  # noqa: E402

FEE = W.FEE
SLIP = W.SLIP
START_BALANCE = W.START_BALANCE
RISK = W.RISK
BLOCKS_4H = W.BLOCKS_4H
BLOCKS_15M = W.BLOCKS_15M
SERIES = W.SERIES


def sma(vals, i, n):
    if i + 1 < n:
        return None
    return sum(vals[i - n + 1:i + 1]) / n


def precompute_mr(bars):
    n = len(bars)
    c = [b["c"] for b in bars]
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
    # Wilder RSI(14)
    rsi = [None] * n
    gain = loss = 0.0
    for i in range(1, n):
        d = c[i] - c[i - 1]
        g = max(d, 0.0)
        l = max(-d, 0.0)
        if i <= 14:
            gain += g
            loss += l
            if i == 14:
                ag, al = gain / 14, loss / 14
                rsi[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
        else:
            ag = (ag * 13 + g) / 14
            al = (al * 13 + l) / 14
            rsi[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    mas = {n_: [sma(c, i, n_) for i in range(n)] for n_ in (10, 20, 50)}
    bands = {}
    for n_ in (20, 50):
        for m in (2.0, 2.5):
            lo = [None] * n
            for i in range(n):
                ma = mas[n_][i]
                if ma is not None:
                    win = c[i - n_ + 1:i + 1]
                    var = sum((x - ma) ** 2 for x in win) / n_
                    sd = math.sqrt(var)
                    lo[i] = ma - m * sd
            bands[(n_, m)] = lo
    return {"c": c, "atr": atr, "rsi": rsi, "mas": mas, "bands": bands}


def signal_ok(pre, bars, i, sig):
    """sig = (kind, lookback, param)."""
    if i < 1 or i + 1 >= len(bars):
        return False
    kind, lb, par = sig
    c = pre["c"]
    if kind == "stretch_atr":
        ma = pre["mas"][lb][i]
        a = pre["atr"][i]
        return ma is not None and a is not None and c[i] < ma - par * a
    if kind == "stretch_pct":
        ma = pre["mas"][lb][i]
        return ma is not None and c[i] < ma * (1.0 - par / 100.0)
    if kind == "band":
        lo = pre["bands"][(lb, par)][i]
        lo_prev = pre["bands"][(lb, par)][i - 1]
        return lo is not None and lo_prev is not None and c[i - 1] < lo_prev and c[i] >= lo
    if kind == "rsi":
        r = pre["rsi"][i]
        return r is not None and r < par
    return False


def simulate_mr(bars, pre, block, sig, exit_type, exit_val, stop_mult, fee=FEE, slip=SLIP):
    start, end = block
    n = len(bars)
    idxs = [i for i, b in enumerate(bars) if start <= b["t"] < end]
    if not idxs:
        return None
    cash = START_BALANCE
    peak_eq = START_BALANCE
    max_dd = 0.0
    trades = []
    pos = None
    pending = None
    last_i = idxs[-1]
    kind, lb, par = sig
    exit_lb = 20 if kind == "rsi" else lb

    def close_pos(exit_price, i, why):
        nonlocal cash
        proceeds = pos["qty"] * exit_price * (1.0 - fee)
        cash += proceeds
        pnl = proceeds - pos["entry_fee"] - pos["cost"]
        trades.append({"pnl": pnl, "kind": why})
        return pnl

    for i in idxs:
        bar = bars[i]
        if pending is not None and pos is None:
            sig_i = pending
            atr_v = pre["atr"][sig_i]
            entry = bar["o"] * (1.0 + slip)
            stop_dist = stop_mult * atr_v if atr_v else 0.0
            stop = entry - stop_dist
            if stop_dist > 0 and stop > 0:
                qty = math.floor((cash * RISK / stop_dist) * 1e8) / 1e8
                qty = min(qty, math.floor((cash / (entry * (1.0 + fee))) * 1e8) / 1e8)
                if qty > 0:
                    cost = qty * entry
                    entry_fee = cost * fee
                    cash -= cost + entry_fee
                    pos = {"qty": qty, "entry": entry, "entry_fee": entry_fee, "cost": cost,
                           "stop": stop, "risk_dist": stop_dist,
                           "tp": entry + exit_val * stop_dist if exit_type == "tp" else None,
                           "entry_i": i, "bars": 0}
            pending = None

        if pos is not None:
            exit_price = why = None
            if bar["o"] <= pos["stop"]:
                exit_price, why = bar["o"] * (1.0 - slip), "stop_gap"
            elif pos["tp"] is not None and bar["o"] >= pos["tp"]:
                exit_price, why = bar["o"] * (1.0 + slip), "tp_gap"
            elif bar["l"] <= pos["stop"]:
                exit_price, why = pos["stop"] * (1.0 - slip), "stop"
            elif pos["tp"] is not None and bar["h"] >= pos["tp"]:
                exit_price, why = pos["tp"] * (1.0 - slip), "take_profit"
            else:
                pos["bars"] += 1
                if exit_type == "time" and pos["bars"] >= exit_val:
                    exit_price, why = bar["c"] * (1.0 - slip), "time_exit"
                elif exit_type == "ma":
                    ma = pre["mas"][exit_lb][i]
                    if ma is not None and bar["c"] >= ma:
                        exit_price, why = bar["c"] * (1.0 - slip), "back_to_average"
            if exit_price is not None:
                close_pos(exit_price, i, why)
                pos = None
            else:
                eq = cash + pos["qty"] * bar["c"]
                peak_eq = max(peak_eq, eq)
                max_dd = max(max_dd, (peak_eq - eq) / peak_eq * 100.0)
                continue

        if pos is None and pending is None and i < last_i:
            if signal_ok(pre, bars, i, sig):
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


def build_variants():
    """One small grid per signal family, plus exit levers on the central settings."""
    variants = []
    for lb in (10, 20, 50):
        for k in (1.0, 1.5, 2.0):
            variants.append({"family": "stretch_atr", "sig": ("stretch_atr", lb, k), "exit_type": "ma",
                             "exit_val": None, "stop": 1.5,
                             "label": f"stretch ATR lb{lb} k{k} | exit average | stop 1.5 ATR"})
    for lb in (10, 20, 50):
        for k in (1.0, 2.0, 3.0):
            variants.append({"family": "stretch_pct", "sig": ("stretch_pct", lb, k), "exit_type": "ma",
                             "exit_val": None, "stop": 1.5,
                             "label": f"stretch {k}% lb{lb} | exit average | stop 1.5 ATR"})
    for lb in (20, 50):
        for m in (2.0, 2.5):
            variants.append({"family": "band", "sig": ("band", lb, m), "exit_type": "ma",
                             "exit_val": None, "stop": 1.5,
                             "label": f"band {lb} bars {m} sigma | exit average | stop 1.5 ATR"})
    for r in (20, 30):
        variants.append({"family": "rsi", "sig": ("rsi", 14, r), "exit_type": "ma",
                         "exit_val": None, "stop": 1.5,
                         "label": f"RSI(14) below {r} | exit average | stop 1.5 ATR"})
    # exit levers, one at a time, on central settings of each family
    central = [("stretch_atr", ("stretch_atr", 20, 1.5), "stretch ATR lb20 k1.5"),
               ("stretch_pct", ("stretch_pct", 20, 2.0), "stretch 2% lb20"),
               ("band", ("band", 20, 2.0), "band 20 bars 2.0 sigma"),
               ("rsi", ("rsi", 14, 30), "RSI(14) below 30")]
    for fam, sig, base in central:
        for tp in (1.0, 1.5, 2.0):
            variants.append({"family": fam, "sig": sig, "exit_type": "tp", "exit_val": tp, "stop": 1.5,
                             "label": f"{base} | take profit {tp}x stop"})
        for t in (4, 8, 16, 32):
            variants.append({"family": fam, "sig": sig, "exit_type": "time", "exit_val": t, "stop": 1.5,
                             "label": f"{base} | time exit {t} bars"})
        for st in (1.0, 2.0):
            variants.append({"family": fam, "sig": sig, "exit_type": "ma", "exit_val": None, "stop": st,
                             "label": f"{base} | stop {st} ATR"})
    return variants


def median(vals):
    vals = [v for v in vals if v is not None]
    return statistics.median(vals) if vals else None


def main():
    data = {}
    data_check = []
    for pair, minutes, tf in SERIES:
        bars = W.load_csv(pair, minutes)
        zeros = sum(1 for b in bars if b["v"] <= 0)
        step = minutes * 60
        gaps = sum(1 for a, b in zip(bars, bars[1:]) if b["t"] - a["t"] != step)
        usable = zeros == 0 and gaps == 0 and len(bars) > 200
        data_check.append({"pair": pair, "tf": tf, "bars": len(bars), "zero_volume": zeros,
                           "gaps": gaps, "usable": usable})
        if usable:
            data[(pair, minutes, tf)] = (bars, precompute_mr(bars), W.precompute(bars, tf),
                                         W.precompute(bars, tf))
    print("usable", len(data), "skipped", [d["pair"] + " " + d["tf"] for d in data_check if not d["usable"]])

    variants = build_variants()
    results = []
    trend = []
    for (pair, minutes, tf), (bars, pre, _, wpre) in data.items():
        blocks = BLOCKS_4H if tf != "15m" else BLOCKS_15M
        for blk_name, block in blocks.items():
            tr = W.simulate(bars, wpre, block, {})
            if tr is not None:
                tr.update({"pair": pair, "tf": tf, "block": blk_name})
                trend.append(tr)
            for v in variants:
                r = simulate_mr(bars, pre, block, v["sig"], v["exit_type"], v["exit_val"], v["stop"])
                if r is None:
                    continue
                r.update({"pair": pair, "tf": tf, "block": blk_name, "family": v["family"],
                          "label": v["label"], "exit": v["exit_type"]})
                results.append(r)

    with open("/tmp/mean_reversion_results.json", "w") as fh:
        json.dump({"cost": {"fee": FEE, "slip": SLIP}, "data_check": data_check,
                   "trend_baseline": trend, "results": results}, fh, indent=1)

    def agg(rows):
        return {
            "n": len(rows),
            "ret": median([r["return_pct"] for r in rows]),
            "wr": median([r["win_rate"] for r in rows]),
            "exp": median([r["expectancy"] for r in rows]),
            "dd": median([r["max_dd"] for r in rows]),
            "trades": median([r["trades"] for r in rows]),
        }

    print("\nTREND BASELINE (median across series)")
    for blk in ("tune", "prove", "sealed"):
        print(blk, agg([r for r in trend if r["block"] == blk]))
    print("\nMEAN REVERSION BY FAMILY (all grid points, exit average)")
    for fam in ("stretch_atr", "stretch_pct", "band", "rsi"):
        for blk in ("tune", "prove", "sealed"):
            rows = [r for r in results if r["family"] == fam and r["block"] == blk
                    and "exit average" in r["label"]]
            print(fam, blk, {k: (round(v, 2) if isinstance(v, float) else v) for k, v in agg(rows).items()})
    print("\nEXIT LEVERS (central signal, each family pooled) vs exit average")
    for fam in ("stretch_atr", "stretch_pct", "band", "rsi"):
        for blk in ("tune", "prove", "sealed"):
            base = [r for r in results if r["family"] == fam and r["block"] == blk
                    and r["exit"] == "ma" and r["label"].endswith("stop 1.5 ATR")
                    and "| exit average |" not in r["label"]]
            if not base:
                continue
            print(fam, blk, "base", {k: (round(v, 2) if isinstance(v, float) else v) for k, v in agg(base).items()})
    print("\nEXIT LABELS:")
    for lab in sorted({r["label"] for r in results}):
        print(" ", lab)


if __name__ == "__main__":
    main()
