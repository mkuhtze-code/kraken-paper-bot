"""Gate V2: the pass test used from now on for slow and price-action rules.

The old gate code is kept in the research scripts and docs for history. This
module is the single new test. It uses only the sealed unseen block result.

A rule passes when ALL of these hold on the sealed unseen block:
  * at least 30 pooled trades across all symbols the rule was tested on,
  * trades came from at least 2 different symbols,
  * profit factor above 1.2,
  * net return above 0 after fees and slippage,
  * average trade above 0,
  * worst single-wallet drawdown under 25% of the account.

There is no median-trade condition for trend and price-action rules. The
median trade is kept in reports as a shape readout, not as a pass condition.

The test has no aggressiveness argument. Conservative, balanced and aggressive
levels change position size only; the thresholds below never change with the
risk level.
"""

MIN_POOLED_TRADES = 30
MIN_SYMBOLS_WITH_TRADES = 2
MIN_PROFIT_FACTOR = 1.2
MIN_NET_RETURN_PCT = 0.0
MIN_AVG_TRADE_USD = 0.0
MAX_WORST_DRAWDOWN_PCT = 25.0

# Fresh forward-only block. It is never used for tuning or selection.
FORWARD_START_TS = 1796083200  # 2026-12-01T00:00:00Z
FORWARD_START_ISO = "2026-12-01T00:00:00Z"
FORWARD_MIN_TRADES = 30
FORWARD_PENDING_LABEL = "sealed-block pass, forward test pending"
FORWARD_PROMOTED_LABEL = "PROMOTED"
FORWARD_FAILED_LABEL = "sealed-block pass, forward test failed"

THRESHOLDS = {
    "min_pooled_trades": MIN_POOLED_TRADES,
    "min_symbols_with_trades": MIN_SYMBOLS_WITH_TRADES,
    "min_profit_factor": MIN_PROFIT_FACTOR,
    "min_net_return_pct": MIN_NET_RETURN_PCT,
    "min_avg_trade_usd": MIN_AVG_TRADE_USD,
    "max_worst_drawdown_pct": MAX_WORST_DRAWDOWN_PCT,
}

# Labels only. They are not inputs to the pass test.
RISK_LEVELS = ("conservative", "balanced", "aggressive")


def _num(value):
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    if x != x:
        return None
    return x


def _evaluate_sealed(metrics):
    """Gate V2 thresholds on one metrics block (sealed or forward)."""
    trades = int(metrics.get("trades") or 0)
    sym = metrics.get("symbols_with_trades")
    if isinstance(sym, (list, tuple, set)):
        symbols = len(set(sym))
    else:
        symbols = int(sym or 0)
    pf = _num(metrics.get("profit_factor"))
    net = _num(metrics.get("net_return_pct"))
    avg = _num(metrics.get("avg_trade_usd"))
    dd = _num(metrics.get("worst_drawdown_pct"))

    checks = {
        "min_pooled_trades": trades >= MIN_POOLED_TRADES,
        "min_symbols_with_trades": symbols >= MIN_SYMBOLS_WITH_TRADES,
        "profit_factor_above_1_2": pf is not None and pf > MIN_PROFIT_FACTOR,
        "net_return_above_0": net is not None and net > MIN_NET_RETURN_PCT,
        "avg_trade_above_0": avg is not None and avg > MIN_AVG_TRADE_USD,
        "worst_drawdown_under_25": dd is not None and dd < MAX_WORST_DRAWDOWN_PCT,
    }
    reasons = []
    if not checks["min_pooled_trades"]:
        reasons.append(f"fewer than {MIN_POOLED_TRADES} pooled trades ({trades})")
    if not checks["min_symbols_with_trades"]:
        reasons.append(f"fewer than {MIN_SYMBOLS_WITH_TRADES} symbols with trades ({symbols})")
    if not checks["profit_factor_above_1_2"]:
        reasons.append(f"profit factor is not above {MIN_PROFIT_FACTOR:g} ({pf})")
    if not checks["net_return_above_0"]:
        reasons.append(f"net return is not above 0 ({net})")
    if not checks["avg_trade_above_0"]:
        reasons.append(f"average trade is not above 0 ({avg})")
    if not checks["worst_drawdown_under_25"]:
        reasons.append(f"worst drawdown is not under {MAX_WORST_DRAWDOWN_PCT:g}% ({dd})")
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "reasons": reasons,
        "median_trade_usd": metrics.get("median_trade_usd"),
        "median_note": "readout only; does not decide the pass",
        "thresholds": dict(THRESHOLDS),
    }


def evaluate_forward(forward_metrics):
    """Forward-block promotion check. Thresholds are Gate V2, unchanged.

    A sealed-block pass is PROMOTED only when it holds on the forward block
    (2026-12-01 onward) with at least 30 forward trades. Paper live results may
    be counted in the forward metrics. With fewer than 30 trades the status is
    pending and the pass keeps its sealed label plus the pending label.
    """
    out = {
        "forward_start": FORWARD_START_ISO,
        "min_forward_trades": FORWARD_MIN_TRADES,
        "enabled": True,
        "checked": False,
        "status": "pending",
        "promoted": False,
        "label": FORWARD_PENDING_LABEL,
        "trades": 0,
        "checks": {},
        "reasons": ["fewer than %d forward trades (0)" % FORWARD_MIN_TRADES],
    }
    if not forward_metrics:
        return out
    trades = int(forward_metrics.get("trades") or 0)
    out["trades"] = trades
    out["symbols_with_trades"] = forward_metrics.get("symbols_with_trades")
    out["profit_factor"] = forward_metrics.get("profit_factor")
    out["net_return_pct"] = forward_metrics.get("net_return_pct")
    out["avg_trade_usd"] = forward_metrics.get("avg_trade_usd")
    out["worst_drawdown_pct"] = forward_metrics.get("worst_drawdown_pct")
    out["sources"] = forward_metrics.get("sources")
    if trades < FORWARD_MIN_TRADES:
        out["reasons"] = ["fewer than %d forward trades (%d)" % (FORWARD_MIN_TRADES, trades)]
        return out
    out["checked"] = True
    res = _evaluate_sealed(forward_metrics)
    out["checks"] = res["checks"]
    if res["passed"]:
        out["status"] = "promoted"
        out["promoted"] = True
        out["label"] = FORWARD_PROMOTED_LABEL
        out["reasons"] = []
    else:
        out["status"] = "failed"
        out["promoted"] = False
        out["label"] = FORWARD_FAILED_LABEL
        out["reasons"] = res["reasons"]
    return out


def evaluate(metrics):
    """Judge one sealed unseen result with Gate V2.

    metrics needs: trades (int), symbols_with_trades (int or list), profit_factor,
    net_return_pct, avg_trade_usd, worst_drawdown_pct. median_trade_usd is
    accepted and reported but never used for the pass decision.
    Optional metrics["forward"] holds the forward-block metrics (research plus
    paper live trades) for the promotion check. It never changes "passed".
    """
    res = _evaluate_sealed(metrics)
    ft = evaluate_forward(metrics.get("forward"))
    res["forward_test"] = ft
    if res["passed"]:
        res["promotion"] = ft["label"]
    else:
        res["promotion"] = "not promoted"
    return res


def passes(metrics):
    """True only when every Gate V2 condition holds on the sealed result."""
    return evaluate(metrics)["passed"]
