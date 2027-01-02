"""Manual paper trade CLI (called by the dashboard through manual-trade.yml).

    python3 tools/manual_trade.py preview <bot_id> --side buy --risk-pct 1 --stop 60000
    python3 tools/manual_trade.py buy <bot_id> --pair BTC/USD --risk-pct 1 --stop 60000 --target 70000
    python3 tools/manual_trade.py sell <bot_id> --notional 500 --stop 70000
    python3 tools/manual_trade.py close <bot_id>

PAPER ONLY. It sizes with the same shared calculator as the bots, writes the
manual position/trade into data/bots/<id>/state.json, refreshes
docs/data/dashboard.json, and writes data/bots/<id>/manual_result.json.
"""

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import manual_trade as manual_module  # noqa: E402
import registry as registry_module  # noqa: E402
import runner  # noqa: E402


def _num(value):
    if value is None or str(value).strip() == "":
        return None
    return float(value)


def _preview(bot_id, args, paths):
    reg = registry_module.load_registry(paths.registry)
    bot = next((b for b in reg["bots"] if b["id"] == bot_id), None)
    if bot is None:
        raise SystemExit("unknown bot id %r" % (bot_id,))
    now = runner.utcnow()
    state = runner.load_state(paths.bot_state(bot_id), runner.iso(now), bot["wallet"])
    side = {"buy": "long", "sell": "short"}.get(str(args.side or "buy").lower(), args.side)
    return manual_module.calculate_manual_trade(
        bot, state, paths, side, pair=args.pair, risk_pct=_num(args.risk_pct),
        notional=_num(args.notional), stop=_num(args.stop), target=_num(args.target),
        price=_num(args.price), now=now)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Manual paper trade on one bot")
    parser.add_argument("action", choices=["preview", "buy", "sell", "close"])
    parser.add_argument("bot_id")
    parser.add_argument("--pair")
    parser.add_argument("--risk-pct", dest="risk_pct")
    parser.add_argument("--notional")
    parser.add_argument("--stop")
    parser.add_argument("--target")
    parser.add_argument("--price")
    parser.add_argument("--side")
    parser.add_argument("--trigger", default="manual")
    args = parser.parse_args(argv)
    paths = runner.Paths()
    if args.action == "preview":
        result = _preview(args.bot_id, args, paths)
    elif args.action in ("buy", "sell"):
        result = manual_module.open_manual_trade(
            args.bot_id, "long" if args.action == "buy" else "short",
            pair=args.pair, risk_pct=_num(args.risk_pct), notional=_num(args.notional),
            stop=_num(args.stop), target=_num(args.target), price=_num(args.price), paths=paths)
    else:
        result = manual_module.close_manual_trade(
            args.bot_id, price=_num(args.price), paths=paths, trigger=args.trigger)
    try:
        if result.get("ok"):
            import notify
            reg = registry_module.load_registry(paths.registry)
            bot = next((b for b in reg["bots"] if b["id"] == args.bot_id), None) or {}
            name = bot.get("name") or args.bot_id
            if args.action in ("buy", "sell"):
                msg = notify.format_entry(name, result.get("pair", "?"), result.get("side", "long"),
                                          qty=result.get("qty"), price=result.get("entry_price"),
                                          notional=result.get("notional"))
            else:
                msg = notify.format_close(name, result.get("pair", "?"), result.get("side", "long"),
                                          result.get("pnl", 0.0), "manual", price=result.get("exit_price"))
            notify.send(msg, store=paths.alert_store)
    except Exception:
        pass
    print(json.dumps(result, indent=1, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
