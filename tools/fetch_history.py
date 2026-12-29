"""Build the backtest data files from Coinbase Exchange public candles.

Why Coinbase: Kraken's public OHLC endpoint only returns the last 720 candles
(120 days at 4h), and Kraken's full archive is a 7.3 GB download. Coinbase's
public candle endpoint pages back to 2015, needs no key, and gives BTC-USD and
ETH-USD hourly candles. We resample them to 4-hour and daily UTC candles.

Venue note: these are Coinbase Exchange prices, not Kraken prices. The live
bot trades (paper) on Kraken data. Both are USD spot markets; prices track
each other closely, but they are not identical.

Source : GET https://api.exchange.coinbase.com/products/{PAIR}/candles
         granularity=3600 (1 hour), 300 candles per request, paginated forward.
Range  : 2016-06-01 00:00 UTC to the newest fully closed hour (ETH-USD has no
         Coinbase data before 2016-05-17, so both pairs start at the same date).
Output : data/backtest/{BTCUSD,ETHUSD}_240.csv  (4h candles)
         data/backtest/{BTCUSD,ETHUSD}_1440.csv (daily candles)
         columns: t,o,h,l,c,v  (UTC epoch seconds)
         data/backtest/sources.json

Usage: python tools/fetch_history.py
"""

import csv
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
PRODUCTS = {"BTCUSD": "BTC-USD", "ETHUSD": "ETH-USD"}
START = 1464739200  # 2016-06-01 00:00:00 UTC
UA = "kraken-paper-bot-backtest/1.1 (public data; research)"
PAGE = 300  # max candles per request
STEP = 3600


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


def fetch_hourly(product, start_ts, end_ts):
    """Hourly candles [t, low, high, open, close, volume] from start to end (oldest first)."""
    rows = {}
    cursor = start_ts
    requests = 0
    while cursor < end_ts:
        end = min(cursor + PAGE * STEP, end_ts)
        qs = urllib.parse.urlencode({"granularity": 3600, "start": cursor, "end": end})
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


def write_csv(path, candles):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t", "o", "h", "l", "c", "v"])
        for c in candles:
            w.writerow([c["t"], c["o"], c["h"], c["l"], c["c"], c["v"]])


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
        "venue_note": "Prices are Coinbase Exchange (BTC-USD, ETH-USD), not Kraken. The live paper bot reads Kraken.",
        "endpoint": "https://api.exchange.coinbase.com/products/{product}/candles",
        "pairs": {},
    }
    for pair, product in PRODUCTS.items():
        print(f"{pair} ({product}):")
        hourly, requests = fetch_hourly(product, START, end_ts)
        c4, skip4 = resample(hourly, 4 * 3600, min_hours=2)
        c1d, skip1d = resample(hourly, 24 * 3600, min_hours=5)
        # Drop the final bucket in case its window has not fully closed yet.
        if c4 and c4[-1]["t"] + 4 * 3600 > end_ts:
            c4.pop()
        if c1d and c1d[-1]["t"] + 24 * 3600 > end_ts:
            c1d.pop()
        write_csv(os.path.join(OUT_DIR, f"{pair}_240.csv"), c4)
        write_csv(os.path.join(OUT_DIR, f"{pair}_1440.csv"), c1d)
        gaps4 = sum(1 for a, b in zip(c4, c4[1:]) if b["t"] - a["t"] > 4 * 3600)
        summary["pairs"][pair] = {
            "product": product,
            "hourly_candles": len(hourly),
            "requests": requests,
            "candles_4h": len(c4),
            "candles_1d": len(c1d),
            "skipped_partial_4h": skip4,
            "skipped_partial_1d": skip1d,
            "gaps_4h": gaps4,
            "start_utc": fmt(c4[0]["t"]),
            "end_utc": fmt(c4[-1]["t"] + 4 * 3600 - 1),
        }
        print(f"  hourly {len(hourly)} in {requests} requests; 4h {len(c4)} (gaps {gaps4}, partial skipped {skip4}); "
              f"1d {len(c1d)}; {fmt(c4[0]['t'])} -> {fmt(c4[-1]['t'])} UTC")
    with open(os.path.join(OUT_DIR, "sources.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
