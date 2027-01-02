"""Price-action research on Binance spot candles (READ ONLY).

Tests six price-action families with exact, lookahead-free rules on cached
Binance spot USDT 15m data aggregated to 1h, 4h and 1d (plus a 15m BTC/ETH
check). Costs: Binance 0.10% per fill, measured slippage per symbol, next-bar
open fills, stops inside the bar, 1x, 1% equity risked at the stop. Shorts
are paper-only and pay the 0.03%/day borrow assumption used by the bots.

Splits: tune = first half, prove = next quarter, sealed = last quarter. Only
tune is used to pick settings. No live bot or live state is changed.
"""
import argparse
import bisect
import csv
import datetime as dt
import json
import math
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

START = 10000.0
FEE = 0.0010
RISK_PCT = 0.01
LEVERAGE = 1.0
BORROW_RATE_DAILY = 0.0003
SLIP = {"BTC": 0.30, "ETH": 0.75, "XRP": 1.55, "SOL": 1.32,
        "BNB": 1.55, "DOGE": 1.55, "ADA": 1.55}

COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA"]
FILE = {"BTC": "BTCUSDT_15m.csv", "ETH": "ETHUSDT_15m.csv", "SOL": "SOLUSDT_15m.csv",
        "XRP": "XRPUSDT_15m.csv", "BNB": "BNBUSDT_15m.csv",
        "DOGE": "DOGEUSDT_15m.csv", "ADA": "ADAUSDT_15m.csv"}
PRIMARY_TFS = ("1h", "4h", "1d")
FAST_TFS = ("15m",)
TF_MIN = {"15m": 15, "1h": 60, "4h": 240, "1d": 1440}

# Split timestamps (UTC epoch seconds) over the cached Binance 15m range
# 2021-01-01 00:00 to 2026-11-30 23:45.
SPLITS = {
    "tune": (1609459200, 1702801800),    # 2021-01-01 .. 2023-12-17 08:30
    "prove": (1702801800, 1749441600),   # 2023-12-17 08:45 .. 2025-06-09 04:00
    "sealed": (1749441600, 1796082300),  # 2025-06-09 04:15 .. 2026-11-30 23:45
}


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def load_15m(coin):
    path = os.path.join(ROOT, "data", "research_intraday", FILE[coin])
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


def aggregate(s, minutes):
    if minutes == 15:
        return s
    sec = minutes * 60
    out = {"t": [], "o": [], "h": [], "l": [], "c": [], "v": []}
    cur = None
    bo = bh = bl = bc = bv = 0.0
    for i in range(len(s["t"])):
        bucket = s["t"][i] // sec * sec
        if bucket != cur:
            if cur is not None:
                out["t"].append(cur); out["o"].append(bo); out["h"].append(bh)
                out["l"].append(bl); out["c"].append(bc); out["v"].append(bv)
            cur = bucket; bo = s["o"][i]; bh = s["h"][i]; bl = s["l"][i]; bc = s["c"][i]; bv = s["v"][i]
        else:
            bh = max(bh, s["h"][i]); bl = min(bl, s["l"][i]); bc = s["c"][i]; bv += s["v"][i]
    if cur is not None:
        out["t"].append(cur); out["o"].append(bo); out["h"].append(bh)
        out["l"].append(bl); out["c"].append(bc); out["v"].append(bv)
    return out


def load_all(coins, tfs):
    data = {}
    for coin in coins:
        base = load_15m(coin)
        for tf in tfs:
            data[(coin, tf)] = aggregate(base, TF_MIN[tf])
    return data


# ---------------------------------------------------------------------------
# Indicators and prior day/week levels
# ---------------------------------------------------------------------------
def sma_list(xs, period):
    n = len(xs)
    out = [None] * n
    run = 0.0
    for i, x in enumerate(xs):
        run += x
        if i >= period:
            run -= xs[i - period]
        if i >= period - 1:
            out[i] = run / period
    return out


def tr_list(s):
    n = len(s["t"])
    tr = [0.0] * n
    for i in range(1, n):
        pc = s["c"][i - 1]
        tr[i] = max(s["h"][i] - s["l"][i], abs(s["h"][i] - pc), abs(s["l"][i] - pc))
    return tr


def atr_list(tr, period=14):
    n = len(tr)
    out = [None] * n
    run = 0.0
    for i in range(1, n):
        run += tr[i]
        if i > period:
            run -= tr[i - period]
        if i >= period:
            out[i] = run / period
    return out


def prior_session_levels(s, kind):
    """Prior completed UTC day ('D') or Monday week ('W') high/low."""
    n = len(s["t"])
    ph = [None] * n
    pl = [None] * n
    if kind == "D":
        key = lambda t: t // 86400
    else:
        key = lambda t: (t + 3 * 86400) // (7 * 86400)
    cur_k = None
    cur_h = cur_l = None
    prev_h = prev_l = None
    for i in range(n):
        k = key(s["t"][i])
        if k != cur_k:
            if cur_k is not None:
                prev_h, prev_l = cur_h, cur_l
            cur_k = k
            cur_h = s["h"][i]
            cur_l = s["l"][i]
        else:
            cur_h = max(cur_h, s["h"][i])
            cur_l = min(cur_l, s["l"][i])
        ph[i], pl[i] = prev_h, prev_l
    return ph, pl


def build_ind(s, tf):
    tr = tr_list(s)
    atr = atr_list(tr, 14)
    ind = {
        "tr": tr, "atr": atr,
        "sma10": sma_list(s["c"], 10), "sma20": sma_list(s["c"], 20),
        "sma50": sma_list(s["c"], 50),
    }
    for n in (3, 5):
        hi_conf = [None] * len(s["t"])
        lo_conf = [None] * len(s["t"])
        for p in range(n, len(s["t"]) - n):
            hv = s["h"][p]
            lv = s["l"][p]
            if hv > max(s["h"][p - n:p]) and hv > max(s["h"][p + 1:p + n + 1]):
                hi_conf[p + n] = hv
            if lv < min(s["l"][p - n:p]) and lv < min(s["l"][p + 1:p + n + 1]):
                lo_conf[p + n] = lv
        ind[f"hi_conf_{n}"] = hi_conf
        ind[f"lo_conf_{n}"] = lo_conf
    pdh, pdl = prior_session_levels(s, "D")
    pwh, pwl = prior_session_levels(s, "W")
    ind.update({"pdh": pdh, "pdl": pdl, "pwh": pwh, "pwl": pwl})
    return ind


def swing_track(hi_conf, lo_conf):
    n = len(hi_conf)
    lh = [None] * n; ph = [None] * n; ll = [None] * n; pl = [None] * n
    cur_h = prev_h = cur_l = prev_l = None
    for i in range(n):
        if hi_conf[i] is not None:
            prev_h, cur_h = cur_h, hi_conf[i]
        if lo_conf[i] is not None:
            prev_l, cur_l = cur_l, lo_conf[i]
        lh[i], ph[i], ll[i], pl[i] = cur_h, prev_h, cur_l, prev_l
    return lh, ph, ll, pl


# ---------------------------------------------------------------------------
# Rule builders. Entry arrays hold None or a dict at the signal bar close
# (fill at the next bar open). Exit functions are called at the bar close
# (exit fills at the next bar open).
# ---------------------------------------------------------------------------
def build_structure(s, ind, cfg):
    n = len(s["t"]); N = cfg["pivot_n"]; use_filter = cfg["use_filter"]
    lh, ph, ll, pl = swing_track(ind[f"hi_conf_{N}"], ind[f"lo_conf_{N}"])
    en_l = [None] * n; en_s = [None] * n
    for i in range(n):
        a = ind["atr"][i]
        if a is None or lh[i] is None or ll[i] is None:
            continue
        up = ph[i] is not None and pl[i] is not None and lh[i] > ph[i] and ll[i] > pl[i]
        dn = ph[i] is not None and pl[i] is not None and lh[i] < ph[i] and ll[i] < pl[i]
        if s["c"][i] > lh[i] and (not use_filter or up):
            en_l[i] = {"stop": ll[i] - 0.25 * a}
        if s["c"][i] < ll[i] and (not use_filter or dn):
            en_s[i] = {"stop": lh[i] + 0.25 * a}
    def exit_l(i, pos):
        return ll[i] is not None and s["c"][i] < ll[i]
    def exit_s(i, pos):
        return lh[i] is not None and s["c"][i] > lh[i]
    return en_l, en_s, exit_l, exit_s


def build_sr_rejection(s, ind, cfg):
    n = len(s["t"]); N = cfg.get("pivot_n", 3); look = cfg["level_lookback"]
    hi = ind[f"hi_conf_{N}"]; lo = ind[f"lo_conf_{N}"]
    en_l = [None] * n; en_s = [None] * n
    active_hi = []
    active_lo = []
    for i in range(n):
        if hi[i] is not None:
            active_hi.append((i, hi[i]))
        if lo[i] is not None:
            active_lo.append((i, lo[i]))
        active_hi = [x for x in active_hi if i - x[0] <= look]
        active_lo = [x for x in active_lo if i - x[0] <= look]
        a = ind["atr"][i]
        if a is None or i < 1:
            continue
        prev_c = s["c"][i - 1]
        levels_hi = [v for _, v in active_hi] + [x for x in (ind["pdh"][i], ind["pwh"][i]) if x is not None]
        levels_lo = [v for _, v in active_lo] + [x for x in (ind["pdl"][i], ind["pwl"][i]) if x is not None]
        sup = [v for v in levels_lo if v < prev_c]
        if sup:
            level = max(sup)
            if s["l"][i] < level and s["c"][i] > level:
                en_l[i] = {"stop": s["l"][i] - 0.25 * a, "exit_level": level}
        res = [v for v in levels_hi if v > prev_c]
        if res:
            level = min(res)
            if s["h"][i] > level and s["c"][i] < level:
                en_s[i] = {"stop": s["h"][i] + 0.25 * a, "exit_level": level}
    def exit_l(i, pos):
        return pos.get("exit_level") is not None and s["c"][i] < pos["exit_level"]
    def exit_s(i, pos):
        return pos.get("exit_level") is not None and s["c"][i] > pos["exit_level"]
    return en_l, en_s, exit_l, exit_s


def build_sr_retest(s, ind, cfg):
    n = len(s["t"]); N = cfg.get("pivot_n", 3); k_bars = cfg["retest_bars"]
    hi = ind[f"hi_conf_{N}"]; lo = ind[f"lo_conf_{N}"]
    en_l = [None] * n; en_s = [None] * n
    active_hi = []
    active_lo = []
    pending_l = None
    pending_s = None
    for i in range(n):
        if hi[i] is not None:
            active_hi.append((i, hi[i]))
        if lo[i] is not None:
            active_lo.append((i, lo[i]))
        active_hi = [x for x in active_hi if i - x[0] <= 200]
        active_lo = [x for x in active_lo if i - x[0] <= 200]
        a = ind["atr"][i]
        if a is None or i < 1:
            continue
        if pending_l is not None:
            deadline, level = pending_l
            if i > deadline:
                pending_l = None
            elif s["l"][i] <= level + 0.25 * a and s["c"][i] > level and s["l"][i] >= level - 1.0 * a:
                en_l[i] = {"stop": s["l"][i] - 0.25 * a, "exit_level": level}
                pending_l = None
        if pending_s is not None:
            deadline, level = pending_s
            if i > deadline:
                pending_s = None
            elif s["h"][i] >= level - 0.25 * a and s["c"][i] < level and s["h"][i] <= level + 1.0 * a:
                en_s[i] = {"stop": s["h"][i] + 0.25 * a, "exit_level": level}
                pending_s = None
        prev_c = s["c"][i - 1]
        levels_hi = [v for _, v in active_hi] + [x for x in (ind["pdh"][i], ind["pwh"][i]) if x is not None]
        levels_lo = [v for _, v in active_lo] + [x for x in (ind["pdl"][i], ind["pwl"][i]) if x is not None]
        res = [v for v in levels_hi if v >= prev_c]
        sup = [v for v in levels_lo if v <= prev_c]
        if res:
            lvl = min(res)
            if s["c"][i] > lvl:
                pending_l = (i + k_bars, lvl)
        if sup:
            lvl = max(sup)
            if s["c"][i] < lvl:
                pending_s = (i + k_bars, lvl)
    def exit_l(i, pos):
        return pos.get("exit_level") is not None and s["c"][i] < pos["exit_level"]
    def exit_s(i, pos):
        return pos.get("exit_level") is not None and s["c"][i] > pos["exit_level"]
    return en_l, en_s, exit_l, exit_s


def build_inside_bar(s, ind, cfg):
    n = len(s["t"])
    en_l = [None] * n; en_s = [None] * n
    for i in range(2, n):
        a = ind["atr"][i]
        if a is None:
            continue
        j = i - 1
        inside = s["h"][j] <= s["h"][j - 1] and s["l"][j] >= s["l"][j - 1]
        if not inside:
            continue
        if s["c"][i] > s["h"][j]:
            en_l[i] = {"stop": s["l"][j] - 0.25 * a, "exit_band": s["h"][j]}
        if s["c"][i] < s["l"][j]:
            en_s[i] = {"stop": s["h"][j] + 0.25 * a, "exit_band": s["l"][j]}
    def exit_l(i, pos):
        b = pos.get("exit_band")
        return b is not None and s["c"][i] < b
    def exit_s(i, pos):
        b = pos.get("exit_band")
        return b is not None and s["c"][i] > b
    return en_l, en_s, exit_l, exit_s


def build_narrow_range(s, ind, cfg):
    n = len(s["t"]); strong_atr = cfg["strong_atr"]; bars = 3
    en_l = [None] * n; en_s = [None] * n
    for j in range(14 + bars + 10, n - 1):
        a = ind["atr"][j]
        if a is None:
            continue
        strong = abs(s["c"][j - bars] - s["c"][j - bars - 10]) > strong_atr * a
        if not strong:
            continue
        rng_bars = range(j - bars, j)
        r_hi = max(s["h"][k] for k in rng_bars)
        r_lo = min(s["l"][k] for k in rng_bars)
        narrow = r_hi - r_lo < 2.0 * a and all(ind["tr"][k] < 0.75 * a for k in rng_bars)
        if not narrow:
            continue
        i = j + 1
        a_i = ind["atr"][i] or a
        if s["c"][i] > r_hi:
            en_l[i] = {"stop": r_lo - 0.25 * a_i, "exit_band": r_hi}
        if s["c"][i] < r_lo:
            en_s[i] = {"stop": r_hi + 0.25 * a_i, "exit_band": r_lo}
    def exit_l(i, pos):
        b = pos.get("exit_band")
        return b is not None and s["c"][i] < b
    def exit_s(i, pos):
        b = pos.get("exit_band")
        return b is not None and s["c"][i] > b
    return en_l, en_s, exit_l, exit_s


def build_sweep(s, ind, cfg):
    n = len(s["t"]); N = cfg["pivot_n"]
    lh, ph, ll, pl = swing_track(ind[f"hi_conf_{N}"], ind[f"lo_conf_{N}"])
    en_l = [None] * n; en_s = [None] * n
    for i in range(n):
        a = ind["atr"][i]
        if a is None or lh[i] is None or ll[i] is None:
            continue
        if s["l"][i] < ll[i] and s["c"][i] > ll[i]:
            en_l[i] = {"stop": s["l"][i] - 0.25 * a, "exit_level": lh[i]}
        if s["h"][i] > lh[i] and s["c"][i] < lh[i]:
            en_s[i] = {"stop": s["h"][i] + 0.25 * a, "exit_level": ll[i]}
    def exit_l(i, pos):
        return pos.get("exit_level") is not None and s["c"][i] > pos["exit_level"]
    def exit_s(i, pos):
        return pos.get("exit_level") is not None and s["c"][i] < pos["exit_level"]
    return en_l, en_s, exit_l, exit_s


def _pattern(kind, s, i):
    o0, h0, l0, c0 = s["o"][i - 1], s["h"][i - 1], s["l"][i - 1], s["c"][i - 1]
    o, h, l, c = s["o"][i], s["h"][i], s["l"][i], s["c"][i]
    body = abs(c - o); rng = h - l
    if rng <= 0:
        return 0, 0
    if kind == "engulfing":
        bull = c0 < o0 and c > o and abs(c - o) >= abs(c0 - o0) and c >= o0 and o <= c0
        bear = c0 > o0 and c < o and abs(c - o) >= abs(c0 - o0) and c <= o0 and o >= c0
        return (1 if bull else 0), (1 if bear else 0)
    if kind == "pinbar":
        low_wick = min(o, c) - l
        up_wick = h - max(o, c)
        bull = low_wick >= 2.0 * body and low_wick >= 0.6 * rng and c >= l + (2.0 / 3.0) * rng
        bear = up_wick >= 2.0 * body and up_wick >= 0.6 * rng and c <= l + (1.0 / 3.0) * rng
        return (1 if bull else 0), (1 if bear else 0)
    if kind == "two_candle":
        bull = c0 < o0 and c > o and l < l0 and c > c0
        bear = c0 > o0 and c < o and h > h0 and c < c0
        return (1 if bull else 0), (1 if bear else 0)
    return 0, 0


def build_pattern(s, ind, cfg, kind):
    n = len(s["t"]); N = cfg.get("pivot_n", 3); trend_ma = cfg["trend_ma"]
    hi = ind[f"hi_conf_{N}"]; lo = ind[f"lo_conf_{N}"]
    active_hi = []
    active_lo = []
    en_l = [None] * n; en_s = [None] * n
    sma_t = ind["sma50"] if trend_ma == 50 else ind["sma20"]
    for i in range(1, n):
        if hi[i] is not None:
            active_hi.append((i, hi[i]))
        if lo[i] is not None:
            active_lo.append((i, lo[i]))
        active_hi = [x for x in active_hi if i - x[0] <= 200]
        active_lo = [x for x in active_lo if i - x[0] <= 200]
        a = ind["atr"][i]
        if a is None or sma_t[i] is None:
            continue
        bull_pat, bear_pat = _pattern(kind, s, i)
        if not bull_pat and not bear_pat:
            continue
        levels_lo = [v for _, v in active_lo] + [x for x in (ind["pdl"][i], ind["pwl"][i]) if x is not None]
        levels_hi = [v for _, v in active_hi] + [x for x in (ind["pdh"][i], ind["pwh"][i]) if x is not None]
        if bull_pat and s["c"][i] > sma_t[i]:
            for lvl in levels_lo:
                if lvl <= s["l"][i] <= lvl + 0.5 * a and s["c"][i] > lvl:
                    en_l[i] = {"stop": s["l"][i] - 0.25 * a}
                    break
        if bear_pat and s["c"][i] < sma_t[i]:
            for lvl in levels_hi:
                if lvl - 0.5 * a <= s["h"][i] <= lvl and s["c"][i] < lvl:
                    en_s[i] = {"stop": s["h"][i] + 0.25 * a}
                    break
    def exit_l(i, pos):
        return ind["sma20"][i] is not None and s["c"][i] < ind["sma20"][i]
    def exit_s(i, pos):
        return ind["sma20"][i] is not None and s["c"][i] > ind["sma20"][i]
    return en_l, en_s, exit_l, exit_s


def build_volume_breakout(s, ind, cfg):
    n = len(s["t"]); L = cfg["lookback"]; V = cfg["volume_lookback"]
    factor = cfg.get("volume_factor"); retest = cfg.get("retest", False)
    side_mode = cfg.get("side", "long")
    en_l = [None] * n; en_s = [None] * n
    pending_retest = None
    for i in range(max(L, V, 15), n):
        a = ind["atr"][i]
        if a is None:
            continue
        prior_hi = max(s["h"][i - L:i])
        prior_lo = min(s["l"][i - L:i])
        vol_ok = True
        if factor is not None:
            avg_v = sum(s["v"][i - V + 1:i + 1]) / V
            vol_ok = avg_v > 0 and s["v"][i] > avg_v * factor
        if retest:
            if pending_retest is not None:
                deadline, direction, level = pending_retest
                if i > deadline:
                    pending_retest = None
                elif direction == "long" and s["l"][i] <= level + 0.25 * a and s["c"][i] > level and s["l"][i] >= level - 1.0 * a:
                    en_l[i] = {"stop": s["l"][i] - 1.5 * a}
                    pending_retest = None
                elif direction == "short" and s["h"][i] >= level - 0.25 * a and s["c"][i] < level and s["h"][i] <= level + 1.0 * a:
                    en_s[i] = {"stop": s["h"][i] + 1.5 * a}
                    pending_retest = None
            if vol_ok and s["c"][i] > prior_hi and (side_mode in ("long", "both")):
                pending_retest = (i + 5, "long", prior_hi)
            if vol_ok and s["c"][i] < prior_lo and (side_mode in ("short", "both")):
                pending_retest = (i + 5, "short", prior_lo)
        else:
            if vol_ok and s["c"][i] > prior_hi and (side_mode in ("long", "both")):
                en_l[i] = {"stop": s["c"][i] - 1.5 * a}
            if vol_ok and s["c"][i] < prior_lo and (side_mode in ("short", "both")):
                en_s[i] = {"stop": s["c"][i] + 1.5 * a}
    def exit_l(i, pos):
        return ind["sma20"][i] is not None and s["c"][i] < ind["sma20"][i]
    def exit_s(i, pos):
        return ind["sma20"][i] is not None and s["c"][i] > ind["sma20"][i]
    return en_l, en_s, exit_l, exit_s


# ---------------------------------------------------------------------------
# Simulation
# ---------------------------------------------------------------------------
def simulate(s, slip, en_l, en_s, exit_l, exit_s, start_i, end_i):
    t, o, h, l, c = s["t"], s["o"], s["h"], s["l"], s["c"]
    cash = START
    peak = START
    max_dd = 0.0
    trades = []
    pos = None
    pending = None

    def close_pos(p, i, raw, kind):
        nonlocal cash
        fill = raw * (1.0 - slip) if p["side"] == "long" else raw * (1.0 + slip)
        qty = p["qty"]
        gross = qty * ((fill - p["entry_fill"]) if p["side"] == "long" else (p["entry_fill"] - fill))
        exit_fee = qty * fill * FEE
        days = max(0.0, (t[i] - p["entry_ts"]) / 86400.0)
        borrow = qty * p["entry_fill"] * BORROW_RATE_DAILY * days if p["side"] == "short" else 0.0
        cash += gross - exit_fee - borrow
        pnl = gross - p["entry_fee"] - exit_fee - borrow
        trades.append({
            "entry_ts": p["entry_ts"], "exit_ts": t[i], "side": p["side"],
            "pnl": pnl, "pnl_pct": pnl / p["equity"] * 100.0 if p["equity"] else 0.0,
            "r_multiple": pnl / (p["equity"] * RISK_PCT) if p["equity"] else 0.0,
            "exit_kind": kind, "bars": i - p["entry_i"],
        })

    for i in range(start_i, end_i):
        if pos is not None and pos.get("pending_exit"):
            close_pos(pos, i, o[i], "signal")
            pos = None
        if pos is None and pending is not None:
            side, sig = pending
            pending = None
            raw = o[i]
            entry_fill = raw * (1.0 + slip) if side == "long" else raw * (1.0 - slip)
            stop = sig["stop"]
            equity_now = cash
            risk_amt = max(0.0, equity_now * RISK_PCT)
            stop_fill = stop * (1.0 - slip) if side == "long" else stop * (1.0 + slip)
            loss_unit = abs(entry_fill - stop_fill) + entry_fill * FEE + stop_fill * FEE
            if loss_unit > 0 and risk_amt > 0:
                qty = risk_amt / loss_unit
                qty = min(qty, cash / (entry_fill * (1.0 + FEE)))
                qty = math.floor(qty * 1e8) / 1e8
                if qty > 0 and math.isfinite(qty):
                    entry_fee = qty * entry_fill * FEE
                    cash -= entry_fee
                    pos = {"side": side, "qty": qty, "entry_fill": entry_fill, "entry_fee": entry_fee,
                           "entry_ts": t[i], "entry_i": i, "stop": stop,
                           "equity": equity_now, "meta": sig, "pending_exit": False,
                           "exit_level": sig.get("exit_level")}
        if pos is not None:
            stop = pos["stop"]
            hit = None
            if pos["side"] == "long":
                if o[i] <= stop:
                    hit = ("gap", o[i])
                elif l[i] <= stop:
                    hit = ("stop", stop)
            else:
                if o[i] >= stop:
                    hit = ("gap", o[i])
                elif h[i] >= stop:
                    hit = ("stop", stop)
            if hit:
                close_pos(pos, i, hit[1], "stop_" + hit[0])
                pos = None
        if pos is not None:
            unreal = pos["qty"] * ((c[i] - pos["entry_fill"]) if pos["side"] == "long"
                                   else (pos["entry_fill"] - c[i]))
            borrow = (pos["qty"] * pos["entry_fill"] * BORROW_RATE_DAILY *
                      max(0.0, (t[i] - pos["entry_ts"]) / 86400.0)) if pos["side"] == "short" else 0.0
            eq = cash + unreal - borrow
            if eq > peak:
                peak = eq
            dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
            if dd > max_dd:
                max_dd = dd
            ex = exit_l(i, pos) if pos["side"] == "long" else exit_s(i, pos)
            if ex:
                pos["pending_exit"] = True
        else:
            if cash > peak:
                peak = cash
            dd = (peak - cash) / peak * 100.0 if peak > 0 else 0.0
            if dd > max_dd:
                max_dd = dd
            if en_l[i] is not None:
                pending = ("long", en_l[i])
            elif en_s[i] is not None:
                pending = ("short", en_s[i])
    if pos is not None:
        close_pos(pos, end_i - 1, c[end_i - 1], "end_of_data")
        pos = None
        eq = cash
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
    final_equity = cash
    return {
        "trades": trades,
        "return_pct": (final_equity / START - 1.0) * 100.0 if START else 0.0,
        "final_equity": final_equity,
        "max_drawdown_pct": max_dd,
    }


# ---------------------------------------------------------------------------
# Families and tune grids
# ---------------------------------------------------------------------------
def make_family_builders():
    return {
        "structure": {
            "label": "1. Market structure",
            "build": build_structure,
            "candidates": [
                {"cfg": {"pivot_n": 3, "use_filter": True}, "label": "3-bar pivot + HH/HL/LH/LL filter"},
                {"cfg": {"pivot_n": 5, "use_filter": True}, "label": "5-bar pivot + HH/HL/LH/LL filter"},
                {"cfg": {"pivot_n": 3, "use_filter": False}, "label": "3-bar pivot, break without structure filter"},
            ],
        },
        "sr_rejection": {
            "label": "2a. Support/resistance rejection",
            "build": build_sr_rejection,
            "candidates": [
                {"cfg": {"pivot_n": 3, "level_lookback": 100}, "label": "3-bar pivots, 100-bar level life"},
                {"cfg": {"pivot_n": 3, "level_lookback": 200}, "label": "3-bar pivots, 200-bar level life"},
            ],
        },
        "sr_retest": {
            "label": "2b. Support/resistance breakout + retest",
            "build": build_sr_retest,
            "candidates": [
                {"cfg": {"pivot_n": 3, "retest_bars": 3}, "label": "retest within 3 bars"},
                {"cfg": {"pivot_n": 3, "retest_bars": 5}, "label": "retest within 5 bars"},
            ],
        },
        "inside_bar": {
            "label": "3a. Inside bar compression",
            "build": build_inside_bar,
            "candidates": [{"cfg": {}, "label": "inside bar breakout, fixed"}],
        },
        "narrow_range": {
            "label": "3b. Narrow range after strong move",
            "build": build_narrow_range,
            "candidates": [
                {"cfg": {"strong_atr": 2.0}, "label": "strong move > 2 ATR in 10 bars"},
                {"cfg": {"strong_atr": 3.0}, "label": "strong move > 3 ATR in 10 bars"},
            ],
        },
        "sweep": {
            "label": "4. False breakout (sweep)",
            "build": build_sweep,
            "candidates": [
                {"cfg": {"pivot_n": 3}, "label": "3-bar swing sweep"},
                {"cfg": {"pivot_n": 5}, "label": "5-bar swing sweep"},
            ],
        },
        "pattern_engulfing": {
            "label": "5a. Engulfing at a level",
            "build": lambda s, ind, cfg: build_pattern(s, ind, cfg, "engulfing"),
            "candidates": [
                {"cfg": {"pivot_n": 3, "trend_ma": 20}, "label": "20-bar trend filter"},
                {"cfg": {"pivot_n": 3, "trend_ma": 50}, "label": "50-bar trend filter"},
            ],
        },
        "pattern_pinbar": {
            "label": "5b. Pin bar at a level",
            "build": lambda s, ind, cfg: build_pattern(s, ind, cfg, "pinbar"),
            "candidates": [
                {"cfg": {"pivot_n": 3, "trend_ma": 20}, "label": "20-bar trend filter"},
                {"cfg": {"pivot_n": 3, "trend_ma": 50}, "label": "50-bar trend filter"},
            ],
        },
        "pattern_two_candle": {
            "label": "5c. Two-candle reversal at a level",
            "build": lambda s, ind, cfg: build_pattern(s, ind, cfg, "two_candle"),
            "candidates": [
                {"cfg": {"pivot_n": 3, "trend_ma": 20}, "label": "20-bar trend filter"},
                {"cfg": {"pivot_n": 3, "trend_ma": 50}, "label": "50-bar trend filter"},
            ],
        },
    }


VOLUME_VARIANTS = [
    ("volume_breakout", "6a. Volume breakout (55-bar high, volume > 1.5 x 20-bar avg, long only)",
     {"lookback": 55, "volume_lookback": 20, "volume_factor": 1.5, "retest": False, "side": "long"}),
    ("breakout_no_volume", "6b. Breakout without volume (55-bar high, long)",
     {"lookback": 55, "volume_lookback": 20, "volume_factor": None, "retest": False, "side": "long"}),
    ("volume_breakout_retest", "6c. Volume breakout + retest within 5 bars (long)",
     {"lookback": 55, "volume_lookback": 20, "volume_factor": 1.5, "retest": True, "side": "long"}),
]


def summarize_runs(runs, years):
    trades = []
    total_return = 0.0
    worst_dd = 0.0
    for r in runs:
        trades.extend(r["trades"])
        total_return += r["return_pct"]
        worst_dd = max(worst_dd, r["max_drawdown_pct"])
    n = len(trades)
    wins = [x for x in trades if x["pnl"] > 0]
    losses = [x for x in trades if x["pnl"] <= 0]
    gross_w = sum(x["pnl"] for x in wins)
    gross_l = abs(sum(x["pnl"] for x in losses))
    pf = (gross_w / gross_l) if gross_l > 0 else (float("inf") if gross_w > 0 else 0.0)
    avg_win = (gross_w / len(wins)) if wins else 0.0
    avg_loss = (-gross_l / len(losses)) if losses else 0.0
    med = statistics.median(x["pnl"] for x in trades) if trades else 0.0
    med_r = statistics.median(x["r_multiple"] for x in trades) if trades else 0.0
    return {
        "trades": n, "trades_per_year": round(n / years, 2) if years > 0 else 0.0,
        "win_rate_pct": round(len(wins) / n * 100.0, 2) if n else 0.0,
        "avg_win_usd": round(avg_win, 2), "avg_loss_usd": round(avg_loss, 2),
        "avg_win_loss_ratio": round(avg_win / abs(avg_loss), 2) if avg_loss else None,
        "profit_factor": round(pf, 3) if math.isfinite(pf) else None,
        "net_return_pct": round(total_return / len(runs), 2) if runs else 0.0,
        "worst_drawdown_pct": round(worst_dd, 2),
        "median_trade_usd": round(med, 2), "median_r": round(med_r, 3),
        "trades_list": trades,
    }


def passes_gate(m):
    return (m["trades"] >= 10 and m["profit_factor"] is not None and m["profit_factor"] > 1.0
            and m["net_return_pct"] > 0 and m["median_trade_usd"] > 0)


def eval_rule_on_data(data, coin_tfs, split_name, build, cfg, side_mode="both"):
    runs = []
    for coin, tf in coin_tfs:
        s = data[(coin, tf)]
        ind = data[("__ind__", coin, tf)]
        en_l, en_s, exit_l, exit_s = build(s, ind, cfg)
        if side_mode == "long":
            en_s = [None] * len(s["t"])
        elif side_mode == "short":
            en_l = [None] * len(s["t"])
        start_ts, end_ts = SPLITS[split_name]
        si = bisect.bisect_left(s["t"], start_ts)
        ei = bisect.bisect_right(s["t"], end_ts)
        r = simulate(s, SLIP[coin] / 10000.0, en_l, en_s, exit_l, exit_s, si, ei)
        runs.append(r)
    seconds = SPLITS[split_name][1] - SPLITS[split_name][0]
    years = seconds / (365.25 * 86400.0) * len(coin_tfs)
    return summarize_runs(runs, years), runs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "price_action_research_20270102.json"))
    ap.add_argument("--include-15m", action="store_true")
    args = ap.parse_args()
    tfs = list(PRIMARY_TFS)
    data = load_all(COINS, tfs)
    data_by = {}
    for coin in COINS:
        for tf in tfs:
            data_by[(coin, tf)] = data[(coin, tf)]
            data_by[("__ind__", coin, tf)] = build_ind(data[(coin, tf)], tf)
    coin_tfs = [(c, tf) for c in COINS for tf in PRIMARY_TFS]
    families = make_family_builders()
    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "settings": {"start_balance": START, "fee_per_fill": FEE, "risk_pct": RISK_PCT,
                     "leverage": LEVERAGE, "slippage_bps": SLIP, "short_borrow_daily": BORROW_RATE_DAILY,
                     "fill": "next bar open after signal close; stops inside bar; gap through stop at open",
                     "data": "Binance spot USDT 15m cached, aggregated to 1h/4h/1d; 2021-01-01 to 2026-11-30",
                     "coins": COINS, "splits": SPLITS,
                     "gate": "trades >= 10, profit factor > 1, net return > 0, median trade > 0 on sealed unseen data"},
        "families": {},
        "volume_variants": {},
        "fast_15m": {},
    }
    for fam, spec in families.items():
        best = None
        cand_results = []
        for cand in spec["candidates"]:
            m, _ = eval_rule_on_data(data_by, coin_tfs, "tune", spec["build"], cand["cfg"], side_mode="both")
            score = (1 if passes_gate(m) else 0, m["profit_factor"] or 0.0, m["net_return_pct"],
                     m["median_trade_usd"], -m["worst_drawdown_pct"])
            cand_results.append({"label": cand["label"], "cfg": cand["cfg"],
                                 "tune": {k: v for k, v in m.items() if k != "trades_list"}})
            if best is None or score > best[0]:
                best = (score, cand, m)
        chosen = best[1]
        fam_res = {"label": spec["label"], "chosen": chosen["label"], "chosen_cfg": chosen["cfg"],
                   "candidates": cand_results, "timeframes": {}, "all": {}}
        print(f"TUNE {fam}: {chosen['label']}", flush=True)
        for tf in PRIMARY_TFS:
            tf_pairs = [(c, tf) for c in COINS]
            row = {}
            for block in ("tune", "prove", "sealed"):
                m, _ = eval_rule_on_data(data_by, tf_pairs, block, spec["build"], chosen["cfg"], side_mode="both")
                row[block] = {k: v for k, v in m.items() if k != "trades_list"}
            fam_res["timeframes"][tf] = row
            print(f"  {tf}: tune PF {row['tune']['profit_factor']} ret {row['tune']['net_return_pct']} | prove PF {row['prove']['profit_factor']} ret {row['prove']['net_return_pct']} | sealed PF {row['sealed']['profit_factor']} ret {row['sealed']['net_return_pct']} n={row['sealed']['trades']}", flush=True)
        for block in ("tune", "prove", "sealed"):
            m, _ = eval_rule_on_data(data_by, coin_tfs, block, spec["build"], chosen["cfg"], side_mode="both")
            fam_res["all"][block] = {k: v for k, v in m.items() if k != "trades_list"}
        out["families"][fam] = fam_res
    for vid, label, cfg in VOLUME_VARIANTS:
        vres = {"label": label, "cfg": cfg, "timeframes": {}, "all": {}}
        print(f"VOLUME {vid}", flush=True)
        for tf in PRIMARY_TFS:
            tf_pairs = [(c, tf) for c in COINS]
            row = {}
            for block in ("tune", "prove", "sealed"):
                side_mode = cfg.get("side", "long")
                m, _ = eval_rule_on_data(data_by, tf_pairs, block, build_volume_breakout, cfg, side_mode=side_mode)
                row[block] = {k: v for k, v in m.items() if k != "trades_list"}
            vres["timeframes"][tf] = row
            print(f"  {tf}: sealed PF {row['sealed']['profit_factor']} ret {row['sealed']['net_return_pct']} n={row['sealed']['trades']}", flush=True)
        for block in ("tune", "prove", "sealed"):
            m, _ = eval_rule_on_data(data_by, coin_tfs, block, build_volume_breakout, cfg, side_mode=cfg.get("side", "long"))
            vres["all"][block] = {k: v for k, v in m.items() if k != "trades_list"}
        out["volume_variants"][vid] = vres
    if args.include_15m:
        data15 = load_all(["BTC", "ETH"], list(FAST_TFS))
        data15_by = {}
        for coin in ("BTC", "ETH"):
            for tf in FAST_TFS:
                data15_by[(coin, tf)] = data15[(coin, tf)]
                data15_by[("__ind__", coin, tf)] = build_ind(data15[(coin, tf)], tf)
        pairs15 = [(c, "15m") for c in ("BTC", "ETH")]
        out["fast_15m"]["note"] = "15m BTC/ETH quick check, same chosen settings, tune/prove/sealed."
        for fam, spec in families.items():
            cfg = out["families"][fam]["chosen_cfg"]
            row = {}
            for block in ("tune", "prove", "sealed"):
                m, _ = eval_rule_on_data(data15_by, pairs15, block, spec["build"], cfg, side_mode="both")
                row[block] = {k: v for k, v in m.items() if k != "trades_list"}
            out["fast_15m"][fam] = {"label": spec["label"],
                                    "chosen": out["families"][fam]["chosen"], "splits": row}
            print(f"15m {fam}: sealed PF {row['sealed']['profit_factor']} ret {row['sealed']['net_return_pct']} n={row['sealed']['trades']}", flush=True)
        for vid, label, cfg in VOLUME_VARIANTS:
            row = {}
            for block in ("tune", "prove", "sealed"):
                m, _ = eval_rule_on_data(data15_by, pairs15, block, build_volume_breakout, cfg, side_mode=cfg.get("side", "long"))
                row[block] = {k: v for k, v in m.items() if k != "trades_list"}
            out["fast_15m"][vid] = {"label": label, "cfg": cfg, "splits": row}
            print(f"15m {vid}: sealed PF {row['sealed']['profit_factor']} ret {row['sealed']['net_return_pct']} n={row['sealed']['trades']}", flush=True)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print("WROTE", args.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
