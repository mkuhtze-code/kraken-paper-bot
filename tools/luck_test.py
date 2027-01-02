"""Permutation luck test: could a pass come from fees and luck alone?

For each passing setting, rebuild its real trades on the sealed unseen block,
then run random-entry trials with the SAME symbol, block, trade count, side,
holding-time distribution, dollar size, fees and slippage. Report the share of
random trials that match or beat the real result on net return and profit
factor, plus the real rank. Pure research code on committed/ cached data.
"""
import argparse
import bisect
import datetime as dt
import json
import math
import os
import random
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bt_engine  # noqa: E402
import edge_hunt  # noqa: E402
import gate_v2  # noqa: E402
import gate_v2_search as gvs  # noqa: E402
import price_action_research as par  # noqa: E402
import rules  # noqa: E402
import time_series_momentum_study as tsm  # noqa: E402

START = 10000.0
FEE = 0.0010
BORROW = 0.0003
SEALED_START, SEALED_END = par.SPLITS["sealed"]
LUCK_SHARE_LIMIT = 0.05
GRID_PATH = os.path.join(ROOT, "data", "gate_v2_grid_20270102.json")
REJUDGE_PATH = os.path.join(ROOT, "data", "gate_v2_rejudge_20270102.json")
LEDGER_PATH = os.path.join(ROOT, "data", "edge_hunt", "ledger.json")


def _curve_metrics(trades):
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] <= 0]
    gw = sum(t["pnl"] for t in wins)
    gl = abs(sum(t["pnl"] for t in losses))
    if gl > 0:
        pf = gw / gl
    else:
        pf = float("inf") if gw > 0 else 0.0
    n_sym = len(set(t["symbol"] for t in trades)) or 1
    return {"trades": len(trades), "profit_factor": pf,
            "net_return_pct": sum(t["pnl"] for t in trades) / n_sym / START * 100.0}


def _to_arrays(bars):
    if isinstance(bars, dict) and "t" in bars:
        return bars
    return {k: [b[k] for b in bars] for k in ("t", "o", "h", "l", "c", "v")}


def _bounds(bars):
    return {coin: (bisect.bisect_left(s["t"], SEALED_START),
                   bisect.bisect_right(s["t"], SEALED_END))
            for coin, s in bars.items()}


def _par_simulate(s, slip, en_l, en_s, exit_l, exit_s, start_i, end_i, coin):
    """Same rules as price_action_research.simulate, with fills/size kept."""
    t, o, h, l, c = s["t"], s["o"], s["h"], s["l"], s["c"]
    cash = START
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
        borrow = qty * p["entry_fill"] * BORROW * days if p["side"] == "short" else 0.0
        cash += gross - exit_fee - borrow
        pnl = gross - p["entry_fee"] - exit_fee - borrow
        trades.append({
            "symbol": coin, "side": p["side"], "entry_ts": p["entry_ts"], "exit_ts": t[i],
            "entry_i": p["entry_i"], "exit_i": i, "entry_price": p["entry_fill"],
            "exit_price": fill, "qty": qty, "notional": qty * p["entry_fill"],
            "pnl": pnl, "entry_fee": p["entry_fee"], "exit_fee": exit_fee, "borrow": borrow,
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
            risk_amt = max(0.0, equity_now * par.RISK_PCT)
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
                           "entry_ts": t[i], "entry_i": i, "stop": stop, "equity": equity_now,
                           "meta": sig, "pending_exit": False}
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
            ex = exit_l(i, pos) if pos["side"] == "long" else exit_s(i, pos)
            if ex:
                pos["pending_exit"] = True
        else:
            if en_l[i] is not None:
                pending = ("long", en_l[i])
            elif en_s[i] is not None:
                pending = ("short", en_s[i])
    if pos is not None:
        close_pos(pos, end_i - 1, c[end_i - 1], "end_of_data")
    return trades


def _grid_trades(family, tf, params, series_list, data_for_random):
    runs_trades = []
    for coin, pre in series_list:
        s = pre["s"]
        if family == "volume_breakout":
            en_l = gvs.vol_signals(pre, params["breakout"], params["volume_gate"] == "on",
                                   params["volume_factor"], params["trend_ma"], params["atr_stop"])
            en_s = [None] * len(s["t"])
        else:
            en_l, en_s = gvs.pin_signals(pre, params["pivot_n"], params["wick_ratio"],
                                         params["trend_ma"], params["stop_atr"])
        sma_e = pre["smas"][params["exit_ma"]]

        def exit_l(i, pos, sma_e=sma_e, s=s):
            return sma_e[i] is not None and s["c"][i] < sma_e[i]

        def exit_s(i, pos, sma_e=sma_e, s=s):
            return sma_e[i] is not None and s["c"][i] > sma_e[i]

        si = bisect.bisect_left(s["t"], SEALED_START)
        ei = bisect.bisect_right(s["t"], SEALED_END)
        trades = _par_simulate(s, par.SLIP[coin] / 10000.0, en_l, en_s, exit_l, exit_s, si, ei, coin)
        runs_trades.extend(trades)
    return runs_trades


def _rejudge_trades(data, tf, build, cfg, side_mode="both"):
    trades = []
    for coin in par.COINS:
        s = data[(coin, tf)]
        ind = data[("__ind__", coin, tf)]
        en_l, en_s, exit_l, exit_s = build(s, ind, cfg)
        if side_mode == "long":
            en_s = [None] * len(s["t"])
        elif side_mode == "short":
            en_l = [None] * len(s["t"])
        si = bisect.bisect_left(s["t"], SEALED_START)
        ei = bisect.bisect_right(s["t"], SEALED_END)
        trades.extend(_par_simulate(s, par.SLIP[coin] / 10000.0, en_l, en_s, exit_l, exit_s, si, ei, coin))
    return trades


def _session_trades(cache, session):
    import multi_timeframe_study as mt
    data = cache.hourly()
    params = mt.trend_params("slow_4h_style", "1h", [], "break_even_1r")
    trades = []
    with edge_hunt._SessionFilter(session):
        for coin in mt.SYMBOLS:
            bars = data[coin]
            series = [{"key": coin, "label": "%s/USDT" % coin,
                       "pair": "%s/USDT" % coin, "bars": bars}]
            res = bt_engine.simulate(series, params, SEALED_START, SEALED_END)
            for tr in res.get("trades") or []:
                x = dict(tr)
                x["symbol"] = coin
                # Keep the bar index from the engine (matches bars list).
                trades.append(x)
    return trades


def _vol_breakout_trades(cache, settings):
    data = cache.daily()
    start, end = edge_hunt.daily_window(data)
    trades = []
    for coin in tsm.COINS:
        res = edge_hunt.simulate_vol_breakout(
            data[coin], coin, start, end, breakout=settings["breakout"],
            exit_ma=settings["exit_ma"], sizing=settings["sizing"], entry_ma=50,
            stop_atr=2.0, atr_period=14, slip=par.SLIP[coin] / 10000.0)
        for tr in res.get("trades") or []:
            x = dict(tr)
            x["symbol"] = coin
            trades.append(x)
    return trades, data


def _bars_for_trades(trades, cache, grid_data=None):
    """Return bars_by_symbol, sealed index bounds, slip and bar_seconds."""
    bars = {}
    bounds = {}
    if grid_data is not None:
        for coin, pre in grid_data:
            s = pre["s"]
            bars[coin] = s
            bounds[coin] = (bisect.bisect_left(s["t"], SEALED_START),
                            bisect.bisect_right(s["t"], SEALED_END))
    else:
        daily = cache.daily()
        hourly = cache.hourly()
        for coin in set(t["symbol"] for t in trades):
            if coin in daily and any("entry_t" in t for t in trades):
                # Session trades have small holding bars; choose series by symbol source.
                pass
        # Caller provides bars directly for edge-hunt families.
        return None, None, None, None
    return bars, bounds, par.SLIP, None


def _make_bars_map(trades, cache, kind):
    bars = {}
    if kind == "session":
        bars = cache.hourly()
    elif kind == "vol":
        daily = cache.daily()
        bars = {coin: daily[coin] for coin in tsm.COINS}
    for coin, s in bars.items():
        bounds = (bisect.bisect_left(s["t"], SEALED_START),
                  bisect.bisect_right(s["t"], SEALED_END))
        if coin in set(t["symbol"] for t in trades):
            continue
    return bars, {coin: (bisect.bisect_left(s["t"], SEALED_START),
                         bisect.bisect_right(s["t"], SEALED_END)) for coin, s in bars.items()}


def trade_specs_from_real(real_trades, bars_by_symbol, bounds, slip_map):
    """Per-trade shape to preserve: symbol, side, holding bars, dollar size."""
    specs = []
    for tr in real_trades:
        coin = tr["symbol"]
        s = bars_by_symbol[coin]
        si, ei = bounds[coin]
        hold = max(1, int(tr.get("exit_i", 0)) - int(tr.get("entry_i", 0)))
        max_hold = ei - 1 - si
        if hold > max_hold:
            hold = max(1, max_hold)
        if hold >= ei - si:
            continue
        entry_price = float(tr.get("entry_price") or tr.get("entry_fill") or 0.0)
        qty = float(tr.get("qty") or 0.0)
        notional = float(tr.get("notional") or (qty * entry_price))
        if notional <= 0 and qty > 0 and entry_price > 0:
            notional = qty * entry_price
        if notional <= 0:
            continue
        specs.append({
            "symbol": coin, "side": tr.get("side", "long"), "hold": hold,
            "notional": notional, "slip": slip_map[coin] / 10000.0,
            "bar_seconds": (s["t"][1] - s["t"][0]) if len(s["t"]) > 1 else 86400,
            "start_i": si, "end_i": ei, "real_index": int(tr.get("entry_i", 0)),
        })
    return specs


def random_trial(specs, bars_by_symbol, rng):
    """One random-entry trial: same symbols/count/hold/size/fees/slippage."""
    pnl_by_symbol = {}
    all_pnls = []
    for sp in specs:
        s = bars_by_symbol[sp["symbol"]]
        n = len(s["t"])
        lo = sp["start_i"]
        hi = sp["end_i"] - 1 - sp["hold"]
        if hi < lo:
            continue
        r = rng.randint(lo, hi)
        hold = sp["hold"]
        entry_raw = s["o"][r]
        exit_raw = s["c"][r + hold]
        slip = sp["slip"]
        side = sp["side"]
        if side == "long":
            entry_fill = entry_raw * (1.0 + slip)
            exit_fill = exit_raw * (1.0 - slip)
            gross_per_unit = exit_fill - entry_fill
        else:
            entry_fill = entry_raw * (1.0 - slip)
            exit_fill = exit_raw * (1.0 + slip)
            gross_per_unit = entry_fill - exit_fill
        if entry_fill <= 0:
            continue
        qty = sp["notional"] / entry_fill
        entry_fee = sp["notional"] * FEE
        exit_fee = qty * exit_fill * FEE
        days = hold * sp["bar_seconds"] / 86400.0
        borrow = sp["notional"] * BORROW * days if side == "short" else 0.0
        pnl = qty * gross_per_unit - entry_fee - exit_fee - borrow
        pnl_by_symbol[sp["symbol"]] = pnl_by_symbol.get(sp["symbol"], 0.0) + pnl
        all_pnls.append(pnl)
    # Net return is the mean wallet return over the symbols that traded.
    n_sym = len(pnl_by_symbol) or 1
    net_return_pct = sum(pnl_by_symbol.values()) / n_sym / START * 100.0
    wins = sum(p for p in all_pnls if p > 0)
    losses = abs(sum(p for p in all_pnls if p <= 0))
    if losses > 0:
        pf = wins / losses
    else:
        pf = float("inf") if wins > 0 else 0.0
    return net_return_pct, pf


def run_trials(specs, bars_by_symbol, trials=2000, seed=1):
    rng = random.Random(seed)
    out = []
    for _ in range(int(trials)):
        out.append(random_trial(specs, bars_by_symbol, rng))
    return out


def summarize(real_net, real_pf, trial_results):
    nets = [x[0] for x in trial_results]
    pfs = [x[1] for x in trial_results]
    n = len(nets)
    beat_net = sum(1 for x in nets if x >= real_net)
    beat_pf = sum(1 for x in pfs if x >= real_pf)
    share_net = beat_net / n if n else 0.0
    share_pf = beat_pf / n if n else 0.0
    rank_net = 1 + sum(1 for x in nets if x > real_net)
    rank_pf = 1 + sum(1 for x in pfs if x > real_pf)
    suspect = share_net > LUCK_SHARE_LIMIT or share_pf > LUCK_SHARE_LIMIT
    luck_verdict = "luck-suspect" if suspect else "holds vs random"
    verdict = "REJECTED_LUCK" if suspect else luck_verdict
    return {
        "trials": n,
        "real_net_return_pct": round(real_net, 3),
        "real_profit_factor": round(real_pf, 3) if math.isfinite(real_pf) else real_pf,
        "random_median_net_return_pct": round(statistics.median(nets), 3) if nets else 0.0,
        "random_median_profit_factor": round(statistics.median(pfs), 3) if pfs else 0.0,
        "random_mean_net_return_pct": round(statistics.mean(nets), 3) if nets else 0.0,
        "random_p95_net_return_pct": round(sorted(nets)[int(0.95 * (n - 1))], 3) if nets else 0.0,
        "share_match_or_beat_net": round(share_net, 4),
        "share_match_or_beat_pf": round(share_pf, 4),
        "rank_net": rank_net, "rank_pf": rank_pf,
        "luck_share_limit": LUCK_SHARE_LIMIT,
        "verdict": verdict,
        "luck_verdict": luck_verdict,
        "status": verdict,
    }


REJECTION_RESOLUTIONS = {
    "rejudge_vol_breakout_55_1d": "Not worth trying as-is: 32 trades, and 16.15% of random paths match it. A forward result cannot clear a luck-suspect flag. Use the 4h volume breakout that held, or test a new daily family on a longer sample.",
    "rejudge_daily_20_10_sma": "Not worth forwarding: only 4.40% match on net and 5.15% on PF, but 75 trades is thin and the family has no other valid pass. A longer sample or a new bounded daily breakout family is worth trying; this exact setting is not.",
    "ledger_vol_b55_exit20_atr1": "Not worth trying: 34 trades, 18.10% of random paths match, and 100% after multiple-testing correction. Remove b55 from the daily volatility breakout family; keep the b20 passes.",
    "ledger_vol_b55_exit20_atr05": "Not worth trying: 34 trades, 18.90% of random paths match, and 100% after correction. Remove b55; keep the b20 passes.",
    "grid_volume_breakout_1d_breakout 35, exit 50, volume off, stop 3.0xATR, trend off": "Not worth trying: 33 trades, 5.90% match on net, and the same trades as the trend 20 row because of duplicate trend settings. A new daily family on a longer sample is the only useful path.",
    "grid_volume_breakout_1d_breakout 35, exit 50, volume off, stop 3.0xATR, trend 20": "Not worth trying: 33 trades, 5.95% match, duplicate of the trend off row. Remove both 1d grid rows.",
    "grid_pinbar_1d_pivot 5, wick 3.0, exit 50, stop low/high -/+ 0.5xATR, trend 20": "Only a longer sample or a robustness variant with more trades could resolve this; not worth trying on the forward block, which cannot promote a luck-suspect row. The held daily pin bar live bot uses different settings.",
    "grid_pinbar_1d_pivot 3, wick 3.0, exit 50, stop low/high -/+ 0.5xATR, trend 20": "Only a longer sample or a robustness variant with more trades could resolve this; not worth trying on the forward block. Remove this grid variant; keep the held daily pin bar live bot.",
}


def build_settings():
    grid = json.load(open(GRID_PATH, encoding="utf-8"))
    ledger = json.load(open(LEDGER_PATH, encoding="utf-8"))
    settings = []
    # Re-judge passes from docs/GATE_V2_RESULTS.md Part 2 (all 4 Gate V2 passes).
    rej = json.load(open(REJUDGE_PATH, encoding="utf-8"))
    for cid in ("pinbar_1d", "vol_breakout_55_1d", "vol_breakout_55_4h", "daily_20_10_sma"):
        cand = rej["candidates"][cid]
        sealed = cand["splits"]["sealed"]
        if cid == "pinbar_1d":
            family, tf = "pinbar", "1d"
            params = {"pivot_n": 3, "wick_ratio": 2.0, "exit_ma": 20, "stop_atr": 0.25, "trend_ma": 20}
        elif cid.startswith("vol_breakout"):
            family = "volume_breakout"
            tf = cand["timeframe"]
            params = dict(cand["cfg"])
        else:
            family, tf = "daily_20_10", "1d"
            params = dict(cand["cfg"])
        settings.append({
            "id": "rejudge_" + cid, "family": family, "timeframe": tf,
            "source": "gate_v2_rejudge", "label": "Re-judge " + cand["label"],
            "params": params, "candidate": cid,
            "kind": "rejudge_candidate",
            "real": {"net_return_pct": sealed["net_return_pct"],
                     "profit_factor": sealed["profit_factor"],
                     "trades": sealed["trades"]},
        })
    # Edge Hunt ledger passes.
    for key, e in ledger["tested"].items():
        if e.get("verdict") != "PASS":
            continue
        fam = e["family"]
        if fam == "session_filtered_1h_entry":
            settings.append({
                "id": f"ledger_session_{e['settings']['session']}",
                "family": "session_filtered_1h_entry", "timeframe": "1h",
                "source": "edge_hunt_ledger", "label": f"Session-filtered 1h entry, {e['settings']['session']}",
                "params": dict(e["settings"]), "kind": "session",
                "real": {"net_return_pct": e["net_return_pct"], "profit_factor": e["profit_factor"],
                         "trades": e["pooled_trades"]},
            })
        elif fam == "volatility_scaled_breakout":
            p = e["settings"]
            settings.append({
                "id": f"ledger_vol_b{p['breakout']}_exit{p['exit_ma']}_{p['sizing']}",
                "family": "volatility_scaled_breakout", "timeframe": "1d",
                "source": "edge_hunt_ledger",
                "label": f"Vol breakout b{p['breakout']} exit{p['exit_ma']} {p['sizing']}",
                "params": dict(p), "kind": "vol",
                "real": {"net_return_pct": e["net_return_pct"], "profit_factor": e["profit_factor"],
                         "trades": e["pooled_trades"]},
            })
    # Grid selected sealed passes (10).
    for fam in ("volume_breakout", "pinbar"):
        for tf, obj in grid["results"][fam].items():
            for s in obj["selected"]:
                if not (s.get("gate_v2") or {}).get("passed"):
                    continue
                sealed = s["sealed"]
                settings.append({
                    "id": f"grid_{fam}_{tf}_{s['label']}",
                    "family": fam, "timeframe": tf, "source": "gate_v2_grid",
                    "label": f"Grid {fam} {tf}: {s['label']}",
                    "params": dict(s["params"]), "kind": "grid",
                    "real": {"net_return_pct": sealed["net_return_pct"],
                             "profit_factor": sealed["profit_factor"],
                             "trades": sealed["trades"]},
                })
    # De-duplicate identical labels (grid can repeat identical trade rows by trend filter).
    seen = {}
    for s in settings:
        if s["id"] in seen:
            continue
        seen[s["id"]] = s
    return list(seen.values())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20270102)
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "luck_test_20270102.json"))
    ap.add_argument("--only", default="", help="comma-separated substring filter on setting id")
    args = ap.parse_args(argv)
    t0 = time.time()
    settings = build_settings()
    rej = json.load(open(REJUDGE_PATH, encoding="utf-8"))
    if args.only:
        parts = [x.strip() for x in args.only.split(",") if x.strip()]
        settings = [s for s in settings if any(p in s["id"] for p in parts)]
    cache = edge_hunt.DataCache()
    grid_data = None
    grid_series = {}
    rejudge_data = None
    results = []
    for idx, s in enumerate(settings):
        kind = s["kind"]
        if kind == "grid":
            if grid_data is None:
                grid_data = gvs.make_series()
            key = s["timeframe"]
            if key not in grid_series:
                grid_series[key] = [(coin, gvs.prep_series(*grid_data[(coin, key)][:2],
                                                           grid_data[(coin, key)][2], key))
                                    for coin in par.COINS]
            trades = _grid_trades(s["family"], s["timeframe"], s["params"], grid_series[key], grid_data)
            bars = {coin: pre["s"] for coin, pre in grid_series[key]}
            bounds = {coin: (bisect.bisect_left(s["t"], SEALED_START),
                             bisect.bisect_right(s["t"], SEALED_END))
                      for coin, s in bars.items()}
        elif kind in ("rejudge_pinbar", "rejudge_candidate"):
            if rejudge_data is None:
                # Reuse gate_v2_rejudge.make_data for 1d and 4h series.
                from tools import gate_v2_rejudge as gr
                rejudge_data = gr.make_data(par.COINS, ["1d", "4h"])
            from tools import gate_v2_rejudge as gr
            fams = par.make_family_builders()
            if s.get("candidate") == "pinbar_1d" or kind == "rejudge_pinbar":
                tf = "1d"
                build = fams["pattern_pinbar"]["build"]
                cfg = fams["pattern_pinbar"]["candidates"][0]["cfg"]
                side_mode = "both"
            elif s.get("candidate") in ("vol_breakout_55_1d", "vol_breakout_55_4h"):
                cand = rej["candidates"][s["candidate"]]
                tf = cand["timeframe"]
                build = par.build_volume_breakout
                cfg = cand["cfg"]
                side_mode = "long"
            else:
                cand = rej["candidates"][s["candidate"]]
                tf = "1d"
                build = gr.build_20_10_daily
                cfg = cand["cfg"]
                side_mode = "long"
            trades = _rejudge_trades(rejudge_data, tf, build, cfg, side_mode)
            bars = {coin: rejudge_data[(coin, tf)] for coin in par.COINS}
            bounds = _bounds(bars)
        elif kind == "session":
            trades = _session_trades(cache, s["params"]["session"])
            bars = {coin: _to_arrays(v) for coin, v in cache.hourly().items()}
            bounds = _bounds(bars)
        elif kind == "vol":
            trades, daily = _vol_breakout_trades(cache, s["params"])
            bars = {coin: _to_arrays(v) for coin, v in daily.items()}
            bounds = _bounds(bars)
        else:
            raise ValueError(kind)
        check = _curve_metrics(trades)
        specs = trade_specs_from_real(trades, bars, bounds, par.SLIP)
        trial_results = run_trials(specs, bars, trials=args.trials, seed=args.seed + idx)
        summary = summarize(s["real"]["net_return_pct"], s["real"]["profit_factor"], trial_results)
        if summary.get("verdict") == "REJECTED_LUCK":
            summary["resolution"] = REJECTION_RESOLUTIONS.get(s["id"], "Not worth trying as-is; replace the family.")
        summary.update({
            "id": s["id"], "family": s["family"], "timeframe": s["timeframe"],
            "source": s["source"], "label": s["label"], "params": s["params"],
            "real_trades": s["real"]["trades"],
            "regenerated_trades": check["trades"],
            "regenerated_net_return_pct": round(check["net_return_pct"], 3),
            "regenerated_profit_factor": round(check["profit_factor"], 3),
            "holding_median_bars": statistics.median([x["hold"] for x in specs]) if specs else 0,
            "trials_run": args.trials,
        })
        results.append(summary)
        print(f"[{idx+1}/{len(settings)}] {s['id']}: real net={summary['real_net_return_pct']} pf={summary['real_profit_factor']} "
              f"| random med net={summary['random_median_net_return_pct']} pf={summary['random_median_profit_factor']} "
              f"| beat net={summary['share_match_or_beat_net']:.3f} pf={summary['share_match_or_beat_pf']:.3f} "
              f"| {summary['verdict']}", flush=True)
    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": "Permutation random-entry test on sealed unseen block (2025-06-09 to 2026-11-30). "
                  "Same symbol, trade count, side, holding bars and dollar size per trade, random entry bar, "
                  "exit at close after same hold; Binance spot 0.10% taker per fill, measured slippage, "
                  "short borrow 0.03%/day. 2,000 trials per setting. Luck-suspect when >5% of trials match or beat on net return or PF.",
        "luck_share_limit": LUCK_SHARE_LIMIT,
        "trials_default": args.trials, "seed": args.seed,
        "runtime_seconds": round(time.time() - t0, 1),
        "results": results,
    }
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print(f"Wrote {args.out} ({len(results)} settings, {time.time()-t0:.1f}s)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
