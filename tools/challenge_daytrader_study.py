"""Exit-plan and day-trader discipline study for the $50 challenge bot.

READ ONLY research tool. Uses the same cached Binance spot USDT 15m data and
Gate V2 splits, fees, slippage, next-open fills and stop handling as
tools/price_action_research.py and tools/gate_v2_search.py.

Rules tested (fixed settings, no tuning on unseen data):
  * challenge trend 15m: ma 10, breakout 3, slope 2, exit average 10,
    2 x ATR(14) stop, both sides, Binance 0.10% fees, measured slippage,
    2% risk, 5x leverage.
  * pin bar 1d and 4h: pivot 3, wick 2 x body, 20-bar trend filter, 0.25 ATR
    beyond pin stop, exit average 20, both sides, 1% risk, 1x.
  * trend rule 1d and 4h: plain trend rule with the crypto profile numbers
    (ma 100, breakout 55, slope 5, exit average 100, 3 x ATR stop, both sides),
    1% risk, 1x.

Exit plans (same entries for every plan):
  baseline, tighter_exit (half the exit average), break_even_1r,
  trail_atr_1r (1 ATR behind best after +1R), partial_1r (sell half at +1R),
  structure_target (fixed target at the next swing level beyond fees).

Day-trader rules (judged on the same sealed unseen block, each on its own):
  quiet_last: no new entry in the last candle before the weekend quiet stretch
  daily_loss: stop new entries for the rest of the UTC day after a 4% daily
              loss or two hard stop-outs
  reentry_reclaim: one re-entry after a hard stop-out only if price reclaims
              the stop level within two candles

Run: python3 tools/challenge_daytrader_study.py --split sealed
Output: data/challenge_daytrader_study_20270102.json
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

import config  # noqa: E402
import gate_v2  # noqa: E402
import ledger  # noqa: E402
import price_action_research as par  # noqa: E402
from tools.gate_v2_rejudge import summarize  # noqa: E402

START_BALANCE = 10000.0
FEE = 0.0010
BORROW_RATE = float(config.SHORT_BORROW_RATE_DAILY)
FUNDING_RATE = float(config.FUNDING_RATE_ANNUAL)
OUT = os.path.join(ROOT, "data", "challenge_daytrader_study_20270102.json")

PLANS = ("baseline", "tighter_exit", "break_even_1r", "trail_atr_1r",
         "partial_1r", "structure_target")
DISCIPLINE = ("quiet_last", "daily_loss", "reentry_reclaim")

RULES = {
    "challenge_trend_15m": {
        "tf": "15m", "kind": "trend", "ma_period": 10, "breakout": 3,
        "slope_lb": 2, "exit_ma": 10, "stop_atr": 2.0, "both": True,
        "risk_pct": 0.02, "leverage": 5.0, "leverage_max": 5.0,
    },
    "trend_1d": {
        "tf": "1d", "kind": "trend", "ma_period": 100, "breakout": 55,
        "slope_lb": 5, "exit_ma": 100, "stop_atr": 3.0, "both": True,
        "risk_pct": 0.01, "leverage": 1.0, "leverage_max": 1.0,
    },
    "trend_4h": {
        "tf": "4h", "kind": "trend", "ma_period": 100, "breakout": 55,
        "slope_lb": 5, "exit_ma": 100, "stop_atr": 3.0, "both": True,
        "risk_pct": 0.01, "leverage": 1.0, "leverage_max": 1.0,
    },
    "pinbar_1d": {
        "tf": "1d", "kind": "pinbar", "pivot_n": 3, "wick_ratio": 2.0,
        "trend_ma": 20, "exit_ma": 20, "stop_atr": 0.25, "both": True,
        "risk_pct": 0.01, "leverage": 1.0, "leverage_max": 1.0,
    },
    "pinbar_4h": {
        "tf": "4h", "kind": "pinbar", "pivot_n": 3, "wick_ratio": 2.0,
        "trend_ma": 20, "exit_ma": 20, "stop_atr": 0.25, "both": True,
        "risk_pct": 0.01, "leverage": 1.0, "leverage_max": 1.0,
    },
}


def make_data():
    base = {coin: par.load_15m(coin) for coin in par.COINS}
    data = {}
    for coin in par.COINS:
        for tf in ("15m", "1d", "4h"):
            s = par.aggregate(base[coin], par.TF_MIN[tf]) if tf != "15m" else base[coin]
            ind = par.build_ind(s, tf)
            data[(coin, tf)] = (s, ind)
    return data


def trend_signals(s, ind, cfg):
    n = len(s["t"])
    ma = par.sma_list(s["c"], cfg["ma_period"])
    exit_ma = par.sma_list(s["c"], cfg["exit_ma"])
    tight_ma = par.sma_list(s["c"], max(2, cfg["exit_ma"] // 2))
    atr = ind["atr"]
    en_l = [None] * n
    en_s = [None] * n
    o, h, l, c = s["o"], s["h"], s["l"], s["c"]
    start = max(cfg["ma_period"], cfg["breakout"] + 1, cfg["slope_lb"] + 1, 15)
    for i in range(start, n - 1):
        a = atr[i]
        if a is None or ma[i] is None or ma[i - cfg["slope_lb"]] is None:
            continue
        rising = ma[i] > ma[i - cfg["slope_lb"]]
        falling = ma[i] < ma[i - cfg["slope_lb"]]
        if (c[i] > ma[i] and c[i] > max(h[i - cfg["breakout"]:i]) and rising):
            en_l[i] = {"stop": c[i] - cfg["stop_atr"] * a, "atr": a}
        if cfg.get("both"):
            if (c[i] < ma[i] and c[i] < min(l[i - cfg["breakout"]:i]) and falling):
                en_s[i] = {"stop": c[i] + cfg["stop_atr"] * a, "atr": a}
    return en_l, en_s, exit_ma, tight_ma


def pinbar_signals(s, ind, cfg):
    n = len(s["t"])
    en_l, en_s, _ex_l, _ex_s = par.build_pattern(s, ind, cfg, "pinbar")
    exit_ma = par.sma_list(s["c"], cfg["exit_ma"])
    tight_ma = par.sma_list(s["c"], max(2, cfg["exit_ma"] // 2))
    # pinbar builder hardcodes 20-bar exit; the fixed rule uses exit_ma=20.
    return en_l, en_s, exit_ma, tight_ma


def build_signals(s, ind, cfg):
    if cfg["kind"] == "pinbar":
        return pinbar_signals(s, ind, cfg)
    return trend_signals(s, ind, cfg)


def structure_target(s, i, side, fee_rt, slip):
    """Next swing level beyond entry that still clears round-trip fees."""
    o, h, l, c = s["o"], s["h"], s["l"], s["c"]
    entry = o[i]  # approximate; actual entry fill is close enough for the map
    limit_long = entry * (1.0 + fee_rt + slip)
    limit_short = entry * (1.0 - fee_rt - slip)
    lo_start = max(0, i - 120)
    if side == "long":
        cands = []
        for p in range(max(lo_start + 2, 2), i - 2):
            if h[p] > max(h[p - 2:p]) and h[p] > max(h[p + 1:p + 3]) and h[p] > limit_long:
                cands.append(h[p])
        if not cands:
            cands = [x for x in h[max(0, i - 20):i] if x > limit_long]
        return min(cands) if cands else None
    cands = []
    for p in range(max(lo_start + 2, 2), i - 2):
        if l[p] < min(l[p - 2:p]) and l[p] < min(l[p + 1:p + 3]) and l[p] < limit_short:
            cands.append(l[p])
    if not cands:
        cands = [x for x in l[max(0, i - 20):i] if x < limit_short]
    return max(cands) if cands else None


def simulate(s, ind, en_l, en_s, exit_ma, tight_ma, slip, start_i, end_i, cfg,
             plan="baseline", discipline=None, symbol="X"):
    t, o, h, l, c = s["t"], s["o"], s["h"], s["l"], s["c"]
    atr = ind["atr"]
    fee = FEE
    cash = START_BALANCE
    peak = START_BALANCE
    max_dd = 0.0
    trades = []
    pos = None
    pending = None
    pending_reentry = None
    last_signal_i = None
    cur_day = None
    day_start_equity = START_BALANCE
    day_stop_outs = 0
    day_blocked = False
    reentry_after_stop = None
    discipline = discipline or {}

    def equity_mark(i, price):
        if pos is None:
            return cash
        unreal = pos["qty"] * ((price - pos["entry"]) if pos["side"] == "long"
                               else (pos["entry"] - price))
        # carry estimate for marks
        sec = max(0.0, (t[i] - pos["last_ts"]) / 1.0)
        borrow = pos["notional"] * BORROW_RATE * sec / 86400.0
        fund = pos["borrowed"] * FUNDING_RATE * sec / (365.0 * 86400.0)
        return cash + pos["margin"] + unreal - borrow - fund

    def accrue(pos, ts):
        sec = max(0.0, ts - pos["last_ts"]) / 1.0
        borrow = pos["notional"] * BORROW_RATE * sec / 86400.0
        fund = pos["borrowed"] * FUNDING_RATE * sec / (365.0 * 86400.0)
        pos["last_ts"] = ts
        return borrow + fund

    def close_leg(pos, i, raw, kind, slip_apply=True):
        nonlocal cash, peak, max_dd, day_stop_outs, day_blocked, reentry_after_stop
        fill = raw * (1.0 + slip) if (pos["side"] == "short" and slip_apply) else raw
        if pos["side"] == "long" and slip_apply:
            fill = raw * (1.0 - slip)
        qty = pos["qty"]
        gross = qty * ((fill - pos["entry"]) if pos["side"] == "long" else (pos["entry"] - fill))
        exit_fee = qty * fill * fee
        carry = accrue(pos, t[i])
        cash += pos["margin"] + gross - exit_fee - carry
        total_pnl = pos["pnl_acc"] + pos["carry_neg"] + gross - exit_fee - pos["entry_fee_total"] - carry
        trades.append({
            "entry_ts": pos["entry_ts"], "exit_ts": t[i], "side": pos["side"],
            "pnl": total_pnl,
            "pnl_pct": total_pnl / pos["equity"] * 100.0 if pos["equity"] else 0.0,
            "r_multiple": total_pnl / (pos["equity"] * cfg["risk_pct"]) if pos["equity"] else 0.0,
            "exit_kind": kind, "bars": pos["bars"], "symbol": symbol,
            "leverage": pos["leverage"],
        })
        if kind in ("stop", "stop_gap"):
            day_stop_outs += 1
            reentry_after_stop = {"side": pos["side"], "stop": pos["stop_initial"],
                                  "bars_left": 2, "used": False, "created_i": i}
        if pos is None:
            pass
        # equity after close
        eq = cash
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        return total_pnl

    for i in range(start_i, end_i):
        ts = t[i]
        day = ts // 86400
        if day != cur_day:
            cur_day = day
            day_start_equity = equity_mark(i, o[i]) if pos is None else equity_mark(i, c[i - 1] if i > 0 else o[i])
            day_stop_outs = 0
            day_blocked = False

        # 1. Pending exit from prior close fills at this open.
        if pos is not None and pos.get("pending_exit"):
            kind = pos["pending_exit"]
            pos["pending_exit"] = None
            close_leg(pos, i, o[i], kind)
            pos = None

        # 2. Pending entry or re-entry fills at this open.
        entry_req = None
        if pos is None and pending_reentry is not None:
            entry_req = pending_reentry
            pending_reentry = None
        elif pos is None and pending is not None:
            entry_req = pending
            pending = None
        if entry_req is not None and pos is None:
            side, sig, sig_i = entry_req["side"], entry_req["sig"], entry_req["sig_i"]
            raw = o[i]
            entry = raw * (1.0 - slip) if side == "short" else raw * (1.0 + slip)
            stop_initial = sig["stop"]
            calc = ledger.calc_trade(cash, cash, entry, stop_initial, fee_rate=fee,
                                     side=side, leverage=cfg["leverage"],
                                     leverage_max=cfg["leverage_max"], risk_mode="pct",
                                     risk_value=cfg["risk_pct"], exit_slippage=slip,
                                     exit_fee_rate=fee, pair=symbol)
            if not calc.get("skip") and calc.get("qty", 0) > 0:
                qty, margin = calc["qty"], calc["margin"]
                cash -= margin + calc["entry_fee"]
                side_long = side == "long"
                stop_dist = abs(entry - stop_initial)
                target = None
                if plan == "partial_1r":
                    target = entry + stop_dist if side_long else entry - stop_dist
                elif plan == "structure_target":
                    target = structure_target(s, i, side, 2.0 * fee, slip)
                pos = {
                    "side": side, "entry": entry, "qty": qty, "margin": margin,
                    "notional": calc["notional"], "borrowed": calc["borrowed"],
                    "entry_fee_total": calc["entry_fee"], "stop": stop_initial,
                    "stop_initial": stop_initial, "equity": calc["equity"],
                    "entry_ts": t[i], "last_ts": t[i], "bars": 0,
                    "pnl_acc": 0.0, "carry_neg": 0.0, "pending_exit": None,
                    "best": entry, "armed": False, "target": target,
                    "partial_done": False, "liq": calc.get("liquidation_price"),
                    "leverage": calc.get("leverage_used", cfg["leverage"]),
                    "stop_dist": stop_dist, "tight": False,
                }

        if pos is not None:
            pos["bars"] += 1
            side_long = pos["side"] == "long"
            stop = pos["stop"]
            # 3. Liquidation and stop (conservative, before targets).
            liq = pos.get("liq")
            closed = False
            if liq is not None:
                if side_long and o[i] <= liq:
                    close_leg(pos, i, o[i], "liquidation"); pos = None; closed = True
                elif side_long and l[i] <= liq:
                    close_leg(pos, i, liq, "liquidation"); pos = None; closed = True
                elif not side_long and o[i] >= liq:
                    close_leg(pos, i, o[i], "liquidation"); pos = None; closed = True
                elif not side_long and h[i] >= liq:
                    close_leg(pos, i, liq, "liquidation"); pos = None; closed = True
            if pos is not None and not closed:
                if side_long and o[i] <= stop:
                    close_leg(pos, i, o[i], "stop_gap"); pos = None; closed = True
                elif side_long and l[i] <= stop:
                    close_leg(pos, i, stop, "moved_stop" if stop != pos["stop_initial"] else "stop"); pos = None; closed = True
                elif not side_long and o[i] >= stop:
                    close_leg(pos, i, o[i], "stop_gap"); pos = None; closed = True
                elif not side_long and h[i] >= stop:
                    close_leg(pos, i, stop, "moved_stop" if stop != pos["stop_initial"] else "stop"); pos = None; closed = True
            if pos is not None and not closed:
                # 4. Fixed target / partial at +1R (limit at level).
                target = pos.get("target")
                touched = False
                if target is not None:
                    if side_long and h[i] >= target:
                        touched = True
                        fill = max(o[i], target) if o[i] > target else target
                    elif not side_long and l[i] <= target:
                        touched = True
                        fill = min(o[i], target) if o[i] < target else target
                if touched and plan == "partial_1r" and not pos["partial_done"]:
                    half = pos["qty"] / 2.0
                    gross = half * ((fill - pos["entry"]) if side_long else (pos["entry"] - fill))
                    exit_fee = half * fill * fee
                    carry = accrue(pos, t[i])
                    cash += pos["margin"] / 2.0 + gross - exit_fee - carry
                    pos["qty"] -= half
                    pos["margin"] /= 2.0
                    pos["notional"] /= 2.0
                    pos["borrowed"] /= 2.0
                    pos["pnl_acc"] += gross - exit_fee
                    pos["carry_neg"] -= carry
                    pos["partial_done"] = True
                    pos["best"] = fill if side_long else fill
                elif touched and plan == "structure_target":
                    close_leg(pos, i, fill, "structure_target", slip_apply=False)
                    pos = None; closed = True
            if pos is not None and not closed:
                # 5. Track best favourable extreme and arming.
                if side_long:
                    best = max(pos["best"], h[i])
                    fav = best - pos["entry"]
                else:
                    best = min(pos["best"], l[i])
                    fav = pos["entry"] - best
                pos["best"] = best
                if plan in ("break_even_1r", "trail_atr_1r") and not pos["armed"] and fav >= pos["stop_dist"]:
                    pos["armed"] = True
                    be = pos["entry"] * (1.0 + 2.0 * fee) if side_long else pos["entry"] * (1.0 - 2.0 * fee)
                    pos["stop"] = max(pos["stop"], be) if side_long else min(pos["stop"], be)
                if plan == "trail_atr_1r" and pos["armed"]:
                    a = atr[i] or (pos["stop_dist"] / 2.0)
                    if side_long:
                        pos["stop"] = max(pos["stop"], best - 1.0 * a)
                    else:
                        pos["stop"] = min(pos["stop"], best + 1.0 * a)
                # 6. Trend exit on close: queue next open.
                ma = tight_ma[i] if plan == "tighter_exit" else exit_ma[i]
                if ma is not None:
                    broken = (c[i] < ma) if side_long else (c[i] > ma)
                    if broken:
                        pos["pending_exit"] = "trend_break"

        # 7. Re-entry check after a hard stop-out: price must reclaim the stop
        # level within two candles. Signal is queued for the next open.
        if reentry_after_stop is not None and discipline.get("reentry_reclaim"):
            re = reentry_after_stop
            if re.get("created_i") != i:
                reclaimed = (c[i] > re["stop"]) if re["side"] == "long" else (c[i] < re["stop"])
                if re["bars_left"] <= 0 or re["used"]:
                    reentry_after_stop = None
                elif reclaimed and not day_blocked:
                    re["used"] = True
                    pending_reentry = {"side": re["side"],
                                       "sig": {"stop": re["stop"], "atr": atr[i] or 0.0},
                                       "sig_i": i}
                    reentry_after_stop = None
                else:
                    re["bars_left"] -= 1

        # 8. New signal on this closed candle, only when flat.
        if pos is None and pending is None and pending_reentry is None and i + 1 < end_i:
            if day_blocked and discipline.get("daily_loss"):
                pass
            else:
                sig = None
                side = None
                if en_l[i] is not None:
                    sig, side = en_l[i], "long"
                elif en_s[i] is not None:
                    sig, side = en_s[i], "short"
                if sig is not None:
                    if discipline.get("quiet_last"):
                        # Skip the last candle before a weekend quiet stretch
                        # (the bar whose end is the first moment of Saturday).
                        nxt = dt.datetime.fromtimestamp(t[i + 1], dt.timezone.utc)
                        if (nxt.weekday() == 5 and nxt.hour == 0 and nxt.minute == 0
                                and nxt.second == 0):
                            sig = None
                    if sig is not None:
                        pending = {"side": side, "sig": sig, "sig_i": i}

        # 9. Mark equity and drawdown.
        eq = equity_mark(i, c[i])
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        # Daily loss / two stop-outs block for the rest of the UTC day.
        if discipline.get("daily_loss") and cur_day == day:
            if day_stop_outs >= 2:
                day_blocked = True
            if day_start_equity > 0 and eq <= day_start_equity * (1.0 - 0.04):
                day_blocked = True

    if pos is not None:
        close_leg(pos, end_i - 1, c[end_i - 1], "end_of_data")
        eq = cash
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
    return {"trades": trades, "return_pct": (cash / START_BALANCE - 1.0) * 100.0,
            "max_drawdown_pct": max_dd, "final_equity": cash}


def make_signals_cache(data, rule_name):
    cfg = RULES[rule_name]
    tf = cfg["tf"]
    cache = {}
    for coin in par.COINS:
        s, ind = data[(coin, tf)]
        en_l, en_s, exit_ma, tight_ma = build_signals(s, ind, cfg)
        cache[coin] = (s, ind, en_l, en_s, exit_ma, tight_ma)
    return cache


def evaluate(data, rule_name, split_name, plan="baseline", discipline=None, cache=None):
    cfg = RULES[rule_name]
    tf = cfg["tf"]
    cache = cache or make_signals_cache(data, rule_name)
    start_ts, end_ts = par.SPLITS[split_name]
    runs = []
    pairs = []
    for coin in par.COINS:
        s, ind, en_l, en_s, exit_ma, tight_ma = cache[coin]
        si = bisect.bisect_left(s["t"], start_ts)
        ei = bisect.bisect_right(s["t"], end_ts)
        r = simulate(s, ind, en_l, en_s, exit_ma, tight_ma,
                     par.SLIP[coin] / 10000.0, si, ei, cfg, plan=plan,
                     discipline=discipline, symbol=coin)
        runs.append(r)
        pairs.append((coin, tf))
    seconds = end_ts - start_ts
    m = summarize(runs, pairs, seconds)
    m["gate_v2"] = gate_v2.evaluate(m)
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="sealed", choices=("tune", "prove", "sealed"))
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--rules", default=",".join(RULES.keys()))
    ap.add_argument("--plans", default=",".join(PLANS))
    ap.add_argument("--discipline", default=",".join(DISCIPLINE))
    args = ap.parse_args()
    t0 = time.time()
    print("loading data ...", flush=True)
    data = make_data()
    print(f"loaded in {time.time()-t0:.1f}s", flush=True)
    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": ("Fixed rules and fixed pre-set exit plans; no tuning on unseen data. "
                   "Costs and splits identical to Gate V2 / price_action_research."),
        "costs": {"fee_per_fill": FEE, "slippage_bps": par.SLIP,
                  "short_borrow_daily": BORROW_RATE, "funding_annual": FUNDING_RATE,
                  "fill": "next bar open after signal; stops inside bar; gap through stop at open"},
        "splits": par.SPLITS,
        "gate_v2": gate_v2.THRESHOLDS,
        "rules": {},
    }
    for rule_name in args.rules.split(","):
        if rule_name not in RULES:
            continue
        t1 = time.time()
        cache = make_signals_cache(data, rule_name)
        rr = {"cfg": RULES[rule_name], "exit_plans": {}, "discipline": {}}
        base = None
        for plan in args.plans.split(","):
            if plan not in PLANS:
                continue
            m = evaluate(data, rule_name, args.split, plan=plan, cache=cache)
            rr["exit_plans"][plan] = m
            if plan == "baseline":
                base = m
            print(f"{rule_name} {plan}: n={m['trades']} PF={m['profit_factor']} "
                  f"net={m['net_return_pct']} dd={m['worst_drawdown_pct']} "
                  f"median=${m['median_trade_usd']} V2={m['gate_v2']['passed']}", flush=True)
        for disc in args.discipline.split(","):
            if disc not in DISCIPLINE:
                continue
            m = evaluate(data, rule_name, args.split, plan="baseline",
                         discipline={disc: True}, cache=cache)
            rr["discipline"][disc] = m
            print(f"{rule_name} +{disc}: n={m['trades']} PF={m['profit_factor']} "
                  f"net={m['net_return_pct']} dd={m['worst_drawdown_pct']} "
                  f"median=${m['median_trade_usd']} V2={m['gate_v2']['passed']}", flush=True)
        out["rules"][rule_name] = rr
        print(f"done {rule_name} in {time.time()-t1:.1f}s", flush=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1)
            fh.write("\n")
    out["runtime_seconds"] = round(time.time() - t0, 1)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print(f"wrote {args.out} in {out['runtime_seconds']}s", flush=True)


if __name__ == "__main__":
    main()
