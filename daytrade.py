"""Day trading rules (15m entries, 4h trend filter) and their backtest simulator.

PAPER / RESEARCH ONLY. Nothing here places an order or reads a real account.

The rules in plain words
------------------------
1. TREND FILTER (4h candles, closed only). Uses the last 100 closed 4h candles.
   * Long allowed: the 4h close is ABOVE its 100-bar average AND the average is
     higher than it was 5 bars ago (average rising).
   * Short allowed: the 4h close is BELOW its 100-bar average AND the average
     is lower than it was 5 bars ago (average falling).
   * Anything else: no trade.
2. TRIGGER (15m candles, closed only). The last closed 15m candle is the
   signal candle. Only trades in the direction the 4h filter allows.
   * Long: the 3 candles BEFORE the signal candle made a pullback (their lowest
     low is below the lowest low of the 3 candles before them) AND the signal
     candle closes above the highest high of the 20 candles before it
     (a fresh 20-bar high). That is a pullback, then a resume by breaking out.
   * Short: mirror image. The 3 candles before the signal made a bounce (their
     highest high is above the highest high of the 3 before them) AND the
     signal candle closes below the lowest low of the 20 candles before it
     (a fresh 20-bar low).
3. HARD STOP from the trade's own range: 1.5 x ATR(14) of the 15m candles,
   pushed out to the pullback swing (lowest low of the 3 pullback candles for
   a long, highest high of the 3 bounce candles for a short) when that swing
   is further from the entry than the ATR stop. Set at entry, never moved.
4. SIZE: the bot's risk setting (a dollar amount per trade, or a percent of
   equity) divided by the stop distance, then cut to fit the bot's leverage
   ceiling and the margin available, and cut again so the stop is at least
   1.6x nearer than the liquidation price (see ledger.calc_trade). Every trade
   risks the same money, not the same stop.
5. EXIT: the hard stop, OR the 4h filter no longer allows the direction (the
   position is closed at the next 15m close), OR the liquidation price (see
   ledger.py), whichever comes first. Shorts are allowed ONLY in this day
   trading mode; the 4h and 1d trend bots stay long only.

Five rule numbers: filter average 100 (4h), slope 5 (4h), breakout 20 (15m),
pullback 3 (15m), stop 1.5 x ATR(14) (15m) or the swing beyond the entry.

Backtest variants (fixed list, every one reported in docs/DAYTRADING_BACKTEST.md)
--------------------------------------------------------------------------------
  exits : filter_flip (current), target_1.5 / target_2 / target_3 (profit
          target at 1.5x, 2x, 3x the stop distance), trail_4h (trailing stop
          following the 4h structure), time_8 / time_16 / time_32 (time exit
          after 8, 16, 32 closed 15m candles).
  entries: current trigger, confirm2 (trigger plus 2 closes beyond the signal
          close), fresh4h (trigger only in the first 6 hours after a fresh 4h
          breakout).
  Only the current entry and the filter_flip exit run live. The rest are
  backtest-only; the demo bot uses confirm2 + filter_flip, the one variant
  that made money on more than one coin.

Fee model in the simulator
--------------------------
  * taker entry: entry = signal close +/- slippage, fee 0.40%
  * maker entry: a limit order at the signal close (no slippage); it fills
    only if a later 15m candle trades through it within MAKER_FILL_CANDLES
    (3) candles, otherwise it is cancelled. Fee 0.16% on the fill.
  * exit: always taker 0.40% plus 0.05% slippage.
  * funding: paper estimate, 8% a year on the borrowed part (notional - margin)
    of a leveraged position.
"""

import math
import time

import fees
import ledger
import rules
from config import (FUNDING_RATE_ANNUAL, MAKER_FEE, MAKER_FILL_CANDLES, SLIPPAGE,
                    STARTING_BALANCE, TAKER_FEE)

FILTER_MINUTES = 240
ENTRY_MINUTES = 15

# The five rule numbers (printed on the pages and in docs).
FILTER_MA = 100
FILTER_SLOPE_LB = 5
BREAKOUT = 20
PULLBACK = 3
STOP_ATR = 1.5
ATR_PERIOD = 14
RISK_PCT = 0.01

DAY_PARAMS = {
    "filter_ma": FILTER_MA, "filter_slope_lb": FILTER_SLOPE_LB, "breakout": BREAKOUT,
    "pullback": PULLBACK, "stop_atr": STOP_ATR, "atr_period": ATR_PERIOD, "risk_pct": RISK_PCT,
}

EXIT_LABELS = {
    "filter_flip": "4h flip only (current)", "target_1.5": "Profit target 1.5x stop",
    "target_2": "Profit target 2x stop", "target_3": "Profit target 3x stop",
    "trail_4h": "Trailing stop, 4h structure", "time_8": "Time exit, 8 candles (2h)",
    "time_16": "Time exit, 16 candles (4h)", "time_32": "Time exit, 32 candles (8h)",
}
ENTRY_LABELS = {
    "current": "Current trigger", "confirm2": "2-candle confirmation close",
    "fresh4h": "First 6h after a fresh 4h breakout",
}

RULES_TEXT = (
    "Day trading rules: 4h trend filter (close above/below the 100-bar average and the average "
    "rising/falling over 5 bars), then a 15m trigger (3-candle pullback, then a fresh 20-bar "
    "high for long / fresh 20-bar low for short), hard stop at 1.5 x ATR(14) of the 15m candles "
    "or the pullback/bounce swing when that is further, exit on the stop or when the 4h filter "
    "flips. Size = risk per trade (a dollar amount or a percent of equity) / stop distance, cut "
    "to the leverage ceiling and the 1.6x liquidation gap."
)


def sma(values, period):
    if period <= 0 or len(values) < period:
        return None
    return sum(values[-period:]) / period


def atr(candles, period=ATR_PERIOD, end=None):
    """ATR over the last `period` candles ending just before index `end`."""
    n = len(candles) if end is None else end
    if period <= 0 or n < period + 1:
        return None
    total = 0.0
    for k in range(n - period, n):
        h, l, pc = candles[k]["h"], candles[k]["l"], candles[k - 1]["c"]
        total += max(h - l, abs(h - pc), abs(l - pc))
    return total / period


def filter_side(candles_4h, ma_period=FILTER_MA, slope_lb=FILTER_SLOPE_LB, end=None):
    """4h trend filter on closed 4h candles (oldest first, up to index `end`).

    Returns {"side": "long"|"short"|None, "close", "ma", "ma_prev", "up", "down",
    "reason"}. Long: close above the average and the average rising. Short:
    close below the average and the average falling.
    """
    n = len(candles_4h) if end is None else min(int(end), len(candles_4h))
    need = ma_period + slope_lb + 1
    if n < need:
        return {"side": None, "close": None, "ma": None, "ma_prev": None, "up": False, "down": False,
                "reason": f"Not enough 4h history: need {need} closed 4h candles, have {n}."}
    close = candles_4h[n - 1]["c"]
    ma = sum(candles_4h[k]["c"] for k in range(n - ma_period, n)) / ma_period
    ma_prev = sum(candles_4h[k]["c"] for k in range(n - ma_period - slope_lb, n - slope_lb)) / ma_period
    up = close > ma and ma > ma_prev
    down = close < ma and ma < ma_prev
    side = "long" if up else ("short" if down else None)
    p_close, p_ma = rules.fmt_price(close), rules.fmt_price(ma)
    if up:
        reason = (f"4h filter UP: close {p_close} is above the {ma_period}-bar average {p_ma}, "
                  f"and the average is rising (was {rules.fmt_price(ma_prev)} {slope_lb} bars ago).")
    elif down:
        reason = (f"4h filter DOWN: close {p_close} is below the {ma_period}-bar average {p_ma}, "
                  f"and the average is falling (was {rules.fmt_price(ma_prev)} {slope_lb} bars ago).")
    else:
        reason = (f"4h filter flat: close {p_close}, {ma_period}-bar average {p_ma} "
                  f"(was {rules.fmt_price(ma_prev)} {slope_lb} bars ago). No day trade.")
    return {"side": side, "close": close, "ma": ma, "ma_prev": ma_prev, "up": up, "down": down, "reason": reason}


def min_15m_candles(breakout=BREAKOUT, pullback=PULLBACK, atr_period=ATR_PERIOD):
    return max(breakout + 1, 2 * pullback + 1, atr_period + 1)


def trigger(candles_15m, breakout=BREAKOUT, pullback=PULLBACK, end=None, atr_period=ATR_PERIOD):
    """15m trigger on closed 15m candles (oldest first, up to index `end`).

    Returns {"long", "short", "prior_high", "prior_low", "pullback_long",
    "pullback_short", "atr", "close"}.
    """
    n = len(candles_15m) if end is None else min(int(end), len(candles_15m))
    need = min_15m_candles(breakout, pullback, atr_period)
    if n < need:
        return {"long": False, "short": False, "prior_high": None, "prior_low": None,
                "pullback_long": False, "pullback_short": False, "atr": None,
                "close": candles_15m[n - 1]["c"] if n else None}
    sig = candles_15m[n - 1]
    prior_high = max(candles_15m[k]["h"] for k in range(n - 1 - breakout, n - 1))
    prior_low = min(candles_15m[k]["l"] for k in range(n - 1 - breakout, n - 1))
    dip = range(n - 1 - pullback, n - 1)
    older = range(n - 1 - 2 * pullback, n - 1 - pullback)
    pull_dip = min(candles_15m[k]["l"] for k in dip) < min(candles_15m[k]["l"] for k in older)   # a pullback low
    pull_bounce = max(candles_15m[k]["h"] for k in dip) > max(candles_15m[k]["h"] for k in older)  # a bounce high
    long_ok = pull_dip and sig["c"] > prior_high
    short_ok = pull_bounce and sig["c"] < prior_low
    swing_low = min(candles_15m[k]["l"] for k in dip)    # the pullback low (long swing)
    swing_high = max(candles_15m[k]["h"] for k in dip)   # the bounce high (short swing)
    return {"long": long_ok, "short": short_ok, "prior_high": prior_high, "prior_low": prior_low,
            "pullback_long": pull_dip, "pullback_short": pull_bounce,
            "swing_low": swing_low, "swing_high": swing_high,
            "atr": atr(candles_15m, atr_period, end=n), "close": sig["c"]}


def params_from_profile(profile):
    """Rule numbers for one day trading profile (.py) or default day rules."""
    p = profile or {}
    stop_mode = p.get("stop_mode", "atr")
    stop_atr = p.get("stop_value", STOP_ATR) if stop_mode == "atr" else p.get("stop_atr", STOP_ATR)
    return {
        "filter_ma": int(p.get("filter_ma", FILTER_MA)),
        "filter_slope_lb": int(p.get("filter_slope_lb", FILTER_SLOPE_LB)),
        "breakout": int(p.get("breakout", BREAKOUT)),
        "pullback": int(p.get("pullback", PULLBACK)),
        "stop_atr": float(stop_atr),
        "atr_period": int(p.get("atr_period", ATR_PERIOD)),
        "confirm_candles": int(p.get("confirm_candles", CONFIRM_CANDLES)),
    }


def evaluate_entry(candles_4h, candles_15m, params=None):
    """Combined day trading entry check on closed 4h and closed 15m candles.

    params: optional rule numbers from params_from_profile(); defaults are the
    original live day rules (100/5, 20, 3, 1.5 x ATR(14), 2 confirms).
    Returns {"ok", "side" ("long"/"short"/None), "reason", "close", "atr",
    "prior_high", "prior_low", "filter", "trigger"}.
    """
    p = params_from_profile(params) if not (isinstance(params, dict) and "stop_atr" in params) else params
    flt = filter_side(candles_4h, p["filter_ma"], p["filter_slope_lb"])
    trg = trigger(candles_15m, p["breakout"], p["pullback"], atr_period=p["atr_period"])
    side = flt["side"]
    breakout = p["breakout"]
    ok = False
    if side == "long" and trg["long"]:
        ok = True
    elif side == "short" and trg["short"]:
        ok = True
    p_close = rules.fmt_price(trg["close"])
    if ok and side == "long":
        reason = (f"{flt['reason']} 15m trigger LONG: 3-candle pullback then a fresh {breakout}-bar high "
                  f"(close {p_close} is above the {rules.fmt_price(trg['prior_high'])} high of the last "
                  f"{breakout} candles). BUY (long) signal.")
    elif ok and side == "short":
        reason = (f"{flt['reason']} 15m trigger SHORT: 3-candle bounce then a fresh {breakout}-bar low "
                  f"(close {p_close} is below the {rules.fmt_price(trg['prior_low'])} low of the last "
                  f"{breakout} candles). SELL SHORT signal.")
    elif side == "long":
        reason = (f"{flt['reason']} No long entry: no 15m trigger (need a 3-candle pullback and a close "
                  f"above the {breakout}-bar high {rules.fmt_price(trg['prior_high'])}; close is {p_close}). "
                  f"Shorts are not allowed against the 4h filter.")
    elif side == "short":
        reason = (f"{flt['reason']} No short entry: no 15m trigger (need a 3-candle bounce and a close "
                  f"below the {breakout}-bar low {rules.fmt_price(trg['prior_low'])}; close is {p_close}). "
                  f"Longs are not allowed against the 4h filter.")
    else:
        reason = f"{flt['reason']} No day trade without a 4h trend."
    return {"ok": ok, "side": side if ok else None, "reason": reason, "close": trg["close"],
            "atr": trg["atr"], "prior_high": trg["prior_high"], "prior_low": trg["prior_low"],
            "swing_low": trg.get("swing_low"), "swing_high": trg.get("swing_high"),
            "filter": flt, "trigger": trg}


def stop_for(side, entry, atr_value, stop_atr=STOP_ATR, swing=None):
    """Hard stop price from the trade's own range. Long: below entry. Short: above entry.

    The ATR stop is stop_atr x ATR(14) of the signal timeframe. The swing
    (the 15m pullback low for a long, the bounce high for a short) wins when it
    is FURTHER from the entry than the ATR stop. Fewer than 1.5 x ATR is never
    used, so a tight swing cannot make the stop too narrow.
    """
    if entry is None or entry <= 0 or not atr_value or atr_value <= 0:
        return None
    if side == "long":
        stop = entry - float(stop_atr) * atr_value
        if swing is not None and swing < stop:
            stop = float(swing)
        return stop if 0 < stop < entry else None
    if side == "short":
        stop = entry + float(stop_atr) * atr_value
        if swing is not None and swing > stop:
            stop = float(swing)
        return stop if stop > entry else None
    return None


def stop_for_signal(side, entry, trg, stop_atr=STOP_ATR):
    """stop_for() using the ATR and swing of one trigger result."""
    if not trg:
        return None
    swing = trg.get("swing_low") if side == "long" else trg.get("swing_high")
    return stop_for(side, entry, trg.get("atr"), stop_atr=stop_atr, swing=swing)


def exit_broken(side, candles_4h, ma_period=FILTER_MA, slope_lb=FILTER_SLOPE_LB):
    """True when the 4h filter no longer allows this position's direction."""
    flt = filter_side(candles_4h, ma_period, slope_lb)
    return flt["side"] != side


# ---------------------------------------------------------------------------
# Exit and entry variants (tested in the backtest and on the backtest page)
# ---------------------------------------------------------------------------

TARGET_MULTS = {"target_1.5": 1.5, "target_2": 2.0, "target_3": 3.0}
TIME_BARS = {"time_8": 8, "time_16": 16, "time_32": 32}
EXIT_MODES = ["filter_flip", "target_1.5", "target_2", "target_3", "trail_4h", "time_8", "time_16", "time_32"]
ENTRY_MODES = ["current", "confirm2", "fresh4h"]
CONFIRM_CANDLES = 2        # confirm2: two closes beyond the signal close
FRESH_BREAKOUT_4H = 20     # fresh4h: 4h breakout = close above the 20-bar 4h high
FRESH_WINDOW_15M = 24      # fresh4h: only the first 6 hours (24 x 15m) after the 4h breakout
CONFIRM_ENTRY_BARS = 4     # confirm2: wait at most 4 closed 15m candles for the 2 confirms


def fresh_breakout_side(candles_4h, k, flt_side, lookback=FRESH_BREAKOUT_4H, ma_period=FILTER_MA):
    """Side of a FRESH 4h breakout at 4h bar index k (None when there is none).

    Long: that closed 4h candle is the first to close above the highest high of
    the lookback 4h candles before it, and the 4h filter allows a long.
    Short: mirror (first close below the lowest low, filter allows a short).
    """
    if k is None or k < 0 or k < lookback:
        return None
    bar = candles_4h[k]
    prior_hi = max(candles_4h[j]["h"] for j in range(k - lookback, k))
    prior_lo = min(candles_4h[j]["l"] for j in range(k - lookback, k))
    if flt_side == "long" and bar["c"] > prior_hi:
        return "long"
    if flt_side == "short" and bar["c"] < prior_lo:
        return "short"
    return None


def _h4_index(bars_15, bars_4):
    """For each 15m bar index, the index of the last 4h bar CLOSED by its close."""
    closes4 = [b["t"] + 4 * 3600 for b in bars_4]
    out, k = [], -1
    for b in bars_15:
        close_t = b["t"] + 900
        while k + 1 < len(closes4) and closes4[k + 1] <= close_t:
            k += 1
        out.append(k)
    return out


def _summarise(starting_balance, cash, trades, placed, filled, cancelled, total, held,
               leverage, maker_entry, pair, max_dd=0.0, curve=None, extra=None):
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] <= 0]
    gp = sum(t["pnl"] for t in wins)
    gl = -sum(t["pnl"] for t in losses)
    curve = curve or []
    fees_total = sum(t["fees"] for t in trades)
    funding_total = sum(t.get("funding", 0.0) for t in trades)
    out = {
        "pair": pair, "leverage": float(leverage), "entry_mode": "maker" if maker_entry else "taker",
        "trades": len(trades), "wins": len(wins), "losses": len(trades) - len(wins),
        "win_rate_pct": (len(wins) / len(trades) * 100.0) if trades else None,
        "avg_win": (gp / len(wins)) if wins else 0.0,
        "avg_loss": (gl / len(losses)) if losses else 0.0,
        "long_trades": sum(1 for t in trades if t["side"] == "long"),
        "short_trades": sum(1 for t in trades if t["side"] == "short"),
        "return_pct": (cash / starting_balance - 1.0) * 100.0, "final_equity": cash,
        "max_drawdown_pct": max_dd, "fees_paid": fees_total, "funding_paid": funding_total,
        "profit_factor": (gp / gl) if gl > 0 else None,
        "exposure_pct": (held / total * 100.0) if total else 0.0,
        "exit_kinds": {k: sum(1 for t in trades if t["exit_kind"] == k) for k in sorted({t["exit_kind"] for t in trades})},
        "maker_orders_placed": placed, "maker_orders_filled": filled, "maker_orders_cancelled": cancelled,
        "trade_list": trades, "curve": curve,
    }
    if extra:
        out.update(extra)
    return out


def simulate(bars_15, bars_4, start_ts, end_ts, maker_entry=False, leverage=1.0,
             starting_balance=STARTING_BALANCE, risk_pct=RISK_PCT, maker_wait=MAKER_FILL_CANDLES,
             funding_rate=FUNDING_RATE_ANNUAL, pair="BTC/USD", exit_mode="filter_flip",
             entry_mode="current", risk_mode="pct", risk_value=None, leverage_max=None,
             allowed_hours=None):
    """Run the day trading rules over past 15m candles with a 4h filter.

    bars_15, bars_4: lists of {t,o,h,l,c}, oldest first, full history.
    start_ts/end_ts: range of 15m signal candles (close time = t + 900 must be
    within (start, end]).
    exit_mode: filter_flip (current), target_1.5 / target_2 / target_3,
               trail_4h (trailing stop under the 4h structure), time_8/16/32.
    entry_mode: current, confirm2 (2-candle confirmation close), fresh4h
               (only in the first 6 hours after a fresh 4h breakout).
    Sizing uses ledger.calc_trade (same calculator as the live bot): risk
    amount / stop distance, cut to leverage_max, cash and the 1.6x liq gap.
    allowed_hours: optional set of UTC hours (0..23) when a new entry may be
    placed (signal candle close time). None means every hour (the live default).
    An entry blocked by the gate is recorded in skipped and no trade is opened.
    Returns trades, equity curve and stats.
    """
    if allowed_hours is not None:
        allowed_hours = {int(h) for h in allowed_hours}
        if any(h < 0 or h > 23 for h in allowed_hours):
            raise ValueError("allowed_hours must contain UTC hours 0..23")
    lev = float(leverage)
    if lev < 1.0:
        raise ValueError("leverage must be at least 1")
    if exit_mode not in EXIT_MODES:
        raise ValueError(f"unknown exit_mode {exit_mode!r}")
    if entry_mode not in ENTRY_MODES:
        raise ValueError(f"unknown entry_mode {entry_mode!r}")
    lev_max = float(leverage_max) if leverage_max else lev
    fee_rate = MAKER_FEE if maker_entry else TAKER_FEE
    maker_wait = int(maker_wait)
    h4_at = _h4_index(bars_15, bars_4)
    # first 15m bar index for each 4h bar index (for the fresh4h window)
    first_15_of_k4 = {}
    for i, k in enumerate(h4_at):
        if k not in first_15_of_k4:
            first_15_of_k4[k] = i
    flt = {"side": None, "up": False, "down": False, "reason": "No 4h history yet."}
    last_k4 = -2
    fresh_side = None
    fresh_first_i = None

    cash = float(starting_balance)
    pos = None        # open position
    pending = None    # maker limit order waiting for a fill
    confirm = None    # confirm2: waiting for the confirmation closes
    trades = []
    curve = []
    peak = float(starting_balance)
    max_dd = 0.0
    held = total = 0
    pending_placed = pending_filled = pending_cancelled = 0
    skipped = []
    prev_ts = None

    def accrue_funding(ts):
        nonlocal cash
        if pos is None or not pos.get("borrowed"):
            return
        dt_sec = max(0, ts - pos["funding_ts"])
        if dt_sec <= 0:
            return
        cost = pos["borrowed"] * funding_rate * dt_sec / (365.0 * 86400.0)
        if cost > 0:
            cash -= cost
            pos["funding"] += cost
            pos["funding_ts"] = ts

    def equity_at(price):
        if pos is None:
            return cash
        direction = 1.0 if pos["side"] == "long" else -1.0
        return cash + pos["margin"] + direction * pos["qty"] * (price - pos["entry"])

    def close(side_price, ts, kind, reason, fee_slip=True):
        nonlocal cash, pos
        slip = SLIPPAGE if fee_slip else 0.0
        if pos["side"] == "long":
            fill = side_price * (1.0 - slip)
            gross = pos["qty"] * (fill - pos["entry"])
        else:
            fill = side_price * (1.0 + slip)
            gross = pos["qty"] * (pos["entry"] - fill)
        notional_out = pos["qty"] * fill
        exit_fee = notional_out * TAKER_FEE
        cash += pos["margin"] + gross - exit_fee
        pnl = gross - pos["entry_fee"] - exit_fee - pos["funding"]
        trades.append({
            "pair": pair, "side": pos["side"], "entry_t": pos["entry_t"], "exit_t": ts,
            "entry_price": pos["entry"], "exit_price": fill, "qty": pos["qty"],
            "notional": pos["qty"] * pos["entry"], "leverage": pos["leverage_used"], "margin": pos["margin"],
            "liquidation_price": pos["liq"], "stop": pos["stop"], "pnl": pnl,
            "pnl_pct": (pnl / pos["margin"] * 100.0) if pos["margin"] else 0.0,
            "fees": pos["entry_fee"] + exit_fee, "funding": pos["funding"],
            "exit_kind": kind, "exit_reason": reason, "bars": pos["bars"],
            "entry_mode": "maker" if maker_entry else "taker", "entry_reason": pos["entry_reason"],
            "risk_amount": pos["risk_after"], "stop_distance": pos["stop_distance"],
            "liq_gap": pos["liq_gap"],
        })
        pos = None

    def try_open(bar, i, side, entry_price, trg, ts, reason, fill_kind):
        nonlocal cash, pos
        stop = stop_for_signal(side, entry_price, trg)
        if stop is None:
            skipped.append({"t": ts, "side": side, "reason": "No valid stop price for this trade's range."})
            return False
        eq = equity_at(bar["c"])
        calc = ledger.calc_trade(eq, cash, entry_price, stop, fee_rate=fee_rate, side=side, leverage=lev,
                                 leverage_max=lev_max, risk_mode=risk_mode, risk_value=risk_value,
                                 exit_slippage=SLIPPAGE, exit_fee_rate=TAKER_FEE, funding_rate=funding_rate)
        if calc["skip"]:
            skipped.append({"t": ts, "side": side, "reason": calc["reason"]})
            return False
        qty, notional, margin = calc["qty"], calc["notional"], calc["margin"]
        cash -= margin + calc["entry_fee"]
        pos = {"side": side, "qty": qty, "entry": entry_price, "entry_t": ts, "stop": stop,
               "stop_distance": calc["stop_distance"], "risk_after": calc["risk_after"],
               "entry_fee": calc["entry_fee"], "margin": margin, "borrowed": calc["borrowed"],
               "liq": calc["liquidation_price"], "liq_gap": calc["liq_gap"],
               "leverage_used": calc["leverage_used"], "funding": 0.0, "funding_ts": ts, "bars": 0,
               "entry_reason": reason, "entry_kind": fill_kind, "trail": stop}
        return True

    for i, bar in enumerate(bars_15):
        ts = bar["t"] + 900  # the candle's close time: the moment a closed-candle rule can act
        if ts <= start_ts:
            continue
        if ts > end_ts:
            break
        if prev_ts is not None:
            accrue_funding(ts)
        prev_ts = ts
        total += 1
        k4 = h4_at[i]
        new_4h = k4 != last_k4
        if new_4h:
            flt = filter_side(bars_4, end=k4 + 1) if k4 >= 0 else {"side": None, "up": False, "down": False,
                                                                    "reason": "No 4h history yet."}
            last_k4 = k4
            fresh_side = fresh_breakout_side(bars_4, k4, flt["side"]) if k4 >= 0 else None
            fresh_first_i = first_15_of_k4.get(k4)

        # 1) manage an open position through this candle
        if pos is not None:
            held += 1
            pos["bars"] += 1
            side = pos["side"]
            long_side = side == "long"
            stop, liq = pos["stop"], pos["liq"]
            if long_side:
                # The higher barrier below the entry is hit first if price falls.
                if liq and liq > stop:
                    if bar["o"] <= liq:
                        close(liq, ts, "liquidation", "Liquidation: price hit the liquidation price before the stop.", fee_slip=False)
                    elif bar["l"] <= liq:
                        close(liq, ts, "liquidation", "Liquidation: price hit the liquidation price before the stop.", fee_slip=False)
                if pos is not None:
                    if bar["o"] <= stop:
                        close(bar["o"], ts, "stop_gap", "Hard stop hit at the open (gap below the stop).")
                    elif bar["l"] <= stop:
                        close(stop, ts, "stop", "Hard stop hit.")
            else:
                if liq and liq < stop:
                    if bar["o"] >= liq:
                        close(liq, ts, "liquidation", "Liquidation: price hit the liquidation price before the stop.", fee_slip=False)
                    elif bar["h"] >= liq:
                        close(liq, ts, "liquidation", "Liquidation: price hit the liquidation price before the stop.", fee_slip=False)
                if pos is not None:
                    if bar["o"] >= stop:
                        close(bar["o"], ts, "stop_gap", "Hard stop hit at the open (gap above the stop).")
                    elif bar["h"] >= stop:
                        close(stop, ts, "stop", "Hard stop hit.")
            if pos is not None:
                if exit_mode in TARGET_MULTS:
                    target = (pos["entry"] + TARGET_MULTS[exit_mode] * pos["stop_distance"]) if long_side else \
                             (pos["entry"] - TARGET_MULTS[exit_mode] * pos["stop_distance"])
                    if (long_side and bar["o"] >= target) or (not long_side and bar["o"] <= target):
                        close(bar["o"], ts, "target", f"Profit target hit at the open ({TARGET_MULTS[exit_mode]:g}x the stop distance).")
                    elif (long_side and bar["h"] >= target) or (not long_side and bar["l"] <= target):
                        close(target, ts, "target", f"Profit target hit ({TARGET_MULTS[exit_mode]:g}x the stop distance).")
                elif exit_mode == "trail_4h":
                    if new_4h and k4 >= 0:
                        b4 = bars_4[k4]
                        if long_side:
                            pos["trail"] = max(pos["trail"], b4["l"])
                        else:
                            pos["trail"] = min(pos["trail"], b4["h"])
                    trail = pos["trail"]
                    if long_side:
                        if bar["o"] <= trail:
                            close(bar["o"], ts, "trail", "Trailing stop hit at the open (follows the 4h structure).")
                        elif bar["l"] <= trail:
                            close(trail, ts, "trail", "Trailing stop hit (follows the 4h structure).")
                    else:
                        if bar["o"] >= trail:
                            close(bar["o"], ts, "trail", "Trailing stop hit at the open (follows the 4h structure).")
                        elif bar["h"] >= trail:
                            close(trail, ts, "trail", "Trailing stop hit (follows the 4h structure).")
                elif exit_mode in TIME_BARS:
                    if pos["bars"] >= TIME_BARS[exit_mode]:
                        close(bar["c"], ts, "time", f"Time exit after {TIME_BARS[exit_mode]} closed 15m candles.")
                else:
                    if flt["side"] != side:
                        close(bar["c"], ts, "filter_flip",
                              f"4h filter no longer allows a {side}. Closed at the 15m close.")
            eq_now = equity_at(bar["c"])
            peak = max(peak, eq_now)
            max_dd = max(max_dd, (peak - eq_now) / peak * 100.0 if peak > 0 else 0.0)
            curve.append((ts, eq_now))
            continue

        # 2) a maker limit order waits for a fill or expires
        if pending is not None:
            if i > pending["signal_i"]:
                hit = (bar["l"] <= pending["limit"]) if pending["side"] == "long" else (bar["h"] >= pending["limit"])
                if hit:
                    pending_filled += 1
                    ok = try_open(bar, i, pending["side"], pending["limit"], pending["trg"], ts,
                                  pending["reason"], "maker_limit")
                    pending = None
                    if not ok:
                        continue
                    continue
                if i >= pending["signal_i"] + maker_wait:
                    pending_cancelled += 1
                    pending = None
            continue

        # 2b) confirm2: wait for the confirmation closes after a trigger
        if confirm is not None:
            if i > confirm["signal_i"]:
                cside, ref = confirm["side"], confirm["ref"]
                ok_confirm = (bar["c"] > ref) if cside == "long" else (bar["c"] < ref)
                if not ok_confirm or flt["side"] != cside or i > confirm["signal_i"] + CONFIRM_ENTRY_BARS:
                    confirm = None
                else:
                    confirm["count"] += 1
                    if confirm["count"] >= CONFIRM_CANDLES:
                        confirm = None
                        if allowed_hours is not None and time.gmtime(ts).tm_hour not in allowed_hours:
                            skipped.append({"t": ts, "side": cside,
                                            "reason": "Entry hour gate (UTC hour not allowed)."})
                            continue
                        trg = trigger(bars_15, end=i + 1)
                        reason = (f"{flt['reason']} 15m trigger {cside.upper()} confirmed by {CONFIRM_CANDLES} "
                                  f"closes beyond {rules.fmt_price(ref)}; entry on close {rules.fmt_price(bar['c'])}.")
                        if maker_entry:
                            pending = {"side": cside, "limit": bar["c"], "signal_i": i, "trg": trg, "reason": reason}
                            pending_placed += 1
                        else:
                            slip = SLIPPAGE
                            entry = bar["c"] * (1.0 + slip) if cside == "long" else bar["c"] * (1.0 - slip)
                            try_open(bar, i, cside, entry, trg, ts, reason, "taker_market")
            continue

        # 3) new signal on this closed 15m candle
        if flt["side"] is None:
            continue
        trg = trigger(bars_15, end=i + 1)
        side = flt["side"]
        if not ((side == "long" and trg["long"]) or (side == "short" and trg["short"])):
            continue
        atr_value = trg["atr"]
        if not atr_value or atr_value <= 0:
            continue
        reason = (f"{flt['reason']} 15m trigger {'LONG' if side == 'long' else 'SHORT'} on close "
                  f"{rules.fmt_price(bar['c'])}.")
        if entry_mode == "fresh4h":
            in_window = (fresh_side == side and fresh_first_i is not None and i - fresh_first_i < FRESH_WINDOW_15M)
            if not in_window:
                continue
            reason = "Fresh 4h breakout, first 6 hours: " + reason
        if allowed_hours is not None and time.gmtime(ts).tm_hour not in allowed_hours:
            skipped.append({"t": ts, "side": side,
                            "reason": "Entry hour gate (UTC hour not allowed)."})
            continue
        if entry_mode == "confirm2":
            confirm = {"side": side, "ref": bar["c"], "signal_i": i, "count": 0}
            continue
        if maker_entry:
            pending = {"side": side, "limit": bar["c"], "signal_i": i, "trg": trg, "reason": reason}
            pending_placed += 1
            continue
        slip = SLIPPAGE
        entry = bar["c"] * (1.0 + slip) if side == "long" else bar["c"] * (1.0 - slip)
        try_open(bar, i, side, entry, trg, ts, reason, "taker_market")

    # close anything still open at the end of the test
    if pos is not None:
        last_bar = bars_15[-1]
        close(last_bar["c"], last_bar["t"] + 900, "end_of_data", "Still open at the end of the test.",
              fee_slip=True)
    if pending is not None:
        pending_cancelled += 1

    return _summarise(starting_balance, cash, trades, pending_placed, pending_filled,
                      pending_cancelled, total, held, leverage, maker_entry, pair, max_dd, curve,
                      extra={"exit_mode": exit_mode, "entry_rule": entry_mode, "leverage_max": lev_max,
                             "risk_mode": risk_mode, "risk_value": risk_value,
                             "allowed_hours": None if allowed_hours is None else sorted(allowed_hours),
                             "skipped_trades": len(skipped),
                             "skip_reasons": skipped[:20]})
