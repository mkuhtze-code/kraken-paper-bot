"""Plain rule checks that any bot profile can use (entry, exit, stop, ATR).

Same logic as the reviewed rules v2 in strategy.py, but every number comes
from the profile, so a crypto bot, a stock bot and a forex bot can differ.
PAPER ONLY. Trend rules are long only unless the bot sets allow_shorts true;
short checks mirror the long checks. No leverage.
"""


def fmt_price(value):
    if value is None:
        return "n/a"
    if abs(value) >= 1:
        return f"{value:,.2f}"
    return f"{value:.6f}"


def sma(closes, period):
    if period <= 0 or len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def atr(candles, period=14):
    """Average True Range over the last `period` candles, or None."""
    if period <= 0 or len(candles) < period + 1:
        return None
    trs = []
    for k in range(len(candles) - period, len(candles)):
        h, l, pc = candles[k]["h"], candles[k]["l"], candles[k - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs) / period


def min_candles(p):
    """Candles needed before the entry rules can be checked."""
    return max(p["ma_period"] + p["slope_lb"], p["breakout"] + 1, p.get("atr_period", 14) + 1)


def stop_for(p, entry, atr_value=None, side="long"):
    """Hard stop price for a new long (or short) at `entry`. None if not valid.

    The stop is always below the entry price for a long and above it for a
    short, and is never moved later. Stock and forex bots may hold overnight,
    so the stop can be hit by a gap. The ledger then cuts the loss (the stop is
    the exit trigger, not a guarantee of the fill price).
    """
    if entry is None or entry <= 0:
        return None
    short = side == "short"
    if p["stop_mode"] == "atr":
        if not atr_value or atr_value <= 0:
            return None
        stop = entry + float(p["stop_value"]) * atr_value if short else entry - float(p["stop_value"]) * atr_value
    else:
        stop = entry * (1.0 + float(p["stop_value"])) if short else entry * (1.0 - float(p["stop_value"]))
    if short:
        return stop if stop > entry else None
    if stop <= 0 or stop >= entry:
        return None
    return stop


def evaluate_entry(candles, p):
    """Check the BUY rules on closed candles (oldest first).

    Returns ok, reason (plain words), close, ma, prior_high, atr and the three
    tests on their own: above_ma, fresh_high, ma_rising.
    """
    ma_period, breakout, slope_lb = p["ma_period"], p["breakout"], p["slope_lb"]
    entry_type = str(p.get("entry_type") or "breakout").strip().lower()
    if entry_type not in ("breakout", "cross"):
        entry_type = "breakout"
    n = len(candles)
    need = min_candles(p)
    if n < need:
        return {"ok": False, "reason": f"Not enough history: need {need} closed candles, have {n}.",
                "close": candles[-1]["c"] if n else None, "ma": None, "prior_high": None,
                "atr": None, "above_ma": False, "fresh_high": False, "ma_rising": False,
                "crossed": False, "entry_type": entry_type}

    closes = [c["c"] for c in candles]
    close = candles[-1]["c"]
    ma = sma(closes, ma_period)
    ma_prev = sma(closes[:-slope_lb], ma_period)
    prior_high = max(c["h"] for c in candles[-(breakout + 1):-1])

    above_ma = close > ma
    fresh_high = close > prior_high
    ma_rising = ma > ma_prev
    prev_ma = sma(closes[:-1], ma_period) if len(closes) > 1 else None
    crossed = bool(prev_ma is not None and closes[-2] <= prev_ma and close > ma)
    # Two entry types: breakout (fresh N-bar high, the live default) or cross
    # (the close crosses from at/below the entry average to above it).
    ok = above_ma and ma_rising and (crossed if entry_type == "cross" else fresh_high)

    p_close, p_ma, p_hi = fmt_price(close), fmt_price(ma), fmt_price(prior_high)
    if ok:
        if entry_type == "cross":
            reason = (f"Trend up: close {p_close} crossed above the {ma_period}-bar average {p_ma} "
                      f"(previous close {fmt_price(closes[-2])} was at or below {fmt_price(prev_ma)}); "
                      f"{ma_period}-bar average is rising. BUY signal.")
        else:
            reason = (f"Trend up: close {p_close} is above the {ma_period}-bar average {p_ma}; "
                      f"fresh {breakout}-bar higher high (beat the {p_hi} high of the last {breakout} candles); "
                      f"{ma_period}-bar average is rising. BUY signal.")
    else:
        misses = []
        if not above_ma:
            misses.append(f"close {p_close} is not above the {ma_period}-bar average {p_ma}")
        if entry_type == "cross":
            if not crossed:
                misses.append(f"close {p_close} did not cross above the {ma_period}-bar average {p_ma} "
                              f"(previous close {fmt_price(closes[-2])}, previous average {fmt_price(prev_ma)})")
        elif not fresh_high:
            misses.append(f"close {p_close} is not a fresh higher high (last {breakout}-bar high is {p_hi})")
        if not ma_rising:
            misses.append(f"{ma_period}-bar average {p_ma} is not rising (was {fmt_price(ma_prev)} {slope_lb} bars ago)")
        reason = "No entry: " + "; ".join(misses) + "."
    return {"ok": ok, "reason": reason, "close": close, "ma": ma, "ma_prev": ma_prev,
            "prior_high": prior_high, "atr": atr(candles, p.get("atr_period", 14)),
            "above_ma": above_ma, "fresh_high": fresh_high, "ma_rising": ma_rising,
            "crossed": crossed, "entry_type": entry_type}


def evaluate_short_entry(candles, p):
    """Check the SELL SHORT rules on closed candles (oldest first).

    Mirror of evaluate_entry: close below the average, a fresh lower low over
    the breakout lookback, and the average falling over the slope lookback.
    Reasons start with "No short: " when a rule is missing.
    """
    ma_period, breakout, slope_lb = p["ma_period"], p["breakout"], p["slope_lb"]
    entry_type = str(p.get("entry_type") or "breakout").strip().lower()
    if entry_type not in ("breakout", "cross"):
        entry_type = "breakout"
    n = len(candles)
    need = min_candles(p)
    if n < need:
        return {"ok": False, "reason": f"No short: not enough history: need {need} closed candles, have {n}.",
                "close": candles[-1]["c"] if n else None, "ma": None, "ma_prev": None,
                "prior_low": None, "atr": None, "below_ma": False, "fresh_low": False,
                "ma_falling": False, "crossed_down": False, "entry_type": entry_type}

    closes = [c["c"] for c in candles]
    close = candles[-1]["c"]
    ma = sma(closes, ma_period)
    ma_prev = sma(closes[:-slope_lb], ma_period)
    prior_low = min(c["l"] for c in candles[-(breakout + 1):-1])

    below_ma = close < ma
    fresh_low = close < prior_low
    ma_falling = ma < ma_prev
    prev_ma = sma(closes[:-1], ma_period) if len(closes) > 1 else None
    crossed_down = bool(prev_ma is not None and closes[-2] >= prev_ma and close < ma)
    ok = below_ma and ma_falling and (crossed_down if entry_type == "cross" else fresh_low)

    p_close, p_ma, p_lo = fmt_price(close), fmt_price(ma), fmt_price(prior_low)
    if ok:
        if entry_type == "cross":
            reason = (f"Trend down: close {p_close} crossed below the {ma_period}-bar average {p_ma} "
                      f"(previous close {fmt_price(closes[-2])} was at or above {fmt_price(prev_ma)}); "
                      f"{ma_period}-bar average is falling. SHORT signal.")
        else:
            reason = (f"Trend down: close {p_close} is below the {ma_period}-bar average {p_ma}; "
                      f"fresh {breakout}-bar lower low (fell below the {p_lo} low of the last {breakout} candles); "
                      f"{ma_period}-bar average is falling. SHORT signal.")
    else:
        misses = []
        if not below_ma:
            misses.append(f"close {p_close} is not below the {ma_period}-bar average {p_ma}")
        if entry_type == "cross":
            if not crossed_down:
                misses.append(f"close {p_close} did not cross below the {ma_period}-bar average {p_ma} "
                              f"(previous close {fmt_price(closes[-2])}, previous average {fmt_price(prev_ma)})")
        elif not fresh_low:
            misses.append(f"close {p_close} is not a fresh lower low (last {breakout}-bar low is {p_lo})")
        if not ma_falling:
            misses.append(f"{ma_period}-bar average {p_ma} is not falling (was {fmt_price(ma_prev)} {slope_lb} bars ago)")
        reason = "No short: " + "; ".join(misses) + "."
    return {"ok": ok, "reason": reason, "close": close, "ma": ma, "ma_prev": ma_prev,
            "prior_low": prior_low, "atr": atr(candles, p.get("atr_period", 14)),
            "below_ma": below_ma, "fresh_low": fresh_low, "ma_falling": ma_falling,
            "crossed_down": crossed_down, "entry_type": entry_type}


def volume_min_candles(p):
    """Closed candles needed before the volume-backed breakout rule can be checked."""
    return max(int(p["breakout"]) + 1, int(p.get("volume_lookback", 20)),
               int(p["exit_ma"]), int(p.get("atr_period", 14)) + 1)


def evaluate_volume_entry(candles, p):
    """Volume-backed breakout entry check on closed candles (long only).

    Buy when the close is above the prior breakout-bar high AND the signal
    candle volume is above the average of the last volume_lookback closed
    candles times volume_factor. No lookahead: only candles up to and
    including the signal candle are read. Returns plain reasons for the log.
    """
    breakout = int(p["breakout"])
    lookback = int(p.get("volume_lookback", 20))
    factor = float(p.get("volume_factor", 1.5))
    n = len(candles)
    need = volume_min_candles(p)
    last = candles[-1] if n else None
    if n < need:
        return {"ok": False, "breakout_ok": False, "volume_ok": False,
                "reason": f"Not enough history: need {need} closed daily candles, have {n}.",
                "close": last["c"] if last else None, "prior_high": None, "atr": None,
                "volume": last.get("v") if last else None, "volume_avg": None}
    close = last["c"]
    prior_high = max(c["h"] for c in candles[-(breakout + 1):-1])
    vols = []
    for c in candles[-lookback:]:
        v = c.get("v")
        if v is None or v != v or float(v) < 0:
            vols = None
            break
        vols.append(float(v))
    volume = float(last.get("v")) if last.get("v") is not None else None
    volume_avg = (sum(vols) / len(vols)) if vols else None
    breakout_ok = close > prior_high
    volume_ok = bool(vols and volume_avg and volume_avg > 0 and volume is not None
                     and volume > 0 and volume > volume_avg * factor)
    ok = breakout_ok and volume_ok
    p_close, p_hi = fmt_price(close), fmt_price(prior_high)
    if volume is None:
        vol_txt = "volume is missing"
    elif volume_avg is None:
        vol_txt = f"volume {volume:,.2f} cannot be compared (missing or bad volume in the {lookback}-bar average)"
    else:
        vol_txt = (f"volume {volume:,.2f} is {'above' if volume_ok else 'not above'} "
                   f"{factor:g} x the {lookback}-bar average {volume_avg:,.2f}")
    if ok:
        reason = (f"Volume breakout: daily close {p_close} is above the prior {breakout}-bar high {p_hi}; "
                  f"{vol_txt}. BUY signal.")
    else:
        misses = []
        if not breakout_ok:
            misses.append(f"close {p_close} is not above the prior {breakout}-bar high {p_hi}")
        if not volume_ok:
            misses.append(vol_txt)
        reason = "No entry: " + "; ".join(misses) + "."
    return {"ok": ok, "breakout_ok": breakout_ok, "volume_ok": volume_ok, "reason": reason,
            "close": close, "prior_high": prior_high, "atr": atr(candles, p.get("atr_period", 14)),
            "volume": volume, "volume_avg": volume_avg}


def evaluate_volume_exit(candles, p):
    """Volume-breakout exit: a close below the exit average queues a next-open exit."""
    return evaluate_exit(candles, p, side="long")


def evaluate_exit(candles, p, side="long"):
    """Trend-break exit: long closes below the exit average; short closes above it."""
    period = p["exit_ma"]
    n = len(candles)
    if n < period:
        return {"broken": False, "reason": f"Not enough history to check the {period}-bar average.",
                "close": None, "ma": None}
    closes = [c["c"] for c in candles]
    close = candles[-1]["c"]
    ma = sma(closes, period)
    if side == "short":
        if close > ma:
            return {"broken": True, "close": close, "ma": ma,
                    "reason": f"Trend broken: candle closed at {fmt_price(close)}, above the {period}-bar average {fmt_price(ma)}."}
        return {"broken": False, "close": close, "ma": ma,
                "reason": f"Trend intact: close {fmt_price(close)} is below the {period}-bar average {fmt_price(ma)}."}
    if close < ma:
        return {"broken": True, "close": close, "ma": ma,
                "reason": f"Trend broken: candle closed at {fmt_price(close)}, below the {period}-bar average {fmt_price(ma)}."}
    return {"broken": False, "close": close, "ma": ma,
            "reason": f"Trend intact: close {fmt_price(close)} is above the {period}-bar average {fmt_price(ma)}."}


def exit_plan(p, side="long", timeframe="15m", level=None, stop=None, entry=None,
              fee_rate=0.0010, take_profit_r=None, break_even=None, trail_atr=None):
    """Plain-words exit plan for a bot position or next trade.

    `level` is the live exit average the bot watches (e.g. the 10-bar average
    on 15m candles). `stop` is the hard stop price. When break-even/trailing is
    configured, say where the stop moves once the open gain covers both fees.
    Returns a dict with `lines`, `text` and the individual parts.
    """
    short = str(side or "long").lower() == "short"
    tf = str(timeframe or "15m")
    period = int(p.get("exit_ma") or p.get("ma_period") or 0) if p else 0
    fee_rt = float(fee_rate or 0.0) * 2.0
    if take_profit_r is None:
        take_profit_r = p.get("take_profit_r") if p else None
    if break_even is None:
        break_even = bool(p.get("break_even") or p.get("breakeven_after_fees")) if p else False
    if trail_atr is None:
        trail_atr = (p.get("trail_atr") if p else None) or (p.get("trailing_atr") if p else None)
    direction_word = "above" if short else "below"
    def plain_price(value):
        if value is None:
            return "n/a"
        v = float(value)
        if abs(v) >= 1000:
            return f"{v:,.0f}"
        if abs(v) >= 1:
            return f"{v:,.2f}"
        return f"{v:.6f}"
    level_fmt = plain_price(level) if level is not None else None
    if level_fmt is not None:
        exit_rule = f"exits if a {tf} candle closes {direction_word} {level_fmt}"
    else:
        exit_rule = f"exits if a {tf} candle closes {direction_word} the {period}-bar average"
    stop_line = f"stop at {plain_price(stop)}" if stop is not None else "stop not set yet"
    trailing_line = ""
    be_price = None
    if entry is not None and float(entry) > 0 and (break_even or trail_atr):
        # Stop level that covers the round trip fees (both fills) at break-even.
        be_price = float(entry) * (1.0 - fee_rt) if short else float(entry) * (1.0 + fee_rt)
        if trail_atr:
            trailing_line = (f"trailing stop moves to {plain_price(be_price)} once the gain covers fees, "
                             f"then follows the best price by {float(trail_atr):g} ATR")
        else:
            trailing_line = f"stop moves to {plain_price(be_price)} once the gain covers fees"
    tp_line = ""
    if take_profit_r and float(take_profit_r) > 0 and entry is not None and stop is not None:
        r = abs(float(entry) - float(stop))
        tp = float(entry) - r * float(take_profit_r) if short else float(entry) + r * float(take_profit_r)
        tp_line = f"take profit at {float(take_profit_r):g}R ({plain_price(tp)})"
    lines = [x for x in (exit_rule, stop_line, trailing_line, tp_line) if x]
    text = "; ".join(lines) + "."
    return {
        "side": "short" if short else "long", "timeframe": tf, "level": level,
        "stop": stop, "entry": entry, "exit_ma": period, "fee_rate": fee_rate,
        "take_profit_r": float(take_profit_r) if take_profit_r else 0.0,
        "break_even": bool(break_even), "trail_atr": float(trail_atr) if trail_atr else 0.0,
        "break_even_price": be_price, "exit_rule": exit_rule, "stop_line": stop_line,
        "trailing_line": trailing_line, "take_profit_line": tp_line,
        "lines": lines, "text": text,
    }
