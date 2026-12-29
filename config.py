"""Settings for the paper-trading bot platform. PAPER ONLY: no keys, no real orders."""

# Kraken pair names (crypto bots). Add a pair here, or use the generic rule
# "BASE/USD" -> "BASEUSD" which Kraken accepts for most coins (for example
# XRP/USD -> XRPUSD).
KRAKEN_PAIRS = {"BTC/USD": "XBTUSD", "ETH/USD": "ETHUSD", "XRP/USD": "XRPUSD"}

# Legacy single-bot settings (still used by strategy.py, backtest.py, tools/).
PAIRS = ["BTC/USD", "ETH/USD"]
CANDLE_INTERVAL = 240

# Per-bot candle timeframe (data/bots.json "timeframe"). A bot looks at CLOSED
# candles of its own timeframe: 15 minutes, 1 hour, 4 hours or 1 day.
# Crypto bots can use all four. Stock and forex bots use free daily candles only.
# The runner ticks every 5 to 15 minutes, so 15m is the fastest a bot can use.
TIMEFRAMES = {"15m": 15, "1h": 60, "4h": 240, "1d": 1440}
TIMEFRAME_ORDER = ("15m", "1h", "4h", "1d")
DEFAULT_TIMEFRAME = {"crypto": "4h", "stock": "1d", "forex": "1d"}
ALLOWED_TIMEFRAMES = {"crypto": ("15m", "1h", "4h", "1d"), "stock": ("1d",), "forex": ("1d",)}

# Virtual money at the start of the first bot. Nothing here is real.
STARTING_BALANCE = 10000.0

# Kraken spot fee schedule, lowest volume tier (under $10k of 30-day volume).
MAKER_FEE = 0.0025  # 0.25 percent, limit orders that rest in the book
TAKER_FEE = 0.0040  # 0.40 percent, market orders that take liquidity

# Every paper fill pays the taker fee. The maker rate is kept for a future
# limit-order version and is not used for fills today.

# Backtest only: price slip on each fill (0.05 percent, against us).
SLIPPAGE = 0.0005

# Scheduled-run guard (see runner.py --due-check and .github/workflows/bot.yml).
# The workflow cron runs every 5 minutes; a tick is skipped when the last tick
# finished less than this many seconds ago, so late bursts do no harm.
MIN_TICK_INTERVAL_SECONDS = 600

# Rules version. Bump this when the bot-1 rules (strategy.py) change.
RULES_VERSION = 2
RULES_NAME = "v2 slow trend filter (100-bar average, 55-bar high, 5% stop)"

# Kill switch: new entries stop after this fall from a bot's equity peak.
MAX_TOTAL_DRAWDOWN_PCT = 25.0

# Platform settings (multi-bot).
REGISTRY_PATH = "data/bots.json"
BOTS_DIR = "data/bots"
DASHBOARD_PATH = "docs/data/dashboard.json"
PAUSED_FILE = "data/PAUSED"

# How old the last check may be before the dashboard says the schedule may be
# delayed. The page shows the bot state (ON/PAUSED) on its own line, so an old
# check time is never read as a pause. Kept in docs/app.js too.
STALE_AFTER_MINUTES = 45
LEGACY_STATE = "data/state.json"
LEGACY_LOG = "data/log.jsonl"
LEGACY_BOT_ID = "crypto-btc-eth"

# News and AI cost control.
NEWS_MIN_MINUTES_BETWEEN_FETCHES = 20   # at most 3 fetches an hour
NEWS_MAX_ITEMS_STORED = 30              # newest filtered headlines kept per bot
AI_MAX_HEADLINES_PER_CALL = 12          # cap per AI call
AI_MODEL = "gemini-2.5-flash"           # Google Gemini model (AI_API_KEY)
AI_TIMEOUT_SECONDS = 25
