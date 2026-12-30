"""Fetch perpetual funding rates and open interest for BTC, ETH and XRP.

Source : Binance Vision USDT-M perpetual public archives (free, no key).
Funding: monthly fundingRate zips, 8-hourly, 2020-01 through last complete month.
         Output data/backtest/derivatives/{BTC,ETH,XRP}_funding_8h.csv
         columns: t,funding_interval_hours,funding_rate
Open interest: daily metrics zips (5-minute snapshots).  The last snapshot of
         each UTC day (23:55) becomes one daily row, 2021-01-01 through the
         newest available day.
         Output data/backtest/derivatives/{BTC,ETH,XRP}_open_interest_daily.csv
         columns: t,open_interest_contracts,open_interest_usdt

Venue note: Binance USDT-M perpetual futures, not Kraken futures.  Missing
days/months are left as gaps and reported; nothing is interpolated.

Usage: python3 tools/fetch_binance_derivatives.py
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
ETF_DIR = os.path.join(ROOT, "data", "backtest", "derivatives")
BASE = "https://data.binance.vision/data/futures/um"
UA = "kraken-paper-bot-research/1.0 (public data; research)"
SYMBOLS = {
    "BTC": "BTCUSDT",
    "ETH": "ETHUSDT",
    "XRP": "XRPUSDT",
}
FUNDING_START = (2020, 1)
OI_START = dt.date(2021, 1, 1)
FUNDING_STEP = 28800  # 8 hours
DAILY_STEP = 86400


def _get(url, timeout=20, retries=4, missing_ok=True):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and missing_ok:
                return None
            last = exc
            time.sleep(1.0 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"download failed after retries: {url} ({last})")


def _read_zip_csv(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not names:
            return ""
        return zf.read(names[0]).decode("utf-8", "replace")


def _ms_to_s(raw):
    t = int(raw)
    if t > 10 ** 14:
        t //= 1_000_000
    elif t > 10 ** 11:
        t //= 1_000
    return t


def fetch_funding(base, sym, end_month):
    jobs = []
    y, m = FUNDING_START
    while (y, m) <= end_month:
        jobs.append((y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    rows = {}
    missing = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futs = {}
        for y, m in jobs:
            url = f"{BASE}/monthly/fundingRate/{sym}/{sym}-fundingRate-{y}-{m:02d}.zip"
            futs[ex.submit(_get, url)] = (y, m, url)
        for fut in concurrent.futures.as_completed(futs):
            y, m, url = futs[fut]
            blob = fut.result()
            if blob is None:
                missing.append(f"{y}-{m:02d}")
                continue
            text = _read_zip_csv(blob)
            for line in text.splitlines():
                if not line or not line[0].isdigit():
                    continue
                parts = line.split(",")
                if len(parts) < 3:
                    continue
                try:
                    t = _ms_to_s(parts[0])
                    interval = int(parts[1])
                    rate = float(parts[2])
                except ValueError:
                    continue
                rows[t] = (t, interval, rate)
    bars = [rows[t] for t in sorted(rows)]
    out_name = f"{base}_funding_8h.csv"
    rel = f"data/backtest/derivatives/{out_name}"
    out_path = os.path.join(ETF_DIR, out_name)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t", "funding_interval_hours", "funding_rate"])
        for t, interval, rate in bars:
            w.writerow([t, interval, f"{rate:.8f}"])
    timestamps = [b[0] for b in bars]
    entry = rd.entry_for_csv(
        rel, timestamps, FUNDING_STEP, "interval",
        market="crypto_perp", symbol=f"{base}/USDT", timeframe="8h",
        source="Binance Vision USDT-M perpetual monthly fundingRate archives",
        source_url=f"{BASE}/monthly/fundingRate/{sym}/",
        columns=["t", "funding_interval_hours", "funding_rate"],
        funding_note="funding_rate is the decimal rate per funding interval (not percent); funding_interval_hours is mostly 8; timestamps are calc_time converted to UTC seconds.",
        missing_months=missing,
    )
    rd.update_manifest_entry(rel, entry)
    intervals = sorted({r[1] for r in bars})
    rep = rd.gap_report(timestamps, FUNDING_STEP, "interval")
    print(f"{rel}: bars={rep['bars']} gaps={rep['gaps']} missing={rep['missing_bars']} "
          f"{rd.fmt(rep['first'])} -> {rd.fmt(rep['last'])} UTC intervals={intervals} missing_months={missing}")


def _metrics_job(sym, day):
    d = day.isoformat()
    url = f"{BASE}/daily/metrics/{sym}/{sym}-metrics-{d}.zip"
    return day, url


def _fetch_metrics_day(item):
    sym, day, url = item
    try:
        blob = _get(url, timeout=20, retries=3, missing_ok=True)
    except Exception as exc:  # noqa: BLE001
        return day, None, str(exc)[:80]
    if blob is None:
        return day, None, "404"
    try:
        text = _read_zip_csv(blob)
        best = None
        for line in text.splitlines()[1:]:
            if not line:
                continue
            parts = line.split(",")
            if len(parts) < 4:
                continue
            stamp = parts[0].strip()
            # create_time is "YYYY-MM-DD HH:MM:SS" UTC.
            try:
                t = int(dt.datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp())
            except ValueError:
                continue
            if best is None or t > best[0]:
                best = (t, float(parts[2]), float(parts[3]))
        if best is None:
            return day, None, "empty"
        return day, best, ""
    except Exception as exc:  # noqa: BLE001
        return day, None, f"parse:{type(exc).__name__}"


def _latest_metrics_day(today):
    """Find newest day with a metrics file, probing back up to 10 days."""
    probe = today - dt.timedelta(days=1)
    for _ in range(10):
        url = f"{BASE}/daily/metrics/BTCUSDT/BTCUSDT-metrics-{probe.isoformat()}.zip"
        try:
            if _get(url, timeout=15, retries=2, missing_ok=True) is not None:
                return probe
        except Exception:  # noqa: BLE001
            pass
        probe -= dt.timedelta(days=1)
    return today - dt.timedelta(days=2)


def fetch_open_interest(base, sym, end_day):
    days = []
    d = OI_START
    while d <= end_day:
        days.append(d)
        d += dt.timedelta(days=1)
    items = []
    for day in days:
        day, url = _metrics_job(sym, day)
        items.append((sym, day, url))
    rows = {}
    missing = []
    errors = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as ex:
        for day, best, err in ex.map(_fetch_metrics_day, items):
            if best is None:
                missing.append(day)
                if err not in ("404", ""):
                    errors.append(f"{day}:{err}")
                continue
            rows[day] = best
    bars = []
    for day in sorted(rows):
        _, contracts, value = rows[day]
        t = int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp())
        bars.append((t, contracts, value))
    out_name = f"{base}_open_interest_daily.csv"
    rel = f"data/backtest/derivatives/{out_name}"
    out_path = os.path.join(ETF_DIR, out_name)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t", "open_interest_contracts", "open_interest_usdt"])
        for t, contracts, value in bars:
            w.writerow([t, f"{contracts:.8f}", f"{value:.8f}"])
    timestamps = [b[0] for b in bars]
    entry = rd.entry_for_csv(
        rel, timestamps, DAILY_STEP, "daily",
        market="crypto_perp", symbol=f"{base}/USDT", timeframe="1d",
        source="Binance Vision USDT-M daily metrics archives, 5-minute snapshots aggregated to daily last snapshot",
        source_url=f"{BASE}/daily/metrics/{sym}/",
        snapshot="Last 5-minute metrics row of each UTC day (23:55 UTC); t is the UTC day start (00:00).",
        columns=["t", "open_interest_contracts", "open_interest_usdt"],
        units_note="open_interest_contracts = sum_open_interest (contracts); open_interest_usdt = sum_open_interest_value (USDT notional).",
        missing_days=len(missing),
        missing_day_examples=[d.isoformat() for d in missing[:5]],
    )
    rd.update_manifest_entry(rel, entry)
    rep = rd.gap_report(timestamps, DAILY_STEP, "daily")
    print(f"{rel}: bars={rep['bars']} gaps={rep['gaps']} missing={rep['missing_bars']} "
          f"{rd.fmt(rep['first'])} -> {rd.fmt(rep['last'])} UTC missing_days={len(missing)} errors={errors[:3]}")


def main():
    os.makedirs(ETF_DIR, exist_ok=True)
    today = dt.datetime.now(dt.timezone.utc).date()
    if today.month == 1:
        end_month = (today.year - 1, 12)
    else:
        end_month = (today.year, today.month - 1)
    print(f"Binance USDT-M funding, 2020-01 .. {end_month[0]}-{end_month[1]:02d}:")
    for base, sym in SYMBOLS.items():
        fetch_funding(base, sym, end_month)
    end_oi = _latest_metrics_day(today)
    print(f"Binance USDT-M open interest, {OI_START} .. {end_oi} (latest metrics day):")
    for base, sym in SYMBOLS.items():
        fetch_open_interest(base, sym, end_oi)
    return 0


if __name__ == "__main__":
    sys.exit(main())
