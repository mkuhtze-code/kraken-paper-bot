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
        "entry_keys": [],
        "equity_curve": [],
        "fees_paid": 0.0,
        "funding_paid": 0.0,
        "borrow_paid": 0.0,
        "realized_pnl": 0.0,
        "peak_equity": float(starting_balance),
        "max_drawdown_pct": 0.0,
        "last_processed_candle": {},
        "market": {},
        "paused": False,
        "paused_reason": "",
        "last_check": None,
    }


def _floor_qty(qty):
    return math.floor(qty * 10 ** QTY_DECIMALS) / 10 ** QTY_DECIMALS


def liquidation_price(side, entry_price, leverage):
    """Paper liquidation price for isolated margin, no maintenance margin.

    Long: entry x (1 - 1/L). Short: entry x (1 + 1/L). None at 1x (no borrowing).
    """
    lev = float(leverage or 1.0)
    if lev <= 1.0 or not entry_price or entry_price <= 0:
        return None
    if side == "short":
        return entry_price * (1.0 + 1.0 / lev)
    return entry_price * (1.0 - 1.0 / lev)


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


def position_value(state, prices=None):
    """Margin plus unrealised profit of all open positions at the given prices."""
    prices = prices or {}
    total = 0.0
    for pair, pos in state["positions"].items():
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
               funding_rate=FUNDING_RATE_ANNUAL, exit_fee_rate=None):
    """The loss calculator: size one trade from its own stop distance and the risk amount.

    1. Stop distance = |entry - stop| (from the trade's own range, see daytrade.stop_for).
    2. Risk amount = risk_mode/risk_value of this bot's equity (dollar or percent).
    3. Size = risk amount / loss per unit at the stop (stop distance + entry fee + exit fee).
    4. Cut the size to fit the per-bot leverage cap and the cash (margin + entry fee).
    5. Keep the stop at least LIQ_GAP times nearer than the liquidation price
       (1.6x): if not, use less leverage (a smaller, more cash-backed position).
    6. Skip the trade if no whole unit fits, or the stop is not valid.

    Returns a dict with every number shown in the calculator block. Leverage
    changes the position size, never the money at risk.
    """
    exit_fee_rate = TAKER_FEE if exit_fee_rate is None else exit_fee_rate
    out = {"skip": True, "reason": "", "side": side, "entry": entry, "stop": stop,
           "stop_distance": 0.0, "stop_distance_pct": 0.0, "risk_mode": risk_mode,
           "risk_setting": risk_value, "risk_amount": 0.0, "risk_planned": 0.0,
           "qty": 0.0, "notional": 0.0, "margin": 0.0, "borrowed": 0.0,
           "leverage_set": float(leverage or 1.0), "leverage_max": float(leverage_max or 0.0),
           "leverage_used": 1.0, "leverage_capped": False, "liq_capped": False,
           "liquidation_price": None, "liq_distance": 0.0, "liq_distance_pct": 0.0,
           "liq_gap": None, "entry_fee": 0.0, "exit_fee_est": 0.0, "round_trip_fee": 0.0,
           "funding_est_per_day": 0.0, "funding_rate_annual": funding_rate,
           "risk_after": 0.0, "equity": float(equity or 0.0)}
    try:
        entry = float(entry)
        stop = float(stop)
    except (TypeError, ValueError):
        out["reason"] = "No valid entry or stop price."
        return out
    if entry <= 0 or stop <= 0 or stop == entry:
        out["reason"] = "No valid entry or stop price."
        return out
    if side == "long" and stop > entry:
        out["reason"] = "Stop price is above the entry of a long."
        return out
    if side == "short" and stop < entry:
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
        out["reason"] = "The risk amount is zero, so no trade is possible."
        return out
    lev_set = max(1.0, float(leverage or 1.0))
    lev_max = float(leverage_max) if leverage_max else lev_set
    lev_cap = max(1.0, min(lev_set, lev_max))
    lev_capped = lev_cap < lev_set - 1e-9

    # Liquidation gap: stop must be LIQ_GAP times nearer than the liquidation price.
    # A long at leverage L is liquidated entry / L below the entry (short: above).
    liq_capped = False
    lev_used = lev_cap
    if lev_used > 1.0:
        lev_allowed = min(entry / (LIQ_GAP * stop_dist), LIQ_STOP_FRACTION * entry / stop_dist)
        if lev_allowed < lev_used - 1e-9:
            liq_capped = True
            lev_used = max(1.0, math.floor(lev_allowed * 100.0) / 100.0)
    out.update({"leverage_set": lev_set, "leverage_max": lev_max, "leverage_used": lev_used,
                "leverage_capped": lev_capped, "liq_capped": liq_capped})

    qty_risk = planned / loss_per_unit
    notional_risk = qty_risk * entry
    # Margin plus the entry fee must fit in the cash we have.
    max_notional = min(cash / (1.0 / lev_used + fee_rate), cash * lev_max)
    notional = min(notional_risk, max_notional)
    qty = _floor_qty(notional / entry)
    if qty <= 0 or notional <= 0 or cash <= 0:
        out["reason"] = (f"Not enough cash: the smallest whole unit needs more margin than the "
                         f"${cash:,.2f} available at {lev_used:g}x.")
        return out
    notional = qty * entry
    margin = notional / lev_used
    borrowed = notional - margin
    entry_fee = notional * fee_rate
    exit_fee_est = qty * stop * exit_fee_rate
    round_trip_fee = entry_fee + exit_fee_est
    liq = liquidation_price(side, entry, lev_used)
    liq_dist = abs(entry - liq) if liq else 0.0
    risk_after = qty * loss_per_unit
    if risk_after > planned * 1.000001 and notional_risk <= max_notional:
        out["reason"] = "Risk amount is smaller than one unit at the stop."
        return out
    out.update({
        "skip": False, "qty": qty, "notional": notional, "margin": margin, "borrowed": borrowed,
        "liquidation_price": liq, "liq_distance": liq_dist,
        "liq_distance_pct": (liq_dist / entry * 100.0) if liq else 0.0,
        "liq_gap": (liq_dist / stop_dist) if (liq and stop_dist > 0) else None,
        "entry_fee": entry_fee, "exit_fee_est": exit_fee_est, "round_trip_fee": round_trip_fee,
        "funding_est_per_day": float(borrowed) * float(funding_rate) / 365.0,
        "risk_amount": planned, "risk_after": risk_after,
        "capped_by_leverage": notional < notional_risk - 1e-9,
        "reason": (f"Size cut to fit {lev_used:g}x leverage and the cash available."
                   if notional < notional_risk - 1e-9 else ""),
    })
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
                  short_borrow=False):
    """Open a paper position (long or short). Returns (position_or_None, message).

    stop is the hard stop price from the bot's rules (fixed percent, ATR or
    range stop for day trading). Sizing goes through calc_trade (the loss
    calculator): risk amount / stop distance, cut to fit the leverage cap,
    the cash and the 1.6x liquidation gap. risk_mode "pct" uses risk_pct (or
    risk_value) of equity; "usd" uses risk_value dollars per trade.
    """
    if price is None or price <= 0:
        return None, "Refused: invalid price."
    if pair in state["positions"]:
        return None, f"Refused: already have an open position in {pair}."
    if side not in ("long", "short"):
        return None, "Refused: side must be 'long' or 'short'."
    try:
        lev = float(leverage or 1.0)
    except (TypeError, ValueError):
        return None, "Refused: leverage must be a number."
    if lev < 1.0:
        return None, "Refused: leverage must be at least 1."
    key = f"{pair}|{candle_ts}"
    if key in state["entry_keys"]:
        return None, f"Refused: this signal candle ({candle_ts}) was already traded. Rerun ignored."

    stop = stop if stop is not None else stop_price(price)
    if side == "long" and (stop >= price or stop <= 0):
        return None, "Refused: stop price is not below the entry price of a long."
    if side == "short" and stop <= price:
        return None, "Refused: stop price is not above the entry price of a short."

    equity = current_equity(state)
    if (risk_mode or "pct").lower() == "pct" and risk_value is None:
        risk_value = risk_pct
    calc = calc_trade(equity, state["cash"], price, stop, fee_rate=fee_rate, side=side, leverage=lev,
                      leverage_max=leverage_max, risk_mode=risk_mode, risk_value=risk_value,
                      exit_slippage=exit_slippage,
                      exit_fee_rate=TAKER_FEE if exit_fee_rate is None else exit_fee_rate)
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
    }
    state["positions"][pair] = pos
    state["entry_keys"].append(key)
    if len(state["entry_keys"]) > MAX_ENTRY_KEYS:
        state["entry_keys"] = state["entry_keys"][-MAX_ENTRY_KEYS:]
    word = "long" if side == "long" else "short"
    msg = f"Opened {word} {qty} {pair} at {price:.2f}"
    if lev_used > 1.0:
        msg += f" with {lev_used:g}x leverage (notional ${notional:,.2f}, margin ${margin:,.2f})"
    return pos, msg


def close_position(state, pair, price, time_iso, kind, reason, fee_rate=TAKER_FEE,
                   slippage_usd=0.0, slippage_bps=None):
    """Close an open position at `price` (taker fee). Returns (trade_or_None, message).

    slippage_usd is the measured slippage cost of the exit fill (0 for bots
    without measured slippage); entry slippage, if any, is stored on the position.
    """
    pos = state["positions"].get(pair)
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
        "fees": fees,
        "pnl": pnl,
        "pnl_pct": (pnl / margin * 100.0) if margin else 0.0,
        "marks": [dict(m) for m in (pos.get("marks") or [])],
    }
    state["trades"].append(trade)
    del state["positions"][pair]
    return trade, f"Closed {pair} at {price:.2f}, PnL ${pnl:,.2f}"


def mark(state, time_iso, ts, prices=None):
    """Record equity, accrue paper funding, update peak and max drawdown."""
    prices = prices or {}
    for pair, pos in state["positions"].items():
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
    curve.append({"t": time_iso, "ts": int(ts), "e": round(equity, 2), "c": round(state["cash"], 2)})

    # Keep the state file small: halve old points when the curve gets long.
    limit = state.get("curve_limit", 2000)
    if len(curve) > limit:
        thinned = curve[::2]
        if thinned[-1] is not curve[-1]:
            thinned.append(curve[-1])
        state["equity_curve"] = thinned
    return equity
