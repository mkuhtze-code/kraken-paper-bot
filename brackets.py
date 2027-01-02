"""Binance USD-M futures leverage brackets and maintenance-margin rules.

Source data: data/binance_brackets.json (fetched from Binance's public brackets
endpoint; see tools/fetch_binance_brackets.py). Each pair has notional brackets
with a maximum leverage and a maintenance margin rate. The sizing maths in
ledger.calc_trade (and its JS mirror docs/loss-calculator.js) uses these.

Pairs that are not listed (for example stocks or forex) have no bracket. They
keep the old 1x / no-bracket behaviour. PAPER ONLY.
"""

import json
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(ROOT, "data", "binance_brackets.json")
_CACHE = {}


def _load(data_path=None):
    path = data_path or DATA_PATH
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    cached = _CACHE.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        with open(path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return {}
    out = {}
    for item in doc.get("brackets") or []:
        sym = str(item.get("symbol") or "").upper()
        if sym and item.get("riskBrackets"):
            out[sym] = item
    _CACHE[path] = (mtime, out)
    return out


def symbol_for_pair(pair):
    """Map 'BTC/USD', 'BTCUSDT' or 'BTC' to the Binance USDT-M symbol."""
    raw = str(pair or "").strip().upper().replace("_", "/").replace("-", "/")
    if not raw:
        return None
    if "/" in raw:
        base = raw.split("/")[0]
        return base + "USDT" if base else None
    if raw.endswith("USDT"):
        return raw
    if raw.endswith("USD"):
        return raw[:-3] + "USDT"
    return raw + "USDT"


def _norm_bracket(b):
    return {
        "bracketSeq": b.get("bracketSeq"),
        "notional_floor": float(b.get("bracketNotionalFloor") or 0.0),
        "notional_cap": float(b.get("bracketNotionalCap") or 0.0),
        "bracketNotionalFloor": b.get("bracketNotionalFloor"),
        "bracketNotionalCap": b.get("bracketNotionalCap"),
        "bracketMaintenanceMarginRate": float(b.get("bracketMaintenanceMarginRate") or 0.0),
        "cumFastMaintenanceAmount": float(b.get("cumFastMaintenanceAmount") or 0.0),
        "minOpenPosLeverage": b.get("minOpenPosLeverage"),
        "maxOpenPosLeverage": float(b.get("maxOpenPosLeverage") or 1.0),
        "maintenance_margin_rate": float(b.get("bracketMaintenanceMarginRate") or 0.0),
        "max_leverage": float(b.get("maxOpenPosLeverage") or 1.0),
    }


def bracket_for_notional(pair, notional, data_path=None):
    """The bracket a position of `notional` USD sits in, or None for no pair."""
    sym = symbol_for_pair(pair)
    if not sym:
        return None
    entry = _load(data_path).get(sym)
    if not entry:
        return None
    rows = entry.get("riskBrackets") or []
    if not rows:
        return None
    n = float(notional or 0.0)
    if n <= 0:
        return _norm_bracket(rows[0])
    for b in rows:
        floor = float(b.get("bracketNotionalFloor") or 0.0)
        cap = b.get("bracketNotionalCap")
        cap = float(cap) if cap is not None else float("inf")
        if floor <= n <= cap:
            return _norm_bracket(b)
    last = rows[-1]
    if n > float(last.get("bracketNotionalCap") or 0.0):
        return _norm_bracket(last)
    return _norm_bracket(rows[0])


def has_brackets(pair):
    return symbol_for_pair(pair) in _load()


def maintenance_margin_rate(pair, notional, data_path=None):
    b = bracket_for_notional(pair, notional, data_path)
    return float(b["maintenance_margin_rate"]) if b else 0.0


def max_leverage_for(pair, notional, data_path=None):
    b = bracket_for_notional(pair, notional, data_path)
    return float(b["max_leverage"]) if b else None


def effective_leverage_cap(pair, notional, leverage_set, leverage_max=None, data_path=None):
    """Lower of bot setting, bot ceiling and the bracket max for this notional."""
    lev_set = max(1.0, float(leverage_set or 1.0))
    lev_max = max(1.0, float(leverage_max or lev_set))
    cap = min(lev_set, lev_max)
    b = bracket_for_notional(pair, notional, data_path)
    if b:
        cap = min(cap, float(b["max_leverage"]))
    return max(1.0, cap)


def table_for_pair(pair, data_path=None, leverage_set=None, leverage_max=None):
    """Compact bracket table for the dashboard (one row per notional bracket)."""
    sym = symbol_for_pair(pair)
    entry = _load(data_path).get(sym) if sym else None
    if not entry:
        return None
    rows = []
    for b in entry.get("riskBrackets") or []:
        nb = _norm_bracket(b)
        row = {
            "seq": nb["bracketSeq"], "floor": nb["notional_floor"], "cap": nb["notional_cap"],
            "max_leverage": nb["max_leverage"], "maintenance_margin_rate": nb["maintenance_margin_rate"],
            "maintenance_margin_pct": round(nb["maintenance_margin_rate"] * 100.0, 4),
            "cumulative_maintenance": nb["cumFastMaintenanceAmount"],
        }
        if leverage_set is not None:
            lm = max(1.0, float(leverage_max or leverage_set))
            row["effective_cap"] = max(1.0, min(float(leverage_set or 1.0), lm, nb["max_leverage"]))
        rows.append(row)
    return rows
