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
3. HARD STOP: 1.5 x ATR(14) of the 15m candles, set at entry, never moved.
   Long stop = entry - 1.5 x ATR. Short stop = entry + 1.5 x ATR.
4. EXIT: the hard stop, OR the 4h filter no longer allows the direction (the
   position is closed at the next 15m close), OR the liquidation price (see
   ledger.py), whichever comes first.
5. RISK: 1% of the bot's equity to the stop, fees included. Leverage changes
   the position size, never the money at risk. Shorts are allowed ONLY in this
   day trading mode; the 4h and 1d trend bots stay long only.

Five numbers only: filter average 100 (4h), slope 5 (4h), breakout 20 (15m),
pullback 3 (15m), stop 1.5 x ATR(14) (15m).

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

RULES_TEXT = (
    "Day trading rules: 4h trend filter (close above/below the 100-bar average and the average "
    "rising/falling over 5 bars), then a 15m trigger (3-candle pullback, then a fresh 20-bar "
    "high for long / fresh 20-bar low for short), hard stop 1.5 x ATR(14) of the 15m candles, "
    "exit on the stop or when the 4h filter flips. Risk 1% of equity to the stop."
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


def trigger(candles_15m, breakout=BREAKOUT, pullback=PULLBACK, end=None):
    """15m trigger on closed 15m candles (oldest first, up to index `end`).

    Returns {"long", "short", "prior_high", "prior_low", "pullback_long",
    "pullback_short", "atr", "close"}.
    """
    n = len(candles_15m) if end is None else min(int(end), len(candles_15m))
    need = min_15m_candles(breakout, pullback)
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
    return {"long": long_ok, "short": short_ok, "prior_high": prior_high, "prior_low": prior_low,
            "pullback_long": pull_dip, "pullback_short": pull_bounce,
            "atr": atr(candles_15m, ATR_PERIOD, end=n), "close": sig["c"]}


def evaluate_entry(candles_4h, candles_15m):
    """Combined day trading entry check on closed 4h and closed 15m candles.

    Returns {"ok", "side" ("long"/"short"/None), "reason", "close", "atr",
    "prior_high", "prior_low", "filter", "trigger"}.
    """
    flt = filter_side(candles_4h)
    trg = trigger(candles_15m)
    side = flt["side"]
    ok = False
    if side == "long" and trg["long"]:
        ok = True
    elif side == "short" and trg["short"]:
        ok = True
    p_close = rules.fmt_price(trg["close"])
    if ok and side == "long":
        reason = (f"{flt['reason']} 15m trigger LONG: 3-candle pullback then a fresh {BREAKOUT}-bar high "
                  f"(close {p_close} is above the {rules.fmt_price(trg['prior_high'])} high of the last "
                  f"{BREAKOUT} candles). BUY (long) signal.")
    elif ok and side == "short":
        reason = (f"{flt['reason']} 15m trigger SHORT: 3-candle bounce then a fresh {BREAKOUT}-bar low "
                  f"(close {p_close} is below the {rules.fmt_price(trg['prior_low'])} low of the last "
                  f"{BREAKOUT} candles). SELL SHORT signal.")
    elif side == "long":
        reason = (f"{flt['reason']} No long entry: no 15m trigger (need a 3-candle pullback and a close "
                  f"above the {BREAKOUT}-bar high {rules.fmt_price(trg['prior_high'])}; close is {p_close}). "
                  f"Shorts are not allowed against the 4h filter.")
    elif side == "short":
        reason = (f"{flt['reason']} No short entry: no 15m trigger (need a 3-candle bounce and a close "
                  f"below the {BREAKOUT}-bar low {rules.fmt_price(trg['prior_low'])}; close is {p_close}). "
                  f"Longs are not allowed against the 4h filter.")
    else:
        reason = f"{flt['reason']} No day trade without a 4h trend."
    return {"ok": ok, "side": side if ok else None, "reason": reason, "close": trg["close"],
            "atr": trg["atr"], "prior_high": trg["prior_high"], "prior_low": trg["prior_low"],
            "filter": flt, "trigger": trg}


def stop_for(side, entry, atr_value, stop_atr=STOP_ATR):
    """Hard stop price for a day trade. Long: below entry. Short: above entry."""
    if entry is None or entry <= 0 or not atr_value or atr_value <= 0:
        return None
    if side == "long":
        stop = entry - float(stop_atr) * atr_value
        return stop if 0 < stop < entry else None
    if side == "short":
        stop = entry + float(stop_atr) * atr_value
        return stop if stop > entry else None
    return None


def exit_broken(side, candles_4h):
    """True when the 4h filter no longer allows this position's direction."""
    flt = filter_side(candles_4h)
    return flt["side"] != side


# ---------------------------------------------------------------------------
# Backtest simulator (single symbol, one position at a time, paper only)
# ---------------------------------------------------------------------------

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


def simulate(bars_15, bars_4, start_ts, end_ts, maker_entry=False, leverage=1.0,
             starting_balance=STARTING_BALANCE, risk_pct=RISK_PCT, maker_wait=MAKER_FILL_CANDLES,
             funding_rate=FUNDING_RATE_ANNUAL, pair="BTC/USD"):
    """Run the day trading rules over past 15m candles with a 4h filter.

    bars_15, bars_4: lists of {t,o,h,l,c}, oldest first, full history.
    start_ts/end_ts: range of 15m signal candles (close time = t + 900 must be
    within (start, end]).
    Returns trades, equity curve and stats (see the end of this function).
    """
    lev = float(leverage)
    if lev < 1.0:
        raise ValueError("leverage must be at least 1")
    fee_rate = MAKER_FEE if maker_entry else TAKER_FEE
    maker_wait = int(maker_wait)
    h4_at = _h4_index(bars_15, bars_4)
    flt = {"side": None, "up": False, "down": False, "reason": "No 4h history yet."}
    last_k4 = -2

    cash = float(starting_balance)
    pos = None        # open position
    pending = None    # maker limit order waiting for a fill
    trades = []
    curve = []
    peak = float(starting_balance)
    max_dd = 0.0
    held = total = 0
    pending_placed = pending_filled = pending_cancelled = 0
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
            "notional": pos["qty"] * pos["entry"], "leverage": lev, "margin": pos["margin"],
            "liquidation_price": pos["liq"], "stop": pos["stop"], "pnl": pnl,
            "pnl_pct": (pnl / pos["margin"] * 100.0) if pos["margin"] else 0.0,
            "fees": pos["entry_fee"] + exit_fee, "funding": pos["funding"],
            "exit_kind": kind, "exit_reason": reason, "bars": pos["bars"],
            "entry_mode": "maker" if maker_entry else "taker", "entry_reason": pos["entry_reason"],
        })
        pos = None

    def try_open(bar, i, side, entry_price, atr_value, ts, reason, fill_kind):
        nonlocal cash, pos
        stop = stop_for(side, entry_price, atr_value)
        if stop is None:
            return False
        eq = equity_at(bar["c"])
        sign = 1.0 if side == "long" else -1.0
        stop_fill = stop * (1.0 - SLIPPAGE * sign)
        loss_per_unit = abs(entry_price - stop_fill) + entry_price * fee_rate + stop_fill * TAKER_FEE
        if loss_per_unit <= 0:
            return False
        qty_risk = (eq * risk_pct) / loss_per_unit
        max_notional = cash / (1.0 / lev + fee_rate)
        notional = min(qty_risk * entry_price, max_notional)
        if notional <= 0 or entry_price <= 0:
            return False
        qty = notional / entry_price
        margin = notional / lev
        borrowed = notional - margin
        entry_fee = notional * fee_rate
        cash -= margin + entry_fee
        liq = ledger.liquidation_price(side, entry_price, lev)
        pos = {"side": side, "qty": qty, "entry": entry_price, "entry_t": ts, "stop": stop,
               "entry_fee": entry_fee, "margin": margin, "borrowed": borrowed, "liq": liq,
               "funding": 0.0, "funding_ts": ts, "bars": 0, "entry_reason": reason,
               "entry_kind": fill_kind}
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
        if k4 != last_k4:
            flt = filter_side(bars_4, end=k4 + 1) if k4 >= 0 else {"side": None, "up": False, "down": False,
                                                                     "reason": "No 4h history yet."}
            last_k4 = k4

        # 1) manage an open position through this candle
        if pos is not None:
            held += 1
            pos["bars"] += 1
            _ = None
            side = pos["side"]
            stop, liq = pos["stop"], pos["liq"]
            if side == "long":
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
                if pos is not None and flt["side"] != "long":
                    close(bar["c"], ts, "filter_flip", "4h filter no longer allows a long. Closed at the 15m close.")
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
                if pos is not None and flt["side"] != "short":
                    close(bar["c"], ts, "filter_flip", "4h filter no longer allows a short. Closed at the 15m close.")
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
                    ok = try_open(bar, i, pending["side"], pending["limit"], pending["atr"], ts,
                                  pending["reason"], "maker_limit")
                    pending = None
                    if not ok:
                        continue
                    # the entry candle cannot also be its own exit candle
                    continue
                if i >= pending["signal_i"] + maker_wait:
                    pending_cancelled += 1
                    pending = None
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
        if maker_entry:
            pending = {"side": side, "limit": bar["c"], "signal_i": i, "atr": atr_value, "reason": reason}
            pending_placed += 1
            continue
        slip = SLIPPAGE
        entry = bar["c"] * (1.0 + slip) if side == "long" else bar["c"] * (1.0 - slip)
        try_open(bar, i, side, entry, atr_value, ts, reason, "taker_market")

    # close anything still open at the end of the test
    if pos is not None:
        last_bar = bars_15[-1]
        close(last_bar["c"], last_bar["t"] + 900, "end_of_data", "Still open at the end of the test.",
              fee_slip=True)
    if pending is not None:
        pending_cancelled += 1

    return _summarise(starting_balance, cash, trades, pending_placed, pending_filled,
                      pending_cancelled, total, held, leverage, maker_entry, pair, max_dd, curve)


def _summarise(starting_balance, cash, trades, placed, filled, cancelled, total, held,
               leverage, maker_entry, pair, max_dd=0.0, curve=None):
    wins = [t for t in trades if t["pnl"] > 0]
    gp = sum(t["pnl"] for t in wins)
    gl = -sum(t["pnl"] for t in trades if t["pnl"] <= 0)
    curve = curve or []
    fees_total = sum(t["fees"] for t in trades)
    funding_total = sum(t.get("funding", 0.0) for t in trades)
    return {
        "pair": pair, "leverage": float(leverage), "entry_mode": "maker" if maker_entry else "taker",
        "trades": len(trades), "wins": len(wins), "losses": len(trades) - len(wins),
        "win_rate_pct": (len(wins) / len(trades) * 100.0) if trades else None,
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
