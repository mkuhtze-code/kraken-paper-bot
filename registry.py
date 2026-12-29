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
  paused        optional true/false (same effect as the per-bot PAUSED file)

The registry never holds keys or secrets. PAPER ONLY.
"""

import json
import os
import re

from config import (ALLOWED_TIMEFRAMES, DEFAULT_TIMEFRAME, REGISTRY_PATH, STARTING_BALANCE,
                    TIMEFRAME_ORDER, TIMEFRAMES)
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
    source = str(raw.get("data_source", "")).strip().lower()
    if source not in ("kraken", "yahoo"):
        raise RegistryError(f"bot {bid}: data_source must be 'kraken' or 'yahoo'")
    if market == "crypto" and source != "kraken":
        raise RegistryError(f"bot {bid}: crypto bots use data_source 'kraken'")
    if market in ("stock", "forex") and source != "yahoo":
        raise RegistryError(f"bot {bid}: {market} bots use data_source 'yahoo' (free daily candles)")
    timeframe = str(raw.get("timeframe") or DEFAULT_TIMEFRAME[market]).strip().lower()
    if timeframe not in TIMEFRAMES:
        raise RegistryError(f"bot {bid}: timeframe must be one of {', '.join(TIMEFRAME_ORDER)}")
    if timeframe not in ALLOWED_TIMEFRAMES[market]:
        raise RegistryError(f"bot {bid}: {market} bots can only use timeframe 1d (free daily candles)")
    profile_name = raw.get("profile") or None
    try:
        profile = get_profile(profile_name, market, timeframe)
    except ProfileError as exc:
        raise RegistryError(f"bot {bid}: {exc}") from exc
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
        "profile": profile["name"],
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
                 "wallet": bot["wallet"], "profile": bot["profile"]}
        if bot.get("source_symbol"):
            entry["source_symbol"] = bot["source_symbol"]
        clean["bots"].append(entry)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(clean, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)
    return clean
