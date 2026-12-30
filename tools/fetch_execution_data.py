"""Fetch real Binance USDT-M perpetual order-flow data and summarise it.

The raw daily archives are big (aggTrades 5-40 MB zipped per symbol-day,
bookTicker 40-300 MB zipped per symbol-day). Raw files are streamed into memory
and are never written into the repo. Only compact summaries are written under
data/execution/.

What exists in the public archive (checked 2026-12-30):
  aggTrades        daily, BTCUSDT/ETHUSDT/XRPUSDT/SOLUSDT, 2019-12 .. 2026-12-28
  bookDepth        daily, same symbols, 2023-01 .. 2026-12-28 (1%..5% bands)
  metrics          daily, same symbols, 2023-01 .. 2026-12-28 (5-minute snapshots)
  bookTicker       daily, same symbols, 2023-05-16 .. 2024-03-30 ONLY (top of book)
  liquidationSnapshot  does NOT exist in the futures/um daily or monthly archive
  Other top-level kinds: klines, indexPriceKlines, markPriceKlines, trades, ...
There is no top-of-book archive for 2025-2026. The 2025-2026 cost measures come
from the trade tape (aggTrades) and bookDepth. Two available bookTicker days
from 2023 (one stress day, one calm day) are used only to check the tape
estimator against a real quoted spread; they are not part of the 2025-2026
sample. Large forced liquidations are not published in the archive, so the
liquidation test uses large aggressive prints and 1-second aggressive flow as a
proxy and says so.

Sampling (never filled, gaps kept as gaps):
  Six four-month blocks per symbol across 2025-01-01 .. 2026-12-28. In each
  block the day with the largest daily high-low range (stress) and the day with
  the smallest range (calm) are picked from existing candles in data/backtest
  (60m for BTC/ETH/XRP, 15m for SOL). That is 12 days per symbol, 48 symbol-days.
  The exact days and the range that selected them are in the manifest.

Outputs (data/execution/):
  manifest.json            exact days, files, sizes, methods, coverage
  symbol_days.csv          one row per symbol-day
  hour_cost.csv            spread, slippage for $1k/$10k/$100k, volatility by UTC hour
  anchors.csv.gz           every 5 minutes: touch quotes, passive fill model, markouts
  cascade_events.csv       large aggressive prints / 1-second cascades and later mids
  bookticker_calibration.csv  quoted spread vs tape-estimated spread, 2023 days only

Usage:
  python3 tools/fetch_execution_data.py                  full sample
  python3 tools/fetch_execution_data.py --skip-calibration
  python3 tools/fetch_execution_data.py --limit-days 1   smoke test (not for commit)
"""

import argparse
import concurrent.futures
import csv
import datetime as dt
import gzip
import io
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "data", "execution")
BASE = "https://data.binance.vision/data/futures/um/daily"
UA = "kraken-paper-bot-research/1.0 (public data; research)"
SYMBOLS = {
    "BTCUSDT": "BTC/USD", "ETHUSDT": "ETH/USD",
    "XRPUSDT": "XRP/USD", "SOLUSDT": "SOL/USD",
}
CANDLE_FILE = {
    "BTCUSDT": "BTCUSD_60.csv", "ETHUSDT": "ETHUSD_60.csv",
    "XRPUSDT": "XRPUSD_60.csv", "SOLUSDT": "SOLUSD_15.csv",
}
DAY_START = dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc)
DAY_END = dt.datetime(2026, 12, 28, tzinfo=dt.timezone.utc)
BLOCKS = [(1, 4), (5, 8), (9, 12)]  # four-month blocks, repeated for each year
SIZES_USD = (1000.0, 10000.0, 100000.0)
CASCADE_FLOOR = {"BTCUSDT": 100000.0, "ETHUSDT": 100000.0,
                 "XRPUSDT": 25000.0, "SOLUSDT": 25000.0}
CAL_DAYS = ("2023-08-17", "2023-12-15")  # stress and calm; bookTicker exists here
SECONDS = 86400


# ---------------------------------------------------------------- helpers

def _get(url, timeout=90, retries=4):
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


def _zip_first(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not names:
            return None
        return zf.open(names[0])


def _median(values):
    return statistics.median(values) if values else None


def _pct(values, q):
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return s[idx]


def _r(x, digits=3):
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return ""
    return round(float(x), digits)


def _day_str(d):
    return d.strftime("%Y-%m-%d")


# ---------------------------------------------------------------- day selection

def select_days():
    """Pick calm and stress days per symbol from the existing candle files."""
    caches = {}
    chosen = {}
    for sym, fname in CANDLE_FILE.items():
        if fname not in caches:
            daily = {}
            path = os.path.join(ROOT, "data", "backtest", fname)
            with open(path, newline="", encoding="utf-8") as fh:
                for row in csv.reader(fh):
                    if not row or not row[0].isdigit():
                        continue
                    t = int(row[0])
                    day = dt.datetime.fromtimestamp(t, dt.timezone.utc).date()
                    if day < dt.date(2025, 1, 1) or day > dt.date(2026, 12, 28):
                        continue
                    b = daily.setdefault(day, [float(row[2]), float(row[3]), 0, 0])
                    b[0] = max(b[0], float(row[2]))
                    b[1] = min(b[1], float(row[3]))
                    b[2] += 1
                    b[3] = max(b[3], t)
            caches[fname] = daily
        daily = caches[fname]
        max_bars = 24 if fname.endswith("_60.csv") else 96
        rows = []
        for day, (hi, lo, n, last_t) in sorted(daily.items()):
            if n < max_bars * 0.9:
                continue
            day_end = int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp()) + 86400
            if last_t + (3600 if max_bars == 24 else 900) < day_end - 60:
                continue
            rng = (hi - lo) / lo * 100.0 if lo else None
            if rng is not None and rng > 0:
                rows.append((day, rng))
        picks = []
        for year in (2025, 2026):
            for m1, m2 in BLOCKS:
                group = [(d, r) for d, r in rows if d.year == year and m1 <= d.month <= m2]
                if not group:
                    continue
                group.sort(key=lambda x: (x[1], x[0]))
                picks.append({"day": group[0][0].isoformat(), "tag": "calm", "range_pct": group[0][1]})
                picks.append({"day": group[-1][0].isoformat(), "tag": "stress", "range_pct": group[-1][1]})
        # dedupe keeping order
        seen = set()
        out = []
        for p in sorted(picks, key=lambda x: x["day"]):
            if p["day"] in seen:
                continue
            seen.add(p["day"])
            out.append(p)
        chosen[sym] = out
    return chosen


# ---------------------------------------------------------------- tape processing

def process_day(sym, day_iso):
    """Download one symbol-day and return compact summary dicts."""
    day = dt.date.fromisoformat(day_iso)
    day_start = int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp())
    sizes = {}

    def fetch(kind, fname):
        url = f"{BASE}/{kind}/{sym}/{sym}-{kind}-{day_iso}.zip"
        blob = _get(url)
        if blob is None:
            return None, 0
        sizes[f"{kind}:{day_iso}"] = len(blob)
        return blob, len(blob)

    agg_blob, _ = fetch("aggTrades", None)
    if agg_blob is None:
        return {"sym": sym, "day": day_iso, "error": "aggTrades 404"}

    # ---- per-second arrays
    n = SECONDS
    buy_q = [0.0] * n
    buy_not = [0.0] * n
    buy_min = [0.0] * n
    buy_max = [0.0] * n
    buy_last = [0.0] * n
    buy_maxprint = [0.0] * n
    sell_q = [0.0] * n
    sell_not = [0.0] * n
    sell_min = [0.0] * n
    sell_max = [0.0] * n
    sell_last = [0.0] * n
    sell_maxprint = [0.0] * n
    ntr = [0] * n
    trades = 0
    total_not = 0.0
    with _zip_first(agg_blob) as fh:
        fh.readline()
        for line in fh:
            p = line.split(b",")
            if len(p) < 7:
                continue
            try:
                t_ms = int(p[5])
                price = float(p[1])
                qty = float(p[2])
            except ValueError:
                continue
            s = t_ms // 1000 - day_start
            if s < 0 or s >= n or price <= 0 or qty <= 0:
                continue
            notional = price * qty
            trades += 1
            ntr[s] += 1
            total_not += notional
            if p[6][:1] == b"t":  # buyer is maker -> aggressive sell
                if sell_q[s] == 0.0:
                    sell_min[s] = price
                    sell_max[s] = price
                else:
                    if price < sell_min[s]:
                        sell_min[s] = price
                    if price > sell_max[s]:
                        sell_max[s] = price
                sell_q[s] += qty
                sell_not[s] += notional
                sell_last[s] = price
                if notional > sell_maxprint[s]:
                    sell_maxprint[s] = notional
            else:  # aggressive buy
                if buy_q[s] == 0.0:
                    buy_min[s] = price
                    buy_max[s] = price
                else:
                    if price < buy_min[s]:
                        buy_min[s] = price
                    if price > buy_max[s]:
                        buy_max[s] = price
                buy_q[s] += qty
                buy_not[s] += notional
                buy_last[s] = price
                if notional > buy_maxprint[s]:
                    buy_maxprint[s] = notional

    # ---- 1-second mid (last aggressive buy = ask touch, last aggressive sell = bid touch)
    mid = [0.0] * n
    last_b = 0.0
    last_s = 0.0
    first_px = 0.0
    for s in range(n):
        if buy_last[s] > 0:
            last_b = buy_last[s]
        if sell_last[s] > 0:
            last_s = sell_last[s]
        if last_b > 0 and last_s > 0:
            mid[s] = 0.5 * (last_b + last_s)
        elif last_b > 0:
            mid[s] = last_b
        elif last_s > 0:
            mid[s] = last_s
        elif first_px > 0:
            mid[s] = first_px
        if first_px == 0.0 and mid[s] > 0:
            first_px = mid[s]

    # spread samples per hour: seconds with a trade on both sides
    spread_by_hour = {}
    for s in range(n):
        if buy_q[s] > 0 and sell_q[s] > 0:
            bvwap = buy_not[s] / buy_q[s]
            svwap = sell_not[s] / sell_q[s]
            m = 0.5 * (bvwap + svwap)
            if m > 0:
                sp = (bvwap - svwap) / m * 1e4
                if 0.0 < sp < 500.0:
                    spread_by_hour.setdefault(s // 3600, []).append(sp)

    # ---- hourly aggregates
    hours = {}
    for h in range(24):
        lo, hi = h * 3600, (h + 1) * 3600
        bnot = sum(buy_not[lo:hi])
        snot = sum(sell_not[lo:hi])
        cnt = sum(1 for s in range(lo, hi) if buy_q[s] > 0 or sell_q[s] > 0)
        trade_n = sum(ntr[lo:hi])
        # 1-minute mids for realized vol
        mins = []
        prev = mid[lo] if mid[lo] > 0 else mid[lo - 1] if lo > 0 else 0.0
        for m in range(60):
            idx = lo + m * 60 + 59
            px = mid[idx] if idx < n else mid[-1]
            if px > 0 and prev > 0:
                mins.append(math.log(px / prev))
            prev = px
        vol = math.sqrt(sum(x * x for x in mins)) * 1e4 if mins else None
        sp = spread_by_hour.get(h, [])
        hours[h] = {
            "symbol": sym, "hour": h, "trades": trade_n, "notional_usdt": bnot + snot,
            "buy_notional_usdt": bnot, "sell_notional_usdt": snot,
            "active_seconds": cnt,
            "spread_n": len(sp),
            "spread_bps_median": _median(sp),
            "spread_bps_p90": _pct(sp, 0.9),
            "vol_bps": vol,
            "slips": {q: {"buy": [], "sell": []} for q in SIZES_USD},
            "filled": {q: 0 for q in SIZES_USD},
            "anchors": 0,
        }

    # ---- slippage samples every 30s for $1k/$10k/$100k
    for s0 in range(30, n - 12, 30):
        h = s0 // 3600
        row = hours[h]
        # last aggressive prices in the prior 60 seconds
        lb = 0.0
        ls = 0.0
        for k in range(s0 - 60, s0 + 1):
            if k < 0:
                continue
            if buy_last[k] > 0:
                lb = buy_last[k]
            if sell_last[k] > 0:
                ls = sell_last[k]
        if lb <= 0 or ls <= 0 or lb <= ls:
            continue
        bid0, ask0 = ls, lb
        mid0 = 0.5 * (bid0 + ask0)
        row["anchors"] += 1
        for q in SIZES_USD:
            # buy: take aggressive-buy prints in the next 10 seconds up to $q
            rem = q
            cost_not = 0.0
            cost_qty = 0.0
            for k in range(s0 + 1, min(n, s0 + 11)):
                if buy_not[k] <= 0:
                    continue
                vwap = buy_not[k] / buy_q[k]
                take = min(rem, buy_not[k])
                cost_not += take
                cost_qty += take / vwap
                rem -= take
                if rem <= 1e-9:
                    row["filled"][q] += 1
                    row["slips"][q]["buy"].append((cost_not / cost_qty / mid0 - 1.0) * 1e4)
                    break
            # sell: take aggressive-sell prints in the next 10 seconds up to $q
            rem = q
            cost_not = 0.0
            cost_qty = 0.0
            for k in range(s0 + 1, min(n, s0 + 11)):
                if sell_not[k] <= 0:
                    continue
                vwap = sell_not[k] / sell_q[k]
                take = min(rem, sell_not[k])
                cost_not += take
                cost_qty += take / vwap
                rem -= take
                if rem <= 1e-9:
                    row["slips"][q]["sell"].append((1.0 - cost_not / cost_qty / mid0) * 1e4)
                    break

    # ---- 5-minute anchors: passive touch fill model + markouts
    anchors = []
    for s0 in range(300, n - 910, 300):
        lb = 0.0
        ls = 0.0
        for k in range(s0 - 60, s0 + 1):
            if buy_last[k] > 0:
                lb = buy_last[k]
            if sell_last[k] > 0:
                ls = sell_last[k]
        if lb <= 0 or ls <= 0 or lb <= ls:
            continue
        bid0, ask0 = ls, lb
        mid0 = 0.5 * (bid0 + ask0)
        spread_bps = (ask0 - bid0) / mid0 * 1e4
        # queue ahead = median 1-second same-side notional in the prior 60 seconds
        qb = _median([sell_not[k] for k in range(max(0, s0 - 60), s0 + 1) if sell_not[k] > 0]) or 0.0
        qs = _median([buy_not[k] for k in range(max(0, s0 - 60), s0 + 1) if buy_not[k] > 0]) or 0.0
        rec = {
            "ts": day_start + s0, "symbol": sym, "mid": _r(mid0, 4), "bid": _r(bid0, 4),
            "ask": _r(ask0, 4), "spread_bps": _r(spread_bps),
        }
        # passive buy at bid0
        cum = 0.0
        flow5 = flow60 = 0.0
        fill0 = fill1 = None
        cum1 = 0.0
        for k in range(s0 + 1, s0 + 61):
            if sell_not[k] > 0 and sell_min[k] <= bid0:
                flow60 += sell_not[k]
                if k <= s0 + 5:
                    flow5 += sell_not[k]
                if fill0 is None and sell_q[k] > 0:
                    cum += sell_not[k]
                    if cum > 0:
                        fill0 = k
                if fill1 is None and sell_q[k] > 0:
                    cum1 += sell_not[k]
                    if cum1 > qb:
                        fill1 = k
            else:
                cum1 += 0.0
        rec["buy_flow5"] = _r(min(flow5, 100000.0))
        rec["buy_flow60"] = _r(min(flow60, 100000.0))
        rec["buy_fill0_off"] = (fill0 - s0) if fill0 else -1
        rec["buy_fill1_off"] = (fill1 - s0) if fill1 else -1
        for tag, fk in (("buy_f0", fill0), ("buy_f1", fill1)):
            for off in (1, 5, 30):
                val = None
                if fk is not None and fk + off < n and mid[fk + off] > 0:
                    val = (mid[fk + off] - bid0) / bid0 * 1e4
                rec[f"{tag}_m{off}"] = _r(val)
        # passive sell at ask0
        cum = 0.0
        flow5 = flow60 = 0.0
        fill0 = fill1 = None
        cum1 = 0.0
        for k in range(s0 + 1, s0 + 61):
            if buy_not[k] > 0 and buy_max[k] >= ask0:
                flow60 += buy_not[k]
                if k <= s0 + 5:
                    flow5 += buy_not[k]
                if fill0 is None and buy_q[k] > 0:
                    cum += buy_not[k]
                    if cum > 0:
                        fill0 = k
                if fill1 is None and buy_q[k] > 0:
                    cum1 += buy_not[k]
                    if cum1 > qs:
                        fill1 = k
            else:
                cum1 += 0.0
        rec["sell_flow5"] = _r(min(flow5, 100000.0))
        rec["sell_flow60"] = _r(min(flow60, 100000.0))
        rec["sell_fill0_off"] = (fill0 - s0) if fill0 else -1
        rec["sell_fill1_off"] = (fill1 - s0) if fill1 else -1
        for tag, fk in (("sell_f0", fill0), ("sell_f1", fill1)):
            for off in (1, 5, 30):
                val = None
                if fk is not None and fk + off < n and mid[fk + off] > 0:
                    val = (ask0 - mid[fk + off]) / ask0 * 1e4
                rec[f"{tag}_m{off}"] = _r(val)
        for off in (60, 300, 900):
            rec[f"mid_ret_{off}"] = _r((mid[s0 + off] / mid0 - 1.0) * 1e4) if mid[s0 + off] > 0 else ""
        anchors.append(rec)

    # ---- large aggressive prints / cascade proxy events (top 60 per side per day)
    floor = CASCADE_FLOOR[sym]
    ev = []
    for s in range(n):
        if sell_not[s] >= floor:
            ev.append(("sell", s, sell_not[s], sell_maxprint[s], sell_last[s]))
        if buy_not[s] >= floor:
            ev.append(("buy", s, buy_not[s], buy_maxprint[s], buy_last[s]))
    p10s = [0.0] * n
    p10b = [0.0] * n
    run_s = run_b = 0.0
    for s in range(n):
        run_s += sell_not[s]
        run_b += buy_not[s]
        if s >= 10:
            run_s -= sell_not[s - 10]
            run_b -= buy_not[s - 10]
        p10s[s] = run_s
        p10b[s] = run_b
    events = []
    for side in ("sell", "buy"):
        side_ev = [e for e in ev if e[0] == side]
        side_ev.sort(key=lambda x: -x[2])
        for _, s, notional, maxprint, price in side_ev[:60]:
            rec = {
                "ts": day_start + s, "symbol": sym, "side": side,
                "notional_1s": _r(notional, 2), "max_print_usdt": _r(maxprint, 2),
                "price": _r(price, 4),
                "same_side_prior10s": _r(p10s[s] if side == "sell" else p10b[s], 2),
                "mid_before": _r(mid[s - 1] if s > 0 else mid[s], 4),
            }
            for off in (10, 30, 60, 300, 900, 3600):
                idx = s + off
                rec[f"mid_{off}"] = _r(mid[idx], 4) if idx < n and mid[idx] > 0 else ""
            events.append(rec)

    # ---- bookDepth summary (1% and 5% bands, snapshot medians)
    depth = {"bid_1pct": [], "ask_1pct": [], "bid_5pct": [], "ask_5pct": [], "imbalance": []}
    depth_blob, _ = fetch("bookDepth", None)
    if depth_blob is not None:
        try:
            snap = {}
            with _zip_first(depth_blob) as fh:
                fh.readline()
                for line in fh:
                    p = line.decode("utf-8", "replace").strip().split(",")
                    if len(p) < 4:
                        continue
                    try:
                        pct = int(float(p[1]))
                        notional = float(p[3])
                    except ValueError:
                        continue
                    snap.setdefault(p[0], {})[pct] = notional
            for ts_key in sorted(snap):
                row = snap[ts_key]
                if -1 in row and 1 in row:
                    depth["bid_1pct"].append(row[-1])
                    depth["ask_1pct"].append(row[1])
                    if "bid" not in depth:
                        depth["bid"] = row[-1]
                    depth["imbalance"].append((row[1] - row[-1]) / (row[1] + row[-1])
                                              if row[1] + row[-1] > 0 else 0.0)
                if -5 in row and 5 in row:
                    depth["bid_5pct"].append(row[-5])
                    depth["ask_5pct"].append(row[5])
        except Exception:  # noqa: BLE001
            pass

    # ---- metrics summary
    metrics = {}
    met_blob, _ = fetch("metrics", None)
    if met_blob is not None:
        try:
            with _zip_first(met_blob) as fh:
                header = fh.readline().decode("utf-8", "replace").strip().split(",")
                last = None
                first = None
                for line in fh:
                    p = line.decode("utf-8", "replace").strip().split(",")
                    if len(p) < 8:
                        continue
                    row = dict(zip(header, p))
                    if first is None:
                        first = row
                    last = row
            if last:
                metrics = {
                    "oi_usdt": float(last.get("sum_open_interest_value", 0) or 0),
                    "oi_contracts": float(last.get("sum_open_interest", 0) or 0),
                    "ls_ratio": float(last.get("sum_taker_long_short_vol_ratio", 0) or 0),
                    "metrics_rows": None,
                }
        except Exception:  # noqa: BLE001
            pass

    # ---- day summary row
    day = {
        "symbol": sym, "day": day_iso, "trades": trades,
        "notional_usdt": _r(total_not, 2),
        "spread_bps_median": _r(_median([x for h in hours.values() for x in ([h["spread_bps_median"]] if h["spread_bps_median"] is not None else [])])),
    }
    for q in SIZES_USD:
        all_slips = []
        for h in hours.values():
            all_slips += h["slips"][q]["buy"] + h["slips"][q]["sell"]
        day[f"slip_{int(q)}_median"] = _r(_median(all_slips))
        day[f"slip_{int(q)}_p90"] = _r(_pct(all_slips, 0.9))
    day.update({
        "bookdepth_bid_1pct_usdt": _r(_median(depth["bid_1pct"]), 1),
        "bookdepth_ask_1pct_usdt": _r(_median(depth["ask_1pct"]), 1),
        "bookdepth_bid_5pct_usdt": _r(_median(depth["bid_5pct"]), 1),
        "bookdepth_ask_5pct_usdt": _r(_median(depth["ask_5pct"]), 1),
        "bookdepth_imbalance": _r(_median(depth["imbalance"]), 4),
        "metrics_oi_usdt": _r(metrics.get("oi_usdt"), 1),
        "metrics_ls_ratio": _r(metrics.get("ls_ratio"), 4),
        "raw_bytes": sizes,
    })

    hour_rows = []
    for h in range(24):
        row = hours[h]
        out = {
            "symbol": sym, "hour": h, "trades": row["trades"],
            "notional_usdt": _r(row["notional_usdt"], 1),
            "buy_notional_usdt": _r(row["buy_notional_usdt"], 1),
            "sell_notional_usdt": _r(row["sell_notional_usdt"], 1),
            "active_seconds": row["active_seconds"],
            "anchors": row["anchors"],
            "spread_n": row["spread_n"],
            "spread_bps_median": _r(row["spread_bps_median"]),
            "spread_bps_p90": _r(row["spread_bps_p90"]),
            "vol_bps": _r(row["vol_bps"]),
        }
        for q in SIZES_USD:
            vals = row["slips"][q]["buy"] + row["slips"][q]["sell"]
            out[f"slip_{int(q)}_median"] = _r(_median(vals))
            out[f"slip_{int(q)}_p90"] = _r(_pct(vals, 0.9))
            out[f"slip_{int(q)}_fill_rate"] = _r(row["filled"][q] / row["anchors"], 4) if row["anchors"] else ""
        hour_rows.append(out)

    return {"sym": sym, "day": day_iso, "day_row": day, "hour_rows": hour_rows,
            "anchors": anchors, "events": events, "raw_bytes": sizes}


# ---------------------------------------------------------------- calibration (2023 bookTicker)

def process_calibration_day(sym, day_iso):
    """Compare real top-of-book (bookTicker) with the trade-tape spread estimate."""
    day = dt.date.fromisoformat(day_iso)
    day_start = int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp())
    url = f"{BASE}/bookTicker/{sym}/{sym}-bookTicker-{day_iso}.zip"
    blob = _get(url)
    if blob is None:
        return []
    hourly = {h: {"sp": [], "bid_n": [], "ask_n": [], "rows": 0} for h in range(24)}
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        with zf.open(names[0]) as fh:
            fh.readline()
            n = 0
            for line in fh:
                n += 1
                if n % 20:
                    continue
                p = line.split(b",")
                if len(p) < 7:
                    continue
                try:
                    bid = float(p[1])
                    bqty = float(p[2])
                    ask = float(p[3])
                    aqty = float(p[4])
                    t_ms = int(p[5])
                except ValueError:
                    continue
                if bid <= 0 or ask <= bid:
                    continue
                s = t_ms // 1000 - day_start
                if s < 0 or s >= SECONDS:
                    continue
                h = s // 3600
                mid = 0.5 * (bid + ask)
                sp = (ask - bid) / mid * 1e4
                if 0 < sp < 500:
                    hourly[h]["sp"].append(sp)
                hourly[h]["bid_n"].append(bid * bqty)
                hourly[h]["ask_n"].append(ask * aqty)
                hourly[h]["rows"] += 1
    # tape spread for the same day/hour
    agg_blob = _get(f"{BASE}/aggTrades/{sym}/{sym}-aggTrades-{day_iso}.zip")
    tape_sp = {h: [] for h in range(24)}
    if agg_blob is not None:
        pq = {}
        with _zip_first(agg_blob) as fh:
            fh.readline()
            for line in fh:
                p = line.split(b",")
                if len(p) < 7:
                    continue
                try:
                    t_ms = int(p[5])
                    price = float(p[1])
                    qty = float(p[2])
                except ValueError:
                    continue
                s = t_ms // 1000 - day_start
                if s < 0 or s >= SECONDS:
                    continue
                b = pq.setdefault(s, [0.0, 0.0, 0.0, 0.0])
                side = 0 if p[6][:1] == b"t" else 1
                b[side * 2] += price * qty
                b[side * 2 + 1] += qty
        for s, (bn, bq, sn, sq) in pq.items():
            if bq > 0 and sq > 0:
                bv, sv = bn / bq, sn / sq
                m = 0.5 * (bv + sv)
                sp = (bv - sv) / m * 1e4
                if 0 < sp < 500:
                    tape_sp[s // 3600].append(sp)
    out = []
    for h in range(24):
        x = hourly[h]
        if not x["sp"]:
            continue
        out.append({
            "symbol": sym, "day": day_iso, "hour": h,
            "spread_bps_median": _r(_median(x["sp"])),
            "spread_bps_mean": _r(sum(x["sp"]) / len(x["sp"])),
            "tape_spread_bps_median": _r(_median(tape_sp[h])),
            "touch_bid_usdt_median": _r(_median(x["bid_n"]), 1),
            "touch_ask_usdt_median": _r(_median(x["ask_n"]), 1),
            "pct_touch_ge_1k": _r(sum(1 for v in x["bid_n"] + x["ask_n"] if v >= 1000) / (2 * len(x["bid_n"])), 4),
            "pct_touch_ge_10k": _r(sum(1 for v in x["bid_n"] + x["ask_n"] if v >= 10000) / (2 * len(x["bid_n"])), 4),
            "samples": x["rows"],
        })
    return out


# ---------------------------------------------------------------- main

ANCHOR_FIELDS = [
    "ts", "symbol", "mid", "bid", "ask", "spread_bps",
    "buy_flow5", "buy_flow60", "buy_fill0_off", "buy_fill1_off",
    "buy_f0_m1", "buy_f0_m5", "buy_f0_m30", "buy_f1_m1", "buy_f1_m5", "buy_f1_m30",
    "sell_flow5", "sell_flow60", "sell_fill0_off", "sell_fill1_off",
    "sell_f0_m1", "sell_f0_m5", "sell_f0_m30", "sell_f1_m1", "sell_f1_m5", "sell_f1_m30",
    "mid_ret_60", "mid_ret_300", "mid_ret_900",
]
EVENT_FIELDS = ["ts", "symbol", "side", "notional_1s", "max_print_usdt", "price",
                "same_side_prior10s", "mid_before", "mid_10", "mid_30", "mid_60",
                "mid_300", "mid_900", "mid_3600"]
HOUR_FIELDS = ["symbol", "hour", "days", "trades", "notional_usdt", "buy_notional_usdt",
               "sell_notional_usdt", "active_seconds", "anchors", "spread_n",
               "spread_bps_median", "spread_bps_p90", "slip_1000_median", "slip_1000_p90",
               "slip_1000_fill_rate", "slip_10000_median", "slip_10000_p90",
               "slip_10000_fill_rate", "slip_100000_median", "slip_100000_p90",
               "slip_100000_fill_rate", "vol_bps"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-calibration", action="store_true")
    ap.add_argument("--limit-days", type=int, default=0, help="smoke test only: N days per symbol")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--days", default="", help="comma list of YYYY-MM-DD to test (smoke only)")
    args = ap.parse_args(argv)
    os.makedirs(OUT_DIR, exist_ok=True)

    selected = select_days()
    tag_of = {}
    all_jobs = []
    for sym, picks in selected.items():
        for p in picks:
            tag_of[(sym, p["day"])] = p
    if args.days:
        want = set(args.days.split(","))
        for sym in SYMBOLS:
            for d in sorted(want):
                all_jobs.append((sym, d))
    else:
        for sym, picks in selected.items():
            use = picks[:args.limit_days] if args.limit_days else picks
            for p in use:
                all_jobs.append((sym, p["day"]))
    print(f"execution fetch: {len(all_jobs)} symbol-days, workers={args.workers}", flush=True)

    results = []
    t0 = time.time()
    with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(process_day, sym, day): (sym, day) for sym, day in all_jobs}
        for fut in concurrent.futures.as_completed(futs):
            sym, day = futs[fut]
            try:
                res = fut.result()
            except Exception as exc:  # noqa: BLE001
                print(f"  ERROR {sym} {day}: {type(exc).__name__}: {exc}", flush=True)
                continue
            print(f"  done {sym} {day} trades={res.get('day_row', {}).get('trades')} "
                  f"anchors={len(res.get('anchors', []))} events={len(res.get('events', []))} "
                  f"[{time.time() - t0:.0f}s]", flush=True)
            if "error" not in res:
                results.append(res)

    if not results:
        print("no data fetched", file=sys.stderr)
        return 1

    # merge hour rows across days
    hour_acc = {}
    for res in results:
        for row in res["hour_rows"]:
            key = (row["symbol"], row["hour"])
            a = hour_acc.get(key)
            if a is None:
                a = hour_acc[key] = {"symbol": key[0], "hour": key[1], "days": 0, "trades": 0, "notional_usdt": 0.0,
                                    "buy_notional_usdt": 0.0, "sell_notional_usdt": 0.0,
                                    "active_seconds": 0, "anchors": 0, "spread_n": 0}
            a["days"] += 1
            a["trades"] += row["trades"]
            a["notional_usdt"] += row["notional_usdt"] or 0.0
            a["buy_notional_usdt"] += row["buy_notional_usdt"] or 0.0
            a["sell_notional_usdt"] += row["sell_notional_usdt"] or 0.0
            a["active_seconds"] += row["active_seconds"]
            a["anchors"] += row["anchors"]
            a["spread_n"] += row["spread_n"]
            for k in ("spread_bps_median", "spread_bps_p90", "vol_bps",
                      "slip_1000_median", "slip_1000_p90", "slip_10000_median",
                      "slip_10000_p90", "slip_100000_median", "slip_100000_p90",
                      "slip_1000_fill_rate", "slip_10000_fill_rate", "slip_100000_fill_rate"):
                if row[k] != "" and row[k] is not None:
                    a.setdefault("_vals_" + k, []).append(row[k])

    def agg_vals(a, k):
        vals = a.get("_vals_" + k) or []
        if not vals:
            return ""
        if k.endswith("fill_rate"):
            return _r(sum(vals) / len(vals), 4)
        return _r(_median(vals))

    hour_out = []
    for key in sorted(hour_acc):
        a = hour_acc[key]
        row = {k: a.get(k, "") for k in HOUR_FIELDS if k != "days"}
        row["days"] = a["days"]
        for k in ("spread_bps_median", "spread_bps_p90", "vol_bps",
                  "slip_1000_median", "slip_1000_p90", "slip_1000_fill_rate",
                  "slip_10000_median", "slip_10000_p90", "slip_10000_fill_rate",
                  "slip_100000_median", "slip_100000_p90", "slip_100000_fill_rate"):
            row[k] = agg_vals(a, k)
        hour_out.append(row)

    # symbol_days
    day_out = []
    for res in sorted(results, key=lambda x: (x["sym"], x["day"])):
        row = dict(res["day_row"])
        tag = tag_of.get((res["sym"], res["day"]), {})
        row["tag"] = tag.get("tag", "smoke")
        row["daily_range_pct"] = _r(tag.get("range_pct"))
        day_out.append(row)
    day_fields = ["symbol", "day", "tag", "daily_range_pct", "trades", "notional_usdt",
                  "spread_bps_median", "slip_1000_median", "slip_1000_p90",
                  "slip_10000_median", "slip_10000_p90", "slip_100000_median",
                  "slip_100000_p90", "bookdepth_bid_1pct_usdt", "bookdepth_ask_1pct_usdt",
                  "bookdepth_bid_5pct_usdt", "bookdepth_ask_5pct_usdt",
                  "bookdepth_imbalance", "metrics_oi_usdt", "metrics_ls_ratio"]
    with open(os.path.join(OUT_DIR, "symbol_days.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=day_fields, extrasaction="ignore")
        w.writeheader()
        for row in day_out:
            w.writerow(row)
    with open(os.path.join(OUT_DIR, "hour_cost.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=HOUR_FIELDS, extrasaction="ignore")
        w.writeheader()
        for row in hour_out:
            w.writerow(row)

    # anchors
    with gzip.open(os.path.join(OUT_DIR, "anchors.csv.gz"), "wt", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=ANCHOR_FIELDS, extrasaction="ignore")
        w.writeheader()
        for res in sorted(results, key=lambda x: (x["sym"], x["day"])):
            for row in res["anchors"]:
                w.writerow(row)
    # cascade events
    with open(os.path.join(OUT_DIR, "cascade_events.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=EVENT_FIELDS, extrasaction="ignore")
        w.writeheader()
        for res in sorted(results, key=lambda x: (x["sym"], x["day"])):
            for row in res["events"]:
                w.writerow(row)

    # calibration
    cal_rows = []
    if not args.skip_calibration:
        cal_jobs = [(sym, d) for sym in SYMBOLS for d in CAL_DAYS]
        print(f"calibration: {len(cal_jobs)} bookTicker days", flush=True)
        with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(process_calibration_day, sym, d): (sym, d) for sym, d in cal_jobs}
            for fut in concurrent.futures.as_completed(futs):
                sym, d = futs[fut]
                try:
                    rows = fut.result()
                except Exception as exc:  # noqa: BLE001
                    print(f"  calibration ERROR {sym} {d}: {exc}", flush=True)
                    continue
                print(f"  calibration done {sym} {d} hours={len(rows)}", flush=True)
                cal_rows += rows
        cal_rows.sort(key=lambda r: (r["symbol"], r["day"], r["hour"]))
        cal_fields = ["symbol", "day", "hour", "spread_bps_median", "spread_bps_mean",
                      "tape_spread_bps_median", "touch_bid_usdt_median", "touch_ask_usdt_median",
                      "pct_touch_ge_1k", "pct_touch_ge_10k", "samples"]
        with open(os.path.join(OUT_DIR, "bookticker_calibration.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cal_fields, extrasaction="ignore")
            w.writeheader()
            for row in cal_rows:
                w.writerow(row)

    # manifest
    raw_sizes = {}
    for res in results:
        for k, v in res.get("raw_bytes", {}).items():
            raw_sizes[k] = v
    manifest = {
        "format": "execution-data-manifest-1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": "Binance Vision public USDT-M perpetual futures daily archives (https://data.binance.vision/data/futures/um/daily/)",
        "venue_note": "Binance USDT-M perpetual futures, not Kraken and not spot. Fees on Binance are different from the Kraken paper fee assumption (taker 0.40%, maker 0.16%).",
        "availability_checked_utc": "2026-12-30",
        "availability": {
            "aggTrades": "daily 2019-12 .. 2026-12-28, all four symbols",
            "bookDepth": "daily 2023-01 .. 2026-12-28 (percentage bands 1..5%, snapshots)",
            "metrics": "daily 2023-01 .. 2026-12-28 (open interest, long/short ratios)",
            "bookTicker": "daily 2023-05-16 .. 2024-03-30 ONLY (no top-of-book for 2025-2026)",
            "liquidationSnapshot": "does not exist in the futures/um daily or monthly archive",
            "trades": "exists but not used (aggTrades is smaller and sufficient)",
        },
        "sampling": {
            "rule": "6 four-month blocks per symbol across 2025-01-01..2026-12-28; in each block the largest daily high-low range day (stress) and the smallest (calm), from data/backtest candles (60m for BTC/ETH/XRP, 15m for SOL). 12 days per symbol.",
            "days_selected_per_symbol": {sym: picks for sym, picks in selected.items()},
            "days_fetched": sorted({res["day"] for res in results}),
            "symbol_days": len(results),
            "no_filling": "No gaps are filled or interpolated. A missing archive file is skipped and noted in raw_file_bytes as absent.",
        },
        "methods": {
            "mid": "1-second mid proxy = average of the last aggressive-buy trade price (ask side) and last aggressive-sell trade price (bid side), carried forward within the day.",
            "spread": "1-second buckets that contain both an aggressive buy and an aggressive sell: (buy VWAP - sell VWAP)/mid in bps; median by hour.",
            "slippage": "Every 30 seconds: a $Q market buy consumes the next 10 seconds of aggressive-buy prints (VWAP vs mid), a market sell consumes aggressive-sell prints. Costs in bps against the order side; positive = cost. Unfilled samples are dropped and the fill rate is recorded.",
            "volatility": "realized hourly volatility from 1-minute mid log returns, in bps (sqrt of sum of squared returns).",
            "passive_fills": "Every 5 minutes a passive buy limit at the touch bid (last aggressive-sell price) and a passive sell limit at the touch ask. It fills when aggressive flow trades through the limit within 60s, with queue 0 or 1x the median 1-second same-side notional of the prior 60s. Markouts are 1s/5s/30s after the fill in bps (positive = price moved for the maker).",
            "cascade_proxy": "A liquidation file does not exist, so 'forced print' = aggressive flow in one second of at least the floor (BTC/ETH $100k, XRP/SOL $25k), top 60 seconds per side per day. mid_10..mid_3600 are later mids.",
            "calibration": "bookTicker 2023-08-17 (stress) and 2023-12-15 (calm) top-of-book quoted spreads by hour vs the aggTrades spread estimate for the same hours. These days are outside the 2025-2026 sample.",
        },
        "raw_files": {
            "stored": False,
            "note": "Raw zip files are read into memory and discarded; not committed.",
            "bytes_by_file": raw_sizes,
        },
        "files": {
            "symbol_days.csv": "per symbol-day summary",
            "hour_cost.csv": "spread, slippage per size and volatility by UTC hour",
            "anchors.csv.gz": "5-minute touch quote, passive fill model and markout records",
            "cascade_events.csv": "large aggressive print / cascade proxy events",
            "bookticker_calibration.csv": "2023 top-of-book comparison with tape estimate",
        },
    }
    with open(os.path.join(OUT_DIR, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")
    print(f"wrote {OUT_DIR}: {len(results)} symbol-days, {len(hour_out)} hour rows, "
          f"{sum(len(r['anchors']) for r in results)} anchors, "
          f"{sum(len(r['events']) for r in results)} cascade events, {len(cal_rows)} calibration rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
