"""One backtest engine for the dashboard page, the backtest tool and tests.

PAPER / RESEARCH ONLY. Nothing here places an order, reads a bot's wallet or
changes a bot's state. It tests the SAME rules the live bots run, on past
candles, with fees and slippage.

How it is tied to the live rules
--------------------------------
  * Entry test and trend-break exit are the functions in rules.py
    (rules.evaluate_entry, rules.evaluate_exit), the same ones the live
    runner calls for every bot.
  * The hard stop price is rules.stop_for (percent or ATR multiple), always
    set at entry and never moved.
  * Risk per trade is capped at 1% of the bot's equity (MAX_RISK_PCT), which
    is the same cap as profiles.py.

How it fills (same as the backtest tool, tools/research.py)
-----------------------------------------------------------
  * signal at a closed candle -> buy at that close plus slippage, pay fee
  * a candle that opens below the stop fills at the open (stop gap)
  * a candle whose low reaches the stop fills at the stop
  * a candle that closes below the exit average sells at the close, minus slippage
  * the stop is checked before the trend-break exit inside a candle
  * open positions at the end close at the last close
  * the 25% drawdown kill switch is NOT simulated (it needs an owner reset)

A fixed test (tests/test_backtest_page.py) checks that this engine and
tools/research.Portfolio give identical trades and the same final numbers on
the same candles and settings, and that the browser copy (docs/backtest-engine.js)
gives the same numbers again.
"""

import math

import rules

ENGINE_VERSION = 1
MAX_RISK_PCT = 0.01  # never risk more than 1% of equity per trade

DEFAULT_PARAMS = {
    "entry_ma": 100, "breakout": 55, "slope_lb": 5, "exit_ma": 100,
    "stop_mode": "pct", "stop_value": 0.05, "atr_period": 14,
    "risk_pct": 0.01, "fee": 0.0040, "slippage": 0.0005, "starting_balance": 10000.0,
}

PARAM_LIMITS = {
    # name: (min, max)
    "entry_ma": (2, 400), "exit_ma": (2, 400), "breakout": (2, 400), "slope_lb": (1, 60),
    "stop_value": (0.0001, 50.0), "atr_period": (2, 100), "risk_pct": (0.0001, MAX_RISK_PCT),
    "fee": (0.0, 0.05), "slippage": (0.0, 0.05), "starting_balance": (10.0, 10_000_000.0),
}


class ParamError(ValueError):
    """A backtest setting is outside what the page allows."""


def normalise_params(params=None):
    """Return a clean parameter dict. Risk is capped at 1% (same as live)."""
    p = dict(DEFAULT_PARAMS)
    p.update({k: v for k, v in (params or {}).items() if v is not None})
    out = {}
    for name, (lo, hi) in PARAM_LIMITS.items():
        try:
            v = float(p[name])
        except (TypeError, ValueError) as exc:
            raise ParamError(f"{name} must be a number") from exc
        if not math.isfinite(v):
            raise ParamError(f"{name} must be a finite number")
        if name in ("entry_ma", "exit_ma", "breakout", "slope_lb", "atr_period"):
            v = int(round(v))
        v = min(max(v, lo), hi)
        out[name] = v
    out["slope_lb"] = int(out["slope_lb"])
    out["atr_period"] = int(out["atr_period"])
    out["stop_mode"] = str(p.get("stop_mode") or "pct")
    if out["stop_mode"] not in ("pct", "atr"):
        raise ParamError("stop_mode must be 'pct' or 'atr'")
    if out["stop_mode"] == "pct" and out["stop_value"] >= 1.0:
        out["stop_value"] = 0.5  # a percent stop of 100% or more is not a stop
    out["risk_pct"] = min(out["risk_pct"], MAX_RISK_PCT)
    return out


def rule_profile(params):
    """Map backtest parameters onto the dict rules.py expects."""
    p = normalise_params(params)
    return {
        "ma_period": p["entry_ma"], "breakout": p["breakout"], "slope_lb": p["slope_lb"],
        "exit_ma": p["exit_ma"], "stop_mode": p["stop_mode"], "stop_value": p["stop_value"],
        "atr_period": p["atr_period"], "risk_pct": p["risk_pct"],
    }


def stop_text(params, stop, entry, atr_value):
    """Plain words for the hard stop of one trade."""
    p = normalise_params(params)
    if p["stop_mode"] == "atr":
        return (f"Hard stop at {rules.fmt_price(stop)} = {p['stop_value']:g} x ATR({p['atr_period']}) "
                f"({rules.fmt_price(atr_value)} below the {rules.fmt_price(entry)} entry); never moved")
    return f"Hard stop at {rules.fmt_price(stop)} = {p['stop_value'] * 100:g}% below the {rules.fmt_price(entry)} entry; never moved"


def _window_size(rp, exit_ma):
    need = rules.min_candles(rp)
    return max(need, int(exit_ma) + 1, rp.get("atr_period", 14) + 2)


def _sma_list(closes, period):
    out = [None] * len(closes)
    for i in range(period - 1, len(closes)):
        out[i] = sum(closes[i - period + 1:i + 1]) / period
    return out


def simulate(series, params=None, start_ts=0, end_ts=10 ** 12):
    """Run the rules over past candles.

    series: list of {"key": "BTCUSD", "label": "BTC/USD", "bars": [{t,o,h,l,c}]}
            Bars are oldest first and cover the full history (bars before
            start_ts are used only for indicator warm-up).
    returns: {"params", "engine_version", "trades", "stats", "curve", "ma"}
    """
    p = normalise_params(params)
    rp = rule_profile(p)
    exit_ma = p["exit_ma"]
    W = _window_size(rp, exit_ma)
    fee, slip, risk = p["fee"], p["slippage"], p["risk_pct"]
    start_balance = p["starting_balance"]

    prep = {}
    for s in series:
        bars = sorted(s["bars"], key=lambda b: b["t"])
        prep[s["key"]] = {"label": s.get("label", s["key"]), "bars": bars,
                          "closes": [b["c"] for b in bars],
                          "index": {b["t"]: i for i, b in enumerate(bars)}}
    keys = [s["key"] for s in series]

    timestamps = sorted({b["t"] for k in keys for b in prep[k]["bars"] if start_ts <= b["t"] <= end_ts})

    cash = start_balance
    positions = {}
    trades = []
    last_close = {}
    curve = []
    peak = start_balance
    max_dd = 0.0
    held_slots = 0
    total_slots = 0

    def equity():
        return cash + sum(pos["qty"] * last_close[k] for k, pos in positions.items())

    for t in timestamps:
        for key in keys:
            pr = prep[key]
            i = pr["index"].get(t)
            if i is None:
                continue
            bars = pr["bars"]
            bar = bars[i]
            last_close[key] = bar["c"]
            total_slots += 1
            win = bars[max(0, i - W + 1):i + 1]

            pos = positions.get(key)
            if pos is not None:
                held_slots += 1
                stop = pos["stop"]
                exit_price = None
                kind = None
                reason = None
                if bar["o"] <= stop:
                    exit_price, kind = bar["o"] * (1.0 - slip), "stop_gap"
                    reason = (f"Hard stop hit at the open: the candle opened at {rules.fmt_price(bar['o'])}, "
                              f"below the stop {rules.fmt_price(stop)}. Sold at {rules.fmt_price(exit_price)} "
                              f"({slip * 100:g}% slippage).")
                elif bar["l"] <= stop:
                    exit_price, kind = stop * (1.0 - slip), "stop"
                    reason = (f"Hard stop hit: the price fell to the stop {rules.fmt_price(stop)}. "
                              f"Sold at {rules.fmt_price(exit_price)} ({slip * 100:g}% slippage).")
                else:
                    ex = rules.evaluate_exit(win, rp)
                    if ex["broken"]:
                        exit_price, kind = bar["c"] * (1.0 - slip), "trend_break"
                        reason = (f"Trend broken: the candle closed at {rules.fmt_price(bar['c'])}, below the "
                                  f"{exit_ma}-bar average {rules.fmt_price(ex['ma'])}. Sold at "
                                  f"{rules.fmt_price(exit_price)} (close minus {slip * 100:g}% slippage).")
                if exit_price is not None:
                    proceeds = pos["qty"] * exit_price
                    fee_out = proceeds * fee
                    cash += proceeds - fee_out
                    cost = pos["qty"] * pos["entry_price"]
                    pnl = proceeds - cost - pos["entry_fee"] - fee_out
                    trades.append({
                        "symbol": key, "label": pr["label"],
                        "entry_t": pos["entry_time"], "exit_t": t,
                        "entry_i": pos["entry_i"], "exit_i": i,
                        "entry_price": pos["entry_price"], "exit_price": exit_price, "qty": pos["qty"],
                        "pnl": pnl, "pnl_pct": pnl / cost * 100.0, "fees": pos["entry_fee"] + fee_out,
                        "exit_kind": kind, "bars": pos["bars"], "stop": stop,
                        "entry_reason": pos["entry_reason"], "exit_reason": reason,
                    })
                    del positions[key]
                    pos = None
                else:
                    pos["bars"] += 1

            if pos is None and i >= max(p["entry_ma"] + p["slope_lb"], p["breakout"] + 1):
                ev = rules.evaluate_entry(win, rp)
                if ev["ok"]:
                    price = bar["c"] * (1.0 + slip)
                    stop = rules.stop_for(rp, price, ev["atr"])
                    if stop is not None:
                        stop_fill = stop * (1.0 - slip)
                        loss_per_coin = (price - stop_fill) + price * fee + stop_fill * fee
                        eq = equity()
                        qty = math.floor((eq * risk / loss_per_coin) * 1e8) / 1e8
                        max_qty = math.floor((cash / (price * (1.0 + fee))) * 1e8) / 1e8
                        qty = min(qty, max_qty)
                        if qty > 0:
                            cost = qty * price
                            entry_fee = cost * fee
                            cash -= cost + entry_fee
                            positions[key] = {
                                "qty": qty, "entry_price": price, "entry_fee": entry_fee, "stop": stop,
                                "entry_time": t, "entry_i": i, "bars": 0, "entry_reason": ev["reason"],
                            }
        eq = equity()
        peak = max(peak, eq)
        max_dd = max(max_dd, (peak - eq) / peak * 100.0)
        curve.append((t, eq))

    for key in list(positions):
        pos = positions.pop(key)
        exit_price = last_close[key] * (1.0 - slip)
        proceeds = pos["qty"] * exit_price
        fee_out = proceeds * fee
        cash += proceeds - fee_out
        cost = pos["qty"] * pos["entry_price"]
        pnl = proceeds - cost - pos["entry_fee"] - fee_out
        trades.append({
            "symbol": key, "label": prep[key]["label"],
            "entry_t": pos["entry_time"], "exit_t": curve[-1][0] if curve else pos["entry_time"],
            "entry_i": pos["entry_i"], "exit_i": len(prep[key]["bars"]) - 1,
            "entry_price": pos["entry_price"], "exit_price": exit_price, "qty": pos["qty"],
            "pnl": pnl, "pnl_pct": pnl / cost * 100.0, "fees": pos["entry_fee"] + fee_out,
            "exit_kind": "end_of_data", "bars": pos["bars"], "stop": pos["stop"],
            "entry_reason": pos["entry_reason"],
            "exit_reason": (f"Still open at the end of the test: closed at the last price "
                            f"{rules.fmt_price(exit_price)} (minus {slip * 100:g}% slippage)."),
        })
    if curve:
        curve[-1] = (curve[-1][0], cash)

    wins = [x for x in trades if x["pnl"] > 0]
    gross_profit = sum(x["pnl"] for x in wins)
    gross_loss = -sum(x["pnl"] for x in trades if x["pnl"] <= 0)
    years = max((end_ts - start_ts) / (365.25 * 86400), 1e-9)
    equity_end = cash
    ranked = sorted(trades, key=lambda x: x["pnl"])

    def brief(x):
        return {"symbol": x["symbol"], "label": x["label"], "entry_t": x["entry_t"], "exit_t": x["exit_t"],
                "entry_price": x["entry_price"], "exit_price": x["exit_price"], "pnl": x["pnl"],
                "pnl_pct": x["pnl_pct"], "exit_kind": x["exit_kind"]}

    # Buy and hold, same dates, fees and slippage once per symbol (same as research.buy_and_hold).
    bh = {}
    for key in keys:
        bars = [b for b in prep[key]["bars"] if start_ts <= b["t"] <= end_ts]
        if bars:
            buy = bars[0]["o"] * (1.0 + slip) * (1.0 + fee)
            sell = bars[-1]["c"] * (1.0 - slip) * (1.0 - fee)
            bh[key] = (sell / buy - 1.0) * 100.0
    bh["avg"] = (sum(bh[k] for k in keys if k in bh) / len(bh)) if bh else None

    stats = {
        "trades": len(trades), "wins": len(wins), "losses": len(trades) - len(wins),
        "win_rate_pct": (len(wins) / len(trades) * 100.0) if trades else None,
        "total_return_pct": (equity_end / start_balance - 1.0) * 100.0,
        "final_equity": equity_end,
        "cagr_pct": ((equity_end / start_balance) ** (1.0 / years) - 1.0) * 100.0,
        "max_drawdown_pct": max_dd,
        "fees_paid": sum(x["fees"] for x in trades),
        "profit_factor": (gross_profit / gross_loss) if gross_loss > 0 else None,
        "exposure_pct": (held_slots / total_slots * 100.0) if total_slots else 0.0,
        "exit_kinds": {k: sum(1 for x in trades if x["exit_kind"] == k)
                       for k in sorted({x["exit_kind"] for x in trades})},
        "biggest_wins": [brief(x) for x in ranked[::-1][:3] if x["pnl"] > 0],
        "biggest_losses": [brief(x) for x in ranked[:3] if x["pnl"] <= 0],
        "start_ts": start_ts, "end_ts": end_ts,
        "bars_in_range": len(timestamps),
        "first_bar_t": timestamps[0] if timestamps else None,
        "last_bar_t": timestamps[-1] if timestamps else None,
        "buy_hold_pct": bh["avg"], "buy_hold_by_symbol": {k: bh[k] for k in keys if k in bh},
    }

    ma = {}
    for key in keys:
        closes = prep[key]["closes"]
        ma[key] = {"fast": _sma_list(closes, p["entry_ma"]), "slow": _sma_list(closes, exit_ma)}

    return {"engine_version": ENGINE_VERSION, "params": p, "trades": trades, "stats": stats,
            "curve": curve, "ma": ma}


def decode_series(doc):
    """Turn one page candle file (docs/data/backtest/<id>.json) into engine series.

    The same format docs/backtest-engine.js reads, so Python and the browser see
    the same rounded prices.
    """
    import base64
    import struct

    def unpack(text, count):
        raw = base64.b64decode(text)
        return list(struct.unpack("<" + "I" * count, raw))

    n = int(doc["n"])
    scale = 10 ** int(doc["dec"])
    t0, step = int(doc["t0"]), int(doc["step"])
    if doc.get("t_mode") == "array":
        ts = unpack(doc["t"], n)
    else:
        ts = [t0 + i * step for i in range(n)]
        over = doc.get("overrides") or []
        for k in range(0, len(over), 2):
            ts[int(over[k])] = int(over[k + 1])
    cols = {name: unpack(doc[name], n) for name in ("o", "h", "l", "c")}
    bars = [{"t": ts[i], "o": cols["o"][i] / scale, "h": cols["h"][i] / scale,
             "l": cols["l"][i] / scale, "c": cols["c"][i] / scale} for i in range(n)]
    return {"key": doc["key"], "label": doc["label"], "bars": bars}


def decode_file(path):
    """Read one page candle file from disk (test / build helper)."""
    import json
    with open(path, "r", encoding="utf-8") as fh:
        return decode_series(json.load(fh))
