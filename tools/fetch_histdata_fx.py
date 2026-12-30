"""Fetch 15m FX candles from HistData.com free ASCII M1 archives.

Source : https://www.histdata.com/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/
         Free, no key. Monthly/yearly zip files of M1 bid quotes.
Pairs  : EURUSD, GBPUSD, USDJPY.
Range  : 2021-01-01 through the newest published HistData free archive (the
         archive can end mid-month; the file range and gaps are recorded in
         the manifest). Re-run to update.
Output : data/backtest/{EURUSD,GBPUSD,USDJPY}_15.csv
         columns: t,o,h,l,c,v,spread_pips

What is real and what is an estimate:
  * HistData free ASCII M1 archives are BID quotes only.  A free 5-year
    bid/ask 15m history was not available (Dukascopy minute files needed
    ~11,000 requests and timed out too often; Twelve Data demo lacks GBP/USD).
  * Therefore o/h/l/c are HistData bid prices and v is the HistData volume
    column (zero in these files).  spread_pips is a FIXED ESTIMATE per pair,
    documented below and labelled in the manifest; ask = bid + spread.
    This is a cost model, not real quoted ask history.
  * HistData timestamps are New York local wall time (EST/EDT, DST-aware).
    They are converted to UTC with America/New_York.  M1 bars are grouped
    into aligned 15-minute UTC buckets (first open, max high, min low, last
    close); no missing minutes or bars are invented or interpolated.

Usage:
  python3 tools/fetch_histdata_fx.py
  python3 tools/fetch_histdata_fx.py --cache-dir /tmp/hd_cache --workers 2
"""

import argparse
import concurrent.futures
import csv
import datetime as dt
import http.cookiejar
import io
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import research_data as rd  # noqa: E402

ROOT = rd.ROOT
OUT_DIR = os.path.join(ROOT, "data", "backtest")
BASE_PAGE = "https://www.histdata.com/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/"
GET_URL = "https://www.histdata.com/get.php"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
START_YEAR = 2021
NY = ZoneInfo("America/New_York")
STEP = 900

# pair -> (pip size, fixed spread estimate in pips, decimals)
PAIRS = {
    "EURUSD": (0.0001, 0.8, 5),
    "GBPUSD": (0.0001, 1.2, 5),
    "USDJPY": (0.01, 1.0, 3),
}
SPREAD_SOURCE = "fixed_estimate"


def _headers(referer, form=False):
    h = {
        "Host": "www.histdata.com",
        "Connection": "keep-alive",
        "Cache-Control": "max-age=0",
        "Origin": "https://www.histdata.com",
        "Upgrade-Insecure-Requests": "1",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": referer,
        "User-Agent": UA,
    }
    if form:
        h["Content-Type"] = "application/x-www-form-urlencoded"
    return h


def _get_page(referer, retries=4):
    last = None
    for attempt in range(retries):
        try:
            cj = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
            req = urllib.request.Request(referer, headers=_headers(referer))
            with opener.open(req, timeout=30) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"HistData page failed: {referer} ({last})")


def _download_zip(pair, year, month, cache_dir, retries=4):
    """Return path to cached zip for one period. month=None means whole year."""
    period = str(year) if month is None else f"{year}{month:02d}"
    cache_path = os.path.join(cache_dir, f"{pair}_{period}.zip")
    if os.path.isfile(cache_path) and os.path.getsize(cache_path) > 100:
        try:
            with zipfile.ZipFile(cache_path) as zf:
                if zf.namelist():
                    return cache_path
        except Exception:  # noqa: BLE001
            pass
    path = f"{pair.lower()}/{year}" if month is None else f"{pair.lower()}/{year}/{month}"
    referer = BASE_PAGE + path
    last = None
    for attempt in range(retries):
        try:
            html = _get_page(referer)
            m = re.search(r'name="tk"[^>]*value="([^"]*)"', html)
            token = m.group(1) if m else ""
            if not token:
                raise RuntimeError(f"no token on HistData page {referer} (month not published yet?)")
            form = {
                "tk": token,
                "date": str(year),
                "datemonth": period,
                "platform": "ASCII",
                "timeframe": "M1",
                "fxpair": pair,
            }
            data = urllib.parse.urlencode(form).encode()
            cj = http.cookiejar.CookieJar()
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
            req = urllib.request.Request(GET_URL, data=data, headers=_headers(referer, form=True))
            with opener.open(req, timeout=120) as resp:
                blob = resp.read()
            if blob[:2] != b"PK":
                raise RuntimeError(f"unexpected response ({len(blob)} bytes, head {blob[:20]!r})")
            with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                zf.namelist()
            tmp = cache_path + ".part"
            with open(tmp, "wb") as fh:
                fh.write(blob)
            os.replace(tmp, cache_path)
            return cache_path
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"HistData download failed {pair} {period}: {last}")


def _periods(today):
    """List of (year, month) periods: past years yearly, current year monthly to last complete month."""
    end_year = today.year
    if today.month == 1:
        last = (today.year - 1, 12)
    else:
        last = (today.year, today.month - 1)
    periods = []
    for year in range(START_YEAR, end_year + 1):
        if year < end_year:
            periods.append((year, None))
        else:
            for month in range(1, last[1] + 1):
                periods.append((year, month))
    return periods


def _parse_zip(path, pair, buckets):
    """Add 15m buckets from one zip. times are New York local -> UTC."""
    with zipfile.ZipFile(path) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not names:
            raise RuntimeError(f"{path}: no CSV inside")
        text = zf.read(names[0]).decode("utf-8", "replace")
    day_epochs = {}
    for line in text.splitlines():
        if not line or line[0] not in "0123456789":
            continue
        parts = line.split(";")
        if len(parts) < 5:
            continue
        stamp = parts[0]
        day_key = stamp[:8]
        try:
            day_epoch = day_epochs[day_key]
        except KeyError:
            day_epoch = int(dt.datetime(int(stamp[0:4]), int(stamp[4:6]), int(stamp[6:8]), tzinfo=NY).timestamp())
            day_epochs[day_key] = day_epoch
        # Create the exact local time on DST change days; on other days offset is constant.
        local = dt.datetime(int(stamp[0:4]), int(stamp[4:6]), int(stamp[6:8]),
                            int(stamp[9:11]), int(stamp[11:13]), int(stamp[13:15]))
        # Fast path: use midnight epoch + wall seconds unless the day has a DST change.
        secs = int(stamp[9:11]) * 3600 + int(stamp[11:13]) * 60 + int(stamp[13:15])
        t = day_epoch + secs
        check = dt.datetime.fromtimestamp(t, dt.timezone.utc).astimezone(NY)
        if check.replace(tzinfo=None) != local:
            t = int(local.replace(tzinfo=NY).timestamp())
        try:
            o, h, l, c = float(parts[1]), float(parts[2]), float(parts[3]), float(parts[4])
        except ValueError:
            continue
        if min(o, h, l, c) <= 0 or h < l:
            continue
        b = (t // STEP) * STEP
        cur = buckets.get(b)
        if cur is None:
            buckets[b] = [b, o, h, l, c, 1, t, t]
        else:
            if h > cur[2]:
                cur[2] = h
            if l < cur[3]:
                cur[3] = l
            if t < cur[6]:
                cur[1], cur[6] = o, t
            if t > cur[7]:
                cur[4], cur[7] = c, t
            cur[5] += 1


def fetch_pair(pair, today, cache_dir, workers):
    decimals = PAIRS[pair][2]
    spread = PAIRS[pair][1]
    periods = _periods(today)
    zips = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = {ex.submit(_download_zip, pair, y, m, cache_dir): (y, m) for y, m in periods}
        for fut in concurrent.futures.as_completed(futs):
            y, m = futs[fut]
            path = fut.result()
            zips.append(path)
            print(f"  {pair} {y}-{m if m else 'year'}: {os.path.basename(path)} ({os.path.getsize(path)} bytes)")
    buckets = {}
    for path in sorted(zips):
        _parse_zip(path, pair, buckets)
    # Keep only the requested date window: 2021-01-01 UTC to the end of last complete month UTC.
    start_ts = int(dt.datetime(START_YEAR, 1, 1, tzinfo=dt.timezone.utc).timestamp())
    if today.month == 1:
        end_local = dt.datetime(today.year - 1, 12, 1, tzinfo=dt.timezone.utc) + dt.timedelta(days=31)
        end_ts = int(dt.datetime(today.year, 1, 1, tzinfo=dt.timezone.utc).timestamp())
    else:
        end_ts = int(dt.datetime(today.year, today.month, 1, tzinfo=dt.timezone.utc).timestamp())
    rows = []
    for b in sorted(buckets):
        if b < start_ts or b >= end_ts:
            continue
        _, o, h, l, c, _, _, _ = buckets[b]
        rows.append((b, o, h, l, c))
    out_name = f"{pair}_15.csv"
    out_path = os.path.join(OUT_DIR, out_name)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t", "o", "h", "l", "c", "v", "spread_pips"])
        for b, o, h, l, c in rows:
            w.writerow([b, f"{o:.{decimals}f}", f"{h:.{decimals}f}", f"{l:.{decimals}f}",
                        f"{c:.{decimals}f}", "0.0", f"{spread:.1f}"])
    timestamps = [r[0] for r in rows]
    entry = rd.entry_for_csv(
        out_name, timestamps, STEP, "fx_15m",
        market="fx", symbol=f"{pair[:3]}/{pair[3:]}", timeframe="15m",
        source="HistData.com free ASCII M1 bid quotes, aggregated to 15m UTC",
        source_url=BASE_PAGE + pair.lower() + "/",
        quote_side="bid",
        ask_model="bid plus fixed spread_pips (not real quoted ask history)",
        spread_pips=spread,
        spread_source=SPREAD_SOURCE,
        timezone_note="HistData timestamps are New York local time (EST/EDT, DST-aware); converted to UTC.",
        gaps_note=("Weekend closures (gaps spanning a UTC Saturday) are not counted as gaps; weekday "
                   "holidays and intraday/source holes are counted and left unfilled. HistData free "
                   "archives contain recurring holes (see gaps/missing_bars)."),
        archive_note=("Newest HistData free archive available at fetch time ended at range_end_utc; "
                      "HistData can publish a partial month. Re-run to pick up newer files."),
        columns=["t", "o", "h", "l", "c", "v", "spread_pips"],
        volume_note="HistData ASCII volume column is zero; v is 0.0.",
    )
    rd.update_manifest_entry(out_name, entry)
    rep = rd.gap_report(timestamps, STEP, "fx_15m")
    print(f"{out_name}: bars={rep['bars']} gaps={rep['gaps']} missing={rep['missing_bars']} "
          f"{rd.fmt(rep['first'])} -> {rd.fmt(rep['last'])} UTC spread={spread} pips (fixed estimate)")
    return out_name


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache-dir", default=os.path.join("/tmp", "kraken-paper-bot-cache", "histdata"))
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--today", default=None, help="YYYY-MM-DD override for testing")
    parser.add_argument("--pair", default=None, choices=list(PAIRS), help="fetch only one pair")
    args = parser.parse_args(argv)
    today = dt.date.fromisoformat(args.today) if args.today else dt.datetime.now(dt.timezone.utc).date()
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(args.cache_dir, exist_ok=True)
    pairs = [args.pair] if args.pair else list(PAIRS)
    for pair in pairs:
        print(f"FX {pair} (HistData M1 bid -> 15m UTC):")
        fetch_pair(pair, today, args.cache_dir, args.workers)
    return 0


if __name__ == "__main__":
    sys.exit(main())
