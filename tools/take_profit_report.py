"""Take-profit study for the trend rule on the sealed slices.

READ ONLY research tool. For each cached crypto pair/timeframe that exists,
run the current trend rule settings on the last quarter of that pair's data
(the same 50/25/25 split and last-quarter sealed block as research/splits.js)
with take_profit_r = 0, 1.5, 2 and 3. Fees follow the real venue of each file
(Coinbase Exchange 0.60% taker for BTC/ETH/XRP, Binance spot 0.10% for SOL)
plus measured per-symbol slippage from config.py.

Outputs JSON to stdout (or --out path). No live bot or state is touched.
"""
import argparse
import json
import math
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bt_engine  # noqa: E402
import config  # noqa: E402
import fees  # noqa: E402

PAIRS = [
    ("BTC", "BTC/USD", "btc", "BTC/USD"),
    ("ETH", "ETH/USD", "eth", "ETH/USD"),
    ("XRP", "XRP/USD", "xrp", "XRP/USD"),
    ("SOL", "SOL/USD", "sol", "SOL/USD"),
]
TIMEFRAMES = ["15m", "1h", "4h", "1d"]
TPS = [0.0, 1.5, 2.0, 3.0]
PAGE_DIR = os.path.join(ROOT, "docs", "data", "backtest")
BASE = {
    "entry_ma": 100, "breakout": 55, "slope_lb": 5, "exit_ma": 100,
    "stop_mode": "atr", "stop_value": 3.0, "atr_period": 14,
    "risk_pct": 0.01, "starting_balance": 10000.0,
}


def splits(t0, t1):
    """Same cut as research/splits.makeSplits: tune half, prove quarter, sealed quarter."""
    span = t1 - t0
    return {"start": math.floor(t0 + span * 3 / 4), "end": t1}


def median(xs):
    return statistics.median(xs) if xs else None


def run_pair(pair, label, prefix):
    findings = []
    for tf in TIMEFRAMES:
        sid = prefix + "-" + tf
        path = os.path.join(PAGE_DIR, sid + ".json")
        if not os.path.exists(path):
            continue
        series = bt_engine.decode_file(path)
        bars = series["bars"]
        t0, t1 = bars[0]["t"], bars[-1]["t"]
        block = splits(t0, t1)
        model = fees.fee_model_for_series(sid)
        slip_bps = float(config.SLIPPAGE_BY_SYMBOL_BPS[label])
        common = dict(BASE, fee=float(model["taker_fee"]), slippage=slip_bps / 10000.0)
        rows = []
        for tp in TPS:
            res = bt_engine.simulate([series], dict(common, take_profit_r=tp), block["start"], block["end"])
            trades = res["trades"]
            pnls = [t["pnl"] for t in trades]
            pcts = [t["pnl_pct"] for t in trades]
            st = res["stats"]
            total_pnl = sum(pnls)
            best = max(pnls) if pnls else None
            rows.append({
                "take_profit_r": tp,
                "trades": len(trades),
                "median_pnl": median(pnls),
                "median_pct": median(pcts),
                "total_return_pct": st["total_return_pct"],
                "profit_factor": st["profit_factor"],
                "win_rate_pct": st["win_rate_pct"],
                "max_drawdown_pct": st["max_drawdown_pct"],
                "fees_paid": st["fees_paid"],
                "exit_kinds": st["exit_kinds"],
                "net_pnl": total_pnl,
                "best_trade_pnl": best,
                "net_pnl_ex_best": (total_pnl - best) if best is not None else None,
                "top1_share_of_net": (best / total_pnl) if (best is not None and total_pnl > 0) else None,
            })
        findings.append({
            "pair": pair, "key": series["key"], "timeframe": tf, "series_id": sid,
            "bars": len(bars),
            "sealed": block,
            "sealed_start_utc": _iso(block["start"]), "sealed_end_utc": _iso(block["end"]),
            "fee": float(model["taker_fee"]), "fee_model": model["label"],
            "slippage": slip_bps / 10000.0, "slippage_bps": slip_bps,
            "hold_pct": _hold(bars, block),
            "rows": rows,
        })
    return findings


def _iso(ts):
    import datetime
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hold(bars, block):
    inr = [b for b in bars if block["start"] <= b["t"] <= block["end"]]
    if not inr:
        return None
    return (inr[-1]["c"] / inr[0]["o"] - 1.0) * 100.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    args = ap.parse_args()
    out = {"settings": BASE, "take_profit_r_values": TPS, "pairs": []}
    for pair, label, prefix, _ in PAIRS:
        found = run_pair(pair, label, prefix)
        if found:
            out["pairs"].extend(found)
    text = json.dumps(out, indent=1)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
