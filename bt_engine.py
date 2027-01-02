"""One backtest engine for the dashboard page, the backtest tool and tests.

PAPER / RESEARCH ONLY. Nothing here places an order, reads a bot's wallet or
changes a bot's state. It tests the SAME rules the live bots run, on past
candles, with fees and slippage.

How it is tied to the live rules
--------------------------------
  * Entry test and trend-break exit are the functions in rules.py
    (rules.evaluate_entry, rules.evaluate_exit), the same ones the live
    runner calls for every bot.
  * The hard stop price is rules.stop_for (percent or ATR multiple), always
    set at entry and never moved.
  * Risk per trade is capped at 2% of the bot's equity (MAX_RISK_PCT), which
    is the same cap as profiles.py.

How it fills (same as the backtest tool, tools/research.py)
-----------------------------------------------------------
  * signal at a closed candle -> buy at the NEXT candle's open plus slippage, pay fee
    (never at the signal candle's close; no next candle means no trade)
  * a candle that opens below the stop fills at the open (stop gap)
  * a candle whose low reaches the stop fills at the stop
  * a candle that closes below the exit average sells at the close, minus slippage
  * the stop is checked before the trend-break exit inside a candle
  * open positions at the end close at the last close
  * the 25% drawdown kill switch is NOT simulated (it needs an owner reset)

A fixed test (tests/test_backtest_page.py) checks that this engine and
tools/research.Portfolio give identical trades and the same final numbers on
the same candles and settings, and that the browser copy (docs/backtest-engine.js)
gives the same numbers again.
"""

import bisect
import datetime as dt
import math
from zoneinfo import ZoneInfo

import ledger
import rules
from config import FUNDING_RATE_ANNUAL, SHORT_BORROW_RATE_DAILY

ENGINE_VERSION = 2  # v2: entries fill at the next candle's open after the signal candle
MAX_RISK_PCT = 0.02  # never risk more than 2% of equity per trade

DEFAULT_PARAMS = {
    "entry_ma": 100, "breakout": 55, "slope_lb": 5, "exit_ma": 100,
    "entry_type": "breakout",
    "stop_mode": "pct", "stop_value": 0.05, "atr_period": 14,
    "risk_pct": 0.01, "fee": 0.0010, "slippage": 0.000155, "starting_balance": 10000.0,
    # Volume confirmation gate (research only, default OFF): an entry also
    # needs the signal candle's volume above the rolling average by a factor.
    "volume_gate": False, "volume_lookback": 20, "volume_factor": 1.0, "volume_direction": False,
    # Fixed take profit in multiples of the stop distance at entry (0 = off).
    "take_profit_r": 0.0,
    # Trend shorts (default OFF): mirror the long rule and charge daily borrow.
    "allow_shorts": False,
    # Multi-timeframe trend confirmation (research only, default OFF).
    # timeframe is the entry bar size; confirm_timeframes lists slower closed
    # timeframes that must agree with the trend (e.g. ["30m", "1h"]).
    "timeframe": "15m", "confirm_timeframes": [],
    # Break-even stop after this many R of open profit (0 = off).
    "break_even_after_r": 0.0,
    # Leverage and Binance USD-M bracket cap (same calculator as the live bots).
    "leverage": 1.0, "leverage_max": 1.0,
}

PARAM_LIMITS = {
    # name: (min, max)
    "entry_ma": (2, 400), "exit_ma": (2, 400), "breakout": (2, 400), "slope_lb": (1, 60),
    "stop_value": (0.0001, 50.0), "atr_period": (2, 100), "risk_pct": (0.0001, MAX_RISK_PCT),
    "fee": (0.0, 0.05), "slippage": (0.0, 0.05), "starting_balance": (10.0, 10_000_000.0),
    "volume_lookback": (2, 400), "volume_factor": (1.0, 5.0),
    "take_profit_r": (0.0, 10.0), "break_even_after_r": (0.0, 10.0),
    "leverage": (1.0, 125.0), "leverage_max": (1.0, 125.0),
}


class ParamError(ValueError):
    """A backtest setting is outside what the page allows."""


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def volume_check(bars):
    """Check whether a series has usable volume. Never fills or invents volume.

    Usable means every bar has a numeric volume and enough of them are above
    zero (the gate needs a positive rolling average and positive signal-bar
    volume). Returns counts, first/last timestamp and a plain note.
    """
    n = len(bars)
    missing = zero = negative = 0
    usable = 0
    for b in bars:
        v = b.get("v")
        if v is None or (isinstance(v, float) and not math.isfinite(v)):
            missing += 1
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            missing += 1
            continue
        if fv < 0:
            negative += 1
        elif fv == 0:
            zero += 1
        else:
            usable += 1
    ok = n > 0 and missing == 0 and negative == 0 and zero == 0 and usable == n and usable >= 2
    if n == 0:
        note = "no bars"
    elif missing:
        note = f"volume missing on {missing} of {n} bars; series skipped, volume is never filled with a guess"
    elif negative:
        note = f"volume negative on {negative} of {n} bars; series skipped"
    elif zero:
        note = f"volume zero on {zero} of {n} bars; series skipped, volume is never filled with a guess"
    else:
        note = "volume present on every bar"
    return {"bars": n, "usable": bool(ok), "missing": missing, "zero": zero, "negative": negative,
            "positive": usable, "first_t": bars[0]["t"] if bars else None,
            "last_t": bars[-1]["t"] if bars else None, "note": note}


def volume_signal_ok(bars, i, lookback, factor, direction=False):
    """Volume confirmation for a signal on closed bar i (no lookahead).

    Rule: the signal bar's volume must be greater than the simple average of
    the last `lookback` closed bars ending at the signal bar times `factor`.
    With direction=True the signal bar must also show more volume than the
    previous bar and close at or above its open (price agrees with volume).
    Only bars closed at or before the signal bar are read.
    """
    lookback = int(lookback)
    if i + 1 < lookback or i < 0 or i >= len(bars):
        return False
    vols = []
    for b in bars[i - lookback + 1:i + 1]:
        v = b.get("v")
        if v is None:
            return False
        try:
            fv = float(v)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(fv) or fv < 0:
            return False
        vols.append(fv)
    avg = sum(vols) / lookback
    cur = vols[-1]
    if avg <= 0 or cur <= 0 or cur <= avg * float(factor):
        return False
    if direction:
        if i < 1 or vols[-2] <= 0 or cur <= vols[-2]:
            return False
        if bars[i]["c"] < bars[i]["o"]:
            return False
    return True


PERCOCO_DEFAULTS = {
    "strategy": "percoco", "pivot_n": 2, "atr_period": 14,
    "gap_age_limit": 16, "min_gap_atr": 0.25, "session": "all_day",
    "target_r": 4.0, "stop_type": "gap", "stop_buffer_atr": 0.1,
    "fee_mode": "taker", "fee": 0.0010, "maker_fee": 0.0002, "taker_fee": 0.00055,
    "slippage": 0.000155, "risk_pct": 0.01, "starting_balance": 10000.0,
    "leverage": 1.0, "leverage_max": 1.0, "allow_shorts": True,
}
NY_TZ = ZoneInfo("America/New_York")


def normalise_percoco_params(params=None):
    """Clean settings for the Percoco change-of-character + FVG strategy."""
    raw = dict(params or {})
    p = dict(PERCOCO_DEFAULTS)
    p.update({k: v for k, v in raw.items() if v is not None})

    def num(name, lo, hi, integer=False):
        try:
            v = float(p[name])
        except (TypeError, ValueError) as exc:
            raise ParamError(f"{name} must be a number") from exc
        if not math.isfinite(v):
            raise ParamError(f"{name} must be a finite number")
        v = min(max(v, lo), hi)
        return int(round(v)) if integer else v

    out = {
        "strategy": "percoco",
        "pivot_n": num("pivot_n", 1, 10, True),
        "atr_period": num("atr_period", 2, 100, True),
        "gap_age_limit": num("gap_age_limit", 1, 500, True),
        "min_gap_atr": num("min_gap_atr", 0.0, 10.0),
        "target_r": num("target_r", 0.5, 20.0),
        "stop_buffer_atr": num("stop_buffer_atr", 0.0, 5.0),
        "fee": num("fee", 0.0, 0.05),
        "maker_fee": num("maker_fee", 0.0, 0.05),
        "taker_fee": num("taker_fee", 0.0, 0.05),
        "slippage": num("slippage", 0.0, 0.05),
        "risk_pct": min(num("risk_pct", 0.0001, MAX_RISK_PCT), MAX_RISK_PCT),
        "starting_balance": num("starting_balance", 10.0, 10_000_000.0),
        "leverage": num("leverage", 1.0, 125.0),
        "leverage_max": num("leverage_max", 1.0, 125.0),
        "allow_shorts": _as_bool(p.get("allow_shorts", True)),
    }
    session = str(p.get("session") or "all_day").strip().lower()
    if session not in ("all_day", "ny_open"):
        raise ParamError("session must be 'all_day' or 'ny_open'")
    out["session"] = session
    stop_type = str(p.get("stop_type") or "gap").strip().lower()
    if stop_type not in ("gap", "swing"):
        raise ParamError("stop_type must be 'gap' or 'swing'")
    out["stop_type"] = stop_type
    fee_mode = str(p.get("fee_mode") or "taker").strip().lower()
    if fee_mode not in ("taker", "maker"):
        raise ParamError("fee_mode must be 'taker' or 'maker'")
    out["fee_mode"] = fee_mode
    if out["leverage_max"] < out["leverage"]:
        out["leverage_max"] = out["leverage"]
    raw_sbs = raw.get("slippage_by_symbol")
    if isinstance(raw_sbs, dict):
        sbs = {}
        for k, v in raw_sbs.items():
            try:
                fv = float(v)
            except (TypeError, ValueError) as exc:
                raise ParamError("slippage_by_symbol values must be numbers") from exc
            if not math.isfinite(fv) or fv < 0:
                raise ParamError("slippage_by_symbol values must be finite and non-negative")
            sbs[str(k)] = min(fv, 0.05)
        out["slippage_by_symbol"] = sbs
    return out


def normalise_params(params=None):
    """Return a clean parameter dict. Risk is capped at 2% (same as live maximum)."""
    raw = dict(params or {})
    strategy = str(raw.get("strategy") or "trend").strip().lower()
    if strategy in ("percoco", "percoco-model", "craig-percoco"):
        return normalise_percoco_params(params)
    if strategy in ("crypto-volume-breakout", "volume_breakout", "volume-breakout"):
        strategy = "volume-breakout"
        raw.setdefault("breakout", 55)
        raw.setdefault("volume_lookback", 20)
        raw.setdefault("volume_factor", 1.5)
        raw.setdefault("volume_direction", False)
        raw.setdefault("volume_gate", False)
        raw.setdefault("exit_ma", 20)
        raw.setdefault("stop_mode", "atr")
        raw.setdefault("stop_value", 1.5)
        raw.setdefault("atr_period", 14)
        raw.setdefault("allow_shorts", False)
    if strategy in ("crypto-pinbar", "pinbar"):
        strategy = "pinbar"
        raw.setdefault("pivot_n", 3)
        raw.setdefault("wick_ratio", 2.0)
        raw.setdefault("trend_ma", 20)
        raw.setdefault("exit_ma", 20)
        raw.setdefault("stop_atr", 0.25)
        raw.setdefault("atr_period", 14)
        raw.setdefault("allow_shorts", True)
        raw["stop_mode"] = "atr"
        raw["stop_value"] = raw.get("stop_atr", 0.25)
    if strategy in ("fifty-ema-breakout", "fifty_ema_breakout", "fifty"):
        strategy = "fifty-ema-breakout"
        raw.setdefault("fresh_breakout", True)
        raw.setdefault("pullback_n", 2)
        raw.setdefault("pullback_test", "either")
        raw.setdefault("stop_mode", "pullback_low")
        raw.setdefault("exit_mode", "ema_break")
        raw.setdefault("atr_period", 14)
        raw["allow_shorts"] = False
    if raw.get("stop_atr") is not None and raw.get("stop_value") is None:
        raw["stop_value"] = raw["stop_atr"]
        raw.setdefault("stop_mode", "atr")
    p = dict(DEFAULT_PARAMS)
    p.update({k: v for k, v in raw.items() if v is not None})
    out = {}
    for name, (lo, hi) in PARAM_LIMITS.items():
        try:
            v = float(p[name])
        except (TypeError, ValueError) as exc:
            raise ParamError(f"{name} must be a number") from exc
        if not math.isfinite(v):
            raise ParamError(f"{name} must be a finite number")
        if name in ("entry_ma", "exit_ma", "breakout", "slope_lb", "atr_period", "volume_lookback"):
            v = int(round(v))
        v = min(max(v, lo), hi)
        out[name] = v
    out["slope_lb"] = int(out["slope_lb"])
    out["atr_period"] = int(out["atr_period"])
    out["volume_lookback"] = int(out["volume_lookback"])
    out["volume_gate"] = _as_bool(p.get("volume_gate"))
    out["volume_direction"] = _as_bool(p.get("volume_direction"))
    out["allow_shorts"] = _as_bool(p.get("allow_shorts"))
    out["stop_mode"] = str(p.get("stop_mode") or "pct")
    if strategy == "fifty-ema-breakout":
        if out["stop_mode"] not in ("pullback_low", "atr"):
            raise ParamError("fifty-ema-breakout stop_mode must be 'pullback_low' or 'atr'")
        out["fresh_breakout"] = _as_bool(p.get("fresh_breakout", True))
        try:
            out["pullback_n"] = int(min(max(round(float(p.get("pullback_n", 2))), 1), 3))
        except (TypeError, ValueError) as exc:
            raise ParamError("pullback_n must be a number") from exc
        out["pullback_test"] = str(p.get("pullback_test") or "either").strip().lower()
        if out["pullback_test"] not in ("either", "lower_close", "dip_ema"):
            raise ParamError("pullback_test must be 'either', 'lower_close' or 'dip_ema'")
        out["exit_mode"] = str(p.get("exit_mode") or "ema_break").strip().lower()
        if out["exit_mode"] not in ("ema_break", "max_hold_1", "max_hold_3", "max_hold_5",
                                    "take_profit_1.5", "take_profit_2", "take_profit_3"):
            raise ParamError("unknown fifty-ema-breakout exit_mode")
        out["allow_shorts"] = False
    elif strategy == "pinbar":
        out["stop_mode"] = "atr"
        try:
            out["pivot_n"] = int(min(max(round(float(p.get("pivot_n", 3))), 2), 10))
            out["wick_ratio"] = min(max(float(p.get("wick_ratio", 2.0)), 0.5), 10.0)
            out["trend_ma"] = int(min(max(round(float(p.get("trend_ma", 20))), 2), 400))
            out["stop_atr"] = min(max(float(p.get("stop_atr", 0.25)), 0.0), 10.0)
        except (TypeError, ValueError) as exc:
            raise ParamError("pinbar settings must be numbers") from exc
        out["exit_mode"] = str(p.get("exit_mode") or "pinbar_exit").strip().lower()
        out["allow_shorts"] = _as_bool(p.get("allow_shorts", True))
    elif out["stop_mode"] not in ("pct", "atr"):
        raise ParamError("stop_mode must be 'pct' or 'atr'")
    out["entry_type"] = str(p.get("entry_type") or "breakout").strip().lower()
    if out["entry_type"] not in ("breakout", "cross"):
        raise ParamError("entry_type must be 'breakout' or 'cross'")
    if out["stop_mode"] == "pct" and out["stop_value"] >= 1.0:
        out["stop_value"] = 0.5  # a percent stop of 100% or more is not a stop
    out["risk_pct"] = min(out["risk_pct"], MAX_RISK_PCT)
    out["strategy"] = strategy
    entry_tf = str(p.get("timeframe") or "15m").strip().lower()
    try:
        entry_min = rules.timeframe_minutes(entry_tf)
    except ValueError as exc:
        raise ParamError(str(exc)) from exc
    raw_conf = p.get("confirm_timeframes")
    if raw_conf is None:
        raw_conf = []
    if isinstance(raw_conf, str):
        text = raw_conf.strip().lower()
        if text in ("", "off", "none", "false"):
            raw_conf = []
        elif text == "both":
            raw_conf = ["30m", "1h"]
        else:
            raw_conf = [x.strip() for x in text.split(",") if x.strip()]
    elif isinstance(raw_conf, (list, tuple)):
        expanded = []
        for x in raw_conf:
            text = str(x).strip().lower()
            if not text:
                continue
            if text == "both":
                expanded.extend(["30m", "1h"])
            else:
                expanded.append(text)
        raw_conf = expanded
    else:
        raise ParamError("confirm_timeframes must be a list or comma-separated string")
    confirm_tfs = []
    for tf in raw_conf:
        try:
            slow_min = rules.timeframe_minutes(tf)
        except ValueError as exc:
            raise ParamError(str(exc)) from exc
        if slow_min <= entry_min:
            raise ParamError(f"confirm timeframe {tf} must be slower than entry timeframe {entry_tf}")
        if slow_min % entry_min != 0:
            raise ParamError(f"confirm timeframe {tf} must be a whole multiple of entry timeframe {entry_tf}")
        if tf not in confirm_tfs:
            confirm_tfs.append(tf)
    out["timeframe"] = entry_tf
    out["confirm_timeframes"] = confirm_tfs
    raw_sbs = raw.get("slippage_by_symbol")
    if isinstance(raw_sbs, dict):
        sbs = {}
        for k, v in raw_sbs.items():
            try:
                fv = float(v)
            except (TypeError, ValueError) as exc:
                raise ParamError("slippage_by_symbol values must be numbers") from exc
            if not math.isfinite(fv) or fv < 0:
                raise ParamError("slippage_by_symbol values must be finite and non-negative")
            sbs[str(k)] = min(fv, 0.05)
        out["slippage_by_symbol"] = sbs
    return out


def rule_profile(params):
    """Map backtest parameters onto the dict rules.py expects."""
    p = normalise_params(params)
    return {
        "ma_period": p["entry_ma"], "breakout": p["breakout"], "slope_lb": p["slope_lb"],
        "exit_ma": p["exit_ma"], "entry_type": p["entry_type"],
        "stop_mode": p["stop_mode"], "stop_value": p["stop_value"],
        "atr_period": p["atr_period"], "risk_pct": p["risk_pct"],
        "strategy": p["strategy"], "volume_lookback": p["volume_lookback"],
        "volume_factor": p["volume_factor"], "volume_direction": p["volume_direction"],
    }


def stop_text(params, stop, entry, atr_value):
    """Plain words for the hard stop of one trade."""
    p = normalise_params(params)
    if p["stop_mode"] == "atr":
        return (f"Hard stop at {rules.fmt_price(stop)} = {p['stop_value']:g} x ATR({p['atr_period']}) "
                f"({rules.fmt_price(atr_value)} below the {rules.fmt_price(entry)} entry); never moved")
    return f"Hard stop at {rules.fmt_price(stop)} = {p['stop_value'] * 100:g}% below the {rules.fmt_price(entry)} entry; never moved"


def trade_extra_stats(trades):
    """Trade-quality stats used by every result and the bot score card.

    A losing streak is consecutive losing closed trades in exit order.
    Worst losing days is the longest run of trading days (UTC exit date)
    whose summed P&L is below zero; a profitable or flat trading day resets
    the run, and days with no closed trade are skipped.
    """
    ordered = sorted(trades, key=lambda x: (x.get("exit_t", 0), x.get("entry_t", 0)))
    wins = [x for x in ordered if x.get("pnl", 0.0) > 0]
    losses = [x for x in ordered if x.get("pnl", 0.0) <= 0]
    gp = sum(x.get("pnl", 0.0) for x in wins)
    gl = -sum(x.get("pnl", 0.0) for x in losses)
    avg_win = (gp / len(wins)) if wins else 0.0
    avg_loss = (gl / len(losses)) if losses else 0.0
    avg_trade = (sum(x.get("pnl", 0.0) for x in ordered) / len(ordered)) if ordered else 0.0
    streak = longest = 0
    for x in ordered:
        if x.get("pnl", 0.0) <= 0:
            streak += 1
            if streak > longest:
                longest = streak
        else:
            streak = 0
    by_day = {}
    for x in ordered:
        day = int(x.get("exit_t", 0) // 86400)
        by_day[day] = by_day.get(day, 0.0) + x.get("pnl", 0.0)
    day_streak = worst_days = 0
    for day in sorted(by_day):
        if by_day[day] < 0:
            day_streak += 1
            if day_streak > worst_days:
                worst_days = day_streak
        else:
            day_streak = 0
    return {
        "avg_trade_usd": avg_trade,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "avg_win_loss_ratio": (avg_win / avg_loss) if avg_loss > 0 else None,
        "longest_losing_streak": longest,
        "worst_losing_days": worst_days,
    }


def _slip_for(slips, key, pair, default):
    v = slips.get(key)
    if v is None:
        v = slips.get(pair)
    return float(default) if v is None else float(v)


def _window_size(rp, exit_ma):
    need = rules.min_candles(rp)
    return max(need, int(exit_ma) + 1, rp.get("atr_period", 14) + 2)


def _sma_list(closes, period):
    out = [None] * len(closes)
    for i in range(period - 1, len(closes)):
        out[i] = sum(closes[i - period + 1:i + 1]) / period
    return out


def _sma_series(closes, period):
    """Rolling SMA list, same addition/subtraction order as the JS engine."""
    n = len(closes)
    out = [None] * n
    if period <= 0 or n < period:
        return out
    run = sum(closes[:period])
    out[period - 1] = run / period
    for i in range(period, n):
        run += closes[i] - closes[i - period]
        out[i] = run / period
    return out


def _confirmation_maps(bars, entry_min, confirm_tfs, rp):
    """Per entry bar and slower timeframe: long/short agreement flags.

    Slower candles are resampled from the entry bars. A slower candle is used
    only once its close (bucket start + slower length) is at or before the
    signal close (entry bar start + entry length). Flags use the same MA and
    slope check as rules.trend_agrees.
    """
    result = {}
    ma_period = int(rp["ma_period"])
    slope_lb = int(rp["slope_lb"])
    need = ma_period + slope_lb
    for tf in confirm_tfs:
        slow_min = rules.timeframe_minutes(tf)
        slow_sec = slow_min * 60
        slow = rules.resample_closed(bars, entry_min, slow_min)
        closes = [b["c"] for b in slow]
        mas = _sma_series(closes, ma_period)
        long_flags = [False] * len(bars)
        short_flags = [False] * len(bars)
        j = -1
        n_slow = len(slow)
        for i, bar in enumerate(bars):
            signal_close = int(bar["t"]) + entry_min * 60
            while j + 1 < n_slow and int(slow[j + 1]["t"]) + slow_sec <= signal_close:
                j += 1
            if j >= need - 1:
                ma = mas[j]
                ma_prev = mas[j - slope_lb]
                if ma is not None and ma_prev is not None:
                    close = closes[j]
                    long_flags[i] = close > ma and ma > ma_prev
                    short_flags[i] = close < ma and ma < ma_prev
        result[tf] = (long_flags, short_flags)
    return result


def _is_ny_open(ts):
    """True for the first two hours of the New York cash session (09:30-11:30 ET)."""
    local = dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).astimezone(NY_TZ)
    mins = local.hour * 60 + local.minute
    return 9 * 60 + 30 <= mins < 11 * 60 + 30


def _percoco_entry_fee(p):
    return p["maker_fee"] if p["fee_mode"] == "maker" else p["fee"]


def _percoco_exit_fee(p, kind):
    if p["fee_mode"] == "maker":
        return p["maker_fee"] if kind == "target" else p["taker_fee"]
    return p["fee"]


def _percoco_one(key, label, pair, bars, events, p, start_ts, end_ts):
    """Run the Percoco model on one symbol with its own wallet."""
    times = [b["t"] for b in bars]
    highs = [b["h"] for b in bars]
    lows = [b["l"] for b in bars]
    start_idx = bisect.bisect_left(times, int(start_ts))
    end_idx = bisect.bisect_right(times, int(end_ts)) - 1
    if end_idx < start_idx or end_idx < 0:
        return {"trades": [], "curve": [], "stats": {
            "trades": 0, "wins": 0, "losses": 0, "win_rate_pct": None,
            "total_return_pct": 0.0, "final_equity": p["starting_balance"],
            "max_drawdown_pct": 0.0, "fees_paid": 0.0, "borrow_paid": 0.0,
            "funding_paid": 0.0, "profit_factor": None, "setups": 0, "entries": 0,
            "exit_kinds": {}, "start_ts": start_ts, "end_ts": end_ts, "bars_in_range": 0,
            "first_bar_t": None, "last_bar_t": None, "avg_win_r": 0.0, "avg_loss_r": 0.0,
            "avg_trade_r": 0.0, **trade_extra_stats([])}}
    slip = _slip_for(p.get("slippage_by_symbol") or {}, key, pair, p["slippage"])
    fee_entry = _percoco_entry_fee(p)
    fee_stop_size = _percoco_exit_fee(p, "stop")
    borrow_rate = SHORT_BORROW_RATE_DAILY
    pivot_n = p["pivot_n"]
    buffered_events = [e for e in events
                       if start_idx <= e["c"] < end_idx
                       and e["size_atr"] >= p["min_gap_atr"]
                       and (p["allow_shorts"] or e["side"] == "long")]
    buffered_events.sort(key=lambda e: (e["c"], e["d"]))
    setups_count = len(buffered_events)

    cash = float(p["starting_balance"])
    peak = cash
    max_dd = 0.0
    trades = []
    curve = []
    pending = None
    pos = None
    entries = 0
    age_limit = p["gap_age_limit"]
    session_ny = p["session"] == "ny_open"

    def mark(t, eq):
        nonlocal peak, max_dd
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        curve.append((t, eq))

    def eq_mark(pos_, price, ts):
        if pos_["side"] == "short":
            unreal = pos_["qty"] * (pos_["entry_price"] - price)
        else:
            unreal = pos_["qty"] * (price - pos_["entry_price"])
        borrow = pos_["notional"] * borrow_rate * max(0, ts - pos_["entry_t"]) / 86400.0
        return cash + pos_["margin"] + unreal - borrow

    def close_pos(pos_, raw, kind, idx, ts):
        nonlocal cash
        side = pos_["side"]
        exit_price = raw * (1.0 - slip) if side == "long" else raw * (1.0 + slip)
        fee_rate = _percoco_exit_fee(p, kind)
        fee_out = pos_["qty"] * exit_price * fee_rate
        gross = (pos_["qty"] * (exit_price - pos_["entry_price"]) if side == "long"
                 else pos_["qty"] * (pos_["entry_price"] - exit_price))
        returned = pos_["margin"] + gross - fee_out
        cash += returned
        borrow = pos_["notional"] * borrow_rate * max(0, ts - pos_["entry_t"]) / 86400.0
        cash -= borrow
        pnl = gross - pos_["entry_fee"] - fee_out - borrow
        risk_dist = pos_["risk_dist"]
        denom = pos_["qty"] * risk_dist
        r_mult = pnl / denom if denom > 0 else 0.0
        cost = pos_["qty"] * pos_["entry_price"]
        trades.append({
            "symbol": key, "label": label, "side": side,
            "entry_t": pos_["entry_t"], "exit_t": ts, "entry_i": pos["entry_i"], "exit_i": idx,
            "entry_price": pos_["entry_price"], "exit_price": exit_price, "qty": pos_["qty"],
            "pnl": pnl, "pnl_pct": (pnl / cost * 100.0) if cost > 0 else 0.0,
            "r_multiple": r_mult, "fees": pos_["entry_fee"] + fee_out, "borrow": borrow,
            "margin": pos_["margin"], "notional": pos_["notional"],
            "exit_kind": kind, "stop_initial": pos_["initial_stop"], "stop_final": pos_["stop"],
            "target": pos_["target"], "risk_dist": risk_dist, "be_armed": pos_["be_armed"],
            "entry_reason": pos_["entry_reason"], "exit_reason": kind,
        })
        mark(ts, cash)

    def open_pos(event, bar, idx):
        nonlocal cash, pos, entries
        side = event["side"]
        base_stop = event["stop_gap"] if p["stop_type"] == "gap" else event["stop_swing"]
        mid = event["mid"]
        if side == "long":
            entry_price = mid * (1.0 + slip)
            if base_stop <= 0 or base_stop >= entry_price:
                return False
        else:
            entry_price = mid * (1.0 - slip)
            if base_stop <= entry_price:
                return False
        c = ledger.calc_trade(
            cash, cash, entry_price, base_stop, fee_rate=fee_entry, side=side,
            leverage=p["leverage"], leverage_max=p["leverage_max"],
            risk_mode="pct", risk_value=p["risk_pct"], exit_slippage=slip,
            exit_fee_rate=fee_stop_size, funding_rate=FUNDING_RATE_ANNUAL, pair=pair)
        if c["skip"] or c["qty"] <= 0:
            return False
        qty = c["qty"]
        entry_fee = c["entry_fee"]
        margin = c["margin"]
        cash -= margin + entry_fee
        risk_dist = abs(entry_price - base_stop)
        target = (entry_price + p["target_r"] * risk_dist if side == "long"
                  else entry_price - p["target_r"] * risk_dist)
        reason = (f"Percoco {side}: CHOCH at {event['t_d']}, FVG {event['gap_bottom']:.6g}-"
                  f"{event['gap_top']:.6g}, midpoint limit {mid:.6g}, stop {base_stop:.6g}, "
                  f"target {p['target_r']:g}R at {target:.6g}.")
        pos = {
            "side": side, "qty": qty, "entry_price": entry_price, "entry_fee": entry_fee,
            "stop": base_stop, "initial_stop": base_stop, "target": target, "risk_dist": risk_dist,
            "margin": margin, "notional": c["notional"], "entry_t": bar["t"], "entry_i": idx,
            "next_i": idx + 1, "be_armed": False, "entry_reason": reason,
        }
        entries += 1
        mark(bar["t"], eq_mark(pos, bar["c"], bar["t"]))
        return True

    def run_position(up_to_idx):
        nonlocal pos
        while pos is not None:
            j = pos["next_i"]
            if j > up_to_idx:
                break
            bar = bars[j]
            side = pos["side"]
            stop = pos["stop"]
            raw = None
            kind = None
            if side == "long":
                if bar["o"] <= stop:
                    raw = bar["o"]
                    kind = "break_even" if pos["be_armed"] else "stop_gap"
                elif bar["l"] <= stop:
                    raw = stop
                    kind = "break_even" if pos["be_armed"] else "stop"
                elif bar["h"] >= pos["target"]:
                    raw = pos["target"]
                    kind = "target"
            else:
                if bar["o"] >= stop:
                    raw = bar["o"]
                    kind = "break_even" if pos["be_armed"] else "stop_gap"
                elif bar["h"] >= stop:
                    raw = stop
                    kind = "break_even" if pos["be_armed"] else "stop"
                elif bar["l"] <= pos["target"]:
                    raw = pos["target"]
                    kind = "target"
            if kind is not None:
                close_pos(pos, raw, kind, j, bar["t"])
                pos = None
                break
            mark(bar["t"], eq_mark(pos, bar["c"], bar["t"]))
            pidx = j - pivot_n
            if (not pos["be_armed"] and pidx > pos["entry_i"]
                    and pidx - pivot_n >= 0 and pidx + pivot_n == j):
                if side == "long":
                    hp = highs[pidx]
                    if (hp > pos["entry_price"]
                            and hp > max(highs[pidx - pivot_n:pidx])
                            and hp > max(highs[pidx + 1:j + 1])):
                        pos["stop"] = max(pos["stop"], pos["entry_price"])
                        pos["be_armed"] = True
                else:
                    lp = lows[pidx]
                    if (lp < pos["entry_price"]
                            and lp < min(lows[pidx - pivot_n:pidx])
                            and lp < min(lows[pidx + 1:j + 1])):
                        pos["stop"] = min(pos["stop"], pos["entry_price"])
                        pos["be_armed"] = True
            pos["next_i"] = j + 1

    def advance_pending(up_to_idx):
        nonlocal pending, pos
        while pending is not None:
            j = pending["next_i"]
            if j > up_to_idx:
                break
            event = pending["event"]
            if j - event["c"] > age_limit:
                pending = None
                break
            bar = bars[j]
            if session_ny and not _is_ny_open(bar["t"]):
                pending["next_i"] = j + 1
                continue
            mid = event["mid"]
            if event["side"] == "long":
                if bar["l"] <= mid <= bar["h"]:
                    pending = None
                    open_pos(event, bar, j)
                    break
                if bar["c"] < event["gap_bottom"]:
                    pending = None
                    break
            else:
                if bar["h"] >= mid >= bar["l"]:
                    pending = None
                    open_pos(event, bar, j)
                    break
                if bar["c"] > event["gap_top"]:
                    pending = None
                    break
            pending["next_i"] = j + 1

    for event in buffered_events:
        c_idx = event["c"]
        if pos is not None:
            run_position(c_idx)
            if pos is not None:
                continue
        if pending is not None:
            advance_pending(c_idx)
            if pos is not None:
                continue
        pending = {"event": event, "next_i": c_idx + 1}

    if pending is not None:
        advance_pending(end_idx)
    if pos is not None:
        run_position(end_idx)
    if pos is not None:
        bar = bars[end_idx]
        close_pos(pos, bar["c"], "end_of_data", end_idx, bar["t"])
        pos = None

    wins = [x for x in trades if x["pnl"] > 0]
    gross_profit = sum(x["pnl"] for x in wins)
    gross_loss = -sum(x["pnl"] for x in trades if x["pnl"] <= 0)
    extra = trade_extra_stats(trades)
    win_rs = [x["r_multiple"] for x in trades if x["pnl"] > 0]
    loss_rs = [x["r_multiple"] for x in trades if x["pnl"] <= 0]
    first_bar = bars[start_idx]
    last_bar = bars[end_idx]
    bh = None
    if first_bar["o"] > 0:
        bh = ((last_bar["c"] * (1.0 - slip) * (1.0 - fee_entry))
              / (first_bar["o"] * (1.0 + slip) * (1.0 + fee_entry)) - 1.0) * 100.0
    stats = {
        "trades": len(trades), "wins": len(wins), "losses": len(trades) - len(wins),
        "win_rate_pct": (len(wins) / len(trades) * 100.0) if trades else None,
        "total_return_pct": (cash / p["starting_balance"] - 1.0) * 100.0,
        "final_equity": cash,
        "max_drawdown_pct": max_dd,
        "fees_paid": sum(x["fees"] for x in trades),
        "borrow_paid": sum(x["borrow"] for x in trades),
        "funding_paid": 0.0,
        "profit_factor": (gross_profit / gross_loss) if gross_loss > 0 else None,
        "setups": setups_count, "entries": entries,
        "exit_kinds": {k: sum(1 for x in trades if x["exit_kind"] == k)
                       for k in sorted({x["exit_kind"] for x in trades})},
        "avg_win_r": (sum(win_rs) / len(win_rs)) if win_rs else 0.0,
        "avg_loss_r": (sum(loss_rs) / len(loss_rs)) if loss_rs else 0.0,
        "avg_trade_r": (sum(x["r_multiple"] for x in trades) / len(trades)) if trades else 0.0,
        **extra,
        "start_ts": start_ts, "end_ts": end_ts, "bars_in_range": end_idx - start_idx + 1,
        "first_bar_t": first_bar["t"], "last_bar_t": last_bar["t"], "buy_hold_pct": bh,
    }
    return {"trades": trades, "curve": curve, "stats": stats}


def _simulate_percoco(series, p, start_ts, end_ts, events_by_key=None):
    parts = []
    all_trades = []
    events_cache = events_by_key or {}
    for s in series:
        key = s["key"]
        label = s.get("label", key)
        pair = s.get("pair") or label
        bars = sorted(s["bars"], key=lambda b: b["t"])
        events = events_cache.get(key)
        if events is None:
            events = rules.percoco_setups(bars, p["pivot_n"], p["atr_period"], p["stop_buffer_atr"])
        res = _percoco_one(key, label, pair, bars, events, p, start_ts, end_ts)
        parts.append(res)
        all_trades.extend(res["trades"])
    if len(parts) == 1:
        res = parts[0]
        return {"engine_version": ENGINE_VERSION, "params": p, "trades": res["trades"],
                "stats": res["stats"], "curve": res["curve"], "ma": {}}
    start_total = p["starting_balance"] * len(parts)
    total_pnl = sum(x["pnl"] for x in all_trades)
    wins = [x for x in all_trades if x["pnl"] > 0]
    gp = sum(x["pnl"] for x in wins)
    gl = -sum(x["pnl"] for x in all_trades if x["pnl"] <= 0)
    win_rs = [x["r_multiple"] for x in all_trades if x["pnl"] > 0]
    loss_rs = [x["r_multiple"] for x in all_trades if x["pnl"] <= 0]
    extra = trade_extra_stats(all_trades)
    stats = {
        "trades": len(all_trades), "wins": len(wins), "losses": len(all_trades) - len(wins),
        "win_rate_pct": (len(wins) / len(all_trades) * 100.0) if all_trades else None,
        "total_return_pct": total_pnl / start_total * 100.0 if start_total > 0 else 0.0,
        "final_equity": start_total + total_pnl,
        "max_drawdown_pct": max((x["stats"]["max_drawdown_pct"] for x in parts), default=0.0),
        "fees_paid": sum(x["fees"] for x in all_trades),
        "borrow_paid": sum(x["borrow"] for x in all_trades),
        "funding_paid": 0.0,
        "profit_factor": (gp / gl) if gl > 0 else None,
        "setups": sum(x["stats"].get("setups", 0) for x in parts),
        "entries": sum(x["stats"].get("entries", 0) for x in parts),
        "exit_kinds": {k: sum(1 for x in all_trades if x["exit_kind"] == k)
                       for k in sorted({x["exit_kind"] for x in all_trades})},
        "avg_win_r": (sum(win_rs) / len(win_rs)) if win_rs else 0.0,
        "avg_loss_r": (sum(loss_rs) / len(loss_rs)) if loss_rs else 0.0,
        "avg_trade_r": (sum(x["r_multiple"] for x in all_trades) / len(all_trades)) if all_trades else 0.0,
        **extra,
        "start_ts": start_ts, "end_ts": end_ts,
        "bars_in_range": sum(x["stats"].get("bars_in_range", 0) for x in parts),
    }
    curve = []
    for res in parts:
        curve.extend(res["curve"])
    curve.sort(key=lambda x: x[0])
    return {"engine_version": ENGINE_VERSION, "params": p, "trades": all_trades,
            "stats": stats, "curve": curve, "ma": {}}


def simulate(series, params=None, start_ts=0, end_ts=10 ** 12, events_by_key=None):
    """Run the rules over past candles.

    series: list of {"key": "BTCUSD", "label": "BTC/USD", "bars": [{t,o,h,l,c}]}
            Bars are oldest first and cover the full history (bars before
            start_ts are used only for indicator warm-up).
    returns: {"params", "engine_version", "trades", "stats", "curve", "ma"}
    """
    p = normalise_params(params)
    if p["strategy"] == "percoco":
        return _simulate_percoco(series, p, start_ts, end_ts, events_by_key=events_by_key)
    if p["strategy"] == "pinbar":
        return _simulate_pinbar(series, p, start_ts, end_ts)
    if p["strategy"] == "fifty-ema-breakout":
        return _simulate_fifty(series, p, start_ts, end_ts)
    rp = rule_profile(p)
    is_volume = p["strategy"] == "volume-breakout"
    exit_ma = p["exit_ma"]
    W = _window_size(rp, exit_ma)
    if is_volume:
        W = max(W, rules.volume_min_candles(rp))
    fee, slip, risk = p["fee"], p["slippage"], p["risk_pct"]
    slips = p.get("slippage_by_symbol") or {}
    tp_r = p["take_profit_r"]
    be_after_r = p.get("break_even_after_r", 0.0)
    entry_min = rules.timeframe_minutes(p.get("timeframe", "15m"))
    confirm_tfs = p.get("confirm_timeframes") or []
    allow_shorts = p["allow_shorts"]
    borrow_rate = SHORT_BORROW_RATE_DAILY
    start_balance = p["starting_balance"]
    leverage = p["leverage"]
    leverage_max = p["leverage_max"]
    funding_rate = FUNDING_RATE_ANNUAL

    prep = {}
    for s in series:
        bars = sorted(s["bars"], key=lambda b: b["t"])
        prep[s["key"]] = {"label": s.get("label", s["key"]),
                          "pair": s.get("pair") or s.get("label", s["key"]), "bars": bars,
                          "closes": [b["c"] for b in bars],
                          "index": {b["t"]: i for i, b in enumerate(bars)}}
        if confirm_tfs:
            prep[s["key"]]["confirm"] = _confirmation_maps(bars, entry_min, confirm_tfs, rp)
    keys = [s["key"] for s in series]
    signals_raw = 0
    signals_blocked = 0
    signals_confirmed = 0
    signals_blocked_by_tf = {}

    timestamps = sorted({b["t"] for k in keys for b in prep[k]["bars"] if start_ts <= b["t"] <= end_ts})

    cash = start_balance
    positions = {}
    pending = {}  # key -> entry signal waiting for the next candle's open
    trades = []
    last_close = {}
    curve = []
    peak = start_balance
    max_dd = 0.0
    held_slots = 0
    total_slots = 0

    def equity():
        total = cash
        for k, pos in positions.items():
            if pos.get("side") == "short":
                total += pos["margin"] + pos["qty"] * (pos["entry_price"] - last_close[k])
            else:
                total += pos["margin"] + pos["qty"] * (last_close[k] - pos["entry_price"])
        return total

    for t in timestamps:
        # Accrue funding on the borrowed part of perp positions (zero at 1x).
        for k, pos in positions.items():
            sec = t - pos.get("funding_ts", t)
            if sec > 0:
                borrowed = max(0.0, pos["notional"] - pos["margin"])
                cost_f = borrowed * funding_rate * sec / (365.0 * 86400.0)
                if cost_f:
                    cash -= cost_f
                    pos["funding_paid"] = pos.get("funding_paid", 0.0) + cost_f
                pos["funding_ts"] = t
        # Accrue simple daily borrow cost on open short notional (assumption).
        for k, pos in positions.items():
            if pos.get("side") != "short":
                continue
            sec = t - pos["borrow_ts"]
            if sec > 0:
                cost_b = pos["notional"] * borrow_rate * sec / 86400.0
                cash -= cost_b
                pos["borrow_paid"] += cost_b
                pos["borrow_ts"] = t
        for key in keys:
            pr = prep[key]
            sl = _slip_for(slips, key, pr.get("pair"), slip)
            i = pr["index"].get(t)
            if i is None:
                continue
            bars = pr["bars"]
            bar = bars[i]
            # 1) a signal from the previous candle fills at THIS candle's open.
            sig = pending.pop(key, None)
            if sig is not None and key not in positions:
                side = sig.get("side", "long")
                price = bar["o"] * (1.0 - sl) if side == "short" else bar["o"] * (1.0 + sl)
                stop = rules.stop_for(rp, price, sig["atr"], side="short") if side == "short" else rules.stop_for(rp, price, sig["atr"])
                if stop is not None:
                    c = ledger.calc_trade(equity(), cash, price, stop, fee_rate=fee, side=side,
                                          leverage=leverage, leverage_max=leverage_max,
                                          risk_mode="pct", risk_value=risk, exit_slippage=sl,
                                          exit_fee_rate=fee, funding_rate=funding_rate,
                                          pair=pr.get("pair"))
                    if not c["skip"] and c["qty"] > 0:
                        qty = c["qty"]
                        entry_fee = c["entry_fee"]
                        margin = c["margin"]
                        cash -= margin + entry_fee
                        positions[key] = {
                            "side": side, "qty": qty, "entry_price": price, "entry_fee": entry_fee, "stop": stop,
                            "entry_time": t, "entry_i": i, "bars": 0, "entry_reason": sig["reason"],
                            "target": ((price - tp_r * (stop - price)) if side == "short" else
                                       (price + tp_r * (price - stop))) if tp_r > 0 else None,
                            "margin": margin, "notional": c["notional"],
                            "leverage": c["leverage_used"], "leverage_set": c["leverage_set"],
                            "effective_leverage_cap": c.get("effective_leverage_cap"),
                            "liquidation_price": c.get("liquidation_price"),
                            "maintenance_margin_rate": c.get("maintenance_margin_rate"),
                            "bracket": c.get("bracket"), "bracket_capped": bool(c.get("bracket_capped")),
                            "funding_ts": t, "funding_paid": 0.0,
                            "borrow_ts": t, "borrow_paid": 0.0, "tp_pending": False,
                            "best_price": price, "stop_dist": abs(price - stop),
                            "break_even_armed": False, "calculator": c,
                        }
            last_close[key] = bar["c"]
            total_slots += 1
            win = bars[max(0, i - W + 1):i + 1]

            pos = positions.get(key)
            if pos is not None:
                held_slots += 1
                stop = pos["stop"]
                target = pos.get("target")
                side = pos.get("side", "long")
                exit_price = None
                kind = None
                reason = None
                if side == "short":
                    liq = pos.get("liquidation_price")
                    if pos.get("tp_pending"):
                        exit_price, kind = bar["o"] * (1.0 + sl), "take_profit"
                        reason = (f"Take profit reached: the candle low touched the target "
                                  f"{rules.fmt_price(target)} = entry - {tp_r:g} x stop distance. Bought back at the "
                                  f"next candle open {rules.fmt_price(bar['o'])} plus {sl * 100:g}% slippage.")
                    elif liq is not None and bar["o"] >= liq:
                        exit_price, kind = bar["o"] * (1.0 + sl), "liquidation"
                        reason = (f"Liquidated at the open: the candle opened at {rules.fmt_price(bar['o'])}, "
                                  f"above the liquidation price {rules.fmt_price(liq)}. Bought back at "
                                  f"{rules.fmt_price(exit_price)} ({sl * 100:g}% slippage). Margin lost.")
                    elif bar["o"] >= stop:
                        exit_price, kind = bar["o"] * (1.0 + sl), "stop_gap"
                        reason = (f"Hard stop hit at the open: the candle opened at {rules.fmt_price(bar['o'])}, "
                                  f"above the stop {rules.fmt_price(stop)}. Bought back at {rules.fmt_price(exit_price)} "
                                  f"({sl * 100:g}% slippage).")
                    elif bar["h"] >= stop:
                        exit_price, kind = stop * (1.0 + sl), "stop"
                        reason = (f"Hard stop hit: the price rose to the stop {rules.fmt_price(stop)}. "
                                  f"Bought back at {rules.fmt_price(exit_price)} ({sl * 100:g}% slippage).")
                    elif target is not None and bar["l"] <= target:
                        pos["tp_pending"] = True
                    else:
                        ex = rules.evaluate_exit(win, rp, side="short")
                        if ex["broken"]:
                            exit_price, kind = bar["c"] * (1.0 + sl), "trend_break"
                            reason = (f"Trend broken: the candle closed at {rules.fmt_price(bar['c'])}, above the "
                                      f"{exit_ma}-bar average {rules.fmt_price(ex['ma'])}. Bought back at "
                                      f"{rules.fmt_price(exit_price)} (close plus {sl * 100:g}% slippage).")
                else:
                    if is_volume and pos.get("exit_pending"):
                        # The close fell below the exit average on the prior daily
                        # candle; the sale fills at this daily open with slippage.
                        exit_price, kind = bar["o"] * (1.0 - sl), "volume_exit"
                        reason = (f"Volume exit: the prior daily candle closed below the {exit_ma}-bar average. "
                                  f"Sold at the next candle open {rules.fmt_price(bar['o'])} minus "
                                  f"{sl * 100:g}% slippage.")
                    elif pos.get("tp_pending"):
                        # The take-profit target was reached on an earlier candle;
                        # fill at this candle's open like every other exit.
                        exit_price, kind = bar["o"] * (1.0 - sl), "take_profit"
                        reason = (f"Take profit reached: the candle high touched the target "
                                  f"{rules.fmt_price(target)} = entry + {tp_r:g} x stop distance. Sold at the "
                                  f"next candle open {rules.fmt_price(bar['o'])} minus {sl * 100:g}% slippage.")
                    elif pos.get("liquidation_price") is not None and bar["o"] <= pos["liquidation_price"]:
                        exit_price, kind = bar["o"] * (1.0 - sl), "liquidation"
                        reason = (f"Liquidated at the open: the candle opened at {rules.fmt_price(bar['o'])}, "
                                  f"below the liquidation price {rules.fmt_price(pos['liquidation_price'])}. "
                                  f"Sold at {rules.fmt_price(exit_price)} ({sl * 100:g}% slippage). Margin lost.")
                    elif bar["o"] <= stop:
                        exit_price, kind = bar["o"] * (1.0 - sl), "stop_gap"
                        reason = (f"Hard stop hit at the open: the candle opened at {rules.fmt_price(bar['o'])}, "
                                  f"below the stop {rules.fmt_price(stop)}. Sold at {rules.fmt_price(exit_price)} "
                                  f"({sl * 100:g}% slippage).")
                    elif bar["l"] <= stop:
                        exit_price, kind = stop * (1.0 - sl), "stop"
                        reason = (f"Hard stop hit: the price fell to the stop {rules.fmt_price(stop)}. "
                                  f"Sold at {rules.fmt_price(exit_price)} ({sl * 100:g}% slippage).")
                    elif target is not None and bar["h"] >= target:
                        # Reached the target on this candle: exit at the NEXT open.
                        pos["tp_pending"] = True
                    else:
                        ex = rules.evaluate_volume_exit(win, rp) if is_volume else rules.evaluate_exit(win, rp)
                        if ex["broken"]:
                            if is_volume:
                                pos["exit_pending"] = True
                            else:
                                exit_price, kind = bar["c"] * (1.0 - sl), "trend_break"
                                reason = (f"Trend broken: the candle closed at {rules.fmt_price(bar['c'])}, below the "
                                          f"{exit_ma}-bar average {rules.fmt_price(ex['ma'])}. Sold at "
                                          f"{rules.fmt_price(exit_price)} (close minus {sl * 100:g}% slippage).")
                if exit_price is not None:
                    fee_out = pos["qty"] * exit_price * fee
                    gross = (pos["qty"] * (pos["entry_price"] - exit_price) if side == "short"
                             else pos["qty"] * (exit_price - pos["entry_price"]))
                    returned = pos["margin"] + gross - fee_out
                    if kind == "liquidation":
                        returned = max(0.0, returned)
                    cash += returned
                    cost = pos["qty"] * pos["entry_price"]
                    pnl = (returned - pos["margin"]) - pos["entry_fee"] - pos.get("funding_paid", 0.0) - pos.get("borrow_paid", 0.0)
                    trades.append({
                        "symbol": key, "label": pr["label"], "side": side,
                        "entry_t": pos["entry_time"], "exit_t": t,
                        "entry_i": pos["entry_i"], "exit_i": i,
                        "entry_price": pos["entry_price"], "exit_price": exit_price, "qty": pos["qty"],
                        "pnl": pnl, "pnl_pct": pnl / cost * 100.0, "fees": pos["entry_fee"] + fee_out,
                        "borrow": pos.get("borrow_paid", 0.0),
                        "funding": pos.get("funding_paid", 0.0),
                        "margin": pos["margin"], "notional": pos["notional"],
                        "leverage": pos.get("leverage"), "effective_leverage_cap": pos.get("effective_leverage_cap"),
                        "liquidation_price": pos.get("liquidation_price"),
                        "maintenance_margin_rate": pos.get("maintenance_margin_rate"),
                        "bracket_capped": pos.get("bracket_capped"), "calculator": pos.get("calculator"),
                        "exit_kind": kind, "bars": pos["bars"], "stop": stop, "target": pos.get("target"),
                        "entry_reason": pos["entry_reason"], "exit_reason": reason,
                    })
                    del positions[key]
                    pos = None
                else:
                    if be_after_r > 0 and pos is not None:
                        side_now = pos.get("side", "long")
                        if side_now == "short":
                            best = min(pos["best_price"], bar["l"])
                            fav = pos["entry_price"] - best
                        else:
                            best = max(pos["best_price"], bar["h"])
                            fav = best - pos["entry_price"]
                        pos["best_price"] = best
                        if (not pos["break_even_armed"]
                                and fav >= be_after_r * pos["stop_dist"]):
                            be_price = (pos["entry_price"] * (1.0 - 2.0 * fee) if side_now == "short"
                                        else pos["entry_price"] * (1.0 + 2.0 * fee))
                            pos["stop"] = (min(pos["stop"], be_price) if side_now == "short"
                                           else max(pos["stop"], be_price))
                            pos["break_even_armed"] = True
                    pos["bars"] += 1

            entry_need = (max(p["breakout"] + 1, p["volume_lookback"], exit_ma, p["atr_period"] + 1)
                          if is_volume else max(p["entry_ma"] + p["slope_lb"], p["breakout"] + 1))
            if pos is None and key not in pending and i >= entry_need - 1:
                if is_volume:
                    ev = rules.evaluate_volume_entry(win, rp)
                    entry_side = "long"
                    ev_ok = ev["ok"]
                    vol_ok = True
                elif allow_shorts:
                    ev_long = rules.evaluate_entry(win, rp)
                    ev_short = rules.evaluate_short_entry(win, rp)
                    if ev_long["ok"]:
                        ev, entry_side = ev_long, "long"
                    elif ev_short["ok"]:
                        ev, entry_side = ev_short, "short"
                    else:
                        ev, entry_side = ev_long, None
                    ev_ok = entry_side is not None
                else:
                    ev = rules.evaluate_entry(win, rp)
                    entry_side = "long"
                    ev_ok = ev["ok"]
                if not is_volume:
                    vol_ok = (not p["volume_gate"] or volume_signal_ok(
                        bars, i, p["volume_lookback"], p["volume_factor"], p["volume_direction"]))
                if ev_ok and vol_ok and i + 1 < len(bars):
                    signals_raw += 1
                    conf_ok = True
                    if confirm_tfs and entry_side:
                        maps = prep[key].get("confirm", {})
                        for tf in confirm_tfs:
                            flags = maps.get(tf, ([False] * len(bars), [False] * len(bars)))
                            ok_tf = flags[1 if entry_side == "short" else 0][i]
                            if not ok_tf:
                                conf_ok = False
                                signals_blocked_by_tf[tf] = signals_blocked_by_tf.get(tf, 0) + 1
                    if not conf_ok:
                        signals_blocked += 1
                    else:
                        signals_confirmed += 1
                        # Signal on this closed candle; the entry fills at the next
                        # candle's open (with slippage), never at this close.
                        reason = ev["reason"]
                        if confirm_tfs:
                            reason += (f" Confirmed by closed {' and '.join(confirm_tfs)} trend: close on "
                                       f"the same side of the {rp['ma_period']}-bar average and that "
                                       f"average moving the same way.")
                        pending[key] = {"atr": ev["atr"], "reason": reason, "signal_t": t, "side": entry_side}
        eq = equity()
        peak = max(peak, eq)
        max_dd = max(max_dd, (peak - eq) / peak * 100.0)
        curve.append((t, eq))

    for key in list(positions):
        pos = positions.pop(key)
        sl = _slip_for(slips, key, prep[key].get("pair"), slip)
        side = pos.get("side", "long")
        exit_price = (last_close[key] * (1.0 + sl) if side == "short" else last_close[key] * (1.0 - sl))
        fee_out = pos["qty"] * exit_price * fee
        gross = (pos["qty"] * (pos["entry_price"] - exit_price) if side == "short"
                 else pos["qty"] * (exit_price - pos["entry_price"]))
        returned = pos["margin"] + gross - fee_out
        cash += returned
        cost = pos["qty"] * pos["entry_price"]
        pnl = (returned - pos["margin"]) - pos["entry_fee"] - pos.get("funding_paid", 0.0) - pos.get("borrow_paid", 0.0)
        trades.append({
            "symbol": key, "label": prep[key]["label"], "side": side,
            "entry_t": pos["entry_time"], "exit_t": curve[-1][0] if curve else pos["entry_time"],
            "entry_i": pos["entry_i"], "exit_i": len(prep[key]["bars"]) - 1,
            "entry_price": pos["entry_price"], "exit_price": exit_price, "qty": pos["qty"],
            "pnl": pnl, "pnl_pct": pnl / cost * 100.0, "fees": pos["entry_fee"] + fee_out,
            "borrow": pos.get("borrow_paid", 0.0), "funding": pos.get("funding_paid", 0.0),
            "margin": pos["margin"], "notional": pos["notional"],
            "leverage": pos.get("leverage"), "effective_leverage_cap": pos.get("effective_leverage_cap"),
            "liquidation_price": pos.get("liquidation_price"),
            "maintenance_margin_rate": pos.get("maintenance_margin_rate"),
            "bracket_capped": pos.get("bracket_capped"), "calculator": pos.get("calculator"),
            "exit_kind": "end_of_data", "bars": pos["bars"], "stop": pos["stop"], "target": pos.get("target"),
            "entry_reason": pos["entry_reason"],
            "exit_reason": ((f"Still open at the end of the test: closed at the last price "
                             f"{rules.fmt_price(exit_price)} (plus {sl * 100:g}% slippage)." if side == "short"
                             else f"Still open at the end of the test: closed at the last price "
                             f"{rules.fmt_price(exit_price)} (minus {sl * 100:g}% slippage).")),
        })
    if curve:
        curve[-1] = (curve[-1][0], cash)

    wins = [x for x in trades if x["pnl"] > 0]
    gross_profit = sum(x["pnl"] for x in wins)
    gross_loss = -sum(x["pnl"] for x in trades if x["pnl"] <= 0)
    years = max((end_ts - start_ts) / (365.25 * 86400), 1e-9)
    equity_end = cash
    ranked = sorted(trades, key=lambda x: x["pnl"])

    def brief(x):
        return {"symbol": x["symbol"], "label": x["label"], "entry_t": x["entry_t"], "exit_t": x["exit_t"],
                "entry_price": x["entry_price"], "exit_price": x["exit_price"], "pnl": x["pnl"],
                "pnl_pct": x["pnl_pct"], "exit_kind": x["exit_kind"]}

    # Buy and hold, same dates, fees and slippage once per symbol (same as research.buy_and_hold).
    bh = {}
    for key in keys:
        bars = [b for b in prep[key]["bars"] if start_ts <= b["t"] <= end_ts]
        sl = _slip_for(slips, key, prep[key].get("pair"), slip)
        if bars:
            buy = bars[0]["o"] * (1.0 + sl) * (1.0 + fee)
            sell = bars[-1]["c"] * (1.0 - sl) * (1.0 - fee)
            bh[key] = (sell / buy - 1.0) * 100.0
    bh["avg"] = (sum(bh[k] for k in keys if k in bh) / len(bh)) if bh else None

    stats = {
        "trades": len(trades), "wins": len(wins), "losses": len(trades) - len(wins),
        "win_rate_pct": (len(wins) / len(trades) * 100.0) if trades else None,
        "total_return_pct": (equity_end / start_balance - 1.0) * 100.0,
        "final_equity": equity_end,
        "cagr_pct": ((equity_end / start_balance) ** (1.0 / years) - 1.0) * 100.0,
        "max_drawdown_pct": max_dd,
        "fees_paid": sum(x["fees"] for x in trades),
        "borrow_paid": sum(x.get("borrow", 0.0) for x in trades),
        "funding_paid": sum(x.get("funding", 0.0) for x in trades),
        "profit_factor": (gross_profit / gross_loss) if gross_loss > 0 else None,
        **trade_extra_stats(trades),
        "exposure_pct": (held_slots / total_slots * 100.0) if total_slots else 0.0,
        "exit_kinds": {k: sum(1 for x in trades if x["exit_kind"] == k)
                       for k in sorted({x["exit_kind"] for x in trades})},
        "biggest_wins": [brief(x) for x in ranked[::-1][:3] if x["pnl"] > 0],
        "biggest_losses": [brief(x) for x in ranked[:3] if x["pnl"] <= 0],
        "start_ts": start_ts, "end_ts": end_ts,
        "bars_in_range": len(timestamps),
        "first_bar_t": timestamps[0] if timestamps else None,
        "last_bar_t": timestamps[-1] if timestamps else None,
        "signals_raw": signals_raw, "signals_blocked": signals_blocked,
        "signals_confirmed": signals_confirmed,
        "signals_blocked_by_tf": dict(signals_blocked_by_tf),
        "buy_hold_pct": bh["avg"], "buy_hold_by_symbol": {k: bh[k] for k in keys if k in bh},
    }

    ma = {}
    for key in keys:
        closes = prep[key]["closes"]
        ma[key] = {"fast": _sma_list(closes, p["entry_ma"]), "slow": _sma_list(closes, exit_ma)}

    return {"engine_version": ENGINE_VERSION, "params": p, "trades": trades, "stats": stats,
            "curve": curve, "ma": ma}


# ===========================================================================
# 50 EMA breakout pullback and pin bar at a level (page + Python parity)
# ===========================================================================
def _prep_rule_series(series):
    prep = {}
    keys = []
    for s in series:
        bars = sorted(s["bars"], key=lambda b: b["t"])
        prep[s["key"]] = {
            "label": s.get("label", s["key"]),
            "pair": s.get("pair") or s.get("label", s["key"]),
            "bars": bars,
            "closes": [b["c"] for b in bars],
            "index": {b["t"]: i for i, b in enumerate(bars)},
        }
        keys.append(s["key"])
    return prep, keys


def _rule_open(p, pr, side, price, stop, reason, t, i, equity_value, cash, fee, slip,
               risk, leverage, leverage_max, funding_rate):
    if price <= 0 or stop is None:
        return cash, None
    if side == "long" and not (0 < stop < price):
        return cash, None
    if side == "short" and not (stop > price):
        return cash, None
    c = ledger.calc_trade(equity_value, cash, price, stop, fee_rate=fee, side=side,
                          leverage=leverage, leverage_max=leverage_max,
                          risk_mode="pct", risk_value=risk, exit_slippage=slip,
                          exit_fee_rate=fee, funding_rate=funding_rate, pair=pr.get("pair"))
    if c.get("skip") or c.get("qty", 0) <= 0:
        return cash, None
    cash -= c["margin"] + c["entry_fee"]
    pos = {
        "side": side, "qty": c["qty"], "entry_price": price, "entry_fee": c["entry_fee"],
        "stop": stop, "entry_time": t, "entry_i": i, "bars": 0, "bars_done": 0,
        "entry_reason": reason, "target": None,
        "margin": c["margin"], "notional": c["notional"], "leverage": c["leverage_used"],
        "leverage_set": c["leverage_set"],
        "effective_leverage_cap": c.get("effective_leverage_cap"),
        "liquidation_price": c.get("liquidation_price"),
        "maintenance_margin_rate": c.get("maintenance_margin_rate"),
        "bracket": c.get("bracket"), "bracket_capped": bool(c.get("bracket_capped")),
        "funding_ts": t, "funding_paid": 0.0, "borrow_ts": t, "borrow_paid": 0.0,
        "calculator": c, "exit_pending": False, "tp_pending": False,
    }
    return cash, pos


def _rule_close(cash, pos, pr, key, exit_price, kind, reason, t, i, fee, trades):
    fee_out = pos["qty"] * exit_price * fee
    gross = (pos["qty"] * (pos["entry_price"] - exit_price) if pos["side"] == "short"
             else pos["qty"] * (exit_price - pos["entry_price"]))
    returned = pos["margin"] + gross - fee_out
    cash += returned
    cost = pos["qty"] * pos["entry_price"]
    pnl = (returned - pos["margin"]) - pos["entry_fee"] - pos.get("funding_paid", 0.0) - pos.get("borrow_paid", 0.0)
    trades.append({
        "symbol": key, "label": pr["label"], "side": pos["side"],
        "entry_t": pos["entry_time"], "exit_t": t, "entry_i": pos["entry_i"], "exit_i": i,
        "entry_price": pos["entry_price"], "exit_price": exit_price, "qty": pos["qty"],
        "pnl": pnl, "pnl_pct": (pnl / cost * 100.0) if cost > 0 else 0.0,
        "fees": pos["entry_fee"] + fee_out, "borrow": pos.get("borrow_paid", 0.0),
        "funding": pos.get("funding_paid", 0.0), "margin": pos["margin"], "notional": pos["notional"],
        "leverage": pos.get("leverage"), "effective_leverage_cap": pos.get("effective_leverage_cap"),
        "liquidation_price": pos.get("liquidation_price"),
        "maintenance_margin_rate": pos.get("maintenance_margin_rate"),
        "bracket_capped": pos.get("bracket_capped"), "calculator": pos.get("calculator"),
        "exit_kind": kind, "bars": pos["bars"] + 1, "stop": pos["stop"], "target": pos.get("target"),
        "entry_reason": pos["entry_reason"], "exit_reason": reason,
    })
    return cash


def _finish_rule_sim(p, keys, prep, start_ts, end_ts, timestamps, trades, curve, cash,
                     start_balance, max_dd, held_slots, total_slots, ma):
    fee, slip = p["fee"], p["slippage"]
    slips = p.get("slippage_by_symbol") or {}
    wins = [x for x in trades if x["pnl"] > 0]
    gross_profit = sum(x["pnl"] for x in wins)
    gross_loss = -sum(x["pnl"] for x in trades if x["pnl"] <= 0)
    years = max((end_ts - start_ts) / (365.25 * 86400), 1e-9)
    equity_end = cash
    ranked = sorted(trades, key=lambda x: x["pnl"])

    def brief(x):
        return {"symbol": x["symbol"], "label": x["label"], "entry_t": x["entry_t"], "exit_t": x["exit_t"],
                "entry_price": x["entry_price"], "exit_price": x["exit_price"], "pnl": x["pnl"],
                "pnl_pct": x["pnl_pct"], "exit_kind": x["exit_kind"]}

    bh = {}
    for key in keys:
        bars = [b for b in prep[key]["bars"] if start_ts <= b["t"] <= end_ts]
        sl = _slip_for(slips, key, prep[key].get("pair"), slip)
        if bars:
            buy = bars[0]["o"] * (1.0 + sl) * (1.0 + fee)
            sell = bars[-1]["c"] * (1.0 - sl) * (1.0 - fee)
            bh[key] = (sell / buy - 1.0) * 100.0
    bh["avg"] = (sum(bh[k] for k in keys if k in bh) / len(bh)) if bh else None
    stats = {
        "trades": len(trades), "wins": len(wins), "losses": len(trades) - len(wins),
        "win_rate_pct": (len(wins) / len(trades) * 100.0) if trades else None,
        "total_return_pct": (equity_end / start_balance - 1.0) * 100.0,
        "final_equity": equity_end,
        "cagr_pct": ((equity_end / start_balance) ** (1.0 / years) - 1.0) * 100.0,
        "max_drawdown_pct": max_dd,
        "fees_paid": sum(x["fees"] for x in trades),
        "borrow_paid": sum(x.get("borrow", 0.0) for x in trades),
        "funding_paid": sum(x.get("funding", 0.0) for x in trades),
        "profit_factor": (gross_profit / gross_loss) if gross_loss > 0 else None,
        **trade_extra_stats(trades),
        "exposure_pct": (held_slots / total_slots * 100.0) if total_slots else 0.0,
        "exit_kinds": {k: sum(1 for x in trades if x["exit_kind"] == k)
                       for k in sorted({x["exit_kind"] for x in trades})},
        "biggest_wins": [brief(x) for x in ranked[::-1][:3] if x["pnl"] > 0],
        "biggest_losses": [brief(x) for x in ranked[:3] if x["pnl"] <= 0],
        "start_ts": start_ts, "end_ts": end_ts,
        "bars_in_range": len(timestamps),
        "first_bar_t": timestamps[0] if timestamps else None,
        "last_bar_t": timestamps[-1] if timestamps else None,
        "buy_hold_pct": bh["avg"], "buy_hold_by_symbol": {k: bh[k] for k in keys if k in bh},
    }
    return {"engine_version": ENGINE_VERSION, "params": p, "trades": trades, "stats": stats,
            "curve": curve, "ma": ma}


def _fifty_series_lists(prep):
    out = {}
    for key, pr in prep.items():
        bars = pr["bars"]
        n = len(bars)
        closes = pr["closes"]
        ema = [None] * n
        if n >= 50:
            seed = sum(closes[:50]) / 50.0
            ema[49] = seed
            k = 2.0 / 51.0
            for i in range(50, n):
                ema[i] = closes[i] * k + ema[i - 1] * (1.0 - k)
        tr = [0.0] * n
        for i in range(1, n):
            h = bars[i]["h"]; l = bars[i]["l"]; pc = closes[i - 1]
            tr[i] = max(h - l, abs(h - pc), abs(l - pc))
        atr = [None] * n
        if n > 14:
            window = sum(tr[1:15])
            atr[14] = window / 14.0
            for i in range(15, n):
                window += tr[i] - tr[i - 14]
                atr[i] = window / 14.0
        out[key] = {"ema": ema, "atr": atr}
    return out


def _simulate_fifty(series, p, start_ts, end_ts):
    prep, keys = _prep_rule_series(series)
    lists = _fifty_series_lists(prep)
    timestamps = sorted({b["t"] for k in keys for b in prep[k]["bars"] if start_ts <= b["t"] <= end_ts})
    fee, slip, risk = p["fee"], p["slippage"], p["risk_pct"]
    slips = p.get("slippage_by_symbol") or {}
    start_balance = p["starting_balance"]
    leverage, leverage_max = p["leverage"], p["leverage_max"]
    funding_rate = FUNDING_RATE_ANNUAL
    borrow_rate = SHORT_BORROW_RATE_DAILY
    fresh = bool(p["fresh_breakout"])
    pullback_n = int(p["pullback_n"])
    pullback_test = p["pullback_test"]
    stop_mode = p["stop_mode"]
    exit_mode = p["exit_mode"]
    exit_kind, exit_value = (("ema_break", 0) if exit_mode == "ema_break" else
                             (("max_hold", int(exit_mode.split("_")[-1])) if exit_mode.startswith("max_hold_") else
                              ("take_profit", float(exit_mode.split("_")[-1]))))

    cash = start_balance
    positions = {}
    pending = {}
    states = {k: {"setup": None} for k in keys}
    last_close = {}
    trades = []
    curve = []
    peak = start_balance
    max_dd = 0.0
    held_slots = 0
    total_slots = 0

    def equity():
        total = cash
        for k, pos in positions.items():
            if pos["side"] == "short":
                total += pos["margin"] + pos["qty"] * (pos["entry_price"] - last_close[k])
            else:
                total += pos["margin"] + pos["qty"] * (last_close[k] - pos["entry_price"])
        return total

    for t in timestamps:
        for k, pos in list(positions.items()):
            sec = t - pos.get("funding_ts", t)
            if sec > 0:
                borrowed = max(0.0, pos["notional"] - pos["margin"])
                cost_f = borrowed * funding_rate * sec / (365.0 * 86400.0)
                if cost_f:
                    cash -= cost_f
                    pos["funding_paid"] = pos.get("funding_paid", 0.0) + cost_f
                pos["funding_ts"] = t
            if pos["side"] == "short":
                bsec = t - pos["borrow_ts"]
                if bsec > 0:
                    cost_b = pos["notional"] * borrow_rate * bsec / 86400.0
                    cash -= cost_b
                    pos["borrow_paid"] += cost_b
                    pos["borrow_ts"] = t
        for key in keys:
            pr = prep[key]
            sl = _slip_for(slips, key, pr.get("pair"), slip)
            i = pr["index"].get(t)
            if i is None:
                continue
            bars = pr["bars"]
            bar = bars[i]
            closes = pr["closes"]
            e = lists[key]["ema"][i]
            prev_e = lists[key]["ema"][i - 1] if i > 0 else None
            a = lists[key]["atr"][i]
            last_close[key] = bar["c"]
            total_slots += 1
            st = states[key]

            sig = pending.pop(key, None)
            if sig is not None and key not in positions:
                entry_p = float(bar["o"]) * (1.0 + sl)
                if stop_mode == "pullback_low":
                    stop_raw = float(sig["pullback_low"])
                else:
                    trig_atr = lists[key]["atr"][sig["trigger_i"]]
                    stop_raw = None if trig_atr is None else entry_p - 1.5 * float(trig_atr)
                if stop_raw is not None:
                    eq = equity()
                    reason = (f"50 EMA breakout pullback: trigger close {rules.fmt_price(closes[i - 1])} above line "
                              f"{rules.fmt_price(sig['line'])}; buy at next open {rules.fmt_price(entry_p)}.")
                    cash, pos = _rule_open(p, pr, "long", entry_p, stop_raw, reason, t, i, eq, cash,
                                           fee, sl, risk, leverage, leverage_max, funding_rate)
                    if pos is not None:
                        if exit_kind == "take_profit":
                            pos["target"] = entry_p + exit_value * (entry_p - stop_raw)
                        positions[key] = pos

            pos = positions.get(key)
            if pos is not None:
                held_slots += 1
                stop = pos["stop"]
                target = pos.get("target")
                exit_price = None; kind = None; reason = None
                if pos.get("tp_pending"):
                    exit_price = float(bar["o"]) * (1.0 - sl); kind = "take_profit"
                    reason = (f"Take profit reached: the prior candle touched the target {rules.fmt_price(target)}; "
                              f"sold at next open {rules.fmt_price(bar['o'])} minus slippage.")
                elif float(bar["o"]) <= stop:
                    exit_price = float(bar["o"]) * (1.0 - sl); kind = "stop_gap"
                    reason = (f"Hard stop gapped at the open {rules.fmt_price(bar['o'])}; sold at "
                              f"{rules.fmt_price(exit_price)} minus slippage.")
                elif float(bar["l"]) <= stop:
                    exit_price = stop * (1.0 - sl); kind = "stop"
                    reason = (f"Hard stop hit at {rules.fmt_price(stop)}; sold at {rules.fmt_price(exit_price)} "
                              f"minus slippage.")
                elif exit_kind == "take_profit" and target is not None and float(bar["h"]) >= target:
                    pos["tp_pending"] = True
                else:
                    if exit_kind == "ema_break" and e is not None and closes[i] < e:
                        exit_price = closes[i] * (1.0 - sl); kind = "trend_break"
                        reason = f"Close {rules.fmt_price(closes[i])} fell below the 50 EMA {rules.fmt_price(e)}; sold at close minus slippage."
                    elif exit_kind == "max_hold" and pos["bars"] + 1 >= exit_value:
                        exit_price = closes[i] * (1.0 - sl); kind = "max_hold"
                        reason = f"Max hold {exit_value} candles reached; sold at close minus slippage."
                    elif exit_kind == "take_profit" and e is not None and closes[i] < e:
                        exit_price = closes[i] * (1.0 - sl); kind = "trend_break"
                        reason = f"Close {rules.fmt_price(closes[i])} fell below the 50 EMA {rules.fmt_price(e)}; sold at close minus slippage."
                if exit_price is not None:
                    cash = _rule_close(cash, pos, pr, key, exit_price, kind, reason, t, i, fee, trades)
                    del positions[key]
                    pos = None
                else:
                    pos["bars"] += 1

            if pos is None and key not in pending:
                setup = st["setup"]
                if setup is not None:
                    if setup["phase"] == "pullback":
                        if e is None or closes[i] <= e:
                            st["setup"] = None
                            setup = None
                        else:
                            h = float(bar["h"]); l = float(bar["l"])
                            if h > setup["pullback_high"]: setup["pullback_high"] = h
                            if l < setup["pullback_low"]: setup["pullback_low"] = l
                            if closes[i] < setup["breakout_close"]: setup["cond_lower_close"] = True
                            if a is not None and l <= e + 0.5 * float(a): setup["cond_dip_ema"] = True
                            setup["seen"] += 1
                            if setup["seen"] >= pullback_n:
                                cond = (setup["cond_lower_close"] if pullback_test == "lower_close" else
                                        setup["cond_dip_ema"] if pullback_test == "dip_ema" else
                                        (setup["cond_lower_close"] or setup["cond_dip_ema"]))
                                if not cond:
                                    st["setup"] = None
                                    setup = None
                                else:
                                    setup["phase"] = "wait"
                                    setup["line"] = setup["pullback_high"]
                    elif setup["phase"] == "wait":
                        if e is None or closes[i] <= e:
                            st["setup"] = None
                            setup = None
                        elif closes[i] > setup["line"]:
                            pending[key] = {"trigger_i": i, "line": setup["line"],
                                            "pullback_low": setup["pullback_low"],
                                            "setup_i": setup["breakout_i"],
                                            "breakout_i": setup["breakout_i"]}
                            st["setup"] = None
                            setup = None
                if st["setup"] is None and key not in pending and key not in positions:
                    if e is not None and closes[i] > e:
                        is_fresh = (prev_e is not None and i > 0 and closes[i - 1] <= prev_e)
                        if (not fresh) or is_fresh:
                            st["setup"] = {"phase": "pullback", "breakout_i": i,
                                           "breakout_close": closes[i], "pullback_high": -math.inf,
                                           "pullback_low": math.inf, "seen": 0,
                                           "cond_lower_close": False, "cond_dip_ema": False}
        eq = equity()
        peak = max(peak, eq)
        max_dd = max(max_dd, (peak - eq) / peak * 100.0)
        curve.append((t, eq))

    for key, pos in list(positions.items()):
        last_i = len(prep[key]["bars"]) - 1
        sl = _slip_for(slips, key, prep[key].get("pair"), slip)
        exit_price = last_close[key] * (1.0 - sl)
        cash = _rule_close(cash, pos, prep[key], key, exit_price, "end_of_data",
                           f"Still open at the end of the test; sold at last close {rules.fmt_price(exit_price)} minus slippage.",
                           timestamps[-1] if timestamps else pos["entry_time"], last_i, fee, trades)
        del positions[key]
    if curve:
        curve[-1] = (curve[-1][0], cash)
    ma = {k: {"fast": lists[k]["ema"], "slow": None} for k in keys}
    return _finish_rule_sim(p, keys, prep, start_ts, end_ts, timestamps, trades, curve, cash,
                            start_balance, max_dd, held_slots, total_slots, ma)


def _simulate_pinbar(series, p, start_ts, end_ts):
    prep, keys = _prep_rule_series(series)
    timestamps = sorted({b["t"] for k in keys for b in prep[k]["bars"] if start_ts <= b["t"] <= end_ts})
    fee, slip, risk = p["fee"], p["slippage"], p["risk_pct"]
    slips = p.get("slippage_by_symbol") or {}
    start_balance = p["starting_balance"]
    leverage, leverage_max = p["leverage"], p["leverage_max"]
    funding_rate = FUNDING_RATE_ANNUAL
    borrow_rate = SHORT_BORROW_RATE_DAILY
    allow_shorts = p["allow_shorts"]
    rp = dict(p)
    W = rules.pinbar_min_candles(rp)
    exit_ma = int(p["exit_ma"])

    cash = start_balance
    positions = {}
    pending = {}
    last_close = {}
    trades = []
    curve = []
    peak = start_balance
    max_dd = 0.0
    held_slots = 0
    total_slots = 0

    def equity():
        total = cash
        for k, pos in positions.items():
            if pos["side"] == "short":
                total += pos["margin"] + pos["qty"] * (pos["entry_price"] - last_close[k])
            else:
                total += pos["margin"] + pos["qty"] * (last_close[k] - pos["entry_price"])
        return total

    for t in timestamps:
        for k, pos in list(positions.items()):
            sec = t - pos.get("funding_ts", t)
            if sec > 0:
                borrowed = max(0.0, pos["notional"] - pos["margin"])
                cost_f = borrowed * funding_rate * sec / (365.0 * 86400.0)
                if cost_f:
                    cash -= cost_f
                    pos["funding_paid"] = pos.get("funding_paid", 0.0) + cost_f
                pos["funding_ts"] = t
            if pos["side"] == "short":
                bsec = t - pos["borrow_ts"]
                if bsec > 0:
                    cost_b = pos["notional"] * borrow_rate * bsec / 86400.0
                    cash -= cost_b
                    pos["borrow_paid"] += cost_b
                    pos["borrow_ts"] = t
        for key in keys:
            pr = prep[key]
            sl = _slip_for(slips, key, pr.get("pair"), slip)
            i = pr["index"].get(t)
            if i is None:
                continue
            bars = pr["bars"]
            bar = bars[i]
            last_close[key] = bar["c"]
            total_slots += 1

            pos = positions.get(key)
            if pos is not None and pos.get("exit_pending"):
                exit_price = float(bar["o"]) * (1.0 + sl if pos["side"] == "short" else 1.0 - sl)
                cash = _rule_close(cash, pos, pr, key, exit_price, "trend_break",
                                   f"Pin bar exit: prior close broke the {exit_ma}-bar exit average; "
                                   f"closed at next open {rules.fmt_price(bar['o'])} with slippage.",
                                   t, i, fee, trades)
                del positions[key]
                pos = None

            sig = pending.pop(key, None)
            if sig is not None and key not in positions:
                side = sig["side"]
                price = float(bar["o"]) * (1.0 - sl if side == "short" else 1.0 + sl)
                cash, new_pos = _rule_open(p, pr, side, price, sig["stop"], sig["reason"], t, i,
                                           equity(), cash, fee, sl, risk, leverage, leverage_max, funding_rate)
                if new_pos is not None:
                    positions[key] = new_pos
                    pos = new_pos

            if pos is not None:
                held_slots += 1
                side = pos["side"]
                stop = pos["stop"]
                exit_price = None; kind = None; reason = None
                if side == "short":
                    if float(bar["o"]) >= stop:
                        exit_price = float(bar["o"]) * (1.0 + sl); kind = "stop_gap"
                        reason = f"Hard stop gapped at open {rules.fmt_price(bar['o'])}; bought back at {rules.fmt_price(exit_price)} plus slippage."
                    elif float(bar["h"]) >= stop:
                        exit_price = stop * (1.0 + sl); kind = "stop"
                        reason = f"Hard stop hit at {rules.fmt_price(stop)}; bought back at {rules.fmt_price(exit_price)} plus slippage."
                    else:
                        win_exit = bars[max(0, i - exit_ma + 1):i + 1]
                        ex = rules.evaluate_pinbar_exit(win_exit, rp)
                        if ex.get("broken_short"):
                            pos["exit_pending"] = True
                else:
                    if float(bar["o"]) <= stop:
                        exit_price = float(bar["o"]) * (1.0 - sl); kind = "stop_gap"
                        reason = f"Hard stop gapped at open {rules.fmt_price(bar['o'])}; sold at {rules.fmt_price(exit_price)} minus slippage."
                    elif float(bar["l"]) <= stop:
                        exit_price = stop * (1.0 - sl); kind = "stop"
                        reason = f"Hard stop hit at {rules.fmt_price(stop)}; sold at {rules.fmt_price(exit_price)} minus slippage."
                    else:
                        win_exit = bars[max(0, i - exit_ma + 1):i + 1]
                        ex = rules.evaluate_pinbar_exit(win_exit, rp)
                        if ex.get("broken_long"):
                            pos["exit_pending"] = True
                if exit_price is not None:
                    cash = _rule_close(cash, pos, pr, key, exit_price, kind, reason, t, i, fee, trades)
                    del positions[key]
                    pos = None
                else:
                    pos["bars"] += 1

            if key not in positions and key not in pending and i + 1 < len(bars):
                win = bars[max(0, i - W + 1):i + 1]
                ev = rules.evaluate_pinbar_entry(win, rp, allow_shorts=allow_shorts)
                if ev.get("ok"):
                    pending[key] = {"side": ev["side"], "stop": ev["stop"], "reason": ev["reason"]}
        eq = equity()
        peak = max(peak, eq)
        max_dd = max(max_dd, (peak - eq) / peak * 100.0)
        curve.append((t, eq))

    for key, pos in list(positions.items()):
        last_i = len(prep[key]["bars"]) - 1
        side = pos["side"]
        sl = _slip_for(slips, key, prep[key].get("pair"), slip)
        exit_price = last_close[key] * (1.0 + sl if side == "short" else 1.0 - sl)
        cash = _rule_close(cash, pos, prep[key], key, exit_price, "end_of_data",
                           (f"Still open at the end of the test; closed at last price {rules.fmt_price(exit_price)} "
                            f"({'plus' if side == 'short' else 'minus'} slippage)."),
                           timestamps[-1] if timestamps else pos["entry_time"], last_i, fee, trades)
        del positions[key]
    if curve:
        curve[-1] = (curve[-1][0], cash)
    ma = {}
    for k in keys:
        closes = prep[k]["closes"]
        ma[k] = {"fast": _sma_list(closes, int(p["trend_ma"])), "slow": _sma_list(closes, exit_ma)}
    return _finish_rule_sim(p, keys, prep, start_ts, end_ts, timestamps, trades, curve, cash,
                            start_balance, max_dd, held_slots, total_slots, ma)


# ===========================================================================
# Forex opening range breakout (ORB) rule
# ===========================================================================
# Day open: 17:00 New York. The cached bid data is on a fixed UTC grid, so the
# day starts at 22:00 UTC (17:00 New York standard; about 11:00 NZ in summer,
# 10:00 NZ in winter). The band is the high/low of the last two candles of the
# previous day (band_candle_minutes = 15, 60 or 240 -> 30m, 2h or 8h window).
# Entry signal is the first 15m close after the open outside the band; the
# fill is at the NEXT valid 15m bar's open, never at the signal close. If the
# signal is on the last bar of the session there is no next candle, so no
# trade. One trade per pair per day, no re-entry. FX cost = fixed spread estimate per pair
# (spread_pips in the CSV; ask = bid + spread) plus 0.05% slippage per fill.
# There is no 0.40% taker fee on FX ORB; the platform fee constants are not
# changed. The ask is modelled from a fixed spread estimate, not real quote
# history.

ORB_DAY_START_UTC = 22 * 3600
ORB_DAY_SECONDS = 86400
ORB_BAR_SECONDS = 900
ORB_PIP_SIZE = {
    "EURUSD": 0.0001, "EUR/USD": 0.0001, "GBPUSD": 0.0001, "GBP/USD": 0.0001,
    "USDJPY": 0.01, "USD/JPY": 0.01,
}
ORB_SPREAD_PIPS = {"EURUSD": 0.8, "EUR/USD": 0.8, "GBPUSD": 1.2, "GBP/USD": 1.2,
                  "USDJPY": 1.0, "USD/JPY": 1.0}
ORB_SKIP_REASONS = ("missing_band", "no_atr", "no_session_bars", "missing_open", "open_gap",
                    "ambiguous_first_candle", "band_too_wide", "no_breakout", "no_next_candle",
                    "invalid_stop", "no_size")
ORB_DEFAULT_PARAMS = {
    "strategy": "orb", "band_candle_minutes": 60, "band_candles": 2,
    "stop_mode": "band", "stop_atr": 1.5, "atr_period": 14,
    "exit_mode": "day_close", "max_band_atr": 6.0,
    "risk_pct": 0.01, "slippage": 0.0005, "starting_balance": 10000.0,
    "leverage": 1.0, "leverage_max": 1.0, "fee": 0.0,
}
ORB_PARAM_LIMITS = {
    "band_candle_minutes": (15, 240), "band_candles": (2, 2), "stop_atr": (0.1, 10.0),
    "atr_period": (2, 100), "max_band_atr": (0.5, 50.0), "risk_pct": (0.0001, MAX_RISK_PCT),
    "slippage": (0.0, 0.05), "starting_balance": (10.0, 10_000_000.0),
    "leverage": (1.0, 5.0), "leverage_max": (1.0, 5.0),
}
ORB_BAND_CHOICES = (15, 60, 240)
ORB_STOP_MODES = ("band", "atr")
ORB_EXIT_MODES = ("day_close", "target_1.5", "target_2", "target_3")
ORB_TARGET_MULT = {"target_1.5": 1.5, "target_2": 2.0, "target_3": 3.0}


def normalise_orb_params(params=None):
    """Clean ORB settings. Risk is capped at 2%; fee is always 0 (cost = spread + slippage)."""
    p = dict(ORB_DEFAULT_PARAMS)
    p.update({k: v for k, v in (params or {}).items() if v is not None})
    out = {"strategy": "orb"}
    for name, (lo, hi) in ORB_PARAM_LIMITS.items():
        try:
            v = float(p[name])
        except (TypeError, ValueError) as exc:
            raise ParamError(f"{name} must be a number") from exc
        if not math.isfinite(v):
            raise ParamError(f"{name} must be a finite number")
        if name in ("band_candle_minutes", "band_candles", "atr_period"):
            v = int(round(v))
        v = min(max(v, lo), hi)
        out[name] = v
    if out["band_candle_minutes"] not in ORB_BAND_CHOICES:
        raise ParamError("band_candle_minutes must be 15, 60 or 240")
    if out["band_candles"] != 2:
        raise ParamError("band_candles is fixed at 2")
    out["band_candle_minutes"] = int(out["band_candle_minutes"])
    out["band_candles"] = 2
    out["atr_period"] = int(out["atr_period"])
    out["stop_mode"] = str(p.get("stop_mode") or "band")
    if out["stop_mode"] not in ORB_STOP_MODES:
        raise ParamError("stop_mode must be 'band' or 'atr'")
    out["exit_mode"] = str(p.get("exit_mode") or "day_close")
    if out["exit_mode"] not in ORB_EXIT_MODES:
        raise ParamError("exit_mode must be day_close, target_1.5, target_2 or target_3")
    out["risk_pct"] = min(out["risk_pct"], MAX_RISK_PCT)
    out["leverage_max"] = max(out["leverage_max"], out["leverage"])
    out["fee"] = 0.0
    return out


def _orb_weekday(day_start):
    """Monday=0 ... Sunday=6 for a UTC timestamp."""
    return ((day_start // ORB_DAY_SECONDS) + 3) % 7


def _orb_atr_list(bars, period):
    """ATR(period) of valid 15m bars; missing bars are never filled or invented."""
    n = len(bars)
    out = [None] * n
    trs = [0.0] * n
    for i in range(1, n):
        h, l, pc = bars[i]["h"], bars[i]["l"], bars[i - 1]["c"]
        trs[i] = max(h - l, abs(h - pc), abs(l - pc))
    for i in range(period, n):
        s = 0.0
        for k in range(i - period + 1, i + 1):
            s += trs[k]
        out[i] = s / period
    return out


def _floor_qty(x):
    return math.floor(x * 1e8) / 1e8


def _orb_simulate_pair(series, p, start_ts, end_ts, slip, spread_mult, track):
    key = series["key"]
    label = series.get("label", key)
    pair_label = series.get("pair") or label
    bars = sorted(series["bars"], key=lambda b: b["t"])
    start_balance = p["starting_balance"]
    equity = start_balance
    peak = equity
    max_dd = 0.0
    trades = []
    skips = {k: 0 for k in ORB_SKIP_REASONS}
    days_considered = 0
    closed_trades = 0
    curve = []
    if not bars:
        return _orb_pair_result(pair_label, key, equity, start_balance, max_dd, trades, skips,
                                 days_considered, curve, [], 0, track)

    spread_pips = series.get("spread_pips")
    if spread_pips is None:
        spread_pips = bars[0].get("spread_pips", ORB_SPREAD_PIPS.get(key, 1.0))
    spread_price = float(spread_pips) * spread_mult * ORB_PIP_SIZE.get(key, 0.0001)
    ts_list = [b["t"] for b in bars]
    by_t = {b["t"]: (i, b) for i, b in enumerate(bars)}
    atr_list = _orb_atr_list(bars, p["atr_period"])
    band_minutes = p["band_candle_minutes"]
    band_bars = int(band_minutes * 60 // ORB_BAR_SECONDS) * p["band_candles"]
    atr_period = p["atr_period"]
    stop_atr = p["stop_atr"]
    max_band_atr = p["max_band_atr"]
    stop_mode = p["stop_mode"]
    exit_mode = p["exit_mode"]
    target_mult = ORB_TARGET_MULT.get(exit_mode)
    risk = p["risk_pct"]
    lev_set = p["leverage"]
    lev_max = p["leverage_max"]
    first_t = ts_list[0]
    last_t = ts_list[-1]
    lower = max(start_ts, first_t)
    d = ((lower - ORB_DAY_START_UTC + ORB_DAY_SECONDS - 1) // ORB_DAY_SECONDS) * ORB_DAY_SECONDS + ORB_DAY_START_UTC
    total_session_bars = 0

    while d < end_ts and d <= last_t:
        wd = _orb_weekday(d)
        if wd not in (6, 0, 1, 2, 3):  # Sunday-Thursday open; Friday close -> weekend
            d += ORB_DAY_SECONDS
            continue
        days_considered += 1
        skip = None
        # Band: every 15m bar in the last two candles of the previous day must exist.
        band_lo = d - band_bars * ORB_BAR_SECONDS
        band_bars_list = []
        complete = True
        for tt in range(band_lo, d, ORB_BAR_SECONDS):
            item = by_t.get(tt)
            if item is None:
                complete = False
                break
            band_bars_list.append(item[1])
        if not complete:
            skip = "missing_band"
        if skip is None:
            j = bisect.bisect_left(ts_list, d) - 1
            atr = atr_list[j] if j >= 0 and j < len(atr_list) else None
            if atr is None or atr <= 0:
                skip = "no_atr"
        # Session bars after the open (only valid bars that exist).
        session = []
        limit = min(d + ORB_DAY_SECONDS, end_ts + 1)
        tt = d
        while tt < limit:
            item = by_t.get(tt)
            if item is not None:
                session.append(item[1])
            tt += ORB_BAR_SECONDS
        if skip is None:
            if not session:
                skip = "no_session_bars"
            elif session[0]["t"] != d:
                skip = "missing_open"
        if skip is None:
            band_high = max(b["h"] for b in band_bars_list)
            band_low = min(b["l"] for b in band_bars_list)
            first_bar = session[0]
            if first_bar["o"] > band_high or first_bar["o"] < band_low:
                skip = "open_gap"
            elif first_bar["h"] > band_high and first_bar["l"] < band_low:
                skip = "ambiguous_first_candle"
            elif (band_high - band_low) / atr > max_band_atr:
                skip = "band_too_wide"
        if skip is None:
            total_session_bars += len(session)
            side = None
            signal_i = None
            for bi, b in enumerate(session):
                if b["c"] > band_high:
                    side, signal_i = "long", bi
                    break
                if b["c"] < band_low:
                    side, signal_i = "short", bi
                    break
            if side is None:
                skip = "no_breakout"
        entry_bar = None
        if skip is None:
            sig_bar = session[signal_i]
            sig_close = sig_bar["c"]
            if signal_i + 1 >= len(session):
                skip = "no_next_candle"
            else:
                entry_bar = session[signal_i + 1]
                entry_open = entry_bar["o"]
                entry_idx, _ = by_t[entry_bar["t"]]
                if side == "long":
                    entry_price = (entry_open + spread_price) * (1.0 + slip)
                    stop_bid = band_low if stop_mode == "band" else entry_price - stop_atr * atr
                    if stop_bid <= 0 or stop_bid >= entry_price:
                        skip = "invalid_stop"
                    else:
                        loss_unit = entry_price - stop_bid * (1.0 - slip)
                        target_bid = (None if target_mult is None else
                                      (entry_price + target_mult * loss_unit) / (1.0 - slip))
                else:
                    entry_price = entry_open * (1.0 - slip)
                    stop_bid = band_high if stop_mode == "band" else entry_price + stop_atr * atr
                    if stop_bid <= entry_price:
                        skip = "invalid_stop"
                    else:
                        loss_unit = (stop_bid + spread_price) * (1.0 + slip) - entry_price
                        target_bid = (None if target_mult is None else
                                      ((entry_price - target_mult * loss_unit) / (1.0 + slip)) - spread_price)
        if skip is not None:
            skips[skip] += 1
            curve.append([min(d + ORB_DAY_SECONDS - ORB_BAR_SECONDS, end_ts), equity])
            d += ORB_DAY_SECONDS
            continue

        planned = equity * risk
        qty = 0.0
        if loss_unit > 0 and planned > 0:
            lev_used = min(lev_set, lev_max)
            stop_dist = abs(entry_price - stop_bid)
            if lev_used > 1.0 and stop_dist > 0:
                allowed = min(entry_price / (1.6 * stop_dist), 0.6 * entry_price / stop_dist)
                if allowed < lev_used:
                    lev_used = max(1.0, math.floor(allowed * 100.0) / 100.0)
            qty_risk = planned / loss_unit
            qty_cap = _floor_qty((equity * lev_used) / entry_price)
            qty = _floor_qty(min(qty_risk, qty_cap))
        if qty <= 0:
            skips["no_size"] += 1
            curve.append([min(d + ORB_DAY_SECONDS - ORB_BAR_SECONDS, end_ts), equity])
            d += ORB_DAY_SECONDS
            continue

        exit_price = None
        exit_kind = None
        exit_bar = session[-1]
        for b in session[signal_i + 1:]:
            if side == "long":
                if b["o"] <= stop_bid:
                    exit_price = b["o"] * (1.0 - slip); exit_kind = "stop_gap"; exit_bar = b; break
                if b["l"] <= stop_bid:
                    exit_price = stop_bid * (1.0 - slip); exit_kind = "stop"; exit_bar = b; break
                if target_bid is not None and b["h"] >= target_bid:
                    exit_price = target_bid * (1.0 - slip); exit_kind = "target"; exit_bar = b; break
            else:
                if b["o"] >= stop_bid:
                    exit_price = (b["o"] + spread_price) * (1.0 + slip); exit_kind = "stop_gap"; exit_bar = b; break
                if b["h"] >= stop_bid:
                    exit_price = (stop_bid + spread_price) * (1.0 + slip); exit_kind = "stop"; exit_bar = b; break
                if target_bid is not None and b["l"] <= target_bid:
                    exit_price = (target_bid + spread_price) * (1.0 + slip); exit_kind = "target"; exit_bar = b; break
        if exit_price is None:
            exit_bar = session[-1]
            exit_kind = "day_close"
            if side == "long":
                exit_price = exit_bar["c"] * (1.0 - slip)
            else:
                exit_price = (exit_bar["c"] + spread_price) * (1.0 + slip)

        if side == "long":
            pnl = qty * (exit_price - entry_price)
            entry_reason = (f"First 15m close above the band high: {sig_close:.5f} > {band_high:.5f} after the 22:00 UTC open; "
                            f"bought at the next candle open {entry_bar['o']:.5f} + {spread_pips:g} pip spread + "
                            f"{slip * 100:g}% slippage = ask {entry_price:.5f}.")
            exit_reason = (f"Long closed ({exit_kind}) at {exit_price:.5f}: bid exit with {slip * 100:g}% slippage; "
                           f"stop at {stop_bid:.5f}.")
        else:
            pnl = qty * (entry_price - exit_price)
            entry_reason = (f"First 15m close below the band low: {sig_close:.5f} < {band_low:.5f} after the 22:00 UTC open; "
                            f"sold at the next candle open {entry_bar['o']:.5f} minus {slip * 100:g}% slippage = bid {entry_price:.5f}.")
            exit_reason = (f"Short closed ({exit_kind}) at {exit_price:.5f}: ask exit (bid + {spread_pips:g} pip spread, "
                           f"+ {slip * 100:g}% slippage); stop at {stop_bid:.5f}.")
        equity += pnl
        closed_trades += 1
        if equity > peak:
            peak = equity
        dd = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        exit_idx, _ = by_t[exit_bar["t"]]
        trades.append({
            "symbol": key, "label": label, "pair": pair_label, "side": side,
            "entry_t": entry_bar["t"], "exit_t": exit_bar["t"],
            "entry_i": entry_idx, "exit_i": exit_idx,
            "entry_price": entry_price, "exit_price": exit_price, "qty": qty,
            "pnl": pnl, "pnl_pct": pnl / (qty * entry_price) * 100.0 if qty * entry_price else 0.0,
            "fees": 0.0, "exit_kind": exit_kind, "bars": max(0, exit_idx - entry_idx),
            "stop": stop_bid, "target": target_bid, "entry_reason": entry_reason,
            "exit_reason": exit_reason, "band_high": band_high, "band_low": band_low,
            "band_atr": (band_high - band_low) / atr, "spread_pips": float(spread_pips),
            "atr": atr, "risk_amount": qty * loss_unit,
        })
        curve.append([min(d + ORB_DAY_SECONDS - ORB_BAR_SECONDS, end_ts), equity])
        d += ORB_DAY_SECONDS

    return _orb_pair_result(pair_label, key, equity, start_balance, max_dd, trades, skips,
                             days_considered, curve, bars, total_session_bars, track)


def _orb_pair_result(pair_label, key, equity, start_balance, max_dd, trades, skips,
                     days_considered, curve, bars, total_session_bars, track):
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] <= 0]
    gp = sum(t["pnl"] for t in wins)
    gl = -sum(t["pnl"] for t in losses)
    exit_kinds = {}
    for t in trades:
        exit_kinds[t["exit_kind"]] = exit_kinds.get(t["exit_kind"], 0) + 1
    held_bars = sum(t["bars"] + 1 for t in trades)
    return {
        "pair": pair_label, "key": key,
        "trades": len(trades), "wins": len(wins), "losses": len(losses),
        "win_rate_pct": (len(wins) / len(trades) * 100.0) if trades else None,
        "avg_win": (gp / len(wins)) if wins else 0.0,
        "avg_loss": (gl / len(losses)) if losses else 0.0,
        **trade_extra_stats(trades),
        "return_pct": (equity / start_balance - 1.0) * 100.0,
        "total_return_pct": (equity / start_balance - 1.0) * 100.0,
        "final_equity": equity, "max_drawdown_pct": max_dd,
        "fees_paid": 0.0, "funding_paid": 0.0,
        "profit_factor": (gp / gl) if gl > 0 else None,
        "exposure_pct": (held_bars / total_session_bars * 100.0) if total_session_bars else 0.0,
        "exit_kinds": exit_kinds, "skips": dict(skips),
        "days_considered": days_considered, "skipped_total": sum(skips.values()),
        "trade_log": list(trades),
        "equity_curve": [{"t": p[0], "e": p[1]} for p in curve],
        "trades_list": list(trades),
    }


def simulate_orb(series, params=None, start_ts=0, end_ts=10 ** 12, opts=None):
    """Run the forex ORB rule on one or more pairs (each pair has its own wallet).

    series: list of {"key": "EURUSD", "label": "EUR/USD", "bars": [...], "spread_pips": 0.8}
    returns the same shape as simulate() for the page plus per-pair results.
    opts: {"slippage": override, "spread_mult": 1.0, "track": true} (overrides are
          for the robustness cost attack only; the default cost is never lowered).
    """
    p = normalise_orb_params(params)
    if isinstance(series, dict):
        series = [series]
    opts = opts or {}
    slip = p["slippage"] if opts.get("slippage") is None else float(opts["slippage"])
    spread_mult = float(opts.get("spread_mult", 1.0))
    track = bool(opts.get("track"))
    per_pair = {}
    all_trades = []
    skips_total = {k: 0 for k in ORB_SKIP_REASONS}
    starting_total = 0.0
    final_total = 0.0
    days_total = 0
    curve_by_pair = {}
    for s in series:
        r = _orb_simulate_pair(s, p, start_ts, end_ts, slip, spread_mult, track)
        per_pair[s["key"]] = r
        all_trades.extend(r["trade_log"])
        starting_total += p["starting_balance"]
        final_total += r["final_equity"]
        days_total += r["days_considered"]
        for k, v in r["skips"].items():
            skips_total[k] = skips_total.get(k, 0) + v
    wins = [t for t in all_trades if t["pnl"] > 0]
    losses = [t for t in all_trades if t["pnl"] <= 0]
    gp = sum(t["pnl"] for t in wins)
    gl = -sum(t["pnl"] for t in losses)
    exit_kinds = {}
    for t in all_trades:
        exit_kinds[t["exit_kind"]] = exit_kinds.get(t["exit_kind"], 0) + 1
    # Combined equity curve: sum each pair's last equity at each timestamp.
    all_ts = sorted({pt["t"] for r in per_pair.values() for pt in r["equity_curve"]})
    last_eq = {key: p["starting_balance"] for key in per_pair}
    idx_by_pair = {key: 0 for key in per_pair}
    combined_curve = []
    for ts in all_ts:
        for key, r in per_pair.items():
            pts = r["equity_curve"]
            while idx_by_pair[key] < len(pts) and pts[idx_by_pair[key]]["t"] <= ts:
                last_eq[key] = pts[idx_by_pair[key]]["e"]
                idx_by_pair[key] += 1
        combined_curve.append([ts, sum(last_eq.values())])
    bh = {}
    bars_in_range = 0
    first_bar_t = None
    last_bar_t = None
    for s in series:
        key = s["key"]
        bars = sorted(s["bars"], key=lambda b: b["t"])
        in_range = [b for b in bars if start_ts <= b["t"] <= end_ts]
        bars_in_range += len(in_range)
        if in_range:
            if first_bar_t is None or in_range[0]["t"] < first_bar_t:
                first_bar_t = in_range[0]["t"]
            if last_bar_t is None or in_range[-1]["t"] > last_bar_t:
                last_bar_t = in_range[-1]["t"]
            bh[key] = (in_range[-1]["c"] / in_range[0]["c"] - 1.0) * 100.0
    bh["avg"] = (sum(bh.values()) / len(bh)) if bh else None
    total_return = (final_total / starting_total - 1.0) * 100.0 if starting_total else 0.0
    years = max((end_ts - start_ts) / (365.25 * 86400.0), 1e-9)
    max_dd = max([r["max_drawdown_pct"] for r in per_pair.values()] or [0.0])
    def brief(x):
        return {"symbol": x["symbol"], "label": x["label"], "entry_t": x["entry_t"], "exit_t": x["exit_t"],
                "entry_price": x["entry_price"], "exit_price": x["exit_price"], "pnl": x["pnl"],
                "pnl_pct": x["pnl_pct"], "exit_kind": x["exit_kind"]}
    stats = {
        "trades": len(all_trades), "wins": len(wins), "losses": len(losses),
        "win_rate_pct": (len(wins) / len(all_trades) * 100.0) if all_trades else None,
        "avg_win": (gp / len(wins)) if wins else 0.0,
        "avg_loss": (gl / len(losses)) if losses else 0.0,
        **trade_extra_stats(all_trades),
        "total_return_pct": total_return, "final_equity": final_total,
        "starting_equity": starting_total,
        "cagr_pct": ((final_total / starting_total) ** (1.0 / years) - 1.0) * 100.0 if starting_total > 0 else 0.0,
        "max_drawdown_pct": max_dd, "fees_paid": 0.0,
        "profit_factor": (gp / gl) if gl > 0 else None,
        "exposure_pct": (sum(r["exposure_pct"] for r in per_pair.values()) / len(per_pair)) if per_pair else 0.0,
        "exit_kinds": exit_kinds,
        "biggest_wins": [brief(x) for x in sorted(all_trades, key=lambda t: t["pnl"], reverse=True)[:3] if x["pnl"] > 0],
        "biggest_losses": [brief(x) for x in sorted(all_trades, key=lambda t: t["pnl"])[:3] if x["pnl"] <= 0],
        "start_ts": start_ts, "end_ts": end_ts, "bars_in_range": bars_in_range,
        "first_bar_t": first_bar_t, "last_bar_t": last_bar_t,
        "buy_hold_pct": bh["avg"], "buy_hold_by_symbol": {k: v for k, v in bh.items() if k != "avg"},
        "skips": skips_total, "skipped_total": sum(skips_total.values()),
        "days_considered": days_total, "trades_per_year": (len(all_trades) / years) if years > 0 else None,
        "by_pair": {k: {kk: vv for kk, vv in r.items() if kk not in ("trade_log", "equity_curve", "trades_list")}
                    for k, r in per_pair.items()},
        "note": ("FX ask is modelled from the fixed spread estimate in the data (EUR/USD 0.8, GBP/USD 1.2, "
                 "USD/JPY 1.0 pips), not real quote history. Cost = spread + 0.05% slippage per fill; no taker fee."),
    }
    out_params = dict(p)
    out_params["fee"] = 0.0
    out_params["starting_balance"] = starting_total if len(series) > 1 else p["starting_balance"]
    out_params["per_pair_balance"] = p["starting_balance"]
    out_params["slippage"] = slip
    if len(series) == 1:
        only = list(per_pair.values())[0]
        result = dict(only)
        result.update({
            "engine_version": ENGINE_VERSION, "params": out_params,
            "stats": stats, "curve": combined_curve,
            "ma": {s["key"]: {"fast": None, "slow": None} for s in series},
            "by_pair": {s["key"]: only}, "trades": all_trades,
        })
        result["return_pct"] = stats["total_return_pct"]
        result.pop("trade_log", None)
        result.pop("trades_list", None)
        return result
    # Combined result for the page: keep trades separate from the count fields.
    return {
        "engine_version": ENGINE_VERSION, "params": out_params, "trades": all_trades,
        "stats": stats, "curve": combined_curve,
        "ma": {s["key"]: {"fast": None, "slow": None} for s in series},
        "by_pair": per_pair, "return_pct": stats["total_return_pct"],
        "max_drawdown_pct": stats["max_drawdown_pct"], "fees_paid": 0.0, "funding_paid": 0.0,
    }


def decode_series(doc):
    """Turn one page candle file (docs/data/backtest/<id>.json) into engine series.

    The same format docs/backtest-engine.js reads, so Python and the browser see
    the same rounded prices.
    """
    import base64
    import struct

    def unpack(text, count):
        raw = base64.b64decode(text)
        return list(struct.unpack("<" + "I" * count, raw))

    n = int(doc["n"])
    scale = 10 ** int(doc["dec"])
    t0, step = int(doc["t0"]), int(doc["step"])
    if doc.get("t_mode") == "array":
        ts = unpack(doc["t"], n)
    else:
        ts = [t0 + i * step for i in range(n)]
        over = doc.get("overrides") or []
        for k in range(0, len(over), 2):
            ts[int(over[k])] = int(over[k + 1])
    cols = {name: unpack(doc[name], n) for name in ("o", "h", "l", "c")}
    vols = None
    if doc.get("v"):
        raw_v = base64.b64decode(doc["v"])
        vols = list(struct.unpack("<" + "f" * n, raw_v))
    bars = [{"t": ts[i], "o": cols["o"][i] / scale, "h": cols["h"][i] / scale,
             "l": cols["l"][i] / scale, "c": cols["c"][i] / scale} for i in range(n)]
    if vols is not None:
        for i in range(n):
            bars[i]["v"] = vols[i]
    out = {"key": doc["key"], "label": doc["label"], "bars": bars}
    if doc.get("spread_pips") is not None:
        out["spread_pips"] = float(doc["spread_pips"])
    if doc.get("pair"):
        out["pair"] = doc["pair"]
    return out


def decode_file(path):
    """Read one page candle file from disk (test / build helper)."""
    import json
    with open(path, "r", encoding="utf-8") as fh:
        return decode_series(json.load(fh))
