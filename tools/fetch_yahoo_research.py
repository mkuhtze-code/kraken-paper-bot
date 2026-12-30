"""Fetch/update daily US stocks and SPY from Yahoo Finance public chart JSON.

Source : https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=10y&interval=1d
         Free, no key. Today's unfinished bar is dropped.
Stocks : NVDA (updated), AAPL, MSFT, AMZN, GOOGL, META (new, 5 liquid names)
Index  : SPY (new, broad S&P 500 ETF used as a market filter)
Output : data/backtest/{SYMBOL}_1440.csv, same shape as NVDA_1440.csv:
         t,o,h,l,c,v with v=0.0 (Yahoo daily chart has no volume in this
         fetch path; the existing file uses the same shape).

Weekday gaps are exchange holidays and are reported, not filled.

Usage: python3 tools/fetch_yahoo_research.py
"""

import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch_history  # noqa: E402
import research_data as rd  # noqa: E402

ROOT = rd.ROOT
OUT_DIR = os.path.join(ROOT, "data", "backtest")
STEP = 86400

STOCKS = {
    "NVDA": ("NVDA", "Nasdaq (NVDA)"),
    "AAPL": ("AAPL", "Nasdaq (AAPL)"),
    "MSFT": ("MSFT", "Nasdaq (MSFT)"),
    "AMZN": ("AMZN", "Nasdaq (AMZN)"),
    "GOOGL": ("GOOGL", "Nasdaq (GOOGL)"),
    "META": ("META", "Nasdaq (META)"),
}
INDEXES = {
    "SPY": ("SPY", "NYSE Arca (SPY, SPDR S&P 500 ETF)"),
}
RNG = "10y"
NY = ZoneInfo("America/New_York")


def fetch_yahoo_daily_closed(ysym, rng, now_ts):
    """Yahoo daily bars up to the latest closed session (includes today after 16:10 ET)."""
    qs = urllib.parse.urlencode({"range": rng, "interval": "1d"})
    url = fetch_history.YAHOO_CHART.format(symbol=urllib.parse.quote(ysym)) + "?" + qs
    req = urllib.request.Request(url, headers={"User-Agent": fetch_history.UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    result = payload["chart"]["result"][0]
    meta = result.get("meta", {})
    stamps = result["timestamp"]
    quote = result["indicators"]["quote"][0]
    offset = int(meta.get("gmtoffset", 0) or 0)
    now_local = dt.datetime.fromtimestamp(now_ts, NY)
    today_local = now_local.date()
    closed_today = today_local.weekday() < 5 and now_local.hour >= 16 and (now_local.hour > 16 or now_local.minute >= 10)
    out = {}
    for i, ts in enumerate(stamps):
        try:
            o, h, l, c = (quote["open"][i], quote["high"][i], quote["low"][i], quote["close"][i])
        except (KeyError, IndexError, TypeError):
            continue
        if None in (o, h, l, c):
            continue
        o, h, l, c = float(o), float(h), float(l), float(c)
        if min(o, h, l, c) <= 0 or h < l:
            continue
        t = int(ts)
        bar_day = dt.datetime.fromtimestamp(t + offset, dt.timezone.utc).date()
        if bar_day > today_local:
            continue
        if bar_day == today_local and not closed_today:
            continue
        out[t] = {"t": t, "o": o, "h": h, "l": l, "c": c, "v": 0.0}
    return [out[t] for t in sorted(out)]


def fetch_one(key, ysym, venue, market, now_ts):
    bars = fetch_yahoo_daily_closed(ysym, RNG, now_ts)
    if not bars:
        raise RuntimeError(f"{key}: Yahoo returned no closed daily bars")
    out_name = f"{key}_1440.csv"
    out_path = os.path.join(OUT_DIR, out_name)
    fetch_history.write_csv(out_path, bars)
    timestamps = [b["t"] for b in bars]
    entry = rd.entry_for_csv(
        out_name, timestamps, STEP, "daily_weekday",
        market=market, symbol=key, timeframe="1d",
        source="Yahoo Finance public chart JSON, daily",
        source_url=f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?range={RNG}&interval=1d",
        venue=venue, range=RNG,
        columns=["t", "o", "h", "l", "c", "v"],
        volume_note="Yahoo daily chart path sets v=0.0, matching the existing NVDA_1440.csv shape.",
        gaps_note="Weekday gaps are exchange holidays; they are reported and left unfilled.",
    )
    rd.update_manifest_entry(out_name, entry)
    rep = rd.gap_report(timestamps, STEP, "daily_weekday")
    print(f"{out_name}: bars={rep['bars']} gaps={rep['gaps']} missing={rep['missing_bars']} "
          f"{rd.fmt(rep['first'])} -> {rd.fmt(rep['last'])} UTC")
    return entry


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    now_ts = int(time.time())
    for key, (ysym, venue) in STOCKS.items():
        fetch_one(key, ysym, venue, "stock", now_ts)
    for key, (ysym, venue) in INDEXES.items():
        fetch_one(key, ysym, venue, "index", now_ts)
    # Keep the legacy sources.json yahoo section in step with the updated files.
    legacy_path = os.path.join(OUT_DIR, "sources.json")
    old = fetch_history.load_json(legacy_path)
    if isinstance(old, dict):
        yahoo = old.setdefault("yahoo", {})
        manifest = rd.load_manifest()
        for key in list(STOCKS) + list(INDEXES):
            entry = manifest.get("files", {}).get(f"{key}_1440.csv")
            if not entry:
                continue
            ysym, venue = (STOCKS.get(key) or INDEXES.get(key))
            yahoo[key] = {
                "symbol": ysym, "range": RNG, "venue": venue,
                "candles_1d": entry["bars"],
                "start_utc": entry["range_start_utc"],
                "end_utc": entry["range_end_utc"],
            }
        with open(legacy_path, "w", encoding="utf-8") as fh:
            json.dump(old, fh, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
