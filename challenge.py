"""Challenge tracking maths. PAPER ONLY.

A challenge stores a start date in a named timezone, a start balance, a target
and an end date.  The card shows the current equity, days left of the challenge
length, the dollars and percent still needed, and the compound percent per day
needed from here to reach the target in the days left.
"""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo


def _local_date(now, timezone_name):
    tz = ZoneInfo(str(timezone_name or "Pacific/Auckland"))
    when = now
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(tz).date()


def status(challenge, equity, now):
    """Return the challenge card numbers for the given equity at time `now`."""
    tz_name = str(challenge.get("timezone") or "Pacific/Auckland")
    start = date.fromisoformat(str(challenge["start_date"]))
    end = date.fromisoformat(str(challenge["end_date"]))
    total = max(0, (end - start).days)
    done = (_local_date(now, tz_name) - start).days
    done = max(0, min(total, done))
    left = total - done

    start_balance = float(challenge.get("start_balance", 0.0))
    target = float(challenge.get("target", 0.0))
    eq = float(equity)
    needed = max(0.0, target - eq)
    pnl = eq - start_balance
    pnl_pct = (pnl / start_balance * 100.0) if start_balance else 0.0
    reached = eq >= target

    needed_pct = None
    per_day_pct = None
    if eq > 0:
        needed_pct = needed / eq * 100.0
        if needed <= 0:
            per_day_pct = 0.0
        elif left > 0:
            per_day_pct = ((target / eq) ** (1.0 / left) - 1.0) * 100.0

    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "timezone": tz_name,
        "start_balance": round(start_balance, 2),
        "target": round(target, 2),
        "equity": round(eq, 2),
        "pnl": round(pnl, 2),
        "pnl_pct": round(pnl_pct, 4),
        "down": eq < start_balance,
        "reached": reached,
        "days_total": total,
        "days_done": done,
        "days_left": left,
        "needed_usd": round(needed, 2),
        "needed_pct": round(needed_pct, 4) if needed_pct is not None else None,
        "per_day_pct": round(per_day_pct, 4) if per_day_pct is not None else None,
    }
