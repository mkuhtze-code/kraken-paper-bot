"""EDGE HUNT runner (READ ONLY, PAPER RESEARCH ONLY).

The hunt loop tests bounded candidate rule families on the sealed unseen block
with Gate V2 exactly as defined in gate_v2.py. Fees and slippage are always
included. Every tried family/setting is written to data/edge_hunt/ledger.json;
the runner checks the ledger first and skips every setting already tested.

Run:
  python3 tools/edge_hunt.py --limit 34
  python3 tools/edge_hunt.py --limit 34 --date 2027-01-02

Outputs:
  data/edge_hunt/ledger.json             (memory of every setting tried)
  data/edge_hunt/latest.json             (dashboard card data)
  docs/data/edge_hunt/latest.json        (copy served by the static page)
  docs/EDGE_HUNT/<date>.md               (run report)

No live bot, config, profile, state or open position is changed. A pass is a
research result only. It never goes live without the owner's explicit say.
"""
import argparse
import bisect
import datetime as dt
import itertools
import json
import math
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bt_engine  # noqa: E402
import gate_v2  # noqa: E402
import price_action_research as par  # noqa: E402
import rules  # noqa: E402
import time_series_momentum_study as tsm  # noqa: E402

REGISTRY_PATH = os.path.join(ROOT, "data", "edge_hunt", "registry.json")
LEDGER_PATH = os.path.join(ROOT, "data", "edge_hunt", "ledger.json")
LATEST_PATH = os.path.join(ROOT, "data", "edge_hunt", "latest.json")
PAGE_LATEST_PATH = os.path.join(ROOT, "docs", "data", "edge_hunt", "latest.json")
REPORT_DIR = os.path.join(ROOT, "docs", "EDGE_HUNT")
GATE_SOURCE = "gate_v2.py (unchanged)"
FEE = 0.0010
START = 10000.0
DAY = 86400
MAX_EXPOSURE = 3.0
SEALED = par.SPLITS["sealed"]
FORWARD_START = gate_v2.FORWARD_START_TS
FORWARD_START_ISO = gate_v2.FORWARD_START_ISO
FORWARD_MIN_TRADES = gate_v2.FORWARD_MIN_TRADES
BOTS_DIR = os.path.join(ROOT, "data", "bots")

# Exact live paper bots whose trades count toward a matching pass.
PAPER_BOT_BINDINGS = {
    ("session_filtered_1h_entry", "europe_08_16"): "challenge-50-to-1000",
    ("pinbar_level_daily", "crypto-pinbar"): "pinbar-level-1d",
}

# UTC sessions: start hour inclusive, end hour exclusive, applied to the
# closed 1h signal bar's close time (bar start + 3600 seconds).
SESSIONS = {
    "all_day": None,
    "asia_00_08": (0, 8),
    "europe_08_16": (8, 16),
    "us_16_24": (16, 24),
    "us_open_13_21": (13, 21),
}



# ---------------------------------------------------------------------------
# Forward-only promotion check (2026-12-01 onward; paper live trades count)
# ---------------------------------------------------------------------------
def _parse_ts(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        x = float(value)
        return x / 1000.0 if x > 1e11 else x
    try:
        txt = str(value).strip()
        if txt.endswith("Z"):
            txt = txt[:-1] + "+00:00"
        return dt.datetime.fromisoformat(txt).timestamp()
    except (TypeError, ValueError):
        return None


def _false_start_metrics(sources=None):
    return {
        "trades": 0, "symbols_with_trades": 0, "profit_factor": 0.0,
        "net_return_pct": 0.0, "avg_trade_usd": 0.0, "worst_drawdown_pct": 0.0,
        "sources": sources or {"research_trades": 0, "paper_trades": 0},
        "forward_start": FORWARD_START_ISO,
    }


def paper_forward_trades(family_id, settings, bots_dir=None):
    """Closed trades from the matching live paper bot on the forward block."""
    settings = settings or {}
    bot_id = None
    if family_id == "session_filtered_1h_entry":
        bot_id = PAPER_BOT_BINDINGS.get((family_id, settings.get("session")))
    elif family_id == "pinbar_level_daily":
        bot_id = PAPER_BOT_BINDINGS.get((family_id, "crypto-pinbar"))
    if not bot_id:
        return [], None
    path = os.path.join(bots_dir or BOTS_DIR, bot_id, "state.json")
    if not os.path.exists(path):
        return [], None
    try:
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        return [], None
    out = []
    for tr in state.get("trades") or []:
        entry_ts = _parse_ts(tr.get("entry_time") or tr.get("entry_t"))
        exit_ts = _parse_ts(tr.get("exit_time") or tr.get("exit_t"))
        ts = entry_ts if entry_ts is not None else exit_ts
        if ts is None or ts < FORWARD_START:
            continue
        x = dict(tr)
        x["_ts"] = ts
        out.append(x)
    return out, state


def _forward_summary(trade_rows, n_wallets=1, worst_dd=0.0, sources=None):
    """Pool forward research and paper trades into Gate V2 metrics."""
    if not trade_rows:
        return _false_start_metrics(sources)
    pnls = [float(t.get("pnl") or 0.0) for t in trade_rows]
    wins = sum(p for p in pnls if p > 0)
    losses = abs(sum(p for p in pnls if p <= 0))
    pf = wins / losses if losses > 0 else (float("inf") if wins > 0 else 0.0)
    symbols = set()
    for t in trade_rows:
        sym = t.get("symbol") or t.get("pair") or t.get("key") or ""
        if "/" in str(sym):
            sym = str(sym).split("/")[0]
        if sym:
            symbols.add(str(sym))
    total = sum(pnls)
    net = total / (START * max(1, n_wallets)) * 100.0
    return {
        "trades": len(trade_rows), "symbols_with_trades": len(symbols),
        "profit_factor": round(pf, 4) if math.isfinite(pf) else pf,
        "net_return_pct": round(net, 4), "avg_trade_usd": round(total / len(trade_rows), 4),
        "worst_drawdown_pct": worst_dd,
        "symbols": sorted(symbols),
        "sources": sources or {"research_trades": len(trade_rows), "paper_trades": 0},
        "forward_start": FORWARD_START_ISO,
    }


def research_forward_trades(family_id, settings, cache):
    """Forward-block research trades for families with an evaluator.

    The cached research intraday data ends 2026-11-30, so this returns no
    trades today. When data grows past 2026-12-01 it runs the same family rule
    only on the forward block and never tunes on it.
    """
    if cache is None:
        return [], 0, 0.0
    try:
        if family_id == "session_filtered_1h_entry":
            import multi_timeframe_study as mt
            data = cache.hourly()
            if not data:
                return [], 0, 0.0
            last_t = max(b[-1]["t"] for b in data.values() if b)
            if last_t < FORWARD_START:
                return [], 0, 0.0
            params = mt.trend_params("slow_4h_style", "1h", [], "break_even_1r")
            trades = []
            with _SessionFilter(settings.get("session", "all_day")):
                for coin in mt.SYMBOLS:
                    series = [{"key": coin, "label": "%s/USDT" % coin,
                               "pair": "%s/USDT" % coin, "bars": data[coin]}]
                    res = bt_engine.simulate(series, params, FORWARD_START, last_t)
                    for tr in res.get("trades") or []:
                        x = dict(tr)
                        x["symbol"] = coin
                        trades.append(x)
            return trades, len(mt.SYMBOLS), 0.0
        if family_id == "volatility_scaled_breakout":
            data = cache.daily()
            if not data:
                return [], 0, 0.0
            last_t = max(b[-1]["t"] for b in data.values() if b)
            if last_t < FORWARD_START:
                return [], 0, 0.0
            trades = []
            for coin in tsm.COINS:
                res = simulate_vol_breakout(
                    data[coin], coin, FORWARD_START, last_t,
                    breakout=settings["breakout"], exit_ma=settings["exit_ma"],
                    sizing=settings["sizing"], entry_ma=50, stop_atr=2.0,
                    atr_period=14, slip=par.SLIP[coin] / 10000.0)
                for tr in res.get("trades") or []:
                    x = dict(tr)
                    x["symbol"] = coin
                    trades.append(x)
            return trades, len(tsm.COINS), 0.0
    except Exception:
        return [], 0, 0.0
    return [], 0, 0.0


def forward_metrics_for_setting(family_id, settings, cache=None, bots_dir=None):
    """Gate V2 forward metrics: forward research trades + paper live trades."""
    paper, state = paper_forward_trades(family_id, settings, bots_dir=bots_dir)
    research, n_sym, dd = research_forward_trades(family_id, settings, cache)
    if not research and not paper:
        return _false_start_metrics()
    rows = list(research) + list(paper)
    paper_balance = 0.0
    if paper and state:
        paper_balance = float(state.get("starting_balance") or START)
        dd = max(dd, float(state.get("max_drawdown_pct") or 0.0))
    denom_wallets = max(1, (n_sym if research else 0) + (1 if paper else 0))
    metrics = _forward_summary(
        rows, n_wallets=denom_wallets, worst_dd=dd,
        sources={"research_trades": len(research), "paper_trades": len(paper),
                 "paper_bots": ([PAPER_BOT_BINDINGS.get((family_id, (settings or {}).get("session")))]
                                if paper else [])})
    if paper_balance:
        total = sum(float(t.get("pnl") or 0.0) for t in rows)
        if research:
            # Blended denominator uses the paper wallet balance instead of $10k.
            metrics["net_return_pct"] = round(
                total / ((n_sym * START) + paper_balance) * 100.0, 4)
        else:
            metrics["net_return_pct"] = round(total / paper_balance * 100.0, 4)
    return metrics

# ---------------------------------------------------------------------------
# Registry and ledger helpers
# ---------------------------------------------------------------------------
def load_registry(path=REGISTRY_PATH):
    with open(path, encoding="utf-8") as fh:
        reg = json.load(fh)
    families = reg.get("families")
    if not isinstance(families, list) or not families:
        raise ValueError("registry has no families")
    for fam in families:
        if not fam.get("id") or not isinstance(fam.get("params"), dict) or not fam["params"]:
            raise ValueError("registry family needs an id and params: %r" % (fam,))
        for name, values in fam["params"].items():
            if not isinstance(values, list) or not values:
                raise ValueError("registry param %s.%s must be a non-empty list" % (fam["id"], name))
    return reg


def expand_family(fam):
    """Yield every bounded setting dict for one family, in registry order."""
    keys = list(fam["params"].keys())
    for combo in itertools.product(*[fam["params"][k] for k in keys]):
        yield dict(zip(keys, combo))


def setting_key(family_id, settings):
    """Stable ledger key: family id + canonical JSON of the setting."""
    return family_id + "::" + json.dumps(settings, sort_keys=True, separators=(",", ":"))


def all_settings(registry):
    out = []
    for fam in registry["families"]:
        for settings in expand_family(fam):
            out.append((fam, settings))
    return out


def load_ledger(path=LEDGER_PATH):
    if not path or not os.path.exists(path):
        return {"version": 1, "updated_at": None, "tested": {}, "runs": []}
    with open(path, encoding="utf-8") as fh:
        ledger = json.load(fh)
    ledger.setdefault("version", 1)
    ledger.setdefault("tested", {})
    ledger.setdefault("runs", [])
    return ledger


def save_ledger(ledger, path=LEDGER_PATH):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(ledger, fh, indent=2, sort_keys=False)
        fh.write("\n")
    os.replace(tmp, path)


def is_tested(ledger, family_id, settings):
    if setting_key(family_id, settings) in ledger.get("tested", {}):
        return True
    # Be forgiving of a ledger written with the same family and settings but
    # a different key format: compare canonical settings too.
    want = json.dumps(settings, sort_keys=True, separators=(",", ":"))
    for entry in ledger.get("tested", {}).values():
        if entry.get("family") != family_id:
            continue
        if json.dumps(entry.get("settings") or {}, sort_keys=True, separators=(",", ":")) == want:
            return True
    return False


def pending_settings(registry, ledger):
    """Untested (family, settings) pairs in registry order."""
    return [(fam, s) for fam, s in all_settings(registry) if not is_tested(ledger, fam["id"], s)]


def untested_family_ids(registry, ledger):
    out = []
    for fam in registry["families"]:
        if any(not is_tested(ledger, fam["id"], s) for s in expand_family(fam)):
            out.append(fam["id"])
    return out


def needs_replacement_families(registry):
    """Families flagged in the registry as needing a replacement pass or family."""
    out = []
    seen = set()
    for item in registry.get("needs_replacement") or []:
        if not isinstance(item, dict) or not item.get("family"):
            continue
        entry = dict(item)
        entry.setdefault("status", "needs_replacement")
        out.append(entry)
        seen.add(entry["family"])
    for fam in registry.get("families") or []:
        if not fam.get("needs_replacement"):
            continue
        if fam.get("id") in seen:
            continue
        out.append({
            "family": fam.get("id"), "status": fam.get("status") or "needs_replacement",
            "reason": fam.get("replacement_reason"),
            "replacement_family": fam.get("replacement_family"),
            "replacement_idea": fam.get("replacement_idea"),
        })
        seen.add(fam.get("id"))
    return out


# ---------------------------------------------------------------------------
# Data cache (loaded once per run)
# ---------------------------------------------------------------------------
class DataCache:
    def __init__(self):
        self._daily = None
        self._index = None
        self._hourly = None

    def daily(self):
        if self._daily is None:
            self._daily = tsm.load_daily()
            self._index = tsm.equal_weight_index(self._daily)
        return self._daily

    def index(self):
        self.daily()
        return self._index

    def hourly(self):
        if self._hourly is None:
            import multi_timeframe_study as mt
            out = {}
            for coin in mt.SYMBOLS:
                base = mt.dict_to_bars(par.load_15m(coin))
                out[coin] = rules.resample_closed(base, 15, 60)
            self._hourly = out
        return self._hourly


# ---------------------------------------------------------------------------
# Common result summarising (Gate V2 metrics)
# ---------------------------------------------------------------------------
def summarize_results(results, start_ts, end_ts, start_equity=START):
    """Pool per-symbol or portfolio results into Gate V2 metrics.

    Per-symbol results each have their own wallet; the portfolio case has one
    result whose trades carry a symbol tag. Net return is the mean wallet
    return (or the portfolio return for one result); worst drawdown is the
    worst single-wallet (or portfolio) drawdown.
    """
    all_trades = []
    curves = []
    worst_dd = 0.0
    total_net = 0.0
    fees = borrow = 0.0
    orders = 0
    symbols = set()
    for r in results:
        trades = r.get("trades") or []
        for tr in trades:
            if tr.get("symbol"):
                symbols.add(tr["symbol"])
            elif r.get("symbol"):
                symbols.add(r["symbol"])
        all_trades.extend(trades)
        curve = r.get("curve") or []
        curves.append(curve)
        fees += float(r.get("fees") or 0.0)
        borrow += float(r.get("borrow") or 0.0)
        orders += int(r.get("orders") or len(trades))
        cs = tsm._curve_stats(curve, start_equity)
        worst_dd = max(worst_dd, cs["max_drawdown_pct"])
        total_net += (float(r.get("final_equity", start_equity)) / start_equity - 1.0) * 100.0
    pooled = tsm.trade_stats(all_trades)
    pnls = sorted(float(t.get("pnl", 0.0)) for t in all_trades)
    median = round(pnls[len(pnls) // 2], 2) if pnls else 0.0
    pooled_curve = []
    if curves and curves[0]:
        n_curves = len(curves)
        for k in range(len(curves[0])):
            ts = curves[0][k][0]
            eq = sum((c[k][1] if k < len(c) else start_equity) for c in curves) / n_curves
            pooled_curve.append([ts, eq])
    pcs = tsm._curve_stats(pooled_curve, start_equity)
    days = max(1.0, (end_ts - start_ts) / DAY)
    months = days / 30.4375
    out = {
        "trades": pooled["trades"],
        "wins": pooled["wins"],
        "losses": pooled["losses"],
        "win_rate_pct": pooled["win_rate_pct"],
        "profit_factor": pooled["profit_factor"],
        "net_return_pct": round(total_net / len(results), 2) if results else 0.0,
        "avg_trade_usd": pooled["avg_trade_usd"],
        "median_trade_usd": median,
        "avg_win_usd": pooled["avg_win_usd"],
        "avg_loss_usd": pooled["avg_loss_usd"],
        "worst_drawdown_pct": round(worst_dd, 2),
        "pooled_drawdown_pct": pcs["max_drawdown_pct"],
        "longest_losing_streak": pooled["longest_losing_streak"],
        "trades_per_month": round(pooled["trades"] / months, 2) if months > 0 else 0.0,
        "orders": orders,
        "fees": round(fees, 2),
        "borrow": round(borrow, 2),
        "total_trade_pnl": pooled["total_trade_pnl"],
        "green_weeks_pct": pcs["green_weeks_pct"],
        "green_months_pct": pcs["green_months_pct"],
        "symbols_with_trades": len(symbols) if symbols else sum(1 for r in results if r.get("trades")),
        "symbols": sorted(symbols),
    }
    return out


def bt_wallet_result(res, coin):
    """Adapt one bt_engine.simulate result to the wallet result shape."""
    stats = res["stats"]
    trades = []
    for tr in res.get("trades") or []:
        x = dict(tr)
        x["symbol"] = coin
        trades.append(x)
    return {
        "symbol": coin,
        "trades": trades,
        "orders": stats.get("trades", len(trades)),
        "curve": [[t, eq] for t, eq in (res.get("curve") or [])],
        "final_equity": stats.get("final_equity", START),
        "fees": stats.get("fees_paid", 0.0),
        "borrow": stats.get("borrow_paid", 0.0),
    }


# ---------------------------------------------------------------------------
# Session filter
# ---------------------------------------------------------------------------
def session_allows(signal_close_ts, session):
    """True when the closed 1h signal bar's close time is in the UTC session."""
    if session in (None, "all_day"):
        return True
    if session not in SESSIONS:
        raise ValueError("unknown session: %r" % (session,))
    hours = SESSIONS[session]
    if hours is None:
        return True
    hour = int(int(signal_close_ts) // 3600) % 24
    return hours[0] <= hour < hours[1]


class _SessionFilter:
    """Apply the session filter to new entries without touching live rules.

    bt_engine calls rules.evaluate_entry / evaluate_short_entry for entry
    signals. We wrap those two functions only for the duration of one session
    simulation; exits, stops, costs and the engine itself stay unchanged.
    """

    def __init__(self, session):
        self.session = session
        self._orig_long = None
        self._orig_short = None

    def __enter__(self):
        self._orig_long = rules.evaluate_entry
        self._orig_short = rules.evaluate_short_entry
        session = self.session

        def wrap(orig):
            def wrapped(win, rp):
                ev = orig(win, rp)
                if ev.get("ok") and win:
                    close_ts = int(win[-1]["t"]) + 3600
                    if not session_allows(close_ts, session):
                        blocked = dict(ev)
                        blocked["ok"] = False
                        blocked["reason"] = "Session filter %s blocked entry at the signal close." % session
                        return blocked
                return ev
            return wrapped

        rules.evaluate_entry = wrap(self._orig_long)
        rules.evaluate_short_entry = wrap(self._orig_short)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._orig_long is not None:
            rules.evaluate_entry = self._orig_long
        if self._orig_short is not None:
            rules.evaluate_short_entry = self._orig_short
        return False


# ---------------------------------------------------------------------------
# Daily helper: relative-strength rotation
# ---------------------------------------------------------------------------
def _sma_at(values, i, period):
    if i < period - 1:
        return None
    return sum(values[i - period + 1:i + 1]) / float(period)


def rotation_targets(closes_by_coin, index_closes, i, lookback, hold,
                     coins=None, index_ma=200):
    """Top `hold` coins by lookback return, or [] when index < 200-day SMA.

    Uses closes through bar i only; no lookahead.
    """
    if i < index_ma - 1 or i < lookback:
        return []
    ma = _sma_at(index_closes, i, index_ma)
    if ma is None or index_closes[i] < ma:
        return []
    coin_list = list(coins or closes_by_coin.keys())
    ranked = []
    for order, coin in enumerate(coin_list):
        closes = closes_by_coin.get(coin) or []
        if i >= len(closes) or i - lookback < 0:
            continue
        c0 = closes[i - lookback]
        c1 = closes[i]
        if c0 <= 0:
            continue
        ranked.append((-(c1 / c0 - 1.0), order, coin))
    ranked.sort()
    return [coin for _, _, coin in ranked[:max(0, int(hold))]]


def simulate_rotation(data, index_bars, start_ts, end_ts, lookback, hold,
                      coins=None, fee=FEE, start_balance=START,
                      slip_by_coin=None, index_ma=200):
    """One equal-weight portfolio rotating into the top `hold` coins weekly.

    A trade is one continuous long position episode in one coin, from first
    buy to final sell. Partial rebalance buys/sells stay inside the episode;
    all cash flows, fees and slippage are included in its P&L, so the sum of
    closed episode P&L equals the portfolio's final equity minus start.
    """
    coin_list = list(coins or tsm.COINS)
    slip_by_coin = slip_by_coin or {c: par.SLIP[c] / 10000.0 for c in coin_list}
    bars_by_coin = {c: data[c] for c in coin_list}
    times = [b["t"] for b in index_bars]
    index_closes = [b["c"] for b in index_bars]
    closes_by_coin = {c: [b["c"] for b in bars_by_coin[c]] for c in coin_list}
    open_by_coin = {c: {b["t"]: b["o"] for b in bars_by_coin[c]} for c in coin_list}
    close_by_coin = {c: {b["t"]: b["c"] for b in bars_by_coin[c]} for c in coin_list}
    start_idx = bisect.bisect_left(times, start_ts)
    end_idx = bisect.bisect_right(times, end_ts) - 1
    if start_idx > end_idx:
        return {"symbol": "ROT7", "trades": [], "orders": 0, "curve": [],
                "final_equity": start_balance, "fees": 0.0, "borrow": 0.0}
    cash = float(start_balance)
    qty = {c: 0.0 for c in coin_list}
    books = {c: None for c in coin_list}
    trades = []
    orders = 0
    fees_total = 0.0
    curve = []
    pending_targets = None

    def open_book(coin, ts, i, price):
        books[coin] = {
            "symbol": coin, "side": "long", "entry_t": ts, "entry_i": i,
            "entry_price": price, "exit_t": ts, "exit_i": i, "exit_price": price,
            "cost": 0.0, "proceeds": 0.0, "fees": 0.0, "qty_bought": 0.0,
        }

    def close_book(coin, ts, i, price, kind):
        b = books[coin]
        if b is None:
            return
        b["exit_t"] = ts
        b["exit_i"] = i
        b["exit_price"] = price
        b["pnl"] = b["proceeds"] - b["cost"]
        b["exit_kind"] = kind
        b["avg_entry_price"] = b["cost"] / b["qty_bought"] if b["qty_bought"] else 0.0
        trades.append(b)
        books[coin] = None

    def rebalance(targets, i, t):
        nonlocal cash, orders, fees_total
        open_prices = {c: open_by_coin[c][t] for c in coin_list}
        equity = cash + sum(qty[c] * open_prices[c] for c in coin_list)
        target_set = list(targets)
        n = len(target_set)
        target_qty = {}
        for c in coin_list:
            target_qty[c] = (equity / n) / open_prices[c] if (n > 0 and c in target_set and open_prices[c] > 0) else 0.0
        # Sells first, then buys, so cash is available.
        for c in coin_list:
            delta = target_qty[c] - qty[c]
            if delta < -1e-12:
                amount = min(qty[c], -delta)
                if amount <= 0:
                    continue
                fill = open_prices[c] * (1.0 - slip_by_coin[c])
                proceeds = amount * fill
                f = proceeds * fee
                cash += proceeds - f
                fees_total += f
                orders += 1
                qty[c] -= amount
                if books[c] is not None:
                    books[c]["proceeds"] += proceeds - f
                    books[c]["fees"] += f
                if qty[c] <= 1e-12:
                    qty[c] = 0.0
                    close_book(c, t, i, fill, "rebalance")
        for c in coin_list:
            delta = target_qty[c] - qty[c]
            if delta > 1e-12:
                fill = open_prices[c] * (1.0 + slip_by_coin[c])
                cost = delta * fill
                f = cost * fee
                cash -= cost + f
                fees_total += f
                orders += 1
                if qty[c] <= 1e-12:
                    open_book(c, t, i, fill)
                qty[c] += delta
                if books[c] is not None:
                    books[c]["cost"] += cost + f
                    books[c]["fees"] += f
                    books[c]["qty_bought"] += delta

    for i in range(start_idx, end_idx + 1):
        t = times[i]
        if pending_targets is not None:
            rebalance(pending_targets, i, t)
            pending_targets = None
        eq = cash + sum(qty[c] * close_by_coin[c][t] for c in coin_list)
        curve.append([t, eq])
        # Weekly rebalance signal at UTC Sunday close; fill next daily open.
        if i < end_idx and dt.datetime.fromtimestamp(t, dt.timezone.utc).weekday() == 6:
            pending_targets = rotation_targets(
                closes_by_coin, index_closes, i, lookback, hold,
                coins=coin_list, index_ma=index_ma)
    # Liquidate anything still open at the last close.
    if any(qty[c] > 0 for c in coin_list):
        t = times[end_idx]
        for c in coin_list:
            if qty[c] <= 0:
                continue
            fill = close_by_coin[c][t] * (1.0 - slip_by_coin[c])
            proceeds = qty[c] * fill
            f = proceeds * fee
            cash += proceeds - f
            fees_total += f
            orders += 1
            if books[c] is not None:
                books[c]["proceeds"] += proceeds - f
                books[c]["fees"] += f
            qty[c] = 0.0
            close_book(c, t, end_idx, fill, "end_of_data")
        curve[-1][1] = cash
    return {
        "symbol": "ROT7", "trades": trades, "orders": orders, "curve": curve,
        "final_equity": cash, "fees": fees_total, "borrow": 0.0,
    }


# ---------------------------------------------------------------------------
# Daily helper: volatility-scaled breakout
# ---------------------------------------------------------------------------
def breakout_signal(bars, i, breakout=20, entry_ma=50):
    """Long-only close above the prior `breakout` high and above entry MA."""
    if i < 1 or i < breakout or i < entry_ma - 1:
        return False
    prior_high = max(b["h"] for b in bars[i - breakout:i])
    c = bars[i]["c"]
    ma = _sma_at([b["c"] for b in bars], i, entry_ma)
    return c > prior_high and ma is not None and c > ma


def vol_breakout_scalar(bars, i, sizing, target_vol=0.01, cap=MAX_EXPOSURE):
    if sizing == "raw":
        return 1.0
    if sizing not in ("atr1", "atr05"):
        raise ValueError("unknown sizing: %r" % (sizing,))
    tv = target_vol if sizing == "atr1" else 0.005
    ap = tsm.atr_pct(bars, i, 14)
    if not ap or ap <= 0:
        return None
    return min(cap, tv / ap)


def simulate_vol_breakout(bars, coin, start_ts, end_ts, breakout=20,
                          exit_ma=50, sizing="raw", entry_ma=50,
                          stop_atr=2.0, atr_period=14, fee=FEE,
                          start_balance=START, slip=0.0, cap=MAX_EXPOSURE):
    """Daily long-only volatility-scaled breakout, one wallet for one coin.

    Signal at close i: close above prior `breakout` high and above entry MA.
    Entry at next open with slippage and fee; exposure = raw 1x or target
    daily ATR / ATR(14) at the signal close, capped at 3x. Hard stop = 2 ATR
    below entry (intrabar, gap at open); exit when close falls below exit MA
    at next open. All costs included.
    """
    times = [b["t"] for b in bars]
    closes = [b["c"] for b in bars]
    start_idx = bisect.bisect_left(times, start_ts)
    end_idx = bisect.bisect_right(times, end_ts) - 1
    if start_idx > end_idx or start_idx >= len(bars):
        return {"symbol": coin, "trades": [], "orders": 0, "curve": [],
                "final_equity": start_balance, "fees": 0.0, "borrow": 0.0}
    cash = float(start_balance)
    qty = 0.0
    pos = None
    pending_entry = None
    pending_exit = False
    trades = []
    orders = 0
    fees_total = 0.0
    curve = []

    def close_position(bar, i, fill, kind):
        nonlocal cash, qty, pos, fees_total, orders
        if pos is None:
            return
        proceeds = qty * fill
        f = proceeds * fee
        cash += proceeds - f
        fees_total += f
        orders += 1
        pnl = (proceeds - f) - pos["cost"]
        trades.append({
            "symbol": coin, "side": "long", "entry_t": pos["entry_t"],
            "exit_t": bar["t"], "entry_i": pos["entry_i"], "exit_i": i,
            "entry_price": pos["entry_price"], "exit_price": fill,
            "qty": qty, "pnl": pnl, "fees": pos["entry_fee"] + f,
            "borrow": 0.0, "exit_kind": kind,
        })
        qty = 0.0
        pos = None

    for i in range(start_idx, end_idx + 1):
        bar = bars[i]
        # Fill an exit signalled by the prior close below the exit average.
        if pending_exit and pos is not None:
            close_position(bar, i, bar["o"] * (1.0 - slip), "trend_break")
            pending_exit = False
        # Fill an entry signalled by the prior close at this bar's open.
        if pending_entry is not None and pos is None:
            exposure, atr_abs = pending_entry
            pending_entry = None
            equity = cash
            notional = equity * exposure
            fill = bar["o"] * (1.0 + slip)
            if fill > 0 and notional > 0:
                qty = notional / fill
                cost = notional
                f = cost * fee
                cash -= cost + f
                fees_total += f
                orders += 1
                pos = {
                    "entry_t": bar["t"], "entry_i": i, "entry_price": fill,
                    "cost": cost + f, "entry_fee": f,
                    "stop": fill - stop_atr * atr_abs,
                }
        # Manage an open position: stop first, then close-based trend exit.
        if pos is not None:
            stop = pos["stop"]
            if bar["o"] <= stop:
                close_position(bar, i, bar["o"] * (1.0 - slip), "stop_gap")
            elif bar["l"] <= stop:
                close_position(bar, i, stop * (1.0 - slip), "stop")
            elif not pending_exit and i < end_idx:
                ma = _sma_at(closes, i, exit_ma)
                if ma is not None and bar["c"] < ma:
                    pending_exit = True
        eq = cash + qty * bar["c"]
        curve.append([bar["t"], eq])
        # New entry signal at this close; fill at next open.
        if pos is None and pending_entry is None and not pending_exit and i < end_idx:
            if breakout_signal(bars, i, breakout, entry_ma):
                sc = vol_breakout_scalar(bars, i, sizing)
                if sc is not None:
                    ap = tsm.atr_pct(bars, i, atr_period)
                    if ap is not None and ap > 0 and bar["c"] > 0:
                        pending_entry = (sc, ap * bar["c"])
    # Close anything still open at the last close.
    if pos is not None:
        bar = bars[end_idx]
        close_position(bar, end_idx, bar["c"] * (1.0 - slip), "end_of_data")
        curve[-1][1] = cash
    return {"symbol": coin, "trades": trades, "orders": orders, "curve": curve,
            "final_equity": cash, "fees": fees_total, "borrow": 0.0}


# ---------------------------------------------------------------------------
# Family evaluators
# ---------------------------------------------------------------------------
def daily_window(data):
    last_t = data[tsm.COINS[0]][-1]["t"]
    return tsm.SEALED_START, min(last_t, tsm.SEALED_END)


def eval_aqr(settings, cache):
    data = cache.daily()
    start, end = daily_window(data)
    results = []
    for coin in tsm.COINS:
        res = tsm.simulate_momentum(
            data[coin], start, end, settings["rebalance"], [30, 90, 365],
            settings["side"], "raw" if settings["sizing"] == "raw" else "rv",
            target_vol=0.01, slip=par.SLIP[coin] / 10000.0)
        res["symbol"] = coin
        for tr in res["trades"]:
            tr["symbol"] = coin
        results.append(res)
    return summarize_results(results, start, end)


def eval_session(settings, cache):
    import multi_timeframe_study as mt
    data = cache.hourly()
    params = mt.trend_params("slow_4h_style", "1h", [], "break_even_1r")
    start, end = SEALED
    results = []
    with _SessionFilter(settings["session"]):
        for coin in mt.SYMBOLS:
            bars = data[coin]
            series = [{"key": coin, "label": "%s/USDT" % coin,
                       "pair": "%s/USDT" % coin, "bars": bars}]
            res = bt_engine.simulate(series, params, start, end)
            results.append(bt_wallet_result(res, coin))
    return summarize_results(results, start, end)


def eval_rotation(settings, cache):
    data = cache.daily()
    index = cache.index()
    start, end = daily_window(data)
    res = simulate_rotation(
        data, index, start, end, settings["lookback"], settings["hold"],
        coins=tsm.COINS)
    return summarize_results([res], start, end)


def eval_vol_breakout(settings, cache):
    data = cache.daily()
    start, end = daily_window(data)
    results = []
    for coin in tsm.COINS:
        res = simulate_vol_breakout(
            data[coin], coin, start, end,
            breakout=settings["breakout"], exit_ma=settings["exit_ma"],
            sizing=settings["sizing"], entry_ma=50, stop_atr=2.0,
            atr_period=14, slip=par.SLIP[coin] / 10000.0)
        results.append(res)
    return summarize_results(results, start, end)


def eval_acfr(settings, cache):
    data = cache.daily()
    index = cache.index()
    start, end = daily_window(data)
    mode = settings["mode"]
    results = []
    if settings["universe"] == "btc":
        res = tsm.simulate_acfr(data["BTC"], start, end, mode,
                                slip=par.SLIP["BTC"] / 10000.0)
        res["symbol"] = "BTC"
        for tr in res["trades"]:
            tr["symbol"] = "BTC"
        results.append(res)
    elif settings["universe"] == "each_coin":
        for coin in tsm.COINS:
            res = tsm.simulate_acfr(data[coin], start, end, mode,
                                    slip=par.SLIP[coin] / 10000.0)
            res["symbol"] = coin
            for tr in res["trades"]:
                tr["symbol"] = coin
            results.append(res)
    else:
        slip = sum(par.SLIP[c] for c in tsm.COINS) / len(tsm.COINS) / 10000.0
        res = tsm.simulate_acfr(index, start, end, mode, slip=slip)
        res["symbol"] = "MKT7"
        for tr in res["trades"]:
            tr["symbol"] = "MKT7"
        results.append(res)
    return summarize_results(results, start, end)


def eval_risk(settings, cache):
    data = cache.daily()
    start, end = daily_window(data)
    lookbacks = {
        "slow_12w": [84], "intermediate_4w": [28], "fast_1w": [7],
        "blend_slow_fast": [7, 84],
    }[settings["rule"]]
    res = tsm.simulate_momentum(
        data["BTC"], start, end, "weekly", lookbacks, settings["side"], "raw",
        slip=par.SLIP["BTC"] / 10000.0)
    res["symbol"] = "BTC"
    for tr in res["trades"]:
        tr["symbol"] = "BTC"
    return summarize_results([res], start, end)


def _bt_daily_params(family_id, settings, coin):
    p = {
        "timeframe": "1d", "confirm_timeframes": [], "fee": FEE,
        "slippage": 0.000155, "starting_balance": START,
        "slippage_by_symbol": {coin: par.SLIP[coin] / 10000.0},
        "risk_pct": 1.0, "leverage": 1.0, "leverage_max": 1.0,
        "stop_mode": "atr", "atr_period": 14,
    }
    if family_id == "volume_breakout_daily":
        p.update({
            "strategy": "volume-breakout", "breakout": settings["breakout"],
            "volume_lookback": 20, "volume_factor": settings["volume_factor"],
            "exit_ma": 20, "stop_value": 1.5, "allow_shorts": False,
        })
    elif family_id == "pinbar_level_daily":
        p.update({
            "strategy": "pinbar", "pivot_n": settings["pivot_n"],
            "wick_ratio": 2.0, "trend_ma": 20, "exit_ma": 20,
            "stop_atr": 0.25, "allow_shorts": True,
        })
    elif family_id == "trend_breakout_daily":
        p.update({
            "strategy": "trend", "entry_ma": settings["entry_ma"],
            "exit_ma": settings["exit_ma"], "breakout": 55, "slope_lb": 5,
            "stop_value": 3.0, "allow_shorts": False, "entry_type": "breakout",
        })
    else:
        raise ValueError("unknown bt daily family: %r" % (family_id,))
    return p


def eval_bt_daily(family_id, settings, cache):
    data = cache.daily()
    start, end = daily_window(data)
    results = []
    for coin in tsm.COINS:
        params = _bt_daily_params(family_id, settings, coin)
        series = [{"key": coin, "label": "%s/USDT" % coin,
                   "pair": "%s/USDT" % coin, "bars": data[coin]}]
        res = bt_engine.simulate(series, params, start, end)
        results.append(bt_wallet_result(res, coin))
    return summarize_results(results, start, end)


EVALUATORS = {
    "aqr_momentum_ensemble": eval_aqr,
    "session_filtered_1h_entry": eval_session,
    "relative_strength_rotation": eval_rotation,
    "volatility_scaled_breakout": eval_vol_breakout,
    "acfr_28d_top_third": eval_acfr,
    "risk_slow_fast": eval_risk,
    "volume_breakout_daily": lambda s, c: eval_bt_daily("volume_breakout_daily", s, c),
    "pinbar_level_daily": lambda s, c: eval_bt_daily("pinbar_level_daily", s, c),
    "trend_breakout_daily": lambda s, c: eval_bt_daily("trend_breakout_daily", s, c),
}


def evaluate_setting(family_id, settings, cache):
    if family_id not in EVALUATORS:
        raise ValueError("no evaluator for family %r" % (family_id,))
    return EVALUATORS[family_id](settings, cache)


def data_window_for(family_id):
    return {
        "name": "sealed",
        "start": SEALED[0],
        "end": SEALED[1],
        "start_utc": utc_iso(SEALED[0]),
        "end_utc": utc_iso(SEALED[1]),
        "note": "Gate V2 unseen block; fees and slippage always included",
    }


# ---------------------------------------------------------------------------
# Ledger entry, latest JSON and report writer
# ---------------------------------------------------------------------------
def utc_iso(ts):
    return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_now_iso():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_entry(fam, settings, metrics, now_iso, date_str, forward_metrics=None):
    key = setting_key(fam["id"], settings)
    eval_metrics = dict(metrics)
    if forward_metrics is not None:
        eval_metrics["forward"] = forward_metrics
    gate = gate_v2.evaluate(eval_metrics)
    rejected = (metrics.get("status") == gate_v2.REJECTED_LUCK_LABEL
                or metrics.get("verdict") == gate_v2.REJECTED_LUCK_LABEL
                or gate.get("promotion") == gate_v2.REJECTED_LUCK_LABEL)
    verdict = (gate_v2.REJECTED_LUCK_LABEL if rejected
               else ("PASS" if gate["passed"] else "FAIL"))
    entry = {
        "family": fam["id"],
        "family_label": fam.get("label", fam["id"]),
        "settings": settings,
        "setting_key": key,
        "date": now_iso,
        "run_date": date_str,
        "data_window": data_window_for(fam["id"]),
        "universe": list(fam.get("universe") or []),
        "pooled_trades": metrics.get("trades"),
        "profit_factor": metrics.get("profit_factor"),
        "net_return_pct": metrics.get("net_return_pct"),
        "avg_trade_usd": metrics.get("avg_trade_usd"),
        "worst_drawdown_pct": metrics.get("worst_drawdown_pct"),
        "metrics": metrics,
        "gate_v2": gate,
        "forward_test": gate.get("forward_test"),
        "promotion": gate.get("promotion"),
        "status": verdict,
        "eligible_for_promotion": gate.get("eligible_for_promotion"),
        "verdict": verdict,
    }
    if rejected:
        entry["rejection"] = metrics.get("rejection") or {
            "status": gate_v2.REJECTED_LUCK_LABEL,
            "reason": "luck-suspect: cannot be promoted",
        }
    return entry


def _compact_pass(entry):
    m = entry.get("metrics") or {}
    out = {
        "family": entry.get("family"),
        "family_label": entry.get("family_label"),
        "settings": entry.get("settings") or {},
        "setting_key": entry.get("setting_key"),
        "date": entry.get("date"),
        "verdict": entry.get("verdict"),
        "pooled_trades": m.get("trades"),
        "profit_factor": m.get("profit_factor"),
        "net_return_pct": m.get("net_return_pct"),
        "avg_trade_usd": m.get("avg_trade_usd"),
        "worst_drawdown_pct": m.get("worst_drawdown_pct"),
        "metrics": {
            "trades": m.get("trades"),
            "symbols_with_trades": m.get("symbols_with_trades"),
            "profit_factor": m.get("profit_factor"),
            "net_return_pct": m.get("net_return_pct"),
            "avg_trade_usd": m.get("avg_trade_usd"),
            "worst_drawdown_pct": m.get("worst_drawdown_pct"),
        },
        "forward_test": entry.get("forward_test"),
        "promotion": entry.get("promotion") or gate_v2.FORWARD_PENDING_LABEL,
        "status": entry.get("status") or entry.get("verdict"),
        "eligible_for_promotion": entry.get("eligible_for_promotion"),
        "luck_test": entry.get("luck_test"),
        "multiple_testing": entry.get("multiple_testing"),
    }
    if entry.get("rejection"):
        out["rejection"] = entry.get("rejection")
    return out


def build_latest(registry, ledger, rows, now_iso, date_str, report_rel):
    fams = registry["families"]
    total_settings = sum(1 for _ in all_settings(registry))
    pending = pending_settings(registry, ledger)
    tested_keys = len(ledger.get("tested") or {})
    passes = [_compact_pass(e) for e in (ledger.get("tested") or {}).values()
              if e.get("verdict") == "PASS"
              and e.get("status") != gate_v2.REJECTED_LUCK_LABEL
              and e.get("promotion") != gate_v2.REJECTED_LUCK_LABEL]
    passes.sort(key=lambda x: (str(x.get("date") or ""), str(x.get("family")), str(x.get("setting_key"))))
    rejected_luck = [e for e in (ledger.get("tested") or {}).values()
                     if e.get("verdict") == gate_v2.REJECTED_LUCK_LABEL]
    repl = needs_replacement_families(registry)
    un_fams = untested_family_ids(registry, ledger)
    run_passed = sum(1 for r in rows if r.get("verdict") == "PASS")
    run_rejected = sum(1 for r in rows if r.get("verdict") == gate_v2.REJECTED_LUCK_LABEL)
    return {
        "generated_at": now_iso,
        "last_run": now_iso,
        "last_run_date": date_str,
        "paper_only": True,
        "nothing_live_without_owner": True,
        "registry_version": registry.get("version"),
        "latest_report": report_rel,
        "report": report_rel,
        "families_total": len(fams),
        "families_tested": len(fams) - len(un_fams),
        "families_untested": len(un_fams),
        "untested_family_ids": un_fams,
        "families_untested_ids": un_fams,
        "settings_total": total_settings,
        "settings_tested": total_settings - len(pending),
        "tested_total": tested_keys,
        "settings_untested": len(pending),
        "untested_total": len(pending),
        "pass_count": len(passes),
        "passes": passes,
        "rejected_luck_count": len(rejected_luck),
        "rejected_luck": rejected_luck,
        "families_needing_replacement": repl,
        "families_needing_replacement_count": len(repl),
        "latest_run": {
            "date": date_str,
            "generated_at": now_iso,
            "tested": len(rows),
            "passed": run_passed,
            "rejected_luck": run_rejected,
            "failed": len(rows) - run_passed - run_rejected,
        },
        "gate_v2": dict(gate_v2.THRESHOLDS),
        "gate_source": GATE_SOURCE,
        "forward_policy": {
            "start": gate_v2.FORWARD_START_ISO,
            "min_trades": gate_v2.FORWARD_MIN_TRADES,
            "pending_label": gate_v2.FORWARD_PENDING_LABEL,
            "promoted_label": gate_v2.FORWARD_PROMOTED_LABEL,
            "paper_live_results_count": True,
            "luck_test_required": True,
            "note": "Forward-only block 2026-12-01 onward; never used for tuning or selection. A setting is only PROMOTED if it holds on the luck test and on the forward block; luck-suspect rows are REJECTED_LUCK.",
        },
    }


def settings_text(settings):
    if not isinstance(settings, dict):
        return str(settings)
    return ", ".join("%s=%s" % (k, settings[k]) for k in sorted(settings))


def fmt_num(x, places=2, suffix=""):
    if x is None:
        return "—"
    try:
        return ("%." + str(places) + "f%s") % (float(x), suffix)
    except (TypeError, ValueError):
        return str(x)


def write_report(rows, ledger, registry, date_str, report_dir=REPORT_DIR,
                 latest=None, generated_at=None, run_info=None):
    """Write docs/EDGE_HUNT/<date>.md and return (path, markdown)."""
    os.makedirs(report_dir, exist_ok=True)
    path = os.path.join(report_dir, "%s.md" % date_str)
    generated = generated_at or (rows[0].get("date") if rows else utc_now_iso())
    total_settings = sum(1 for _ in all_settings(registry))
    pending = pending_settings(registry, ledger)
    un_fams = untested_family_ids(registry, ledger)
    passes = [e for e in (ledger.get("tested") or {}).values()
              if e.get("verdict") == "PASS"
              and e.get("status") != gate_v2.REJECTED_LUCK_LABEL
              and e.get("promotion") != gate_v2.REJECTED_LUCK_LABEL]
    rejected_luck_rows = [e for e in (ledger.get("tested") or {}).values()
                          if e.get("verdict") == gate_v2.REJECTED_LUCK_LABEL]
    run_passes = [r for r in rows if r.get("verdict") == "PASS"]
    run_rejected = [r for r in rows if r.get("verdict") == gate_v2.REJECTED_LUCK_LABEL]
    run_fails = [r for r in rows if r.get("verdict") not in ("PASS", gate_v2.REJECTED_LUCK_LABEL)]
    lines = []
    lines.append("# EDGE HUNT report — %s" % date_str)
    lines.append("")
    lines.append("Generated: %s  " % generated)
    lines.append("Paper research only. Nothing here changes a live bot, profile or config, and nothing goes live without the owner's explicit say.")
    lines.append("")
    lines.append("## Run summary")
    lines.append("")
    lines.append("- Gate: Gate V2, unchanged (`gate_v2.py`); sealed unseen block %s to %s UTC." % (
        utc_iso(SEALED[0]), utc_iso(SEALED[1])))
    lines.append("- Costs: 0.10%% fee per fill + measured symbol slippage; 0.03%%/day short borrow where a short is held; next-open fills.")
    lines.append("- Registry: %d families, %d bounded settings." % (len(registry["families"]), total_settings))
    if run_rejected:
        lines.append("- Tested this run: %d (%d passed, %d REJECTED_LUCK, %d failed)." % (
            len(rows), len(run_passes), len(run_rejected), len(run_fails)))
    else:
        lines.append("- Tested this run: %d (%d passed, %d failed)." % (
            len(rows), len(run_passes), len(run_fails)))
    lines.append("- Ledger total tested: %d of %d settings. Untested remaining: %d settings across %d families." % (
        len(ledger.get("tested") or {}), total_settings, len(pending), len(un_fams)))
    if run_info and run_info.get("elapsed_seconds") is not None:
        lines.append("- Run time: %.1f seconds; chunk limit: %s." % (
            float(run_info["elapsed_seconds"]), run_info.get("limit", "—")))
    lines.append("")
    lines.append("## Tested this run")
    lines.append("")
    if rows:
        lines.append("| Family | Setting | Trades | PF | Net % | Avg trade $ | Worst DD % | Verdict |")
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |")
        for r in rows:
            m = r.get("metrics") or {}
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
                r.get("family"), settings_text(r.get("settings")), m.get("trades", "—"),
                fmt_num(m.get("profit_factor"), 3), fmt_num(m.get("net_return_pct"), 2),
                fmt_num(m.get("avg_trade_usd"), 2), fmt_num(m.get("worst_drawdown_pct"), 2),
                r.get("verdict")))
    else:
        lines.append("No untested setting was run this time.")
    lines.append("")
    lines.append("## Passes this run")
    lines.append("")
    if run_passes:
        for r in run_passes:
            m = r.get("metrics") or {}
            lines.append("- **%s** — `%s` — trades %s, symbols %s, PF %s, net %s%%, avg trade $%s, worst DD %s%%." % (
                r.get("family_label") or r.get("family"), settings_text(r.get("settings")),
                m.get("trades"), m.get("symbols_with_trades"), fmt_num(m.get("profit_factor"), 3),
                fmt_num(m.get("net_return_pct"), 2), fmt_num(m.get("avg_trade_usd"), 2),
                fmt_num(m.get("worst_drawdown_pct"), 2)))
    else:
        lines.append("None. No setting tested this run passed Gate V2.")
    lines.append("")
    lines.append("## Failed this run and why")
    lines.append("")
    if run_fails:
        for r in run_fails:
            m = r.get("metrics") or {}
            gate = r.get("gate_v2") or {}
            reasons = "; ".join(gate.get("reasons") or [])
            lines.append("- **%s** — `%s` — trades %s, symbols %s, PF %s, net %s%%, avg trade $%s, worst DD %s%%." % (
                r.get("family_label") or r.get("family"), settings_text(r.get("settings")),
                m.get("trades"), m.get("symbols_with_trades"), fmt_num(m.get("profit_factor"), 3),
                fmt_num(m.get("net_return_pct"), 2), fmt_num(m.get("avg_trade_usd"), 2),
                fmt_num(m.get("worst_drawdown_pct"), 2)))
            lines.append("  - Why: %s" % (reasons or "Gate V2 failed."))
    else:
        lines.append("None.")
    if run_rejected:
        lines.append("")
        lines.append("## Rejected luck this run (not passes)")
        lines.append("")
        for r in run_rejected:
            lt = r.get("luck_test") or {}
            lines.append("- **%s** — `%s` — status REJECTED_LUCK. Luck test: real net %s%%, random median %s%%, share match/beat net %s%%, PF %s%%." % (
                r.get("family_label") or r.get("family"), settings_text(r.get("settings")),
                fmt_num(lt.get("real_net_return_pct"), 2),
                fmt_num(lt.get("random_median_net_return_pct"), 2),
                fmt_num(100.0 * float(lt.get("share_match_or_beat_net") or 0.0), 1),
                fmt_num(100.0 * float(lt.get("share_match_or_beat_pf") or 0.0), 1)))
    lines.append("")
    lines.append("## All-time passes in the ledger")
    lines.append("")
    if passes:
        for r in sorted(passes, key=lambda x: str(x.get("setting_key") or "")):
            m = r.get("metrics") or {}
            lines.append("- **%s** — `%s` — trades %s, PF %s, net %s%%, avg trade $%s, worst DD %s%% (tested %s)." % (
                r.get("family_label") or r.get("family"), settings_text(r.get("settings")),
                m.get("trades"), fmt_num(m.get("profit_factor"), 3), fmt_num(m.get("net_return_pct"), 2),
                fmt_num(m.get("avg_trade_usd"), 2), fmt_num(m.get("worst_drawdown_pct"), 2),
                str(r.get("date") or "")[:10]))
            lines.append("  - Status: %s." % (r.get("promotion") or gate_v2.FORWARD_PENDING_LABEL))
            mt = r.get("multiple_testing") or {}
            if mt.get("line"):
                lines.append("  - Multiple testing: %s." % mt["line"])
            lt = r.get("luck_test") or {}
            if lt:
                lines.append("  - Luck test: real net %s%%, random median %s%%, share matching/beating net %s%%, PF %s%% — %s." % (
                    fmt_num(lt.get("real_net_return_pct"), 2),
                    fmt_num(lt.get("random_median_net_return_pct"), 2),
                    fmt_num(100.0 * float(lt.get("share_match_or_beat_net") or 0.0), 1),
                    fmt_num(100.0 * float(lt.get("share_match_or_beat_pf") or 0.0), 1),
                    lt.get("verdict")))
    else:
        lines.append("No pass in the ledger so far.")
    lines.append("")
    if rejected_luck_rows:
        lines.append("## Rejected luck (history, not passes)")
        lines.append("")
        for r in sorted(rejected_luck_rows, key=lambda x: str(x.get("setting_key") or "")):
            lt = r.get("luck_test") or {}
            lines.append("- **%s** — `%s` — status REJECTED_LUCK. Luck test: real net %s%%, random median %s%%, share match/beat net %s%%, PF %s%%." % (
                r.get("family_label") or r.get("family"), settings_text(r.get("settings")),
                fmt_num(lt.get("real_net_return_pct"), 2),
                fmt_num(lt.get("random_median_net_return_pct"), 2),
                fmt_num(100.0 * float(lt.get("share_match_or_beat_net") or 0.0), 1),
                fmt_num(100.0 * float(lt.get("share_match_or_beat_pf") or 0.0), 1)))
        lines.append("")
    lines.append("## Still untested (next chunks)")
    lines.append("")
    if pending:
        by_fam = {}
        for fam, _ in pending:
            by_fam[fam["id"]] = by_fam.get(fam["id"], 0) + 1
        lines.append("| Family | Untested settings |")
        lines.append("| --- | ---: |")
        for fam in registry["families"]:
            if fam["id"] in by_fam:
                lines.append("| %s | %d |" % (fam["id"], by_fam[fam["id"]]))
    else:
        lines.append("Every registry setting has been tested. Add a new bounded family or setting to the registry to continue the hunt.")
    lines.append("")
    lines.append("## Notes")
    lines.append("")
    lines.append("- A pass is a research result under Gate V2 on the sealed block only. It keeps its label and adds: `%s` until the forward block has at least %d trades. It is only PROMOTED when it holds on the luck test and on the forward block (2026-12-01 onward); paper live results count. A luck-suspect row is REJECTED_LUCK and can never be promoted." % (gate_v2.FORWARD_PENDING_LABEL, gate_v2.FORWARD_MIN_TRADES))
    lines.append("- No existing pass is relabelled as passed on the forward block. Gate V2 thresholds are unchanged.")
    lines.append("- The ledger (`data/edge_hunt/ledger.json`) is the memory of the hunt: a tested family/setting is skipped on later runs.")
    lines.append("- To promote a pass, the owner must say so explicitly; only then does it enter the rule library / paper-bot process. See `docs/EDGE_HUNT.md`.")
    lines.append("")
    text = "\n".join(lines)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path, text


def write_latest(latest, path=LATEST_PATH, page_path=PAGE_LATEST_PATH):
    for p in [path, page_path]:
        if not p:
            continue
        os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(latest, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, p)


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
def run_hunt(registry_path=REGISTRY_PATH, ledger_path=LEDGER_PATH,
             limit=34, time_budget=240.0, date_str=None,
             report_dir=REPORT_DIR, latest_path=LATEST_PATH,
             page_latest_path=PAGE_LATEST_PATH, cache=None,
             evaluator=None, write=True, now=None, verbose=True):
    """Run up to `limit` untested registry settings within `time_budget`."""
    registry = load_registry(registry_path)
    ledger = load_ledger(ledger_path)
    pending = pending_settings(registry, ledger)
    selected = pending[:limit] if limit is not None and limit >= 0 else pending
    cache = cache or DataCache()
    t0 = time.time()
    now_dt = now or dt.datetime.now(dt.timezone.utc)
    now_iso = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(now_dt, str) is False else str(now_dt)
    date_str = date_str or now_dt.strftime("%Y-%m-%d")
    rows = []
    for idx, (fam, settings) in enumerate(selected, 1):
        if rows and time_budget is not None and (time.time() - t0) >= float(time_budget):
            if verbose:
                print("time budget reached after %d settings; stopping chunk" % len(rows), flush=True)
            break
        ts = time.time()
        if evaluator is not None:
            metrics = evaluator(fam["id"], settings)
            fwd = None
        else:
            metrics = evaluate_setting(fam["id"], settings, cache)
            try:
                fwd = forward_metrics_for_setting(fam["id"], settings, cache)
            except Exception:
                fwd = None
        entry = make_entry(fam, settings, metrics, now_iso, date_str, forward_metrics=fwd)
        key = entry["setting_key"]
        ledger.setdefault("tested", {})[key] = entry
        ledger["updated_at"] = now_iso
        rows.append(entry)
        if write:
            save_ledger(ledger, ledger_path)
        if verbose:
            m = entry["metrics"]
            print("[%d/%d] %s %s | %s | n=%s PF=%s net=%s%% avg=$%s DD=%s%% (%.1fs)" % (
                idx, len(selected), fam["id"], settings_text(settings), entry["verdict"],
                m.get("trades"), fmt_num(m.get("profit_factor"), 3),
                fmt_num(m.get("net_return_pct"), 2), fmt_num(m.get("avg_trade_usd"), 2),
                fmt_num(m.get("worst_drawdown_pct"), 2), time.time() - ts), flush=True)
    elapsed = time.time() - t0
    if rows:
        ledger.setdefault("runs", []).append({
            "date": now_iso,
            "run_date": date_str,
            "tested": len(rows),
            "passed": sum(1 for r in rows if r["verdict"] == "PASS"),
            "failed": sum(1 for r in rows if r["verdict"] != "PASS"),
            "families": sorted({r["family"] for r in rows}),
            "setting_keys": [r["setting_key"] for r in rows],
            "limit": limit,
            "elapsed_seconds": round(elapsed, 2),
        })
        ledger["runs"] = ledger["runs"][-50:]
        if write:
            save_ledger(ledger, ledger_path)
    report_rel = "docs/EDGE_HUNT/%s.md" % date_str
    latest = build_latest(registry, ledger, rows, now_iso, date_str, report_rel)
    report_path = os.path.join(report_dir, "%s.md" % date_str)
    report_text = ""
    if write:
        report_path, report_text = write_report(
            rows, ledger, registry, date_str, report_dir=report_dir,
            latest=latest, generated_at=now_iso,
            run_info={"elapsed_seconds": elapsed, "limit": limit})
        write_latest(latest, latest_path, page_latest_path)
    else:
        # Still produce report text for callers/tests without touching disk.
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            _, report_text = write_report(
                rows, ledger, registry, date_str, report_dir=td,
                latest=latest, generated_at=now_iso,
                run_info={"elapsed_seconds": elapsed, "limit": limit})
    return {
        "rows": rows,
        "ledger": ledger,
        "latest": latest,
        "report_path": report_path,
        "report_text": report_text,
        "elapsed_seconds": elapsed,
        "pending_remaining": len(pending) - len(rows),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="EDGE HUNT runner (paper research only)")
    ap.add_argument("--registry", default=REGISTRY_PATH)
    ap.add_argument("--ledger", default=LEDGER_PATH)
    ap.add_argument("--limit", type=int, default=34,
                    help="maximum untested settings in this chunk (default 34)")
    ap.add_argument("--time-budget", type=float, default=240.0,
                    help="soft seconds budget for this run (default 240)")
    ap.add_argument("--date", default=None, help="report date YYYY-MM-DD (default UTC today)")
    ap.add_argument("--report-dir", default=REPORT_DIR)
    ap.add_argument("--latest", default=LATEST_PATH)
    ap.add_argument("--page-latest", default=PAGE_LATEST_PATH)
    args = ap.parse_args(argv)
    res = run_hunt(
        registry_path=args.registry, ledger_path=args.ledger, limit=args.limit,
        time_budget=args.time_budget, date_str=args.date, report_dir=args.report_dir,
        latest_path=args.latest, page_latest_path=args.page_latest)
    print("Report: %s" % res["report_path"], flush=True)
    print("Tested this run: %d; passes: %d; untested settings left: %d" % (
        len(res["rows"]), sum(1 for r in res["rows"] if r["verdict"] == "PASS"),
        res["latest"]["settings_untested"]), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
