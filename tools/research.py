"""Strategy research harness (research only; the live bot does not import this).

Loads Coinbase 4h and daily candles built by tools/fetch_history.py and tests a
small set of rule variants with the same costs as the live paper bot:
  * taker fee 0.10% on every fill (entry and exit)
  * slippage 0.0155% (1.55 bps) on every fill, always against us
  * risk 1% of equity at the stop (fees and stop slippage included), no leverage
  * one position per pair, max two positions, long only
  * shared cash across both pairs, starting balance $10,000

Split (fixed before any test was run):
  DEV     : 2016-06-01 to 2025-06-30  (ideas are chosen on this part only)
  HOLDOUT : 2025-07-01 to 2026-12-29  (touched once, after the choice)

The 25% drawdown kill switch is NOT simulated here: it needs an owner reset and
would stop a 10-year test for good. backtest.py follows this harness.

Usage:
  python tools/research.py dev       # table on the development part
  python tools/research.py holdout   # table on the held-out part
  python tools/research.py both      # both tables
"""

import csv
import json
import math
import os
import sys
import time
import bisect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data", "backtest")
PAIRS = ["BTCUSD", "ETHUSD"]
START = 1464739200          # 2016-06-01 00:00 UTC
HOLDOUT_START = 1751328000  # 2025-07-01 00:00 UTC
END = 1798502400            # 2026-12-29 00:00 UTC (inclusive open end for entries)
FEE = 0.0010
SLIP = 0.000155
RISK = 0.01
START_BALANCE = 10000.0
BARS_4H = 4 * 3600
BARS_1D = 24 * 3600


def load_csv(pair, minutes):
    path = os.path.join(DATA_DIR, f"{pair}_{minutes}.csv")
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out.append({"t": int(row["t"]), "o": float(row["o"]), "h": float(row["h"]),
                        "l": float(row["l"]), "c": float(row["c"]), "v": float(row["v"])})
    out.sort(key=lambda c: c["t"])
    return out


def sma_at(values, i, period):
    if i + 1 < period:
        return None
    return sum(values[i - period + 1:i + 1]) / period


def atr_at(bars, i, period=14):
    if i < period:
        return None
    trs = []
    for k in range(i - period + 1, i + 1):
        h, l = bars[k]["h"], bars[k]["l"]
        pc = bars[k - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs) / period


def daily_regime(daily):
    """For each daily bar: True when its close is above its 200-day SMA (else False / None)."""
    closes = [c["c"] for c in daily]
    out = []
    for i in range(len(daily)):
        ma = sma_at(closes, i, 200)
        out.append(None if ma is None else closes[i] > ma)
    return out


def regime_for_bars(bars, daily, reg, bar_seconds):
    """Daily regime value known at each bar's close (last daily candle already closed)."""
    day_close_times = [d["t"] + BARS_1D for d in daily]
    out = []
    for b in bars:
        tc = b["t"] + bar_seconds
        k = bisect.bisect_right(day_close_times, tc) - 1
        out.append(reg[k] if k >= 0 else None)
    return out


class Portfolio:
    """Shared-cash portfolio simulator for both pairs (the real comparison)."""

    def __init__(self, data, start_ts, end_ts, params):
        self.data = data
        self.start = start_ts
        self.end = end_ts
        self.p = params

    def run(self):
        p = self.p
        entry_ma = p.get("entry_ma", 50)
        breakout = p.get("breakout", 20)
        slope_lb = p.get("slope_lb", 5)
        exit_ma = p.get("exit_ma")
        stop_mode = p.get("stop_mode", "pct")
        stop_value = p.get("stop_value", 0.02)
        trail_pct = p.get("trail_pct")
        use_regime = p.get("regime", False)
        bar_seconds = p.get("bar_seconds", BARS_4H)
        volume_gate = bool(p.get("volume_gate", False))
        volume_lookback = int(p.get("volume_lookback", 20))
        volume_factor = float(p.get("volume_factor", 1.0))
        volume_direction = bool(p.get("volume_direction", False))
        fee_rate = float(p.get("fee", FEE))  # per-series fee model (Coinbase 0.60% for page data)
        bars_by_pair = self.data["bars"]
        regime_by_pair = self.data.get("regime") if use_regime else None

        prep = {}
        for pair in PAIRS:
            bars = bars_by_pair[pair]
            closes = [b["c"] for b in bars]
            index = {b["t"]: i for i, b in enumerate(bars)}
            prep[pair] = {"bars": bars, "closes": closes, "index": index}

        timestamps = sorted({b["t"] for pair in PAIRS for b in bars_by_pair[pair]
                             if self.start <= b["t"] <= self.end})
        cash = START_BALANCE
        positions = {}
        pending = {}  # pair -> signal waiting for the next candle's open
        trades = []
        last_close = {}
        curve = []
        peak = START_BALANCE
        max_dd = 0.0
        held_slots = 0
        total_slots = 0

        def equity():
            return cash + sum(pos["qty"] * last_close[pair] for pair, pos in positions.items())

        for t in timestamps:
            for pair in PAIRS:
                pr = prep[pair]
                i = pr["index"].get(t)
                if i is None:
                    continue
                bars = pr["bars"]
                closes = pr["closes"]
                bar = bars[i]
                # A signal from the previous candle fills at THIS candle's open.
                sig = pending.pop(pair, None)
                if sig is not None and pair not in positions:
                    price = bar["o"] * (1.0 + SLIP)
                    if stop_mode == "atr":
                        stop = price - stop_value * sig["atr"] if sig["atr"] else None
                    else:
                        stop = price * (1.0 - stop_value)
                    if stop is not None and 0 < stop < price:
                        stop_fill = stop * (1.0 - SLIP)
                        loss_per_coin = (price - stop_fill) + price * fee_rate + stop_fill * fee_rate
                        eq = equity()
                        qty = math.floor((eq * RISK / loss_per_coin) * 1e8) / 1e8
                        max_qty = math.floor((cash / (price * (1.0 + fee_rate))) * 1e8) / 1e8
                        qty = min(qty, max_qty)
                        if qty > 0:
                            cost = qty * price
                            fee = cost * fee_rate
                            cash -= cost + fee
                            positions[pair] = {"qty": qty, "entry_price": price, "entry_fee": fee, "stop": stop,
                                               "peak_close": price, "entry_time": t, "bars": 0}
                last_close[pair] = bar["c"]
                total_slots += 1

                pos = positions.get(pair)
                if pos is not None:
                    held_slots += 1
                    stop = pos["stop"]
                    if trail_pct:
                        stop = max(stop, pos["peak_close"] * (1.0 - trail_pct))
                    exit_price = None
                    kind = None
                    if bar["o"] <= stop:
                        exit_price, kind = bar["o"] * (1.0 - SLIP), "stop_gap"
                    elif bar["l"] <= stop:
                        exit_price, kind = stop * (1.0 - SLIP), "stop"
                    else:
                        if exit_ma:
                            ma_v = sma_at(closes, i, exit_ma)
                            if ma_v is not None and bar["c"] < ma_v:
                                exit_price, kind = bar["c"] * (1.0 - SLIP), "trend_break"
                        if exit_price is None and use_regime and regime_by_pair[pair][i] is False:
                            exit_price, kind = bar["c"] * (1.0 - SLIP), "regime_exit"
                    if exit_price is not None:
                        proceeds = pos["qty"] * exit_price
                        fee = proceeds * fee_rate
                        cash += proceeds - fee
                        cost = pos["qty"] * pos["entry_price"]
                        pnl = proceeds - cost - pos["entry_fee"] - fee
                        trades.append({"pair": pair, "entry_time": pos["entry_time"], "exit_time": t,
                                       "entry_price": pos["entry_price"], "exit_price": exit_price, "qty": pos["qty"],
                                       "pnl": pnl, "pnl_pct": pnl / cost * 100.0, "fees": pos["entry_fee"] + fee,
                                       "exit_kind": kind, "bars": pos["bars"]})
                        del positions[pair]
                        pos = None
                    else:
                        pos["peak_close"] = max(pos["peak_close"], bar["c"])
                        pos["bars"] += 1

                if pos is None and pair not in pending and t <= self.end and i >= max(entry_ma + slope_lb, breakout + 1):
                    allowed = True
                    if use_regime and regime_by_pair[pair][i] is not True:
                        allowed = False
                    if allowed and i + 1 < len(bars):
                        ma_now = sma_at(closes, i, entry_ma)
                        ma_prev = sma_at(closes, i - slope_lb, entry_ma)
                        prior_high = max(b["h"] for b in bars[i - breakout:i])
                        vol_ok = True
                        if volume_gate:
                            vol_ok = False
                            if i + 1 >= volume_lookback:
                                vols = [b.get("v") for b in bars[i - volume_lookback + 1:i + 1]]
                                if all(v is not None and float(v) >= 0 for v in vols):
                                    avg = sum(float(v) for v in vols) / volume_lookback
                                    cur = float(vols[-1])
                                    if avg > 0 and cur > 0 and cur > avg * volume_factor:
                                        vol_ok = True
                                        if volume_direction:
                                            prev = float(vols[-2]) if i >= 1 else 0.0
                                            vol_ok = prev > 0 and cur > prev and bars[i]["c"] >= bars[i]["o"]
                        if vol_ok and ma_now is not None and ma_prev is not None and \
                                closes[i] > ma_now and closes[i] > prior_high and ma_now > ma_prev:
                            a = atr_at(bars, i, p.get("atr_period", 14)) if stop_mode == "atr" else None
                            pending[pair] = {"atr": a}
            eq = equity()
            peak = max(peak, eq)
            max_dd = max(max_dd, (peak - eq) / peak * 100.0)
            curve.append((t, eq))

        for pair in list(positions):
            pos = positions.pop(pair)
            exit_price = last_close[pair] * (1.0 - SLIP)
            proceeds = pos["qty"] * exit_price
            fee = proceeds * fee_rate
            cash += proceeds - fee
            cost = pos["qty"] * pos["entry_price"]
            pnl = proceeds - cost - pos["entry_fee"] - fee
            trades.append({"pair": pair, "entry_time": pos["entry_time"], "exit_time": curve[-1][0],
                           "entry_price": pos["entry_price"], "exit_price": exit_price, "qty": pos["qty"],
                           "pnl": pnl, "pnl_pct": pnl / cost * 100.0, "fees": pos["entry_fee"] + fee,
                           "exit_kind": "end_of_data", "bars": pos["bars"]})
        if curve:
            curve[-1] = (curve[-1][0], cash)

        wins = [x for x in trades if x["pnl"] > 0]
        gp = sum(x["pnl"] for x in wins)
        gl = -sum(x["pnl"] for x in trades if x["pnl"] <= 0)
        years = max((self.end - self.start) / (365.25 * 86400), 1e-9)
        equity_end = cash
        return {
            "trades": len(trades), "wins": len(wins), "win_rate": (len(wins) / len(trades) * 100.0) if trades else None,
            "return_pct": (equity_end / START_BALANCE - 1.0) * 100.0, "equity": equity_end,
            "cagr_pct": ((equity_end / START_BALANCE) ** (1.0 / years) - 1.0) * 100.0,
            "max_dd": max_dd, "fees": sum(x["fees"] for x in trades),
            "profit_factor": (gp / gl) if gl > 0 else None,
            "exposure": (held_slots / total_slots * 100.0) if total_slots else 0.0,
            "exit_kinds": {k: sum(1 for x in trades if x["exit_kind"] == k) for k in sorted({x["exit_kind"] for x in trades})},
            "trade_list": trades, "curve": curve,
        }


def benchmark_regime_daily(data, start_ts, end_ts, pairs=("BTCUSD", "ETHUSD")):
    """Dead-simple benchmark: hold each coin while its daily close is above its 200-day SMA.

    Each coin gets an equal sleeve of the $10,000 (half each when two coins).
    Buys at the daily close when the close is above the average, sells at the
    daily close when it is below. Fees and slippage on every fill.
    """
    daily = data["daily"]
    sleeve_start = START_BALANCE / len(pairs)
    curves = []
    exposures = []
    exposure_single = None
    trades = 0
    fees_total = 0.0
    for pair in pairs:
        bars = daily[pair]
        closes = [b["c"] for b in bars]
        cash = sleeve_start
        qty = 0.0
        entry_price = 0.0
        entry_fee = 0.0
        curve = {}
        last_bar = None
        days_in = 0
        days_total = 0
        for i, bar in enumerate(bars):
            t = bar["t"]
            if t < start_ts:
                continue
            if t > end_ts:
                break
            last_bar = bar
            days_total += 1
            if qty > 0.0:
                days_in += 1
            ma = sma_at(closes, i, 200)
            if ma is not None:
                above = closes[i] > ma
                if above and qty == 0.0:
                    price = bar["c"] * (1.0 + SLIP)
                    qty = cash / (price * (1.0 + FEE))
                    entry_fee = qty * price * FEE
                    cash = 0.0
                    entry_price = price
                    trades += 1
                    fees_total += entry_fee
                elif not above and qty > 0.0:
                    price = bar["c"] * (1.0 - SLIP)
                    proceeds = qty * price
                    fee = proceeds * FEE
                    cash = proceeds - fee
                    fees_total += fee
                    qty = 0.0
            curve[t] = cash + qty * bar["c"]
        if qty > 0.0 and last_bar is not None:
            last = last_bar["c"]
            proceeds = qty * last * (1.0 - SLIP)
            fee = proceeds * FEE
            cash = proceeds - fee
            fees_total += fee
            qty = 0.0
            curve[last_bar["t"]] = cash
        curves.append(curve)
        exposures.append((days_in / days_total * 100.0) if days_total else 0.0)
    stamps = sorted(set().union(*[set(c) for c in curves]))
    equity_curve = []
    peak = START_BALANCE
    max_dd = 0.0
    for t in stamps:
        eq = 0.0
        for c in curves:
            # carry the last known sleeve value
            keys = [k for k in c if k <= t]
            eq += c[max(keys)] if keys else sleeve_start
        peak = max(peak, eq)
        max_dd = max(max_dd, (peak - eq) / peak * 100.0)
        equity_curve.append((t, eq))
    final = sum(c[max(c)] for c in curves if c)
    years = max((end_ts - start_ts) / (365.25 * 86400), 1e-9)
    exposure = sum(exposures) / len(exposures) if exposures else 0.0
    return {"trades": trades, "win_rate": None, "return_pct": (final / START_BALANCE - 1.0) * 100.0, "equity": final,
            "cagr_pct": ((final / START_BALANCE) ** (1.0 / years) - 1.0) * 100.0, "max_dd": max_dd, "fees": fees_total,
            "profit_factor": None, "exposure": exposure, "exit_kinds": {}, "trade_list": [], "curve": equity_curve}


def buy_and_hold(data, start_ts, end_ts):
    """Equal-weight buy and hold (half BTC, half ETH), fees and slippage once."""
    out = {}
    for pair in PAIRS:
        bars = [b for b in data["bars"][pair] if start_ts <= b["t"] <= end_ts]
        buy = bars[0]["o"] * (1.0 + SLIP) * (1.0 + FEE)
        sell = bars[-1]["c"] * (1.0 - SLIP) * (1.0 - FEE)
        out[pair] = (sell / buy - 1.0) * 100.0
    out["avg"] = (out["BTCUSD"] + out["ETHUSD"]) / 2.0
    return out


# ---------------------------------------------------------------------------
# The variants. A small set, each idea tested alone and then combined.
# "slope_lb 5" means: the moving average must be higher than 5 bars ago.
# ---------------------------------------------------------------------------
VARIANTS = [
    # v0: exactly the rules the bot runs today.
    {"name": "v0_baseline", "entry_ma": 50, "breakout": 20, "slope_lb": 5, "stop_mode": "pct", "stop_value": 0.02, "exit_ma": 50},
    # v1: same entry, wider fixed stop (5% instead of 2%). Size shrinks so risk stays 1%.
    {"name": "v1_wide_stop_5pct", "entry_ma": 50, "breakout": 20, "slope_lb": 5, "stop_mode": "pct", "stop_value": 0.05, "exit_ma": 50},
    # v2: 5% initial stop + trailing stop 8% below the highest close since entry; trend-break exit kept.
    {"name": "v2_trailing_8pct", "entry_ma": 50, "breakout": 20, "slope_lb": 5, "stop_mode": "pct", "stop_value": 0.05, "trail_pct": 0.08, "exit_ma": 50},
    # v3: trend-break exit does the work, stop far away (10%) as a disaster stop only.
    {"name": "v3_wide_stop_10pct", "entry_ma": 50, "breakout": 20, "slope_lb": 5, "stop_mode": "pct", "stop_value": 0.10, "exit_ma": 50},
    # v4: slower filter (100-bar average, 55-bar breakout high), 5% stop, exit on 100-bar break.
    {"name": "v4_slow_filter", "entry_ma": 100, "breakout": 55, "slope_lb": 5, "stop_mode": "pct", "stop_value": 0.05, "exit_ma": 100},
    # v5: volatility stop: stop = entry - 3 x ATR(14); size follows the stop so risk stays 1%.
    {"name": "v5_atr_stop_3x", "entry_ma": 50, "breakout": 20, "slope_lb": 5, "stop_mode": "atr", "stop_value": 3.0, "exit_ma": 50},
    # v6: baseline entry with a regime filter: only buy when the daily close is above its 200-day average;
    #     sell when the daily close falls below it. 5% stop, trend-break exit kept.
    {"name": "v6_daily200_regime", "entry_ma": 50, "breakout": 20, "slope_lb": 5, "stop_mode": "pct", "stop_value": 0.05, "exit_ma": 50, "regime": True},
    # v7: combined: slow filter + daily 200 regime + 3xATR stop + 100-bar trend-break exit.
    {"name": "v7_combined", "entry_ma": 100, "breakout": 55, "slope_lb": 5, "stop_mode": "atr", "stop_value": 3.0, "exit_ma": 100, "regime": True},
    # v8: combined without the volatility stop: slow filter + daily regime + 5% stop.
    {"name": "v8_slow_regime", "entry_ma": 100, "breakout": 55, "slope_lb": 5, "stop_mode": "pct", "stop_value": 0.05, "exit_ma": 100, "regime": True},
    # v9: daily candles: 50-day average, 20-day breakout high, 3xATR(14) stop, exit on a close below the 50-day.
    {"name": "v9_daily_candles", "entry_ma": 50, "breakout": 20, "slope_lb": 5, "stop_mode": "atr", "stop_value": 3.0, "exit_ma": 50, "bar_seconds": BARS_1D},
]


def build_data():
    data = {"bars": {}, "daily": {}, "raw_daily": {}}
    for pair in PAIRS:
        bars4 = [b for b in load_csv(pair, 240) if START <= b["t"] <= END]
        daily = [b for b in load_csv(pair, 1440) if START - 260 * BARS_1D <= b["t"] <= END]
        data["bars"][pair] = bars4
        data["daily"][pair] = daily
        reg = daily_regime(daily)
        data["raw_daily"][pair] = daily
        data["regime:" + pair] = reg
    return data


def prepare_regime(data):
    """Regime arrays for 4h bars (and 1d bars) using daily closes above the 200-day average."""
    data["regime"] = {}
    data["regime_1d"] = {}
    for pair in PAIRS:
        daily = data["raw_daily"][pair]
        reg = data["regime:" + pair]
        # map daily regime onto daily bars directly (for the daily variant)
        first_valid = next((i for i, r in enumerate(reg) if r is not None), len(reg))
        data["regime_1d"][pair] = [None] * first_valid + [reg[i] for i in range(first_valid, len(reg))]
        data["regime"][pair] = regime_for_bars(data["bars"][pair], daily, reg, BARS_4H)


def evaluate(name, params, data, start_ts, end_ts):
    if params.get("bar_seconds") == BARS_1D:
        view = {"bars": {p: data["daily"][p] for p in PAIRS}, "regime": data["regime_1d"]}
        res = Portfolio(view, start_ts, end_ts, params).run()
    else:
        res = Portfolio({"bars": data["bars"], "regime": data["regime"]}, start_ts, end_ts, params).run()
    res["name"] = name
    return res


def table(results, bh, title):
    print("=" * 100)
    print(title)
    print("=" * 100)
    print(f"{'variant':<22}{'trades':>7}{'win%':>7}{'return%':>9}{'CAGR%':>8}{'maxDD%':>8}{'fees$':>9}{'PF':>6}{'in mkt%':>8}")
    print("-" * 100)
    for r in results:
        wr = f"{r['win_rate']:.1f}" if r["win_rate"] is not None else "n/a"
        pf = f"{r['profit_factor']:.2f}" if r["profit_factor"] is not None else "n/a"
        ex = f"{r['exposure']:.0f}" if r["exposure"] is not None else "n/a"
        print(f"{r['name']:<22}{r['trades']:>7}{wr:>7}{r['return_pct']:>9.2f}{r['cagr_pct']:>8.2f}{r['max_dd']:>8.2f}{r['fees']:>9.0f}{pf:>6}{ex:>8}")
    print("-" * 100)
    print(f"buy and hold (half BTC, half ETH): BTC {bh['BTCUSD']:+.2f}%  ETH {bh['ETHUSD']:+.2f}%  average {bh['avg']:+.2f}%  (fees and slippage once)")
    print("=" * 100)


def run_window(data, name, start_ts, end_ts, verbose=True):
    results = []
    for v in VARIANTS:
        results.append(evaluate(v["name"], v, data, start_ts, end_ts))
    bench_btc = benchmark_regime_daily(data, start_ts, end_ts, pairs=("BTCUSD",))
    bench_btc["name"] = "b1_hold_btc_above_200d"
    bench_both = benchmark_regime_daily(data, start_ts, end_ts, pairs=("BTCUSD", "ETHUSD"))
    bench_both["name"] = "b2_hold_both_above_200d"
    results += [bench_btc, bench_both]
    bh = buy_and_hold(data, start_ts, end_ts)
    if verbose:
        table(results, bh, f"{name}: {time.strftime('%Y-%m-%d', time.gmtime(start_ts))} to {time.strftime('%Y-%m-%d', time.gmtime(end_ts))} UTC")
    return results, bh


def volume_check(bars):
    """Check whether a series has usable volume. Never fills or invents volume."""
    n = len(bars)
    missing = zero = negative = 0
    usable = 0
    for b in bars:
        v = b.get("v")
        if v is None:
            missing += 1
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            missing += 1
            continue
        if not math.isfinite(fv):
            missing += 1
        elif fv < 0:
            negative += 1
        elif fv == 0:
            zero += 1
        else:
            usable += 1
    ok = n > 0 and missing == 0 and negative == 0 and zero == 0 and usable == n and usable >= 2
    if n == 0:
        note = "no bars"
    elif missing:
        note = f"volume missing on {missing} of {n} bars; series skipped, never filled with a guess"
    elif negative:
        note = f"volume negative on {negative} of {n} bars; series skipped"
    elif zero:
        note = f"volume zero on {zero} of {n} bars; series skipped, volume is never filled with a guess"
    else:
        note = "volume present on every bar"
    return {"bars": n, "usable": bool(ok), "missing": missing, "zero": zero, "negative": negative,
            "positive": usable, "note": note}


def print_volume_check():
    """Print the volume data check for every series file the research harness can read."""
    import glob
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    import bt_engine
    print(f"{'series':<34}{'bars':>7}{'usable':>8}{'missing':>8}{'zero':>7}{'neg':>5}  note")
    for path in sorted(glob.glob(os.path.join(DATA_DIR, "*.csv"))):
        name = "data/backtest/" + os.path.basename(path)
        pair, _, mins = os.path.basename(path)[:-4].partition("_")
        try:
            bars = load_csv(pair, mins) if mins.isdigit() else []
        except Exception as exc:  # noqa: BLE001
            print(f"{name:<34}{'?':>7}{'no':>8}{'':>8}{'':>7}{'':>5}  unreadable: {exc}")
            continue
        c = volume_check(bars)
        print(f"{name:<34}{c['bars']:>7}{('yes' if c['usable'] else 'no'):>8}{c['missing']:>8}{c['zero']:>7}{c['negative']:>5}  {c['note']}")
    for path in sorted(glob.glob(os.path.join(ROOT, "docs", "data", "backtest", "*.json"))):
        base = os.path.basename(path)
        if base == "index.json":
            continue
        name = "docs/data/backtest/" + base
        try:
            bars = bt_engine.decode_file(path)["bars"]
        except Exception as exc:  # noqa: BLE001
            print(f"{name:<34}{'?':>7}{'no':>8}{'':>8}{'':>7}{'':>5}  unreadable: {exc}")
            continue
        c = volume_check(bars)
        print(f"{name:<34}{c['bars']:>7}{('yes' if c['usable'] else 'no'):>8}{c['missing']:>8}{c['zero']:>7}{c['negative']:>5}  {c['note']}")
    return 0


def main(argv):
    if "--volume-check" in argv:
        return print_volume_check()
    mode = argv[1] if len(argv) > 1 else "both"
    data = build_data()
    prepare_regime(data)
    out = {"split": {"dev": [START, HOLDOUT_START], "holdout": [HOLDOUT_START, END]}, "fee": FEE, "slippage": SLIP, "risk": RISK}
    if mode in ("dev", "both"):
        res, bh = run_window(data, "DEV (selection part)", START, HOLDOUT_START - 1)
        out["dev"] = {"buy_and_hold": bh, "results": [{k: v for k, v in r.items() if k not in ("trade_list", "curve")} for r in res]}
    if mode in ("holdout", "both"):
        res, bh = run_window(data, "HOLDOUT (final test, untouched during selection)", HOLDOUT_START, END)
        out["holdout"] = {"buy_and_hold": bh, "results": [{k: v for k, v in r.items() if k not in ("trade_list", "curve")} for r in res]}
    if "--json" in argv:
        path = argv[argv.index("--json") + 1]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1)
        print(f"saved {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
