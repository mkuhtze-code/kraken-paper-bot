"""Server-side tools for one bot: its own backtest and calculator check.

Run by the owner from the dashboard / bot manage page (GitHub workflow
bot-tools.yml) or by a bot's own scheduled job. PAPER ONLY: reads cached
candles and the bot's saved settings, writes data/bots/<id>/backtest.json or
calculator_check.json. It never places an order and never changes a bot's
settings, wallet or open positions.

    python3 tools/bot_tools.py backtest <bot_id>
    python3 tools/bot_tools.py check <bot_id>
    python3 tools/bot_tools.py both <bot_id>
"""

import copy
import datetime as dt
import json
import os
import stat as stat_module
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bt_engine  # noqa: E402
import config  # noqa: E402
import fees as fees_module  # noqa: E402
import gate_v2  # noqa: E402
import pool as pool_module  # noqa: E402
import profiles  # noqa: E402
import registry as registry_module  # noqa: E402
import runner  # noqa: E402

INDEX_PATH = os.path.join(ROOT, "docs", "data", "backtest", "index.json")
SERIES_DIR = os.path.join(ROOT, "docs", "data", "backtest")

SUPPORTED_ENGINES = ("trend", "volume-breakout", "orb", "pinbar", "fifty-ema-breakout")


class BotBacktestError(Exception):
    """This bot cannot be backtested honestly (no data, unsupported rule)."""


def _load_index():
    with open(INDEX_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _series_meta(index):
    """All cached series keyed by id, best match first."""
    return index.get("series") or {}


def _find_series_for_bot(index, bot):
    """Find cached series for every bot symbol at its market and timeframe.

    Returns [(series_id, meta), ...] and the missing symbols list. Volume is
    never invented: a series without volume is only usable by volume rules
    when the cached file has usable volume (the engine/volume_check decides).
    """
    meta = _series_meta(index)
    tf = str(bot.get("timeframe") or "").lower()
    market = str(bot.get("market") or "").lower()
    wanted = list(bot.get("symbols") or [])
    found, missing = [], []
    for sym in wanted:
        exact = None
        for sid, m in meta.items():
            if (m.get("symbol") == sym and str(m.get("tf") or m.get("timeframe") or "").lower() == tf
                    and str(m.get("market") or "").lower() == market):
                exact = (sid, m)
                break
        if exact is None:
            missing.append(sym)
        else:
            found.append(exact)
    return found, missing


def _decode_closed_series(sid, meta, now_ts):
    """Decode one cached series and keep only candles that have closed."""
    path = os.path.join(SERIES_DIR, sid + ".json")
    if not os.path.exists(path):
        return None, 0
    with open(path, "r", encoding="utf-8") as fh:
        doc = json.load(fh)
    step = int(meta.get("step") or doc.get("step") or 0)
    series = bt_engine.decode_series(doc)
    bars = sorted(series.get("bars") or [], key=lambda b: b["t"])
    if step <= 0 and len(bars) > 1:
        step = bars[-1]["t"] - bars[-2]["t"]
    if not bars or step <= 0:
        return None, 0
    closed = [b for b in bars if int(b["t"]) + step <= int(now_ts)]
    if not closed:
        return None, 0
    series = dict(series)
    series["bars"] = closed
    return series, len(closed)


def evaluate_score(full_result):
    """Gate V2 verdict for a bot backtest result, with every number behind it.

    Gate V2 was written for a sealed unseen block; here it is applied to the
    full loaded history up to the last closed candle. The caller labels that
    scope clearly so the score is never mistaken for an unseen-data pass.
    """
    st = dict(full_result.get("stats") or {})
    trades = list(full_result.get("trades") or [])
    symbols = sorted({t.get("symbol") for t in trades if t.get("symbol")})
    pnls = sorted(float(t.get("pnl") or 0.0) for t in trades)
    median_pnl = statistics.median(pnls) if pnls else None
    metrics = {
        "trades": int(st.get("trades", len(trades)) or 0),
        "symbols_with_trades": len(symbols),
        "symbols": symbols,
        "profit_factor": st.get("profit_factor"),
        "net_return_pct": st.get("total_return_pct"),
        "avg_trade_usd": st.get("avg_trade_usd"),
        "worst_drawdown_pct": st.get("max_drawdown_pct"),
        "median_trade_usd": median_pnl,
        "longest_losing_streak": st.get("longest_losing_streak"),
        "worst_losing_days": st.get("worst_losing_days"),
        "avg_win": st.get("avg_win"),
        "avg_loss": st.get("avg_loss"),
        "avg_win_loss_ratio": st.get("avg_win_loss_ratio"),
    }
    verdict = gate_v2.evaluate(metrics)
    verdict["metrics"] = metrics
    verdict["scope"] = ("Gate V2 test applied to this bot backtest on the full loaded history up to the last "
                        "closed candle. This is NOT the sealed unseen split used by the original Gate V2 research.")
    return verdict


def _effective_profile(bot):
    """The exact profile + saved bot rule overrides the live runner uses."""
    profile_name = bot.get("profile")
    overrides = runner._auto_tune_overrides(bot)
    try:
        return profiles.get_profile(profile_name, bot.get("market"), bot.get("timeframe"), overrides=overrides)
    except Exception:
        # Defensive fallback for a rule without a named profile: use market default
        # and apply the bot's saved rule fields directly.
        prof = dict(profiles.PROFILES.get(profile_name) or profiles.PROFILES.get(profiles.DEFAULT_PROFILE.get(bot.get("market"), "crypto")) or {})
        prof.update({k: v for k, v in (overrides or {}).items() if v is not None})
        prof.update({"name": profile_name or "custom", "strategy": bot.get("strategy") or prof.get("strategy"),
                     "timeframe": bot.get("timeframe") or prof.get("timeframe") or "1d",
                     "risk_pct": min(float(prof.get("risk_pct", 0.01)), 0.01)})
        return prof


def _risk_pct_for_engine(risk_mode, risk_value, starting_balance):
    if risk_mode == "usd":
        if starting_balance and starting_balance > 0:
            return float(risk_value) / float(starting_balance)
        return 0.01
    return float(risk_value)


def build_params_from_bot(bot, profile, starting_balance, pool_member=False):
    """Map the bot's EXACT saved settings onto the backtest engine parameters.

    Returns (params, settings_used, extra_note). No data/ bot state is read or
    written here; the bot dict comes from data/bots.json.
    """
    strategy = str(bot.get("strategy") or profile.get("strategy") or "trend").strip().lower()
    if strategy in ("fifty_ema_breakout", "fifty"):
        strategy = "fifty-ema-breakout"
    if strategy in ("crypto-volume-breakout", "volume_breakout"):
        strategy = "volume-breakout"
    if strategy in ("crypto-pinbar",):
        strategy = "pinbar"
    if strategy not in SUPPORTED_ENGINES:
        raise BotBacktestError(
            "This backtest engine does not cover strategy %r; no result was made up." % (bot.get("strategy") or strategy))

    maker = bool(bot.get("maker_entry"))
    fee_model = fees_module.fee_model_for(bot.get("data_source"))
    maker_fee, taker_fee = float(fee_model["maker_fee"]), float(fee_model["taker_fee"])
    # The engine has one fee rate per fill. Use the entry rate the bot saves;
    # live exits pay taker, so record a note when that differs.
    fee_rate = maker_fee if maker else taker_fee
    fee_note = ""
    if maker and maker_fee != taker_fee:
        fee_note = ("Maker entry is saved, but the backtest engine charges one fee rate per fill; both fills "
                    "use the maker rate %.2f%% here while live exits pay taker %.2f%%." % (maker_fee * 100, taker_fee * 100))

    slip_mode = runner._eff_slippage_mode(bot)
    symbols = list(bot.get("symbols") or [])
    if slip_mode == "measured":
        slip_map = {sym: runner._slip_rate(bot, sym) for sym in symbols}
        slip_fallback = float(config.SLIPPAGE)
    else:
        slip_map = {sym: 0.0 for sym in symbols}
        slip_fallback = 0.0

    risk_mode, risk_value = runner._risk_args(bot, profile)
    risk_pct_saved = _risk_pct_for_engine(risk_mode, risk_value, starting_balance)
    risk_pct = min(max(float(risk_pct_saved), 0.0001), bt_engine.MAX_RISK_PCT)
    risk_note = ""
    if risk_pct_saved > bt_engine.MAX_RISK_PCT + 1e-12:
        risk_note = ("Saved risk %.4g%% is above the engine/live %.4g%% cap; the backtest uses %.4g%% like the live ledger."
                     % (risk_pct_saved * 100.0, bt_engine.MAX_RISK_PCT * 100.0,
                        bt_engine.MAX_RISK_PCT * 100.0))
    if risk_mode == "usd":
        risk_note = ((risk_note + " ") if risk_note else "") + (
            "Saved %s risk is converted to %.4g%% of the starting slice; the engine sizes from current equity."
            % (risk_mode, risk_pct * 100.0))

    lev = float(runner._leverage(bot) or 1.0)
    lev_max = float(runner._leverage_max(bot) or lev)
    base_common = {
        "risk_pct": risk_pct,
        "fee": fee_rate,
        "slippage": slip_fallback,
        "slippage_by_symbol": slip_map,
        "starting_balance": float(starting_balance),
        "leverage": lev,
        "leverage_max": lev_max,
    }

    if strategy == "orb":
        params = dict(bt_engine.ORB_DEFAULT_PARAMS)
        params.update({
            "strategy": "orb",
            "band_candle_minutes": profile.get("band_candle_minutes", params.get("band_candle_minutes")),
            "band_candles": profile.get("band_candles", params.get("band_candles")),
            "stop_mode": profile.get("stop_mode", params.get("stop_mode")),
            "stop_atr": profile.get("stop_atr", params.get("stop_atr")),
            "atr_period": profile.get("atr_period", params.get("atr_period")),
            "exit_mode": profile.get("exit_mode", params.get("exit_mode")),
            "max_band_atr": profile.get("max_band_atr", params.get("max_band_atr")),
            "risk_pct": risk_pct,
            "slippage": float(profile.get("slippage", params.get("slippage", 0.0005))),
            "starting_balance": float(starting_balance),
            "leverage": lev,
            "leverage_max": lev_max,
            "fee": 0.0,
        })
        # ORB is priced from the fixed FX spread estimate, not a taker fee.
        fee_rate = 0.0
    else:
        params = {
            "strategy": strategy,
            "entry_ma": profile.get("ma_period", profile.get("entry_ma", 100)),
            "breakout": profile.get("breakout", 55),
            "slope_lb": profile.get("slope_lb", 5),
            "exit_ma": profile.get("exit_ma", 20),
            "entry_type": profile.get("entry_type", "breakout"),
            "stop_mode": profile.get("stop_mode", "pct"),
            "stop_value": profile.get("stop_value", 0.05),
            "atr_period": profile.get("atr_period", 14),
            "take_profit_r": profile.get("take_profit_r", 0.0),
            "volume_gate": bool(profile.get("volume_gate", False)),
            "volume_lookback": profile.get("volume_lookback", 20),
            "volume_factor": profile.get("volume_factor", 1.0),
            "volume_direction": bool(profile.get("volume_direction", False)),
            "allow_shorts": bool(bot.get("allow_shorts", profile.get("allow_shorts", False))),
        }
        params.update(base_common)
        if strategy == "pinbar":
            params.update({
                "pivot_n": profile.get("pivot_n", 3),
                "wick_ratio": profile.get("wick_ratio", 2.0),
                "trend_ma": profile.get("trend_ma", 20),
                "stop_atr": profile.get("stop_atr", 0.25),
                "allow_shorts": bool(bot.get("allow_shorts", profile.get("allow_shorts", True))),
            })
        elif strategy == "volume-breakout":
            # Live volume-breakout bots are long only.
            params["allow_shorts"] = False
        elif strategy == "fifty-ema-breakout":
            params.update({
                "fresh_breakout": bool(profile.get("fresh_breakout", bot.get("fresh_breakout", True))),
                "pullback_n": profile.get("pullback_n", bot.get("pullback_n", 2)),
                "pullback_test": profile.get("pullback_test", bot.get("pullback_test", "either")),
                "stop_mode": profile.get("stop_mode", bot.get("stop_mode", "pullback_low")),
                "exit_mode": profile.get("exit_mode", bot.get("exit_mode", "ema_break")),
                "allow_shorts": False,
            })

    settings_used = {
        "symbols": ",".join(symbols),
        "market": bot.get("market"),
        "timeframe": bot.get("timeframe"),
        "strategy": strategy,
        "strategy_id": bot.get("strategy_id"),
        "profile": bot.get("profile"),
        "data_source": bot.get("data_source"),
        "wallet": float(bot.get("wallet") or 0.0),
        "starting_balance": float(starting_balance),
        "pool_member": bool(pool_member),
        "ma_period": profile.get("ma_period"),
        "breakout": profile.get("breakout"),
        "slope_lb": profile.get("slope_lb"),
        "exit_ma": profile.get("exit_ma"),
        "entry_type": profile.get("entry_type"),
        "stop_mode": params.get("stop_mode"),
        "stop_value": profile.get("stop_value"),
        "atr_period": profile.get("atr_period", params.get("atr_period")),
        "take_profit_r": profile.get("take_profit_r", params.get("take_profit_r", 0.0)),
        "volume_gate": bool(profile.get("volume_gate", False)),
        "volume_lookback": profile.get("volume_lookback"),
        "volume_factor": profile.get("volume_factor"),
        "volume_direction": bool(profile.get("volume_direction", False)),
        "allow_shorts": bool(params.get("allow_shorts", False)),
        "pivot_n": profile.get("pivot_n"),
        "wick_ratio": profile.get("wick_ratio"),
        "trend_ma": profile.get("trend_ma"),
        "stop_atr": profile.get("stop_atr"),
        "band_candle_minutes": profile.get("band_candle_minutes"),
        "band_candles": profile.get("band_candles"),
        "max_band_atr": profile.get("max_band_atr"),
        "exit_mode": profile.get("exit_mode"),
        "fresh_breakout": profile.get("fresh_breakout"),
        "pullback_n": profile.get("pullback_n"),
        "pullback_test": profile.get("pullback_test"),
        "risk_mode": risk_mode,
        "risk_value": float(risk_value),
        "risk_pct_used": float(params["risk_pct"]),
        "leverage": lev,
        "leverage_max": lev_max,
        "maker_entry": maker,
        "fee_model": fee_model.get("label"),
        "fee_pct_used": round(float(params["fee"]) * 100.0, 6),
        "slippage_mode": slip_mode,
        "slippage_by_symbol_bps": {k: round(v * 10000.0, 6) for k, v in slip_map.items()},
        "slippage_pct_used": round(float(params["slippage"]) * 100.0, 8),
    }
    notes = []
    if fee_note:
        notes.append(fee_note)
    if risk_note:
        notes.append(risk_note)
    return params, settings_used, " ".join(notes).strip()


def _stats_summary(res):
    st = dict(res.get("stats") or {})
    # Keep the stored file small and phone-friendly.
    for key in ("biggest_wins", "biggest_losses", "buy_hold_by_symbol", "by_pair"):
        st.pop(key, None)
    return st


def _write_json(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def _iso(ts):
    if ts is None:
        return None
    return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_backtest(bot_id, paths=None, now=None):
    paths = paths or runner.Paths()
    reg = registry_module.load_registry(paths.registry)
    bot = next((b for b in reg["bots"] if b["id"] == bot_id), None)
    if bot is None:
        raise BotBacktestError("unknown bot id %r" % (bot_id,))
    now = now or dt.datetime.now(dt.timezone.utc)
    now_ts = int(now.timestamp())
    started_at = dt.datetime.now(dt.timezone.utc)
    t_start = time.time()

    index = _load_index()
    found, missing = _find_series_for_bot(index, bot)
    series = []
    series_ids = []
    missing_closed = []
    loaded_symbols = []
    for sid, meta in found:
        s, nbars = _decode_closed_series(sid, meta, now_ts)
        if s is None:
            missing_closed.append(meta.get("symbol") or sid)
            continue
        series.append(s)
        series_ids.append(sid)
        loaded_symbols.append(meta.get("symbol"))
    if not series:
        raise BotBacktestError(
            "no closed cached candles for bot %r at its saved market/symbol/timeframe (missing: %s)"
            % (bot_id, ", ".join(missing + missing_closed) or "none matched"))
    missing_all = list(missing) + list(missing_closed)

    profile = _effective_profile(bot)
    pool_doc = pool_module.load_pool(paths.pool)
    pool_member = pool_module.is_pool_member(bot) and pool_doc is not None
    if pool_member:
        summ = pool_module.summary(pool_doc)
        slice_amt = float(summ["allocations"].get(bot_id, 0.0))
    else:
        slice_amt = float(bot.get("wallet", 10000.0))

    params, settings_used, extra_note = build_params_from_bot(bot, profile, slice_amt, pool_member)

    # Trim is per series to the last closed candle; cap the run end at the last
    # closed timestamp across the loaded symbols.
    all_bars = [b for s in series for b in s["bars"]]
    start_ts = min(b["t"] for b in all_bars)
    end_ts = max(b["t"] for b in all_bars)
    for s in series:
        s["bars"] = [b for b in s["bars"] if start_ts <= b["t"] <= end_ts]

    t_run = time.time()
    if str(params.get("strategy")) == "orb":
        full = bt_engine.simulate_orb(series, params, start_ts, end_ts)
    else:
        full = bt_engine.simulate(series, params, start_ts, end_ts)
    duration_seconds = round(time.time() - t_start, 3)
    if duration_seconds <= 0:
        duration_seconds = round(time.time() - t_run, 3)

    st = full.get("stats") or {}
    verdict = evaluate_score(full)
    finished_at = dt.datetime.now(dt.timezone.utc)
    notes = [
        "Backtest numbers on the bot's saved settings, kept apart from its live paper results.",
        "Same engine and cost model as the backtest page; fees and slippage are charged on every fill; "
        "the 25% drawdown kill switch is not simulated.",
        "Gate V2 is applied to this full loaded history up to the last closed candle, not to a sealed unseen split.",
    ]
    if extra_note:
        notes.append(extra_note)
    if missing_all:
        notes.append("Missing cached symbols (not tested, not filled with guesses): " + ", ".join(missing_all) + ".")
    doc = {
        "format": "bot-backtest-2",
        "paper_only": True,
        "bot_id": bot_id,
        "bot_name": bot.get("name", bot_id),
        "generated_at": finished_at.isoformat().replace("+00:00", "Z"),
        "started_at": started_at.isoformat().replace("+00:00", "Z"),
        "finished_at": finished_at.isoformat().replace("+00:00", "Z"),
        "duration_seconds": duration_seconds,
        "starting_balance": slice_amt,
        "pool_slice": slice_amt if pool_member else None,
        "pool_member": pool_member,
        "instrument_id": None,
        "symbols": loaded_symbols,
        "symbols_saved": list(bot.get("symbols") or []),
        "missing_symbols": missing_all,
        "series": series_ids,
        "params": full.get("params") or params,
        "settings_used": settings_used,
        "stats": _stats_summary(full),
        "gate_v2": verdict,
        "metrics": verdict.get("metrics"),
        "candle_range": {
            "first_bar_t": st.get("first_bar_t"),
            "last_bar_t": st.get("last_bar_t"),
            "first_bar_utc": _iso(st.get("first_bar_t")),
            "last_bar_utc": _iso(st.get("last_bar_t")),
            "bars_in_range": st.get("bars_in_range"),
            "last_closed_at_utc": finished_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "last_closed_candle_utc": _iso(end_ts),
            "start_ts": start_ts,
            "end_ts": end_ts,
        },
        "holdout": {
            "start_ts": None,
            "end_ts": end_ts,
            "stats": _stats_summary(full),
            "note": "No unseen holdout is claimed for this saved-settings run; the whole loaded history is shown.",
        },
        "trades": (full.get("trades") or [])[:30],
        "note": " ".join(notes),
    }
    out_path = os.path.join(paths.bot_dir(bot_id), "backtest.json")
    _write_json(out_path, doc)
    return doc


def run_check(bot_id, paths=None):
    paths = paths or runner.Paths()
    reg = registry_module.load_registry(paths.registry)
    bot = next((b for b in reg["bots"] if b["id"] == bot_id), None)
    if bot is None:
        raise SystemExit("unknown bot id %r" % (bot_id,))
    now = dt.datetime.now(dt.timezone.utc)
    snap = runner.bot_snapshot(dict(bot), paths, now)
    check = snap.get("calculator_check") or snap.get("calculator")
    doc = {
        "format": "bot-calculator-check-1",
        "paper_only": True,
        "bot_id": bot_id,
        "bot_name": bot.get("name", bot_id),
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "pool_slice": snap.get("pool_slice"),
        "equity": snap.get("equity"),
        "calculator_check": check,
        "brackets": snap.get("brackets") or [],
        "note": "Shared ledger.calc_trade with this bot's pool slice, risk, entry, stop, pair and leverage.",
    }
    out_path = os.path.join(paths.bot_dir(bot_id), "calculator_check.json")
    _write_json(out_path, doc)
    return doc


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2:
        print("usage: python3 tools/bot_tools.py backtest|check|both <bot_id>", file=sys.stderr)
        return 2
    action, bot_id = argv[0].lower(), argv[1]
    if action in ("backtest", "both"):
        try:
            doc = run_backtest(bot_id)
        except BotBacktestError as exc:
            print("backtest %s failed: %s" % (bot_id, exc), file=sys.stderr)
            return 1
        print("backtest %s: trades=%s return=%.2f%% gate_v2=%s duration=%.2fs" % (
            bot_id, doc["stats"].get("trades"),
            float(doc["stats"].get("total_return_pct") or 0.0),
            "PASS" if doc["gate_v2"].get("passed") else "FAIL",
            float(doc.get("duration_seconds") or 0.0)))
    if action in ("check", "both"):
        doc = run_check(bot_id)
        c = doc.get("calculator_check") or {}
        print("check %s: pair=%s skip=%s effective_cap=%s" % (
            bot_id, c.get("pair"), c.get("skip"), c.get("effective_leverage_cap")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
