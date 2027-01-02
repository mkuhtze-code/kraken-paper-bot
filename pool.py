"""Fixed $50,000 paper equity pool.

One paper wallet, split into slices (allocations) for the bots. Bots never
create money: every non-challenge bot gets a slice from the pool, and free cash
is pool total minus the sum of slices. A bot's equity is its slice plus its
own realised and unrealised profit and loss since it started (the old paper
profit/loss is carried, not reset).

The challenge-50-to-1000 bot is deliberately separate: it keeps its own $50
wallet and is never part of the pool.
"""

import json
import os

POOL_TOTAL = 50000.0
POOL_PATH = "data/pool.json"
CHALLENGE_EXEMPT = ("challenge-50-to-1000",)

# Sensible starting split for the existing bots (sum $45,000, free cash $5,000).
DEFAULT_SLICES = {
    "crypto-xrp": 5000.0,
    "forex-eurusd": 3000.0,
    "crypto-xrp-15m": 4000.0,
    "crypto-btc-day": 4000.0,
    "new-bot-crypto": 4000.0,
    "demo-fast-btc": 3000.0,
    "eth": 4000.0,
    "crypto-btc-eth": 5000.0,
    "stock-nvda": 3000.0,
    "crypto-day-median": 2000.0,
    "volume-breakout-btc": 3500.0,
    "volume-breakout-eth": 3500.0,
    "forex-orb": 1000.0,
}


class PoolError(ValueError):
    """An allocation would break the $50,000 pool rules."""


def default_doc():
    allocations = dict(DEFAULT_SLICES)
    return {
        "version": 1,
        "total": POOL_TOTAL,
        "currency": "USD",
        "note": ("Fixed paper equity pool. Bots get slices from this $50,000; "
                 "free cash = total minus the sum of slices. The challenge bot is separate."),
        "allocations": allocations,
    }


def load_pool(path):
    """Read data/pool.json. Returns None when there is no pool file (legacy tests)."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    doc.setdefault("version", 1)
    doc.setdefault("total", POOL_TOTAL)
    doc.setdefault("allocations", {})
    return doc


def save_pool(doc, path):
    doc = normalise_pool(doc)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    os.replace(tmp, path)
    return doc


def normalise_pool(doc):
    total = float(doc.get("total", POOL_TOTAL))
    if abs(total - POOL_TOTAL) > 1e-6:
        raise PoolError("The pool total is fixed at $%s." % format(POOL_TOTAL, ",.0f"))
    alloc = {}
    raw = doc.get("allocations") or {}
    if not isinstance(raw, dict):
        raise PoolError("allocations must be an object of bot id -> slice")
    for bid, value in raw.items():
        bid = str(bid)
        if bid in CHALLENGE_EXEMPT:
            raise PoolError("The challenge bot is not part of the pool.")
        try:
            amount = float(value)
        except (TypeError, ValueError):
            raise PoolError("Slice for %s must be a number." % bid)
        if amount != amount or amount < 0:
            raise PoolError("Slice for %s must be zero or more." % bid)
        if amount > 0:
            alloc[bid] = round(amount, 2)
    allocated = sum(alloc.values())
    if allocated > total + 1e-6:
        raise PoolError("Allocations $%s exceed the pool total $%s." % (
            format(allocated, ",.2f"), format(total, ",.2f")))
    out = dict(doc)
    out["version"] = int(doc.get("version", 1))
    out["total"] = total
    out["allocations"] = alloc
    return out


def is_pool_member(bot):
    """True for every bot except the separate challenge bot."""
    bid = str((bot or {}).get("id") or "")
    if bid in CHALLENGE_EXEMPT:
        return False
    challenge = (bot or {}).get("challenge")
    if isinstance(challenge, dict) and challenge.get("start_date"):
        return False
    return True


def summary(doc, bots=None):
    if not doc:
        return None
    alloc = {k: float(v) for k, v in (doc.get("allocations") or {}).items()}
    total = float(doc.get("total", POOL_TOTAL))
    allocated = sum(alloc.values())
    free = round(total - allocated, 2)
    if free < -1e-6:
        free = round(free, 2)
    out = {
        "total": round(total, 2),
        "allocated": round(allocated, 2),
        "free_cash": free,
        "currency": "USD",
        "invariant_ok": abs((allocated + free) - total) < 1e-6,
        "allocations": alloc,
        "slices": [],
        "note": doc.get("note", ""),
        "updated_at": doc.get("updated_at"),
    }
    for b in (bots or []):
        if not is_pool_member(b):
            continue
        bid = b["id"]
        slice_amt = alloc.get(bid, 0.0)
        out["slices"].append({
            "bot_id": bid, "name": b.get("name", bid), "slice": round(slice_amt, 2),
            "enabled": bool(b.get("enabled", True)),
        })
    # Include allocations for bots no longer registered so the owner can see and move them.
    known = {x["bot_id"] for x in out["slices"]}
    for bid, amount in sorted(alloc.items()):
        if bid not in known:
            out["slices"].append({"bot_id": bid, "name": bid, "slice": round(amount, 2),
                                  "enabled": False, "orphan": True})
    return out


def set_allocation(doc, bot_id, amount):
    """Set one bot's slice. Raises PoolError if it would exceed the pool."""
    bot_id = str(bot_id)
    if bot_id in CHALLENGE_EXEMPT:
        raise PoolError("The challenge bot is not part of the pool.")
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        raise PoolError("Slice must be a number.")
    if amount != amount or amount < 0:
        raise PoolError("Slice must be zero or more.")
    alloc = dict((doc or {}).get("allocations") or {})
    alloc[bot_id] = round(amount, 2)
    out = dict(doc or default_doc())
    out["allocations"] = alloc
    return normalise_pool(out)


def move_allocation(doc, from_id, to_id, amount):
    """Move money from one bot's slice to another (never creates money)."""
    from_id, to_id = str(from_id), str(to_id)
    if from_id in CHALLENGE_EXEMPT or to_id in CHALLENGE_EXEMPT:
        raise PoolError("The challenge bot is not part of the pool.")
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        raise PoolError("Amount must be a number.")
    if amount != amount or amount <= 0:
        raise PoolError("Amount must be more than zero.")
    alloc = dict((doc or {}).get("allocations") or {})
    have = float(alloc.get(from_id, 0.0))
    if amount > have + 1e-9:
        raise PoolError("%s only has $%s to move." % (from_id, format(have, ",.2f")))
    alloc[from_id] = round(have - amount, 2)
    if alloc[from_id] <= 0:
        alloc.pop(from_id, None)
    alloc[to_id] = round(float(alloc.get(to_id, 0.0)) + amount, 2)
    out = dict(doc or default_doc())
    out["allocations"] = alloc
    return normalise_pool(out)


def bot_capital(slice_amount, state, prices=None):
    """(equity, available cash) for one pool bot.

    equity = slice + (the bot's own cumulative P/L: raw equity minus its old
    starting balance). Cash available for a new position = slice + (raw cash
    minus the old starting balance). Existing P/L is carried, not reset.
    """
    import ledger
    slice_amt = float(slice_amount or 0.0)
    start = float(state.get("starting_balance", 0.0) or 0.0)
    raw_equity = ledger.current_equity(state, prices or {})
    equity = slice_amt + (raw_equity - start)
    cash = slice_amt + (float(state.get("cash", 0.0) or 0.0) - start)
    return equity, cash
