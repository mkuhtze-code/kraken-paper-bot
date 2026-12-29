"""Kraken public market data client. Public endpoints only, no API keys."""

import json
import time
import urllib.error
import urllib.parse
import urllib.request

from config import CANDLE_INTERVAL, KRAKEN_PAIRS

BASE_URL = "https://api.kraken.com/0/public"
USER_AGENT = "kraken-paper-bot/1.0 (paper trading only; public data)"


class KrakenError(Exception):
    """Raised when Kraken data cannot be fetched after all retries."""


def request_json(url, params=None, opener=None, sleep=time.sleep, retries=3, timeout=15, backoff=1.0):
    """GET a JSON document and retry on network errors, bad JSON, or API errors.

    Raises KrakenError after the last attempt. Never raises anything else.
    """
    opener = opener or urllib.request.urlopen
    full_url = url + ("?" + urllib.parse.urlencode(params) if params else "")
    last_error = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(full_url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with opener(req, timeout=timeout) as resp:
                body = resp.read()
            data = json.loads(body.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("response is not a JSON object")
            if data.get("error"):
                raise ValueError("Kraken API error: " + "; ".join(str(e) for e in data["error"]))
            if not isinstance(data.get("result"), dict):
                raise ValueError("response has no result object")
            return data
        except Exception as exc:  # noqa: BLE001 - one bad response must not crash the run
            last_error = exc
            if attempt < retries:
                sleep(backoff * (2 ** attempt))
    raise KrakenError(f"{type(last_error).__name__}: {last_error}")


def _pair_key(result, kraken_pair):
    """Kraken result keys: 'XXBTZUSD' for XBTUSD, 'XETHZUSD' for ETHUSD."""
    if kraken_pair in result:
        return kraken_pair
    for key in result:
        if key != "last":
            return key
    raise ValueError(f"pair {kraken_pair} missing from response")


def parse_ohlc(result, kraken_pair):
    """Turn an OHLC result into closed 4h candles, oldest first.

    Kraken sends [time, open, high, low, close, vwap, volume, trades].
    The last row is the candle still in progress, so it is dropped.
    """
    key = _pair_key(result, kraken_pair)
    rows = result[key]
    if not isinstance(rows, list) or len(rows) < 2:
        raise ValueError(f"pair {kraken_pair} returned too few candles")
    candles = {}
    for row in rows[:-1]:  # drop the unfinished candle
        t = int(row[0])
        candles[t] = {
            "t": t,
            "o": float(row[1]),
            "h": float(row[2]),
            "l": float(row[3]),
            "c": float(row[4]),
            "v": float(row[6]),
        }
    out = [candles[t] for t in sorted(candles)]
    if not out or out[-1]["c"] <= 0:
        raise ValueError(f"pair {kraken_pair} returned no usable candles")
    return out


def parse_ticker(result, kraken_pair):
    """Last traded price from a Ticker result."""
    key = _pair_key(result, kraken_pair)
    price = float(result[key]["c"][0])
    if price <= 0:
        raise ValueError(f"pair {kraken_pair} returned a non-positive price")
    return price


class KrakenClient:
    """Thin wrapper: public OHLC (candles) and Ticker with retries."""

    def __init__(self, request=request_json, interval=CANDLE_INTERVAL):
        self._request = request
        self._interval = interval

    def candles(self, pair):
        """Closed 4h candles for a pair, oldest first."""
        kraken_pair = KRAKEN_PAIRS[pair]
        try:
            data = self._request(f"{BASE_URL}/OHLC", {"pair": kraken_pair, "interval": self._interval})
            return parse_ohlc(data["result"], kraken_pair)
        except KrakenError:
            raise
        except Exception as exc:  # noqa: BLE001 - wrap parse problems as data errors
            raise KrakenError(f"bad OHLC data for {pair}: {exc}") from exc

    def price(self, pair):
        """Last traded price for a pair."""
        kraken_pair = KRAKEN_PAIRS[pair]
        try:
            data = self._request(f"{BASE_URL}/Ticker", {"pair": kraken_pair})
            return parse_ticker(data["result"], kraken_pair)
        except KrakenError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise KrakenError(f"bad ticker data for {pair}: {exc}") from exc
