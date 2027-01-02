"""Free market data sources for the bots. No API keys, no accounts.

Sources (all checked live from this repo's build environment):
  * "kraken" (crypto bots): Kraken public OHLC (4-hour candles, last 720) and
    Ticker (live price). Same client the old BTC/ETH bot used.
  * "yahoo"  (stock and forex bots): Yahoo Finance public chart JSON, daily
    candles, last 2 years (range=2y, interval=1d).
    Stock symbol example: NVDA. Forex symbol example: EURUSD=X.

Stooq was tried first (as suggested) but it answers with a JavaScript browser
check from servers, so it is not usable from GitHub Actions or a build box.
See docs/PLATFORM.md.

Only CLOSED candles are returned. A daily candle counts as closed only after
its exchange day is over, so a daily bot never trades an unfinished day.
"""

import datetime as dt
import json
import os
import time
import urllib.parse
import urllib.request

from config import CANDLE_INTERVAL, KRAKEN_PAIRS, NEWS_MIN_MINUTES_BETWEEN_FETCHES  # noqa: F401
from kraken_api import KrakenClient, KrakenError

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
USER_AGENT = "Mozilla/5.0 (paper-bot platform; public data; no keys)"


class SourceError(Exception):
    """Market data could not be fetched. A tick logs it and moves on."""


def kraken_pair_name(symbol):
    """Kraken API pair name for a symbol like 'XRP/USD'."""
    if symbol in KRAKEN_PAIRS:
        return KRAKEN_PAIRS[symbol]
    if "/" in symbol and symbol.endswith("/USD"):
        return symbol.replace("/", "")  # XRP/USD -> XRPUSD, SOL/USD -> SOLUSD
    raise SourceError(f"no Kraken pair name for symbol {symbol!r}; add it to KRAKEN_PAIRS")


def yahoo_symbol_name(market, symbol):
    """Yahoo Finance symbol for a stock or forex symbol."""
    if market == "forex":
        return symbol.replace("/", "") + "=X"  # EUR/USD -> EURUSD=X
    return symbol  # NVDA -> NVDA


KRAKEN_OHLC_INTERVALS = (1, 5, 15, 30, 60, 240, 720, 1440)


class KrakenSource:
    """Crypto: closed candles (15m, 1h, 4h or 1d) and the live price from Kraken."""

    name = "kraken"

    def __init__(self, client=None, timeout_sleep=time.sleep):
        self.client = client or KrakenClient()
        self.sleep = timeout_sleep

    def candles(self, symbol, interval_minutes=CANDLE_INTERVAL):
        """Closed candles for a symbol at the Kraken interval in minutes.

        Kraken returns the last 720 candles (7.5 days at 15m, 30 days at 1h,
        120 days at 4h, 720 days at 1d) and the newest, unfinished candle is
        dropped. The runner asks for the bot's own timeframe.
        """
        kp = kraken_pair_name(symbol)
        interval = int(interval_minutes or CANDLE_INTERVAL)
        if interval not in KRAKEN_OHLC_INTERVALS:
            raise SourceError(f"Kraken does not offer an OHLC interval of {interval} minutes")
        data = self.client._request("https://api.kraken.com/0/public/OHLC",
                                    {"pair": kp, "interval": interval})
        from kraken_api import parse_ohlc
        try:
            return parse_ohlc(data["result"], kp)
        except Exception as exc:  # noqa: BLE001
            raise KrakenError(f"bad OHLC data for {symbol}: {exc}") from exc

    def price(self, symbol):
        kp = kraken_pair_name(symbol)
        data = self.client._request("https://api.kraken.com/0/public/Ticker", {"pair": kp})
        from kraken_api import parse_ticker
        try:
            return parse_ticker(data["result"], kp)
        except Exception as exc:  # noqa: BLE001
            raise KrakenError(f"bad ticker data for {symbol}: {exc}") from exc


def _get_json(url, opener=urllib.request.urlopen, retries=3, timeout=20, sleep=time.sleep):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with opener(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < retries:
                sleep(1.0 * (attempt + 1))
    raise SourceError(f"request failed after retries: {url} ({type(last).__name__}: {last})")


def parse_yahoo_daily(payload, now_ts):
    """Turn a Yahoo chart JSON into closed daily candles (oldest first)."""
    try:
        result = payload["chart"]["result"][0]
        meta = result.get("meta", {})
        stamps = result["timestamp"]
        quote = result["indicators"]["quote"][0]
        offset = int(meta.get("gmtoffset", 0) or 0)
    except Exception as exc:  # noqa: BLE001
        raise SourceError(f"unexpected Yahoo chart JSON: {exc}") from exc

    today_local = dt.datetime.fromtimestamp(now_ts + offset, dt.timezone.utc).date()
    out = {}
    for i, ts in enumerate(stamps):
        try:
            o, h, l, c = (quote["open"][i], quote["high"][i], quote["low"][i], quote["close"][i])
        except (KeyError, IndexError, TypeError):
            continue
        if None in (o, h, l, c):
            continue
        o, h, l, c = float(o), float(h), float(l), float(c)
        if min(o, h, l, c) <= 0 or h < l:
            continue
        t = int(ts)
        day_local = dt.datetime.fromtimestamp(t + offset, dt.timezone.utc).date()
        if day_local >= today_local:
            continue  # the exchange day is not over yet: candle still open
        out[t] = {"t": t, "o": o, "h": h, "l": l, "c": c, "v": 0.0}
    candles = [out[t] for t in sorted(out)]
    if not candles:
        raise SourceError("Yahoo returned no closed daily candles")
    return candles


class YahooSource:
    """Stocks and forex: closed daily candles from Yahoo Finance public chart."""

    name = "yahoo"

    def __init__(self, opener=urllib.request.urlopen, now=None, sleep=time.sleep):
        self.opener = opener
        self.now = now or time.time
        self.sleep = sleep
        self._cache = {}

    def daily(self, market, symbol):
        ysym = yahoo_symbol_name(market, symbol)
        if ysym in self._cache:
            return self._cache[ysym]
        qs = urllib.parse.urlencode({"range": "2y", "interval": "1d"})
        url = YAHOO_CHART.format(symbol=urllib.parse.quote(ysym)) + "?" + qs
        payload = _get_json(url, opener=self.opener, sleep=self.sleep)
        candles = parse_yahoo_daily(payload, int(self.now()))
        if len(candles) < 80:
            raise SourceError(f"Yahoo returned only {len(candles)} daily candles for {ysym}; need about 80")
        self._cache[ysym] = candles
        return candles


def resample_candles(candles, interval_minutes):
    """Resample older candles to a bigger UTC timeframe (15m -> 1h, 4h or 1d).

    Each bucket starts at a multiple of interval_minutes from the UTC epoch:
    open = first open, high = highest high, low = lowest low, close = last
    close, volume = sum. Missing bars are not invented; a bucket holds only
    the bars that exist. Input must be oldest first.
    """
    minutes = int(interval_minutes or 15)
    if minutes <= 0:
        raise SourceError(f"bad resample interval {interval_minutes!r}")
    step = minutes * 60
    out = []
    for c in sorted(candles, key=lambda b: b["t"]):
        bucket = (int(c["t"]) // step) * step
        if out and out[-1]["t"] == bucket:
            bar = out[-1]
            bar["h"] = max(bar["h"], c["h"])
            bar["l"] = min(bar["l"], c["l"])
            bar["c"] = c["c"]
            bar["v"] = bar.get("v", 0.0) + c.get("v", 0.0)
        else:
            out.append({"t": bucket, "o": c["o"], "h": c["h"], "l": c["l"],
                        "c": c["c"], "v": c.get("v", 0.0)})
    return out


ROOT_DIR = os.path.dirname(os.path.abspath(__file__))


class HistDataSource:
    """Forex intraday: 15m HistData bid candles from data/backtest, resampled.

    Files: data/backtest/EURUSD_15.csv, GBPUSD_15.csv, USDJPY_15.csv (columns
    t,o,h,l,c,v). The last close is the paper price (bid). No live feed: the
    committed file ends 2026-11-13, so new candles stop at that date. This is
    a paper data source only.
    """

    name = "histdata"

    def __init__(self, root=ROOT_DIR, max_bars=720):
        self.root = root
        self.max_bars = int(max_bars)
        self._raw = {}
        self._cache = {}

    def _symbol_key(self, symbol):
        return str(symbol).replace("/", "").upper()

    def _raw_candles(self, symbol):
        key = self._symbol_key(symbol)
        if key in self._raw:
            return self._raw[key]
        path = os.path.join(self.root, "data", "backtest", f"{key}_15.csv")
        if not os.path.exists(path):
            raise SourceError(f"no 15m bid data for {symbol!r} (expected {path})")
        rows = []
        with open(path, "r", encoding="utf-8") as fh:
            header = fh.readline().strip().split(",")
            idx = {name: i for i, name in enumerate(header)}
            need = ("t", "o", "h", "l", "c")
            if any(k not in idx for k in need):
                raise SourceError(f"bad forex 15m file {path}: columns {header}")
            for line in fh:
                parts = line.strip().split(",")
                if len(parts) < len(header):
                    continue
                try:
                    rows.append({"t": int(float(parts[idx["t"]])),
                                 "o": float(parts[idx["o"]]), "h": float(parts[idx["h"]]),
                                 "l": float(parts[idx["l"]]), "c": float(parts[idx["c"]]),
                                 "v": float(parts[idx["v"]]) if "v" in idx else 0.0})
                except (ValueError, IndexError):
                    continue
        rows.sort(key=lambda b: b["t"])
        if not rows:
            raise SourceError(f"no candles in forex 15m file {path}")
        self._raw[key] = rows
        return rows

    def candles(self, symbol, interval_minutes=15):
        key = (self._symbol_key(symbol), int(interval_minutes or 15))
        if key not in self._cache:
            bars = self._raw_candles(symbol)
            if key[1] != 15:
                bars = resample_candles(bars, key[1])
            self._cache[key] = bars[-self.max_bars:]
        return list(self._cache[key])

    def daily(self, market, symbol):
        return self.candles(symbol, 1440)

    def price(self, symbol):
        bars = self.candles(symbol, 15)
        return float(bars[-1]["c"])


BINANCE_BASE = "https://data-api.binance.vision"
BINANCE_INTERVALS = {15: "15m", 60: "1h", 240: "4h", 1440: "1d"}


def binance_spot_symbol(symbol):
    """Binance spot symbol for a paper symbol like 'BTC/USD' -> 'BTCUSDT'.

    USDT is used as a USD proxy, the same convention as the committed Binance
    spot 15m files in data/backtest/.
    """
    raw = str(symbol).strip().upper().replace("/", "").replace("-", "")
    if raw.endswith("USD") and not raw.endswith("USDT"):
        raw = raw[:-3] + "USDT"
    if not raw.endswith("USDT") or len(raw) < 6:
        raise SourceError(f"no Binance spot USDT pair for symbol {symbol!r}")
    return raw


def parse_binance_klines(payload, now_ts, interval_minutes=15):
    """Turn Binance klines into closed candles (oldest first).

    A kline is closed only when its close time is in the past. The unfinished
    current candle is dropped, never used.
    """
    if not isinstance(payload, list):
        raise SourceError(f"unexpected Binance klines JSON: {type(payload).__name__}")
    now_ms = int(now_ts) * 1000
    out = []
    for row in payload:
        try:
            t_open = int(row[0]) // 1000
            close_ms = int(row[6])
            o, h, l, c = float(row[1]), float(row[2]), float(row[3]), float(row[4])
            v = float(row[5])
        except (TypeError, ValueError, IndexError):
            continue
        if close_ms >= now_ms:
            continue  # candle still open
        if min(o, h, l, c) <= 0 or h < l:
            continue
        out.append({"t": t_open, "o": o, "h": h, "l": l, "c": c, "v": v})
    out.sort(key=lambda b: b["t"])
    if not out:
        raise SourceError("Binance returned no closed candles")
    return out


class BinanceSource:
    """Crypto spot: closed candles and the last price from Binance public data.

    Uses the official public market-data host data-api.binance.vision. No API
    keys, no account, no orders. The pair is the USDT spot pair (USDT as a USD
    proxy), the same as the committed Binance spot 15m data in data/backtest/.
    """

    name = "binance"

    def __init__(self, opener=urllib.request.urlopen, now=None, sleep=time.sleep, base=BINANCE_BASE):
        self.opener = opener
        self.now = now or time.time
        self.sleep = sleep
        self.base = base

    def candles(self, symbol, interval_minutes=15):
        interval = BINANCE_INTERVALS.get(int(interval_minutes or 15))
        if not interval:
            raise SourceError(f"Binance does not offer {interval_minutes}-minute candles")
        qs = urllib.parse.urlencode({"symbol": binance_spot_symbol(symbol),
                                     "interval": interval, "limit": 1000})
        url = self.base + "/api/v3/klines?" + qs
        payload = _get_json(url, opener=self.opener, sleep=self.sleep)
        return parse_binance_klines(payload, int(self.now()), int(interval_minutes or 15))

    def daily(self, market, symbol):
        """Closed daily candles (volume included), oldest first. No live price."""
        return self.candles(symbol, 1440)

    def price(self, symbol):
        qs = urllib.parse.urlencode({"symbol": binance_spot_symbol(symbol)})
        url = self.base + "/api/v3/ticker/price?" + qs
        payload = _get_json(url, opener=self.opener, sleep=self.sleep)
        try:
            return float(payload["price"])
        except (KeyError, TypeError, ValueError) as exc:
            raise SourceError(f"bad Binance ticker JSON for {symbol}: {exc}") from exc


def get_source(name):
    """Return the source object for a bot's data_source field."""
    if name == "kraken":
        return KrakenSource()
    if name == "binance":
        return BinanceSource()
    if name == "yahoo":
        return YahooSource()
    if name == "histdata":
        return HistDataSource()
    raise SourceError(f"unknown data source {name!r} (use 'kraken', 'binance', 'yahoo' or 'histdata')")
