"""Build the backtest data files from Kraken public sources.

Two sources, both Kraken:
  1. Quarterly OHLCVT archive ZIPs (4h candles, one CSV per pair inside a big
     ZIP). Only the small CSV entries we need are fetched with HTTP range
     requests, so the 500 MB ZIP itself is never downloaded.
  2. The public OHLC endpoint for the most recent closed 4h candles (720 max).
     This fills the gap from the last archive to today.

Output: data/backtest/<PAIR>_240.csv with columns t,o,h,l,c,v (UTC epoch seconds).

Usage: python tools/fetch_history.py
"""

import csv
import json
import os
import struct
import sys
import time
import urllib.parse
import urllib.request
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "data", "backtest")
ARCHIVE_URL = "https://assets.kraken.com/marketing/institutions/Kraken_OHLCVT_{quarter}.zip"
QUARTERS = ["2026Q1", "2026Q2", "2026Q3"]
KRAKEN_PAIRS = {"BTCUSD": "XBTUSD", "ETHUSD": "ETHUSD"}
UA = "kraken-paper-backtest/1.0 (public data)"


def _get(url, headers=None, timeout=60, retries=4):
    headers = dict({"User-Agent": UA}, **(headers or {}))
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.5 * (2 ** attempt))
    raise RuntimeError(f"GET failed for {url}: {last}")


def _range(url, start, end):
    return _get(url, {"Range": f"bytes={start}-{end}"})


def zip_central_directory(url):
    """Read a remote ZIP's central directory: {name: (method, csize, usize, offset)}."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as resp:
        size = int(resp.headers["Content-Length"])
    tail = _range(url, max(0, size - 65536 - 22), size - 1)
    i = tail.rfind(b"PK\x05\x06")
    if i < 0:
        raise RuntimeError(f"no ZIP end record in {url}")
    _, _, _, _, cd_size, cd_offset = struct.unpack("<HHHHII", tail[i + 4:i + 20])
    cd = _range(url, cd_offset, cd_offset + cd_size - 1)
    out, p = {}, 0
    while p < len(cd) and cd[p:p + 4] == b"PK\x01\x02":
        fields = struct.unpack("<HHHHHHIIIHHHHHII", cd[p + 4:p + 46])
        method, csize, usize, nlen, elen, clen, offset = fields[3], fields[7], fields[8], fields[9], fields[10], fields[11], fields[15]
        name = cd[p + 46:p + 46 + nlen].decode("utf-8")
        out[name] = (method, csize, usize, offset)
        p += 46 + nlen + elen + clen
    return out


def zip_extract(url, entry):
    method, csize, usize, offset = entry
    head = _range(url, offset, offset + 30 + 512)
    nlen, elen = struct.unpack("<HH", head[26:30])
    start = offset + 30 + nlen + elen
    data = _range(url, start, start + csize - 1)
    if method == 0:
        raw = data
    elif method == 8:
        raw = zlib.decompress(data, -15)
    else:
        raise RuntimeError(f"unsupported zip method {method}")
    if len(raw) != usize:
        raise RuntimeError(f"short entry: {len(raw)} != {usize}")
    return raw


def fetch_archive_candles(pair):
    """4h candles for one pair from the quarterly archives."""
    name = f"{KRAKEN_PAIRS[pair]}_240.csv"
    candles = {}
    meta = []
    for quarter in QUARTERS:
        url = ARCHIVE_URL.format(quarter=quarter)
        try:
            cd = zip_central_directory(url)
            manifest = json.loads(zip_extract(url, cd["MANIFEST.json"]).decode("utf-8"))
            text = zip_extract(url, cd[name]).decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            print(f"  {quarter}: skipped ({exc})")
            continue
        rows = list(csv.reader(text.strip().splitlines()))
        for r in rows:
            t = int(r[0])
            candles[t] = {"t": t, "o": float(r[1]), "h": float(r[2]), "l": float(r[3]), "c": float(r[4]), "v": float(r[5])}
        meta.append({"quarter": quarter, "rows": len(rows), "coverage": manifest.get("coverage"), "release": manifest.get("release")})
        print(f"  {quarter}: {len(rows)} candles, {manifest.get('coverage')}")
        time.sleep(0.5)
    return candles, meta


def fetch_rest_candles(pair):
    """Most recent closed 4h candles from the public OHLC endpoint."""
    params = urllib.parse.urlencode({"pair": KRAKEN_PAIRS[pair], "interval": 240})
    data = json.loads(_get(f"https://api.kraken.com/0/public/OHLC?{params}").decode("utf-8"))
    if data.get("error"):
        raise RuntimeError(f"Kraken API error: {data['error']}")
    result = data["result"]
    key = KRAKEN_PAIRS[pair] if KRAKEN_PAIRS[pair] in result else [k for k in result if k != "last"][0]
    rows = result[key][:-1]  # drop the unfinished candle
    return {int(r[0]): {"t": int(r[0]), "o": float(r[1]), "h": float(r[2]), "l": float(r[3]), "c": float(r[4]), "v": float(r[6])} for r in rows}


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    summary = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "pairs": {}}
    for pair in KRAKEN_PAIRS:
        print(f"{pair}:")
        candles, archive_meta = fetch_archive_candles(pair)
        rest = fetch_rest_candles(pair)
        n_archive = len(candles)
        for t, c in rest.items():
            candles.setdefault(t, c)
        merged = [candles[t] for t in sorted(candles)]
        out_path = os.path.join(OUT_DIR, f"{pair}_240.csv")
        with open(out_path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["t", "o", "h", "l", "c", "v"])
            for c in merged:
                w.writerow([c["t"], c["o"], c["h"], c["l"], c["c"], c["v"]])
        fmt = lambda ts: time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts))
        summary["pairs"][pair] = {
            "file": f"data/backtest/{pair}_240.csv",
            "candles": len(merged),
            "archive_candles": n_archive,
            "rest_candles_added": len(merged) - n_archive,
            "start_utc": fmt(merged[0]["t"]),
            "end_utc": fmt(merged[-1]["t"]),
            "archive": archive_meta,
        }
        print(f"  merged: {len(merged)} candles, {fmt(merged[0]['t'])} -> {fmt(merged[-1]['t'])} UTC")
    with open(os.path.join(OUT_DIR, "sources.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
