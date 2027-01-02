"""Pool-level portfolio risk for the paper bots.

One shared source for the pool limits, the entry guard, the Exposure numbers
and the pool kill switch. The challenge bot is deliberately separate and is
not counted in the pool.

Pool equity = free cash + each pool member's slice equity (slice + its own
profit/loss). At the start this equals the fixed $50,000 pool total.
"""

import copy
import datetime as dt
import json
import os

import pool as pool_module

PORTFOLIO_PATH = "data/portfolio.json"

DEFAULT_LIMITS = {
    "max_pool_risk_pct": 3.0,
    "max_crypto_positions": 3,
    "max_gross_pct": 40.0,
    "kill_switch_drawdown_pct": 12.0,
}
DEFAULT_CRYPTO_GROUP = ["BTC", "ETH", "XRP", "SOL", "BNB", "DOGE", "ADA"]
DEFAULT_GROUPS = {"crypto_major": list(DEFAULT_CRYPTO_GROUP)}
MAX_BLOCKED_ENTRIES = 50


class PortfolioError(ValueError):
    """A pool risk setting is invalid."""


def _utcnow():
    return dt.datetime.now(dt.timezone.utc)


def _iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def default_state():
    return {
        "version": 1,
        "limits": dict(DEFAULT_LIMITS),
        "correlated_groups": copy.deepcopy(DEFAULT_GROUPS),
        "high_water_equity": None,
        "kill_switch": {
            "active": False,
            "triggered_at": None,
            "reason": "",
            "trigger_equity": None,
            "trigger_high_water": None,
            "trigger_drawdown_pct": None,
            "alert_sent": False,
            "reset_at": None,
            "reset_by": "",
        },
        "blocked_entries": [],
        "last_checked_at": None,
        "updated_at": None,
    }


def _number(raw, name, minimum=None, maximum=None, integer=False):
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise PortfolioError("%s must be a number." % name)
    if value != value or value in (float("inf"), float("-inf")):
        raise PortfolioError("%s must be a finite number." % name)
    if integer and abs(value - round(value)) > 1e-9:
        raise PortfolioError("%s must be a whole number." % name)
    if integer:
        value = int(round(value))
    if minimum is not None and value < minimum:
        raise PortfolioError("%s must be at least %s." % (name, minimum))
    if maximum is not None and value > maximum:
        raise PortfolioError("%s must be at most %s." % (name, maximum))
    return value


def normalise_limits(raw):
    """Return validated limits. Missing keys keep the defaults."""
    raw = raw if isinstance(raw, dict) else {}
    base = dict(DEFAULT_LIMITS)
    aliases = {
        "max_pool_risk_pct": ("max_pool_risk_pct", "max_pool_risk"),
        "max_crypto_positions": ("max_crypto_positions", "max_open_crypto_positions"),
        "max_gross_pct": ("max_gross_pct", "max_gross"),
        "kill_switch_drawdown_pct": ("kill_switch_drawdown_pct", "pool_kill_switch_pct", "kill_drop_pct"),
    }
    for key, names in aliases.items():
        for name in names:
            if name in raw and raw[name] is not None:
                base[key] = raw[name]
                break
    out = {
        "max_pool_risk_pct": _number(base["max_pool_risk_pct"], "max pool risk", 0.0, 100.0),
        "max_crypto_positions": _number(base["max_crypto_positions"], "max open crypto positions", 0, 1000, integer=True),
        "max_gross_pct": _number(base["max_gross_pct"], "max gross", 0.0, 1000.0),
        "kill_switch_drawdown_pct": _number(base["kill_switch_drawdown_pct"], "pool kill switch drop", 0.01, 100.0),
    }
    return out


def normalise_state(doc):
    base = default_state()
    if not isinstance(doc, dict):
        return base
    base["version"] = int(doc.get("version") or 1)
    base["limits"] = normalise_limits(doc.get("limits") if isinstance(doc.get("limits"), dict) else doc)
    groups = doc.get("correlated_groups")
    if groups is None and doc.get("correlated_group") is not None:
        groups = doc.get("correlated_group")
    if isinstance(groups, dict):
        clean = {}
        for name, members in groups.items():
            if isinstance(members, (list, tuple)):
                vals = [str(m).upper().strip() for m in members if str(m).strip()]
                if vals:
                    clean[str(name)] = vals
        if clean:
            base["correlated_groups"] = clean
    elif isinstance(groups, (list, tuple)):
        vals = [str(m).upper().strip() for m in groups if str(m).strip()]
        if vals:
            base["correlated_groups"] = {"crypto_major": vals}
    hw = doc.get("high_water_equity")
    if hw is not None:
        try:
            base["high_water_equity"] = float(hw)
        except (TypeError, ValueError):
            pass
    ks = doc.get("kill_switch")
    if isinstance(ks, dict):
        out_ks = base["kill_switch"]
        out_ks["active"] = bool(ks.get("active"))
        for key in ("triggered_at", "reason", "reset_at", "reset_by"):
            if ks.get(key) is not None:
                out_ks[key] = str(ks.get(key))
        for key in ("trigger_equity", "trigger_high_water", "trigger_drawdown_pct"):
            if ks.get(key) is not None:
                try:
                    out_ks[key] = float(ks[key])
                except (TypeError, ValueError):
                    pass
        out_ks["alert_sent"] = bool(ks.get("alert_sent"))
    blocked = doc.get("blocked_entries")
    if isinstance(blocked, list):
        base["blocked_entries"] = [dict(x) for x in blocked if isinstance(x, dict)][-MAX_BLOCKED_ENTRIES:]
    for key in ("last_checked_at", "updated_at"):
        if doc.get(key) is not None:
            base[key] = str(doc[key])
    return base


def load_state(path):
    """Read the portfolio state. Missing or bad file gives the defaults."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        return normalise_state(doc)
    except OSError:
        return default_state()
    except (ValueError, TypeError, PortfolioError):
        return default_state()


def save_state(doc, path, now=None):
    doc = normalise_state(doc)
    doc["updated_at"] = _iso(now or _utcnow())
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)
    return doc


def update_limits(doc, **changes):
    """Update one or more limits on a state dict and return the clean state."""
    state = normalise_state(doc)
    limits = dict(state["limits"])
    alias = {
        "max_pool_risk": "max_pool_risk_pct",
        "max_open_crypto_positions": "max_crypto_positions",
        "max_gross": "max_gross_pct",
        "pool_kill_switch_pct": "kill_switch_drawdown_pct",
        "kill_drop_pct": "kill_switch_drawdown_pct",
    }
    for key, value in changes.items():
        if value is None:
            continue
        target = alias.get(key, key)
        if target not in limits:
            raise PortfolioError("unknown limit: %s" % key)
        limits[target] = value
    state["limits"] = normalise_limits(limits)
    return state


def crypto_group_symbols(state_doc):
    """The correlated crypto group as a set of base symbols."""
    state = normalise_state(state_doc)
    groups = state.get("correlated_groups") or {}
    symbols = set()
    for members in groups.values():
        symbols.update(str(m).upper() for m in members)
    return symbols or set(DEFAULT_CRYPTO_GROUP)


def base_symbol(pair):
    text = str(pair or "").upper().strip()
    for sep in ("/", "-", "_", ":"):
        if sep in text:
            text = text.split(sep)[0]
            break
    if text.endswith("USD") and len(text) > 3:
        text = text[:-3]
    return text


def in_crypto_group(pair, state_doc=None):
    return base_symbol(pair) in crypto_group_symbols(state_doc)


def position_risk_usd(pos, price=None):
    """Open risk in pool dollars: qty x distance from the current price to the stop."""
    try:
        qty = float(pos.get("qty") or 0.0)
    except (TypeError, ValueError):
        qty = 0.0
    stop = pos.get("stop_price")
    side = str(pos.get("side") or "long").lower()
    try:
        px = float(price if price is not None else (pos.get("last_price") or pos.get("entry_price") or 0.0))
    except (TypeError, ValueError):
        px = 0.0
    if stop is None:
        try:
            return max(0.0, float(pos.get("risk_amount") or 0.0))
        except (TypeError, ValueError):
            return 0.0
    try:
        stop = float(stop)
    except (TypeError, ValueError):
        return 0.0
    dist = (stop - px) if side == "short" else (px - stop)
    if dist < 0:
        dist = 0.0
    return qty * dist


def _state_prices(state):
    prices = {}
    for sym, info in (state.get("market") or {}).items():
        if isinstance(info, dict) and info.get("price"):
            try:
                prices[sym] = float(info["price"])
            except (TypeError, ValueError):
                pass
    return prices


def _merge_prices(state, prices=None):
    out = {}
    for sym, info in (state.get("market") or {}).items():
        if isinstance(info, dict) and info.get("price"):
            try:
                out[sym] = float(info["price"])
            except (TypeError, ValueError):
                pass
    for sym, value in (prices or {}).items():
        try:
            if value is not None and float(value) > 0:
                out[sym] = float(value)
        except (TypeError, ValueError):
            pass
    return out


def build_snapshot(pool_doc, bots, states, prices_by_bot=None, state_doc=None, now=None):
    """Single source for exposure numbers: pool equity, used risk, gross and count.

    pool_doc: data/pool.json dict (or None -> no pool).
    bots: registry bot dicts (or list of snapshots with id/name/symbols).
    states: mapping bot id -> state dict.
    prices_by_bot: optional mapping bot id -> {pair: price}.
    state_doc: portfolio state dict for limits, groups and blocked entries.
    """
    state_doc = normalise_state(state_doc)
    limits = dict(state_doc["limits"])
    pool_doc = pool_doc or {"total": pool_module.POOL_TOTAL, "allocations": {}}
    summ = pool_module.summary(pool_doc) or {"total": pool_module.POOL_TOTAL, "free_cash": pool_module.POOL_TOTAL,
                                             "allocations": {}}
    total = float(summ.get("total") or pool_module.POOL_TOTAL)
    alloc = {str(k): float(v) for k, v in (summ.get("allocations") or {}).items()}
    free_cash = float(summ.get("free_cash") or 0.0)
    prices_by_bot = prices_by_bot or {}
    groups = crypto_group_symbols(state_doc)
    bots = list(bots or [])

    member_ids = set()
    pool_equity = free_cash
    rows = []
    for bot in bots:
        if not pool_module.is_pool_member(bot):
            continue
        bid = bot["id"]
        member_ids.add(bid)
        st = states.get(bid)
        if not isinstance(st, dict):
            continue
        px = _merge_prices(st, prices_by_bot.get(bid))
        slice_amt = float(alloc.get(bid, 0.0))
        equity, cash = pool_module.bot_capital(slice_amt, st, px)
        pool_equity += equity
        for container_name in ("positions", "manual_positions"):
            container = st.get(container_name) or {}
            if not isinstance(container, dict):
                continue
            for pair, pos in container.items():
                if not isinstance(pos, dict):
                    continue
                last = px.get(pair)
                if last is None:
                    last = pos.get("last_price") or pos.get("entry_price") or 0.0
                try:
                    qty = float(pos.get("qty") or 0.0)
                except (TypeError, ValueError):
                    qty = 0.0
                notional = pos.get("notional")
                if notional is None:
                    try:
                        notional = qty * float(pos.get("entry_price") or 0.0)
                    except (TypeError, ValueError):
                        notional = 0.0
                try:
                    notional = float(notional or 0.0)
                except (TypeError, ValueError):
                    notional = 0.0
                risk = position_risk_usd(pos, last)
                rows.append({
                    "bot_id": bid,
                    "bot_name": bot.get("name") or bid,
                    "pair": pair,
                    "side": pos.get("side") or "long",
                    "qty": qty,
                    "entry_price": pos.get("entry_price"),
                    "last_price": last,
                    "stop_price": pos.get("stop_price"),
                    "notional": round(notional, 2),
                    "risk_usd": round(risk, 2),
                    "risk_pct_pool": round((risk / pool_equity * 100.0) if pool_equity > 0 else 0.0, 4),
                    "in_crypto_group": base_symbol(pair) in groups,
                    "manual": container_name == "manual_positions",
                })
    # Allocated money for a bot no longer in the registry still belongs to the pool.
    orphan = sum(amount for bid, amount in alloc.items() if bid not in member_ids)
    pool_equity += orphan

    open_risk = sum(float(r["risk_usd"]) for r in rows)
    gross = sum(float(r["notional"]) for r in rows)
    crypto_count = sum(1 for r in rows if r["in_crypto_group"])
    risk_limit_usd = pool_equity * limits["max_pool_risk_pct"] / 100.0
    gross_limit_usd = pool_equity * limits["max_gross_pct"] / 100.0
    hw = state_doc.get("high_water_equity")
    if hw is None:
        hw = max(total, pool_equity)
    hw = max(float(hw), pool_equity)
    drawdown_pct = ((hw - pool_equity) / hw * 100.0) if hw > 0 else 0.0
    ks = dict(state_doc["kill_switch"])
    blocked = list(state_doc.get("blocked_entries") or [])[-20:]
    now_iso = _iso(now or _utcnow())
    return {
        "pool_equity": round(pool_equity, 2),
        "pool_total": round(total, 2),
        "free_cash": round(free_cash, 2),
        "pool_member_equity": round(pool_equity - free_cash - orphan, 2),
        "open_risk_usd": round(open_risk, 2),
        "open_risk_pct": round((open_risk / pool_equity * 100.0) if pool_equity > 0 else 0.0, 4),
        "gross_notional_usd": round(gross, 2),
        "gross_notional_pct": round((gross / pool_equity * 100.0) if pool_equity > 0 else 0.0, 4),
        "crypto_group_count": crypto_count,
        "limits": {
            "max_pool_risk_pct": limits["max_pool_risk_pct"],
            "max_crypto_positions": limits["max_crypto_positions"],
            "max_gross_pct": limits["max_gross_pct"],
            "kill_switch_drawdown_pct": limits["kill_switch_drawdown_pct"],
            "max_pool_risk_usd": round(risk_limit_usd, 2),
            "max_gross_usd": round(gross_limit_usd, 2),
        },
        "usage": {
            "risk": {"used_usd": round(open_risk, 2), "allowed_usd": round(risk_limit_usd, 2),
                     "used_pct": round((open_risk / pool_equity * 100.0) if pool_equity > 0 else 0.0, 4),
                     "allowed_pct": limits["max_pool_risk_pct"]},
            "crypto": {"used": crypto_count, "allowed": limits["max_crypto_positions"]},
            "gross": {"used_usd": round(gross, 2), "allowed_usd": round(gross_limit_usd, 2),
                      "used_pct": round((gross / pool_equity * 100.0) if pool_equity > 0 else 0.0, 4),
                      "allowed_pct": limits["max_gross_pct"]},
        },
        "positions": rows,
        "correlated_group": sorted(groups),
        "high_water_equity": round(hw, 2),
        "drawdown_pct": round(drawdown_pct, 4),
        "kill_switch": ks,
        "blocked_entries": blocked,
        "last_checked_at": state_doc.get("last_checked_at") or now_iso,
        "generated_at": now_iso,
    }


def check_entry(snapshot, bot, symbol, side, price, stop, qty, notional, state_doc=None):
    """Check one proposed entry. Never touches exits or stops.

    Returns {"ok": bool, "reason": str, "checks": {...}, ...}.
    """
    snap = snapshot or {}
    state_doc = normalise_state(state_doc)
    limits = snap.get("limits") or {}
    pool_equity = float(snap.get("pool_equity") or 0.0)
    open_risk = float(snap.get("open_risk_usd") or 0.0)
    gross = float(snap.get("gross_notional_usd") or 0.0)
    crypto_count = int(snap.get("crypto_group_count") or 0)
    try:
        qty = float(qty or 0.0)
        notional = float(notional or 0.0)
        price = float(price or 0.0)
        stop = float(stop or 0.0)
    except (TypeError, ValueError):
        return {"ok": True, "reason": "", "checks": {}}
    side = str(side or "long").lower()
    stop_dist = abs(price - stop)
    new_risk = qty * stop_dist
    new_notional = notional if notional > 0 else qty * price

    max_risk_pct = float(limits.get("max_pool_risk_pct", DEFAULT_LIMITS["max_pool_risk_pct"]))
    max_crypto = int(limits.get("max_crypto_positions", DEFAULT_LIMITS["max_crypto_positions"]))
    max_gross_pct = float(limits.get("max_gross_pct", DEFAULT_LIMITS["max_gross_pct"]))
    risk_allowed = pool_equity * max_risk_pct / 100.0
    gross_allowed = pool_equity * max_gross_pct / 100.0
    eps = 1e-6

    checks = {
        "kill_switch": {"ok": not state_doc["kill_switch"].get("active")},
        "risk": {"ok": (open_risk + new_risk) <= risk_allowed + eps,
                 "used_usd": round(open_risk + new_risk, 2), "allowed_usd": round(risk_allowed, 2),
                 "new_risk_usd": round(new_risk, 2)},
        "crypto": {"ok": True, "used": crypto_count, "allowed": max_crypto,
                   "in_group": in_crypto_group(symbol, state_doc)},
        "gross": {"ok": (gross + new_notional) <= gross_allowed + eps,
                  "used_usd": round(gross + new_notional, 2), "allowed_usd": round(gross_allowed, 2),
                  "new_notional_usd": round(new_notional, 2)},
    }
    if checks["crypto"]["in_group"]:
        checks["crypto"]["ok"] = (crypto_count + 1) <= max_crypto

    name = bot.get("name") or bot.get("id") or "Bot"
    if not checks["kill_switch"]["ok"]:
        reason = ("Pool kill switch is ON: all bots are paused until the owner resets it from the control panel.")
        return {"ok": False, "reason": reason, "checks": checks}
    if not checks["risk"]["ok"]:
        reason = ("Pool guard: total open risk would be $%s (%.2f%% of pool equity $%s), over max pool risk "
                  "%g%% ($%s). %s wanted %s %s risking $%s to its stop."
                  % (format(open_risk + new_risk, ",.2f"),
                     ((open_risk + new_risk) / pool_equity * 100.0) if pool_equity > 0 else 0.0,
                     format(pool_equity, ",.2f"), max_risk_pct, format(risk_allowed, ",.2f"),
                     name, side, symbol, format(new_risk, ",.2f")))
        return {"ok": False, "reason": reason, "checks": checks}
    if not checks["crypto"]["ok"]:
        reason = ("Pool guard: the correlated crypto group would have %d open positions, over max open crypto "
                  "positions %d. %s wanted %s %s."
                  % (crypto_count + 1, max_crypto, name, side, symbol))
        return {"ok": False, "reason": reason, "checks": checks}
    if not checks["gross"]["ok"]:
        reason = ("Pool guard: gross notional would be $%s (%.2f%% of pool equity $%s), over max gross %g%% "
                  "($%s). %s wanted %s %s with $%s notional."
                  % (format(gross + new_notional, ",.2f"),
                     ((gross + new_notional) / pool_equity * 100.0) if pool_equity > 0 else 0.0,
                     format(pool_equity, ",.2f"), max_gross_pct, format(gross_allowed, ",.2f"),
                     name, side, symbol, format(new_notional, ",.2f")))
        return {"ok": False, "reason": reason, "checks": checks}
    return {"ok": True, "reason": "", "checks": checks}


def record_blocked(path, entry, now=None):
    """Append one blocked entry to data/portfolio.json (kept newest last)."""
    doc = load_state(path)
    item = dict(entry or {})
    item.setdefault("time", _iso(now or _utcnow()))
    doc["blocked_entries"].append(item)
    doc["blocked_entries"] = doc["blocked_entries"][-MAX_BLOCKED_ENTRIES:]
    return save_state(doc, path, now=now)


def apply_equity_check(state_doc, pool_equity, start_equity, now=None):
    """Update the pool high-water mark and trip the kill switch on a 12% fall.

    Returns (state_doc, triggered_bool). One latch: once active it stays active
    until reset, so the alert is sent once.
    """
    state_doc = normalise_state(state_doc)
    now_iso = _iso(now or _utcnow())
    pool_equity = float(pool_equity or 0.0)
    hw = state_doc.get("high_water_equity")
    if hw is None:
        hw = max(float(start_equity if start_equity is not None else pool_module.POOL_TOTAL), pool_equity)
    hw = max(float(hw), pool_equity)
    state_doc["high_water_equity"] = hw
    drawdown = ((hw - pool_equity) / hw * 100.0) if hw > 0 else 0.0
    ks = state_doc["kill_switch"]
    triggered = False
    drop = float(state_doc["limits"]["kill_switch_drawdown_pct"])
    if not ks.get("active") and drawdown >= drop - 1e-9:
        ks["active"] = True
        ks["triggered_at"] = now_iso
        ks["trigger_equity"] = round(pool_equity, 2)
        ks["trigger_high_water"] = round(hw, 2)
        ks["trigger_drawdown_pct"] = round(drawdown, 4)
        ks["reason"] = ("Pool equity fell %.2f%% from its high of $%s to $%s (pool kill switch: %g%%)."
                        % (drawdown, format(hw, ",.2f"), format(pool_equity, ",.2f"), drop))
        ks["alert_sent"] = False
        triggered = True
    state_doc["last_checked_at"] = now_iso
    return state_doc, triggered


def reset_kill_switch(state_doc, pool_equity, now=None, reset_by="owner"):
    """Clear the pool kill switch and reset the high-water mark to current equity."""
    state_doc = normalise_state(state_doc)
    now_iso = _iso(now or _utcnow())
    was_active = bool(state_doc["kill_switch"].get("active"))
    ks = state_doc["kill_switch"]
    ks["active"] = False
    ks["alert_sent"] = False
    ks["reset_at"] = now_iso
    ks["reset_by"] = str(reset_by or "owner")
    if pool_equity is not None:
        state_doc["high_water_equity"] = float(pool_equity)
    state_doc["last_checked_at"] = now_iso
    return state_doc, was_active
