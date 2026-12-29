"""Build the backtest data files from Coinbase Exchange public candles.

Why Coinbase: Kraken's public OHLC endpoint only returns the last 720 candles
(120 days at 4h), and Kraken's full archive is a 7.3 GB download. Coinbase's
public candle endpoint pages back to 2015, needs no key, and gives BTC-USD,
ETH-USD and XRP-USD hourly candles. We resample them to 4-hour and daily UTC
candles.

Venue note: these are Coinbase Exchange prices, not Kraken prices. The live
bot trades (paper) on Kraken data. Both are USD spot markets; prices track
each other closely, but they are not identical.

Source : GET https://api.exchange.coinbase.com/products/{PAIR}/candles
         granularity=3600 (1 hour), 300 candles per request, paginated forward.
Range  : 2016-06-01 00:00 UTC to the newest fully closed hour (ETH-USD has no
         Coinbase data before 2016-05-17, so both pairs start at the same date).
         XRP-USD starts 2019-02-01 (its Coinbase listing is 2019-02-26).
Output : data/backtest/{BTCUSD,ETHUSD,XRPUSD}_240.csv  (4h candles, full range)
         data/backtest/{BTCUSD,ETHUSD,XRPUSD}_1440.csv (daily candles, full range)
         data/backtest/{BTCUSD,ETHUSD,XRPUSD}_60.csv   (1h candles, last 2 years)
         data/backtest/XRPUSD_15.csv                   (15m candles, last 12 months)
         columns: t,o,h,l,c,v  (UTC epoch seconds)
         data/backtest/sources.json

Fast timeframes for the backtest page: 10 years of 15m candles is too big
for a phone page, so 15m history is the last 12 months (BTC, ETH and XRP; the
fast demo bot's symbol) and 1h history is the last 2 years (BTC, ETH, XRP).
The page prints that range above every result. 4h and daily history keep the
full range.

Stocks and forex (for the backtest page): daily candles from Yahoo Finance
public chart JSON (no key), range 10y, interval 1d, today's unfinished bar
dropped. Output data/backtest/NVDA_1440.csv and data/backtest/EURUSD_1440.csv
(NVDA = stock, EURUSD = EUR/USD).

Usage: python tools/fetch_history.py
"""

import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "data", "backtest")
BASE = "https://api.exchange.coinbase.com/products/{product}/candles"
# pair key -> (Coinbase product, first hour to fetch). XRP-USD starts 2019-02-01.
PRODUCTS = {
    "BTCUSD": ("BTC-USD", 1464739200),  # 2016-06-01 00:00 UTC
    "ETHUSD": ("ETH-USD", 1464739200),
    "XRPUSD": ("XRP-USD", 1548979200),  # 2019-02-01 00:00 UTC
}
START = 1464739200  # 2016-06-01 00:00:00 UTC
UA = "kraken-paper-bot-backtest/1.2 (public data; research)"
PAGE = 300  # max candles per request
STEP = 3600
# Windows for the fast-timeframe files the backtest page loads (see docstring).
HOURLY_WINDOW_YEARS = 2       # 1h candles: last 2 years for BTC, ETH and XRP
FIFTEEN_MIN_WINDOW_DAYS = 365  # 15m candles: last 12 months for BTC, ETH and XRP
FIFTEEN_MIN_PRODUCTS = {  # key -> (Coinbase product, first hour)
    "BTCUSD": ("BTC-USD", 1464739200),
    "ETHUSD": ("ETH-USD", 1464739200),
    "XRPUSD": ("XRP-USD", 1548979200),
}

# Stocks and forex daily candles: key -> (Yahoo symbol, range, venue label).
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
YAHOO_PRODUCTS = {
    "NVDA": ("NVDA", "10y", "Nasdaq (NVDA)"),
    "EURUSD": ("EURUSD=X", "10y", "EUR/USD spot (Yahoo Finance)"),
}


def _get(url, timeout=30, retries=6):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code == 429:  # rate limited: wait longer
                time.sleep(2.0 * (attempt + 1))
                continue
            time.sleep(1.0 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001 - keep retrying bad responses
            last = exc
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"Coinbase request failed after retries: {url} ({last})")


def fetch_candles(product, start_ts, end_ts, granularity, step, page=PAGE):
    """Candles [t, low, high, open, close, volume] from start to end. Returns (rows by t, requests)."""
    rows = {}
    cursor = start_ts
    requests = 0
    while cursor < end_ts:
        end = min(cursor + page * step, end_ts)
        qs = urllib.parse.urlencode({"granularity": granularity, "start": cursor, "end": end})
        data = _get(BASE.format(product=product) + "?" + qs)
        requests += 1
        if not isinstance(data, list):
            raise RuntimeError(f"unexpected Coinbase response for {product}: {str(data)[:200]}")
        for r in data:
            t = int(r[0])
            if not (cursor <= t < end):
                continue
            o, h, l, c, v = float(r[3]), float(r[2]), float(r[1]), float(r[4]), float(r[5])
            if min(o, h, l, c) <= 0 or h < l:
                continue
            rows[t] = {"t": t, "o": o, "h": h, "l": l, "c": c, "v": v}
        cursor = end
        time.sleep(0.12)
    return rows, requests


def fetch_hourly(product, start_ts, end_ts):
    """Hourly candles from start to end (oldest first)."""
    return fetch_candles(product, start_ts, end_ts, 3600, STEP)


def resample(hourly, size_seconds, min_hours):
    """Group hourly candles into UTC buckets. Buckets with too few hours are skipped."""
    buckets = {}
    for t, b in sorted(hourly.items()):
        key = (t // size_seconds) * size_seconds
        buckets.setdefault(key, []).append(b)
    out, skipped = [], 0
    for key in sorted(buckets):
        bars = buckets[key]
        if len(bars) < min_hours:
            skipped += 1
            continue
        out.append({
            "t": key,
            "o": bars[0]["o"],
            "h": max(b["h"] for b in bars),
            "l": min(b["l"] for b in bars),
            "c": bars[-1]["c"],
            "v": sum(b["v"] for b in bars),
            "hours": len(bars),
        })
    return out, skipped


def fetch_yahoo_daily(ysym, rng, now_ts):
    """Closed daily candles from Yahoo Finance chart JSON (today's bar dropped)."""
    qs = urllib.parse.urlencode({"range": rng, "interval": "1d"})
    url = YAHOO_CHART.format(symbol=urllib.parse.quote(ysym)) + "?" + qs
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    result = payload["chart"]["result"][0]
    meta = result.get("meta", {})
    stamps = result["timestamp"]
    quote = result["indicators"]["quote"][0]
    offset = int(meta.get("gmtoffset", 0) or 0)
    today_local = dt.datetime.fromtimestamp(now_ts + offset, dt.timezone.utc).date()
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
        if dt.datetime.fromtimestamp(t + offset, dt.timezone.utc).date() >= today_local:
            continue  # the exchange day is not over yet: candle still open
        out[t] = {"t": t, "o": o, "h": h, "l": l, "c": c, "v": 0.0}
    return [out[t] for t in sorted(out)]


def write_csv(path, candles):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t", "o", "h", "l", "c", "v"])
        for c in candles:
            w.writerow([c["t"], c["o"], c["h"], c["l"], c["c"], c["v"]])


def load_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:  # noqa: BLE001
        return None


def fmt(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts))


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    # End at the start of the current hour: the last hour candle may still be open.
    now = int(time.time())
    end_ts = (now // STEP) * STEP
    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": "Coinbase Exchange public candles API (no key), hourly, resampled in this repo",
        "venue_note": "Prices are Coinbase Exchange (BTC-USD, ETH-USD, XRP-USD), not Kraken. The live paper bot reads Kraken.",
        "endpoint": "https://api.exchange.coinbase.com/products/{product}/candles",
        "page_windows": {
            "1h_years": HOURLY_WINDOW_YEARS,
            "15m_days": FIFTEEN_MIN_WINDOW_DAYS,
            "note": ("4h and daily history covers the full range; 1h history is the last 2 years (BTC, ETH, XRP); "
                     "15m history is the last 12 months (BTC, ETH and XRP)."),
        },
        "pairs": {},
        "fifteen_min": {},
    }
    summary["yahoo"] = {}
    only15 = "--only-15m" in sys.argv
    for pair, (product, first_hour) in ([] if only15 else PRODUCTS.items()):
        print(f"{pair} ({product}):")
        hourly, requests = fetch_hourly(product, first_hour, end_ts)
        c4, skip4 = resample(hourly, 4 * 3600, min_hours=2)
        c1d, skip1d = resample(hourly, 24 * 3600, min_hours=5)
        # Drop the final bucket in case its window has not fully closed yet.
        if c4 and c4[-1]["t"] + 4 * 3600 > end_ts:
            c4.pop()
        if c1d and c1d[-1]["t"] + 24 * 3600 > end_ts:
            c1d.pop()
        h1_start = end_ts - HOURLY_WINDOW_YEARS * 365 * 86400
        c1h = [b for t, b in sorted(hourly.items()) if t >= h1_start]
        if c1h and c1h[-1]["t"] + STEP > end_ts:
            c1h.pop()
        write_csv(os.path.join(OUT_DIR, f"{pair}_240.csv"), c4)
        write_csv(os.path.join(OUT_DIR, f"{pair}_1440.csv"), c1d)
        write_csv(os.path.join(OUT_DIR, f"{pair}_60.csv"), c1h)
        gaps4 = sum(1 for a, b in zip(c4, c4[1:]) if b["t"] - a["t"] > 4 * 3600)
        gaps1h = sum(1 for a, b in zip(c1h, c1h[1:]) if b["t"] - a["t"] > 3600)
        summary["pairs"][pair] = {
            "product": product,
            "hourly_candles": len(hourly),
            "requests": requests,
            "candles_4h": len(c4),
            "candles_1h": len(c1h),
            "candles_1d": len(c1d),
            "skipped_partial_4h": skip4,
            "skipped_partial_1d": skip1d,
            "gaps_4h": gaps4,
            "gaps_1h": gaps1h,
            "start_utc": fmt(c4[0]["t"]),
            "end_utc": fmt(c4[-1]["t"] + 4 * 3600 - 1),
            "start_1h_utc": fmt(c1h[0]["t"]),
            "end_1h_utc": fmt(c1h[-1]["t"] + 3600 - 1),
        }
        print(f"  hourly {len(hourly)} in {requests} requests; 4h {len(c4)} (gaps {gaps4}, partial skipped {skip4}); "
              f"1h {len(c1h)} (last {HOURLY_WINDOW_YEARS} years, gaps {gaps1h}); "
              f"1d {len(c1d)}; {fmt(c4[0]['t'])} -> {fmt(c4[-1]['t'])} UTC")
    # 15m candles: last 12 months, BTC/ETH/XRP (a phone page cannot load 10 years of 15m).
    for key, (product, first_hour) in FIFTEEN_MIN_PRODUCTS.items():
        start15 = max(first_hour, end_ts - FIFTEEN_MIN_WINDOW_DAYS * 86400)
        start15 = (start15 // 900) * 900
        print(f"{key} ({product}, 15m, last {FIFTEEN_MIN_WINDOW_DAYS} days):")
        rows15, requests15 = fetch_candles(product, start15, end_ts, 900, 900)
        c15 = [rows15[t] for t in sorted(rows15)]
        if c15 and c15[-1]["t"] + 900 > end_ts:
            c15.pop()
        write_csv(os.path.join(OUT_DIR, f"{key}_15.csv"), c15)
        gaps15 = sum(1 for a, b in zip(c15, c15[1:]) if b["t"] - a["t"] > 900)
        summary["fifteen_min"][key] = {
            "product": product, "requests": requests15, "candles_15m": len(c15), "gaps_15m": gaps15,
            "start_utc": fmt(c15[0]["t"]) if c15 else "", "end_utc": fmt(c15[-1]["t"] + 900 - 1) if c15 else "",
            "window_days": FIFTEEN_MIN_WINDOW_DAYS,
        }
        print(f"  15m {len(c15)} in {requests15} requests (gaps {gaps15}); "
              f"{fmt(c15[0]['t'])} -> {fmt(c15[-1]['t'])} UTC")
    now = int(time.time())
    for key, (ysym, rng, venue) in YAHOO_PRODUCTS.items():
        print(f"{key} ({ysym}, Yahoo daily, {rng}):")
        try:
            bars = fetch_yahoo_daily(ysym, rng, now)
        except Exception as exc:  # noqa: BLE001 - keep the other sources
            print(f"  FAILED: {type(exc).__name__}: {exc}")
            summary["yahoo"][key] = {"symbol": ysym, "error": f"{type(exc).__name__}: {exc}"}
            continue
        write_csv(os.path.join(OUT_DIR, f"{key}_1440.csv"), bars)
        summary["yahoo"][key] = {
            "symbol": ysym, "range": rng, "venue": venue, "candles_1d": len(bars),
            "start_utc": fmt(bars[0]["t"]), "end_utc": fmt(bars[-1]["t"]),
        }
        print(f"  1d {len(bars)}; {fmt(bars[0]['t'])} -> {fmt(bars[-1]['t'])} UTC")
    if only15:
        old = load_json(os.path.join(OUT_DIR, "sources.json")) or {}
        for k in ("pairs", "yahoo"):
            if k in old:
                summary[k] = old[k]
        if old.get("started_at"):
            summary["started_at"] = old["started_at"]
        summary["source"] = old.get("source", summary["source"])
        summary["venue_note"] = old.get("venue_note", summary["venue_note"])
        summary["request_budget"] = old.get("request_budget", {})
    with open(os.path.join(OUT_DIR, "sources.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
