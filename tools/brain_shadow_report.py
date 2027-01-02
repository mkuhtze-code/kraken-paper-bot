"""Shadow report for the deterministic brain engine, step 1.

Reads the stored bot registry, state files and logs, replays each stored entry
and closed trade, and reports what the shadow GUARD and TRADE MANAGER would
have done.  Does not change any bot state, config, position, trade or log.
Writes only data/brain_shadow_report_20270102.json.

Usage: python3 tools/brain_shadow_report.py
"""

import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import brain  # noqa: E402
import registry  # noqa: E402

OUT_PATH = os.path.join(ROOT, "data", "brain_shadow_report_20270102.json")


def _load_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _load_log(path):
    out = []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict):
                    out.append(rec)
    except OSError:
        pass
    return out


def _parse_ts(text):
    try:
        return dt.datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def _entries_from_log(records):
    out = []
    for r in records:
        if r.get("kind") == "trade" and r.get("action") in ("BUY", "SHORT") \
                and r.get("pnl") is None and r.get("risk") is not None:
            out.append({"time": r.get("ts"), "pair": r.get("pair"),
                        "side": "short" if r.get("action") == "SHORT" else "long",
                        "kind": "filled", "price": r.get("price"),
                        "candle_time": r.get("candle_time")})
        elif r.get("kind") == "check" and r.get("action") == "NEXT_OPEN" \
                and "pin bar signal" in str(r.get("reason") or ""):
            out.append({"time": r.get("ts"), "pair": r.get("pair"),
                        "side": "short" if str(r.get("reason")).lstrip().upper().startswith("SHORT") else "long",
                        "kind": "queued_next_open", "price": None,
                        "candle_time": r.get("candle_time")})
    out.sort(key=lambda x: (str(x.get("time") or ""), str(x.get("pair") or "")))
    return out


def _state_at(state, ts_text):
    curve = [p for p in (state.get("equity_curve") or []) if str(p.get("t") or "") <= ts_text]
    trades = [t for t in (state.get("trades") or [])
              if str(t.get("exit_time") or t.get("entry_time") or "") <= ts_text]
    eq = float(curve[-1]["e"]) if curve else float(state.get("starting_balance") or 0.0)
    peak = max([float(p.get("e") or 0.0) for p in curve] + [float(state.get("starting_balance") or 0.0)])
    return {
        "trades": trades, "equity_curve": curve, "positions": {},
        "starting_balance": state.get("starting_balance"),
        "peak_equity": peak,
    }, eq


def _open_position_info(bot, state, now):
    out = []
    for pair, pos in (state.get("positions") or {}).items():
        if not isinstance(pos, dict) or pos.get("manual"):
            continue
        mkt = (state.get("market") or {}).get(pair) or {}
        mark = pos.get("last_price", mkt.get("price", pos.get("entry_price")))
        best = brain._best_price_for_position(state, pair, pos, mark)
        decisions = brain.evaluate_trade_manager(
            bot, dict(pos, pair=pair), float(mark), atr=mkt.get("atr"),
            best_price=best, fee_rate=0.0010, now=now)
        entry = float(pos.get("entry_price") or 0.0)
        stop = float(pos.get("stop_price") or 0.0)
        r = abs(entry - stop)
        out.append({
            "pair": pair, "side": pos.get("side"), "entry_price": entry,
            "stop_price": stop, "mark": mark, "r_distance": round(r, 6),
            "favourable_r": round(((best - entry) if str(pos.get("side")) != "short" else (entry - best)) / r, 6) if r else None,
            "plus_1r_price": round(entry + r if str(pos.get("side")) != "short" else entry - r, 6) if r else None,
            "break_even_price": round(brain.fee_covering_break_even(pos.get("side"), entry, 0.0010), 6),
            "allowed_rules": brain.allowed_manager_rules(bot),
            "matched_decision": bool(decisions),
            "would_do": [d["would_do"] for d in decisions],
            "note": ("No approved managed exit for this bot; position is NOT managed in shadow."
                     if not brain.allowed_manager_rules(bot)
                     else ("Rule is allowed but its trigger is not reached yet." if not decisions
                           else "Trigger reached.")),
        })
    return out


def build_report(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    doc = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
    bots_report = []
    totals = {"entries_seen": 0, "entries_would_block": 0, "stops_would_move": 0,
              "trades_would_manage": 0, "closed_trades_seen": 0, "open_positions_seen": 0}
    for bot in doc["bots"]:
        bid = bot["id"]
        state = _load_json(os.path.join(ROOT, "data", "bots", bid, "state.json"), {}) or {}
        logs = _load_log(os.path.join(ROOT, "data", "bots", bid, "log.jsonl"))
        entries = _entries_from_log(logs)
        blocked = []
        for ent in entries:
            when = _parse_ts(ent.get("time"))
            if when is None:
                continue
            st, eq = _state_at(state, ent["time"])
            triggers = brain.guard_check(bot, st, when, equity=eq)
            if triggers:
                blocked.append({
                    "time": ent["time"], "pair": ent["pair"], "side": ent["side"],
                    "kind": ent["kind"], "price": ent.get("price"),
                    "guard_rules": [t["rule"] for t in triggers],
                    "numbers": {t["rule"]: t["inputs"] for t in triggers},
                })
        open_info = _open_position_info(bot, state, now)
        current_triggers = brain.guard_check(bot, state, now)
        closed = state.get("trades") or []
        too_short = len(closed) < 30 or len(entries) < 30
        item = {
            "bot_id": bid, "name": bot.get("name"), "strategy": bot.get("strategy"),
            "timeframe": bot.get("timeframe"), "brain": brain.config_for(bot),
            "allowed_manager_rules": brain.allowed_manager_rules(bot),
            "closed_trades_in_state": len(closed), "entries_in_log": len(entries),
            "open_positions": open_info,
            "would_block_entries": blocked,
            "entry_orders_shadow": {
                "entries_seen": len(entries),
                "would_block": len(blocked),
                "would_allow": len(entries) - len(blocked),
            },
            "would_manage_trades": sum(1 for x in open_info if x["matched_decision"]),
            "stops_would_move": sum(len(x["would_do"]) for x in open_info),
            "current_guard_triggers": [{"rule": t["rule"], "would_do": t["would_do"],
                                        "inputs": t["inputs"], "reason": t["reason"]}
                                       for t in current_triggers],
            "history_too_short": bool(too_short),
            "history_note": (
                f"Only {len(closed)} closed trade(s) and {len(entries)} stored entry(ies): too short to judge the rule; "
                "no statistical conclusion. This is a replay of what the shadow brain would have done on this small history."
                if too_short else
                f"{len(closed)} closed trades and {len(entries)} entries are enough to replay, but this is still a shadow replay, not a new Gate V2 test."
            ),
        }
        bots_report.append(item)
        totals["entries_seen"] += len(entries)
        totals["entries_would_block"] += len(blocked)
        totals["closed_trades_seen"] += len(closed)
        totals["open_positions_seen"] += len(open_info)
        totals["stops_would_move"] += item["stops_would_move"]
        totals["trades_would_manage"] += item["would_manage_trades"]
    return {
        "generated_at": now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "paper_only": True,
        "shadow_only": True,
        "source": "data/bots.json + data/bots/<id>/state.json + log.jsonl",
        "caveat": ("Stored history is very short (challenge: 2 closed shorts + 1 open long; pinbar: 0 trades). "
                   "The replay is honest about what would have happened on these records only; it is not a Gate V2 test and makes no profit claim."),
        "totals": totals,
        "bots": bots_report,
    }


def main():
    report = build_report()
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
        fh.write("\n")
    print(json.dumps(report["totals"], indent=2))
    for b in report["bots"]:
        print(b["bot_id"], "blocked entries:", b["entry_orders_shadow"]["would_block"],
              "stops would move:", b["stops_would_move"],
              "trades would manage:", b["would_manage_trades"],
              "current guard:", [x["rule"] for x in b["current_guard_triggers"]],
              "history too short:", b["history_too_short"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
