"""Honest fee retest harness (research only; the live bot does not import this).

Retests the trend family (1d) and a simple day rule (15m) at the true venue fee
of the series, and compares taker entry against maker-only entry.

Data and true venues
--------------------
* data/backtest/{ADA,AVAX,BCH,DOGE,DOT,LINK,LTC,SOL}USD_15.csv: Binance spot
  USDT pairs (tools/fetch_binance_15m.py). Fee: maker 0.10% / taker 0.10%.
* data/backtest/{BTC,ETH}USD_1440.csv: Coinbase Exchange (tools/fetch_history.py).
  Fee: maker 0.40% / taker 0.60%.
* BTC/ETH/XRP 15m and 1h, BTC/ETH/XRP 4h and XRP 1d are skipped: zero-volume
  bars or missing bars. Stock/forex files have zero volume. No data is filled.

Rules
-----
* Trend (1d): close above its 50-bar average, above the prior 20-bar high, and
  the 50-bar average is rising versus 5 bars ago; exit below the 20-bar average
  or a stop at 1.5 x ATR(14).
* Day (15m): close above its 50-bar average and above the prior 20-bar high,
  with higher-timeframe agreement (last closed 4h close above its 50-bar 4h
  average) and the 15m average rising versus 5 bars ago; exit at the UTC day
  close, below the 20-bar average, or a stop at 1.5 x ATR(14), whichever is
  first.  Fill at the next candle open plus slippage.
* Maker-only entry: place a limit at the signal candle close, no price
  improvement. Fill only if a later bar in the next 1..3 bars trades through
  the limit (long: low <= limit). Entry fee is the maker fee, exit fee is the
  taker fee, and slippage is charged on both fills as a conservative cost.
  Otherwise cancel and skip the trade (counted as skipped).
* Sizing: 1% of current equity risked to the initial stop, no leverage,
  $10,000 start, long only. No lookahead: every check uses closed bars.

Blocks
------
4h/1d: tune 2016-06-01..2022-12-31, prove 2023-01-01..2025-06-30,
sealed 2025-07-01..2026-12-29.
15m (files start 2023-12-01): tune 2023-12-01..2024-12-31,
prove 2025-01-01..2025-12-31, sealed 2026-01-01..2026-12-29.

Usage: python3 tools/fee_retest.py   (writes /tmp/fee_retest.json)
"""

import csv
import json
import math
import os
import sys
import bisect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data", "backtest")
SLIP = 0.000155
START_BALANCE = 10000.0
RISK = 0.01

COINBASE = {"maker": 0.004, "taker": 0.006}
BINANCE = {"maker": 0.001, "taker": 0.001}

BLOCKS_SLOW = {"tune": (1464739200, 1672531200), "prove": (1672531200, 1751328000),
               "sealed": (1751328000, 1798502400)}
BLOCKS_FAST = {"tune": (1701388800, 1735689600), "prove": (1735689600, 1767225600),
               "sealed": (1767225600, 1798502400)}

ALTS = ("ADAUSD", "AVAXUSD", "BCHUSD", "DOGEUSD", "DOTUSD", "LINKUSD", "LTCUSD", "SOLUSD")
SLIP_BPS = {"BTCUSD": 0.30, "ETHUSD": 0.75, "XRPUSD": 1.55, "SOLUSD": 1.32}
DEFAULT_SLIP = 0.000155

BASE = {"tp": None, "trail": None, "time": None, "confirm": False, "volume": False,
        "htf": None, "cooldown": 0, "atr_mult": 1.5, "maker": False, "fee": None,
        "old_fee": False}

GRID = [("baseline", {}),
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
        ("maker-only entry", {"maker": True}),
        ("old wrong fee (Coinbase 0.60%)", {"old_fee": True})]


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
    # higher-timeframe agreement: last closed 4h bar close above its 50-bar average
    htf_ok = [False] * n
    if tf != "1d":
        step = 14400
        buckets, order = {}, []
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
            tc = b["t"] + 900
            k = bisect.bisect_right(ends, tc) - 1
            htf_ok[i] = flags[k] if k >= 0 else False
    return {"ma50": ma50, "ma20": ma20, "vma20": vma20, "atr": atr,
            "prior_high": prior_high, "htf_ok": htf_ok, "c": c, "v": v}


def base_signal(pre, bars, i, is_day):
    if i < 55 or i + 1 >= len(bars):
        return False
    ma = pre["ma50"][i]
    ma_prev = pre["ma50"][i - 5]
    ph = pre["prior_high"][i]
    if ma is None or ma_prev is None or ph is None or pre["atr"][i] is None:
        return False
    ok = pre["c"][i] > ma and pre["c"][i] > ph and ma > ma_prev
    if ok and is_day:
        ok = bool(pre["htf_ok"][i])
    return ok


def rates(pair, is_day, p):
    if is_day or pair in ("BTCUSD", "ETHUSD", "XRPUSD"):
        venue = BINANCE if is_day else COINBASE
    else:
        venue = BINANCE
    if p.get("old_fee"):
        return {"maker": 0.004, "taker": 0.006}
    return {"maker": venue["maker"], "taker": venue["taker"]}


def simulate(bars, pre, block, params, pair, is_day):
    start, end = block
    n = len(bars)
    idxs = [i for i, b in enumerate(bars) if start <= b["t"] < end]
    if len(idxs) < 60:
        return None
    p = dict(BASE)
    p.update(params)
    fee = rates(pair, is_day, p)
    slip = SLIP_BPS.get(pair, 0.000155) / 10000.0
    cash = START_BALANCE
    peak_eq = START_BALANCE
    max_dd = 0.0
    trades = []
    pos = None
    pending = None
    maker_wait = None
    cooldown_until = -1
    last_i = idxs[-1]
    skipped = 0

    def close_pos(exit_price, i, kind):
        nonlocal cash
        proceeds = pos["qty"] * exit_price * (1.0 - fee["taker"])
        cash += proceeds
        pnl = proceeds - pos["entry_fee"] - pos["cost"]
        trades.append({"pnl": pnl, "kind": kind})
        return pnl

    def open_pos(entry, sig_i, i, fee_rate):
        nonlocal cash
        stop_dist = p["atr_mult"] * pre["atr"][sig_i]
        if stop_dist <= 0 or entry <= 0:
            return None
        stop = entry - stop_dist
        eq = cash
        qty = math.floor((eq * RISK / stop_dist) * 1e8) / 1e8
        qty = min(qty, math.floor((cash / (entry * (1.0 + fee_rate))) * 1e8) / 1e8)
        if qty <= 0:
            return None
        cost = qty * entry
        entry_fee = cost * fee_rate
        cash -= cost + entry_fee
        return {"qty": qty, "entry": entry, "entry_fee": entry_fee, "cost": cost,
                "stop": stop, "risk_dist": stop_dist, "peak": entry,
                "tp": entry + p["tp"] * stop_dist if p["tp"] else None,
                "entry_i": i, "bars": 0}

    for i in idxs:
        bar = bars[i]
        # maker fill check: bars after the signal bar, up to 3 bars
        if pos is None and maker_wait is not None:
            sig_i, limit, left = maker_wait
            if bar["l"] <= limit:
                pos = open_pos(limit * (1.0 + slip), sig_i, i, fee["maker"])
                maker_wait = None
                if pos is None:
                    skipped += 1
            else:
                left -= 1
                maker_wait = (sig_i, limit, left) if left > 0 else None
                if maker_wait is None:
                    skipped += 1
        # taker fill at this bar's open
        if pos is None and pending is not None:
            sig_i = pending
            pending = None
            pos = open_pos(bar["o"] * (1.0 + slip), sig_i, i, fee["taker"])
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
                day_end = is_day and (i + 1 >= len(bars) or (bars[i + 1]["t"] // 86400) != (bar["t"] // 86400))
                if p["time"] and pos["bars"] >= p["time"]:
                    exit_price, kind = bar["c"] * (1.0 - slip), "time_exit"
                elif day_end:
                    exit_price, kind = bar["c"] * (1.0 - slip), "day_end"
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
                eq = cash + pos["qty"] * bar["c"]
                peak_eq = max(peak_eq, eq)
                max_dd = max(max_dd, (peak_eq - eq) / peak_eq * 100.0)
                continue
        # look for a signal at this bar's close (fills next bar)
        if pos is None and pending is None and maker_wait is None and i >= cooldown_until and i < last_i:
            ok = base_signal(pre, bars, i, is_day)
            if ok and p["confirm"]:
                ok = i >= 1 and base_signal(pre, bars, i - 1, is_day)
            if ok and p["volume"]:
                vma = pre["vma20"][i]
                ok = bool(vma is not None and pre["v"][i] > vma * 1.0)
            if ok and p["htf"]:
                ok = bool(pre["htf_ok"][i]) if not is_day else True
            if ok:
                if p["maker"]:
                    maker_wait = (i, bar["c"], 3)
                else:
                    pending = i
        eq = cash + (pos["qty"] * bars[i]["c"] if pos is not None else 0.0)
        peak_eq = max(peak_eq, eq)
        max_dd = max(max_dd, (peak_eq - eq) / peak_eq * 100.0)

    if pos is not None:
        close_pos(bars[last_i]["c"] * (1.0 - slip), last_i, "end_of_data")
    pnls = [t["pnl"] for t in trades]
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x <= 0]
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0
    return {"trades": len(pnls), "skipped": skipped,
            "win_rate": (100.0 * len(wins) / len(pnls)) if pnls else None,
            "avg_win": avg_win, "avg_loss": avg_loss,
            "payoff": (avg_win / abs(avg_loss)) if losses and avg_loss != 0 else None,
            "expectancy": (sum(pnls) / len(pnls)) if pnls else 0.0,
            "total_pnl": sum(pnls),
            "return_pct": (cash / START_BALANCE - 1.0) * 100.0,
            "max_dd": max_dd}


def median(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2.0


def main():
    series = []
    skipped = []
    for pair in ("BTCUSD", "ETHUSD", "XRPUSD"):
        for minutes, tf in ((240, "4h"), (1440, "1d")):
            bars = load_csv(pair, minutes)
            step = minutes * 60
            ts = [b["t"] for b in bars]
            gaps = sum(1 for a, b in zip(ts, ts[1:]) if b - a != step)
            zeros = sum(1 for b in bars if b["v"] <= 0)
            if gaps or zeros:
                skipped.append({"pair": pair, "tf": tf, "bars": len(bars), "gaps": gaps, "zero_volume": zeros})
                continue
            series.append((pair, tf, bars, "Coinbase Exchange"))
    for pair in ALTS:
        bars = load_csv(pair, 15)
        ts = [b["t"] for b in bars]
        gaps = sum(1 for a, b in zip(ts, ts[1:]) if b - a != 900)
        zeros = sum(1 for b in bars if b["v"] <= 0)
        if gaps or zeros:
            skipped.append({"pair": pair, "tf": "15m", "bars": len(bars), "gaps": gaps, "zero_volume": zeros})
            continue
        series.append((pair, "15m", bars, "Binance spot USDT"))
    rows = []
    for pair, tf, bars, venue in series:
        pre = precompute(bars, tf)
        is_day = tf == "15m"
        blocks = BLOCKS_FAST if is_day else BLOCKS_SLOW
        family = "day 15m" if is_day else "trend " + tf
        for label, overrides in GRID:
            for blk_name, block in blocks.items():
                r = simulate(bars, pre, block, overrides, pair, is_day)
                if r is None:
                    continue
                r.update({"pair": pair, "tf": tf, "family": family, "venue": venue,
                          "lever": label, "block": blk_name})
                rows.append(r)
    out = {"data": [{"pair": p, "tf": tf, "venue": v} for p, tf, _, v in series],
           "skipped": skipped, "rows": rows}
    with open("/tmp/fee_retest.json", "w") as fh:
        json.dump(out, fh)
    print("series", len(series), "rows", len(rows), "skipped", len(skipped))
    for family in sorted({r["family"] for r in rows}):
        for blk in ("tune", "prove", "sealed"):
            for label in ("baseline", "maker-only entry", "old wrong fee (Coinbase 0.60%)",
                          "take profit 1.0x stop", "time exit 8 bars"):
                xs = [r for r in rows if r["family"] == family and r["block"] == blk and r["lever"] == label]
                if not xs:
                    continue
                print(family, blk, label, "n", len(xs),
                      "WR %.1f%%" % (median([x["win_rate"] for x in xs]) or 0),
                      "exp $%.2f" % median([x["expectancy"] for x in xs]),
                      "ret %.1f%%" % median([x["return_pct"] for x in xs]),
                      "dd %.1f%%" % median([x["max_dd"] for x in xs]),
                      "trades %d" % median([x["trades"] for x in xs]))


if __name__ == "__main__":
    main()
