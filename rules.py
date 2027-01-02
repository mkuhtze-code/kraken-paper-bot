"""Plain rule checks that any bot profile can use (entry, exit, stop, ATR).

Same logic as the reviewed rules v2 in strategy.py, but every number comes
from the profile, so a crypto bot, a stock bot and a forex bot can differ.
PAPER ONLY. Trend rules are long only unless the bot sets allow_shorts true;
short checks mirror the long checks. No leverage.
"""
import datetime as dt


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


TF_MINUTES = {"5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440}


def timeframe_minutes(tf):
    """Minutes in a timeframe name (5m, 15m, 30m, 1h, 4h, 1d)."""
    text = str(tf or "").strip().lower()
    if text not in TF_MINUTES:
        raise ValueError(f"unknown timeframe: {tf!r}")
    return TF_MINUTES[text]


def resample_closed(fast, fast_minutes, slow_minutes, as_of=None):
    """Build slower candles from fast candles, only from closed complete buckets.

    A fast candle at t covers [t, t + fast_minutes). A slower candle is labelled
    by its bucket start and closes at bucket + slow_minutes. With `as_of` set to
    the signal close time, only slower candles with close <= as_of are returned,
    and any fast candle that closes after as_of is ignored. No future candle can
    leak into the result.
    """
    fast_min = int(fast_minutes)
    slow_min = int(slow_minutes)
    if fast_min <= 0 or slow_min <= 0 or slow_min < fast_min or slow_min % fast_min != 0:
        raise ValueError("slower timeframe must be a whole multiple of the fast timeframe")
    if not fast:
        return []
    fast_sec = fast_min * 60
    slow_sec = slow_min * 60
    expected = slow_min // fast_min
    ordered = sorted(fast, key=lambda b: b["t"])
    out = []
    bucket = None
    rows = []
    for b in ordered:
        t = int(b["t"])
        end = t + fast_sec
        if as_of is not None and end > as_of:
            break
        bkt = (t // slow_sec) * slow_sec
        if bucket is not None and bkt != bucket:
            _emit_closed_bucket(out, bucket, rows, expected, fast_sec, slow_sec)
            rows = []
        bucket = bkt
        rows.append(b)
    if bucket is not None:
        _emit_closed_bucket(out, bucket, rows, expected, fast_sec, slow_sec)
    return out


def _emit_closed_bucket(out, bucket, rows, expected, fast_sec, slow_sec):
    if len(rows) != expected:
        return
    for k, b in enumerate(rows):
        if int(b["t"]) != bucket + k * fast_sec:
            return
    bar = {"t": bucket, "o": rows[0]["o"], "h": max(b["h"] for b in rows),
           "l": min(b["l"] for b in rows), "c": rows[-1]["c"]}
    if all("v" in b and b["v"] is not None for b in rows):
        bar["v"] = sum(float(b["v"]) for b in rows)
    out.append(bar)


def trend_agrees(slow_candles, p, side="long"):
    """Does a slower timeframe agree with the trend side by the same MA maths?

    Long: close > entry average and entry average now > entry average
    slope_lb bars ago. Short: close < entry average and average now <
    average slope_lb bars ago. No breakout test on the slower timeframe.
    """
    side = str(side or "long").lower()
    period = int(p["ma_period"])
    slope_lb = int(p["slope_lb"])
    need = period + slope_lb
    n = len(slow_candles)
    if n < need:
        return {"ok": False, "enough": False, "close": slow_candles[-1]["c"] if n else None,
                "ma": None, "ma_prev": None,
                "reason": f"not enough closed slower candles: need {need}, have {n}"}
    closes = [c["c"] for c in slow_candles]
    close = closes[-1]
    ma = sma(closes, period)
    ma_prev = sma(closes[:-slope_lb], period)
    if side == "short":
        ok = close < ma and ma < ma_prev
        reason = (f"close {fmt_price(close)} {'below' if close < ma else 'not below'} the "
                  f"{period}-bar average {fmt_price(ma)}; average "
                  f"{'falling' if ma < ma_prev else 'not falling'} (was {fmt_price(ma_prev)} {slope_lb} bars ago)")
    else:
        ok = close > ma and ma > ma_prev
        reason = (f"close {fmt_price(close)} {'above' if close > ma else 'not above'} the "
                  f"{period}-bar average {fmt_price(ma)}; average "
                  f"{'rising' if ma > ma_prev else 'not rising'} (was {fmt_price(ma_prev)} {slope_lb} bars ago)")
    return {"ok": ok, "enough": True, "close": close, "ma": ma, "ma_prev": ma_prev,
            "reason": reason}


def confirm_trend(fast_candles, p, side, entry_timeframe, confirm_timeframes):
    """Check all slower timeframes on closed candles as of the signal close.

    fast_candles ends with the closed entry candle that fired the signal. The
    signal close is that candle's start plus the entry timeframe length. Slower
    candles that close after that moment are never used.
    """
    entry_min = timeframe_minutes(entry_timeframe)
    if not confirm_timeframes:
        return {"ok": True, "checks": []}
    if not fast_candles:
        return {"ok": False, "checks": [{"timeframe": tf, "ok": False, "reason": "no entry candles"}
                                         for tf in confirm_timeframes]}
    signal_close = int(fast_candles[-1]["t"]) + entry_min * 60
    checks = []
    for tf in confirm_timeframes:
        slow_min = timeframe_minutes(tf)
        slow = resample_closed(fast_candles, entry_min, slow_min, as_of=signal_close)
        verdict = trend_agrees(slow, p, side)
        checks.append({"timeframe": tf, "ok": verdict["ok"], "enough": verdict["enough"],
                       "close": verdict["close"], "ma": verdict["ma"],
                       "ma_prev": verdict["ma_prev"], "reason": verdict["reason"],
                       "closed_slow_candles": len(slow)})
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "signal_close": signal_close}

def percoco_setups(bars, pivot_n=2, atr_period=14, stop_buffer_atr=0.1):
    """Find Percoco change-of-character + fair-value-gap setups (closed bars only).

    Structure uses confirmed swing pivots: a swing high at bar p is confirmed
    at bar p + pivot_n and needs high[p] above the pivot_n bars on each side
    (strict); swing lows mirror. At the close of bar d:
      * bullish: the last two confirmed swing highs are lower and the last two
        confirmed swing lows are lower; bar d closes above the last swing high
        while the prior close was at or below it, and bar d is an up candle.
      * bearish: the last two swing highs are higher and the last two swing
        lows are higher; bar d closes below the last swing low while the prior
        close was at or above it, and bar d is a down candle.
    The fair value gap needs bar d as the middle candle (displacement) and bar
    c = d + 1 as the third closed candle. Bullish gap: low[c] > high[d - 1]
    (strict; wicks do not touch). Bearish gap: high[c] < low[d - 1].
    Each event is available only after bar c closes.
    """
    n = len(bars)
    if n < max(pivot_n * 2 + 1, atr_period + 2, 4):
        return []
    highs = [b["h"] for b in bars]
    lows = [b["l"] for b in bars]
    tr = [0.0] * n
    for k in range(1, n):
        pc = bars[k - 1]["c"]
        tr[k] = max(highs[k] - lows[k], abs(highs[k] - pc), abs(lows[k] - pc))
    atr_list = [None] * n
    if n > atr_period:
        run = sum(tr[1:atr_period + 1])
        atr_list[atr_period] = run / atr_period
        for k in range(atr_period + 1, n):
            run += tr[k] - tr[k - atr_period]
            atr_list[k] = run / atr_period
    sh = []  # confirmed swing highs: (pivot index, price)
    sl = []  # confirmed swing lows: (pivot index, price)
    out = []
    for i in range(pivot_n, n):
        p = i - pivot_n
        if p - pivot_n >= 0:
            left_h = max(highs[p - pivot_n:p])
            right_h = max(highs[p + 1:i + 1])
            if highs[p] > left_h and highs[p] > right_h:
                sh.append((p, highs[p]))
            left_l = min(lows[p - pivot_n:p])
            right_l = min(lows[p + 1:i + 1])
            if lows[p] < left_l and lows[p] < right_l:
                sl.append((p, lows[p]))
        if len(sh) < 2 or len(sl) < 2 or i + 1 >= n:
            continue
        d = i
        c = d + 1
        close_d = bars[d]["c"]
        prev_close = bars[d - 1]["c"]
        long_choch = (sh[-1][1] < sh[-2][1] and sl[-1][1] < sl[-2][1]
                      and close_d > sh[-1][1] and prev_close <= sh[-1][1]
                      and close_d > bars[d]["o"])
        short_choch = (sh[-1][1] > sh[-2][1] and sl[-1][1] > sl[-2][1]
                       and close_d < sl[-1][1] and prev_close >= sl[-1][1]
                       and close_d < bars[d]["o"])
        if not long_choch and not short_choch:
            continue
        atr_c = atr_list[c]
        if not atr_c or atr_c <= 0:
            continue
        buf = float(stop_buffer_atr) * atr_c
        if long_choch:
            gap_bottom = highs[d - 1]
            gap_top = lows[c]
            if not (gap_top > gap_bottom):
                continue
            side = "long"
            choch_level = sh[-1][1]
            swing_level = sl[-1][1]
            gap_low = min(lows[d - 1:c + 1])
            gap_high = max(highs[d - 1:c + 1])
            stop_gap = gap_low - buf
            stop_swing = swing_level - buf
        else:
            gap_bottom = highs[c]
            gap_top = lows[d - 1]
            if not (gap_top > gap_bottom):
                continue
            side = "short"
            choch_level = sl[-1][1]
            swing_level = sh[-1][1]
            gap_low = min(lows[d - 1:c + 1])
            gap_high = max(highs[d - 1:c + 1])
            stop_gap = gap_high + buf
            stop_swing = swing_level + buf
        out.append({
            "side": side, "d": d, "c": c, "t_d": bars[d]["t"], "t_c": bars[c]["t"],
            "gap_top": gap_top, "gap_bottom": gap_bottom,
            "mid": (gap_top + gap_bottom) / 2.0,
            "gap_low": gap_low, "gap_high": gap_high,
            "size_atr": (gap_top - gap_bottom) / atr_c,
            "atr": atr_c, "choch_level": choch_level, "swing_level": swing_level,
            "stop_gap": stop_gap, "stop_swing": stop_swing,
        })
    return out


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



def last_before_quiet_stretch(candle_ts, step_seconds):
    """True for the last candle before the weekend quiet stretch.

    A candle is the last one before the stretch when its end (candle start
    plus one candle) is the first moment of Saturday UTC. The rule needs a
    following active session, so the bot skips a new entry on that candle.
    """
    when = dt.datetime.fromtimestamp(int(candle_ts) + int(step_seconds), dt.timezone.utc)
    return (when.weekday() == 5 and when.hour == 0 and when.minute == 0
            and when.second == 0)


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
        break_even = bool(p.get("break_even") or p.get("breakeven_after_fees")
                          or p.get("break_even_after_r")) if p else False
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


# ---------------------------------------------------------------------------
# Pin bar at a level (daily / 4h swing + prior day/week levels)
# ---------------------------------------------------------------------------
def _pinbar_pivot_levels(candles, lookback=200, pivot_n=3):
    """Confirmed swing highs/lows still active on the last closed candle."""
    n = len(candles)
    i = n - 1
    highs, lows = [], []
    lo_p = max(pivot_n, i - lookback - pivot_n)
    for p in range(lo_p, i - pivot_n + 1):
        hv = candles[p]["h"]
        lv = candles[p]["l"]
        before = candles[p - pivot_n:p]
        after = candles[p + 1:p + pivot_n + 1]
        if len(before) < pivot_n or len(after) < pivot_n:
            continue
        if hv > max(c["h"] for c in before) and hv > max(c["h"] for c in after):
            highs.append(hv)
        if lv < min(c["l"] for c in before) and lv < min(c["l"] for c in after):
            lows.append(lv)
    return highs, lows


def _prior_day_week_levels(candles):
    """Prior completed UTC day and Monday-Sunday week high/low."""
    n = len(candles)
    if n < 2:
        return None, None, None, None
    last_t = candles[-1]["t"]
    day_key = last_t // 86400
    week_key = (last_t + 3 * 86400) // (7 * 86400)
    prev_day = prev_week = None
    day_h = day_l = week_h = week_l = None
    seen_day = seen_week = False
    for j in range(n - 2, -1, -1):
        t = candles[j]["t"]
        dk = t // 86400
        wk = (t + 3 * 86400) // (7 * 86400)
        if not seen_day and dk != day_key:
            day_h = candles[j]["h"]; day_l = candles[j]["l"]
            prev_day = (day_h, day_l)
            start_day = dk
            seen_day = True
            # collect the rest of that same UTC day
            for k in range(j - 1, -1, -1):
                if candles[k]["t"] // 86400 != start_day:
                    break
                day_h = max(day_h, candles[k]["h"]); day_l = min(day_l, candles[k]["l"])
            prev_day = (day_h, day_l)
        if not seen_week and wk != week_key:
            week_h = candles[j]["h"]; week_l = candles[j]["l"]
            start_week = wk
            seen_week = True
            for k in range(j - 1, -1, -1):
                kk = (candles[k]["t"] + 3 * 86400) // (7 * 86400)
                if kk != start_week:
                    break
                week_h = max(week_h, candles[k]["h"]); week_l = min(week_l, candles[k]["l"])
            prev_week = (week_h, week_l)
        if seen_day and seen_week:
            break
    pdh, pdl = prev_day if prev_day else (None, None)
    pwh, pwl = prev_week if prev_week else (None, None)
    return pdh, pdl, pwh, pwl


def pinbar_min_candles(p):
    return max(int(p.get("atr_period", 14)) + 1, int(p.get("trend_ma", 20)) + 1,
               int(p.get("exit_ma", 20)) + 1, 3 + 200 + 3)


def evaluate_pinbar_entry(candles, p, allow_shorts=False):
    """Pin bar at a level on the last closed candle.

    Bullish pin: lower wick >= wick_ratio x body, >= 60% of range, close in
    the top third; trend filter close above trend_ma; low within 0.5 ATR above
    a confirmed swing or prior day/week low and close back above it.
    Bearish pin mirrors this. Stop sits stop_atr x ATR beyond the pin extreme.
    """
    trend_ma = int(p.get("trend_ma", 20))
    exit_ma = int(p.get("exit_ma", 20))
    wick_ratio = float(p.get("wick_ratio", 2.0))
    stop_atr = float(p.get("stop_atr", 0.25))
    pivot_n = int(p.get("pivot_n", 3))
    need = pinbar_min_candles(p)
    n = len(candles)
    if n < need:
        return {"ok": False, "side": None, "reason": f"Not enough history: need {need} closed candles, have {n}.",
                "close": candles[-1]["c"] if n else None, "high": None, "low": None,
                "atr": None, "trend_ma": None, "level": None, "stop": None}
    last = candles[-1]
    closes = [c["c"] for c in candles]
    a = atr(candles, int(p.get("atr_period", 14)))
    sma_t = sma(closes, trend_ma)
    o, h, l, c = last["o"], last["h"], last["l"], last["c"]
    rng = h - l
    body = abs(c - o)
    hi_levels, lo_levels = _pinbar_pivot_levels(candles, 200, pivot_n)
    pdh, pdl, pwh, pwl = _prior_day_week_levels(candles)
    for v in (pdl, pwl):
        if v is not None:
            lo_levels.append(v)
    for v in (pdh, pwh):
        if v is not None:
            hi_levels.append(v)
    base = {"close": c, "high": h, "low": l, "atr": a, "trend_ma": sma_t,
            "wick_ratio": wick_ratio, "stop_atr": stop_atr, "exit_ma": exit_ma,
            "pivot_n": pivot_n, "trend_filter": trend_ma, "level": None, "stop": None}
    if a is None or a <= 0 or sma_t is None or rng <= 0:
        base.update({"ok": False, "side": None, "reason": "No entry: ATR or trend average is not ready."})
        return base
    low_wick = min(o, c) - l
    up_wick = h - max(o, c)
    bull = (low_wick >= wick_ratio * body and low_wick >= 0.6 * rng
            and c >= l + (2.0 / 3.0) * rng)
    bear = (up_wick >= wick_ratio * body and up_wick >= 0.6 * rng
            and c <= l + (1.0 / 3.0) * rng)
    if bull and c > sma_t:
        for lvl in lo_levels:
            if lvl <= l <= lvl + 0.5 * a and c > lvl:
                base.update({"ok": True, "side": "long", "level": lvl,
                             "stop": l - stop_atr * a,
                             "reason": (f"Pin bar long at level {fmt_price(lvl)}: close {fmt_price(c)} is above the "
                                        f"{trend_ma}-bar average {fmt_price(sma_t)}; lower wick {low_wick:g} is at least "
                                        f"{wick_ratio:g} x body and 60% of range; low {fmt_price(l)} tested the level. BUY signal.")})
                return base
    if bear and c < sma_t and allow_shorts:
        for lvl in hi_levels:
            if lvl - 0.5 * a <= h <= lvl and c < lvl:
                base.update({"ok": True, "side": "short", "level": lvl,
                             "stop": h + stop_atr * a,
                             "reason": (f"Pin bar short at level {fmt_price(lvl)}: close {fmt_price(c)} is below the "
                                        f"{trend_ma}-bar average {fmt_price(sma_t)}; upper wick {up_wick:g} is at least "
                                        f"{wick_ratio:g} x body and 60% of range; high {fmt_price(h)} tested the level. SHORT signal.")})
                return base
    if not bull and not bear:
        why = "no pin bar shape on this closed candle"
    elif bull:
        why = "bullish pin shape, but trend filter or level location is missing"
    elif bear:
        why = ("bearish pin shape, but shorting is off" if not allow_shorts
               else "bearish pin shape, but trend filter or level location is missing")
    else:
        why = "no qualifying pin bar"
    base.update({"ok": False, "side": None, "reason": f"No entry: {why}."})
    return base


def evaluate_pinbar_exit(candles, p):
    """Exit when the close breaks the exit average against the open trade."""
    exit_ma = int(p.get("exit_ma", 20))
    closes = [c["c"] for c in candles]
    ma = sma(closes, exit_ma)
    close = candles[-1]["c"] if candles else None
    long_broken = bool(ma is not None and close is not None and close < ma)
    short_broken = bool(ma is not None and close is not None and close > ma)
    if ma is None:
        return {"broken": False, "broken_long": False, "broken_short": False,
                "ma": None, "close": close, "reason": f"Exit average not ready (need {exit_ma} closed candles)."}
    long_reason = (f"Long exit: close {fmt_price(close)} is below the {exit_ma}-bar average {fmt_price(ma)}."
                   if long_broken else
                   f"Trend intact for a long: close {fmt_price(close)} is above the {exit_ma}-bar average {fmt_price(ma)}.")
    short_reason = (f"Short exit: close {fmt_price(close)} is above the {exit_ma}-bar average {fmt_price(ma)}."
                    if short_broken else
                    f"Trend intact for a short: close {fmt_price(close)} is below the {exit_ma}-bar average {fmt_price(ma)}.")
    reason = long_reason if long_broken else (short_reason if short_broken else
                                              f"Trend intact: close {fmt_price(close)} is at the {exit_ma}-bar average {fmt_price(ma)}.")
    return {"broken": long_broken or short_broken, "broken_long": long_broken,
            "broken_short": short_broken, "ma": ma, "close": close,
            "long_reason": long_reason, "short_reason": short_reason, "reason": reason}
