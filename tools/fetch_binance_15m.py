"""Fetch 3+ years of 15m crypto candles from Binance Vision public spot archives.

Source : https://data.binance.vision/data/spot/{monthly,daily}/klines/{SYM}USDT/15m/
         Free, no key. Zip CSV files; USDT quote is used as a USD proxy.
Coins  : SOL, ADA, DOGE, AVAX, LINK, DOT, LTC, BCH (all vs USDT).
Range  : 2023-12-01 through yesterday (UTC); monthly files for completed days,
         daily files for the current month. Re-run to update.
Output : data/backtest/{COIN}USD_15.csv, same shape as XRPUSD_15.csv:
         t,o,h,l,c,v  (UTC epoch seconds; v is base-asset volume)

Venue note: Binance spot USDT pairs, not Coinbase/Kraken.  No gaps are filled.

Usage: python3 tools/fetch_binance_15m.py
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import research_data as rd  # noqa: E402

ROOT = rd.ROOT
OUT_DIR = os.path.join(ROOT, "data", "backtest")
BASE = "https://data.binance.vision/data/spot"
UA = "kraken-paper-bot-research/1.0 (public data; research)"
STEP = 900
COINS = ["SOL", "ADA", "DOGE", "AVAX", "LINK", "DOT", "LTC", "BCH"]
START_DATE = dt.date(2023, 12, 1)


def _get(url, timeout=20, retries=4):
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
    raise RuntimeError(f"download failed after retries: {url} ({last})")


def _month_url(sym, year, month):
    return f"{BASE}/monthly/klines/{sym}USDT/15m/{sym}USDT-15m-{year}-{month:02d}.zip"


def _day_url(sym, day):
    return f"{BASE}/daily/klines/{sym}USDT/15m/{sym}USDT-15m-{day.isoformat()}.zip"


def _parse_klines(blob, rows):
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not names:
            return
        text = zf.read(names[0]).decode("utf-8", "replace")
    for line in text.splitlines():
        if not line or not line[0].isdigit():
            continue
        parts = line.split(",")
        if len(parts) < 6:
            continue
        try:
            t = int(parts[0])
            if t > 10 ** 14:
                t //= 1_000_000
            elif t > 10 ** 11:
                t //= 1_000
            o, h, l, c, v = (float(parts[1]), float(parts[2]), float(parts[3]),
                             float(parts[4]), float(parts[5]))
        except ValueError:
            continue
        if min(o, h, l, c) <= 0 or h < l:
            continue
        rows[t] = (t, o, h, l, c, v)


def _month_jobs(sym, start, end):
    jobs = []
    y, m = start.year, start.month
    while (y, m) < (end.year, end.month):
        jobs.append(("month", y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return jobs


def fetch_coin(coin, end_date):
    sym = coin
    rows = {}
    # Monthly files for all months before end_date's month.
    month_jobs = _month_jobs(sym, START_DATE, end_date)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(_get, _month_url(sym, y, m)): (y, m) for _, y, m in month_jobs}
        for fut in concurrent.futures.as_completed(futs):
            y, m = futs[fut]
            blob = fut.result()
            if blob is None:
                print(f"  WARNING {coin}: missing monthly file {y}-{m:02d} (left as a gap)")
                continue
            _parse_klines(blob, rows)
    # Daily files for the current month up to end_date.
    days = []
    d = dt.date(end_date.year, end_date.month, 1)
    while d <= end_date:
        days.append(d)
        d += dt.timedelta(days=1)
    if days:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            futs = {ex.submit(_get, _day_url(sym, day)): day for day in days}
            for fut in concurrent.futures.as_completed(futs):
                day = futs[fut]
                blob = fut.result()
                if blob is None:
                    print(f"  WARNING {coin}: missing daily file {day} (left as a gap)")
                    continue
                _parse_klines(blob, rows)
    start_ts = int(dt.datetime(START_DATE.year, START_DATE.month, START_DATE.day, tzinfo=dt.timezone.utc).timestamp())
    end_ts = int(dt.datetime(end_date.year, end_date.month, end_date.day, tzinfo=dt.timezone.utc).timestamp()) + 86400
    bars = [rows[t] for t in sorted(rows) if start_ts <= t < end_ts]
    if not bars:
        raise RuntimeError(f"{coin}: no bars fetched")
    out_name = f"{coin}USD_15.csv"
    out_path = os.path.join(OUT_DIR, out_name)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t", "o", "h", "l", "c", "v"])
        for t, o, h, l, c, v in bars:
            w.writerow([t, o, h, l, c, v])
    timestamps = [b[0] for b in bars]
    entry = rd.entry_for_csv(
        out_name, timestamps, STEP, "24x7",
        market="crypto", symbol=f"{coin}/USD", timeframe="15m",
        source="Binance Vision public spot 15m klines (USDT pair)",
        source_url=f"{BASE}/monthly/klines/{sym}USDT/15m/",
        quote_asset="USDT",
        venue_note="Binance spot USDT pair; USDT is used as a USD proxy; not Coinbase or Kraken.",
        columns=["t", "o", "h", "l", "c", "v"],
        volume_note="v is base-asset volume from the Binance kline.",
    )
    rd.update_manifest_entry(out_name, entry)
    rep = rd.gap_report(timestamps, STEP, "24x7")
    print(f"{out_name}: bars={rep['bars']} gaps={rep['gaps']} missing={rep['missing_bars']} "
          f"{rd.fmt(rep['first'])} -> {rd.fmt(rep['last'])} UTC")
    return out_name


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    end_date = (now - dt.timedelta(days=1)).date()  # newest fully closed UTC day
    print(f"Binance spot 15m, range {START_DATE} .. {end_date} (daily files for {end_date:%Y-%m}):")
    for coin in COINS:
        fetch_coin(coin, end_date)
    return 0


if __name__ == "__main__":
    sys.exit(main())
