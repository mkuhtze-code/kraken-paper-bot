"""Bot registry: data/bots.json lists every bot the platform runs.

Each bot entry has:
  id            short name used in paths and URLs (letters, digits, dash)
  name          display name
  market        "crypto", "stock" or "forex"
  symbol        one symbol as a string, or a list (bot 1 has BTC/USD and ETH/USD)
  data_source   "kraken" (crypto) or "yahoo" (stock and forex daily candles)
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
  day_entry     day trading only, optional: "current" (default), "confirm2"
                (two closes beyond the signal close) or "fresh4h" (first 6
                hours after a fresh 4h breakout).
  day_exit      day trading only, optional: "filter_flip" (default),
                "target_1.5", "target_2", "target_3", "trail_4h", "time_8",
                "time_16" or "time_32".
  maker_entry   optional true/false, default false (taker). true = entry as a
                limit order at the signal price (maker fee 0.16%), filled only
                if a later candle trades through it, otherwise cancelled.
  note          optional short label shown on the bot page (plain words).
  paused        optional true/false (same effect as the per-bot PAUSED file)

The registry never holds keys or secrets. PAPER ONLY.
"""

import json
import os
import re

import daytrade
from config import (ALLOWED_TIMEFRAMES, DEFAULT_TIMEFRAME, LEVERAGE_CAP_DEFAULT, LEVERAGE_DEFAULT,
                    LEVERAGE_MAX, REGISTRY_PATH, RISK_MODE_DEFAULT, RISK_PCT_DEFAULT, RISK_USD_DEFAULT,
                    STARTING_BALANCE, TIMEFRAME_ORDER, TIMEFRAMES)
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


def normalise_bot(raw, index=0):
    """Validate one bot entry and fill in defaults. Returns a clean dict."""
    if not isinstance(raw, dict):
        raise RegistryError(f"bot #{index + 1} is not an object")
    bid = str(raw.get("id", "")).strip()
    if not ID_RE.match(bid):
        raise RegistryError(f"bot id {bid!r} is not valid (use lower-case letters, digits, dash; 2-32 chars)")
    market = str(raw.get("market", "")).strip().lower()
    if market not in MARKETS:
        raise RegistryError(f"bot {bid}: market must be one of {', '.join(MARKETS)}")
    name = str(raw.get("name") or bid).strip()
    symbols = _symbols(raw.get("symbol"))
    strategy = str(raw.get("strategy") or "trend").strip().lower()
    if strategy not in ("trend", "daytrade", "orb"):
        raise RegistryError(f"bot {bid}: strategy must be 'trend', 'daytrade' or 'orb'")
    source = str(raw.get("data_source", "")).strip().lower()
    if source not in ("kraken", "yahoo", "histdata"):
        raise RegistryError(f"bot {bid}: data_source must be 'kraken', 'yahoo' or 'histdata'")
    if market == "crypto" and source != "kraken":
        raise RegistryError(f"bot {bid}: crypto bots use data_source 'kraken'")
    if market in ("stock", "forex") and source not in ("yahoo",):
        if not (market == "forex" and source == "histdata" and strategy == "orb"):
            raise RegistryError(f"bot {bid}: {market} bots use data_source 'yahoo' (free daily candles)")
    default_tf = "15m" if strategy == "orb" else DEFAULT_TIMEFRAME[market]
    timeframe = str(raw.get("timeframe") or default_tf).strip().lower()
    if timeframe not in TIMEFRAMES:
        raise RegistryError(f"bot {bid}: timeframe must be one of {', '.join(TIMEFRAME_ORDER)}")
    if strategy == "orb":
        if market != "forex":
            raise RegistryError(f"bot {bid}: ORB is for forex bots only")
        if timeframe != "15m":
            raise RegistryError(f"bot {bid}: forex ORB uses 15m candles (timeframe 15m)")
    elif timeframe not in ALLOWED_TIMEFRAMES[market]:
        raise RegistryError(f"bot {bid}: {market} bots can only use timeframe 1d (free daily candles)")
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
    if source == "histdata" and strategy != "orb":
        raise RegistryError(f"bot {bid}: data_source 'histdata' is only for forex ORB")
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
    if lev > lev_max:
        raise RegistryError(f"bot {bid}: leverage {lev:g} is above this bot's leverage_max of {lev_max:g}")
    lev_max = int(lev_max) if float(lev_max).is_integer() else lev_max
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
    # Day trading variants (day mode only; defaults are the current rules).
    day_entry = str(raw.get("day_entry") or "current").strip().lower()
    day_exit = str(raw.get("day_exit") or "filter_flip").strip().lower()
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
        "profile": profile["name"], "strategy": strategy, "leverage": lev,
        "leverage_max": lev_max, "risk_mode": risk_mode, "risk_value": risk_value,
        "day_entry": day_entry, "day_exit": day_exit,
        "maker_entry": bool(maker_entry),
        "note": str(raw.get("note") or "").strip(),
    }
    if raw.get("source_symbol"):
        bot["source_symbol"] = str(raw["source_symbol"])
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
                 "strategy": bot.get("strategy", "trend"), "leverage": bot.get("leverage", LEVERAGE_DEFAULT),
                 "leverage_max": bot.get("leverage_max", LEVERAGE_CAP_DEFAULT),
                 "risk_mode": bot.get("risk_mode", RISK_MODE_DEFAULT),
                 "risk_value": bot.get("risk_value", RISK_PCT_DEFAULT if bot.get("risk_mode", "pct") == "pct" else RISK_USD_DEFAULT),
                 "maker_entry": bool(bot.get("maker_entry", False))}
        if bot.get("strategy") == "daytrade":
            entry["day_entry"] = bot.get("day_entry", "current")
            entry["day_exit"] = bot.get("day_exit", "filter_flip")
        if bot.get("note"):
            entry["note"] = bot["note"]
        if bot.get("source_symbol"):
            entry["source_symbol"] = bot["source_symbol"]
        clean["bots"].append(entry)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(clean, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)
    return clean
