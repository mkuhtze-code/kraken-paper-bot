"""Position calculator: the same sizing maths as the paper bots.

PAPER ONLY. One trade, one stop. The size comes from the bot loss calculator
(ledger.calc_trade): the stop-out loss (after fees and slippage on both fills)
is the chosen percent of the account, then the size is cut to fit the bot
leverage ceiling, the 1.6x liquidation gap and the cash available.

Entry and exit are filled the way the live bots fill them: slippage in bps is
charged against the trade on entry and on exit, and the venue fee is charged
on both fills. The market picks the venue fee from fees.py for the same cached
series and the measured slippage in config.py for that asset.
"""

import math

import config
import fees
import ledger
import rules
from config import LEVERAGE_CAP_DEFAULT, LEVERAGE_DEFAULT, MAX_TOTAL_DRAWDOWN_PCT
from config import SLIPPAGE_BY_SYMBOL_BPS, SLIPPAGE_SOURCE

# Registry limit for risk_mode "pct" (registry.py): 10% of equity per trade.
MAX_RISK_PCT = 0.10
LEVERAGE_CAP = float(LEVERAGE_CAP_DEFAULT)
DEFAULT_LEVERAGE = float(LEVERAGE_DEFAULT)

# The four markets on the calculator. "series" is the cached series used for
# fees.fee_model_for_series: BTC/ETH/XRP are Coinbase Exchange data, SOL 15m is
# Binance Vision data. Minimum order follows the venue rules (base size and
# $5 minimum notional).
MARKETS = {
    "BTC": {"name": "BTC/USD", "series": "btc-4h", "min_qty": 0.0001, "min_notional": 5.0},
    "ETH": {"name": "ETH/USD", "series": "eth-4h", "min_qty": 0.001, "min_notional": 5.0},
    "XRP": {"name": "XRP/USD", "series": "xrp-15m", "min_qty": 1.0, "min_notional": 5.0},
    "SOL": {"name": "SOL/USD", "series": "sol-15m", "min_qty": 0.001, "min_notional": 5.0},
}
MARKET_ORDER = ("BTC", "ETH", "XRP", "SOL")


def market_key(market):
    """Normalise 'BTC', 'btc', 'BTC/USD' to BTC/ETH/XRP/SOL."""
    raw = str(market or "BTC").strip().upper()
    if "/" in raw:
        raw = raw.split("/")[0]
    if raw not in MARKETS:
        raise ValueError("market must be BTC, ETH, XRP or SOL")
    return raw


def market_details(market):
    """Fee model and measured slippage for one market (same as the bots use)."""
    key = market_key(market)
    info = MARKETS[key]
    model = fees.fee_model_for_series(info["series"])
    bps = float(SLIPPAGE_BY_SYMBOL_BPS.get(info["name"], config.SLIPPAGE * 10000.0))
    return {
        "key": key, "name": info["name"], "series": info["series"],
        "min_qty": float(info["min_qty"]), "min_notional": float(info["min_notional"]),
        "fee_model": model, "fee_model_label": model["label"], "fee_source": model["source"],
        "maker_fee": float(model["maker_fee"]), "taker_fee": float(model["taker_fee"]),
        "slippage_bps": bps, "slippage": bps / 10000.0, "slippage_source": SLIPPAGE_SOURCE,
    }


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v != v or not math.isfinite(v):
        return None
    return v


def _empty_result():
    return {
        "ok": False, "skip": True, "reason": "",
        "market": "BTC", "symbol": "BTC/USD", "series": "btc-4h",
        "fee_model": "", "fee_label": "", "fee_source": "",
        "fee_rate": 0.0, "fee_pct": 0.0, "taker_fee": 0.0, "maker_fee": 0.0,
        "slippage_bps": 0.0, "slippage": 0.0, "slippage_source": SLIPPAGE_SOURCE,
        "balance": 0.0, "risk_pct": 0.0, "risk_pct_used": 0.0,
        "risk_limit_pct": MAX_RISK_PCT * 100.0, "drawdown_limit_pct": MAX_TOTAL_DRAWDOWN_PCT,
        "risk_amount": 0.0, "risk_planned": 0.0, "risk_after": 0.0, "stop_loss_usd": 0.0,
        "entry": 0.0, "entry_fill": 0.0, "stop": None, "stop_fill": None,
        "stop_atr": None, "atr": None,
        "take_profit": None, "take_profit_fill": None,
        "take_profit_usd": 0.0, "take_profit_pct": 0.0, "take_profit_gross_usd": 0.0,
        "take_profit_move_pct": 0.0, "take_profit_net_pct_of_margin": 0.0,
        "take_profit_exit_fee": 0.0, "take_profit_cost": 0.0,
        "qty": 0.0, "notional": 0.0, "position_value": 0.0, "margin": 0.0, "borrowed": 0.0,
        "leverage_set": DEFAULT_LEVERAGE, "leverage_max": LEVERAGE_CAP,
        "leverage_used": 1.0, "leverage_capped": False, "liq_capped": False,
        "bracket_capped": False, "effective_leverage_cap": DEFAULT_LEVERAGE,
        "bracket": None, "bracket_max_leverage": None,
        "maintenance_margin_rate": 0.0, "maintenance_margin_usd": 0.0,
        "skip_code": "", "liquidation_price": None, "liq_distance": 0.0, "liq_distance_pct": 0.0, "liq_gap": None,
        "entry_fee": 0.0, "exit_fee": 0.0, "exit_fee_est": 0.0,
        "fees_total": 0.0, "entry_slippage_usd": 0.0, "exit_slippage_usd": 0.0,
        "slippage_usd": 0.0, "total_cost": 0.0,
        "stop_distance": 0.0, "stop_distance_pct": 0.0,
        "under_min_order": False, "min_qty": 0.0, "min_notional": 0.0,
        "cap_bound": "", "cap_reason": "", "caps": [],
        "warnings": [],
        "exit_plan": None, "exit_plan_text": "", "exit_plan_lines": [],
    }


def calculate(balance=None, risk_pct=None, entry=None, stop=None, stop_loss=None,
              stop_atr=None, atr=None, take_profit=None, take_profit_price=None,
              leverage=DEFAULT_LEVERAGE, market="BTC", side="long",
              loss_limit_usd=None, equity=None, risk_percent=None,
              exit_level=None, timeframe="15m", exit_ma=None,
              take_profit_r=None, break_even=False, trail_atr=None):
    """Size one long (or short) paper trade with the bot loss calculator.

    Inputs: account balance, risk percent (1 = 1% of the account), entry price,
    stop price or stop_atr x ATR, take profit price, leverage, market.
    Returns every number the calculator page shows.
    """
    if balance is None:
        balance = equity
    if risk_pct is None:
        risk_pct = risk_percent
    if stop is None:
        stop = stop_loss
    if take_profit is None:
        take_profit = take_profit_price

    out = _empty_result()
    warnings = out["warnings"]

    try:
        info = market_details(market)
    except ValueError as exc:
        warnings.append(str(exc))
        return out
    out.update({
        "market": info["key"], "symbol": info["name"], "series": info["series"],
        "fee_model": info["taker_fee"], "fee_label": info["fee_model_label"],
        "fee_source": info["fee_source"], "fee_rate": info["taker_fee"],
        "fee_pct": info["taker_fee"] * 100.0, "taker_fee": info["taker_fee"],
        "maker_fee": info["maker_fee"], "slippage_bps": info["slippage_bps"],
        "slippage": info["slippage"], "min_qty": info["min_qty"],
        "min_notional": info["min_notional"],
    })

    bal = _number(balance)
    rp = _number(risk_pct)
    px = _number(entry)
    lev_in = _number(leverage)
    if lev_in is None:
        lev_in = DEFAULT_LEVERAGE
    if lev_in < 1.0:
        warnings.append("Leverage must be at least 1x. Size uses 1x.")
        lev_in = 1.0
    if side not in ("long", "short"):
        warnings.append("Side must be long or short.")
        return out
    out.update({"side": side, "leverage_set": lev_in, "leverage_max": LEVERAGE_CAP})

    if lev_in > LEVERAGE_CAP + 1e-9:
        warnings.append(f"Leverage is above the {LEVERAGE_CAP:g}x cap. Size uses {LEVERAGE_CAP:g}x.")

    if bal is None or bal <= 0:
        warnings.append("Enter an account balance greater than zero.")
        return out
    if px is None or px <= 0:
        warnings.append("Enter an entry price greater than zero.")
        return out
    if rp is None or rp < 0:
        warnings.append("Enter a risk percent of zero or more.")
        return out
    out.update({"balance": bal, "risk_pct": rp, "entry": px})

    risk_limit_capped = False
    loss_limit_capped = False
    eff_rp = rp
    if rp > MAX_RISK_PCT * 100.0 + 1e-12:
        risk_limit_capped = True
        eff_rp = MAX_RISK_PCT * 100.0
        warnings.append(f"Risk is above the {MAX_RISK_PCT * 100:g}% account loss limit. Size uses {MAX_RISK_PCT * 100:g}%.")
    out["risk_pct_used"] = eff_rp

    slip = info["slippage"]
    entry_fill = px * (1.0 + slip) if side == "long" else px * (1.0 - slip)
    out["entry_fill"] = entry_fill

    # Stop price: explicit price, or stop_atr x ATR off the entry fill (same as
    # rules.stop_for on a live bot entry fill).
    stop_value = _number(stop)
    satr = _number(stop_atr)
    atr_value = _number(atr)
    out["stop_atr"] = satr
    out["atr"] = atr_value
    if stop_value is None and satr is not None and atr_value is not None and satr > 0 and atr_value > 0:
        if side == "long":
            stop_value = entry_fill - satr * atr_value
        else:
            stop_value = entry_fill + satr * atr_value
    if stop_value is None or stop_value <= 0:
        warnings.append("Enter a stop loss price or an ATR stop.")
        return out

    wrong_side = (side == "long" and stop_value >= px) or (side == "short" and stop_value <= px)
    if wrong_side:
        warnings.append("Stop loss is on the wrong side of entry.")
        out["stop"] = stop_value
        out["reason"] = ("Stop price is above the entry of a long." if side == "long"
                         else "Stop price is below the entry of a short.")
        return out

    out["stop"] = stop_value
    stop_fill = stop_value * (1.0 - slip) if side == "long" else stop_value * (1.0 + slip)
    out["stop_fill"] = stop_fill
    stop_dist = abs(px - stop_value)
    out["stop_distance"] = stop_dist
    out["stop_distance_pct"] = stop_dist / px * 100.0

    planned = bal * (eff_rp / 100.0)
    if loss_limit_usd is not None:
        limit = _number(loss_limit_usd)
        if limit is not None and limit >= 0 and limit < planned - 1e-12:
            planned = limit
            loss_limit_capped = True
    out["risk_amount"] = planned
    out["risk_planned"] = planned

    # Call the exact bot calculator. Entry is the slipped fill; exit slippage
    # is charged on the stop fill by ledger.calc_trade.
    if loss_limit_capped:
        calc = ledger.calc_trade(
            bal, bal, entry_fill, stop_value, fee_rate=info["taker_fee"], side=side,
            leverage=lev_in, leverage_max=LEVERAGE_CAP, risk_mode="usd", risk_value=planned,
            exit_slippage=slip, exit_fee_rate=info["taker_fee"], pair=info["name"])
    else:
        calc = ledger.calc_trade(
            bal, bal, entry_fill, stop_value, fee_rate=info["taker_fee"], side=side,
            leverage=lev_in, leverage_max=LEVERAGE_CAP, risk_mode="pct",
            risk_value=eff_rp / 100.0, exit_slippage=slip,
            exit_fee_rate=info["taker_fee"], pair=info["name"])
    out["reason"] = calc.get("reason") or ""
    out.update({
        "qty": calc["qty"], "notional": calc["notional"], "position_value": calc["notional"],
        "margin": calc["margin"], "borrowed": calc["borrowed"],
        "leverage_used": calc["leverage_used"], "leverage_capped": bool(calc["leverage_capped"]),
        "liq_capped": bool(calc["liq_capped"]),
        "bracket_capped": bool(calc.get("bracket_capped")),
        "effective_leverage_cap": calc.get("effective_leverage_cap"),
        "bracket": calc.get("bracket"), "bracket_max_leverage": calc.get("bracket_max_leverage"),
        "maintenance_margin_rate": calc.get("maintenance_margin_rate"),
        "maintenance_margin_usd": calc.get("maintenance_margin_usd"),
        "skip_code": calc.get("skip_code") or "",
        "liquidation_price": calc["liquidation_price"],
        "liq_distance": calc["liq_distance"], "liq_distance_pct": calc["liq_distance_pct"],
        "liq_gap": calc["liq_gap"], "risk_amount": calc["risk_amount"],
        "risk_planned": calc["risk_planned"], "risk_after": calc["risk_after"],
        "entry_fee": calc["entry_fee"], "exit_fee_est": calc["exit_fee_est"],
    })

    qty = calc["qty"]
    notional = calc["notional"]
    if not calc["skip"] and qty > 0:
        out["ok"] = True
        out["skip"] = False
        out["exit_fee"] = qty * stop_fill * info["taker_fee"]
        out["fees_total"] = out["entry_fee"] + out["exit_fee"]
        out["entry_slippage_usd"] = qty * abs(entry_fill - px)
        out["exit_slippage_usd"] = qty * abs(stop_value - stop_fill)
        out["slippage_usd"] = out["entry_slippage_usd"] + out["exit_slippage_usd"]
        out["total_cost"] = out["fees_total"] + out["slippage_usd"]
        out["stop_loss_usd"] = (qty * abs(entry_fill - stop_fill)
                                + out["entry_fee"] + out["exit_fee"])

    under_min = False
    if planned > 0 and bal > 0:
        if qty <= 0 or qty < info["min_qty"] - 1e-12 or qty * entry_fill < info["min_notional"] - 1e-12:
            under_min = True
            warnings.append(
                f"Position is under the venue minimum order size ({info['min_qty']:g} "
                f"{info['key']} and ${info['min_notional']:,.2f}).")
    out["under_min_order"] = under_min

    # Take profit: both fills include slippage, both fees are charged.
    tp_raw = _number(take_profit)
    if tp_raw is not None and tp_raw > 0:
        tp_wrong = (side == "long" and tp_raw <= px) or (side == "short" and tp_raw >= px)
        if tp_wrong:
            warnings.append("Take profit is on the wrong side of entry.")
        else:
            tp_fill = tp_raw * (1.0 - slip) if side == "long" else tp_raw * (1.0 + slip)
            out["take_profit"] = tp_raw
            out["take_profit_fill"] = tp_fill
            out["take_profit_move_pct"] = ((tp_raw - px) / px * 100.0 if side == "long"
                                           else (px - tp_raw) / px * 100.0)
            if qty > 0 and not calc["skip"]:
                tp_gross = qty * ((tp_fill - entry_fill) if side == "long" else (entry_fill - tp_fill))
                tp_exit_fee = qty * tp_fill * info["taker_fee"]
                tp_net = tp_gross - out["entry_fee"] - tp_exit_fee
                tp_exit_slip = qty * abs(tp_raw - tp_fill)
                out["take_profit_gross_usd"] = tp_gross
                out["take_profit_exit_fee"] = tp_exit_fee
                out["take_profit_usd"] = tp_net
                out["take_profit_pct"] = tp_net / bal * 100.0
                out["take_profit_cost"] = out["fees_total"] - out["exit_fee"] + tp_exit_fee + out["entry_slippage_usd"] + tp_exit_slip
                out["take_profit_net_pct_of_margin"] = (tp_net / out["margin"] * 100.0) if out["margin"] else 0.0

    # Which caps actually bound the size (and which caps applied to leverage).
    caps = []
    if risk_limit_capped or loss_limit_capped:
        caps.append("risk limit")
    if not calc["skip"] and qty > 0:
        loss_per_unit = calc["risk_after"] / qty if qty else 0.0
        qty_risk = ledger._floor_qty(calc["risk_planned"] / loss_per_unit) if loss_per_unit > 0 else 0.0
        max_notional = min(bal / (1.0 / calc["leverage_used"] + info["taker_fee"]),
                           bal * LEVERAGE_CAP)
        if calc["liq_capped"]:
            caps.append("liquidation gap")
        if calc.get("bracket_capped"):
            caps.append("Binance bracket cap")
        if qty < qty_risk - 1e-12 and qty_risk * entry_fill > max_notional + 1e-9:
            if lev_in > LEVERAGE_CAP + 1e-9:
                caps.append(f"{LEVERAGE_CAP:g}x leverage cap")
            caps.append("available margin")
        if (qty < qty_risk - 1e-12 and not calc["liq_capped"]
                and qty_risk * entry_fill <= max_notional + 1e-9):
            caps.append("leverage cap")
    # Keep order and remove duplicates.
    seen = set()
    out["caps"] = [c for c in caps if not (c in seen or seen.add(c))]
    out["cap_bound"] = ", ".join(out["caps"])
    out["cap_reason"] = ("Size limited by " + out["cap_bound"] + ".") if out["cap_bound"] else ""

    out["warnings"] = warnings
    if out["stop"] is not None or exit_level is not None:
        plan_profile = {"exit_ma": exit_ma or 10, "take_profit_r": take_profit_r,
                        "break_even": break_even, "trail_atr": trail_atr}
        plan = rules.exit_plan(plan_profile, side, timeframe, level=exit_level,
                               stop=out["stop"], entry=out["entry"], fee_rate=info["taker_fee"],
                               take_profit_r=take_profit_r, break_even=break_even, trail_atr=trail_atr)
        out["exit_plan"] = plan
        out["exit_plan_text"] = plan["text"]
        out["exit_plan_lines"] = plan["lines"]
    return out


# Short alias for callers that prefer the page name.
calculate_position = calculate
