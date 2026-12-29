# Paper-trading bot platform (PAPER ONLY) — rules v2

A 24/7 **paper-trading** platform for several independent bots: crypto on
Kraken public data (4-hour candles and a live price), stocks and forex on free
daily candles. Each bot has its own paper wallet, rules profile, state, log,
trade history, news feed and page on a phone dashboard. All bots together feed
one combined total and one combined equity line.

Bot 1 is the original crypto bot ("Crypto BTC/ETH", rules v2, BTC/USD and
ETH/USD, virtual $10,000). It keeps its rules, its data and its account history
unchanged. Other bots run beside it and never share money or state with it.

> **Platform guide:** [`docs/PLATFORM.md`](docs/PLATFORM.md) — how to add a bot,
> the market profiles, data sources, news feeds, AI notes and cost, and limits.
> **News and AI notes never change a buy or sell decision.** They are shown for
> reading only, on the bot's page and beside the decisions in its log.

| Bots in `data/bots.json` | Market | Symbols | Data | Profile | Wallet |
| --- | --- | --- | --- | --- | --- |
| `crypto-btc-eth` — Crypto BTC/ETH (bot 1) | crypto | BTC/USD, ETH/USD | Kraken | `crypto-btceth-v2` (rules v2, unchanged) | $10,000 |
| `crypto-xrp` — Crypto XRP | crypto | XRP/USD | Kraken | `crypto` (3 x ATR stop) | $10,000 |
| `stock-nvda` — Stock NVDA | stock | NVDA | Yahoo Finance daily | `stock` (3 x ATR stop) | $10,000 |
| `forex-eurusd` — Forex EUR/USD | forex | EUR/USD | Yahoo Finance daily | `forex` (2.5 x ATR stop) | $10,000 |

> **Paper only.** No real orders. No exchange API keys. No money can move.
> Nothing here is financial advice, and no profit is promised. Most mechanical
> trend systems lose money in choppy or falling markets. The point of v2 is to
> watch the rules work with zero money at risk.

| What | Where |
| --- | --- |
| Dashboard (phone) | https://mkuhtze-code.github.io/kraken-paper-bot/ |
| Backtest page (read only) | https://mkuhtze-code.github.io/kraken-paper-bot/backtest.html |
| Code and state | https://github.com/mkuhtze-code/kraken-paper-bot |
| Platform guide (multi-bot) | [`docs/PLATFORM.md`](docs/PLATFORM.md) |
| Strategy review (why v2) | [`docs/STRATEGY_REVIEW.md`](docs/STRATEGY_REVIEW.md) |
| Bot list | [`data/bots.json`](data/bots.json) |
| Bot 1 decision log (starts with the old single-bot log) | [`data/bots/crypto-btc-eth/log.jsonl`](data/bots/crypto-btc-eth/log.jsonl) |
| Bot 1 saved account state | [`data/bots/crypto-btc-eth/state.json`](data/bots/crypto-btc-eth/state.json) |
| Old single-bot files, frozen after the move | `data/state.json`, `data/log.jsonl` |

## Multi-bot platform in one minute

- `data/bots.json` lists the bots: id, name, market, symbol(s), data source,
  enabled, paper wallet, rules profile. Add a bot by adding one object there.
- Every 15-minute run, `runner.py` ticks every enabled bot. Each bot has
  `data/bots/<id>/state.json` (cash, positions, trades, equity history),
  `data/bots/<id>/log.jsonl` and `data/bots/<id>/news.json`.
- A bot never trades the same candle twice; reruns log a skip.
- Pause: global kill switch (`data/PAUSED`, `--pause`) or per-bot
  (`data/bots/<id>/PAUSED`, `--pause --bot <id>`). The 25% drawdown rule is per
  bot.
- Stock and forex bots act only on a fresh daily candle, on market days. Crypto
  bots run any hour.
- Data: crypto from Kraken public API (no key); stocks and forex from Yahoo
  Finance daily chart JSON (no key). Stooq was tried first and does not work
  (it returns a browser challenge page, not CSV).
- News: free Google News RSS search per symbol plus a Yahoo Finance headline
  RSS feed, fetched at most every 20 minutes per bot and filtered to headlines
  about that bot's symbol.
- AI notes: set the GitHub secret **`AI_API_KEY`** (a Google Gemini key) to
  turn on a short plain note per bot from the new headlines. Without the key
  the raw headlines are shown and the log says AI is off. AI runs only on new
  headlines, at most once per bot per candle, with at most 12 headlines per
  call, and logs the token count of every call. An AI failure never fails a
  tick. **News and AI notes never affect buy or sell decisions.**
- The platform guide has the full rules: [`docs/PLATFORM.md`](docs/PLATFORM.md).

## What it does

1. Every 15 minutes a free GitHub Actions job runs one check (`runner.py`) for
   every enabled bot in `data/bots.json`.
2. **Crypto bots** ask Kraken's public API for the live price (Ticker) and
   closed 4-hour candles (OHLC). No API key is used. **Stock and forex bots**
   read Yahoo Finance daily candles and use closed daily candles only.
3. If a position is open, the bot checks its exit rules on every run (stop
   loss against the live price for crypto, against the daily open and low for
   stock and forex; trend break against the newest closed candle).
4. It checks the buy rules **once per closed candle** (4h for crypto, daily
   for stock and forex). A rerun on the same candle cannot trade again.
5. Every check, signal, skip, trade, news item, AI note and error is written to
   that bot's own log `data/bots/<id>/log.jsonl` with a plain-English reason,
   for example:
   `BUY 0.0148 BTC/USD at $48,564.80. Trend up: 4h close 49,090.20 is above the 100-bar average 47,929.19; fresh 55-bar higher high ... Hard stop at $46,136.56 (5% below entry). Risk $100.00 = 1.00% of equity $10,000.00.`
6. Each bot's account (`data/bots/<id>/state.json`), news (`news.json`) and the
   dashboard data (`docs/data/dashboard.json`) are committed back to the repo.
   Nothing is lost between runs.

## Bot 1 rules (v2, plain words)

Bot 1's rules live in one file, [`strategy.py`](strategy.py), with comments, and
in the `crypto-btceth-v2` profile in [`profiles.py`](profiles.py). Long only, no
leverage, no shorting, one position per coin, at most two positions.

The other profiles (`crypto`, `stock`, `forex` in `profiles.py`) use the same
trend idea with an ATR-based hard stop and volatility-based size, risk capped at
1% of that bot's equity per trade. Stock and forex use daily candles and act on
a new trading day only. Details: [`docs/PLATFORM.md`](docs/PLATFORM.md).

**Buy** when a closed 4-hour candle passes all three tests:

| Test | Plain meaning |
| --- | --- |
| Close above the 100-bar average | The price is in a slow up-trend (average of the last 100 closes = about 16 days). |
| Fresh higher high | The close is higher than the highest high of the 55 candles before it. Buyers are pushing to new ground. |
| 100-bar average is rising | The average is higher than it was 5 candles ago. The trend is up, not flat. |

**Hard stop:** fixed at 5% below the price paid. It is set at entry and never moved.

**Position size:** risk 1% of equity at the stop, fees included.
`qty = (equity x 1%) / ((entry - stop) + entry fee + stop fee)`. With a 5% stop
that is about 18% of the account in the coin, always less than the cash held.

**Sell** when either happens:

- **Stop hit:** the live price reaches the stop. Loss is about 1% of equity.
- **Trend break:** a 4-hour candle closes below the 100-bar average. Sell at the
  live price on the next check.

**Fees:** every fill is a market order, so the paper account pays Kraken's
**taker** fee, 0.40% (lowest volume tier). The **maker** rate (0.25%) is in
`config.py` for a future limit-order version and is not used today.

**Kill switches**

- `data/PAUSED` file (or the `pause` workflow action): the bot still runs but
  makes no market checks and no trades. To pause one bot only, use
  `data/bots/<id>/PAUSED` or `--pause --bot <id>` (or the workflow's `bot`
  field).
- Drawdown limit: after a 25% fall from the equity peak, the bot takes no new
  entries. Exits still run. This is per bot.

**What changed from v1, in one line:** the old rules (50-bar average, 20-bar
high, 2% stop) traded too often in a falling year and got stopped out by
normal noise (34 trades, 32 losses, -23.65% in 2026). Version 2 uses a slower
filter, a 5% stop and a slower exit. The full reasoning and every test are in
[`docs/STRATEGY_REVIEW.md`](docs/STRATEGY_REVIEW.md).

## Backtest (honest numbers)

Run it yourself: `python3 backtest.py` (full range) or
`python3 backtest.py --split` (development and held-out parts separately).
All variants: `python3 tools/research.py both`.
Data is in `data/backtest/`; rebuild it with `python3 tools/fetch_history.py`
or the manual **backtest-data** workflow (Coinbase Exchange for BTC/USD,
ETH/USD, XRP/USD; Yahoo Finance daily for NVDA and EUR/USD).

**Backtest page (read only):** https://mkuhtze-code.github.io/kraken-paper-bot/backtest.html
lets you test the rules on past prices yourself: pick a bot or symbol, the dates
and the rule settings (fast and slow average, entry lookback, stop type and
size, risk percent, fee and slippage), then see a candlestick chart with every
trade and its stop, the equity curve, the numbers (trades, win rate, total
return, max drawdown, fees, profit factor, buy and hold) and the full trade
list. **Add to compare** puts up to three settings side by side. **Reset to
live bot settings** puts the selected bot's settings back. The page warns when
your dates overlap the span the current rules were chosen on. It never trades
and never touches a bot's wallet or state. Details, sizes and limits:
[`docs/PLATFORM.md`](docs/PLATFORM.md) section 7.

**Data:** Coinbase Exchange public candles (BTC-USD, ETH-USD, XRP-USD), 1-hour
candles resampled to 4-hour UTC candles, **2016-06-01 to 2026-12-29** for BTC
and ETH (23,172 and 23,176 candles), XRP/USD **2019-02-26 to 2026-12-29**
(11,745 candles); Yahoo Finance daily candles for NVDA and EUR/USD
(**2016-12-29 to 2026-12-29**, about 2,500 candles), every candle used. This is
a different venue from Kraken (the live bot reads Kraken): both are USD spot
markets, prices track closely but are not identical. A summary of the old
2026 Kraken backtest is kept at `data/backtest/results_kraken_2026_v1.json`.

Costs on every test: **0.40% taker fee plus 0.05% slippage per fill**. One
shared $10,000 account, both pairs, long only, risk 1% at the stop. The 25%
drawdown kill switch is not simulated in the backtest (it needs an owner reset
and would stop a 10-year test for good); it is live in the bot.

**Split:** ideas were chosen on 2016-06-01 to 2025-06-30 (development) only.
2025-07-01 to 2026-12-29 was held out and used once as the final test.

| Period | Trades | Win rate | Total return | Max drawdown | Fees | Profit factor |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Held-out 2025-07-01 .. 2026-12-29** (v2, now live on paper) | 30 | 36.7% | **+0.83%** | **12.78%** | $423 | 1.06 |
| Same period, old v1 rules | 76 | 18.4% | -21.52% | 37.33% | $2,026 | 0.60 |
| Same period, buy and hold (half BTC, half ETH) | 1 | n/a | -45.79% | about -47% | once | n/a |
| Development 2016-06-01 .. 2025-06-30 (v2) | 197 | 36.5% | +750.11% | 18.91% | $15,549 | 2.15 |
| Development, old v1 rules | 497 | 22.5% | +771.97% | 32.43% | $89,490 | 1.32 |
| Full range 2016-06-01 .. 2026-12-29 (v2, reference) | 227 | 36.6% | +754.75% (22.5% a year) | 18.91% | $19,137 | 1.96 |

Benchmarks on the same periods (12 variants were tested in total, see the
review doc): "hold BTC while its daily close is above the 200-day average" made
+5,933% in development (max drawdown 71.58%) and -6.09% in the held-out part
(drawdown 22.01%); the same rule on both coins made +29,257% in development
(drawdown 77.79%) and -0.99% in the held-out part (drawdown 33.53%). Buy and
hold averaged +18,603% in development and -45.79% in the held-out part.

How to read this:

- The old rules lost in 2026 because of too many trades, a 2% stop inside
  normal 4-hour noise, and fee drag (fees were 8.4% of the starting account).
- The new rules trade far less, lose much less when wrong and keep drawdown
  around 13–19%. In the held-out falling market they roughly broke even.
- **The edge is thin.** +0.83% over 18 months is close to cash, and a profit
  factor of 1.06 means a handful of trades decide the result. Several other
  variants did about 5 points better on the held-out part, but they were worse
  on the development part; switching to them now would be curve fitting.
- **This is not a proven money-maker.** It is a disciplined way to stay in cash
  most of the time and take part in strong up-trends when they come.

> Past results on historical data are not a forecast.

## Where it runs 24/7 (free)

- **Scheduler:** GitHub Actions, workflow [`.github/workflows/bot.yml`](.github/workflows/bot.yml),
  cron `*/15 * * * *` (every 15 minutes, UTC). GitHub's free tier for public
  repos is enough. GitHub can delay scheduled jobs a few minutes at busy times.
- **State:** saved in the repo (`data/bots/<id>/state.json`,
  `data/bots/<id>/log.jsonl`, `data/bots/<id>/news.json`,
  `docs/data/dashboard.json`), committed by the workflow after every run.
- **No double trades:** the workflow has a `concurrency` group (one run at a
  time, new runs wait), and each bot trades each closed candle only once
  (`last_processed_candle` plus an `entry_keys` guard in the ledger). If a run
  overlaps or retries, the second run logs a skip.
- **Bad API data:** every Kraken request retries 3 times with backoff. If it
  still fails, the error is logged and the run continues with the other pairs
  and the other bots. A failed candle request does not stop the stop-loss
  check, which only needs the live price. Yahoo and news failures are handled
  the same way: one bot's error never stops the others.
- **Dashboard:** GitHub Pages, served from `docs/` on `main`. Every bot commit
  updates `docs/data/dashboard.json` and Pages republishes it.
- **Migration of bot 1:** on its first run, bot 1 copies the old single-bot
  account (`data/state.json`, `data/log.jsonl`) into
  `data/bots/crypto-btc-eth/` with balance, trades, equity history and log
  unchanged. The old files stay in place as a frozen record and are no longer
  updated.
- **Rules changes:** the state stores the rules version. When a bot sees a
  different version than `config.py` says, its old account is copied to
  `data/bots/<id>/archive/` and a fresh $10,000 paper account starts, so an
  old-rule position is never managed by new rules. Other bots are not touched.
  The live account was flat ($10,000, no open position, no trades) when v1
  became v2, so it needed no reset: the first v2 check simply stamped it as
  version 2.
- **AI key:** add the repository secret `AI_API_KEY` (Google Gemini key) under
  **Settings -> Secrets and variables -> Actions**. Without it, AI notes are
  off, raw headlines are still shown, and the log says so. See
  [`docs/PLATFORM.md`](docs/PLATFORM.md).

### How to pause or stop

| Goal | Do this |
| --- | --- |
| Pause all bots, keep the dashboard | GitHub repo, **Actions** tab, workflow **paper-bot**, button **Run workflow**, choose `mode = pause` and leave `bot` empty. The runner logs the pause, creates `data/PAUSED` and shows a "Paused (kill switch ON)" banner on the dashboard. |
| Pause one bot only | Same place, choose `mode = pause` and put the bot id in `bot` (for example `crypto-xrp`). The runner creates `data/bots/<id>/PAUSED`. Other bots keep running. |
| Resume | Same place, choose `mode = resume` (with the bot id for one bot, or empty for all). |
| Stop completely | **Actions** tab, workflow **paper-bot**, menu `...`, **Disable workflow**. No checks run. Re-enable to start again. |
| Stop without any GitHub click | Commit a file `data/PAUSED` to `main` (global) or `data/bots/<id>/PAUSED` (one bot) with the web editor. Delete it to resume. |

Pausing never closes an open position; it freezes the account as it is. To
close a paper position by hand, use `resume` and let the rules exit it, or edit
the bot's `state.json` yourself.

## Phone dashboard

Open https://mkuhtze-code.github.io/kraken-paper-bot/ on a phone (360 px wide,
touch targets 44 px or more, no sideways scroll). It shows:

**Home**

- **Read-only status:** "Last checked X ago", green/amber/red dot, a warning
  when no check ran for more than 90 minutes, and a banner when a pause is on.
  Auto-refreshes each minute, with a 48 px **Refresh now** button.
- **Total across all bots:** total equity, profit or loss since start, today's
  change, open positions, bots on, fees paid, closed trades.
- **Combined equity line** across all bots (dashed line = total start).
- **A card per bot:** equity, profit or loss since start, today's change, an
  ON / PAUSED / OFF badge, and "last checked X ago". Tap a card to open the bot.

**Bot page** (tap a bot card)

- **Equity and PnL since start**, today's change, cash, fees paid, max
  drawdown, trades, and the bot's rules line (profile, stop, risk, source).
- **Equity chart** with the bot's starting balance as a dashed line.
- **Open positions:** hard stop, distance to stop (percent), last price, size,
  money at risk, and the reason for buying.
- **Market check:** pass or fail of each buy test per symbol, with the numbers.
- **Last trades:** buy and sell price, PnL, exit tag (stop loss / stop gap /
  trend break) and the full exit reason text.
- **News:** the newest AI note (or "AI notes are off"), then the matched
  headlines with source and the symbol they matched.
- **Last decisions:** the newest log lines from that bot, including news and
  AI lines.

The page only reads `docs/data/dashboard.json`. It cannot place orders.
A **Backtest page** link opens `backtest.html` (next section).

## Backtest page (read only)

Open https://mkuhtze-code.github.io/kraken-paper-bot/backtest.html (also linked
from the dashboard home). It tests the rules on past prices in the browser,
with the same rule code as the live bots. It never trades and never touches a
bot's wallet or state.

**What the settings mean**

| Setting | Plain meaning | Live value |
| --- | --- | --- |
| Fast average (bars) | Buy only when the close is above this average and the average is rising. | 100 crypto, 50 stock and forex |
| Slow average (bars) | Sell when a candle closes below this average (trend break). | 100 crypto, 50 stock and forex |
| Entry lookback (bars) | A buy also needs a close above the highest high of this many bars before it. | 55 crypto, 20 stock and forex |
| Stop type and size | The hard stop, set at entry and never moved: a percent below entry or a multiple of ATR(14). | bot 1: 5%; crypto: 3 x ATR; stock: 3 x ATR; forex: 2.5 x ATR |
| Risk per trade (%) | The most the stop may cost, as a share of the bot's equity. Capped at 1%, same as live. | 1% |
| Fee and slippage (%) | Costs on every buy and sell fill. | 0.40% and 0.05% |

**Reset to live bot settings** puts back the settings the selected bot runs
now (the dates stay). Fixed, same as live: 5-bar average slope check, ATR(14),
long only, no leverage, one position per symbol.

**What it shows:** a candlestick chart with the fast and slow averages, a buy
marker, a sell marker and the red dashed stop while the trade was open (drag to
pan, pinch or + / - to zoom, tap a candle for its price); the equity curve under
it; trades, win rate, total return, max drawdown, fees paid, profit factor, buy
and hold for the same dates; every trade with the plain reason it bought and
sold; the biggest wins and losses; and a compare table for two or three
settings (A, B, C). The venue (Coinbase Exchange for crypto history, Yahoo
Finance for stock and forex), the data range and the candle count are printed
above the result.

**Sizes:** the page (HTML, CSS, scripts, index) is about 88 KB uncompressed,
about 23 KB compressed on the wire. Candles are compact files loaded only when
you pick that bot or symbol: 604 KB for BTC/USD or ETH/USD 4h, 306 KB for
XRP/USD 4h, 66 KB for NVDA daily, 68 KB for EUR/USD daily. Results are computed
in the browser for every date range and setting (nothing precomputed), so the
trade list is exact; the chart draws only the candles in view.

**Warning on shared data:** the current rules were chosen on **2016-06-01 to
2025-06-30**. The page shows a warning when your dates overlap that stretch,
because a good result there is not proof: the rules already fit that data. Dates
from 2025-07-01 on are the held-out part; trying many settings there fits it
too.

**What a backtest cannot tell you:** what prices will do next; whether a
setting that wins in the past will keep winning (trying many settings and
keeping the best fits the past); real fills (it models buy at close plus
slippage, stop at the stop price or the open after a gap, sell at close minus
slippage); the live venue (Coinbase history, Kraken live for crypto); the 25%
drawdown kill switch (not simulated); or anything about stock and forex
intraday moves (daily candles only). Past results are not a forecast.

**Same code as live, with tests:** `bt_engine.py` (Python) calls the live rule
functions in `rules.py`; `docs/backtest-engine.js` is a line-by-line copy for
the browser. Tests check that the page engine, the backtest tool
(`tools/research.py`) and the live strategy give the same result on fixed
candles and settings.

## Files

| File | Purpose |
| --- | --- |
| `data/bots.json` | Bot list: id, name, market, symbol(s), data source, enabled, wallet, profile. |
| `registry.py` | Reads and checks `data/bots.json`. |
| `profiles.py` | The rules profiles per market (`crypto-btceth-v2`, `crypto`, `stock`, `forex`). |
| `rules.py` | Shared buy tests, ATR, exit test and stop calculation used by the profiles. |
| `strategy.py` | Bot 1's rules (v2), in one file with plain comments. |
| `config.py` | Pairs, candle size, starting balance, fees, rules version, drawdown limit, news and AI limits. |
| `kraken_api.py` | Public Kraken OHLC and Ticker client with retries. |
| `data_sources.py` | Kraken candles and price, Yahoo Finance daily candles. |
| `news.py` | Free RSS feeds per bot, headline parsing and symbol filtering. |
| `ai.py` | Optional Gemini note from new headlines (off without `AI_API_KEY`). |
| `ledger.py` | Paper account: cash, positions, fees, trades, equity, drawdown. |
| `runner.py` | Multi-bot check, pause/resume (global or one bot), migration, dashboard JSON export. |
| `backtest.py` | Backtest of bot 1's rules (full range or `--split`). |
| `bt_engine.py` | Backtest engine for the page and tests: calls `rules.py`, same fills as the backtest tool. |
| `docs/backtest.html`, `docs/backtest-engine.js`, `docs/backtest.js`, `docs/backtest.css` | Read-only backtest page (chart, equity, compare, trade list). |
| `tools/research.py` | Research harness: all variants, development and held-out tables. |
| `tools/fetch_history.py` | Builds `data/backtest/*.csv`: Coinbase 4h/daily candles, Yahoo daily NVDA and EUR/USD. |
| `tools/build_backtest_page.py` | Builds `docs/data/backtest/` (compact candle files per symbol, index with live defaults, venues, splits). |
| `.github/workflows/bot.yml` | Scheduled workflow: ticks all bots, commits state, logs and dashboard. |
| `.github/workflows/backtest.yml` | Manual workflow: refreshes backtest data and page files, runs tests and results, commits `data/backtest` and `docs/data/backtest`. |
| `tests/` | 107 unit tests (strategy, ledger, runner, Kraken client, backtest, platform, backtest page). |
| `docs/` | Static phone dashboard and backtest page (GitHub Pages), `docs/STRATEGY_REVIEW.md`, `docs/PLATFORM.md`. |
| `data/bots/<id>/` | Per-bot state, decision log and news. |
| `data/state.json`, `data/log.jsonl` | Old single-bot files, frozen after the move into bot 1 (kept as a record). |
| `data/backtest/` | 4h and daily candles, results, research results, sources. |
| `docs/data/backtest/` | Data the backtest page loads (candles, index). Read only. |
| `data/archive/` | Old single-bot paper account kept after a rules change. |

Run locally (Python 3.12, no third-party packages):

```bash
python3 -m unittest discover -s tests   # 107 tests, no network needed
python3 runner.py --list                # show bots and profiles
python3 runner.py                       # one paper check for every enabled bot
python3 runner.py --pause --reason "stop for now"
python3 runner.py --pause --bot crypto-xrp --reason "pause one bot"
python3 runner.py --resume              # or: --resume --bot crypto-xrp
AI_API_KEY=... python3 runner.py        # with AI news notes on
python3 backtest.py                     # full-range backtest of bot 1's rules
python3 backtest.py --split             # development and held-out parts
python3 tools/research.py both          # every variant, both parts
python3 tools/build_backtest_page.py    # rebuild docs/data/backtest/ (read only)
python3 -m http.server 8000 --directory docs   # dashboard at http://localhost:8000 (and /backtest.html)
```

## What a real-money switch would need later (NOT built, OFF in v1/v2)

Real-money trading is **not** in this repo. There is no order code, no key
handling and no exchange signing. Nothing in the current code can be flipped to
trade real money. Turning it on later would need, at minimum:

1. A separate, deliberate project or branch, reviewed by the owner.
2. Kraken API keys with **trade only** permission (never withdrawal), stored in
   GitHub Actions secrets, never in files. An IP allow-list on the keys.
3. Real order handling: limit/maker orders, partial fills, minimum order sizes
   and price precision per pair, trading halted states, and reconciliation of
exchange balance against local state every run.
4. A tested recovery path for crashes between order and state save, and an
   idempotent client order ID per signal candle.
5. A human-confirmed kill switch that cancels open orders, not only stops new ones.
6. A legal and tax check for the owner's country, and a written risk limit.
7. Evidence from a long paper run, and acceptance that the edge in the
   backtest is thin (see the review doc) and the 2026 sample lost money.

Until all of that exists, this bot stays on paper.
