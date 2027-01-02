"""BTC/USD-only 5x / 2% rule choice study for the $50 challenge bot.

Read-only research tool. Same sealed unseen block, fees, slippage, borrow and
funding as tools/challenge_daytrader_study.py and Gate V2. Runs four rule and
timeframe sets on BTC/USD alone at 5x leverage and 2% risk, using the exits
that passed or looked best in the review:
  * trend 4h, trend 1d: plain trend exit
  * pin bar 4h, pin bar 1d: break-even stop after +1R (also plain exit shown)

Run: python3 tools/challenge_rule_choice.py --split sealed \
        --out data/challenge_rule_choice_20270102.json
"""
import argparse
import bisect
import datetime as dt
import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import config  # noqa: E402
import gate_v2  # noqa: E402
import price_action_research as par  # noqa: E402
from tools.challenge_daytrader_study import (  # noqa: E402
    FEE, BORROW_RATE, FUNDING_RATE, build_signals, simulate)
from tools.gate_v2_rejudge import summarize  # noqa: E402

OUT = os.path.join(ROOT, "data", "challenge_rule_choice_20270102.json")
START_BALANCE = 10000.0
COIN = "BTC"

SETS = {
    "trend_4h": {
        "tf": "4h", "kind": "trend", "ma_period": 100, "breakout": 55,
        "slope_lb": 5, "exit_ma": 100, "stop_atr": 3.0, "both": True,
        "risk_pct": 0.02, "leverage": 5.0, "leverage_max": 5.0,
        "plan": "baseline",
    },
    "trend_1d": {
        "tf": "1d", "kind": "trend", "ma_period": 100, "breakout": 55,
        "slope_lb": 5, "exit_ma": 100, "stop_atr": 3.0, "both": True,
        "risk_pct": 0.02, "leverage": 5.0, "leverage_max": 5.0,
        "plan": "baseline",
    },
    "pinbar_4h": {
        "tf": "4h", "kind": "pinbar", "pivot_n": 3, "wick_ratio": 2.0,
        "trend_ma": 20, "exit_ma": 20, "stop_atr": 0.25, "both": True,
        "risk_pct": 0.02, "leverage": 5.0, "leverage_max": 5.0,
        "plan": "break_even_1r",
    },
    "pinbar_1d": {
        "tf": "1d", "kind": "pinbar", "pivot_n": 3, "wick_ratio": 2.0,
        "trend_ma": 20, "exit_ma": 20, "stop_atr": 0.25, "both": True,
        "risk_pct": 0.02, "leverage": 5.0, "leverage_max": 5.0,
        "plan": "break_even_1r",
    },
}


def make_data():
    base = par.load_15m(COIN)
    data = {}
    for tf in ("4h", "1d"):
        s = par.aggregate(base, par.TF_MIN[tf])
        ind = par.build_ind(s, tf)
        data[(COIN, tf)] = (s, ind)
    return data


def longest_losing_streak(trades):
    streak = best = 0
    for tr in sorted(trades, key=lambda x: x["entry_ts"]):
        if tr["pnl"] <= 0:
            streak += 1
            best = max(best, streak)
        else:
            streak = 0
    return best


def run_set(data, name, split_name, plan=None):
    cfg = dict(SETS[name])
    plan = plan or cfg["plan"]
    s, ind = data[(COIN, cfg["tf"])]
    en_l, en_s, exit_ma, tight_ma = build_signals(s, ind, cfg)
    start_ts, end_ts = par.SPLITS[split_name]
    si = bisect.bisect_left(s["t"], start_ts)
    ei = bisect.bisect_right(s["t"], end_ts)
    r = simulate(s, ind, en_l, en_s, exit_ma, tight_ma,
                 par.SLIP[COIN] / 10000.0, si, ei, cfg, plan=plan,
                 symbol=COIN)
    pairs = [(COIN, cfg["tf"])]
    seconds = end_ts - start_ts
    m = summarize([r], pairs, seconds)
    m["longest_losing_streak"] = longest_losing_streak(r["trades"])
    m["trades_per_month"] = round(m["trades"] / (seconds / (30.4375 * 86400.0)), 2)
    m["months"] = round(seconds / (30.4375 * 86400.0), 2)
    m["gate_v2_strict"] = gate_v2.evaluate(m)
    # Single-asset test: same performance thresholds, but the two-symbol
    # diversity condition cannot be met by BTC alone. Judge the rest.
    perf = dict(m)
    perf["symbols_with_trades"] = 2
    g = gate_v2.evaluate(perf)
    m["gate_v2_btc_alone"] = {
        "passed": g["passed"],
        "checks": {k: v for k, v in g["checks"].items() if k != "min_symbols_with_trades"},
        "reasons": [x for x in g["reasons"] if "different symbols" not in x and "symbols" not in x.lower()],
        "symbol_note": "Gate V2 needs 2 symbols; BTC/USD alone has 1. Performance checks shown here.",
    }
    m["plan"] = plan
    m["risk_pct"] = cfg["risk_pct"]
    m["leverage"] = cfg["leverage"]
    # $50 over 30 days: scale the $10k account's average trade and count.
    avg_pct = sum(t["pnl_pct"] for t in r["trades"]) / len(r["trades"]) if r["trades"] else 0.0
    n30 = m["trades_per_month"]
    linear = 50.0 + n30 * m["avg_trade_usd"] * (50.0 / START_BALANCE)
    comp = 50.0 * ((1.0 + avg_pct / 100.0) ** n30) if avg_pct > -100 else 0.0
    m["avg_trade_pct_of_equity"] = round(avg_pct, 3)
    m["fifty_over_30d"] = {
        "trades_in_30d": round(n30, 2),
        "avg_trade_usd_scaled_to_50": round(m["avg_trade_usd"] * (50.0 / START_BALANCE), 4),
        "linear_final_equity": round(linear, 2),
        "compounded_final_equity": round(comp, 2),
    }
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="sealed", choices=("tune", "prove", "sealed"))
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()
    t0 = time.time()
    data = make_data()
    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": ("BTC/USD alone, 5x leverage, 2% risk, same sealed block, fees, "
                   "slippage, borrow and funding as the challenge review and Gate V2."),
        "costs": {"fee_per_fill": FEE, "slippage_bps": par.SLIP[COIN],
                  "short_borrow_daily": BORROW_RATE, "funding_annual": FUNDING_RATE},
        "splits": par.SPLITS,
        "gate_v2": gate_v2.THRESHOLDS,
        "sets": {},
    }
    for name in SETS:
        t1 = time.time()
        m = run_set(data, name, args.split)
        if SETS[name]["plan"] != "baseline":
            m["plain_exit"] = run_set(data, name, args.split, plan="baseline")
        out["sets"][name] = m
        print(f"{name} ({m['plan']}): n={m['trades']} PF={m['profit_factor']} "
              f"net={m['net_return_pct']} dd={m['worst_drawdown_pct']} "
              f"streak={m['longest_losing_streak']} avgwin={m['avg_win_usd']} "
              f"avgloss={m['avg_loss_usd']} permonth={m['trades_per_month']} "
              f"V2={m['gate_v2_btc_alone']['passed']} strict={m['gate_v2_strict']['passed']} "
              f"50in30d=${m['fifty_over_30d']['linear_final_equity']} "
              f"comp=${m['fifty_over_30d']['compounded_final_equity']} ({time.time()-t1:.1f}s)",
              flush=True)
    out["runtime_seconds"] = round(time.time() - t0, 1)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print("wrote", args.out, "in", out["runtime_seconds"], "s")


if __name__ == "__main__":
    main()
