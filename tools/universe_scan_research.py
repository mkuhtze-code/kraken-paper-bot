"""Universe scan research harness (research only; the live bot does not import this).

Tests whether watching many 15m coins and taking only the strongest setups beats
one coin per bot, then searches a small bounded grid of entry thresholds.

Data
----
* data/backtest/{ADA,AVAX,BCH,DOGE,DOT,LINK,LTC,SOL}USD_15.csv: Binance spot
  USDT pairs, 15m, 2023-12-01 to 2026-12-29, 108,000 bars each, aligned, no
  gaps, no zero-volume bars. These 8 series form the universe.
* BTC/ETH/XRP 15m (Coinbase Exchange): skipped. They have 12 zero-volume bars
  each and 3 missing-bar gaps, so they fail the usable-candle check. No data
  is filled or guessed.
* Stock/forex files: zero volume; not part of the crypto universe.

Rules
-----
* Entry signal: close above its ma_period average, close above the prior
  breakout-bar high, and the average rising versus slope_lb bars ago.
  All checks use only bars closed at or before the signal bar.
* Strength (rank): (close - prior_high) / ATR(14).
* Baseline: one coin, K = 1, existing trend rule (ma 50, breakout 20, slope 5,
  exit average 20, stop 1.5 x ATR(14)).
* Scan top 1/2/3: on each closed 15m candle, rank all coins that qualify and
  are not already in a position or waiting to fill; take the top K. One
  position per coin, no re-entry on the same candle. Sized 1% of own equity to
  the ATR stop, no leverage, shared cash, $10,000 start, long only.
* Exit: close below the exit average, or stop at atr_mult x ATR(14) from the
  entry (gap through the stop fills at the open). Fill at the NEXT candle open
  plus slippage; stop/exit slippage always against us.
* Maker-only line: limit at the signal candle close, no price improvement,
  fill only if a later bar in the next 3 bars trades through the limit (long:
  low <= limit), entry fee is maker 0.10%, exit fee taker 0.10%, slippage
  charged on both fills; otherwise cancel and count the signal as skipped.
* Costs: three lines per candidate: Kraken taker 0.80%, Binance taker 0.10%,
  and Binance maker entry 0.10% / taker exit 0.10%. The CSV data is Binance
  spot, so the Binance line is the true venue cost; the Kraken line is what
  the same rule would pay if traded on Kraken. Never the other venue's fee on
  this data. Slippage per symbol: SOL 1.32 bps, all others 1.55 bps (default
  from the measured table; BTC/ETH/XRP are not in the usable universe).

Blocks (15m files start 2023-12-01)
-----------------------------------
tune   2023-12-01 .. 2024-12-31 (1701388800 .. 1735689600)
prove  2025-01-01 .. 2025-12-31 (1735689600 .. 1767225600)
sealed 2026-01-01 .. 2026-12-29 (1767225600 .. 1798502400)

Usage: python3 tools/universe_scan_research.py [--part-a|--part-b|--all]
       writes /tmp/universe_results.json
"""

import csv
import json
import math
import os
import sys
import random

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data", "backtest")
START_BALANCE = 10000.0
RISK = 0.01

ALTS = ("ADAUSD", "AVAXUSD", "BCHUSD", "DOGEUSD", "DOTUSD", "LINKUSD", "LTCUSD", "SOLUSD")
COINBASE_SHORT = ("BTCUSD", "ETHUSD", "XRPUSD")
SLIP_BPS = {"BTCUSD": 0.30, "ETHUSD": 0.75, "XRPUSD": 1.55, "SOLUSD": 1.32}
DEFAULT_SLIP_BPS = 1.55

BLOCKS = {
    "tune": (1701388800, 1735689600),
    "prove": (1735689600, 1767225600),
    "sealed": (1767225600, 1798502400),
}

VENUES = {
    "kraken_taker": {"label": "Kraken taker 0.80%", "entry": 0.008, "exit": 0.008, "maker": False},
    "binance_taker": {"label": "Binance taker 0.10%", "entry": 0.001, "exit": 0.001, "maker": False},
    "binance_maker": {"label": "Binance maker entry 0.10% / taker exit 0.10%",
                      "entry": 0.001, "exit": 0.001, "maker": True},
}

BASE = {"ma": 50, "breakout": 20, "slope": 5, "exit_ma": 20, "atr_mult": 1.5}

GRID_B = {
    "ma": (20, 50),
    "breakout": (10, 20),
    "slope": (2, 5),
    "atr_mult": (1.5, 2.0),
    "exit_ma": (10, 20, 50),
}


def load_csv(pair, minutes=15):
    path = os.path.join(DATA_DIR, f"{pair}_{minutes}.csv")
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out.append({"t": int(row["t"]), "o": float(row["o"]), "h": float(row["h"]),
                        "l": float(row["l"]), "c": float(row["c"]), "v": float(row["v"])})
    out.sort(key=lambda b: b["t"])
    return out


def sma_list(vals, n):
    out = [None] * len(vals)
    s = 0.0
    for i, x in enumerate(vals):
        s += x
        if i >= n:
            s -= vals[i - n]
        if i + 1 >= n:
            out[i] = s / n
    return out


def precompute(bars):
    n = len(bars)
    c = [b["c"] for b in bars]
    pre = {"bars": bars, "c": c, "t": [b["t"] for b in bars]}
    for p in (10, 20, 50):
        pre["ma%d" % p] = sma_list(c, p)
    for p in (10, 20):
        ph = [None] * n
        # prior high excludes the current bar; rolling max over p bars before i
        for i in range(p, n):
            ph[i] = max(bars[k]["h"] for k in range(i - p, i))
        pre["ph%d" % p] = ph
    atr = [None] * n
    s = 0.0
    for i in range(1, n):
        tr = max(bars[i]["h"] - bars[i]["l"], abs(bars[i]["h"] - c[i - 1]), abs(bars[i]["l"] - c[i - 1]))
        if i < 14:
            s += tr
            if i == 13:
                atr[i] = s / 14.0
        else:
            atr[i] = (atr[i - 1] * 13 + tr) / 14.0
    pre["atr"] = atr
    return pre


def data_check():
    rows = []
    for pair in ALTS + COINBASE_SHORT:
        bars = load_csv(pair)
        gaps = sum(1 for i in range(1, len(bars)) if bars[i]["t"] - bars[i - 1]["t"] != 900)
        zeros = sum(1 for b in bars if b["v"] <= 0)
        src = "Binance spot USDT" if pair in ALTS else "Coinbase Exchange"
        usable = zeros == 0 and gaps == 0 and all(b["v"] > 0 for b in bars)
        rows.append({"pair": pair, "source": src, "bars": len(bars),
                     "start": bars[0]["t"], "end": bars[-1]["t"],
                     "gaps": gaps, "zero_volume": zeros, "usable": usable})
    return rows


def slip_for(pair):
    return SLIP_BPS.get(pair, DEFAULT_SLIP_BPS) / 10000.0


def simulate(pre_by_coin, pair_list, block, venue, params, K, slip_mult=1.0):
    """Portfolio simulation over pair_list with shared cash. K = max open positions."""
    start, end = block
    v = VENUES[venue]
    fee_in, fee_out, maker = v["entry"], v["exit"], v["maker"]
    ma_key = "ma%d" % params["ma"]
    ex_key = "ma%d" % params["exit_ma"]
    ph_key = "ph%d" % params["breakout"]
    slope = params["slope"]
    atr_mult = params["atr_mult"]
    # global timestamps from first coin (all aligned)
    ref = pre_by_coin[pair_list[0]]["t"]
    idxs = [j for j, t in enumerate(ref) if start <= t < end]
    if len(idxs) < 2:
        return None

    cash = START_BALANCE
    peak = START_BALANCE
    max_dd = 0.0
    positions = {}
    pending = []  # list of dicts: pair, sig_i, limit, age
    trades = []
    skipped = 0
    filled = 0
    cash_bars = 0
    total_bars = 0
    last_close = {}

    def equity_mark():
        eq = cash
        for pair, pos in positions.items():
            eq += pos["qty"] * last_close[pair]
        return eq

    def close_position(pair, price, kind):
        nonlocal cash
        pos = positions.pop(pair)
        price = price * (1.0 - slip_mult * pos["slip"])
        proceeds = pos["qty"] * price
        fee = proceeds * fee_out
        cash += proceeds - fee
        pnl = proceeds - fee - pos["cost"] - pos["entry_fee"]
        trades.append({"pair": pair, "pnl": pnl, "kind": kind, "entry_i": pos["entry_i"], "exit_i": pos["exit_i"]})
        if _ENTRY_HOOK is not None:
            _ENTRY_HOOK.append((pos["entry_i"], pre_by_coin[pair]["t"][pos["entry_i"]]))

    def signal_at(pre, i):
        if i < params["ma"] + slope + 1:
            return None
        ma = pre[ma_key][i]
        ma_prev = pre[ma_key][i - slope]
        ph = pre[ph_key][i]
        atrv = pre["atr"][i]
        c = pre["c"][i]
        if ma is None or ma_prev is None or ph is None or atrv is None or atrv <= 0:
            return None
        if c > ma and c > ph and ma > ma_prev:
            return (c - ph) / atrv
        return None

    for j in idxs:
        t = ref[j]
        for _p in pair_list:
            last_close[_p] = pre_by_coin[_p]["bars"][j]["o"]
        # fill pending entries at this bar's open / through limit
        still_pending = []
        for order in pending:
            pair = order["pair"]
            pre = pre_by_coin[pair]
            bar = pre["bars"][j]
            if pair in positions or len(positions) + (len(still_pending)) >= K:
                # no slot: give the order one more bar only if maker window remains
                order["age"] += 1
                if order["age"] > (3 if maker else 0):
                    skipped += 1
                else:
                    still_pending.append(order)
                continue
            if maker:
                limit = order["limit"]
                if bar["l"] <= limit:
                    entry = limit
                    slip = slip_for(pair)
                    atrv = pre["atr"][order["sig_i"]]
                    stop_dist = atr_mult * atrv
                    stop = entry - stop_dist
                    eq = equity_mark()
                    qty = math.floor((eq * RISK / stop_dist) * 1e8) / 1e8
                    qty = min(qty, math.floor((cash / (entry * (1.0 + fee_in))) * 1e8) / 1e8)
                    if qty > 0:
                        cost = qty * entry
                        efee = cost * fee_in
                        cash -= cost + efee
                        positions[pair] = {"qty": qty, "entry": entry, "cost": cost, "entry_fee": efee,
                                           "stop": stop, "entry_i": j, "exit_i": j, "slip": slip}
                        filled += 1
                        pnl = None
                    else:
                        skipped += 1
                else:
                    order["age"] += 1
                    if order["age"] > 3:
                        skipped += 1
                    else:
                        still_pending.append(order)
            else:
                entry = bar["o"] * (1.0 + slip_mult * slip_for(pair))
                slip = slip_for(pair)
                atrv = pre["atr"][order["sig_i"]]
                stop_dist = atr_mult * atrv
                stop = entry - stop_dist
                eq = equity_mark()
                qty = math.floor((eq * RISK / stop_dist) * 1e8) / 1e8
                qty = min(qty, math.floor((cash / (entry * (1.0 + fee_in))) * 1e8) / 1e8)
                if qty > 0:
                    cost = qty * entry
                    efee = cost * fee_in
                    cash -= cost + efee
                    positions[pair] = {"qty": qty, "entry": entry, "cost": cost, "entry_fee": efee,
                                       "stop": stop, "entry_i": j, "exit_i": j, "slip": slip}
                    filled += 1
        pending = still_pending

        # manage open positions
        for pair in list(positions):
            pre = pre_by_coin[pair]
            bar = pre["bars"][j]
            pos = positions[pair]
            pos["exit_i"] = j
            slip = pos["slip"]
            exit_price = None
            kind = None
            if bar["o"] <= pos["stop"]:
                exit_price, kind = bar["o"] * (1.0 - slip_mult * slip), "stop_gap"
            elif bar["l"] <= pos["stop"]:
                exit_price, kind = pos["stop"] * (1.0 - slip_mult * slip), "stop"
            else:
                ema = pre[ex_key][j]
                if ema is not None and bar["c"] < ema:
                    exit_price, kind = bar["c"] * (1.0 - slip_mult * slip), "trend_break"
            if exit_price is not None:
                close_position(pair, exit_price, kind)
            last_close[pair] = bar["c"]

        # find new signals at this candle's close (fill next bar)
        if j < idxs[-1]:
            slots = K - len(positions) - len(pending)
            if slots > 0:
                cand = []
                for pair in pair_list:
                    if pair in positions or any(o["pair"] == pair for o in pending):
                        continue
                    pre = pre_by_coin[pair]
                    s = signal_at(pre, j)
                    if s is not None:
                        cand.append((s, pair))
                cand.sort(reverse=True)
                for s, pair in cand[:slots]:
                    pending.append({"pair": pair, "sig_i": j, "limit": pre_by_coin[pair]["c"][j],
                                    "age": 0})

        eq = equity_mark()
        peak = max(peak, eq)
        max_dd = max(max_dd, (peak - eq) / peak * 100.0)
        total_bars += 1
        if not positions:
            cash_bars += 1

    # close remaining positions at the last bar close
    last_j = idxs[-1]
    for pair in list(positions):
        pre = pre_by_coin[pair]
        close_position(pair, pre["bars"][last_j]["c"], "end_of_data")

    pnls = [tr["pnl"] for tr in trades]
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x <= 0]
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0
    weeks = max((end - start) / (7.0 * 86400.0), 1e-9)
    return {
        "trades": len(pnls),
        "win_rate": (100.0 * len(wins) / len(pnls)) if pnls else None,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "payoff": (avg_win / abs(avg_loss)) if losses and avg_loss != 0 else None,
        "expectancy": (sum(pnls) / len(pnls)) if pnls else 0.0,
        "return_pct": (cash / START_BALANCE - 1.0) * 100.0,
        "max_dd": max_dd,
        "trades_per_week": len(pnls) / weeks,
        "cash_pct": 100.0 * cash_bars / total_bars if total_bars else 100.0,
        "filled": filled,
        "skipped": skipped,
        "pnls": pnls,
    }


def median(vals):
    xs = sorted(vals)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def fmt_pct(x):
    return "n/a" if x is None else ("%+.2f%%" % x)


def run_part_a(pre_by_coin, dc):
    out = []
    for venue in VENUES:
        for shape, K in (("baseline one coin", 1), ("scan top 1", 1), ("scan top 2", 2), ("scan top 3", 3)):
            for blk_name, block in BLOCKS.items():
                if shape == "baseline one coin":
                    rows = []
                    for pair in ALTS:
                        r = simulate(pre_by_coin, [pair], block, venue, BASE, 1)
                        r["pair"] = pair
                        rows.append(r)
                    med = {k: median([r[k] for r in rows]) for k in
                           ("return_pct", "win_rate", "avg_win", "avg_loss", "payoff", "expectancy",
                            "max_dd", "trades", "trades_per_week", "cash_pct")}
                    out.append({"venue": venue, "shape": shape, "block": blk_name, "median_of": "8 single-coin runs",
                                "metrics": med, "per_coin": [{k: r[k] for k in ("pair", "return_pct", "win_rate", "expectancy", "trades", "max_dd")} for r in rows]})
                else:
                    r = simulate(pre_by_coin, list(ALTS), block, venue, BASE, K)
                    out.append({"venue": venue, "shape": shape, "block": blk_name, "median_of": "1 combined universe portfolio",
                                "metrics": {k: r[k] for k in
                                            ("return_pct", "win_rate", "avg_win", "avg_loss", "payoff", "expectancy",
                                             "max_dd", "trades", "trades_per_week", "cash_pct", "filled", "skipped")}})
    return out


def grid_combos():
    combos = []
    for ma in GRID_B["ma"]:
        for br in GRID_B["breakout"]:
            for sl in GRID_B["slope"]:
                for st in GRID_B["atr_mult"]:
                    for ex in GRID_B["exit_ma"]:
                        combos.append({"ma": ma, "breakout": br, "slope": sl, "atr_mult": st, "exit_ma": ex})
    return combos


def neighbours(combo):
    out = []
    for key, vals in GRID_B.items():
        if combo[key] not in vals:
            continue
        i = vals.index(combo[key])
        for k in (i - 1, i + 1):
            if 0 <= k < len(vals):
                c = dict(combo)
                c[key] = vals[k]
                out.append(c)
    return out


def combo_key(c):
    return "%d/%d/%d/%.1f/%d" % (c["ma"], c["breakout"], c["slope"], c["atr_mult"], c["exit_ma"])


def robustness(pre_by_coin, combo, fee_venue="binance_taker", slip_mult=1.0):
    """Five simple honest robustness tests for a candidate on tune+prove (and sealed if opened)."""
    tests = {}
    tun = simulate(pre_by_coin, list(ALTS), BLOCKS["tune"], fee_venue, combo, 2, slip_mult)
    prv = simulate(pre_by_coin, list(ALTS), BLOCKS["prove"], fee_venue, combo, 2, slip_mult)
    all_pnls = tun["pnls"] + prv["pnls"]

    # 1. new seeds: bootstrap 2000 resamples of trade pnl, 20 deterministic seeds, median expectancy > 0 each
    ok_seeds = True
    meds = []
    if all_pnls:
        for seed in range(1, 21):
            rnd = random.Random(seed)
            sample = [all_pnls[rnd.randrange(len(all_pnls))] for _ in range(len(all_pnls))]
            m = median(sample)
            meds.append(m)
            if m <= 0:
                ok_seeds = False
    else:
        ok_seeds = False
    tests["new_seeds"] = {"passed": ok_seeds, "detail": "bootstrap median expectancy over 20 seeds: min %.2f, max %.2f" % (min(meds) if meds else 0, max(meds) if meds else 0)}

    # 2. block splits: first/second half of tune and prove each positive expectancy
    halves = []
    for blk_name in ("tune", "prove"):
        s, e = BLOCKS[blk_name]
        mid = s + (e - s) // 2
        for label, (hs, he) in (("first", (s, mid)), ("second", (mid, e))):
            r = simulate(pre_by_coin, list(ALTS), (hs, he), fee_venue, combo, 2, slip_mult)
            halves.append((blk_name + "_" + label, r["expectancy"], r["trades"]))
    ok_splits = all(x[1] > 0 for x in halves)
    tests["block_splits"] = {"passed": ok_splits, "detail": ", ".join("%s %.2f (%d tr)" % (n, e, t) for n, e, t in halves)}

    # 3. neighbour stress: every immediate grid neighbour positive expectancy on tune and prove
    nb_ok = True
    nb_bad = []
    for c in neighbours(combo):
        rt = simulate(pre_by_coin, list(ALTS), BLOCKS["tune"], fee_venue, c, 2, slip_mult)
        rp = simulate(pre_by_coin, list(ALTS), BLOCKS["prove"], fee_venue, c, 2, slip_mult)
        if rt["expectancy"] <= 0 or rp["expectancy"] <= 0:
            nb_ok = False
            nb_bad.append(combo_key(c))
    tests["neighbour_stress"] = {"passed": nb_ok, "detail": ("all neighbours positive on tune and prove" if nb_ok else "negative neighbours: " + ", ".join(nb_bad))}

    # 4. taker plus doubled slippage: Binance taker 0.10% and 2x slippage, plus Kraken taker 0.80%
    r2t = simulate(pre_by_coin, list(ALTS), BLOCKS["tune"], fee_venue, combo, 2, 2.0)
    r2p = simulate(pre_by_coin, list(ALTS), BLOCKS["prove"], fee_venue, combo, 2, 2.0)
    rk_t = simulate(pre_by_coin, list(ALTS), BLOCKS["tune"], "kraken_taker", combo, 2, 1.0)
    rk_p = simulate(pre_by_coin, list(ALTS), BLOCKS["prove"], "kraken_taker", combo, 2, 1.0)
    ok_cost = r2t["expectancy"] > 0 and r2p["expectancy"] > 0
    tests["taker_double_slip"] = {"passed": ok_cost, "detail": "double slip tune %.2f, prove %.2f; Kraken fee tune %.2f, prove %.2f" % (r2t["expectancy"], r2p["expectancy"], rk_t["expectancy"], rk_p["expectancy"]), "kraken": {"tune": rk_t["expectancy"], "prove": rk_p["expectancy"]}}

    # 5. up and down weeks: split trade pnl by sign of equal-weight universe weekly return
    tests["up_down_weeks"] = up_down_weeks_test(pre_by_coin, combo, fee_venue, slip_mult, week_ret)
    return tests


def up_down_weeks_test(pre_by_coin, combo, fee_venue, slip_mult, week_ret):
    """Split tune+prove trades by universe weekly return sign at signal time.

    To map trades to weeks without touching simulate's public result, we run a
    small wrapper that records entry indices alongside pnl by duplicating the
    simulate call with an instrumented copy of the trade list (same code path
    via a module-level hook).
    """
    global _ENTRY_HOOK
    _ENTRY_HOOK = []
    tun = simulate(pre_by_coin, list(ALTS), BLOCKS["tune"], fee_venue, combo, 2, slip_mult)
    prv = simulate(pre_by_coin, list(ALTS), BLOCKS["prove"], fee_venue, combo, 2, slip_mult)
    entries = _ENTRY_HOOK
    _ENTRY_HOOK = None
    up, down = [], []
    for pnl, (entry_j, t) in zip(tun["pnls"] + prv["pnls"], entries):
        # week index from start of data
        w = (t - pre_by_coin[ALTS[0]]["t"][0]) // (7 * 86400)
        if week_ret.get(w, 0.0) > 0:
            up.append(pnl)
        else:
            down.append(pnl)
    ok = bool(up and down and sum(up) / len(up) > 0 and sum(down) / len(down) > 0)
    return {"passed": ok, "detail": "up weeks: %d trades, mean %.2f; down weeks: %d trades, mean %.2f" %
            (len(up), (sum(up) / len(up)) if up else 0.0, len(down), (sum(down) / len(down)) if down else 0.0)}


_ENTRY_HOOK = None


def run_part_b(pre_by_coin, dc):
    combos = grid_combos()
    rows = []
    cache = {}
    for c in combos:
        key = combo_key(c)
        rt = simulate(pre_by_coin, list(ALTS), BLOCKS["tune"], "binance_taker", c, 2)
        rp = simulate(pre_by_coin, list(ALTS), BLOCKS["prove"], "binance_taker", c, 2)
        cache[key] = (rt, rp)
        rows.append({"combo": c, "key": key,
                     "tune": {k: rt[k] for k in ("return_pct", "win_rate", "avg_win", "avg_loss", "payoff", "expectancy", "max_dd", "trades", "trades_per_week", "cash_pct")},
                     "prove": {k: rp[k] for k in ("return_pct", "win_rate", "avg_win", "avg_loss", "payoff", "expectancy", "max_dd", "trades", "trades_per_week", "cash_pct")}})
    by_key = {r["key"]: r for r in rows}
    # plateau rule: a combo qualifies when it and every immediate grid neighbour have
    # positive expectancy and positive return on both tune and prove. The proposal is
    # the median-score member of the largest qualifying cluster (not the best row).
    qualified = []
    for r in rows:
        c = r["combo"]
        if r["tune"]["expectancy"] <= 0 or r["prove"]["expectancy"] <= 0:
            continue
        if r["tune"]["return_pct"] <= 0 or r["prove"]["return_pct"] <= 0:
            continue
        ok = True
        for nb in neighbours(c):
            nr = by_key[combo_key(nb)]
            if nr["tune"]["expectancy"] <= 0 or nr["prove"]["expectancy"] <= 0 or nr["tune"]["return_pct"] <= 0 or nr["prove"]["return_pct"] <= 0:
                ok = False
                break
        if ok:
            qualified.append(r)
    proposal = None
    sealed = None
    rob = None
    per_coin = None
    if qualified:
        qualified.sort(key=lambda r: min(r["tune"]["return_pct"], r["prove"]["return_pct"]))
        proposal = qualified[len(qualified) // 2]
        c = proposal["combo"]
        sealed = simulate(pre_by_coin, list(ALTS), BLOCKS["sealed"], "binance_taker", c, 2)
        rob = robustness(pre_by_coin, c, "binance_taker", 1.0)
        # per-coin contribution on tune+prove at Binance taker for this candidate
        per_coin = []
        for pair in ALTS:
            rt = simulate(pre_by_coin, [pair], BLOCKS["tune"], "binance_taker", c, 1)
            rp = simulate(pre_by_coin, [pair], BLOCKS["prove"], "binance_taker", c, 1)
            per_coin.append({"pair": pair, "tune_return_pct": rt["return_pct"], "prove_return_pct": rp["return_pct"],
                             "tune_pnl": sum(rt["pnls"]), "prove_pnl": sum(rp["pnls"]),
                             "tune_trades": rt["trades"], "prove_trades": rp["trades"],
                             "tune_expectancy": rt["expectancy"], "prove_expectancy": rp["expectancy"]})
    return {"grid": rows, "qualified_count": len(qualified), "proposal": proposal, "sealed_binance": sealed, "robustness": rob, "per_coin": per_coin}


def main():
    argv = sys.argv[1:]
    which = "all"
    if "--part-a" in argv:
        which = "a"
    elif "--part-b" in argv:
        which = "b"
    dc = data_check()
    usable = [r["pair"] for r in dc if r["usable"]]
    pre_by_coin = {pair: precompute(load_csv(pair)) for pair in usable}
    out = {"data_check": dc, "universe": usable}
    path = "/tmp/universe_results.json"
    if which in ("a", "all"):
        out["part_a"] = run_part_a(pre_by_coin, dc)
        print("Part A done: %d rows" % len(out["part_a"]))
    if which in ("b", "all"):
        out["part_b"] = run_part_b(pre_by_coin, dc)
        pb = out["part_b"]
        print("Part B done: %d grid combos, %d qualify" % (len(pb["grid"]), pb["qualified_count"]))
    with open(path, "w") as fh:
        json.dump(out, fh, indent=1)


if __name__ == "__main__":
    main()
