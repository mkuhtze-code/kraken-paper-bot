"""Manual paper trades on any bot. PAPER ONLY.

The owner can take one manual long or short on top of any bot's automatic
rule (including the challenge bot). A manual trade:
  * is sized by the same ledger.calc_trade calculator as the bots (the bot's
    pool slice or own wallet, free cash, Binance bracket cap, fees, slippage);
  * accepts risk percent or a notional amount, with an optional stop and an
    optional target;
  * lives in state["manual_positions"] and state["manual_trades"], separate
    from the automatic positions/trades, with entry/exit reason "manual";
  * uses the bot's wallet/slice, so the $50,000 pool allocations never change;
  * never changes the bot's automatic rule, strategy stats or scorecard.
"""

import datetime as dt
import json
import math
import os

import config
import fees as fees_module
import ledger
import pool as pool_module
import portfolio
import registry as registry_module

MANUAL_REASON = "manual"


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _paths(paths=None):
    if paths is not None:
        return paths
    import runner
    return runner.Paths()


def _load_bot(bot_id, paths):
    reg = registry_module.load_registry(paths.registry)
    bot = next((b for b in reg["bots"] if b["id"] == bot_id), None)
    if bot is None:
        raise ValueError("unknown bot id %r" % (bot_id,))
    return reg, bot


def _fee_slippage(bot, pair):
    model = fees_module.fee_model_for(bot.get("data_source"))
    taker = float(model["taker_fee"])
    raw = bot.get("slippage_mode")
    mode = str(raw).strip().lower() if raw else (
        "measured" if bot.get("market") == "crypto" and not bot.get("scorecard_exempt") else "none")
    if mode == "measured":
        bps = float(config.SLIPPAGE_BY_SYMBOL_BPS.get(pair, config.SLIPPAGE * 10000.0))
        slip = bps / 10000.0
    else:
        bps = 0.0
        slip = 0.0
    return taker, slip, bps, mode


def _capital(bot, state, paths, prices):
    """(equity, cash, slice, pool_member) available to one bot."""
    if pool_module.is_pool_member(bot):
        doc = pool_module.load_pool(getattr(paths, "pool", ""))
        if doc is not None:
            summ = pool_module.summary(doc)
            slice_amt = float(summ["allocations"].get(bot["id"], 0.0) or 0.0)
            equity, cash = pool_module.bot_capital(slice_amt, state, prices)
            return equity, cash, slice_amt, True
    return ledger.current_equity(state, prices), float(state.get("cash", 0.0) or 0.0), None, False


def _current_price(bot, state, pair, price=None, fetch=True):
    if price is not None:
        return float(price), "provided"
    if fetch:
        try:
            import data_sources
            source = data_sources.get_source(bot.get("data_source"))
            if hasattr(source, "price"):
                return float(source.price(pair)), f"{bot.get('data_source')} ticker"
            if hasattr(source, "daily"):
                bars = source.daily(bot.get("market"), pair)
                if bars:
                    return float(bars[-1]["c"]), f"{bot.get('data_source')} last close"
        except Exception:  # noqa: BLE001 - fall back to the stored paper price
            pass
    info = (state.get("market") or {}).get(pair) or {}
    if info.get("price"):
        return float(info["price"]), "market check"
    for container in ((state.get("positions") or {}), (state.get("manual_positions") or {})):
        pos = container.get(pair)
        if pos and pos.get("last_price"):
            return float(pos["last_price"]), "last mark"
    raise ValueError(f"No price for {pair}: pass a price or run a market check first.")


def _skip(pair, side, reason, **extra):
    out = {
        "ok": False, "skip": True, "pair": pair, "side": side, "reason": reason,
        "message": reason, "paper_only": True,
    }
    out.update(extra)
    return out


def calculate_manual_trade(bot, state, paths, side, pair=None, risk_pct=None, notional=None,
                           stop=None, target=None, price=None, now=None, fetch_price=True):
    """Size a manual trade with the shared calculator; no state writes."""
    now = now or utcnow()
    side = str(side or "").strip().lower()
    pair = pair or (bot.get("symbols") or [None])[0]
    if not pair or pair not in (bot.get("symbols") or []):
        return _skip(pair, side, f"{pair or 'That pair'} is not one of this bot's pairs ({(', '.join(bot.get('symbols') or []))}).")
    if side not in ("long", "short"):
        return _skip(pair, side, "Side must be Buy (long) or Sell (short).")
    if state.get("manual_positions"):
        return _skip(pair, side, "A manual trade is already open for this bot. Close it before opening another one.")
    try:
        risk_pct = float(risk_pct) if risk_pct not in (None, "") else None
        notional = float(notional) if notional not in (None, "") else None
        stop = float(stop) if stop not in (None, "") else None
        target = float(target) if target not in (None, "") else None
    except (TypeError, ValueError):
        return _skip(pair, side, "Risk, notional, stop and target must be numbers.")
    if risk_pct is not None and risk_pct <= 0:
        return _skip(pair, side, "Risk percent must be greater than zero.")
    if notional is not None and notional <= 0:
        return _skip(pair, side, "Notional amount must be greater than zero.")
    if risk_pct is None and notional is None:
        return _skip(pair, side, "Enter a risk percent or a notional amount.")
    if risk_pct is not None and notional is not None:
        return _skip(pair, side, "Choose either a risk percent or a notional amount, not both.")
    if risk_pct is not None and stop is None:
        return _skip(pair, side, "A stop price is required when you size by risk percent.")

    try:
        paper_price, price_source = _current_price(bot, state, pair, price=price, fetch=fetch_price)
    except Exception as exc:  # noqa: BLE001
        return _skip(pair, side, str(exc))
    if paper_price is None or paper_price <= 0:
        return _skip(pair, side, "Invalid price for this pair.")

    if stop is not None:
        if side == "long" and stop >= paper_price:
            return _skip(pair, side, "Stop price must be below the current price for a long (Buy).")
        if side == "short" and stop <= paper_price:
            return _skip(pair, side, "Stop price must be above the current price for a short (Sell).")
    if target is not None:
        if side == "long" and target <= paper_price:
            return _skip(pair, side, "Target price must be above the current price for a long (Buy).")
        if side == "short" and target >= paper_price:
            return _skip(pair, side, "Target price must be below the current price for a short (Sell).")

    prices = {pair: paper_price}
    equity, cash, slice_amt, pool_member = _capital(bot, state, paths, prices)
    if pool_member and (equity <= 0 or cash <= 0):
        return _skip(pair, side,
                     f"Blocked by the bot's pool slice (${slice_amt:,.2f}): slice equity ${equity:,.2f}, "
                     f"slice cash ${cash:,.2f}. Add more slice on the dashboard or free a slice first.",
                     blocked_by="slice", pool_slice=slice_amt, slice_equity=round(equity, 2),
                     slice_cash=round(cash, 2), pool_member=True)
    if cash <= 0 or equity <= 0:
        return _skip(pair, side,
                     f"Blocked by the bot's wallet: equity ${equity:,.2f}, cash ${cash:,.2f}. There is no money to trade.",
                     blocked_by="slice", wallet=float(bot.get("wallet", 0.0)), pool_member=pool_member)

    taker, slip, slip_bps, slip_mode = _fee_slippage(bot, pair)
    lev = float(bot.get("leverage", 1.0) or 1.0)
    lev_max = float(bot.get("leverage_max", lev) or lev)
    fill = paper_price * (1.0 + slip) if side == "long" else paper_price * (1.0 - slip)

    actual_stop = stop
    calc_stop = stop
    notional_mode = notional is not None
    risk_mode = "pct"
    risk_value = None
    expected_loss = None
    synthetic_stop = False
    if notional_mode:
        desired_qty = ledger._floor_qty(notional / fill)
        if desired_qty <= 0:
            return _skip(pair, side, "Notional amount is too small for one whole unit at this price.")
        if actual_stop is None:
            synthetic_stop = True
            calc_stop = fill * (1.0 - 0.10) if side == "long" else fill * (1.0 + 0.10)
        sign = 1.0 if side == "long" else -1.0
        stop_fill = calc_stop * (1.0 - slip * sign)
        loss_per_unit = abs(fill - stop_fill) + fill * taker + stop_fill * taker
        risk_value = (desired_qty * loss_per_unit / equity) if equity > 0 else 0.0
    else:
        risk_value = risk_pct / 100.0

    calc = ledger.calc_trade(equity, cash, fill, calc_stop, fee_rate=taker, side=side, leverage=lev,
                             leverage_max=lev_max, risk_mode=risk_mode, risk_value=risk_value,
                             exit_slippage=slip, exit_fee_rate=taker, pair=pair)

    common = {
        "pair": pair, "side": side, "price": paper_price, "price_source": price_source,
        "entry_fill": fill, "stop": actual_stop, "calc_stop": calc_stop, "synthetic_stop": synthetic_stop,
        "target": target, "mode": "notional" if notional_mode else "risk_pct",
        "risk_pct": risk_pct, "notional_request": notional, "fee_rate": taker,
        "slippage_bps": round(slip_bps, 3), "slippage_mode": slip_mode,
        "leverage_set": lev, "leverage_max": lev_max, "pool_member": pool_member,
        "pool_slice": slice_amt, "equity": round(equity, 2), "free_cash": round(cash, 2),
        "paper_only": True, "now": iso(now), "fetch_price": fetch_price,
    }
    if calc.get("bracket_capped"):
        return _skip(reason=f"Blocked by the Binance bracket cap: at this notional the bracket max leverage is "
                     f"{float(calc.get('bracket_max_leverage') or 1):g}x (the bot allows {lev:g}x), "
                     f"so this manual size cannot be placed.",
                     blocked_by="bracket_cap", calculator=calc,
                     bracket_max_leverage=calc.get("bracket_max_leverage"), **common)
    if calc.get("skip"):
        reason = calc.get("reason") or "The calculator skipped this trade."
        code = calc.get("skip_code") or ""
        if code == "margin_short":
            if pool_member:
                reason = (f"Blocked by the bot's pool slice (${slice_amt:,.2f}): {reason}")
            else:
                reason = f"Blocked by the bot's wallet: {reason}"
        return _skip(reason=reason, blocked_by=code, calculator=calc, **common)

    if actual_stop is not None:
        expected_loss = float(calc.get("risk_after", 0.0) or 0.0)
    out = dict(common)
    out.update({
        "ok": True, "skip": False, "message": "Ready",
        "size": calc["qty"], "qty": calc["qty"], "notional": round(calc["notional"], 2),
        "margin": round(calc["margin"], 2), "leverage_used": calc["leverage_used"],
        "entry_fee": round(calc["entry_fee"], 2), "exit_fee_est": round(calc["exit_fee_est"], 2),
        "round_trip_fee": round(calc["round_trip_fee"], 2),
        "liquidation_price": calc["liquidation_price"],
        "stop_distance": calc["stop_distance"], "stop_distance_pct": calc["stop_distance_pct"],
        "expected_loss": round(expected_loss, 2) if expected_loss is not None else None,
        "risk_amount": round(float(calc.get("risk_after", 0.0) or 0.0), 2) if actual_stop is not None else 0.0,
        "risk_planned": calc["risk_planned"],
        "risk_pct_of_equity": (expected_loss / equity * 100.0) if (expected_loss is not None and equity > 0) else 0.0,
        "bracket": calc.get("bracket"), "bracket_max_leverage": calc.get("bracket_max_leverage"),
        "bracket_capped": bool(calc.get("bracket_capped")),
        "effective_leverage_cap": calc.get("effective_leverage_cap"),
        "maintenance_margin_rate": calc.get("maintenance_margin_rate"),
        "calculator": calc,
    })
    return out


calculate = calculate_manual_trade
preview = calculate_manual_trade


def _write_json(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def _write_result(paths, bot_id, result):
    path = os.path.join(paths.bot_dir(bot_id), "manual_result.json")
    rc = result.get("calculator") if isinstance(result.get("calculator"), dict) else None
    slim = {k: v for k, v in result.items() if k not in ("calculator",)}
    if rc is not None and len(json.dumps(rc)) > 12000:
        slim["calculator"] = {k: rc.get(k) for k in (
            "skip", "skip_code", "reason", "qty", "notional", "margin", "entry_fee",
            "exit_fee_est", "risk_amount", "risk_planned", "liquidation_price",
            "leverage_used", "stop_distance", "bracket", "bracket_capped")}
    elif rc is not None:
        slim["calculator"] = rc
    slim["created_at"] = iso(utcnow())
    _write_json(path, slim)
    return slim


def _init_auto_curve(state):
    if "auto_equity_curve" not in state:
        state["auto_equity_curve"] = [dict(p) for p in (state.get("equity_curve") or [])]


def _log(paths, bot_id, pair, action, reason, now, **extra):
    import runner
    rec = runner.Recorder(bot_id, now)
    rec.add(pair, "trade", action, reason, manual=True, **extra)
    rec.append_to(paths.bot_log(bot_id))


def _log_skip(paths, bot_id, pair, action, reason, now, **extra):
    import runner
    rec = runner.Recorder(bot_id, now)
    rec.add(pair, "skip", "MANUAL_SKIP", f"Manual {action} skipped: {reason}", manual=True, **extra)
    rec.append_to(paths.bot_log(bot_id))


def open_manual_trade(bot_id, side, pair=None, risk_pct=None, notional=None, stop=None, target=None,
                      price=None, paths=None, now=None, fetch_price=True):
    """Open one manual paper trade on a bot and refresh the dashboard."""
    paths = _paths(paths)
    now = now or utcnow()
    now_iso = iso(now)
    reg, bot = _load_bot(bot_id, paths)
    import runner
    state = runner.load_state(paths.bot_state(bot_id), now_iso, bot["wallet"])
    state.setdefault("manual_positions", {})
    state.setdefault("manual_trades", [])
    pair = pair or (bot.get("symbols") or [None])[0]
    calc = calculate_manual_trade(bot, state, paths, side, pair=pair, risk_pct=risk_pct,
                                  notional=notional, stop=stop, target=target, price=price,
                                  now=now, fetch_price=fetch_price)
    if not calc.get("ok"):
        res = _write_result(paths, bot_id, dict(calc, action=str(side or "").lower(), bot_id=bot_id))
        _log_skip(paths, bot_id, pair, str(side or "").lower(), calc.get("reason", "skipped"), now,
                  reason_detail=calc.get("blocked_by") or "")
        return res

    # Pool guard: manual entries count too. Exits and stop/target closes never use this path.
    if calc.get("pool_member") and pool_module.is_pool_member(bot):
        pool_doc = pool_module.load_pool(getattr(paths, "pool", ""))
        if pool_doc is not None:
            state_doc = portfolio.load_state(getattr(paths, "portfolio", os.path.join(paths.root, "data", "portfolio.json")))
            entry_fill = float(calc.get("entry_fill") or calc.get("price") or 0.0)
            stop_risk = calc.get("calc_stop")
            merged = {pair: float(calc.get("price") or entry_fill)}
            snap = runner._portfolio_snapshot(paths, reg, now, state_doc=state_doc, current_bot_id=bot_id,
                                              current_state=state, current_prices=merged)
            result = portfolio.check_entry(snap, bot, pair, str(side or "").lower(), entry_fill, stop_risk,
                                           calc.get("qty"), calc.get("notional"), state_doc)
            if not result["ok"]:
                entry = {
                    "time": now_iso, "bot_id": bot_id, "bot_name": bot.get("name") or bot_id,
                    "pair": pair, "side": str(side or "").lower(), "manual": True,
                    "reason": result["reason"], "pool_equity": snap.get("pool_equity"),
                    "would_risk_usd": round(float(calc.get("qty") or 0.0) * abs(entry_fill - float(stop_risk or 0.0)), 2),
                    "would_notional_usd": round(float(calc.get("notional") or 0.0), 2),
                    "open_risk_usd": snap.get("open_risk_usd"),
                    "gross_notional_usd": snap.get("gross_notional_usd"),
                    "crypto_group_count": snap.get("crypto_group_count"),
                    "limits": snap.get("limits"),
                }
                portfolio.record_blocked(paths.portfolio, entry, now=now)
                rec = runner.Recorder(bot_id, now)
                rec.add(pair, "skip", "POOL_BLOCK", result["reason"], manual=True, guard="portfolio",
                        bot_id=bot_id, bot_name=bot.get("name") or bot_id, side=entry["side"],
                        pool_equity=snap.get("pool_equity"), open_risk_usd=snap.get("open_risk_usd"),
                        would_risk_usd=entry["would_risk_usd"],
                        gross_notional_usd=snap.get("gross_notional_usd"),
                        would_notional_usd=entry["would_notional_usd"],
                        crypto_group_count=snap.get("crypto_group_count"))
                rec.append_to(paths.bot_log(bot_id))
                skipped = _skip(pair, str(side or "").lower(), result["reason"], blocked_by="pool_guard")
                return _write_result(paths, bot_id, dict(skipped, action=str(side or "").lower(), bot_id=bot_id))

    success = _execute_open(bot, state, paths, calc, now)
    runner.save_state(paths.bot_state(bot_id), state)
    runner.write_dashboard(reg, paths, now)
    return _write_result(paths, bot_id, dict(success, action=str(side).lower(), bot_id=bot_id))


open_manual = open_manual_trade
buy_manual = lambda bot_id, **kw: open_manual_trade(bot_id, "long", **kw)
sell_manual = lambda bot_id, **kw: open_manual_trade(bot_id, "short", **kw)


def _execute_open(bot, state, paths, calc, now):
    now_iso = iso(now)
    ts = int(now.timestamp())
    pair = calc["pair"]
    side = calc["side"]
    taker = calc["fee_rate"]
    slip = calc["slippage_bps"] / 10000.0
    lev = calc["leverage_set"]
    lev_max = calc["leverage_max"]
    stop = calc["stop"]
    calc_stop = calc["calc_stop"]
    target = calc.get("target")
    fill = calc["entry_fill"]
    prices = {pair: calc["price"]}
    _init_auto_curve(state)
    state["manual_positions"] = state.get("manual_positions") or {}
    state["manual_trades"] = state.get("manual_trades") or []

    if calc["mode"] == "notional":
        desired_qty = ledger._floor_qty(float(calc["notional_request"]) / fill)
        sign = 1.0 if side == "long" else -1.0
        stop_fill = calc_stop * (1.0 - slip * sign)
        loss_per_unit = abs(fill - stop_fill) + fill * taker + stop_fill * taker
        planned = desired_qty * loss_per_unit
        risk_mode = "pct"
        risk_value = (planned / float(calc["equity"])) if float(calc["equity"]) > 0 else 0.0
    else:
        risk_mode, risk_value = "pct", float(calc["risk_pct"]) / 100.0

    key_ts = ts
    while f"manual|{pair}|{key_ts}" in (state.get("entry_keys") or []):
        key_ts += 1
    pos, msg = ledger.open_position(
        state, pair, fill, now_iso, key_ts, MANUAL_REASON, fee_rate=taker,
        stop=calc_stop, side=side, leverage=lev, leverage_max=lev_max,
        fee_mode="taker", ts=ts, risk_mode=risk_mode, risk_value=risk_value,
        exit_slippage=slip, exit_fee_rate=taker, short_borrow=(side == "short"),
        capital_equity=calc["equity"], capital_cash=calc["free_cash"],
        pool_slice=calc.get("pool_slice"), manual=True, take_profit=target)
    if pos is None:
        reason = msg.replace("Refused: ", "")
        return _skip(pair, side, reason)

    pos["manual"] = True
    pos["manual_has_stop"] = stop is not None
    pos["synthetic_stop"] = bool(calc.get("synthetic_stop"))
    pos["entry_reason"] = MANUAL_REASON
    pos["take_profit"] = target
    pos["target_price"] = target
    pos["last_price"] = calc["price"]
    pos["entry_slippage_usd"] = pos["qty"] * fill * slip
    pos["slippage_bps"] = calc["slippage_bps"]
    pos["manual_request"] = {
        "side": side, "pair": pair, "mode": calc["mode"], "risk_pct": calc.get("risk_pct"),
        "notional": calc.get("notional_request"), "stop": stop, "target": target,
        "price": calc["price"], "price_source": calc.get("price_source"),
    }
    audit = dict(calc.get("calculator") or {})
    audit.update({
        "manual": True, "kind": "manual_trade", "pair": pair, "side": side,
        "requested": pos["manual_request"], "price": calc["price"], "entry_fill": fill,
        "fee_rate": taker, "slippage_bps": calc["slippage_bps"],
        "expected_loss_at_stop": calc.get("expected_loss"), "target": target,
        "stop": stop, "synthetic_stop": bool(calc.get("synthetic_stop")),
        "calculated_at": iso(now),
    })
    pos["calculator"] = audit
    if stop is None:
        pos["stop_price"] = None
        pos["stop_distance"] = 0.0
        pos["stop_distance_pct"] = 0.0
        pos["risk_amount"] = 0.0
        pos["risk_planned"] = 0.0
        pos["risk_pct_of_equity"] = 0.0
        pos["risk_mode"] = "notional"
        pos["risk_setting"] = calc.get("notional_request")
        pos["liq_before_stop"] = False
    else:
        pos["risk_amount"] = calc.get("risk_amount", pos.get("risk_amount", 0.0))
        pos["risk_pct_of_equity"] = calc.get("risk_pct_of_equity", 0.0)
        pos["risk_mode"] = calc["mode"]

    equity = ledger.mark(state, now_iso, ts, prices)
    action = "BUY" if side == "long" else "SHORT"
    reason = (f"MANUAL {action} {pair}: {pos['qty']} at {fill:,.2f} "
              f"(notional ${pos['notional']:,.2f}, margin ${pos['margin']:,.2f}, "
              f"fee ${pos['entry_fee']:,.2f}). Paper only.")
    _log(paths, bot["id"], pair, action, reason, now, qty=pos["qty"],
         entry_price=fill, notional=round(pos["notional"], 2), margin=round(pos["margin"], 2),
         fee=round(pos["entry_fee"], 2), stop=stop, target=target, manual_side=side,
         entry_reason=MANUAL_REASON, leverage=pos.get("leverage"),
         slippage_bps=calc["slippage_bps"], calculator=audit)
    return {
        "ok": True, "skip": False, "bot_id": bot["id"], "pair": pair, "side": side,
        "action": action, "manual": True, "entry_reason": MANUAL_REASON,
        "position": pos, "trade": None, "size": pos["qty"], "qty": pos["qty"],
        "notional": round(pos["notional"], 2), "margin": round(pos["margin"], 2),
        "entry_price": fill, "price": calc["price"], "stop": stop, "target": target,
        "entry_fee": round(pos["entry_fee"], 2),
        "expected_loss": calc.get("expected_loss"),
        "liquidation_price": pos.get("liquidation_price"),
        "leverage_used": pos.get("leverage"),
        "equity": round(equity, 2), "calculator": audit,
        "message": (f"Manual {side} opened: {pos['qty']} {pair.split('/')[0]} "
                    f"(size ${pos['notional']:,.2f}, margin ${pos['margin']:,.2f})."),
    }


def close_manual_trade(bot_id, price=None, paths=None, now=None, trigger="close_button",
                       fetch_price=True, log=True):
    """Close the bot's open manual paper position and refresh the dashboard."""
    paths = _paths(paths)
    now = now or utcnow()
    now_iso = iso(now)
    ts = int(now.timestamp())
    reg, bot = _load_bot(bot_id, paths)
    import runner
    state = runner.load_state(paths.bot_state(bot_id), now_iso, bot["wallet"])
    positions = state.get("manual_positions") or {}
    if not positions:
        res = _skip(None, None, "No manual position is open for this bot.")
        res["action"] = "close"
        res = _write_result(paths, bot_id, dict(res, bot_id=bot_id))
        if log:
            _log_skip(paths, bot_id, "ALL", "close", res["reason"], now)
        return res
    pair, pos = next(iter(positions.items()))
    side = pos.get("side", "long")
    try:
        paper_price, price_source = _current_price(bot, state, pair, price=price, fetch=fetch_price)
    except Exception as exc:  # noqa: BLE001
        res = _skip(pair, side, str(exc), action="close")
        res = _write_result(paths, bot_id, dict(res, bot_id=bot_id))
        if log:
            _log_skip(paths, bot_id, pair, "close", res["reason"], now)
        return res

    taker, slip, slip_bps, _mode = _fee_slippage(bot, pair)
    fill = paper_price * (1.0 - slip) if side == "long" else paper_price * (1.0 + slip)
    slip_usd = float(pos.get("qty", 0.0)) * fill * slip
    _init_auto_curve(state)

    trade, msg = ledger.close_position(
        state, pair, fill, now_iso, MANUAL_REASON, MANUAL_REASON, fee_rate=taker,
        slippage_usd=slip_usd, slippage_bps=round(slip_bps, 3), manual=True,
        exit_trigger=trigger)
    if trade is None:
        res = _skip(pair, side, msg.replace("Refused: ", ""), action="close")
        res = _write_result(paths, bot_id, dict(res, bot_id=bot_id))
        return res
    trade["manual"] = True
    trade["entry_reason"] = MANUAL_REASON
    trade["exit_reason"] = MANUAL_REASON
    trade["exit_trigger"] = trigger
    trade["manual_request"] = pos.get("manual_request")
    trade["take_profit"] = pos.get("take_profit")
    trade["slippage_bps"] = round(slip_bps, 3)
    trade["calculator"] = pos.get("calculator")
    positions.pop(pair, None)
    state["manual_positions"] = positions
    equity = ledger.mark(state, now_iso, ts, {pair: paper_price})
    runner.save_state(paths.bot_state(bot_id), state)
    runner.write_dashboard(reg, paths, now)

    action = "SELL" if side == "long" else "BUY"
    reason = (f"MANUAL CLOSE {pair} by {trigger.replace('_', ' ')}: exit {fill:,.2f}, "
              f"PnL ${trade['pnl']:,.2f} (exit reason manual). Paper only.")
    if log:
        _log(paths, bot["id"], pair, action, reason, now, qty=trade.get("qty"),
             entry_price=trade.get("entry_price"), exit_price=fill,
             notional=round(trade.get("notional", 0.0), 2), margin=round(trade.get("margin", 0.0), 2),
             fee=round(trade.get("fees", 0.0), 2), pnl=round(trade["pnl"], 2),
             exit_reason=MANUAL_REASON, exit_kind=MANUAL_REASON, exit_trigger=trigger,
             manual_side=side, slippage_bps=round(slip_bps, 3), calculator=trade.get("calculator"))
    res = {
        "ok": True, "skip": False, "bot_id": bot["id"], "pair": pair, "side": side,
        "action": action, "manual": True, "entry_reason": MANUAL_REASON,
        "exit_reason": MANUAL_REASON, "exit_trigger": trigger, "trade": trade,
        "exit_price": fill, "price": paper_price, "price_source": price_source,
        "pnl": round(trade["pnl"], 2), "fees": round(trade.get("fees", 0.0), 2),
        "equity": round(equity, 2), "calculator": trade.get("calculator"),
        "message": f"Manual position closed: {pair} at {fill:,.2f}, P/L ${trade['pnl']:,.2f}.",
    }
    return _write_result(paths, bot_id, res)


close_manual = close_manual_trade


def monitor_manual_positions(bot, state, prices, now_iso, ts):
    """Close a manual position when its optional stop or target is hit.

    Returns a list of {"pair", "side", "trigger", "trade", "fill", "slippage_bps"}.
    Exit reason stays "manual"; the trigger records stop/target.
    """
    positions = state.get("manual_positions") or {}
    if not positions:
        return []
    out = []
    for pair in list(positions.keys()):
        pos = positions.get(pair)
        if not pos:
            continue
        info = (state.get("market") or {}).get(pair) or {}
        px = prices.get(pair) or info.get("price") or pos.get("last_price")
        if not px or px <= 0:
            continue
        side = pos.get("side", "long")
        stop = pos.get("stop_price") if pos.get("manual_has_stop") else None
        target = pos.get("take_profit")
        trigger = None
        if side == "long":
            if stop is not None and px <= stop:
                trigger = "stop"
            elif target is not None and px >= target:
                trigger = "target"
        else:
            if stop is not None and px >= stop:
                trigger = "stop"
            elif target is not None and px <= target:
                trigger = "target"
        if trigger is None:
            continue
        taker, slip, slip_bps, _mode = _fee_slippage(bot, pair)
        fill = px * (1.0 - slip) if side == "long" else px * (1.0 + slip)
        slip_usd = float(pos.get("qty", 0.0)) * fill * slip
        _init_auto_curve(state)
        trade, msg = ledger.close_position(
            state, pair, fill, now_iso, MANUAL_REASON, MANUAL_REASON, fee_rate=taker,
            slippage_usd=slip_usd, slippage_bps=round(slip_bps, 3), manual=True,
            exit_trigger=trigger)
        if trade is None:
            continue
        trade["manual"] = True
        trade["entry_reason"] = MANUAL_REASON
        trade["exit_reason"] = MANUAL_REASON
        trade["exit_trigger"] = trigger
        trade["manual_request"] = pos.get("manual_request")
        trade["take_profit"] = pos.get("take_profit")
        trade["slippage_bps"] = round(slip_bps, 3)
        trade["calculator"] = pos.get("calculator")
        positions.pop(pair, None)
        out.append({"pair": pair, "side": side, "trigger": trigger, "trade": trade,
                    "fill": fill, "slippage_bps": round(slip_bps, 3)})
    state["manual_positions"] = positions
    return out
