"""Settings for the paper-trading bot platform. PAPER ONLY: no keys, no real orders."""

# Kraken pair names (crypto bots). Add a pair here, or use the generic rule
# "BASE/USD" -> "BASEUSD" which Kraken accepts for most coins (for example
# XRP/USD -> XRPUSD).
KRAKEN_PAIRS = {"BTC/USD": "XBTUSD", "ETH/USD": "ETHUSD", "XRP/USD": "XRPUSD"}

# Legacy single-bot settings (still used by strategy.py, backtest.py, tools/).
PAIRS = ["BTC/USD", "ETH/USD"]
CANDLE_INTERVAL = 240

# Virtual money at the start of the first bot. Nothing here is real.
STARTING_BALANCE = 10000.0

# Kraken spot fee schedule, lowest volume tier (under $10k of 30-day volume).
MAKER_FEE = 0.0025  # 0.25 percent, limit orders that rest in the book
TAKER_FEE = 0.0040  # 0.40 percent, market orders that take liquidity

# Every paper fill pays the taker fee. The maker rate is kept for a future
# limit-order version and is not used for fills today.

# Backtest only: price slip on each fill (0.05 percent, against us).
SLIPPAGE = 0.0005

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
LEGACY_STATE = "data/state.json"
LEGACY_LOG = "data/log.jsonl"
LEGACY_BOT_ID = "crypto-btc-eth"

# News and AI cost control.
NEWS_MIN_MINUTES_BETWEEN_FETCHES = 20   # at most 3 fetches an hour
NEWS_MAX_ITEMS_STORED = 30              # newest filtered headlines kept per bot
AI_MAX_HEADLINES_PER_CALL = 12          # cap per AI call
AI_MODEL = "gemini-2.5-flash"           # Google Gemini model (AI_API_KEY)
AI_TIMEOUT_SECONDS = 25
