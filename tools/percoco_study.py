"""Percoco change-of-character + fair-value-gap model study (READ ONLY).

Paper research only. No live bot, config, state or open position is changed.

Rule path: rules.percoco_setups (structure, CHOCH, FVG) and bt_engine
(_simulate_percoco), the same research engine path used for Gate V2.

Data: cached Binance spot USDT 15m for BTC, ETH, XRP in data/research_intraday.
No 5m or 1m files exist for these symbols; the tool says so and does not invent
faster data.

Gate V2 is used exactly as in gate_v2.py on the sealed unseen block only:
pooled trades across BTC, ETH, XRP, at least 30 trades, at least 2 symbols,
profit factor > 1.2, net after fees > 0, average trade > 0, worst drawdown < 25%.

Costs:
  * taker mode: 0.10% fee on every fill (Binance/Bybit spot Regular User).
  * maker mode: 0.02% maker fee on limit fills (entry and target), 0.055% taker
    fee on stop, break-even and end-of-data exits (Bybit Futures Standard
    Regular User, recorded in docs/DAILY_PROFIT_FEASIBILITY.md).
  * measured symbol slippage on every fill in both modes: BTC 0.30 bps,
    ETH 0.75 bps, XRP 1.55 bps.
  * short borrow 0.03% per day on short notional.

Run: python3 tools/percoco_study.py
Output: data/percoco_study_20270102.json
"""
import argparse
import bisect
import datetime as dt
import json
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bt_engine  # noqa: E402
import gate_v2  # noqa: E402
import price_action_research as par  # noqa: E402
import rules  # noqa: E402

SYMBOLS = ("BTC", "ETH", "XRP")
OUT = os.path.join(ROOT, "data", "percoco_study_20270102.json")
SPLIT = "sealed"
START_BALANCE = 10000.0
FEE = 0.0010
MAKER_FEE = 0.0002
TAKER_FEE = 0.00055
BORROW_RATE = 0.0003
TARGET_R = 4.0
RANDOM_SAMPLES_PER_SYMBOL = 3000
RANDOM_SEED = 20270102


def dict_to_bars(s):
    return [{"t": s["t"][i], "o": s["o"][i], "h": s["h"][i], "l": s["l"][i],
             "c": s["c"][i], "v": s["v"][i]} for i in range(len(s["t"]))]


def make_data():
    return {coin: dict_to_bars(par.load_15m(coin)) for coin in SYMBOLS}


def base_params():
    return {
        "strategy": "percoco", "pivot_n": 2, "atr_period": 14,
        "gap_age_limit": 16, "min_gap_atr": 0.25, "session": "all_day",
        "target_r": 4.0, "stop_type": "gap", "stop_buffer_atr": 0.1,
        "fee_mode": "taker", "fee": FEE, "maker_fee": MAKER_FEE, "taker_fee": TAKER_FEE,
        "slippage": 0.000155, "risk_pct": 0.01, "starting_balance": START_BALANCE,
        "leverage": 1.0, "leverage_max": 1.0, "allow_shorts": True,
        "slippage_by_symbol": {c: par.SLIP[c] / 10000.0 for c in SYMBOLS},
    }


def build_configs():
    """Main grid plus one-way gap-age and minimum-gap tables; deduplicated."""
    configs = {}
    order = []

    def add(groups, **over):
        p = base_params()
        p.update(over)
        key = (p["session"], p["target_r"], p["stop_type"], p["fee_mode"],
               p["gap_age_limit"], p["min_gap_atr"])
        if key not in configs:
            configs[key] = {"params": p, "groups": set()}
            order.append(key)
        configs[key]["groups"].update(groups)

    for session in ("all_day", "ny_open"):
        for target_r in (2.0, 3.0, 4.0):
            for stop_type in ("gap", "swing"):
                for fee_mode in ("taker", "maker"):
                    add(["main"], session=session, target_r=target_r,
                        stop_type=stop_type, fee_mode=fee_mode)
    for age in (8, 16, 32, 64):
        for fee_mode in ("taker", "maker"):
            add(["gap_age"], gap_age_limit=age, fee_mode=fee_mode)
    for mg in (0.0, 0.1, 0.25, 0.5, 1.0):
        for fee_mode in ("taker", "maker"):
            add(["min_gap"], min_gap_atr=mg, fee_mode=fee_mode)
    return [(configs[k]["params"], sorted(configs[k]["groups"])) for k in order]


def summarize(runs, seconds):
    trades = []
    total_return = 0.0
    worst_dd = 0.0
    setups = entries = 0
    symbols = set()
    exit_kinds = {}
    for coin, res in runs:
        st = res["stats"]
        trades.extend(res["trades"])
        total_return += st["total_return_pct"]
        worst_dd = max(worst_dd, st["max_drawdown_pct"])
        setups += st.get("setups", 0)
        entries += st.get("entries", 0)
        for k, v in (st.get("exit_kinds") or {}).items():
            exit_kinds[k] = exit_kinds.get(k, 0) + v
        if res["trades"]:
            symbols.add(coin)
    trades_sorted = sorted(trades, key=lambda x: (x["exit_t"], x["entry_t"]))
    n = len(trades)
    wins = [x for x in trades if x["pnl"] > 0]
    losses = [x for x in trades if x["pnl"] <= 0]
    gp = sum(x["pnl"] for x in wins)
    gl = -sum(x["pnl"] for x in losses)
    pf = (gp / gl) if gl > 0 else None
    win_rs = [x["r_multiple"] for x in trades if x["pnl"] > 0]
    loss_rs = [x["r_multiple"] for x in trades if x["pnl"] <= 0]
    streak = longest = 0
    for x in trades_sorted:
        if x["pnl"] <= 0:
            streak += 1
            longest = max(longest, streak)
        else:
            streak = 0
    out = {
        "trades": n,
        "trades_per_week": round(n / (seconds / (7.0 * 86400.0)), 2) if seconds > 0 else 0.0,
        "win_rate_pct": round(len(wins) / n * 100.0, 2) if n else 0.0,
        "profit_factor": round(pf, 3) if pf is not None else None,
        "net_return_pct": round(total_return / len(runs), 2) if runs else 0.0,
        "avg_trade_usd": round(sum(x["pnl"] for x in trades) / n, 2) if n else 0.0,
        "avg_win_r": round(sum(win_rs) / len(win_rs), 3) if win_rs else 0.0,
        "avg_loss_r": round(sum(loss_rs) / len(loss_rs), 3) if loss_rs else 0.0,
        "avg_trade_r": round(sum(x["r_multiple"] for x in trades) / n, 3) if n else 0.0,
        "worst_drawdown_pct": round(worst_dd, 2),
        "longest_losing_streak": longest,
        "avg_win_usd": round(gp / len(wins), 2) if wins else 0.0,
        "avg_loss_usd": round(-gl / len(losses), 2) if losses else 0.0,
        "symbols_with_trades": len(symbols),
        "symbols": sorted(symbols),
        "setups": setups,
        "entries": entries,
        "exit_kinds": exit_kinds,
        "total_pnl_usd": round(sum(x["pnl"] for x in trades), 2),
    }
    out["gate_v2"] = gate_v2.evaluate(out)
    return out


def run_config(data, events, params, start_ts, end_ts):
    runs = []
    for coin in SYMBOLS:
        series = [{"key": coin, "label": f"{coin}/USDT", "pair": f"{coin}/USDT",
                   "bars": data[coin]}]
        res = bt_engine.simulate(series, params, start_ts, end_ts,
                                 events_by_key={coin: events[coin]})
        runs.append((coin, res))
    return summarize(runs, end_ts - start_ts)


def rolling_atr(bars, period=14):
    n = len(bars)
    atr = [None] * n
    if n <= period:
        return atr
    tr = [0.0] * n
    for k in range(1, n):
        pc = bars[k - 1]["c"]
        tr[k] = max(bars[k]["h"] - bars[k]["l"], abs(bars[k]["h"] - pc), abs(bars[k]["l"] - pc))
    run = sum(tr[1:period + 1])
    atr[period] = run / period
    for k in range(period + 1, n):
        run += tr[k] - tr[k - period]
        atr[k] = run / period
    return atr


def random_payoff(data, start_ts, end_ts, samples_per_symbol=RANDOM_SAMPLES_PER_SYMBOL):
    """Random entries with fixed 4R target and break-even at a new swing high.

    Each sample is independent (no compounding): entry at the next bar open
    with adverse slippage, initial stop 1 x ATR(14), target 4R, and the stop
    moves to entry when a new confirmed swing high (long) or swing low (short)
    forms after entry. Fees and slippage are charged on both fills. The
    break-even needed win rate is solved from the sample average win R and
    sample average loss R: w = -avg_loss_r / (avg_win_r - avg_loss_r).
    """
    rnd = random.Random(RANDOM_SEED)
    samples_by_fee = {"taker": [], "maker": []}
    for coin in SYMBOLS:
        bars = data[coin]
        n = len(bars)
        times = [b["t"] for b in bars]
        highs = [b["h"] for b in bars]
        lows = [b["l"] for b in bars]
        atr = rolling_atr(bars, 14)
        si = bisect.bisect_left(times, start_ts)
        ei = bisect.bisect_right(times, end_ts) - 1
        candidates = [i for i in range(si, max(si, ei - 2)) if atr[i] and atr[i] > 0]
        if not candidates:
            continue
        take = min(samples_per_symbol, len(candidates))
        chosen = rnd.sample(candidates, take)
        slip = par.SLIP[coin] / 10000.0
        for i in sorted(chosen):
            side = "long" if rnd.random() < 0.5 else "short"
            entry_i = i + 1
            raw_entry = bars[entry_i]["o"]
            entry_price = raw_entry * (1.0 + slip) if side == "long" else raw_entry * (1.0 - slip)
            risk_dist = atr[i]
            stop = entry_price - risk_dist if side == "long" else entry_price + risk_dist
            target = entry_price + TARGET_R * risk_dist if side == "long" else entry_price - TARGET_R * risk_dist
            be_armed = False
            exit_raw = None
            exit_kind = None
            exit_i = None
            for j in range(entry_i + 1, ei + 1):
                bar = bars[j]
                if side == "long":
                    if bar["o"] <= stop:
                        exit_raw, exit_kind = bar["o"], ("break_even" if be_armed else "stop_gap")
                    elif bar["l"] <= stop:
                        exit_raw, exit_kind = stop, ("break_even" if be_armed else "stop")
                    elif bar["h"] >= target:
                        exit_raw, exit_kind = target, "target"
                else:
                    if bar["o"] >= stop:
                        exit_raw, exit_kind = bar["o"], ("break_even" if be_armed else "stop_gap")
                    elif bar["h"] >= stop:
                        exit_raw, exit_kind = stop, ("break_even" if be_armed else "stop")
                    elif bar["l"] <= target:
                        exit_raw, exit_kind = target, "target"
                if exit_kind is not None:
                    exit_i = j
                    break
                pidx = j - 2
                if not be_armed and pidx > entry_i and pidx - 2 >= 0:
                    if side == "long":
                        hp = highs[pidx]
                        if (hp > entry_price and hp > max(highs[pidx - 2:pidx])
                                and hp > max(highs[pidx + 1:j + 1])):
                            stop = max(stop, entry_price)
                            be_armed = True
                    else:
                        lp = lows[pidx]
                        if (lp < entry_price and lp < min(lows[pidx - 2:pidx])
                                and lp < min(lows[pidx + 1:j + 1])):
                            stop = min(stop, entry_price)
                            be_armed = True
            if exit_kind is None:
                exit_i = ei
                exit_raw = bars[ei]["c"]
                exit_kind = "end_of_data"
            exit_t = bars[exit_i]["t"]
            entry_t = bars[entry_i]["t"]
            for fee_mode in ("taker", "maker"):
                if fee_mode == "taker":
                    fee_entry, fee_exit = FEE, FEE
                else:
                    fee_entry = MAKER_FEE
                    fee_exit = MAKER_FEE if exit_kind == "target" else TAKER_FEE
                exit_price = exit_raw * (1.0 - slip) if side == "long" else exit_raw * (1.0 + slip)
                gross = (exit_price - entry_price) if side == "long" else (entry_price - exit_price)
                fees = entry_price * fee_entry + exit_price * fee_exit
                borrow = (entry_price * BORROW_RATE * max(0, exit_t - entry_t) / 86400.0
                          if side == "short" else 0.0)
                r_mult = (gross - fees - borrow) / risk_dist if risk_dist > 0 else 0.0
                samples_by_fee[fee_mode].append({
                    "symbol": coin, "side": side, "r": r_mult, "exit_kind": exit_kind,
                    "be_armed": be_armed,
                })
    out = {}
    for fee_mode in ("taker", "maker"):
        rows = samples_by_fee[fee_mode]
        wins = [x["r"] for x in rows if x["r"] > 0]
        losses = [x["r"] for x in rows if x["r"] <= 0]
        n = len(rows)
        avg_win = sum(wins) / len(wins) if wins else 0.0
        avg_loss = sum(losses) / len(losses) if losses else 0.0
        avg_r = sum(x["r"] for x in rows) / n if n else 0.0
        gp = sum(x["r"] for x in rows if x["r"] > 0)
        gl = -sum(x["r"] for x in rows if x["r"] <= 0)
        kinds = {}
        for x in rows:
            kinds[x["exit_kind"]] = kinds.get(x["exit_kind"], 0) + 1
        required = (-avg_loss / (avg_win - avg_loss)) if (avg_win > 0 and avg_loss < 0) else None
        out[fee_mode] = {
            "samples": n,
            "win_rate_pct": round(len(wins) / n * 100.0, 2) if n else 0.0,
            "required_win_rate_pct": round(required * 100.0, 2) if required is not None else None,
            "zero_fee_required_win_rate_pct": round(1.0 / (1.0 + TARGET_R) * 100.0, 2),
            "avg_r": round(avg_r, 4),
            "avg_win_r": round(avg_win, 4),
            "avg_loss_r": round(avg_loss, 4),
            "profit_factor": round(gp / gl, 3) if gl > 0 else None,
            "total_r": round(sum(x["r"] for x in rows), 2),
            "exit_kinds": kinds,
            "exit_kind_pct": {k: round(v / n * 100.0, 2) for k, v in sorted(kinds.items())} if n else {},
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()
    t0 = time.time()
    print("loading 15m data ...", flush=True)
    data = make_data()
    print(f"loaded in {time.time() - t0:.1f}s", flush=True)
    faster = {}
    for tf in ("5m", "1m"):
        found = [c for c in SYMBOLS
                 if os.path.exists(os.path.join(ROOT, "data", "research_intraday", f"{c}USDT_{tf}.csv"))]
        faster[tf] = {"files_found": found, "available": len(found) == len(SYMBOLS)}
    print("faster data check:", faster, flush=True)

    t1 = time.time()
    events = {coin: rules.percoco_setups(data[coin], 2, 14, 0.1) for coin in SYMBOLS}
    print("setups:", {c: len(events[c]) for c in SYMBOLS}, f"({time.time() - t1:.1f}s)", flush=True)

    start_ts, end_ts = par.SPLITS[SPLIT]
    configs = build_configs()
    rows = []
    for idx, (params, groups) in enumerate(configs, 1):
        t2 = time.time()
        m = run_config(data, events, params, start_ts, end_ts)
        row = {
            "groups": groups,
            "settings": {k: params[k] for k in (
                "gap_age_limit", "min_gap_atr", "session", "target_r", "stop_type",
                "stop_buffer_atr", "fee_mode", "fee", "maker_fee", "taker_fee")},
        }
        row.update(m)
        rows.append(row)
        print(f"[{idx}/{len(configs)}] {row['settings']} n={m['trades']} PF={m['profit_factor']} "
              f"net={m['net_return_pct']} avgR={m['avg_trade_r']} dd={m['worst_drawdown_pct']} "
              f"V2={m['gate_v2']['passed']} ({time.time() - t2:.1f}s)", flush=True)

    t3 = time.time()
    print("running random payoff test ...", flush=True)
    random_results = random_payoff(data, start_ts, end_ts)
    print("random payoff:", json.dumps(random_results), f"({time.time() - t3:.1f}s)", flush=True)

    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": ("Percoco change-of-character + fair-value-gap model on closed 15m candles, "
                   "sealed unseen Gate V2 block only; fixed settings, no tuning on unseen data; "
                   "engine path rules.percoco_setups + bt_engine._simulate_percoco."),
        "symbols": list(SYMBOLS),
        "split": SPLIT,
        "split_range": list(par.SPLITS[SPLIT]),
        "faster_data": faster,
        "costs": {
            "taker": {"fee_per_fill": FEE},
            "maker": {"maker_fee": MAKER_FEE, "taker_exit_fee": TAKER_FEE,
                      "note": "maker fee on limit entry/target; taker fee on stop, break-even and end exits"},
            "slippage_bps": {c: par.SLIP[c] for c in SYMBOLS},
            "short_borrow_daily": BORROW_RATE,
        },
        "gate_v2": gate_v2.THRESHOLDS,
        "results": rows,
        "random_payoff": {
            "method": ("Independent random entries on the same sealed 15m data; entry at next open "
                       "with slippage, stop 1 x ATR(14), target 4R, break-even when a new confirmed "
                       "swing high/low forms after entry, fees and slippage on every fill."),
            "samples_per_symbol": RANDOM_SAMPLES_PER_SYMBOL,
            "seed": RANDOM_SEED,
            "fee_modes": random_results,
        },
        "runtime_seconds": round(time.time() - t0, 1),
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print(f"wrote {args.out} in {out['runtime_seconds']}s", flush=True)


if __name__ == "__main__":
    main()
