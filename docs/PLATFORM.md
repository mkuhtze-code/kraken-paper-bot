# Bot platform: how it works (plain English)

This page explains the multi-bot paper-trading platform. **Paper only:** no real
orders, no broker keys, no leverage, no money can move. Nothing here is
financial advice.

The platform runs several independent bots from one repo. Each bot has its own
paper wallet, its own rules profile, its own state and log, its own news feed
and its own page on the dashboard.

- Bot list: `data/bots.json`
- One check: `runner.py` (GitHub Actions, every 15 minutes)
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
| `enabled` | `true` runs the bot. `false` keeps it on the dashboard as OFF and never ticks it. |
| `wallet` | Paper wallet balance in virtual dollars at the start. |
| `profile` | Rules profile name: `crypto`, `stock`, `forex`, or `crypto-btceth-v2` for bot 1. |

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
  run or a retry logs a skip instead of a second trade. The workflow also runs
  one job at a time.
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
| `crypto-btceth-v2` | crypto (bot 1 only) | closed 4h | close above 100-bar average, fresh 55-bar high, average rising vs 5 bars ago | fixed 5% below entry (rules v2, unchanged) | price at or below stop, or a 4h close below the 100-bar average | 1% | any hour |
| `crypto` | crypto (XRP and other coins) | closed 4h | close above 100-bar average, fresh 55-bar high, average rising vs 5 bars ago | 3 x ATR(14) below entry | price at or below stop, or a 4h close below the 100-bar average | 1% | any hour |
| `stock` | stock | closed daily | close above 50-day average, fresh 20-day high, average rising vs 5 days ago | 3 x ATR(14) below entry | daily open or low at the stop, or a daily close below the 50-day average | 1% | on a new trading day only |
| `forex` | forex | closed daily | close above 50-day average, fresh 20-day high, average rising vs 5 days ago | 2.5 x ATR(14) below entry | daily open or low at the stop, or a daily close below the 50-day average | 1% | on a new trading day only |

Details:

- **Position size** comes from the stop distance. `qty = risk dollars /
  (entry - stop + fees)`. Risk is 1% of that bot's equity at entry, capped at 1%
  in code (`profiles.py`). A wide stop gives a smaller position.
- **Hard stop always set.** If a valid stop cannot be computed (not enough
  history, strange ATR), the bot logs a skip and does not buy.
- **ATR** is the 14-bar average true range: the normal size of a bar's move.
  A quiet market gets a tight stop, a jumpy market a wide one, and the position
  size adjusts with it.
- **Crypto bots run any hour.** Every 15 minutes they check the live price for
  exits (stop hit) and the trend-break exit on the newest closed 4h candle. A
  buy is checked once per new closed 4h candle.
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

## 3. Where the data comes from

| Market | Source | What | Key needed |
| --- | --- | --- | --- |
| crypto | Kraken public API | live Ticker price and closed 4h OHLC candles | no |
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
  4-hour candles and a live price, so it can react within 15 minutes.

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
- A status card ("Last checked X ago", green/amber/red dot), a "Refresh now"
  button, and a warning when checks are more than 90 minutes old or a pause is
  on.

**Bot page**

- Equity chart with the starting balance as a dashed line.
- Open positions: hard stop, distance to stop in percent, last price, size,
  money at risk, and why the bot bought.
- Market check: pass or fail for each buy test, with the numbers behind it.
- Last trades: buy and sell price, profit or loss, exit tag (stop loss, stop
  gap, trend break) and the plain exit reason.
- News list with the newest AI note (or "AI notes are off") and matched symbol.
- Last decisions: the newest log lines for that bot, including the news and
  AI lines.

## 7. Backtest page (read only)

The backtest page is at https://mkuhtze-code.github.io/kraken-paper-bot/backtest.html
(link: **Backtest page** on the dashboard home). It tests the rules on past
prices. It never trades and never reads or changes a bot's wallet or state.
Nothing on this page can place an order or move paper money.

**What you can pick**

- Bot 1 (Crypto BTC/ETH: BTC/USD and ETH/USD together, 4h), Crypto XRP
  (XRP/USD, 4h), Stock NVDA (NVDA, daily), Forex EUR/USD (EUR/USD, daily),
  and BTC/USD or ETH/USD alone.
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
long only, no leverage, one position per symbol. **Reset to live bot
settings** puts the settings of the selected bot back (the dates stay).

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
| Page: HTML, CSS, scripts, index | about 88 KB uncompressed (HTML 6 KB, CSS 14 KB, scripts 58 KB, index 9 KB); about 23 KB compressed on the wire in the test browser |
| BTC/USD or ETH/USD, 4h (23,000 candles) | 604 KB each |
| XRP/USD, 4h (11,745 candles) | 306 KB |
| NVDA, daily (2,512 candles) | 66 KB |
| EUR/USD, daily (2,599 candles) | 68 KB |

So the first pick (bot 1) loads about 1.2 MB of candle data at most once (the
browser caches it); XRP loads 306 KB; NVDA and EUR/USD load about 67 KB each.
The page footer shows the size of what was loaded.

**Data and range on the page**

- Crypto 4h: Coinbase Exchange hourly candles resampled to 4h UTC. BTC/USD and
  ETH/USD from 2016-06-01; XRP/USD from 2019-02-26 (its Coinbase listing).
- Stock and forex daily: Yahoo Finance chart JSON, 10 years: NVDA from
  2016-12-29, EUR/USD from 2016-12-29. Today's unfinished bar is dropped.
- Prices in the page files are rounded: BTC, ETH and NVDA to 2 decimals,
  XRP to 4, EUR/USD to 5. Fees, slippage, risk and the rules are exact.
- The pages are rebuilt by the **backtest-data** workflow
  (`tools/fetch_history.py` then `tools/build_backtest_page.py`).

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

107 tests, no network needed. They cover: two bots running independently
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

## 9. Limits and what is not here

- **Paper only.** No real orders, no broker or exchange keys, no leverage, no
  shorting, no money.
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
- **GitHub Actions schedule** can be late at busy times, and the schedule only
  runs when GitHub runs it. A stale-data banner appears after 90 minutes.
- **No per-bot deposit/withdraw or editing of balances from the dashboard.**
  Change `wallet` in `data/bots.json` before a bot's first run if you want
  another starting balance.
