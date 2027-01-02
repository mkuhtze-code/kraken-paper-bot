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
import fees  # noqa: E402
import profiles  # noqa: E402
import strategies  # noqa: E402
import registry  # noqa: E402
import research  # noqa: E402

SRC_DIR = os.path.join(ROOT, "data", "backtest")
OUT_DIR = os.path.join(ROOT, "docs", "data", "backtest")
BARS_4H = 4 * 3600
BARS_1H = 3600
BARS_15M = 900
BARS_1D = 86400
NOTE_15M = "15m history covers the last 12 months only (Coinbase Exchange)."
NOTE_1H = "1h history covers the last 2 years only (Coinbase Exchange)."
NOTE_BINANCE_15M = "15m history covers 2023-12-01 to 2026-12-29 (Binance spot USDT pair)."
NOTE_BINANCE_USDT = "Binance spot USDT pair; USDT is used as a USD proxy."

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
    # Fast crypto timeframes: 1h is the last 2 years, 15m is the last 12 months (XRP only).
    # Forex 15m bid quotes for the opening range breakout rule (HistData.com).
    # The ask is modelled from the fixed spread_pips estimate, not quote history.
    "eurusd-15m": {"csv": "EURUSD_15.csv", "key": "EUR/USD", "symbol": "EUR/USD", "market": "forex", "tf": "15m",
                  "step": BARS_15M, "dec": 5, "spread_pips": 0.8,
                  "venue": "HistData.com free ASCII M1 (bid quotes, fixed spread estimate)",
                  "source": "HistData.com M1 bid quotes resampled to 15m UTC; ask modelled as bid + fixed 0.8 pip spread",
                  "range_note": "FX ask is modelled from a fixed spread estimate, not real quote history; holes are skipped, never filled."},
    "gbpusd-15m": {"csv": "GBPUSD_15.csv", "key": "GBP/USD", "symbol": "GBP/USD", "market": "forex", "tf": "15m",
                  "step": BARS_15M, "dec": 5, "spread_pips": 1.2,
                  "venue": "HistData.com free ASCII M1 (bid quotes, fixed spread estimate)",
                  "source": "HistData.com M1 bid quotes resampled to 15m UTC; ask modelled as bid + fixed 1.2 pip spread",
                  "range_note": "FX ask is modelled from a fixed spread estimate, not real quote history; holes are skipped, never filled."},
    "usdjpy-15m": {"csv": "USDJPY_15.csv", "key": "USD/JPY", "symbol": "USD/JPY", "market": "forex", "tf": "15m",
                  "step": BARS_15M, "dec": 3, "spread_pips": 1.0,
                  "venue": "HistData.com free ASCII M1 (bid quotes, fixed spread estimate)",
                  "source": "HistData.com M1 bid quotes resampled to 15m UTC; ask modelled as bid + fixed 1.0 pip spread",
                  "range_note": "FX ask is modelled from a fixed spread estimate, not real quote history; holes are skipped, never filled."},
    "xrp-15m": {"csv": "XRPUSD_15.csv", "key": "XRP/USD", "symbol": "XRP/USD", "market": "crypto", "tf": "15m",
                "step": BARS_15M, "dec": 4, "venue": "Coinbase Exchange (XRP-USD, from 2019-02-26)",
                "source": "Coinbase Exchange public candles API, 15m candles, last 12 months",
                "range_note": NOTE_15M},
    "btc-1h": {"csv": "BTCUSD_60.csv", "key": "BTC/USD", "symbol": "BTC/USD", "market": "crypto", "tf": "1h",
               "step": BARS_1H, "dec": 2, "venue": "Coinbase Exchange (BTC-USD)",
               "source": "Coinbase Exchange public candles API, hourly candles, last 2 years",
               "range_note": NOTE_1H},
    "eth-1h": {"csv": "ETHUSD_60.csv", "key": "ETH/USD", "symbol": "ETH/USD", "market": "crypto", "tf": "1h",
               "step": BARS_1H, "dec": 2, "venue": "Coinbase Exchange (ETH-USD)",
               "source": "Coinbase Exchange public candles API, hourly candles, last 2 years",
               "range_note": NOTE_1H},
    "xrp-1h": {"csv": "XRPUSD_60.csv", "key": "XRP/USD", "symbol": "XRP/USD", "market": "crypto", "tf": "1h",
               "step": BARS_1H, "dec": 4, "venue": "Coinbase Exchange (XRP-USD, from 2019-02-26)",
               "source": "Coinbase Exchange public candles API, hourly candles, last 2 years",
               "range_note": NOTE_1H},
    "btc-1d": {"csv": "BTCUSD_1440.csv", "key": "BTC/USD", "symbol": "BTC/USD", "market": "crypto", "tf": "1d",
               "step": BARS_1D, "dec": 2, "venue": "Coinbase Exchange (BTC-USD)",
               "source": "Coinbase Exchange public candles API, hourly resampled to 1d UTC"},
    "eth-1d": {"csv": "ETHUSD_1440.csv", "key": "ETH/USD", "symbol": "ETH/USD", "market": "crypto", "tf": "1d",
               "step": BARS_1D, "dec": 2, "venue": "Coinbase Exchange (ETH-USD)",
               "source": "Coinbase Exchange public candles API, hourly resampled to 1d UTC"},
    "xrp-1d": {"csv": "XRPUSD_1440.csv", "key": "XRP/USD", "symbol": "XRP/USD", "market": "crypto", "tf": "1d",
               "step": BARS_1D, "dec": 4, "venue": "Coinbase Exchange (XRP-USD, from 2019-02-26)",
               "source": "Coinbase Exchange public candles API, hourly resampled to 1d UTC"},
    "btc-15m": {"csv": "BTCUSD_15.csv", "key": "BTC/USD", "symbol": "BTC/USD", "market": "crypto", "tf": "15m",
                "step": BARS_15M, "dec": 2, "venue": "Coinbase Exchange (BTC-USD)",
                "source": "Coinbase Exchange public candles API, 15m candles, last 12 months",
                "range_note": NOTE_15M},
    "eth-15m": {"csv": "ETHUSD_15.csv", "key": "ETH/USD", "symbol": "ETH/USD", "market": "crypto", "tf": "15m",
                "step": BARS_15M, "dec": 2, "venue": "Coinbase Exchange (ETH-USD)",
                "source": "Coinbase Exchange public candles API, 15m candles, last 12 months",
                "range_note": NOTE_15M},
    "sol-15m": {"csv": "SOLUSD_15.csv", "key": "SOL/USD", "symbol": "SOL/USD", "market": "crypto", "tf": "15m",
                "step": BARS_15M, "dec": 4, "venue": "Binance spot (SOL/USDT)",
                "source": "Binance Vision public spot 15m klines (USDT pair; USDT used as a USD proxy)",
                "range_note": NOTE_BINANCE_15M},
}

ALT_COINS = (("ADA", "ada", 6), ("AVAX", "avax", 2), ("BCH", "bch", 2), ("DOGE", "doge", 6),
             ("DOT", "dot", 6), ("LINK", "link", 2), ("LTC", "ltc", 2))
for _sym, _slug, _dec in ALT_COINS:
    SERIES["%s-15m" % _slug] = {
        "csv": "%sUSD_15.csv" % _sym, "key": "%s/USD" % _sym, "symbol": "%s/USD" % _sym,
        "market": "crypto", "tf": "15m", "step": BARS_15M, "dec": _dec,
        "venue": "Binance spot (%s/USDT)" % _sym,
        "source": "Binance Vision public spot 15m klines (USDT pair; USDT used as a USD proxy)",
        "range_note": NOTE_BINANCE_15M,
    }
# Daily Binance spot series for the pinbar bot's altcoins (USDT proxy for USD).
ALT_DAILY = (("SOL", "sol", 4), ("BNB", "bnb", 4), ("DOGE", "doge", 6), ("ADA", "ada", 6))
NOTE_BINANCE_1D = "Daily history covers 2023-12-01 to 2026-12-31 (Binance spot USDT pair)."
for _sym, _slug, _dec in ALT_DAILY:
    SERIES["%s-1d" % _slug] = {
        "csv": "%sUSD_1440.csv" % _sym, "key": "%s/USD" % _sym, "symbol": "%s/USD" % _sym,
        "market": "crypto", "tf": "1d", "step": BARS_1D, "dec": _dec,
        "venue": "Binance spot (%s/USDT)" % _sym,
        "source": "Binance Vision public spot 1d klines (USDT pair; USDT used as a USD proxy)",
        "range_note": NOTE_BINANCE_1D,
    }

STOCKS = (("AAPL", "aapl", "Yahoo Finance daily candles for AAPL (Nasdaq listing, USD)"),
          ("AMZN", "amzn", "Yahoo Finance daily candles for AMZN (Nasdaq listing, USD)"),
          ("GOOGL", "googl", "Yahoo Finance daily candles for GOOGL (Nasdaq listing, USD)"),
          ("META", "meta", "Yahoo Finance daily candles for META (Nasdaq listing, USD)"),
          ("MSFT", "msft", "Yahoo Finance daily candles for MSFT (Nasdaq listing, USD)"),
          ("SPY", "spy", "Yahoo Finance daily candles for SPY (NYSE Arca, SPDR S&P 500 ETF)"))
for _sym, _slug, _venue in STOCKS:
    SERIES["%s-1d" % _slug] = {
        "csv": "%s_1440.csv" % _sym, "key": _sym, "symbol": _sym, "market": "stock", "tf": "1d",
        "step": BARS_1D, "dec": 2, "venue": _venue,
        "source": "Yahoo Finance public chart JSON, range=10y interval=1d, today's open bar dropped",
    }
STOCK_SERIES = {"NVDA": "nvda-1d"}
STOCK_SERIES.update({_sym: "%s-1d" % _slug for _sym, _slug, _v in STOCKS})

# Series available per crypto symbol and timeframe (what bots and picks can use).
CRYPTO_SERIES = {
    "BTC/USD": {"15m": "btc-15m", "1h": "btc-1h", "4h": "btc-4h", "1d": "btc-1d"},
    "ETH/USD": {"15m": "eth-15m", "1h": "eth-1h", "4h": "eth-4h", "1d": "eth-1d"},
    "XRP/USD": {"15m": "xrp-15m", "1h": "xrp-1h", "4h": "xrp-4h", "1d": "xrp-1d"},
    "SOL/USD": {"15m": "sol-15m"},
}
for _sym, _slug, _dec in ALT_COINS:
    CRYPTO_SERIES["%s/USD" % _sym] = {"15m": "%s-15m" % _slug}
for _sym, _slug, _dec in ALT_DAILY:
    CRYPTO_SERIES.setdefault("%s/USD" % _sym, {})["1d"] = "%s-1d" % _slug

# Standalone picks (no live bot uses these). A live bot gets its own pick below
# from its profile, symbols and timeframe in data/bots.json.
EXTRA_INSTRUMENTS = [
    {"id": "forex-orb", "label": "Forex opening range breakout (EUR/USD + GBP/USD + USD/JPY, 15m)",
     "market": "forex", "profile": "forex-orb", "timeframe": "15m",
     "series": ["eurusd-15m", "gbpusd-15m", "usdjpy-15m"], "strategy_id": "orb"},
    {"id": "btc-4h", "label": "BTC/USD alone (4h, crypto profile - no live bot uses this)",
     "market": "crypto", "profile": "crypto", "timeframe": "4h", "series": ["btc-4h"]},
    {"id": "eth-4h", "label": "ETH/USD alone (4h, crypto profile - no live bot uses this)",
     "market": "crypto", "profile": "crypto", "timeframe": "4h", "series": ["eth-4h"]},
    {"id": "btc-1h", "label": "BTC/USD alone (1h, crypto profile - no live bot uses this)",
     "market": "crypto", "profile": "crypto", "timeframe": "1h", "series": ["btc-1h"]},
    {"id": "eth-1h", "label": "ETH/USD alone (1h, crypto profile - no live bot uses this)",
     "market": "crypto", "profile": "crypto", "timeframe": "1h", "series": ["eth-1h"]},
    {"id": "xrp-1h", "label": "XRP/USD alone (1h, crypto profile - no live bot uses this)",
     "market": "crypto", "profile": "crypto", "timeframe": "1h", "series": ["xrp-1h"]},
    {"id": "btc-1d", "label": "BTC/USD alone (1d, crypto profile - no live bot uses this)",
     "market": "crypto", "profile": "crypto", "timeframe": "1d", "series": ["btc-1d"]},
    {"id": "eth-1d", "label": "ETH/USD alone (1d, crypto profile - no live bot uses this)",
     "market": "crypto", "profile": "crypto", "timeframe": "1d", "series": ["eth-1d"]},
    {"id": "xrp-1d", "label": "XRP/USD alone (1d, crypto profile - no live bot uses this)",
     "market": "crypto", "profile": "crypto", "timeframe": "1d", "series": ["xrp-1d"]},
]
# Standalone picks for every other usable series we hold (altcoin 15m,
# BTC/ETH 15m, stock dailies). No live bot uses them.
for _sid, _spec in SERIES.items():
    if any(_sid in x["series"] for x in EXTRA_INSTRUMENTS):
        continue
    if _spec["market"] == "stock":
        _prof, _mkt = "stock", "stock"
        _label = "%s alone (1d, stock profile - no live bot uses this)" % _spec["symbol"]
    else:
        _prof, _mkt = "crypto", "crypto"
        _label = "%s alone (%s, crypto profile - no live bot uses this)" % (_spec["symbol"], _spec["tf"])
    EXTRA_INSTRUMENTS.append({"id": _sid, "label": _label, "market": _mkt, "profile": _prof,
                              "timeframe": _spec["tf"], "series": [_sid]})


def series_for_bot(bot):
    """Page candle files for a live bot's symbols and timeframe, or None."""
    if bot.get("strategy") == "orb":
        if bot["market"] != "forex" or bot["timeframe"] != "15m":
            return None
        fx = {"EUR/USD": "eurusd-15m", "GBP/USD": "gbpusd-15m", "USD/JPY": "usdjpy-15m"}
        out = []
        for sym in bot["symbols"]:
            sid = fx.get(sym)
            if not sid:
                return None
            out.append(sid)
        return out
    if bot["market"] == "crypto":
        out = []
        for sym in bot["symbols"]:
            sid = CRYPTO_SERIES.get(sym, {}).get(bot["timeframe"])
            if not sid:
                return None
            out.append(sid)
        return out
    if bot["market"] == "stock":
        out = []
        for sym in bot["symbols"]:
            sid = STOCK_SERIES.get(sym)
            if not sid:
                return None
            out.append(sid)
        return out
    if bot["market"] == "forex" and bot["symbols"] == ["EUR/USD"]:
        return ["eurusd-1d"]
    return None


def instruments_from_registry(bots_reg):
    """One pick per live bot, then the standalone picks."""
    out = []
    for bot in bots_reg["bots"]:
        series = series_for_bot(bot)
        if not series:
            continue
        # Bot 1 keeps its old page id "bot1" (links and tests use it).
        iid = "bot1" if bot["id"] == "crypto-btc-eth" else bot["id"]
        prefix = "Bot 1: " if bot["id"] == "crypto-btc-eth" else ""
        label = f"{prefix}{bot['name']} ({' + '.join(bot['symbols'])}, {bot['timeframe']})"
        out.append({"id": iid, "label": label, "market": bot["market"], "bot_id": bot["id"],
                    "profile": bot["profile"], "timeframe": bot["timeframe"], "series": series,
                    "strategy_id": bot.get("strategy_id") or strategies.strategy_for_engine(bot.get("strategy", "trend"))})
    for extra in EXTRA_INSTRUMENTS:
        item = dict(extra)
        item.setdefault("strategy_id", "trend-breakout")
        out.append(item)
    return out


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def iso_minute(ts):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts))


def load_csv(name):
    path = os.path.join(SRC_DIR, name)
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            bar = {"t": int(row["t"]), "o": float(row["o"]), "h": float(row["h"]),
                   "l": float(row["l"]), "c": float(row["c"])}
            if row.get("v") not in (None, ""):
                bar["v"] = float(row["v"])
            if row.get("spread_pips"):
                bar["spread_pips"] = float(row["spread_pips"])
            out.append(bar)
    out.sort(key=lambda b: b["t"])
    return out


def pack_ints(values):
    return base64.b64encode(struct.pack("<" + "I" * len(values), *values)).decode("ascii")


def pack_floats(values):
    return base64.b64encode(struct.pack("<" + "f" * len(values), *values)).decode("ascii")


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
    # Volume is stored as float32 only when the file has usable non-zero
    # volume (all crypto CSV files do; stock and FX files carry v=0 and stay
    # unchanged). The page engine and search use it when present.
    if any((b.get("v") or 0) != 0 for b in bars):
        doc["v"] = pack_floats([float(b.get("v") or 0.0) for b in bars])
    fm = fees.fee_model_for_series(spec["csv"])
    doc["fee_model"] = fm["label"]
    doc["fee_source"] = fm["source"]
    doc["fee_label"] = (fm["label"] + " " + format(fm["maker_fee"] * 100, ".2f") + "% maker / " +
                        format(fm["taker_fee"] * 100, ".2f") + "% taker")
    doc["fee_venue"] = fees.venue_for_series(spec["csv"])
    if spec.get("spread_pips") is not None:
        doc["spread_pips"] = spec["spread_pips"]
    if t_mode == "array":
        doc["t"] = pack_ints([b["t"] for b in bars])
    elif overrides:
        doc["overrides"] = overrides
    return doc


def live_settings(bot_entry, profile_name, market=None, timeframe=None):
    """The settings a bot runs today, in the backtest page's parameter names."""
    profile = profiles.get_profile(profile_name, market, timeframe)
    wallet = float(bot_entry["wallet"]) if bot_entry else config.STARTING_BALANCE
    if profile.get("strategy") == "pinbar":
        rs = ((bot_entry or {}).get("rule_settings") or {})
        fee_key = (bot_entry or {}).get("data_source") or "binance"
        model = fees.fee_model_for(fee_key)
        stop_atr = float(rs.get("stop_atr", profile["stop_atr"]))
        return {
            "strategy": "pinbar", "pivot_n": int(rs.get("pivot_n", profile["pivot_n"])),
            "wick_ratio": float(rs.get("wick_ratio", profile["wick_ratio"])),
            "trend_ma": int(rs.get("trend_ma", profile["trend_ma"])),
            "exit_ma": int(rs.get("exit_ma", profile["exit_ma"])),
            "stop_atr": stop_atr, "stop_mode": "atr", "stop_value": stop_atr,
            "atr_period": int(rs.get("atr_period", profile["atr_period"])),
            "risk_pct": profile["risk_pct"], "fee": model["taker_fee"], "slippage": config.SLIPPAGE,
            "starting_balance": wallet,
            "allow_shorts": bool((bot_entry or {}).get("allow_shorts", False)),
            "leverage": float((bot_entry or {}).get("leverage", 1)),
            "leverage_max": float((bot_entry or {}).get("leverage_max", (bot_entry or {}).get("leverage", 1))),
        }
    if profile.get("strategy") == "volume-breakout":
        fee_key = (bot_entry or {}).get("data_source") or "binance"
        model = fees.fee_model_for(fee_key)
        return {
            "strategy": "volume-breakout", "breakout": profile["breakout"],
            "volume_lookback": profile["volume_lookback"], "volume_factor": profile["volume_factor"],
            "volume_gate": False, "volume_direction": False, "exit_ma": profile["exit_ma"],
            "stop_mode": "atr", "stop_atr": profile["stop_value"], "stop_value": profile["stop_value"],
            "atr_period": profile["atr_period"], "risk_pct": profile["risk_pct"],
            "fee": model["taker_fee"], "slippage": config.SLIPPAGE,
            "starting_balance": wallet, "allow_shorts": False,
            "leverage": float((bot_entry or {}).get("leverage", 1)),
            "leverage_max": float((bot_entry or {}).get("leverage_max", (bot_entry or {}).get("leverage", 1))),
        }
    if profile.get("strategy") == "orb":
        return {
            "strategy": "orb", "band_candle_minutes": profile["band_candle_minutes"],
            "band_candles": profile.get("band_candles", 2), "stop_mode": profile["stop_mode"],
            "stop_atr": profile.get("stop_atr", 1.5), "atr_period": profile["atr_period"],
            "exit_mode": profile["exit_mode"], "max_band_atr": profile["max_band_atr"],
            "risk_pct": profile["risk_pct"], "slippage": profile.get("slippage", config.SLIPPAGE),
            "starting_balance": wallet, "leverage": float((bot_entry or {}).get("leverage", 1)),
            "leverage_max": float((bot_entry or {}).get("leverage_max", (bot_entry or {}).get("leverage", 1))),
            "fee": 0.0,
        }
    # Fee matches the data venue of the candle series (Coinbase Exchange for
    # crypto: 0.40% maker / 0.60% taker; 0.10%/0.10% default elsewhere).
    fee_key = (bot_entry or {}).get("data_source") or ""
    if str(fee_key).lower() not in ("kraken", "binance", "bybit", "coinbase"):
        fee_key = "coinbase" if market == "crypto" else "binance"
    model = fees.fee_model_for(fee_key)
    return {
        "entry_ma": profile["ma_period"], "exit_ma": profile["exit_ma"], "breakout": profile["breakout"],
        "entry_type": profile.get("entry_type", "breakout"),
        "slope_lb": profile["slope_lb"], "atr_period": profile["atr_period"],
        "stop_mode": profile["stop_mode"], "stop_value": profile["stop_value"],
        "take_profit_r": profile.get("take_profit_r", 0.0),
        "risk_pct": profile["risk_pct"], "fee": model["taker_fee"], "slippage": config.SLIPPAGE,
        "volume_gate": bool(profile.get("volume_gate", False)),
        "volume_lookback": profile.get("volume_lookback", 20),
        "volume_factor": profile.get("volume_factor", 1.0),
        "volume_direction": bool(profile.get("volume_direction", False)),
        "starting_balance": wallet,
        "leverage": float((bot_entry or {}).get("leverage", 1)),
        "leverage_max": float((bot_entry or {}).get("leverage_max", (bot_entry or {}).get("leverage", 1))),
    }


def public_stats(stats):
    """Stats without the trade lists (the page recomputes those)."""
    return {k: v for k, v in stats.items() if k not in ("biggest_wins", "biggest_losses")}


def research_runs(research_dir=None):
    """Summaries of the research loop runs (data/research/*.json) for the page.

    Read only. The full variant list stays in data/research/<run-id>.json; the
    page only gets the run row: date, rule, variants tried, median, share
    beating fees, chosen settings and the sealed block result once opened.
    """
    rdir = research_dir or os.path.join(ROOT, "data", "research")
    out = []
    if not os.path.isdir(rdir):
        return out
    for name in sorted(os.listdir(rdir)):
        if not name.endswith(".json"):
            continue
        with open(os.path.join(rdir, name), "r", encoding="utf-8") as fh:
            run = json.load(fh)
        if run.get("format") != "research-1":
            continue
        s = run["summary"]
        prop = run.get("proposal")
        sealed = run.get("sealed")
        chosen = None
        if prop:
            chosen = {"settings_text": bounds_text(run), "fitness_pct": prop["score"],
                      "tune_pct": prop["tune"], "prove_pct": prop["prove"],
                      "neighbours": prop.get("neighbours")}
        out.append({
            "run_id": run["run_id"], "created_at": run["created_at"], "rule": run["rule"],
            "rule_label": run.get("rule_label", ""), "market": run["market"], "timeframe": run.get("timeframe"),
            "symbols": run.get("symbols", []),
            "variants_tried": run["variants_tried"], "population": run.get("population_per_generation"),
            "generations_run": run.get("generations_run"), "stop_reason": run.get("stop_reason"),
            "median_fitness_pct": s["fitness"]["median"], "median_tune_pct": s["tune"]["median"],
            "median_prove_pct": s["prove"]["median"], "share_beat_fees": s["fitness"]["beat_fees_share"],
            "hold_tune_pct": s["tune"].get("hold_score"), "hold_prove_pct": s["prove"].get("hold_score"),
            "share_beat_hold": s["fitness"].get("beat_hold_share"),
            "chosen": chosen, "spike": bool(run.get("spike")), "spike_reason": run.get("spike_reason"),
            "sealed": None if not sealed else {
                "opened_at": sealed["opened_at"], "score_pct": sealed["score"], "hold_pct": sealed["hold_median"],
                "dd_pct": sealed["dd"], "beats_fees": sealed["beats_fees"], "beats_hold": sealed["beats_hold"],
                "variants_tried": sealed["variants_tried"]},
            "report": f"data/research/{run['run_id']}.md", "proposal_file": run.get("proposal_file"),
        })
    out.sort(key=lambda r: (r["created_at"], r["run_id"]))
    return out


def bounds_text(run):
    """Plain text of the proposed settings, in the rule's own setting order."""
    order = [s["name"] for s in run.get("bounds", {}).get("settings", [])]
    settings = (run.get("proposal") or {}).get("settings", {})
    names = order or list(settings.keys())
    return ", ".join(f"{k} {settings[k]}" for k in names)


def check_series_bars(sid, spec, bars):
    """Data check for one candle series. Returns a list of problems (empty is OK).

    Gaps are allowed: the page file stores each bar's own timestamp and never
    fills a missing bar. Volume is not used by the backtest page engine, so a
    zero volume column is not a failure (it is stated in the series notes).
    """
    problems = []
    if not bars or len(bars) < 2:
        return ["no candles"]
    last = None
    for i, b in enumerate(bars):
        t = b["t"]
        if last is not None and t <= last:
            problems.append("timestamps not increasing at bar %d" % i)
            break
        last = t
        vals = (b["o"], b["h"], b["l"], b["c"])
        if any(v != v or v <= 0 for v in vals):
            problems.append("bad price at bar %d" % i)
            break
        if b["h"] < b["l"]:
            problems.append("high below low at bar %d" % i)
            break
    return problems


def build(out_dir=OUT_DIR, src_dir=SRC_DIR, write=True):
    global SRC_DIR
    SRC_DIR = src_dir
    os.makedirs(out_dir, exist_ok=True)
    reg = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
    bots = {b["id"]: b for b in reg["bots"]}

    decoded = {}
    enc = {}
    series_meta = {}
    skipped = []
    for sid, spec in SERIES.items():
        bars = load_csv(spec["csv"])
        problems = check_series_bars(sid, spec, bars)
        if problems:
            skipped.append({"id": sid, "file": spec["csv"], "reason": "; ".join(problems)})
            continue
        doc = encode_series(sid, spec, bars)
        enc[sid] = doc
        decoded[sid] = bt_engine.decode_series(doc)
        b64 = sum(len(doc[k]) for k in ("o", "h", "l", "c"))
        fm = fees.fee_model_for_series(spec["csv"])
        series_meta[sid] = {
            "file": f"{sid}.json", "label": spec["symbol"], "symbol": spec["symbol"], "market": spec["market"],
            "tf": spec["tf"], "bars": doc["n"], "dec": spec["dec"],
            "start_utc": doc["start_utc"], "end_utc": doc["end_utc"], "start_ts": bars[0]["t"],
            "end_ts": bars[-1]["t"] + spec["step"], "venue": spec["venue"], "source": spec["source"],
            "range_note": spec.get("range_note", ""),
            "price_decimals": spec["dec"], "candle_bytes": b64,
            "venue_key": fees.venue_for_series(spec["csv"]),
            "fee_model": fm["label"], "fee_source": fm["source"],
            "fee_label": (fm["label"] + " " + format(fm["maker_fee"] * 100, ".2f") + "% maker / " +
                          format(fm["taker_fee"] * 100, ".2f") + "% taker"),
        }
        if spec.get("spread_pips") is not None:
            series_meta[sid]["spread_pips"] = spec["spread_pips"]
            series_meta[sid]["spread_model"] = "fixed spread estimate (ask = bid + spread_pips), not real quote history"
    covered_csvs = {spec["csv"] for spec in SERIES.values()}
    for name in sorted(os.listdir(src_dir)):
        if name.endswith(".csv") and name not in covered_csvs:
            skipped.append({"id": name, "file": name,
                            "reason": "not a candle series (funding / open interest research file)"})

    cost_info = {
        "fee": config.TAKER_FEE, "slippage": config.SLIPPAGE, "maker_fee": config.MAKER_FEE,
        "round_trip_taker_pct": round(fees.round_trip_pct(), 2),
        "round_trip_maker_pct": round(fees.maker_round_trip_pct(), 2),
        "maker_fill_candles": config.MAKER_FILL_CANDLES,
        "fast_round_trips_per_day": fees.FAST_ROUND_TRIPS_PER_DAY,
    }
    instruments = []
    for inst in instruments_from_registry(reg):
        if any(sid not in decoded for sid in inst["series"]):
            continue
        bot = bots.get(inst["bot_id"]) if inst.get("bot_id") else None
        tf = inst["timeframe"]
        settings = live_settings(bot, inst["profile"], inst["market"], tf)
        profile = profiles.get_profile(inst["profile"], inst["market"], tf)
        # Fee model of the real venue of the candle series (fees.py lookup):
        # Binance altcoin 15m -> Binance 0.10/0.10, Coinbase -> 0.40/0.60,
        # Yahoo/HistData -> default 0.10/0.10, ORB has no taker fee.
        first_spec = SERIES[inst["series"][0]]
        is_volume_inst = profile.get("strategy") == "volume-breakout"
        is_pinbar_inst = profile.get("strategy") == "pinbar"
        if is_volume_inst or is_pinbar_inst:
            fm = fees.fee_model_for((bot or {}).get("data_source") or "binance")
            fee_key = fm["key"]
        else:
            fm = fees.fee_model_for_series(first_spec["csv"])
            fee_key = fees.venue_for_series(first_spec["csv"])
        is_orb_inst = profile.get("strategy") == "orb"
        fee_taker = 0.0 if is_orb_inst else fm["taker_fee"]
        fee_maker = 0.0 if is_orb_inst else fm["maker_fee"]
        settings["fee"] = fee_taker
        inst_costs = dict(cost_info, fee=fee_taker, maker_fee=fee_maker,
                          round_trip_taker_pct=round(fees.round_trip_pct(fee_taker), 2),
                          round_trip_maker_pct=round(fees.maker_round_trip_pct(taker=fee_taker, maker=fee_maker), 2))
        ser = [decoded[s] for s in inst["series"]]
        start_ts = min(series_meta[s]["start_ts"] for s in inst["series"])
        last_bar = max(b["t"] for x in ser for b in x["bars"])
        step = SERIES[inst["series"][0]]["step"]
        end_ts = last_bar + step - 1
        is_orb = profile.get("strategy") == "orb"
        if is_orb:
            res = bt_engine.simulate_orb(ser, settings, start_ts, end_ts)
        else:
            res = bt_engine.simulate(ser, settings, start_ts, end_ts)
        range_notes = []
        for sid in inst["series"]:
            rn = series_meta[sid]["range_note"]
            if rn and rn not in range_notes:
                range_notes.append(rn)
        if is_pinbar_inst:
            range_notes.append("Pin bar candles: Coinbase Exchange 1d for BTC/ETH/XRP and Binance spot 1d for SOL/BNB/DOGE/ADA; "
                               "fees follow Binance spot as the bot's data source.")
        fast = tf in fees.FAST_TIMEFRAMES and not is_orb
        orb_note = ("FX ORB cost = fixed spread estimate per pair (EUR/USD 0.8, GBP/USD 1.2, USD/JPY 1.0 pips; "
                    "ask = bid + spread) + 0.05% slippage per fill; no taker fee. The FX ask is modelled "
                    "from the fixed spread estimate, not real quote history. One trade per pair per day; each "
                    "pair has its own $10,000 wallet.") if is_orb else ""
        market_label = {"crypto": "Crypto", "stock": "Stocks", "forex": "Forex"}.get(inst["market"], inst["market"])
        is_volume = profile.get("strategy") == "volume-breakout"
        page_strategy_id = "orb" if is_orb else ("crypto-volume-breakout" if is_volume else ("crypto-pinbar" if is_pinbar_inst else "trend-breakout"))
        page_strategy = strategies.get_strategy(page_strategy_id)
        bot_strategy_id = inst.get("strategy_id") or page_strategy_id
        if inst.get("bot_id"):
            _short = (bot.get("name") if bot else inst["label"])
            menu_label = _short + " · " + tf
        else:
            menu_label = " + ".join(SERIES[s]["symbol"] for s in inst["series"]) + " · " + tf
        instruments.append({
            "id": inst["id"], "label": inst["label"], "menu_label": menu_label,
            "market": inst["market"], "market_label": market_label, "bot_id": inst.get("bot_id"),
            "profile": inst["profile"], "profile_label": profile.get("label", inst["profile"]),
            "strategy": profile.get("strategy", "trend"), "strategy_id": page_strategy_id,
            "bot_strategy_id": bot_strategy_id,
            "strategy_name": page_strategy["name"], "strategy_status": page_strategy["status"],
            "strategy_status_line": page_strategy["status_line"], "timeframe": tf, "fast": fast,
            "fee_warning": "" if is_orb else fees.fee_warning_text(tf, fee_key),
            "fee_model": None if is_orb else fm["label"],
            "fee_source": None if is_orb else fm["source"],
            "fee_label": None if is_orb else (fm["label"] + " " + format(fee_maker * 100, ".2f") + "% maker / " + format(fee_taker * 100, ".2f") + "% taker"),
            "fee_range_note": " ".join(range_notes), "orb_note": orb_note,
            "day_open_utc": "22:00 UTC" if is_orb else None,
            "day_open_nz": "about 11:00 NZ in summer (NZDT), 10:00 NZ in winter (NZST)" if is_orb else None,
            "costs": dict(inst_costs, maker_note="" if is_orb else (fees.maker_note_text(fee_key) if fast else "")),
            "symbols": [SERIES[s]["symbol"] for s in inst["series"]], "series": inst["series"],
            "default_settings": settings,
            "range": {"start_ts": start_ts, "end_ts": end_ts,
                      "start_date": iso(start_ts)[:10], "end_date": iso(last_bar)[:10]},
            "default_result": {"trades": res["stats"]["trades"], "total_return_pct": res["stats"]["total_return_pct"],
                               "max_drawdown_pct": res["stats"]["max_drawdown_pct"],
                               "win_rate_pct": res["stats"]["win_rate_pct"], "buy_hold_pct": res["stats"]["buy_hold_pct"],
                               "bars_in_range": res["stats"]["bars_in_range"]},
        })

    strategies_doc = strategies.doc()
    page_engines = {"trend-breakout": "trend", "crypto-volume-breakout": "volume-breakout",
                    "crypto-pinbar": "pinbar", "fifty-ema-breakout": "fifty-ema-breakout",
                    "orb": "orb", "buy-hold": "benchmark"}
    page_notes = {"daytrade": "Precomputed on the page; not run by the in-browser engine.",
                  "trend-volume-gated": "Runs on the page when the candle file carries volume (crypto files do; stock/FX and some zero-volume fast bars do not).",
                  "buy-hold": "Benchmark only: shown beside each rule result, not a trading rule."}
    index_strategies = []
    for st in strategies.strategy_list():
        index_strategies.append({
            "id": st["id"], "name": st["name"], "engine": st["engine"], "description": st["description"],
            "markets": st["markets"], "timeframes": st["timeframes"], "status": st["status"],
            "status_line": st["status_line"], "tested_on": st.get("tested_on", ""),
            "evidence": st.get("evidence", ""), "settings": st["settings"],
            "bot_available": bool(st.get("bot_available", True)),
            "page_engine": page_engines.get(st["id"], "none"),
            "page_note": page_notes.get(st["id"], ""),
        })
    index = {
        "format": "btpage-1", "engine_version": bt_engine.ENGINE_VERSION,
        "strategy_library": {"format": strategies_doc.get("format"), "default_strategy": strategies_doc.get("default_strategy")},
        "strategies": index_strategies,
        "generated_at": iso(int(time.time())),
        "paper_only": True,
        "how": ("The page runs the rules in your browser on the candle file you pick (same code as bt_engine.py). "
                "Candles are loaded on demand, one symbol at a time. The trade list is exact for the chosen dates "
                "and settings. The chart draws only the candles in view."),
        "splits": {"dev_start": research.START, "dev_end": research.HOLDOUT_START - 1,
                   "holdout_start": research.HOLDOUT_START, "holdout_end": research.END,
                   "dev_start_date": iso(research.START)[:10], "dev_end_date": iso(research.HOLDOUT_START - 1)[:10],
                   "holdout_start_date": iso(research.HOLDOUT_START)[:10], "holdout_end_date": iso(research.END)[:10]},
        "costs": dict(cost_info, starting_balance=config.STARTING_BALANCE,
                      risk_cap_pct=bt_engine.MAX_RISK_PCT),
        "fixed": {"slope_lb": 5, "atr_period": 14,
                  "note": ("Every trend profile uses a 5-bar average slope check and ATR(14). They are fixed on the page. "
                           "The interactive backtest also runs the forex ORB rule (22:00 UTC open = 17:00 New York standard; "
                           "about 11:00 NZ in summer, 10:00 NZ in winter) on the FX 15m bid files; the FX ask is modelled from "
                           "a fixed spread estimate, not real quote history. The trend rules stay long only; day trading "
                           "(15m entries, 4h filter, long and short, 1x and 2x, taker vs maker) is precomputed by tools/daytrade_report.py.")},
        "series": series_meta, "instruments": instruments,
        "data_check": {
            "series_loaded": len(series_meta),
            "skipped": skipped,
            "notes": [
                "Every candle CSV in data/backtest/ is included unless it fails the build check (negative/zero price, high below low, unordered or duplicate timestamps). Missing bars are kept as gaps, never filled. Some Yahoo daily FX bars have a low/open or low/close rounding mismatch of a few pips; the prices are stored as fetched.",
                "Volume is used by the volume-backed breakout rule and the optional volume gate. Page candle files carry volume for crypto; stock/forex files and some crypto 15m/1h bars carry v=0 and are not excluded.",
                "Derivative funding and open-interest CSVs are research inputs, not candle series, so they are not in the picker.",
            ],
        },
    }
    day_path = os.path.join(src_dir, "daytrade_results.json")
    if os.path.exists(day_path):
        with open(day_path, "r", encoding="utf-8") as fh:
            index["daytrade"] = json.load(fh)
    index["research"] = research_runs()
    if write:
        strategies.sync_doc_copy(os.path.join(os.path.dirname(out_dir), "strategies.json"))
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
