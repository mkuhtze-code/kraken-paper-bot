"""Slow momentum research on daily crypto data (READ ONLY, PAPER ONLY).

No live bot, config, state or open position is changed.

Data: the cached Binance spot USDT 15m files in data/research_intraday,
aggregated to complete UTC daily bars (96 x 15m bars per day):
BTC, ETH, SOL, XRP, BNB, DOGE, ADA, 2021-01-01 to 2026-11-30 (2,160 days).

Parts:
  1. AQR time-series momentum: equal-weight sign of 30d, 90d and 365d return;
     monthly and weekly rebalance; long-only and long+short; raw 1x notional and
     volatility-targeted sizing (realized 30d vol or ATR(14), 1% and 0.5% daily
     target), with a 3x exposure cap.
  2. Published crypto studies:
     * ACFR (Han, Kang, Ryu; working paper 2024, Review of Asset Pricing Studies
       2026): daily 28-day market return, expanding time-series percentile rank,
       top third long, bottom third short, 5-day holding in 1/5 tranches.
       The paper uses a value-weighted all-coin market index; our adaptation is
       an equal-weight index of our 7 coins, plus the owner's BTC-only version
       and a per-coin pooled version so Gate V2 can be applied across symbols.
     * Risk Management (Kang & Ryu 2026): weekly Bitcoin momentum. The paper's
       public abstract and table notes identify SLOW (12-week) and FAST (1-week)
       signals; full text is paywalled. We code weekly sign of 12-week (84d),
       4-week (28d), 1-week (7d) and a 50/50 slow+fast blend on Bitcoin, long-only
       and long+short, raw and 1% realized-vol target.
  3. Scoring: Gate V2 exactly as gate_v2.py on the sealed unseen block, pooled
     across symbols, fees and slippage in. Also green weeks/months, yearly
     equity, worst drawdown, longest losing streak, trades/month, and buy & hold.

Costs: taker 0.10% fee + measured symbol slippage on every fill (BTC 0.30 bps,
ETH 0.75, XRP 1.55, SOL 1.32, BNB/DOGE/ADA 1.55); short borrow 0.03% per day;
no funding (1x or under; exposure cap 3x). No maker mode is used: the rules are
market orders at the next daily open after the signal close.

Run: python3 tools/time_series_momentum_study.py
Output: data/time_series_momentum_study_20270102.json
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

import gate_v2  # noqa: E402
import price_action_research as par  # noqa: E402

COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA"]
OUT = os.path.join(ROOT, "data", "time_series_momentum_study_20270102.json")
FEE = 0.0010
BORROW = 0.0003
START = 10000.0
MAX_EXPOSURE = 3.0
DAY = 86400
SPLITS = par.SPLITS
SEALED_START = (SPLITS["sealed"][0] // DAY) * DAY
SEALED_END = SPLITS["sealed"][1]


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def load_daily():
    out = {}
    for coin in COINS:
        s = par.aggregate(par.load_15m(coin), 1440)
        out[coin] = [{"t": s["t"][i], "o": s["o"][i], "h": s["h"][i],
                      "l": s["l"][i], "c": s["c"][i], "v": s["v"][i]}
                     for i in range(len(s["t"]))]
    return out


def equal_weight_index(data):
    """Daily equal-weight index of the 7 coins (close-to-close returns)."""
    n = len(data[COINS[0]])
    times = [b["t"] for b in data[COINS[0]]]
    bars = [{"t": times[0], "o": 1000.0, "h": 1000.0, "l": 1000.0, "c": 1000.0, "v": 0.0}]
    prev = 1000.0
    for i in range(1, n):
        rs = []
        for coin in COINS:
            c0 = data[coin][i - 1]["c"]
            c1 = data[coin][i]["c"]
            if c0 > 0:
                rs.append(c1 / c0 - 1.0)
        ret = sum(rs) / len(rs)
        close = prev * (1.0 + ret)
        bars.append({"t": times[i], "o": prev, "h": max(prev, close),
                     "l": min(prev, close), "c": close, "v": 0.0})
        prev = close
    return bars


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def _sign(x):
    return 1.0 if x > 0 else (-1.0 if x < 0 else 0.0)


def momentum_signal(closes, i, lookbacks):
    """Equal-weight mean sign of lookback returns using closes through i only."""
    vals = []
    for lb in lookbacks:
        j = i - int(lb)
        if j < 0 or closes[j] <= 0:
            return None
        vals.append(_sign(closes[i] / closes[j] - 1.0))
    return sum(vals) / len(vals) if vals else None


def realized_vol(closes, i, window=30):
    """Sample standard deviation of daily log returns ending at bar i."""
    if i - window < 0:
        return None
    rs = []
    for k in range(i - window + 1, i + 1):
        if closes[k - 1] <= 0 or closes[k] <= 0:
            return None
        rs.append(math.log(closes[k] / closes[k - 1]))
    mean = sum(rs) / len(rs)
    var = sum((x - mean) ** 2 for x in rs) / (len(rs) - 1)
    return math.sqrt(var) if var > 0 else None


def atr_pct(bars, i, period=14):
    """ATR(period) / close at bar i, using closes through i."""
    if i < period:
        return None
    trs = []
    for k in range(i - period + 1, i + 1):
        pc = bars[k - 1]["c"]
        trs.append(max(bars[k]["h"] - bars[k]["l"], abs(bars[k]["h"] - pc), abs(bars[k]["l"] - pc)))
    c = bars[i]["c"]
    return (sum(trs) / len(trs)) / c if c > 0 else None


def vol_scalar(bars, closes, i, sizing, target_vol, cap=MAX_EXPOSURE):
    if sizing == "raw":
        return 1.0
    if sizing == "rv":
        rv = realized_vol(closes, i, 30)
        if not rv or rv <= 0:
            return None
        return min(cap, target_vol / rv)
    if sizing == "atr":
        ap = atr_pct(bars, i, 14)
        if not ap or ap <= 0:
            return None
        return min(cap, target_vol / ap)
    raise ValueError("unknown sizing " + str(sizing))


def _utc(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc)


def _is_month_end(t, next_t):
    a = _utc(t).date()
    b = _utc(next_t).date()
    return (a.year, a.month) != (b.year, b.month)


def is_rebalance_day(t, next_t, rebalance):
    if rebalance == "monthly":
        return next_t is not None and _is_month_end(t, next_t)
    if rebalance == "weekly":
        return _utc(t).weekday() == 6  # UTC Sunday
    raise ValueError("unknown rebalance " + str(rebalance))


def _curve_stats(curve, start_equity=START):
    """DD, green week/month share and yearly returns from a daily equity curve."""
    if not curve:
        return {"max_drawdown_pct": 0.0, "green_weeks_pct": 0.0, "weeks": 0,
                "green_months_pct": 0.0, "months": 0, "yearly": {}}
    peak = start_equity
    max_dd = 0.0
    for _, eq in curve:
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd

    def period_returns(keyfn):
        out = []
        cur_key = None
        last_eq = start_equity
        for t, eq in curve:
            k = keyfn(t)
            if cur_key is None:
                cur_key = k
                last_eq = eq
                continue
            if k != cur_key:
                out.append((cur_key, last_eq))
                cur_key = k
            last_eq = eq
        if cur_key is not None:
            out.append((cur_key, last_eq))
        prev = start_equity
        rets = []
        for _, eq in out:
            rets.append(eq / prev - 1.0 if prev > 0 else 0.0)
            prev = eq
        return rets

    weeks = period_returns(lambda t: _utc(t).isocalendar()[:2])
    months = period_returns(lambda t: (_utc(t).year, _utc(t).month))
    yearly = {}
    prev = start_equity
    year_last = {}
    for t, eq in curve:
        year_last[_utc(t).year] = eq
    for year in sorted(year_last):
        eq = year_last[year]
        yearly[str(year)] = {
            "return_pct": round((eq / prev - 1.0) * 100.0, 2) if prev > 0 else 0.0,
            "ending_equity": round(eq, 2),
        }
        prev = eq
    return {
        "max_drawdown_pct": round(max_dd, 2),
        "green_weeks_pct": round(sum(1 for x in weeks if x > 0) / len(weeks) * 100.0, 2) if weeks else 0.0,
        "weeks": len(weeks),
        "green_months_pct": round(sum(1 for x in months if x > 0) / len(months) * 100.0, 2) if months else 0.0,
        "months": len(months),
        "yearly": yearly,
    }


def trade_stats(trades):
    trades_sorted = sorted(trades, key=lambda x: (x["exit_t"], x["entry_t"]))
    n = len(trades_sorted)
    wins = [x for x in trades_sorted if x["pnl"] > 0]
    losses = [x for x in trades_sorted if x["pnl"] <= 0]
    gp = sum(x["pnl"] for x in wins)
    gl = -sum(x["pnl"] for x in losses)
    streak = longest = 0
    for x in trades_sorted:
        if x["pnl"] <= 0:
            streak += 1
            longest = max(longest, streak)
        else:
            streak = 0
    return {
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(len(wins) / n * 100.0, 2) if n else 0.0,
        "profit_factor": round(gp / gl, 3) if gl > 0 else None,
        "avg_trade_usd": round(sum(x["pnl"] for x in trades_sorted) / n, 2) if n else 0.0,
        "avg_win_usd": round(gp / len(wins), 2) if wins else 0.0,
        "avg_loss_usd": round(-gl / len(losses), 2) if losses else 0.0,
        "longest_losing_streak": longest,
        "total_trade_pnl": round(sum(x["pnl"] for x in trades_sorted), 2),
        "trades_list": trades_sorted,
    }


def summarize_results(results, start_ts, end_ts):
    """Pool per-symbol results (each has its own $10,000 wallet)."""
    all_trades = []
    curves = []
    per_coin = {}
    worst_wallet_dd = 0.0
    total_net = 0.0
    orders = fees = borrow = 0
    symbols_with_trades = 0
    days = max(1.0, (end_ts - start_ts) / DAY)
    months = days / 30.4375
    for r in results:
        coin = r["symbol"]
        all_trades.extend(r["trades"])
        curves.append(r["curve"])
        orders += r.get("orders", 0)
        fees += r.get("fees", 0.0)
        borrow += r.get("borrow", 0.0)
        ts = trade_stats(r["trades"])
        cs = _curve_stats(r["curve"], START)
        worst_wallet_dd = max(worst_wallet_dd, cs["max_drawdown_pct"])
        ret = (r["final_equity"] / START - 1.0) * 100.0
        total_net += ret
        if r["trades"]:
            symbols_with_trades += 1
        per_coin[coin] = {
            "final_equity": round(r["final_equity"], 2),
            "total_return_pct": round(ret, 2),
            "trades": ts["trades"],
            "trades_per_month": round(ts["trades"] / months, 2) if months > 0 else 0.0,
            "win_rate_pct": ts["win_rate_pct"],
            "profit_factor": ts["profit_factor"],
            "avg_trade_usd": ts["avg_trade_usd"],
            "avg_win_usd": ts["avg_win_usd"],
            "avg_loss_usd": ts["avg_loss_usd"],
            "worst_drawdown_pct": cs["max_drawdown_pct"],
            "longest_losing_streak": ts["longest_losing_streak"],
            "green_weeks_pct": cs["green_weeks_pct"],
            "green_months_pct": cs["green_months_pct"],
            "orders": r.get("orders", 0),
            "fees": round(r.get("fees", 0.0), 2),
            "borrow": round(r.get("borrow", 0.0), 2),
            "total_trade_pnl": ts["total_trade_pnl"],
            "max_abs_exposure": round(r.get("max_abs_exposure", 0.0), 3),
            "avg_abs_exposure": round(r.get("avg_abs_exposure", 0.0), 3),
            **({"buy_hold_return_pct": r["buy_hold_return_pct"],
                "buy_hold_worst_drawdown_pct": r["buy_hold_worst_drawdown_pct"],
                "buy_hold_green_weeks_pct": r["buy_hold_green_weeks_pct"],
                "buy_hold_green_months_pct": r["buy_hold_green_months_pct"]}
               if "buy_hold_return_pct" in r else {}),
        }
    pooled_trades = trade_stats(all_trades)
    n_curves = len(curves)
    pooled_curve = []
    if n_curves and curves[0]:
        for k in range(len(curves[0])):
            t = curves[0][k][0]
            eq = sum(c[k][1] for c in curves) / n_curves
            pooled_curve.append([t, eq])
    pcs = _curve_stats(pooled_curve, START)
    net_return_pct = total_net / len(results) if results else 0.0
    out = {
        "trades": pooled_trades["trades"],
        "wins": pooled_trades["wins"],
        "losses": pooled_trades["losses"],
        "win_rate_pct": pooled_trades["win_rate_pct"],
        "profit_factor": pooled_trades["profit_factor"],
        "net_return_pct": round(net_return_pct, 2),
        "avg_trade_usd": pooled_trades["avg_trade_usd"],
        "avg_win_usd": pooled_trades["avg_win_usd"],
        "avg_loss_usd": pooled_trades["avg_loss_usd"],
        "worst_drawdown_pct": round(worst_wallet_dd, 2),
        "pooled_drawdown_pct": pcs["max_drawdown_pct"],
        "longest_losing_streak": pooled_trades["longest_losing_streak"],
        "trades_per_month": round(pooled_trades["trades"] / months, 2) if months > 0 else 0.0,
        "orders": orders,
        "orders_per_month": round(orders / months, 2) if months > 0 else 0.0,
        "fees": round(fees, 2),
        "borrow": round(borrow, 2),
        "total_trade_pnl": pooled_trades["total_trade_pnl"],
        "green_weeks_pct": pcs["green_weeks_pct"],
        "weeks": pcs["weeks"],
        "green_months_pct": pcs["green_months_pct"],
        "months": pcs["months"],
        "yearly": pcs["yearly"],
        "symbols_with_trades": symbols_with_trades,
        "symbols": [r["symbol"] for r in results if r["trades"]],
        "per_coin": per_coin,
    }
    return out


def buy_hold_result(coin, bars, start_ts, end_ts, slip):
    times = [b["t"] for b in bars]
    si = bisect.bisect_left(times, start_ts)
    ei = bisect.bisect_right(times, end_ts) - 1
    if si > ei:
        return {"symbol": coin, "return_pct": 0.0, "worst_drawdown_pct": 0.0,
                "green_weeks_pct": 0.0, "green_months_pct": 0.0}
    entry_fill = bars[si]["o"] * (1.0 + slip)
    qty = START / (entry_fill * (1.0 + FEE))
    curve = [[bars[i]["t"], qty * bars[i]["c"]] for i in range(si, ei + 1)]
    exit_fill = bars[ei]["c"] * (1.0 - slip)
    final_eq = qty * exit_fill * (1.0 - FEE)
    curve[-1][1] = final_eq
    cs = _curve_stats(curve, START)
    return {"symbol": coin, "return_pct": round((final_eq / START - 1.0) * 100.0, 2),
            "worst_drawdown_pct": cs["max_drawdown_pct"],
            "green_weeks_pct": cs["green_weeks_pct"],
            "green_months_pct": cs["green_months_pct"]}


# ---------------------------------------------------------------------------
# Engine 1: rebalanced time-series momentum (Parts 1 and risk paper)
# ---------------------------------------------------------------------------
def simulate_momentum(bars, start_ts, end_ts, rebalance, lookbacks, side_mode,
                      sizing, target_vol=0.01, slip=0.0, fee=FEE, borrow=BORROW,
                      cap=MAX_EXPOSURE, start_balance=START):
    """Daily marked-to-market wallet with rebalance at the next open.

    Signal at close of the last day of the week/month uses closes through that
    close only. Execution is at the next day open with slippage and fee on the
    actual change in coin quantity. A "trade" is one rebalance-to-rebalance
    holding interval while the target weight is non-zero; its P&L is the change
    in this wallet's equity over the interval after costs.
    """
    times = [b["t"] for b in bars]
    closes = [b["c"] for b in bars]
    start_idx = bisect.bisect_left(times, start_ts)
    end_idx = bisect.bisect_right(times, end_ts) - 1
    if start_idx > end_idx or start_idx >= len(bars):
        return {"symbol": "", "trades": [], "orders": 0, "curve": [],
                "final_equity": start_balance, "fees": 0.0, "borrow": 0.0,
                "max_abs_exposure": 0.0, "avg_abs_exposure": 0.0}
    cash = float(start_balance)
    qty = 0.0
    pending = None
    active = None
    trades = []
    orders = 0
    fees_total = 0.0
    borrow_total = 0.0
    curve = []
    exposures = []

    def record_trade(pnl, entry_t, entry_i, exit_t, exit_i, side, weight):
        trades.append({
            "symbol": "", "side": side, "entry_t": entry_t, "exit_t": exit_t,
            "entry_i": entry_i, "exit_i": exit_i, "pnl": pnl,
            "weight": round(weight, 4),
        })

    def execute(target_weight, price, ts, i):
        nonlocal cash, qty, orders, fees_total, active
        prev = active
        active = None
        eq_before = cash + qty * price
        target_qty = (target_weight * eq_before / price) if target_weight != 0 else 0.0
        delta = target_qty - qty
        if abs(delta) > 1e-12:
            if delta > 0:
                fill = price * (1.0 + slip)
                notional = delta * fill
                f = notional * fee
                cash -= notional + f
            else:
                d = -delta
                fill = price * (1.0 - slip)
                proceeds = d * fill
                f = proceeds * fee
                cash += proceeds - f
            fees_total += f
            qty = target_qty
            orders += 1
        eq_after = cash + qty * price
        if prev is not None:
            # All costs at this rebalance belong to the trade that just closed.
            record_trade(eq_after - prev["start_equity"], prev["entry_t"],
                         prev["entry_i"], ts, i, prev["side"], prev["weight"])
        if target_weight != 0 and abs(qty) > 1e-15:
            # A new trade starts before its own entry cost; that cost is in its
            # P&L. If a prior trade closed here, its after-cost equity is the
            # new start so the same cost is not counted twice.
            start_eq = eq_after if prev is not None else eq_before
            active = {"start_equity": start_eq, "entry_t": ts, "entry_i": i,
                      "side": "long" if target_weight > 0 else "short",
                      "weight": target_weight}

    for i in range(start_idx, end_idx + 1):
        bar = bars[i]
        if qty < 0 and i > start_idx:
            dt_days = max(0.0, (times[i] - times[i - 1]) / DAY)
            bc = abs(qty) * bar["o"] * borrow * dt_days
            cash -= bc
            borrow_total += bc
        if pending is not None:
            execute(pending, bar["o"], bar["t"], i)
            pending = None
        eq = cash + qty * bar["c"]
        curve.append([bar["t"], eq])
        if i + 1 <= end_idx and is_rebalance_day(bar["t"], bars[i + 1]["t"], rebalance):
            sig = momentum_signal(closes, i, lookbacks)
            if sig is not None:
                sc = vol_scalar(bars, closes, i, sizing, target_vol, cap)
                if sc is not None:
                    if side_mode == "long_only":
                        w = max(0.0, sig) * sc
                    else:
                        w = sig * sc
                    exposures.append(w)
                    pending = w
    if qty != 0:
        bar = bars[end_idx]
        if active is not None:
            prev = active
            active = None
            if qty > 0:
                fill = bar["c"] * (1.0 - slip)
                proceeds = qty * fill
                f = proceeds * fee
                cash += proceeds - f
            else:
                q = abs(qty)
                fill = bar["c"] * (1.0 + slip)
                notional = q * fill
                f = notional * fee
                cash -= notional + f
            fees_total += f
            qty = 0.0
            record_trade(cash - prev["start_equity"], prev["entry_t"], prev["entry_i"],
                         bar["t"], end_idx, prev["side"], prev["weight"])
            curve[-1][1] = cash
    elif active is not None:
        active = None
    return {
        "trades": trades, "orders": orders, "curve": curve, "final_equity": cash,
        "fees": fees_total, "borrow": borrow_total,
        "max_abs_exposure": max((abs(w) for w in exposures), default=0.0),
        "avg_abs_exposure": (sum(abs(w) for w in exposures) / len(exposures)) if exposures else 0.0,
    }


# ---------------------------------------------------------------------------
# Engine 2: ACFR 28-day top-third / 5-day holding in five tranches
# ---------------------------------------------------------------------------
def acfr_signals(bars, lookback=28):
    """Expanding time-series percentile rank of the 28-day return; no lookahead."""
    n = len(bars)
    sig = [0] * n
    hist = []
    for i in range(lookback, n):
        c0 = bars[i - lookback]["c"]
        c1 = bars[i]["c"]
        if c0 <= 0:
            continue
        r = c1 / c0 - 1.0
        if hist:
            rank = sum(1 for v in hist if v <= r) / len(hist)
            if rank >= 2.0 / 3.0:
                sig[i] = 1
            elif rank <= 1.0 / 3.0:
                sig[i] = -1
        hist.append(r)
    return sig


def simulate_acfr(bars, start_ts, end_ts, mode="long_only", hold_days=5,
                  slip=0.0, fee=FEE, borrow=BORROW, start_balance=START):
    """Five equal tranches; signal at close, enter next open, exit 5 days later."""
    times = [b["t"] for b in bars]
    sig = acfr_signals(bars, 28)
    start_idx = bisect.bisect_left(times, start_ts)
    end_idx = bisect.bisect_right(times, end_ts) - 1
    if start_idx > end_idx:
        return {"trades": [], "orders": 0, "curve": [], "final_equity": start_balance,
                "fees": 0.0, "borrow": 0.0, "max_abs_exposure": 0.0,
                "avg_abs_exposure": 0.0}
    cash = float(start_balance)
    active = []
    trades = []
    orders = 0
    fees_total = 0.0
    borrow_total = 0.0
    curve = []
    pending_side = 0
    exp_sum = 0.0
    exp_n = 0
    exp_max = 0.0

    def close_tranche(tr, price, ts, i, kind):
        nonlocal cash, fees_total
        if tr["side"] == "long":
            fill = price * (1.0 - slip)
            proceeds = tr["qty"] * fill
            exit_fee = proceeds * fee
            cash += proceeds - exit_fee
            pnl = proceeds - exit_fee - tr["entry_cost"] - tr["borrow"]
        else:
            fill = price * (1.0 + slip)
            cover = tr["qty"] * fill
            exit_fee = cover * fee
            cash -= cover + exit_fee
            pnl = tr["entry_net"] - cover - exit_fee - tr["borrow"]
        fees_total += exit_fee
        trades.append({
            "side": tr["side"], "entry_t": tr["entry_t"], "exit_t": ts,
            "entry_i": tr["entry_i"], "exit_i": i, "pnl": pnl,
            "fees": tr["entry_fee"] + exit_fee, "borrow": tr["borrow"],
            "exit_kind": kind,
        })

    for i in range(start_idx, end_idx + 1):
        bar = bars[i]
        # borrow on open shorts held into this bar
        if i > start_idx:
            dt_days = max(0.0, (times[i] - times[i - 1]) / DAY)
            for tr in active:
                if tr["side"] == "short":
                    bc = tr["qty"] * bar["o"] * borrow * dt_days
                    cash -= bc
                    tr["borrow"] += bc
                    borrow_total += bc
        # exits at this open
        still = []
        for tr in active:
            if tr["exit_i"] == i:
                close_tranche(tr, bar["o"], bar["t"], i, "hold_5d")
            else:
                still.append(tr)
        active = still
        # entry at this open from the prior close signal
        if pending_side and i > start_idx:
            # equity at open
            eq_open = cash
            for tr in active:
                if tr["side"] == "long":
                    eq_open += tr["qty"] * bar["o"]
                else:
                    eq_open -= tr["qty"] * bar["o"]
            alloc = max(0.0, eq_open / 5.0)
            if pending_side > 0 and mode == "long_only" or pending_side > 0:
                fill = bar["o"] * (1.0 + slip)
                if fill > 0 and alloc > 0:
                    # do not spend more cash than available
                    spend = min(alloc, max(0.0, cash) / (1.0 + fee))
                    qty = spend / fill
                    if qty > 0:
                        entry_fee = qty * fill * fee
                        cash -= qty * fill + entry_fee
                        active.append({"side": "long", "qty": qty, "entry_t": bar["t"],
                                       "entry_i": i, "exit_i": i + hold_days,
                                       "entry_cost": qty * fill + entry_fee,
                                       "entry_fee": entry_fee, "entry_net": 0.0,
                                       "borrow": 0.0})
                        orders += 1
            elif pending_side < 0 and mode == "long_short":
                fill = bar["o"] * (1.0 - slip)
                if fill > 0 and alloc > 0:
                    qty = alloc / (fill * (1.0 + fee))
                    if qty > 0:
                        entry_fee = qty * fill * fee
                        cash += qty * fill - entry_fee
                        active.append({"side": "short", "qty": qty, "entry_t": bar["t"],
                                       "entry_i": i, "exit_i": i + hold_days,
                                       "entry_cost": 0.0, "entry_fee": entry_fee,
                                       "entry_net": qty * fill - entry_fee, "borrow": 0.0})
                        orders += 1
            pending_side = 0
        # mark to close
        eq = cash
        for tr in active:
            if tr["side"] == "long":
                eq += tr["qty"] * bar["c"]
            else:
                eq -= tr["qty"] * bar["c"]
        curve.append([bar["t"], eq])
        exposure = abs(eq - cash) / eq if eq > 0 else 0.0
        exp_sum += exposure
        exp_n += 1
        exp_max = max(exp_max, exposure)
        # signal at this close schedules next open entry
        if i + 1 <= end_idx:
            if sig[i] > 0:
                pending_side = 1
            elif sig[i] < 0 and mode == "long_short":
                pending_side = -1
            else:
                pending_side = 0
    # liquidate anything open at the last close
    if active:
        bar = bars[end_idx]
        for tr in active:
            close_tranche(tr, bar["c"], bar["t"], end_idx, "end_of_data")
        active = []
        curve[-1][1] = cash
    return {
        "trades": trades, "orders": orders, "curve": curve, "final_equity": cash,
        "fees": fees_total, "borrow": borrow_total,
        "max_abs_exposure": exp_max, "avg_abs_exposure": exp_sum / exp_n if exp_n else 0.0,
    }


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
def run_variant(data, spec, start_ts, end_ts, buy_hold_by_coin):
    group = spec["group"]
    per_coin = {}
    if group == "tsmom":
        for coin in COINS:
            res = simulate_momentum(
                data[coin], start_ts, end_ts, spec["rebalance"], spec["lookbacks"],
                spec["side"], spec["sizing"], target_vol=spec.get("target_vol", 0.01),
                slip=par.SLIP[coin] / 10000.0)
            res["symbol"] = coin
            for tr in res["trades"]:
                tr["symbol"] = coin
            res.update(_bh_fields(buy_hold_by_coin[coin]))
            per_coin[coin] = res
    elif group == "acfr":
        if spec["universe"] == "single":
            coin = spec["coin"]
            bars = data[coin]
            slip = par.SLIP[coin] / 10000.0
            res = simulate_acfr(bars, start_ts, end_ts, spec["mode"], slip=slip)
            res["symbol"] = coin
            res.update(_bh_fields(buy_hold_by_coin[coin]))
            per_coin[coin] = res
        elif spec["universe"] == "each_coin":
            for coin in COINS:
                res = simulate_acfr(data[coin], start_ts, end_ts, spec["mode"],
                                    slip=par.SLIP[coin] / 10000.0)
                res["symbol"] = coin
                res.update(_bh_fields(buy_hold_by_coin[coin]))
                per_coin[coin] = res
        elif spec["universe"] == "market":
            bars = spec["market_bars"]
            slip = spec["market_slip"]
            res = simulate_acfr(bars, start_ts, end_ts, spec["mode"], slip=slip)
            res["symbol"] = "MKT7"
            res.update(_bh_fields(buy_hold_by_coin["MKT7"]))
            per_coin["MKT7"] = res
    elif group == "risk":
        if spec["universe"] == "single":
            coin = "BTC"
            res = simulate_momentum(
                data[coin], start_ts, end_ts, "weekly", spec["lookbacks"],
                spec["side"], spec["sizing"], target_vol=spec.get("target_vol", 0.01),
                slip=par.SLIP[coin] / 10000.0)
            res["symbol"] = coin
            res.update(_bh_fields(buy_hold_by_coin[coin]))
            per_coin[coin] = res
        elif spec["universe"] == "each_coin":
            for coin in COINS:
                res = simulate_momentum(
                    data[coin], start_ts, end_ts, "weekly", spec["lookbacks"],
                    spec["side"], spec["sizing"], target_vol=spec.get("target_vol", 0.01),
                    slip=par.SLIP[coin] / 10000.0)
                res["symbol"] = coin
                res.update(_bh_fields(buy_hold_by_coin[coin]))
                per_coin[coin] = res
    results = [per_coin[c] for c in COINS if c in per_coin]
    if "MKT7" in per_coin:
        results.append(per_coin["MKT7"])
    return summarize_results(results, start_ts, end_ts)


def _bh_fields(bh):
    return {
        "buy_hold_return_pct": bh["return_pct"],
        "buy_hold_worst_drawdown_pct": bh["worst_drawdown_pct"],
        "buy_hold_green_weeks_pct": bh["green_weeks_pct"],
        "buy_hold_green_months_pct": bh["green_months_pct"],
    }


def build_specs(data, index_bars):
    specs = []
    # Part 1: AQR time-series momentum grid.
    for rebalance in ("monthly", "weekly"):
        for side in ("long_only", "long_short"):
            for sizing, label in (("raw", "raw 1x"), ("rv", "realized vol 1%"),
                                  ("rv", "realized vol 0.5%"), ("atr", "ATR 1%"),
                                  ("atr", "ATR 0.5%")):
                tv = 0.01 if "1%" in label else (0.005 if "0.5%" in label else 0.01)
                tag = ("raw" if sizing == "raw" else
                       ("rv1" if sizing == "rv" and tv == 0.01 else
                        ("rv05" if sizing == "rv" else
                         ("atr1" if tv == 0.01 else "atr05"))))
                specs.append({
                    "id": f"tsmom_{rebalance}_{side}_{tag}",
                    "group": "tsmom",
                    "label": f"AQR TSMOM 30/90/365d, {rebalance}, {side.replace('_', '+')}, {label}",
                    "rebalance": rebalance, "lookbacks": [30, 90, 365],
                    "side": side, "sizing": sizing, "target_vol": tv,
                    "max_exposure": MAX_EXPOSURE,
                })
    # Part 2a: ACFR 28-day top-third, hold 5 days.
    specs.extend([
        {"id": "acfr_btc_long", "group": "acfr", "universe": "single", "coin": "BTC",
         "mode": "long_only", "label": "ACFR 2024: BTC 28d top third, hold 5d, long only"},
        {"id": "acfr_btc_long_short", "group": "acfr", "universe": "single", "coin": "BTC",
         "mode": "long_short", "label": "ACFR 2024: BTC 28d top/bottom third, hold 5d, long+short"},
        {"id": "acfr_each_coin_long", "group": "acfr", "universe": "each_coin",
         "mode": "long_only", "label": "ACFR 2024: each coin 28d top third, hold 5d, long only (pooled)"},
        {"id": "acfr_each_coin_long_short", "group": "acfr", "universe": "each_coin",
         "mode": "long_short", "label": "ACFR 2024: each coin 28d top/bottom third, hold 5d, long+short (pooled)"},
        {"id": "acfr_market_long", "group": "acfr", "universe": "market",
         "market_bars": index_bars, "market_slip": sum(par.SLIP[c] for c in COINS) / len(COINS) / 10000.0,
         "mode": "long_only", "label": "ACFR 2024: equal-weight 7-coin market index, top third, hold 5d, long only"},
        {"id": "acfr_market_long_short", "group": "acfr", "universe": "market",
         "market_bars": index_bars, "market_slip": sum(par.SLIP[c] for c in COINS) / len(COINS) / 10000.0,
         "mode": "long_short", "label": "ACFR 2024: equal-weight 7-coin market index, top/bottom third, hold 5d, long+short"},
    ])
    # Part 2b: Risk Management slow 12-week vs fast 1-week Bitcoin weekly rule.
    for lk, name in (([84], "slow_12w"), ([28], "intermediate_4w"), ([7], "fast_1w"),
                     ([7, 84], "blend_slow_fast")):
        for side in ("long_only", "long_short"):
            specs.append({
                "id": f"risk_btc_{name}_{side}_raw", "group": "risk", "universe": "single",
                "lookbacks": lk, "side": side, "sizing": "raw",
                "label": f"Risk Mgmt 2026: BTC weekly {name}, {side.replace('_', '+')}, raw 1x",
            })
    for lk, name in (([84], "slow_12w"), ([7], "fast_1w")):
        for side in ("long_only", "long_short"):
            specs.append({
                "id": f"risk_btc_{name}_{side}_rv1", "group": "risk", "universe": "single",
                "lookbacks": lk, "side": side, "sizing": "rv", "target_vol": 0.01,
                "label": f"Risk Mgmt 2026: BTC weekly {name}, {side.replace('_', '+')}, realized vol 1%",
            })
    for lk, name in (([84], "slow_12w"), ([7], "fast_1w")):
        specs.append({
            "id": f"risk_each_coin_{name}_long_raw", "group": "risk", "universe": "each_coin",
            "lookbacks": lk, "side": "long_only", "sizing": "raw",
            "label": f"Risk Mgmt 2026 rule on each coin: weekly {name}, long only, raw (pooled)",
        })
    return specs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()
    t0 = time.time()
    print("loading daily data ...", flush=True)
    data = load_daily()
    index_bars = equal_weight_index(data)
    last_t = data[COINS[0]][-1]["t"]
    full_start = data[COINS[0]][0]["t"]
    periods = {
        "full": (full_start, last_t),
        "sealed": (SEALED_START, min(last_t, SEALED_END)),
    }
    bh = {}
    index_slip = sum(par.SLIP[c] for c in COINS) / len(COINS) / 10000.0
    for pname, (s, e) in periods.items():
        bh[pname] = {c: buy_hold_result(c, data[c], s, e, par.SLIP[c] / 10000.0) for c in COINS}
        bh[pname]["MKT7"] = buy_hold_result("MKT7", index_bars, s, e, index_slip)
    specs = build_specs(data, index_bars)
    print(f"{len(specs)} variants; daily bars {len(data['BTC'])}", flush=True)
    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": ("Slow momentum study on Binance spot USDT 15m data aggregated to complete UTC "
                   "daily bars; next daily open execution; 0.10% fee + measured slippage per fill; "
                   "0.03%/day short borrow; no live bot or state changed."),
        "symbols": COINS,
        "data_range": [full_start, last_t],
        "sealed_range": list(periods["sealed"]),
        "splits": {k: list(v) for k, v in SPLITS.items()},
        "costs": {"fee_per_fill": FEE, "slippage_bps": {c: par.SLIP[c] for c in COINS},
                  "short_borrow_daily": BORROW, "exposure_cap": MAX_EXPOSURE,
                  "maker_mode": "not used; all entries/exits at next daily open"},
        "gate_v2": gate_v2.THRESHOLDS,
        "buy_hold": {
            pname: {c: bh[pname][c] for c in bh[pname]} for pname in periods
        },
        "variants": [],
    }
    for idx, spec in enumerate(specs, 1):
        t1 = time.time()
        row = {k: v for k, v in spec.items() if k not in ("market_bars",)}
        row["periods"] = {}
        for pname, (s, e) in periods.items():
            m = run_variant(data, spec, s, e, bh[pname])
            if pname == "sealed":
                m["gate_v2"] = gate_v2.evaluate(m)
            row["periods"][pname] = m
        out["variants"].append(row)
        sf = row["periods"]["sealed"]
        ff = row["periods"]["full"]
        print(f"[{idx}/{len(specs)}] {spec['id']} | full net {ff['net_return_pct']}% PF {ff['profit_factor']} "
              f"| sealed net {sf['net_return_pct']}% PF {sf['profit_factor']} n={sf['trades']} "
              f"V2={sf['gate_v2']['passed']} ({time.time() - t1:.2f}s)", flush=True)
    out["runtime_seconds"] = round(time.time() - t0, 1)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print(f"wrote {args.out} in {out['runtime_seconds']}s", flush=True)


if __name__ == "__main__":
    main()
