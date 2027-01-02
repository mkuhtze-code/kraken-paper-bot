"""Bot registry: data/bots.json lists every bot the platform runs.

Each bot entry has:
  id            short name used in paths and URLs (letters, digits, dash)
  name          display name
  market        "crypto", "stock" or "forex"
  symbol        one symbol as a string, or a list (bot 1 has BTC/USD and ETH/USD)
  data_source   "kraken" or "binance" (crypto spot), "yahoo" (stock and forex
                daily candles) or "histdata" (forex intraday bid data)
  source_symbol optional: the Yahoo ticker when it differs (NVDA, EURUSD=X)
  timeframe     candles the bot looks at: "15m", "1h", "4h" or "1d" (optional)
                Crypto bots: all four. Stock and forex: "1d" only (free daily
                data). Default when left out: "4h" crypto, "1d" stock/forex.
  enabled       true/false: false = the runner does not tick this bot
  wallet        paper money the bot starts with (virtual)
  profile       rules profile name from profiles.py
  strategy      optional "trend" (default) or "daytrade". Day trading uses
                15m entries filtered by the 4h trend and is the only mode that
                may go short. Crypto bots only, timeframe must be "15m".
  leverage      optional number, default 2. Leverage the calculator may use.
                Must be at least 1 and not above leverage_max (see below).
  leverage_max  optional per-bot ceiling, default 5 for new bots. Crypto bots
                may set up to the hard maximum of 50; stock and forex bots 5.
                Above 50 is rejected with a clear error. The loss calculator
                cuts the size so the stop stays at least 1.6x nearer than the
                liquidation price (less leverage if needed). A bot at 3 or
                more gets a plain warning and its funding cost is shown.
  risk_mode     optional "pct" (default) or "usd". "pct": risk_value is a
                fraction of the bot's equity (0.01 = 1%). "usd": risk_value is
                a dollar amount per trade (for example 250). The risk amount
                is the same for every trade; the stop distance (from the
                trade's own range) sets the size. Existing bots keep 1%.
  risk_value    optional number for risk_mode (default 0.01 or 250).
  aggressiveness optional "conservative", "balanced" or "aggressive". One
                choice that sets risk per trade (0.5%, 1% or 2%), leverage
                (1x or up to 2x, never above leverage_max) and the drawdown
                pause (10%, 25% or 40%). Missing on old bots, which keep their
                own settings and the 25% drawdown pause.
  drawdown_pause_pct optional per-bot drawdown pause percent (default 25 for
                old bots). Set by the aggressiveness choice.
  day_entry     day trading only, optional: "current" (default), "confirm2"
                (two closes beyond the signal close) or "fresh4h" (first 6
                hours after a fresh 4h breakout).
  day_exit      day trading only, optional: "filter_flip" (default),
                "target_1.5", "target_2", "target_3", "trail_4h", "time_8",
                "time_16" or "time_32".
  allow_shorts  optional true/false, default false. Trend bots only: true
                lets the trend rule open paper shorts (mirror of the long rule)
                and charges a simple daily borrow cost on the short notional.
                Off for every bot that does not set it.
  slippage_mode optional "measured" (default for crypto bots) or "none".
                "measured" applies the measured $10k p90 slippage per fill from
                docs/EXECUTION_EDGE.md by symbol (BTC 0.30, ETH 0.75, XRP 1.55,
                SOL 1.32 bps; 1.55 bps when no line exists) and logs it. Stock
                and forex bots and scorecard-exempt test bots default to "none".
  maker_entry   optional true/false, default false (taker). true = entry as a
                limit order at the signal price (maker fee 0.10%), filled only
                if a later candle trades through it, otherwise cancelled.
  duration_days optional number of days greater than 0, or null (no limit).
                Starts on first tick after create/enable/restart; stops when up.
  loss_cap_usd  optional dollar loss cap greater than 0, or null (no cap).
                Mark-to-market against run-start equity, checked every tick.
  restart_token optional internal marker. A new value makes the next tick
                restart the run with a fresh duration and loss cap.
  scorecard_exempt optional true/false, default false. true = this bot is part
                of a running pre-registered fixed test (for example the 28-day
                crypto-day-median test). It still gets the scorecard each tick
                but is NOT auto-paused by the scorecard rules during its test.
  challenge     optional challenge tracking object: start_date (YYYY-MM-DD),
                end_date (YYYY-MM-DD), timezone (IANA name such as
                Pacific/Auckland), start_balance, target and days. The dashboard
                card uses these fields; it does not change the bot rules.
  note          optional short label shown on the bot page (plain words).
  paused        optional true/false (same effect as the per-bot PAUSED file)

The registry never holds keys or secrets. PAPER ONLY.
"""

import datetime as dt
import json
import os
import re
import shutil
import time
from zoneinfo import ZoneInfo

import config
import daytrade
import brain as brain_module
import strategies
from strategies import StrategyError
from config import (ALLOWED_TIMEFRAMES, BOTS_DIR, DEFAULT_TIMEFRAME, LEVERAGE_CAP_DEFAULT, LEVERAGE_DEFAULT,
                    LEVERAGE_MAX, MARKET_ALIASES, REGISTRY_PATH, RISK_MODE_DEFAULT, RISK_PCT_DEFAULT,
                    RISK_USD_DEFAULT, STARTING_BALANCE, SUPPORTED_SYMBOLS, TIMEFRAME_ORDER, TIMEFRAMES)
from profiles import MARKETS, PROFILES, ProfileError, get_profile

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")


class RegistryError(Exception):
    """The registry file is missing or a bot entry is not valid."""


def _symbols(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and value and all(isinstance(s, str) and s for s in value):
        return list(value)
    raise RegistryError("symbol must be a string or a non-empty list of strings")


def canonical_symbol(market, symbol):
    """Normalise one symbol and check that this market has data for it."""
    raw = str(symbol).strip().upper()
    if market == "crypto" and "/" not in raw:
        raw = raw + "/USD"
    if market == "forex" and "/" not in raw and len(raw) == 6:
        raw = raw[:3] + "/" + raw[3:]
    allowed = SUPPORTED_SYMBOLS.get(market, ())
    if raw not in allowed:
        raise RegistryError(
            f"no data for symbol {symbol!r} in market {market}. "
            f"Pick one of: {', '.join(allowed)}")
    return raw


def _data_source(bid, market, timeframe, strategy, source):
    """Check the market/source pairing and choose the default when omitted."""
    src = str(source or "").strip().lower()
    if strategy == "orb":
        if market != "forex":
            raise RegistryError(f"bot {bid}: ORB is for forex bots only")
        if src not in ("", "histdata"):
            raise RegistryError(f"bot {bid}: forex ORB uses data_source 'histdata'")
        return "histdata"
    if not src:
        if market == "crypto":
            src = "kraken"
        elif market == "stock":
            src = "yahoo"
        else:
            src = "histdata" if timeframe in ("15m", "1h", "4h") else "yahoo"
    if src not in ("kraken", "binance", "yahoo", "histdata"):
        raise RegistryError(f"bot {bid}: data_source must be 'kraken', 'binance', 'yahoo' or 'histdata'")
    if market == "crypto" and src not in ("kraken", "binance"):
        raise RegistryError(f"bot {bid}: crypto bots use data_source 'kraken' or 'binance' (spot)")
    if market == "stock" and src != "yahoo":
        raise RegistryError(f"bot {bid}: stock bots use data_source 'yahoo' (free daily candles)")
    if market == "forex":
        if src == "yahoo" and timeframe != "1d":
            raise RegistryError(
                f"bot {bid}: forex timeframe {timeframe} uses data_source 'histdata' "
                f"(15m bid data resampled); 'yahoo' is daily only")
    return src


def normalise_bot(raw, index=0):
    """Validate one bot entry and fill in defaults. Returns a clean dict."""
    if not isinstance(raw, dict):
        raise RegistryError(f"bot #{index + 1} is not an object")
    bid = str(raw.get("id", "")).strip()
    if not ID_RE.match(bid):
        raise RegistryError(f"bot id {bid!r} is not valid (use lower-case letters, digits, dash; 2-32 chars)")
    raw_market = str(raw.get("market", "")).strip().lower()
    market = MARKET_ALIASES.get(raw_market, raw_market)
    if market not in MARKETS:
        raise RegistryError(f"bot {bid}: market must be one of crypto, stock (stocks) or forex")
    name = str(raw.get("name") or bid).strip()
    symbols = [canonical_symbol(market, s) for s in _symbols(raw.get("symbol"))]
    raw_strategy = str(raw.get("strategy") or "trend").strip().lower()
    raw_sid = str(raw.get("strategy_id") or "").strip().lower()
    try:
        if raw_sid:
            strategy_id = strategies.resolve_id(raw_sid)
        elif strategies.has_strategy(raw_strategy) and raw_strategy not in strategies.ENGINE_DEFAULT_ID:
            strategy_id = raw_strategy
        else:
            strategy_id = strategies.resolve_id(raw_strategy)
    except StrategyError as exc:
        raise RegistryError(f"bot {bid}: {exc}") from exc
    if strategies.is_benchmark(strategy_id):
        raise RegistryError(f"bot {bid}: {strategy_id} is a benchmark, not a trading strategy; pick another strategy")
    if not strategies.is_bot_available(strategy_id):
        raise RegistryError(f"bot {bid}: {strategy_id} is a research-only strategy and cannot be assigned to a bot")
    strategy = strategies.engine_for(strategy_id)
    sdef = strategies.get_strategy(strategy_id)
    if market not in sdef["markets"]:
        raise RegistryError(f"bot {bid}: strategy {strategy_id!r} works on {', '.join(sdef['markets'])}, not {market}")
    default_tf = "15m" if strategy == "orb" else DEFAULT_TIMEFRAME[market]
    timeframe = str(raw.get("timeframe") or default_tf).strip().lower()
    if timeframe not in TIMEFRAMES:
        raise RegistryError(f"bot {bid}: timeframe must be one of {', '.join(TIMEFRAME_ORDER)}")
    if timeframe not in sdef["timeframes"]:
        raise RegistryError(f"bot {bid}: strategy {strategy_id!r} uses timeframe one of {', '.join(sdef['timeframes'])} (got {timeframe})")
    if strategy == "orb":
        if market != "forex":
            raise RegistryError(f"bot {bid}: ORB is for forex bots only")
        if timeframe != "15m":
            raise RegistryError(f"bot {bid}: forex ORB uses 15m candles (timeframe 15m)")
    elif timeframe not in ALLOWED_TIMEFRAMES[market]:
        if market == "stock":
            raise RegistryError(f"bot {bid}: stock bots can only use timeframe 1d (free daily candles)")
        raise RegistryError(
            f"bot {bid}: {market} bots use timeframe one of {', '.join(ALLOWED_TIMEFRAMES[market])} "
            f"(got {timeframe})")
    source = _data_source(bid, market, timeframe, strategy, raw.get("data_source"))
    profile_name = raw.get("profile") or None
    if strategy == "daytrade":
        if market != "crypto":
            raise RegistryError(f"bot {bid}: day trading is for crypto bots only (4h filter + 15m entries)")
        if timeframe != "15m":
            raise RegistryError(f"bot {bid}: day trading uses 15m candles with a 4h trend filter (timeframe 15m)")
        if not profile_name:
            profile_name = "crypto-daytrade"
    elif strategy == "orb" and not profile_name:
        profile_name = "forex-orb"
    elif strategy == "volume-breakout" and (not profile_name or profile_name == "crypto"):
        profile_name = "crypto-volume-breakout"
    elif strategy == "pinbar" and (not profile_name or profile_name == "crypto"):
        profile_name = "crypto-pinbar"
    try:
        profile = get_profile(profile_name, market, timeframe)
    except ProfileError as exc:
        raise RegistryError(f"bot {bid}: {exc}") from exc
    if strategy == "daytrade" and profile.get("strategy") != "daytrade":
        raise RegistryError(f"bot {bid}: day trading bots use profile 'crypto-daytrade' (got {profile['name']!r})")
    if strategy == "trend" and profile.get("strategy") == "daytrade":
        raise RegistryError(f"bot {bid}: profile 'crypto-daytrade' needs strategy 'daytrade'")
    if strategy == "orb" and profile.get("strategy") != "orb":
        raise RegistryError(f"bot {bid}: ORB bots use profile 'forex-orb' (got {profile['name']!r})")
    if strategy != "orb" and profile.get("strategy") == "orb":
        raise RegistryError(f"bot {bid}: profile 'forex-orb' needs strategy 'orb'")
    if strategy == "volume-breakout" and profile.get("strategy") != "volume-breakout":
        raise RegistryError(f"bot {bid}: volume breakout bots use profile 'crypto-volume-breakout' (got {profile['name']!r})")
    if strategy != "volume-breakout" and profile.get("strategy") == "volume-breakout":
        raise RegistryError(f"bot {bid}: profile 'crypto-volume-breakout' needs strategy 'volume-breakout'")
    if strategy == "pinbar" and profile.get("strategy") != "pinbar":
        raise RegistryError(f"bot {bid}: pin bar bots use profile 'crypto-pinbar' (got {profile['name']!r})")
    if strategy != "pinbar" and profile.get("strategy") == "pinbar":
        raise RegistryError(f"bot {bid}: profile 'crypto-pinbar' needs strategy 'pinbar'")
    lev_raw = raw.get("leverage", LEVERAGE_DEFAULT)
    if isinstance(lev_raw, bool):
        raise RegistryError(f"bot {bid}: leverage must be a number between 1 and {LEVERAGE_MAX:g}")
    try:
        lev = float(lev_raw)
    except (TypeError, ValueError):
        raise RegistryError(f"bot {bid}: leverage must be a number")
    if lev != lev or lev > LEVERAGE_MAX:
        raise RegistryError(f"bot {bid}: leverage {lev:g} is above the hard maximum of {LEVERAGE_MAX:g}")
    if lev < 1.0:
        raise RegistryError(f"bot {bid}: leverage must be between 1 and {LEVERAGE_MAX:g}")
    lev = int(lev) if float(lev).is_integer() else lev
    # Per-bot leverage ceiling: default 5 for new bots; crypto up to 50, others 5.
    cap_top = LEVERAGE_MAX if market == "crypto" else LEVERAGE_CAP_DEFAULT
    cap_raw = raw.get("leverage_max", min(LEVERAGE_CAP_DEFAULT, cap_top))
    if isinstance(cap_raw, bool):
        raise RegistryError(f"bot {bid}: leverage_max must be a number between 1 and {LEVERAGE_MAX:g}")
    try:
        lev_max = float(cap_raw)
    except (TypeError, ValueError):
        raise RegistryError(f"bot {bid}: leverage_max must be a number")
    if lev_max != lev_max or lev_max > LEVERAGE_MAX:
        raise RegistryError(f"bot {bid}: leverage_max {lev_max:g} is above the hard maximum of {LEVERAGE_MAX:g}")
    if lev_max < 1.0:
        raise RegistryError(f"bot {bid}: leverage_max must be between 1 and {LEVERAGE_MAX:g}")
    if market != "crypto" and lev_max > LEVERAGE_CAP_DEFAULT:
        raise RegistryError(f"bot {bid}: {market} bots have leverage_max at most {LEVERAGE_CAP_DEFAULT:g}")
    lev_max_int = int(lev_max) if float(lev_max).is_integer() else lev_max
    try:
        agg_level = config.aggressiveness_level(raw.get("aggressiveness"))
    except ValueError as exc:
        raise RegistryError(f"bot {bid}: {exc}") from exc
    # A saved explicit percent risk and leverage are the bot's real settings.
    # Aggressiveness levels only fill them when no explicit percent pair was
    # saved. Without this, a stale level label (for example balanced) silently
    # dropped a 5x / 2% bot to 1x / 1% on the next start.
    explicit_pct = (str(raw.get("risk_mode") or RISK_MODE_DEFAULT).strip().lower() == "pct"
                    and "risk_value" in raw and "leverage" in raw)
    if agg_level and not explicit_pct:
        lev = config.aggressiveness_settings(agg_level, lev_max)["leverage"]
    if lev > lev_max_int:
        raise RegistryError(f"bot {bid}: leverage {lev:g} is above this bot's leverage_max of {lev_max_int:g}")
    lev_max = lev_max_int
    # Risk per trade: a percent of equity (default 1%) or a dollar amount.
    risk_mode = str(raw.get("risk_mode") or RISK_MODE_DEFAULT).strip().lower()
    if risk_mode not in ("pct", "usd"):
        raise RegistryError(f"bot {bid}: risk_mode must be 'pct' or 'usd'")
    risk_default = RISK_PCT_DEFAULT if risk_mode == "pct" else RISK_USD_DEFAULT
    risk_raw = raw.get("risk_value", risk_default)
    if isinstance(risk_raw, bool):
        raise RegistryError(f"bot {bid}: risk_value must be a number")
    try:
        risk_value = float(risk_raw)
    except (TypeError, ValueError):
        raise RegistryError(f"bot {bid}: risk_value must be a number")
    if risk_value <= 0 or risk_value != risk_value:
        raise RegistryError(f"bot {bid}: risk_value must be greater than 0")
    if risk_mode == "pct" and risk_value > 0.10:
        raise RegistryError(f"bot {bid}: risk_value for risk_mode 'pct' is a fraction of equity (0.01 = 1%); "
                            f"{risk_value:g} is above the 10% maximum")
    dd_raw = raw.get("drawdown_pause_pct")
    drawdown_pause_pct = None
    if dd_raw not in (None, ""):
        if isinstance(dd_raw, bool):
            raise RegistryError(f"bot {bid}: drawdown_pause_pct must be a number between 1 and 95")
        try:
            drawdown_pause_pct = float(dd_raw)
        except (TypeError, ValueError):
            raise RegistryError(f"bot {bid}: drawdown_pause_pct must be a number between 1 and 95")
        if drawdown_pause_pct != drawdown_pause_pct or drawdown_pause_pct <= 0 or drawdown_pause_pct > 95:
            raise RegistryError(f"bot {bid}: drawdown_pause_pct must be a number between 1 and 95")
    if agg_level:
        agg = config.aggressiveness_settings(agg_level, lev_max)
        if not explicit_pct:
            risk_mode = "pct"
            risk_value = float(agg["risk_value"])
        drawdown_pause_pct = float(agg["drawdown_pause_pct"])
    # Day trading variants (day mode only; defaults are the current rules).
    day_entry = str(raw.get("day_entry") or raw.get("entry_mode") or "current").strip().lower()
    day_exit = str(raw.get("day_exit") or raw.get("exit_mode") or "filter_flip").strip().lower()
    if strategy == "daytrade":
        if day_entry not in daytrade.ENTRY_MODES:
            raise RegistryError(f"bot {bid}: day_entry must be one of {', '.join(daytrade.ENTRY_MODES)}")
        if day_exit not in daytrade.EXIT_MODES:
            raise RegistryError(f"bot {bid}: day_exit must be one of {', '.join(daytrade.EXIT_MODES)}")
        if day_exit != "filter_flip":
            raise RegistryError(f"bot {bid}: day_exit {day_exit!r} is a backtest variant only; live bots use filter_flip")
    else:
        day_entry, day_exit = "current", "filter_flip"
    maker_entry = raw.get("maker_entry", False)
    if not isinstance(maker_entry, bool):
        raise RegistryError(f"bot {bid}: maker_entry must be true or false")
    slip_default = "measured" if (market == "crypto" and not raw.get("scorecard_exempt", False)) else "none"
    slippage_mode = str(raw.get("slippage_mode") or slip_default).strip().lower()
    if slippage_mode not in ("none", "measured"):
        raise RegistryError(f"bot {bid}: slippage_mode must be 'none' or 'measured'")
    # Optional run limits. None means no limit / no cap (the old bots keep None).
    duration_days = raw.get("duration_days")
    if duration_days in (None, ""):
        duration_days = None
    else:
        if isinstance(duration_days, bool):
            raise RegistryError(f"bot {bid}: duration_days must be a number of days greater than 0, or null")
        try:
            duration_days = float(duration_days)
        except (TypeError, ValueError):
            raise RegistryError(f"bot {bid}: duration_days must be a number of days greater than 0, or null")
        if duration_days != duration_days or duration_days <= 0:
            raise RegistryError(f"bot {bid}: duration_days must be greater than 0, or null for no limit")
    loss_cap_usd = raw.get("loss_cap_usd")
    if loss_cap_usd in (None, ""):
        loss_cap_usd = None
    else:
        if isinstance(loss_cap_usd, bool):
            raise RegistryError(f"bot {bid}: loss_cap_usd must be a dollar amount greater than 0, or null")
        try:
            loss_cap_usd = float(loss_cap_usd)
        except (TypeError, ValueError):
            raise RegistryError(f"bot {bid}: loss_cap_usd must be a dollar amount greater than 0, or null")
        if loss_cap_usd != loss_cap_usd or loss_cap_usd <= 0:
            raise RegistryError(f"bot {bid}: loss_cap_usd must be greater than 0, or null for no cap")
    restart_token = raw.get("restart_token")
    if restart_token is not None:
        restart_token = str(restart_token).strip()
        if len(restart_token) > 80:
            raise RegistryError(f"bot {bid}: restart_token must be at most 80 characters")
    scorecard_exempt = raw.get("scorecard_exempt", False)
    if not isinstance(scorecard_exempt, bool):
        raise RegistryError(f"bot {bid}: scorecard_exempt must be true or false")
    allow_shorts = raw.get("allow_shorts", False)
    if not isinstance(allow_shorts, bool):
        raise RegistryError(f"bot {bid}: allow_shorts must be true or false")
    challenge = None
    challenge_raw = raw.get("challenge")
    if challenge_raw is not None:
        if not isinstance(challenge_raw, dict):
            raise RegistryError(f"bot {bid}: challenge must be an object")
        try:
            c_start = dt.date.fromisoformat(str(challenge_raw.get("start_date") or ""))
            c_end = dt.date.fromisoformat(str(challenge_raw.get("end_date") or ""))
        except ValueError:
            raise RegistryError(f"bot {bid}: challenge start_date and end_date must be YYYY-MM-DD")
        tz_name = str(challenge_raw.get("timezone") or "").strip()
        if not tz_name:
            raise RegistryError(f"bot {bid}: challenge timezone is required")
        try:
            ZoneInfo(tz_name)
        except Exception:
            raise RegistryError(f"bot {bid}: challenge timezone {tz_name!r} is not valid")
        try:
            c_balance = float(challenge_raw.get("start_balance"))
            c_target = float(challenge_raw.get("target"))
            c_days = int(challenge_raw.get("days", (c_end - c_start).days))
        except (TypeError, ValueError):
            raise RegistryError(f"bot {bid}: challenge start_balance, target and days must be numbers")
        if c_balance <= 0 or c_target <= 0:
            raise RegistryError(f"bot {bid}: challenge start_balance and target must be greater than 0")
        if c_days <= 0 or c_end != c_start + dt.timedelta(days=c_days):
            raise RegistryError(f"bot {bid}: challenge end_date must be start_date plus days")
        challenge = {
            "start_date": c_start.isoformat(), "end_date": c_end.isoformat(),
            "timezone": tz_name, "start_balance": c_balance,
            "target": c_target, "days": c_days,
        }
    wallet = raw.get("wallet", STARTING_BALANCE)
    try:
        wallet = float(wallet)
    except (TypeError, ValueError):
        raise RegistryError(f"bot {bid}: wallet must be a number")
    if wallet <= 0:
        raise RegistryError(f"bot {bid}: wallet must be positive")
    bot = {
        "id": bid, "name": name, "market": market, "symbols": symbols,
        "data_source": source, "timeframe": timeframe,
        "enabled": bool(raw.get("enabled", True)),
        "paused": bool(raw.get("paused", False)), "wallet": wallet,
        "profile": profile["name"], "strategy": strategy, "strategy_id": strategy_id, "leverage": lev,
        "leverage_max": lev_max, "risk_mode": risk_mode, "risk_value": risk_value,
        "day_entry": day_entry, "day_exit": day_exit,
        "maker_entry": bool(maker_entry), "slippage_mode": slippage_mode,
        "duration_days": duration_days, "loss_cap_usd": loss_cap_usd,
        "scorecard_exempt": bool(scorecard_exempt),
        "allow_shorts": bool(allow_shorts),
        "note": str(raw.get("note") or "").strip(),
    }
    if agg_level:
        bot["aggressiveness"] = agg_level
    if drawdown_pause_pct is not None:
        bot["drawdown_pause_pct"] = float(drawdown_pause_pct)
    kill_raw = raw.get("equity_kill_pct")
    if kill_raw is not None:
        try:
            kill_pct = float(kill_raw)
        except (TypeError, ValueError):
            raise RegistryError(f"bot {bid}: equity_kill_pct must be a number between 0 and 1 (0.20 = 20%)")
        if kill_pct != kill_pct or kill_pct <= 0 or kill_pct >= 1:
            raise RegistryError(f"bot {bid}: equity_kill_pct must be a number between 0 and 1 (0.20 = 20%)")
        bot["equity_kill_pct"] = kill_pct
    if challenge is not None:
        bot["challenge"] = challenge
    if restart_token:
        bot["restart_token"] = restart_token
    if raw.get("source_symbol"):
        bot["source_symbol"] = str(raw["source_symbol"])
    auto_tune = raw.get("auto_tune")
    if auto_tune is not None:
        if not isinstance(auto_tune, dict):
            raise RegistryError(f"bot {bid}: auto_tune must be an object")
        clean_tune = {"assigned": {}}
        for key in ("source", "at", "action", "summary", "verdict"):
            if auto_tune.get(key) is not None:
                clean_tune[key] = str(auto_tune.get(key))[:400]
        assigned = auto_tune.get("assigned")
        if isinstance(assigned, dict):
            allowed = set(strategies.setting_names(strategy_id))
            allowed.update(strategies.settings_aliases(strategy_id).values())
            for key, value in assigned.items():
                if str(key) not in allowed:
                    continue
                if isinstance(value, bool):
                    clean_tune["assigned"][str(key)] = value
                elif isinstance(value, (int, float)) and value == value:
                    clean_tune["assigned"][str(key)] = value
                elif isinstance(value, str):
                    clean_tune["assigned"][str(key)] = value[:60]
        bot["auto_tune"] = clean_tune
    # Hand-written rule fields: a bot created by hand in data/bots.json must
    # load exactly the rule keys it carries (top level or in a "settings"
    # object). They are kept apart from auto_tune and applied as overrides.
    rule_keys = ("ma_period", "breakout", "slope_lb", "exit_ma", "entry_type", "stop_mode",
                 "stop_value", "atr_period", "band_candle_minutes", "stop_atr",
                 "exit_mode", "max_band_atr", "pullback", "filter_ma",
                 "filter_slope_lb", "confirm_candles", "entry_mode",
                 "volume_gate", "volume_lookback", "volume_factor",
                 "volume_direction", "take_profit_r", "break_even", "break_even_after_r",
                 "trail_atr", "trailing_atr", "session", "pivot_n", "wick_ratio", "trend_ma", "quiet_last")
    rule_settings = {}
    src_maps = []
    if isinstance(raw.get("settings"), dict):
        src_maps.append(raw["settings"])
    src_maps.append(raw)
    for src in src_maps:
        for key in rule_keys:
            if key not in src:
                continue
            value = src[key]
            if key in ("stop_mode", "exit_mode", "entry_mode", "entry_type", "session"):
                if isinstance(value, str):
                    rule_settings[key] = value.strip().lower()[:30]
            elif key in ("volume_gate", "volume_direction"):
                if isinstance(value, bool):
                    rule_settings[key] = value
                continue
            elif isinstance(value, bool):
                if key == "quiet_last":
                    rule_settings[key] = value
                continue
            elif isinstance(value, (int, float)) and value == value:
                rule_settings[key] = int(value) if float(value).is_integer() else float(value)
            elif isinstance(value, str):
                try:
                    num = float(value)
                except ValueError:
                    continue
                if num == num:
                    rule_settings[key] = int(num) if num.is_integer() else num
    try:
        brain_cfg = brain_module.normalise_brain(raw.get("brain"), {"id": bid, "strategy": strategy})
    except brain_module.BrainConfigError as exc:
        raise RegistryError(f"bot {bid}: {exc}")
    bot["brain"] = brain_cfg
    if rule_settings:
        # entry_mode/exit_mode are aliases kept under their strategy schema names.
        if "entry_mode" in rule_settings:
            day_entry = rule_settings.pop("entry_mode")
            bot["day_entry"] = day_entry
        if "exit_mode" in rule_settings and strategy == "daytrade":
            day_exit = rule_settings.pop("exit_mode")
            bot["day_exit"] = day_exit
        if rule_settings:
            bot["rule_settings"] = rule_settings
    return bot


def load_registry(path=REGISTRY_PATH):
    """Read data/bots.json. Returns {"version": 1, "bots": [...]}."""
    if not os.path.exists(path):
        raise RegistryError(f"registry file not found: {path}")
    with open(path, "r", encoding="utf-8") as fh:
        doc = json.load(fh)
    bots_raw = doc.get("bots") if isinstance(doc, dict) else None
    if not isinstance(bots_raw, list) or not bots_raw:
        raise RegistryError("data/bots.json must have a non-empty 'bots' list")
    bots, seen = [], set()
    for i, raw in enumerate(bots_raw):
        bot = normalise_bot(raw, i)
        if bot["id"] in seen:
            raise RegistryError(f"duplicate bot id {bot['id']!r}")
        seen.add(bot["id"])
        bots.append(bot)
    return {"version": 1, "bots": bots}


def save_registry(doc, path=REGISTRY_PATH):
    """Write data/bots.json back (used when the owner adds or pauses a bot)."""
    clean = {"version": 1, "bots": []}
    for bot in doc["bots"]:
        entry = {"id": bot["id"], "name": bot["name"], "market": bot["market"],
                 "symbol": bot["symbols"][0] if len(bot["symbols"]) == 1 else bot["symbols"],
                 "data_source": bot["data_source"],
                 "timeframe": bot.get("timeframe") or DEFAULT_TIMEFRAME[bot["market"]],
                 "enabled": bool(bot.get("enabled", True)),
                 "wallet": bot["wallet"], "profile": bot["profile"],
                 "strategy": bot.get("strategy", "trend"), "strategy_id": bot.get("strategy_id") or strategies.strategy_for_engine(bot.get("strategy", "trend")), "leverage": bot.get("leverage", LEVERAGE_DEFAULT),
                 "leverage_max": bot.get("leverage_max", LEVERAGE_CAP_DEFAULT),
                 "risk_mode": bot.get("risk_mode", RISK_MODE_DEFAULT),
                 "risk_value": bot.get("risk_value", RISK_PCT_DEFAULT if bot.get("risk_mode", "pct") == "pct" else RISK_USD_DEFAULT),
                 "maker_entry": bool(bot.get("maker_entry", False))}
        if bot.get("slippage_mode") and bot["slippage_mode"] != "none":
            entry["slippage_mode"] = bot["slippage_mode"]
        if bot.get("duration_days") is not None:
            entry["duration_days"] = bot["duration_days"]
        if bot.get("loss_cap_usd") is not None:
            entry["loss_cap_usd"] = bot["loss_cap_usd"]
        if bot.get("paused"):
            entry["paused"] = True
        if bot.get("scorecard_exempt"):
            entry["scorecard_exempt"] = True
        if bot.get("allow_shorts"):
            entry["allow_shorts"] = True
        if bot.get("aggressiveness"):
            entry["aggressiveness"] = bot["aggressiveness"]
        if bot.get("drawdown_pause_pct") is not None:
            entry["drawdown_pause_pct"] = float(bot["drawdown_pause_pct"])
        if bot.get("equity_kill_pct") is not None:
            entry["equity_kill_pct"] = float(bot["equity_kill_pct"])
        if isinstance(bot.get("challenge"), dict):
            entry["challenge"] = bot["challenge"]
        if bot.get("restart_token"):
            entry["restart_token"] = bot["restart_token"]
        if bot.get("strategy") == "daytrade":
            entry["day_entry"] = bot.get("day_entry", "current")
            entry["day_exit"] = bot.get("day_exit", "filter_flip")
        if bot.get("note"):
            entry["note"] = bot["note"]
        if bot.get("source_symbol"):
            entry["source_symbol"] = bot["source_symbol"]
        if isinstance(bot.get("auto_tune"), dict):
            entry["auto_tune"] = bot["auto_tune"]
        if isinstance(bot.get("rule_settings"), dict) and bot["rule_settings"]:
            entry.update(bot["rule_settings"])
        entry["brain"] = brain_module.normalise_brain(bot.get("brain"), bot)
        clean["bots"].append(entry)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(clean, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)
    return clean


def delete_bot(bot_id, root=".", now=None, registry_path=None, bots_dir=None, deleted_dir=None):
    """Delete one bot: remove it from data/bots.json and archive its files.

    The bot's state, trade record, log, news and PAUSED marker move to
    data/deleted/<id>-<timestamp>/ (UTC stamp, for example
    20261230T195500Z). The open trade record is kept in that folder too
    (positions stay in state.json and are also copied to open_positions.json).
    The history is kept so a mistake can be undone by hand. The last bot cannot
    be deleted because data/bots.json must keep at least one bot.
    Returns the archive folder path.
    """
    registry_path = registry_path or os.path.join(root, REGISTRY_PATH)
    bots_dir = bots_dir or os.path.join(root, BOTS_DIR)
    deleted_dir = deleted_dir or os.path.join(root, "data", "deleted")
    doc = load_registry(registry_path)
    bot = None
    keep = []
    for b in doc["bots"]:
        if b["id"] == bot_id:
            bot = b
        else:
            keep.append(b)
    if bot is None:
        raise RegistryError(f"bot {bot_id!r} not found in data/bots.json")
    if not keep:
        raise RegistryError("cannot delete the last bot: data/bots.json must keep at least one bot")
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now if now is not None else time.time()))
    archive = os.path.join(deleted_dir, f"{bot_id}-{stamp}")
    os.makedirs(archive, exist_ok=True)
    src_dir = os.path.join(bots_dir, bot_id)
    archived = []
    if os.path.isdir(src_dir):
        for name in sorted(os.listdir(src_dir)):
            src = os.path.join(src_dir, name)
            dst = os.path.join(archive, name)
            if os.path.isdir(src):
                shutil.move(src, dst)
            else:
                shutil.move(src, dst)
            archived.append(name)
        try:
            os.rmdir(src_dir)
        except OSError:
            pass
    open_positions = []
    state_path = os.path.join(archive, "state.json")
    if os.path.exists(state_path):
        try:
            with open(state_path, "r", encoding="utf-8") as fh:
                state = json.load(fh)
            for pair, pos in (state.get("positions") or {}).items():
                if isinstance(pos, dict):
                    open_positions.append(dict(pos, pair=pair))
        except (OSError, ValueError):
            pass
    with open(os.path.join(archive, "open_positions.json"), "w", encoding="utf-8") as fh:
        json.dump(open_positions, fh, indent=2)
        fh.write("\n")
    with open(os.path.join(archive, "deleted.json"), "w", encoding="utf-8") as fh:
        json.dump({"bot_id": bot_id, "name": bot.get("name"), "deleted_at": stamp,
                   "archived_files": archived, "open_positions": len(open_positions)}, fh, indent=2)
        fh.write("\n")
    save_registry({"version": 1, "bots": keep}, registry_path)
    return archive
