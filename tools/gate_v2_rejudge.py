"""Fresh re-judge of the strongest repo candidates under old gate and Gate V2.

Old gate (kept for history): trades >= 10, PF > 1, net return > 0, median > 0.
Gate V2: see gate_v2.py and docs/GATE_V2.md. Same data, costs, splits and
rules as tools/price_action_research.py. No live bot, pool or state is touched.
"""
import bisect
import datetime as dt
import json
import math
import os
import statistics
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import gate_v2  # noqa: E402
import price_action_research as par  # noqa: E402


def make_data(coins, tfs):
    data = {}
    for coin in coins:
        base = par.load_15m(coin)
        for tf in tfs:
            s = par.aggregate(base, par.TF_MIN[tf])
            ind = par.build_ind(s, tf)
            # Add longer SMAs used by the 20/10 daily breakout candidate.
            for period in (10, 100, 200):
                ind[f"sma{period}"] = par.sma_list(s["c"], period)
            data[(coin, tf)] = s
            data[("__ind__", coin, tf)] = ind
    return data


def summarize(runs, pairs, seconds):
    trades = []
    total_return = 0.0
    worst_dd = 0.0
    symbols = set()
    for (coin, tf), r in zip(pairs, runs):
        for tr in r["trades"]:
            tr = dict(tr)
            tr["symbol"] = coin
            tr["timeframe"] = tf
            trades.append(tr)
            symbols.add(coin)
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
    years = seconds / (365.25 * 86400.0) * len(pairs)
    total_pnl = sum(x["pnl"] for x in trades)
    out = {
        "trades": n,
        "symbols_with_trades": len(symbols),
        "symbols": sorted(symbols),
        "trades_per_year": round(n / years, 2) if years > 0 else 0.0,
        "win_rate_pct": round(len(wins) / n * 100.0, 2) if n else 0.0,
        "avg_win_usd": round(avg_win, 2),
        "avg_loss_usd": round(avg_loss, 2),
        "avg_win_loss_ratio": round(avg_win / abs(avg_loss), 2) if avg_loss else None,
        "profit_factor": round(pf, 3) if math.isfinite(pf) else None,
        "net_return_pct": round(total_return / len(runs), 2) if runs else 0.0,
        "worst_drawdown_pct": round(worst_dd, 2),
        "avg_trade_usd": round(total_pnl / n, 2) if n else 0.0,
        "total_pnl_usd": round(total_pnl, 2),
        "median_trade_usd": round(med, 2),
        "median_r": round(med_r, 3),
        "symbol_breakdown": {},
    }
    for coin in sorted(symbols):
        ct = [x for x in trades if x["symbol"] == coin]
        cw = sum(1 for x in ct if x["pnl"] > 0)
        cpnl = sum(x["pnl"] for x in ct)
        out["symbol_breakdown"][coin] = {
            "trades": len(ct), "win_rate_pct": round(cw / len(ct) * 100.0, 2) if ct else 0.0,
            "pnl_usd": round(cpnl, 2), "avg_trade_usd": round(cpnl / len(ct), 2) if ct else 0.0,
        }
    return out


def eval_rule(data, pairs, split_name, build, cfg, side_mode="both"):
    runs = []
    for coin, tf in pairs:
        s = data[(coin, tf)]
        ind = data[("__ind__", coin, tf)]
        en_l, en_s, exit_l, exit_s = build(s, ind, cfg)
        if side_mode == "long":
            en_s = [None] * len(s["t"])
        elif side_mode == "short":
            en_l = [None] * len(s["t"])
        start_ts, end_ts = par.SPLITS[split_name]
        si = bisect.bisect_left(s["t"], start_ts)
        ei = bisect.bisect_right(s["t"], end_ts)
        runs.append(par.simulate(s, par.SLIP[coin] / 10000.0, en_l, en_s, exit_l, exit_s, si, ei))
    seconds = par.SPLITS[split_name][1] - par.SPLITS[split_name][0]
    return summarize(runs, pairs, seconds)


def build_20_10_daily(s, ind, cfg):
    """20-day high breakout, exit below the 10-day average, 1.5 ATR stop.

    Long only. Stop is 1.5 x ATR(14) below the signal close (same stop shape
    as the daily volume breakout). cfg can change exit to a 10-day closing low
    with exit_mode='low10' for the Donchian reading of 20/10.
    """
    n = len(s["t"])
    en_l = [None] * n
    exit_mode = cfg.get("exit_mode", "sma10")
    for i in range(21, n):
        a = ind["atr"][i]
        if a is None:
            continue
        prior_hi = max(s["h"][i - 20:i])
        if s["c"][i] > prior_hi:
            en_l[i] = {"stop": s["c"][i] - 1.5 * a}

    def none_exit(i, pos):
        return False

    if exit_mode == "low10":
        def exit_l(i, pos):
            return i >= 10 and s["c"][i] < min(s["l"][i - 10:i])
    else:
        def exit_l(i, pos):
            return i >= 10 and ind["sma10"][i] is not None and s["c"][i] < ind["sma10"][i]
    return en_l, [None] * n, exit_l, none_exit


def old_verdict(m):
    ok = par.passes_gate(m)
    return {"passed": bool(ok), "gate": "trades>=10, PF>1, net>0, median>0"}


def new_verdict(m):
    return gate_v2.evaluate(m)


def candidate_runs(data, candidates):
    out = {}
    for cid, spec in candidates.items():
        pairs = [(coin, spec["timeframe"]) for coin in par.COINS]
        row = {"label": spec["label"], "timeframe": spec["timeframe"], "cfg": spec["cfg"],
               "side_mode": spec.get("side_mode", "both"), "splits": {}}
        for block in ("tune", "prove", "sealed"):
            m = eval_rule(data, pairs, block, spec["build"], spec["cfg"], spec.get("side_mode", "both"))
            m["old_gate"] = old_verdict(m)
            m["gate_v2"] = new_verdict(m) if block == "sealed" else None
            if block != "sealed":
                m["gate_v2_preview"] = new_verdict(m)
            row["splits"][block] = m
        out[cid] = row
        s = row["splits"]["sealed"]
        print(f"{cid:24s} {spec['timeframe']:>3s} sealed n={s['trades']:4d} sym={s['symbols_with_trades']} "
              f"PF={s['profit_factor']} net={s['net_return_pct']} dd={s['worst_drawdown_pct']} "
              f"avg=${s['avg_trade_usd']} med=${s['median_trade_usd']} "
              f"OLD={'PASS' if s['old_gate']['passed'] else 'FAIL'} "
              f"V2={'PASS' if s['gate_v2']['passed'] else 'FAIL'}", flush=True)
    return out


def main():
    tfs = ["1h", "4h", "1d"]
    data = make_data(par.COINS, tfs)
    families = par.make_family_builders()

    # Price action families named in Part 2: structure, S/R, inside bars, sweeps.
    # Include both S/R variants (rejection and breakout-retest) so the family is covered.
    pa_ids = ["structure", "sr_rejection", "sr_retest", "inside_bar", "sweep"]
    pa_tfs = [("1d", "1h", "4h")]  # re-run each chosen family on each timeframe
    candidates = {
        "pinbar_1d": {
            "label": "Pin bar at a level on daily candles (20-bar trend filter, 3-bar swing + day/week levels, 0.5 ATR location, stop 0.25 ATR beyond pin, exit below 20-bar SMA)",
            "timeframe": "1d", "build": families["pattern_pinbar"]["build"],
            "cfg": families["pattern_pinbar"]["candidates"][0]["cfg"], "side_mode": "both",
        },
        "vol_breakout_55_1d": {
            "label": "55-day high volume breakout on 1d (volume > 1.5 x 20-day avg, 1.5 ATR stop, exit below 20-day SMA)",
            "timeframe": "1d", "build": par.build_volume_breakout,
            "cfg": {"lookback": 55, "volume_lookback": 20, "volume_factor": 1.5, "retest": False, "side": "long"},
            "side_mode": "long",
        },
        "vol_breakout_55_4h": {
            "label": "4h volume breakout (55-bar high, volume > 1.5 x 20-bar avg, 1.5 ATR stop, exit below 20-bar SMA)",
            "timeframe": "4h", "build": par.build_volume_breakout,
            "cfg": {"lookback": 55, "volume_lookback": 20, "volume_factor": 1.5, "retest": False, "side": "long"},
            "side_mode": "long",
        },
        "daily_20_10_sma": {
            "label": "20/10 daily breakout (20-day high entry, exit below 10-day average, 1.5 ATR stop, long only)",
            "timeframe": "1d", "build": build_20_10_daily, "cfg": {"exit_mode": "sma10"}, "side_mode": "long",
        },
        "daily_20_10_low": {
            "label": "20/10 daily breakout, Donchian reading (20-day high entry, exit below 10-day low, 1.5 ATR stop, long only)",
            "timeframe": "1d", "build": build_20_10_daily, "cfg": {"exit_mode": "low10"}, "side_mode": "long",
        },
    }
    for fam in pa_ids:
        for tf in pa_tfs[0]:
            candidates[f"{fam}_{tf}"] = {
                "label": f"{families[fam]['label']} on {tf} (chosen setting: {families[fam]['candidates'][0]['label'] if len(families[fam]['candidates']) == 1 else par.make_family_builders()[fam]['candidates'][0]['label']})",
                "timeframe": tf, "build": families[fam]["build"],
                "cfg": None,  # filled below from old chosen config
                "side_mode": "both",
            }
    # Chosen configs from the prior research pick (unchanged, see PRICE_ACTION_RESEARCH.md).
    chosen_cfg = {
        "structure": {"pivot_n": 5, "use_filter": True},
        "sr_rejection": {"pivot_n": 3, "level_lookback": 100},
        "sr_retest": {"pivot_n": 3, "retest_bars": 3},
        "inside_bar": {},
        "sweep": {"pivot_n": 5},
    }
    chosen_label = {
        "structure": "5-bar pivot + HH/HL/LH/LL filter",
        "sr_rejection": "3-bar pivots, 100-bar level life",
        "sr_retest": "retest within 3 bars",
        "inside_bar": "inside bar breakout, fixed",
        "sweep": "5-bar swing sweep",
    }
    for fam in pa_ids:
        for tf in pa_tfs[0]:
            candidates[f"{fam}_{tf}"]["cfg"] = chosen_cfg[fam]
            candidates[f"{fam}_{tf}"]["label"] = (f"{families[fam]['label']} on {tf} "
                                                   f"(chosen setting: {chosen_label[fam]})")
    results = candidate_runs(data, candidates)

    # Pick the best of the four price-action families using tune only (never unseen).
    def tune_score(cid):
        m = results[cid]["splits"]["tune"]
        v2 = m["gate_v2_preview"]
        return (1 if v2["passed"] else 0, m["profit_factor"] or 0.0,
                m["net_return_pct"], -m["worst_drawdown_pct"])

    pa_cids = [cid for cid in results if any(cid.startswith(f + "_") for f in pa_ids)]
    best_pa = max(pa_cids, key=tune_score)
    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": "Fresh runs with the exact same data, splits, costs, rules and code as tools/price_action_research.py. Old gate kept and shown next to Gate V2 on the sealed unseen block. Best price-action family picked on tune only.",
        "costs": {"fee_per_fill": par.FEE, "risk_pct": par.RISK_PCT, "leverage": par.LEVERAGE,
                  "slippage_bps": par.SLIP, "short_borrow_daily": par.BORROW_RATE_DAILY,
                  "fill": "next bar open; stops inside bar; gap through stop at open"},
        "splits": par.SPLITS,
        "gate_v2": gate_v2.THRESHOLDS,
        "candidates": results,
        "price_action_family_ids": pa_ids,
        "best_price_action_by_tune": best_pa,
    }
    out_path = os.path.join(ROOT, "data", "gate_v2_rejudge_20270102.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print("BEST_PRICE_ACTION_BY_TUNE", best_pa, flush=True)
    print("WROTE", out_path, flush=True)


if __name__ == "__main__":
    main()
