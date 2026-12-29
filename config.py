"""Settings for the paper-trading bot. PAPER ONLY: no keys, no real orders."""

# What we trade. Long only, no leverage, no shorting.
PAIRS = ["BTC/USD", "ETH/USD"]

# Kraken names for the same pairs.
KRAKEN_PAIRS = {"BTC/USD": "XBTUSD", "ETH/USD": "ETHUSD"}

# Candle size in minutes: 240 = 4 hours.
CANDLE_INTERVAL = 240

# Virtual money at the start. Nothing here is real.
STARTING_BALANCE = 10000.0

# Kraken spot fee schedule, lowest volume tier (under $10k of 30-day volume).
# https://www.kraken.com/features/fee-schedule
MAKER_FEE = 0.0025  # 0.25 percent, limit orders that rest in the book
TAKER_FEE = 0.0040  # 0.40 percent, market orders that take liquidity

# The bot sends market orders only (entry, stop loss, trend-break exit),
# so every paper fill pays the taker fee. The maker rate is kept here for
# a future limit-order version and is not used for fills today.

# Backtest only: price slip on each fill (0.05 percent, against us).
SLIPPAGE = 0.0005

# Kill switch: new entries stop after this fall from the equity peak.
MAX_TOTAL_DRAWDOWN_PCT = 25.0
