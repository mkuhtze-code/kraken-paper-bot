"""Shared manifest and gap-check helpers for the research data files.

The manifest lives at data/backtest/manifest.json and records, for each file:
source, range, bars, gaps, missing bars and the last update time.  Gap checks
only count missing bars; they never fill or interpolate them.

Usage:
  python3 tools/research_data.py --check     # verify manifest against the CSVs
  python3 tools/research_data.py             # print the manifest summary
"""

import argparse
import csv
import datetime as dt
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST_PATH = os.path.join(ROOT, "data", "backtest", "manifest.json")
MANIFEST_FORMAT = "research-data-manifest-1"

MANIFEST_NOTES = [
    "All timestamps are UTC epoch seconds and mark the bar open.",
    "Data are stored as fetched. Missing bars are never filled or interpolated.",
    "range_start_utc and range_end_utc are the first and last bar timestamps.",
    "FX 15m files are HistData bid quotes; ask = bid + spread_pips, where spread_pips is a fixed documented estimate.",
    "Crypto 15m files are Binance spot USDT pairs (USDT is used as a USD proxy), not Coinbase or Kraken.",
    "Funding and open interest come from Binance USDT-M perpetual futures public archives.",
    "Stocks and SPY are Yahoo Finance daily chart data; weekday gaps are exchange holidays.",
]

REQUIRED_FIELDS = (
    "path", "market", "symbol", "timeframe", "source", "step_seconds", "gap_kind",
    "range_start_utc", "range_end_utc", "bars", "gaps", "missing_bars", "updated_at",
)


def fmt(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(int(ts)))


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _date(ts):
    return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).date()


def _spans_saturday(a, b):
    """True when a UTC Saturday lies between timestamps a and b (weekend closure)."""
    d = _date(a) + dt.timedelta(days=1)
    end = _date(b)
    while d <= end:
        if d.weekday() == 5:
            return True
        d += dt.timedelta(days=1)
    return False


def _weekday_runs(missing_dates):
    """Group sorted missing dates into runs of consecutive weekdays."""
    runs = []
    for day in sorted(missing_dates):
        if runs and (day - runs[-1][-1]).days <= 3:
            # Only join when every weekday between is also missing.
            between = runs[-1][-1] + dt.timedelta(days=1)
            ok = True
            while between < day:
                if between.weekday() < 5 and between not in missing_dates:
                    ok = False
                    break
                between += dt.timedelta(days=1)
            if ok:
                runs[-1].append(day)
                continue
        runs.append([day])
    return runs


def _calendar_runs(missing_dates):
    runs = []
    for day in sorted(missing_dates):
        if runs and (day - runs[-1][-1]).days == 1:
            runs[-1].append(day)
        else:
            runs.append([day])
    return runs


def gap_report(timestamps, step, kind="24x7"):
    """Count gaps for sorted bar timestamps (no filling).

    kind:
      "24x7" or "interval": every delta larger than step is a gap; missing bars
          are the expected slots strictly between the two bars.
      "fx_15m": same, but a gap that spans a UTC Saturday is a normal weekend
          closure and is not counted (holidays inside the week still count).
      "daily": calendar-day grid; missing days are gaps.
      "daily_weekday": Monday-Friday grid; missing weekdays (exchange holidays)
          are gaps.
    """
    ts = sorted(int(t) for t in timestamps)
    out = {
        "bars": len(ts),
        "first": ts[0] if ts else None,
        "last": ts[-1] if ts else None,
        "gaps": 0,
        "missing_bars": 0,
        "gap_examples": [],
    }
    if len(ts) < 2:
        return out
    if kind in ("24x7", "interval", "fx_15m"):
        for a, b in zip(ts, ts[1:]):
            delta = b - a
            if delta <= step:
                continue
            if kind == "fx_15m" and _spans_saturday(a, b):
                continue
            missing = delta // step - 1
            if missing <= 0:
                continue
            out["gaps"] += 1
            out["missing_bars"] += missing
            if len(out["gap_examples"]) < 5:
                out["gap_examples"].append({
                    "after_utc": fmt(a), "before_utc": fmt(b), "missing_bars": missing,
                })
        return out
    if kind in ("daily", "daily_weekday"):
        actual = {_date(t) for t in ts}
        day = _date(ts[0])
        end = _date(ts[-1])
        missing = set()
        while day <= end:
            if kind == "daily" or day.weekday() < 5:
                if day not in actual:
                    missing.add(day)
            day += dt.timedelta(days=1)
        runs = _calendar_runs(missing) if kind == "daily" else _weekday_runs(missing)
        out["gaps"] = len(runs)
        out["missing_bars"] = len(missing)
        for run in runs[:5]:
            out["gap_examples"].append({
                "from_utc": run[0].isoformat(), "to_utc": run[-1].isoformat(),
                "missing_bars": len(run),
            })
        return out
    raise ValueError(f"unknown gap kind: {kind}")


def read_timestamps(path):
    ts = []
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header or header[0] != "t":
            raise ValueError(f"{path}: first column must be t (header {header!r})")
        for row in reader:
            if row:
                ts.append(int(row[0]))
    return ts


def load_manifest(path=None):
    path = path or MANIFEST_PATH
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {"format": MANIFEST_FORMAT, "generated_at": None, "notes": list(MANIFEST_NOTES), "files": {}}


def save_manifest(manifest, path=None):
    path = path or MANIFEST_PATH
    files = manifest.get("files", {})
    manifest["format"] = MANIFEST_FORMAT
    manifest["notes"] = list(MANIFEST_NOTES)
    manifest["files"] = {k: files[k] for k in sorted(files)}
    stamps = [v.get("updated_at") for v in files.values() if v.get("updated_at")]
    manifest["generated_at"] = max(stamps) if stamps else manifest.get("generated_at")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")


def update_manifest_entry(filename, entry, manifest_path=None):
    """Add or replace one file entry in data/backtest/manifest.json."""
    manifest = load_manifest(manifest_path)
    entry = dict(entry)
    entry.setdefault("path", f"data/backtest/{filename}")
    entry.setdefault("updated_at", now_iso())
    manifest.setdefault("files", {})[filename] = entry
    save_manifest(manifest, manifest_path)
    return entry


def entry_for_csv(filename, timestamps, step, kind, **meta):
    """Build a manifest entry from the CSV timestamps and its gap check."""
    rep = gap_report(timestamps, step, kind)
    if not timestamps:
        raise ValueError(f"{filename}: no bars")
    entry = {
        "path": f"data/backtest/{filename}" if "/" not in filename else filename,
        "step_seconds": int(step),
        "gap_kind": kind,
        "range_start_utc": fmt(rep["first"]),
        "range_end_utc": fmt(rep["last"]),
        "bars": rep["bars"],
        "gaps": rep["gaps"],
        "missing_bars": rep["missing_bars"],
        "gap_examples": rep["gap_examples"],
        "updated_at": now_iso(),
    }
    entry.update(meta)
    return entry


def check_manifest(manifest_path=None, root=None):
    """Return a list of error strings; empty means manifest matches the CSVs."""
    root = root or ROOT
    manifest = load_manifest(manifest_path)
    errors = []
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        return ["manifest has no files"]
    for name, entry in sorted(files.items()):
        missing_keys = [k for k in REQUIRED_FIELDS if k not in entry]
        if missing_keys:
            errors.append(f"{name}: missing manifest fields {missing_keys}")
            continue
        rel = entry["path"]
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            errors.append(f"{name}: file not found: {rel}")
            continue
        try:
            ts = read_timestamps(path)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: cannot read CSV: {exc}")
            continue
        if not ts:
            errors.append(f"{name}: CSV has no bars")
            continue
        if len(ts) != len(set(ts)):
            errors.append(f"{name}: duplicate timestamps in CSV")
        if ts != sorted(ts):
            errors.append(f"{name}: timestamps are not sorted")
        rep = gap_report(ts, int(entry["step_seconds"]), entry["gap_kind"])
        checks = {
            "bars": (entry["bars"], rep["bars"]),
            "gaps": (entry["gaps"], rep["gaps"]),
            "missing_bars": (entry["missing_bars"], rep["missing_bars"]),
            "range_start_utc": (entry["range_start_utc"], fmt(rep["first"])),
            "range_end_utc": (entry["range_end_utc"], fmt(rep["last"])),
        }
        for key, (recorded, actual) in checks.items():
            if recorded != actual:
                errors.append(f"{name}: {key} manifest={recorded!r} actual={actual!r}")
    return errors


def manifest_summary(path=None):
    manifest = load_manifest(path)
    rows = []
    for name, entry in sorted(manifest.get("files", {}).items()):
        rows.append({
            "file": name,
            "bars": entry.get("bars"),
            "start": entry.get("range_start_utc"),
            "end": entry.get("range_end_utc"),
            "gaps": entry.get("gaps"),
            "missing": entry.get("missing_bars"),
            "source": entry.get("source", ""),
        })
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check or show the research data manifest.")
    parser.add_argument("--check", action="store_true", help="verify manifest fields against the CSV files")
    parser.add_argument("--manifest", default=MANIFEST_PATH)
    args = parser.parse_args(argv)
    if args.check:
        errors = check_manifest(args.manifest)
        if errors:
            print("MANIFEST CHECK FAILED")
            for err in errors:
                print("  " + err)
            return 1
        print(f"manifest OK ({len(load_manifest(args.manifest).get('files', {}))} files)")
        return 0
    manifest = load_manifest(args.manifest)
    print(f"manifest: {args.manifest}")
    print(f"generated_at: {manifest.get('generated_at')}")
    for row in manifest_summary(args.manifest):
        print(f"  {row['file']:<36} bars={row['bars']:<7} gaps={row['gaps']:<3} missing={row['missing']:<6} "
              f"{row['start']} -> {row['end']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
