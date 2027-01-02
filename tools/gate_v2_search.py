"""Gate V2 server-side parameter grid for the two strongest families.

Families: volume breakout and pin bar at a level.
Timeframes: 1d and 4h. Coins: BTC, ETH, SOL, XRP, BNB, DOGE, ADA.
Data: cached Binance spot USDT 15m in data/research_intraday, aggregated.
Costs/execution: identical to tools/price_action_research.py (Binance 0.10%
per fill, measured slippage, next-open fills, stops inside bar, 1% risk, 1x).

Selection is tune only. Top 25 tune settings that meet the Gate V2 shape on
tune are checked on prove. Top 5 that also meet the Gate V2 shape on prove are
then run once on the sealed unseen block. Never choose on unseen data.
"""
import argparse
import bisect
import datetime as dt
import itertools
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import gate_v2  # noqa: E402
import price_action_research as par  # noqa: E402
from tools.gate_v2_rejudge import summarize  # noqa: E402

TOP_TUNE = 25
TOP_PROVE = 5

VOL_GRID = {
    "breakout": [10, 20, 35, 55, 80, 100],
    "exit_ma": [10, 20, 50],
    "volume": [("off", None), ("on", 1.2), ("on", 1.5), ("on", 2.0)],
    "atr_stop": [1.0, 1.5, 2.0, 3.0],
    "trend_ma": [None, 20, 50, 100, 200],
}
PIN_GRID = {
    "pivot_n": [3, 5],
    "wick_ratio": [1.5, 2.0, 2.5, 3.0],
    "exit_ma": [10, 20, 50],
    "stop_atr": [0.0, 0.25, 0.5, 1.0, 1.5],
    "trend_ma": [20, 50, 100, 200],
}


def make_series():
    base = {coin: par.load_15m(coin) for coin in par.COINS}
    data = {}
    for coin in par.COINS:
        for tf in ("1d", "4h"):
            s = par.aggregate(base[coin], par.TF_MIN[tf])
            ind = par.build_ind(s, tf)
            smas = {}
            for period in (10, 20, 50, 100, 200):
                smas[period] = ind.get(f"sma{period}") if period in (10, 20, 50) else par.sma_list(s["c"], period)
            data[(coin, tf)] = (s, ind, smas)
    return data


def rolling_max(xs, L):
    n = len(xs)
    out = [None] * n
    for i in range(L, n):
        out[i] = max(xs[i - L:i])
    return out


def make_pin_level_ok(s, ind):
    """Per pivot_n and side: does a qualifying level exist at this bar?

    Same rule as build_pattern: active confirmed swing levels no older than
    200 bars plus prior UTC day and prior Monday-Sunday week levels; long low
    within 0.5 ATR above a lower level and close back above it; short mirror.
    """
    n = len(s["t"])
    out = {}
    for N in (3, 5):
        hi = ind[f"hi_conf_{N}"]
        lo = ind[f"lo_conf_{N}"]
        active_hi = []
        active_lo = []
        ok_l = [False] * n
        ok_s = [False] * n
        for i in range(1, n):
            if hi[i] is not None:
                active_hi.append((i, hi[i]))
            if lo[i] is not None:
                active_lo.append((i, lo[i]))
            active_hi = [x for x in active_hi if i - x[0] <= 200]
            active_lo = [x for x in active_lo if i - x[0] <= 200]
            a = ind["atr"][i]
            if a is None:
                continue
            levels_lo = [v for _, v in active_lo] + [x for x in (ind["pdl"][i], ind["pwl"][i]) if x is not None]
            levels_hi = [v for _, v in active_hi] + [x for x in (ind["pdh"][i], ind["pwh"][i]) if x is not None]
            for lvl in levels_lo:
                if lvl <= s["l"][i] <= lvl + 0.5 * a and s["c"][i] > lvl:
                    ok_l[i] = True
                    break
            for lvl in levels_hi:
                if lvl - 0.5 * a <= s["h"][i] <= lvl and s["c"][i] < lvl:
                    ok_s[i] = True
                    break
        out[N] = (ok_l, ok_s)
    return out


def prep_series(s, ind, smas, tf):
    pre = {"s": s, "ind": ind, "smas": smas, "tf": tf,
           "pin_ok": make_pin_level_ok(s, ind)}
    if tf == "1d" or tf == "4h":
        pre["prior_hi"] = {L: rolling_max(s["h"], L) for L in VOL_GRID["breakout"]}
        # 20-bar volume average ending at i, shared across factors.
        n = len(s["t"])
        vol_ratio = [0.0] * n
        run = 0.0
        for i in range(n):
            run += s["v"][i]
            if i >= 20:
                run -= s["v"][i - 20]
            if i >= 19:
                avg = run / 20.0
                vol_ratio[i] = (s["v"][i] / avg) if avg > 0 else 0.0
        pre["vol_ratio"] = vol_ratio
    return pre


def vol_signals(pre, L, gate_on, factor, trend_ma, atr_mult):
    s = pre["s"]; ind = pre["ind"]; n = len(s["t"])
    en_l = [None] * n
    atr = ind["atr"]
    prior_hi = pre["prior_hi"][L]
    ratio = pre["vol_ratio"]
    sma_t = pre["smas"].get(trend_ma) if trend_ma else None
    v = s["v"]
    o = s["o"]; h = s["h"]; l = s["l"]; c = s["c"]
    start = max(L, 20, 15)
    for i in range(start, n):
        a = atr[i]
        if a is None:
            continue
        if gate_on and not (ratio[i] > factor):
            continue
        ph = prior_hi[i]
        if ph is None or c[i] <= ph:
            continue
        if sma_t is not None and (sma_t[i] is None or c[i] <= sma_t[i]):
            continue
        en_l[i] = {"stop": c[i] - atr_mult * a}
    return en_l


def pin_signals(pre, N, wick_ratio, trend_ma, stop_atr):
    s = pre["s"]; ind = pre["ind"]; n = len(s["t"])
    en_l = [None] * n; en_s = [None] * n
    ok_l, ok_s = pre["pin_ok"][N]
    atr = ind["atr"]
    sma_t = pre["smas"][trend_ma]
    o = s["o"]; h = s["h"]; l = s["l"]; c = s["c"]
    for i in range(1, n):
        a = atr[i]
        if a is None or sma_t[i] is None:
            continue
        rng = h[i] - l[i]
        if rng <= 0:
            continue
        body = abs(c[i] - o[i])
        if ok_l[i] and c[i] > sma_t[i]:
            low_wick = min(o[i], c[i]) - l[i]
            if (low_wick >= wick_ratio * body and low_wick >= 0.6 * rng
                    and c[i] >= l[i] + (2.0 / 3.0) * rng):
                en_l[i] = {"stop": l[i] - stop_atr * a}
        if ok_s[i] and c[i] < sma_t[i]:
            up_wick = h[i] - max(o[i], c[i])
            if (up_wick >= wick_ratio * body and up_wick >= 0.6 * rng
                    and c[i] <= l[i] + (1.0 / 3.0) * rng):
                en_s[i] = {"stop": h[i] + stop_atr * a}
    return en_l, en_s


def run_combo(series_list, block, family, params):
    runs = []
    pairs = []
    for coin, pre in series_list:
        s = pre["s"]
        if family == "volume_breakout":
            L = params["breakout"]
            gate_on = params["volume_gate"] == "on"
            en_l = vol_signals(pre, L, gate_on, params["volume_factor"],
                               params["trend_ma"], params["atr_stop"])
            en_s = [None] * len(s["t"])
        else:
            en_l, en_s = pin_signals(pre, params["pivot_n"], params["wick_ratio"],
                                     params["trend_ma"], params["stop_atr"])
        exit_ma = params["exit_ma"]
        sma_e = pre["smas"][exit_ma]

        def exit_l(i, pos, sma_e=sma_e, s=s):
            return sma_e[i] is not None and s["c"][i] < sma_e[i]

        def exit_s(i, pos, sma_e=sma_e, s=s):
            return sma_e[i] is not None and s["c"][i] > sma_e[i]

        start_ts, end_ts = par.SPLITS[block]
        si = bisect.bisect_left(s["t"], start_ts)
        ei = bisect.bisect_right(s["t"], end_ts)
        runs.append(par.simulate(s, par.SLIP[coin] / 10000.0, en_l, en_s, exit_l, exit_s, si, ei))
        pairs.append((coin, pre["tf"]))
    seconds = par.SPLITS[block][1] - par.SPLITS[block][0]
    return summarize(runs, pairs, seconds)


def basic_metrics(m):
    keys = ("trades", "symbols_with_trades", "trades_per_year", "win_rate_pct",
            "avg_win_usd", "avg_loss_usd", "avg_win_loss_ratio", "profit_factor",
            "net_return_pct", "worst_drawdown_pct", "avg_trade_usd", "total_pnl_usd",
            "median_trade_usd", "median_r")
    return {k: m.get(k) for k in keys}


def gate_shape_passes(m):
    return gate_v2.passes(m)


def rank_key(m):
    return (m.get("profit_factor") or 0.0, m.get("net_return_pct") or 0.0,
            -(m.get("worst_drawdown_pct") or 999.0), m.get("trades") or 0)


def iter_combos(family):
    if family == "volume_breakout":
        for L, ex, (vg, vf), atr_stop, tma in itertools.product(
                VOL_GRID["breakout"], VOL_GRID["exit_ma"], VOL_GRID["volume"],
                VOL_GRID["atr_stop"], VOL_GRID["trend_ma"]):
            yield {"breakout": L, "exit_ma": ex, "volume_gate": vg,
                   "volume_factor": vf, "atr_stop": atr_stop, "trend_ma": tma}
    else:
        for piv, wr, ex, stop_atr, tma in itertools.product(
                PIN_GRID["pivot_n"], PIN_GRID["wick_ratio"], PIN_GRID["exit_ma"],
                PIN_GRID["stop_atr"], PIN_GRID["trend_ma"]):
            yield {"pivot_n": piv, "wick_ratio": wr, "exit_ma": ex,
                   "stop_atr": stop_atr, "trend_ma": tma}


def grid_label(family, p):
    if family == "volume_breakout":
        vol = "off" if p["volume_gate"] == "off" else f"on>{p['volume_factor']}x20"
        return (f"breakout {p['breakout']}, exit {p['exit_ma']}, volume {vol}, "
                f"stop {p['atr_stop']}xATR, trend {p['trend_ma'] or 'off'}")
    return (f"pivot {p['pivot_n']}, wick {p['wick_ratio']}, exit {p['exit_ma']}, "
            f"stop low/high -/+ {p['stop_atr']}xATR, trend {p['trend_ma']}")


def run_family_tf(data, family, tf, log):
    series_list = [(coin, prep_series(*data[(coin, tf)][:2], data[(coin, tf)][2], tf)) for coin in par.COINS]
    combos = list(iter_combos(family))
    t0 = time.time()
    log(f"START {family} {tf}: {len(combos)} settings x {len(par.COINS)} coins (tune)")
    raw = []
    passing = []
    for idx, params in enumerate(combos, 1):
        tune = run_combo(series_list, "tune", family, params)
        row = {"params": params, "label": grid_label(family, params),
               "tune": basic_metrics(tune)}
        raw.append(row)
        if gate_shape_passes(tune):
            passing.append((rank_key(tune), idx, row))
        if idx % 100 == 0 or idx == len(combos):
            log(f"  {family} {tf} tune {idx}/{len(combos)} ({(time.time()-t0):.1f}s), tune shape passes {len(passing)}")
    passing.sort(key=lambda x: x[0], reverse=True)
    top_tune = passing[:TOP_TUNE]
    log(f"TUNE DONE {family} {tf}: {len(combos)} tried, {len(passing)} meet Gate V2 shape on tune; checking top {len(top_tune)} on prove")

    prove_rows = []
    for _rk, _idx, row in top_tune:
        prove = run_combo(series_list, "prove", family, row["params"])
        row["prove"] = basic_metrics(prove)
        row["tune_rank"] = len(prove_rows) + 1
        row["prove_shape_pass"] = gate_shape_passes(prove)
        prove_rows.append(row)
    prove_pass = [r for r in prove_rows if r["prove_shape_pass"]]
    selected = prove_pass[:TOP_PROVE]
    log(f"PROVE DONE {family} {tf}: {len(prove_pass)}/{len(prove_rows)} top-tune settings meet Gate V2 shape on prove; checking best {len(selected)} on sealed")

    for r in selected:
        sealed = run_combo(series_list, "sealed", family, r["params"])
        r["sealed"] = sealed  # keep symbol breakdown for the best few
        r["gate_v2"] = gate_v2.evaluate(sealed)
        log(f"  SEALED {family} {tf} {r['label']}: n={sealed['trades']} sym={sealed['symbols_with_trades']} "
            f"PF={sealed['profit_factor']} net={sealed['net_return_pct']} dd={sealed['worst_drawdown_pct']} "
            f"avg=${sealed['avg_trade_usd']} median=${sealed['median_trade_usd']} "
            f"V2={'PASS' if r['gate_v2']['passed'] else 'FAIL'}")
    return {
        "family": family, "timeframe": tf, "coins": par.COINS,
        "grid": VOL_GRID if family == "volume_breakout" else PIN_GRID,
        "combos": len(combos), "tune_shape_passes": len(passing),
        "top_tune_count": len(top_tune), "prove_shape_passes": len(prove_pass),
        "selected_count": len(selected),
        "selected": selected,
        "prove_top": [{"label": r["label"], "params": r["params"],
                       "tune": r["tune"], "prove": r.get("prove"),
                       "prove_shape_pass": r.get("prove_shape_pass")} for r in prove_rows],
        "all_tune": raw,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "gate_v2_grid_20270102.json"))
    ap.add_argument("--log", default=os.path.join(ROOT, "data", "gate_v2_grid_20270102.log"))
    args = ap.parse_args()
    log_fh = open(args.log, "a", encoding="utf-8")

    def log(msg):
        line = f"{dt.datetime.now(dt.timezone.utc).strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        log_fh.write(line + "\n")
        log_fh.flush()

    t_all = time.time()
    log("=== Gate V2 grid start ===")
    data = make_series()
    log(f"loaded 7 coins x 1d/4h ({time.time()-t_all:.1f}s)")
    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": "Full parameter grid, tune only for selection, prove verification, sealed unseen once for top 5 per family/timeframe. Gate V2 shape checked on tune/prove; final pass only on sealed. Costs and splits identical to tools/price_action_research.py.",
        "costs": {"fee_per_fill": par.FEE, "risk_pct": par.RISK_PCT, "leverage": par.LEVERAGE,
                  "slippage_bps": par.SLIP, "short_borrow_daily": par.BORROW_RATE_DAILY,
                  "fill": "next bar open; stops inside bar; gap through stop at open"},
        "splits": par.SPLITS, "gate_v2": gate_v2.THRESHOLDS,
        "top_tune": TOP_TUNE, "top_prove": TOP_PROVE,
        "results": {},
    }
    for family in ("volume_breakout", "pinbar"):
        out["results"][family] = {}
        for tf in ("1d", "4h"):
            res = run_family_tf(data, family, tf, log)
            out["results"][family][tf] = res
            with open(args.out, "w", encoding="utf-8") as fh:
                json.dump(out, fh, indent=1)
                fh.write("\n")
            log(f"WROTE partial {args.out}")
    out["runtime_seconds"] = round(time.time() - t_all, 1)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    log(f"=== Gate V2 grid done in {out['runtime_seconds']}s -> {args.out} ===")


if __name__ == "__main__":
    main()
