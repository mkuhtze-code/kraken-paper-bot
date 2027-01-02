"""Bot scorecard and automatic pause rules. PAPER ONLY.

One score per bot, from its own record since its run start: return after fees
and slippage, profit factor, win rate, trade count and trades per week, max
drawdown over the whole equity curve, fees and slippage as a share of run-start
money, days without a closed trade, and a grade with one plain reason.

The thresholds below are fixed and written in docs/PLATFORM.md. They are not a
feeling: a grade of strong, ok, weak or failing comes from these numbers only.

Auto-pause rules (checked in runner.py on every tick for enabled bots):
  * drawdown at or above the existing 25% kill level
  * loss cap at least 90% used
  * negative return after at least 10 closed trades
  * no closed trade for 14 days or more while enabled

A bot flagged "scorecard_exempt": true (a running pre-registered fixed test,
for example crypto-day-median) gets the same scorecard but is NOT auto-paused
during its test. The exempt bot can still stop on time or on its loss cap.
"""

import datetime as dt

import config

# --- Fixed thresholds (also shown on the dashboard and in docs/PLATFORM.md) ---
DRAWDOWN_LIMIT_PCT = float(config.MAX_TOTAL_DRAWDOWN_PCT)  # existing 25% kill level
LOSS_CAP_NEAR_PCT = 90.0          # loss cap used at or above 90% -> auto-pause
MIN_TRADES_FOR_RETURN = 10        # negative return after at least 10 closed trades -> auto-pause
NO_TRADE_DAYS = 14.0              # no closed trade for 14 days while enabled -> auto-pause
NEXT_OPEN_FILL_SINCE = "2027-01-02T00:00:00Z"  # live fill rule change: entries/exits fill at next candle open

# Grade bars. The whole curve and all closed trades count, never one best trade.
STRONG_MIN_TRADES = 10
STRONG_MIN_PROFIT_FACTOR = 1.5
STRONG_MAX_DRAWDOWN_PCT = 10.0
WEAK_PROFIT_FACTOR = 1.25
WEAK_MAX_DRAWDOWN_PCT = 12.0
WEAK_NO_TRADE_DAYS = 7.0

GRADES = ("strong", "ok", "weak", "failing")
GRADE_ORDER = {"failing": 0, "weak": 1, "ok": 2, "strong": 3}
GRADE_LABELS = {"strong": "STRONG", "ok": "OK", "weak": "WEAK", "failing": "FAILING"}

SCORECARD_RULES = {
    "pause": {
        "drawdown_pct": DRAWDOWN_LIMIT_PCT,
        "loss_cap_used_pct": LOSS_CAP_NEAR_PCT,
        "min_trades_for_negative_return": MIN_TRADES_FOR_RETURN,
        "days_without_closed_trade": NO_TRADE_DAYS,
    },
    "grades": {
        "strong": {
            "min_trades": STRONG_MIN_TRADES,
            "min_profit_factor": STRONG_MIN_PROFIT_FACTOR,
            "max_drawdown_pct": STRONG_MAX_DRAWDOWN_PCT,
            "min_return_pct": 0.0,
        },
        "weak": {
            "profit_factor_below": WEAK_PROFIT_FACTOR,
            "max_drawdown_pct": WEAK_MAX_DRAWDOWN_PCT,
            "days_without_closed_trade": WEAK_NO_TRADE_DAYS,
        },
    },
}


def _parse_iso(text):
    if not text:
        return None
    try:
        return dt.datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def _iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pct(value, digits=2):
    if value is None:
        return "n/a"
    return f"{value:+.{digits}f}%"


def _money(value):
    return f"${abs(float(value)):,.2f}" if value is not None else "n/a"


def _round(value, digits=2):
    return round(float(value), digits) if value is not None else None


def metrics(bot, state, equity, now):
    """Numbers for one bot since its run start. Pure read; no writes."""
    now_ts = int(now.timestamp())
    started_at = state.get("run_started_at") or state.get("created_at") or _iso(now)
    started_dt = _parse_iso(started_at) or now
    started_ts = int(state.get("run_started_ts") or started_dt.timestamp())
    if started_ts > now_ts:
        started_ts = now_ts
    start_equity = state.get("run_start_equity")
    if start_equity is None:
        start_equity = state.get("starting_balance", bot.get("wallet", config.STARTING_BALANCE))
    start_equity = float(start_equity)
    if start_equity <= 0:
        start_equity = float(bot.get("wallet", config.STARTING_BALANCE))
    equity = float(equity)
    if state.get("manual_trades") or state.get("manual_positions"):
        import ledger
        prices = {s: info.get("price") for s, info in (state.get("market") or {}).items() if info.get("price")}
        equity -= ledger.manual_contribution(state, prices)
    elapsed_seconds = max(0, now_ts - started_ts)
    elapsed_days = elapsed_seconds / 86400.0

    trades = []
    for t in state.get("trades", []) or []:
        if t.get("manual"):
            continue
        when = _parse_iso(t.get("exit_time"))
        if when is not None and int(when.timestamp()) >= started_ts and int(when.timestamp()) <= now_ts:
            trades.append(t)
    trades.sort(key=lambda t: str(t.get("exit_time") or ""))

    pnls = [float(t.get("pnl", 0.0) or 0.0) for t in trades]
    wins = sum(1 for p in pnls if p > 0)
    gross_profit = sum(p for p in pnls if p > 0)
    gross_loss = abs(sum(p for p in pnls if p < 0))
    if gross_loss > 1e-12:
        profit_factor = gross_profit / gross_loss
        profit_factor_display = f"{profit_factor:.2f}"
    elif gross_profit > 1e-12:
        profit_factor = None
        profit_factor_display = "inf"
    else:
        profit_factor = None
        profit_factor_display = "n/a"

    return_pct = (equity / start_equity - 1.0) * 100.0 if start_equity > 0 else 0.0

    # Drawdown of the WHOLE curve since run start, not one trade.
    peak = start_equity
    max_dd = 0.0
    curve_source = state.get("auto_equity_curve") if state.get("auto_equity_curve") else state.get("equity_curve")
    curve = [p for p in (curve_source or []) if p.get("ts") is not None]
    for p in sorted(curve, key=lambda x: int(x.get("ts") or 0)):
        pts = int(p.get("ts") or 0)
        if pts < started_ts or pts > now_ts:
            continue
        e = float(p.get("e", start_equity))
        if e > peak:
            peak = e
        if peak > 0:
            max_dd = max(max_dd, (peak - e) / peak * 100.0)
    if equity > peak:
        peak = equity
    if peak > 0:
        max_dd = max(max_dd, (peak - equity) / peak * 100.0)

    fees = sum(float(t.get("fees", 0.0) or 0.0) for t in trades)
    slippage = sum(float(t.get("slippage_usd", 0.0) or 0.0) for t in trades)
    for pos in (state.get("positions") or {}).values():
        fees += float(pos.get("entry_fee", 0.0) or 0.0)
        slippage += float(pos.get("entry_slippage_usd", 0.0) or 0.0)

    # Fill-rule comparison: new trades are labelled next-open by the live runner.
    # Trades without a label fall back to the change timestamp so old and new
    # fills are never mixed silently.
    cutoff_dt = _parse_iso(NEXT_OPEN_FILL_SINCE)
    cutoff_ts = int(cutoff_dt.timestamp()) if cutoff_dt is not None else 0
    next_open_fills = 0
    same_candle_fills = 0
    for t in trades:
        entry_rule = str(t.get("entry_fill_rule") or "")
        exit_rule = str(t.get("exit_fill_rule") or "")
        if entry_rule == "next_open" or exit_rule == "next_open":
            next_open_fills += 1
        elif entry_rule in ("same_candle", "maker_limit") or exit_rule == "same_candle":
            same_candle_fills += 1
        else:
            when = _parse_iso(t.get("exit_time"))
            when_ts = int(when.timestamp()) if when is not None else 0
            if when_ts >= cutoff_ts:
                next_open_fills += 1
            else:
                same_candle_fills += 1
    fill_rule_note = (
        f"Fill-rule comparison: {next_open_fills} of {len(trades)} closed trade(s) count as next-open fills "
        f"(entries and rule-based exits fill at the next candle open since {NEXT_OPEN_FILL_SINCE}); "
        f"{same_candle_fills} older trade(s) filled in the same tick at the signal candle close. "
        f"Do not compare old and new fills without this note.")

    last_exit_ts = None
    for t in trades:
        when = _parse_iso(t.get("exit_time"))
        if when is not None:
            ts = int(when.timestamp())
            if last_exit_ts is None or ts > last_exit_ts:
                last_exit_ts = ts
    dry_since = max(started_ts, last_exit_ts or started_ts)
    days_without_trade = max(0.0, (now_ts - dry_since) / 86400.0)

    trades_per_week = (len(trades) / (elapsed_days / 7.0)) if elapsed_days > 1e-9 else 0.0

    return {
        "run_started_at": started_at,
        "run_start_equity": _round(start_equity),
        "elapsed_days": _round(elapsed_days, 2),
        "equity": _round(equity),
        "return_pct": _round(return_pct),
        "profit_factor": _round(profit_factor),
        "profit_factor_display": profit_factor_display,
        "win_rate_pct": _round((wins / len(trades) * 100.0) if trades else None),
        "trades": len(trades),
        "wins": wins,
        "losses": len(trades) - wins,
        "trades_per_week": _round(trades_per_week, 2),
        "max_drawdown_pct": _round(max_dd),
        "fees_usd": _round(fees),
        "fees_pct_of_start": _round((fees / start_equity * 100.0) if start_equity > 0 else 0.0),
        "slippage_usd": _round(slippage),
        "slippage_pct_of_start": _round((slippage / start_equity * 100.0) if start_equity > 0 else 0.0),
        "days_without_trade": _round(days_without_trade, 2),
        "next_open_fills": next_open_fills,
        "same_candle_fills": same_candle_fills,
        "fill_rule_since": NEXT_OPEN_FILL_SINCE,
        "fill_rule_note": fill_rule_note,
    }


def pause_rule(bot, m, enabled=True, loss_cap_usd=None):
    """First auto-pause rule this record hits, or None. Fixed order.

    Returns {"rule", "detail", "reason", "numbers"}. "reason" is the plain
    dashboard stop reason; "detail" is the same fact without the prefix.
    """
    if loss_cap_usd is None:
        loss_cap_usd = bot.get("loss_cap_usd")
    dd = float(m["max_drawdown_pct"] or 0.0)
    dd_limit = config.drawdown_pause_pct_for_bot(bot)
    if dd >= dd_limit - 1e-9:
        detail = f"drawdown {dd:.2f}% reached the {dd_limit:g}% kill level"
        return {
            "rule": "drawdown",
            "detail": detail,
            "reason": "Auto-paused: " + detail + ".",
            "numbers": {"drawdown_pct": _round(dd), "limit_pct": dd_limit},
        }
    if loss_cap_usd is not None and float(loss_cap_usd) > 0:
        cap = float(loss_cap_usd)
        start_eq = float(m.get("run_start_equity") or bot.get("wallet", config.STARTING_BALANCE))
        used = max(0.0, start_eq - float(m.get("equity") or start_eq))
        used_pct = used / cap * 100.0
        if used_pct >= LOSS_CAP_NEAR_PCT - 1e-9:
            detail = (f"loss cap {used_pct:.1f}% used ({_money(used)} of {_money(cap)}) "
                      f"is at or above the {LOSS_CAP_NEAR_PCT:g}% near-cap level")
            return {
                "rule": "loss_cap_near",
                "detail": detail,
                "reason": "Auto-paused: " + detail + ".",
                "numbers": {"loss_cap_used_usd": _round(used), "loss_cap_usd": _round(cap),
                            "used_pct": _round(used_pct, 1), "near_pct": LOSS_CAP_NEAR_PCT},
            }
    trades = int(m.get("trades") or 0)
    ret = float(m.get("return_pct") or 0.0)
    if trades >= MIN_TRADES_FOR_RETURN and ret < 0:
        detail = (f"return {_pct(ret)} after {trades} closed trades "
                  f"(minimum {MIN_TRADES_FOR_RETURN} trades for this rule)")
        return {
            "rule": "negative_return",
            "detail": detail,
            "reason": "Auto-paused: " + detail + ".",
            "numbers": {"return_pct": _round(ret), "trades": trades,
                        "min_trades": MIN_TRADES_FOR_RETURN},
        }
    days_dry = float(m.get("days_without_trade") or 0.0)
    if enabled and days_dry >= NO_TRADE_DAYS - 1e-9:
        detail = (f"no closed trade for {days_dry:.1f} days "
                  f"(limit {NO_TRADE_DAYS:g} days while enabled)")
        return {
            "rule": "no_closed_trades",
            "detail": detail,
            "reason": "Auto-paused: " + detail + ".",
            "numbers": {"days_without_trade": _round(days_dry), "limit_days": NO_TRADE_DAYS},
        }
    return None


def grade(bot, m, enabled=True, exempt=False):
    """Return (grade, one-line reason) from the fixed thresholds only."""
    rule = pause_rule(bot, m, enabled=enabled)
    if rule is not None:
        reason = "Failing: " + rule["detail"] + "."
        if exempt:
            reason += " Exempt from auto-pause during the pre-registered test."
        return "failing", reason

    trades = int(m.get("trades") or 0)
    ret = float(m.get("return_pct") or 0.0)
    dd = float(m.get("max_drawdown_pct") or 0.0)
    pf = m.get("profit_factor")
    pf_disp = m.get("profit_factor_display") or "n/a"
    days_dry = float(m.get("days_without_trade") or 0.0)
    elapsed = float(m.get("elapsed_days") or 0.0)

    if (trades >= STRONG_MIN_TRADES and ret > 0 and pf is not None
            and float(pf) >= STRONG_MIN_PROFIT_FACTOR and dd <= STRONG_MAX_DRAWDOWN_PCT):
        return "strong", (f"Strong: {_pct(ret)} return, profit factor {pf_disp} and {dd:.1f}% max "
                          f"drawdown over {trades} closed trades.")

    if enabled and days_dry >= WEAK_NO_TRADE_DAYS:
        return "weak", (f"Weak: no closed trade for {days_dry:.1f} days "
                        f"(auto-pause at {NO_TRADE_DAYS:g} days while enabled).")
    if trades >= 1 and ret <= 0:
        return "weak", (f"Weak: return {_pct(ret)} over {trades} closed trade(s); a negative return "
                        f"auto-pauses at {MIN_TRADES_FOR_RETURN} trades.")
    if trades >= STRONG_MIN_TRADES and pf is not None and float(pf) < WEAK_PROFIT_FACTOR:
        return "weak", (f"Weak: profit factor {pf_disp} is below {WEAK_PROFIT_FACTOR:g} "
                        f"over {trades} closed trades.")
    if dd >= WEAK_MAX_DRAWDOWN_PCT:
        return "weak", (f"Weak: max drawdown {dd:.1f}% is at or above {WEAK_MAX_DRAWDOWN_PCT:g}% "
                        f"(auto-pause at {DRAWDOWN_LIMIT_PCT:g}%).")

    if trades == 0:
        return "ok", (f"OK: no closed trades yet after {elapsed:.1f} days; "
                      f"not enough record to grade.")
    if trades < STRONG_MIN_TRADES:
        return "ok", (f"OK: {_pct(ret)} over {trades} closed trade(s), profit factor {pf_disp}, "
                      f"{dd:.1f}% max drawdown; {STRONG_MIN_TRADES} trades needed for strong or failing.")
    return "ok", (f"OK: {_pct(ret)} return, profit factor {pf_disp} and {dd:.1f}% max drawdown "
                  f"over {trades} closed trades; below the strong bar.")


def build_scorecard(bot, state, equity, now, enabled=True):
    """Full scorecard block for one bot (stored on the dashboard)."""
    m = metrics(bot, state, equity, now)
    exempt_flag = bool(bot.get("scorecard_exempt"))
    stopped = bool(state.get("stopped"))
    running_fixed_test = bool(exempt_flag and not stopped)
    # A pre-registered test is exempt only while its test is running. When it
    # stops (time up or loss cap), no auto-pause is needed anyway.
    exempt = running_fixed_test
    g, reason = grade(bot, m, enabled=enabled, exempt=exempt)
    rule = pause_rule(bot, m, enabled=enabled)
    score = dict(m)
    score.update({
        "drawdown_pause_pct": config.drawdown_pause_pct_for_bot(bot),
        "grade": g,
        "grade_label": GRADE_LABELS[g],
        "reason": reason,
        "auto_pause": {
            "exempt": exempt,
            "exempt_flag": exempt_flag,
            "eligible": bool(enabled and not exempt and not stopped),
            "would_pause": bool(enabled and rule is not None),
            "rule": rule["rule"] if rule else None,
            "reason": rule["reason"] if rule else "",
            "numbers": rule["numbers"] if rule else {},
        },
    })
    if exempt:
        score["auto_pause"]["note"] = (
            "Exempt from auto-pause while this pre-registered test runs. "
            "The scorecard still updates each tick.")
    return score


def sort_key(score):
    """Worst first: failing, weak, ok, strong; then lowest return first."""
    return (GRADE_ORDER.get(score.get("grade"), 9), float(score.get("return_pct") or 0.0),
            str(score.get("id") or ""))
