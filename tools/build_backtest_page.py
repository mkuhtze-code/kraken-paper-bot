"""Build the files the backtest page (docs/backtest.html) loads.

READ ONLY. This script only reads candles in data/backtest/ and writes files
under docs/data/backtest/. It never touches a bot's state or wallet.

What it writes
--------------
docs/data/backtest/<id>.json   one compact candle file per symbol/timeframe:
    timestamps (a start time + step, or a full array when the grid has gaps)
    and open/high/low/close as base64 little-endian 32-bit integers, scaled by
    10^<dec> (so BTC/USD is stored to cents, EUR/USD to 1e-5).
docs/data/backtest/index.json  instruments, the live default settings of each
    bot (from data/bots.json + profiles.py), the data range and venue of each
    series, the split dates, and the default result (stats only).

The page runs the rules itself in the browser on the selected candle file
(docs/backtest-engine.js, a copy of bt_engine.py). No result is precomputed for
custom settings, so the trade list is always exact for the chosen dates and
settings.

Usage: python3 tools/build_backtest_page.py
"""

import base64
import csv
import json
import os
import struct
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bt_engine  # noqa: E402
import config  # noqa: E402
import profiles  # noqa: E402
import registry  # noqa: E402
import research  # noqa: E402

SRC_DIR = os.path.join(ROOT, "data", "backtest")
OUT_DIR = os.path.join(ROOT, "docs", "data", "backtest")
BARS_4H = 4 * 3600

# Candles: id -> how to read the CSV and what to say on the page about it.
SERIES = {
    "btc-4h": {"csv": "BTCUSD_240.csv", "key": "BTC/USD", "symbol": "BTC/USD", "market": "crypto", "tf": "4h",
               "step": BARS_4H, "dec": 2, "venue": "Coinbase Exchange (BTC-USD)",
               "source": "Coinbase Exchange public candles API, hourly resampled to 4h UTC"},
    "eth-4h": {"csv": "ETHUSD_240.csv", "key": "ETH/USD", "symbol": "ETH/USD", "market": "crypto", "tf": "4h",
               "step": BARS_4H, "dec": 2, "venue": "Coinbase Exchange (ETH-USD)",
               "source": "Coinbase Exchange public candles API, hourly resampled to 4h UTC"},
    "xrp-4h": {"csv": "XRPUSD_240.csv", "key": "XRP/USD", "symbol": "XRP/USD", "market": "crypto", "tf": "4h",
               "step": BARS_4H, "dec": 4, "venue": "Coinbase Exchange (XRP-USD, from 2019-02-26)",
               "source": "Coinbase Exchange public candles API, hourly resampled to 4h UTC"},
    "nvda-1d": {"csv": "NVDA_1440.csv", "key": "NVDA", "symbol": "NVDA", "market": "stock", "tf": "1d",
                "step": 86400, "dec": 2, "venue": "Yahoo Finance daily candles for NVDA (Nasdaq listing, USD)",
                "source": "Yahoo Finance public chart JSON, range=10y interval=1d, today's open bar dropped"},
    "eurusd-1d": {"csv": "EURUSD_1440.csv", "key": "EUR/USD", "symbol": "EUR/USD", "market": "forex", "tf": "1d",
                  "step": 86400, "dec": 5, "venue": "Yahoo Finance daily candles for EURUSD=X (EUR/USD spot)",
                  "source": "Yahoo Finance public chart JSON, range=10y interval=1d, today's open bar dropped"},
}

# What the owner can pick. "live" = the bot's profile and wallet from data/bots.json.
INSTRUMENTS = [
    {"id": "bot1", "label": "Bot 1: Crypto BTC/ETH (BTC/USD + ETH/USD, 4h)", "market": "crypto",
     "bot_id": "crypto-btc-eth", "profile": "crypto-btceth-v2", "series": ["btc-4h", "eth-4h"]},
    {"id": "crypto-xrp", "label": "Crypto XRP (XRP/USD, 4h)", "market": "crypto",
     "bot_id": "crypto-xrp", "profile": "crypto", "series": ["xrp-4h"]},
    {"id": "stock-nvda", "label": "Stock NVDA (NVDA, daily)", "market": "stock",
     "bot_id": "stock-nvda", "profile": "stock", "series": ["nvda-1d"]},
    {"id": "forex-eurusd", "label": "Forex EUR/USD (EUR/USD, daily)", "market": "forex",
     "bot_id": "forex-eurusd", "profile": "forex", "series": ["eurusd-1d"]},
    {"id": "btc-4h", "label": "BTC/USD alone (4h, crypto profile - no live bot uses this)", "market": "crypto",
     "bot_id": None, "profile": "crypto", "series": ["btc-4h"]},
    {"id": "eth-4h", "label": "ETH/USD alone (4h, crypto profile - no live bot uses this)", "market": "crypto",
     "bot_id": None, "profile": "crypto", "series": ["eth-4h"]},
]


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def iso_minute(ts):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts))


def load_csv(name):
    path = os.path.join(SRC_DIR, name)
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out.append({"t": int(row["t"]), "o": float(row["o"]), "h": float(row["h"]),
                        "l": float(row["l"]), "c": float(row["c"])})
    out.sort(key=lambda b: b["t"])
    return out


def pack_ints(values):
    return base64.b64encode(struct.pack("<" + "I" * len(values), *values)).decode("ascii")


def encode_series(sid, spec, bars):
    if not bars:
        raise RuntimeError(f"no candles for {sid} ({spec['csv']})")
    scale = 10 ** spec["dec"]
    n = len(bars)

    def to_int(v):
        return max(0, min(0xFFFFFFFF, int(round(v * scale))))

    step = spec["step"]
    t0 = bars[0]["t"]
    overrides = []
    t_mode = "grid"
    for i, b in enumerate(bars):
        if b["t"] != t0 + i * step:
            overrides.append(i)
            overrides.append(b["t"])
    # A grid with many gaps is bigger than a plain timestamp array.
    if len(overrides) > n // 10:
        t_mode = "array"
    doc = {
        "format": "btpage-1", "key": spec["key"], "symbol": spec["symbol"], "label": spec["symbol"],
        "market": spec["market"], "tf": spec["tf"], "step": step, "n": n, "dec": spec["dec"],
        "t_mode": t_mode, "t0": t0,
        "o": pack_ints([to_int(b["o"]) for b in bars]),
        "h": pack_ints([to_int(b["h"]) for b in bars]),
        "l": pack_ints([to_int(b["l"]) for b in bars]),
        "c": pack_ints([to_int(b["c"]) for b in bars]),
        "start_utc": iso(bars[0]["t"]), "end_utc": iso(bars[-1]["t"] + step),
        "venue": spec["venue"], "source": spec["source"],
    }
    if t_mode == "array":
        doc["t"] = pack_ints([b["t"] for b in bars])
    elif overrides:
        doc["overrides"] = overrides
    return doc


def live_settings(bot_entry, profile_name):
    """The settings a bot runs today, in the backtest page's parameter names."""
    profile = profiles.get_profile(profile_name)
    wallet = float(bot_entry["wallet"]) if bot_entry else config.STARTING_BALANCE
    return {
        "entry_ma": profile["ma_period"], "exit_ma": profile["exit_ma"], "breakout": profile["breakout"],
        "slope_lb": profile["slope_lb"], "atr_period": profile["atr_period"],
        "stop_mode": profile["stop_mode"], "stop_value": profile["stop_value"],
        "risk_pct": profile["risk_pct"], "fee": config.TAKER_FEE, "slippage": config.SLIPPAGE,
        "starting_balance": wallet,
    }


def public_stats(stats):
    """Stats without the trade lists (the page recomputes those)."""
    return {k: v for k, v in stats.items() if k not in ("biggest_wins", "biggest_losses")}


def build(out_dir=OUT_DIR, src_dir=SRC_DIR, write=True):
    global SRC_DIR
    SRC_DIR = src_dir
    os.makedirs(out_dir, exist_ok=True)
    reg = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
    bots = {b["id"]: b for b in reg["bots"]}

    decoded = {}
    enc = {}
    series_meta = {}
    for sid, spec in SERIES.items():
        bars = load_csv(spec["csv"])
        doc = encode_series(sid, spec, bars)
        enc[sid] = doc
        decoded[sid] = bt_engine.decode_series(doc)
        b64 = sum(len(doc[k]) for k in ("o", "h", "l", "c"))
        series_meta[sid] = {
            "file": f"{sid}.json", "label": spec["symbol"], "symbol": spec["symbol"], "market": spec["market"],
            "tf": spec["tf"], "bars": doc["n"], "dec": spec["dec"],
            "start_utc": doc["start_utc"], "end_utc": doc["end_utc"], "start_ts": bars[0]["t"],
            "end_ts": bars[-1]["t"] + spec["step"], "venue": spec["venue"], "source": spec["source"],
            "price_decimals": spec["dec"], "candle_bytes": b64,
        }

    instruments = []
    for inst in INSTRUMENTS:
        bot = bots.get(inst["bot_id"]) if inst["bot_id"] else None
        settings = live_settings(bot, inst["profile"])
        profile = profiles.get_profile(inst["profile"])
        ser = [decoded[s] for s in inst["series"]]
        start_ts = min(series_meta[s]["start_ts"] for s in inst["series"])
        last_bar = max(b["t"] for x in ser for b in x["bars"])
        step = SERIES[inst["series"][0]]["step"]
        end_ts = last_bar + step - 1
        res = bt_engine.simulate(ser, settings, start_ts, end_ts)
        instruments.append({
            "id": inst["id"], "label": inst["label"], "market": inst["market"], "bot_id": inst["bot_id"],
            "profile": inst["profile"], "profile_label": profile.get("label", inst["profile"]),
            "symbols": [SERIES[s]["symbol"] for s in inst["series"]], "series": inst["series"],
            "default_settings": settings,
            "range": {"start_ts": start_ts, "end_ts": end_ts,
                      "start_date": iso(start_ts)[:10], "end_date": iso(last_bar)[:10]},
            "default_result": {"trades": res["stats"]["trades"], "total_return_pct": res["stats"]["total_return_pct"],
                               "max_drawdown_pct": res["stats"]["max_drawdown_pct"],
                               "win_rate_pct": res["stats"]["win_rate_pct"], "buy_hold_pct": res["stats"]["buy_hold_pct"],
                               "bars_in_range": res["stats"]["bars_in_range"]},
        })

    index = {
        "format": "btpage-1", "engine_version": bt_engine.ENGINE_VERSION,
        "generated_at": iso(int(time.time())),
        "paper_only": True,
        "how": ("The page runs the rules in your browser on the candle file you pick (same code as bt_engine.py). "
                "Candles are loaded on demand, one symbol at a time. The trade list is exact for the chosen dates "
                "and settings. The chart draws only the candles in view."),
        "splits": {"dev_start": research.START, "dev_end": research.HOLDOUT_START - 1,
                   "holdout_start": research.HOLDOUT_START, "holdout_end": research.END,
                   "dev_start_date": iso(research.START)[:10], "dev_end_date": iso(research.HOLDOUT_START - 1)[:10],
                   "holdout_start_date": iso(research.HOLDOUT_START)[:10], "holdout_end_date": iso(research.END)[:10]},
        "costs": {"fee": config.TAKER_FEE, "slippage": config.SLIPPAGE, "starting_balance": config.STARTING_BALANCE,
                  "risk_cap_pct": bt_engine.MAX_RISK_PCT},
        "fixed": {"slope_lb": 5, "atr_period": 14,
                  "note": "Every profile uses a 5-bar average slope check and ATR(14). They are fixed on the page."},
        "series": series_meta, "instruments": instruments,
    }
    if write:
        for sid, doc in enc.items():
            with open(os.path.join(out_dir, f"{sid}.json"), "w", encoding="utf-8") as fh:
                json.dump(doc, fh, separators=(",", ":"))
        with open(os.path.join(out_dir, "index.json"), "w", encoding="utf-8") as fh:
            json.dump(index, fh, indent=1)
    return index, enc


def main():
    index, enc = build()
    print("Backtest page data written to docs/data/backtest/:")
    for sid, meta in index["series"].items():
        size = os.path.getsize(os.path.join(OUT_DIR, f"{sid}.json"))
        print(f"  {sid:<12} {meta['bars']:>6} bars  {meta['start_utc'][:10]} .. {meta['end_utc'][:10]}  {size / 1024:.0f} KB")
    for inst in index["instruments"]:
        r = inst["default_result"]
        print(f"  {inst['id']:<14} default: {r['trades']:>3} trades, return {r['total_return_pct']:+.2f}%, "
              f"max DD {r['max_drawdown_pct']:.2f}%, buy&hold {r['buy_hold_pct']:+.2f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
