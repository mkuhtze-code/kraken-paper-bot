# Bot platform: how it works (plain English)

This page explains the multi-bot paper-trading platform. **Paper only:** no real
orders, no broker keys, no money can move. Leverage, liquidation prices,
funding and maker fills are paper estimates only. Nothing here is financial
advice.

The platform runs several independent bots from one repo. Each bot has its own
paper wallet, its own rules profile, its own state and log, its own news feed
and its own page on the dashboard.

- Bot list: `data/bots.json`
- One check: `runner.py` (GitHub Actions: the workflow wakes every 5 minutes, a guard skips the run when the last tick finished less than 10 minutes ago, so a check lands about every 10 to 15 minutes)
- Dashboard: `docs/index.html` (GitHub Pages, phone first)
- Old single-bot guide: `README.md`

## 1. How to add a bot

1. Open `data/bots.json` on GitHub (web editor is fine).
2. Add one object to the `bots` list. Copy an existing bot and change the
   fields.

```json
{
  "id": "stock-amd",
  "name": "Stock AMD",
  "market": "stock",
  "symbol": "AMD",
  "source_symbol": "AMD",
  "data_source": "yahoo",
  "timeframe": "1d",
  "enabled": true,
  "wallet": 10000,
  "profile": "stock"
}
```

| Field | Meaning |
| --- | --- |
| `id` | Short unique name. Lower-case letters, numbers and `-`. 2 to 32 characters. It is the folder name under `data/bots/`. Do not change it later. |
| `name` | Name shown on the dashboard. |
| `market` | `crypto`, `stock` or `forex`. |
| `symbol` | One symbol, or a list of symbols for one bot (bot 1 uses `["BTC/USD", "ETH/USD"]`). Crypto: `BTC/USD`, `ETH/USD`, `XRP/USD`, `SOL/USD`, `ADA/USD`, `DOGE/USD`. Stock: the ticker, for example `NVDA`. Forex: `EUR/USD`, `GBP/USD`, `USD/JPY`. |
| `source_symbol` | Optional, stock or forex only. The ticker used by the data source. By default it is worked out from `symbol`: `NVDA` stays `NVDA`, and `EUR/USD` becomes `EURUSD=X` (`GBP/USD` -> `GBPUSD=X`, `USD/JPY` -> `USDJPY=X`). Add it only if you need a different ticker. |
| `data_source` | `kraken` for crypto, `yahoo` for stock and forex. The runner refuses a wrong pairing. |
| `timeframe` | Optional. Size of the **closed candles** the bot looks at: `15m`, `1h`, `4h` or `1d`. Crypto bots can use all four. Stock and forex bots can only use `1d` (free daily candles). Default when left out: `4h` for crypto, `1d` for stock and forex, so the first four bots keep working as before. `15m` is the fastest the 5 to 15 minute tick can support; this is not high-frequency trading. |
| `enabled` | `true` runs the bot. `false` keeps it on the dashboard as OFF and never ticks it. |
| `wallet` | Paper wallet balance in virtual dollars at the start. |
| `profile` | Rules profile name: `crypto`, `stock`, `forex`, `crypto-btceth-v2` for bot 1, or `crypto-daytrade` for day trading bots. |
| `strategy` | Optional: `trend` (default, the rules above, long only) or `daytrade` (day trading: 15m entries, 4h trend filter, long AND short). Day trading is crypto only, needs `timeframe: "15m"` and profile `crypto-daytrade`; anything else is rejected with a clear error. |
| `leverage` | Optional number, default **2**, hard maximum **5**. A value above 5 (or below 1, or not a number) is rejected with a clear error: "leverage 6 is above the hard maximum of 5". Risk stays 1% of the bot's own equity to the stop; leverage only caps the position size. `1` means no borrowing. The five original bots are set to `1`. |
| `maker_entry` | Optional `true` or `false`, default `false` (taker entry 0.40%). `true` places the entry as a limit order at the signal price (maker fee 0.16%), filled only if a later candle trades through it within 3 candles, otherwise cancelled. |

3. Commit. The next scheduled run starts the new bot with its own
   `data/bots/<id>/` folder (state, log, news). It shows up on the dashboard
   after that run.

Other useful commands (run from the repo root):

```bash
python3 runner.py --list                              # show all bots and their profile
python3 runner.py                                     # tick every enabled bot once
python3 runner.py --pause --bot crypto-xrp --reason "testing"   # pause one bot
python3 runner.py --resume --bot crypto-xrp                     # resume one bot
python3 runner.py --pause --reason "market chaos"     # global kill switch (all bots)
python3 runner.py --resume                            # release the global kill switch
```

On GitHub: **Actions -> paper-bot -> Run workflow**. Pick `mode = pause` or
`resume`. Put a bot id in `bot` to pause or resume only that bot; leave it
empty for the global switch. You can also commit or delete `data/PAUSED` for
the global switch, or `data/bots/<id>/PAUSED` for one bot.

Pausing never closes an open position. It freezes that account. Exits resume
when the bot is resumed.

### How bots work alone and together

- Every enabled bot gets one check per run. Each has its own wallet cash,
  positions, trades, equity curve and log: `data/bots/<id>/state.json`,
  `data/bots/<id>/log.jsonl`, `data/bots/<id>/news.json`.
- Bots never share money or positions. One bot losing does not touch another.
- A broken data source for one bot is logged as an error for that bot only.
  The other bots still run.
- **No double trades:** a bot records the last candle it processed
  (`last_processed_candle`) and trades a candle once. A rerun, an overlapping
  run or a retry logs a skip instead of a second trade. The ledger also keeps
  `entry_keys` (pair + candle time), so the same pair and candle can never be
  traded twice. The workflow also runs one job at a time. When a bot's
  `timeframe` changes, the last-candle guard is reset and the change is logged
  (`TIMEFRAME`); the entry keys are kept.
- **Ticks:** the workflow cron is `*/5 * * * *`, but the run starts with
  `python3 runner.py --due-check 600`. If the last tick finished less than 10
  minutes ago (from `docs/data/dashboard.json` `heartbeat_ts`), the run stops
  before any bot check and commits nothing. A late burst of runs therefore does
  no harm; a check lands about every 10 to 15 minutes. Pause/resume runs and
  manual runs with `force = true` skip the guard. GitHub's schedule is best
effort: on 2026-12-29 the old `*/15` cron fired only once in about 8 hours.
  The README has an optional, free second trigger (cron-job.org or a Cloudflare
  Worker cron) that calls the workflow dispatch API every 15 minutes. It is not
  needed for the bots to run.
- The 25% drawdown rule is per bot. After a 25% fall from that bot's own equity
  peak it takes no new entries. Exits still run.

## 2. The market profiles

One default profile per market. They are conservative starting points, not
fitted to any single symbol. They share the same idea: buy strength in an
up-trend, use a hard stop based on how much the market normally moves (ATR),
size the position so a stop-out costs at most 1% of that bot's equity, and exit
when the trend breaks.

| Profile | Market | Candles | Buy tests | Hard stop | Exit | Risk per trade | Trades |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `crypto-btceth-v2` | crypto (bot 1 only) | closed candles of the bot's timeframe (4h today) | close above 100-bar average, fresh 55-bar high, average rising vs 5 bars ago | fixed 5% below entry (rules v2, unchanged) | price at or below stop, or a close below the 100-bar average | 1% | any hour |
| `crypto` | crypto (XRP and other coins) | closed candles of the bot's timeframe (`15m`, `1h`, `4h` default, or `1d`) | close above 100-bar average, fresh 55-bar high, average rising vs 5 bars ago | 3 x ATR(14) below entry | price at or below stop, or a close below the 100-bar average | 1% | any hour |
| `stock` | stock | closed daily (1d only) | close above 50-day average, fresh 20-day high, average rising vs 5 days ago | 3 x ATR(14) below entry | daily open or low at the stop, or a daily close below the 50-day average | 1% | on a new trading day only |
| `forex` | forex | closed daily (1d only) | close above 50-day average, fresh 20-day high, average rising vs 5 days ago | 2.5 x ATR(14) below entry | daily open or low at the stop, or a daily close below the 50-day average | 1% | on a new trading day only |
| `crypto-daytrade` | crypto day trading (`strategy: daytrade`) | 4h trend filter + 15m trigger | 4h close above 100-bar average and the average rising over 5 bars = long only; below and falling = short only. Then on 15m: 3-candle pullback and a close above the 20-bar high (long), or 3-candle bounce and a close below the 20-bar low (short) | 1.5 x ATR(14) of the 15m candles, above entry for a short and below for a long | hard stop, the liquidation price, or the 4h filter no longer allows the direction | 1% | any hour, once per closed 15m candle |

Details:

- **Position size** comes from the stop distance. `qty = risk dollars /
  (entry - stop + fees)`. Risk is 1% of that bot's equity at entry, capped at 1%
  in code (`profiles.py`). A wide stop gives a smaller position.
- **Hard stop always set.** If a valid stop cannot be computed (not enough
  history, strange ATR), the bot logs a skip and does not buy.
- **ATR** is the 14-bar average true range: the normal size of a bar's move.
  A quiet market gets a tight stop, a jumpy market a wide one, and the position
  size adjusts with it.
- **Crypto bots run any hour.** Every tick (about every 10 to 15 minutes) they
  check the live price for exits (stop hit) and the trend-break exit on the
  newest closed candle of their timeframe. A buy is checked once per new closed
  candle of that timeframe (15m, 1h, 4h or 1d). Kraken is asked for that
  interval and returns the last 720 candles (7.5 days at 15m, 30 days at 1h,
  120 days at 4h, 720 days at 1d) with the unfinished candle dropped.
- **Timeframe and stops:** the rule numbers stay the same on every timeframe.
  Stops and size come from the ATR(14) of that timeframe's candles, so a 15m
  stop is much tighter than a 4h stop, and the 1% risk cap and hard stop always
  apply. The 15m demo bot (`crypto-xrp-15m`, "Crypto XRP 15m") is XRP/USD on
  closed 15m candles with the `crypto` profile and a $10,000 paper wallet.
- **Trades per day:** the dashboard shows closed trades per day (closed trades
  divided by days since the bot started, one day minimum). It shows 0.00 for a
  new bot until its first closed trade.
- **Fee trap on fast bots:** one fill pays 0.40% taker fee (0.05% slippage in
  the backtest). A round trip is 2 x (0.40% + 0.05%) = 0.90% of the stake. Five
  round trips a day costs about 4.5% of the stake a day. The fee is charged on
  the whole stake, not on the 1% risked at the stop. A worked example is in the
  README ("The fee trap on fast bots"): a $10,000 account with a 0.6% stop puts
  about $7,100 into the trade and pays about $64 per round trip. The fee
  assumption is not lowered for fast bots. A bot can use **maker entry**
  (limit order at the signal price: 0.16% entry, exit still taker 0.40% plus
  0.05% slippage = 0.61% per filled round trip); see the "maker entry" field.
  Existing bots keep the taker default.
- **Stock and forex bots trade on market days only.** They use closed daily
  candles and never a live price. When the newest closed daily candle is the
  same as last time, the bot logs: "No new trading day for ... since the last
  check ... it acts on a fresh daily candle only, on market days". On a new
  trading day it first manages an open position (a gap below the stop exits at
  the open; a low at or below the stop exits at the stop; a close below the
  average is a trend-break exit at the close), then checks the buy tests at the
  daily close. Weekend and holiday gaps are normal for these bots.
- **Bot 1** keeps rules v2 exactly (5% fixed stop, $10,000, 4h BTC/USD and
  ETH/USD on Kraken). Its old account is copied on first run: balance, trades,
  equity history and the whole old log.
- **Rules version changes:** if a bot's saved `rules_version` differs from the
  code, that bot's account is archived under `data/bots/<id>/archive/` and a
  fresh paper account starts. Other bots are not touched.

### Day trading bots (PART A)

A bot with `"strategy": "daytrade"`, `"timeframe": "15m"` and profile
`crypto-daytrade` runs the rules in `daytrade.py`. Only five numbers (plus
ATR 14):

1. **4h trend filter** on closed 4h candles (last 100 closed 4h candles):
   - long allowed only when the 4h close is **above** its 100-bar average and
     that average is higher than 5 bars ago (rising);
   - short allowed only when the 4h close is **below** its 100-bar average and
     that average is lower than 5 bars ago (falling);
   - otherwise no trade.
2. **15m trigger** on the last closed 15m candle (the signal candle), only in
   the direction the 4h filter allows:
   - long: the 3 candles before the signal made a pullback (their lowest low
     is below the lowest low of the 3 candles before them) and the signal
     closes above the highest high of the 20 candles before it (fresh 20-bar
     high);
   - short: the 3 candles before the signal made a bounce (their highest high
     is above the high of the 3 before them) and the signal closes below the
     lowest low of the 20 candles before it (fresh 20-bar low).
3. **Hard stop:** 1.5 x ATR(14) of the 15m candles, set at entry, never moved.
4. **Exit:** the hard stop, **or** the 4h filter no longer allows the direction
   (closed at the live price / next 15m close), **or** the liquidation price.
5. **Risk:** 1% of the bot's own equity to the stop, fees included.

- **Shorts only here, and always labelled.** The log says `SELL SHORT ...`, the
  bot page puts a **SHORT** tag on the position and the trade, and trades read
  "Shorted ... covered". Every trend bot is long only; a trend bot never opens
  a short even in a falling market.
- **Entries only on a new closed 15m candle**, once per candle (a rerun cannot
  repeat a trade). The 4h filter uses closed 4h candles only.
- **The demo bot `crypto-btc-day`** (Crypto BTC Day) is BTC/USD, 15m, 4h filter,
  2x leverage, taker entry, $10,000. It sits beside the five original bots,
  whose accounts, rules and wallets are unchanged.
- **Backtest (12 months of 15m Coinbase candles, $10,000 each, not tuned):**
  mostly losing. Taker 1x: BTC -67.08%, ETH -12.53%, XRP -62.65%; maker 1x:
  BTC -55.23%, ETH +2.47%, XRP -44.48%; holding: BTC -45.72%, ETH -48.46%, XRP
  -60.15%. Only 2 of 12 runs made money (ETH, maker). Fees were the biggest
  cost ($4,000 to $5,900 per run at 1x). Full tables and plain words:
  `docs/DAYTRADING_BACKTEST.md` and the backtest page.

### Leverage, liquidation and funding (PART B)

- **The 1% rule does not bend.** Size comes from the stop distance first,
  fees included: `qty = (equity x 1%) / (stop distance + entry fee + exit fee)`.
  Then the notional must fit the leverage cap and the cash available:
  `margin used = notional / leverage`, and `margin + entry fee <= cash`.
  Leverage can only make a position smaller than the risk budget allows, never
  bigger than 1% at risk. `1x` means no borrowing.
- **Liquidation price (paper estimate, isolated margin, no maintenance
  margin):** long = `entry x (1 - 1/leverage)`, short = `entry x (1 + 1/leverage)`.
  At 2x a long is liquidated at half the entry; at 5x at 80% of it. If the hard
  stop is closer than the liquidation price, the position is flagged
  (`liq_before_stop`) and the page shows both distances.
- **Runner liquidation check:** on every tick, for every open position, if the
  price has reached the liquidation price (before the stop) the runner closes
  the position **at the liquidation price**, logs `LIQUIDATION` with the reason,
  and records the trade with exit kind `liquidation`. Never silent. The
  backtest simulator checks liquidation before the stop inside each candle.
- **Funding (paper estimate):** `FUNDING_RATE_ANNUAL = 0.08` in `config.py`,
  i.e. 8% a year on the borrowed part (`notional - margin`), accrued each tick.
  Every place it is shown it is labelled as a paper estimate with the rate
  written down. 1x borrows nothing, so funding is 0.
- **3x or more:** the bot page shows a plain warning banner: a move of
  `100 / leverage` percent against the position reaches liquidation; the 1%
  risk cap only holds if the stop fills; gaps and fast moves can lose more. The
  home card tags the bot with its leverage.
- **Shown on the bot page and dashboard:** leverage (with the 5x max), position
  size in dollars, margin used, liquidation price, distance to liquidation,
  funding cost so far with the rate and the "paper estimate" label, entry mode
  (maker or taker), and the leverage warning when it applies.

### Maker entries (PART C)

- Per-bot setting `"maker_entry": true|false` (default `false`: taker market
  entry 0.40%, the honest default for the existing bots).
- With maker entry the signal places a paper **limit order at the signal
  price** (the signal close), with no entry slippage. It fills only if a
  **later** candle trades through it (`low <= limit` for a long, `high >= limit`
  for a short) within **3 candles** (`MAKER_FILL_CANDLES`), at the limit price
  with the **maker fee 0.16%**. If no candle trades through it in 3 candles the
  order is **cancelled** and the trade is missed.
- The **exit is always taker**: 0.40% fee plus 0.05% slippage.
- Round trip: **0.61%** with a filled maker entry (0.16% + 0.40% + 0.05%)
  instead of **0.90%** with taker both ways (0.40% + 0.05% + 0.40% + 0.05%).
- The bot page labels the mode ("maker entry" or "taker entry"), shows any
  waiting limit order (limit, stop if filled, candles left), and the log records
  `LIMIT` (placed), `MAKER LIMIT FILLED` and `CANCEL` (not filled in time).
- The backtest page shows **both fee paths** for the same day trading rules
  side by side (taker and maker, 1x and 2x) in a precomputed table.

## 3. Where the data comes from

| Market | Source | What | Key needed |
| --- | --- | --- | --- |
| crypto | Kraken public API | live Ticker price and closed OHLC candles at the bot's timeframe (15m, 1h, 4h or 1d) | no |
| stock | Yahoo Finance chart JSON (`query1.finance.yahoo.com/v8/finance/chart/<TICKER>?range=2y&interval=1d`) | 2 years of daily candles; today's unfinished bar is dropped | no |
| forex | Yahoo Finance chart JSON (`EURUSD=X`, `GBPUSD=X`, ...) | 2 years of daily candles; today's unfinished bar is dropped | no |

- **Stooq was tried and does not work.** Its CSV download answers with a
  JavaScript proof-of-work challenge page (bot protection), not CSV data, so
  the bot cannot read it. Yahoo Finance chart JSON was verified working for
  stocks (NVDA) and forex (EURUSD=X) with about 500 daily bars each, free and
  without a key. That is the stock and forex source.
- Stock and forex bots need at least 80 daily candles of history before they
  trade (about 4 months). The 2-year range covers that.
- The source is recorded per bot: `data_source` in `data/bots.json`, printed in
  every `START` log line and shown on the bot page.
- A source problem is logged as an error for that bot and never stops the run.
- **Limits:** free data is daily candles for stock and forex. There are no
  intraday stock or forex candles in this piece. Signals for stock and forex
  therefore arrive at most once a day, after the market has closed. Crypto uses
  closed candles of its own timeframe (15m, 1h, 4h or 1d) plus a live price, so
  a stop can be checked on each tick (about every 10 to 15 minutes). 15m is the
  fastest timeframe this runner can support; it is not high-frequency trading.

## 4. News per bot

Each bot watches its own feeds and only keeps headlines about its own symbol:

- **Google News RSS search** for each symbol and name (for example "XRP",
  "Nvidia", "EUR/USD"), limited to the last 7 days, and
- **one Yahoo Finance headline RSS feed** for the first symbol of the bot.

Feeds used (all free, no key):

- `https://news.google.com/rss/search?q=<query>+when:7d&hl=en-US&gl=US&ceid=US:en`
- `https://feeds.finance.yahoo.com/rss/2.0/headline?s=<symbol>&region=US&lang=en-US`

How it works:

- **Fetch rate:** at most once every 20 minutes per bot (about 3 times an
  hour), not on every run. The last fetch time is saved in
  `data/bots/<id>/news.json`.
- **Filter:** a headline is kept only if its title contains the symbol or a
  known name for it as a whole word: `BTC/USD` <-> "bitcoin", "btc";
  `ETH/USD` <-> "ethereum", "ether", "eth"; `XRP/USD` <-> "xrp", "ripple";
  `NVDA` <-> "nvidia", "nvda", "jensen huang"; `EUR/USD` <-> "eur/usd", "euro",
  "ecb". Other symbols match their own ticker word (for example `SOL/USD` ->
  "sol", `ADA/USD` -> "ada"). The list is in `news.py` (`KEYWORDS`).
  Matching is on the title only. Duplicates are dropped. The matched symbol is
  saved with each headline.
- **Store:** newest 30 headlines per bot in `data/bots/<id>/news.json`. The bot
  page shows the newest 12.
- **Failures:** a feed error is logged (`NEWS_ERROR`) and the other feeds still
  work. A news failure never fails a tick.
- **News never changes a buy or sell decision.** It is for reading only. The
  trading rules use prices only. This is true with or without AI.

The dashboard shows the news list on each bot's page, and the log lines sit
beside the decisions in that bot's log and in the "Last decisions" card.

## 5. AI notes: what they do and what they cost

- **Key name:** `AI_API_KEY`. Add it in GitHub: repository **Settings ->
  Secrets and variables -> Actions -> New repository secret**, name
  `AI_API_KEY`, value = a Google Gemini API key (free tier is fine, from
  Google AI Studio). Do not put the key in a file.
- **What it does:** when new headlines arrive, the AI reads up to 12 of them
  and writes a short plain note: what happened, good or bad for this symbol,
  how big a deal. The note is saved in `data/bots/<id>/news.json`, shown on the
  bot page and logged. It never changes a buy or sell decision.
- **Model:** `gemini-2.5-flash` via the Gemini API
  (`generativelanguage.googleapis.com`). The model name is in `config.py`
  (`AI_MODEL`).
- **Without the key:** no AI call is made. Raw headlines are shown, the log
  says `AI_OFF` ("AI notes are off: no AI_API_KEY is set") and nothing else
  changes.
- **If AI fails:** the error is logged (`AI_ERROR`) and the tick continues.
  Raw headlines are still shown. AI can never fail a tick.
- **Cost control:**
  - one AI call only when there are new headlines since the last one;
  - at most one AI call per bot per candle (4 hours for crypto, 1 day for
    stock and forex);
  - at most 12 headlines per call (`AI_MAX_HEADLINES_PER_CALL` in `config.py`);
  - the token count Gemini reports is logged with every call (`AI_NOTE ... N
    tokens`) and saved on the dashboard next to the note.
- **Rough cost:** the prompt is about 12 short headlines plus a few fixed
  instructions, roughly 500 to 900 tokens per call. With 4 bots and up to 6
  calls per bot per day, that is under about 25,000 tokens a day. Gemini's
  free tier costs $0; on a paid tier a flash model is a few cents per million
  tokens, so the daily cost is well under $0.01. Check Google's current price
  page before you rely on this. The logged token counts are the real measure.

## 6. Dashboard

Open https://mkuhtze-code.github.io/kraken-paper-bot/ on a phone (360 px wide,
no sideways scroll, all buttons at least 44 px tall). The page only reads
`docs/data/dashboard.json`. It cannot place orders.

**Home**

- Combined total equity across all bots, total profit or loss since start and
  today's change, open positions, bots on, fees paid, closed trades.
- One combined equity line across all bots (dashed line = total start).
- A card per bot: equity, profit or loss since start, today's change, ON /
  PAUSED / OFF badge, and "last checked X ago". Tap a card to open the bot.
- A status card ("Last checked X ago", green/amber/red dot) with the **bot
  state on its own line** (for example "Bot state: 5 of 5 ON, not paused"), a
  "Refresh now" button, and a warning when a pause is on. When the last check is
  older than 45 minutes the page says "No check since HH:MM, the schedule may be
  delayed"; the bot state stays visible separately so an old check time is not
  read as a pause. Refresh now reloads the dashboard data.

**Bot page**

- Equity chart with the starting balance as a dashed line.
- Numbers: equity, PnL since start, today's change, cash, fees paid, max
  drawdown, trades, **trades per day**, **timeframe**, **round trip cost**
  (0.90% taker, 0.61% maker entry), **leverage** (with the max of 5x), **maker
  entry** (yes/no and fee) and **funding paid** (paper estimate, 8% a year on
  the borrowed part). For a 15m or 1h bot a plain **fee warning** sits above
  the numbers: 0.40% fee + 0.05% slippage per fill = 0.90% per round trip, 5
  round trips a day costs about 4.5% of the stake a day. A bot at 3x or more
  also gets a plain **leverage warning** banner.
- Open positions: leverage, position size in dollars, margin used, liquidation
  price and distance to it (paper estimate), funding cost so far with the rate,
  entry mode, hard stop, distance to stop in percent, last price, entry price,
  size, money at risk, and why the bot bought (or shorted: positions and trades
  carry a **SHORT** tag). A waiting maker limit order is shown too.
- Market check: pass or fail for each buy test, with the numbers behind it.
  For day trading bots: the 4h trend (long/short/flat) and the 15m trigger.
- Last trades: buy and sell price, side (SHORT tag for shorts), leverage,
  profit or loss, exit tag (stop loss, stop gap, trend break, 4h flip,
  **liquidation**) and the plain exit reason.
- News list with the newest AI note (or "AI notes are off") and matched symbol.
- Last decisions: the newest log lines for that bot, including the news and
  AI lines.

## 7. Backtest page (read only)

The backtest page is at https://mkuhtze-code.github.io/kraken-paper-bot/backtest.html
(link: **Backtest page** on the dashboard home). It tests the rules on past
prices. It never trades and never reads or changes a bot's wallet or state.
Nothing on this page can place an order or move paper money.

**What you can pick**

- Each live bot with its own timeframe: Bot 1 (Crypto BTC/ETH: BTC/USD and
  ETH/USD together, 4h), Crypto XRP (XRP/USD, 4h), Stock NVDA (NVDA, daily),
  Forex EUR/USD (EUR/USD, daily) and Crypto XRP 15m (XRP/USD, 15m).
- Standalone picks (no live bot uses them): BTC/USD or ETH/USD alone on 4h,
  BTC/USD, ETH/USD or XRP/USD alone on 1h, and BTC/USD, ETH/USD or XRP/USD
  alone on 1d.
- The date range (UTC days, both ends included).
- The rule settings, kept to the real ones:

| Setting | What it means | Live value |
| --- | --- | --- |
| Fast average (bars) | Buy only when the close is above this average and the average is rising. | 100 (crypto), 50 (stock, forex) |
| Slow average (bars) | Sell when a candle closes below this average (trend break). | 100 (crypto), 50 (stock, forex) |
| Entry lookback (bars) | A buy also needs a close above the highest high of this many bars before it. | 55 (crypto), 20 (stock, forex) |
| Stop type and size | The hard stop, set at entry and never moved: a percent below entry, or a multiple of ATR(14). | bot 1: 5%; crypto: 3 x ATR; stock: 3 x ATR; forex: 2.5 x ATR |
| Risk per trade (%) | How much of the bot's equity the stop may cost. Capped at 1%, same as live. | 1% |
| Fee and slippage per fill (%) | Costs charged on every buy and sell. | 0.40% and 0.05% |

Fixed, same as live: the average slope check uses 5 bars, ATR uses 14 bars,
long only, no leverage in this interactive backtest, one position per symbol.
**Reset to live bot settings** puts the settings of the selected bot back (the
dates stay). The day trading rules (15m entries, 4h filter, long and short, 1x
and 2x, taker vs maker) are precomputed in a separate table on the same page.

**What it shows**

- A candlestick chart: fast and slow averages, a green triangle under every
  buy, an orange triangle above every sell, and the red dashed hard stop while
  the trade was open. Drag to pan, pinch or + / - to zoom, tap a candle for
  its price.
- The account equity under it on the same dates, with the start balance as a
  dashed line.
- The numbers: trades, win rate, total return, max drawdown, fees paid,
  profit factor, time in market, CAGR, and buy-and-hold for the same dates.
- Every trade, with the plain reason it bought and the plain reason it sold,
  and the biggest wins and losses.
- **Add to compare** (up to three settings, A, B, C) shows a table side by
  side so you can see whether a change helps or just fits the past.
- The venue, the data range and the candle counts are printed above the
  result (Coinbase Exchange for crypto, Yahoo Finance for stock and forex).

**How it is built (and what it costs to load)**

The page runs the rules in your browser on the candle file you pick. The
engine in `docs/backtest-engine.js` is a line-by-line copy of `bt_engine.py`,
which calls the live rule functions in `rules.py` (`rules.evaluate_entry`,
`rules.evaluate_exit`, `rules.stop_for`). `docs/backtest.js` is the page code. Tests check that the browser
engine, `bt_engine.py` and the backtest tool (`tools/research.py`) give the
same trades on the same candles and settings, and that bot 1's default run
is the published backtest (+754.75%, 227 trades, 18.91% max drawdown).

I did not precompute results: every date range and setting is computed for
real, so the trade list is exact. To keep it light on a phone, the candles are
stored as compact binary files, one per symbol and timeframe, and loaded only
when you pick that bot or symbol. The chart draws only the candles in view.

Page and data sizes (uncompressed; GitHub Pages also compresses them on the
wire):

| File | Size |
| --- | --- |
| Page: HTML, CSS, scripts, index | about 88 KB uncompressed (HTML 6 KB, CSS 14 KB, scripts 58 KB, index 9 KB, plus the index file); about 24 KB compressed on the wire in the test browser |
| BTC/USD or ETH/USD, 4h (23,178 candles) | 604 KB each |
| XRP/USD, 4h (11,747 candles) | 306 KB |
| NVDA, daily (2,512 candles) | 66 KB |
| EUR/USD, daily (2,599 candles) | 68 KB |
| XRP/USD, 15m, last 12 months (35,018 candles) | 912 KB |
| BTC/USD, ETH/USD or XRP/USD, 1h, last 2 years (17,513 candles) | 456 KB each |
| BTC/USD, ETH/USD or XRP/USD, daily, full range | 51 to 81 KB each |

So the first pick (bot 1) loads about 1.2 MB of candle data at most once (the
browser caches it); XRP 4h loads 306 KB; NVDA and EUR/USD load about 67 KB
each; the XRP 15m demo bot loads 912 KB; a 1h pick loads 456 KB. Only one pick
is loaded at a time. The page footer shows the size of what was loaded.

**Data and range on the page**

- Crypto 4h: Coinbase Exchange hourly candles resampled to 4h UTC. BTC/USD and
  ETH/USD from 2016-06-01; XRP/USD from 2019-02-26 (its Coinbase listing).
- Crypto daily: the same hourly candles resampled to 1d UTC (full range).
- Crypto **1h**: Coinbase hourly candles, **last 2 years only**
  (BTC/USD, ETH/USD, XRP/USD).
- Crypto **15m**: Coinbase 15m candles, **last 12 months only**, XRP/USD only.
  Ten years of 15m candles is too big for a phone page, so the 15m history is
  one year; the page prints "15m history covers the last 12 months only" above
  every result.
- Stock and forex daily: Yahoo Finance chart JSON, 10 years: NVDA from
  2016-12-29, EUR/USD from 2016-12-29. Today's unfinished bar is dropped.
- Prices in the page files are rounded: BTC, ETH and NVDA to 2 decimals,
  XRP to 4, EUR/USD to 5. Fees, slippage, risk and the rules are exact.
- The pages are rebuilt by the **backtest-data** workflow
  (`tools/fetch_history.py` then `tools/build_backtest_page.py`).

**Fast bots and fees on the page**

When you pick a 15m or 1h bot, the page shows a plain fee warning above the
result: 0.40% fee + 0.05% slippage per fill = 0.90% of the stake per round trip,
and 5 round trips a day costs about 4.5% of the stake a day. It also shows
trades a day next to trades, and the same warning text on each fast bot's
dashboard page. The fee assumption is not lowered for fast bots: 0.40% taker
and 0.05% slippage stay. A **Use maker fee 0.16% to compare** button labels a
maker-fee comparison (0.61% per round trip: maker entry 0.16% + taker exit
0.40% + 0.05% exit slippage; limit orders only, and a maker fill may not
happen); press Reset to live bot settings to go back to 0.40%.

**Day trading table on the page**

A section under the setup card shows the day trading rules (15m entries, 4h
trend filter) precomputed by `tools/daytrade_report.py` on 12 months of 15m
candles for BTC/USD, ETH/USD and XRP/USD: taker and maker entry, 1x and 2x
leverage, with trades, win rate, fees paid, funding, worst drawdown, return,
final equity and the buy-and-hold line for the same window. It is honest about
losses: most runs lost money and fees were the biggest cost. The table scrolls
sideways on a phone (`dt-wrap`), inside the page, with no sideways scroll of
the page itself. The same numbers are in `docs/DAYTRADING_BACKTEST.md`.

**The warning on shared data**

The current rules were chosen on **2016-06-01 to 2025-06-30** (the
development part) and checked once on **2025-07-01 to 2026-12-29** (the
held-out part). The page shows a warning when your dates overlap the span the
rules were chosen on, and a note when the dates are in the held-out part (trying
many settings there makes it fitted data too). It also says plainly: a good
result on shared data is not proof.

**What a backtest cannot tell you**

- It cannot tell you what prices will do next. It runs one past path.
- If you try many settings and keep the best, the best one is fitted to the
  past. That is why the compare view exists, and why the page warns.
- Fills are a model: buy at the signal close plus slippage, stop at the stop
  price (or at the open if the candle gaps below it), sell at the close minus
  slippage. Real fills can be worse.
- The venue is not the live venue for crypto (Coinbase history, Kraken live).
- Stock and forex history is daily and 10 years long; the 25% drawdown kill
  switch is not simulated; and open positions at the end are closed at the
  last close so the numbers are complete.
- Past results are not a forecast. Paper only. Not financial advice.

## 8. Tests

```bash
python3 -m unittest discover -s tests
```

167 tests, no network needed. They cover: two bots running independently
without sharing state; a paused bot does not trade while another bot does; the
global kill switch; risk never over 1% per bot (all four profiles); the 25%
drawdown rule per bot; no duplicate trade for the same candle on reruns; stock
and forex bots acting only on a new trading day (gap stop, stop, trend break);
news filtering and dedupe; news fetch rate limit; AI off without a key; AI
called once per candle on new headlines only with capped headlines and logged
tokens; AI and news failures never failing a tick; news never changing a
decision; the old account migrating into bot 1 with its history intact; the
rules-version archive; and the dashboard data shape. The strategy, ledger,
Kraken client and backtest tests from before are unchanged and still pass.

The backtest page tests (14 more) check: the page engine and the backtest
tool give the same trades on fixed candles and settings; bot 1's default run
matches the published backtest on the repo data; the browser engine (run
under node) gives the same numbers as the Python engine; the engine calls
`rules.py` for entry, exit and stop and its trades are the live strategy v2
signals; risk is capped at 1% and the money at risk per trade never passes it;
the page candle files match the CSV prices within rounding; the default
settings equal the live bot settings; the venue and split dates are recorded.

The fast-bot tests (19 more) check: the `timeframe` field (defaults keep the
old bots as they are; crypto accepts 15m, 1h, 4h, 1d; stock and forex only 1d;
bad values rejected); the profile keeps the same rules, ATR stop and 1% risk cap
on a new timeframe; the runner asks Kraken for the bot's own interval; a 15m bot
trades once per closed 15m candle (reruns on the same candle and a rerun after a
stop-out do nothing, a new candle can trade); the stop and size come from the
15m ATR; changing timeframe resets the last-candle guard and logs it; the
dashboard snapshot has trades per day, timeframe, fast flag and the fee
warning; the fee maths (0.90% per round trip, 4.5% for 5 a day, maker entry
0.61%, assumptions unchanged); the scheduled-run guard (recent tick skips, old tick
runs, CLI exit codes, the workflow has the 5-minute cron and guard); the
dashboard wording ("No check since HH:MM, the schedule may be delayed", bot
state on its own line, Refresh now works); the backtest page fee warning and
maker comparison; and both pages fit 360 px with touch targets of 44 px or
more and no fixed width wider than the phone. Day trading additions
(`tests/test_daytrade.py`): the 4h filter (long, short, flat, not enough
history, rising average required), the 15m pullback-and-breakout trigger (long
and short, no trigger without pullback or breakout close), combined entry
(direction must match; shorts refused against an up-trending 4h filter and
longs against a falling one), the 1.5 x ATR stop, registry leverage (default 2,
5 allowed, 6 / 0 / text rejected with "hard maximum of 5"), maker_entry boolean
check, day trading only for crypto 15m with the daytrade profile, the five
original bots unchanged at 1x / trend / taker and the demo bot in
`data/bots.json`; leverage maths (liquidation price long and short at 2x and
5x, margin = notional / leverage, cash, borrowed part), the 1% risk cap under
1x to 5x, leverage capping the position (tight stop: 2x bigger than 1x) without
raising risk above 1%, short position maths, stop-closer-than-liquidation
flag, rejected bad stops and duplicate candles, funding estimate on the
borrowed part (8% a year, 0 at 1x); maker fee maths (0.16%, 0.40%, 0.05%,
0.61% vs 0.90%); the simulator (taker/maker, 1x/2x, 1% risk on every trade,
liquidation before stop); the runner (day long with leverage/margin/liquidation
shown, labelled short, trend bot never shorts, liquidation at the liquidation
price logged as LIQUIDATION, stop above liquidation is a stop, 4h flip exit,
maker limit fill at the limit with maker fee, maker limit cancelled after 3
candles, snapshot fields and the 3x warning); the dashboard page fields and the
backtest page day trading table; and the day trading table in
`docs/data/backtest/index.json` (3 symbols, taker/maker, 1x/2x, fees, win
rate, drawdown, buy and hold).

## 9. Limits and what is not here

- **Paper only.** No real orders, no broker or exchange keys, no money.
  Leverage, liquidation prices, funding and maker fills are paper estimates:
  there is no exchange, no order book, no maintenance margin and no real
  funding rate. Shorting exists only in day trading mode.
- **Stock and forex trade on market days only**, from daily candles. Signals
  are checked once a day after the close. A stop for a stock or forex bot is
  tested against the next day's open and low, not against live prices.
- **Free data is daily candles** for stock and forex. Crypto is 4h candles plus
  a live price from Kraken.
- **Yahoo Finance is an unofficial free endpoint.** It works now, needs no key
  and no sign-up, but it can change or rate limit without notice. If it does,
  the bot logs an error for those bots only; crypto bots are not affected.
- **News headlines are title-only.** The bot does not read article text. A
  headline can be about the company but not the stock, or about a namesake.
  That is accepted because news is for reading only.
- **One position per symbol per bot.** No pyramiding. No new buy while a
  position is open.
- **Profiles are conservative defaults, not proven winners.** Bot 1's rules
  were reviewed before (see `docs/STRATEGY_REVIEW.md`); the stock and forex
  profiles use the same trend idea with slower daily candles and are shown on
  the backtest page. Watch them on paper first.
- **The backtest page is a test on past prices.** It cannot see the future and
  it never trades. A good result, especially on the dates the rules were
  chosen on, is not proof.
- **The AI note is text from a language model.** It can be wrong or miss
  context. It is not advice and not a signal.
- **GitHub Actions schedule** is best effort and can be late or skip ticks;
  on 2026-12-29 the `*/15` cron fired once in about 8 hours. The workflow now
  runs on a `*/5` cron with a 10-minute guard, so a tick lands about every 10 to
  15 minutes when GitHub is on time. After 45 minutes without a check the
  dashboard says "No check since HH:MM, the schedule may be delayed" and shows
  the bot state separately. A free, optional second trigger (cron-job.org or a
  Cloudflare Worker cron) is documented in the README.
- **Fast bots are not high-frequency trading.** The runner ticks every 5 to 15
  minutes, so 15m candles are the fastest supported. A 15m or 1h bot trades the
  same rules more often, and fees of 0.90% of the stake per round trip (0.80%
  on the live paper fills, 0.61% with a filled maker entry) can eat an account
  that trades many times a day. Fees are shown on every fast bot page and on
  the backtest page. The day trading rules lost money on 12 months of data;
  see `docs/DAYTRADING_BACKTEST.md`.
- **Liquidation is checked against the live price on each tick, not every
  trade.** Between ticks the price can pass the liquidation price; the paper
  loss is booked at the liquidation price on the next tick.
- **No per-bot deposit/withdraw or editing of balances from the dashboard.**
  Change `wallet` in `data/bots.json` before a bot's first run if you want
  another starting balance.
