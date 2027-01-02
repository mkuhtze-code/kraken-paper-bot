"""One clear default rule set per market (plus the unchanged bot-1 profile).

PAPER ONLY. Only the "crypto-daytrade" profile uses shorting (and only in
day trading mode); leverage is a per-bot setting in data/bots.json, never a
profile rule. Every trend profile has:
  * a moving-average trend filter (close above the average, average rising),
  * a breakout high (close above the last N highs),
  * a hard stop set at entry (fixed percent, or a multiple of ATR(14)),
  * a trend-break exit (candle closes below the exit average),
  * risk 1% of that bot's equity per trade, fees included.

The default profiles are conservative starting points, not fitted results.
Bot 1 ("Crypto BTC/ETH") keeps rules v2 exactly: fixed 5% stop and the
100-bar / 55-bar numbers, as tested in docs/STRATEGY_REVIEW.md.
"""

from config import TIMEFRAMES

RISK_CAP_PCT = 0.01  # never more than 1% of a bot's equity at the stop
MINUTES_TO_TIMEFRAME = {minutes: label for label, minutes in TIMEFRAMES.items()}

PROFILES = {
    # Bot 1 only: the rules from the 2026 strategy review ("rules v2").
    "crypto-btceth-v2": {
        "market": "crypto", "label": "crypto v2 (BTC/ETH): 4h, 100-bar avg, 55-bar high, fixed 5% stop",
        "candle_minutes": 240, "ma_period": 100, "breakout": 55, "slope_lb": 5, "exit_ma": 100,
        "entry_type": "breakout",
        "stop_mode": "pct", "stop_value": 0.05, "atr_period": 14, "risk_pct": 0.01,
        "take_profit_r": 0.0, "daily_only": False,
    },
    # Volume-backed daily breakout (passed on unseen data on BTC and ETH only).
    # Long only: close above the prior 55-day high AND volume above 1.5 x its
    # 20-day average; exit on a close below the 20-day average (fills next
    # daily open) or a 1.5 x ATR(14) stop set at entry. 1% risk, 1x leverage.
    "crypto-volume-breakout": {
        "market": "crypto",
        "label": ("crypto volume breakout: 1d, 55-day high breakout with volume above 1.5 x its 20-day average, "
                  "exit on a close below the 20-day average or a 1.5 x ATR(14) stop"),
        "candle_minutes": 1440, "breakout": 55, "volume_lookback": 20, "volume_factor": 1.5,
        "exit_ma": 20, "stop_mode": "atr", "stop_value": 1.5, "atr_period": 14,
        "risk_pct": 0.01, "take_profit_r": 0.0, "daily_only": True, "strategy": "volume-breakout",
    },
    # Pin bar at a level (daily or 4h): swing + prior day/week levels, wick
    # ratio, trend filter, ATR-buffer stop and close-below-exit-average exit.
    "crypto-pinbar": {
        "market": "crypto",
        "label": ("crypto pin bar at a level: daily or 4h, 3-bar swing plus prior day/week levels, "
                  "lower/upper wick at least 2 x body and 60% of range, 20-bar trend filter, "
                  "stop 0.25 x ATR(14) beyond the pin, exit on a close below/above the 20-bar average"),
        "candle_minutes": 1440, "strategy": "pinbar", "pivot_n": 3, "wick_ratio": 2.0,
        "trend_ma": 20, "exit_ma": 20, "stop_atr": 0.25, "stop_mode": "atr",
        "stop_value": 0.25, "atr_period": 14, "risk_pct": 0.01, "take_profit_r": 0.0,
        "daily_only": False,
    },
    # Day trading profile: 15m entries filtered by the 4h trend. Shorts allowed
    # here only. The rules live in daytrade.py; these numbers are the same ones.
    "crypto-daytrade": {
        "market": "crypto",
        "label": ("crypto day trading: 15m entries, 4h trend filter (100-bar average, rising/falling over 5 bars), "
                  "3-candle pullback then fresh 20-bar high/low, 1.5 x ATR(14) stop, exit when the 4h filter flips"),
        "candle_minutes": 15, "ma_period": 100, "breakout": 20, "slope_lb": 5, "exit_ma": 100,
        "stop_mode": "atr", "stop_value": 1.5, "atr_period": 14, "risk_pct": 0.01,
        "daily_only": False, "strategy": "daytrade", "pullback": 3,
        "filter_ma": 100, "filter_slope_lb": 5,
    },
    # Median day-rule setting from the fee sensitivity run in
    # docs/DAILY_PROFIT_FEASIBILITY.md (variant V0022: filter_ma 70, slope 8,
    # breakout 15, pullback 3, stop 1.5 x ATR(16), confirm_candles 3,
    # exit filter_flip, taker entry). Pre-registered paper test profile only.
    "crypto-daytrade-median": {
        "market": "crypto",
        "label": ("crypto day median (fee sensitivity): 15m entries, 4h filter 70-bar average rising/falling "
                  "over 8 bars, 3-candle pullback then fresh 15-bar high/low, 1.5 x ATR(16) stop, "
                  "3-candle confirmation, exit when the 4h filter flips"),
        "candle_minutes": 15, "ma_period": 70, "breakout": 15, "slope_lb": 8, "exit_ma": 70,
        "stop_mode": "atr", "stop_value": 1.5, "atr_period": 16, "risk_pct": 0.01,
        "daily_only": False, "strategy": "daytrade", "pullback": 3,
        "filter_ma": 70, "filter_slope_lb": 8, "confirm_candles": 3, "exit_mode": "filter_flip",
    },
    # EDGE HUNT pass (docs/EDGE_HUNT/2027-01-02.md, docs/MULTI_TIMEFRAME.md):
    # slow_4h_style 1h entry rule with the Europe 08:00-16:00 UTC session filter
    # and break-even after +1R (setting session=europe_08_16). Exact tested
    # numbers; see docs/CHALLENGE_RESTART_2027-01-02.md for the mapping.
    "crypto-session-1h": {
        "market": "crypto",
        "label": ("crypto session-filtered 1h entry: closed 1h candles, close above 100-bar average, "
                  "55-bar high, slope 5, exit below 100-bar average, 3 x ATR(14) stop, "
                  "break-even after +1R, Europe session 08:00-16:00 UTC on the signal close"),
        "candle_minutes": 60, "ma_period": 100, "breakout": 55, "slope_lb": 5, "exit_ma": 100,
        "entry_type": "breakout",
        "stop_mode": "atr", "stop_value": 3.0, "atr_period": 14, "risk_pct": 0.01,
        "take_profit_r": 0.0, "daily_only": False,
        "session": "europe_08_16", "break_even_after_r": 1.0,
    },
    # Default crypto profile for new crypto bots (for example XRP): ATR stop on 4h candles.
    "crypto": {
        "market": "crypto", "label": "crypto: 4h, 100-bar avg, 55-bar high, 3 x ATR(14) stop, exit below 100-bar avg",
        "candle_minutes": 240, "ma_period": 100, "breakout": 55, "slope_lb": 5, "exit_ma": 100,
        "entry_type": "breakout",
        "stop_mode": "atr", "stop_value": 3.0, "atr_period": 14, "risk_pct": 0.01,
        "take_profit_r": 0.0, "daily_only": False,
    },
    # Default stock profile (for example NVDA): daily candles, faster filter, ATR stop.
    "stock": {
        "market": "stock", "label": "stock: daily, 50-day avg, 20-day high, 3 x ATR(14) stop, exit below 50-day avg",
        "candle_minutes": 1440, "ma_period": 50, "breakout": 20, "slope_lb": 5, "exit_ma": 50,
        "entry_type": "breakout",
        "stop_mode": "atr", "stop_value": 3.0, "atr_period": 14, "risk_pct": 0.01,
        "take_profit_r": 0.0, "daily_only": True,
    },
    # Default forex profile (for example EUR/USD): daily candles, tighter ATR stop (less noise).
    "forex": {
        "market": "forex", "label": "forex: daily, 50-day avg, 20-day high, 2.5 x ATR(14) stop, exit below 50-day avg",
        "candle_minutes": 1440, "ma_period": 50, "breakout": 20, "slope_lb": 5, "exit_ma": 50,
        "entry_type": "breakout",
        "stop_mode": "atr", "stop_value": 2.5, "atr_period": 14, "risk_pct": 0.01,
        "take_profit_r": 0.0, "daily_only": True,
    },
    # Forex opening range breakout (owner's rule), disabled in data/bots.json:
    # 15m candles, day open 22:00 UTC (17:00 New York standard; about 11:00 NZ
    # in summer), band = high/low of the last two 1h candles of the previous
    # day, entry on the first 15m close outside the band, stop at the other
    # side of the band, exit at the day close. Cost = fixed spread estimate
    # per pair plus 0.05% slippage per fill; no taker fee. 1% risk, 1x.
    "forex-orb": {
        "market": "forex",
        "label": ("forex ORB: 22:00 UTC open (17:00 New York; about 11:00 NZ in summer), last two 1h candles band, "
                  "first 15m close outside, stop other side of band, day-close exit, 1% risk, 1x"),
        "candle_minutes": 15, "strategy": "orb", "daily_only": False,
        "band_candle_minutes": 60, "band_candles": 2, "stop_mode": "band", "stop_atr": 1.5,
        "atr_period": 14, "exit_mode": "day_close", "max_band_atr": 6.0,
        "risk_pct": 0.01, "slippage": 0.0005,
    },
}

# Default profile per market (used when a bot does not name one).
DEFAULT_PROFILE = {"crypto": "crypto", "stock": "stock", "forex": "forex"}

MARKETS = ("crypto", "stock", "forex")


class ProfileError(Exception):
    """The registry names a profile or market the code does not know."""


def _auto_tune_float(value, lo, hi):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v != v or v < lo or v > hi:
        return None
    return v


def _auto_tune_int(value, lo, hi):
    v = _auto_tune_float(value, lo, hi)
    if v is None or int(v) != v:
        return None
    return int(v)


def apply_auto_tune(p, assigned):
    """Apply saved auto-tuned rule settings to a profile copy.

    Only rule fields are accepted. Risk, fee and slippage stay with the bot
    and profile settings; invalid or out-of-range values are ignored so a bad
    registry entry cannot loosen the honesty rules.
    """
    if not isinstance(assigned, dict) or not assigned:
        return p
    out = dict(p)
    strategy = out.get("strategy", "trend")
    parts = []
    if strategy == "orb":
        if "band_candle_minutes" in assigned:
            v = _auto_tune_int(assigned.get("band_candle_minutes"), 15, 240)
            if v in (15, 60, 240):
                out["band_candle_minutes"] = v
                parts.append(f"band candle {v}m")
        sm = assigned.get("stop_mode")
        if sm in ("band", "atr"):
            out["stop_mode"] = sm
        if "stop_atr" in assigned:
            v = _auto_tune_float(assigned.get("stop_atr"), 0.1, 10.0)
            if v is not None:
                out["stop_atr"] = v
                if out.get("stop_mode") == "atr":
                    parts.append(f"stop {v:g} x ATR")
        if out.get("stop_mode") == "band" and sm == "band":
            parts.append("stop other side of band")
        if "atr_period" in assigned:
            v = _auto_tune_int(assigned.get("atr_period"), 2, 100)
            if v is not None:
                out["atr_period"] = v
                parts.append(f"ATR period {v}")
        if assigned.get("exit_mode") in ("day_close", "target_1.5", "target_2", "target_3"):
            out["exit_mode"] = assigned["exit_mode"]
            parts.append(f"exit {assigned['exit_mode']}")
        if "max_band_atr" in assigned:
            v = _auto_tune_float(assigned.get("max_band_atr"), 0.5, 50.0)
            if v is not None:
                out["max_band_atr"] = v
                parts.append(f"max band {v:g} ATR")
    elif strategy == "pinbar":
        for key, lo, hi, label in (("pivot_n", 2, 10, "swing pivot"), ("trend_ma", 2, 400, "trend average"),
                                   ("exit_ma", 2, 400, "exit average"), ("atr_period", 2, 100, "ATR period")):
            if key in assigned:
                v = _auto_tune_int(assigned.get(key), lo, hi)
                if v is not None:
                    out[key] = v
                    parts.append(f"{label} {v}")
        for key, lo, hi, label in (("wick_ratio", 0.5, 10.0, "wick ratio"), ("stop_atr", 0.0, 10.0, "stop ATR buffer")):
            if key in assigned:
                v = _auto_tune_float(assigned.get(key), lo, hi)
                if v is not None:
                    out[key] = v
                    parts.append(f"{label} {v:g}")
    elif strategy == "daytrade":
        for key, lo, hi, label in (("filter_ma", 2, 400, "4h filter avg"), ("filter_slope_lb", 1, 60, "4h slope"),
                                   ("pullback", 1, 10, "pullback candles"), ("breakout", 2, 400, "breakout lookback"),
                                   ("confirm_candles", 1, 5, "confirmation closes")):
            if key in assigned:
                v = _auto_tune_int(assigned.get(key), lo, hi)
                if v is not None:
                    out[key] = v
                    parts.append(f"{label} {v}")
        if assigned.get("stop_mode") in ("atr",):
            out["stop_mode"] = "atr"
        if "stop_value" in assigned:
            v = _auto_tune_float(assigned.get("stop_value"), 0.1, 10.0)
            if v is not None:
                out["stop_value"] = v
                parts.append(f"stop {v:g} x ATR")
        if "atr_period" in assigned:
            v = _auto_tune_int(assigned.get("atr_period"), 2, 100)
            if v is not None:
                out["atr_period"] = v
                parts.append(f"ATR period {v}")
    elif strategy == "volume-breakout":
        for key, lo, hi, label in (("breakout", 2, 400, "breakout lookback"), ("exit_ma", 2, 400, "exit avg"),
                                   ("volume_lookback", 2, 400, "volume lookback")):
            if key in assigned:
                v = _auto_tune_int(assigned.get(key), lo, hi)
                if v is not None:
                    out[key] = v
                    parts.append(f"{label} {v}")
        if "volume_factor" in assigned:
            v = _auto_tune_float(assigned.get("volume_factor"), 1.0, 5.0)
            if v is not None:
                out["volume_factor"] = v
                parts.append(f"volume factor {v:g}")
        stop_raw = assigned.get("stop_atr", assigned.get("stop_value"))
        if stop_raw is not None:
            v = _auto_tune_float(stop_raw, 0.1, 10.0)
            if v is not None:
                out["stop_value"] = v
                out["stop_mode"] = "atr"
                parts.append(f"stop {v:g} x ATR")
        if "atr_period" in assigned:
            v = _auto_tune_int(assigned.get("atr_period"), 2, 100)
            if v is not None:
                out["atr_period"] = v
                parts.append(f"ATR period {v}")
    elif strategy == "trend":
        for key, lo, hi, label in (("ma_period", 2, 400, "fast avg"), ("breakout", 2, 400, "lookback"),
                                   ("slope_lb", 1, 60, "slope lookback")):
            if key in assigned:
                v = _auto_tune_int(assigned.get(key), lo, hi)
                if v is not None:
                    out[key] = v
                    parts.append(f"{label} {v}")
        if "exit_ma" in assigned:
            v = _auto_tune_int(assigned.get("exit_ma"), 2, 400)
            if v is not None:
                out["exit_ma"] = v
                parts.append(f"exit avg {v}")
        if assigned.get("stop_mode") in ("pct", "atr"):
            out["stop_mode"] = assigned["stop_mode"]
        if "stop_value" in assigned:
            mode = out.get("stop_mode", "atr")
            lo, hi = (0.0001, 0.5) if mode == "pct" else (0.1, 10.0)
            v = _auto_tune_float(assigned.get("stop_value"), lo, hi)
            if v is not None:
                out["stop_value"] = v
                if mode == "pct":
                    parts.append(f"stop {v * 100:g}%")
                else:
                    parts.append(f"stop {v:g} x ATR")
        if "atr_period" in assigned:
            v = _auto_tune_int(assigned.get("atr_period"), 2, 100)
            if v is not None:
                out["atr_period"] = v
                parts.append(f"ATR period {v}")
        if assigned.get("entry_type") in ("breakout", "cross"):
            out["entry_type"] = assigned["entry_type"]
            parts.append("entry " + assigned["entry_type"])
        if "take_profit_r" in assigned:
            v = _auto_tune_float(assigned.get("take_profit_r"), 0.0, 10.0)
            if v is not None:
                out["take_profit_r"] = v
                if v > 0:
                    parts.append(f"take profit {v:g} x stop")
        if isinstance(assigned.get("volume_gate"), bool):
            out["volume_gate"] = assigned["volume_gate"]
            if assigned["volume_gate"]:
                parts.append("volume gate on")
        if "volume_lookback" in assigned:
            v = _auto_tune_int(assigned.get("volume_lookback"), 2, 400)
            if v is not None:
                out["volume_lookback"] = v
                parts.append(f"volume lookback {v}")
        if "volume_factor" in assigned:
            v = _auto_tune_float(assigned.get("volume_factor"), 1.0, 5.0)
            if v is not None:
                out["volume_factor"] = v
                parts.append(f"volume factor {v:g}")
        if isinstance(assigned.get("volume_direction"), bool):
            out["volume_direction"] = assigned["volume_direction"]
    if not parts:
        return p
    base_label = str(out.get("label") or "").strip().rstrip(".")
    out["label"] = (base_label + ". Auto-tuned: " + ", ".join(parts))
    return out


def get_profile(name, market=None, timeframe=None, overrides=None):
    """Return the profile dict for a name. Fall back to the market default.

    timeframe ("15m", "1h", "4h", "1d") sets the candle size the profile runs
    on. The rule numbers stay the same; stops and size come from the ATR of
    that timeframe's candles, and the 1% risk cap and hard stop still apply.
    Stock and forex bots can only use "1d" (free daily candles). Without a
    timeframe the profile's own candle size is used (4h crypto, 1d stock/forex).
    """
    if not name and market:
        name = DEFAULT_PROFILE.get(market)
    if name not in PROFILES:
        raise ProfileError(f"unknown profile {name!r}")
    p = dict(PROFILES[name])
    p["name"] = name
    if market and p["market"] != market:
        raise ProfileError(f"profile {name!r} is for market {p['market']!r}, not {market!r}")
    base_tf = MINUTES_TO_TIMEFRAME.get(int(p.get("candle_minutes", 240)), "4h")
    if timeframe:
        tf = str(timeframe).strip().lower()
        if tf not in TIMEFRAMES:
            raise ProfileError(f"unknown timeframe {timeframe!r}")
        if p.get("strategy") == "orb":
            if tf != "15m":
                raise ProfileError("forex ORB uses 15m candles (timeframe 15m)")
        elif p["market"] == "stock" and tf != "1d":
            raise ProfileError("stock bots can only use daily candles (timeframe 1d)")
        elif p["market"] == "forex" and tf not in ("15m", "1h", "4h", "1d"):
            raise ProfileError("forex bots use 15m, 1h, 4h or 1d candles")
        if p.get("strategy") == "daytrade" and tf != "15m":
            raise ProfileError("day trading uses 15m entries with a 4h trend filter (timeframe 15m)")
        if p.get("strategy") == "volume-breakout" and tf != "1d":
            raise ProfileError("the volume breakout rule uses daily candles (timeframe 1d)")
        if p.get("strategy") == "pinbar" and tf not in ("1d", "4h"):
            raise ProfileError("the pin bar rule uses daily or 4h candles (timeframe 1d or 4h)")
        p["timeframe"] = tf
    else:
        p["timeframe"] = base_tf
    p["candle_minutes"] = TIMEFRAMES[p["timeframe"]]
    if p["market"] == "crypto" and p["timeframe"] != "4h":
        p["label"] = p["label"].replace("4h,", f"{p['timeframe']},", 1)
    if p["market"] in ("stock", "forex") and p.get("strategy") != "orb":
        # Label the actual candle size: stock is always daily; forex can be
        # intraday from the 15m bid file resampled to the bot's timeframe.
        p["label"] = p["label"].replace("daily,", f"{p['timeframe']},", 1)
        p["label"] = p["label"].replace("50-day", "50-bar").replace("20-day", "20-bar")
        p["daily_only"] = p["timeframe"] == "1d"
    p["risk_pct"] = min(float(p.get("risk_pct", RISK_CAP_PCT)), RISK_CAP_PCT)
    p["daily_only"] = bool(p.get("daily_only"))
    p["strategy"] = p.get("strategy", "trend")
    if p["strategy"] == "orb":
        p["market"] = "forex"
        p["timeframe"] = "15m"
        p["candle_minutes"] = 15
    p = apply_auto_tune(p, overrides)
    return p


def stop_description(p, side="long"):
    """Plain words for the stop rule of a profile (for the log and dashboard)."""
    where = "above" if side == "short" else "below"
    if p.get("stop_mode") == "pct":
        return f"{p['stop_value'] * 100:g}% {where} entry"
    if p.get("stop_mode") == "band":
        return "other side of the opening range band"
    return f"{p.get('stop_value', 0):g} x ATR({p.get('atr_period', 14)}) {where} entry"
