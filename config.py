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
# Crypto bots can use all four (Kraken OHLC). Forex bots can use all four: the
# 15m HistData bid file is resampled to 1h, 4h or 1d. Stock bots use daily
# candles only. The runner ticks every 5 minutes, so 15m is the fastest a
# bot can use.
TIMEFRAMES = {"15m": 15, "1h": 60, "4h": 240, "1d": 1440}
TIMEFRAME_ORDER = ("15m", "1h", "4h", "1d")
DEFAULT_TIMEFRAME = {"crypto": "4h", "stock": "1d", "forex": "1d"}
ALLOWED_TIMEFRAMES = {"crypto": ("15m", "1h", "4h", "1d"), "stock": ("1d",), "forex": ("15m", "1h", "4h", "1d")}

# Symbols with data in this repo, per market. A bot may use only these.
SUPPORTED_SYMBOLS = {
    "crypto": ("BTC/USD", "ETH/USD", "XRP/USD", "SOL/USD", "ADA/USD", "DOGE/USD", "BNB/USD",
               "AVAX/USD", "LINK/USD", "DOT/USD", "LTC/USD", "BCH/USD"),
    "forex": ("EUR/USD", "GBP/USD", "USD/JPY"),
    "stock": ("NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "SPY"),
}

# Accepted market names: "stocks" is an alias for the stored value "stock".
MARKET_ALIASES = {"stocks": "stock", "stock": "stock", "crypto": "crypto", "forex": "forex"}

# Virtual money at the start of the first bot. Nothing here is real.
STARTING_BALANCE = 10000.0

# Fee schedule used by the paper bots and the backtests. Small-account spot
# rate from docs/DAILY_PROFIT_FEASIBILITY.md (Part A, read 2026-12-30):
# Binance and Bybit spot Regular User is 0.10% maker / 0.10% taker.
# Taker: a market order that takes liquidity. Maker: a limit order that rests
# in the book. Paper bots use TAKER unless the bot has "maker_entry": true.
MAKER_FEE = 0.0010  # 0.10 percent, limit orders that rest in the book (default)
TAKER_FEE = 0.0010  # 0.10 percent, market orders that take liquidity (default)
FEE_SOURCE = ("Binance / Bybit spot Regular User 0.10% maker / 0.10% taker "
              "(docs/DAILY_PROFIT_FEASIBILITY.md, read 2026-12-30)")

# Fee model per price source / data venue (owner-approved accuracy fix).
# The fee must match the exchange the prices come from. Rates and sources are
# from docs/DAILY_PROFIT_FEASIBILITY.md Part A (read 2026-12-30).
FEE_MODELS = {
    "kraken": {
        "label": "Kraken Pro spot Tier 1", "maker_fee": 0.0040, "taker_fee": 0.0080,
        "source": ("Kraken Pro spot Tier 1 0.40% maker / 0.80% taker "
                   "(kraken.com/pro/fees, read 2026-12-30; docs/DAILY_PROFIT_FEASIBILITY.md Part A)"),
    },
    "coinbase": {
        "label": "Coinbase Exchange ($0K-$10K tier)", "maker_fee": 0.0040, "taker_fee": 0.0060,
        "source": ("Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker "
                   "(help.coinbase.com Exchange fees, read 2026-12-30; docs/DAILY_PROFIT_FEASIBILITY.md Part A)"),
    },
    "binance": {
        "label": "Binance spot Regular User", "maker_fee": 0.0010, "taker_fee": 0.0010,
        "source": ("Binance spot Regular User 0.10% maker / 0.10% taker "
                   "(binance.com/en/fee/schedule, read 2026-12-30; docs/DAILY_PROFIT_FEASIBILITY.md Part A)"),
    },
    "bybit": {
        "label": "Bybit spot Regular User", "maker_fee": 0.0010, "taker_fee": 0.0010,
        "source": ("Bybit spot Regular User 0.10% maker / 0.10% taker "
                   "(bybit.com/en/fee/spot, read 2026-12-30; docs/DAILY_PROFIT_FEASIBILITY.md Part A)"),
    },
}
DEFAULT_FEE_KEY = "binance"  # 0.10% / 0.10% default where no venue line exists (Yahoo, HistData)

# Slippage per fill: measured level from docs/EXECUTION_EDGE.md ($10k p90):
# BTC 0.30 bps, ETH 0.75 bps, XRP 1.55 bps, SOL 1.32 bps. 1.55 bps (the
# largest measured p90) is the conservative default and the proxy for coins
# without a measured line. A maker entry is a limit order and has no entry
# slippage; exits always pay it.
SLIPPAGE = 0.000155  # 1.55 bps
SLIPPAGE_BY_SYMBOL_BPS = {"BTC/USD": 0.30, "ETH/USD": 0.75, "XRP/USD": 1.55, "SOL/USD": 1.32}
SLIPPAGE_SOURCE = ("Measured $10k p90 slippage 0.30-1.55 bps per fill "
                   "(docs/EXECUTION_EDGE.md); 1.55 bps used where no line exists")

# Maker entry model: the limit order sits at the signal price and fills only
# if a later 15m candle trades through it within this many candles; otherwise
# it is cancelled. Used by day trading bots with "maker_entry": true.
MAKER_FILL_CANDLES = 3

# Leverage (per bot, data/bots.json "leverage" and "leverage_max").
# Risk is a fixed amount per trade (see RISK_* below), whatever the leverage.
# leverage_max is the per-bot ceiling: default 5 for new bots, crypto bots may
# set up to the hard maximum of 50. Above 50 is rejected. A bot at 3 or more
# gets a plain warning on the pages and its funding cost is shown.
LEVERAGE_DEFAULT = 2.0
LEVERAGE_MAX = 50.0
LEVERAGE_CAP_DEFAULT = 5.0
LEVERAGE_WARN = 3.0

# Risk per trade (per bot, data/bots.json "risk_mode" and "risk_value").
# "pct": risk_value is a fraction of the bot's equity (0.01 = 1%, the default
# for the old bots). "usd": risk_value is a dollar amount per trade (for
# example 250 on the demo day trading bot). The dollar amount shrinks with the
# bot's equity if the equity falls below the amount.
RISK_MODE_DEFAULT = "pct"
RISK_PCT_DEFAULT = 0.01
RISK_USD_DEFAULT = 250.0

# Stop distance per trade comes from the trade's own range: stop_atr x ATR(14)
# of the signal timeframe, or the swing (the low/high of the pullback candles)
# when that is further from the entry. A stop must sit at least LIQ_GAP times
# nearer than the liquidation price (1.6x gap = stop no more than 62.5% of the
# way to liquidation); the position is shrunk (less leverage) to fit.
LIQ_GAP = 1.6
# Stop distance must be at most this share of the distance to the liquidation
# price: 60% of it, which is a 1.67x gap (at least the 1.6x gap above).
LIQ_STOP_FRACTION = 0.6
# Funding cost shown in the calculator is per day on the borrowed part.
FUNDING_HOURS_PER_YEAR = 365 * 24

# Paper estimate of the cost of borrowed money (margin funding): 8% a year
# on the borrowed part (notional minus margin). Shown on the pages as a paper
# estimate, never as a real funding rate.
FUNDING_RATE_ANNUAL = 0.08

# Paper estimate of the cost to borrow the asset for a short (trend-rule
# shorts, only when the bot sets allow_shorts true). Simple daily rate on the
# short notional while the position is open: 0.03% per calendar day
# (0.0003), about 10.95% a year. This is an assumption, not a live borrow rate.
SHORT_BORROW_RATE_DAILY = 0.0003

# Rules version. Bump this when the bot-1 rules (strategy.py) change.
RULES_VERSION = 2
RULES_NAME = "v2 slow trend filter (100-bar average, 55-bar high, 5% stop)"

# Kill switch: new entries stop after this fall from a bot's equity peak.
MAX_TOTAL_DRAWDOWN_PCT = 25.0

# Three-level aggressiveness control (shared with the dashboard and the
# Strategy Finder). It sets money risk and the drawdown pause only; it never
# changes a strategy's pass/fail test. Leverage is capped at the level's
# ceiling and never above the bot's own leverage_max.
AGGRESSIVENESS_LEVELS = {
    "conservative": {"label": "Conservative", "risk_pct": 0.005, "leverage": 1.0, "drawdown_pause_pct": 10.0},
    "balanced": {"label": "Balanced", "risk_pct": 0.01, "leverage": 1.0, "drawdown_pause_pct": 25.0},
    "aggressive": {"label": "Aggressive", "risk_pct": 0.02, "leverage": 2.0, "drawdown_pause_pct": 40.0},
}


def aggressiveness_level(value):
    """Return the normalised level name, or None when value is empty."""
    if value is None or str(value).strip() == "":
        return None
    name = str(value).strip().lower()
    if name not in AGGRESSIVENESS_LEVELS:
        raise ValueError(f"aggressiveness must be one of {', '.join(AGGRESSIVENESS_LEVELS)}")
    return name


def aggressiveness_settings(level, leverage_max=None):
    """Settings this level sets: risk fraction, leverage, drawdown pause.

    Aggressive leverage is at most 2x and never above the bot's existing
    leverage_max. Conservative and balanced use 1x (still never above
    leverage_max when a bot has a lower ceiling).
    """
    name = aggressiveness_level(level)
    if name is None:
        return None
    spec = AGGRESSIVENESS_LEVELS[name]
    ceiling = float(leverage_max) if leverage_max not in (None, "") else None
    lev = float(spec["leverage"])
    if ceiling is not None:
        lev = max(1.0, min(lev, float(ceiling)))
    return {
        "aggressiveness": name,
        "label": spec["label"],
        "risk_mode": "pct",
        "risk_value": float(spec["risk_pct"]),
        "leverage": int(lev) if lev.is_integer() else lev,
        "drawdown_pause_pct": float(spec["drawdown_pause_pct"]),
    }


def drawdown_pause_pct_for_bot(bot):
    """Effective drawdown pause for a bot; old bots keep the 25% default."""
    raw = (bot or {}).get("drawdown_pause_pct")
    if raw is None or raw == "":
        level = None
        try:
            level = aggressiveness_level((bot or {}).get("aggressiveness"))
        except ValueError:
            level = None
        if level:
            return float(AGGRESSIVENESS_LEVELS[level]["drawdown_pause_pct"])
        return float(MAX_TOTAL_DRAWDOWN_PCT)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return float(MAX_TOTAL_DRAWDOWN_PCT)
    if value != value or value <= 0 or value > 95:
        return float(MAX_TOTAL_DRAWDOWN_PCT)
    return value

# Platform settings (multi-bot).
REGISTRY_PATH = "data/bots.json"
BOTS_DIR = "data/bots"
DASHBOARD_PATH = "docs/data/dashboard.json"
PAUSED_FILE = "data/PAUSED"

# How old the last check may be before the dashboard says the schedule may be
# delayed. The page shows the bot state (ON/PAUSED) on its own line, so an old
# check time is never read as a pause. Kept in docs/app.js too.
STALE_AFTER_MINUTES = 45

# A "gap" is a pause between two checks of a bot longer than this many minutes.
# When a bot wakes after a gap it records the gap (start, end, length) in its
# state and log, and it only looks at the newest closed candle: it never catches
# up or replays trades for candles missed while it was asleep.
WAKE_GAP_MINUTES = 45
LEGACY_STATE = "data/state.json"
LEGACY_LOG = "data/log.jsonl"
LEGACY_BOT_ID = "crypto-btc-eth"

# News and AI cost control.
NEWS_MIN_MINUTES_BETWEEN_FETCHES = 20   # at most 3 fetches an hour
NEWS_MAX_ITEMS_STORED = 30              # newest filtered headlines kept per bot
AI_MAX_HEADLINES_PER_CALL = 12          # cap per AI call
AI_MODEL = "gemini-2.5-flash"           # Google Gemini model (AI_API_KEY)
AI_TIMEOUT_SECONDS = 25
