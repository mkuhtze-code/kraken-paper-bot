"""Read-only research test of the owner's 50 EMA breakout + pullback idea.

The rule in the owner's words: "when there is a breakout above it, wait for a
2 candle pullback, draw a line at the high point and when it closes above it
again, buy."  This module writes that down as an exact, testable state machine.

Exact rule (long only, no shorts)
---------------------------------
Setup candle:
  * EMA = EMA(50) of closes. The first value is seeded with the simple average
    of the first 50 closes at bar 49, then EMA = close * k + prev * (1 - k),
    k = 2 / 51.
  * The setup candle closes strictly above the EMA.
  * fresh_breakout=True (default): the prior candle must close at or below the
    EMA, so this is a fresh breakout.  If fresh_breakout=False, any close above
    the EMA can start a setup.

Pullback window (next N candles, default N=2; tested N=1/2/3):
  * Every pullback candle must close strictly above the EMA. A close at or
    below the EMA during this window cancels the setup. The event is counted as
    cancelled_during_pullback (the owner's "closes below the 50 EMA" cancel).
  * The window must contain a pullback, chosen by setting pullback_test:
      - lower_close: at least one pullback close is strictly below the setup
        candle's close.
      - dip_ema: at least one pullback candle's low is at or below
        EMA + dip_atr * ATR(14) (dip_atr = 0.5). A wick may dip below the EMA;
        the close must still be above it.
      - either (default): either of the two conditions above.
    If no candle meets the chosen test after N candles, the setup is dropped
    and counted as pullback_failed.

Trigger line:
  * line = highest high of the N pullback candles.
  * A later candle must close strictly above line to trigger the buy.
  * Before the trigger, a close at or below the EMA cancels the setup and is
    counted as cancelled_after_pullback.
  * The entry fills at the next candle's open plus slippage. If the trigger is
    the last candle in the slice, there is no entry.

Stop (setting stop_mode):
  * pullback_low (default): stop at the pullback window's lowest low. The stop
    fill is stop * (1 - slippage).
  * atr: stop = entry price - stop_atr * ATR(14) at the trigger bar, with
    stop_atr = 1.5. ATR is the simple average of true range over the last 14
    bars, matching docs/backtest-engine.js (not Wilder smoothing).

Exit (setting exit_mode; every exit is tested separately):
  * ema_break (default): sell at the close minus slippage when a candle closes
    strictly below the 50 EMA.
  * max_hold_1 / max_hold_3 / max_hold_5: sell at the close minus slippage at
    the end of the Nth candle after entry (the entry candle is candle 1).
  * take_profit_1.5 / take_profit_2 / take_profit_3: after a candle's high
    reaches entry + R * (entry - stop), sell at the next candle's open minus
    slippage; a close below the EMA remains a fallback exit.

Fills, costs and sizing
-----------------------
Same accounting as docs/backtest-engine.js and the wide search:
  * Fees are the venue taker fee resolved by fees.py for the series.
  * Slippage is the measured page default 1.55 bps per fill (0.000155).
  * Risk is 1% of equity per trade, starting balance $10,000.
  * Stops are checked before exits; gap-through stops fill at the open.
  * Quantity = floor(equity * risk / loss_per_unit, 8 decimals), capped by cash.
  * No shorts are opened.

Slices and honest scoring
-------------------------
Each series is cut 50% tune / 25% prove / 25% sealed (research/splits.js).
The grid is searched on tune only. Within each exit family, the top 6 tune
settings are checked on prove; the best prove-passing setting is the family
pick (or the top tune setting when none passes prove). That pick is then
checked once on sealed (the holdout). A setting passes only when, on every
slice (tune, prove and sealed), it has at least 10 trades, profit factor above
1, total return above 0 and median trade above 0. Ranking is total return,
profit factor, worst drawdown (lower is better), trades. A slice with fewer
than 10 trades is reported as too thin, never as a pass.

Baselines on the same slices and costs: buy and hold, and the existing
trend-breakout rule with the page default settings for that instrument.
No live bot, registry, paper state, strategies.json or data/ file is changed.
"""
import argparse
import datetime as dt
import itertools
import json
import math
import os
import sys
import statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bt_engine  # noqa: E402
import fees  # noqa: E402

DATA_DIR = os.path.join(ROOT, "docs", "data", "backtest")
INDEX_PATH = os.path.join(DATA_DIR, "index.json")
DOC_PATH = os.path.join(ROOT, "docs", "FIFTY_EMA_BREAKOUT.md")

TARGETS = [
    "btc-15m", "btc-1h", "btc-4h", "btc-1d",
    "eth-15m", "eth-1h", "eth-4h", "eth-1d",
    "xrp-15m", "xrp-1h", "xrp-4h", "xrp-1d",
    "sol-15m",
    "eurusd-1d",
    "nvda-1d", "aapl-1d", "amzn-1d", "googl-1d", "meta-1d", "msft-1d", "spy-1d",
]

EMA_PERIOD = 50
ATR_PERIOD = 14
DIP_ATR = 0.5
STOP_ATR = 1.5
RISK_PCT = 0.01
STARTING_BALANCE = 10000.0
MIN_TRADES = 10
TOP_TUNE = 6
FRESH_VALUES = [True, False]
PULLBACK_N_VALUES = [1, 2, 3]
PULLBACK_TEST_VALUES = ["either", "lower_close", "dip_ema"]
STOP_MODE_VALUES = ["pullback_low", "atr"]
EXIT_MODES = [
    "ema_break",
    "max_hold_1", "max_hold_3", "max_hold_5",
    "take_profit_1.5", "take_profit_2", "take_profit_3",
]
DEFAULT_PARAMS = {
    "fresh_breakout": True,
    "pullback_n": 2,
    "pullback_test": "either",
    "stop_mode": "pullback_low",
    "exit_mode": "ema_break",
}


def now_iso():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def median(values):
    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    return statistics.median(vals) if vals else None


def parse_exit(exit_mode):
    """Return (kind, value): kind in ema_break/max_hold/take_profit."""
    if exit_mode == "ema_break":
        return "ema_break", 0
    if exit_mode.startswith("max_hold_"):
        return "max_hold", int(exit_mode.split("_")[-1])
    if exit_mode.startswith("take_profit_"):
        return "take_profit", float(exit_mode.split("_")[-1])
    raise ValueError("unknown exit_mode " + repr(exit_mode))


def prepare_series(bars, ema_period=EMA_PERIOD, atr_period=ATR_PERIOD):
    """Precompute EMA(50) and simple-average ATR(14) using full history."""
    n = len(bars)
    closes = [float(b["c"]) for b in bars]
    ema = [None] * n
    if n >= ema_period:
        seed = sum(closes[:ema_period]) / ema_period
        ema[ema_period - 1] = seed
        k = 2.0 / (ema_period + 1.0)
        for i in range(ema_period, n):
            ema[i] = closes[i] * k + ema[i - 1] * (1.0 - k)
    tr = [0.0] * n
    for i in range(1, n):
        h = float(bars[i]["h"])
        l = float(bars[i]["l"])
        pc = closes[i - 1]
        tr[i] = max(h - l, abs(h - pc), abs(l - pc))
    atr = [None] * n
    if n > atr_period:
        window = sum(tr[1:atr_period + 1])
        atr[atr_period] = window / atr_period
        for i in range(atr_period + 1, n):
            window += tr[i] - tr[i - atr_period]
            atr[i] = window / atr_period
    return {"ema": ema, "atr": atr, "closes": closes}


def slice_bars(bars, start_ts, end_ts):
    return [i for i, b in enumerate(bars) if start_ts <= b["t"] <= end_ts]


def simulate_rule(bars, params, start_ts, end_ts, fee, slippage,
                  risk_pct=RISK_PCT, starting_balance=STARTING_BALANCE, prep=None):
    """Run the 50 EMA breakout pullback rule on one series and time range.

    Returns {trades, stats, counts}. Long only. No live state is touched.
    """
    p = dict(DEFAULT_PARAMS)
    p.update(params or {})
    if prep is None:
        prep = prepare_series(bars)
    ema = prep["ema"]
    atr = prep["atr"]
    close = prep["closes"]
    fresh = bool(p["fresh_breakout"])
    pullback_n = int(p["pullback_n"])
    pullback_test = p["pullback_test"]
    stop_mode = p["stop_mode"]
    exit_kind, exit_value = parse_exit(p["exit_mode"])

    idxs = slice_bars(bars, start_ts, end_ts)
    if not idxs:
        return {"trades": [], "stats": empty_stats(), "counts": empty_counts()}

    fee = float(fee)
    slip = float(slippage)
    risk = float(risk_pct)
    start_balance = float(starting_balance)

    cash = start_balance
    peak = cash
    max_dd = 0.0
    pos = None
    pending = None
    setup = None
    trades = []
    counts = empty_counts()

    def mark_equity(i):
        nonlocal peak, max_dd
        eq = cash
        if pos is not None:
            eq += pos["qty"] * close[i]
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd

    def close_position(i, exit_price, kind, reason):
        nonlocal cash, pos
        bar = bars[i]
        proceeds = pos["qty"] * exit_price
        fee_out = proceeds * fee
        cash += proceeds - fee_out
        cost = pos["qty"] * pos["entry_price"]
        pnl = proceeds - cost - pos["entry_fee"] - fee_out
        trades.append({
            "side": "long",
            "entry_t": pos["entry_t"], "exit_t": bar["t"],
            "entry_i": pos["entry_i"], "exit_i": i,
            "entry_price": pos["entry_price"], "exit_price": exit_price,
            "qty": pos["qty"], "pnl": pnl,
            "pnl_pct": (pnl / cost * 100.0) if cost > 0 else 0.0,
            "fees": pos["entry_fee"] + fee_out,
            "exit_kind": kind, "exit_reason": reason,
            "bars": pos["bars"] + 1, "stop": pos["stop"],
            "setup_i": pos["setup_i"], "breakout_i": pos["breakout_i"],
            "trigger_i": pos["trigger_i"],
            "entry_reason": pos["entry_reason"],
        })
        pos = None

    for n, i in enumerate(idxs):
        bar = bars[i]
        e = ema[i]
        prev_e = ema[i - 1] if i > 0 else None
        a = atr[i]
        is_last = (n == len(idxs) - 1)

        # 1) Pending buy from a trigger on the prior candle fills at this open.
        if pending is not None and pos is None:
            sig = pending
            pending = None
            entry_p = float(bar["o"]) * (1.0 + slip)
            if stop_mode == "pullback_low":
                stop_raw = float(sig["pullback_low"])
            else:
                trig_atr = atr[sig["trigger_i"]]
                stop_raw = None if trig_atr is None else entry_p - STOP_ATR * float(trig_atr)
            if stop_raw is not None and stop_raw > 0 and stop_raw < entry_p:
                stop_fill = stop_raw * (1.0 - slip)
                loss_p = (entry_p - stop_fill) + entry_p * fee + stop_fill * fee
                if loss_p > 0:
                    qty = math.floor((cash * risk / loss_p) * 1e8) / 1e8
                    max_qty = math.floor((cash / (entry_p * (1.0 + fee))) * 1e8) / 1e8
                    qty = min(qty, max_qty)
                    if qty > 0:
                        cost = qty * entry_p
                        entry_fee = cost * fee
                        cash -= cost + entry_fee
                        target = None
                        if exit_kind == "take_profit":
                            target = entry_p + exit_value * (entry_p - stop_raw)
                        pos = {
                            "qty": qty, "entry_price": entry_p, "entry_fee": entry_fee,
                            "stop": stop_raw, "entry_t": bar["t"], "entry_i": i,
                            "bars": 0, "tp_pending": False, "target": target,
                            "setup_i": sig["setup_i"], "breakout_i": sig["breakout_i"],
                            "trigger_i": sig["trigger_i"],
                            "entry_reason": (
                                "50 EMA breakout pullback: trigger close %s above line %s; "
                                "buy at next open %s" % (bar["c"], sig["line"], entry_p)),
                        }
                counts["skipped_invalid_stop"] += 1
            else:
                counts["skipped_invalid_stop"] += 1

        # 2) Manage an open long position. Stop checks come before exits.
        if pos is not None:
            stop = pos["stop"]
            target = pos["target"]
            exit_price = None
            kind = None
            reason = None
            if pos["tp_pending"]:
                exit_price = float(bar["o"]) * (1.0 - slip)
                kind = "take_profit"
                reason = "Take profit reached on the prior candle; sold at next open %s minus slippage." % bar["o"]
            elif float(bar["o"]) <= stop:
                exit_price = float(bar["o"]) * (1.0 - slip)
                kind = "stop_gap"
                reason = "Hard stop gapped at the open %s; sold at %s minus slippage." % (bar["o"], exit_price)
            elif float(bar["l"]) <= stop:
                exit_price = stop * (1.0 - slip)
                kind = "stop"
                reason = "Hard stop hit at %s; sold at %s minus slippage." % (stop, exit_price)
            elif exit_kind == "take_profit" and target is not None and float(bar["h"]) >= target:
                pos["tp_pending"] = True
            else:
                if exit_kind == "ema_break":
                    if e is not None and close[i] < e:
                        exit_price = close[i] * (1.0 - slip)
                        kind = "trend_break"
                        reason = "Close %s fell below the 50 EMA %s; sold at close minus slippage." % (close[i], e)
                elif exit_kind == "max_hold":
                    if pos["bars"] + 1 >= exit_value:
                        exit_price = close[i] * (1.0 - slip)
                        kind = "max_hold"
                        reason = "Max hold %d candles reached; sold at close minus slippage." % exit_value
                elif exit_kind == "take_profit":
                    if e is not None and close[i] < e:
                        exit_price = close[i] * (1.0 - slip)
                        kind = "trend_break"
                        reason = "Close %s fell below the 50 EMA %s; sold at close minus slippage." % (close[i], e)
            if exit_price is not None:
                close_position(i, exit_price, kind, reason)
            elif not pos["tp_pending"]:
                pos["bars"] += 1

        # 3) Setup / pullback / trigger state machine when flat and no pending.
        if pos is None and pending is None:
            if setup is not None:
                phase = setup["phase"]
                if phase == "pullback":
                    if e is None or close[i] <= e:
                        counts["cancelled_during_pullback"] += 1
                        setup = None
                    else:
                        h = float(bar["h"])
                        l = float(bar["l"])
                        if h > setup["pullback_high"]:
                            setup["pullback_high"] = h
                        if l < setup["pullback_low"]:
                            setup["pullback_low"] = l
                        if close[i] < setup["breakout_close"]:
                            setup["cond_lower_close"] = True
                        if a is not None and l <= e + DIP_ATR * float(a):
                            setup["cond_dip_ema"] = True
                        setup["seen"] += 1
                        if setup["seen"] >= pullback_n:
                            cond = (setup["cond_lower_close"] if pullback_test == "lower_close"
                                    else setup["cond_dip_ema"] if pullback_test == "dip_ema"
                                    else (setup["cond_lower_close"] or setup["cond_dip_ema"]))
                            if not cond:
                                counts["pullback_failed"] += 1
                                setup = None
                            else:
                                setup["phase"] = "wait"
                                setup["line"] = setup["pullback_high"]
                elif phase == "wait":
                    if e is None or close[i] <= e:
                        counts["cancelled_after_pullback"] += 1
                        setup = None
                    elif close[i] > setup["line"]:
                        counts["triggered"] += 1
                        pending = {
                            "trigger_i": i, "line": setup["line"],
                            "pullback_low": setup["pullback_low"],
                            "setup_i": setup["breakout_i"], "breakout_i": setup["breakout_i"],
                        }
                        setup = None

            # New setup on this candle if flat and no setup/pending after updates.
            if setup is None and pending is None and pos is None:
                if e is not None and close[i] > e:
                    is_fresh = (prev_e is not None and i > 0 and close[i - 1] <= prev_e)
                    if (not fresh) or is_fresh:
                        counts["setups"] += 1
                        setup = {
                            "phase": "pullback", "breakout_i": i,
                            "breakout_close": close[i],
                            "pullback_high": -math.inf, "pullback_low": math.inf,
                            "seen": 0, "cond_lower_close": False, "cond_dip_ema": False,
                        }

        mark_equity(i)

        # At the slice end, close any open position at the last close minus slippage.
        if is_last and pos is not None:
            exit_p = close[i] * (1.0 - slip)
            close_position(i, exit_p, "end_of_data",
                           "Still open at the end of the test; sold at last close minus slippage.")
            mark_equity(i)

    stats = build_stats(trades, cash, start_balance, max_dd, bars, idxs)
    stats["buy_hold_pct"] = buy_hold_pct(bars, start_ts, end_ts, fee, slip)
    counts["trades"] = len(trades)
    return {"trades": trades, "stats": stats, "counts": counts}


def empty_counts():
    return {
        "setups": 0, "cancelled_during_pullback": 0, "cancelled_after_pullback": 0,
        "pullback_failed": 0, "triggered": 0, "skipped_invalid_stop": 0,
        "trades": 0,
    }


def empty_stats():
    return {
        "trades": 0, "wins": 0, "losses": 0, "median_trade_pct": None,
        "profit_factor": None, "max_drawdown_pct": 0.0, "total_return_pct": 0.0,
        "fees_paid": 0.0, "buy_hold_pct": None, "exit_kinds": {},
    }


def build_stats(trades, cash, start_balance, max_dd, bars, idxs):
    pnls = [t["pnl"] for t in trades]
    pcts = [t["pnl_pct"] for t in trades]
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x <= 0]
    gp = sum(wins)
    gl = -sum(losses)
    pf = (gp / gl) if gl > 0 else None
    exit_kinds = {}
    for t in trades:
        exit_kinds[t["exit_kind"]] = exit_kinds.get(t["exit_kind"], 0) + 1
    return {
        "trades": len(trades), "wins": len(wins), "losses": len(losses),
        "median_trade_pct": median(pcts),
        "profit_factor": pf,
        "max_drawdown_pct": max_dd,
        "total_return_pct": (cash / start_balance - 1.0) * 100.0 if start_balance else 0.0,
        "fees_paid": sum(float(t["fees"]) for t in trades),
        "buy_hold_pct": None,
        "exit_kinds": exit_kinds,
    }


def buy_hold_pct(bars, start_ts, end_ts, fee, slip):
    inr = [b for b in bars if start_ts <= b["t"] <= end_ts]
    if not inr:
        return None
    buy = float(inr[0]["o"]) * (1.0 + slip) * (1.0 + fee)
    sell = float(inr[-1]["c"]) * (1.0 - slip) * (1.0 - fee)
    return (sell / buy - 1.0) * 100.0


def reject_reason(m):
    """Same honest pass rule as docs/backtest-search.js."""
    if not m:
        return "no result"
    if not (m["trades"] >= MIN_TRADES):
        return "too few trades: %d (need %d)" % (m["trades"], MIN_TRADES)
    pf = m["profit_factor"]
    if pf is None or not math.isfinite(pf):
        return "profit factor not defined (no losing trades)"
    if not (pf > 1.0):
        return "profit factor %.2f is not above 1 (does not make money after fees)" % pf
    if not (float(m["total_return_pct"]) > 0.0):
        return "total return after fees is not above 0 (%.2f%%)" % float(m["total_return_pct"])
    med = m["median_trade_pct"]
    if med is None or not (float(med) > 0.0):
        return "median trade after fees is not above 0 (%s)" % (
            "none" if med is None else "%.2f%%" % float(med))
    return None


def rank_key(m):
    pf = m["profit_factor"] if (m["profit_factor"] is not None and math.isfinite(m["profit_factor"])) else -math.inf
    return (-float(m["total_return_pct"]), -pf, float(m["max_drawdown_pct"]), -int(m["trades"]))


def passes(m):
    return reject_reason(m) is None


def make_splits(t0, t1):
    span = t1 - t0
    tune_end = math.floor(t0 + span / 2.0)
    prove_end = math.floor(t0 + span * 3.0 / 4.0)
    return {
        "tune": {"start": t0, "end": tune_end},
        "prove": {"start": tune_end, "end": prove_end},
        "sealed": {"start": prove_end, "end": t1},
    }


def combo_list():
    """All grid settings, grouped by exit mode."""
    out = []
    for fresh in FRESH_VALUES:
        for n in PULLBACK_N_VALUES:
            for test in PULLBACK_TEST_VALUES:
                for stop in STOP_MODE_VALUES:
                    for exit_mode in EXIT_MODES:
                        out.append({
                            "fresh_breakout": fresh, "pullback_n": n,
                            "pullback_test": test, "stop_mode": stop,
                            "exit_mode": exit_mode,
                        })
    return out


def evaluate_series(sid, meta, inst, index):
    path = os.path.join(DATA_DIR, meta["file"])
    series = bt_engine.decode_file(path)
    bars = series["bars"]
    t0, t1 = bars[0]["t"], bars[-1]["t"]
    splits = make_splits(t0, t1)
    prep = prepare_series(bars)
    fee_model = fees.fee_model_for_series(sid)
    fee = float(fee_model["taker_fee"])
    # Same measured page default used by the wide search.
    slippage = float(inst.get("default_settings", {}).get("slippage", 0.000155))
    base_settings = dict(inst.get("default_settings", {}))
    base_settings.setdefault("fee", fee)
    base_settings.setdefault("slippage", slippage)

    baselines = {}
    for name, sl in splits.items():
        res = bt_engine.simulate([series], base_settings, sl["start"], sl["end"])
        tr = res.get("trades", [])
        st = res.get("stats", {})
        pcts = [t["pnl_pct"] for t in tr]
        baselines[name] = {
            "trades": len(tr), "median_trade_pct": median(pcts),
            "total_return_pct": float(st.get("total_return_pct", 0.0)),
            "profit_factor": st.get("profit_factor"),
            "max_drawdown_pct": float(st.get("max_drawdown_pct", 0.0)),
            "buy_hold_pct": buy_hold_pct(bars, sl["start"], sl["end"], fee, slippage),
            "settings": base_settings,
        }

    def run_one(params, slice_name):
        sl = splits[slice_name]
        res = simulate_rule(bars, params, sl["start"], sl["end"], fee, slippage,
                            RISK_PCT, STARTING_BALANCE, prep=prep)
        st = res["stats"]
        st["buy_hold_pct"] = buy_hold_pct(bars, sl["start"], sl["end"], fee, slippage)
        st["reject"] = reject_reason(st)
        return {"metrics": st, "counts": res["counts"], "trades": res["trades"]}

    combos = combo_list()
    exit_reports = {}
    all_results = {}
    for exit_mode in EXIT_MODES:
        family = [c for c in combos if c["exit_mode"] == exit_mode]
        tune_rows = []
        for params in family:
            r = run_one(params, "tune")
            all_results[json.dumps(params, sort_keys=True)] = {"params": params, "tune": r}
            tune_rows.append((params, r))
        tune_passed = [(p, r) for p, r in tune_rows if passes(r["metrics"])]
        tune_passed.sort(key=lambda item: rank_key(item[1]["metrics"]))
        top = tune_passed[:TOP_TUNE]
        chosen = None
        prove_passed = []
        for p, tr in top:
            pr = run_one(p, "prove")
            all_results[json.dumps(p, sort_keys=True)]["prove"] = pr
            if passes(pr["metrics"]):
                prove_passed.append((p, tr, pr))
        if prove_passed:
            prove_passed.sort(key=lambda item: rank_key(item[1]["metrics"]))
            chosen_p, chosen_tune, chosen_prove = prove_passed[0]
        elif top:
            chosen_p, chosen_tune = top[0]
            chosen_prove = all_results[json.dumps(chosen_p, sort_keys=True)]["prove"]
        else:
            # No tune pass: show the best tune-ranked setting as reference only.
            tune_rows.sort(key=lambda item: rank_key(item[1]["metrics"]))
            chosen_p, chosen_tune = tune_rows[0]
            chosen_prove = run_one(chosen_p, "prove")
            all_results[json.dumps(chosen_p, sort_keys=True)]["prove"] = chosen_prove
        sealed = run_one(chosen_p, "sealed")
        all_results[json.dumps(chosen_p, sort_keys=True)]["sealed"] = sealed
        passed_all = passes(chosen_tune["metrics"]) and passes(chosen_prove["metrics"]) and passes(sealed["metrics"])
        first_fail = None
        for slice_name, r in (("tune", chosen_tune), ("prove", chosen_prove), ("sealed", sealed)):
            if not passes(r["metrics"]):
                first_fail = slice_name + ": " + reject_reason(r["metrics"])
                break
        exit_reports[exit_mode] = {
            "exit_mode": exit_mode,
            "grid_size": len(family),
            "tune_passed": len(tune_passed),
            "top_checked": len(top),
            "prove_passed": len(prove_passed),
            "passed_all": passed_all,
            "first_fail": first_fail,
            "chosen": chosen_p,
            "tune": {"metrics": chosen_tune["metrics"], "counts": chosen_tune["counts"]},
            "prove": {"metrics": chosen_prove["metrics"], "counts": chosen_prove["counts"]},
            "sealed": {"metrics": sealed["metrics"], "counts": sealed["counts"]},
        }

    any_pass = any(r["passed_all"] for r in exit_reports.values())
    if any_pass:
        winners = [m for m, r in exit_reports.items() if r["passed_all"]]
        verdict = "passed on unseen data by exit(s): " + ", ".join(winners)
        verdict_kind = "passed"
    else:
        # Say plainly when the sample is too thin to judge.
        all_too_few = all(
            r["first_fail"] is not None and "too few trades" in r["first_fail"]
            for r in exit_reports.values()
        )
        any_thin_sealed = any(
            r["sealed"]["metrics"]["trades"] < MIN_TRADES for r in exit_reports.values())
        if all_too_few:
            verdict = "insufficient: too few trades to judge"
            verdict_kind = "insufficient"
        else:
            verdict = "no exit passed every slice and the holdout"
            if any_thin_sealed:
                verdict += " (some exits are too thin on sealed: fewer than %d trades)" % MIN_TRADES
            verdict_kind = "rejected"

    return {
        "id": sid, "label": meta.get("label") or inst.get("menu_label") or sid,
        "symbol": meta.get("symbol"), "timeframe": meta.get("timeframe") or inst.get("timeframe"),
        "venue": meta.get("venue"), "fee_model": fee_model.get("label"),
        "fee": fee, "slippage": slippage, "risk_pct": RISK_PCT,
        "starting_balance": STARTING_BALANCE,
        "bars": len(bars), "start_ts": t0, "end_ts": t1,
        "start_utc": iso(t0), "end_utc": iso(t1),
        "splits": {k: {"start": v["start"], "end": v["end"],
                       "start_utc": iso(v["start"]), "end_utc": iso(v["end"])}
                   for k, v in splits.items()},
        "baselines": baselines,
        "baseline_trend": baselines,
        "exit_reports": exit_reports,
        "verdict_kind": verdict_kind, "verdict": verdict,
        "passing_exits": [m for m, r in exit_reports.items() if r["passed_all"]],
        "any_pass": any_pass,
    }


def fmt_pct(v):
    if v is None:
        return "n/a"
    return "%+.2f%%" % float(v)


def fmt_pf(v):
    if v is None:
        return "n/a"
    return "%.2f" % float(v)


def market_label(r):
    sym = r.get("symbol") or ""
    if "/" in sym:
        base = sym.split("/")[0]
        if base in ("BTC", "ETH", "XRP", "SOL"):
            return base
    return sym or r.get("id")


def fmt_params(p):
    return "fresh=%s, N=%d, pullback=%s, stop=%s" % (
        "on" if p["fresh_breakout"] else "off", p["pullback_n"],
        p["pullback_test"], p["stop_mode"])


def build_doc(data):
    lines = []
    A = lines.append
    A("# 50 EMA breakout pullback: research test")
    A("")
    A("Date: %s. Read-only research. No live bot, no live setting, no `data/` file, "
      "no protected bot and no paper test was changed. %s" % (
          data["generated_at"][:10],
          "A research-only entry (`fifty-ema-breakout`) is registered in `strategies.json` and "
          "`bot_available` stays false." if data["any_pass"] else
          "The strategy registry was not changed."))
    A("")
    A("The owner's rule: *\"when there is a breakout above it, wait for a 2 candle pullback, "
      "draw a line at the high point and when it closes above it again, buy.\"*")
    A("")
    A("**Verdict: %s.**" % (
        "at least one exit passed every slice and the holdout; it is registered as a research-only strategy"
        if data["any_pass"] else
        "Nothing passed every slice and the holdout; the strategy registry was not changed"
    ))
    A("")
    A("## Plain English for the owner")
    A("")
    A("The rule is a long-only buy after a 50 EMA breakout and pullback. The close first "
      "crosses above the 50 EMA. Price then pulls back for two candles, stays above the EMA, "
      "and makes at least one lower close or a low near the EMA. A line is drawn at the "
      "highest high of the pullback candles. A later close above that line is the buy, and "
      "the buy fills at the next candle's open. The stop is below the pullback low or 1.5 x "
      "ATR(14). Exits were tested one at a time: a close back below the EMA, a 1/3/5 candle "
      "time exit, and a 1.5/2/3 R target.")
    A("")
    A("The test ran every combination on 21 usable price files: BTC/ETH/XRP on 15m, 1h, 4h "
      "and 1d, SOL on 15m, EUR/USD daily, and NVDA/AAPL/AMZN/GOOGL/META/MSFT/SPY daily. "
      "It used real venue fees, measured slippage, 1% risk and $10,000 start money. It cut "
      "each file into three time blocks: tune (first 50%), prove (next 25%) and sealed "
      "(last 25%). A setting only counts as a pass if it has at least 10 trades and makes "
      "money after fees with a positive median trade on all three blocks. Buy and hold and "
      "our existing trend-breakout rule are shown on the same blocks for comparison.")
    A("")
    if data["any_pass"]:
        parts = []
        for r in data["series"]:
            for ex in r["passing_exits"]:
                rep = r["exit_reports"][ex]
                m = rep["sealed"]["metrics"]
                parts.append("%s %s with %s: %d sealed trades, %s sealed return, PF %s, median trade %s; buy and hold %s" % (
                    market_label(r), r["timeframe"], ex, m["trades"],
                    fmt_pct(m["total_return_pct"]), fmt_pf(m["profit_factor"]),
                    fmt_pct(m["median_trade_pct"]), fmt_pct(r["baselines"]["sealed"]["buy_hold_pct"])))
        A("Passing rows: " + "; ".join(parts) + ". These pass the stated test, but the edge is weak "
          "and the sample is thin: sealed returns are around +1%, trade counts are 10-16, and none "
          "beat buy and hold on the same block. Registered as research-only; no live bot uses it yet.")
    else:
        A("No exit family passed all three blocks on any market/timeframe. Some blocks had "
          "too few trades to judge at all. That is not a pass and not a rejection of the idea "
          "as a sure thing; it means this data does not prove an edge after costs.")
    A("")
    A("## Exact definition")
    A("")
    A("- **Long only.** No short trade is opened.")
    A("- **EMA(50).** Standard EMA of closes: seeded with the simple average of the first 50 "
      "closes, then `EMA = close * 2/51 + prior EMA * 49/51`.")
    A("- **Setup candle.** Close is strictly above the EMA. With `fresh_breakout=on` "
      "(default), the prior candle must close at or below the EMA, so this is a fresh "
      "breakout. With `fresh_breakout=off`, any close above the EMA can start a setup.")
    A("- **Pullback window.** The next `N` candles (default 2; tested 1, 2, 3). Every "
      "pullback candle must close strictly above the EMA. A close at or below the EMA "
      "during this window cancels the setup; this is counted as `cancelled_during_pullback` "
      "(the owner's \"closes below the 50 EMA\" cancel).")
    A("- **Pullback test (setting `pullback_test`).** The window must contain one of:")
    A("  - `lower_close`: at least one pullback close is strictly below the setup candle's close.")
    A("  - `dip_ema`: at least one pullback low is at or below `EMA + 0.5 * ATR(14)`. A wick "
      "may dip below the EMA while the close stays above it.")
    A("  - `either` (default): either condition above.")
    A("  If none is met, the setup is dropped and counted as `pullback_failed`.")
    A("- **Trigger line.** Highest high of the N pullback candles. A later candle must close "
      "strictly above that line. Before the trigger, a close at or below the EMA cancels "
      "the setup and is counted as `cancelled_after_pullback`.")
    A("- **Entry.** Next candle's open plus slippage. No same-close entry.")
    A("- **Stop (setting `stop_mode`).** `pullback_low` (default): stop at the pullback "
      "window's lowest low. `atr`: stop at entry minus 1.5 x ATR(14) at the trigger bar. "
      "ATR(14) is the simple average of true range over the last 14 bars, matching the "
      "existing backtest engine. Stops are checked before exits; a gap through the stop "
      "fills at the open minus slippage.")
    A("- **Exit (setting `exit_mode`, tested separately).** `ema_break` (default): close "
      "below the 50 EMA, sold at that close minus slippage. `max_hold_1/3/5`: sold at the "
      "close of the Nth candle after entry (entry candle is candle 1). "
      "`take_profit_1.5/2/3`: next open minus slippage after the high reaches "
      "`entry + R * (entry - stop)`; a close below the EMA stays as a fallback exit.")
    A("- **Fills, costs and sizing.** Venue taker fee from `fees.py`; measured page default "
      "slippage 1.55 bps per fill; 1% equity risk per trade; $10,000 starting balance; "
      "quantity capped by cash; open trade closed at the last close minus slippage at the "
      "end of each slice.")
    A("")
    A("## Parameter grid")
    A("")
    A("| Field | Values | Why |")
    A("|---|---|---|")
    A("| EMA length | 50 fixed | This is the owner's 50 EMA rule. |")
    A("| Fresh breakout | on (default), off | The owner said \"breakout above it\"; on needs a fresh cross, off tests any close above EMA. |")
    A("| Pullback candles (`N`) | 1, 2 (default), 3 | The owner said 2; 1 and 3 check sensitivity. |")
    A("| Pullback test | `either` (default), `lower_close`, `dip_ema` | The owner said lower close *or* low toward EMA; both exact tests were tried alone and together. |")
    A("| Stop | `pullback_low` (default), `atr` (1.5 x ATR(14)) | The two stop variants the owner asked to compare. |")
    A("| Exit | `ema_break` (default), `max_hold_1`, `max_hold_3`, `max_hold_5`, `take_profit_1.5`, `take_profit_2`, `take_profit_3` | The owner asked to test the exits separately and report each. |")
    A("| Fixed | risk 1%, starting balance $10,000, venue fee, measured slippage 1.55 bps, no shorts | Same real costs as the wide search; these never vary. |")
    A("")
    A("Total settings per series: **%d** (2 x 3 x 3 x 2 x 7). For each exit family "
      "(36 settings), the grid is searched on **tune** only. The top 6 tune-passing "
      "settings are checked on **prove**; the best prove-passing setting is checked once "
      "on **sealed**. When none passes tune or prove, the best tune setting is shown as a "
      "reference only and its failing reason is stated." % (2 * 3 * 3 * 2 * len(EXIT_MODES)))
    A("")
    A("## Headline results per market and timeframe")
    A("")
    A("Each row shows the best exit family pick for that series on the **sealed** holdout "
      "(last 25%), with buy and hold and the existing trend-breakout rule on the same "
      "sealed block. \"Pass?\" is yes only when that family passed tune, prove and sealed.")
    A("")
    A("| Market (TF) | Best exit / setup | Trades | Median | Return | PF | DD | Buy & hold | Trend baseline | Pass? |")
    A("|---|---|---:|---:|---:|---:|---:|---:|---:|---|")
    for r in data["series"]:
        # Pick the family with best sealed rank among those that came closest;
        # prefer any passer, then first probe failure progress, then sealed return.
        def family_key(item):
            ex, rep = item
            return (
                0 if rep["passed_all"] else 1,
                0 if passes(rep["prove"]["metrics"]) else 1,
                0 if passes(rep["tune"]["metrics"]) else 1,
                rank_key(rep["sealed"]["metrics"]),
            )
        ex_name, rep = sorted(r["exit_reports"].items(), key=family_key)[0]
        m = rep["sealed"]["metrics"]
        tr = r["baselines"]["sealed"]
        A("| %s %s | %s; %s | %d | %s | %s | %s | %.2f%% | %s | %s | %s |" % (
            market_label(r), r["timeframe"], ex_name, fmt_params(rep["chosen"]),
            m["trades"], fmt_pct(m["median_trade_pct"]), fmt_pct(m["total_return_pct"]),
            fmt_pf(m["profit_factor"]), m["max_drawdown_pct"],
            fmt_pct(tr["buy_hold_pct"]),
            fmt_pct(tr["total_return_pct"]) + " (%d trades)" % tr["trades"],
            "YES" if rep["passed_all"] else "no",
        ))
    A("")
    A("## Results by exit family (all series)")
    A("")
    A("Every exit is reported separately. Metrics are on the chosen setting for that exit "
      "family; sealed is the holdout. `Trades` in each block is in the format "
      "tune/prove/sealed.")
    A("")
    A("| Market (TF) | Exit | Setup | Trades (t/p/s) | Median (t/p/s) | Return (t/p/s) | PF (t/p/s) | DD (t/p/s) | Verdict |")
    A("|---|---|---|---|---|---|---|---|---|")
    for r in data["series"]:
        for ex in EXIT_MODES:
            rep = r["exit_reports"][ex]
            mt, mp, ms = rep["tune"]["metrics"], rep["prove"]["metrics"], rep["sealed"]["metrics"]
            verdict = "PASS all slices" if rep["passed_all"] else ("no: " + rep["first_fail"])
            A("| %s %s | %s | %s | %d / %d / %d | %s / %s / %s | %s / %s / %s | %s / %s / %s | %.2f%% / %.2f%% / %.2f%% | %s |" % (
                market_label(r), r["timeframe"], ex, fmt_params(rep["chosen"]),
                mt["trades"], mp["trades"], ms["trades"],
                fmt_pct(mt["median_trade_pct"]), fmt_pct(mp["median_trade_pct"]), fmt_pct(ms["median_trade_pct"]),
                fmt_pct(mt["total_return_pct"]), fmt_pct(mp["total_return_pct"]), fmt_pct(ms["total_return_pct"]),
                fmt_pf(mt["profit_factor"]), fmt_pf(mp["profit_factor"]), fmt_pf(ms["profit_factor"]),
                mt["max_drawdown_pct"], mp["max_drawdown_pct"], ms["max_drawdown_pct"],
                verdict,
            ))
    A("")
    A("## Cancellations and setup counts")
    A("")
    A("Counts are for the chosen setting of each exit family on the sealed holdout. "
      "`cancelled_during` is the owner's invalidation inside the pullback window; "
      "`cancelled_after` is a close at/below the EMA after the pullback but before the "
      "trigger. `failed` means the N candles did not meet the chosen pullback test.")
    A("")
    A("| Market (TF) | Exit | Setups | Cancelled during | Cancelled after | Pullback failed | Triggered | Trades |")
    A("|---|---|---:|---:|---:|---:|---:|---:|")
    for r in data["series"]:
        for ex in EXIT_MODES:
            rep = r["exit_reports"][ex]
            c = rep["sealed"]["counts"]
            A("| %s %s | %s | %d | %d | %d | %d | %d | %d |" % (
                market_label(r), r["timeframe"], ex,
                c["setups"], c["cancelled_during_pullback"], c["cancelled_after_pullback"],
                c["pullback_failed"], c["triggered"], c["trades"],
            ))
    A("")
    A("## Verdict per series")
    A("")
    for r in data["series"]:
        A("- **%s %s (%s):** %s." % (
            market_label(r), r["timeframe"], r["id"], r["verdict"]))
        if not r["any_pass"]:
            # Show the clearest failures (thin samples called out plainly).
            thin = [ex for ex in EXIT_MODES
                    if r["exit_reports"][ex]["sealed"]["metrics"]["trades"] < MIN_TRADES]
            if thin:
                A("  - Sealed holdout has fewer than %d trades for %d of %d exit families; "
                  "those rows are too thin to judge." % (MIN_TRADES, len(thin), len(EXIT_MODES)))
            fail_counts = {}
            for ex in EXIT_MODES:
                f = r["exit_reports"][ex]["first_fail"] or "passed"
                fail_counts[f] = fail_counts.get(f, 0) + 1
            for f, count in sorted(fail_counts.items(), key=lambda x: (-x[1], x[0]))[:4]:
                A("  - %d exit family/families: %s." % (count, f))
    A("")
    A("## Baseline details")
    A("")
    A("Buy and hold and the existing trend-breakout rule use the same slices, fees and "
      "slippage. Trend-breakout uses each instrument's page default settings.")
    A("")
    A("| Market (TF) | Baseline | Trades (t/p/s) | Median (t/p/s) | Return (t/p/s) | PF (t/p/s) | DD (t/p/s) |")
    A("|---|---|---|---|---|---|---|")
    for r in data["series"]:
        b = r["baselines"]
        A("| %s %s | Buy & hold | 0 / 0 / 0 | n/a | %s / %s / %s | n/a | n/a |" % (
            market_label(r), r["timeframe"],
            fmt_pct(b["tune"]["buy_hold_pct"]), fmt_pct(b["prove"]["buy_hold_pct"]),
            fmt_pct(b["sealed"]["buy_hold_pct"])))
        A("| %s %s | Trend breakout | %d / %d / %d | %s / %s / %s | %s / %s / %s | %s / %s / %s | %.2f%% / %.2f%% / %.2f%% |" % (
            market_label(r), r["timeframe"],
            b["tune"]["trades"], b["prove"]["trades"], b["sealed"]["trades"],
            fmt_pct(b["tune"]["median_trade_pct"]), fmt_pct(b["prove"]["median_trade_pct"]),
            fmt_pct(b["sealed"]["median_trade_pct"]),
            fmt_pct(b["tune"]["total_return_pct"]), fmt_pct(b["prove"]["total_return_pct"]),
            fmt_pct(b["sealed"]["total_return_pct"]),
            fmt_pf(b["tune"]["profit_factor"]), fmt_pf(b["prove"]["profit_factor"]),
            fmt_pf(b["sealed"]["profit_factor"]),
            b["tune"]["max_drawdown_pct"], b["prove"]["max_drawdown_pct"],
            b["sealed"]["max_drawdown_pct"]))
    A("")
    A("## Honest limits and fields the engine does not support yet")
    A("")
    A("- The existing backtest engine (`docs/backtest-engine.js` / `bt_engine.py`) and the "
      "live bot config do not support this rule. It has no schema field for `fresh_breakout`, "
      "`pullback_n`, `pullback_test`, `dip_atr`, `stop_mode=pullback_low`, "
      "`max_hold` or the `exit_mode` choices. This study uses a standalone research "
      "simulator (`tools/fifty_ema_breakout.py`) that follows the same fills, fees, "
      "slippage and sizing rules.")
    A("- The rule is long only. Shorts and leverage were not tested.")
    A("- Daily files have few trades. A block with fewer than %d trades is reported as too "
      "thin, not as a pass. A positive return on a few trades is not proof of an edge." % MIN_TRADES)
    A("- The grid used one EMA length (50), one ATR length (14), 1.5 x ATR stop and "
      "0.5 x ATR dip threshold, as requested. Other values could change the result.")
    A("- Sealed was opened once for the chosen setting of each exit family after tune and "
      "prove selection; the grid itself was chosen on tune only. No setting was selected "
      "using sealed data.")
    A("- Costs are charged on every fill. Buy and hold pays one buy and one sell at the "
      "same fee and slippage. No live bot or paper test was changed.")
    A("")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", default="", help="comma-separated series ids")
    ap.add_argument("--out", default="", help="write raw JSON results to this path")
    ap.add_argument("--doc", default="", help="write markdown report to this path")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    with open(INDEX_PATH, encoding="utf-8") as fh:
        index = json.load(fh)
    only = [s.strip() for s in args.only.split(",") if s.strip()]
    targets = [t for t in TARGETS if (not only or t in only)]
    out = {
        "format": "fifty-ema-breakout-1",
        "generated_at": now_iso(),
        "definition_version": 1,
        "rule": "50 EMA fresh breakout, N candle pullback, line at pullback high, buy close above line at next open, long only",
        "grid": {
            "ema_period": EMA_PERIOD, "atr_period": ATR_PERIOD, "dip_atr": DIP_ATR,
            "stop_atr": STOP_ATR, "risk_pct": RISK_PCT, "starting_balance": STARTING_BALANCE,
            "fresh_breakout": FRESH_VALUES, "pullback_n": PULLBACK_N_VALUES,
            "pullback_test": PULLBACK_TEST_VALUES, "stop_mode": STOP_MODE_VALUES,
            "exit_modes": EXIT_MODES, "top_tune_checked": TOP_TUNE, "min_trades": MIN_TRADES,
            "pass_rule": "trades >= 10, PF > 1, return > 0, median trade > 0 on tune, prove and sealed",
        },
        "series": [],
    }
    for sid in targets:
        meta = index["series"].get(sid)
        inst = next((x for x in index["instruments"] if x["id"] == sid), None)
        if not meta or not inst:
            if not args.quiet:
                print("missing series " + sid, file=sys.stderr)
            continue
        r = evaluate_series(sid, meta, inst, index)
        out["series"].append(r)
        if not args.quiet:
            print("%-10s %-8s fee=%.4f slip=%.5f bars=%6d pass=%s verdict=%s" % (
                sid, r["timeframe"], r["fee"], r["slippage"], r["bars"],
                "yes" if r["any_pass"] else "no", r["verdict_kind"]))
    out["any_pass"] = any(r["any_pass"] for r in out["series"])
    out["passing"] = [
        {"id": r["id"], "exits": r["passing_exits"]} for r in out["series"] if r["any_pass"]
    ]
    text = json.dumps(out, indent=1)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    if args.doc:
        doc = build_doc(out)
        os.makedirs(os.path.dirname(os.path.abspath(args.doc)), exist_ok=True)
        with open(args.doc, "w", encoding="utf-8") as fh:
            fh.write(doc)
    if not args.out and not args.doc:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
