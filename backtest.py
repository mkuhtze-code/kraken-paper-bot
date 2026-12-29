"""Backtest the strategy on real Kraken 4h candles, one shared paper account.

Honest by design:
  * every candle in the data file is used, from first to last (no date picking)
  * fees: taker fee on every fill (entry and exit); slippage against us on every fill
  * a stop is checked BEFORE the trend-break rule inside each candle
  * if a candle opens below the stop, the fill is at the open (worse than the stop)
  * one position per pair, no leverage, long only, risk 1% at the stop
  * the same 25% drawdown kill switch as the live bot (no new entries after it)
  * signal at a 4h close -> buy at that same close + slippage (the live bot buys at
    the live price within minutes of the close, usually a little higher or lower)
  * open positions at the end are closed at the last close (fees and slippage paid)

Usage: python backtest.py [--fee 0.004] [--slippage 0.0005] [--no-write]
"""

import argparse
import csv
import json
import os
import sys
import time

import ledger
from config import MAX_TOTAL_DRAWDOWN_PCT, SLIPPAGE, STARTING_BALANCE, TAKER_FEE
from strategy import MA_PERIOD, RISK_PCT, evaluate_entry, fmt_price

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data", "backtest")
PAIRS = ["BTCUSD", "ETHUSD"]


def load_candles(pair):
    path = os.path.join(DATA_DIR, f"{pair}_240.csv")
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            out.append({"t": int(row["t"]), "o": float(row["o"]), "h": float(row["h"]),
                        "l": float(row["l"]), "c": float(row["c"]), "v": float(row["v"])})
    out.sort(key=lambda c: c["t"])
    return out


def _iso(ts):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts))


def evaluate_exit_simple(history):
    """True when the last closed candle is below its 50-bar average."""
    if len(history) < MA_PERIOD:
        return False
    closes = [c["c"] for c in history]
    ma = sum(closes[-MA_PERIOD:]) / MA_PERIOD
    return history[-1]["c"] < ma


def run_backtest(pairs, fee=TAKER_FEE, slippage=SLIPPAGE, starting_balance=STARTING_BALANCE):
    data = {pair: load_candles(pair) for pair in pairs}
    index = {pair: {c["t"]: i for i, c in enumerate(data[pair])} for pair in pairs}
    timestamps = sorted({c["t"] for pair in pairs for c in data[pair]})

    cash = starting_balance
    positions = {}          # pair -> dict
    trades = []
    last_close = {}         # pair -> last known close
    peak = starting_balance
    max_dd = 0.0
    curve = []
    skipped_signals = 0
    blocked_signals = 0  # BUY signals ignored by the 25% drawdown kill switch

    def equity_now():
        return cash + sum(p["qty"] * last_close[pair] for pair, p in positions.items())

    for ts in timestamps:
        for pair in pairs:
            i = index[pair].get(ts)
            if i is None:
                continue
            candles = data[pair]
            bar = candles[i]
            last_close[pair] = bar["c"]
            history = candles[:i + 1]  # closed candles up to and including this bar

            # ---------------- open position: exits first ----------------
            pos = positions.get(pair)
            if pos:
                exit_price = None
                kind = None
                if bar["o"] <= pos["stop"]:
                    exit_price, kind = bar["o"] * (1.0 - slippage), "stop_gap"
                elif bar["l"] <= pos["stop"]:
                    exit_price, kind = pos["stop"] * (1.0 - slippage), "stop"
                elif evaluate_exit_simple(history):
                    exit_price, kind = bar["c"] * (1.0 - slippage), "trend_break"
                if exit_price is not None:
                    proceeds = pos["qty"] * exit_price
                    exit_fee = proceeds * fee
                    cash += proceeds - exit_fee
                    cost = pos["qty"] * pos["entry_price"]
                    pnl = proceeds - cost - pos["entry_fee"] - exit_fee
                    trades.append({
                        "pair": pair, "qty": pos["qty"], "entry_time": pos["entry_time"], "entry_price": pos["entry_price"],
                        "exit_time": bar["t"], "exit_price": exit_price, "exit_kind": kind, "pnl": pnl,
                        "pnl_pct": pnl / cost * 100.0, "fees": pos["entry_fee"] + exit_fee,
                        "bars_held": i - pos["entry_index"],
                    })
                    del positions[pair]
                    pos = None

            # ---------------- flat: look for an entry at this close ----------------
            if pos is None:
                ev = evaluate_entry(history)
                if ev["ok"]:
                    equity = equity_now()
                    dd_now = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
                    if max(max_dd, dd_now) >= MAX_TOTAL_DRAWDOWN_PCT:
                        # Same kill switch as the live bot: no new entries after a deep drawdown.
                        blocked_signals += 1
                        continue
                    price = bar["c"] * (1.0 + slippage)
                    stop = price * (1.0 - 0.02)
                    qty, worst = ledger.size_position(equity, price, stop, fee, RISK_PCT, exit_slippage=slippage)
                    cost = qty * price
                    entry_fee = cost * fee
                    if qty > 0 and cost + entry_fee <= cash + 1e-9:
                        cash -= cost + entry_fee
                        positions[pair] = {
                            "qty": qty, "entry_price": price, "entry_fee": entry_fee, "stop": stop,
                            "entry_time": bar["t"], "entry_index": i, "risk": worst,
                        }
                    else:
                        skipped_signals += 1

        eq = equity_now()
        peak = max(peak, eq)
        max_dd = max(max_dd, (peak - eq) / peak * 100.0 if peak > 0 else 0.0)
        curve.append(eq)

    # Close whatever is still open at the final close.
    for pair in list(positions):
        pos = positions.pop(pair)
        exit_price = last_close[pair] * (1.0 - slippage)
        proceeds = pos["qty"] * exit_price
        exit_fee = proceeds * fee
        cash += proceeds - exit_fee
        cost = pos["qty"] * pos["entry_price"]
        pnl = proceeds - cost - pos["entry_fee"] - exit_fee
        trades.append({
            "pair": pair, "qty": pos["qty"], "entry_time": pos["entry_time"], "entry_price": pos["entry_price"],
            "exit_time": timestamps[-1], "exit_price": exit_price, "exit_kind": "end_of_data", "pnl": pnl,
            "pnl_pct": pnl / cost * 100.0, "fees": pos["entry_fee"] + exit_fee, "bars_held": None,
        })

    final_equity = cash  # everything is closed
    wins = [t for t in trades if t["pnl"] > 0]
    gross_profit = sum(t["pnl"] for t in wins)
    gross_loss = -sum(t["pnl"] for t in trades if t["pnl"] <= 0)

    # Buy-and-hold comparison over the same window (fees and slippage once).
    bh = {}
    for pair in pairs:
        c = data[pair]
        bh[pair] = ((c[-1]["c"] * (1 - slippage) - c[0]["o"] * (1 + slippage)) / (c[0]["o"] * (1 + slippage)) - 2 * fee) * 100.0

    per_pair = {}
    for pair in pairs:
        pt = [t for t in trades if t["pair"] == pair]
        per_pair[pair] = {
            "trades": len(pt),
            "wins": sum(1 for t in pt if t["pnl"] > 0),
            "pnl": sum(t["pnl"] for t in pt),
            "win_rate_pct": (sum(1 for t in pt if t["pnl"] > 0) / len(pt) * 100.0) if pt else None,
            "candles": len(data[pair]),
            "start": _iso(data[pair][0]["t"]),
            "end": _iso(data[pair][-1]["t"]),
            "buy_and_hold_pct": bh[pair],
        }

    return {
        "data": {
            "pairs": pairs,
            "candles": {p: len(data[p]) for p in pairs},
            "start_utc": _iso(min(data[p][0]["t"] for p in pairs)),
            "end_utc": _iso(max(data[p][-1]["t"] for p in pairs)),
        },
        "settings": {"starting_balance": starting_balance, "fee": fee, "slippage": slippage, "risk_pct": RISK_PCT, "stop_pct": 0.02},
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(trades) - len(wins),
        "win_rate_pct": (len(wins) / len(trades) * 100.0) if trades else None,
        "total_return_pct": (final_equity - starting_balance) / starting_balance * 100.0,
        "final_equity": final_equity,
        "max_drawdown_pct": max_dd,
        "fees_paid": sum(t["fees"] for t in trades),
        "profit_factor": (gross_profit / gross_loss) if gross_loss > 0 else None,
        "avg_win": (gross_profit / len(wins)) if wins else None,
        "avg_loss": (-gross_loss / (len(trades) - len(wins))) if len(trades) > len(wins) else None,
        "skipped_signals": skipped_signals,
        "blocked_signals": blocked_signals,
        "per_pair": per_pair,
        "trade_list": trades,
        "equity_curve": curve,
        "note": "Past results on historical data. Not a forecast. Paper only.",
    }


def print_report(res):
    print("=" * 64)
    print("BACKTEST  (paper rules, fees and slippage included)")
    print("=" * 64)
    print(f"Data: Kraken 4h candles, {res['data']['start_utc']} -> {res['data']['end_utc']}")
    print("Candles: " + ", ".join(f"{p} {n}" for p, n in res["data"]["candles"].items()))
    print(f"Fees: {res['settings']['fee'] * 100:.2f}% per fill (taker)   Slippage: {res['settings']['slippage'] * 100:.2f}% per fill")
    print(f"Start: ${res['settings']['starting_balance']:,.2f}   End: ${res['final_equity']:,.2f}")
    print("-" * 64)
    print(f"Trades:          {res['trades']}  (wins {res['wins']}, losses {res['losses']})")
    print(f"Win rate:        {res['win_rate_pct']:.1f}%" if res["win_rate_pct"] is not None else "Win rate:        n/a")
    print(f"Total return:    {res['total_return_pct']:+.2f}%")
    print(f"Max drawdown:    {res['max_drawdown_pct']:.2f}%")
    print(f"Fees paid:       ${res['fees_paid']:,.2f}")
    if res["profit_factor"] is not None:
        print(f"Profit factor:   {res['profit_factor']:.2f}")
    print(f"Kill switch:     {res['blocked_signals']} BUY signals ignored after a {MAX_TOTAL_DRAWDOWN_PCT:.0f}% drawdown")
    print("-" * 64)
    for pair, s in res["per_pair"].items():
        wr = f"{s['win_rate_pct']:.1f}%" if s["win_rate_pct"] is not None else "n/a"
        print(f"{pair}: {s['trades']} trades, win rate {wr}, PnL ${s['pnl']:,.2f}, buy-and-hold {s['buy_and_hold_pct']:+.2f}% ({s['start']} -> {s['end']})")
    print("-" * 64)
    k = {"stop": "stop hit", "stop_gap": "stop hit (gap)", "trend_break": "trend break", "end_of_data": "closed at end of data"}
    for t in res["trade_list"]:
        print(f"{_iso(t['entry_time'])[:16]} -> {_iso(t['exit_time'])[:16]}  {t['pair']:<7} "
              f"${fmt_price(t['entry_price'])} -> ${fmt_price(t['exit_price'])}  {t['pnl']:+,.2f} ({t['pnl_pct']:+.2f}%)  {k.get(t['exit_kind'], t['exit_kind'])}")
    print("=" * 64)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--fee", type=float, default=TAKER_FEE)
    ap.add_argument("--slippage", type=float, default=SLIPPAGE)
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args(argv)
    res = run_backtest(PAIRS, fee=args.fee, slippage=args.slippage)
    print_report(res)
    if not args.no_write:
        out = os.path.join(DATA_DIR, "results.json")
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(res, fh, indent=1)
        print(f"Saved {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
