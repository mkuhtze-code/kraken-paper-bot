"""Backtest the CURRENT strategy rules on real candles, fees and slippage included.

The simulation lives in tools/research.py (one simulator for research and for
this report). It uses:
  * Coinbase Exchange 4h candles for BTC/USD and ETH/USD (data/backtest/*.csv),
    built by tools/fetch_history.py; 2016-06-01 to 2026-12-29 UTC
  * taker fee 0.40% on every fill, slippage 0.05% on every fill, against us
  * one shared $10,000 account, both pairs, long only, risk 1% at the stop
  * signal at a 4h close -> buy at that close + slippage; inside a candle the
    stop is checked before the trend-break rule; a candle that opens below the
    stop fills at the open; open positions at the end close at the last close
  * no 25% drawdown halt here: that live kill switch needs an owner reset and
    would stop a 10-year test for good. It is reported separately in the README.

Usage:
  python backtest.py            full range 2016-06-01 .. 2026-12-29 (default)
  python backtest.py --split    development part and held-out part separately

Writes data/backtest/results.json (default run).
"""

import argparse
import json
import os
import stat
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import research  # noqa: E402
from config import RULES_NAME, RULES_VERSION, SLIPPAGE, STARTING_BALANCE, TAKER_FEE  # noqa: E402

DATA_DIR = os.path.join(ROOT, "data", "backtest")
PAIRS = research.PAIRS

# The rules the bot runs today (kept in step with strategy.py; tests check this).
CHOSEN = {"name": "chosen_v2_slow_filter", "entry_ma": 100, "breakout": 55, "slope_lb": 5,
          "stop_mode": "pct", "stop_value": 0.05, "exit_ma": 100}


def _iso(ts):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts))


def _summary(res, bh, label, start, end):
    return {
        "label": label, "start_utc": _iso(start), "end_utc": _iso(end),
        "trades": res["trades"], "wins": res["wins"], "losses": res["trades"] - res["wins"],
        "win_rate_pct": res["win_rate"], "total_return_pct": res["return_pct"], "cagr_pct": res["cagr_pct"],
        "max_drawdown_pct": res["max_dd"], "fees_paid": res["fees"], "profit_factor": res["profit_factor"],
        "exposure_pct": res["exposure"], "exit_kinds": res["exit_kinds"],
        "final_equity": res["equity"], "buy_and_hold_pct": bh,
    }


def _print_summary(s, benches, bh):
    print("=" * 84)
    print(f"BACKTEST  {s['label']}   {s['start_utc']} -> {s['end_utc']}")
    print("=" * 84)
    print(f"Rules: {RULES_NAME}")
    print(f"Fees: {TAKER_FEE * 100:.2f}% taker per fill   Slippage: {SLIPPAGE * 100:.2f}% per fill   Start: ${STARTING_BALANCE:,.2f}")
    print("-" * 84)
    wr = f"{s['win_rate_pct']:.1f}%" if s["win_rate_pct"] is not None else "n/a"
    pf = f"{s['profit_factor']:.2f}" if s["profit_factor"] is not None else "n/a"
    print(f"Trades:          {s['trades']}  (wins {s['wins']}, losses {s['losses']}; exit kinds {s['exit_kinds']})")
    print(f"Win rate:        {wr}")
    print(f"Total return:    {s['total_return_pct']:+.2f}%   (CAGR {s['cagr_pct']:+.2f}%)   End equity ${s['final_equity']:,.2f}")
    print(f"Max drawdown:    {s['max_drawdown_pct']:.2f}%")
    print(f"Fees paid:       ${s['fees_paid']:,.2f}")
    print(f"Profit factor:   {pf}   Time in market: {s['exposure_pct']:.0f}%")
    print("-" * 84)
    for b in benches:
        print(f"{b['name']:<26} trades {b['trades']:>3}   return {b['return_pct']:+8.2f}%   maxDD {b['max_dd']:5.2f}%   fees ${b['fees']:,.0f}   (same dates)")
    print(f"Buy and hold (half BTC, half ETH, same dates): BTC {bh['BTCUSD']:+.2f}%  ETH {bh['ETHUSD']:+.2f}%  average {bh['avg']:+.2f}%")
    print("=" * 84)


def run(data, start, end, label):
    res = research.evaluate(CHOSEN["name"], CHOSEN, data, start, end)
    bh = research.buy_and_hold(data, start, end)
    b1 = research.benchmark_regime_daily(data, start, end, pairs=("BTCUSD",))
    b1["name"] = "hold BTC above 200d avg"
    b2 = research.benchmark_regime_daily(data, start, end, pairs=("BTCUSD", "ETHUSD"))
    b2["name"] = "hold BTC+ETH above 200d avg"
    s = _summary(res, bh, label, start, end)
    _print_summary(s, [b1, b2], bh)
    return res, s, [b1, b2], bh


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", action="store_true", help="print development and held-out parts separately")
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args(argv)

    data = research.build_data()
    research.prepare_regime(data)
    out = {"rules_version": RULES_VERSION, "rules_name": RULES_NAME, "strategy": CHOSEN,
           "fee": TAKER_FEE, "slippage": SLIPPAGE, "note": "Coinbase Exchange candles; past results are not a forecast. Paper only."}

    if args.split:
        _, dev_s, _, _ = run(data, research.START, research.HOLDOUT_START - 1, "DEV (selection part)")
        _, hold_s, _, _ = run(data, research.HOLDOUT_START, research.END, "HOLDOUT (final test)")
        out["dev"] = dev_s
        out["holdout"] = hold_s
    else:
        res, s, benches, bh = run(data, research.START, research.END, "FULL RANGE 2016-06-01 .. 2026-12-29")
        out["data"] = {"pairs": PAIRS, "candles": {p: len([b for b in data["bars"][p] if research.START <= b["t"] <= research.END]) for p in PAIRS},
                       "start_utc": _iso(research.START), "end_utc": _iso(research.END), "source": "Coinbase Exchange public candles (resampled to 4h UTC)"}
        out["full"] = s
        out["trade_list"] = res["trade_list"]
        out["benchmarks"] = [{"name": b["name"], "trades": b["trades"], "return_pct": b["return_pct"], "max_drawdown_pct": b["max_dd"], "fees": b["fees"]} for b in benches]

    if not args.no_write:
        path = os.path.join(DATA_DIR, "results.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1)
        print(f"Saved {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
