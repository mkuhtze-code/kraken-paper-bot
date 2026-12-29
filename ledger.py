"""Paper-trading ledger: virtual cash, positions, fees, trades, equity.

All functions work on a plain dict (the state) so it is easy to save as JSON
and easy to test. No real orders, no exchange keys, no money can move.

Hard rules enforced here (not just in the strategy):
  * every position has a stop price below its entry price
  * the worst-case loss at the stop, fees included, is never above 1% of
    equity at the time of entry
  * a position never costs more than the cash we have (no leverage)
  * one position per pair at a time
  * a signal candle can only be traded once (reruns cannot duplicate trades)
  * every closed trade has an exit price and an exit reason
"""

import math

from config import RULES_VERSION, STARTING_BALANCE, TAKER_FEE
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


def position_value(state, prices=None):
    """Market value of all open positions at the given prices."""
    prices = prices or {}
    total = 0.0
    for pair, pos in state["positions"].items():
        price = prices.get(pair, pos.get("last_price", pos["entry_price"]))
        total += pos["qty"] * price
    return total


def current_equity(state, prices=None):
    """Cash plus the market value of open positions."""
    return state["cash"] + position_value(state, prices)


def size_position(equity, entry_price, stop, fee_rate=TAKER_FEE, risk_pct=RISK_PCT, exit_slippage=0.0):
    """How many coins to buy so the loss at the stop (fees included) is <= risk.

    Worst case per coin = (entry - stop fill) + entry fee + stop fill fee.
    exit_slippage is the backtest's slip on the stop fill; 0 for the live bot.
    Returns (qty, worst_case_loss).
    """
    if entry_price <= 0 or stop >= entry_price:
        return 0.0, 0.0
    stop_fill = stop * (1.0 - exit_slippage)
    loss_per_coin = (entry_price - stop_fill) + entry_price * fee_rate + stop_fill * fee_rate
    if loss_per_coin <= 0:
        return 0.0, 0.0
    budget = equity * risk_pct
    qty = _floor_qty(budget / loss_per_coin)
    return qty, qty * loss_per_coin


def open_position(state, pair, price, time_iso, candle_ts, reason, fee_rate=TAKER_FEE, risk_pct=RISK_PCT, exit_slippage=0.0, stop=None):
    """Open a long paper position. Returns (position_or_None, message).

    stop is the hard stop price from the bot's profile (fixed percent or ATR).
    When stop is None the old fixed-percent stop from strategy.py is used.
    """
    if price is None or price <= 0:
        return None, "Refused: invalid price."
    if pair in state["positions"]:
        return None, f"Refused: already have an open position in {pair}."
    key = f"{pair}|{candle_ts}"
    if key in state["entry_keys"]:
        return None, f"Refused: this signal candle ({candle_ts}) was already traded. Rerun ignored."

    stop = stop if stop is not None else stop_price(price)
    if stop >= price or stop <= 0:
        return None, "Refused: stop price is not below the entry price."

    equity = current_equity(state)
    qty, worst_loss = size_position(equity, price, stop, fee_rate, risk_pct, exit_slippage)

    # Never spend more cash than we have (no leverage, no borrowing).
    stop_fill = stop * (1.0 - exit_slippage)
    loss_per_coin = (price - stop_fill) + price * fee_rate + stop_fill * fee_rate
    max_qty = _floor_qty(state["cash"] / (price * (1.0 + fee_rate)))
    if qty > max_qty:
        qty = max_qty
        worst_loss = qty * loss_per_coin
    if qty <= 0:
        return None, "Refused: account is too small for a position."

    cost = qty * price
    fee = cost * fee_rate
    state["cash"] -= cost + fee
    state["fees_paid"] += fee

    pos = {
        "pair": pair,
        "qty": qty,
        "entry_price": price,
        "entry_time": time_iso,
        "entry_candle": candle_ts,
        "stop_price": stop,
        "entry_fee": fee,
        "risk_amount": worst_loss,
        "risk_pct_of_equity": (worst_loss / equity * 100.0) if equity > 0 else 0.0,
        "equity_at_entry": equity,
        "entry_reason": reason,
        "last_price": price,
    }
    state["positions"][pair] = pos
    state["entry_keys"].append(key)
    if len(state["entry_keys"]) > MAX_ENTRY_KEYS:
        state["entry_keys"] = state["entry_keys"][-MAX_ENTRY_KEYS:]
    return pos, f"Opened long {qty} {pair} at {price:.2f}"


def close_position(state, pair, price, time_iso, kind, reason, fee_rate=TAKER_FEE):
    """Close an open long position. Returns (trade_or_None, message)."""
    pos = state["positions"].get(pair)
    if not pos:
        return None, f"No open position in {pair}, nothing to close."
    if price is None or price <= 0:
        return None, "Refused: invalid exit price."

    proceeds = pos["qty"] * price
    exit_fee = proceeds * fee_rate
    entry_cost = pos["qty"] * pos["entry_price"]
    pnl = proceeds - entry_cost - pos["entry_fee"] - exit_fee
    fees = pos["entry_fee"] + exit_fee

    state["cash"] += proceeds - exit_fee
    state["fees_paid"] += exit_fee
    state["realized_pnl"] += pnl

    trade = {
        "id": f"{pair}|{pos['entry_candle']}|{pos['entry_time']}",
        "pair": pair,
        "qty": pos["qty"],
        "entry_price": pos["entry_price"],
        "entry_time": pos["entry_time"],
        "entry_fee": pos["entry_fee"],
        "entry_reason": pos["entry_reason"],
        "stop_price": pos["stop_price"],
        "risk_amount": pos["risk_amount"],
        "exit_price": price,
        "exit_time": time_iso,
        "exit_kind": kind,
        "exit_reason": reason,
        "exit_fee": exit_fee,
        "fees": fees,
        "pnl": pnl,
        "pnl_pct": (pnl / entry_cost * 100.0) if entry_cost else 0.0,
    }
    state["trades"].append(trade)
    del state["positions"][pair]
    return trade, f"Closed {pair} at {price:.2f}, PnL ${pnl:,.2f}"


def mark(state, time_iso, ts, prices=None):
    """Record equity, update peak and max drawdown. Returns current equity."""
    prices = prices or {}
    for pair, pos in state["positions"].items():
        if pair in prices and prices[pair] > 0:
            pos["last_price"] = prices[pair]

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
