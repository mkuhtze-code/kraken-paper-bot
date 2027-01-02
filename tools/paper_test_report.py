"""Build docs/PAPER_TEST_MEDIAN_DAY.md for the 4-week median day-rule paper test.

PAPER ONLY. Reads data/bots.json, data/bots/crypto-day-median/state.json and
data/bots/crypto-day-median/log.jsonl. Never changes a bot, rule, fee, risk or
leverage setting. The pre-registration block below is fixed before the run
starts and is never rewritten from results.

Usage:
  python3 tools/paper_test_report.py
"""

import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOT_ID = "crypto-day-median"
OUT_PATH = os.path.join(ROOT, "docs", "PAPER_TEST_MEDIAN_DAY.md")
BOT_DAYS = 28
STARTING = 10000.0

# --- Fixed pre-registration (set before the run starts; never edited by results) ---
EXPECTED_RETURN_TUNE_PCT = 1.63       # fee sensitivity run, day rule median, 0.10/0.05
EXPECTED_RETURN_PROVE_PCT = -3.15     # fee sensitivity run, day rule median, prove block
V0022_RETURN_TUNE_PCT = -4.17         # exact median setting, 0.10/0.10, measured slippage, median coin
V0022_RETURN_PROVE_PCT = -7.98
EXPECTED_TRADES_PER_WEEK_LOW = 2.23   # 3-pair set, tune block: 58 trades / 26 weeks
EXPECTED_TRADES_PER_WEEK_HIGH = 2.62  # 3-pair set, prove block: 34 trades / 13 weeks
EXPECTED_TRADES_BTC_ONLY_WEEK = 0.84  # Part C1 BTC-only row: 0.120 trades/day x 7
TRADES_TO_REACH_EXPECTED = 20         # $163 expected / $7.99 average net P&L per trade
GATE_TRADED_DAYS_SHARE = 0.50         # Part D gate 1: a trade on 50%+ of days
WEEK2_FAIL_TRADED_DAYS = 7            # fewer than 7 of 14 days = failing at day 14
KILL_RETURN_PCT = -7.98               # V0022 prove median at 0.10/0.10
RUN_STARTED = "run-start"


def _read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _parse_iso(text):
    if not text:
        return None
    try:
        return dt.datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def _iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _money(value, digits=2):
    if value is None:
        return "n/a"
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(float(value)):,.{digits}f}"


def _pct(value, digits=2):
    if value is None:
        return "n/a"
    return f"{value:+.{digits}f}%"


def _read_jsonl(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def _equity_at(state, when, default=STARTING):
    """Paper equity at or just before `when` from the equity curve."""
    best = None
    for p in state.get("equity_curve", []):
        ts = p.get("ts")
        if ts is None:
            continue
        if ts <= int(when.timestamp()):
            best = p.get("e")
        else:
            break
    if best is not None:
        return float(best)
    curve = state.get("equity_curve") or []
    if curve and when >= dt.datetime.fromtimestamp(curve[-1].get("ts", 0), dt.timezone.utc):
        return float(curve[-1].get("e", default))
    return float(state.get("starting_balance", default))


def _stats_for_trades(trades, start, end, state, now, label_days):
    """Period numbers for a list of closed trades inside [start, end]."""
    period = [t for t in trades if start <= (_parse_iso(t.get("exit_time")) or start) < end]
    end_eff = min(end, now)
    eq_end = _equity_at(state, end_eff) if end_eff >= start else _equity_at(state, start)
    eq_start = _equity_at(state, start)
    pnl = eq_end - eq_start if label_days is not None else sum(float(t.get("pnl", 0.0)) for t in period)
    fees = sum(float(t.get("fees", 0.0)) for t in period)
    slippage = sum(float(t.get("slippage_usd", 0.0)) for t in period)
    days = max(1, int((end_eff - start).total_seconds() // 86400)) if end_eff > start else 0
    by_day = {}
    for t in period:
        when = _parse_iso(t.get("exit_time"))
        if not when:
            continue
        d = when.date().isoformat()
        by_day[d] = by_day.get(d, 0.0) + float(t.get("pnl", 0.0))
    green_days = [d for d, v in by_day.items() if v > 0]
    traded_days = len(by_day)
    # longest run of consecutive losing closed trades
    worst_trade_streak = cur = 0
    for t in period:
        if float(t.get("pnl", 0.0)) <= 0:
            cur += 1
            worst_trade_streak = max(worst_trade_streak, cur)
        else:
            cur = 0
    # longest run of consecutive red calendar days (flat breaks the run)
    worst_day_streak = cur = 0
    day = start.date()
    while day < (end_eff.date() + dt.timedelta(days=1)) and day <= end.date():
        v = by_day.get(day.isoformat())
        if v is not None and v < 0:
            cur += 1
            worst_day_streak = max(worst_day_streak, cur)
        else:
            cur = 0
        day += dt.timedelta(days=1)
    gross = pnl + fees
    fees_share = (fees / gross * 100.0) if abs(gross) > 1e-9 else None
    return {
        "trades": len(period), "pnl": pnl, "return_pct": (eq_end / STARTING - 1.0) * 100.0 if label_days is not None else (pnl / STARTING * 100.0),
        "fees": fees, "slippage": slippage, "days": days, "traded_days": traded_days,
        "green_days": len(green_days),
        "green_share_all": (len(green_days) / days * 100.0) if days else None,
        "green_share_traded": (len(green_days) / traded_days * 100.0) if traded_days else None,
        "worst_trade_streak": worst_trade_streak, "worst_day_streak": worst_day_streak,
        "fees_share_of_result": fees_share,
        "period": period,
    }


def _gap_summary(records, run_started):
    starts = [r for r in records if r.get("kind") == "system" and r.get("action") == "START"
              and (_parse_iso(r.get("ts")) or run_started) >= run_started]
    gaps = [r for r in records if r.get("kind") == "system" and r.get("action") == "GAP"
            and (_parse_iso(r.get("ts")) or run_started) >= run_started]
    errors = [r for r in records if r.get("kind") == "error"
              and (_parse_iso(r.get("ts")) or run_started) >= run_started]
    missed = sum(int(g.get("gap_minutes") or 0) for g in gaps)
    return {"ticks": len(starts), "gaps": gaps, "errors": errors, "missed_minutes": missed,
            "first_tick": starts[0]["ts"] if starts else None,
            "last_tick": starts[-1]["ts"] if starts else None}


def _pick_verdict(elapsed_days, traded_days, trades, ret_pct, stopped):
    if elapsed_days < 14 and not stopped:
        return "Test in progress. Week-2 kill check is not due yet."
    if elapsed_days < BOT_DAYS and not stopped:
        gap_days = 14 - traded_days
        if traded_days < WEEK2_FAIL_TRADED_DAYS:
            return (f"FAILING on trade count at week 2: a closed trade on {traded_days} of 14 days "
                    f"(needs 7 of 14, 50%; {gap_days} short). Return {_pct(ret_pct)} vs the pre-registered "
                    f"fee-sensitivity median {_pct(EXPECTED_RETURN_TUNE_PCT)}. This is the expected outcome.")
        if ret_pct <= KILL_RETURN_PCT:
            return (f"FAILING at week 2: return {_pct(ret_pct)} is at or below the pre-registered kill level "
                    f"{_pct(KILL_RETURN_PCT)} (exact median setting prove-block median).")
        return (f"Week 2 passed the trade-count gate ({traded_days} of 14 days, needs {WEEK2_FAIL_TRADED_DAYS}) "
                f"and is above the kill level. Continue unchanged to day {BOT_DAYS}.")
    # final or stopped
    needed_days = int(BOT_DAYS * GATE_TRADED_DAYS_SHARE)
    expected_low = EXPECTED_TRADES_PER_WEEK_LOW * BOT_DAYS / 7.0
    if traded_days < needed_days:
        return (f"FAILED on trade count: {trades} closed trade(s) and a trade on {traded_days} of {BOT_DAYS} "
                f"days, against {needed_days} days needed (50%) and about {expected_low:.0f} trades expected "
                f"for the 3-pair set. Realised return {_pct(ret_pct)} vs the pre-registered fee-sensitivity "
                f"median {_pct(EXPECTED_RETURN_TUNE_PCT)}. The expected outcome (failure on trade count) happened.")
    if ret_pct <= 0:
        return (f"FAILED on return: {trades} closed trades on {traded_days} of {BOT_DAYS} days, but realised "
                f"return {_pct(ret_pct)} is not above zero (pre-registered median {_pct(EXPECTED_RETURN_TUNE_PCT)}).")
    return (f"PASSED the screening gates on this 28-day sample: {trades} closed trades on {traded_days} of "
            f"{BOT_DAYS} days and return {_pct(ret_pct)}. Small sample; nothing is promoted from it.")


def build_report(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    reg = _read_json(os.path.join(ROOT, "data", "bots.json"), {}) or {}
    bot = next((b for b in reg.get("bots", []) if b.get("id") == BOT_ID), None)
    state = _read_json(os.path.join(ROOT, "data", "bots", BOT_ID, "state.json"), None)
    records = _read_jsonl(os.path.join(ROOT, "data", "bots", BOT_ID, "log.jsonl"))
    L = []
    A = L.append
    A("# Paper test: median day rule on Binance spot (4 weeks)")
    A("")
    A("Paper only. No keys, no real orders, no live capital. Generated by `tools/paper_test_report.py` "
      "from the bot state and log; last updated **" + _iso(now) + "**.")
    A("")
    A("## Pre-registration (fixed before the run starts)")
    A("")
    A("- **Venue:** Binance spot. Chosen because the Binance spot Regular User tier is **0.10% maker / "
      "0.10% taker** (the cheapest small-account spot tier we found; Bybit spot is the same price), and this "
      "repo already holds Binance spot 15m data (`data/backtest/*_15.csv`). Public market data only "
      "(`data-api.binance.vision`), no API keys, no account, no orders. Pair mapping uses the USDT spot pair "
      "as a USD proxy, the same convention as the committed data.")
    A("- **Rule:** the median-performing day-rule setting from the fee sensitivity run in "
      "`docs/DAILY_PROFIT_FEASIBILITY.md` (variant **V0022**), not the best-scoring row: "
      "`filter_ma 70`, `filter_slope_lb 8`, `breakout 15`, `pullback 3`, `stop_atr 1.5`, `atr_period 16`, "
      "`confirm_candles 3`, `exit_mode filter_flip`, `fee_mode taker`. It is the middle row of the 671 saved "
      "day-rule settings by tune/prove fitness. The test measures the expected result; it does not chase "
      "the top of the distribution.")
    A("- **Bot:** `crypto-day-median` (\"Crypto Day Median (Binance)\"), market crypto, symbols BTC/USD, "
      "ETH/USD and XRP/USD, timeframe 15m, Binance spot data, taker entry, fee mode 0.10% maker / 0.10% "
      "taker (source: `docs/DAILY_PROFIT_FEASIBILITY.md`), measured $10k p90 slippage per fill per symbol "
      "from `docs/EXECUTION_EDGE.md` (BTC 0.30 bps, ETH 0.75 bps, XRP 1.55 bps), starting wallet $10,000 "
      "(one shared wallet), 28 days, no loss cap, leverage 1x (no leverage), risk $250 per trade from the "
      "existing risk rule. The research simulator used $10k per coin and 2x leverage; this paper bot uses "
      "the same $250 risk rule, no leverage, and one shared wallet, which the report notes as a difference.")
    A("- **Frozen for 28 days:** no rule, setting or fee changes during the run. The bot stops by itself "
      "when 28 days end (`Stopped: 28 day run ended`). It is not restarted mid-test. After it stops it "
      "stays on the dashboard as a record and nothing is promoted from it.")
    A("")
    A("### Pre-registered expectation")
    A("")
    A("| Item | Pre-registered value | Source |")
    A("| --- | --- | --- |")
    A(f"| Expected return (fee sensitivity run, day median, 0.10% taker) | **{_pct(EXPECTED_RETURN_TUNE_PCT)}** "
      f"(tune block) / **{_pct(EXPECTED_RETURN_PROVE_PCT)}** (prove block) | `docs/DAILY_PROFIT_FEASIBILITY.md` Part B |")
    A(f"| Exact median setting V0022 at 0.10%/0.10% with measured slippage | {_pct(V0022_RETURN_TUNE_PCT)} "
      f"(tune, median coin) / {_pct(V0022_RETURN_PROVE_PCT)} (prove, median coin) | recomputed from the saved "
      f"variant on the cached Binance spot 15m data |")
    A(f"| Expected trades per week | **{EXPECTED_TRADES_PER_WEEK_LOW:.2f}–{EXPECTED_TRADES_PER_WEEK_HIGH:.2f}** "
      f"for the 3-pair set (about 9–10 in 28 days); {EXPECTED_TRADES_BTC_ONLY_WEEK:.2f}/week BTC-only "
      f"(about 3 in 28 days) | Part C1 and Part B blocks |")
    A(f"| Trades needed to reach the expected result | **about {TRADES_TO_REACH_EXPECTED} closed trades**: "
      f"$163 ({_pct(EXPECTED_RETURN_TUNE_PCT)} of $10,000) divided by the median setting's measured average "
      f"net P&L per trade ($7.99). At {EXPECTED_TRADES_PER_WEEK_LOW:.2f} trades/week that takes about 9 weeks, "
      f"not 4 | computed from the V0022 fee sensitivity re-run |")
    A(f"| Kill criteria at week 2 (day 14) | Test is failing if **fewer than {WEEK2_FAIL_TRADED_DAYS} of the "
      f"first 14 days had a closed trade** (Part D gate 1 needs a trade on 50%+ of days), **or** cumulative "
      f"return is **at or below {_pct(KILL_RETURN_PCT)}** (about -$798 on $10,000, the exact V0022 prove-block "
      f"median at this cost). Report it and continue unchanged to day 28; no mid-test restart | Part D gate 1 "
      f"and Part B |")
    A(f"| Most likely outcome | **Fails on trade count.** The median day setting traded on 11.3% of days in "
      f"Part C1 (about 3 traded days in 28), far below the 50% needed; expected trades ~9–10 in 28 days | "
      f"Part C and Part D |")
    A("")
    A("## Current run")
    A("")
    if not bot:
        A("**DELETED — run aborted, not a result.** Bot `crypto-day-median` is not in `data/bots.json`: "
          "the owner deleted it during the audit cleanup on 2027-01-02 (archive "
          "`data/deleted/crypto-day-median-20270102T083149Z`). It ran 12.7 hours from 2027-01-01T19:50:46Z "
          "with 0 closed trades and 0 open positions. The 28-day pre-registered test did not finish, "
          "so there is no result to judge. The bot is not running.")
        A("")
        A("| Abort field | Value |")
        A("| --- | --- |")
        A("| Bot id | `crypto-day-median` |")
        A("| Status | DELETED (not running) |")
        A("| Deleted at | 2027-01-02T08:31:49Z |")
        A("| Reason | Owner deleted it during the audit cleanup |")
        A("| Run started | 2027-01-01T19:50:46Z |")
        A("| Time elapsed | 12.7 hours of the planned 28 days |")
        A("| Closed trades | 0 |")
        A("| Open positions | 0 |")
        A("| Result | Not a result: the 28-day test did not finish |")
        return "\n".join(L) + "\n"
    A("| Field | Value |")
    A("| --- | --- |")
    A(f"| Bot id | `{bot.get('id')}` |")
    A(f"| Name | {bot.get('name')} |")
    A(f"| Market and symbols | {bot.get('market')} — {', '.join(bot.get('symbol') if isinstance(bot.get('symbol'), list) else [str(bot.get('symbol'))])} |")
    A(f"| Timeframe and rule | {bot.get('timeframe')} — profile `{bot.get('profile')}` |")
    A(f"| Venue and data source | Binance spot (`{bot.get('data_source')}`) |")
    A(f"| Starting money | {_money(bot.get('wallet'), 0)} |")
    A(f"| Duration and loss cap | {bot.get('duration_days')} days, {'no loss cap' if bot.get('loss_cap_usd') is None else _money(bot.get('loss_cap_usd'))} |")
    A(f"| Leverage and risk | {bot.get('leverage')}x (no leverage), risk ${bot.get('risk_value', 250):,.0f} per trade |")
    A(f"| Slippage model | {bot.get('slippage_mode', 'none')} — measured $10k p90 per fill by symbol |")
    A("")
    if not state or not state.get("run_started_at"):
        A("**Run not started yet.** It starts on the first scheduled paper tick after this bot is merged and "
          "enabled. No trades have been recorded.")
        return "\n".join(L) + "\n"

    run_started = _parse_iso(state.get("run_started_at")) or now
    run_end = run_started + dt.timedelta(days=BOT_DAYS)
    trades = [t for t in state.get("trades", []) if (_parse_iso(t.get("exit_time")) or now) >= run_started]
    stopped = bool(state.get("stopped"))
    elapsed_end = min(now, run_end)
    elapsed_days = max(0, (elapsed_end - run_started).total_seconds() / 86400.0)
    equity = _equity_at(state, elapsed_end)
    ret_pct = (equity / STARTING - 1.0) * 100.0
    gaps = _gap_summary(records, run_started)
    A(f"- **Run started:** {state.get('run_started_at')}")
    A(f"- **Run ends (28 days):** {_iso(run_end)}")
    A(f"- **Status:** " + ("STOPPED — " + (state.get("stop_reason") or "stopped") if stopped else
                            ("IN PROGRESS" if now < run_end else "ENDED, waiting for the stop tick")))
    A(f"- **Days elapsed:** {elapsed_days:.1f} of {BOT_DAYS}")
    A(f"- **Equity now:** {_money(equity)} ({_pct(ret_pct)} vs {_money(STARTING, 0)} start)")
    A(f"- **Closed trades:** {len(trades)}")
    A(f"- **Ticks recorded:** {gaps['ticks']}; **data errors:** {len(gaps['errors'])}; "
      f"**gaps over 45 minutes:** {len(gaps['gaps'])} (total {gaps['missed_minutes']} minutes)")
    A("")
    A("### Week-by-week report")
    A("")
    A("Weeks are 7-day UTC blocks from the run start. A green day is a UTC day with closed net P&L above zero. "
      "\"Fees share of result\" is fees paid divided by gross P&L before fees (net P&L + fees); above 100% "
      "means fees were larger than the gross edge. \"Expected trades\" is the pre-registered 3-pair range "
      f"({EXPECTED_TRADES_PER_WEEK_LOW:.2f}–{EXPECTED_TRADES_PER_WEEK_HIGH:.2f} per week).")
    A("")
    A("| Period | Days | Trades | Expected trades | Return | Expected return | Fees | Fees share of result | "
      "Slippage | Green days (all / traded) | Worst losing streak (trades / red days) |")
    A("| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |")
    for wk in range(1, 5):
        ws = run_started + dt.timedelta(days=7 * (wk - 1))
        we = min(run_started + dt.timedelta(days=7 * wk), now, run_end)
        if now <= ws:
            A(f"| Week {wk} | 0 | — | {EXPECTED_TRADES_PER_WEEK_LOW * 7:.1f}–{EXPECTED_TRADES_PER_WEEK_HIGH * 7:.1f} | pending | {_pct(EXPECTED_RETURN_TUNE_PCT)}/wk pace | pending | pending | pending | pending | pending |")
            continue
        if wk == 4 and now >= run_end and stopped:
            we = run_end
        st = _stats_for_trades(trades, ws, min(run_started + dt.timedelta(days=7 * wk), run_end),
                               state, now, label_days=True)
        # For an in-progress week, use the elapsed part for return.
        if now < run_started + dt.timedelta(days=7 * wk):
            st = _stats_for_trades(trades, ws, min(now, run_end), state, now, label_days=True)
        exp_ret = EXPECTED_RETURN_TUNE_PCT / 4.0
        A(f"| Week {wk} | {st['days']} | {st['trades']} | {EXPECTED_TRADES_PER_WEEK_LOW * st['days'] / 7:.1f}–"
          f"{EXPECTED_TRADES_PER_WEEK_HIGH * st['days'] / 7:.1f} | {_pct(st['return_pct'])} | {_pct(exp_ret)}/wk pace | "
          f"{_money(st['fees'])} | {('%.1f%%' % st['fees_share_of_result']) if st['fees_share_of_result'] is not None else 'n/a'} | "
          f"{_money(st['slippage'])} | {st['green_days']}/{st['days']} ({'%.1f%%' % st['green_share_all'] if st['green_share_all'] is not None else 'n/a'}) / "
          f"{st['green_share_traded'] is not None and ('%.1f%%' % st['green_share_traded']) or 'n/a'} | "
          f"{st['worst_trade_streak']} / {st['worst_day_streak']} |")
    A("")
    totals = _stats_for_trades(trades, run_started, min(now, run_end), state, now, label_days=True)
    all_traded_days = totals["traded_days"]
    verdict = _pick_verdict(elapsed_days, all_traded_days, len(trades), ret_pct, stopped)
    A("### Current summary")
    A("")
    A(f"- **Realised return:** {_pct(ret_pct)} ({_money(equity - STARTING)} on {_money(STARTING, 0)}) vs "
      f"pre-registered fee-sensitivity median {_pct(EXPECTED_RETURN_TUNE_PCT)} (tune) / "
      f"{_pct(EXPECTED_RETURN_PROVE_PCT)} (prove). Exact V0022 expectation {_pct(V0022_RETURN_TUNE_PCT)} / "
      f"{_pct(V0022_RETURN_PROVE_PCT)}.")
    A(f"- **Trade count:** {len(trades)} closed vs expected {EXPECTED_TRADES_PER_WEEK_LOW * elapsed_days / 7:.1f}–"
      f"{EXPECTED_TRADES_PER_WEEK_HIGH * elapsed_days / 7:.1f} for {elapsed_days:.1f} days "
      f"({EXPECTED_TRADES_PER_WEEK_LOW:.2f}–{EXPECTED_TRADES_PER_WEEK_HIGH:.2f} per week).")
    A(f"- **Fees as a share of the result:** fees {_money(totals['fees'])}, slippage {_money(totals['slippage'])}; "
      f"fees are {'%.1f%%' % totals['fees_share_of_result'] if totals['fees_share_of_result'] is not None else 'n/a'} "
      f"of gross P&L before fees.")
    A(f"- **Green-day share:** {totals['green_days']} of {totals['days']} days "
      f"({'%.1f%%' % totals['green_share_all'] if totals['green_share_all'] is not None else 'n/a'} of all days; "
      f"{'%.1f%%' % totals['green_share_traded'] if totals['green_share_traded'] is not None else 'n/a'} of traded days).")
    A(f"- **Worst streak:** {totals['worst_trade_streak']} losing trades in a row; "
      f"{totals['worst_day_streak']} red days in a row.")
    A("")
    A("### Plain verdict")
    A("")
    A(verdict)
    A("")
    if stopped:
        A("### Final report")
        A("")
        A(f"- Stopped at **{state.get('stopped_at')}** with reason: **{state.get('stop_reason')}**.")
        A(f"- Final equity {_money(_equity_at(state, run_end))}, return {_pct((_equity_at(state, run_end) / STARTING - 1.0) * 100.0)}.")
        A(f"- {len(trades)} closed trades, fees {_money(totals['fees'])}, slippage {_money(totals['slippage'])}.")
        A("- The bot stays on the dashboard as a record with its stop reason. Nothing is promoted from it.")
        A("")
    A("### Trades (all closed trades in this run)")
    A("")
    if not trades:
        A("No closed trades yet.")
    else:
        A("| Pair | Side | Entry time | Entry price | Exit time | Exit price | Exit reason | Fees | Slippage | Slippage bps | P&L |")
        A("| --- | --- | --- | ---: | --- | ---: | --- | ---: | ---: | ---: | ---: |")
        for t in trades:
            reason = str(t.get("exit_reason") or t.get("exit_kind") or "").replace("|", "/").replace("\n", " ")
            bps = t.get("slippage_bps")
            A(f"| {t.get('pair')} | {t.get('side', 'long')} | {t.get('entry_time')} | "
              f"{float(t.get('entry_price', 0.0)):.6g} | {t.get('exit_time')} | "
              f"{float(t.get('exit_price', 0.0)):.6g} | {reason} | {_money(t.get('fees'))} | "
              f"{_money(t.get('slippage_usd', 0.0))} | {('%.2f' % bps) if bps is not None else 'n/a'} | "
              f"{_money(t.get('pnl'))} |")
    A("")
    A("### Data gaps and missed ticks")
    A("")
    A("The bot is ticked by the scheduled paper-bot workflow (about every 10–15 minutes). The runner logs a "
      "GAP record when two ticks are more than 45 minutes apart and never catches up missed candles; only "
      "the newest closed candle can open an entry.")
    A("")
    if not gaps["gaps"]:
        A(f"- Gaps over 45 minutes since the run start: **none** ({gaps['ticks']} ticks recorded).")
    else:
        A(f"- Gaps over 45 minutes since the run start: **{len(gaps['gaps'])}** (total {gaps['missed_minutes']} minutes):")
        A("")
        A("| Gap start | Gap end | Minutes |")
        A("| --- | --- | ---: |")
        for g in gaps["gaps"][-20:]:
            A(f"| {g.get('gap_start', '')} | {g.get('gap_end', '')} | {g.get('gap_minutes', '')} |")
    if gaps["errors"]:
        A("")
        A(f"- Data or API errors logged: **{len(gaps['errors'])}**. Latest: " +
          "; ".join(str(e.get("reason", ""))[:160] for e in gaps["errors"][-3:]))
    else:
        A(f"- Data or API errors logged since the run start: **none**.")
    A("")
    return "\n".join(L) + "\n"


def main():
    text = build_report()
    with open(OUT_PATH, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"Wrote {os.path.relpath(OUT_PATH, ROOT)} ({len(text)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
