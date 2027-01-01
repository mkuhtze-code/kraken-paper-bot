"""Fee maths for fast bots, shown on the dashboard, the backtest page and docs.

PAPER ONLY. Cost model (owner-approved 2026-12-30): 0.10% maker and 0.10%
taker, the Binance / Bybit spot Regular User small-account rate from
 docs/DAILY_PROFIT_FEASIBILITY.md. Slippage per fill is the measured level in
 docs/EXECUTION_EDGE.md ($10k p90: BTC 0.30 bps, ETH 0.75 bps, XRP 1.55 bps,
 SOL 1.32 bps; 1.55 bps is the default/proxy).

One "fill" is one buy or one sell. The live paper bots pay the taker fee on
every fill and no slippage. The backtest also adds slippage against us on every
fill. So one round trip (buy and sell) costs:

    taker entry + taker exit (default): 2 x (0.10% + slippage)
    maker entry (limit) + taker exit:   0.10% + 0.10% + slippage

A maker entry is a limit order at the signal price with NO entry slippage; the
exit is still a market order (taker fee plus slippage). A maker fill is not
guaranteed: the limit only fills if a later candle trades through it.
"""

from config import (DEFAULT_FEE_KEY, FEE_MODELS, FEE_SOURCE, MAKER_FEE, SLIPPAGE,
                    SLIPPAGE_SOURCE, TAKER_FEE)

FAST_TIMEFRAMES = ("15m", "1h")
FAST_ROUND_TRIPS_PER_DAY = 5

# Data source -> fee model key. Kraken prices pay Kraken Pro rates; Binance
# spot data pays Binance spot rates; Coinbase Exchange series (the backtest
# page and research data) pay Coinbase Exchange rates; Yahoo and HistData
# keep the default (Binance/Bybit 0.10%/0.10%) assumption.
DATA_SOURCE_FEES = {"kraken": "kraken", "binance": "binance", "bybit": "bybit", "coinbase": "coinbase"}


def fee_model_for(source):
    """Fee model dict for a data source or venue name."""
    key = str(source or "").strip().lower()
    key = DATA_SOURCE_FEES.get(key, DEFAULT_FEE_KEY if key in ("", "yahoo", "histdata") else key)
    if key not in FEE_MODELS:
        key = DEFAULT_FEE_KEY
    m = dict(FEE_MODELS[key])
    m["key"] = key
    return m


def fee_model_for_venue(venue):
    """Fee model for a backtest data venue label (for example 'Coinbase Exchange')."""
    v = str(venue or "").lower()
    if "kraken" in v:
        return fee_model_for("kraken")
    if "coinbase" in v:
        return fee_model_for("coinbase")
    if "bybit" in v:
        return fee_model_for("bybit")
    if "binance" in v:
        return fee_model_for("binance")
    return fee_model_for(DEFAULT_FEE_KEY)


# Actual data source of each cached series file. The fee must follow the
# exchange the candles really came from (docs/FEE_AUDIT.md, 2027-01-01).
#   * 8 altcoin 15m CSVs: Binance Vision spot USDT pairs (fetch_binance_15m.py,
#     data/backtest/manifest.json) -> Binance spot 0.10/0.10.
#   * BTC/ETH/XRP CSVs (15m, 1h, 4h, 1d): Coinbase Exchange (fetch_history.py,
#     data/backtest/sources.json) -> Coinbase Exchange 0.40/0.60.
#   * Stocks (Yahoo Finance) and forex (Yahoo daily / HistData 15m): no
#     exchange fee line exists in the price source; the default 0.10/0.10
#     Binance/Bybit assumption stays (ORB has its own spread model, fee 0).
BINANCE_ALT_15M = ("ADAUSD_15.csv", "AVAXUSD_15.csv", "BCHUSD_15.csv", "DOGEUSD_15.csv",
                   "DOTUSD_15.csv", "LINKUSD_15.csv", "LTCUSD_15.csv", "SOLUSD_15.csv")


def venue_for_series(name):
    """Real venue of a cached candle series file or page series id."""
    n = str(name or "").replace("\\", "/").split("/")[-1].lower()
    if n in [f.lower() for f in BINANCE_ALT_15M]:
        return "binance"
    if n.startswith(("btc", "eth", "xrp")) and (n.endswith(".csv") or n.endswith(".json") or "-" in n):
        return "coinbase"
    if n.startswith(("nvda", "eurusd", "gbpusd", "usdjpy", "aapl", "amzn", "googl", "meta", "msft", "spy")):
        return "yahoo" if n.endswith(".csv") or n.endswith(".json") else DEFAULT_FEE_KEY
    if n in ("btc", "eth", "xrp"):
        return "coinbase"
    return DEFAULT_FEE_KEY


def fee_model_for_series(name):
    """Fee model of the exchange the cached series really comes from."""
    return fee_model_for(venue_for_series(name))


def round_trip_pct(fee=TAKER_FEE, slippage=SLIPPAGE):
    """Cost of one buy and one sell, in percent of the stake (2 x fee + slippage)."""
    return 2.0 * (float(fee) + float(slippage)) * 100.0


def source_round_trip_pct(source, maker_entry=False, slippage=SLIPPAGE):
    """Round trip cost in percent for a data source's fee model."""
    m = fee_model_for(source)
    if maker_entry:
        return (m["maker_fee"] + m["taker_fee"] + float(slippage)) * 100.0
    return round_trip_pct(m["taker_fee"], slippage)


def daily_cost_pct(round_trips_per_day, fee=TAKER_FEE, slippage=SLIPPAGE):
    """Cost of N round trips in one day, in percent of the stake."""
    return round_trip_pct(fee, slippage) * float(round_trips_per_day)


def maker_round_trip_pct(slippage=SLIPPAGE, taker=TAKER_FEE, maker=MAKER_FEE):
    """One round trip with a maker entry (limit, no entry slip) and a taker exit."""
    return (float(maker) + float(taker)) * 100.0 + float(slippage) * 100.0


def entry_cost_pct(maker_entry=False, slippage=SLIPPAGE, maker=MAKER_FEE, taker=TAKER_FEE):
    """Cost of one entry fill in percent of the notional."""
    if maker_entry:
        return float(maker) * 100.0
    return (float(taker) + float(slippage)) * 100.0


def exit_cost_pct(maker_entry=False, slippage=SLIPPAGE, taker=TAKER_FEE):
    """Cost of one exit fill in percent of the notional (always taker + slip)."""
    return (float(taker) + float(slippage)) * 100.0


def round_trip_for(maker_entry=False, slippage=SLIPPAGE, maker=MAKER_FEE, taker=TAKER_FEE):
    """Round trip cost in percent for the entry mode a bot uses."""
    return entry_cost_pct(maker_entry, slippage, maker, taker) + exit_cost_pct(maker_entry, slippage, taker)


def trades_per_day(trades, first_ts, now_ts):
    """Closed trades per day since the bot started. One day is the minimum."""
    if not first_ts:
        return float(trades)
    days = max((float(now_ts) - float(first_ts)) / 86400.0, 1.0)
    return float(trades) / days


def fee_warning_text(timeframe, source=None):
    """Plain fee warning for fast bots (15m, 1h). Empty string for slower bots."""
    if timeframe not in FAST_TIMEFRAMES:
        return ""
    m = fee_model_for(source)
    maker, taker = m["maker_fee"], m["taker_fee"]
    rt = round_trip_pct(taker)
    five = daily_cost_pct(FAST_ROUND_TRIPS_PER_DAY, taker)
    return (f"Fast bot ({timeframe} candles): {taker * 100:.2f}% taker fee per fill plus "
            f"{SLIPPAGE * 10000:.2f} bps ({SLIPPAGE * 100:.4f}%) measured slippage per fill "
            f"= about {rt:.3f}% of the stake per round trip (buy and sell). "
            f"{FAST_ROUND_TRIPS_PER_DAY} round trips a day costs about {five:.2f}% of the stake a day. "
            f"Fee model: {m['label']}: {maker * 100:.2f}% maker / {taker * 100:.2f}% taker. "
            f"Fee source: {m['source']}. Slippage source: {SLIPPAGE_SOURCE}. "
            f"A maker entry (limit order) cuts the round trip to about "
            f"{maker_round_trip_pct(taker=taker, maker=maker):.3f}% if it fills. "
            f"A fast bot can trade many times a day; fees can eat the account.")


def maker_note_text(source=None):
    """Plain maker-entry explanation for the fee model of a data source."""
    m = fee_model_for(source)
    maker, taker = m["maker_fee"], m["taker_fee"]
    return (f"Maker entry mode: a limit order at the signal price pays {maker * 100:.2f}% on entry "
            f"and the exit still pays taker {taker * 100:.2f}% plus measured slippage, so a round trip "
            f"costs about {maker_round_trip_pct(taker=taker, maker=maker):.3f}% of the stake instead of "
            f"{round_trip_pct(taker):.3f}%. "
            f"A maker fill is not guaranteed: the limit only fills if a later candle trades through it "
            f"within 3 candles, otherwise it is cancelled. Existing bots keep the taker default. "
            f"Fee model: {m['label']}: {maker * 100:.2f}% maker / {taker * 100:.2f}% taker. "
            f"Fee source: {m['source']}. Slippage source: {SLIPPAGE_SOURCE}.")
