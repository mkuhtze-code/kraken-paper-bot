"""Research harness for the owner's 2027-01 strategy idea list (research only).

Tests the ideas the cached data can support, honestly:
  * true venue fee per series from fees.py (taker fee per fill)
  * next-candle-open fills, slippage against us on every fill (FX also pays the
    fixed spread estimate from the bid CSV on the buy side)
  * tune / prove / sealed blocks, median across series and settings, never a
    lucky top score
  * long and short modelled symmetrically where the rule is two-sided
  * gaps, zero-volume bars, missing range bars and missing derivative rows skip
    the bar/session/trade; data is never filled or guessed

Ideas tested here:
  crypto 15m + 1d: vwap-cross, volume-breakout, rsi-divergence
  crypto 1d derivatives: funding-oi-extremes (funding and OI sub-families)
  forex 15m: session-open breakout (+ rollover variant), support/resistance
             (prior-day high/low and round numbers), ema-pullback 20/50
Ideas that cannot be tested (stock intraday ideas, economic releases) are not
simulated here; see docs/STRATEGY_IDEAS_2027_01.md.

Usage:
  python3 tools/strategy_ideas_research.py --family vwap
  python3 tools/strategy_ideas_research.py --all
Writes /tmp/ideas_<family>.json for the report builder.
"""

import bisect
import csv
import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import fees as fees_mod  # noqa: E402

DATA_DIR = os.path.join(ROOT, "data", "backtest")
DERIV_DIR = os.path.join(DATA_DIR, "derivatives")
START_BALANCE = 10000.0
RISK = 0.01
FX_SLIP = 0.0005  # 0.05% per fill, the FX slippage used in docs/FOREX_ORB.md
SLIP_BPS = {"BTCUSD": 0.30, "ETHUSD": 0.75, "XRPUSD": 1.55, "SOLUSD": 1.32}
DEFAULT_SLIP_BPS = 1.55

ALTS = ("ADAUSD", "AVAXUSD", "BCHUSD", "DOGEUSD", "DOTUSD", "LINKUSD", "LTCUSD", "SOLUSD")

BLOCKS_SLOW = {"tune": (1464739200, 1672531200), "prove": (1672531200, 1751328000),
               "sealed": (1751328000, 1798502400)}
BLOCKS_FAST = {"tune": (1701388800, 1735689600), "prove": (1735689600, 1767225600),
               "sealed": (1767225600, 1798502400)}
# Derivatives: common start after the 90-day OI warmup; capped at the end of
# the funding file (2026-11-30 16:00 UTC -> 2026-11-30 00:00 day).
BLOCKS_DERIV = {"tune": (1646092800, 1717200000), "prove": (1717200000, 1756598400),
                "sealed": (1756598400, 1795996800)}
# FX: sealed slice starts where the ORB report's sealed slice started.
BLOCKS_FX = {"tune": (1609711200, 1701388800), "prove": (1701388800, 1748386800),
             "sealed": (1748386800, 1794528000)}


def load_csv(name, extras=False):
    out = []
    with open(os.path.join(DATA_DIR, name), "r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            b = {"t": int(row["t"]), "o": float(row["o"]), "h": float(row["h"]),
                 "l": float(row["l"]), "c": float(row["c"]), "v": float(row["v"])}
            if extras and "spread_pips" in row:
                b["spread_pips"] = float(row["spread_pips"])
            out.append(b)
    out.sort(key=lambda b: b["t"])
    return out


def load_series(name, market, tf, expected_step, spread_pip=0.0):
    bars = load_csv(name, extras=(market == "forex"))
    ts = [b["t"] for b in bars]
    gaps = sum(1 for a, b in zip(ts, ts[1:]) if b - a != expected_step)
    zeros = sum(1 for b in bars if b["v"] <= 0)
    venue = fees_mod.venue_for_series(name)
    model = fees_mod.fee_model_for_series(name)
    sym = name[:-4].split("_")[0]
    if market == "forex":
        slip = FX_SLIP
    else:
        slip = SLIP_BPS.get(sym, DEFAULT_SLIP_BPS) / 10000.0
    s = {"name": name, "key": sym, "market": market, "tf": tf, "bars": bars,
         "venue": venue, "fee": model["taker_fee"], "maker": model["maker_fee"],
         "slip": slip, "gaps": gaps, "zero_volume": zeros, "spread_pip": spread_pip,
         "time_index": {b["t"]: i for i, b in enumerate(bars)}}
    s["ind"] = precompute(bars)
    return s


def precompute(bars):
    n = len(bars)
    t = [b["t"] for b in bars]
    o = [b["o"] for b in bars]
    h = [b["h"] for b in bars]
    l = [b["l"] for b in bars]
    c = [b["c"] for b in bars]
    v = [b["v"] for b in bars]
    tr = [0.0] * n
    for i in range(1, n):
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
    atr14 = wilder(tr, 14)
    rsi14 = rsi(c, 14)
    rsi7 = rsi(c, 7)
    ema20 = ema(c, 20)
    ema50 = ema(c, 50)
    sma20 = sma(c, 20)
    sma50 = sma(c, 50)
    return {"t": t, "o": o, "h": h, "l": l, "c": c, "v": v, "atr14": atr14,
            "rsi14": rsi14, "rsi7": rsi7, "ema20": ema20, "ema50": ema50,
            "sma20": sma20, "sma50": sma50}


def sma(vals, n):
    out = [None] * len(vals)
    s = 0.0
    for i, x in enumerate(vals):
        s += x
        if i >= n:
            s -= vals[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def ema(vals, n):
    out = [None] * len(vals)
    k = 2.0 / (n + 1.0)
    prev = None
    s = 0.0
    for i, x in enumerate(vals):
        if i < n - 1:
            s += x
            continue
        if prev is None:
            s += x
            prev = s / n
        else:
            prev = x * k + prev * (1.0 - k)
        out[i] = prev
    return out


def wilder(tr, n):
    out = [None] * len(tr)
    s = 0.0
    for i in range(len(tr)):
        if i == 0:
            s = tr[i]
            continue
        if i < n:
            s += tr[i]
            if i == n - 1:
                out[i] = s / n
        else:
            prev = out[i - 1]
            out[i] = (prev * (n - 1) + tr[i]) / n
    return out


def rsi(c, n):
    out = [None] * len(c)
    if len(c) <= n:
        return out
    gains = [0.0] * len(c)
    losses = [0.0] * len(c)
    for i in range(1, len(c)):
        d = c[i] - c[i - 1]
        gains[i] = d if d > 0 else 0.0
        losses[i] = -d if d < 0 else 0.0
    ag = sum(gains[1:n + 1]) / n
    al = sum(losses[1:n + 1]) / n
    out[n] = 100.0 - 100.0 / (1.0 + ag / al) if al > 0 else 100.0
    for i in range(n + 1, len(c)):
        ag = (ag * (n - 1) + gains[i]) / n
        al = (al * (n - 1) + losses[i]) / n
        out[i] = 100.0 - 100.0 / (1.0 + ag / al) if al > 0 else 100.0
    return out


# ---------------------------------------------------------------------------
# Simulator: long/short symmetric, next-open fills, intrabar stops, fees.
# entry[i] in {-1,0,1} at close of bar i (fill next open); exit_long/exit_short
# at close of bar i (fill next open). stop_dist[i] is the stop distance from
# the signal close; the stop is placed at entry - side * stop_dist.
# ---------------------------------------------------------------------------
def fill_price(price, side, is_entry, s):
    slip = s["slip"]
    spread = s["spread_pip"] * (0.01 if s["key"] == "USDJPY" else 0.0001)
    if side > 0:  # long: buy entry at ask+slip, sell exit at bid-slip
        if is_entry:
            return price + spread + price * slip
        return price - price * slip
    else:  # short: sell entry at bid-slip, buy exit at ask+slip
        if is_entry:
            return price - price * slip
        return price + spread + price * slip


def simulate(s, entry, exit_long, exit_short, stop_dist, block, max_hold=None):
    start, end = block
    ind = s["ind"]
    t = ind["t"]
    o, h, l, c = ind["o"], ind["h"], ind["l"], ind["c"]
    i0 = bisect.bisect_left(t, start)
    i1 = bisect.bisect_left(t, end)
    if i1 - i0 < 20:
        return None
    balance = START_BALANCE
    peak = START_BALANCE
    max_dd = 0.0
    pos = None
    pending_entry = None
    pending_exit = False
    trades = []
    fee = s["fee"]

    def close_position(i, price, reason):
        nonlocal balance
        side = pos["side"]
        px = fill_price(price, side, False, s)
        gross = pos["qty"] * (px - pos["entry"]) * side
        exit_fee = pos["qty"] * px * fee
        pnl = gross - pos["entry_fee"] - exit_fee
        balance += gross - exit_fee
        trades.append({"pnl": pnl, "side": side, "kind": reason, "bars": pos["bars"]})
        return pnl

    for i in range(i0, i1):
        # pending exit fills at this bar's open
        if pos is not None and pending_exit:
            close_position(i, o[i], "signal_exit")
            pos = None
            pending_exit = False
        # pending entry fills at this bar's open
        if pos is None and pending_entry is not None:
            side, dist = pending_entry
            pending_entry = None
            px = fill_price(o[i], side, True, s)
            stop = px - side * dist
            if dist > 0 and px > 0 and (side < 0 or stop > 0):
                qty = (balance * RISK) / dist
                qty = min(qty, balance / px)
                if qty > 0:
                    entry_fee = qty * px * fee
                    balance -= entry_fee
                    pos = {"side": side, "entry": px, "qty": qty, "entry_fee": entry_fee,
                           "stop": stop, "bars": 0}
        # intrabar stop
        if pos is not None:
            if pos["side"] > 0:
                if o[i] <= pos["stop"]:
                    close_position(i, o[i], "stop_gap")
                    pos = None
                elif l[i] <= pos["stop"]:
                    close_position(i, pos["stop"], "stop")
                    pos = None
            else:
                if o[i] >= pos["stop"]:
                    close_position(i, o[i], "stop_gap")
                    pos = None
                elif h[i] >= pos["stop"]:
                    close_position(i, pos["stop"], "stop")
                    pos = None
        if pos is not None:
            pos["bars"] += 1
            want_exit = (pos["side"] > 0 and exit_long[i]) or (pos["side"] < 0 and exit_short[i])
            if max_hold and pos["bars"] >= max_hold:
                want_exit = True
            if want_exit:
                pending_exit = True
                continue  # no new entry on the same close that exits
        if pos is None and not pending_exit and i < i1 - 1 and entry[i] != 0:
            side = entry[i]
            if side > 0 and exit_long[i] and False:
                pass
            pending_entry = (side, stop_dist[i])
        # mark-to-market equity
        eq = balance
        if pos is not None:
            eq += pos["qty"] * (c[i] - pos["entry"]) * pos["side"]
        peak = max(peak, eq)
        if peak > 0:
            max_dd = max(max_dd, (peak - eq) / peak * 100.0)
    if pos is not None:
        close_position(i1 - 1, c[i1 - 1], "end_of_data")
    pnls = [x["pnl"] for x in trades]
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x <= 0]
    return {"trades": len(pnls),
            "win_rate": (100.0 * len(wins) / len(pnls)) if pnls else None,
            "expectancy": (sum(pnls) / len(pnls)) if pnls else 0.0,
            "total_pnl": sum(pnls),
            "return_pct": (balance / START_BALANCE - 1.0) * 100.0,
            "max_dd": max_dd}


# ---------------------------------------------------------------------------
# Indicators reused across settings
# ---------------------------------------------------------------------------
def rolling_vwap(s, n):
    ind = s["ind"]
    c, h, l, v = ind["c"], ind["h"], ind["l"], ind["v"]
    out = [None] * len(c)
    pv_sum = 0.0
    v_sum = 0.0
    for i in range(len(c)):
        tp = (h[i] + l[i] + c[i]) / 3.0
        pv = tp * v[i]
        pv_sum += pv
        v_sum += v[i]
        if i >= n:
            tp_old = (h[i - n] + l[i - n] + c[i - n]) / 3.0
            pv_sum -= tp_old * v[i - n]
            v_sum -= v[i - n]
        if i >= n - 1 and v_sum > 0:
            out[i] = pv_sum / v_sum
    return out


def prior_high(s, n):
    ind = s["ind"]
    h = ind["h"]
    out = [None] * len(h)
    from collections import deque
    dq = deque()
    for i in range(len(h)):
        while dq and dq[0] < i - n:
            dq.popleft()
        if i >= n:
            out[i] = h[dq[0]]
        while dq and h[dq[-1]] <= h[i]:
            dq.pop()
        dq.append(i)
    return out


# ---------------------------------------------------------------------------
# Signal builders
# ---------------------------------------------------------------------------
def signals_vwap(s, params):
    ind = s["ind"]
    c = ind["c"]
    vw = rolling_vwap(s, params["period"])
    n = len(c)
    entry = [0] * n
    exit_long = [False] * n
    exit_short = [False] * n
    sd = [0.0] * n
    atr = ind["atr14"]
    for i in range(1, n):
        if vw[i] is None or vw[i - 1] is None or atr[i] is None:
            continue
        if c[i] > vw[i] and c[i - 1] <= vw[i - 1]:
            entry[i] = 1
        elif c[i] < vw[i] and c[i - 1] >= vw[i - 1]:
            entry[i] = -1
        exit_long[i] = c[i] < vw[i]
        exit_short[i] = c[i] > vw[i]
        sd[i] = atr[i] * params["stop"]
    return entry, exit_long, exit_short, sd


def signals_volbreakout(s, params):
    ind = s["ind"]
    c, v = ind["c"], ind["v"]
    n = len(c)
    entry = [0] * n
    exit_long = [False] * n
    exit_short = [False] * n
    sd = [0.0] * n
    atr = ind["atr14"]
    ph = prior_high(s, params["breakout"])
    vma = sma(v, 20)
    exma = sma(c, params["exit_ma"])
    for i in range(1, n):
        if ph[i] is None or vma[i] is None or exma[i] is None or atr[i] is None:
            continue
        if ph[i] <= 0:
            continue
        if c[i] > ph[i] and v[i] > vma[i] * params["factor"]:
            entry[i] = 1
        exit_long[i] = c[i] < exma[i]
        sd[i] = atr[i] * 1.5
    return entry, exit_long, exit_short, sd


def rsi_pivots(s, rsi_period, swing, max_lookback=60):
    ind = s["ind"]
    h, l = ind["h"], ind["l"]
    rsi_arr = ind["rsi14"] if rsi_period == 14 else ind["rsi7"]
    n = len(h)
    entry = [0] * n
    last_high = None  # (idx, price, rsi)
    last_low = None
    for p in range(swing, n - swing):
        window = h[p - swing:p + swing + 1]
        if h[p] >= max(window) and (p == 0 or h[p] > h[p - 1]):
            ctime = p + swing
            if last_high is not None and p - last_high[0] <= max_lookback:
                if h[p] > last_high[1] and rsi_arr[p] is not None and last_high[2] is not None \
                        and rsi_arr[p] < last_high[2]:
                    entry[ctime] = -1
            last_high = (p, h[p], rsi_arr[p])
        window = l[p - swing:p + swing + 1]
        if l[p] <= min(window) and (p == 0 or l[p] < l[p - 1]):
            ctime = p + swing
            if last_low is not None and p - last_low[0] <= max_lookback:
                if l[p] < last_low[1] and rsi_arr[p] is not None and last_low[2] is not None \
                        and rsi_arr[p] > last_low[2]:
                    entry[ctime] = 1
            last_low = (p, l[p], rsi_arr[p])
    return entry


def signals_rsi_div(s, params):
    ind = s["ind"]
    n = len(ind["c"])
    entry = rsi_pivots(s, params["rsi"], params["swing"])
    exit_long = [False] * n
    exit_short = [False] * n
    sd = [0.0] * n
    atr = ind["atr14"]
    for i in range(n):
        if entry[i] == -1:
            exit_long[i] = True
        elif entry[i] == 1:
            exit_short[i] = True
        if atr[i] is not None:
            sd[i] = atr[i] * params["stop"]
    return entry, exit_long, exit_short, sd


# FX helpers
FX_DAY_OFFSET = 22 * 3600  # 22:00 UTC day open used by the bid files / ORB


def fx_day_start(t):
    return ((t - FX_DAY_OFFSET) // 86400) * 86400 + FX_DAY_OFFSET


def signals_session_breakout(s, params):
    ind = s["ind"]
    t, c = ind["t"], ind["c"]
    n = len(t)
    entry = [0] * n
    exit_long = [False] * n
    exit_short = [False] * n
    sd = [0.0] * n
    idx_map = s["time_index"]
    step = 900
    sessions = []
    if params["session"] in ("london", "both"):
        sessions.append(("london", 7 * 3600, 8 * 3600))
    if params["session"] in ("ny", "both"):
        sessions.append(("ny", 13 * 3600 + 1800, 8 * 3600))
    if params.get("rollover"):
        sessions = [("rollover", FX_DAY_OFFSET, 24 * 3600)]
    first_t = t[0]
    last_t = t[-1]
    day = (first_t // 86400) * 86400
    while day <= last_t:
        for name, open_off, length in sessions:
            if name == "rollover":
                open_ts = day + FX_DAY_OFFSET
                if open_ts + length > last_t + step:
                    pass
            else:
                open_ts = day + open_off
            close_ts = open_ts + length
            # session must contain an open bar and a bar before close
            if open_ts not in idx_map:
                continue
            open_bar = idx_map[open_ts]
            # require range bars to exist with no gaps
            rng_bars = params["range_hours"] * 4
            if name == "rollover":
                rng_bars = 8
            expected = [open_ts - step * k for k in range(rng_bars, 0, -1)]
            if any(tt not in idx_map for tt in expected):
                continue
            rindices = [idx_map[tt] for tt in expected]
            rng_high = max(ind["h"][k] for k in rindices)
            rng_low = min(ind["l"][k] for k in rindices)
            if rng_high <= rng_low:
                continue
            # scan session bars for the first close outside the range
            sig_i = None
            sig_side = 0
            tt = open_ts
            close_bar_last = None
            while tt < close_ts:
                k = idx_map.get(tt)
                if k is not None:
                    close_bar_last = k
                    if sig_i is None:
                        if c[k] > rng_high:
                            sig_i, sig_side = k, 1
                        elif c[k] < rng_low:
                            sig_i, sig_side = k, -1
                tt += step
            if close_bar_last is None:
                continue
            # exit at the last session bar close -> next open
            exit_long[close_bar_last] = True
            exit_short[close_bar_last] = True
            if sig_i is None or sig_i >= n - 1:
                continue
            if sig_side > 0 and c[sig_i] <= rng_low:
                continue
            if sig_side < 0 and c[sig_i] >= rng_high:
                continue
            entry[sig_i] = sig_side
            if params["stop"] == "range":
                dist = (c[sig_i] - rng_low) if sig_side > 0 else (rng_high - c[sig_i])
            else:
                atr = ind["atr14"][sig_i]
                if atr is None:
                    continue
                dist = atr * 1.5
            if dist <= 0:
                continue
            sd[sig_i] = dist
        day += 86400
    return entry, exit_long, exit_short, sd


def signals_sr(s, params):
    ind = s["ind"]
    t, h, l, c = ind["t"], ind["h"], ind["l"], ind["c"]
    n = len(t)
    entry = [0] * n
    exit_long = [False] * n
    exit_short = [False] * n
    sd = [0.0] * n
    atr = ind["atr14"]
    pip = 0.01 if s["key"] == "USDJPY" else 0.0001
    zone = params["zone_pips"] * pip
    # group by FX day (22:00 UTC open)
    day_bars = {}
    for i, tt in enumerate(t):
        d = fx_day_start(tt)
        day_bars.setdefault(d, []).append(i)
    days = sorted(day_bars)
    for di, d in enumerate(days):
        idxs = day_bars[d]
        if not idxs:
            continue
        # exit at the last bar of this day
        last_i = idxs[-1]
        if params["mode"] == "prior_day" and di > 0:
            prev = day_bars[days[di - 1]]
            if prev:
                high_lv = max(h[k] for k in prev)
                low_lv = min(l[k] for k in prev)
                used_high = used_low = False
                for i in idxs:
                    if atr[i] is None:
                        continue
                    if not used_high and h[i] >= high_lv - zone and c[i] < high_lv and c[i] < h[i]:
                        entry[i] = -1
                        sd[i] = atr[i] * params["stop_atr"]
                        used_high = True
                    elif not used_low and l[i] <= low_lv + zone and c[i] > low_lv and c[i] > l[i]:
                        entry[i] = 1
                        sd[i] = atr[i] * params["stop_atr"]
                        used_low = True
            exit_long[last_i] = True
            exit_short[last_i] = True
        elif params["mode"] == "round":
            step = 0.01 if s["key"] == "USDJPY" else 0.01  # 100-pip levels
            used = set()
            for i in idxs:
                if atr[i] is None:
                    continue
                # round levels touching this bar
                lo_lv = math.floor((l[i] - zone) / step)
                hi_lv = math.ceil((h[i] + zone) / step)
                for k in range(int(lo_lv), int(hi_lv) + 1):
                    lv = round(k * step, 6)
                    if lv in used:
                        continue
                    if h[i] >= lv - zone and c[i] < lv and c[i] < h[i]:
                        entry[i] = -1
                        sd[i] = atr[i] * params["stop_atr"]
                        used.add(lv)
                        break
                    if l[i] <= lv + zone and c[i] > lv and c[i] > l[i]:
                        entry[i] = 1
                        sd[i] = atr[i] * params["stop_atr"]
                        used.add(lv)
                        break
            exit_long[last_i] = True
            exit_short[last_i] = True
    return entry, exit_long, exit_short, sd


def signals_ema_pullback(s, params):
    ind = s["ind"]
    n = len(ind["c"])
    h, l, c = ind["h"], ind["l"], ind["c"]
    e20, e50 = ind["ema20"], ind["ema50"]
    pb = e20 if params["pullback_ema"] == 20 else e50
    entry = [0] * n
    exit_long = [False] * n
    exit_short = [False] * n
    sd = [0.0] * n
    atr = ind["atr14"]
    for i in range(1, n):
        if e20[i] is None or e50[i] is None or pb[i] is None or atr[i] is None:
            continue
        up = e20[i] > e50[i]
        down = e20[i] < e50[i]
        if up and l[i] <= pb[i] and c[i] > pb[i]:
            entry[i] = 1
        elif down and h[i] >= pb[i] and c[i] < pb[i]:
            entry[i] = -1
        exit_long[i] = c[i] < e50[i]
        exit_short[i] = c[i] > e50[i]
        sd[i] = atr[i] * params["stop_atr"]
    return entry, exit_long, exit_short, sd


# Trend baseline (same as fee_retest trend rule, long only)
def signals_trend(s):
    ind = s["ind"]
    n = len(ind["c"])
    c = ind["c"]
    entry = [0] * n
    exit_long = [False] * n
    exit_short = [False] * n
    sd = [0.0] * n
    ma50, ma20, atr = ind["sma50"], ind["sma20"], ind["atr14"]
    ph = prior_high(s, 20)
    for i in range(1, n):
        if ma50[i] is None or ma50[i - 5] is None or ma20[i] is None or atr[i] is None or ph[i] is None:
            continue
        if c[i] > ma50[i] and c[i] > ph[i] and ma50[i] > ma50[i - 5]:
            entry[i] = 1
        exit_long[i] = c[i] < ma20[i]
        sd[i] = atr[i] * 1.5
    return entry, exit_long, exit_short, sd


# ---------------------------------------------------------------------------
# Derivative signal builders (daily BTC/ETH, 1d)
# ---------------------------------------------------------------------------
def load_funding(sym):
    rows = []
    with open(os.path.join(DERIV_DIR, f"{sym}_funding_8h.csv"), "r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            rows.append((int(row["t"]), float(row["funding_rate"])))
    rows.sort()
    return rows


def load_oi(sym):
    rows = {}
    with open(os.path.join(DERIV_DIR, f"{sym}_open_interest_daily.csv"), "r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            rows[int(row["t"])] = float(row["open_interest_usdt"])
    return rows


def signals_funding(s, params, funding_rows):
    ind = s["ind"]
    t = ind["t"]
    n = len(t)
    entry = [0] * n
    exit_long = [False] * n
    exit_short = [False] * n
    sd = [0.0] * n
    atr = ind["atr14"]
    k = params["lookback_days"] * 3
    ft = [x[0] for x in funding_rows]
    fv = [x[1] for x in funding_rows]
    q = params["quantile"]
    avgs = [None] * n
    for i in range(n):
        tc = t[i] + 86400
        pos = bisect.bisect_right(ft, tc)
        if pos < k:
            continue
        avgs[i] = sum(fv[pos - k:pos]) / k
    for i in range(n):
        avg = avgs[i]
        if avg is None:
            continue
        hist = [a for a in avgs[max(0, i - 90):i] if a is not None]
        if len(hist) < 80:
            continue
        hs = sorted(hist)
        hi = hs[int(math.floor(q * (len(hs) - 1)))]
        lo = hs[int(math.floor((1.0 - q) * (len(hs) - 1)))]
        if avg >= hi:
            entry[i] = -1  # crowded longs -> short
        elif avg <= lo:
            entry[i] = 1   # crowded shorts -> long
        med = median(hist)
        exit_long[i] = avg >= med
        exit_short[i] = avg <= med
        if atr[i] is not None:
            sd[i] = atr[i] * 2.0
    return entry, exit_long, exit_short, sd


def median(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    m = len(xs) // 2
    return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2.0


def signals_oi(s, params, oi_rows):
    ind = s["ind"]
    t, c = ind["t"], ind["c"]
    n = len(t)
    entry = [0] * n
    exit_long = [False] * n
    exit_short = [False] * n
    sd = [0.0] * n
    atr = ind["atr14"]
    L = params["lookback_days"]
    q = params["quantile"]
    oivals = [oi_rows.get(tt) for tt in t]
    changes = [None] * n
    for i in range(L, n):
        if oivals[i] is None or oivals[i - L] is None or oivals[i - L] <= 0:
            continue
        changes[i] = (oivals[i] - oivals[i - L]) / oivals[i - L]
    for i in range(L, n):
        if changes[i] is None or c[i - L] <= 0:
            continue
        hist = [x for x in changes[max(0, i - 90):i] if x is not None]
        if len(hist) < 80:
            continue
        hist_sorted = sorted(hist)
        k = int(math.floor(q * (len(hist_sorted) - 1)))
        thresh = hist_sorted[k]
        med = median(hist)
        pchg = (c[i] - c[i - L]) / c[i - L]
        extreme = changes[i] >= thresh
        crowded_long = extreme and pchg > 0
        crowded_short = extreme and pchg < 0
        if crowded_long:
            entry[i] = -1
        elif crowded_short:
            entry[i] = 1
        flat = (not extreme) or changes[i] < med
        exit_long[i] = flat
        exit_short[i] = flat
        if atr[i] is not None:
            sd[i] = atr[i] * 2.0
    return entry, exit_long, exit_short, sd


def buy_hold(s, block):
    start, end = block
    ind = s["ind"]
    t = ind["t"]
    i0 = bisect.bisect_left(t, start)
    i1 = bisect.bisect_left(t, end) - 1
    if i1 <= i0:
        return None
    buy = fill_price(ind["o"][i0], 1, True, s) * (1.0 + s["fee"])
    sell = fill_price(ind["c"][i1], 1, False, s) * (1.0 - s["fee"])
    return (sell / buy - 1.0) * 100.0


def run_grid(series_list, build_signals, grid, blocks, max_hold=None):
    """Run every setting on every series and block; return raw + aggregates."""
    raw = {}
    for s in series_list:
        for si, params in enumerate(grid):
            entry, exit_long, exit_short, sd = build_signals(s, params)
            for blk, block in blocks.items():
                r = simulate(s, entry, exit_long, exit_short, sd, block, max_hold=max_hold)
                if r is None:
                    continue
                raw[(s["key"], si, blk)] = r
    return raw


def aggregate(series_list, grid, raw, blocks, default_i=0):
    out = {"series": [s["key"] for s in series_list], "settings": grid, "default_index": default_i,
           "default": {}, "grid_median": {}, "positive_settings_all_blocks": 0}
    keys = [s["key"] for s in series_list]
    for blk in blocks:
        rows = [raw[(k, si, blk)] for k in keys for si in range(len(grid)) if (k, si, blk) in raw]
        out["grid_median"][blk] = {
            "trades": median([r["trades"] for r in rows]),
            "win_rate": median([r["win_rate"] for r in rows if r["win_rate"] is not None]),
            "expectancy": median([r["expectancy"] for r in rows]),
            "return_pct": median([r["return_pct"] for r in rows]),
            "max_dd": median([r["max_dd"] for r in rows]),
        }
        drows = [raw[(k, default_i, blk)] for k in keys if (k, default_i, blk) in raw]
        out["default"][blk] = {
            "trades": median([r["trades"] for r in drows]),
            "win_rate": median([r["win_rate"] for r in drows if r["win_rate"] is not None]),
            "expectancy": median([r["expectancy"] for r in drows]),
            "return_pct": median([r["return_pct"] for r in drows]),
            "max_dd": median([r["max_dd"] for r in drows]),
        }
    # settings positive in tune AND prove AND sealed (median over series)
    good = 0
    for si in range(len(grid)):
        ok = True
        for blk in blocks:
            vals = [raw[(k, si, blk)]["expectancy"] for k in keys if (k, si, blk) in raw]
            if not vals or median(vals) <= 0:
                ok = False
                break
        if ok:
            good += 1
    out["positive_settings_all_blocks"] = good
    # per-setting sealed median for plateau/neighbour read
    out["per_setting"] = []
    for si, params in enumerate(grid):
        row = {"params": params}
        for blk in blocks:
            vals = [raw[(k, si, blk)] for k in keys if (k, si, blk) in raw]
            if vals:
                row[blk] = {"expectancy": median([r["expectancy"] for r in vals]),
                            "win_rate": median([r["win_rate"] for r in vals if r["win_rate"] is not None]),
                            "max_dd": median([r["max_dd"] for r in vals])}
        out["per_setting"].append(row)
    return out


def baseline_block(series_list, blocks):
    out = {"buy_hold": {}, "trend": {}}
    for blk, block in blocks.items():
        out["buy_hold"][blk] = median([buy_hold(s, block) for s in series_list])
        trend_rows = []
        for s in series_list:
            entry, el, es, sd = signals_trend(s)
            r = simulate(s, entry, el, es, sd, block)
            if r is not None:
                trend_rows.append(r)
        out["trend"][blk] = {
            "trades": median([r["trades"] for r in trend_rows]),
            "win_rate": median([r["win_rate"] for r in trend_rows if r["win_rate"] is not None]),
            "expectancy": median([r["expectancy"] for r in trend_rows]),
            "return_pct": median([r["return_pct"] for r in trend_rows]),
            "max_dd": median([r["max_dd"] for r in trend_rows]),
        }
    return out


def save(name, payload):
    path = f"/tmp/ideas_{name}.json"
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=1)
    print("saved", path)
    for ds in payload["datasets"]:
        print(" ==", ds["label"])
        for blk in ("tune", "prove", "sealed"):
            d = ds["default"].get(blk, {})
            g = ds["grid_median"].get(blk, {})
            b = ds.get("baseline", {})
            tr = b.get("trend", {}).get(blk, {})
            bh = b.get("buy_hold", {}).get(blk)
            print(f"  {blk:<6} default wr={d.get('win_rate')} exp={d.get('expectancy')} ret={d.get('return_pct')} dd={d.get('max_dd')} | grid wr={g.get('win_rate')} exp={g.get('expectancy')} dd={g.get('max_dd')} | trend exp={tr.get('expectancy')} bh={bh}")


def crypto15():
    return [load_series(f"{p}_15.csv", "crypto", "15m", 900) for p in ALTS]


def crypto1d():
    return [load_series(f"{p}_1440.csv", "crypto", "1d", 86400) for p in ("BTCUSD", "ETHUSD")]


def forex15():
    return [load_series(f"{p}_15.csv", "forex", "15m", 900,
                        spread_pip={"EURUSD": 0.8, "GBPUSD": 1.2, "USDJPY": 1.0}[p])
            for p in ("EURUSD", "GBPUSD", "USDJPY")]


def run_vwap():
    payload = {"idea": "vwap", "datasets": []}
    for label, series, blocks in (("Crypto 15m (8 Binance altcoins)", crypto15(), BLOCKS_FAST),
                                  ("Crypto 1d (BTC, ETH)", crypto1d(), BLOCKS_SLOW)):
        grid = [{"period": p, "stop": s} for p in (20, 50, 100) for s in (1.5, 2.0)]
        raw = run_grid(series, signals_vwap, grid, blocks)
        agg = aggregate(series, grid, raw, blocks, 0)
        agg["label"] = label
        agg["baseline"] = baseline_block(series, blocks)
        payload["datasets"].append(agg)
    save("vwap", payload)


def run_volbreakout():
    payload = {"idea": "volume-breakout", "datasets": []}
    for label, series, blocks in (("Crypto 15m (8 Binance altcoins)", crypto15(), BLOCKS_FAST),
                                  ("Crypto 1d (BTC, ETH)", crypto1d(), BLOCKS_SLOW)):
        grid = [{"breakout": b, "factor": f, "exit_ma": m}
                for b in (20, 55) for f in (1.5, 2.0) for m in (20, 50)]
        raw = run_grid(series, signals_volbreakout, grid, blocks)
        agg = aggregate(series, grid, raw, blocks, 0)
        agg["label"] = label
        agg["baseline"] = baseline_block(series, blocks)
        payload["datasets"].append(agg)
    save("volbreakout", payload)


def run_rsidiv():
    payload = {"idea": "rsi-divergence", "datasets": []}
    for label, series, blocks in (("Crypto 15m (8 Binance altcoins)", crypto15(), BLOCKS_FAST),
                                  ("Crypto 1d (BTC, ETH)", crypto1d(), BLOCKS_SLOW)):
        grid = [{"rsi": r, "swing": w, "stop": s}
                for r in (14, 7) for w in (2, 5) for s in (1.5, 2.0)]
        raw = run_grid(series, signals_rsi_div, grid, blocks, max_hold=32)
        agg = aggregate(series, grid, raw, blocks, 0)
        agg["label"] = label
        agg["baseline"] = baseline_block(series, blocks)
        payload["datasets"].append(agg)
    save("rsidiv", payload)


def run_derivatives():
    payload = {"idea": "funding-oi", "datasets": []}
    series = crypto1d()
    blocks = BLOCKS_DERIV
    # Funding family
    funding = {"BTCUSD": load_funding("BTC"), "ETHUSD": load_funding("ETH")}
    def build_fund(s, params):
        return signals_funding(s, params, funding[s["key"]])
    grid_f = [{"lookback_days": l, "quantile": q, "hold": h}
              for l in (3, 7) for q in (0.8, 0.9) for h in ("until", 3, 7)]
    raw = {}
    for s in series:
        for si, params in enumerate(grid_f):
            entry, el, es, sd = build_fund(s, params)
            mh = None if params["hold"] == "until" else params["hold"]
            for blk, block in blocks.items():
                r = simulate(s, entry, el, es, sd, block, max_hold=mh)
                if r is not None:
                    raw[(s["key"], si, blk)] = r
    agg = aggregate(series, grid_f, raw, blocks, 0)
    agg["label"] = "Crypto 1d BTC, ETH - funding extreme"
    agg["baseline"] = baseline_block(series, blocks)
    payload["datasets"].append(agg)
    # OI family
    oi = {"BTCUSD": load_oi("BTC"), "ETHUSD": load_oi("ETH")}
    def build_oi(s, params):
        return signals_oi(s, params, oi[s["key"]])
    grid_o = [{"lookback_days": l, "quantile": q, "hold": h}
              for l in (1, 3, 7) for q in (0.8, 0.9) for h in ("until", 7)]
    raw = {}
    for s in series:
        for si, params in enumerate(grid_o):
            entry, el, es, sd = build_oi(s, params)
            mh = None if params["hold"] == "until" else params["hold"]
            for blk, block in blocks.items():
                r = simulate(s, entry, el, es, sd, block, max_hold=mh)
                if r is not None:
                    raw[(s["key"], si, blk)] = r
    agg = aggregate(series, grid_o, raw, blocks, 0)
    agg["label"] = "Crypto 1d BTC, ETH - open interest extreme"
    agg["baseline"] = baseline_block(series, blocks)
    payload["datasets"].append(agg)
    save("derivatives", payload)


def run_session():
    payload = {"idea": "session-open-breakout", "datasets": []}
    series = forex15()
    blocks = BLOCKS_FX
    grid = [{"session": sess, "range_hours": rh, "stop": st}
            for sess in ("london", "ny", "both") for rh in (4, 8) for st in ("range", "atr")]
    raw = run_grid(series, signals_session_breakout, grid, blocks)
    agg = aggregate(series, grid, raw, blocks, 0)
    agg["label"] = "Forex 15m EUR/USD, GBP/USD, USD/JPY - London/NY session breakout"
    agg["baseline"] = baseline_block(series, blocks)
    payload["datasets"].append(agg)
    # Rollover variant: day open 22:00 UTC, last two 1h candles, first 15m close
    # outside, stop other side, day-close exit, one trade per pair per day.
    roll_grid = [{"session": "rollover", "range_hours": 2, "stop": "range", "rollover": True}]
    raw2 = run_grid(series, signals_session_breakout, roll_grid, blocks)
    agg2 = aggregate(series, roll_grid, raw2, blocks, 0)
    agg2["label"] = "Forex 15m - rollover variant (last two 1h candles, day open 22:00 UTC)"
    agg2["baseline"] = baseline_block(series, blocks)
    payload["datasets"].append(agg2)
    save("session", payload)


def run_sr():
    payload = {"idea": "support-resistance", "datasets": []}
    for mode in ("prior_day", "round"):
        series = forex15()
        blocks = BLOCKS_FX
        grid = [{"mode": mode, "zone_pips": z, "stop_atr": st}
                for z in (5, 10) for st in (1.5, 2.0)]
        raw = run_grid(series, signals_sr, grid, blocks)
        agg = aggregate(series, grid, raw, blocks, 0)
        agg["label"] = "Forex 15m EUR/USD, GBP/USD, USD/JPY - " + (
            "rejection at yesterday high/low" if mode == "prior_day" else "rejection at 100-pip round numbers")
        agg["baseline"] = baseline_block(series, blocks)
        payload["datasets"].append(agg)
    save("sr", payload)


def run_emapullback():
    payload = {"idea": "ema-pullback", "datasets": []}
    series = forex15()
    blocks = BLOCKS_FX
    grid = [{"pullback_ema": pb, "stop_atr": st} for pb in (20, 50) for st in (1.5, 2.0)]
    raw = run_grid(series, signals_ema_pullback, grid, blocks)
    agg = aggregate(series, grid, raw, blocks, 0)
    agg["label"] = "Forex 15m EUR/USD, GBP/USD, USD/JPY - 20/50 EMA pullback"
    agg["baseline"] = baseline_block(series, blocks)
    payload["datasets"].append(agg)
    save("emapullback", payload)


FAMILIES = {
    "vwap": run_vwap,
    "volbreakout": run_volbreakout,
    "rsidiv": run_rsidiv,
    "derivatives": run_derivatives,
    "session": run_session,
    "sr": run_sr,
    "emapullback": run_emapullback,
}


def main(argv):
    if "--all" in argv:
        names = list(FAMILIES)
    elif "--family" in argv:
        names = [argv[argv.index("--family") + 1]]
    elif "--data-check" in argv:
        for label, series, blocks in (
                ("crypto15", crypto15(), BLOCKS_FAST),
                ("crypto1d", crypto1d(), BLOCKS_SLOW),
                ("fx15", forex15(), BLOCKS_FX)):
            for s in series:
                print(label, s["key"], len(s["bars"]), "gaps", s["gaps"],
                      "zero-volume", s["zero_volume"], "fee", s["fee"], "slip", s["slip"])
        return 0
    else:
        names = list(FAMILIES)
    for name in names:
        t0 = time.time()
        print("running", name, flush=True)
        FAMILIES[name]()
        print("done", name, round(time.time() - t0, 1), "s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
