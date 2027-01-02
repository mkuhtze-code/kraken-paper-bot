"""Fetch multi-year Binance Vision spot candles for intraday research.

Research only. Downloads monthly public kline zips (no keys) and writes
data/research_intraday/{SYM}_{tf}.csv with columns t,o,h,l,c,v (UTC epoch
seconds, base-asset volume). Missing months are left as gaps, never filled.
"""

import concurrent.futures
import csv
import datetime as dt
import io
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "data", "research_intraday")
BASE = "https://data.binance.vision/data/spot/monthly/klines"
UA = "kraken-paper-bot-research/1.0 (public data; research)"

JOBS = [
    # (symbol, tf, start_year_month)
    ("BTCUSDT", "15m", (2021, 1)),
    ("ETHUSDT", "15m", (2021, 1)),
    ("SOLUSDT", "15m", (2021, 1)),
    ("XRPUSDT", "15m", (2021, 1)),
    ("BNBUSDT", "15m", (2021, 1)),
    ("DOGEUSDT", "15m", (2021, 1)),
    ("ADAUSDT", "15m", (2021, 1)),
    ("BTCUSDT", "5m", (2022, 1)),
    ("ETHUSDT", "5m", (2022, 1)),
    ("SOLUSDT", "5m", (2022, 1)),
    ("XRPUSDT", "5m", (2022, 1)),
]
END = (2026, 12)


def _get(url, timeout=30, retries=4):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            last = exc
            time.sleep(1.0 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"download failed: {url} ({last})")


def _parse(blob, rows):
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not names:
            return
        text = zf.read(names[0]).decode("utf-8", "replace")
    for line in text.splitlines():
        if not line or not line[0].isdigit():
            continue
        p = line.split(",")
        if len(p) < 6:
            continue
        try:
            t = int(p[0])
            if t > 10 ** 14:
                t //= 1_000_000
            elif t > 10 ** 11:
                t //= 1_000
            o, h, l, c, v = (float(p[1]), float(p[2]), float(p[3]), float(p[4]), float(p[5]))
        except ValueError:
            continue
        if min(o, h, l, c) <= 0 or h < l:
            continue
        rows[t] = (t, o, h, l, c, v)


def fetch(job):
    sym, tf, (y0, m0) = job
    rows = {}
    months = []
    y, m = y0, m0
    while (y, m) <= END:
        months.append((y, m))
        m += 1
        if m > 12:
            m, y = 1, y + 1

    def one(ym):
        y, m = ym
        url = f"{BASE}/{sym}/{tf}/{sym}-{tf}-{y}-{m:02d}.zip"
        return ym, _get(url)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for ym, blob in ex.map(one, months):
            if blob is None:
                print(f"  WARNING {sym} {tf}: missing {ym[0]}-{ym[1]:02d}", flush=True)
                continue
            _parse(blob, rows)
    bars = [rows[t] for t in sorted(rows)]
    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, f"{sym}_{tf}.csv")
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t", "o", "h", "l", "c", "v"])
        for row in bars:
            w.writerow(row)
    first = dt.datetime.fromtimestamp(bars[0][0], dt.timezone.utc) if bars else None
    last = dt.datetime.fromtimestamp(bars[-1][0], dt.timezone.utc) if bars else None
    print(f"{sym} {tf}: {len(bars)} bars {first} .. {last}", flush=True)


def main():
    for job in JOBS:
        fetch(job)
    return 0


if __name__ == "__main__":
    sys.exit(main())
