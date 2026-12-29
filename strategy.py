"""TREND-FOLLOWING RULES (one file, plain English comments). Rules version 2.

What changed from version 1, and why
------------------------------------
Version 1 (50-bar average, 20-bar high, 2% stop) traded 34 times in 2026,
lost on 32 of them, paid $840 in fees and fell 23.65%. Most stop-outs were
normal 4-hour noise: the median trade lived 5 candles and the median trade
never got more than 1.4% in favour. So version 2 does three things:
  * a SLOWER filter: 100-bar average and a 55-bar high (fewer, bigger moves),
  * a WIDER hard stop: 5% below entry instead of 2% (room for normal noise),
  * a slower exit: sell when a candle CLOSES below the 100-bar average.
The 1% risk cap, the hard stop and the kill switches stay exactly as before.
See docs/STRATEGY_REVIEW.md for the tests and the numbers.

The whole trading idea in plain words
-------------------------------------
We only buy when a coin is already going up and the move looks real.
We never bet more than 1 percent of the account on one trade.
Every trade has a hard stop from the second it opens.
We sell when the stop is hit or when the up-trend breaks.
No leverage. No shorting. Long only. One position per coin.

The rules, step by step
-----------------------
1. Look at 4-hour candles. Use only closed candles (the candle in progress
   is ignored).
2. Average price: the mean of the last 100 closes ("100-bar average").
3. BUY only when ALL three are true at the close of a 4-hour candle:
   a. The close is ABOVE the 100-bar average. (Price is in a slow up-trend.)
   b. The close is a FRESH HIGHER HIGH: it is higher than the highest high
      of the 55 candles before this one. (Buyers are pushing to new ground.)
   c. The 100-bar average is RISING: it is higher than it was 5 candles ago.
      (The trend is up, not flat or falling.)
4. HARD STOP: the stop price is 5 percent below the price we paid.
   We set it when we buy and we do not move it.
5. POSITION SIZE: risk 1 percent of the account.
   risk = how much we lose if the stop is hit, fees included.
   qty = (equity * 1 percent) / ((entry - stop) + entry fee + stop fee)
   With a 5 percent stop this is about 18 to 19 percent of the account in
   the coin. It is always less than the cash we have, so we never borrow.
6. SELL when either is true:
   a. STOP HIT: the live price falls to or below the stop price.
   b. TREND BROKEN: a 4-hour candle CLOSES below the 100-bar average.
      We sell at the next check, at the live price.
7. While a position is open we do not buy that coin again.
8. Kill switches (checked by the runner, not here):
   - data/PAUSED file: no market checks and no trades at all.
   - If the account drawdown from its peak reaches 25 percent, no new
     entries are taken (exits still run).

These rules are a mechanical trend filter, not a promise of profit.
Backtests show the edge, if any, is thin. See docs/STRATEGY_REVIEW.md.
"""

# --- Tunable numbers. Change them here only, and bump RULES_VERSION. ---------
MA_PERIOD = 100           # bars in the moving average ("100-bar average")
MA_SLOPE_LOOKBACK = 5     # compare the average with its value 5 bars ago
BREAKOUT_LOOKBACK = 55    # "fresh higher high" = above the last 55 highs
STOP_PCT = 0.05           # hard stop: 5 percent below the entry price
RISK_PCT = 0.01           # risk 1 percent of account equity per trade

# Candles needed before any rule can be checked (100-bar average + 5-bar slope).
MIN_CANDLES = MA_PERIOD + MA_SLOPE_LOOKBACK
MIN_CANDLES = max(MIN_CANDLES, BREAKOUT_LOOKBACK + 1)


def fmt_price(value):
    """Readable price text: cents for normal coins, more digits for tiny ones."""
    if value is None:
        return "n/a"
    if abs(value) >= 1:
        return f"{value:,.2f}"
    return f"{value:.6f}"


def sma(closes, period=MA_PERIOD):
    """Simple moving average of the last `period` closes, or None."""
    if period <= 0 or len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def stop_price(entry_price):
    """The hard stop: STOP_PCT below the entry price. Never above entry."""
    return entry_price * (1.0 - STOP_PCT)


def distance_to_stop_pct(price, stop):
    """How far the price is above the stop, in percent of the price."""
    if not price or price <= 0:
        return 0.0
    return (price - stop) / price * 100.0


def evaluate_entry(candles):
    """Check the BUY rules on closed candles (oldest first).

    Returns a dict with:
      ok: True only when all three rules pass
      reason: one plain-English sentence for the log
      close, ma, ma_prev, prior_high: the numbers the decision used
      above_ma, fresh_high, ma_rising: each rule on its own
    """
    n = len(candles)
    if n < MIN_CANDLES:
        return {
            "ok": False,
            "reason": f"Not enough history: need {MIN_CANDLES} closed 4h candles, have {n}.",
            "close": candles[-1]["c"] if n else None,
            "ma": None, "ma_prev": None, "prior_high": None,
            "above_ma": False, "fresh_high": False, "ma_rising": False,
        }

    closes = [c["c"] for c in candles]
    last = candles[-1]
    close = last["c"]
    ma = sma(closes, MA_PERIOD)
    ma_prev = sma(closes[:-MA_SLOPE_LOOKBACK], MA_PERIOD)

    # The 55 candles before the signal candle. The signal candle itself is
    # not in this list, so the close must beat earlier highs only.
    prior_window = candles[-(BREAKOUT_LOOKBACK + 1):-1]
    prior_high = max(c["h"] for c in prior_window)

    above_ma = close > ma                     # rule 3a
    fresh_high = close > prior_high           # rule 3b
    ma_rising = ma > ma_prev                  # rule 3c
    ok = above_ma and fresh_high and ma_rising

    p_close, p_ma, p_hi = fmt_price(close), fmt_price(ma), fmt_price(prior_high)
    if ok:
        reason = (
            f"Trend up: 4h close {p_close} is above the {MA_PERIOD}-bar average {p_ma}; "
            f"fresh {BREAKOUT_LOOKBACK}-bar higher high (beat the {p_hi} high "
            f"of the last {BREAKOUT_LOOKBACK} candles); {MA_PERIOD}-bar average is rising. BUY signal."
        )
    else:
        misses = []
        if not above_ma:
            misses.append(f"close {p_close} is not above the {MA_PERIOD}-bar average {p_ma}")
        if not fresh_high:
            misses.append(
                f"close {p_close} is not a fresh higher high (last {BREAKOUT_LOOKBACK}-bar high is {p_hi})"
            )
        if not ma_rising:
            misses.append(
                f"{MA_PERIOD}-bar average {p_ma} is not rising (was {fmt_price(ma_prev)} five bars ago)"
            )
        reason = "No entry: " + "; ".join(misses) + "."

    return {
        "ok": ok,
        "reason": reason,
        "close": close,
        "ma": ma,
        "ma_prev": ma_prev,
        "prior_high": prior_high,
        "above_ma": above_ma,
        "fresh_high": fresh_high,
        "ma_rising": ma_rising,
    }


def evaluate_exit(candles):
    """Check the TREND-BREAK exit rule on closed candles (oldest first).

    Returns {"broken": bool, "reason": str, "close": float|None, "ma": float|None}.
    A stop-loss exit is checked against the live price by the runner, not here.
    """
    n = len(candles)
    if n < MA_PERIOD:
        return {"broken": False, "reason": "Not enough history to check the 100-bar average.", "close": None, "ma": None}
    closes = [c["c"] for c in candles]
    last = candles[-1]
    close = last["c"]
    ma = sma(closes, MA_PERIOD)
    if close < ma:
        return {
            "broken": True,
            "reason": f"Trend broken: 4h candle closed at {fmt_price(close)}, below the {MA_PERIOD}-bar average {fmt_price(ma)}.",
            "close": close,
            "ma": ma,
        }
    return {
        "broken": False,
        "reason": f"Trend intact: 4h close {fmt_price(close)} is above the {MA_PERIOD}-bar average {fmt_price(ma)}.",
        "close": close,
        "ma": ma,
    }
