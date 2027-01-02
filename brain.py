"""Deterministic brain engine, step 1: GUARD, TRADE MANAGER and DECISION LOG.

SHADOW MODE ONLY IN THIS BUILD.  The brain reads bot state and market marks
and writes its would-do decisions to data/bots/<id>/brain_log.jsonl.  It never
changes a bot's state, config, positions, trades or log.  Same inputs always
give the same decision: no live AI, no LLM, no randomness and no clock reads
other than the time passed in by the caller.

Rules live in docs/BRAIN.md.  Every threshold is a plain number in the bot's
``brain`` config (or the backward-compatible defaults below).
"""

import copy
import datetime as dt
import json
import os
import re

BRAIN_MODES = ("off", "shadow", "on")
DEFAULT_MODE = "shadow"

# Guard defaults for old bots with no ``brain`` config.  New bots in
# data/bots.json carry their own numbers.  These are small values for the
# start and are SHADOW proposals until a separate Gate V2 test passes.
DEFAULT_GUARD = {
    "daily_loss_pct": 0.03,
    "losing_streak": 3,
    "drawdown_pct": 0.10,
    "resume_drawdown_pct": 0.05,
    "allowed_hours_utc": "00:00-24:00",
}

DEFAULT_TRADE_MANAGER = {
    "break_even_after_r": None,
    "trail_atr": None,
    "partial_at_r": None,
    "take_recorded_target": False,
}

DEFAULT_BRAIN = {
    "mode": DEFAULT_MODE,
    "guard": dict(DEFAULT_GUARD),
    "trade_manager": dict(DEFAULT_TRADE_MANAGER),
}

# Per-bot starting guard defaults used when a bot has no saved brain section
# and by the registry for a new bot.
STRATEGY_GUARD = {
    "trend": {"daily_loss_pct": 0.04, "losing_streak": 2, "drawdown_pct": 0.10,
              "resume_drawdown_pct": 0.05, "allowed_hours_utc": "00:00-24:00"},
    "pinbar": {"daily_loss_pct": 0.03, "losing_streak": 3, "drawdown_pct": 0.10,
               "resume_drawdown_pct": 0.05, "allowed_hours_utc": "00:00-24:00"},
    "daytrade": {"daily_loss_pct": 0.03, "losing_streak": 3, "drawdown_pct": 0.10,
                 "resume_drawdown_pct": 0.05, "allowed_hours_utc": "00:00-24:00"},
}
PER_BOT_GUARD = {
    "challenge-50-to-1000": {"daily_loss_pct": 0.04, "losing_streak": 2,
                             "drawdown_pct": 0.10, "resume_drawdown_pct": 0.05,
                             "allowed_hours_utc": "00:00-24:00"},
    "pinbar-level-1d": {"daily_loss_pct": 0.03, "losing_streak": 3,
                        "drawdown_pct": 0.10, "resume_drawdown_pct": 0.05,
                        "allowed_hours_utc": "00:00-24:00"},
}

# Managed exits that have passed Gate V2 on a sealed unseen pooled sample.
# A rule is allowed to act for a bot only when the bot's strategy and
# timeframe appear here.  Anything not listed is OFF, even if a config value
# is set.  See docs/BRAIN.md Part 2 and docs/CHALLENGE_BOT_REVIEW.md.
TRADE_MANAGER_EVIDENCE = {
    "break_even_after_r": {
        "label": "move stop to fee-covering break-even after +1R",
        "approved": [
            {
                "strategy": "pinbar", "timeframes": ("1d",),
                "study": "docs/CHALLENGE_BOT_REVIEW.md Part C",
                "block": "sealed unseen block 2025-06-09 to 2026-11-30",
                "symbols": 7, "trades": 94, "plain_trades": 91,
                "plain_profit_factor": 2.201, "managed_profit_factor": 2.877,
                "plain_net_return_pct": 7.8, "managed_net_return_pct": 9.2,
                "plain_worst_drawdown_pct": 9.8, "managed_worst_drawdown_pct": 8.5,
                "gate_v2": True,
            },
        ],
    },
    "trail_atr": {"label": "1 ATR trailing stop after +1R", "approved": []},
    "partial_at_r": {"label": "sell half at +1R, rest runs", "approved": []},
    "take_recorded_target": {"label": "take the recorded target price", "approved": []},
}

GUARD_RULES = ("GUARD_DAILY_LOSS", "GUARD_LOSING_STREAK", "GUARD_DRAWDOWN", "GUARD_HOURS")
TM_RULE_NAMES = {
    "break_even_after_r": "TM_BREAK_EVEN_1R",
    "trail_atr": "TM_TRAIL_ATR",
    "partial_at_r": "TM_PARTIAL_1R",
    "take_recorded_target": "TM_RECORDED_TARGET",
}

_HOURS_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-(?:(24):00|([01]\d|2[0-3]):([0-5]\d))$")


class BrainConfigError(ValueError):
    """A brain setting is not valid."""


def _num(value, name, low=0.0, high=None, allow_none=False):
    if value is None and allow_none:
        return None
    if isinstance(value, bool):
        raise BrainConfigError(f"{name} must be a number")
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise BrainConfigError(f"{name} must be a number")
    if x != x or x < low or (high is not None and x > high):
        if high is not None:
            raise BrainConfigError(f"{name} must be between {low:g} and {high:g}")
        raise BrainConfigError(f"{name} must be {low:g} or more")
    return x


def parse_hours(text):
    """Turn 'HH:MM-HH:MM' into (start_minute, end_minute). 24:00 is allowed."""
    raw = str(text or "").strip()
    m = _HOURS_RE.match(raw)
    if not m:
        raise BrainConfigError("allowed_hours_utc must look like HH:MM-HH:MM (00:00-24:00 is all day)")
    start = int(m.group(1)) * 60 + int(m.group(2))
    if m.group(3) == "24":
        end = 1440
    else:
        end = int(m.group(4)) * 60 + int(m.group(5))
    if end <= start:
        raise BrainConfigError("allowed_hours_utc end must be after start (use 00:00-24:00 for all day)")
    return start, end


def normalise_guard(raw=None):
    base = dict(DEFAULT_GUARD)
    raw = raw or {}
    if not isinstance(raw, dict):
        raise BrainConfigError("brain.guard must be an object")
    out = dict(base)
    out["daily_loss_pct"] = _num(raw.get("daily_loss_pct", base["daily_loss_pct"]),
                                 "brain.guard.daily_loss_pct", 0.0, 1.0)
    streak = raw.get("losing_streak", base["losing_streak"])
    if isinstance(streak, bool):
        raise BrainConfigError("brain.guard.losing_streak must be a whole number 0 or more")
    try:
        streak = int(streak)
    except (TypeError, ValueError):
        raise BrainConfigError("brain.guard.losing_streak must be a whole number 0 or more")
    if streak < 0:
        raise BrainConfigError("brain.guard.losing_streak must be 0 or more")
    out["losing_streak"] = streak
    out["drawdown_pct"] = _num(raw.get("drawdown_pct", base["drawdown_pct"]),
                               "brain.guard.drawdown_pct", 0.0, 1.0)
    out["resume_drawdown_pct"] = _num(raw.get("resume_drawdown_pct", base["resume_drawdown_pct"]),
                                      "brain.guard.resume_drawdown_pct", 0.0, 1.0)
    if out["resume_drawdown_pct"] > out["drawdown_pct"]:
        raise BrainConfigError("brain.guard.resume_drawdown_pct must be at or below drawdown_pct")
    hours = raw.get("allowed_hours_utc", base["allowed_hours_utc"])
    parse_hours(hours)
    out["allowed_hours_utc"] = str(hours).strip()
    return out


def normalise_trade_manager(raw=None):
    base = dict(DEFAULT_TRADE_MANAGER)
    raw = raw or {}
    if not isinstance(raw, dict):
        raise BrainConfigError("brain.trade_manager must be an object")
    out = dict(base)
    for key in ("break_even_after_r", "trail_atr", "partial_at_r"):
        value = raw.get(key, base[key])
        if value is None or value == "":
            out[key] = None
        else:
            out[key] = _num(value, f"brain.trade_manager.{key}", 0.0, 20.0)
            if out[key] == 0:
                out[key] = None
    target = raw.get("take_recorded_target", base["take_recorded_target"])
    if not isinstance(target, bool):
        raise BrainConfigError("brain.trade_manager.take_recorded_target must be true or false")
    out["take_recorded_target"] = target
    return out


def normalise_brain(raw=None, bot=None):
    """Validate and fill a brain config. Old bots with no section get defaults."""
    if raw is None:
        guard = dict(PER_BOT_GUARD.get((bot or {}).get("id"))
                     or STRATEGY_GUARD.get((bot or {}).get("strategy"), DEFAULT_GUARD))
        return {"mode": DEFAULT_MODE, "guard": normalise_guard(guard),
                "trade_manager": normalise_trade_manager()}
    if not isinstance(raw, dict):
        raise BrainConfigError("brain must be an object")
    mode = str(raw.get("mode", DEFAULT_MODE)).strip().lower()
    if mode not in BRAIN_MODES:
        raise BrainConfigError("brain.mode must be one of off, shadow, on")
    guard_raw = raw.get("guard")
    if guard_raw is None:
        guard_raw = dict(PER_BOT_GUARD.get((bot or {}).get("id"))
                         or STRATEGY_GUARD.get((bot or {}).get("strategy"), DEFAULT_GUARD))
    tm_raw = raw.get("trade_manager")
    return {"mode": mode, "guard": normalise_guard(guard_raw),
            "trade_manager": normalise_trade_manager(tm_raw)}


def config_for(bot):
    """Brain config for a bot; safe for bots and old states with no brain key."""
    raw = bot.get("brain") if isinstance(bot, dict) else None
    try:
        return normalise_brain(raw, bot if isinstance(bot, dict) else None)
    except BrainConfigError:
        # A bad saved config must never break a tick: fall back to shadow defaults.
        return normalise_brain(None, bot if isinstance(bot, dict) else None)


def rule_allowed(bot, rule_key):
    """True only when this bot's strategy and timeframe have Gate V2 evidence."""
    entry = TRADE_MANAGER_EVIDENCE.get(rule_key) or {}
    strategy = str((bot or {}).get("strategy") or "")
    timeframe = str((bot or {}).get("timeframe") or "")
    for ok in entry.get("approved") or []:
        if ok.get("gate_v2") and ok.get("strategy") == strategy and timeframe in (ok.get("timeframes") or ()):
            return True
    return False


def allowed_manager_rules(bot):
    return [key for key in ("break_even_after_r", "trail_atr", "partial_at_r", "take_recorded_target")
            if rule_allowed(bot, key)]


# ---------------------------------------------------------------------------
# 1) GUARD
# ---------------------------------------------------------------------------

def _as_utc(now):
    if isinstance(now, dt.datetime):
        return now.astimezone(dt.timezone.utc) if now.tzinfo else now.replace(tzinfo=dt.timezone.utc)
    text = str(now or "")
    try:
        return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return dt.datetime.now(dt.timezone.utc)


def _iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _equity_now(state, prices=None, equity=None):
    if equity is not None:
        return float(equity)
    import ledger  # local import keeps the pure helpers free of heavy imports
    return float(ledger.current_equity(state or {}, prices or {}))


def _today_baseline(state, today):
    base = None
    for p in (state or {}).get("equity_curve", []) or []:
        if str(p.get("t", ""))[:10] < today:
            base = p.get("e")
    if base is None:
        base = (state or {}).get("starting_balance", 0.0)
    return float(base or 0.0)


def _streak_info(state):
    trades = list((state or {}).get("trades") or [])
    trades.sort(key=lambda t: (str(t.get("exit_time") or t.get("entry_time") or ""),
                               str(t.get("entry_time") or "")))
    streak = 0
    last_date = ""
    for t in reversed(trades):
        try:
            pnl = float(t.get("pnl") or 0.0)
        except (TypeError, ValueError):
            pnl = 0.0
        if pnl < 0:
            streak += 1
            if not last_date:
                last_date = str(t.get("exit_time") or t.get("entry_time") or "")[:10]
        else:
            break
    return streak, last_date


def guard_check(bot, state, now, prices=None, equity=None):
    """Return triggered guard rules with the numbers behind each one.

    Pure read-only check.  Same bot + state + time + prices gives the same list.
    """
    cfg = config_for(bot)["guard"]
    when = _as_utc(now)
    now_iso = _iso(when)
    today = now_iso[:10]
    eq = _equity_now(state, prices, equity)
    triggers = []

    # 1. Daily loss cap: UTC-day baseline to current equity.
    baseline = _today_baseline(state, today)
    if baseline > 0 and cfg["daily_loss_pct"] > 0:
        loss = max(0.0, baseline - eq)
        loss_pct = loss / baseline
        if loss_pct >= cfg["daily_loss_pct"] - 1e-12:
            triggers.append({
                "rule": "GUARD_DAILY_LOSS",
                "would_do": "PAUSE_NEW_ENTRIES",
                "inputs": {
                    "day": today, "baseline_equity": round(baseline, 6),
                    "equity": round(eq, 6), "loss_usd": round(loss, 6),
                    "loss_pct": round(loss_pct, 6),
                    "daily_loss_pct": cfg["daily_loss_pct"],
                },
                "reason": (f"Daily loss {loss_pct * 100:.3f}% (${loss:,.2f}) reached the "
                           f"{cfg['daily_loss_pct'] * 100:g}% cap for {today}. Would pause new entries "
                           f"until 00:00 UTC next day."),
            })

    # 2. Losing streak: consecutive closed losses ending today.
    streak, last_date = _streak_info(state)
    if cfg["losing_streak"] > 0 and streak >= cfg["losing_streak"] and last_date == today:
        triggers.append({
            "rule": "GUARD_LOSING_STREAK",
            "would_do": "PAUSE_NEW_ENTRIES",
            "inputs": {
                "day": today, "losing_streak": streak,
                "threshold": cfg["losing_streak"], "last_loss_date": last_date,
            },
            "reason": (f"{streak} closed losses in a row reached the threshold of "
                       f"{cfg['losing_streak']}. Would pause new entries for the rest of "
                       f"{today} UTC and resume at 00:00 UTC next day."),
        })

    # 3. Drawdown from equity high.
    peak = float((state or {}).get("peak_equity") or 0.0)
    start = float((state or {}).get("starting_balance") or 0.0)
    peak = max(peak, start, max([float(p.get("e") or 0.0)
                                 for p in ((state or {}).get("equity_curve") or [])] or [0.0]))
    if peak > 0 and cfg["drawdown_pct"] > 0:
        dd = max(0.0, (peak - eq) / peak)
        if dd >= cfg["drawdown_pct"] - 1e-12:
            triggers.append({
                "rule": "GUARD_DRAWDOWN",
                "would_do": "PAUSE_NEW_ENTRIES",
                "inputs": {
                    "peak_equity": round(peak, 6), "equity": round(eq, 6),
                    "drawdown_pct": round(dd, 6), "threshold": cfg["drawdown_pct"],
                    "resume_drawdown_pct": cfg["resume_drawdown_pct"],
                },
                "reason": (f"Drawdown {dd * 100:.3f}% from the ${peak:,.2f} equity high reached the "
                           f"{cfg['drawdown_pct'] * 100:g}% pause threshold. Would pause new entries "
                           f"until drawdown falls to {cfg['resume_drawdown_pct'] * 100:g}% or less."),
            })

    # 4. Outside allowed UTC hours. Start inclusive, end exclusive.
    start_m, end_m = parse_hours(cfg["allowed_hours_utc"])
    minute = when.hour * 60 + when.minute
    if not (start_m <= minute < end_m):
        triggers.append({
            "rule": "GUARD_HOURS",
            "would_do": "PAUSE_NEW_ENTRIES",
            "inputs": {
                "utc_time": now_iso, "minute_of_day": minute,
                "start_minute": start_m, "end_minute": end_m,
                "allowed_hours_utc": cfg["allowed_hours_utc"],
            },
            "reason": (f"{now_iso} UTC is outside the allowed hours {cfg['allowed_hours_utc']} UTC. "
                       f"Would block new entries until {start_m // 60:02d}:{start_m % 60:02d} UTC."),
        })
    return triggers


# ---------------------------------------------------------------------------
# 2) TRADE MANAGER
# ---------------------------------------------------------------------------

def fee_covering_break_even(side, entry, fee_rate=0.0010):
    """Stop price that covers both taker fills at the given fee rate."""
    entry = float(entry)
    fee_rt = float(fee_rate) * 2.0
    if str(side or "long").lower() == "short":
        return entry * (1.0 - fee_rt)
    return entry * (1.0 + fee_rt)


def evaluate_trade_manager(bot, position, mark, *, atr=None, best_price=None,
                           fee_rate=0.0010, now=None, tm_config=None):
    """Return managed-exit would-do decisions for one open position.

    Only rules with Gate V2 evidence for this bot (strategy + timeframe) can
    produce a decision. Unproven rules are ignored even when numbers are set.
    Pure read-only: position and bot are not changed.
    """
    if not isinstance(position, dict):
        return []
    cfg = tm_config if tm_config is not None else config_for(bot)["trade_manager"]
    side = str(position.get("side") or "long").lower()
    short = side == "short"
    entry = float(position.get("entry_price") or 0.0)
    stop = float(position.get("stop_price") or 0.0)
    mark = float(mark if mark is not None else entry)
    if entry <= 0 or stop <= 0:
        return []
    r_distance = abs(entry - stop)
    if r_distance <= 0:
        return []
    best = float(best_price) if best_price is not None else mark
    best = min(best, mark) if short else max(best, mark)
    fav_move = (entry - best) if short else (best - entry)
    qty = float(position.get("qty") or 0.0)
    fee_rate = float(fee_rate)
    out = []
    base_inputs = {
        "pair": position.get("pair"), "side": side, "entry_price": round(entry, 6),
        "current_stop": round(stop, 6), "qty": qty, "r_distance": round(r_distance, 6),
        "mark": round(mark, 6), "best_price": round(best, 6),
        "favourable_move": round(fav_move, 6),
        "favourable_r": round(fav_move / r_distance, 6), "fee_rate": fee_rate,
    }

    # Break-even after +1R: move the stop only closer to entry, never looser.
    be_mult = cfg.get("break_even_after_r")
    if be_mult and rule_allowed(bot, "break_even_after_r") and fav_move >= be_mult * r_distance - 1e-12:
        be_price = fee_covering_break_even(side, entry, fee_rate)
        improves = (be_price < stop - 1e-9) if short else (be_price > stop + 1e-9)
        if improves:
            new_stop = be_price
            out.append({
                "rule": "TM_BREAK_EVEN_1R",
                "would_do": "MOVE_STOP_TO_BREAK_EVEN",
                "inputs": dict(base_inputs, r_multiple=be_mult,
                               trigger_price=round(entry - be_mult * r_distance if short
                                                   else entry + be_mult * r_distance, 6),
                               break_even_price=round(be_price, 6),
                               new_stop=round(new_stop, 6)),
                "reason": (f"{side} trade reached +{fav_move / r_distance:.2f}R (entry {entry:,.2f}, "
                           f"best {best:,.2f}, R {r_distance:,.2f}); would move the stop from "
                           f"{stop:,.2f} to fee-covering break-even {be_price:,.2f} "
                           f"({fee_rate * 200:g}% round-trip fee buffer)."),
            })

    # Partial sell at +1R: sell half, move the rest to fee-covering break-even.
    part_mult = cfg.get("partial_at_r")
    if part_mult and rule_allowed(bot, "partial_at_r") and not position.get("partial_done") \
            and fav_move >= part_mult * r_distance - 1e-12 and qty > 0:
        target = entry - part_mult * r_distance if short else entry + part_mult * r_distance
        out.append({
            "rule": "TM_PARTIAL_1R",
            "would_do": "SELL_HALF_AT_TARGET",
            "inputs": dict(base_inputs, r_multiple=part_mult, target_price=round(target, 6),
                           half_qty=round(qty / 2.0, 10), remainder_qty=round(qty / 2.0, 10),
                           remainder_stop=round(fee_covering_break_even(side, entry, fee_rate), 6)),
            "reason": (f"{side} trade reached +{fav_move / r_distance:.2f}R; would sell half "
                       f"({qty / 2.0:g}) at {target:,.2f} and move the rest to break-even."),
        })

    # Take the recorded target price if the position carries one.
    target = position.get("take_profit", position.get("target_price"))
    if cfg.get("take_recorded_target") and rule_allowed(bot, "take_recorded_target") and target is not None:
        target = float(target)
        touched = (mark <= target) if short else (mark >= target)
        if touched:
            out.append({
                "rule": "TM_RECORDED_TARGET",
                "would_do": "TAKE_RECORDED_TARGET",
                "inputs": dict(base_inputs, target_price=round(target, 6)),
                "reason": f"{side} trade price {mark:,.2f} reached the recorded target {target:,.2f}; would exit.",
            })

    # 1 ATR trailing stop after +1R: only moves in the trade's favour.
    trail = cfg.get("trail_atr")
    if trail and rule_allowed(bot, "trail_atr") and atr is not None and float(atr) > 0 \
            and fav_move >= r_distance - 1e-12:
        atr = float(atr)
        candidate = best + trail * atr if short else best - trail * atr
        improves = (candidate < stop - 1e-9) if short else (candidate > stop + 1e-9)
        if improves:
            out.append({
                "rule": "TM_TRAIL_ATR",
                "would_do": "MOVE_STOP_TRAIL_ATR",
                "inputs": dict(base_inputs, atr=round(atr, 6), trail_atr=trail,
                               trail_distance=round(trail * atr, 6),
                               new_stop=round(candidate, 6)),
                "reason": (f"{side} trade armed at +1R; would trail the stop {trail:g} ATR "
                           f"({trail * atr:,.2f}) behind the best price {best:,.2f} to {candidate:,.2f}."),
            })
    return out


def simulate_managed_position(bot, position, bars, *, fee_rate=0.0010,
                              atr=None, cfg=None, initial_stop=None):
    """Backtest replay of one open trade using the SAME manager function as shadow.

    bars: closed OHLC candles after entry, each {o,h,l,c[,atr]}.  Stop is
    checked before new stop moves (conservative).  Returns actions and exit.
    """
    pos = copy.deepcopy(position)
    pos.setdefault("stop_price", initial_stop)
    stop = float(pos.get("stop_price"))
    entry = float(pos.get("entry_price"))
    side = str(pos.get("side") or "long").lower()
    short = side == "short"
    best = entry
    actions = []
    exit_info = None
    for i, bar in enumerate(bars or []):
        o, h, l = float(bar["o"]), float(bar["h"]), float(bar["l"])
        # Stop first, conservative, at the stop that was live before this bar.
        if (short and h >= stop) or (not short and l <= stop):
            gap = (short and o >= stop) or (not short and o <= stop)
            exit_info = {"bar": i, "price": round(o if gap else stop, 6),
                         "reason": "stop_gap" if gap else ("moved_stop" if stop != float(pos.get("stop_price")) else "stop")}
            break
        best = min(best, l) if short else max(best, h)
        cur = dict(pos, stop_price=stop)
        decisions = evaluate_trade_manager(bot, cur, float(bar["c"]),
                                           atr=bar.get("atr", atr), best_price=best,
                                           fee_rate=fee_rate, tm_config=cfg)
        for d in decisions:
            actions.append({"bar": i, "rule": d["rule"], "would_do": d["would_do"],
                            "new_stop": d["inputs"].get("new_stop"),
                            "inputs": d["inputs"]})
            if d["rule"] in ("TM_BREAK_EVEN_1R", "TM_TRAIL_ATR") and d["inputs"].get("new_stop") is not None:
                stop = float(d["inputs"]["new_stop"])
            if d["rule"] == "TM_RECORDED_TARGET":
                exit_info = {"bar": i, "price": round(float(bar["c"]), 6), "reason": "recorded_target"}
                break
        if exit_info:
            break
    if exit_info is None:
        last = (bars or [{}])[-1]
        exit_info = {"bar": len(bars or []) - 1 if bars else None,
                     "price": round(float(last.get("c", entry)), 6), "reason": "open"}
    return {"actions": actions, "exit": exit_info, "final_stop": round(stop, 6),
            "best_price": round(best, 6)}


# ---------------------------------------------------------------------------
# 6) DECISION LOG (plus shadow evaluation)
# ---------------------------------------------------------------------------

def entry_events(records, state=None):
    """Entry actions/signals that happened in this tick, from the tick records."""
    out = []
    for r in records or []:
        if not isinstance(r, dict):
            continue
        if r.get("kind") == "trade" and r.get("action") in ("BUY", "SHORT") \
                and r.get("pnl") is None and r.get("risk") is not None:
            out.append({"pair": r.get("pair"), "side": r.get("side") or ("short" if r.get("action") == "SHORT" else "long"),
                        "action": "FILLED_" + r.get("action"), "price": r.get("price"),
                        "qty": r.get("qty"), "stop": r.get("stop"), "risk": r.get("risk"),
                        "candle_time": r.get("candle_time")})
        elif r.get("kind") == "check" and r.get("action") == "NEXT_OPEN" \
                and ("pin bar signal" in str(r.get("reason") or "")):
            reason = str(r.get("reason") or "")
            side = "short" if reason.lstrip().upper().startswith("SHORT") else "long"
            out.append({"pair": r.get("pair"), "side": side, "action": "QUEUED_NEXT_OPEN",
                        "candle_time": r.get("candle_time"), "reason": reason[:160]})
    return out


def decision_record(now, bot, mode, rule, inputs, would_do, reason, key=None):
    when = _as_utc(now)
    rec = {
        "time": _iso(when),
        "bot": bot.get("id") if isinstance(bot, dict) else str(bot),
        "mode": mode,
        "rule": rule,
        "inputs": inputs if isinstance(inputs, dict) else {},
        "would_do": would_do,
        "reason": reason,
    }
    if key:
        rec["key"] = key
    return rec


def read_brain_log(path, limit=20):
    """Newest-last decisions from a per-bot brain log (never raises)."""
    if not path or not os.path.exists(path):
        return []
    out = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh.readlines()[-int(limit):]:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict):
                    out.append(rec)
    except OSError:
        return []
    return out


def append_brain_log(path, records):
    """Append new decisions to the per-bot log. Existing keys are not written twice."""
    if not records:
        return 0
    os.makedirs(os.path.dirname(path), exist_ok=True)
    seen = set()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                for line in fh:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(r, dict) and r.get("key"):
                        seen.add(r["key"])
        except OSError:
            seen = set()
    written = 0
    with open(path, "a", encoding="utf-8") as fh:
        for rec in records:
            key = rec.get("key")
            if key and key in seen:
                continue
            fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
            if key:
                seen.add(key)
            written += 1
    return written


def _best_price_for_position(state, pair, pos, mark):
    side = str(pos.get("side") or "long").lower()
    entry = float(pos.get("entry_price") or 0.0)
    vals = [float(mark)] if mark is not None else [entry]
    for m in pos.get("marks") or []:
        try:
            vals.append(float(m.get("price")))
        except (TypeError, ValueError):
            continue
    for p in ((state or {}).get("price_history") or {}).get(pair) or []:
        try:
            vals.append(float(p.get("p")))
        except (TypeError, ValueError):
            continue
    vals.append(entry)
    return min(vals) if side == "short" else max(vals)


def shadow_run(bot, paths, state, records, now, prices=None, equity=None):
    """Evaluate GUARD + TRADE MANAGER in shadow and write would-do decisions.

    Returns the list of new decisions.  Never changes state, bot, config,
    positions, trades, bot log or any other existing file.  The only write is
    to data/bots/<id>/brain_log.jsonl when mode is shadow or on.
    """
    cfg = config_for(bot)
    mode = cfg["mode"]
    if mode == "off":
        return []
    # Work on copies so no caller object can be changed by the brain.
    state_copy = copy.deepcopy(state or {})
    bot_copy = copy.deepcopy(bot)
    when = _as_utc(now)
    today = _iso(when)[:10]
    prices = dict(prices or {})
    decisions = []

    # GUARD: pause triggers plus any entry this tick that would be blocked.
    triggers = guard_check(bot_copy, state_copy, when, prices=prices, equity=equity)
    entries = entry_events(records, state_copy)
    for trig in triggers:
        rule = trig["rule"]
        if rule == "GUARD_DAILY_LOSS":
            suffix = trig["inputs"]["day"]
        elif rule == "GUARD_LOSING_STREAK":
            suffix = f"{trig['inputs']['day']}:{trig['inputs']['losing_streak']}"
        elif rule == "GUARD_DRAWDOWN":
            suffix = today
        else:
            suffix = f"{today}:{when.hour:02d}:{when.minute:02d}"
        decisions.append(decision_record(
            when, bot_copy, mode, rule, trig["inputs"], trig["would_do"], trig["reason"],
            key=f"{bot_copy.get('id')}:{rule}:{suffix}"))
        for ent in entries:
            inp = dict(trig["inputs"])
            inp["entry"] = {k: ent.get(k) for k in ("pair", "side", "action", "price", "qty", "stop", "risk", "candle_time")}
            ek = f"{ent.get('pair')}:{ent.get('candle_time')}:{ent.get('action')}:{ent.get('price')}"
            decisions.append(decision_record(
                when, bot_copy, mode, rule, inp, "BLOCK_ENTRY",
                f"{trig['reason']} Would block the {ent.get('side')} entry in {ent.get('pair')} "
                f"({ent.get('action')}).",
                key=f"{bot_copy.get('id')}:{rule}:{suffix}:entry:{ek}"))

    # TRADE MANAGER: only bot-owned open positions and only evidence-backed rules.
    fee_model_rate = 0.0010
    try:
        import fees as fees_module
        fm = fees_module.fee_model_for(bot_copy.get("data_source"))
        fee_model_rate = float(fm.get("taker_fee", fm.get("maker_fee", 0.0010)))
    except Exception:  # noqa: BLE001 - fee lookup must not stop shadow
        fee_model_rate = 0.0010
    for pair, pos in (state_copy.get("positions") or {}).items():
        if not isinstance(pos, dict) or pos.get("manual"):
            continue
        mkt = (state_copy.get("market") or {}).get(pair) or {}
        mark = prices.get(pair, pos.get("last_price", mkt.get("price", pos.get("entry_price"))))
        if mark is None:
            continue
        atr = mkt.get("atr")
        best = _best_price_for_position(state_copy, pair, pos, float(mark))
        pos_for_eval = dict(pos, pair=pair)
        tm_out = evaluate_trade_manager(bot_copy, pos_for_eval, float(mark), atr=atr,
                                        best_price=best, fee_rate=fee_model_rate, now=when)
        for d in tm_out:
            inp = dict(d["inputs"])
            inp["pair"] = pair
            key = (f"{bot_copy.get('id')}:{d['rule']}:{pair}:{pos.get('entry_time')}:"
                   f"{d['would_do']}:{inp.get('new_stop', inp.get('target_price', ''))}")
            decisions.append(decision_record(when, bot_copy, mode, d["rule"], inp,
                                             d["would_do"], d["reason"], key=key))

    if decisions:
        log_path = paths.bot_brain_log(bot_copy["id"]) if hasattr(paths, "bot_brain_log") \
            else os.path.join(paths.bot_dir(bot_copy["id"]), "brain_log.jsonl")
        new_records = [r for r in decisions if r.get("key")]
        existing = {r.get("key") for r in read_brain_log(log_path, 100000) if r.get("key")}
        fresh = [r for r in new_records if r.get("key") not in existing]
        append_brain_log(log_path, fresh)
        # Return only decisions that were newly written (deterministic for callers).
        return fresh
    return []


def snapshot(bot, paths):
    """Dashboard payload: mode, config, and the last few shadow decisions."""
    cfg = config_for(bot)
    bid = bot.get("id")
    log_path = paths.bot_brain_log(bid) if hasattr(paths, "bot_brain_log") \
        else os.path.join(paths.bot_dir(bid), "brain_log.jsonl")
    decisions = read_brain_log(log_path, 5)
    return {
        "mode": cfg["mode"],
        "shadow_only": True,
        "guard": cfg["guard"],
        "trade_manager": cfg["trade_manager"],
        "allowed_manager_rules": allowed_manager_rules(bot),
        "decisions": list(reversed(decisions)),
        "decision_count": len(read_brain_log(log_path, 100000)),
        "log_file": os.path.relpath(log_path, paths.root) if getattr(paths, "root", None) else "",
    }
