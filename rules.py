"""Plain rule checks that any bot profile can use (entry, exit, stop, ATR).

Same logic as the reviewed rules v2 in strategy.py, but every number comes
from the profile, so a crypto bot, a stock bot and a forex bot can differ.
PAPER ONLY. Long only. No leverage.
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


def stop_for(p, entry, atr_value=None):
    """Hard stop price for a new long at `entry`. Returns None if not valid.

    The stop is always below the entry price and is never moved later.
    Stock and forex bots may hold overnight, so the stop can be hit by a gap
    down. The ledger then cuts the loss (the stop is the exit trigger, not a
guarantee of the fill price).
    """
    if entry is None or entry <= 0:
        return None
    if p["stop_mode"] == "atr":
        if not atr_value or atr_value <= 0:
            return None
        stop = entry - float(p["stop_value"]) * atr_value
    else:
        stop = entry * (1.0 - float(p["stop_value"]))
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


def evaluate_exit(candles, p):
    """Trend-break exit: a closed candle closes below the exit average."""
    period = p["exit_ma"]
    n = len(candles)
    if n < period:
        return {"broken": False, "reason": f"Not enough history to check the {period}-bar average.",
                "close": None, "ma": None}
    closes = [c["c"] for c in candles]
    close = candles[-1]["c"]
    ma = sma(closes, period)
    if close < ma:
        return {"broken": True, "close": close, "ma": ma,
                "reason": f"Trend broken: candle closed at {fmt_price(close)}, below the {period}-bar average {fmt_price(ma)}."}
    return {"broken": False, "close": close, "ma": ma,
            "reason": f"Trend intact: close {fmt_price(close)} is above the {period}-bar average {fmt_price(ma)}."}
