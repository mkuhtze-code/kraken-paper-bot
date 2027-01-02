"""Saved bot profiles and creating a bot from a profile + pool slice.

A saved profile is an independent copy of one bot's settings (market,
timeframe, rule, risk, leverage, stops). Editing or deleting a profile never
changes bots already made from it: creating a bot copies the settings into the
bot registry entry. PAPER ONLY.
"""

import copy
import datetime as dt
import json
import os
import re

import pool as pool_module
import profiles as profiles_module
import registry

SAVED_PROFILES_PATH = os.path.join("data", "saved_profiles.json")

# Bot fields that make up a reusable profile. Wallet, run limit, loss cap,
# challenge block, name, id and history stay on the individual bot.
SETTING_KEYS = (
    "market", "symbol", "timeframe", "strategy", "strategy_id", "profile",
    "data_source", "source_symbol", "leverage", "leverage_max",
    "risk_mode", "risk_value", "maker_entry", "slippage_mode",
    "allow_shorts", "aggressiveness", "drawdown_pause_pct",
    "day_entry", "day_exit", "note",
    "ma_period", "breakout", "slope_lb", "exit_ma", "entry_type", "stop_mode",
    "stop_value", "atr_period", "band_candle_minutes", "band_candles",
    "stop_atr", "exit_mode", "max_band_atr", "pullback", "filter_ma",
    "filter_slope_lb", "confirm_candles", "volume_gate", "volume_lookback",
    "volume_factor", "volume_direction", "take_profit_r", "break_even",
    "trail_atr", "trailing_atr",
)


class ProfileError(ValueError):
    pass


def _now_iso(now=None):
    if now is None:
        now = dt.datetime.now(dt.timezone.utc)
    if isinstance(now, str):
        return now
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slug(name, taken=()):
    base = re.sub(r"[^a-z0-9]+", "-", str(name or "profile").lower()).strip("-") or "profile"
    if len(base) < 2:
        base = "profile-" + base
    base = base[:40]
    cand, n = base, 2
    while cand in taken:
        cand = base[:36] + "-" + str(n)
        n += 1
    return cand


def profiles_path(root="."):
    text = str(root)
    if text.endswith(".json"):
        return text
    return os.path.join(root, SAVED_PROFILES_PATH)


def load_saved(root="."):
    """Load the saved-profiles document; missing or bad file -> empty list."""
    path = profiles_path(root) if os.path.isdir(root) else root
    try:
        with open(path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        if not isinstance(doc, dict):
            doc = {}
    except (OSError, ValueError):
        doc = {}
    out = {"version": int(doc.get("version") or 1), "profiles": []}
    if isinstance(doc.get("profiles"), list):
        for item in doc["profiles"]:
            if isinstance(item, dict) and item.get("id") and isinstance(item.get("settings"), dict):
                out["profiles"].append(item)
    return out


def save_saved(doc, root="."):
    path = profiles_path(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    os.replace(tmp, path)
    return path


def settings_from_bot(bot):
    """Independent settings copy for one bot (no wallet, id, name or history)."""
    if not isinstance(bot, dict):
        raise ProfileError("bot must be an object")
    settings = {}
    # Start from the built-in profile defaults so the saved copy carries the
    # full rule (stops, averages, exit), then apply rule_settings/auto-tune and
    # finally the bot's own top-level fields.
    try:
        overrides = {}
        if isinstance(bot.get("rule_settings"), dict):
            overrides.update(bot["rule_settings"])
        auto = bot.get("auto_tune") if isinstance(bot.get("auto_tune"), dict) else None
        if auto and isinstance(auto.get("assigned"), dict):
            overrides.update(auto["assigned"])
        base = profiles_module.get_profile(bot.get("profile") or bot.get("market"),
                                           bot.get("market"), bot.get("timeframe"),
                                           overrides=overrides or None)
        for key in SETTING_KEYS:
            if key in base and base[key] is not None:
                settings[key] = copy.deepcopy(base[key])
    except Exception:
        pass
    sources = []
    if isinstance(bot.get("settings"), dict):
        sources.append(bot["settings"])
    sources.append(bot)
    for src in sources:
        for key in SETTING_KEYS:
            if key in src and src[key] is not None:
                settings[key] = copy.deepcopy(src[key])
    if isinstance(bot.get("rule_settings"), dict):
        for key, value in bot["rule_settings"].items():
            if key in SETTING_KEYS and value is not None:
                settings[key] = copy.deepcopy(value)
    # Sensible defaults from the built-in profile when a bot uses a built-in.
    market = settings.get("market") or "crypto"
    timeframe = settings.get("timeframe")
    if timeframe and "timeframe" not in settings:
        settings["timeframe"] = timeframe
    settings.setdefault("market", market)
    settings.setdefault("strategy", bot.get("strategy") or "trend")
    settings.setdefault("leverage", bot.get("leverage") or 1)
    settings.setdefault("leverage_max", bot.get("leverage_max") or settings["leverage"])
    settings.setdefault("risk_mode", bot.get("risk_mode") or "pct")
    settings.setdefault("risk_value", bot.get("risk_value") if bot.get("risk_value") is not None else 0.01)
    settings.setdefault("maker_entry", bool(bot.get("maker_entry")))
    settings.setdefault("slippage_mode", bot.get("slippage_mode") or "measured")
    settings.setdefault("allow_shorts", bool(bot.get("allow_shorts")))
    return settings


def summary(profile):
    """Small list/dashboard summary for one saved profile."""
    s = profile.get("settings") or {}
    def rule_bits():
        bits = []
        if s.get("ma_period") is not None:
            bits.append(str(s.get("ma_period")) + "-bar avg")
        if s.get("exit_ma") is not None:
            bits.append("exit " + str(s.get("exit_ma")) + "-bar avg")
        if s.get("stop_mode") and s.get("stop_value") is not None:
            bits.append(str(s.get("stop_mode")) + " stop " + str(s.get("stop_value")))
        if s.get("take_profit_r"):
            bits.append("TP " + str(s.get("take_profit_r")) + "R")
        if s.get("break_even"):
            bits.append("break-even after fees")
        if s.get("trail_atr") or s.get("trailing_atr"):
            bits.append("trail " + str(s.get("trail_atr") or s.get("trailing_atr")) + " ATR")
        if s.get("breakout") is not None:
            bits.append(str(s.get("breakout")) + "-bar breakout")
        return ", ".join(bits)
    return {
        "id": profile.get("id"), "name": profile.get("name"),
        "source_bot": profile.get("source_bot"),
        "created_at": profile.get("created_at"), "updated_at": profile.get("updated_at"),
        "market": s.get("market"), "symbol": s.get("symbol"),
        "timeframe": s.get("timeframe"), "strategy": s.get("strategy"),
        "risk_mode": s.get("risk_mode"), "risk_value": s.get("risk_value"),
        "leverage": s.get("leverage"), "leverage_max": s.get("leverage_max"),
        "rule": rule_bits(), "settings": copy.deepcopy(s),
    }


def list_profiles(root="."):
    doc = load_saved(root)
    return [summary(p) for p in doc["profiles"]]


def get_profile(profile_id, root="."):
    doc = load_saved(root)
    for item in doc["profiles"]:
        if item.get("id") == profile_id:
            return item
    return None


def save_bot_as_profile(bot, name, root=".", now=None, profile_id=None):
    """Save a copy of one bot's settings as a named profile."""
    name = str(name or "").strip()
    if not name:
        raise ProfileError("Give the saved profile a name.")
    doc = load_saved(root)
    taken = {p["id"] for p in doc["profiles"]}
    pid = profile_id or _slug(name, taken)
    if pid in taken:
        raise ProfileError("A saved profile with id " + pid + " already exists.")
    entry = {
        "id": pid, "name": name[:80], "source_bot": bot.get("id"),
        "created_at": _now_iso(now), "updated_at": _now_iso(now),
        "settings": settings_from_bot(bot),
    }
    doc["profiles"].append(entry)
    save_saved(doc, root)
    return summary(entry)


def update_profile(profile_id, name=None, settings=None, root=".", now=None):
    """Edit a saved profile only. Existing bots keep their own copied settings."""
    doc = load_saved(root)
    for item in doc["profiles"]:
        if item.get("id") != profile_id:
            continue
        if name is not None:
            nm = str(name).strip()
            if not nm:
                raise ProfileError("Give the saved profile a name.")
            item["name"] = nm[:80]
        if settings is not None:
            if not isinstance(settings, dict):
                raise ProfileError("settings must be an object")
            merged = copy.deepcopy(item.get("settings") or {})
            for k, v in settings.items():
                if k in SETTING_KEYS and v is not None:
                    merged[k] = copy.deepcopy(v)
            item["settings"] = merged
        item["updated_at"] = _now_iso(now)
        save_saved(doc, root)
        return summary(item)
    raise ProfileError("Saved profile not found: " + str(profile_id))


def delete_profile(profile_id, root="."):
    doc = load_saved(root)
    keep = [p for p in doc["profiles"] if p.get("id") != profile_id]
    if len(keep) == len(doc["profiles"]):
        raise ProfileError("Saved profile not found: " + str(profile_id))
    doc["profiles"] = keep
    save_saved(doc, root)
    return True


def create_bot_from_profile(profile_ref, name, slice_amount, symbol=None, root=".",
                            now=None, bot_id=None):
    """Create a new bot from a saved profile plus a slice of the $50,000 pool.

    Returns (bot_entry, saved_profile_summary, pool_summary). The new bot gets
    its own copy of the profile settings, so later profile edits do not touch
    it. Existing bots' P/L is not changed.
    """
    doc = load_saved(root)
    prof = None
    if isinstance(profile_ref, dict) and isinstance(profile_ref.get("settings"), dict):
        prof = profile_ref
    else:
        for item in doc["profiles"]:
            if item.get("id") == profile_ref:
                prof = item
                break
    if prof is None:
        raise ProfileError("Saved profile not found: " + str(profile_ref))
    name = str(name or "").strip()
    if not name:
        raise ProfileError("Give the new bot a name.")
    try:
        slice_amt = float(slice_amount)
    except (TypeError, ValueError):
        raise ProfileError("Pool slice must be a dollar amount.")
    if not (slice_amt > 0):
        raise ProfileError("Pool slice must be greater than $0.")
    reg_path = os.path.join(root, "data", "bots.json")
    reg = registry.load_registry(reg_path)
    taken = {b["id"] for b in reg.get("bots", [])}
    bid = bot_id or _slug(name, taken)
    if bid in taken:
        raise ProfileError("A bot with id " + bid + " already exists.")
    pool_path = os.path.join(root, "data", "pool.json")
    pool_doc = pool_module.load_pool(pool_path)
    psum = pool_module.summary(pool_doc, reg.get("bots", []))
    if slice_amt > float(psum["free_cash"]) + 1e-9:
        raise ProfileError("Slice $%.2f is more than the $%.2f pool free cash." % (slice_amt, psum["free_cash"]))
    settings = copy.deepcopy(prof.get("settings") or {})
    bot = {
        "id": bid, "name": name[:60],
        "market": settings.get("market") or "crypto",
        "symbol": symbol or settings.get("symbol") or "BTC/USD",
        "data_source": settings.get("data_source") or ("kraken" if (settings.get("market") or "crypto") == "crypto" else "yahoo"),
        "timeframe": settings.get("timeframe") or "4h",
        "strategy": settings.get("strategy") or "trend",
        "strategy_id": settings.get("strategy_id") or "trend-breakout",
        "profile": settings.get("profile") or settings.get("market") or "crypto",
        "wallet": round(slice_amt, 2),
        "leverage": settings.get("leverage") or 1,
        "leverage_max": settings.get("leverage_max") or settings.get("leverage") or 1,
        "risk_mode": settings.get("risk_mode") or "pct",
        "risk_value": settings.get("risk_value") if settings.get("risk_value") is not None else 0.01,
        "maker_entry": bool(settings.get("maker_entry")),
        "slippage_mode": settings.get("slippage_mode") or "measured",
        "allow_shorts": bool(settings.get("allow_shorts")),
        "enabled": True,
        "saved_profile_id": prof.get("id"),
    }
    for key in SETTING_KEYS:
        if key in ("market", "symbol", "data_source", "timeframe", "strategy", "strategy_id",
                   "profile", "leverage", "leverage_max", "risk_mode", "risk_value",
                   "maker_entry", "slippage_mode", "allow_shorts"):
            continue
        if key in settings and settings[key] is not None:
            bot[key] = copy.deepcopy(settings[key])
    # Normalise through the registry so the new entry has the same shape as
    # bots created from the dashboard.
    norm = registry.normalise_bot(bot, len(reg.get("bots", [])))
    # normalise_bot does not know saved_profile_id; keep our pool metadata.
    norm["saved_profile_id"] = prof.get("id")
    reg["bots"].append(norm)
    registry.save_registry(reg, reg_path)
    pool_doc = pool_module.set_allocation(pool_doc, bid, round(slice_amt, 2))
    pool_doc["updated_at"] = _now_iso(now)
    pool_module.save_pool(pool_doc, pool_path)
    psum2 = pool_module.summary(pool_doc, reg["bots"])
    return norm, summary(prof), psum2
