"""Multi-timeframe trend confirmation study (READ ONLY research tool).

Rule tested
-----------
Entry timeframe signal (default 15m): the existing trend rule in rules.py
(close above the entry average, entry average rising over slope_lb bars,
fresh N-bar higher high; mirrored for shorts). A slower timeframe confirms
only when closed candles built from the entry bars show the same side of the
same entry average and that average moving the same way. No lookahead: a slower
bucket is used only when its close is at or before the entry candle close.

Costs and fills match Gate V2 / challenge_daytrader_study:
  * Binance spot USDT 15m data in data/research_intraday
  * 0.10% fee per fill, measured symbol slippage, next-open fills
  * stops inside the bar, gap through stop at open
  * shorts allowed and pay 0.03%/day borrow; paper funding 8%/year
  * fast challenge rule: 2% risk, 5x leverage; slow 4h-style rule: 1% risk, 1x
  * exits: plain trend exit on the entry timeframe, and break-even after +1R
    (stop moves to cover both fees after +1R of open profit)

Only the sealed unseen block from Gate V2 is reported. No setting is tuned on
unseen data and Gate V2 thresholds are used unchanged.

Run: python3 tools/multi_timeframe_study.py
Output: data/multi_timeframe_study_20270102.json
"""
import argparse
import csv
import datetime as dt
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bt_engine  # noqa: E402
import gate_v2  # noqa: E402
import price_action_research as par  # noqa: E402
import rules  # noqa: E402

SYMBOLS = ("BTC", "ETH", "XRP", "SOL")
OUT = os.path.join(ROOT, "data", "multi_timeframe_study_20270102.json")
START_BALANCE = 10000.0
FEE = 0.0010
BORROW_RATE = 0.0003
SPLIT = "sealed"


def load_5m(coin):
    path = os.path.join(ROOT, "data", "research_intraday", f"{coin}USDT_5m.csv")
    if not os.path.exists(path):
        return None
    t, o, h, l, c, v = [], [], [], [], [], []
    with open(path, newline="", encoding="utf-8") as fh:
        r = csv.reader(fh)
        header = next(r)
        idx = {name.strip(): i for i, name in enumerate(header)}
        for row in r:
            if not row:
                continue
            try:
                ti = int(float(row[idx["t"]]))
                oi, hi, li, ci, vi = (float(row[idx[k]]) for k in ("o", "h", "l", "c", "v"))
            except (ValueError, IndexError):
                continue
            if min(oi, hi, li, ci) <= 0 or hi < li:
                continue
            t.append(ti); o.append(oi); h.append(hi); l.append(li); c.append(ci); v.append(vi)
    return {"t": t, "o": o, "h": h, "l": l, "c": c, "v": v}


def dict_to_bars(s):
    return [{"t": s["t"][i], "o": s["o"][i], "h": s["h"][i], "l": s["l"][i],
             "c": s["c"][i], "v": s["v"][i]} for i in range(len(s["t"]))]


def make_base_data(symbols):
    data = {}
    for coin in symbols:
        base = dict_to_bars(par.load_15m(coin))
        data[coin] = {
            "15m": base,
            "30m": rules.resample_closed(base, 15, 30),
            "1h": rules.resample_closed(base, 15, 60),
        }
    return data


def trend_params(variant, entry_tf, confirm_tfs, exit_plan):
    if variant == "fast_challenge":
        p = {
            "entry_ma": 10, "breakout": 3, "slope_lb": 2, "exit_ma": 10,
            "stop_mode": "atr", "stop_value": 2.0, "atr_period": 14,
            "risk_pct": 0.02, "leverage": 5.0, "leverage_max": 5.0,
        }
    else:
        p = {
            "entry_ma": 100, "breakout": 55, "slope_lb": 5, "exit_ma": 100,
            "stop_mode": "atr", "stop_value": 3.0, "atr_period": 14,
            "risk_pct": 0.01, "leverage": 1.0, "leverage_max": 1.0,
        }
    p.update({
        "strategy": "trend", "allow_shorts": True, "entry_type": "breakout",
        "fee": FEE, "slippage": 0.000155, "starting_balance": START_BALANCE,
        "slippage_by_symbol": {c: par.SLIP[c] / 10000.0 for c in SYMBOLS},
        "timeframe": entry_tf, "confirm_timeframes": list(confirm_tfs),
        "break_even_after_r": 1.0 if exit_plan == "break_even_1r" else 0.0,
    })
    return p


def summarize(runs, seconds):
    trades = []
    total_return = 0.0
    worst_dd = 0.0
    raw = blocked = confirmed = 0
    blocked_by_tf = {}
    symbols = set()
    for coin, res in runs:
        st = res["stats"]
        trades.extend(res["trades"])
        total_return += st["total_return_pct"]
        worst_dd = max(worst_dd, st["max_drawdown_pct"])
        raw += st.get("signals_raw", 0)
        blocked += st.get("signals_blocked", 0)
        confirmed += st.get("signals_confirmed", 0)
        for tf, cnt in (st.get("signals_blocked_by_tf") or {}).items():
            blocked_by_tf[tf] = blocked_by_tf.get(tf, 0) + cnt
        if res["trades"]:
            symbols.add(coin)
    n = len(trades)
    wins = [x for x in trades if x["pnl"] > 0]
    losses = [x for x in trades if x["pnl"] <= 0]
    gp = sum(x["pnl"] for x in wins)
    gl = -sum(x["pnl"] for x in losses)
    extra = bt_engine.trade_extra_stats(trades)
    pf = (gp / gl) if gl > 0 else None
    out = {
        "trades": n,
        "trades_per_week": round(n / (seconds / (7.0 * 86400.0)), 2) if seconds > 0 else 0.0,
        "win_rate_pct": round(len(wins) / n * 100.0, 2) if n else 0.0,
        "profit_factor": round(pf, 3) if pf is not None else None,
        "net_return_pct": round(total_return / len(runs), 2) if runs else 0.0,
        "avg_trade_usd": round(extra["avg_trade_usd"], 2),
        "worst_drawdown_pct": round(worst_dd, 2),
        "longest_losing_streak": extra["longest_losing_streak"],
        "avg_win_usd": round(extra["avg_win"], 2),
        "avg_loss_usd": round(extra["avg_loss"], 2),
        "avg_win_loss_ratio": round(extra["avg_win_loss_ratio"], 2) if extra["avg_win_loss_ratio"] is not None else None,
        "symbols_with_trades": len(symbols),
        "symbols": sorted(symbols),
        "raw_signals": raw,
        "signals_blocked": blocked,
        "signals_confirmed": confirmed,
        "signals_blocked_by_tf": blocked_by_tf,
        "total_pnl_usd": round(sum(x["pnl"] for x in trades), 2),
        "median_trade_usd": round(sorted(x["pnl"] for x in trades)[len(trades) // 2], 2) if trades else 0.0,
    }
    out["gate_v2"] = gate_v2.evaluate(out)
    return out


def run_case(data, symbols, variant, exit_plan, entry_tf, confirm_tfs):
    params = trend_params(variant, entry_tf, confirm_tfs, exit_plan)
    start_ts, end_ts = par.SPLITS[SPLIT]
    runs = []
    for coin in symbols:
        bars = data[coin][entry_tf]
        series = [{"key": coin, "label": f"{coin}/USDT", "pair": f"{coin}/USDT", "bars": bars}]
        res = bt_engine.simulate(series, params, start_ts, end_ts)
        runs.append((coin, res))
    seconds = end_ts - start_ts
    return summarize(runs, seconds)


def cases_for_timeframe(entry_tf):
    if entry_tf == "15m":
        return [
            ("15m alone", "15m", []),
            ("15m + 30m confirm", "15m", ["30m"]),
            ("15m + 1h confirm", "15m", ["1h"]),
            ("15m + both", "15m", ["30m", "1h"]),
            ("30m alone", "30m", []),
            ("1h alone", "1h", []),
        ]
    if entry_tf == "5m":
        return [
            ("5m alone", "5m", []),
            ("5m + 15m confirm", "5m", ["15m"]),
            ("5m + 30m confirm", "5m", ["30m"]),
        ]
    return []


def compare_to_baseline(rows):
    base = {}
    for row in rows:
        if row["case"].endswith("alone") and row["entry_timeframe"] == "15m":
            base[(row["variant"], row["exit_plan"])] = row
    for row in rows:
        b = base.get((row["variant"], row["exit_plan"]))
        if not b or row is b:
            row["vs_15m_baseline"] = None
            continue
        deltas = {
            "trades": row["trades"] - b["trades"],
            "profit_factor": round(row["profit_factor"] - b["profit_factor"], 3)
            if row["profit_factor"] is not None and b["profit_factor"] is not None else None,
            "net_return_pct": round(row["net_return_pct"] - b["net_return_pct"], 2),
            "avg_trade_usd": round(row["avg_trade_usd"] - b["avg_trade_usd"], 2),
            "worst_drawdown_pct": round(row["worst_drawdown_pct"] - b["worst_drawdown_pct"], 2),
        }
        pf_better = deltas["profit_factor"] is not None and deltas["profit_factor"] > 0
        net_better = deltas["net_return_pct"] > 0
        avg_better = deltas["avg_trade_usd"] > 0
        if row["signals_blocked"] == 0:
            effect = "no signals blocked"
        elif pf_better and net_better and avg_better:
            effect = "helped"
        elif not pf_better and not net_better and not avg_better:
            effect = "hurt"
        else:
            effect = "mixed"
        row["vs_15m_baseline"] = {"deltas": deltas, "effect": effect}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()
    t0 = time.time()
    print("loading 15m data ...", flush=True)
    data = make_base_data(SYMBOLS)
    print(f"loaded in {time.time() - t0:.1f}s", flush=True)

    five_min = {c: load_5m(c) for c in SYMBOLS}
    five_symbols = [c for c in SYMBOLS if five_min[c] and len(five_min[c]["t"]) > 0]
    five_note = ""
    if five_symbols:
        for c in five_symbols:
            bars5 = dict_to_bars(five_min[c])
            data[c]["5m"] = bars5
        print(f"5m data found for {five_symbols}", flush=True)
    else:
        five_note = "No 5m files found in data/research_intraday; 5m cases skipped."

    rows = []
    for variant in ("fast_challenge", "slow_4h_style"):
        for exit_plan in ("baseline", "break_even_1r"):
            for name, entry_tf, confirm_tfs in cases_for_timeframe("15m"):
                t1 = time.time()
                m = run_case(data, SYMBOLS, variant, exit_plan, entry_tf, confirm_tfs)
                row = {"variant": variant, "exit_plan": exit_plan, "case": name,
                       "entry_timeframe": entry_tf, "confirm_timeframes": confirm_tfs}
                row.update(m)
                rows.append(row)
                print(f"{variant} {exit_plan} {name}: n={m['trades']} PF={m['profit_factor']} "
                      f"net={m['net_return_pct']} avg={m['avg_trade_usd']} dd={m['worst_drawdown_pct']} "
                      f"blocked={m['signals_blocked']}/{m['raw_signals']} V2={m['gate_v2']['passed']} "
                      f"({time.time() - t1:.1f}s)", flush=True)
    if five_symbols:
        for variant in ("fast_challenge", "slow_4h_style"):
            for exit_plan in ("baseline", "break_even_1r"):
                for name, entry_tf, confirm_tfs in cases_for_timeframe("5m"):
                    # 5m entry bars from the 5m file; slower confirmations are
                    # built from those same 5m bars by rules/bt_engine.
                    t1 = time.time()
                    params = trend_params(variant, entry_tf, confirm_tfs, exit_plan)
                    start_ts, end_ts = par.SPLITS[SPLIT]
                    runs = []
                    for coin in five_symbols:
                        bars = dict_to_bars(five_min[coin])
                        series = [{"key": coin, "label": f"{coin}/USDT", "pair": f"{coin}/USDT", "bars": bars}]
                        res = bt_engine.simulate(series, params, start_ts, end_ts)
                        runs.append((coin, res))
                    m = summarize(runs, end_ts - start_ts)
                    row = {"variant": variant, "exit_plan": exit_plan, "case": name,
                           "entry_timeframe": entry_tf, "confirm_timeframes": confirm_tfs}
                    row.update(m)
                    rows.append(row)
                    print(f"{variant} {exit_plan} {name}: n={m['trades']} PF={m['profit_factor']} "
                          f"V2={m['gate_v2']['passed']} ({time.time() - t1:.1f}s)", flush=True)
    compare_to_baseline(rows)

    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": ("Multi-timeframe trend confirmation on closed resampled candles, sealed unseen "
                   "Gate V2 block only; fixed settings, no tuning on unseen data. Uses bt_engine.py "
                   "and rules.py, same costs and Gate V2 test as the challenge review."),
        "symbols": list(SYMBOLS),
        "split": SPLIT,
        "split_range": list(par.SPLITS[SPLIT]),
        "costs": {"fee_per_fill": FEE, "slippage_bps": {c: par.SLIP[c] for c in SYMBOLS},
                  "short_borrow_daily": BORROW_RATE},
        "settings": {
            "fast_challenge": {"entry_ma": 10, "breakout": 3, "slope_lb": 2, "exit_ma": 10,
                               "stop": "2 x ATR(14)", "risk_pct": 0.02, "leverage": 5.0},
            "slow_4h_style": {"entry_ma": 100, "breakout": 55, "slope_lb": 5, "exit_ma": 100,
                              "stop": "3 x ATR(14)", "risk_pct": 0.01, "leverage": 1.0},
        },
        "gate_v2": gate_v2.THRESHOLDS,
        "five_minute_data": {"available": bool(five_symbols), "symbols": five_symbols, "note": five_note},
        "results": rows,
        "runtime_seconds": round(time.time() - t0, 1),
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print(f"wrote {args.out} in {out['runtime_seconds']}s", flush=True)


if __name__ == "__main__":
    main()
