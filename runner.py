"""One paper-trading check, start to finish.

Usage:
  python runner.py                 run one check (fetch data, manage exits, check entries)
  python runner.py --pause --reason "..."   turn the kill switch ON (no new trades, no checks)
  python runner.py --resume        turn the kill switch OFF

PAPER ONLY. This file never sends an order and holds no exchange keys.
"""

import argparse
import datetime as dt
import json
import math
import os
import sys
from dataclasses import dataclass

import ledger
from config import (CANDLE_INTERVAL, MAX_TOTAL_DRAWDOWN_PCT, PAIRS, RULES_NAME, RULES_VERSION,
                    STARTING_BALANCE)
from kraken_api import KrakenClient, KrakenError
from strategy import (BREAKOUT_LOOKBACK, MA_PERIOD, STOP_PCT, distance_to_stop_pct, evaluate_entry,
                      evaluate_exit, fmt_price)

ROOT = os.path.dirname(os.path.abspath(__file__))
LOG_TAIL = 14


@dataclass
class Paths:
    state: str = os.path.join(ROOT, "data", "state.json")
    log: str = os.path.join(ROOT, "data", "log.jsonl")
    paused_file: str = os.path.join(ROOT, "data", "PAUSED")
    dashboard: str = os.path.join(ROOT, "docs", "data", "dashboard.json")


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_from_ts(ts):
    return iso(dt.datetime.fromtimestamp(ts, dt.timezone.utc))


def _ensure_dirs(paths):
    for path in (paths.state, paths.log, paths.dashboard):
        os.makedirs(os.path.dirname(path), exist_ok=True)


def _write_json_atomic(path, data, only_if_changed=False):
    text = json.dumps(data, indent=1, sort_keys=False) + "\n"
    if only_if_changed and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                if fh.read() == text:
                    return
        except OSError:
            pass
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def load_state(path, now_iso, starting_balance=STARTING_BALANCE):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            state = json.load(fh)
        # forward-compatible defaults for fields added later
        defaults = ledger.new_state(state.get("created_at", now_iso), state.get("starting_balance", starting_balance))
        for key, value in defaults.items():
            state.setdefault(key, value)
        return state
    return ledger.new_state(now_iso, starting_balance)


def save_state(path, state):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _write_json_atomic(path, state)


def migrate_rules(state_path, state, now_iso, ts):
    """Archive and reset an account that was opened under older rules.

    If the saved rules version differs from RULES_VERSION, the old account
    (cash, open positions under the old rules, trades, curve) is copied to
    data/archive/ and a fresh $10,000 paper account starts now. A position
    opened under old rules is therefore closed by the reset, never managed
    by rules it was not opened with. Returns (state, info_or_None).
    """
    old_version = state.get("rules_version", 1)
    if old_version == RULES_VERSION:
        return state, None
    archive_dir = os.path.join(os.path.dirname(state_path), "archive")
    os.makedirs(archive_dir, exist_ok=True)
    archive_path = os.path.join(archive_dir, f"state_rules_v{old_version}_to_v{RULES_VERSION}_{ts}.json")
    _write_json_atomic(archive_path, state)
    old_positions = list(state.get("positions", {}).keys())
    old_equity = ledger.current_equity(state)
    fresh = ledger.new_state(now_iso)
    fresh["rules_version"] = RULES_VERSION
    info = {
        "from_version": old_version,
        "to_version": RULES_VERSION,
        "archive_file": os.path.relpath(archive_path, os.path.dirname(os.path.dirname(state_path))),
        "old_equity": round(old_equity, 2),
        "old_positions": old_positions,
        "old_trades": len(state.get("trades", [])),
    }
    return fresh, info


class Recorder:
    """Collects the decision log records of one run."""

    def __init__(self, run_id, now):
        self.run_id = run_id
        self.now = now
        self.records = []

    def add(self, pair, kind, action, reason, **extra):
        rec = {"ts": iso(self.now), "run": self.run_id, "pair": pair, "kind": kind, "action": action, "reason": reason}
        rec.update(extra)
        self.records.append(rec)
        return rec

    def append_to(self, path):
        with open(path, "a", encoding="utf-8") as fh:
            for rec in self.records:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def tail_jsonl(path, count):
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.readlines()[-count:]
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _downsample(points, limit=320):
    if len(points) <= limit:
        return points
    step = math.ceil(len(points) / limit)
    out = points[::step]
    if out[-1] is not points[-1]:
        out.append(points[-1])
    return out


def build_dashboard(state, now, paths, heartbeat_ts=None):
    """Read-only snapshot for the phone dashboard."""
    prices = {pair: info.get("price") for pair, info in state.get("market", {}).items() if info.get("price")}
    equity = ledger.current_equity(state, prices)
    start = state["starting_balance"]
    pos_value = ledger.position_value(state, prices)

    open_positions = []
    for pair, pos in state["positions"].items():
        last = prices.get(pair, pos.get("last_price", pos["entry_price"]))
        value = pos["qty"] * last
        cost = pos["qty"] * pos["entry_price"]
        dist_pct = distance_to_stop_pct(last, pos["stop_price"])
        open_positions.append({
            "pair": pair,
            "qty": pos["qty"],
            "entry_price": pos["entry_price"],
            "entry_time": pos["entry_time"],
            "stop_price": pos["stop_price"],
            "last_price": last,
            "market_value": round(value, 2),
            "unrealized_pnl": round(value - cost, 2),
            "unrealized_pnl_pct": ((value - cost) / cost * 100.0) if cost else 0.0,
            "distance_to_stop_pct": dist_pct,
            "distance_to_stop_usd": round(last - pos["stop_price"], 2),
            "risk_amount": round(pos["risk_amount"], 2),
            "risk_pct": pos["risk_pct_of_equity"],
            "entry_reason": pos["entry_reason"],
        })

    trades = state["trades"]
    recent_trades = []
    for t in reversed(trades[-15:]):
        recent_trades.append({
            "pair": t["pair"],
            "qty": t["qty"],
            "entry_price": t["entry_price"],
            "entry_time": t["entry_time"],
            "exit_price": t["exit_price"],
            "exit_time": t["exit_time"],
            "exit_kind": t["exit_kind"],
            "exit_reason": t["exit_reason"],
            "entry_reason": t["entry_reason"],
            "pnl": round(t["pnl"], 2),
            "pnl_pct": t["pnl_pct"],
            "fees": round(t["fees"], 2),
        })

    wins = sum(1 for t in trades if t["pnl"] > 0)
    market = []
    for pair in PAIRS:
        info = state.get("market", {}).get(pair)
        if info:
            market.append(dict(info, pair=pair))

    curve = [{"t": pt["t"], "e": pt["e"]} for pt in _downsample(state.get("equity_curve", []))]
    paused = bool(state.get("paused")) or os.path.exists(paths.paused_file)
    drawdown_now = ((state["peak_equity"] - equity) / state["peak_equity"] * 100.0) if state["peak_equity"] > 0 else 0.0

    return {
        "generated_at": iso(now),
        "heartbeat_ts": int(heartbeat_ts if heartbeat_ts is not None else now.timestamp()),
        "paper_only": True,
        "paused": paused,
        "paused_reason": state.get("paused_reason", ""),
        "starting_balance": start,
        "equity": round(equity, 2),
        "cash": round(state["cash"], 2),
        "positions_value": round(pos_value, 2),
        "pnl": round(equity - start, 2),
        "pnl_pct": ((equity - start) / start * 100.0) if start else 0.0,
        "fees_paid": round(state["fees_paid"], 2),
        "realized_pnl": round(state["realized_pnl"], 2),
        "peak_equity": round(state["peak_equity"], 2),
        "max_drawdown_pct": state["max_drawdown_pct"],
        "drawdown_now_pct": drawdown_now,
        "drawdown_limit_pct": MAX_TOTAL_DRAWDOWN_PCT,
        "entries_blocked_by_drawdown": max(state["max_drawdown_pct"], drawdown_now) >= MAX_TOTAL_DRAWDOWN_PCT,
        "open_positions": open_positions,
        "recent_trades": recent_trades,
        "curve": curve,
        "market": market,
        "recent_log": tail_jsonl(paths.log, LOG_TAIL),
        "last_check": state.get("last_check"),
        "stats": {
            "closed_trades": len(trades),
            "wins": wins,
            "losses": len(trades) - wins,
            "win_rate_pct": (wins / len(trades) * 100.0) if trades else None,
        },
        "rules": {"version": RULES_VERSION, "name": RULES_NAME},
        "settings": {
            "pairs": PAIRS,
            "candle_minutes": CANDLE_INTERVAL,
            "risk_pct": 1.0,
            "stop_pct": round(STOP_PCT * 100.0, 2),
            "ma_period": MA_PERIOD,
            "breakout": BREAKOUT_LOOKBACK,
        },
    }


def write_dashboard(state, now, paths, heartbeat_ts=None):
    doc = build_dashboard(state, now, paths, heartbeat_ts)
    _write_json_atomic(paths.dashboard, doc, only_if_changed=True)
    return doc


def _close(state, pair, price, now_iso, kind, reason, rec, candle_time=None, extra=None):
    trade, msg = ledger.close_position(state, pair, price, now_iso, kind, reason)
    if trade:
        rec.add(pair, "trade", "SELL", reason, price=price, qty=trade["qty"], pnl=round(trade["pnl"], 2),
                exit_kind=kind, stop=round(trade["stop_price"], 2), candle_time=candle_time, **(extra or {}))
    else:
        rec.add(pair, "error", "ERROR", msg)
    return trade


def _process_pair(state, pair, client, rec, now_iso, ts, prices):
    # --- live price (Ticker) -------------------------------------------------
    try:
        price = client.price(pair)
    except KrakenError as exc:
        rec.add(pair, "error", "ERROR",
                f"Could not get the live price from Kraken after retries ({exc}). No exit or entry check for {pair} this run. Next run will try again.")
        return
    prices[pair] = price

    # --- candles (OHLC, 4h, closed only) --------------------------------------
    try:
        candles = client.candles(pair)
    except KrakenError as exc:
        rec.add(pair, "error", "ERROR", f"Could not get 4h candles from Kraken after retries ({exc}).")
        candles = None

    pos = state["positions"].get(pair)

    if candles is not None:
        last = candles[-1]
        candle_time = iso_from_ts(last["t"])
        exit_chk = evaluate_exit(candles)
        entry_chk = evaluate_entry(candles)
        state.setdefault("market", {})[pair] = {
            "price": price,
            "candle_time": candle_time,
            "close": last["c"],
            "ma": entry_chk.get("ma"),
            "prior_high": entry_chk.get("prior_high"),
            "above_ma": entry_chk.get("above_ma"),
            "fresh_high": entry_chk.get("fresh_high"),
            "ma_rising": entry_chk.get("ma_rising"),
            "as_of": now_iso,
        }
        rec.add(pair, "check", "CANDLE",
                f"Latest closed 4h candle ({candle_time}) closed at ${fmt_price(last['c'])}. Live price ${fmt_price(price)}.",
                candle_time=candle_time)
    else:
        last = None
        candle_time = None
        exit_chk = None
        entry_chk = None

    # --- 1) manage an open position: exits are checked on EVERY run ----------
    if pos:
        stop = pos["stop_price"]
        dist = distance_to_stop_pct(price, stop)
        if price <= stop:
            reason = (f"STOP HIT: live price ${fmt_price(price)} fell to or below the hard stop ${fmt_price(stop)}. "
                      f"Sold at market to keep the loss near 1% of equity.")
            _close(state, pair, price, now_iso, "stop", reason, rec, candle_time)
            pos = None
        elif exit_chk is not None and exit_chk["broken"]:
            reason = f"TREND BREAK EXIT: {exit_chk['reason']} Sold at market at ${fmt_price(price)}."
            _close(state, pair, price, now_iso, "trend_break", reason, rec, candle_time)
            pos = None
        elif exit_chk is not None:
            rec.add(pair, "check", "HOLD",
                    f"Open position: {pos['qty']} {pair} bought at ${fmt_price(pos['entry_price'])}. Hard stop ${fmt_price(stop)} "
                    f"is {dist:.2f}% below the live price ${fmt_price(price)}. {exit_chk['reason']} No exit: price is above the stop and the trend is intact.")
        else:
            rec.add(pair, "check", "HOLD",
                    f"Open position: hard stop ${fmt_price(stop)} is {dist:.2f}% below the live price ${fmt_price(price)}. "
                    f"Price is above the stop, so no stop exit. Trend check waits for candle data (API problem this run).")

    # --- 2) entry check: only on a NEW closed 4h candle ----------------------
    if last is None:
        rec.add(pair, "skip", "SKIP", "No candle data this run, so entry rules cannot be checked. Will retry next run (15 minutes).")
        return

    rec.add(pair, "check", "SIGNAL", entry_chk["reason"], candle_time=candle_time,
            close=last["c"], ma=entry_chk.get("ma"), prior_high=entry_chk.get("prior_high"))

    if state["last_processed_candle"].get(pair) == last["t"]:
        rec.add(pair, "skip", "SKIP",
                f"No new closed 4h candle since the last check (last closed: {candle_time}). Each candle is evaluated once, so a rerun cannot repeat a trade.")
        return
    state["last_processed_candle"][pair] = last["t"]

    if pos:
        rec.add(pair, "skip", "SKIP", f"Already in a position in {pair}. One position per pair, so no new buy.")
        return

    if not entry_chk["ok"]:
        return  # the SIGNAL check above already explains why not

    # Drawdown kill switch: stop new entries after a deep fall.
    eq = ledger.current_equity(state, prices)
    peak = state["peak_equity"]
    dd_now = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
    worst_dd = max(state["max_drawdown_pct"], dd_now)
    if worst_dd >= MAX_TOTAL_DRAWDOWN_PCT:
        rec.add(pair, "skip", "SKIP",
                f"BUY signal ignored: account drawdown {worst_dd:.2f}% has reached the {MAX_TOTAL_DRAWDOWN_PCT:.0f}% kill switch. "
                f"No new entries until the owner reviews and resets it.")
        return

    pos_new, msg = ledger.open_position(state, pair, price, now_iso, last["t"], entry_chk["reason"])
    if not pos_new:
        rec.add(pair, "skip", "SKIP", f"BUY signal for {pair} not filled: {msg}")
        return

    reason = (f"BUY {pos_new['qty']} {pair} at ${fmt_price(price)}. {entry_chk['reason']} "
              f"Hard stop at ${fmt_price(pos_new['stop_price'])} ({STOP_PCT * 100:g}% below entry). "
              f"Risk ${pos_new['risk_amount']:,.2f} = {pos_new['risk_pct_of_equity']:.2f}% of equity ${pos_new['equity_at_entry']:,.2f}. "
              f"Exit when the stop is hit or a 4h candle closes below the {MA_PERIOD}-bar average.")
    rec.add(pair, "trade", "BUY", reason, price=price, qty=pos_new["qty"], stop=round(pos_new["stop_price"], 2),
            risk=round(pos_new["risk_amount"], 2), fee=round(pos_new["entry_fee"], 2), candle_time=candle_time,
            equity_after=round(ledger.current_equity(state, prices), 2))


def run_once(client=None, paths=None, now=None):
    """Run one full check. Never raises because of a bad API response."""
    client = client or KrakenClient()
    paths = paths or Paths()
    now = now or utcnow()
    now_iso = iso(now)
    ts = int(now.timestamp())
    _ensure_dirs(paths)

    state = load_state(paths.state, now_iso)
    rec = Recorder(now_iso, now)
    rec.add("ALL", "system", "START",
            f"Paper check started {now_iso} UTC. PAPER ONLY: no real orders, no keys. Pairs: {', '.join(PAIRS)}. Candles: {CANDLE_INTERVAL} minutes. Rules: {RULES_NAME}.")

    state, reset = migrate_rules(paths.state, state, now_iso, ts)
    if reset:
        rec.add("ALL", "system", "RESET",
                f"Rules changed from version {reset['from_version']} to {reset['to_version']} ({RULES_NAME}). "
                f"The old paper account (equity ${reset['old_equity']:,.2f}, {reset['old_trades']} closed trades, "
                f"open positions: {', '.join(reset['old_positions']) or 'none'}) was archived to {reset['archive_file']}. "
                f"A fresh paper account starts now with ${STARTING_BALANCE:,.0f}. Old log lines stay in the log.",
                archive_file=reset["archive_file"], old_positions=reset["old_positions"])
        save_state(paths.state, state)

    paused = bool(state.get("paused")) or os.path.exists(paths.paused_file)
    if paused:
        state["paused"] = True
        why = state.get("paused_reason") or "data/PAUSED file is present"
        rec.add("ALL", "system", "PAUSED",
                f"Kill switch is ON ({why}). No trades and no market checks in this run. Resume with the 'resume' workflow action or by deleting data/PAUSED.")
        save_state(paths.state, state)
        rec.append_to(paths.log)
        write_dashboard(state, now, paths, heartbeat_ts=ts)
        return rec.records

    prices = {}
    for pair in PAIRS:
        _process_pair(state, pair, client, rec, now_iso, ts, prices)

    equity = ledger.mark(state, now_iso, ts, prices)
    errors = [r for r in rec.records if r["kind"] == "error"]
    state["last_check"] = {"time": now_iso, "ts": ts, "ok": not errors, "errors": [r["reason"] for r in errors]}
    rec.add("ALL", "system", "DONE",
            f"Check finished. Equity ${equity:,.2f} (cash ${state['cash']:,.2f}, positions ${ledger.position_value(state, prices):,.2f}). "
            f"Open positions: {len(state['positions'])}. API errors: {len(errors)}.")
    save_state(paths.state, state)
    rec.append_to(paths.log)
    write_dashboard(state, now, paths, heartbeat_ts=ts)
    return rec.records


def set_pause(paths, paused, reason="", now=None):
    """Turn the kill switch on or off and write the log line."""
    paths = paths or Paths()
    now = now or utcnow()
    now_iso = iso(now)
    _ensure_dirs(paths)
    state = load_state(paths.state, now_iso)
    rec = Recorder(now_iso, now)
    if paused:
        state["paused"] = True
        state["paused_reason"] = reason or "Paused by owner"
        with open(paths.paused_file, "w", encoding="utf-8") as fh:
            fh.write(state["paused_reason"] + "\n")
        rec.add("ALL", "system", "PAUSE", f"KILL SWITCH ON: {state['paused_reason']}. No new trades and no market checks until resume.")
    else:
        state["paused"] = False
        state["paused_reason"] = ""
        if os.path.exists(paths.paused_file):
            os.remove(paths.paused_file)
        rec.add("ALL", "system", "RESUME", "Kill switch OFF. Normal paper checks resume on the next run.")
    save_state(paths.state, state)
    rec.append_to(paths.log)
    write_dashboard(state, now, paths, heartbeat_ts=int(now.timestamp()))
    return rec.records


def main(argv=None):
    parser = argparse.ArgumentParser(description="Kraken paper-trading bot (paper only)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--pause", action="store_true", help="turn the kill switch on")
    group.add_argument("--resume", action="store_true", help="turn the kill switch off")
    parser.add_argument("--reason", default="", help="reason shown on the dashboard when pausing")
    args = parser.parse_args(argv)

    if args.pause:
        records = set_pause(None, True, args.reason or "Paused by owner")
    elif args.resume:
        records = set_pause(None, False)
    else:
        records = run_once()

    for r in records:
        print(f"[{r['ts']}] {r['pair']:<8} {r['kind'].upper():<7} {r['action']:<7} {r['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
