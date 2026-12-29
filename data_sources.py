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


def get_source(name):
    """Return the source object for a bot's data_source field."""
    if name == "kraken":
        return KrakenSource()
    if name == "yahoo":
        return YahooSource()
    raise SourceError(f"unknown data source {name!r} (use 'kraken' or 'yahoo')")
