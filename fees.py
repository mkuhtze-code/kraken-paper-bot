"""Fee maths for fast bots, shown on the dashboard, the backtest page and docs.

PAPER ONLY. One "fill" is one buy or one sell. The live paper bots pay the
taker fee (0.40%) on every fill and no slippage. The backtest also adds 0.05%
slippage against us on every fill. So one round trip (buy and sell) costs:

    taker (live paper bots, backtest): 2 x (0.40% + 0.05%) = 0.90% of the stake
    live paper bot fill only:          2 x 0.40%            = 0.80% of the stake
    maker (limit order, comparison):   2 x (0.25% + 0.05%) = 0.60% of the stake

The fee is charged on the whole stake (the money put into the trade), not on
the 1% risk at the stop. A fast bot with a tight ATR stop can hold a large
stake, so fees can be much bigger than the risk per trade. The fee assumption
is NOT lowered for fast bots: 0.40% taker and 0.05% slippage stay.
"""

from config import MAKER_FEE, SLIPPAGE, TAKER_FEE

FAST_TIMEFRAMES = ("15m", "1h")
FAST_ROUND_TRIPS_PER_DAY = 5


def round_trip_pct(fee=TAKER_FEE, slippage=SLIPPAGE):
    """Cost of one buy and one sell, in percent of the stake. 0.40% + 0.05% each way = 0.90%."""
    return 2.0 * (float(fee) + float(slippage)) * 100.0


def daily_cost_pct(round_trips_per_day, fee=TAKER_FEE, slippage=SLIPPAGE):
    """Cost of N round trips in one day, in percent of the stake."""
    return round_trip_pct(fee, slippage) * float(round_trips_per_day)


def maker_round_trip_pct(slippage=SLIPPAGE):
    """Comparison only: one round trip if both fills were maker (limit) orders."""
    return round_trip_pct(MAKER_FEE, slippage)


def trades_per_day(trades, first_ts, now_ts):
    """Closed trades per day since the bot started. One day is the minimum."""
    if not first_ts:
        return float(trades)
    days = max((float(now_ts) - float(first_ts)) / 86400.0, 1.0)
    return float(trades) / days


def fee_warning_text(timeframe):
    """Plain fee warning for fast bots (15m, 1h). Empty string for slower bots."""
    if timeframe not in FAST_TIMEFRAMES:
        return ""
    rt = round_trip_pct()
    five = daily_cost_pct(FAST_ROUND_TRIPS_PER_DAY)
    return (f"Fast bot ({timeframe} candles): 0.40% fee per fill plus 0.05% slippage per fill "
            f"= about {rt:.2f}% of the stake per round trip (buy and sell). "
            f"{FAST_ROUND_TRIPS_PER_DAY} round trips a day costs about {five:.1f}% of the stake a day. "
            f"The live paper bot pays the 0.40% taker fee each way (0.80% per round trip, no slippage). "
            f"A fast bot can trade many times a day; fees can eat the account.")


def maker_note_text():
    """Labelled maker-fee comparison. Never used for the live paper bots."""
    return (f"Maker comparison only: a limit order that rests in the book pays 0.25% per fill, so a round trip "
            f"costs about {maker_round_trip_pct():.2f}% of the stake instead of {round_trip_pct():.2f}%. "
            f"A maker fill is not guaranteed, and the live paper bots pay taker 0.40%.")
