"""Backtest the CURRENT strategy rules on real candles, fees and slippage included.

The simulation lives in tools/research.py (one simulator for research and for
this report). It uses:
  * Coinbase Exchange 4h candles for BTC/USD and ETH/USD (data/backtest/*.csv),
    built by tools/fetch_history.py; 2016-06-01 to 2026-12-29 UTC
  * taker fee 0.40% on every fill, slippage 0.05% on every fill, against us
  * one shared $10,000 account, both pairs, long only, risk 1% at the stop
  * signal at a 4h close -> buy at that close + slippage; inside a candle the
    stop is checked before the trend-break rule; a candle that opens below the
    stop fills at the open; open positions at the end close at the last close
  * no 25% drawdown halt here: that live kill switch needs an owner reset and
    would stop a 10-year test for good. It is reported separately in the README.

Usage:
  python backtest.py            full range 2016-06-01 .. 2026-12-29 (default)
  python backtest.py --split    development part and held-out part separately
  python backtest.py --settings-json '{"entry_ma": 50}' --out data/backtest/requests/demo.json

Writes data/backtest/results.json (default run). Custom settings are
backtest-only; they never change a live bot, fee, risk or leverage setting.
"""

import argparse
import json
import os
import stat
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import research  # noqa: E402
from config import RULES_NAME, RULES_VERSION, SLIPPAGE, STARTING_BALANCE, TAKER_FEE  # noqa: E402

DATA_DIR = os.path.join(ROOT, "data", "backtest")
PAIRS = research.PAIRS

# The rules the bot runs today (kept in step with strategy.py; tests check this).
CHOSEN = {"name": "chosen_v2_slow_filter", "entry_ma": 100, "breakout": 55, "slope_lb": 5,
          "stop_mode": "pct", "stop_value": 0.05, "exit_ma": 100}

# Backtest-only rule overrides accepted by the backtest workflow / MCP tool.
# Fees, risk rules, leverage and live bot fields are deliberately NOT here.
SETTING_KEYS = ("entry_ma", "exit_ma", "breakout", "slope_lb", "stop_mode", "stop_value", "regime", "timeframe")


def parse_settings(raw):
    """Validate optional backtest-only rule overrides. Returns a fresh settings dict.

    Unknown keys (including fee, risk and leverage keys) are rejected with a clear
    error, never ignored. The live CHOSEN dict is never mutated.
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raw = "{}"
    if isinstance(raw, str):
        try:
            overrides = json.loads(raw)
        except ValueError as exc:
            raise ValueError(f"settings must be valid JSON: {exc}") from exc
    else:
        overrides = raw
    if not isinstance(overrides, dict):
        raise ValueError("settings must be a JSON object (for example {})")
    unknown = sorted(set(overrides) - set(SETTING_KEYS))
    if unknown:
        raise ValueError("unknown setting(s) " + ", ".join(repr(k) for k in unknown)
                         + ". Allowed settings: " + ", ".join(SETTING_KEYS)
                         + ". Fees, risk rules, leverage and live bot fields cannot be set here.")

    def whole(key, low, high):
        value = overrides[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < low or value > high:
            raise ValueError(f"{key} must be a whole number from {low} to {high}")
        return value

    settings = dict(CHOSEN)
    if not overrides:
        return settings
    settings["name"] = "request_custom"
    if "entry_ma" in overrides:
        settings["entry_ma"] = whole("entry_ma", 20, 200)
    if "exit_ma" in overrides:
        settings["exit_ma"] = whole("exit_ma", 20, 200)
    if "breakout" in overrides:
        settings["breakout"] = whole("breakout", 5, 120)
    if "slope_lb" in overrides:
        settings["slope_lb"] = whole("slope_lb", 1, 20)
    if "stop_mode" in overrides:
        if overrides["stop_mode"] not in ("pct", "atr"):
            raise ValueError("stop_mode must be 'pct' or 'atr'")
        settings["stop_mode"] = overrides["stop_mode"]
    if "stop_value" in overrides:
        value = overrides["stop_value"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value <= 0:
            raise ValueError("stop_value must be a number greater than 0")
        value = float(value)
        if settings["stop_mode"] == "pct" and value > 0.5:
            raise ValueError("stop_value for stop_mode 'pct' must be at most 0.5 (50%)")
        if settings["stop_mode"] == "atr" and value > 20:
            raise ValueError("stop_value for stop_mode 'atr' must be at most 20")
        settings["stop_value"] = value
    if "regime" in overrides:
        if not isinstance(overrides["regime"], bool):
            raise ValueError("regime must be true or false")
        settings["regime"] = overrides["regime"]
    if "timeframe" in overrides:
        tf = overrides["timeframe"]
        if tf not in ("4h", "1d"):
            raise ValueError("timeframe must be '4h' or '1d' for a backtest")
        settings["timeframe"] = tf
        settings["bar_seconds"] = 86400 if tf == "1d" else 4 * 3600
    return settings


def _iso(ts):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts))


def _summary(res, bh, label, start, end):
    return {
        "label": label, "start_utc": _iso(start), "end_utc": _iso(end),
        "trades": res["trades"], "wins": res["wins"], "losses": res["trades"] - res["wins"],
        "win_rate_pct": res["win_rate"], "total_return_pct": res["return_pct"], "cagr_pct": res["cagr_pct"],
        "max_drawdown_pct": res["max_dd"], "fees_paid": res["fees"], "profit_factor": res["profit_factor"],
        "exposure_pct": res["exposure"], "exit_kinds": res["exit_kinds"],
        "final_equity": res["equity"], "buy_and_hold_pct": bh,
    }


def _print_summary(s, benches, bh):
    print("=" * 84)
    print(f"BACKTEST  {s['label']}   {s['start_utc']} -> {s['end_utc']}")
    print("=" * 84)
    print(f"Rules: {RULES_NAME}")
    print(f"Fees: {TAKER_FEE * 100:.2f}% taker per fill   Slippage: {SLIPPAGE * 100:.2f}% per fill   Start: ${STARTING_BALANCE:,.2f}")
    print("-" * 84)
    wr = f"{s['win_rate_pct']:.1f}%" if s["win_rate_pct"] is not None else "n/a"
    pf = f"{s['profit_factor']:.2f}" if s["profit_factor"] is not None else "n/a"
    print(f"Trades:          {s['trades']}  (wins {s['wins']}, losses {s['losses']}; exit kinds {s['exit_kinds']})")
    print(f"Win rate:        {wr}")
    print(f"Total return:    {s['total_return_pct']:+.2f}%   (CAGR {s['cagr_pct']:+.2f}%)   End equity ${s['final_equity']:,.2f}")
    print(f"Max drawdown:    {s['max_drawdown_pct']:.2f}%")
    print(f"Fees paid:       ${s['fees_paid']:,.2f}")
    print(f"Profit factor:   {pf}   Time in market: {s['exposure_pct']:.0f}%")
    print("-" * 84)
    for b in benches:
        print(f"{b['name']:<26} trades {b['trades']:>3}   return {b['return_pct']:+8.2f}%   maxDD {b['max_dd']:5.2f}%   fees ${b['fees']:,.0f}   (same dates)")
    print(f"Buy and hold (half BTC, half ETH, same dates): BTC {bh['BTCUSD']:+.2f}%  ETH {bh['ETHUSD']:+.2f}%  average {bh['avg']:+.2f}%")
    print("=" * 84)


def run(data, start, end, label):
    res = research.evaluate(CHOSEN["name"], CHOSEN, data, start, end)
    bh = research.buy_and_hold(data, start, end)
    b1 = research.benchmark_regime_daily(data, start, end, pairs=("BTCUSD",))
    b1["name"] = "hold BTC above 200d avg"
    b2 = research.benchmark_regime_daily(data, start, end, pairs=("BTCUSD", "ETHUSD"))
    b2["name"] = "hold BTC+ETH above 200d avg"
    s = _summary(res, bh, label, start, end)
    _print_summary(s, [b1, b2], bh)
    return res, s, [b1, b2], bh


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", action="store_true", help="print development and held-out parts separately")
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--settings-json", default="{}", help="JSON object of backtest-only rule overrides")
    ap.add_argument("--out", default=None, help="output JSON path (default data/backtest/results.json)")
    args = ap.parse_args(argv)
    try:
        settings = parse_settings(args.settings_json)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    custom = bool(json.loads(args.settings_json) if isinstance(args.settings_json, str) and args.settings_json.strip() else {})

    data = research.build_data()
    research.prepare_regime(data)
    out = {"rules_version": RULES_VERSION, "rules_name": RULES_NAME, "strategy": settings,
           "fee": TAKER_FEE, "slippage": SLIPPAGE, "note": "Coinbase Exchange candles; past results are not a forecast. Paper only."}
    if custom:
        out["request"] = {"settings": json.loads(args.settings_json), "split": bool(args.split),
                          "backtest_only": True, "note": "Custom backtest settings only; no live bot, fee, risk or leverage setting changed."}

    if args.split:
        _, dev_s, _, _ = run(data, research.START, research.HOLDOUT_START - 1, "DEV (selection part)")
        _, hold_s, _, _ = run(data, research.HOLDOUT_START, research.END, "HOLDOUT (final test)")
        out["dev"] = dev_s
        out["holdout"] = hold_s
    else:
        label = "CUSTOM FULL RANGE 2016-06-01 .. 2026-12-29" if custom else "FULL RANGE 2016-06-01 .. 2026-12-29"
        res, s, benches, bh = run(data, research.START, research.END, label)
        out["data"] = {"pairs": PAIRS, "candles": {p: len([b for b in data["bars"][p] if research.START <= b["t"] <= research.END]) for p in PAIRS},
                       "start_utc": _iso(research.START), "end_utc": _iso(research.END), "source": "Coinbase Exchange public candles (resampled to 4h UTC)"}
        out["full"] = s
        out["trade_list"] = res["trade_list"]
        out["benchmarks"] = [{"name": b["name"], "trades": b["trades"], "return_pct": b["return_pct"], "max_drawdown_pct": b["max_dd"], "fees": b["fees"]} for b in benches]

    if not args.no_write:
        path = args.out or os.path.join(DATA_DIR, "results.json")
        if not os.path.isabs(path):
            path = os.path.join(ROOT, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(out, fh, indent=1)
        print(f"Saved {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
