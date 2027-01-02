"""Paper-trading ledger: virtual cash, positions, fees, margin, trades, equity.

All functions work on a plain dict (the state) so it is easy to save as JSON
and easy to test. No real orders, no exchange keys, no money can move.

Hard rules enforced here (not just in the strategy):
  * every position has a hard stop at entry and it never moves
  * the worst-case loss at the stop, fees included, is never above 1% of
    equity at the time of entry, whatever the leverage
  * leverage only changes the position size: margin used = notional / leverage
    and it must fit in the cash the bot has (1x = no borrowing)
  * a leveraged position has a liquidation price: long entry x (1 - 1/L),
    short entry x (1 + 1/L). The runner closes at that price and logs it
  * shorts are allowed only for day trading bots (the caller passes side)
  * one position per pair at a time
  * a signal candle can only be traded once (reruns cannot duplicate trades)
  * every closed trade has an exit price and an exit reason
  * borrowed money pays a paper funding estimate (8% a year, config.py)
"""

import math

import datetime as dt

from config import (FUNDING_RATE_ANNUAL, LEVERAGE_CAP_DEFAULT, LIQ_GAP, LIQ_STOP_FRACTION, RISK_PCT_DEFAULT, RISK_USD_DEFAULT,
                    RULES_VERSION, SHORT_BORROW_RATE_DAILY, STARTING_BALANCE, TAKER_FEE)
from strategy import RISK_PCT, stop_price
import brackets

QTY_DECIMALS = 8
MAX_ENTRY_KEYS = 400


def new_state(now_iso, starting_balance=STARTING_BALANCE):
    """Fresh paper account."""
    return {
        "version": 1,
        "rules_version": RULES_VERSION,
        "mode": "paper",
        "created_at": now_iso,
        "starting_balance": float(starting_balance),
        "cash": float(starting_balance),
        "positions": {},
        "trades": [],
        "manual_positions": {},
        "manual_trades": [],
        "entry_keys": [],
        "equity_curve": [],
        "fees_paid": 0.0,
        "funding_paid": 0.0,
        "borrow_paid": 0.0,
        "realized_pnl": 0.0,
        "peak_equity": float(starting_balance),
        "max_drawdown_pct": 0.0,
        "last_processed_candle": {},
        "pending_entry": {},
        "pending_exit": {},
        "market": {},
        "paused": False,
        "paused_reason": "",
        "last_check": None,
    }


def _floor_qty(qty):
    return math.floor(qty * 10 ** QTY_DECIMALS) / 10 ** QTY_DECIMALS


def liquidation_price(side, entry_price, leverage, mmr=0.0):
    """Paper isolated-margin liquidation price with a maintenance margin rate.

    Long: entry x (1 - 1/L + mmr). Short: entry x (1 + 1/L - mmr).
    With mmr=0 this is the old no-maintenance formula; at 1x and mmr=0 it
    returns None (no borrowing). With a real Binance bracket mmr it returns the
    real estimated liquidation price even at 1x.
    """
    lev = float(leverage or 1.0)
    mmr = max(0.0, float(mmr or 0.0))
    if not entry_price or entry_price <= 0:
        return None
    if lev <= 1.0 and mmr <= 0.0:
        return None
    if side == "short":
        px = entry_price * (1.0 + 1.0 / lev - mmr)
    else:
        px = entry_price * (1.0 - 1.0 / lev + mmr)
    return px if px > 0 else None


def funding_cost(borrowed, seconds, annual_rate=FUNDING_RATE_ANNUAL):
    """Paper estimate of the cost of borrowed money over `seconds`."""
    if not borrowed or borrowed <= 0 or not seconds or seconds <= 0:
        return 0.0
    return float(borrowed) * float(annual_rate) * float(seconds) / (365.0 * 86400.0)


def _iso_seconds(text):
    """UTC seconds for an ISO timestamp. Returns None when it cannot be read."""
    if not text:
        return None
    try:
        when = dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    return int(when.timestamp())


def _accrue_short_borrow(state, pos, ts):
    """Charge simple daily borrow cost on a short's notional up to `ts`.

    Rate is SHORT_BORROW_RATE_DAILY (0.03% per day, a stated paper assumption).
    Accrued cost is taken from cash and stored on the position and the account.
    """
    if pos.get("side", "long") != "short":
        return 0.0
    if float(pos.get("borrow_rate_daily", 0.0) or 0.0) <= 0.0:
        return 0.0
    notional = float(pos.get("notional") or 0.0)
    if notional <= 0 or ts is None:
        return 0.0
    last = pos.get("borrow_ts")
    if last is None:
        pos["borrow_ts"] = int(ts)
        return 0.0
    seconds = int(ts) - int(last)
    if seconds <= 0:
        return 0.0
    rate = float(pos.get("borrow_rate_daily", SHORT_BORROW_RATE_DAILY))
    cost = notional * rate * seconds / 86400.0
    if cost > 0:
        pos["borrow_paid"] = float(pos.get("borrow_paid", 0.0) or 0.0) + cost
        pos["borrow_ts"] = int(ts)
        state["borrow_paid"] = float(state.get("borrow_paid", 0.0) or 0.0) + cost
        state["cash"] -= cost
    return cost


def _open_containers(state):
    return (state.get("positions") or {}, state.get("manual_positions") or {})


def position_value(state, prices=None):
    """Margin plus unrealised profit of all open positions at the given prices."""
    prices = prices or {}
    total = 0.0
    for container in _open_containers(state):
        for pair, pos in container.items():
            price = prices.get(pair, pos.get("last_price", pos["entry_price"]))
            margin = pos.get("margin", pos["qty"] * pos["entry_price"])
            if pos.get("side", "long") == "short":
                total += margin + pos["qty"] * (pos["entry_price"] - price)
            else:
                total += margin + pos["qty"] * (price - pos["entry_price"])
    return total


def current_equity(state, prices=None):
    """Cash plus margin and unrealised profit of open positions."""
    return state["cash"] + position_value(state, prices)


def manual_contribution(state, prices=None):
    """Profit or loss from manual trades only, open and closed."""
    prices = prices or {}
    total = 0.0
    for pair, pos in (state.get("manual_positions") or {}).items():
        price = prices.get(pair, pos.get("last_price", pos["entry_price"]))
        qty = pos.get("qty", 0.0)
        entry = pos.get("entry_price", 0.0)
        unreal = qty * (price - entry) if pos.get("side", "long") == "long" else qty * (entry - price)
        total += unreal - float(pos.get("entry_fee", 0.0) or 0.0) - float(pos.get("funding_paid", 0.0) or 0.0) - float(pos.get("borrow_paid", 0.0) or 0.0)
    for t in state.get("manual_trades") or []:
        total += float(t.get("pnl", 0.0) or 0.0)
    return total


def auto_equity(state, prices=None):
    """Equity from the bot's own automatic trading only (manual P/L removed)."""
    return current_equity(state, prices) - manual_contribution(state, prices)


def risk_amount_for(equity, risk_mode="pct", risk_value=None):
    """Money at risk for one trade from the per-bot risk setting.

    risk_mode "pct": risk_value is a fraction of equity (0.01 = 1%).
    risk_mode "usd": risk_value is a dollar amount, never more than the equity.
    Returns (amount, note).
    """
    equity = max(0.0, float(equity or 0.0))
    mode = (risk_mode or "pct").lower()
    if risk_value is None:
        risk_value = RISK_PCT_DEFAULT if mode == "pct" else RISK_USD_DEFAULT
    value = float(risk_value)
    if mode == "usd":
        amount = min(value, equity)
        note = f"${value:,.2f} per trade (dollar risk" + (
            f", cut to equity ${equity:,.2f}" if value > equity else "") + ")"
        return amount, note
    amount = equity * value
    return amount, f"{value * 100:g}% of equity ${equity:,.2f} = ${amount:,.2f}"


def calc_trade(equity, cash, entry, stop, fee_rate=TAKER_FEE, side="long", leverage=1.0,
               leverage_max=None, risk_mode="pct", risk_value=None, exit_slippage=0.0,
               funding_rate=FUNDING_RATE_ANNUAL, exit_fee_rate=None, pair=None):
    """The one loss calculator: size one trade from its stop and risk amount.

    1. Stop distance = |entry - stop| (the trade's own stop).
    2. Risk amount = risk_mode/risk_value of this bot's equity (dollar or percent).
    3. Size = risk amount / loss per unit at the stop (fees and slippage included).
    4. Leverage ceiling = the lower of the bot setting, the bot ceiling and the
       Binance USD-M bracket max leverage for the position's notional size. A
       tighter bracket reduces the leverage (and therefore the size if margin
       is the limit), never the other way. The stop stays LIQ_GAP times nearer
       than the liquidation price, using the bracket's real maintenance margin
       rate. Liquidation: long entry x (1 - 1/L + mmr), short entry x (1 + 1/L - mmr).
    5. Cut the size to fit the cash (margin + entry fee) and skip with a clear
       reason when the margin is short, the stop is too close to liquidation, or
       no whole unit fits.

    Returns a dict with every number shown in the calculator block. Leverage
    changes the position size, never the money at risk. Pair is optional for
    old callers; when given and listed in data/binance_brackets.json the real
    Binance bracket table is used.
    """
    exit_fee_rate = TAKER_FEE if exit_fee_rate is None else exit_fee_rate
    out = {"skip": True, "skip_code": "", "reason": "", "side": side, "entry": entry, "stop": stop,
           "pair": pair, "stop_distance": 0.0, "stop_distance_pct": 0.0, "risk_mode": risk_mode,
           "risk_setting": risk_value, "risk_amount": 0.0, "risk_planned": 0.0,
           "qty": 0.0, "notional": 0.0, "margin": 0.0, "borrowed": 0.0,
           "leverage_set": float(leverage or 1.0), "leverage_max": float(leverage_max or 0.0),
           "effective_leverage_cap": float(leverage or 1.0),
           "leverage_used": 1.0, "leverage_capped": False, "liq_capped": False,
           "bracket": None, "bracket_max_leverage": None, "bracket_capped": False,
           "maintenance_margin_rate": 0.0, "maintenance_margin_usd": 0.0,
           "liquidation_price": None, "liq_distance": 0.0, "liq_distance_pct": 0.0,
           "liq_gap": None, "entry_fee": 0.0, "exit_fee_est": 0.0, "round_trip_fee": 0.0,
           "funding_est_per_day": 0.0, "funding_rate_annual": funding_rate,
           "risk_after": 0.0, "equity": float(equity or 0.0), "cash": float(cash or 0.0)}
    try:
        entry = float(entry)
        stop = float(stop)
    except (TypeError, ValueError):
        out["skip_code"] = "invalid_stop"
        out["reason"] = "No valid entry or stop price."
        return out
    if entry <= 0 or stop <= 0 or stop == entry:
        out["skip_code"] = "invalid_stop"
        out["reason"] = "No valid entry or stop price."
        return out
    if side == "long" and stop > entry:
        out["skip_code"] = "invalid_stop"
        out["reason"] = "Stop price is above the entry of a long."
        return out
    if side == "short" and stop < entry:
        out["skip_code"] = "invalid_stop"
        out["reason"] = "Stop price is below the entry of a short."
        return out
    sign = 1.0 if side == "long" else -1.0
    stop_dist = abs(entry - stop)
    stop_fill = stop * (1.0 - exit_slippage * sign)
    loss_per_unit = abs(entry - stop_fill) + entry * fee_rate + stop_fill * exit_fee_rate
    planned, note = risk_amount_for(equity, risk_mode, risk_value)
    out.update({"stop_distance": stop_dist, "stop_distance_pct": stop_dist / entry * 100.0,
                "risk_planned": planned, "risk_note": note})
    if loss_per_unit <= 0 or planned <= 0:
        out["skip_code"] = "risk_zero"
        out["reason"] = "The risk amount is zero, so no trade is possible."
        return out
    lev_set = max(1.0, float(leverage or 1.0))
    lev_max = max(1.0, float(leverage_max) if leverage_max else lev_set)
    lev_cap = max(1.0, min(lev_set, lev_max))
    lev_capped = lev_cap < lev_set - 1e-9
    qty_risk = planned / loss_per_unit
    notional_risk = qty_risk * entry

    use_bracket = bool(pair and brackets.has_brackets(pair))

    def max_notional_for(lev):
        return min(cash / (1.0 / lev + fee_rate), cash * lev_max)

    def provisional_notional(lev):
        return min(notional_risk, max_notional_for(lev))

    liq_capped = False
    bracket_capped = False
    lev_used = lev_cap
    bracket = None
    mmr = 0.0
    bracket_max = None
    effective_cap = lev_cap
    if use_bracket:
        # Tighten the leverage to fit the notional bracket, then the stop-to-
        # liquidation gap using the bracket's real maintenance margin rate.
        for _ in range(12):
            b = brackets.bracket_for_notional(pair, provisional_notional(lev_used))
            if not b:
                break
            bmax = max(1.0, float(b["max_leverage"]))
            eff = min(lev_cap, bmax)
            if eff < effective_cap:
                effective_cap = eff
            if eff < lev_used - 1e-9:
                bracket_capped = True
                lev_used = max(1.0, eff)
                continue
            break
        b = brackets.bracket_for_notional(pair, provisional_notional(lev_used))
        if b:
            mmr = float(b["maintenance_margin_rate"])
            bracket = b
            bracket_max = max(1.0, float(b["max_leverage"]))
            effective_cap = max(1.0, min(effective_cap, bracket_max))
        if lev_used > 1.0:
            denom = LIQ_GAP * stop_dist / entry + mmr
            lev_allowed = (1.0 / denom) if denom > 0 else lev_used
            if lev_allowed < lev_used - 1e-9:
                liq_capped = True
                lev_used = max(1.0, math.floor(lev_allowed * 100.0) / 100.0)
        # A smaller position after a leverage cut may fall in another bracket.
        for _ in range(12):
            b = brackets.bracket_for_notional(pair, provisional_notional(lev_used))
            if not b:
                break
            bmax = max(1.0, float(b["max_leverage"]))
            if lev_used > bmax + 1e-9:
                bracket_capped = True
                lev_used = max(1.0, bmax)
                continue
            bracket = b
            bracket_max = bmax
            mmr = float(b["maintenance_margin_rate"])
            effective_cap = max(1.0, min(effective_cap, bmax))
            break
    else:
        # Legacy path for callers with no pair / unsupported pairs.
        if lev_used > 1.0:
            lev_allowed = min(entry / (LIQ_GAP * stop_dist), LIQ_STOP_FRACTION * entry / stop_dist)
            if lev_allowed < lev_used - 1e-9:
                liq_capped = True
                lev_used = max(1.0, math.floor(lev_allowed * 100.0) / 100.0)
    out.update({"leverage_set": lev_set, "leverage_max": lev_max,
                "effective_leverage_cap": effective_cap,
                "leverage_used": lev_used, "leverage_capped": lev_capped,
                "liq_capped": liq_capped, "bracket_capped": bracket_capped,
                "bracket": bracket, "bracket_max_leverage": bracket_max,
                "maintenance_margin_rate": mmr})

    if cash <= 0:
        out["skip_code"] = "margin_short"
        out["reason"] = (f"Not enough cash (margin short): the smallest whole unit needs more margin than the "
                         f"${cash:,.2f} available at {lev_used:g}x.")
        return out
    qty = 0.0
    notional = 0.0
    for _ in range(12):
        max_notional = max_notional_for(lev_used)
        notional = min(notional_risk, max_notional)
        qty = _floor_qty(notional / entry)
        if qty <= 0 or notional <= 0:
            if notional_risk < entry * 1e-8:
                out["skip_code"] = "min_unit"
                out["reason"] = "Risk amount is smaller than one unit at the stop."
                return out
            out["skip_code"] = "margin_short"
            out["reason"] = (f"Not enough cash (margin short): the smallest whole unit needs more margin than the "
                             f"${cash:,.2f} available at {lev_used:g}x.")
            return out
        notional = qty * entry
        if not use_bracket:
            break
        b = brackets.bracket_for_notional(pair, notional)
        if not b:
            break
        bmax = max(1.0, float(b["max_leverage"]))
        if lev_used > bmax + 1e-9:
            bracket_capped = True
            lev_used = max(1.0, bmax)
            continue
        bracket = b
        bracket_max = bmax
        mmr = float(b["maintenance_margin_rate"])
        effective_cap = max(1.0, min(effective_cap, bmax))
        break
    out.update({"leverage_used": lev_used, "effective_leverage_cap": effective_cap,
                "bracket_capped": bracket_capped, "bracket": bracket,
                "bracket_max_leverage": bracket_max, "maintenance_margin_rate": mmr})
    margin = notional / lev_used
    borrowed = notional - margin
    entry_fee = notional * fee_rate
    exit_fee_est = qty * stop * exit_fee_rate
    round_trip_fee = entry_fee + exit_fee_est
    liq = liquidation_price(side, entry, lev_used, mmr=mmr if use_bracket else 0.0)
    liq_dist = abs(entry - liq) if liq else 0.0
    risk_after = qty * loss_per_unit
    if risk_after > planned * 1.000001 and notional_risk <= max_notional_for(lev_used):
        out["skip_code"] = "min_unit"
        out["reason"] = "Risk amount is smaller than one unit at the stop."
        return out
    if use_bracket and liq and stop_dist > 0 and liq_dist < stop_dist - 1e-12:
        out["skip_code"] = "stop_too_close_to_liquidation"
        out["reason"] = (f"The stop is too close to the liquidation price (stop {stop_dist / entry * 100:.2f}% away, "
                         f"liquidation {liq_dist / entry * 100:.2f}% away at {lev_used:g}x). "
                         f"No trade: the liquidation price would be hit before the stop.")
        out.update({"liquidation_price": liq, "liq_distance": liq_dist,
                    "liq_distance_pct": (liq_dist / entry * 100.0) if liq else 0.0,
                    "liq_gap": (liq_dist / stop_dist) if (liq and stop_dist > 0) else None,
                    "notional": notional, "margin": margin})
        return out
    out.update({
        "skip": False, "skip_code": "", "qty": qty, "notional": notional, "margin": margin, "borrowed": borrowed,
        "liquidation_price": liq, "liq_distance": liq_dist,
        "liq_distance_pct": (liq_dist / entry * 100.0) if liq else 0.0,
        "liq_gap": (liq_dist / stop_dist) if (liq and stop_dist > 0) else None,
        "entry_fee": entry_fee, "exit_fee_est": exit_fee_est, "round_trip_fee": round_trip_fee,
        "funding_est_per_day": float(borrowed) * float(funding_rate) / 365.0,
        "maintenance_margin_usd": notional * mmr if use_bracket else 0.0,
        "risk_amount": planned, "risk_after": risk_after,
        "capped_by_leverage": notional < notional_risk - 1e-9,
        "reason": (f"Size cut to fit {lev_used:g}x leverage and the cash available."
                   if notional < notional_risk - 1e-9 else ""),
    })
    if bracket_capped:
        cap_note = f"Bracket cap applied: leverage cut to {lev_used:g}x to fit this notional bracket."
        out["reason"] = (out["reason"] + " " + cap_note).strip()
    return out


def size_position(equity, entry_price, stop, fee_rate=TAKER_FEE, risk_pct=RISK_PCT,
                  exit_slippage=0.0, side="long"):
    """How many coins to buy/sell so the loss at the stop (fees included) is <= risk.

    Worst case per coin = |entry - stop fill| + entry fee + stop fill fee.
    exit_slippage is the backtest's slip on the stop fill; 0 for the live bot.
    Returns (qty, worst_case_loss). Leverage is NOT applied here: risk stays
    1% of equity, and the caller caps the notional by the leverage limit.
    """
    if entry_price <= 0:
        return 0.0, 0.0
    if side == "short":
        if stop <= entry_price:
            return 0.0, 0.0
        stop_fill = stop * (1.0 + exit_slippage)
        loss_per_coin = (stop_fill - entry_price) + entry_price * fee_rate + stop_fill * fee_rate
    else:
        if stop >= entry_price:
            return 0.0, 0.0
        stop_fill = stop * (1.0 - exit_slippage)
        loss_per_coin = (entry_price - stop_fill) + entry_price * fee_rate + stop_fill * fee_rate
    if loss_per_coin <= 0:
        return 0.0, 0.0
    budget = equity * risk_pct
    qty = _floor_qty(budget / loss_per_coin)
    return qty, qty * loss_per_coin


def open_position(state, pair, price, time_iso, candle_ts, reason, fee_rate=TAKER_FEE, risk_pct=RISK_PCT,
                  exit_slippage=0.0, stop=None, side="long", leverage=1.0, fee_mode="taker", ts=None,
                  risk_mode="pct", risk_value=None, leverage_max=None, exit_fee_rate=None,
                  short_borrow=False, capital_equity=None, capital_cash=None, pool_slice=None,
                  manual=False, take_profit=None):
    """Open a paper position (long or short). Returns (position_or_None, message).

    stop is the hard stop price from the bot's rules (fixed percent, ATR or
    range stop for day trading). Sizing goes through calc_trade (the loss
    calculator): risk amount / stop distance, cut to fit the leverage cap,
    the cash and the 1.6x liquidation gap. risk_mode "pct" uses risk_pct (or
    risk_value) of equity; "usd" uses risk_value dollars per trade.
    """
    if price is None or price <= 0:
        return None, "Refused: invalid price."
    state.setdefault("positions", {})
    state.setdefault("manual_positions", {})
    state.setdefault("trades", [])
    state.setdefault("manual_trades", [])
    if manual:
        if state["manual_positions"]:
            return None, "Refused: a manual trade is already open for this bot. Close it first."
        container = state["manual_positions"]
        key = f"manual|{pair}|{candle_ts}"
    else:
        if pair in state["positions"]:
            return None, f"Refused: already have an open position in {pair}."
        container = state["positions"]
        key = f"{pair}|{candle_ts}"
    if side not in ("long", "short"):
        return None, "Refused: side must be 'long' or 'short'."
    try:
        lev = float(leverage or 1.0)
    except (TypeError, ValueError):
        return None, "Refused: leverage must be a number."
    if lev < 1.0:
        return None, "Refused: leverage must be at least 1."
    if key in state.setdefault("entry_keys", []):
        return None, f"Refused: this signal candle ({candle_ts}) was already traded. Rerun ignored."

    stop = stop if stop is not None else stop_price(price)
    if side == "long" and (stop >= price or stop <= 0):
        return None, "Refused: stop price is not below the entry price of a long."
    if side == "short" and stop <= price:
        return None, "Refused: stop price is not above the entry price of a short."

    raw_equity = current_equity(state)
    equity = float(capital_equity) if capital_equity is not None else raw_equity
    cash_avail = float(capital_cash) if capital_cash is not None else state["cash"]
    if (risk_mode or "pct").lower() == "pct" and risk_value is None:
        risk_value = risk_pct
    calc = calc_trade(equity, cash_avail, price, stop, fee_rate=fee_rate, side=side, leverage=lev,
                      leverage_max=leverage_max, risk_mode=risk_mode, risk_value=risk_value,
                      exit_slippage=exit_slippage,
                      exit_fee_rate=TAKER_FEE if exit_fee_rate is None else exit_fee_rate,
                      pair=pair)
    if calc["skip"]:
        return None, f"Refused: {calc['reason']}"
    qty, notional, margin = calc["qty"], calc["notional"], calc["margin"]
    lev_used = calc["leverage_used"]
    borrowed, fee = calc["borrowed"], calc["entry_fee"]
    stop_dist = calc["stop_distance"]
    state["cash"] -= margin + fee
    state["fees_paid"] += fee
    liq = calc["liquidation_price"]
    liq_before_stop = bool(liq and calc["liq_distance"] < stop_dist)
    worst_loss = calc["risk_after"]

    pos = {
        "pair": pair,
        "side": side,
        "qty": qty,
        "entry_price": price,
        "entry_time": time_iso,
        "entry_candle": candle_ts,
        "stop_price": stop,
        "stop_distance": stop_dist,
        "stop_distance_pct": calc["stop_distance_pct"],
        "entry_fee": fee,
        "risk_amount": worst_loss,
        "risk_planned": calc["risk_planned"],
        "risk_mode": risk_mode,
        "risk_setting": calc["risk_setting"],
        "risk_pct_of_equity": (worst_loss / equity * 100.0) if equity > 0 else 0.0,
        "equity_at_entry": equity,
        "entry_reason": reason,
        "last_price": price,
        "leverage": lev_used,
        "leverage_set": lev,
        "leverage_max": calc["leverage_max"],
        "notional": notional,
        "margin": margin,
        "borrowed": borrowed,
        "liquidation_price": liq,
        "liq_before_stop": liq_before_stop,
        "liq_distance_pct": calc["liq_distance_pct"],
        "liq_gap": calc["liq_gap"],
        "round_trip_fee": calc["round_trip_fee"],
        "entry_fee_est": calc["entry_fee"],
        "exit_fee_est": calc["exit_fee_est"],
        "funding_est_per_day": calc["funding_est_per_day"],
        "funding_rate_annual": calc["funding_rate_annual"],
        "funding_paid": 0.0,
        "funding_ts": ts,
        "borrow_rate_daily": SHORT_BORROW_RATE_DAILY if (side == "short" and short_borrow) else 0.0,
        "borrow_paid": 0.0,
        "borrow_ts": (int(ts) if ts is not None else _iso_seconds(time_iso)) if (side == "short" and short_borrow) else None,
        "fee_mode": fee_mode,
        "capped_by_leverage": bool(calc["capped_by_leverage"]),
        "liq_capped": bool(calc["liq_capped"]),
        "bracket_capped": bool(calc.get("bracket_capped")),
        "effective_leverage_cap": calc.get("effective_leverage_cap"),
        "bracket_max_leverage": calc.get("bracket_max_leverage"),
        "maintenance_margin_rate": calc.get("maintenance_margin_rate"),
        "bracket": calc.get("bracket"),
        "pool_slice": pool_slice,
        "calculator": dict(calc),
        "manual": bool(manual),
        "take_profit": take_profit,
        "exit_trigger": None,
    }
    container[pair] = pos
    state["entry_keys"].append(key)
    if len(state["entry_keys"]) > MAX_ENTRY_KEYS:
        state["entry_keys"] = state["entry_keys"][-MAX_ENTRY_KEYS:]
    word = "long" if side == "long" else "short"
    msg = f"Opened {word} {qty} {pair} at {price:.2f}"
    if lev_used > 1.0:
        msg += f" with {lev_used:g}x leverage (notional ${notional:,.2f}, margin ${margin:,.2f})"
    return pos, msg


def close_position(state, pair, price, time_iso, kind, reason, fee_rate=TAKER_FEE,
                   slippage_usd=0.0, slippage_bps=None, manual=False, exit_trigger=None):
    """Close an open position at `price` (taker fee). Returns (trade_or_None, message).

    slippage_usd is the measured slippage cost of the exit fill (0 for bots
    without measured slippage); entry slippage, if any, is stored on the position.
    """
    state.setdefault("positions", {})
    state.setdefault("manual_positions", {})
    state.setdefault("trades", [])
    state.setdefault("manual_trades", [])
    container = state["manual_positions"] if manual else state["positions"]
    pos = container.get(pair)
    if not pos:
        return None, f"No open position in {pair}, nothing to close."
    if price is None or price <= 0:
        return None, "Refused: invalid exit price."

    side = pos.get("side", "long")
    qty = pos["qty"]
    margin = pos.get("margin", qty * pos["entry_price"])
    if side == "short":
        _accrue_short_borrow(state, pos, _iso_seconds(time_iso))
        gross = qty * (pos["entry_price"] - price)
        proceeds = qty * price
    else:
        gross = qty * (price - pos["entry_price"])
        proceeds = qty * price
    exit_fee = proceeds * fee_rate
    funding = pos.get("funding_paid", 0.0)
    borrow = float(pos.get("borrow_paid", 0.0) or 0.0)
    pnl = gross - pos["entry_fee"] - exit_fee - funding - borrow
    fees = pos["entry_fee"] + exit_fee

    state["cash"] += margin + gross - exit_fee
    state["fees_paid"] += exit_fee
    state["realized_pnl"] += pnl

    trade = {
        "id": f"{pair}|{pos['entry_candle']}|{pos['entry_time']}",
        "pair": pair,
        "side": side,
        "leverage": pos.get("leverage", 1.0),
        "leverage_set": pos.get("leverage_set", pos.get("leverage", 1.0)),
        "liq_gap": pos.get("liq_gap"),
        "round_trip_fee": pos.get("round_trip_fee"),
        "effective_leverage_cap": pos.get("effective_leverage_cap"),
        "bracket_max_leverage": pos.get("bracket_max_leverage"),
        "maintenance_margin_rate": pos.get("maintenance_margin_rate"),
        "bracket_capped": pos.get("bracket_capped"),
        "bracket": pos.get("bracket"),
        "pool_slice": pos.get("pool_slice"),
        "calculator": pos.get("calculator"),
        "qty": qty,
        "entry_price": pos["entry_price"],
        "entry_time": pos["entry_time"],
        "entry_fee": pos["entry_fee"],
        "entry_reason": pos["entry_reason"],
        "stop_price": pos["stop_price"],
        "liquidation_price": pos.get("liquidation_price"),
        "margin": margin,
        "notional": pos.get("notional", qty * pos["entry_price"]),
        "risk_amount": pos["risk_amount"],
        "exit_price": price,
        "exit_time": time_iso,
        "exit_kind": kind,
        "exit_reason": reason,
        "exit_fee": exit_fee,
        "entry_slippage_usd": round(float(pos.get("entry_slippage_usd", 0.0) or 0.0), 6),
        "exit_slippage_usd": round(float(slippage_usd or 0.0), 6),
        "slippage_usd": round(float(pos.get("entry_slippage_usd", 0.0) or 0.0) + float(slippage_usd or 0.0), 6),
        "slippage_bps": (slippage_bps if slippage_bps is not None else pos.get("slippage_bps")),
        "funding": funding,
        "borrow": borrow,
        "borrow_rate_daily": pos.get("borrow_rate_daily", 0.0),
        "fee_mode": pos.get("fee_mode", "taker"),
        "entry_fill_rule": pos.get("entry_fill_rule", "same_candle"),
        "exit_fill_rule": pos.get("exit_fill_rule", "same_candle"),
        "fees": fees,
        "pnl": pnl,
        "pnl_pct": (pnl / margin * 100.0) if margin else 0.0,
        "marks": [dict(m) for m in (pos.get("marks") or [])],
        "manual": bool(manual),
        "take_profit": pos.get("take_profit"),
        "exit_trigger": exit_trigger,
    }
    (state["manual_trades"] if manual else state["trades"]).append(trade)
    del container[pair]
    return trade, f"Closed {pair} at {price:.2f}, PnL ${pnl:,.2f}"


def mark(state, time_iso, ts, prices=None):
    """Record equity, accrue paper funding, update peak and max drawdown."""
    prices = prices or {}
    for container in _open_containers(state):
        for pair, pos in container.items():
            if pair in prices and prices[pair] > 0:
                pos["last_price"] = prices[pair]
            last = pos.get("last_price", pos.get("entry_price"))
            if last is not None and pos.get("qty") is not None and pos.get("entry_price") is not None:
                side = pos.get("side", "long")
                qty = pos["qty"]
                entry = pos["entry_price"]
                unreal = qty * (last - entry) if side == "long" else qty * (entry - last)
                pos.setdefault("marks", []).append({
                    "t": time_iso, "ts": int(ts), "price": float(last),
                    "unrealized_pnl": round(unreal, 2),
                })
            _accrue_short_borrow(state, pos, int(ts))
            borrowed = pos.get("borrowed", 0.0)
            if borrowed and borrowed > 0:
                last = pos.get("funding_ts")
                if last is None:
                    pos["funding_ts"] = int(ts)
                else:
                    cost = funding_cost(borrowed, int(ts) - int(last))
                    if cost > 0:
                        pos["funding_paid"] = pos.get("funding_paid", 0.0) + cost
                        pos["funding_ts"] = int(ts)
                        state["cash"] -= cost
                        state["funding_paid"] = state.get("funding_paid", 0.0) + cost

    for pair, value in prices.items():
        if value is None or value <= 0:
            continue
        history = state.setdefault("price_history", {}).setdefault(pair, [])
        history.append({"t": time_iso, "ts": int(ts), "p": float(value)})
        if len(history) > 1500:
            state["price_history"][pair] = history[-1200:]

    equity = current_equity(state, prices)
    peak = max(state.get("peak_equity", equity), equity)
    state["peak_equity"] = peak
    dd = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
    state["max_drawdown_pct"] = max(state.get("max_drawdown_pct", 0.0), dd)

    curve = state.setdefault("equity_curve", [])
    limit = state.get("curve_limit", 2000)
    has_manual = bool(state.get("manual_positions") or state.get("manual_trades") or "auto_equity_curve" in state)
    if has_manual:
        if "auto_equity_curve" not in state:
            state["auto_equity_curve"] = [dict(p) for p in curve]
        auto_eq = auto_equity(state, prices)
        state["auto_equity_curve"].append({"t": time_iso, "ts": int(ts), "e": round(auto_eq, 2), "c": round(state["cash"], 2)})
        auto_curve = state["auto_equity_curve"]
        if len(auto_curve) > limit:
            thinned_auto = auto_curve[::2]
            if thinned_auto[-1] is not auto_curve[-1]:
                thinned_auto.append(auto_curve[-1])
            state["auto_equity_curve"] = thinned_auto
    curve.append({"t": time_iso, "ts": int(ts), "e": round(equity, 2), "c": round(state["cash"], 2)})

    # Keep the state file small: halve old points when the curve gets long.
    if len(curve) > limit:
        thinned = curve[::2]
        if thinned[-1] is not curve[-1]:
            thinned.append(curve[-1])
        state["equity_curve"] = thinned
    return equity
