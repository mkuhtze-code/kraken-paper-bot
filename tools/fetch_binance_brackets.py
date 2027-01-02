#!/usr/bin/env python3
"""Fetch Binance USD-M futures leverage brackets and write data/binance_brackets.json.

Usage:
  python3 tools/fetch_binance_brackets.py             # the 14 pairs in data/binance_brackets.json (or default list)
  python3 tools/fetch_binance_brackets.py --all       # every symbol Binance returns
  python3 tools/fetch_binance_brackets.py --symbols BTCUSDT,ETHUSDT

The file is source data for brackets.py and docs/loss-calculator.js. PAPER ONLY.
"""
import argparse
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "binance_brackets.json")
URL = "https://www.binance.com/bapi/futures/v1/friendly/future/common/brackets"
DEFAULT_SYMBOLS = [
    "TRXUSDT", "DOTUSDT", "ETHUSDT", "BCHUSDT", "LTCUSDT", "XRPUSDT", "LINKUSDT",
    "BTCUSDT", "SOLUSDT", "AVAXUSDT", "MATICUSDT", "BNBUSDT", "DOGEUSDT", "ADAUSDT",
]
KEEP = ("symbol", "updateTime", "notionalLimit", "riskBrackets")
KEY_RB = ("bracketSeq", "bracketNotionalFloor", "bracketNotionalCap",
          "bracketMaintenanceMarginRate", "cumFastMaintenanceAmount",
          "minOpenPosLeverage", "maxOpenPosLeverage")


def fetch(url=URL, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (paper-bot)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    if raw.get("code") not in (None, "000000"):
        raise RuntimeError("Binance brackets error: %s" % raw.get("message"))
    data = raw.get("data") or {}
    return data.get("brackets") or []


def clean(entry):
    out = {k: entry.get(k) for k in KEEP}
    out["riskBrackets"] = [{k: b.get(k) for k in KEY_RB} for b in (entry.get("riskBrackets") or [])]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Refresh Binance USD-M leverage brackets")
    ap.add_argument("--all", action="store_true", help="save every symbol Binance returns")
    ap.add_argument("--symbols", default="", help="comma-separated symbols (default: the 14 used pairs)")
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args(argv)
    rows = fetch()
    by = {str(x.get("symbol", "")).upper(): x for x in rows}
    if args.all:
        wanted = sorted(by)
    else:
        wanted = [s.strip().upper() for s in args.symbols.split(",") if s.strip()] or DEFAULT_SYMBOLS
    missing = [s for s in wanted if s not in by]
    if missing:
        print("Missing symbols on Binance: " + ", ".join(missing), file=sys.stderr)
    doc = {
        "note": ("Binance USD-M futures leverage brackets (source: %s). "
                 "Refresh with tools/fetch_binance_brackets.py. PAPER ONLY." % URL),
        "source": URL,
        "brackets": [clean(by[s]) for s in wanted if s in by],
    }
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    print("Wrote %d symbols to %s" % (len(doc["brackets"]), args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
