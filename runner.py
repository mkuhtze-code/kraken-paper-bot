"""One paper-trading check for every bot in data/bots.json.

Usage:
  python runner.py                              tick every enabled bot
  python runner.py --pause --reason "..."       global kill switch ON (all bots)
  python runner.py --resume                     global kill switch OFF
  python runner.py --pause --bot crypto-xrp     pause one bot (per-bot switch)
  python runner.py --resume --bot crypto-xrp    resume one bot
  python runner.py --add ...                    (see docs/PLATFORM.md; or edit data/bots.json)

PAPER ONLY. This file never sends an order and holds no exchange or broker
keys. Each bot has its own state file (data/bots/<id>/state.json), its own
trade log (data/bots/<id>/log.jsonl) and its own equity history (inside its
state). Bots never share cash or positions.

News and AI notes are logged and shown on the dashboard. They NEVER change a
buy or sell decision.
"""

import argparse
import datetime as dt
import json
import math
import os
import shutil
import sys
import time

import ai as ai_module
import brain as brain_module
import config
import challenge as challenge_module
import daytrade
import fees as fees_module
import ledger
import brackets as brackets_module
import pool as pool_module
import portfolio
import news as news_module
import notify
import registry as registry_module
import saved_profiles as saved_profiles_module
import rules
import scorecard
import strategies as strategies_module
from ai import GeminiAI
from config import (AI_MAX_HEADLINES_PER_CALL, BOTS_DIR, DASHBOARD_PATH, FEE_SOURCE, FUNDING_RATE_ANNUAL,
                    LEGACY_BOT_ID, LEGACY_LOG, LEGACY_STATE, LEVERAGE_CAP_DEFAULT, LEVERAGE_MAX, LEVERAGE_WARN,
                    LIQ_GAP, RISK_USD_DEFAULT, SHORT_BORROW_RATE_DAILY, SLIPPAGE, SLIPPAGE_BY_SYMBOL_BPS, SLIPPAGE_SOURCE,
                    TAKER_FEE, MAKER_FEE, MAKER_FILL_CANDLES,
                    MAX_TOTAL_DRAWDOWN_PCT,
                    NEWS_MAX_ITEMS_STORED, NEWS_MIN_MINUTES_BETWEEN_FETCHES, PAUSED_FILE,
                    REGISTRY_PATH, RULES_NAME, RULES_VERSION, STARTING_BALANCE,
                    WAKE_GAP_MINUTES)
from data_sources import SourceError, get_source
from kraken_api import KrakenError
from profiles import get_profile, stop_description

ROOT = os.path.dirname(os.path.abspath(__file__))
LOG_TAIL = 10
DAILY_MARKETS = ("stock", "forex")


class Paths:
    """Where everything lives. Tests pass a temporary root folder."""

    def __init__(self, root=ROOT):
        self.root = root
        self.registry = os.path.join(root, REGISTRY_PATH)
        self.bots_dir = os.path.join(root, BOTS_DIR)
        self.paused_file = os.path.join(root, PAUSED_FILE)
        self.dashboard = os.path.join(root, DASHBOARD_PATH)
        self.auto_pause_log = os.path.join(root, "data", "auto_pause_log.jsonl")
        self.alert_store = os.path.join(root, "data", "alerts.json")
        self.pool = os.path.join(root, "data", "pool.json")
        self.portfolio = os.path.join(root, "data", "portfolio.json")
        self.saved_profiles = os.path.join(root, "data", "saved_profiles.json")
        self.deleted_dir = os.path.join(root, "data", "deleted")
        self.legacy_state = os.path.join(root, LEGACY_STATE)
        self.legacy_log = os.path.join(root, LEGACY_LOG)

    def bot_dir(self, bid):
        return os.path.join(self.bots_dir, bid)

    def bot_state(self, bid):
        return os.path.join(self.bot_dir(bid), "state.json")

    def bot_log(self, bid):
        return os.path.join(self.bot_dir(bid), "log.jsonl")

    def bot_news(self, bid):
        return os.path.join(self.bot_dir(bid), "news.json")

    def bot_paused(self, bid):
        return os.path.join(self.bot_dir(bid), "PAUSED")

    def bot_brain_log(self, bid):
        return os.path.join(self.bot_dir(bid), "brain_log.jsonl")


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_from_ts(ts):
    return iso(dt.datetime.fromtimestamp(ts, dt.timezone.utc))


def day_str(ts):
    return time.strftime("%Y-%m-%d", time.gmtime(ts))


def tf_label(profile):
    """Short candle timeframe label: 15m, 1h, 4h or 1d."""
    return profile.get("timeframe") or {15: "15m", 60: "1h", 240: "4h", 1440: "1d"}.get(
        int(profile.get("candle_minutes", 240)), f"{profile.get('candle_minutes')}m")


def _iso_ts(text):
    """Epoch seconds for an ISO UTC stamp (0 if missing or bad)."""
    if not text:
        return 0
    try:
        when = dt.datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        return int(when.timestamp())
    except ValueError:
        return 0


def price_text(bot, value):
    """Plain price text: forex gets 5 decimals and no dollar sign."""
    if bot.get("market") == "forex":
        return f"{value:.5f}"
    return "$" + rules.fmt_price(value)


def _write_json_atomic(path, data, only_if_changed=False):
    text = json.dumps(data, indent=1, sort_keys=False) + "\n"
    if only_if_changed and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                if fh.read() == text:
                    return
        except OSError:
            pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def load_state(path, now_iso, starting_balance=STARTING_BALANCE):
    state = _read_json(path)
    if isinstance(state, dict):
        defaults = ledger.new_state(state.get("created_at", now_iso), state.get("starting_balance", starting_balance))
        for key, value in defaults.items():
            state.setdefault(key, value)
        for key in ("pending", "pending_entry", "pending_exit", "last_processed_candle", "positions"):
            if not isinstance(state.get(key), dict):
                state[key] = {}
        return state
    return ledger.new_state(now_iso, starting_balance)


def save_state(path, state):
    _write_json_atomic(path, state)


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


class Recorder:
    """Collects the log records of one run (written to each bot's log)."""

    def __init__(self, bot_id, now):
        self.bot_id = bot_id
        self.now = now
        self.records = []

    def add(self, pair, kind, action, reason, **extra):
        rec = {"ts": iso(self.now), "run": iso(self.now), "bot": self.bot_id,
               "pair": pair, "kind": kind, "action": action, "reason": reason}
        rec.update(extra)
        self.records.append(rec)
        return rec

    def append_to(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            for rec in self.records:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def append_auto_pause(path, record):
    """Add one record to the small auto-pause log (time, bot, rule, numbers)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_auto_pauses(path, limit=20):
    """Recent records from the auto-pause log, newest last (never raises)."""
    if not os.path.exists(path):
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


def _alert_store(paths):
    return os.path.join(paths.root, "data", "alerts.json") if paths is not None else None


def _send_alert(message, paths):
    """Send one alert through notify.py. Never raises into a tick."""
    try:
        return notify.send(message, store=_alert_store(paths))
    except Exception:  # noqa: BLE001 - alerts must never break a trade
        return False


def _notify_records(records, bot, paths):
    """Owner alerts for entries, closed trades, stop hits and tick errors."""
    try:
        name = bot.get("name") or bot.get("id") or "Paper bot"
        error_detail = ""
        for r in records:
            kind = r.get("kind")
            action = r.get("action")
            if kind == "trade" and "exit_kind" in r:
                msg = notify.format_close(name, r.get("pair", "?"), r.get("side", "long"),
                                          r.get("pnl", 0.0), r.get("exit_kind", ""),
                                          price=r.get("price"))
                _send_alert(msg, paths)
            elif kind == "trade" and action in ("BUY", "SHORT"):
                msg = notify.format_entry(name, r.get("pair", "?"), r.get("side", action),
                                          qty=r.get("qty"), price=r.get("price"),
                                          notional=(float(r.get("qty") or 0) * float(r.get("price") or 0)
                                                    if r.get("qty") and r.get("price") else None))
                _send_alert(msg, paths)
            elif kind == "error" and not error_detail:
                error_detail = r.get("reason") or "tick error"
        if error_detail:
            _send_alert(notify.format_error(name, error_detail), paths)
    except Exception:  # noqa: BLE001
        pass


def migrate_legacy_account(paths, bot_id):
    """Bot 1 takes over the old single-bot account (state + log), history intact.

    The old bot kept data/state.json and data/log.jsonl. On the first run of
    bot 1 those two files are COPIED (not moved) into data/bots/crypto-btc-eth/
    if that folder has no state yet. Balance, trades, equity curve and the
    whole log are kept exactly. The old files stay as a frozen record.
    """
    if bot_id != LEGACY_BOT_ID:
        return False
    if os.path.exists(paths.bot_state(bot_id)) or not os.path.exists(paths.legacy_state):
        return False
    os.makedirs(paths.bot_dir(bot_id), exist_ok=True)
    shutil.copy2(paths.legacy_state, paths.bot_state(bot_id))
    if os.path.exists(paths.legacy_log):
        shutil.copy2(paths.legacy_log, paths.bot_log(bot_id))
    return True


def migrate_rules(state, paths, bot_id, profile, now_iso, ts):
    """If a bot's saved rules version is older, archive and reset that bot only."""
    old_version = state.get("rules_version", RULES_VERSION)
    if old_version == RULES_VERSION:
        return state, None
    archive_dir = os.path.join(paths.bot_dir(bot_id), "archive")
    os.makedirs(archive_dir, exist_ok=True)
    archive_path = os.path.join(archive_dir, f"state_rules_v{old_version}_to_v{RULES_VERSION}_{ts}.json")
    _write_json_atomic(archive_path, state)
    info = {"from": old_version, "to": RULES_VERSION,
            "archive": os.path.relpath(archive_path, paths.root),
            "old_equity": round(ledger.current_equity(state), 2),
            "old_positions": list(state.get("positions", {}).keys())}
    fresh = ledger.new_state(now_iso, state.get("starting_balance", STARTING_BALANCE))
    fresh["profile"] = profile["name"]
    return fresh, info


def _bot_paused(bot, paths):
    return bool(bot.get("paused")) or os.path.exists(paths.bot_paused(bot["id"]))


def _fee_rates(bot):
    """(maker_fee, taker_fee) for the exchange the bot's prices come from."""
    m = fees_module.fee_model_for(bot.get("data_source"))
    return float(m["maker_fee"]), float(m["taker_fee"])


def _eff_slippage_mode(bot):
    """Effective slippage mode: crypto bots default to measured per-symbol slippage."""
    raw = bot.get("slippage_mode")
    if raw:
        return str(raw).strip().lower()
    if bot.get("market") == "crypto" and not bot.get("scorecard_exempt"):
        return "measured"
    return "none"


# UTC sessions copied from tools/edge_hunt.py, applied to the closed 1h signal
# bar's close time (bar start + 3600 seconds). Start hour inclusive, end hour
# exclusive. tests/test_challenge_restart.py proves this stays identical.
SESSIONS = {
    "all_day": None,
    "asia_00_08": (0, 8),
    "europe_08_16": (8, 16),
    "us_16_24": (16, 24),
    "us_open_13_21": (13, 21),
}

CHALLENGE_RULE_LINE = (
    "1h breakout across BTC, ETH, XRP and SOL, Europe session 08:00-16:00 UTC, "
    "3 x ATR(14) stop, break-even after +1R"
)
CHALLENGE_OLD_RUN = {
    "label": "Old run (archived, not counted): 4h BTC rule, 2 closed trades + owner-closed long",
    "href": "archive/challenge-50-to-1000-20270102.html",
    "closed_trades": 2,
    "owner_closed_long": {"exit_time": "2027-01-02T14:53:38Z", "pnl": -0.93},
}


def _session_allows(signal_close_ts, session):
    """True when the closed signal bar's close time is in the UTC session."""
    if session in (None, "all_day"):
        return True
    if session not in SESSIONS:
        raise ValueError("unknown session: %r" % (session,))
    hours = SESSIONS[session]
    if hours is None:
        return True
    hour = int(int(signal_close_ts) // 3600) % 24
    return hours[0] <= hour < hours[1]


def _session_label(session):
    hours = SESSIONS.get(session)
    if not hours:
        return "all day"
    return f"{hours[0]:02d}:00-{hours[1]:02d}:00 UTC"


def _is_challenge(bot):
    """True for a bot in a tracked challenge (the 30-day run)."""
    return isinstance(bot.get("challenge"), dict) and bool(bot["challenge"].get("start_date"))


def _attach_pool(bot, paths):
    """Attach the bot's pool slice to the working bot dict (ephemeral, not saved)."""
    doc = pool_module.load_pool(getattr(paths, "pool", ""))
    if doc is None:
        bot["_pool_doc"] = None
        bot["_pool_slice_amount"] = None
        bot["_pool_free_cash"] = None
        return None
    summ = pool_module.summary(doc)
    bot["_pool_doc"] = doc
    bot["_pool_summary"] = summ
    if pool_module.is_pool_member(bot):
        bot["_pool_slice_amount"] = float(summ["allocations"].get(bot["id"], 0.0))
        bot["_pool_free_cash"] = float(summ["free_cash"])
    else:
        bot["_pool_slice_amount"] = None
        bot["_pool_free_cash"] = None
    return summ


def _pool_capital(bot, state, prices=None):
    """(equity, available cash, slice) for a pool bot; None for legacy/challenge."""
    if not pool_module.is_pool_member(bot):
        return None
    if bot.get("_pool_slice_amount") is None:
        return None
    slice_amt = float(bot.get("_pool_slice_amount") or 0.0)
    equity, cash = pool_module.bot_capital(slice_amt, state, prices or {})
    return equity, cash, slice_amt


def _portfolio_state(paths):
    path = getattr(paths, "portfolio", None) or os.path.join(paths.root, "data", "portfolio.json")
    return portfolio.load_state(path)


def _portfolio_snapshot(paths, bots_reg, now, state_doc=None, current_bot_id=None,
                        current_state=None, current_prices=None):
    """One shared exposure snapshot for the guard, dashboard and kill switch."""
    bots = bots_reg.get("bots", []) if isinstance(bots_reg, dict) else list(bots_reg or [])
    state_doc = state_doc or _portfolio_state(paths)
    now_iso = iso(now) if isinstance(now, dt.datetime) else str(now)
    states = {}
    prices_by_bot = {}
    for bot in bots:
        bid = bot["id"]
        if bid == current_bot_id and current_state is not None:
            st = current_state
        else:
            st = load_state(paths.bot_state(bid), now_iso, bot.get("wallet", STARTING_BALANCE))
        states[bid] = st
        if bid == current_bot_id and current_prices:
            prices_by_bot[bid] = dict(current_prices)
    return portfolio.build_snapshot(pool_module.load_pool(getattr(paths, "pool", "")), bots, states,
                                    prices_by_bot=prices_by_bot, state_doc=state_doc, now=now)


def _portfolio_guard_entry(state, bot, symbol, price, kwargs):
    """Check a new entry against the pool limits. Returns (ok, reason)."""
    ctxp = bot.get("_portfolio_ctx")
    if not ctxp or bot.get("_pool_doc") is None or not pool_module.is_pool_member(bot):
        return True, ""
    paths = ctxp.get("paths")
    if paths is None:
        return True, ""
    now = ctxp.get("now")
    state_doc = _portfolio_state(paths)
    if state_doc["kill_switch"].get("active"):
        # Already paused by the pool kill switch: no new entries at all.
        return False, "Pool kill switch is ON: all bots are paused until the owner resets it from the control panel."
    merged = dict(ctxp.get("prices") or {})
    merged[symbol] = price
    try:
        bots_reg = registry_module.load_registry(paths.registry)
        snap = _portfolio_snapshot(paths, bots_reg, now, state_doc=state_doc, current_bot_id=bot["id"],
                                   current_state=state, current_prices=merged)
    except Exception:  # noqa: BLE001 - never break a trade on a risk snapshot error
        return True, ""
    try:
        calc = ledger.calc_trade(
            kwargs.get("capital_equity", ledger.current_equity(state)),
            kwargs.get("capital_cash", state.get("cash", 0.0)),
            price, kwargs.get("stop"), fee_rate=kwargs.get("fee_rate", TAKER_FEE),
            side=kwargs.get("side", "long"), leverage=kwargs.get("leverage", 1.0),
            leverage_max=kwargs.get("leverage_max"), risk_mode=kwargs.get("risk_mode", "pct"),
            risk_value=(kwargs.get("risk_value") if kwargs.get("risk_value") is not None else kwargs.get("risk_pct")),
            exit_slippage=kwargs.get("exit_slippage", 0.0), exit_fee_rate=kwargs.get("exit_fee_rate"),
            pair=symbol)
    except Exception:  # noqa: BLE001 - let ledger refuse it normally
        calc = None
    if not calc or calc.get("skip"):
        return True, ""
    result = portfolio.check_entry(snap, bot, symbol, kwargs.get("side", "long"), price, kwargs.get("stop"),
                                    calc.get("qty"), calc.get("notional"), state_doc)
    if result["ok"]:
        return True, ""
    reason = result["reason"]
    entry = {
        "time": iso(now) if isinstance(now, dt.datetime) else str(now),
        "bot_id": bot.get("id"), "bot_name": bot.get("name") or bot.get("id"),
        "pair": symbol, "side": kwargs.get("side", "long"),
        "reason": reason, "pool_equity": snap.get("pool_equity"),
        "would_risk_usd": round(float(calc.get("qty") or 0.0) * abs(float(price) - float(kwargs.get("stop") or 0.0)), 2),
        "would_notional_usd": round(float(calc.get("notional") or 0.0), 2),
        "open_risk_usd": snap.get("open_risk_usd"),
        "gross_notional_usd": snap.get("gross_notional_usd"),
        "crypto_group_count": snap.get("crypto_group_count"),
        "limits": snap.get("limits"),
    }
    try:
        portfolio.record_blocked(paths.portfolio, entry, now=now)
    except Exception:  # noqa: BLE001 - a log write must not break the tick
        pass
    rec = ctxp.get("rec")
    if rec is not None:
        rec.add(symbol, "skip", "POOL_BLOCK", reason, guard="portfolio",
                bot_id=bot.get("id"), bot_name=bot.get("name") or bot.get("id"),
                side=entry["side"], pool_equity=snap.get("pool_equity"),
                open_risk_usd=snap.get("open_risk_usd"), would_risk_usd=entry["would_risk_usd"],
                gross_notional_usd=snap.get("gross_notional_usd"),
                would_notional_usd=entry["would_notional_usd"],
                crypto_group_count=snap.get("crypto_group_count"))
    return False, reason


def _open_bot_position(state, bot, symbol, price, time_iso, candle_ts, reason, **kwargs):
    """Open one position with the bot's shared calculator and pool slice cap."""
    ctx = _pool_capital(bot, state)
    if ctx is not None:
        eq, cash, slice_amt = ctx
        if eq <= 0 or cash <= 0:
            return None, (f"Refused: this bot's pool slice (${slice_amt:,.2f}) is used up or lost. "
                          f"Slice equity ${eq:,.2f}, slice cash ${cash:,.2f}. It sits idle until the owner "
                          f"adds more slice on the dashboard.")
        kwargs["capital_equity"] = eq
        kwargs["capital_cash"] = cash
        kwargs["pool_slice"] = slice_amt
    ok, why = _portfolio_guard_entry(state, bot, symbol, price, kwargs)
    if not ok:
        return None, f"Refused by pool guard: {why}"
    return ledger.open_position(state, symbol, price, time_iso, candle_ts, reason, **kwargs)


def _close(state, pair, price, now_iso, kind, reason, rec, candle_time=None,
           slippage_usd=0.0, slippage_bps=None, bot=None, apply_slippage=True,
           slippage_note=True, exit_fill_rule=None):
    """Close a position. With `bot`, the bot's fee model and measured slippage apply."""
    pos_before = state["positions"].get(pair) or {}
    if pos_before:
        if exit_fill_rule is None:
            exit_fill_rule = ("next_open" if kind in ("trend_break", "volume_exit", "pinbar_exit", "filter_flip")
                              else "same_candle")
        pos_before["exit_fill_rule"] = exit_fill_rule
    # A pending exit belongs to the position that just closed. Never carry it
    # to a later position or try to fill it twice.
    pexits = state.get("pending_exit")
    if isinstance(pexits, dict):
        pexits.pop(pair, None)
    side = pos_before.get("side", "long")
    fee_rate = TAKER_FEE
    if bot is not None:
        fee_rate = _fee_rates(bot)[1]
        slip = _slip_rate(bot, pair)
        slip_bps = round(slip * 10000.0, 3) if slip else 0.0
        if slip and apply_slippage:
            fill = price * (1.0 - slip) if side == "long" else price * (1.0 + slip)
            slip_usd = pos_before.get("qty", 0.0) * fill * slip
            if slippage_note:
                reason = (f"{reason} Exit fill {price_text(bot, fill)} includes measured slippage "
                          f"{slip_bps:g} bps (${slip_usd:,.2f}).")
            price = fill
            slippage_usd = slip_usd
    trade, msg = ledger.close_position(state, pair, price, now_iso, kind, reason,
                                       fee_rate=fee_rate, slippage_usd=slippage_usd,
                                       slippage_bps=slippage_bps)
    if trade:
        action = "LIQUIDATION" if kind == "liquidation" else ("SELL" if side == "long" else "BUY")
        rec.add(pair, "trade", action, reason, price=price, qty=trade["qty"], pnl=round(trade["pnl"], 2),
                exit_kind=kind, stop=round(trade["stop_price"], 2), candle_time=candle_time,
                side=side, leverage=trade.get("leverage", 1.0),
                liquidation_price=trade.get("liquidation_price"), fees=round(trade.get("fees", 0.0), 2),
                slippage=round(trade.get("slippage_usd", 0.0), 2), slippage_bps=trade.get("slippage_bps"),
                funding=round(trade.get("funding", 0.0), 2),
                borrow=round(trade.get("borrow", 0.0), 2))
    else:
        rec.add(pair, "error", "ERROR", msg)
    return trade


def _leverage(bot):
    try:
        return max(1.0, float(bot.get("leverage") or 1.0))
    except (TypeError, ValueError):
        return 1.0


def _leverage_max(bot):
    try:
        v = float(bot.get("leverage_max") or min(LEVERAGE_CAP_DEFAULT, LEVERAGE_MAX))
    except (TypeError, ValueError):
        v = min(LEVERAGE_CAP_DEFAULT, LEVERAGE_MAX)
    return max(_leverage(bot), min(v, LEVERAGE_MAX))


def _risk_args(bot, profile):
    """(risk_mode, risk_value) for this bot. Old bots keep 1% of equity."""
    mode = str(bot.get("risk_mode") or "pct").lower()
    value = bot.get("risk_value")
    if value is None:
        value = profile["risk_pct"] if mode == "pct" else RISK_USD_DEFAULT
    try:
        return mode, float(value)
    except (TypeError, ValueError):
        return "pct", float(profile["risk_pct"])


def _drawdown_limit(bot):
    """Per-bot drawdown pause percent; old bots keep the 25% default."""
    return config.drawdown_pause_pct_for_bot(bot)


def _kill_pct(bot):
    """Fraction of starting equity that triggers the hard kill rule (None = off)."""
    raw = bot.get("equity_kill_pct")
    if raw is None:
        return None
    try:
        pct = float(raw)
    except (TypeError, ValueError):
        return None
    return pct if 0 < pct < 1 else None


def _kill_start_equity(bot, state):
    ch = bot.get("challenge") if isinstance(bot.get("challenge"), dict) else {}
    if ch.get("start_balance") is not None:
        return float(ch["start_balance"])
    return float(state.get("starting_balance") or bot.get("wallet") or 0.0)


def _kill_info(bot, state, prices=None):
    """(triggered, reason, floor, start, pct) for this bot's hard kill rule."""
    pct = _kill_pct(bot)
    if pct is None:
        return False, "", None, None, None
    start = _kill_start_equity(bot, state)
    floor = start * (1.0 - pct)
    eq = ledger.current_equity(state, prices or {})
    triggered = bool(state.get("kill_triggered"))
    reason = state.get("kill_reason") or ""
    if start > 0 and (triggered or eq <= floor + 1e-9):
        if not reason:
            reason = (f"KILL RULE: equity ${eq:,.2f} touched the ${floor:,.2f} floor "
                      f"({pct * 100:g}% below the ${start:,.2f} starting equity). "
                      f"The run is stopped and marked dead.")
        return True, reason, floor, start, pct
    return False, "", floor, start, pct


def _kill_blocks(bot, state, prices, rec, symbol, now_iso, what="Entry"):
    """True when the hard kill rule blocks a new entry; latches and logs once."""
    killed, reason, _floor, _start, _pct = _kill_info(bot, state, prices)
    if not killed:
        return False
    if not state.get("kill_triggered"):
        state["kill_triggered"] = True
        state["kill_reason"] = reason
        state["kill_at"] = now_iso
        state["dead"] = True
        rec.add("ALL", "system", "KILL_RULE", reason)
    rec.add(symbol, "skip", "SKIP",
            f"{what} signal ignored: {reason}")
    return True


def _enforce_kill_floor(bot, state, prices, now_iso, ts, rec, paths=None):
    """Stop the run and mark it dead when equity touches the hard kill floor."""
    killed, reason, _floor, _start, _pct = _kill_info(bot, state, prices)
    if not killed:
        return False
    if not state.get("kill_triggered"):
        state["kill_triggered"] = True
        state["kill_reason"] = reason
        state["kill_at"] = now_iso
        rec.add("ALL", "system", "KILL_RULE", reason)
    state["dead"] = True
    if not state.get("stopped"):
        _set_stopped(state, bot, now_iso, ts, "kill_floor", reason, rec, paths=paths)
    return True


def _maybe_arm_break_even(pos, profile, price, bot, symbol, now_iso, rec):
    """Live break-even after +R: move the stop to cover both fees, never looser."""
    be_r = profile.get("break_even_after_r")
    if not be_r:
        return False
    try:
        be_r = float(be_r)
    except (TypeError, ValueError):
        return False
    if be_r <= 0 or pos.get("break_even_armed"):
        return False
    entry = float(pos.get("entry_price") or 0.0)
    stop_dist = float(pos.get("stop_distance") or abs(entry - float(pos.get("stop_price") or 0.0)))
    if entry <= 0 or stop_dist <= 0 or price <= 0:
        return False
    short = pos.get("side", "long") == "short"
    fav = (entry - price) if short else (price - entry)
    if fav + 1e-12 < be_r * stop_dist:
        return False
    _, taker_fee = _fee_rates(bot)
    be_price = entry * (1.0 - 2.0 * taker_fee) if short else entry * (1.0 + 2.0 * taker_fee)
    old_stop = float(pos["stop_price"])
    if (not short and be_price > old_stop + 1e-9) or (short and be_price < old_stop - 1e-9):
        pos["stop_price"] = be_price
    pos["break_even_armed"] = True
    pos["break_even_price"] = round(be_price, 10)
    pos["break_even_at"] = now_iso
    rec.add(symbol, "check", "BREAK_EVEN",
            f"BREAK-EVEN: the {pos.get('side', 'long')} reached +{fav / stop_dist:.2f}R "
            f"(trigger {be_r:g}R, entry {price_text(bot, entry)}, live {price_text(bot, price)}). "
            f"Hard stop moved from {price_text(bot, old_stop)} to fee-covering break-even "
            f"{price_text(bot, pos['stop_price'])} ({taker_fee * 200:g}% round-trip fee buffer).")
    return True


def _risk_text(pos, bot, profile):
    mode, value = _risk_args(bot, profile)
    if mode == "usd":
        return (f"Risk ${pos['risk_amount']:,.2f} = {pos['risk_pct_of_equity']:.2f}% of equity "
                f"${pos['equity_at_entry']:,.2f} (setting: ${value:,.2f} per trade)")
    return (f"Risk ${pos['risk_amount']:,.2f} = {pos['risk_pct_of_equity']:.2f}% of equity "
            f"${pos['equity_at_entry']:,.2f} (setting: {value * 100:g}% per trade)")


def fee_pct_text(rate):
    return f"{float(rate) * 100:.2f}%"


def _run_days_text(days):
    return f"{float(days):g}"


def _cap_text(cap):
    cap = float(cap)
    return f"${cap:,.0f}" if cap.is_integer() else f"${cap:,.2f}"


def _run_money_text(bot):
    bits = []
    if bot.get("duration_days") is not None:
        bits.append(f"run for {_run_days_text(bot['duration_days'])} day(s)")
    else:
        bits.append("no time limit")
    if bot.get("loss_cap_usd") is not None:
        bits.append(f"loss cap {_cap_text(bot['loss_cap_usd'])}")
    else:
        bits.append("no loss cap")
    return ", ".join(bits)


def _set_stopped(state, bot, now_iso, ts, kind, reason, rec, paths=None):
    state["stopped"] = True
    state["stop_kind"] = kind
    state["stop_reason"] = reason
    state["stopped_at"] = now_iso
    state["last_check"] = {"time": now_iso, "ts": ts, "ok": True, "errors": []}
    rec.add("ALL", "system", "STOP",
            f"{reason}. No new trades: the bot stays stopped until it is restarted from the dashboard "
            f"(a restart starts a fresh loss cap and duration).")
    try:
        name = bot.get("name") or bot.get("id") or "Paper bot"
        if kind in ("loss_cap", "duration", "kill_floor"):
            _send_alert(notify.format_kill(name, reason, kind=kind), paths)
        elif kind == "auto_pause":
            _send_alert(notify.format_pause(name, reason, by="scorecard"), paths)
    except Exception:  # noqa: BLE001
        pass


def _init_run(state, bot, now_iso, ts, rec):
    """Start or restart this bot's timed run. Returns True when restarted."""
    token = str(bot.get("restart_token") or "")
    old_token = str(state.get("last_restart_token") or "")
    equity_now = ledger.current_equity(state, {})
    had_run = bool(state.get("run_started_ts"))
    if token and token != old_token:
        state["stopped"] = False
        state["stop_kind"] = ""
        state["stop_reason"] = ""
        state["stopped_at"] = ""
        state["run_started_at"] = now_iso
        state["run_started_ts"] = int(ts)
        state["run_start_equity"] = round(equity_now, 6)
        state["last_restart_token"] = token
        if had_run:
            rec.add("ALL", "system", "RESTART",
                    f"Bot restarted: fresh loss cap and duration from {now_iso}. Starting equity for the "
                    f"loss cap is ${equity_now:,.2f}. The bot's record and open positions are kept.")
        return True
    if not had_run:
        state["stopped"] = False
        state["run_started_at"] = now_iso
        state["run_started_ts"] = int(ts)
        state["run_start_equity"] = round(equity_now, 6)
        if token:
            state["last_restart_token"] = token
    return False


def _slice_scorecard_state(state, raw_start, slice_amt):
    """Scorecard state copy with the pool bot's equity curve in slice dollars."""
    offset = float(slice_amt) - float(raw_start)
    raw_rse = state.get("run_start_equity")
    if raw_rse is None:
        raw_rse = raw_start
    view = dict(state)
    view["starting_balance"] = float(slice_amt)
    view["run_start_equity"] = float(slice_amt) + (float(raw_rse) - float(raw_start))
    for key in ("equity_curve", "auto_equity_curve"):
        if state.get(key):
            view[key] = [dict(p, e=float(p.get("e", raw_rse)) + offset) for p in state[key]]
    return view


def _slice_drawdown(state, raw_start, slice_amt, equity):
    """(peak, max drawdown %) from the bot's slice equity, not raw pool money."""
    offset = float(slice_amt) - float(raw_start)
    peak = float(slice_amt)
    max_dd = 0.0
    curve = state.get("equity_curve") or []
    for p in sorted([x for x in curve if x.get("ts") is not None], key=lambda x: int(x.get("ts") or 0)):
        e = float(p.get("e", raw_start)) + offset
        if e > peak:
            peak = e
        if peak > 0:
            max_dd = max(max_dd, (peak - e) / peak * 100.0)
    if float(equity) > peak:
        peak = float(equity)
    if peak > 0:
        max_dd = max(max_dd, (peak - float(equity)) / peak * 100.0)
    return peak, max_dd


def _try_auto_pause(bot, state, now, ts, prices, rec, paths):
    """Stop this bot if a fixed scorecard auto-pause rule fires. True if stopped.

    Exempt bots (running pre-registered tests) keep their scorecard but do not
    stop here. Any automatic stop is written to data/auto_pause_log.jsonl.
    """
    if state.get("stopped"):
        return False
    if _is_challenge(bot):
        # A challenge must be allowed to run its full term: no silent auto-pause.
        return False
    now_iso = iso(now)
    equity_now = ledger.current_equity(state, prices)
    sc_state = state
    ctx = _pool_capital(bot, state, prices)
    if ctx is not None and ctx[2] > 0:
        equity_now = ctx[0]
        sc_state = _slice_scorecard_state(state, state.get("starting_balance", bot["wallet"]), ctx[2])
    score = scorecard.build_scorecard(bot, sc_state, equity_now, now, enabled=bool(bot.get("enabled", True)))
    ap = score.get("auto_pause") or {}
    if not ap.get("would_pause") or ap.get("exempt") or not ap.get("eligible"):
        return False
    rule = ap.get("rule") or "scorecard"
    reason = ap.get("reason") or "Auto-paused by the scorecard rules"
    numbers = ap.get("numbers") or {}
    if prices:
        ledger.mark(state, now_iso, ts, prices)
    _set_stopped(state, bot, now_iso, ts, "auto_pause", reason, rec, paths=paths)
    rec.add("ALL", "system", "AUTO_PAUSE", reason, rule=rule, numbers=numbers)
    append_auto_pause(paths.auto_pause_log, {
        "time": now_iso, "bot": bot["id"], "rule": rule, "reason": reason, "numbers": numbers,
    })
    return True


def _latest_prices(bot, source, state):
    """Best current paper prices for the loss cap check. Never raises."""
    prices = {}
    for symbol in bot["symbols"]:
        if source is not None:
            try:
                if hasattr(source, "price"):
                    prices[symbol] = float(source.price(symbol))
                elif hasattr(source, "daily"):
                    bars = source.daily(bot["market"], symbol)
                    if bars:
                        prices[symbol] = float(bars[-1]["c"])
            except Exception:  # noqa: BLE001 - use the last saved price below
                pass
        if symbol not in prices:
            info = (state.get("market") or {}).get(symbol) or {}
            if info.get("price"):
                prices[symbol] = float(info["price"])
    return prices


def _entry_fee_rate(bot):
    return _fee_rates(bot)[0] if bot.get("maker_entry") else None


def _slip_rate(bot, symbol):
    """Measured slippage per fill as a fraction (0 when the bot keeps none).

    Crypto bots default to "measured" (per-symbol $10k p90 slippage) unless
    they are scorecard-exempt tests or explicitly set "none". This only adds
    cost; it never loosens a rule.
    """
    if _eff_slippage_mode(bot) != "measured":
        return 0.0
    bps = SLIPPAGE_BY_SYMBOL_BPS.get(symbol, SLIPPAGE * 10000.0)
    return float(bps) / 10000.0


# Registry settings tracked for the change log and the asset/timeframe switch rule.
CONFIG_FIELDS = ("name", "symbols", "timeframe", "wallet", "duration_days", "loss_cap_usd",
                 "risk_mode", "risk_value", "leverage", "leverage_max", "aggressiveness",
                 "drawdown_pause_pct", "maker_entry", "slippage_mode",
                 "allow_shorts", "market", "data_source", "profile")


def _short_allowed(bot):
    """True only for a trend bot that explicitly sets allow_shorts true."""
    return (bot.get("strategy") or "trend") == "trend" and bool(bot.get("allow_shorts"))


def _short_borrow_text():
    return (f"{SHORT_BORROW_RATE_DAILY * 100:g}% of the short notional per day "
            f"({SHORT_BORROW_RATE_DAILY * 365 * 100:.2f}% a year; paper assumption)")


def _trend_checks(candles, profile, allow_shorts):
    """Long check, optional short check, and the chosen signal (or plain reasons)."""
    long_chk = rules.evaluate_entry(candles, profile)
    if not allow_shorts:
        return long_chk, None, long_chk
    short_chk = rules.evaluate_short_entry(candles, profile)
    if long_chk["ok"]:
        chosen = dict(long_chk, side="long")
    elif short_chk["ok"]:
        chosen = dict(short_chk, side="short")
    else:
        chosen = {"ok": False, "side": None, "atr": long_chk.get("atr") or short_chk.get("atr"),
                  "reason": long_chk["reason"] + " " + short_chk["reason"],
                  "ma": long_chk.get("ma"), "prior_high": long_chk.get("prior_high"),
                  "prior_low": short_chk.get("prior_low")}
    return long_chk, short_chk, chosen


def _config_values(bot):
    return {key: bot.get(key) for key in CONFIG_FIELDS}


def _fmt_change(value):
    if value is None:
        return "(none)"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value) or "(none)"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _price_for_close(bot, state, source, symbol):
    """Best price to close an old position at a settings change. Never raises."""
    if source is not None:
        try:
            if hasattr(source, "price"):
                return float(source.price(symbol))
            if hasattr(source, "daily"):
                bars = source.daily(bot["market"], symbol)
                if bars:
                    return float(bars[-1]["c"])
        except Exception:  # noqa: BLE001 - fall back to the last saved price
            pass
    info = (state.get("market") or {}).get(symbol) or {}
    if info.get("price"):
        return float(info["price"])
    pos = state["positions"].get(symbol) or {}
    if pos.get("last_price"):
        return float(pos["last_price"])
    return float(pos.get("entry_price") or 0.0)


def _switch_cleanup(bot, state, prev_config, source, rec, now_iso, prices, ts):
    """After an asset or timeframe edit: close open trades at market, then switch.

    Normal taker fee and the bot's slippage mode apply (the same as any other
    market exit). The bot keeps its record and equity history; the edit does
    not reset it. Pending maker limit orders for the old setting are cancelled.
    Returns the list of closed pairs.
    """
    if not isinstance(prev_config, dict):
        return []
    old_tf = prev_config.get("timeframe")
    new_tf = bot.get("timeframe")
    old_symbols = list(prev_config.get("symbols") or [])
    new_symbols = list(bot.get("symbols") or [])
    tf_changed = bool(old_tf) and old_tf != new_tf
    sym_changed = old_symbols != new_symbols
    if not tf_changed and not sym_changed:
        return []
    if tf_changed:
        what = f"timeframe changed from {old_tf} to {new_tf}"
        to_close = list(state["positions"].keys())
    else:
        what = f"asset changed from {', '.join(old_symbols)} to {', '.join(new_symbols)}"
        to_close = [pair for pair in state["positions"].keys() if pair not in new_symbols]
    closed = []
    for pair in to_close:
        pos = state["positions"].get(pair) or {}
        side = pos.get("side", "long")
        price = _price_for_close(bot, state, source, pair)
        if price <= 0:
            rec.add(pair, "error", "ERROR",
                    f"Could not close {pair} after {what}: no price. It will retry on the next check.")
            continue
        prices[pair] = price
        slip = _slip_rate(bot, pair)
        slip_bps = round(slip * 10000.0, 3) if slip else 0.0
        fill = price * (1.0 - slip) if side == "long" else price * (1.0 + slip)
        slip_usd = pos.get("qty", 0.0) * fill * slip if slip else 0.0
        reason = (f"SETTING CHANGE EXIT: {what} while a trade was open. Closed the {side} in {pair} at market "
                  f"{price_text(bot, price)} with the normal fee and slippage")
        if slip:
            reason += (f" (measured {slip_bps:g} bps, slippage ${slip_usd:,.2f})")
        reason += f", then switched to {', '.join(new_symbols)} on {new_tf}."
        _close(state, pair, fill if slip else price, now_iso, "config_change", reason, rec,
               slippage_usd=slip_usd, slippage_bps=slip_bps, bot=bot, apply_slippage=False)
        closed.append(pair)
        rec.add("ALL", "system", "SWITCH",
                f"Closed the open trade in {pair} at market before switching ({what}). "
                f"Normal taker fee and slippage applied. New setting: {', '.join(new_symbols)} on {new_tf}.")
    pending = state.get("pending") or {}
    for pair in list(pending.keys()):
        if tf_changed or pair not in new_symbols:
            pending.pop(pair, None)
            rec.add(pair, "system", "CANCEL",
                    f"Cancelled the waiting limit order in {pair} after {what}.")
    return closed


def _liq_hit(pos, price):
    """True when `price` has reached the paper liquidation price of `pos`."""
    liq = pos.get("liquidation_price")
    if not liq or not price or price <= 0:
        return False
    if pos.get("side", "long") == "short":
        return price >= liq
    return price <= liq


def _next_open_bar(candles, signal_ts):
    """First closed candle whose open is after the signal candle time."""
    sig = int(signal_ts or 0)
    for c in candles or []:
        if int(c.get("t", 0)) > sig:
            return c
    return None


def _fill_bar_is_late(candles, fill_bar):
    """True when at least one more candle closed after the fill candle."""
    if not candles or not fill_bar:
        return False
    return int(candles[-1]["t"]) > int(fill_bar["t"])


def _late_fill_text(late, fill_bar, tf):
    if not late or not fill_bar:
        return ""
    when = iso_from_ts(int(fill_bar["t"]))
    return (f" LATE FILL: the next {tf} candle had already closed when the bot ran, so the order filled "
            f"at the first {tf} candle open after the signal ({when}).")


def _next_open_meta(profile):
    return {"candle_seconds": int(profile.get("candle_minutes") or 0) * 60,
            "profile": profile.get("name")}


def _place_limit(state, bot, profile, symbol, side, limit, stop, candle_ts, reason, rec, now_iso, ts):
    """Place a paper maker (limit) entry order. It waits for a later candle."""
    state.setdefault("pending", {})[symbol] = {
        "side": side, "limit": float(limit), "stop": float(stop),
        "signal_ts": int(candle_ts), "candle_seconds": int(profile["candle_minutes"]) * 60,
        "expires_candles": int(MAKER_FILL_CANDLES), "placed_ts": int(ts), "placed_at": now_iso,
        "reason": reason, "profile": profile["name"],
    }
    word = "BUY" if side == "long" else "SELL SHORT"
    maker_fee, _taker_fee = _fee_rates(bot)
    rec.add(symbol, "check", "LIMIT",
            f"Maker entry: placed a {word} limit order at {rules.fmt_price(limit)} (maker fee {fee_pct_text(maker_fee)}, no entry slippage). "
            f"It fills only if a later {profile['candle_minutes']}m candle trades through it within "
            f"{MAKER_FILL_CANDLES} candles; otherwise it is cancelled. {reason}",
            limit=round(float(limit), 6), stop=round(float(stop), 6))


def _check_pending(state, bot, symbol, candles, rec, now_iso, prices, profile, ts):
    """Fill or cancel a waiting maker limit order. Returns the new position or None."""
    pending = (state.get("pending") or {}).get(symbol)
    if not pending:
        return None
    sec = int(pending.get("candle_seconds") or profile["candle_minutes"] * 60)
    sig = int(pending["signal_ts"])
    exp = sig + int(pending.get("expires_candles") or MAKER_FILL_CANDLES) * sec
    limit, side = float(pending["limit"]), pending.get("side", "long")
    fill_bar = None
    for c in candles:
        if c["t"] <= sig:
            continue
        if c["t"] >= exp:
            break
        if side == "long" and c["l"] <= limit:
            fill_bar = c
            break
        if side == "short" and c["h"] >= limit:
            fill_bar = c
            break
    if fill_bar is None:
        if candles and candles[-1]["t"] + sec >= exp:
            del state["pending"][symbol]
            rec.add(symbol, "skip", "CANCEL",
                    f"Maker limit order CANCELLED: the {side} limit at {rules.fmt_price(limit)} did not fill within "
                    f"{pending.get('expires_candles')} candles. No position was opened.")
        return None
    del state["pending"][symbol]
    risk_mode, risk_value = _risk_args(bot, profile)
    maker_fee, taker_fee = _fee_rates(bot)
    pos, msg = _open_bot_position(
        state, bot, symbol, limit, now_iso, fill_bar["t"], pending["reason"], fee_rate=maker_fee,
        risk_pct=profile["risk_pct"], stop=pending["stop"], side=side, leverage=_leverage(bot),
        fee_mode="maker", ts=int(ts), risk_mode=risk_mode, risk_value=risk_value,
        leverage_max=_leverage_max(bot), exit_fee_rate=taker_fee,
        short_borrow=(side == "short" and _short_allowed(bot)))
    if not pos:
        rec.add(symbol, "skip", "SKIP", f"Limit order for {symbol} not filled: {msg}")
        return None
    pos["entry_fill_rule"] = "maker_limit"
    word = "LONG" if side == "long" else "SHORT"
    rec.add(symbol, "trade", "BUY" if side == "long" else "SHORT",
            f"MAKER LIMIT FILLED: opened {word} {pos['qty']} {symbol} at {rules.fmt_price(limit)} "
            f"(maker fee {fee_pct_text(maker_fee)}, no entry slippage). Hard stop {rules.fmt_price(pos['stop_price'])}. "
            f"{_risk_text(pos, bot, profile)}. Leverage {pos['leverage']:g}x, position ${pos['notional']:,.2f}, margin "
            f"${pos['margin']:,.2f}{', liquidation ' + rules.fmt_price(pos['liquidation_price']) if pos.get('liquidation_price') else ''}. "
            f"{pending['reason']}",
            price=limit, qty=pos["qty"], stop=round(pos["stop_price"], 6), risk=round(pos["risk_amount"], 3),
            fee=round(pos["entry_fee"], 2), side=side, leverage=pos["leverage"],
            liquidation_price=pos.get("liquidation_price"), equity_after=round(ledger.current_equity(state, prices), 2))
    return pos


def _quiet_last_rule(bot):
    return bool((bot.get("rule_settings") or {}).get("quiet_last") or bot.get("quiet_last"))


def _quiet_last_blocked(bot, last, profile):
    if not _quiet_last_rule(bot):
        return False
    step = int(profile.get("candle_minutes") or 15) * 60
    return rules.last_before_quiet_stretch(last["t"], step)


def _try_entry(state, bot, profile, symbol, price, candle_ts, candle_time, entry_chk, rec, now_iso, prices, in_position, ts=None, side=None):
    """Shared trend entry check (long, or short when allow_shorts is on). Returns True when filled."""
    side = side or entry_chk.get("side") or "long"
    short = side == "short"
    if in_position:
        rec.add(symbol, "skip", "SKIP", f"Already in a position in {symbol}. One position per pair, so no new buy.")
        return False
    if (state.get("pending") or {}).get(symbol):
        rec.add(symbol, "skip", "SKIP", f"A maker limit order is already waiting for {symbol}. No new entry.")
        return False
    if not entry_chk["ok"]:
        return False
    if _kill_blocks(bot, state, prices, rec, symbol, now_iso, "SHORT" if short else "BUY"):
        return False
    eq = ledger.current_equity(state, prices)
    peak = state["peak_equity"]
    dd_now = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
    worst_dd = max(state["max_drawdown_pct"], dd_now)
    dd_limit = _drawdown_limit(bot)
    if not _is_challenge(bot) and worst_dd >= dd_limit:
        rec.add(symbol, "skip", "SKIP",
                f"{'SHORT' if short else 'BUY'} signal ignored: this bot's drawdown {worst_dd:.2f}% has reached the {dd_limit:g}% kill switch. "
                f"No new entries until the owner reviews and resets it.")
        return False
    slip = _slip_rate(bot, symbol)
    slip_bps = round(slip * 10000.0, 3) if slip else 0.0
    entry_fill = price * (1.0 - slip) if short else price * (1.0 + slip)
    stop = rules.stop_for(profile, entry_fill, entry_chk.get("atr"), side=side)
    if stop is None:
        rec.add(symbol, "skip", "SKIP", f"{'SHORT' if short else 'BUY'} signal ignored: no valid stop price could be set for {symbol}.")
        return False
    if bot.get("maker_entry"):
        _place_limit(state, bot, profile, symbol, side, price, stop, candle_ts, entry_chk["reason"], rec, now_iso, ts or 0)
        return False
    order = {"signal_ts": int(candle_ts), "reason": entry_chk["reason"], "atr": entry_chk.get("atr"),
             "side": side, "placed_ts": int(ts or 0), "placed_at": now_iso,
             "stop_mode": (profile.get("stop_mode") or ""), "stop_value": profile.get("stop_value"),
             "atr_period": profile.get("atr_period")}
    order.update(_next_open_meta(profile))
    state.setdefault("pending_entry", {})[symbol] = order
    rec.add(symbol, "check", "NEXT_OPEN",
            f"{'SHORT' if short else 'BUY'} signal on the closed {tf_label(profile)} candle of {candle_time}. "
            f"The entry is pending and fills at the open of the NEXT {tf_label(profile)} candle (not at this close), "
            f"with normal fee and slippage. {entry_chk['reason']}",
            candle_time=candle_time)
    return False


def _crypto_bar_stops(state, bot, symbol, bars, rec, now_iso):
    """Apply stops and liquidation inside closed bars, gap at the open first."""
    for bar in bars:
        pos = state["positions"].get(symbol)
        if not pos:
            return
        side = pos.get("side", "long")
        short = side == "short"
        stop = pos["stop_price"]
        liq = pos.get("liquidation_price")
        when = iso_from_ts(int(bar["t"]))
        if liq and ((short and bar["o"] >= liq) or (not short and bar["o"] <= liq)):
            reason = (f"LIQUIDATION (paper estimate): the candle opened at {price_text(bot, bar['o'])}, at or "
                      f"{'above' if short else 'below'} the liquidation price {price_text(bot, liq)}. "
                      f"Closed at the liquidation price before the hard stop {price_text(bot, stop)}.")
            _close(state, symbol, liq, now_iso, "liquidation", reason, rec, when, bot=bot)
        elif liq and ((short and bar["h"] >= liq) or (not short and bar["l"] <= liq)):
            reason = (f"LIQUIDATION (paper estimate): the candle {'high' if short else 'low'} reached the "
                      f"liquidation price {price_text(bot, liq)} before the hard stop {price_text(bot, stop)}.")
            _close(state, symbol, liq, now_iso, "liquidation", reason, rec, when, bot=bot)
        elif (short and bar["o"] >= stop) or (not short and bar["o"] <= stop):
            reason = (f"STOP HIT (gap): the candle opened at {price_text(bot, bar['o'])}, "
                      f"{'above' if short else 'below'} the hard stop {price_text(bot, stop)}. "
                      f"Closed at the open.")
            _close(state, symbol, bar["o"], now_iso, "stop_gap", reason, rec, when, bot=bot)
        elif (short and bar["h"] >= stop) or (not short and bar["l"] <= stop):
            reason = (f"STOP HIT: the candle {'high' if short else 'low'} reached the hard stop "
                      f"{price_text(bot, stop)}. Closed at the stop.")
            _close(state, symbol, stop, now_iso, "stop", reason, rec, when, bot=bot)


def _crypto_fill_pending(state, bot, profile, exit_profile, exit_tf, symbol, candles, rec,
                         now_iso, prices, ts):
    """Fill crypto next-open entries/exits at the first open after the signal. Never same candle."""
    tf = tf_label(profile)
    pos = state["positions"].get(symbol)
    pexit = (state.get("pending_exit") or {}).get(symbol)
    if pexit and pos:
        fbar = _next_open_bar(candles, pexit.get("signal_ts"))
        if fbar is not None:
            state["pending_exit"].pop(symbol, None)
            late = _fill_bar_is_late(candles, fbar)
            late_txt = _late_fill_text(late, fbar, exit_tf)
            fill_time = iso_from_ts(int(fbar["t"]))
            side = pos.get("side", "long")
            short = side == "short"
            stop = pos["stop_price"]
            liq = pos.get("liquidation_price")
            if liq and ((short and fbar["o"] >= liq) or (not short and fbar["o"] <= liq)):
                reason = (f"LIQUIDATION (paper estimate): the next {exit_tf} candle opened at "
                          f"{price_text(bot, fbar['o'])}, at or {'above' if short else 'below'} the "
                          f"liquidation price {price_text(bot, liq)}, before the pending exit." + late_txt)
                _close(state, symbol, liq, now_iso, "liquidation", reason, rec, fill_time, bot=bot)
            elif (short and fbar["o"] >= stop) or (not short and fbar["o"] <= stop):
                reason = (f"STOP HIT (gap): the next {exit_tf} candle opened at {price_text(bot, fbar['o'])}, "
                          f"{'above' if short else 'below'} the hard stop {price_text(bot, stop)}. "
                          f"Closed at the open before the pending exit." + late_txt)
                _close(state, symbol, fbar["o"], now_iso, "stop_gap", reason, rec, fill_time, bot=bot)
            else:
                reason = (f"TREND BREAK EXIT: {pexit.get('reason')} "
                          f"{'Bought back' if short else 'Sold'} at the next {exit_tf} open "
                          f"{price_text(bot, fbar['o'])}." + late_txt)
                _close(state, symbol, fbar["o"], now_iso, "trend_break", reason, rec, fill_time, bot=bot,
                       exit_fill_rule="next_open")
            pos = state["positions"].get(symbol)

    pe = (state.get("pending_entry") or {}).get(symbol)
    if pe and not state["positions"].get(symbol):
        fbar = _next_open_bar(candles, pe.get("signal_ts"))
        if fbar is not None:
            state["pending_entry"].pop(symbol, None)
            late = _fill_bar_is_late(candles, fbar)
            late_txt = _late_fill_text(late, fbar, tf)
            fill_time = iso_from_ts(int(fbar["t"]))
            side = pe.get("side", "long")
            short = side == "short"
            slip = _slip_rate(bot, symbol)
            slip_bps = round(slip * 10000.0, 3) if slip else 0.0
            entry_fill = fbar["o"] * (1.0 - slip) if short else fbar["o"] * (1.0 + slip)
            stop = rules.stop_for(profile, entry_fill, pe.get("atr"), side=side)
            valid_stop = stop is not None and ((stop > entry_fill) if short else (0 < stop < entry_fill))
            if not valid_stop:
                rec.add(symbol, "skip", "SKIP",
                        f"Next-open {side} entry for {symbol} skipped: stop {rules.fmt_price(stop) if stop else 'n/a'} "
                        f"is not on the correct side of the next {tf} open {price_text(bot, entry_fill)}. "
                        f"The stop has priority and no position was opened." + late_txt,
                        candle_time=fill_time)
            else:
                risk_mode, risk_value = _risk_args(bot, profile)
                maker_fee, taker_fee = _fee_rates(bot)
                pos_new, msg = _open_bot_position(
                    state, bot, symbol, entry_fill, now_iso, int(fbar["t"]), pe["reason"],
                    fee_rate=taker_fee, risk_pct=profile["risk_pct"], stop=stop, side=side,
                    leverage=_leverage(bot), fee_mode="taker", ts=int(ts or 0), risk_mode=risk_mode,
                    risk_value=risk_value, leverage_max=_leverage_max(bot), exit_fee_rate=taker_fee,
                    exit_slippage=slip, short_borrow=(short and _short_allowed(bot)))
                if not pos_new:
                    rec.add(symbol, "skip", "SKIP", f"Next-open {side} entry for {symbol} not filled: {msg}")
                else:
                    pos_new["entry_fill_rule"] = "next_open"
                    entry_slip_usd = pos_new["qty"] * entry_fill * slip if slip else 0.0
                    pos_new["entry_slippage_usd"] = entry_slip_usd
                    pos_new["slippage_bps"] = slip_bps
                    pos_new["exit_rule"] = {
                        "timeframe": exit_tf, "candle_minutes": int(profile.get("candle_minutes") or 0),
                        "exit_ma": profile.get("exit_ma"), "ma_period": profile.get("ma_period"),
                        "breakout": profile.get("breakout"), "slope_lb": profile.get("slope_lb"),
                        "strategy": profile.get("strategy"), "session": profile.get("session"),
                        "break_even_after_r": profile.get("break_even_after_r"),
                        "label": f"{profile.get('strategy', 'trend')} {tf}",
                    }
                    liq_text = (f" Liquidation price {price_text(bot, pos_new['liquidation_price'])} "
                                f"(paper estimate)." if pos_new.get("liquidation_price") else "")
                    slip_text = (f" Entry fill {price_text(bot, entry_fill)} includes measured slippage "
                                 f"{slip_bps:g} bps (${entry_slip_usd:,.2f})." if slip else "")
                    borrow_text = (f" Borrow cost {_short_borrow_text()} while the short is open." if short else "")
                    rec.add(symbol, "trade", "SHORT" if short else "BUY",
                            f"{'SELL SHORT' if short else 'BUY'} {pos_new['qty']} {symbol} at "
                            f"{price_text(bot, entry_fill)} at the next {tf} candle open ({fill_time}). "
                            f"{pe['reason']} Hard stop at {price_text(bot, pos_new['stop_price'])} "
                            f"({stop_description(profile, side)}). {_risk_text(pos_new, bot, profile)}. "
                            f"Fee {fee_pct_text(taker_fee)} taker "
                            f"({fees_module.fee_model_for(bot.get('data_source'))['label']})."
                            f"{slip_text}{borrow_text} Leverage {pos_new['leverage']:g}x, "
                            f"position ${pos_new['notional']:,.2f}, margin ${pos_new['margin']:,.2f}.{liq_text}" + late_txt,
                            price=entry_fill, qty=pos_new["qty"], stop=round(pos_new["stop_price"], 6),
                            risk=round(pos_new["risk_amount"], 3), fee=round(pos_new["entry_fee"], 2),
                            slippage=round(entry_slip_usd, 2), slippage_bps=slip_bps, candle_time=fill_time,
                            side=side, leverage=pos_new["leverage"],
                            liquidation_price=pos_new.get("liquidation_price"), late=bool(late),
                            equity_after=round(ledger.current_equity(state, prices), 2))
                    # Stop priority: stops and liquidation work on the fill candle too.
                    _crypto_bar_stops(state, bot, symbol,
                                      [c for c in candles if int(c["t"]) >= int(fbar["t"])], rec, now_iso)
    return state["positions"].get(symbol)


def _tick_symbol_crypto(state, bot, profile, symbol, source, rec, now_iso, prices, ts):
    """Crypto symbol: live price every run, closed candles of the bot's timeframe, entry once per candle."""
    tf = tf_label(profile)
    try:
        price = source.price(symbol)
    except Exception as exc:  # noqa: BLE001
        rec.add(symbol, "error", "ERROR", f"Could not get the live price ({exc}). No exit or entry check for {symbol} this run.")
        return
    prices[symbol] = price
    try:
        candles = source.candles(symbol, profile["candle_minutes"])
    except Exception as exc:  # noqa: BLE001
        rec.add(symbol, "error", "ERROR", f"Could not get candles ({exc}).")
        candles = None

    if candles is not None and not state["positions"].get(symbol):
        _check_pending(state, bot, symbol, candles, rec, now_iso, prices, profile, ts)
    pos = state["positions"].get(symbol)
    allow_shorts = _short_allowed(bot)
    # An open position keeps the exit rule it was opened under. This lets a
    # position opened before a rule/timeframe change close under its old rule
    # while the new rule waits for the next entry.
    exit_profile = profile
    exit_tf = tf
    exit_candles = candles
    snap = (pos or {}).get("exit_rule") if isinstance((pos or {}).get("exit_rule"), dict) else None
    if pos and snap and snap.get("timeframe") and snap.get("timeframe") != tf:
        exit_tf = str(snap.get("timeframe"))
        exit_profile = dict(profile)
        exit_profile.update({"timeframe": exit_tf,
                             "candle_minutes": int(snap.get("candle_minutes") or profile.get("candle_minutes") or 0)})
        for key in ("strategy", "ma_period", "breakout", "slope_lb", "exit_ma", "entry_type",
                    "stop_mode", "stop_value", "atr_period", "session", "break_even_after_r"):
            if snap.get(key) is not None:
                exit_profile[key] = snap[key]
        try:
            exit_candles = source.candles(symbol, int(exit_profile["candle_minutes"]))
        except Exception:  # noqa: BLE001 - stop still runs on live price
            exit_candles = None
    if candles is not None:
        last = candles[-1]
        candle_time = iso_from_ts(last["t"])
        side_now = (pos or {}).get("side", "long")
        if snap:
            exit_chk = (rules.evaluate_exit(exit_candles, exit_profile, side=side_now)
                        if exit_candles is not None else None)
        else:
            exit_chk = rules.evaluate_exit(candles, exit_profile, side=side_now)
        long_chk, short_chk, entry_chk = _trend_checks(candles, profile, allow_shorts)
        plan_side = side_now if pos else ("short" if allow_shorts else "long")
        plan_stop = pos["stop_price"] if pos else rules.stop_for(profile, price, long_chk.get("atr"), side=plan_side)
        plan_entry = pos["entry_price"] if pos else price
        plan_maker, plan_taker = _fee_rates(bot)
        plan_fee = plan_maker if bot.get("maker_entry") else plan_taker
        plan = rules.exit_plan(exit_profile if pos else profile, plan_side, exit_tf if pos else tf,
                               level=(exit_chk.get("ma") if exit_chk else None), stop=plan_stop,
                               entry=plan_entry, fee_rate=plan_fee)
        state.setdefault("exit_plans", {})[symbol] = plan
        session = profile.get("session")
        signal_close_ts = int(last["t"]) + int(profile.get("candle_minutes") or 60) * 60
        in_session = _session_allows(signal_close_ts, session) if session else True
        market_info = {
            "price": price, "candle_time": candle_time, "close": last["c"], "timeframe": tf,
            "ma": long_chk.get("ma"), "prior_high": long_chk.get("prior_high"), "atr": long_chk.get("atr"),
            "above_ma": long_chk.get("above_ma"), "fresh_high": long_chk.get("fresh_high"),
            "ma_rising": long_chk.get("ma_rising"), "as_of": now_iso,
            "session": session, "session_window_utc": _session_label(session) if session else "all day",
            "in_session": in_session,
            "exit_level": (exit_chk.get("ma") if (pos and exit_chk) else long_chk.get("ma")), "exit_plan": plan,
        }
        if allow_shorts:
            market_info.update({
                "allow_shorts": True, "prior_low": short_chk.get("prior_low"),
                "below_ma": short_chk.get("below_ma"), "fresh_low": short_chk.get("fresh_low"),
                "ma_falling": short_chk.get("ma_falling"),
                "long_ok": bool(long_chk["ok"]), "short_ok": bool(short_chk["ok"]),
                "long_reason": long_chk["reason"], "short_reason": short_chk["reason"],
            })
        state.setdefault("market", {})[symbol] = market_info
        if state["last_processed_candle"].get(symbol) != last["t"]:
            rec.add(symbol, "check", "CANDLE",
                    f"Latest closed {tf} candle ({candle_time}) closed at {price_text(bot, last['c'])}. Live price {price_text(bot, price)}.",
                    candle_time=candle_time)
        # Next-open pending orders fill only after the signal candle (never on it).
        pos = _crypto_fill_pending(state, bot, profile, exit_profile, exit_tf, symbol, candles,
                                   rec, now_iso, prices, ts)
        if pos and state["last_processed_candle"].get(symbol) != last["t"]:
            # A gap or stop inside a newly closed bar has priority over
            # rule-based exits. Already-processed bars are not replayed.
            _crypto_bar_stops(state, bot, symbol, [last], rec, now_iso)
            pos = state["positions"].get(symbol)
        if pos:
            side_now = pos.get("side", "long")
            if snap:
                exit_chk = (rules.evaluate_exit(exit_candles, exit_profile, side=side_now)
                            if exit_candles is not None else None)
            else:
                exit_chk = rules.evaluate_exit(candles, exit_profile, side=side_now)
        else:
            exit_chk = None
    else:
        last, candle_time, exit_chk, entry_chk = None, None, None, None

    # 1) exits are checked on every run for an open position
    if pos:
        side = pos.get("side", "long")
        short = side == "short"
        stop = pos["stop_price"]
        dist = ((stop - price) if short else (price - stop)) / price * 100.0 if price > 0 else 0.0
        if _liq_hit(pos, price):
            liq = pos["liquidation_price"]
            reason = (f"LIQUIDATION (paper estimate): live price {price_text(bot, price)} reached the liquidation price "
                      f"{price_text(bot, liq)} before the hard stop {price_text(bot, stop)}. Closed at the liquidation price.")
            _close(state, symbol, liq, now_iso, "liquidation", reason, rec, candle_time, bot=bot)
            pos = None
        elif (price >= stop if short else price <= stop):
            if short:
                reason = (f"STOP HIT: live price {price_text(bot, price)} rose to or above the hard stop {price_text(bot, stop)}. "
                          f"Bought back at market to keep the loss near {profile['risk_pct'] * 100:g}% of equity.")
            else:
                reason = (f"STOP HIT: live price {price_text(bot, price)} fell to or below the hard stop {price_text(bot, stop)}. "
                          f"Sold at market to keep the loss near {profile['risk_pct'] * 100:g}% of equity.")
            _close(state, symbol, price, now_iso, "stop", reason, rec, candle_time, bot=bot)
            pos = None
        elif exit_chk is not None and exit_chk["broken"]:
            sig_ts = int(last["t"])
            pexit = (state.get("pending_exit") or {}).get(symbol)
            if not pexit or int(pexit.get("signal_ts") or 0) != sig_ts:
                order = {"signal_ts": sig_ts, "reason": exit_chk["reason"], "side": side,
                         "placed_ts": int(ts or 0), "placed_at": now_iso}
                order.update(_next_open_meta(exit_profile))
                state.setdefault("pending_exit", {})[symbol] = order
                rec.add(symbol, "check", "NEXT_OPEN",
                        f"TREND BREAK EXIT signal on the closed {exit_tf} candle of {candle_time}: "
                        f"{exit_chk['reason']} {'Bought back' if short else 'Sold'} at the open of the "
                        f"NEXT {exit_tf} candle (not at this close), with normal fee and slippage. "
                        f"The hard stop still works inside the bar.",
                        candle_time=candle_time)
            else:
                rec.add(symbol, "check", "HOLD",
                        f"Open {'SHORT' if short else 'LONG'} position: trend-break exit is pending for the "
                        f"next {exit_tf} open. Hard stop {price_text(bot, stop)} is {dist:.2f}% from the live price "
                        f"{price_text(bot, price)} and still works inside the bar.")
        elif exit_chk is not None:
            if _maybe_arm_break_even(pos, exit_profile, price, bot, symbol, now_iso, rec):
                stop = pos["stop_price"]
                dist = ((stop - price) if short else (price - stop)) / price * 100.0 if price > 0 else 0.0
                plan = rules.exit_plan(exit_profile, side, exit_tf, level=exit_chk.get("ma"),
                                       stop=stop, entry=pos["entry_price"], fee_rate=plan_fee)
                state.setdefault("exit_plans", {})[symbol] = plan
            if short:
                rec.add(symbol, "check", "HOLD",
                        f"Open SHORT position: {pos['qty']} {symbol} sold short at {price_text(bot, pos['entry_price'])}. Hard stop {price_text(bot, stop)} "
                        f"is {dist:.2f}% above the live price {price_text(bot, price)}. {exit_chk['reason']} "
                        f"Exit plan: {plan['text']} Watching 10-bar average {price_text(bot, plan['level'])} on the live price {price_text(bot, price)}. No exit.")
            else:
                rec.add(symbol, "check", "HOLD",
                        f"Open position: {pos['qty']} {symbol} bought at {price_text(bot, pos['entry_price'])}. Hard stop {price_text(bot, stop)} "
                        f"is {dist:.2f}% below the live price {price_text(bot, price)}. {exit_chk['reason']} "
                        f"Exit plan: {plan['text']} Watching {exit_profile.get('exit_ma')}-bar average {price_text(bot, plan['level'])} on the live price {price_text(bot, price)}. No exit.")
        else:
            if _maybe_arm_break_even(pos, exit_profile, price, bot, symbol, now_iso, rec):
                stop = pos["stop_price"]
                dist = ((stop - price) if short else (price - stop)) / price * 100.0 if price > 0 else 0.0
            if short:
                rec.add(symbol, "check", "HOLD",
                        f"Open SHORT position: hard stop {price_text(bot, stop)} is {dist:.2f}% above the live price {price_text(bot, price)}. "
                        f"Trend check waits for candle data (API problem this run).")
            else:
                rec.add(symbol, "check", "HOLD",
                        f"Open position: hard stop {price_text(bot, stop)} is {dist:.2f}% below the live price {price_text(bot, price)}. "
                        f"Trend check waits for candle data (API problem this run).")

    # 2) entry check: only on a NEW closed candle
    if last is None:
        rec.add(symbol, "skip", "SKIP", "No candle data this run, so entry rules cannot be checked. Will retry next run.")
        return
    if state["last_processed_candle"].get(symbol) == last["t"]:
        # The 5-minute check with no new candle stays quiet: one short line, no
        # CANDLE or SIGNAL detail. Exits above still ran on the live price.
        rec.add(symbol, "skip", "SKIP",
                f"No new closed {tf} candle since the last check (last closed: {candle_time}). "
                f"Exits still run; entry waits for the next closed {tf} candle.")
        return
    extra = {"close": last["c"], "ma": entry_chk.get("ma"), "prior_high": entry_chk.get("prior_high")}
    if allow_shorts:
        extra["prior_low"] = short_chk.get("prior_low")
    rec.add(symbol, "check", "SIGNAL", entry_chk["reason"], candle_time=candle_time, **extra)
    state["last_processed_candle"][symbol] = last["t"]
    session = profile.get("session")
    signal_close_ts = int(last["t"]) + int(profile.get("candle_minutes") or 60) * 60
    if session and not _session_allows(signal_close_ts, session):
        rec.add(symbol, "skip", "SKIP",
                f"No new entry: the {tf} candle {candle_time} closed outside the {session} session "
                f"({_session_label(session)}). Exits and hard stops still run for any open position.")
        return
    if entry_chk.get("ok") and _quiet_last_blocked(bot, last, profile):
        rec.add(symbol, "skip", "SKIP",
                f"No new entry: the {tf} candle {candle_time} is the last candle before the weekend quiet stretch. "
                f"The entry rule needs a following candle to follow through, so this signal is skipped. "
                f"The exit plan and hard stop still run for any open position.")
        return
    _try_entry(state, bot, profile, symbol, price, last["t"], candle_time, entry_chk, rec, now_iso, prices, bool(pos), ts,
               side=entry_chk.get("side") or "long")


def _tick_symbol_volume(state, bot, profile, symbol, source, rec, now_iso, prices, ts):
    """Volume-backed daily breakout: closed daily candles only, one check per day.

    Entry: close above the prior 55-bar high AND volume above 1.5 x the
    20-bar average, both on closed candles. Entry fills at the next daily
    open with fee and measured slippage. Exit: a close below the 20-day
    average queues an exit at the next daily open; the 1.5 x ATR(14) stop is
    checked inside each daily candle. Reruns on the same candle only log a
    skip and never trade twice.
    """
    try:
        if hasattr(source, "daily"):
            candles = source.daily(bot["market"], symbol)
        else:
            candles = source.candles(symbol, 1440)
    except Exception as exc:  # noqa: BLE001
        rec.add(symbol, "error", "ERROR", f"Could not get daily candles ({exc}). No action for {symbol} this run.")
        return
    if not candles:
        rec.add(symbol, "error", "ERROR", f"No daily candles for {symbol} this run. No action.")
        return
    last = candles[-1]
    candle_time = day_str(last["t"])
    price = last["c"]
    prices[symbol] = price
    entry_chk = rules.evaluate_volume_entry(candles, profile)
    exit_chk = rules.evaluate_volume_exit(candles, profile)
    market_info = {
        "price": price, "candle_time": candle_time, "close": price,
        "volume": entry_chk.get("volume"), "volume_avg": entry_chk.get("volume_avg"),
        "prior_high": entry_chk.get("prior_high"), "atr": entry_chk.get("atr"),
        "ma": exit_chk.get("ma"), "exit_ma": profile.get("exit_ma"),
        "volume_ok": entry_chk.get("volume_ok"), "breakout_ok": entry_chk.get("breakout_ok"),
        "as_of": now_iso,
    }
    state.setdefault("market", {})[symbol] = market_info
    if state["last_processed_candle"].get(symbol) == last["t"]:
        rec.add(symbol, "skip", "SKIP",
                f"No new daily candle for {symbol} since the last check (last closed daily candle: {candle_time}). "
                f"The volume rule checks closed daily candles only, once a day, and does not trade the same candle twice. "
                f"Last volume check: {entry_chk['reason']}",
                candle_time=candle_time)
        return
    state["last_processed_candle"][symbol] = last["t"]
    rec.add(symbol, "check", "NEW_DAY",
            f"New daily candle {candle_time} for {symbol}: daily close {price_text(bot, price)}, "
            f"open {price_text(bot, last['o'])}, high {price_text(bot, last['h'])}, low {price_text(bot, last['l'])}. "
            f"Closed daily candles only (no live price).",
            candle_time=candle_time)

    # 1) A pending exit from the previous close fills at the first open after its signal.
    pexit = (state.get("pending_exit") or {}).get(symbol)
    if pexit and state["positions"].get(symbol):
        fbar = _next_open_bar(candles, pexit.get("signal_ts"))
        if fbar is not None:
            state["pending_exit"].pop(symbol, None)
            fill_time = day_str(fbar["t"])
            late_txt = _late_fill_text(_fill_bar_is_late(candles, fbar), fbar, "daily")
            pos_exit = state["positions"].get(symbol) or {}
            stop_ex = pos_exit.get("stop_price")
            if stop_ex is not None and fbar["o"] <= stop_ex:
                reason = (f"STOP HIT (gap): the next daily candle opened at {price_text(bot, fbar['o'])}, below "
                          f"the hard stop {price_text(bot, stop_ex)}. Sold at the open before the pending exit." + late_txt)
                _close(state, symbol, fbar["o"], now_iso, "stop_gap", reason, rec, fill_time, bot=bot)
            else:
                reason = (f"VOLUME EXIT: {pexit.get('reason') or exit_chk['reason']} "
                          f"Sold at the next daily open {price_text(bot, fbar['o'])}." + late_txt)
                _close(state, symbol, fbar["o"], now_iso, "volume_exit", reason, rec, fill_time, bot=bot,
                       exit_fill_rule="next_open")

    # 2) A pending entry from the previous close fills at the first open after its signal.
    pe = (state.get("pending_entry") or {}).get(symbol)
    if pe and not state["positions"].get(symbol):
        fbar = _next_open_bar(candles, pe.get("signal_ts"))
        if fbar is not None:
            state["pending_entry"].pop(symbol, None)
            fill_time = day_str(fbar["t"])
            late_txt = _late_fill_text(_fill_bar_is_late(candles, fbar), fbar, "daily")
            slip = _slip_rate(bot, symbol)
            slip_bps = round(slip * 10000.0, 3) if slip else 0.0
            entry_fill = fbar["o"] * (1.0 + slip)
            stop = rules.stop_for(profile, entry_fill, pe.get("atr"), side="long")
            if stop is None:
                rec.add(symbol, "skip", "SKIP",
                        f"Next-open entry for {symbol} skipped: no valid stop price at the open (stop has priority)." + late_txt)
            else:
                risk_mode, risk_value = _risk_args(bot, profile)
                maker_fee, taker_fee = _fee_rates(bot)
                pos_new, msg = _open_bot_position(
                    state, bot, symbol, entry_fill, now_iso, int(fbar["t"]), pe["reason"], fee_rate=taker_fee,
                    risk_pct=profile["risk_pct"], stop=stop, side="long", leverage=_leverage(bot),
                    fee_mode="taker", ts=int(ts or 0), risk_mode=risk_mode, risk_value=risk_value,
                    leverage_max=_leverage_max(bot), exit_fee_rate=taker_fee, exit_slippage=slip,
                    short_borrow=False)
                if pos_new:
                    pos_new["entry_fill_rule"] = "next_open"
                    entry_slip_usd = pos_new["qty"] * entry_fill * slip if slip else 0.0
                    pos_new["entry_slippage_usd"] = entry_slip_usd
                    pos_new["slippage_bps"] = slip_bps
                    slip_txt = (f" Entry fill {price_text(bot, entry_fill)} includes measured slippage "
                                f"{slip_bps:g} bps (${entry_slip_usd:,.2f})." if slip else "")
                    rec.add(symbol, "trade", "BUY",
                            f"BUY {pos_new['qty']} {symbol} at {price_text(bot, entry_fill)} at the next daily candle open "
                            f"({fill_time}). {pe['reason']} Hard stop at {price_text(bot, pos_new['stop_price'])} "
                            f"({stop_description(profile, 'long')}). {_risk_text(pos_new, bot, profile)}. "
                            f"Fee {fee_pct_text(taker_fee)} taker.{slip_txt} Leverage {pos_new['leverage']:g}x, "
                            f"position ${pos_new['notional']:,.2f}, margin ${pos_new['margin']:,.2f}." + late_txt,
                            price=entry_fill, qty=pos_new["qty"], stop=round(pos_new["stop_price"], 2),
                            risk=round(pos_new["risk_amount"], 3), fee=round(pos_new["entry_fee"], 2),
                            slippage=round(entry_slip_usd, 2), slippage_bps=slip_bps, candle_time=fill_time,
                            side="long", late=bool(_fill_bar_is_late(candles, fbar)),
                            equity_after=round(ledger.current_equity(state, prices), 2))
                else:
                    rec.add(symbol, "skip", "SKIP", f"Next-open entry for {symbol} not filled: {msg}" + late_txt)

    # 3) Stop and exit-signal checks on this closed daily candle.
    exit_queued = False
    pos = state["positions"].get(symbol)
    if pos:
        stop = pos["stop_price"]
        if last["o"] <= stop:
            reason = (f"STOP HIT (gap): the daily candle opened at {price_text(bot, last['o'])}, below the hard stop "
                      f"{price_text(bot, stop)}. Sold at the daily open.")
            _close(state, symbol, last["o"], now_iso, "stop_gap", reason, rec, candle_time, bot=bot)
            pos = None
        elif last["l"] <= stop:
            reason = (f"STOP HIT: the daily candle low {price_text(bot, last['l'])} reached the hard stop "
                      f"{price_text(bot, stop)}. Sold at the stop.")
            _close(state, symbol, stop, now_iso, "stop", reason, rec, candle_time, bot=bot)
            pos = None
        elif exit_chk["broken"]:
            order = {"signal_ts": int(last["t"]), "reason": exit_chk["reason"], "side": "long",
                     "placed_ts": int(ts or 0), "placed_at": now_iso}
            order.update(_next_open_meta(profile))
            state.setdefault("pending_exit", {})[symbol] = order
            exit_queued = True
            rec.add(symbol, "check", "NEXT_OPEN",
                    f"VOLUME EXIT signal on the daily close of {candle_time}: {exit_chk['reason']} "
                    f"The sale fills at the open of the NEXT daily candle, with normal fee and slippage.",
                    candle_time=candle_time)
        else:
            dist = (price - stop) / price * 100.0 if price > 0 else 0.0
            rec.add(symbol, "check", "HOLD",
                    f"Open position: {pos['qty']} {symbol} bought at {price_text(bot, pos['entry_price'])}. "
                    f"Hard stop {price_text(bot, stop)} is {dist:.2f}% below the daily close {price_text(bot, price)}. "
                    f"{exit_chk['reason']} No exit.", candle_time=candle_time)

    # 4) Entry signal check on every new closed daily candle (plain reason always).
    extra = {"close": last["c"], "volume": entry_chk.get("volume"),
             "volume_avg": entry_chk.get("volume_avg"), "prior_high": entry_chk.get("prior_high")}
    rec.add(symbol, "check", "SIGNAL", entry_chk["reason"], candle_time=candle_time, **extra)
    if exit_queued:
        return
    if state["positions"].get(symbol):
        return
    if (state.get("pending_entry") or {}).get(symbol):
        return
    if not entry_chk["ok"]:
        return
    if _kill_blocks(bot, state, prices, rec, symbol, now_iso, "BUY"):
        return
    eq = ledger.current_equity(state, prices)
    peak = state["peak_equity"]
    dd_now = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
    dd_limit = _drawdown_limit(bot)
    if not _is_challenge(bot) and max(state["max_drawdown_pct"], dd_now) >= dd_limit:
        rec.add(symbol, "skip", "SKIP",
                f"BUY signal ignored: this bot's drawdown has reached the {dd_limit:g}% kill switch.")
        return
    order = {"signal_ts": int(last["t"]), "reason": entry_chk["reason"], "atr": entry_chk.get("atr"),
             "side": "long", "placed_ts": int(ts or 0), "placed_at": now_iso}
    order.update(_next_open_meta(profile))
    state.setdefault("pending_entry", {})[symbol] = order
    rec.add(symbol, "check", "NEXT_OPEN",
            f"BUY signal on the daily close of {candle_time}. The entry fills at the open of the NEXT daily candle "
            f"(not at this close), with normal fee and slippage. {entry_chk['reason']}", candle_time=candle_time)



def _tick_symbol_pinbar(state, bot, profile, symbol, source, rec, now_iso, prices, ts):
    """Pin bar at a level: closed 1d or 4h candles, one check per new candle.

    Entry fills at the next candle open with fee and measured slippage. The
    hard stop is fixed at the signal pin extreme plus/minus stop_atr x ATR.
    A close beyond the exit average queues a next-open exit. Long and short
    in the tested rule; shorting only when the bot allows shorts.
    """
    tf = profile.get("timeframe", "1d")
    tf_min = int(profile.get("candle_minutes", 1440))
    try:
        if tf == "1d" and hasattr(source, "daily"):
            candles = source.daily(bot["market"], symbol)
        else:
            candles = source.candles(symbol, tf_min)
    except Exception as exc:  # noqa: BLE001
        rec.add(symbol, "error", "ERROR", f"Could not get {tf} candles ({exc}). No action for {symbol} this run.")
        return
    if not candles:
        rec.add(symbol, "error", "ERROR", f"No {tf} candles for {symbol} this run. No action.")
        return
    last = candles[-1]
    candle_time = day_str(last["t"]) if tf == "1d" else iso_from_ts(last["t"])
    price = last["c"]
    prices[symbol] = price
    allow_shorts = _short_allowed(bot)
    entry_chk = rules.evaluate_pinbar_entry(candles, profile, allow_shorts=allow_shorts)
    exit_chk = rules.evaluate_pinbar_exit(candles, profile)
    market_info = {
        "price": price, "candle_time": candle_time, "close": price,
        "high": last["h"], "low": last["l"], "atr": entry_chk.get("atr"),
        "trend_ma": entry_chk.get("trend_ma"), "exit_ma": exit_chk.get("ma"),
        "level": entry_chk.get("level"), "as_of": now_iso,
        "long_ok": bool(entry_chk.get("ok") and entry_chk.get("side") == "long"),
        "short_ok": bool(entry_chk.get("ok") and entry_chk.get("side") == "short"),
    }
    state.setdefault("market", {})[symbol] = market_info
    if state["last_processed_candle"].get(symbol) == last["t"]:
        rec.add(symbol, "skip", "SKIP",
                f"No new {tf} candle for {symbol} since the last check (last closed: {candle_time}). "
                f"The pin bar rule checks closed {tf} candles only and does not trade the same candle twice. "
                f"Last rule check: {entry_chk['reason']}", candle_time=candle_time)
        return
    state["last_processed_candle"][symbol] = last["t"]
    rec.add(symbol, "check", "NEW_CANDLE",
            f"New closed {tf} candle {candle_time} for {symbol}: close {price_text(bot, price)}, "
            f"open {price_text(bot, last['o'])}, high {price_text(bot, last['h'])}, low {price_text(bot, last['l'])}. "
            f"Closed {tf} candles only (no live price for the rule).", candle_time=candle_time)

    # 1) A pending exit from the previous close fills at the first open after its signal.
    pexit = (state.get("pending_exit") or {}).get(symbol)
    if pexit and state["positions"].get(symbol):
        fbar = _next_open_bar(candles, pexit.get("signal_ts"))
        if fbar is not None:
            state["pending_exit"].pop(symbol, None)
            fill_time = day_str(fbar["t"]) if tf == "1d" else iso_from_ts(int(fbar["t"]))
            late_txt = _late_fill_text(_fill_bar_is_late(candles, fbar), fbar, tf)
            pos_exit = state["positions"].get(symbol) or {}
            short_ex = pos_exit.get("side") == "short"
            stop_ex = pos_exit.get("stop_price")
            if stop_ex is not None and ((short_ex and fbar["o"] >= stop_ex) or (not short_ex and fbar["o"] <= stop_ex)):
                reason = (f"STOP HIT (gap): the next {tf} candle opened at {price_text(bot, fbar['o'])}, "
                          f"{'above' if short_ex else 'below'} the hard stop {price_text(bot, stop_ex)}. "
                          f"Closed at the open before the pending exit." + late_txt)
                _close(state, symbol, fbar["o"], now_iso, "stop_gap", reason, rec, fill_time, bot=bot)
            else:
                reason = (f"PIN BAR EXIT: {pexit.get('reason')} Closed at the next {tf} open "
                          f"{price_text(bot, fbar['o'])}." + late_txt)
                _close(state, symbol, fbar["o"], now_iso, "pinbar_exit", reason, rec, fill_time, bot=bot,
                       exit_fill_rule="next_open")

    # 2) A pending entry from the previous close fills at the first open after its signal.
    pe = (state.get("pending_entry") or {}).get(symbol)
    if pe and not state["positions"].get(symbol):
        fbar = _next_open_bar(candles, pe.get("signal_ts"))
        if fbar is not None:
            state["pending_entry"].pop(symbol, None)
            fill_time = day_str(fbar["t"]) if tf == "1d" else iso_from_ts(int(fbar["t"]))
            late = _fill_bar_is_late(candles, fbar)
            late_txt = _late_fill_text(late, fbar, tf)
            side = pe.get("side", "long")
            short = side == "short"
            slip = _slip_rate(bot, symbol)
            slip_bps = round(slip * 10000.0, 3) if slip else 0.0
            entry_fill = fbar["o"] * (1.0 - slip) if short else fbar["o"] * (1.0 + slip)
            stop = float(pe.get("stop"))
            valid_stop = (stop > entry_fill) if short else (stop < entry_fill and stop > 0)
            if not valid_stop:
                rec.add(symbol, "skip", "SKIP",
                        f"Next-open pin bar entry for {symbol} skipped: stop {rules.fmt_price(stop)} is not on the "
                        f"correct side of the open {price_text(bot, entry_fill)} (stop has priority)." + late_txt)
            else:
                risk_mode, risk_value = _risk_args(bot, profile)
                maker_fee, taker_fee = _fee_rates(bot)
                pos_new, msg = _open_bot_position(
                    state, bot, symbol, entry_fill, now_iso, int(fbar["t"]), pe["reason"], fee_rate=taker_fee,
                    risk_pct=profile["risk_pct"], stop=stop, side=side, leverage=_leverage(bot),
                    fee_mode="taker", ts=int(ts or 0), risk_mode=risk_mode, risk_value=risk_value,
                    leverage_max=_leverage_max(bot), exit_fee_rate=taker_fee, exit_slippage=slip,
                    short_borrow=(short and allow_shorts))
                if pos_new:
                    pos_new["entry_fill_rule"] = "next_open"
                    entry_slip_usd = pos_new["qty"] * entry_fill * slip if slip else 0.0
                    pos_new["entry_slippage_usd"] = entry_slip_usd
                    pos_new["slippage_bps"] = slip_bps
                    slip_txt = (f" Entry fill {price_text(bot, entry_fill)} includes measured slippage "
                                f"{slip_bps:g} bps (${entry_slip_usd:,.2f})." if slip else "")
                    pos_new["exit_rule"] = {"timeframe": tf, "candle_minutes": tf_min,
                                            "exit_ma": profile.get("exit_ma"), "strategy": profile.get("strategy"),
                                            "label": f"pinbar {tf}"}
                    rec.add(symbol, "trade", "BUY" if side == "long" else "SHORT",
                            f"{'BUY' if side == 'long' else 'SHORT'} {pos_new['qty']} {symbol} at "
                            f"{price_text(bot, entry_fill)} at the next {tf} candle open ({fill_time}). "
                            f"{pe['reason']} Hard stop at {price_text(bot, pos_new['stop_price'])} "
                            f"({float(profile.get('stop_atr', 0.25)):g} x ATR beyond the pin extreme). "
                            f"{_risk_text(pos_new, bot, profile)}. Fee {fee_pct_text(taker_fee)} taker.{slip_txt} "
                            f"Leverage {pos_new['leverage']:g}x, position ${pos_new['notional']:,.2f}, "
                            f"margin ${pos_new['margin']:,.2f}." + late_txt,
                            price=entry_fill, qty=pos_new["qty"], stop=round(pos_new["stop_price"], 6),
                            risk=round(pos_new["risk_amount"], 3), fee=round(pos_new["entry_fee"], 2),
                            slippage=round(entry_slip_usd, 2), slippage_bps=slip_bps, candle_time=fill_time,
                            side=side, late=bool(late),
                            equity_after=round(ledger.current_equity(state, prices), 2))
                else:
                    rec.add(symbol, "skip", "SKIP", f"Next-open pin bar entry for {symbol} not filled: {msg}" + late_txt)

    # 3) Stop and exit-signal checks on this closed candle.
    exit_queued = False
    pos = state["positions"].get(symbol)
    if pos:
        side = pos.get("side", "long")
        short = side == "short"
        stop = pos["stop_price"]
        if (short and last["o"] >= stop) or (not short and last["o"] <= stop):
            reason = (f"STOP HIT (gap): the {tf} candle opened at {price_text(bot, last['o'])}, "
                      f"{'above' if short else 'below'} the hard stop {price_text(bot, stop)}. "
                      f"Closed at the {tf} open.")
            _close(state, symbol, last["o"], now_iso, "stop_gap", reason, rec, candle_time, bot=bot)
            pos = None
        elif (short and last["h"] >= stop) or (not short and last["l"] <= stop):
            reason = (f"STOP HIT: the {tf} candle {'high' if short else 'low'} "
                      f"{price_text(bot, last['h'] if short else last['l'])} reached the hard stop "
                      f"{price_text(bot, stop)}. Closed at the stop.")
            _close(state, symbol, stop, now_iso, "stop", reason, rec, candle_time, bot=bot)
            pos = None
        else:
            broken = exit_chk["broken_short"] if short else exit_chk["broken_long"]
            if broken:
                er = exit_chk["short_reason"] if short else exit_chk["long_reason"]
                order = {"signal_ts": int(last["t"]), "reason": er, "side": side,
                         "placed_ts": int(ts or 0), "placed_at": now_iso}
                order.update(_next_open_meta(profile))
                state.setdefault("pending_exit", {})[symbol] = order
                exit_queued = True
                rec.add(symbol, "check", "NEXT_OPEN",
                        f"PIN BAR EXIT signal on the {tf} close of {candle_time}: {er} "
                        f"The exit fills at the open of the NEXT {tf} candle, with normal fee and slippage.",
                        candle_time=candle_time)
            else:
                dist = ((stop - price) if short else (price - stop)) / price * 100.0 if price > 0 else 0.0
                rec.add(symbol, "check", "HOLD",
                        f"Open {'SHORT' if short else 'LONG'} position: {pos['qty']} {symbol}. "
                        f"Hard stop {price_text(bot, stop)} is {dist:.2f}% "
                        f"{'above' if short else 'below'} the close {price_text(bot, price)}. "
                        f"{exit_chk['short_reason'] if short else exit_chk['long_reason']} No exit.",
                        candle_time=candle_time)

    # 4) Entry signal check on every new closed candle (plain reason always).
    rec.add(symbol, "check", "SIGNAL", entry_chk["reason"], candle_time=candle_time,
            close=last["c"], high=last["h"], low=last["l"], level=entry_chk.get("level"),
            atr=entry_chk.get("atr"))
    if exit_queued:
        return
    if state["positions"].get(symbol):
        return
    if (state.get("pending_entry") or {}).get(symbol):
        return
    if not entry_chk.get("ok"):
        return
    if _quiet_last_blocked(bot, last, profile):
        rec.add(symbol, "skip", "SKIP",
                f"No new entry: the {tf} candle {candle_time} is the last candle before the weekend quiet stretch. "
                f"The entry rule needs a following candle to follow through, so this signal is skipped.")
        return
    if _kill_blocks(bot, state, prices, rec, symbol, now_iso, "Pin bar entry"):
        return
    side = entry_chk.get("side") or "long"
    if side == "short" and not allow_shorts:
        rec.add(symbol, "skip", "SKIP", f"Short pin bar signal ignored: shorting is off for {symbol}.")
        return
    eq = ledger.current_equity(state, prices)
    peak = state["peak_equity"]
    dd_now = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
    dd_limit = _drawdown_limit(bot)
    if not _is_challenge(bot) and max(state["max_drawdown_pct"], dd_now) >= dd_limit:
        rec.add(symbol, "skip", "SKIP",
                f"Pin bar signal ignored: this bot's drawdown has reached the {dd_limit:g}% kill switch.")
        return
    order = {"signal_ts": int(last["t"]), "reason": entry_chk["reason"], "atr": entry_chk.get("atr"),
             "side": side, "stop": entry_chk.get("stop"), "level": entry_chk.get("level"),
             "placed_ts": int(ts or 0), "placed_at": now_iso}
    order.update(_next_open_meta(profile))
    state.setdefault("pending_entry", {})[symbol] = order
    rec.add(symbol, "check", "NEXT_OPEN",
            f"{'SHORT' if side == 'short' else 'BUY'} pin bar signal on the {tf} close of {candle_time}. "
            f"The entry fills at the open of the NEXT {tf} candle (not at this close), with normal fee and "
            f"slippage. {entry_chk['reason']}", candle_time=candle_time)

def _tick_symbol_daily(state, bot, profile, symbol, source, rec, now_iso, prices, ts):
    """Stock and forex symbol: closed daily candles only, one action per new trading day."""
    try:
        candles = source.daily(bot["market"], symbol)
    except Exception as exc:  # noqa: BLE001
        rec.add(symbol, "error", "ERROR", f"Could not get daily candles ({exc}). No action for {symbol} this run.")
        return
    last = candles[-1]
    candle_time = day_str(last["t"])
    price = last["c"]
    prices[symbol] = price
    allow_shorts = _short_allowed(bot)
    side_now = (state["positions"].get(symbol) or {}).get("side", "long")
    exit_chk = rules.evaluate_exit(candles, profile, side=side_now)
    long_chk, short_chk, entry_chk = _trend_checks(candles, profile, allow_shorts)
    market_info = {
        "price": price, "candle_time": candle_time, "close": price,
        "ma": long_chk.get("ma"), "prior_high": long_chk.get("prior_high"), "atr": long_chk.get("atr"),
        "above_ma": long_chk.get("above_ma"), "fresh_high": long_chk.get("fresh_high"),
        "ma_rising": long_chk.get("ma_rising"), "as_of": now_iso,
    }
    if allow_shorts:
        market_info.update({
            "allow_shorts": True, "prior_low": short_chk.get("prior_low"),
            "below_ma": short_chk.get("below_ma"), "fresh_low": short_chk.get("fresh_low"),
            "ma_falling": short_chk.get("ma_falling"),
            "long_ok": bool(long_chk["ok"]), "short_ok": bool(short_chk["ok"]),
            "long_reason": long_chk["reason"], "short_reason": short_chk["reason"],
        })
    state.setdefault("market", {})[symbol] = market_info
    if state["last_processed_candle"].get(symbol) == last["t"]:
        rec.add(symbol, "skip", "SKIP",
                f"No new trading day for {symbol} since the last check (last closed daily candle: {candle_time}). "
                f"This is a {bot['market']} bot: it acts on a fresh daily candle only, on market days, and stays still otherwise.",
                candle_time=candle_time)
        return
    state["last_processed_candle"][symbol] = last["t"]
    rec.add(symbol, "check", "NEW_DAY",
            f"New trading day {candle_time} for {symbol}: daily close {price_text(bot, price)}. "
            f"Daily bots use closed daily candles only (no live price). "
            f"Open {price_text(bot, last['o'])}, high {price_text(bot, last['h'])}, low {price_text(bot, last['l'])}.",
            candle_time=candle_time)

    # Pending daily rule exit fills at the first open after its signal candle.
    pexit = (state.get("pending_exit") or {}).get(symbol)
    if pexit and state["positions"].get(symbol):
        fbar = _next_open_bar(candles, pexit.get("signal_ts"))
        if fbar is not None:
            state["pending_exit"].pop(symbol, None)
            fill_time = day_str(fbar["t"])
            late_txt = _late_fill_text(_fill_bar_is_late(candles, fbar), fbar, "daily")
            pos_exit = state["positions"].get(symbol) or {}
            short_ex = pos_exit.get("side") == "short"
            stop_ex = pos_exit.get("stop_price")
            if stop_ex is not None and ((short_ex and fbar["o"] >= stop_ex) or (not short_ex and fbar["o"] <= stop_ex)):
                reason = (f"STOP HIT (gap): the daily candle opened at {price_text(bot, fbar['o'])}, "
                          f"{'above' if short_ex else 'below'} the hard stop {price_text(bot, stop_ex)}. "
                          f"Closed at the open before the pending exit." + late_txt)
                _close(state, symbol, fbar["o"], now_iso, "stop_gap", reason, rec, fill_time, bot=bot)
            else:
                reason = (f"TREND BREAK EXIT: {pexit.get('reason')} "
                          f"{'Bought back' if short_ex else 'Sold'} at the next daily open "
                          f"{price_text(bot, fbar['o'])}." + late_txt)
                _close(state, symbol, fbar["o"], now_iso, "trend_break", reason, rec, fill_time, bot=bot,
                       exit_fill_rule="next_open")

    # Pending daily entry from the previous day's signal: fill at the first open after the signal
    # (the next candle open), with the normal fee and measured slippage.
    pe = (state.get("pending_entry") or {}).get(symbol)
    if pe and not state["positions"].get(symbol):
        fbar = _next_open_bar(candles, pe.get("signal_ts"))
        if fbar is not None:
            state["pending_entry"].pop(symbol, None)
            fill_time = day_str(fbar["t"])
            late = _fill_bar_is_late(candles, fbar)
            late_txt = _late_fill_text(late, fbar, "daily")
            side = pe.get("side", "long")
            short = side == "short"
            slip = _slip_rate(bot, symbol)
            slip_bps = round(slip * 10000.0, 3) if slip else 0.0
            entry_fill = fbar["o"] * (1.0 - slip) if short else fbar["o"] * (1.0 + slip)
            stop = rules.stop_for(profile, entry_fill, pe.get("atr"), side=side)
            if stop is None or (short and stop <= entry_fill) or (not short and stop >= entry_fill):
                rec.add(symbol, "skip", "SKIP",
                        f"Next-open entry for {symbol} skipped: no valid stop price at the open (stop has priority)." + late_txt)
            else:
                risk_mode, risk_value = _risk_args(bot, profile)
                maker_fee, taker_fee = _fee_rates(bot)
                pos_new, msg = _open_bot_position(
                    state, bot, symbol, entry_fill, now_iso, int(fbar["t"]), pe["reason"], fee_rate=taker_fee,
                    risk_pct=profile["risk_pct"], stop=stop, side=side, leverage=_leverage(bot),
                    fee_mode="taker", ts=int(ts or 0), risk_mode=risk_mode, risk_value=risk_value,
                    leverage_max=_leverage_max(bot), exit_fee_rate=taker_fee, exit_slippage=slip,
                    short_borrow=short)
                if pos_new:
                    pos_new["entry_fill_rule"] = "next_open"
                    entry_slip_usd = pos_new["qty"] * entry_fill * slip if slip else 0.0
                    pos_new["entry_slippage_usd"] = entry_slip_usd
                    pos_new["slippage_bps"] = slip_bps
                    slip_txt = (f" Entry fill {price_text(bot, entry_fill)} includes measured slippage "
                                f"{slip_bps:g} bps (${entry_slip_usd:,.2f})." if slip else "")
                    borrow_txt = (f" Borrow cost {_short_borrow_text()} while the short is open." if short else "")
                    rec.add(symbol, "trade", "SHORT" if short else "BUY",
                            f"{'SELL SHORT' if short else 'BUY'} {pos_new['qty']} {symbol} at {price_text(bot, entry_fill)} at the next daily candle open "
                            f"({fill_time}). {pe['reason']} Hard stop at {price_text(bot, pos_new['stop_price'])} "
                            f"({stop_description(profile, side)}). {_risk_text(pos_new, bot, profile)}. "
                            f"Fee {fee_pct_text(taker_fee)} taker.{slip_txt}{borrow_txt} Leverage {pos_new['leverage']:g}x, "
                            f"position ${pos_new['notional']:,.2f}, margin ${pos_new['margin']:,.2f}." + late_txt,
                            price=entry_fill, qty=pos_new["qty"], stop=round(pos_new["stop_price"], 2),
                            risk=round(pos_new["risk_amount"], 3), fee=round(pos_new["entry_fee"], 2),
                            slippage=round(entry_slip_usd, 2), slippage_bps=slip_bps, candle_time=fill_time,
                            side=side, late=bool(late),
                            equity_after=round(ledger.current_equity(state, prices), 2))
                else:
                    rec.add(symbol, "skip", "SKIP", f"Next-open entry for {symbol} not filled: {msg}" + late_txt)

    if not state["positions"].get(symbol):
        _check_pending(state, bot, symbol, candles, rec, now_iso, prices, profile, ts)
    pos = state["positions"].get(symbol)
    if pos:
        side = pos.get("side", "long")
        short = side == "short"
        stop = pos["stop_price"]
        liq = pos.get("liquidation_price")
        if liq and ((last["o"] >= liq) if short else (last["o"] <= liq)):
            reason = (f"LIQUIDATION (paper estimate): the daily candle opened at {price_text(bot, last['o'])}, at or {'above' if short else 'below'} the "
                      f"liquidation price {price_text(bot, liq)}. Closed at the liquidation price (before the hard stop {price_text(bot, stop)}).")
            _close(state, symbol, liq, now_iso, "liquidation", reason, rec, candle_time, bot=bot)
            pos = None
        elif liq and ((last["h"] >= liq) if short else (last["l"] <= liq)):
            reason = (f"LIQUIDATION (paper estimate): the daily candle {'high' if short else 'low'} {price_text(bot, last['h'] if short else last['l'])} reached the liquidation "
                      f"price {price_text(bot, liq)}, before the hard stop {price_text(bot, stop)}. Closed at the liquidation price.")
            _close(state, symbol, liq, now_iso, "liquidation", reason, rec, candle_time, bot=bot)
            pos = None
        elif ((last["o"] >= stop) if short else (last["o"] <= stop)):
            reason = (f"STOP HIT (gap): the daily candle opened at {price_text(bot, last['o'])}, {'above' if short else 'below'} the hard stop "
                      f"{price_text(bot, stop)}. {'Bought back' if short else 'Sold'} at the open.")
            _close(state, symbol, last["o"], now_iso, "stop_gap", reason, rec, candle_time, bot=bot)
            pos = None
        elif ((last["h"] >= stop) if short else (last["l"] <= stop)):
            reason = (f"STOP HIT: the daily candle {'high' if short else 'low'} {price_text(bot, last['h'] if short else last['l'])} reached the hard stop "
                      f"{price_text(bot, stop)}. {'Bought back' if short else 'Sold'} at the stop.")
            _close(state, symbol, stop, now_iso, "stop", reason, rec, candle_time, bot=bot)
            pos = None
        elif exit_chk["broken"]:
            order = {"signal_ts": int(last["t"]), "reason": exit_chk["reason"], "side": side,
                     "placed_ts": int(ts or 0), "placed_at": now_iso}
            order.update(_next_open_meta(profile))
            state.setdefault("pending_exit", {})[symbol] = order
            rec.add(symbol, "check", "NEXT_OPEN",
                    f"TREND BREAK EXIT signal on the daily close of {candle_time}: {exit_chk['reason']} "
                    f"{'Bought back' if short else 'Sold'} at the open of the NEXT daily candle (not at this close), "
                    f"with normal fee and slippage. The hard stop still works inside the bar.",
                    candle_time=candle_time)
        else:
            dist = ((stop - price) if short else (price - stop)) / price * 100.0 if price > 0 else 0.0
            if short:
                rec.add(symbol, "check", "HOLD",
                        f"Open SHORT position: {pos['qty']} {symbol} sold short at {price_text(bot, pos['entry_price'])}. Hard stop {price_text(bot, stop)} "
                        f"is {dist:.2f}% above the close {price_text(bot, price)}. {exit_chk['reason']} No exit.")
            else:
                rec.add(symbol, "check", "HOLD",
                        f"Open position: {pos['qty']} {symbol} bought at {price_text(bot, pos['entry_price'])}. Hard stop {price_text(bot, stop)} "
                        f"is {dist:.2f}% below the close {price_text(bot, price)}. {exit_chk['reason']} No exit.")

    extra = {"close": last["c"], "ma": entry_chk.get("ma"), "prior_high": entry_chk.get("prior_high")}
    if allow_shorts:
        extra["prior_low"] = short_chk.get("prior_low")
    rec.add(symbol, "check", "SIGNAL", entry_chk["reason"], candle_time=candle_time, **extra)
    if bot.get("maker_entry"):
        _try_entry(state, bot, profile, symbol, price, last["t"], candle_time, entry_chk, rec, now_iso, prices, bool(pos), ts,
                   side=entry_chk.get("side") or "long")
        return
    if pos or (state.get("pending_entry") or {}).get(symbol):
        return
    if not entry_chk["ok"]:
        return
    eq = ledger.current_equity(state, prices)
    peak = state["peak_equity"]
    dd_now = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
    dd_limit = _drawdown_limit(bot)
    if not _is_challenge(bot) and max(state["max_drawdown_pct"], dd_now) >= dd_limit:
        rec.add(symbol, "skip", "SKIP",
                f"{'SHORT' if entry_chk.get('side') == 'short' else 'BUY'} signal ignored: this bot's drawdown has reached the {dd_limit:g}% kill switch.")
        return
    entry_side = entry_chk.get("side") or "long"
    order = {"signal_ts": int(last["t"]), "reason": entry_chk["reason"], "atr": entry_chk.get("atr"),
             "side": entry_side, "placed_ts": int(ts or 0), "placed_at": now_iso}
    order.update(_next_open_meta(profile))
    state.setdefault("pending_entry", {})[symbol] = order
    rec.add(symbol, "check", "NEXT_OPEN",
            f"{'SHORT' if entry_side == 'short' else 'BUY'} signal on the daily close of {candle_time}. The entry fills at the open of the NEXT daily candle "
            f"(not at this close), with normal fee and slippage. {entry_chk['reason']}",
            candle_time=candle_time)


def _day_fill_pending(state, bot, profile, symbol, c15, dparams, rec, now_iso, prices, ts):
    """Fill day-trading next-open entries/exits at the first 15m open after the signal."""
    pos = state["positions"].get(symbol)
    pexit = (state.get("pending_exit") or {}).get(symbol)
    if pexit and pos:
        fbar = _next_open_bar(c15, pexit.get("signal_ts"))
        if fbar is not None:
            state["pending_exit"].pop(symbol, None)
            fill_time = iso_from_ts(int(fbar["t"]))
            late_txt = _late_fill_text(_fill_bar_is_late(c15, fbar), fbar, "15m")
            side = pos.get("side", "long")
            short = side == "short"
            stop = pos["stop_price"]
            liq = pos.get("liquidation_price")
            if liq and ((short and fbar["o"] >= liq) or (not short and fbar["o"] <= liq)):
                reason = (f"LIQUIDATION (paper estimate): the next 15m candle opened at {price_text(bot, fbar['o'])}, "
                          f"at or {'above' if short else 'below'} the liquidation price {price_text(bot, liq)}, "
                          f"before the pending exit." + late_txt)
                _close(state, symbol, liq, now_iso, "liquidation", reason, rec, fill_time, bot=bot)
            elif (short and fbar["o"] >= stop) or (not short and fbar["o"] <= stop):
                reason = (f"STOP HIT (gap): the next 15m candle opened at {price_text(bot, fbar['o'])}, "
                          f"{'above' if short else 'below'} the hard stop {price_text(bot, stop)}. "
                          f"Closed at the open before the pending exit." + late_txt)
                _close(state, symbol, fbar["o"], now_iso, "stop_gap", reason, rec, fill_time, bot=bot)
            else:
                reason = (f"4h FILTER FLIP EXIT: {pexit.get('reason')} Closed the {side} at the next 15m open "
                          f"{price_text(bot, fbar['o'])}." + late_txt)
                _close(state, symbol, fbar["o"], now_iso, "filter_flip", reason, rec, fill_time, bot=bot,
                       exit_fill_rule="next_open")
            pos = state["positions"].get(symbol)

    pe = (state.get("pending_entry") or {}).get(symbol)
    if pe and not state["positions"].get(symbol):
        fbar = _next_open_bar(c15, pe.get("signal_ts"))
        if fbar is not None:
            state["pending_entry"].pop(symbol, None)
            fill_time = iso_from_ts(int(fbar["t"]))
            late = _fill_bar_is_late(c15, fbar)
            late_txt = _late_fill_text(late, fbar, "15m")
            side = pe.get("side", "long")
            short = side == "short"
            slip = _slip_rate(bot, symbol)
            slip_bps = round(slip * 10000.0, 3) if slip else 0.0
            entry_fill = fbar["o"] * (1.0 - slip) if short else fbar["o"] * (1.0 + slip)
            stop = daytrade.stop_for_signal(side, entry_fill, pe.get("trigger") or {},
                                           stop_atr=float(pe.get("stop_atr") or dparams["stop_atr"]))
            valid_stop = stop is not None and ((stop > entry_fill) if short else (0 < stop < entry_fill))
            if not valid_stop:
                rec.add(symbol, "skip", "SKIP",
                        f"Next-open {side} day trade for {symbol} skipped: no valid stop price at the "
                        f"next 15m open {price_text(bot, entry_fill)} (stop has priority)." + late_txt,
                        candle_time=fill_time)
            else:
                risk_mode, risk_value = _risk_args(bot, profile)
                maker_fee, taker_fee = _fee_rates(bot)
                pos_new, msg = _open_bot_position(
                    state, bot, symbol, entry_fill, now_iso, int(fbar["t"]), pe.get("reason", ""),
                    fee_rate=taker_fee, risk_pct=profile["risk_pct"], stop=stop, side=side,
                    leverage=_leverage(bot), fee_mode="taker", ts=int(ts or 0), risk_mode=risk_mode,
                    risk_value=risk_value, leverage_max=_leverage_max(bot), exit_fee_rate=taker_fee,
                    exit_slippage=slip, short_borrow=(short and _short_allowed(bot)))
                if not pos_new:
                    rec.add(symbol, "skip", "SKIP", f"Next-open day trade for {symbol} not filled: {msg}" + late_txt)
                else:
                    pos_new["entry_fill_rule"] = "next_open"
                    pos_new["exit_rule"] = {"timeframe": "15m", "candle_minutes": 15, "strategy": "daytrade",
                                            "label": "daytrade 15m", "exit_ma": dparams.get("filter_ma")}
                    entry_slip_usd = pos_new["qty"] * entry_fill * slip if slip else 0.0
                    pos_new["entry_slippage_usd"] = entry_slip_usd
                    pos_new["slippage_bps"] = slip_bps
                    word = "BUY (LONG)" if side == "long" else "SELL SHORT"
                    liq_txt = (f" Liquidation price {price_text(bot, pos_new['liquidation_price'])} (paper estimate, "
                               f"{pos_new.get('liq_distance_pct', 0):.2f}% from entry, "
                               f"{pos_new.get('liq_gap') or 0:.1f}x the stop distance)."
                               if pos_new.get("liquidation_price") else "")
                    stop_kind = (f"the trade's range: {dparams['stop_atr']:g} x ATR({dparams['atr_period']}) or the "
                                 f"pullback swing, whichever is further")
                    slip_txt = (f" Entry fill {price_text(bot, entry_fill)} includes measured slippage "
                                f"{slip_bps:g} bps (${entry_slip_usd:,.2f})." if slip else "")
                    rec.add(symbol, "trade", "BUY" if side == "long" else "SHORT",
                            f"{word} {pos_new['qty']} {symbol} at {price_text(bot, entry_fill)} at the next 15m candle open "
                            f"({fill_time}). {pe.get('reason', '')} Hard stop at {price_text(bot, pos_new['stop_price'])} "
                            f"({stop_kind}; stop distance {pos_new.get('stop_distance_pct', 0):.2f}%). "
                            f"{_risk_text(pos_new, bot, profile)}. Leverage {pos_new['leverage']:g}x, "
                            f"position ${pos_new['notional']:,.2f}, margin ${pos_new['margin']:,.2f}.{liq_txt}{slip_txt} "
                            f"Exit on the hard stop or when the 4h filter flips." + late_txt,
                            price=entry_fill, qty=pos_new["qty"], stop=round(pos_new["stop_price"], 6),
                            risk=round(pos_new["risk_amount"], 3), fee=round(pos_new["entry_fee"], 2),
                            slippage=round(entry_slip_usd, 2), slippage_bps=slip_bps, candle_time=fill_time,
                            side=side, leverage=pos_new["leverage"], late=bool(late),
                            liquidation_price=pos_new.get("liquidation_price"),
                            equity_after=round(ledger.current_equity(state, prices), 2))
                    _crypto_bar_stops(state, bot, symbol,
                                      [c for c in c15 if int(c["t"]) >= int(fbar["t"])], rec, now_iso)
    return state["positions"].get(symbol)


def _tick_symbol_day(state, bot, profile, symbol, source, rec, now_iso, prices, ts):
    """Day trading symbol: 15m entries filtered by the 4h trend. Long AND short (day mode only).

    Shorts are allowed here and nowhere else. A short is always labelled SHORT
    in the log, the trades list and the bot page. Entries only on a NEW closed
    15m candle; the 4h filter uses closed 4h candles only.
    """
    tf = "15m"
    try:
        price = source.price(symbol)
    except Exception as exc:  # noqa: BLE001
        rec.add(symbol, "error", "ERROR", f"Could not get the live price ({exc}). No exit or entry check for {symbol} this run.")
        return
    prices[symbol] = price
    try:
        c15 = source.candles(symbol, 15)
        c4h = source.candles(symbol, 240)
    except Exception as exc:  # noqa: BLE001
        rec.add(symbol, "error", "ERROR", f"Could not get 15m/4h candles ({exc}). No day trade check for {symbol} this run.")
        return
    if not c15 or not c4h:
        rec.add(symbol, "error", "ERROR", f"No 15m or 4h candle data for {symbol} this run. No day trade check.")
        return
    last = c15[-1]
    candle_time = iso_from_ts(last["t"])
    dparams = daytrade.params_from_profile(profile)
    slip = _slip_rate(bot, symbol)
    slip_bps = round(slip * 10000.0, 3) if slip else 0.0
    entry_chk = daytrade.evaluate_entry(c4h, c15, dparams)
    flt = entry_chk["filter"]
    state.setdefault("market", {})[symbol] = {
        "price": price, "candle_time": candle_time, "close": last["c"], "timeframe": tf,
        "ma": flt.get("ma"), "ma_15m": None, "prior_high": entry_chk.get("prior_high"),
        "prior_low": entry_chk.get("prior_low"), "atr": entry_chk.get("atr"), "as_of": now_iso,
        "above_ma": flt.get("up"), "fresh_high": entry_chk["trigger"].get("long"),
        "ma_rising": flt.get("up"), "trend_4h": flt.get("side"), "filter_reason": flt.get("reason"),
        "swing_low": (entry_chk.get("trigger") or {}).get("swing_low"),
        "swing_high": (entry_chk.get("trigger") or {}).get("swing_high"),
        "strategy": "daytrade",
    }
    if state["last_processed_candle"].get(symbol) != last["t"]:
        rec.add(symbol, "check", "CANDLE",
                f"Latest closed 15m candle ({candle_time}) closed at {price_text(bot, last['c'])}. "
                f"Live price {price_text(bot, price)}. {flt['reason']}", candle_time=candle_time)

    # 1) a waiting maker limit order gets filled or cancelled
    if not state["positions"].get(symbol):
        _check_pending(state, bot, symbol, c15, rec, now_iso, prices, profile, ts)
    # Next-open pending entry/exit fills at the first 15m open after its signal.
    pos = _day_fill_pending(state, bot, profile, symbol, c15, dparams, rec, now_iso, prices, ts)

    # 2) manage an open position: liquidation first, then stop, then 4h filter flip
    if pos:
        side = pos.get("side", "long")
        stop = pos["stop_price"]
        liq = pos.get("liquidation_price")
        long_side = side == "long"
        if liq and ((long_side and price <= liq) or (not long_side and price >= liq)):
            reason = (f"LIQUIDATION (paper estimate): live price {price_text(bot, price)} reached the liquidation price "
                      f"{price_text(bot, liq)} before the hard stop {price_text(bot, stop)}. "
                      f"Closed the {side} at the liquidation price and logged it as a LIQUIDATION.")
            _close(state, symbol, liq, now_iso, "liquidation", reason, rec, candle_time, bot=bot)
        elif (long_side and price <= stop) or (not long_side and price >= stop):
            reason = (f"STOP HIT: live price {price_text(bot, price)} reached the hard stop {price_text(bot, stop)} "
                      f"on the {side}. Closed at market; the planned loss was ${pos.get('risk_planned') or pos['risk_amount']:,.2f} "
                      f"(the bot's risk setting for this trade).")
            _close(state, symbol, price, now_iso, "stop", reason, rec, candle_time, bot=bot)
        elif daytrade.exit_broken(side, c4h, dparams["filter_ma"], dparams["filter_slope_lb"]):
            flt_now = daytrade.filter_side(c4h, dparams["filter_ma"], dparams["filter_slope_lb"])
            sig_ts = int(last["t"])
            pexit = (state.get("pending_exit") or {}).get(symbol)
            if not pexit or int(pexit.get("signal_ts") or 0) != sig_ts:
                order = {"signal_ts": sig_ts, "reason": flt_now["reason"], "side": side,
                         "placed_ts": int(ts or 0), "placed_at": now_iso}
                order.update(_next_open_meta(profile))
                state.setdefault("pending_exit", {})[symbol] = order
                rec.add(symbol, "check", "NEXT_OPEN",
                        f"4h FILTER FLIP EXIT signal on the closed 15m candle of {candle_time}: {flt_now['reason']} "
                        f"Closed the {side} at the open of the NEXT 15m candle (not at this close), with normal "
                        f"fee and slippage. The hard stop still works inside the bar.",
                        candle_time=candle_time)
            else:
                rec.add(symbol, "check", "HOLD",
                        f"Open {side.upper()} position: the 4h filter flip exit is pending for the next 15m open. "
                        f"Hard stop {price_text(bot, stop)} still works inside the bar.")
        else:
            dist = ((price - stop) / price * 100.0) if long_side else ((stop - price) / price * 100.0)
            liq_txt = ""
            if liq:
                ld = abs(price - liq) / price * 100.0
                liq_txt = (f" Liquidation price {price_text(bot, liq)} is {ld:.2f}% "
                           f"{'below' if long_side else 'above'} the live price (paper estimate).")
            rec.add(symbol, "check", "HOLD",
                    f"Open {side.upper()} position: {pos['qty']} {symbol} at {price_text(bot, pos['entry_price'])}, "
                    f"leverage {pos.get('leverage', 1):g}x, margin ${pos.get('margin', 0):,.2f}. Hard stop "
                    f"{price_text(bot, stop)} is {dist:.2f}% from the live price {price_text(bot, price)}.{liq_txt} "
                    f"4h filter: {flt['reason']} No exit.")

    # 3) entry check: only on a NEW closed 15m candle
    if state["last_processed_candle"].get(symbol) == last["t"]:
        # Idle 5-minute check: one short line, no CANDLE or SIGNAL detail.
        rec.add(symbol, "skip", "SKIP",
                f"No new closed {tf} candle since the last check (last closed: {candle_time}). "
                f"Exits still run; entry waits for the next closed {tf} candle.")
        return
    rec.add(symbol, "check", "SIGNAL", entry_chk["reason"], candle_time=candle_time,
            close=last["c"], ma=flt.get("ma"), prior_high=entry_chk.get("prior_high"),
            prior_low=entry_chk.get("prior_low"))
    state["last_processed_candle"][symbol] = last["t"]
    if state["positions"].get(symbol):
        rec.add(symbol, "skip", "SKIP", f"Already in a position in {symbol}. One position per pair, so no new entry.")
        return
    if (state.get("pending") or {}).get(symbol):
        rec.add(symbol, "skip", "SKIP", f"A maker limit order is already waiting for {symbol}. No new entry.")
        return
    entry_rule = bot.get("day_entry") or "current"
    reason = entry_chk["reason"]
    confirm_n = int(profile.get("confirm_candles", daytrade.CONFIRM_CANDLES))
    conf = (state.get("confirm") or {}).get(symbol)
    if entry_rule == "confirm2":
        # Closes beyond the signal close confirm the trigger (2 for the original
        # day profile, 3 for the median profile from the fee sensitivity run).
        if conf:
            cside, ref = conf["side"], float(conf["ref"])
            ok_close = (last["c"] > ref) if cside == "long" else (last["c"] < ref)
            expired = last["t"] > int(conf["signal_ts"]) + daytrade.CONFIRM_ENTRY_BARS * 900
            if not ok_close or flt["side"] != cside or expired:
                del state["confirm"][symbol]
                rec.add(symbol, "skip", "CANCEL",
                        f"CONFIRM ENTRY CANCELLED: the {cside} trigger on close {price_text(bot, ref)} did not get "
                        f"{confirm_n} confirmation closes. No position was opened.")
                return
            conf["count"] = int(conf.get("count", 0)) + 1
            if conf["count"] < confirm_n:
                rec.add(symbol, "check", "CONFIRM",
                        f"{cside.upper()} trigger confirmed {conf['count']} of {confirm_n}: close "
                        f"{price_text(bot, last['c'])} is beyond {price_text(bot, ref)}. Waiting for the next close.")
                return
            del state["confirm"][symbol]
            side = cside
            reason = (f"{flt['reason']} 15m trigger {side.upper()} confirmed by {confirm_n} "
                      f"closes beyond {price_text(bot, ref)}; entry on close {price_text(bot, last['c'])}.")
        else:
            if not entry_chk["ok"]:
                return
            side = entry_chk["side"]
            state.setdefault("confirm", {})[symbol] = {"side": side, "ref": last["c"], "signal_ts": last["t"],
                                                        "count": 0}
            rec.add(symbol, "check", "CONFIRM",
                    f"{side.upper()} 15m trigger on close {price_text(bot, last['c'])}. Entry rule confirm2: "
                    f"waiting for {confirm_n} closed 15m candles that close beyond that price.")
            return
    else:
        if not entry_chk["ok"]:
            return
        side = entry_chk["side"]
    eq = ledger.current_equity(state, prices)
    peak = state["peak_equity"]
    dd_now = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
    worst_dd = max(state["max_drawdown_pct"], dd_now)
    dd_limit = _drawdown_limit(bot)
    if not _is_challenge(bot) and worst_dd >= dd_limit:
        rec.add(symbol, "skip", "SKIP",
                f"{side.upper()} signal ignored: this bot's drawdown {worst_dd:.2f}% has reached the {dd_limit:g}% "
                f"kill switch. No new entries until the owner reviews and resets it.")
        return
    if bot.get("maker_entry"):
        limit = entry_chk["close"]
        stop = daytrade.stop_for_signal(side, limit, entry_chk["trigger"], stop_atr=dparams["stop_atr"])
        if stop is None:
            rec.add(symbol, "skip", "SKIP", f"Maker entry skipped: no valid stop price for the {side} limit at {price_text(bot, limit)}.")
            return
        _place_limit(state, bot, profile, symbol, side, limit, stop, last["t"], reason, rec, now_iso, ts)
        return
    stop = daytrade.stop_for_signal(side, price, entry_chk["trigger"], stop_atr=dparams["stop_atr"])
    if stop is None:
        rec.add(symbol, "skip", "SKIP", f"{side.upper()} signal ignored: no valid stop price could be set at {price_text(bot, price)}.")
        return
    order = {"signal_ts": int(last["t"]), "reason": reason, "side": side,
             "placed_ts": int(ts or 0), "placed_at": now_iso, "trigger": entry_chk.get("trigger"),
             "atr": entry_chk.get("atr"), "stop_atr": dparams["stop_atr"], "atr_period": dparams["atr_period"]}
    order.update(_next_open_meta(profile))
    state.setdefault("pending_entry", {})[symbol] = order
    rec.add(symbol, "check", "NEXT_OPEN",
            f"{'SHORT' if side == 'short' else 'BUY'} day-trade signal on the closed 15m candle of {candle_time}. "
            f"The entry is pending and fills at the open of the NEXT 15m candle (not at this close), with normal "
            f"fee and slippage. {reason}", candle_time=candle_time)


def update_news(bot, profile, paths, now, ts, rec, ai_client=None, opener=None):
    """Fetch news (rate limited), store new headlines, and write an AI note when allowed.

    Never raises. Never touches trading decisions.
    """
    bid = bot["id"]
    path = paths.bot_news(bid)
    doc = _read_json(path) or {"seen": [], "items": [], "last_fetch_ts": 0, "ai": {}}
    doc.setdefault("seen", []); doc.setdefault("items", []); doc.setdefault("ai", {})
    new = []
    if ts - int(doc.get("last_fetch_ts") or 0) >= NEWS_MIN_MINUTES_BETWEEN_FETCHES * 60:
        try:
            kwargs = {"opener": opener} if opener else {}
            kept, n_raw, errors = news_module.fetch_headlines(bot, **kwargs)
        except Exception as exc:  # noqa: BLE001
            kept, n_raw, errors = [], 0, [f"{type(exc).__name__}: {exc}"]
        found = news_module.new_items(kept, doc["seen"])
        new = found[:NEWS_MAX_ITEMS_STORED]
        doc["last_fetch_ts"] = ts
        stamp = iso(now)
        for it in new:
            it["first_seen"] = stamp
            doc["seen"].append(it["title"].lower())
        doc["seen"] = doc["seen"][-400:]
        doc["items"] = (new + doc["items"])[:NEWS_MAX_ITEMS_STORED]
        doc["updated_at"] = stamp
        if errors:
            rec.add("NEWS", "news", "NEWS_ERROR",
                    f"Some news feeds failed ({'; '.join(errors[:3])}). The other feeds still work.")
        if new:
            shown = "; ".join(f"\"{it['title']}\"" for it in new[:4]) + (" ..." if len(new) > 4 else "")
            rec.add("NEWS", "news", "NEWS",
                    f"{len(found)} new headline(s) about {', '.join(bot['symbols'])}; newest {len(new)} stored, rest dropped (matched {len(kept)} of {n_raw} fetched): {shown}")
        else:
            rec.add("NEWS", "news", "NEWS", f"No new headlines about {', '.join(bot['symbols'])} (matched {len(kept)} of {n_raw} fetched).")

    # --- AI note: cost controlled -------------------------------------------
    key = ai_module.ai_key()
    if not key:
        rec.add("NEWS", "ai", "AI_OFF", "AI notes are off: no AI_API_KEY is set. Raw headlines are shown with no summary.")
    elif new:
        candle_seconds = max(int(profile["candle_minutes"]) * 60, 1)
        candle_key = str(ts // candle_seconds)
        if doc["ai"].get("last_candle") == candle_key:
            rec.add("NEWS", "ai", "AI_SKIP", "AI call skipped: this bot already had its one AI call for this candle.")
        else:
            client = ai_client or GeminiAI(key=key)
            batch = new[:AI_MAX_HEADLINES_PER_CALL]
            res = client.note(bot["name"], bot["symbols"], batch)
            doc["ai"]["last_candle"] = candle_key
            if res.get("ok"):
                doc["ai"].update({"note": res["note"], "at": iso(now), "headlines": len(batch),
                                  "tokens": res.get("tokens", 0), "model": res.get("model", "")})
                rec.add("NEWS", "ai", "AI_NOTE",
                        f"AI note from {len(batch)} new headline(s), {res.get('tokens', 0)} tokens ({res.get('model', '')}): {res['note']}",
                        tokens=res.get("tokens", 0), headlines=len(batch))
            else:
                rec.add("NEWS", "ai", "AI_ERROR",
                        f"AI note failed ({res.get('error', 'unknown error')}). Raw headlines are shown; trading is not affected.")
    _write_json_atomic(path, doc)
    return doc


def _auto_tune_overrides(bot):
    out = {}
    rules = bot.get("rule_settings") if isinstance(bot.get("rule_settings"), dict) else None
    if rules:
        out.update(rules)
    auto = bot.get("auto_tune") if isinstance(bot.get("auto_tune"), dict) else None
    assigned = auto.get("assigned") if auto else None
    if isinstance(assigned, dict):
        out.update(assigned)
    return out or None


def tick_bot(bot, paths, now, ts, sources, ai_client=None, news_opener=None, global_paused=False):
    """Run one check for one bot. Returns its log records. Never raises for data errors."""
    bid = bot["id"]
    now_iso = iso(now)
    profile = get_profile(bot.get("profile"), bot["market"], bot.get("timeframe"),
                          overrides=_auto_tune_overrides(bot))
    tf = tf_label(profile)
    rec = Recorder(bid, now)
    os.makedirs(paths.bot_dir(bid), exist_ok=True)
    _attach_pool(bot, paths)
    migrated = migrate_legacy_account(paths, bid)
    state = load_state(paths.bot_state(bid), now_iso, bot["wallet"])
    state["profile"] = profile["name"]
    state, reset = migrate_rules(state, paths, bid, profile, now_iso, ts)
    prev_tf = state.get("timeframe")
    tf_changed = bool(prev_tf) and prev_tf != tf
    if tf_changed:
        # The last-candle guard was for another candle size. Reset it; the
        # entry_keys guard still stops the same pair and candle trading twice.
        state["last_processed_candle"] = {}
    state["timeframe"] = tf
    _init_run(state, bot, now_iso, ts, rec)
    pool_state = _portfolio_state(paths)
    if pool_state["kill_switch"].get("active"):
        global_paused = True
        if not state.get("paused_reason"):
            state["paused_reason"] = pool_state["kill_switch"].get("reason") or "Pool kill switch is ON"

    # --- Setting change log (time, field, old value, new value) --------------
    prev_config = state.get("config") if isinstance(state.get("config"), dict) else None
    config_now = _config_values(bot)
    if prev_config is not None:
        for key in CONFIG_FIELDS:
            old_val, new_val = prev_config.get(key), config_now.get(key)
            if json.dumps(old_val, sort_keys=True) != json.dumps(new_val, sort_keys=True):
                change = {"time": now_iso, "field": key, "old": old_val, "new": new_val}
                state.setdefault("config_changes", []).append(change)
                rec.add("ALL", "system", "EDIT",
                        f"Setting changed at {now_iso}: {key} from {_fmt_change(old_val)} to {_fmt_change(new_val)}. "
                        f"The bot keeps its record and equity history; an edit does not reset it.",
                        field=key, old=old_val, new=new_val)
        state["config_changes"] = (state.get("config_changes") or [])[-20:]
    state["config"] = config_now

    risk_mode, risk_value = _risk_args(bot, profile)
    _planned, risk_note = ledger.risk_amount_for(ledger.current_equity(state, {}), risk_mode, risk_value)
    _fee_model = fees_module.fee_model_for(bot.get("data_source"))
    _maker_fee, _taker_fee = _fee_model["maker_fee"], _fee_model["taker_fee"]
    short_allowed = profile.get("strategy") == "daytrade" or _short_allowed(bot)
    if profile.get("strategy") == "daytrade":
        strategy_text = "15m entries with a 4h trend filter; long AND short"
    elif profile.get("strategy") == "volume-breakout":
        strategy_text = ("daily volume-backed breakout; long only; 55-day high with volume above 1.5 x its 20-day average, "
                         "exit on a close below the 20-day average or a 1.5 x ATR(14) stop")
    elif profile.get("strategy") == "pinbar":
        strategy_text = ("pin bar at a level; long and short (short only when allowed); swing plus prior day/week levels, "
                         f"wick ratio {float(profile.get('wick_ratio', 2.0)):g}, trend filter {profile.get('trend_ma', 20)} bars, "
                         f"stop {float(profile.get('stop_atr', 0.25)):g} x ATR beyond the pin, exit beyond the "
                         f"{profile.get('exit_ma', 20)}-bar average")
    else:
        strategy_text = ("long AND short (shorts labelled; borrow cost " + _short_borrow_text() + ")"
                         if _short_allowed(bot) else "long only")
    if profile.get("strategy") == "volume-breakout":
        stop_rule_text = ("The hard stop is 1.5 x ATR(14) at the signal daily candle, set at entry and never moved; "
                          "size = risk amount / stop distance, then cut to the bot's leverage ceiling and the liquidation gap.")
    elif profile.get("strategy") == "pinbar":
        stop_rule_text = (f"The hard stop is {float(profile.get('stop_atr', 0.25)):g} x ATR({profile.get('atr_period', 14)}) "
                          f"beyond the pin candle low/high, set at entry and never moved; size = risk amount / stop distance, "
                          f"then cut to the bot's leverage ceiling and the liquidation gap.")
    else:
        stop_rule_text = (f"The stop distance comes from each trade's own range "
                          f"({float(profile.get('stop_value', 1.5)):g} x ATR({profile.get('atr_period', 14)}) of the signal timeframe "
                          f"or the swing beyond the entry, whichever is further); "
                          f"size = risk amount / stop distance, then cut to the bot's leverage ceiling and the liquidation gap.")
    rec.add("ALL", "system", "START",
            f"Paper check started {now_iso} UTC. PAPER ONLY: no real orders, no keys. Bot: {bot['name']} ({bid}). "
            f"Market: {bot['market']}. Symbols: {', '.join(bot['symbols'])}. Data source: {bot['data_source']}. "
            f"Timeframe: {tf} closed candles. Strategy: {profile.get('strategy', 'trend')} "
            f"({strategy_text}). "
            f"Leverage: {_leverage(bot):g}x (paper, bot ceiling {_leverage_max(bot):g}x, hard max {LEVERAGE_MAX:g}x). "
            f"Risk per trade: {('$' + format(risk_value, ',.2f')) if risk_mode == 'usd' else (format(risk_value * 100, 'g') + '% of equity')} "
            f"({risk_note}). Liquidation gap rule: stop at most 60% of the distance to liquidation ({LIQ_GAP:g}x gap). "
            f"Entry mode: {'maker limit order, ' + fee_pct_text(_maker_fee) + ' fee' if bot.get('maker_entry') else 'taker market order, ' + fee_pct_text(_taker_fee) + ' fee'}. "
            f"Day entry rule: {bot.get('day_entry', 'current')}. Day exit rule: {bot.get('day_exit', 'filter_flip')}. "
            f"Run: {_run_money_text(bot)}. Fee model: {_fee_model['label']}: {fee_pct_text(_maker_fee)} maker / "
            f"{fee_pct_text(_taker_fee)} taker for data_source {bot.get('data_source')} ({_fee_model['source']}). "
            f"Slippage: {SLIPPAGE * 10000:.2f} bps default measured per symbol ({SLIPPAGE_SOURCE}). "
            f"Profile: {profile['label']}. {stop_rule_text} "
            f"{('Session filter: ' + str(profile.get('session')) + ' on the closed signal bar close (' + _session_label(profile.get('session')) + '). ') if profile.get('session') else ''}"
            f"{('Break-even after +' + format(float(profile.get('break_even_after_r')), 'g') + 'R: stop moves to cover both fees. ') if profile.get('break_even_after_r') else ''}"
            f"Slippage mode: {_eff_slippage_mode(bot)}. Entries fill at the next candle open after the signal candle.")
    if tf_changed:
        rec.add("ALL", "system", "TIMEFRAME",
                f"Timeframe changed from {prev_tf} to {tf}. The last-candle guard was reset. "
                f"Each pair and candle is still traded at most once (entry keys are kept).")
    if migrated:
        rec.add("ALL", "system", "MIGRATED",
                f"Old single-bot account copied into this bot (data/bots/{bid}/) with its balance, trades, "
                f"equity history and log. Continues unchanged on rules v2.")
    if reset:
        rec.add("ALL", "system", "RESET",
                f"Rules changed from version {reset['from']} to {reset['to']}. The old account (equity ${reset['old_equity']:,.2f}, "
                f"positions: {', '.join(reset['old_positions']) or 'none'}) was archived to {reset['archive']}. A fresh account starts now.")
        save_state(paths.bot_state(bid), state)

    # --- Stops that need no market data: already stopped, or time is up ------
    if state.get("stopped"):
        reason = state.get("stop_reason") or "Stopped"
        rec.add("ALL", "system", "STOPPED",
                f"{reason}. This bot stays stopped; restart it from the dashboard to start a fresh loss cap and duration.")
        save_state(paths.bot_state(bid), state)
        rec.append_to(paths.bot_log(bid))
        return rec.records
    duration_days = bot.get("duration_days")
    if duration_days is not None:
        run_started_ts = int(state.get("run_started_ts") or ts)
        end_ts = run_started_ts + int(round(float(duration_days) * 86400))
        if ts >= end_ts:
            reason = f"Stopped: {_run_days_text(duration_days)} day run ended"
            _set_stopped(state, bot, now_iso, ts, "duration", reason, rec, paths=paths)
            save_state(paths.bot_state(bid), state)
            rec.append_to(paths.bot_log(bid))
            return rec.records

    if global_paused:
        state["paused"] = True
        rec.add("ALL", "system", "PAUSED",
                f"Global kill switch is ON ({state.get('paused_reason') or 'data/PAUSED'}). No market checks and no trades for this bot in this run.")
        save_state(paths.bot_state(bid), state)
        rec.append_to(paths.bot_log(bid))
        return rec.records
    if _bot_paused(bot, paths):
        state["paused"] = True
        state["paused_reason"] = "Paused by owner (this bot only)"
        rec.add("ALL", "system", "PAUSED",
                f"Per-bot pause is ON for {bot['name']}. No market checks and no trades for this bot. Other bots keep running.")
        save_state(paths.bot_state(bid), state)
        rec.append_to(paths.bot_log(bid))
        return rec.records
    state["paused"] = False
    state["paused_reason"] = ""

    source = sources.get(bot["data_source"])

    # --- Asset/timeframe edit: close open trades at market, then switch ------
    switch_prices = {}
    _switch_cleanup(bot, state, prev_config, source, rec, now_iso, switch_prices, ts)

    # --- Loss cap stop (mark to market, checked every tick before any trade) --
    loss_cap = bot.get("loss_cap_usd")
    if loss_cap is not None:
        if source is not None:
            cap_prices = _latest_prices(bot, source, state)
        else:
            cap_prices = {s: info.get("price") for s, info in (state.get("market") or {}).items()
                          if info.get("price")}
        equity_now = ledger.current_equity(state, cap_prices)
        baseline = float(state.get("run_start_equity", state.get("starting_balance", bot["wallet"])))
        loss_now = max(0.0, baseline - equity_now)
        if loss_now >= float(loss_cap) - 1e-9:
            ledger.mark(state, now_iso, ts, cap_prices)
            equity_now = ledger.current_equity(state, cap_prices)
            loss_now = max(0.0, baseline - equity_now)
            reason = f"Stopped: loss cap {_cap_text(loss_cap)} reached"
            rec.add("ALL", "system", "STOP_CHECK",
                    f"Loss cap check before any trade: equity ${equity_now:,.2f} against run start equity "
                    f"${baseline:,.2f} = loss ${loss_now:,.2f}, at or over the cap {_cap_text(loss_cap)}.")
            _set_stopped(state, bot, now_iso, ts, "loss_cap", reason, rec, paths=paths)
            save_state(paths.bot_state(bid), state)
            rec.append_to(paths.bot_log(bid))
            return rec.records

    # --- Hard kill floor (mark to market, checked before any trade) ----------
    if _kill_pct(bot) is not None:
        if source is not None:
            kill_prices = _latest_prices(bot, source, state)
        else:
            kill_prices = {s: info.get("price") for s, info in (state.get("market") or {}).items()
                           if info.get("price")}
        if _enforce_kill_floor(bot, state, kill_prices, now_iso, ts, rec, paths=paths):
            save_state(paths.bot_state(bid), state)
            rec.append_to(paths.bot_log(bid))
            return rec.records

    # --- Scorecard auto-pause (before any trade; exempt tests skip the stop) --
    if source is not None:
        pause_prices = _latest_prices(bot, source, state)
    else:
        pause_prices = {s: info.get("price") for s, info in (state.get("market") or {}).items()
                        if info.get("price")}
    if _try_auto_pause(bot, state, now, ts, pause_prices, rec, paths):
        save_state(paths.bot_state(bid), state)
        rec.append_to(paths.bot_log(bid))
        return rec.records

    # A gap: the bot slept through one or more scheduled checks. Record it so the
    # state, the log and the page say so plainly. Entries still use only the
    # newest closed candle below; missed candles are never replayed.
    prev_check = state.get("last_check") or {}
    prev_ts = int(prev_check.get("ts") or 0)
    if prev_ts and ts - prev_ts >= WAKE_GAP_MINUTES * 60:
        gap = {"start": prev_check.get("time") or iso_from_ts(prev_ts), "end": now_iso,
               "start_ts": prev_ts, "end_ts": ts, "seconds": ts - prev_ts,
               "minutes": (ts - prev_ts) // 60}
        state["last_gap"] = gap
        rec.add("ALL", "system", "GAP",
                f"The bot was asleep from {gap['start']} to {gap['end']} ({gap['minutes']} minutes). "
                f"No check ran in that time. It did not catch up missed trades: only the newest closed "
                f"candle can open a new entry.",
                gap_start=gap["start"], gap_end=gap["end"], gap_minutes=gap["minutes"])

    prices = {}
    bot["_portfolio_ctx"] = {"paths": paths, "now": now, "rec": rec, "prices": prices, "state": state}
    if source is None:
        rec.add("ALL", "error", "ERROR", f"Unknown data source {bot['data_source']!r}. No market checks for this bot.")
    else:
        for symbol in bot["symbols"]:
            try:
                if profile.get("strategy") == "daytrade":
                    _tick_symbol_day(state, bot, profile, symbol, source, rec, now_iso, prices, ts)
                elif profile.get("strategy") == "volume-breakout":
                    _tick_symbol_volume(state, bot, profile, symbol, source, rec, now_iso, prices, ts)
                elif profile.get("strategy") == "pinbar":
                    _tick_symbol_pinbar(state, bot, profile, symbol, source, rec, now_iso, prices, ts)
                elif bot["market"] == "crypto" or bot["data_source"] == "histdata":
                    _tick_symbol_crypto(state, bot, profile, symbol, source, rec, now_iso, prices, ts)
                else:
                    _tick_symbol_daily(state, bot, profile, symbol, source, rec, now_iso, prices, ts)
            except Exception as exc:  # noqa: BLE001 - one bad pair must not stop the bot
                rec.add(symbol, "error", "ERROR", f"Unexpected error while checking {symbol}: {type(exc).__name__}: {exc}")

    try:
        try:
            import manual_trade as manual_trade_module
            for hit in manual_trade_module.monitor_manual_positions(bot, state, prices, now_iso, ts):
                tr = hit["trade"]
                side = hit["side"]
                action = "SELL" if side == "long" else "BUY"
                rec.add(hit["pair"], "trade", action,
                        f"MANUAL CLOSE {hit['pair']} by {hit['trigger']}: exit {hit['fill']:,.2f}, "
                        f"PnL ${tr['pnl']:,.2f} (exit reason manual). Paper only.",
                        manual=True, qty=tr.get("qty"), entry_price=tr.get("entry_price"),
                        exit_price=hit["fill"], pnl=round(tr["pnl"], 2), exit_reason="manual",
                        exit_kind="manual", exit_trigger=hit["trigger"], manual_side=side,
                        slippage_bps=hit.get("slippage_bps"), calculator=tr.get("calculator"))
        except Exception as exc:  # noqa: BLE001 - manual check must never stop the auto rule
            rec.add("ALL", "error", "ERROR", f"Manual stop/target check failed ({type(exc).__name__}: {exc}).")
        equity = ledger.mark(state, now_iso, ts, prices)
        errors = [r for r in rec.records if r["kind"] == "error"]
        state["last_check"] = {"time": now_iso, "ts": ts, "ok": not errors, "errors": [r["reason"] for r in errors]}
        # Kill floor after marks and any trade this tick: stop the run, mark dead.
        if _enforce_kill_floor(bot, state, prices, now_iso, ts, rec, paths=paths):
            return rec.records
        # Check the scorecard rules again after marks and any trade this tick.
        if _try_auto_pause(bot, state, now, ts, prices, rec, paths):
            return rec.records
        # --- Brain engine step 1: shadow mode only --------------------------
        # Pure read-only evaluation. The only write is the separate per-bot
        # brain_log.jsonl. Never raises into the tick and never changes state,
        # config, positions, trades or the existing bot log.
        try:
            brain_module.shadow_run(bot, paths, state, rec.records, now, prices=prices)
        except Exception:  # noqa: BLE001 - shadow must not affect the live paper tick
            pass
        rec.add("ALL", "system", "DONE",
                f"Check finished. Equity ${equity:,.2f} (cash ${state['cash']:,.2f}, positions ${ledger.position_value(state, prices):,.2f}). "
                f"Open positions: {len(state['positions'])}. API errors: {len(errors)}.")

        # News and AI: text only, never part of a buy or sell decision.
        try:
            update_news(bot, profile, paths, now, ts, rec, ai_client=ai_client, opener=news_opener)
        except Exception as exc:  # noqa: BLE001
            rec.add("NEWS", "error", "ERROR", f"News step failed ({type(exc).__name__}: {exc}). Trading is not affected.")
    finally:
        save_state(paths.bot_state(bid), state)
        rec.append_to(paths.bot_log(bid))
    _notify_records(rec.records, bot, paths)
    return rec.records


# --------------------------------------------------------------------------
# Dashboard snapshot (docs/data/dashboard.json)
# --------------------------------------------------------------------------

def _downsample(points, limit=320):
    if len(points) <= limit:
        return points
    step = math.ceil(len(points) / limit)
    out = points[::step]
    if out[-1] is not points[-1]:
        out.append(points[-1])
    return out


def _thin_curve(state):
    """Equity history of one bot as [{t, ts, e}], at most ~320 points."""
    bucket = list(state.get("equity_curve", []))
    if len(bucket) > 320:
        step = math.ceil(len(bucket) / 320)
        bucket = bucket[::step] + ([bucket[-1]] if (len(bucket) - 1) % step else [])
    return [{"t": p.get("t"), "ts": p.get("ts"), "e": p.get("e")} for p in bucket]


def _today_baseline(state, today):
    """Equity at the start of today (last point before today), else the start balance."""
    base = None
    for p in state.get("equity_curve", []):
        if str(p.get("t", ""))[:10] < today:
            base = p.get("e")
    return state.get("starting_balance", STARTING_BALANCE) if base is None else base


def bot_snapshot(bot, paths, now):
    bid = bot["id"]
    profile = get_profile(bot.get("profile"), bot["market"], bot.get("timeframe"),
                          overrides=_auto_tune_overrides(bot))
    state = load_state(paths.bot_state(bid), iso(now), bot["wallet"])
    _attach_pool(bot, paths)
    fee_model = fees_module.fee_model_for(bot.get("data_source"))
    maker_fee, taker_fee = float(fee_model["maker_fee"]), float(fee_model["taker_fee"])
    slip_mode = _eff_slippage_mode(bot)
    news_doc = _read_json(paths.bot_news(bid)) or {"items": [], "ai": {}}
    prices = {s: info.get("price") for s, info in (state.get("market") or {}).items() if info.get("price")}
    raw_equity = ledger.current_equity(state, prices)
    raw_start = state.get("starting_balance", bot["wallet"])
    pool_ctx = _pool_capital(bot, state, prices)
    if pool_ctx is not None:
        equity, pool_cash, slice_amt = pool_ctx
        pool_member = True
        start = slice_amt
        carried_pnl = raw_equity - raw_start
    else:
        equity, pool_cash, slice_amt = raw_equity, state["cash"], None
        pool_member = False
        start = raw_start
        carried_pnl = raw_equity - raw_start
    today = iso(now)[:10]
    baseline = _today_baseline(state, today)
    today_pnl = raw_equity - baseline
    stopped = bool(state.get("stopped"))
    paused = (not stopped) and (_bot_paused(bot, paths) or bool(state.get("paused")))
    killed, kill_reason, kill_floor, kill_start, kill_pct = _kill_info(bot, state, prices)
    duration_days = bot.get("duration_days")
    loss_cap_usd = bot.get("loss_cap_usd")
    now_ts = int(now.timestamp())
    run_started_ts = state.get("run_started_ts")
    run_started_at = state.get("run_started_at")
    if run_started_ts is None:
        # The bot starts when it is created or switched on (first tick); before
        # that tick, show the full duration left.
        run_started_ts = now_ts
        run_started_at = iso(now)
    run_started_ts = int(run_started_ts)
    run_start_equity = state.get("run_start_equity")
    if run_start_equity is None:
        run_start_equity = start
    run_start_equity = float(run_start_equity)
    run_end_ts = run_started_ts + int(round(float(duration_days) * 86400)) if duration_days is not None else None
    time_left_seconds = max(0, run_end_ts - now_ts) if run_end_ts is not None else None
    loss_cap_used = max(0.0, run_start_equity - equity)
    loss_cap_remaining = (max(0.0, float(loss_cap_usd) - loss_cap_used)
                          if loss_cap_usd is not None else None)

    positions = []
    for pair, pos in state["positions"].items():
        last = prices.get(pair, pos.get("last_price", pos["entry_price"]))
        side = pos.get("side", "long")
        qty = pos["qty"]
        entry_price = pos["entry_price"]
        lev = float(pos.get("leverage", 1.0) or 1.0)
        margin = pos.get("margin", qty * entry_price)
        notional = pos.get("notional", qty * entry_price)
        liq = pos.get("liquidation_price")
        unreal = qty * (last - entry_price) if side == "long" else qty * (entry_price - last)
        stop_dist = ((last - pos["stop_price"]) if side == "long" else (pos["stop_price"] - last)) / last * 100.0 if last > 0 else 0.0
        mkt = (state.get("market") or {}).get(pair) or {}
        plan_info = (state.get("exit_plans") or {}).get(pair) or mkt.get("exit_plan")
        if not plan_info:
            plan_info = rules.exit_plan(profile, side, tf_label(profile),
                                        level=mkt.get("exit_level", mkt.get("ma")),
                                        stop=pos["stop_price"], entry=entry_price, fee_rate=taker_fee)
        positions.append({
            "pair": pair, "side": side, "short": side == "short",
            "qty": qty, "entry_price": entry_price, "entry_time": pos["entry_time"],
            "entry_candle": pos.get("entry_candle"),
            "stop_price": pos["stop_price"], "take_profit": pos.get("take_profit"), "last_price": last,
            "leverage": lev, "notional": round(notional, 2), "margin_used": round(margin, 2),
            "market_value": round(notional, 2),
            "unrealized_pnl": round(unreal, 2),
            "unrealized_pnl_pct": (unreal / margin * 100.0) if margin else 0.0,
            "distance_to_stop_pct": stop_dist,
            "distance_to_stop_usd": round(abs(last - pos["stop_price"]), 2),
            "stop_distance_pct": pos.get("stop_distance_pct"),
            "liquidation_price": liq,
            "distance_to_liquidation_pct": (abs(last - liq) / last * 100.0) if (liq and last > 0) else None,
            "distance_to_liquidation_pct_entry": pos.get("liq_distance_pct"),
            "distance_to_liquidation_usd": round(abs(last - liq), 2) if liq else None,
            "liq_before_stop": bool(pos.get("liq_before_stop")),
            "liq_gap": pos.get("liq_gap"),
            "bracket_capped": bool(pos.get("bracket_capped")),
            "effective_leverage_cap": pos.get("effective_leverage_cap"),
            "bracket_max_leverage": pos.get("bracket_max_leverage"),
            "maintenance_margin_rate": pos.get("maintenance_margin_rate"),
            "bracket": pos.get("bracket"),
            "round_trip_fee": round(pos.get("round_trip_fee") or 0.0, 2),
            "leverage_set": pos.get("leverage_set", lev),
            "funding_cost": round(pos.get("funding_paid", 0.0), 2),
            "funding_rate_annual_pct": FUNDING_RATE_ANNUAL * 100.0,
            "funding_est_per_day": round(pos.get("funding_est_per_day") or 0.0, 2),
            "funding_note": "Paper estimate: 8% a year on the borrowed part (notional minus margin). Not a real charge.",
            "borrow_cost": round(pos.get("borrow_paid", 0.0), 2),
            "borrow_rate_daily_pct": round(float(pos.get("borrow_rate_daily", 0.0) or 0.0) * 100.0, 4),
            "borrow_est_per_day": round(float(pos.get("notional", 0.0) or 0.0) * float(pos.get("borrow_rate_daily", 0.0) or 0.0), 4),
            "borrow_note": ("Paper assumption: " + _short_borrow_text() + " while a short is open. Not a real borrow rate."),
            "entry_fee": round(pos.get("entry_fee", 0.0), 2),
            "fee_mode": pos.get("fee_mode", "taker"),
            "risk_mode": pos.get("risk_mode", "pct"), "risk_setting": pos.get("risk_setting"),
            "risk_planned": round(pos.get("risk_planned") or pos["risk_amount"], 2),
            "risk_amount": round(pos["risk_amount"], 2), "risk_pct": pos["risk_pct_of_equity"],
            "entry_reason": pos["entry_reason"], "stop_desc": stop_description(profile, side),
            "exit_plan": plan_info, "exit_plan_text": plan_info.get("text", ""),
            "exit_plan_lines": plan_info.get("lines", []),
            "exit_level": plan_info.get("level"), "exit_rule": plan_info.get("exit_rule", ""),
            "stop_line": plan_info.get("stop_line", ""), "trailing_line": plan_info.get("trailing_line", ""),
            "marks": [dict(m) for m in (pos.get("marks") or [])],
        })
    manual_positions = state.get("manual_positions") or {}
    manual_open_unreal = 0.0
    for pair, pos in manual_positions.items():
        last = prices.get(pair, pos.get("last_price", pos.get("entry_price")))
        side = pos.get("side", "long")
        qty = pos.get("qty", 0.0)
        entry_price = pos.get("entry_price", 0.0)
        lev = float(pos.get("leverage", 1.0) or 1.0)
        margin = pos.get("margin", qty * entry_price)
        notional = pos.get("notional", qty * entry_price)
        liq = pos.get("liquidation_price")
        unreal = qty * (last - entry_price) if side == "long" else qty * (entry_price - last)
        manual_open_unreal += unreal
        stop_px = pos.get("stop_price") if pos.get("manual_has_stop") else None
        target = pos.get("take_profit")
        stop_dist = ((last - stop_px) if side == "long" else (stop_px - last)) / last * 100.0 if (stop_px and last > 0) else None
        lines = ["Manual trade: no automatic rule closes it.", "Close it yourself with the Close button on the bot page."]
        if stop_px:
            lines.append(f"Optional manual stop: {stop_px:,.2f}. It closes the trade at the current price if hit.")
        if target:
            lines.append(f"Optional target: {target:,.2f}. It closes the trade at the current price if hit.")
        positions.append({
            "pair": pair, "side": side, "short": side == "short",
            "qty": qty, "entry_price": entry_price, "entry_time": pos.get("entry_time"),
            "stop_price": stop_px, "take_profit": target, "target_price": target, "last_price": last,
            "leverage": lev, "notional": round(notional, 2), "margin_used": round(margin, 2),
            "market_value": round(notional, 2), "unrealized_pnl": round(unreal, 2),
            "unrealized_pnl_pct": (unreal / margin * 100.0) if margin else 0.0,
            "distance_to_stop_pct": stop_dist,
            "distance_to_stop_usd": round(abs(last - stop_px), 2) if stop_px else None,
            "stop_distance_pct": pos.get("stop_distance_pct"),
            "liquidation_price": liq,
            "distance_to_liquidation_pct": (abs(last - liq) / last * 100.0) if (liq and last > 0) else None,
            "distance_to_liquidation_pct_entry": pos.get("liq_distance_pct"),
            "distance_to_liquidation_usd": round(abs(last - liq), 2) if liq else None,
            "liq_before_stop": bool(pos.get("liq_before_stop")),
            "liq_gap": pos.get("liq_gap"),
            "bracket_capped": bool(pos.get("bracket_capped")),
            "effective_leverage_cap": pos.get("effective_leverage_cap"),
            "bracket_max_leverage": pos.get("bracket_max_leverage"),
            "maintenance_margin_rate": pos.get("maintenance_margin_rate"),
            "bracket": pos.get("bracket"),
            "round_trip_fee": round(pos.get("round_trip_fee") or 0.0, 2),
            "leverage_set": pos.get("leverage_set", lev),
            "funding_cost": round(pos.get("funding_paid", 0.0), 2),
            "funding_rate_annual_pct": FUNDING_RATE_ANNUAL * 100.0,
            "funding_est_per_day": round(pos.get("funding_est_per_day") or 0.0, 2),
            "funding_note": "Paper estimate: 8% a year on the borrowed part (notional minus margin). Not a real charge.",
            "borrow_cost": round(pos.get("borrow_paid", 0.0), 2),
            "borrow_rate_daily_pct": round(float(pos.get("borrow_rate_daily", 0.0) or 0.0) * 100.0, 4),
            "borrow_est_per_day": round(notional * float(pos.get("borrow_rate_daily", 0.0) or 0.0), 4),
            "borrow_note": ("Paper assumption: " + _short_borrow_text() + " while a short is open. Not a real borrow rate."),
            "entry_fee": round(pos.get("entry_fee", 0.0), 2),
            "fee_mode": pos.get("fee_mode", "taker"),
            "risk_mode": pos.get("risk_mode", "pct"), "risk_setting": pos.get("risk_setting"),
            "risk_planned": round(pos.get("risk_planned") or 0.0, 2),
            "risk_amount": round(pos.get("risk_amount") or 0.0, 2),
            "risk_pct": pos.get("risk_pct_of_equity", 0.0),
            "expected_loss": ((pos.get("calculator") or {}).get("expected_loss_at_stop")),
            "entry_reason": "manual", "exit_reason": None,
            "manual": True, "manual_has_stop": bool(pos.get("manual_has_stop")),
            "synthetic_stop": bool(pos.get("synthetic_stop")),
            "manual_request": pos.get("manual_request"), "calculator": pos.get("calculator"),
            "stop_desc": ("Manual stop set" if stop_px else "Manual trade (no stop set)"),
            "exit_plan": {"mode": "manual", "text": "Manual trade: close it yourself.", "lines": lines,
                          "exit_rule": "manual", "stop_line": lines[2] if stop_px else "No manual stop set.",
                          "trailing_line": "", "level": None},
            "exit_plan_text": "Manual trade: close it yourself.", "exit_plan_lines": lines,
            "exit_level": None, "exit_rule": "manual",
            "stop_line": lines[2] if stop_px else "No manual stop set.", "trailing_line": "",
            "pool_slice": pos.get("pool_slice"),
            "marks": [dict(m) for m in (pos.get("marks") or [])],
        })
    trades = state.get("trades", [])
    recent_trades = []
    for t in reversed(trades[-10:]):
        recent_trades.append({"id": t.get("id"), "manual": bool(t.get("manual")), "pair": t["pair"], "side": t.get("side", "long"), "qty": t["qty"],
                              "leverage": t.get("leverage", 1.0),
                              "leverage_set": t.get("leverage_set", t.get("leverage", 1.0)),
                              "entry_price": t["entry_price"], "entry_time": t["entry_time"],
                              "stop_price": t.get("stop_price"), "take_profit": t.get("take_profit"),
                              "exit_price": t["exit_price"], "exit_time": t["exit_time"], "exit_kind": t["exit_kind"],
                              "exit_reason": t["exit_reason"], "entry_reason": t["entry_reason"],
                              "liquidation_price": t.get("liquidation_price"),
                              "effective_leverage_cap": t.get("effective_leverage_cap"),
                              "maintenance_margin_rate": t.get("maintenance_margin_rate"),
                              "bracket": t.get("bracket"), "bracket_capped": t.get("bracket_capped"),
                              "pool_slice": t.get("pool_slice"),
                              "calculator": t.get("calculator"),
                              "funding": round(t.get("funding", 0.0), 2), "fee_mode": t.get("fee_mode", "taker"),
                              "borrow": round(t.get("borrow", 0.0), 2),
                              "borrow_rate_daily_pct": round(float(t.get("borrow_rate_daily", 0.0) or 0.0) * 100.0, 4),
                              "pnl": round(t["pnl"], 2), "pnl_pct": t["pnl_pct"], "fees": round(t["fees"], 2),
                              "marks": [dict(m) for m in (t.get("marks") or [])]})
    manual_all = state.get("manual_trades") or []
    manual_recent = []
    for t in reversed(manual_all[-10:]):
        manual_recent.append({"id": t.get("id"), "manual": True, "pair": t["pair"], "side": t.get("side", "long"),
                              "qty": t["qty"], "leverage": t.get("leverage", 1.0),
                              "leverage_set": t.get("leverage_set", t.get("leverage", 1.0)),
                              "entry_price": t["entry_price"], "entry_time": t["entry_time"],
                              "stop_price": t.get("stop_price"),
                              "exit_price": t["exit_price"], "exit_time": t["exit_time"], "exit_kind": "manual", "exit_reason": "manual",
                              "entry_reason": "manual", "exit_trigger": t.get("exit_trigger"),
                              "take_profit": t.get("take_profit"),
                              "liquidation_price": t.get("liquidation_price"),
                              "effective_leverage_cap": t.get("effective_leverage_cap"),
                              "maintenance_margin_rate": t.get("maintenance_margin_rate"),
                              "bracket": t.get("bracket"), "bracket_capped": t.get("bracket_capped"),
                              "pool_slice": t.get("pool_slice"), "calculator": t.get("calculator"),
                              "funding": round(t.get("funding", 0.0), 2), "fee_mode": t.get("fee_mode", "taker"),
                              "borrow": round(t.get("borrow", 0.0), 2),
                              "borrow_rate_daily_pct": round(float(t.get("borrow_rate_daily", 0.0) or 0.0) * 100.0, 4),
                              "pnl": round(t["pnl"], 2), "pnl_pct": t["pnl_pct"],
                              "fees": round(t.get("fees", 0.0), 2),
                              "marks": [dict(m) for m in (t.get("marks") or [])]})
    recent_trades.extend(manual_recent)
    recent_trades.sort(key=lambda x: str(x.get("exit_time") or ""), reverse=True)
    recent_trades = recent_trades[:12]
    manual_pnls = [float(t.get("pnl", 0.0) or 0.0) for t in manual_all]
    manual_wins = sum(1 for p in manual_pnls if p > 0)
    manual_stats = {
        "trades": len(manual_all), "closed_trades": len(manual_all), "manual_trades": len(manual_all),
        "wins": manual_wins, "losses": len(manual_all) - manual_wins,
        "win_rate_pct": (manual_wins / len(manual_all) * 100.0) if manual_all else None,
        "net_pnl": round(sum(manual_pnls), 2), "net_pnl_usd": round(sum(manual_pnls), 2),
        "open_positions": len(manual_positions),
        "open_unrealized_pnl": round(manual_open_unreal, 2),
    }
    wins = sum(1 for t in trades if t["pnl"] > 0)
    created_ts = _iso_ts(state.get("created_at")) or int(now.timestamp())
    trades_per_day = round(fees_module.trades_per_day(len(trades), created_ts, int(now.timestamp())), 2)
    market_checks = []
    for sym in bot["symbols"]:
        info = (state.get("market") or {}).get(sym)
        if info:
            mkt_check = dict(info, pair=sym)
            if not mkt_check.get("exit_plan"):
                plan_side = "long"
                if positions:
                    plan_side = positions[0].get("side", "long")
                elif _short_allowed(bot):
                    plan_side = "short"
                plan_stop = positions[0].get("stop_price") if positions else None
                if plan_stop is None:
                    plan_stop = rules.stop_for(profile, mkt_check.get("price"), mkt_check.get("atr"), side=plan_side)
                plan_entry = positions[0].get("entry_price") if positions else mkt_check.get("price")
                fee_rate = maker_fee if bot.get("maker_entry") else taker_fee
                plan = rules.exit_plan(profile, plan_side, tf_label(profile),
                                       level=mkt_check.get("exit_level", mkt_check.get("ma")),
                                       stop=plan_stop, entry=plan_entry, fee_rate=fee_rate)
                mkt_check["exit_plan"] = plan
                mkt_check["exit_level"] = plan.get("level")
                mkt_check["exit_plan_text"] = plan.get("text", "")
            market_checks.append(mkt_check)
    curve = _thin_curve(state)
    peak_shown = state["peak_equity"]
    dd_shown = state["max_drawdown_pct"]
    if pool_member:
        curve = [dict(p, e=round(slice_amt + (float(p.get("e", raw_start)) - raw_start), 2),
                      c=round(slice_amt + (float(p.get("c", raw_start)) - raw_start), 2))
                 for p in curve]
        peak_shown, dd_shown = _slice_drawdown(state, raw_start, slice_amt, equity)
    if curve:
        curve[-1] = {"t": iso(now), "ts": int(now.timestamp()), "e": round(equity, 2)}
    else:
        curve = [{"t": iso(now), "ts": int(now.timestamp()), "e": round(equity, 2)}]
    ai_doc = news_doc.get("ai") or {}
    lev = _leverage(bot)
    maker = bool(bot.get("maker_entry"))
    strategy = profile.get("strategy", "trend")
    short_allowed = strategy == "daytrade" or _short_allowed(bot)
    pending_orders = []
    for sym, order in (state.get("pending") or {}).items():
        item = dict(order, pair=sym, order_type="maker_limit", kind="entry",
                    fill_rule=f"limit fill within {order.get('expires_candles')} candles")
        pending_orders.append(item)
    for sym, order in (state.get("pending_entry") or {}).items():
        item = dict(order, pair=sym, order_type="next_open_entry", kind="entry", fill_rule="fills at next open")
        if order.get("signal_ts") is not None:
            item["signal_time"] = iso_from_ts(int(order["signal_ts"]))
        pending_orders.append(item)
    for sym, order in (state.get("pending_exit") or {}).items():
        pos = state["positions"].get(sym) or {}
        item = dict(order, pair=sym, order_type="next_open_exit", kind="exit",
                    side=order.get("side") or pos.get("side", "long"),
                    fill_rule="fills at next open")
        if order.get("signal_ts") is not None:
            item["signal_time"] = iso_from_ts(int(order["signal_ts"]))
        pending_orders.append(item)
    lev_max_bot = _leverage_max(bot)
    risk_mode, risk_value = _risk_args(bot, profile)
    planned, risk_note = ledger.risk_amount_for(equity, risk_mode, risk_value)
    if lev >= LEVERAGE_WARN:
        shown = lev
        lev_warning = (f"WARNING: this bot can use up to {shown:g}x leverage (set to {lev:g}x now). "
                       f"A {100.0 / shown:.1f}% move against the position reaches the liquidation price at {shown:g}x "
                       f"and can lose the margin in that position. Funding is charged on the borrowed part "
                       f"(paper estimate {FUNDING_RATE_ANNUAL * 100:g}% a year, about ${FUNDING_RATE_ANNUAL * 1000 / 365:.2f} per $1,000 borrowed per day). "
                       f"Risk per trade is {risk_note}; that only holds if the stop fills. "
                       f"Gaps and fast moves can lose more.")
    else:
        lev_warning = ""
    # The loss calculator block for the bot page: the open position, or an example
    # from the latest market check for a flat day trading bot.
    calculator = None
    if positions:
        p = positions[0]
        calculator = {
            "kind": "position", "pair": p["pair"], "side": p["side"], "entry": p["entry_price"],
            "stop": p["stop_price"], "stop_distance": round(abs(p["entry_price"] - p["stop_price"]), 6),
            "stop_distance_pct": p.get("stop_distance_pct"), "risk_mode": p.get("risk_mode"),
            "risk_setting": p.get("risk_setting"), "risk_amount": p["risk_amount"],
            "risk_planned": p.get("risk_planned"), "risk_pct": p["risk_pct"],
            "qty": p["qty"], "notional": p["notional"], "margin": p["margin_used"],
            "leverage_used": p["leverage"], "leverage_set": p.get("leverage_set"), "leverage_max": lev_max_bot,
            "liquidation_price": p["liquidation_price"], "liq_distance_pct": p.get("distance_to_liquidation_pct_entry"),
            "liq_gap": p.get("liq_gap"), "round_trip_fee": p["round_trip_fee"],
            "effective_leverage_cap": p.get("effective_leverage_cap"),
            "bracket": p.get("bracket"), "bracket_capped": p.get("bracket_capped"),
            "maintenance_margin_rate": p.get("maintenance_margin_rate"),
            "entry_fee": p["entry_fee"], "fee_mode": p["fee_mode"],
            "funding_est_per_day": p.get("funding_est_per_day"),
            "funding_rate_annual_pct": FUNDING_RATE_ANNUAL * 100.0,
            "borrow_est_per_day": p.get("borrow_est_per_day"),
            "borrow_rate_daily_pct": p.get("borrow_rate_daily_pct"),
            "borrow_note": p.get("borrow_note") if p.get("side") == "short" else "",
            "exit_plan": p.get("exit_plan"), "exit_plan_text": p.get("exit_plan_text", ""),
            "exit_plan_lines": p.get("exit_plan_lines", []),
            "exit_level": p.get("exit_level"), "exit_rule": p.get("exit_rule", ""),
            "stop_line": p.get("stop_line", ""), "trailing_line": p.get("trailing_line", ""),
        }
    elif strategy == "daytrade":
        for sym in bot["symbols"]:
            info = (state.get("market") or {}).get(sym) or {}
            price = info.get("price")
            side = info.get("trend_4h")
            if not price or side not in ("long", "short"):
                continue
            trg = {"atr": info.get("atr"), "swing_low": info.get("swing_low"), "swing_high": info.get("swing_high")}
            dparams_calc = daytrade.params_from_profile(profile)
            stop = daytrade.stop_for_signal(side, price, trg, stop_atr=dparams_calc["stop_atr"])
            if stop is None:
                continue
            fee_rate = maker_fee if maker else taker_fee
            c = ledger.calc_trade(equity, pool_cash if pool_member else state["cash"], price, stop, fee_rate=fee_rate,
                                  side=side, leverage=lev, leverage_max=lev_max_bot, risk_mode=risk_mode,
                                  risk_value=risk_value, exit_fee_rate=taker_fee, pair=sym)
            if c["skip"]:
                calculator = {"kind": "example", "pair": sym, "side": side, "entry": price, "skip": True,
                              "reason": c["reason"], "risk_planned": c["risk_planned"]}
            else:
                calculator = {
                    "kind": "example", "pair": sym, "side": side, "entry": price, "stop": stop,
                    "stop_distance": c["stop_distance"], "stop_distance_pct": c["stop_distance_pct"],
                    "risk_mode": risk_mode, "risk_setting": risk_value, "risk_amount": c["risk_amount"],
                    "risk_planned": c["risk_planned"], "risk_pct": (c["risk_amount"] / equity * 100.0) if equity else 0.0,
                    "qty": c["qty"], "notional": c["notional"], "margin": c["margin"],
                    "leverage_used": c["leverage_used"], "leverage_set": lev, "leverage_max": lev_max_bot,
                    "liquidation_price": c["liquidation_price"], "liq_distance_pct": c["liq_distance_pct"],
                    "liq_gap": c["liq_gap"], "effective_leverage_cap": c.get("effective_leverage_cap"),
                    "bracket": c.get("bracket"), "bracket_capped": c.get("bracket_capped"),
                    "maintenance_margin_rate": c.get("maintenance_margin_rate"),
                    "round_trip_fee": c["round_trip_fee"],
                    "entry_fee": c["entry_fee"], "fee_mode": "maker" if maker else "taker",
                    "funding_est_per_day": c["funding_est_per_day"],
                    "funding_rate_annual_pct": FUNDING_RATE_ANNUAL * 100.0,
                    "exit_plan": info.get("exit_plan"), "exit_plan_text": (info.get("exit_plan") or {}).get("text", ""),
                    "exit_plan_lines": (info.get("exit_plan") or {}).get("lines", []),
                    "exit_level": info.get("exit_level"), "exit_rule": (info.get("exit_plan") or {}).get("exit_rule", ""),
                    "stop_line": (info.get("exit_plan") or {}).get("stop_line", ""),
                    "trailing_line": (info.get("exit_plan") or {}).get("trailing_line", ""),
                }
            break
    price_history = {}
    for sym in bot["symbols"]:
        series = (state.get("price_history") or {}).get(sym) or []
        if series:
            price_history[sym] = [dict(p) for p in series[-360:]]
    sc_state = _slice_scorecard_state(state, raw_start, slice_amt) if pool_member else state
    score = scorecard.build_scorecard(bot, sc_state, equity, now, enabled=bool(bot.get("enabled", True)))
    score["id"] = bid
    score["name"] = bot["name"]
    challenge_payload = None
    if _is_challenge(bot):
        challenge_payload = challenge_module.status(bot["challenge"], equity, now)
        challenge_payload["bot_id"] = bid
        challenge_payload["bot_name"] = bot["name"]
        challenge_payload["rule_line"] = CHALLENGE_RULE_LINE
        challenge_payload["floor"] = round(kill_floor, 2) if kill_floor is not None else None
        challenge_payload["distance_to_floor_usd"] = (round(equity - kill_floor, 2)
                                                   if kill_floor is not None else None)
        challenge_payload["distance_to_floor_pct"] = (round((equity - kill_floor) / equity * 100.0, 2)
                                                    if (kill_floor is not None and equity > 0) else None)
        challenge_payload["trades"] = int(score.get("trades") or 0)
        challenge_payload["wins"] = int(score.get("wins") or 0)
        challenge_payload["win_rate_pct"] = score.get("win_rate_pct")
        challenge_payload["dead"] = bool(state.get("dead") or killed or state.get("stopped"))
        challenge_payload["old_run"] = dict(CHALLENGE_OLD_RUN)

    # Binance bracket table and effective leverage cap for each pair.
    bracket_info = []
    for sym in bot["symbols"]:
        table = brackets_module.table_for_pair(sym, leverage_set=lev, leverage_max=lev_max_bot)
        if not table:
            continue
        ref_notional = 0.0
        for p in positions:
            if p["pair"] == sym:
                ref_notional = float(p.get("notional") or 0.0)
        if ref_notional <= 0 and calculator and calculator.get("pair") == sym and not calculator.get("skip"):
            ref_notional = float(calculator.get("notional") or 0.0)
        b = brackets_module.bracket_for_notional(sym, ref_notional)
        eff = brackets_module.effective_leverage_cap(sym, ref_notional, lev, lev_max_bot)
        bracket_info.append({
            "pair": sym, "symbol": brackets_module.symbol_for_pair(sym),
            "leverage_set": lev, "leverage_max": lev_max_bot,
            "reference_notional": round(ref_notional, 2),
            "effective_leverage_cap": eff,
            "bracket_max_leverage": float(b["max_leverage"]) if b else None,
            "maintenance_margin_rate": float(b["maintenance_margin_rate"]) if b else 0.0,
            "bracket": b, "table": table,
        })

    # Calculator check from the latest market data (works even when the bot is flat).
    calculator_check = calculator
    if calculator_check is None:
        for sym in bot["symbols"]:
            info = (state.get("market") or {}).get(sym) or {}
            price = info.get("price")
            if not price or price <= 0:
                continue
            side = info.get("trend_4h") if strategy == "daytrade" else "long"
            if side not in ("long", "short"):
                continue
            stop = None
            if strategy == "daytrade":
                trg = {"atr": info.get("atr"), "swing_low": info.get("swing_low"), "swing_high": info.get("swing_high")}
                stop = daytrade.stop_for_signal(side, price, trg, stop_atr=daytrade.params_from_profile(profile)["stop_atr"])
            else:
                stop = rules.stop_for(profile, price, info.get("atr"), side=side)
            if stop is None:
                continue
            fee_rate = maker_fee if maker else taker_fee
            c = ledger.calc_trade(equity, pool_cash if pool_member else state["cash"], price, stop,
                                  fee_rate=fee_rate, side=side, leverage=lev, leverage_max=lev_max_bot,
                                  risk_mode=risk_mode, risk_value=risk_value,
                                  exit_slippage=_slip_rate(bot, sym), exit_fee_rate=taker_fee, pair=sym)
            if c["skip"]:
                calculator_check = {"kind": "calculator_check", "pair": sym, "side": side, "entry": price,
                                    "stop": stop, "skip": True, "reason": c["reason"],
                                    "risk_planned": c["risk_planned"], "skip_code": c.get("skip_code", ""),
                                    "leverage_set": lev, "effective_leverage_cap": c.get("effective_leverage_cap"),
                                    "bracket": c.get("bracket"), "bracket_capped": c.get("bracket_capped"),
                                    "maintenance_margin_rate": c.get("maintenance_margin_rate")}
            else:
                calculator_check = {
                    "kind": "calculator_check", "pair": sym, "side": side, "entry": price, "stop": stop,
                    "stop_distance": c["stop_distance"], "stop_distance_pct": c["stop_distance_pct"],
                    "risk_mode": risk_mode, "risk_setting": risk_value, "risk_amount": c["risk_amount"],
                    "risk_planned": c["risk_planned"], "risk_pct": (c["risk_amount"] / equity * 100.0) if equity else 0.0,
                    "qty": c["qty"], "notional": c["notional"], "margin": c["margin"],
                    "leverage_used": c["leverage_used"], "leverage_set": lev, "leverage_max": lev_max_bot,
                    "effective_leverage_cap": c.get("effective_leverage_cap"),
                    "liquidation_price": c["liquidation_price"], "liq_distance_pct": c["liq_distance_pct"],
                    "liq_gap": c["liq_gap"], "bracket": c.get("bracket"),
                    "bracket_capped": c.get("bracket_capped"),
                    "maintenance_margin_rate": c.get("maintenance_margin_rate"),
                    "round_trip_fee": c["round_trip_fee"], "entry_fee": c["entry_fee"],
                    "fee_mode": "maker" if maker else "taker", "funding_est_per_day": c["funding_est_per_day"],
                    "funding_rate_annual_pct": FUNDING_RATE_ANNUAL * 100.0,
                    "exit_plan": info.get("exit_plan"), "exit_plan_text": (info.get("exit_plan") or {}).get("text", ""),
                    "exit_plan_lines": (info.get("exit_plan") or {}).get("lines", []),
                    "exit_level": info.get("exit_level"), "exit_rule": (info.get("exit_plan") or {}).get("exit_rule", ""),
                    "stop_line": (info.get("exit_plan") or {}).get("stop_line", ""),
                    "trailing_line": (info.get("exit_plan") or {}).get("trailing_line", ""),
                }
            break

    backtest_doc = _read_json(os.path.join(paths.bot_dir(bid), "backtest.json"))
    return {
        "id": bid, "name": bot["name"], "market": bot["market"], "symbols": bot["symbols"],
        "strategy": strategy, "strategy_id": (bot.get("strategy_id") or
            ("crypto-volume-breakout" if strategy == "volume-breakout" else
             ("crypto-pinbar" if strategy == "pinbar" else strategies_module.strategy_for_engine(strategy)))),
        "short_allowed": short_allowed, "allow_shorts": bool(bot.get("allow_shorts")),
        "short_borrow_rate_daily_pct": SHORT_BORROW_RATE_DAILY * 100.0,
        "short_borrow_note": ("Paper assumption: " + _short_borrow_text() + " while a short is open. Not a real borrow rate."),
        "note": bot.get("note", ""), "calculator": calculator,
        "calculator_check": calculator_check,
        "brackets": bracket_info,
        "bracket_table": bracket_info[0]["table"] if bracket_info else [],
        "effective_leverage_cap": bracket_info[0]["effective_leverage_cap"] if bracket_info else None,
        "bracket": bracket_info[0]["bracket"] if bracket_info else None,
        "backtest": backtest_doc,
        "pool_member": pool_member, "pool_slice": slice_amt,
        "pool_free_cash": bot.get("_pool_free_cash"),
        "pool_total": pool_module.POOL_TOTAL if bot.get("_pool_summary") else None,
        "pool_allocated": (bot.get("_pool_summary") or {}).get("allocated") if bot.get("_pool_summary") else None,
        "slice_lost": bool(pool_member and (equity <= 0 or pool_cash <= 0)),
        "slice_equity": round(equity, 2), "slice_cash": round(pool_cash, 2),
        "carried_pnl": round(carried_pnl, 2), "raw_equity": round(raw_equity, 2),
        "raw_cash": round(state["cash"], 2), "legacy_starting_balance": raw_start,
        "risk_mode": risk_mode, "risk_value": risk_value, "risk_note": risk_note,
        "aggressiveness": bot.get("aggressiveness"),
        "drawdown_pause_pct": _drawdown_limit(bot),
        "day_entry": bot.get("day_entry", "current"), "day_exit": bot.get("day_exit", "filter_flip"),
        "liq_gap": LIQ_GAP,
        "leverage": lev, "leverage_max": lev_max_bot, "leverage_warning": lev_warning,
        "maker_entry": maker, "entry_mode": "maker" if maker else "taker",
        "entry_mode_label": (f"maker entry (limit at the signal price, {fee_pct_text(maker_fee)} fee, cancelled if not filled)" if maker
                             else f"taker entry (market at the next candle open, {fee_pct_text(taker_fee)} fee)"),
        "fee_model": f"{fee_pct_text(maker_fee)} maker / {fee_pct_text(taker_fee)} taker",
        "fee_model_label": fee_model["label"],
        "fee_source": fee_model["source"],
        "fill_rule": "Entries and rule-based exits fill at the next candle open after the signal candle (fills at next open), with slippage and gap rules. Stops and liquidation still work inside the bar.",
        "slippage_model": (f"measured per-symbol $10k p90 slippage per fill ({', '.join(f'{k} {v:g} bps' for k, v in SLIPPAGE_BY_SYMBOL_BPS.items())})"
                           if slip_mode == "measured"
                           else f"{SLIPPAGE * 10000:.2f} bps per fill"),
        "slippage_mode": slip_mode,
        "slippage_source": SLIPPAGE_SOURCE,
        "wallet": float(bot["wallet"]),
        "recent_changes": (state.get("config_changes") or [])[-5:],
        "duration_days": duration_days, "loss_cap_usd": loss_cap_usd,
        "stopped": stopped, "stop_reason": state.get("stop_reason") or "",
        "stop_kind": state.get("stop_kind") or "", "stopped_at": state.get("stopped_at") or "",
        "kill_triggered": killed, "kill_reason": kill_reason, "dead": bool(state.get("dead") or killed),
        "kill_floor": round(kill_floor, 2) if kill_floor is not None else None,
        "kill_start_equity": round(kill_start, 2) if kill_start is not None else None,
        "equity_kill_pct": kill_pct,
        "run_started_at": run_started_at, "run_started_ts": run_started_ts,
        "run_start_equity": round(run_start_equity, 2),
        "run_ends_at": iso_from_ts(run_end_ts) if run_end_ts is not None else None,
        "run_ends_ts": run_end_ts, "time_left_seconds": time_left_seconds,
        "loss_cap_used_usd": round(loss_cap_used, 2),
        "loss_cap_remaining_usd": round(loss_cap_remaining, 2) if loss_cap_remaining is not None else None,
        "pending_orders": pending_orders,
        "funding_paid": round(state.get("funding_paid", 0.0), 2),
        "funding_rate_annual_pct": FUNDING_RATE_ANNUAL * 100.0,
        "funding_note": "Paper estimate: 8% a year on the borrowed part (notional minus margin). Not a real charge.",
        "data_source": bot["data_source"], "enabled": bool(bot.get("enabled", True)), "paused": paused,
        "scorecard_exempt": bool(bot.get("scorecard_exempt")), "scorecard": score,
        "challenge": challenge_payload,
        "profile": profile["name"], "profile_label": profile["label"],
        "starting_balance": start, "equity": round(equity, 2),
        "cash": round(pool_cash if pool_member else state["cash"], 2),
        "pnl": round(equity - start, 2), "pnl_pct": ((equity - start) / start * 100.0) if start else 0.0,
        "today_pnl": round(today_pnl, 2),
        "today_pnl_pct": (today_pnl / baseline * 100.0) if baseline else 0.0,
        "fees_paid": round(state["fees_paid"], 2), "peak_equity": round(peak_shown, 2),
        "max_drawdown_pct": dd_shown, "drawdown_limit_pct": _drawdown_limit(bot),
        "entries_blocked_by_drawdown": (not _is_challenge(bot)) and max(dd_shown, ((peak_shown - equity) / peak_shown * 100.0) if peak_shown > 0 else 0.0) >= _drawdown_limit(bot),
        "rules_version": state.get("rules_version"), "last_check": state.get("last_check"),
        "last_gap": state.get("last_gap"),
        "timeframe": profile["timeframe"], "trades_per_day": trades_per_day,
        "fee_warning": "" if strategy == "orb" else fees_module.fee_warning_text(profile["timeframe"], bot.get("data_source")),
        "open_positions": positions, "recent_trades": recent_trades,         "market_checks": market_checks, "curve": curve,
        "price_history": price_history,
        "auto_tune": bot.get("auto_tune"),
        "brain": brain_module.snapshot(bot, paths),
        "stats": {"closed_trades": len(trades), "wins": wins, "losses": len(trades) - wins,
                  "win_rate_pct": (wins / len(trades) * 100.0) if trades else None},
        "manual_stats": manual_stats, "manual_open": bool(manual_positions),
        "manual_positions": [p for p in positions if p.get("manual")],
        "manual_result": _read_json(os.path.join(paths.bot_dir(bid), "manual_result.json")),
        "news": (news_doc.get("items") or [])[:12],
        "news_updated_at": news_doc.get("updated_at"),
        "ai": {"note": ai_doc.get("note", ""), "at": ai_doc.get("at", ""), "tokens": ai_doc.get("tokens", 0),
               "headlines": ai_doc.get("headlines", 0), "model": ai_doc.get("model", ""),
               "enabled": ai_module.ai_enabled()},
        "recent_log": tail_jsonl(paths.bot_log(bid), LOG_TAIL),
        "settings": {"ma_period": profile.get("ma_period"), "breakout": profile.get("breakout"), "exit_ma": profile.get("exit_ma"),
                     "volume_lookback": profile.get("volume_lookback"), "volume_factor": profile.get("volume_factor"),
                     "volume_gate": bool(profile.get("volume_gate", False)),
                     "volume_direction": bool(profile.get("volume_direction", False)),
                     "entry_type": profile.get("entry_type"),
                     "session": profile.get("session"),
                     "break_even_after_r": profile.get("break_even_after_r"),
                     "take_profit_r": profile.get("take_profit_r", 0.0),
                     "pivot_n": profile.get("pivot_n"), "wick_ratio": profile.get("wick_ratio"),
                     "trend_ma": profile.get("trend_ma"), "fresh_breakout": profile.get("fresh_breakout"),
                     "pullback_n": profile.get("pullback_n"), "pullback_test": profile.get("pullback_test"),
                     "stop": stop_description(profile), "risk_pct": profile["risk_pct"] * 100.0,
                     "stop_mode": profile.get("stop_mode"), "stop_value": profile.get("stop_value"),
                     "atr_period": profile.get("atr_period"), "slope_lb": profile.get("slope_lb"),
                     "band_candle_minutes": profile.get("band_candle_minutes"),
                     "stop_atr": profile.get("stop_atr"), "exit_mode": profile.get("exit_mode"),
                     "max_band_atr": profile.get("max_band_atr"),
                     "profile_slippage": profile.get("slippage"),
                     "auto_tune": bot.get("auto_tune"),
                     "candle_minutes": profile["candle_minutes"], "daily_only": profile["daily_only"],
                     "timeframe": profile["timeframe"],
                     "strategy": strategy, "allow_shorts": bool(bot.get("allow_shorts")),
                     "short_borrow_rate_daily_pct": SHORT_BORROW_RATE_DAILY * 100.0,
                     "leverage": lev, "leverage_max": lev_max_bot,
                     "risk_mode": risk_mode, "risk_value": risk_value,
                     "liq_gap": LIQ_GAP,
                     "day_entry": bot.get("day_entry", "current"), "day_exit": bot.get("day_exit", "filter_flip"),
                     "maker_entry": maker, "entry_mode": "maker" if maker else "taker",
                     "maker_fee_pct": round(maker_fee * 100.0, 4), "taker_fee_pct": round(taker_fee * 100.0, 4),
                     "slippage_mode": slip_mode,
                     "slippage_pct": round(SLIPPAGE * 100.0, 5),
                     "slippage_bps": SLIPPAGE * 10000.0,
                     "slippage_by_symbol_bps": SLIPPAGE_BY_SYMBOL_BPS,
                     "fee_model": fee_model["label"], "fee_source": fee_model["source"],
                     "slippage_source": SLIPPAGE_SOURCE,
                     "round_trip_cost_pct": round(fees_module.round_trip_for(maker, maker=maker_fee, taker=taker_fee), 3),
                     "taker_round_trip_cost_pct": round(fees_module.round_trip_pct(taker_fee), 3),
                     "maker_round_trip_cost_pct": round(fees_module.maker_round_trip_pct(taker=taker_fee, maker=maker_fee), 3),
                     "fast": profile["timeframe"] in fees_module.FAST_TIMEFRAMES},
    }


def combined_curve(bots, limit=320):
    """One equity line across all bots: same start, each bot's last value carried forward."""
    stamps = sorted({p["ts"] for b in bots for p in b["curve"] if p.get("ts")})
    if not stamps:
        return []
    series = []
    for b in bots:
        series.append(([(p["ts"], p["e"], p["t"]) for p in b["curve"] if p.get("ts")], b["starting_balance"]))
    out = []
    for ts in stamps:
        total, label = 0.0, None
        for pts, start in series:
            val, when = start, None
            for t, e, label_t in pts:
                if t <= ts:
                    val, when = e, label_t
                else:
                    break
            total += val
            if when and (label is None or when > label):
                label = when
        out.append({"ts": ts, "t": label or iso_from_ts(ts), "e": round(total, 2)})
    if len(out) > limit:
        step = math.ceil(len(out) / limit)
        out = out[::step] + ([out[-1]] if (len(out) - 1) % step else [])
    return out


def build_feed(bot_regs, bots, paths, now, limit=200):
    """Trade feed items across all bots, newest first.

    Closed trades carry the marks recorded while open; active positions carry
    the marks recorded so far. Old state records without marks still load with
    an empty marks list (the page then draws no sparkline).
    """
    now_iso = iso(now)
    snapshots = {b["id"]: b for b in bots}
    feed = []
    for bot in bot_regs.get("bots", []):
        bid = bot["id"]
        snap = snapshots.get(bid)
        if snap is None:
            continue
        state = load_state(paths.bot_state(bid), now_iso, bot["wallet"])
        open_by_pair = {p["pair"]: p for p in snap.get("open_positions", [])}
        for pair, pos in (state.get("positions") or {}).items():
            live = open_by_pair.get(pair, {})
            marks = [dict(m) for m in (pos.get("marks") or [])]
            qty = pos.get("qty", 0.0)
            entry_price = pos.get("entry_price", 0.0)
            notional = live.get("notional", qty * entry_price)
            sort_ts = marks[-1].get("ts") if marks else (_iso_ts(pos.get("entry_time")) or 0)
            feed.append({
                "key": f"active|{bid}|{pair}", "bot_id": bid, "bot_name": bot["name"],
                "market": bot["market"], "status": "active", "pair": pair,
                "side": pos.get("side", "long"),
                "leverage": live.get("leverage", pos.get("leverage", 1.0)),
                "qty": qty, "notional": round(notional, 2),
                "margin": round(live.get("margin_used", pos.get("margin", 0.0)), 2),
                "entry_price": entry_price, "entry_time": pos.get("entry_time"),
                "exit_price": None, "exit_time": None, "exit_kind": None,
                "pnl": round(live.get("unrealized_pnl", 0.0), 2),
                "pnl_pct": live.get("unrealized_pnl_pct", 0.0),
                "fees": round(pos.get("entry_fee", 0.0), 2),
                "manual": False, "entry_reason": pos.get("entry_reason"), "exit_reason": None,
                "marks": marks, "sort_ts": int(sort_ts or 0),
            })
        for pair, pos in (state.get("manual_positions") or {}).items():
            live = open_by_pair.get(pair, {})
            marks = [dict(m) for m in (pos.get("marks") or [])]
            qty = pos.get("qty", 0.0)
            entry_price = pos.get("entry_price", 0.0)
            notional = live.get("notional", qty * entry_price)
            sort_ts = marks[-1].get("ts") if marks else (_iso_ts(pos.get("entry_time")) or 0)
            feed.append({
                "key": f"active|{bid}|manual|{pair}", "bot_id": bid, "bot_name": bot["name"],
                "market": bot["market"], "status": "active", "pair": pair,
                "side": pos.get("side", "long"),
                "leverage": live.get("leverage", pos.get("leverage", 1.0)),
                "qty": qty, "notional": round(notional, 2),
                "margin": round(live.get("margin_used", pos.get("margin", 0.0)), 2),
                "entry_price": entry_price, "entry_time": pos.get("entry_time"),
                "exit_price": None, "exit_time": None, "exit_kind": None,
                "pnl": round(live.get("unrealized_pnl", 0.0), 2),
                "pnl_pct": live.get("unrealized_pnl_pct", 0.0),
                "fees": round(pos.get("entry_fee", 0.0), 2),
                "manual": True, "entry_reason": "manual", "exit_reason": None,
                "marks": marks, "sort_ts": int(sort_ts or 0),
            })
        for t in state.get("trades", []):
            marks = [dict(m) for m in (t.get("marks") or [])]
            qty = t.get("qty", 0.0)
            entry_price = t.get("entry_price", 0.0)
            sort_ts = (_iso_ts(t.get("exit_time"))
                       or (marks[-1].get("ts") if marks else None)
                       or _iso_ts(t.get("entry_time")) or 0)
            feed.append({
                "key": f"closed|{bid}|{t.get('id') or t.get('entry_time')}",
                "bot_id": bid, "bot_name": bot["name"], "market": bot["market"],
                "status": "closed", "pair": t.get("pair"),
                "side": t.get("side", "long"),
                "leverage": t.get("leverage", 1.0),
                "qty": qty, "notional": round(qty * entry_price, 2),
                "margin": round(qty * entry_price / float(t.get("leverage", 1.0) or 1.0), 2),
                "entry_price": entry_price, "entry_time": t.get("entry_time"),
                "exit_price": t.get("exit_price"), "exit_time": t.get("exit_time"),
                "exit_kind": t.get("exit_kind"),
                "pnl": round(t.get("pnl", 0.0), 2), "pnl_pct": t.get("pnl_pct", 0.0),
                "fees": round(t.get("fees", 0.0), 2),
                "manual": bool(t.get("manual")), "entry_reason": t.get("entry_reason"),
                "exit_reason": t.get("exit_reason"),
                "marks": marks, "sort_ts": int(sort_ts or 0),
            })
        for t in (state.get("manual_trades") or []):
            marks = [dict(m) for m in (t.get("marks") or [])]
            qty = t.get("qty", 0.0)
            entry_price = t.get("entry_price", 0.0)
            sort_ts = (_iso_ts(t.get("exit_time"))
                       or (marks[-1].get("ts") if marks else None)
                       or _iso_ts(t.get("entry_time")) or 0)
            feed.append({
                "key": f"closed|{bid}|manual|{t.get('id') or t.get('entry_time')}",
                "bot_id": bid, "bot_name": bot["name"], "market": bot["market"],
                "status": "closed", "pair": t.get("pair"),
                "side": t.get("side", "long"),
                "leverage": t.get("leverage", 1.0),
                "qty": qty, "notional": round(qty * entry_price, 2),
                "margin": round(t.get("margin", qty * entry_price / float(t.get("leverage", 1.0) or 1.0)), 2),
                "entry_price": entry_price, "entry_time": t.get("entry_time"),
                "exit_price": t.get("exit_price"), "exit_time": t.get("exit_time"),
                "exit_kind": "manual", "exit_trigger": t.get("exit_trigger"),
                "pnl": round(t.get("pnl", 0.0), 2), "pnl_pct": t.get("pnl_pct", 0.0),
                "fees": round(t.get("fees", 0.0), 2),
                "manual": True, "entry_reason": "manual", "exit_reason": "manual",
                "marks": marks, "sort_ts": int(sort_ts or 0),
            })
    feed.sort(key=lambda x: (x["sort_ts"], x["entry_time"] or "", x["key"]), reverse=True)
    return feed[:limit]


def build_dashboard(bots_reg, paths, now, heartbeat_ts=None):
    now_iso = iso(now)
    bots = []
    for bot in bots_reg["bots"]:
        bot = dict(bot)
        if not bot.get("enabled", True):
            snap = bot_snapshot(bot, paths, now)
            snap["paused"] = True
            bots.append(snap)
        else:
            bots.append(bot_snapshot(bot, paths, now))
    pool_doc = pool_module.load_pool(paths.pool)
    pool_sum = None
    if pool_doc is not None:
        pool_sum = pool_module.summary(pool_doc, bots_reg["bots"])
        by_id = {b["id"]: b for b in bots}
        for item in pool_sum["slices"]:
            snap = by_id.get(item["bot_id"])
            if snap:
                item.update({
                    "equity": snap["equity"], "pnl": snap["pnl"], "pnl_pct": snap["pnl_pct"],
                    "slice_equity": snap.get("slice_equity"), "slice_cash": snap.get("slice_cash"),
                    "slice_lost": bool(snap.get("slice_lost")),
                    "pool_member": bool(snap.get("pool_member")),
                })
    starting = sum(b["starting_balance"] for b in bots)
    equity = sum(b["equity"] for b in bots)
    today = sum(b["today_pnl"] for b in bots)
    gaps = [b.get("last_gap") for b in bots if (b.get("last_gap") or {}).get("end_ts")]
    latest_gap = max(gaps, key=lambda g: g["end_ts"]) if gaps else None
    scorecards = []
    for b in bots:
        sc = dict(b.get("scorecard") or {})
        sc.update({"id": b["id"], "name": b["name"], "enabled": b.get("enabled", True),
                   "paused": b.get("paused", False), "stopped": b.get("stopped", False),
                   "stop_reason": b.get("stop_reason", "")})
        scorecards.append(sc)
    scorecards.sort(key=scorecard.sort_key)
    portfolio_state = _portfolio_state(paths)
    portfolio_snap = _portfolio_snapshot(paths, bots_reg, now, state_doc=portfolio_state)
    return {
        "generated_at": now_iso,
        "heartbeat_ts": int(heartbeat_ts if heartbeat_ts is not None else now.timestamp()),
        "paper_only": True,
        "last_gap": latest_gap,
        "global_paused": os.path.exists(paths.paused_file),
        "scorecard_rules": scorecard.SCORECARD_RULES,
        "scorecards": scorecards,
        "auto_pauses": read_auto_pauses(paths.auto_pause_log, 20),
        "alerts": {"recent": notify.load_store(paths.alert_store).get("recent", [])[-5:],
                   "last_result": notify.load_store(paths.alert_store).get("last_result")},
        "pool": pool_sum,
        "portfolio": portfolio_snap,
        "saved_profiles": saved_profiles_module.list_profiles(paths.root),
        "total": {
            "starting": round(starting, 2), "equity": round(equity, 2), "pnl": round(equity - starting, 2),
            "pnl_pct": ((equity - starting) / starting * 100.0) if starting else 0.0,
            "today_pnl": round(today, 2),
            "today_pnl_pct": (today / (equity - today) * 100.0) if (equity - today) else 0.0,
            "bots": len(bots), "bots_on": sum(1 for b in bots if b["enabled"] and not b["paused"] and not b.get("stopped")),
            "open_positions": sum(len(b["open_positions"]) for b in bots),
            "trades": sum(b["stats"]["closed_trades"] for b in bots),
            "fees_paid": round(sum(b["fees_paid"] for b in bots), 2),
            "pool_total": round(pool_sum["total"], 2) if pool_sum else None,
            "pool_allocated": round(pool_sum["allocated"], 2) if pool_sum else None,
            "pool_free_cash": round(pool_sum["free_cash"], 2) if pool_sum else None,
            "pool_invariant_ok": bool(pool_sum["invariant_ok"]) if pool_sum else None,
            "pool_member_equity": round(sum(b["equity"] for b in bots if b.get("pool_member")), 2),
            "challenge_equity": round(sum(b["equity"] for b in bots if not b.get("pool_member")), 2),
        },
        "curve": combined_curve(bots),
        "feed": build_feed(bots_reg, bots, paths, now),
        "bots": bots,
    }


def write_dashboard(bots_reg, paths, now, heartbeat_ts=None):
    doc = build_dashboard(bots_reg, paths, now, heartbeat_ts)
    _write_json_atomic(paths.dashboard, doc, only_if_changed=True)
    return doc


# --------------------------------------------------------------------------
# Run / pause
# --------------------------------------------------------------------------

def run_once(sources=None, paths=None, now=None, ai_client=None, news_opener=None):
    """Tick every bot in data/bots.json. Returns all log records of this run."""
    paths = paths or Paths()
    now = now or utcnow()
    ts = int(now.timestamp())
    bots_reg = registry_module.load_registry(paths.registry)
    if sources is None:
        sources = {}
        for bot in bots_reg["bots"]:
            if bot["data_source"] not in sources:
                try:
                    sources[bot["data_source"]] = get_source(bot["data_source"])
                except Exception:  # noqa: BLE001
                    sources[bot["data_source"]] = None
    global_paused = os.path.exists(paths.paused_file) or bool(_portfolio_state(paths)["kill_switch"].get("active"))
    records = []
    for bot in bots_reg["bots"]:
        if not bot.get("enabled", True):
            continue
        try:
            records.extend(tick_bot(bot, paths, now, ts, sources, ai_client=ai_client,
                                    news_opener=news_opener, global_paused=global_paused))
        except Exception as exc:  # noqa: BLE001 - one bot must never stop the others
            rec = Recorder(bot["id"], now)
            rec.add("ALL", "error", "ERROR", f"Bot {bot['id']} failed for an unexpected reason: {type(exc).__name__}: {exc}")
            rec.append_to(paths.bot_log(bot["id"]))
            _send_alert(notify.format_error(bot.get("name") or bot["id"],
                                            f"{type(exc).__name__}: {exc}"), paths)
            records.extend(rec.records)
    kill_event = _enforce_pool_kill_switch(paths, bots_reg, now)
    if kill_event:
        rec = Recorder("POOL", now)
        rec.add("ALL", "system", "POOL_KILL", kill_event["reason"], pool_equity=kill_event.get("pool_equity"),
                high_water_equity=kill_event.get("high_water_equity"),
                drawdown_pct=kill_event.get("drawdown_pct"), alert_ok=kill_event.get("alert_ok"))
        records.extend(rec.records)
    write_dashboard(bots_reg, paths, now, heartbeat_ts=ts)
    return records


OWNER_STOPPED_CLOSE_REASON = "CLOSED BY OWNER: bot stopped, position left open"


def close_paused_bot_positions(bot, paths, now, prices, reason=OWNER_STOPPED_CLOSE_REASON,
                               update_dashboard=True):
    """Close leftover open positions on a paused bot at market. Never resumes it.

    Normal taker fee, measured slippage and borrow/funding maths apply. The
    paused flag and PAUSED file stay untouched and history is kept.
    """
    bid = bot["id"]
    now_iso = iso(now)
    ts = int(now.timestamp())
    state = load_state(paths.bot_state(bid), now_iso, bot["wallet"])
    rec = Recorder(bid, now)
    closed = []
    for pair in list((state.get("positions") or {}).keys()):
        try:
            price = float((prices or {}).get(pair) or 0.0)
        except (TypeError, ValueError):
            price = 0.0
        if price <= 0:
            continue
        trade = _close(state, pair, price, now_iso, "owner_close", reason, rec, bot=bot,
                       apply_slippage=True, slippage_note=False)
        if trade:
            closed.append(pair)
    if not closed:
        return []
    ledger.mark(state, now_iso, ts, {p: float(prices[p]) for p in closed if (prices or {}).get(p)})
    rec.add("ALL", "system", "OWNER_CLOSE",
            f"{reason}. Closed {', '.join(closed)} at market price with normal fee, slippage and borrow maths. "
            f"The bot stays paused and is not restarted.")
    save_state(paths.bot_state(bid), state)
    rec.append_to(paths.bot_log(bid))
    _notify_records(rec.records, bot, paths)
    if update_dashboard:
        try:
            bots_reg = registry_module.load_registry(paths.registry)
            write_dashboard(bots_reg, paths, now)
        except Exception:  # noqa: BLE001 - closure is saved even if the snapshot fails
            pass
    return rec.records


def _enforce_pool_kill_switch(paths, bots_reg, now):
    """Update the pool high-water mark and trip the pool kill switch once."""
    pool_doc = pool_module.load_pool(getattr(paths, "pool", ""))
    if pool_doc is None:
        return None
    state_doc = _portfolio_state(paths)
    snap = _portfolio_snapshot(paths, bots_reg, now, state_doc=state_doc)
    start_equity = float(pool_doc.get("total", pool_module.POOL_TOTAL))
    updated, triggered = portfolio.apply_equity_check(state_doc, snap["pool_equity"], start_equity, now=now)
    portfolio.save_state(updated, paths.portfolio, now=now)
    if not triggered:
        return None
    reason = updated["kill_switch"]["reason"]
    set_pause(paths, True, reason=reason, now=now, send_alerts=False)
    alert_ok = False
    if not updated["kill_switch"].get("alert_sent"):
        msg = notify.format_pool_kill(updated["kill_switch"].get("trigger_equity"),
                                      updated["kill_switch"].get("trigger_high_water"),
                                      updated["kill_switch"].get("trigger_drawdown_pct"),
                                      updated["limits"]["kill_switch_drawdown_pct"], reason)
        alert_ok = bool(_send_alert(msg, paths))
        updated["kill_switch"]["alert_sent"] = True
        portfolio.save_state(updated, paths.portfolio, now=now)
    return {"reason": reason, "pool_equity": updated["kill_switch"].get("trigger_equity"),
            "high_water_equity": updated["kill_switch"].get("trigger_high_water"),
            "drawdown_pct": updated["kill_switch"].get("trigger_drawdown_pct"), "alert_ok": alert_ok}


def reset_pool_kill_switch(paths=None, now=None, reset_by="owner"):
    """Owner reset: clear the pool kill switch, reset its high-water mark and resume bots."""
    paths = paths or Paths()
    now = now or utcnow()
    bots_reg = registry_module.load_registry(paths.registry)
    state_doc = _portfolio_state(paths)
    snap = _portfolio_snapshot(paths, bots_reg, now, state_doc=state_doc)
    updated, was_active = portfolio.reset_kill_switch(state_doc, snap["pool_equity"], now=now, reset_by=reset_by)
    portfolio.save_state(updated, paths.portfolio, now=now)
    if was_active:
        set_pause(paths, False, now=now, send_alerts=False)
    else:
        write_dashboard(bots_reg, paths, now)
    return updated


def set_pause(paths, paused, reason="", bot_id=None, now=None, send_alerts=True):
    """Global kill switch (bot_id None) or one bot's pause switch."""
    paths = paths or Paths()
    now = now or utcnow()
    ts = int(now.timestamp())
    now_iso = iso(now)
    bots_reg = registry_module.load_registry(paths.registry)
    if bot_id is not None and bot_id not in [b["id"] for b in bots_reg["bots"]]:
        raise SystemExit(f"unknown bot id {bot_id!r}")
    targets = [b for b in bots_reg["bots"] if bot_id in (None, b["id"])]
    records = []
    if bot_id is None:
        was_paused = os.path.exists(paths.paused_file)
        if paused:
            os.makedirs(os.path.dirname(paths.paused_file), exist_ok=True)
            with open(paths.paused_file, "w", encoding="utf-8") as fh:
                fh.write((reason or "Paused by owner") + "\n")
            if not was_paused and send_alerts:
                for b in targets:
                    _send_alert(notify.format_pause(b.get("name") or b["id"],
                                                    reason or "Paused by owner", by="owner"), paths)
        elif os.path.exists(paths.paused_file):
            os.remove(paths.paused_file)
    else:
        pfile = paths.bot_paused(bot_id)
        was_paused = os.path.exists(pfile)
        if paused:
            os.makedirs(os.path.dirname(pfile), exist_ok=True)
            with open(pfile, "w", encoding="utf-8") as fh:
                fh.write((reason or "Paused by owner") + "\n")
            if not was_paused and send_alerts:
                for b in targets:
                    _send_alert(notify.format_pause(b.get("name") or b["id"],
                                                    reason or "Paused by owner", by="owner"), paths)
        elif os.path.exists(pfile):
            os.remove(pfile)
    for bot in targets:
        bid = bot["id"]
        os.makedirs(paths.bot_dir(bid), exist_ok=True)
        state = load_state(paths.bot_state(bid), now_iso, bot["wallet"])
        rec = Recorder(bid, now)
        state["paused"] = bool(paused)
        state["paused_reason"] = (reason or "Paused by owner") if paused else ""
        if paused:
            where = "GLOBAL kill switch ON" if bot_id is None else f"per-bot pause ON for {bot['name']}"
            rec.add("ALL", "system", "PAUSE", f"{where}: {state['paused_reason']}. No trades and no market checks for this bot until resume.")
        else:
            rec.add("ALL", "system", "RESUME", "Pause is OFF for this bot. Normal paper checks resume on the next run.")
        save_state(paths.bot_state(bid), state)
        rec.append_to(paths.bot_log(bid))
        records.extend(rec.records)
    write_dashboard(bots_reg, paths, now, heartbeat_ts=ts)
    return records


def main(argv=None):
    parser = argparse.ArgumentParser(description="Kraken paper-trading bot platform (paper only)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--pause", action="store_true", help="pause all bots (or one with --bot)")
    group.add_argument("--resume", action="store_true", help="resume all bots (or one with --bot)")
    group.add_argument("--reset-pool-kill", action="store_true", help="reset the pool kill switch and resume all bots")
    parser.add_argument("--bot", default=None, help="bot id for --pause / --resume (default: all bots, global switch)")
    parser.add_argument("--reason", default="", help="reason shown on the dashboard when pausing")
    parser.add_argument("--list", action="store_true", help="print the bots in data/bots.json")
    args = parser.parse_args(argv)
    if args.list:
        for b in registry_module.load_registry(Paths().registry)["bots"]:
            print(f"{b['id']:<16} {b['name']:<18} {b['market']:<6} {','.join(b['symbols']):<16} {b['data_source']:<7} "
                  f"tf={b['timeframe']:<3} profile={b['profile']:<18} enabled={b['enabled']} wallet=${b['wallet']:,.0f}")
        return 0
    if args.pause or args.resume:
        records = set_pause(Paths(), args.pause, args.reason or ("Paused by owner" if args.pause else ""), bot_id=args.bot)
    elif args.reset_pool_kill:
        updated = reset_pool_kill_switch(Paths(), reset_by="owner")
        print("Pool kill switch reset. High-water equity %s. Bots resume on the next run."
              % format(updated.get("high_water_equity") or 0.0, ",.2f"))
        return 0
    else:
        records = run_once()
    for r in records:
        print(f"[{r['ts']}] {r.get('bot', '-'):<16} {r['pair']:<8} {r['kind'].upper():<7} {r['action']:<8} {r['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
