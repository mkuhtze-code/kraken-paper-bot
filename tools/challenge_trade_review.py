"""Trade-by-trade review of the $50 challenge bot's own closed trades.

READ ONLY research tool. Reads the bot state, log and the 5-minute price marks
stored in the state file. The marks are grouped into 15-minute buckets
(open = first mark, high = max mark, low = min mark, close = last mark). These
are sampled extremes, so true wick extremes can be a little larger; this is
stated in the report.

For every closed trade it records MFE and MAE at each candle in ATR and R,
how much of the best move was given back before the exit, and how far price
ran against the exit level before the exit was hit. It also replays the same
entry and quantity with alternative exits using the same fee, slippage, borrow
and funding assumptions:

  * tighter exit: close back through a 5-bar average instead of the 10-bar one
  * break-even stop after +1R (fee-covering break-even price)
  * 1 ATR trailing stop after +1R
  * partial sell 50% at +1R, remainder runs the current exit
  * fixed target at the next structure level below/above entry after fees

Run: python3 tools/challenge_trade_review.py
Output: data/challenge_trade_review_20270102.json and a short summary on stdout.
"""
import argparse
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

STATE_PATH = os.path.join(ROOT, "data", "bots", "challenge-50-to-1000", "state.json")
LOG_PATH = os.path.join(ROOT, "data", "bots", "challenge-50-to-1000", "log.jsonl")
OUT_PATH = os.path.join(ROOT, "data", "challenge_trade_review_20270102.json")

FEE = 0.0010
SLIP_BPS = 0.3
SLIP = SLIP_BPS / 10000.0
BORROW_RATE_DAILY = 0.0003
FUNDING_RATE_ANNUAL = 0.08
BUCKET_SECONDS = 900


def ts(iso_text):
    return int(dt.datetime.strptime(iso_text, "%Y-%m-%dT%H:%M:%SZ")
               .replace(tzinfo=dt.timezone.utc).timestamp())


def iso(t):
    return dt.datetime.fromtimestamp(int(t), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_marks(state, symbol="BTC/USD"):
    """Group 5-minute marks into 15-minute sampled candles."""
    marks = list((state.get("price_history") or {}).get(symbol) or [])
    buckets = {}
    order = []
    for m in marks:
        try:
            t = int(m["ts"])
            p = float(m["p"])
        except (KeyError, TypeError, ValueError):
            continue
        if p <= 0:
            continue
        key = t // BUCKET_SECONDS * BUCKET_SECONDS
        b = buckets.get(key)
        if b is None:
            b = {"t": key, "o": p, "h": p, "l": p, "c": p, "samples": 0}
            buckets[key] = b
            order.append(key)
        else:
            b["h"] = max(b["h"], p)
            b["l"] = min(b["l"], p)
            b["c"] = p
        b["samples"] += 1
    return [buckets[k] for k in sorted(order)]


def sma_series(candles, period):
    out = {}
    closes = [c["c"] for c in candles]
    for i, c in enumerate(candles):
        if i + 1 >= period:
            out[c["t"]] = sum(closes[i + 1 - period:i + 1]) / period
    return out


def atr_series(candles, period=14):
    out = {}
    trs = []
    prev = None
    for c in candles:
        if prev is None:
            tr = c["h"] - c["l"]
        else:
            tr = max(c["h"] - c["l"], abs(c["h"] - prev), abs(c["l"] - prev))
        trs.append(tr)
        if len(trs) >= period:
            out[c["t"]] = sum(trs[-period:]) / period
        prev = c["c"]
    return out


def excursion_sign(side):
    return -1.0 if str(side).lower() == "short" else 1.0


def mfe_mae_rows(trade, candles, atr_map, entry_atr, stop_distance):
    """Per-candle MFE and MAE for a trade, in entry-ATR and in R.

    favourable price is the best price for the trade side; adverse is the worst.
    For a short: MFE = entry - low, MAE = high - entry. Mirror for a long.
    """
    entry = float(trade["entry_price"])
    start = ts(trade["entry_time"])
    end = ts(trade["exit_time"]) if trade.get("exit_time") else None
    side = str(trade.get("side") or "long").lower()
    sign = excursion_sign(side)
    rows = []
    best_fav = 0.0
    worst_adv = 0.0
    for c in candles:
        if c["t"] + BUCKET_SECONDS <= start:
            continue
        if end is not None and c["t"] >= end:
            break
        if side == "short":
            fav = entry - c["l"]
            adv = c["h"] - entry
        else:
            fav = c["h"] - entry
            adv = entry - c["l"]
        fav = max(fav, 0.0)
        adv = max(adv, 0.0)
        best_fav = max(best_fav, fav)
        worst_adv = max(worst_adv, adv)
        atr = float(entry_atr or 0.0)
        roll_atr = atr_map.get(c["t"]) or atr
        r = float(stop_distance or 0.0)
        rows.append({
            "t": iso(c["t"]), "open": round(c["o"], 2), "high": round(c["h"], 2),
            "low": round(c["l"], 2), "close": round(c["c"], 2),
            "mfe_atr": round(best_fav / atr, 4) if atr else None,
            "mae_atr": round(worst_adv / atr, 4) if atr else None,
            "mfe_roll_atr": round(best_fav / roll_atr, 4) if roll_atr else None,
            "mae_roll_atr": round(worst_adv / roll_atr, 4) if roll_atr else None,
            "mfe_r": round(best_fav / r, 4) if r else None,
            "mae_r": round(worst_adv / r, 4) if r else None,
            "best_fav": round(best_fav, 2), "worst_adv": round(worst_adv, 2),
            "side": side, "sign": sign,
        })
    return rows, best_fav, worst_adv


def fee_cover_price(side, entry):
    if str(side).lower() == "short":
        return entry * (1.0 - 2.0 * FEE)
    return entry * (1.0 + 2.0 * FEE)


def trade_costs(notional, borrowed, entry_ts, exit_ts):
    sec = max(0.0, exit_ts - entry_ts)
    borrow = notional * BORROW_RATE_DAILY * sec / 86400.0
    fund = borrowed * FUNDING_RATE_ANNUAL * sec / (365.0 * 86400.0)
    return borrow + fund


def pnl_for_exit(trade, exit_price, exit_ts, slip_exit=True, qty=None):
    """Net PnL for one exit leg or the whole trade, with fees and carry."""
    side = str(trade.get("side") or "long").lower()
    entry = float(trade["entry_price"])
    qty = float(trade["qty"] if qty is None else qty)
    entry_ts = ts(trade["entry_time"])
    fill = float(exit_price)
    if slip_exit:
        fill = fill * (1.0 + SLIP) if side == "short" else fill * (1.0 - SLIP)
    gross = qty * (entry - fill) if side == "short" else qty * (fill - entry)
    entry_fee = qty * entry * FEE
    exit_fee = qty * fill * FEE
    notional = qty * entry
    borrowed = max(0.0, notional - notional / 5.0)
    carry = trade_costs(notional, borrowed, entry_ts, exit_ts)
    return gross - entry_fee - exit_fee - carry


def simulate_plan(trade, candles, sma_maps, atr_map, plan):
    """Replay the trade's exit under one plan on the sampled candles.

    Stops are checked before the trend exit on each candle; after a favourable
    touch the stop is moved for later candles (no same-candle assumption).
    Returns dict with exit description, exit price, time and net PnL.
    """
    side = str(trade.get("side") or "long").lower()
    entry = float(trade["entry_price"])
    qty = float(trade["qty"])
    stop = float(trade["stop_price"])
    stop_dist = abs(entry - stop)
    entry_atr = stop_dist / 2.0
    start = ts(trade["entry_time"])
    end = ts(trade["exit_time"])
    tp_r = 1.0 if plan in ("partial_1r",) else None
    be_after_1r = plan in ("break_even_1r", "trail_atr_1r")
    trail_atr_mult = 1.0 if plan == "trail_atr_1r" else None
    structure = plan == "structure_target"
    fee_cover = fee_cover_price(side, entry)
    exit_ma = 5 if plan == "tighter_exit" else 10
    sma_map = sma_maps[str(exit_ma)]
    target = None
    if plan == "partial_1r":
        target = entry - stop_dist if side == "short" else entry + stop_dist
    if structure:
        # Next structure level: nearest confirmed past swing (2-bar pivot) or
        # recent extreme beyond entry that still clears the round-trip fees.
        prior = [c for c in candles if c["t"] + BUCKET_SECONDS <= start]
        candidates = []
        for i in range(2, len(prior) - 2):
            if side == "short":
                lo = prior[i]["l"]
                swing = lo < min(prior[i - 1]["l"], prior[i - 2]["l"], prior[i + 1]["l"], prior[i + 2]["l"])
                if swing:
                    candidates.append(lo)
            else:
                hi = prior[i]["h"]
                swing = hi > max(prior[i - 1]["h"], prior[i - 2]["h"], prior[i + 1]["h"], prior[i + 2]["h"])
                if swing:
                    candidates.append(hi)
        if side == "short":
            ok = [x for x in candidates if x <= fee_cover]
            if not ok:
                ok = [c["l"] for c in prior[-20:] if c["l"] <= fee_cover]
            if ok:
                target = max(ok)
        else:
            ok = [x for x in candidates if x >= fee_cover]
            if not ok:
                ok = [c["h"] for c in prior[-20:] if c["h"] >= fee_cover]
            if ok:
                target = min(ok)

    partial_done = False
    partial_pnl = 0.0
    partial_qty = 0.0
    best = entry
    armed = False
    cur_stop = stop
    for c in candles:
        if c["t"] + BUCKET_SECONDS <= start or c["t"] >= end:
            continue
        hi, lo, cl = c["h"], c["l"], c["c"]
        # Stop first (conservative).
        if side == "short":
            hit_stop = hi >= cur_stop
        else:
            hit_stop = lo <= cur_stop
        if hit_stop:
            ex_price = cur_stop
            remaining_qty = qty - partial_qty
            if partial_done:
                whole = partial_pnl + pnl_for_exit(trade, ex_price, c["t"], qty=remaining_qty)
                # the partial leg already paid its share of entry fee/carry;
                # entry fee allocation is in pnl_for_exit per qty, carry scales.
            else:
                whole = pnl_for_exit(trade, ex_price, c["t"])
            return {"plan": plan, "exit": "stop" if cur_stop == stop else "moved_stop",
                    "exit_price": round(ex_price, 2), "exit_time": iso(c["t"]),
                    "pnl": round(whole, 4),
                    "note": "partial at +1R" if partial_done else ""}
        # Partial target at +1R: sell half at target, remainder keeps running.
        if target is not None and not partial_done and plan == "partial_1r":
            touched = lo <= target if side == "short" else hi >= target
            if touched:
                # Fill at target (market touch), include exit fee and carry.
                half = qty / 2.0
                partial_qty = half
                partial_pnl = pnl_for_exit(trade, target, c["t"], slip_exit=False, qty=half)
                partial_done = True
                # after partial, move stop to fee-covering break-even for the runner
                cur_stop = fee_cover
                best = target
                armed = True
        elif target is not None and structure and not partial_done:
            touched = lo <= target if side == "short" else hi >= target
            if touched:
                # Fixed target exits the whole position (limit fill, fee charged).
                whole = pnl_for_exit(trade, target, c["t"], slip_exit=False)
                return {"plan": plan, "exit": "structure_target",
                        "exit_price": round(target, 2), "exit_time": iso(c["t"]),
                        "pnl": round(whole, 4)}
        # Track best favourable extreme and stop moves.
        if side == "short":
            best = min(best, lo)
            fav = entry - best
        else:
            best = max(best, hi)
            fav = best - entry
        if be_after_1r and not armed and fav >= stop_dist:
            armed = True
            cur_stop = fee_cover
        if trail_atr_mult and armed:
            atr = atr_map.get(c["t"]) or entry_atr
            if side == "short":
                cur_stop = min(cur_stop, best + trail_atr_mult * atr)
            else:
                cur_stop = max(cur_stop, best - trail_atr_mult * atr)
        # Tighter/current trend exit on candle close (fills at next candle open;
        # use current close as the paper bot does next-open approximation).
        ma = sma_map.get(c["t"])
        if ma is not None:
            broken = (cl > ma) if side == "short" else (cl < ma)
            if broken:
                # Current bot queued the exit at next candle open; use close of
                # the breaking candle as the exit reference (next open is close
                # to this and actual exit fills next open with slippage).
                remaining_qty = qty - partial_qty
                if partial_done:
                    whole = partial_pnl + pnl_for_exit(trade, cl, c["t"], qty=remaining_qty)
                else:
                    whole = pnl_for_exit(trade, cl, c["t"])
                return {"plan": plan, "exit": "trend_break",
                        "exit_price": round(cl, 2), "exit_time": iso(c["t"]),
                        "pnl": round(whole, 4),
                        "note": "partial at +1R" if partial_done else ""}
    # End of data fallback: last close.
    last = [c for c in candles if start <= c["t"] < end][-1]
    if partial_done:
        whole = partial_pnl + pnl_for_exit(trade, last["c"], end, qty=qty - partial_qty)
    else:
        whole = pnl_for_exit(trade, last["c"], end)
    return {"plan": plan, "exit": "end_of_data", "exit_price": round(last["c"], 2),
            "exit_time": iso(end), "pnl": round(whole, 4)}


def review(state_path=STATE_PATH, log_path=LOG_PATH):
    state = json.load(open(state_path, encoding="utf-8"))
    candles = load_marks(state)
    sma5 = sma_series(candles, 5)
    sma10 = sma_series(candles, 10)
    atr14 = atr_series(candles, 14)
    trades = list(state.get("trades") or [])
    out = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "state price_history 5-minute marks grouped to 15-minute candles",
        "caveat": "Highs and lows come from 5-minute marks, not full tick wicks; true extremes can be larger.",
        "closed_trades": [],
        "totals": {},
    }
    actual_total = 0.0
    plan_totals = {}
    for idx, tr in enumerate(trades, 1):
        entry = float(tr["entry_price"])
        stop = float(tr["stop_price"])
        stop_dist = abs(entry - stop)
        entry_atr = stop_dist / 2.0
        rows, best_fav, worst_adv = mfe_mae_rows(tr, candles, atr14, entry_atr, stop_dist)
        side = str(tr.get("side") or "long").lower()
        realised_move = (entry - float(tr["exit_price"])) if side == "short" else (float(tr["exit_price"]) - entry)
        giveback = max(0.0, best_fav - realised_move)
        # How far price ran back against the exit before the exit was hit:
        # the adverse move from the best favourable price to the exit price.
        run_against_exit = max(0.0, best_fav - max(realised_move, 0.0))
        plan_results = {}
        for plan in ("baseline", "tighter_exit", "break_even_1r", "trail_atr_1r",
                     "partial_1r", "structure_target"):
            res = simulate_plan(tr, candles, {"5": sma5, "10": sma10}, atr14, plan)
            plan_results[plan] = res
            plan_totals[plan] = plan_totals.get(plan, 0.0) + float(res["pnl"])
        actual_pnl = float(tr["pnl"])
        actual_total += actual_pnl
        out["closed_trades"].append({
            "number": idx, "side": side, "qty": tr["qty"],
            "entry_time": tr["entry_time"], "exit_time": tr["exit_time"],
            "entry_price": entry, "exit_price": tr["exit_price"],
            "stop_price": stop, "stop_distance": stop_dist, "entry_atr": entry_atr,
            "risk_amount": tr.get("risk_amount"), "pnl": actual_pnl,
            "exit_kind": tr.get("exit_kind"),
            "mfe_price": round(best_fav, 3), "mae_price": round(worst_adv, 3),
            "mfe_atr": round(best_fav / entry_atr, 4), "mae_atr": round(worst_adv / entry_atr, 4),
            "mfe_r": round(best_fav / stop_dist, 4), "mae_r": round(worst_adv / stop_dist, 4),
            "realised_move": round(realised_move, 3),
            "giveback": round(giveback, 3),
            "giveback_atr": round(giveback / entry_atr, 4),
            "giveback_r": round(giveback / stop_dist, 4),
            "run_against_exit": round(run_against_exit, 3),
            "run_against_exit_atr": round(run_against_exit / entry_atr, 4),
            "run_against_exit_r": round(run_against_exit / stop_dist, 4),
            "candles": rows, "plans": plan_results,
        })
    out["totals"] = {
        "closed_trades": len(trades), "actual_pnl": round(actual_total, 4),
        "plans": {k: round(v, 4) for k, v in plan_totals.items()},
        "plan_delta_vs_actual": {k: round(v - actual_total, 4) for k, v in plan_totals.items()},
        "plan_delta_vs_baseline": {k: round(v - plan_totals.get("baseline", 0.0), 4)
                                    for k, v in plan_totals.items()},
    }
    # Current open trade (not closed): path so far for context.
    pos = (state.get("positions") or {}).get("BTC/USD")
    if pos:
        rows, best_fav, worst_adv = mfe_mae_rows(
            {"side": pos["side"], "entry_price": pos["entry_price"],
             "entry_time": pos["entry_time"], "stop_price": pos["stop_price"]},
            candles, atr14, abs(pos["entry_price"] - pos["stop_price"]) / 2.0,
            abs(pos["entry_price"] - pos["stop_price"]))
        out["open_trade"] = {
            "side": pos["side"], "entry_time": pos["entry_time"],
            "entry_price": pos["entry_price"], "stop_price": pos["stop_price"],
            "last_price": pos.get("last_price"), "mfe_atr": round(best_fav / (abs(pos["entry_price"] - pos["stop_price"]) / 2.0), 4),
            "mae_atr": round(worst_adv / (abs(pos["entry_price"] - pos["stop_price"]) / 2.0), 4),
            "mfe_r": round(best_fav / abs(pos["entry_price"] - pos["stop_price"]), 4),
            "mae_r": round(worst_adv / abs(pos["entry_price"] - pos["stop_price"]), 4),
            "candles": rows,
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default=STATE_PATH)
    ap.add_argument("--log", default=LOG_PATH)
    ap.add_argument("--out", default=OUT_PATH)
    args = ap.parse_args()
    out = review(args.state, args.log)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print(json.dumps(out["totals"], indent=2))
    for tr in out["closed_trades"]:
        print(f"trade {tr['number']} {tr['side']} pnl {tr['pnl']:.4f} "
              f"MFE {tr['mfe_atr']:.2f} ATR / {tr['mfe_r']:.2f} R "
              f"MAE {tr['mae_atr']:.2f} ATR / {tr['mae_r']:.2f} R "
              f"giveback {tr['giveback_r']:.2f} R")
        for k, v in tr["plans"].items():
            print(f"  {k}: {v['exit']} @ {v['exit_price']} pnl {v['pnl']:.4f}")


if __name__ == "__main__":
    main()
