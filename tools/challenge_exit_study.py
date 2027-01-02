"""Study exits for the $50 challenge trend rule on real 15m Binance candles.

READ ONLY research tool. It reads data/research_intraday/{BTC,ETH,XRP,SOL}USDT_15m.csv
(5+ years of Binance spot 15m klines) and tests the same short entry with fixed exits:
baseline trend exit, take profit at 1R/1.5R/2R/3R, break-even after the open gain
covers the round-trip fees, break-even plus a trailing stop at 1/2 ATR, and take
profit at 1R/1.5R plus the break-even rule.

Rules held fixed for every variant:
  * Entry: 15m close below the 10-bar average, fresh 3-bar low, 10-bar average
    falling (sma10 now < sma10 two bars ago). Short only.
  * Entry fills at the NEXT candle open with measured slippage and 0.10% fee.
  * Stop: entry fill + 2 x ATR(14) at the signal candle.
  * Baseline exit: a 15m close above the 10-bar average (fills next candle open).
  * Take profit: a candle reaches R times the stop distance; exit fills at the
    next candle open (stop still fills inside the candle and wins if both touch).
  * Break-even: once the favourable extreme covers the round-trip fees
    (2 x 0.10%), the stop moves to entry; trailing keeps it k x ATR(14) behind
    the best favourable price. Stops update after a candle closes and apply to
    the next candle.
  * Costs: Binance spot 0.10%/0.10%, measured per-symbol slippage (BTC 0.30,
    ETH 0.75, XRP 1.55, SOL 1.32 bps), short borrow 0.03%/day on notional and
    paper funding 8%/year on the borrowed part. $10,000 start per run, 2% risk
    per trade, 5x leverage with the real Binance USD-M bracket cap.

Split: tune = first half, prove = next quarter, sealed = last quarter. Choose
on tune, check on prove, decide on sealed. Output JSON only; no live state is
changed.
"""
import argparse
import csv
import datetime as dt
import json
import math
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402
import ledger  # noqa: E402

START_BALANCE = 10000.0
RISK_PCT = 0.02
LEVERAGE = 5.0
LEVERAGE_MAX = 5.0
FEE = 0.0010
ENTRY_MA = 10
EXIT_MA = 10
BREAKOUT = 3
SLOPE_LB = 2
STOP_ATR = 2.0
ATR_PERIOD = 14
BORROW_RATE = float(config.SHORT_BORROW_RATE_DAILY)
FUNDING_RATE = float(config.FUNDING_RATE_ANNUAL)

DATA = [
    ("BTC", "BTC/USD", "BTCUSDT_15m.csv"),
    ("ETH", "ETH/USD", "ETHUSDT_15m.csv"),
    ("XRP", "XRP/USD", "XRPUSDT_15m.csv"),
    ("SOL", "SOL/USD", "SOLUSDT_15m.csv"),
]

VARIANTS = [
    ("baseline", {}),
    ("tp_1r", {"tp_r": 1.0}),
    ("tp_1.5r", {"tp_r": 1.5}),
    ("tp_2r", {"tp_r": 2.0}),
    ("tp_3r", {"tp_r": 3.0}),
    ("break_even", {"break_even": True}),
    ("be_trail_1atr", {"break_even": True, "trail_atr": 1.0}),
    ("be_trail_2atr", {"break_even": True, "trail_atr": 2.0}),
    ("tp_1r_be", {"tp_r": 1.0, "break_even": True}),
    ("tp_1.5r_be", {"tp_r": 1.5, "break_even": True}),
]
VARIANT_LABELS = {
    "baseline": "Baseline: trend exit only (no take profit)",
    "tp_1r": "Take profit at 1R",
    "tp_1.5r": "Take profit at 1.5R",
    "tp_2r": "Take profit at 2R",
    "tp_3r": "Take profit at 3R",
    "break_even": "Break-even after fees, then normal exit",
    "be_trail_1atr": "Break-even + 1 ATR trailing stop",
    "be_trail_2atr": "Break-even + 2 ATR trailing stop",
    "tp_1r_be": "Take profit at 1R + break-even after fees",
    "tp_1.5r_be": "Take profit at 1.5R + break-even after fees",
}


def load_csv(path):
    ts, op, hi, lo, cl = [], [], [], [], []
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        idx = {name.strip(): i for i, name in enumerate(header)}
        for row in reader:
            if not row or not row[0]:
                continue
            try:
                t = int(float(row[idx["t"]]))
                o = float(row[idx["o"]])
                h = float(row[idx["h"]])
                l = float(row[idx["l"]])
                c = float(row[idx["c"]])
            except (ValueError, IndexError):
                continue
            if min(o, h, l, c) <= 0 or h < l:
                continue
            ts.append(t)
            op.append(o)
            hi.append(h)
            lo.append(l)
            cl.append(c)
    return {"t": ts, "o": op, "h": hi, "l": lo, "c": cl}


def indicators(series):
    n = len(series["c"])
    closes, highs, lows = series["c"], series["h"], series["l"]
    sma = [None] * n
    run = 0.0
    for i, c in enumerate(closes):
        run += c
        if i >= ENTRY_MA:
            run -= closes[i - ENTRY_MA]
        if i >= ENTRY_MA - 1:
            sma[i] = run / ENTRY_MA
    tr = [0.0] * n
    for i in range(1, n):
        pc = closes[i - 1]
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - pc), abs(lows[i] - pc))
    atr = [None] * n
    run_tr = 0.0
    for i in range(1, n):
        run_tr += tr[i]
        if i > ATR_PERIOD:
            run_tr -= tr[i - ATR_PERIOD]
        if i >= ATR_PERIOD:
            atr[i] = run_tr / ATR_PERIOD
    return sma, atr


def iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def median(xs):
    return statistics.median(xs) if xs else None


def simulate(series, sma, atr, pair, slip, start_i, end_i, cfg):
    t = series["t"]
    op = series["o"]
    hi = series["h"]
    lo = series["l"]
    cl = series["c"]
    fee = FEE
    cash = START_BALANCE
    pos = None
    pending_entry = None
    trades = []
    curve_peak = START_BALANCE
    max_dd = 0.0
    skipped = 0
    last_equity = START_BALANCE
    tp_r = cfg.get("tp_r")
    use_be = bool(cfg.get("break_even"))
    trail_atr = cfg.get("trail_atr")

    def accrued(entry_t, ts_now):
        sec = max(0.0, ts_now - entry_t)
        borrow = pos["notional"] * BORROW_RATE * sec / 86400.0
        fund = pos["borrowed"] * FUNDING_RATE * sec / (365.0 * 86400.0)
        return borrow + fund

    def close_pos(raw_price, ts, kind, slip_apply=True):
        nonlocal cash, pos
        slip_mul = (1.0 + slip) if slip_apply else 1.0
        fill = raw_price * slip_mul
        qty = pos["qty"]
        gross = qty * (pos["entry"] - fill)
        exit_fee = qty * fill * fee
        extra = accrued(pos["entry_t"], ts)
        cash += pos["margin"] + gross - exit_fee - extra
        pnl = gross - pos["entry_fee"] - exit_fee - extra
        trades.append({
            "entry_t": pos["entry_t"], "exit_t": ts, "entry_price": pos["entry"],
            "exit_price": fill, "qty": qty, "pnl": pnl,
            "pnl_pct_equity": (pnl / pos["equity"] * 100.0) if pos["equity"] else 0.0,
            "r_multiple": (pnl / pos["risk"]) if pos["risk"] else 0.0,
            "risk": pos["risk"], "fees": pos["entry_fee"] + exit_fee,
            "borrow_funding": extra, "exit_kind": kind, "bars": pos["bars"],
            "leverage": pos["leverage"], "notional": pos["notional"],
        })
        pos = None

    def mark_equity(ts, price):
        nonlocal curve_peak, max_dd, last_equity
        if pos is None:
            eq = cash
        else:
            eq = cash + pos["margin"] + pos["qty"] * (pos["entry"] - price) - accrued(pos["entry_t"], ts)
        last_equity = eq
        if eq > curve_peak:
            curve_peak = eq
        dd = (curve_peak - eq) / curve_peak * 100.0 if curve_peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        return eq

    for i in range(start_i, end_i):
        ts = t[i]
        bar_open, bar_high, bar_low, bar_close = op[i], hi[i], lo[i], cl[i]

        # Exit queued from the prior candle close: fill at this open.
        if pos is not None and pos.get("pending_exit"):
            kind = pos["pending_exit"]
            pos["pending_exit"] = None
            close_pos(bar_open, ts, kind)
            mark_equity(ts, bar_close)
            continue

        # Entry queued from the prior signal: fill at this open.
        if pos is None and pending_entry is not None:
            sig = pending_entry
            pending_entry = None
            side = "short"
            entry = bar_open * (1.0 - slip)
            stop_initial = entry + STOP_ATR * sig["atr"]
            calc = ledger.calc_trade(cash, cash, entry, stop_initial, fee_rate=fee, side=side,
                                     leverage=LEVERAGE, leverage_max=LEVERAGE_MAX,
                                     risk_mode="pct", risk_value=RISK_PCT, exit_slippage=slip,
                                     exit_fee_rate=fee, pair=pair)
            if calc["skip"] or calc["qty"] <= 0:
                skipped += 1
            else:
                qty = calc["qty"]
                margin = calc["margin"]
                cash -= margin + calc["entry_fee"]
                stop_dist = entry - stop_initial  # negative for short
                target = (entry - tp_r * abs(stop_dist)) if tp_r else None
                pos = {
                    "entry_t": ts, "entry": entry, "qty": qty, "margin": margin,
                    "notional": calc["notional"], "borrowed": calc["borrowed"],
                    "entry_fee": calc["entry_fee"], "risk": calc["risk_planned"],
                    "equity": calc["equity"], "stop_initial": stop_initial, "stop": stop_initial,
                    "atr_entry": sig["atr"], "target": target, "bars": 0,
                    "be_armed": False, "best": entry,
                    "liq": calc.get("liquidation_price"), "leverage": calc["leverage_used"],
                    "entry_i": i, "pending_exit": None,
                }

        if pos is not None:
            pos["bars"] += 1
            stop = pos["stop"]
            # Liquidation (paper estimate) is checked before the stop.
            liq = pos.get("liq")
            if liq is not None and (bar_open >= liq):
                close_pos(bar_open, ts, "liquidation")
            elif liq is not None and bar_high >= liq:
                close_pos(liq, ts, "liquidation")
            elif bar_open >= stop:
                close_pos(bar_open, ts, "stop_gap")
            elif bar_high >= stop:
                close_pos(stop, ts, "stop")
            elif pos.get("target") is not None and bar_low <= pos["target"]:
                # Target touched on this candle: exit at the next candle open.
                pos["pending_exit"] = "take_profit"
            else:
                # Update the best favourable price and the optional break-even/trail stop.
                if bar_low < pos["best"]:
                    pos["best"] = bar_low
                fee_cover = pos["entry"] * (1.0 - 2.0 * fee)
                changed = False
                if use_be and not pos["be_armed"] and bar_low <= fee_cover:
                    pos["be_armed"] = True
                    if pos["entry"] < pos["stop"]:
                        pos["stop"] = pos["entry"]
                        changed = True
                if use_be and pos["be_armed"] and trail_atr:
                    cur_atr = atr[i] if atr[i] else pos["atr_entry"]
                    candidate = pos["best"] + trail_atr * cur_atr
                    if candidate < pos["stop"]:
                        pos["stop"] = candidate
                        changed = True
                # If the candle closed back through a newly moved stop, exit at that stop.
                if changed and bar_close >= pos["stop"]:
                    close_pos(pos["stop"], ts, "trail" if trail_atr and pos["be_armed"] else "breakeven")
                elif bar_close > sma[i]:
                    pos["pending_exit"] = "trend_break"

        # New signal on this closed candle (only when flat).
        if pos is None and pending_entry is None and i + 1 < end_i:
            s = sma[i]
            a = atr[i]
            if (s is not None and a is not None and i >= HISTORY_MIN
                    and bar_close < s
                    and sma[i - SLOPE_LB] is not None and s < sma[i - SLOPE_LB]
                    and bar_close < min(lo[i - BREAKOUT:i])):
                pending_entry = {"atr": a, "i": i}

        mark_equity(ts, bar_close)

    if pos is not None:
        close_pos(cl[end_i - 1], t[end_i - 1], "end_of_data")
        mark_equity(t[end_i - 1], cl[end_i - 1])

    pnls = [tr["pnl"] for tr in trades]
    rs = [tr["r_multiple"] for tr in trades]
    pcts = [tr["pnl_pct_equity"] for tr in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    gross_w = sum(wins)
    gross_l = -sum(losses)
    best = max(pnls) if pnls else None
    exits = {}
    for tr in trades:
        exits[tr["exit_kind"]] = exits.get(tr["exit_kind"], 0) + 1
    return {
        "trades": len(trades), "wins": len(wins), "losses": len(losses),
        "win_rate_pct": (len(wins) / len(trades) * 100.0) if trades else None,
        "median_pnl": median(pnls), "median_r": median(rs), "median_pct": median(pcts),
        "net_pnl": sum(pnls),
        "return_pct": (cash / START_BALANCE - 1.0) * 100.0,
        "final_equity": cash,
        "profit_factor": (gross_w / gross_l) if gross_l > 0 else None,
        "max_drawdown_pct": max_dd,
        "best_trade": best,
        "net_ex_best": (sum(pnls) - best) if best is not None else None,
        "exit_kinds": exits, "skipped_entries": skipped,
        "trade_list": trades,
    }


HISTORY_MIN = max(ENTRY_MA, BREAKOUT + 1, ATR_PERIOD + 1, SLOPE_LB + 1)


def run_pair(key, pair, filename):
    path = os.path.join(ROOT, "data", "research_intraday", filename)
    series = load_csv(path)
    sma, atr = indicators(series)
    n = len(series["t"])
    cuts = [0, n // 2, (3 * n) // 4, n]
    blocks = {
        "tune": (cuts[0], cuts[1]),
        "prove": (cuts[1], cuts[2]),
        "sealed": (cuts[2], cuts[3]),
    }
    slip = float(config.SLIPPAGE_BY_SYMBOL_BPS[pair]) / 10000.0
    out = {
        "key": key, "pair": pair, "file": filename, "bars": n,
        "range_start": iso(series["t"][0]), "range_end": iso(series["t"][-1]),
        "slippage_bps": slip * 10000.0,
        "blocks": {name: {"start_i": a, "end_i": b, "start": iso(series["t"][a]),
                          "end": iso(series["t"][b - 1])}
                   for name, (a, b) in blocks.items()},
        "rows": [],
    }
    for vid, cfg in VARIANTS:
        row = {"id": vid, "label": VARIANT_LABELS[vid], "settings": cfg, "splits": {}}
        for name, (a, b) in blocks.items():
            res = simulate(series, sma, atr, pair, slip, a, b, cfg)
            res.pop("trade_list", None)
            row["splits"][name] = res
        out["rows"].append(row)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    args = ap.parse_args()
    doc = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "settings": {
            "entry": "close below 10-bar average, fresh 3-bar low, 10-bar average falling",
            "exit": "close above 10-bar average", "stop_atr": STOP_ATR, "atr_period": ATR_PERIOD,
            "starting_balance": START_BALANCE, "risk_pct": RISK_PCT,
            "leverage": LEVERAGE, "leverage_max": LEVERAGE_MAX,
            "fee": FEE, "borrow_rate_daily": BORROW_RATE, "funding_rate_annual": FUNDING_RATE,
            "fill": "next candle open, measured slippage",
        },
        "variants": [{"id": vid, "label": VARIANT_LABELS[vid], "settings": cfg}
                     for vid, cfg in VARIANTS],
        "pairs": [],
    }
    for key, pair, filename in DATA:
        doc["pairs"].append(run_pair(key, pair, filename))
    text = json.dumps(doc, indent=1)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
