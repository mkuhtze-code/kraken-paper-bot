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

from config import (FUNDING_RATE_ANNUAL, RULES_VERSION, STARTING_BALANCE, TAKER_FEE)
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
                  exit_slippage=0.0, stop=None, side="long", leverage=1.0, fee_mode="taker", ts=None):
    """Open a paper position (long or short). Returns (position_or_None, message).

    stop is the hard stop price from the bot's rules (fixed percent, ATR or
    1.5 x ATR for day trading). side is "long" or "short"; "short" is only
    passed by the day trading runner. leverage >= 1: margin used is notional
    divided by leverage, and the margin plus fee must fit in the cash we have.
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
    qty, worst_loss = size_position(equity, price, stop, fee_rate, risk_pct, exit_slippage, side)
    sign = 1.0 if side == "long" else -1.0
    stop_fill = stop * (1.0 - exit_slippage * sign)
    loss_per_coin = abs(price - stop_fill) + price * fee_rate + stop_fill * fee_rate

    # Margin plus the entry fee must fit in the cash we have. 1x = no borrowing.
    max_notional = state["cash"] / (1.0 / lev + fee_rate)
    max_qty = _floor_qty(max_notional / price)
    capped_by_leverage = qty > max_qty
    if capped_by_leverage:
        qty = max_qty
        worst_loss = qty * loss_per_coin
    if qty <= 0:
        return None, "Refused: account is too small for a position."

    notional = qty * price
    margin = notional / lev
    borrowed = notional - margin
    fee = notional * fee_rate if fee_mode == "maker" else notional * fee_rate
    # fee_rate already carries maker or taker; fee_mode is kept for the record.
    state["cash"] -= margin + fee
    state["fees_paid"] += fee
    liq = liquidation_price(side, price, lev)
    liq_before_stop = bool(liq and ((side == "long" and liq > stop) or (side == "short" and liq < stop)))

    pos = {
        "pair": pair,
        "side": side,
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
        "leverage": lev,
        "notional": notional,
        "margin": margin,
        "borrowed": borrowed,
        "liquidation_price": liq,
        "liq_before_stop": liq_before_stop,
        "funding_paid": 0.0,
        "funding_ts": ts,
        "fee_mode": fee_mode,
        "capped_by_leverage": capped_by_leverage,
    }
    state["positions"][pair] = pos
    state["entry_keys"].append(key)
    if len(state["entry_keys"]) > MAX_ENTRY_KEYS:
        state["entry_keys"] = state["entry_keys"][-MAX_ENTRY_KEYS:]
    word = "long" if side == "long" else "short"
    msg = f"Opened {word} {qty} {pair} at {price:.2f}"
    if lev > 1.0:
        msg += f" with {lev:g}x leverage (notional ${notional:,.2f}, margin ${margin:,.2f})"
    return pos, msg


def close_position(state, pair, price, time_iso, kind, reason, fee_rate=TAKER_FEE):
    """Close an open position at `price` (taker fee). Returns (trade_or_None, message)."""
    pos = state["positions"].get(pair)
    if not pos:
        return None, f"No open position in {pair}, nothing to close."
    if price is None or price <= 0:
        return None, "Refused: invalid exit price."

    side = pos.get("side", "long")
    qty = pos["qty"]
    margin = pos.get("margin", qty * pos["entry_price"])
    if side == "short":
        gross = qty * (pos["entry_price"] - price)
        proceeds = qty * price
    else:
        gross = qty * (price - pos["entry_price"])
        proceeds = qty * price
    exit_fee = proceeds * fee_rate
    funding = pos.get("funding_paid", 0.0)
    pnl = gross - pos["entry_fee"] - exit_fee - funding
    fees = pos["entry_fee"] + exit_fee

    state["cash"] += margin + gross - exit_fee
    state["fees_paid"] += exit_fee
    state["realized_pnl"] += pnl

    trade = {
        "id": f"{pair}|{pos['entry_candle']}|{pos['entry_time']}",
        "pair": pair,
        "side": side,
        "leverage": pos.get("leverage", 1.0),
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
        "funding": funding,
        "fee_mode": pos.get("fee_mode", "taker"),
        "fees": fees,
        "pnl": pnl,
        "pnl_pct": (pnl / margin * 100.0) if margin else 0.0,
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
