"""Server-side tools for one bot: its own backtest and calculator check.

Run by the owner from the dashboard / bot page (GitHub workflow bot-tools.yml)
or by a bot's own scheduled job. PAPER ONLY: reads cached candles and the bot's
state, writes data/bots/<id>/backtest.json or calculator_check.json. It never
places an order and never changes a bot's wallet or open positions.

    python3 tools/bot_tools.py backtest <bot_id>
    python3 tools/bot_tools.py check <bot_id>
    python3 tools/bot_tools.py both <bot_id>
"""

import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bt_engine  # noqa: E402
import pool as pool_module  # noqa: E402
import registry as registry_module  # noqa: E402
import runner  # noqa: E402

INDEX_PATH = os.path.join(ROOT, "docs", "data", "backtest", "index.json")
SERIES_DIR = os.path.join(ROOT, "docs", "data", "backtest")


def _load_index():
    with open(INDEX_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _instrument(index, bot):
    for inst in index.get("instruments", []):
        if inst.get("bot_id") == bot["id"] or inst.get("id") == bot["id"]:
            return inst
    # Fallback: match first symbol and timeframe.
    sym = (bot.get("symbols") or [None])[0]
    tf = bot.get("timeframe")
    for inst in index.get("instruments", []):
        if sym in (inst.get("symbols") or []) and (not tf or inst.get("timeframe") == tf):
            return inst
    return None


def _stats_summary(res):
    st = dict(res.get("stats") or {})
    # Keep the stored file small and phone-friendly.
    for key in ("biggest_wins", "biggest_losses", "buy_hold_by_symbol"):
        st.pop(key, None)
    return st


def _write_json(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def run_backtest(bot_id, paths=None):
    paths = paths or runner.Paths()
    reg = registry_module.load_registry(paths.registry)
    bot = next((b for b in reg["bots"] if b["id"] == bot_id), None)
    if bot is None:
        raise SystemExit("unknown bot id %r" % (bot_id,))
    index = _load_index()
    inst = _instrument(index, bot)
    if inst is None:
        raise SystemExit("no cached backtest instrument for bot %r" % (bot_id,))
    series_ids = inst.get("series") or []
    series = []
    for sid in series_ids:
        path = os.path.join(SERIES_DIR, sid + ".json")
        if os.path.exists(path):
            series.append(bt_engine.decode_file(path))
    if not series:
        raise SystemExit("no cached candles for bot %r" % (bot_id,))

    params = dict(inst.get("default_settings") or {})
    pool_doc = pool_module.load_pool(paths.pool)
    pool_member = pool_module.is_pool_member(bot) and pool_doc is not None
    if pool_member:
        summ = pool_module.summary(pool_doc)
        slice_amt = float(summ["allocations"].get(bot_id, 0.0))
    else:
        slice_amt = float(bot.get("wallet", params.get("starting_balance", 10000.0)))
    params["starting_balance"] = slice_amt
    lev = float(bot.get("leverage", 1.0) or 1.0)
    params["leverage"] = lev
    params["leverage_max"] = float(bot.get("leverage_max", lev) or lev)

    splits = index.get("splits") or {}
    start = splits.get("dev_start") or 0
    holdout_start = splits.get("holdout_start") or start
    end = splits.get("holdout_end") or 10 ** 12
    is_orb = str(params.get("strategy") or "").lower() == "orb"
    if is_orb:
        full = bt_engine.simulate_orb(series, params, start, end)
        hold = bt_engine.simulate_orb(series, params, holdout_start, end)
    else:
        full = bt_engine.simulate(series, params, start, end)
        hold = bt_engine.simulate(series, params, holdout_start, end)

    now = dt.datetime.now(dt.timezone.utc)
    doc = {
        "format": "bot-backtest-1",
        "paper_only": True,
        "bot_id": bot_id,
        "bot_name": bot.get("name", bot_id),
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "starting_balance": slice_amt,
        "pool_slice": slice_amt if pool_member else None,
        "pool_member": pool_member,
        "instrument_id": inst.get("id"),
        "symbols": inst.get("symbols") or bot.get("symbols") or [],
        "series": series_ids,
        "params": full.get("params") or params,
        "stats": _stats_summary(full),
        "holdout": {
            "start_ts": holdout_start,
            "end_ts": end,
            "stats": _stats_summary(hold),
        },
        "trades": (full.get("trades") or [])[:30],
        "note": ("Same engine, maths and cost model as the live bots and the backtest page. "
                 "Unseen-data gate and the 1% risk cap are unchanged. Paper only."),
    }
    out_path = os.path.join(paths.bot_dir(bot_id), "backtest.json")
    _write_json(out_path, doc)
    return doc


def run_check(bot_id, paths=None):
    paths = paths or runner.Paths()
    reg = registry_module.load_registry(paths.registry)
    bot = next((b for b in reg["bots"] if b["id"] == bot_id), None)
    if bot is None:
        raise SystemExit("unknown bot id %r" % (bot_id,))
    now = dt.datetime.now(dt.timezone.utc)
    snap = runner.bot_snapshot(dict(bot), paths, now)
    check = snap.get("calculator_check") or snap.get("calculator")
    doc = {
        "format": "bot-calculator-check-1",
        "paper_only": True,
        "bot_id": bot_id,
        "bot_name": bot.get("name", bot_id),
        "generated_at": now.isoformat().replace("+00:00", "Z"),
        "pool_slice": snap.get("pool_slice"),
        "equity": snap.get("equity"),
        "calculator_check": check,
        "brackets": snap.get("brackets") or [],
        "note": "Shared ledger.calc_trade with this bot's pool slice, risk, entry, stop, pair and leverage.",
    }
    out_path = os.path.join(paths.bot_dir(bot_id), "calculator_check.json")
    _write_json(out_path, doc)
    return doc


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2:
        print("usage: python3 tools/bot_tools.py backtest|check|both <bot_id>", file=sys.stderr)
        return 2
    action, bot_id = argv[0].lower(), argv[1]
    if action in ("backtest", "both"):
        doc = run_backtest(bot_id)
        print("backtest %s: trades=%s return=%.2f%% holdout=%.2f%%" % (
            bot_id, doc["stats"].get("trades"),
            float(doc["stats"].get("total_return_pct") or 0.0),
            float((doc.get("holdout") or {}).get("stats", {}).get("total_return_pct") or 0.0)))
    if action in ("check", "both"):
        doc = run_check(bot_id)
        c = doc.get("calculator_check") or {}
        print("check %s: pair=%s skip=%s effective_cap=%s" % (
            bot_id, c.get("pair"), c.get("skip"), c.get("effective_leverage_cap")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
