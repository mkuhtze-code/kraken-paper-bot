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
| `crypto-xrp-15m` — Crypto XRP 15m (fast demo bot) | crypto | XRP/USD | Kraken 15m candles | `crypto` (3 x ATR stop) | $10,000 |
| `crypto-btc-day` — Crypto BTC Day (day trading demo, 2x) | crypto | BTC/USD | Kraken 15m + 4h candles | `crypto-daytrade` (4h filter, 15m trigger) | $10,000 |

Each bot also has a `leverage` setting: default 2, hard maximum 5, rejected
above 5 with a clear error. The five original bots are set to `leverage: 1` so
their position size is exactly as before. The day trading demo bot is 2x. Risk
is always 1% of the bot's own equity to the stop, whatever the leverage: see
**Leverage, liquidation and funding** below. The five original bots keep their
accounts, rules and wallets; only `crypto-btc-day` is new.

Each bot also has a `timeframe`: the size of the **closed candles** it looks at
(`15m`, `1h`, `4h` or `1d`). The first four bots keep their old timeframes (4h
crypto, daily stock and forex) because the field defaults to them. The XRP 15m
bot is a demonstration of a fast bot on closed 15-minute candles. How to change
it: see **How to make a bot trade more or less often** below.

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
  timeframe, enabled, paper wallet, rules profile. Add a bot by adding one
  object there.
- The workflow wakes every 5 minutes, but a guard skips the run when the last
  tick finished less than 10 minutes ago. A tick therefore lands about every 10
  to 15 minutes. `runner.py` ticks every enabled bot on each tick. Each bot has
  `data/bots/<id>/state.json` (cash, positions, trades, equity history),
  `data/bots/<id>/log.jsonl` and `data/bots/<id>/news.json`.
- A bot never trades the same candle twice; reruns log a skip. Each bot checks
  a buy once per **closed candle of its own timeframe** (15m, 1h, 4h or 1d).
- Pause: global kill switch (`data/PAUSED`, `--pause`) or per-bot
  (`data/bots/<id>/PAUSED`, `--pause --bot <id>`). The 25% drawdown rule is per
  bot.
- Stock and forex bots act only on a fresh daily candle, on market days. Crypto
  bots run any hour, on their own timeframe.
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

1. The workflow wakes every 5 minutes. A guard skips the run when the last
   tick finished less than 10 minutes ago, so one check (`runner.py`) lands
   about every 10 to 15 minutes for every enabled bot in `data/bots.json`.
2. **Crypto bots** ask Kraken's public API for the live price (Ticker) and
   closed candles of their own timeframe (OHLC: 15m, 1h, 4h or 1d). No API key
   is used. **Stock and forex bots** read Yahoo Finance daily candles and use
   closed daily candles only.
3. If a position is open, the bot checks its exit rules on every run (stop
   loss against the live price for crypto, against the daily open and low for
   stock and forex; trend break against the newest closed candle).
4. It checks the buy rules **once per closed candle of its timeframe** (15m,
   1h, 4h or daily). A rerun on the same candle cannot trade again.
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
leverage, no shorting (all trend bots are long only; shorts exist only in day
trading mode), one position per coin, at most two positions.

The other profiles (`crypto`, `stock`, `forex` in `profiles.py`) use the same
trend idea with an ATR-based hard stop and volatility-based size, risk capped at
1% of that bot's equity per trade. Each bot runs its profile on its own
`timeframe` (15m, 1h, 4h or 1d for crypto; daily only for stock and forex).
Stock and forex act on a new trading day only. Details:
[`docs/PLATFORM.md`](docs/PLATFORM.md).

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
**taker** fee, 0.40% (lowest volume tier). A bot can opt into **maker entry**
(limit order at the signal price, 0.16%, filled only if a later candle trades
through it within 3 candles, otherwise cancelled); the exit still pays taker
0.40% plus 0.05% slippage in the backtest. Bot 1 stays on taker. See **Maker
entries** below.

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

## How to make a bot trade more or less often

Each bot has a `timeframe` field in `data/bots.json`: `"15m"`, `"1h"`, `"4h"`
or `"1d"`. The bot looks at **closed** candles of that size and uses the same
rules (its profile: averages, entry lookback, stop, 1% risk cap). Stops and
size come from the ATR of that timeframe's candles, so a 15m stop is tighter
than a 4h stop. Change the one field, commit, and the next tick uses it:

```json
{ "id": "crypto-xrp", "name": "Crypto XRP", "market": "crypto", "symbol": "XRP/USD",
  "data_source": "kraken", "timeframe": "1h", "enabled": true, "wallet": 10000, "profile": "crypto" }
```

| Timeframe | A buy can happen | Most candles a day | Notes |
| --- | --- | ---: | --- |
| `15m` | once per closed 15-minute candle | 96 | Fastest. Crypto only. A tick lands every 10 to 15 minutes, so a 15m candle is checked about once or twice. |
| `1h` | once per closed 1-hour candle | 24 | Crypto only. |
| `4h` | once per closed 4-hour candle | 6 | Default for crypto bots (bot 1 and Crypto XRP today). |
| `1d` | once per closed daily candle | 1 on market days | Default for stock and forex bots (free daily data only). |

- A bot holds **one position per symbol** and only buys when it is flat. Many
trades a day needs a fast timeframe **and** signals that close quickly (stop or
trend break). A 15m bot can still trade only a few times a week if the rules do
not fire.
- "Most" is a ceiling, not a promise. The buy rules are the same. On 15m
candles the 100-bar average covers about 25 hours and the 55-bar high about 14
hours.
- **Not high-frequency trading.** The runner ticks every 5 to 15 minutes (free
GitHub Actions), so 15m candles are the fastest this can support. A crypto
stop is checked on each tick against the live price; a trend-break exit is
checked on the newest closed candle.
- To trade **less** often: use `4h` or `1d`, or test a larger fast average and
entry lookback on the backtest page first.

### The fee trap on fast bots

Fees are charged on the **stake** (the money put into the trade), not on the 1%
you risk at the stop. At 0.40% taker fee plus 0.05% slippage per fill:

- one round trip (one buy and one sell) costs 2 x (0.40% + 0.05%) = **0.90% of
the stake**;
- 5 round trips a day costs **about 4.5% of the stake a day**;
- in a 20-day month that is about 90% of the stake if the price does not move.

Worked example: a $10,000 account risks 1% = $100 per trade. Suppose a 15m stop
is 0.6% below the entry. The size formula puts about $100 / (0.6% + 0.8%) =
**$7,100** into the trade. One round trip costs about 0.90% x $7,100 = **$64**,
which is 0.64% of the whole account. Five round trips a day cost about $320, or
3.2% of the account a day, before any price move. That is why the dashboard and
the backtest page show a fee warning for fast bots: a fast bot must win more
than the fees just to break even.

The live paper bots pay the 0.40% taker fee on each fill (0.80% per round trip)
and no slippage; the backtest adds 0.05% slippage per fill (0.90%). The fee
assumption is **not** lowered for fast bots. A bot can switch to **maker entry**
(see below): the entry is a limit order at the signal price, pays 0.16%, and the
exit still pays taker 0.40% plus 0.05% slippage, so a filled round trip costs
about 0.61% of the stake. A maker fill is not guaranteed. Existing bots keep the
honest taker default (0.40%).

## Day trading bots (15m entries, 4h trend filter)

A bot with `"strategy": "daytrade"` (crypto only, `timeframe` must be `"15m"`,
profile `crypto-daytrade`) trades the day trading rules in `daytrade.py`. They
are **not** the trend rules above and the five original bots are not touched.
Five numbers (plus ATR 14): **100, 5, 20, 3, 1.5**.

1. **Trend filter (closed 4h candles, last 100 closed 4h candles).**
   - Long allowed only when the 4h close is **above** its 100-bar average **and**
     that average is higher than it was 5 bars ago (rising).
   - Short allowed only when the 4h close is **below** its 100-bar average **and**
     that average is lower than it was 5 bars ago (falling).
   - Anything else: no trade.
2. **Trigger (closed 15m candles, the last closed 15m candle is the signal).**
   - Long: the 3 candles before the signal made a **pullback** (their lowest low
     is below the lowest low of the 3 candles before them) and the signal candle
     **closes above the highest high of the 20 candles before it** (a fresh
     20-bar high). Pullback, then resume by breaking out.
   - Short: the mirror image. A 3-candle bounce (their highest high is above the
     high of the 3 before them) and the signal candle closes below the lowest
     low of the 20 candles before it (a fresh 20-bar low).
3. **Hard stop:** 1.5 x ATR(14) of the 15m candles, set at entry, never moved.
4. **Exit:** the hard stop, **or** the 4h filter no longer allows the direction
   (closed at the next 15m close / live check), **or** the liquidation price.
5. **Risk:** 1% of the bot's equity to the stop, fees included, same as every
   other bot.

- **Shorts are allowed only in this day trading mode** and are always labelled
  `SHORT` (in the log: `SELL SHORT`, on the bot page: a SHORT tag, in trades:
  "Shorted ... covered"). Every other bot is long only: a trend bot never opens
  a short, even when the market falls.
- **Maker entry** is a per-bot setting `"maker_entry": true|false` (default
  `false`, taker). With maker entry the signal does not buy at market: the bot
  places a paper **limit order at the signal close** (long) or at the signal
  close (short), with no entry slippage. It fills only if a **later** 15m candle
  trades through it (`low <= limit` for a long, `high >= limit` for a short)
  within **3 candles**; then it pays the maker fee 0.16%. If no candle trades
  through it in 3 candles the order is **cancelled** and the trade is missed.
  The exit is always taker: 0.40% plus 0.05% slippage. The live dashboard shows
  a waiting order and both the fill and the cancel are in the log.
- **What the backtest said (12 months of 15m Coinbase candles, 2025-12-30 to
  2026-12-29, BTC/USD, ETH/USD and XRP/USD, $10,000 each):** the rules mostly
  **lose**, and fees are the biggest cost. Full tables:
  [`docs/DAYTRADING_BACKTEST.md`](docs/DAYTRADING_BACKTEST.md) and the backtest
  page. Plain summary:

| Symbol | Taker entry, 1x | Maker entry, 1x | Simply holding | Fees paid (taker / maker, 1x) |
| --- | ---: | ---: | ---: | ---: |
| BTC/USD | -67.08% | -55.23% | -45.56% | $5,905 / $4,756 |
| ETH/USD | -12.53% | +2.47% | -48.16% | $4,639 / $3,955 |
| XRP/USD | -62.64% | -44.45% | -60.06% | $4,131 / $4,001 |

  - Only **2 of 12 runs made money** (ETH, maker entry, 1x and 2x). Every taker
    run lost. Maker entries cut the fee per round trip from 0.90% to 0.61% and
    improved every symbol, but they also miss trades that never fill.
  - Trade counts were 88 to 152 per symbol, win rates 3% to 7%, worst drawdowns
    29% to 71%. The 1.5 x ATR stop is tight, so most trades are small stop-outs
    and a few big trend-ride wins cannot pay the fees.
  - Leverage 2x made the same trades as 1x at the same 1% risk: the risk-sized
    position (fees inside the 1% budget) was already smaller than 1x cash
    allowed, so 2x only added the paper funding cost and a liquidation price.
  - 6 of 12 runs beat simply holding, but holding lost 46% to 60% because
    those 12 months were a down market. Beating a loss is not a profit.
  - **No tuning was done.** What would need to change if this loses: a bigger
    average win per trade (a profit target or a slower exit, not just the 4h
    filter flip), fewer and better signals (a stricter trigger), or lower fees.
    Do not add leverage to fix a losing edge.

## Leverage, liquidation and funding (paper estimates)

- `"leverage"` in `data/bots.json`: default **2**, hard maximum **5**; a value
  above 5 (or below 1, or not a number) is rejected with a clear error. The
  five original bots are explicitly `1`.
- **The 1% rule does not bend.** Position size is worked out from the stop
  distance first (fees inside the budget): `qty = (equity x 1%) / (stop
  distance + entry fee + exit fee)`. Then the notional must fit the leverage cap
  and the cash available: `margin used = notional / leverage` and
  `margin + entry fee <= cash`. Leverage can only make a position **smaller**
  than the risk budget allows, never bigger than 1% at risk. `1x` means no
  borrowing.
- **Liquidation price (paper estimate, no maintenance margin):**
  long = `entry x (1 - 1/leverage)`, short = `entry x (1 + 1/leverage)`.
  At 2x a long is liquidated at half the entry price; at 5x at 80% of it. If a
  bot's hard stop would sit **closer** than the liquidation price it is flagged
  on the position (`liq_before_stop`).
- **Liquidation check in the runner:** if the live price reaches the
  liquidation price before the stop, the runner closes the position **at the
  liquidation price**, logs `LIQUIDATION` in the decision log and records the
  trade with exit kind `liquidation`. It is never silent. The backtest does the
  same (liquidation is checked before the stop inside each candle).
- **Funding (paper estimate):** 8% a year (`FUNDING_RATE_ANNUAL` in
  `config.py`) on the borrowed part of a position (`notional - margin`),
  accrued each tick and shown on the bot page and per position, labelled as a
  paper estimate with the rate written down. 1x borrows nothing, so funding is 0.
- **3x or more:** the bot page shows a plain warning banner (a move of
  `100 / leverage` percent against the position reaches liquidation; the 1%
  cap only holds if the stop fills; gaps can lose more). The home card also
  tags the bot with its leverage.

## Maker entries (limit orders)

Every bot has `"maker_entry": true|false` (default `false`, taker 0.40%). With
`true`, the next entry is placed as a **limit order at the signal price**
instead of a market buy. It fills only if a later candle trades through the
limit within **3 candles** (`MAKER_FILL_CANDLES`), at the limit price with the
**maker fee 0.16%** and no entry slippage; otherwise it is **cancelled** and the
trade is missed. The exit is always taker (0.40% + 0.05% slippage). Round trip:
**0.61%** when a maker entry fills vs **0.90%** for taker entry. The bot page
labels the mode ("maker entry" / "taker entry"), shows any waiting limit order
with its limit, stop and expiry, and the log records `LIMIT`, `MAKER LIMIT
FILLED` and `CANCELLED`. The backtest page shows both fee paths for the same
day trading rules side by side.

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
(11,745 candles); the same hourly candles for the 1h series (**last 2 years**,
BTC, ETH and XRP) and resampled to daily (full range); **XRP 15m candles for the
last 12 months only** (Coinbase, `XRP-USD`); Yahoo Finance daily candles for
NVDA and EUR/USD (**2016-12-29 to 2026-12-29**, about 2,500 candles), every
candle used. 15m history is one year because 10 years of 15m candles is too
big for a phone page; the page prints that range above every result. This is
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
  cron `*/5 * * * *` (every 5 minutes, UTC) with a guard inside the run. If the
  last tick finished less than 10 minutes ago (`docs/data/dashboard.json`
  `heartbeat_ts`), the run stops before any bot check and commits nothing. A
  late burst of runs therefore does no harm, and a check lands about every 10 to
  15 minutes. The guard is skipped for pause/resume and for a manual run with
  `force = true`. GitHub's free tier for public repos is enough.
- **Why the schedule changed:** GitHub's schedule is best effort. On 2026-12-29
  the `*/15` schedule fired only once in about 8 hours (16:07 UTC) while manual
  runs worked. With `*/5` plus the guard, GitHub gets more chances to start a
  run, and the guard throws away the extra ones. A second, free trigger is
  optional (next section).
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

### If ticks are late: an optional second, free trigger every 15 minutes

This is **optional**. The bots run without it: GitHub's own schedule and the
guard above are enough when GitHub is on time. If your dashboard says
"No check since HH:MM, the schedule may be delayed" again, add one of these
free triggers. Both only ask GitHub to start the same **paper-bot** workflow
(`workflow_dispatch`). They cannot trade, touch money or skip the guard: a run
that arrives while the last tick is less than 10 minutes old is skipped, and a
bot never trades the same candle twice.

**What you must create first (both ways):** a GitHub **fine-grained personal
access token** for this repo only.

1. GitHub -> your picture -> **Settings -> Developer settings -> Personal
   access tokens -> Fine-grained tokens -> Generate new token**.
2. **Repository access:** Only select repositories -> `kraken-paper-bot`.
3. **Permissions -> Repository permissions -> Actions: Read and write.**
   (Contents stays "No access". Metadata is read-only automatically.)
4. Set a short expiry (for example 90 days) and generate it. Copy the token.
5. Do **not** put the token in a file in this repo. It is not a GitHub Actions
   secret (jobs cannot read secrets from outside); it goes into the cron
   service's own settings below.

**Way A: cron-job.org (no code, free)**

1. Make a free account at https://cron-job.org and choose **Create cronjob**.
2. **Title:** `paper-bot tick`. **URL:**
   `https://api.github.com/repos/mkuhtze-code/kraken-paper-bot/actions/workflows/bot.yml/dispatches`
3. **Schedule:** every 15 minutes (select "Every 15 minutes" or the times
   `:00, :15, :30, :45`).
4. **Request method:** `POST`.
5. **Headers** (Advanced -> Headers):
   - `Authorization: Bearer <your fine-grained token>`
   - `Accept: application/vnd.github+json`
   - `Content-Type: application/json`
6. **Request body:** `{"ref":"main"}`
7. Save, run **Test run** once and check the GitHub **Actions** tab for a new
   **paper-bot** run (event: `workflow_dispatch`). A good dispatch answers
   HTTP 204 (no content).

**Way B: Cloudflare Worker cron (free, small code file)**

The file [`tools/external_tick/worker.js`](tools/external_tick/worker.js) and
[`tools/external_tick/wrangler.toml`](tools/external_tick/wrangler.toml) are in
this repo. From that folder:

```bash
npx wrangler secret put GITHUB_TOKEN    # paste the fine-grained token when asked
npx wrangler deploy                     # cron */15 * * * * from wrangler.toml
```

The Worker runs every 15 minutes and calls the same dispatch URL. The token is
stored as a Worker secret, not in a file. Cloudflare's free plan covers this.

To stop either trigger: delete/disable the cron job or run
`npx wrangler delete`.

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

- **Read-only status:** "Last checked X ago" and a separate **Bot state** line
  (for example "Bot state: 5 of 5 ON, not paused"). When the last check is older
  than 45 minutes it says "No check since HH:MM, the schedule may be delayed"
  and the bot state stays on its own line, so an old check time is not read as
  a pause. A banner appears when a pause is on. Auto-refreshes each minute,
  with a 48 px **Refresh now** button that reloads the data.
- **Total across all bots:** total equity, profit or loss since start, today's
  change, open positions, bots on, fees paid, closed trades.
- **Combined equity line** across all bots (dashed line = total start).
- **A card per bot:** equity, profit or loss since start, today's change, an
  ON / PAUSED / OFF badge, and "last checked X ago". Tap a card to open the bot.

**Bot page** (tap a bot card)

- **Equity and PnL since start**, today's change, cash, fees paid, max
  drawdown, trades, **trades per day**, the bot's **timeframe** (15m, 1h, 4h or
  daily) and the **round trip cost** (fee plus slippage: 0.90% taker, 0.61%
  maker entry), then **leverage** (with the max of 5x), **maker entry**
  (yes/no with the fee) and **funding paid** (paper estimate), and the bot's
  rules line (profile, stop, risk, long only or long+short for day trading,
  source).
- **Leverage warning:** any bot at 3x or more shows a plain warning banner at
  the top of its page. The home card tags the bot with its leverage and says
  "day trade (long/short)" or "maker entry" when that applies.
- **Fee warning for fast bots:** when a 15m or 1h bot is open, a plain warning
  shows 0.40% fee + 0.05% slippage per fill = about 0.90% of the stake per
  round trip, and 5 round trips a day costs about 4.5% of the stake a day.
- **Equity chart** with the bot's starting balance as a dashed line.
- **Open positions:** leverage, position size in dollars, margin used,
  liquidation price and distance to it (paper estimate), funding cost so far
  with the rate (8% a year on the borrowed part, paper estimate), entry mode,
  hard stop and distance to stop, last price, entry price, size, money at
  risk, and the reason. A short position carries a **SHORT** tag. A waiting
  maker limit order is shown with its limit, stop and expiry.
- **Market check:** pass or fail of each buy test per symbol, with the numbers.
  For day trading bots it shows the 4h trend (long/short/flat) and the 15m
  trigger instead.
- **Last trades:** buy and sell price, PnL, side (a SHORT tag for shorts),
  leverage, exit tag (stop loss / stop gap / trend break / 4h flip /
  **liquidation**) and the full exit reason text.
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
long only, no leverage **in this interactive backtest**, one position per
symbol. The day trading rules (15m entries, 4h filter, long and short, 1x and
2x, taker vs maker) are shown in their own precomputed table on the page.

**What it shows:** a candlestick chart with the fast and slow averages, a buy
marker, a sell marker and the red dashed stop while the trade was open (drag to
pan, pinch or + / - to zoom, tap a candle for its price); the equity curve under
it; trades, win rate, total return, max drawdown, fees paid, profit factor, buy
and hold for the same dates; every trade with the plain reason it bought and
sold; the biggest wins and losses; and a compare table for two or three
settings (A, B, C). The venue (Coinbase Exchange for crypto history, Yahoo
Finance for stock and forex), the data range and the candle count are printed
above the result.

**Fast bots on the backtest page:** pick **Crypto XRP 15m** (or a 1h pick) and
a fee warning shows above the result: 0.40% fee + 0.05% slippage per fill =
0.90% of the stake per round trip, and 5 round trips a day costs about 4.5% of
the stake a day. The numbers also show **trades a day**. The fee assumption is
not lowered: 0.40% taker and 0.05% slippage stay. **Use maker fee 0.16% to
compare** is a labelled comparison only (0.61% per round trip: 0.16% maker
entry + 0.40% taker exit + 0.05% exit slippage, limit orders that rest in the
book and may not fill); **Reset to live bot settings** puts 0.40% back. Worked
example and fee maths: see **The fee trap on fast bots** above.

**Day trading table on the backtest page:** a separate section shows the day
trading rules precomputed by `tools/daytrade_report.py` on 12 months of 15m
candles for BTC/USD, ETH/USD and XRP/USD: taker vs maker entry, 1x and 2x
leverage, with trades, win rate, fees paid, funding, worst drawdown, return,
final equity and the buy-and-hold comparison. It scrolls sideways on a phone.
The full tables and plain words are also in
[`docs/DAYTRADING_BACKTEST.md`](docs/DAYTRADING_BACKTEST.md).

**Sizes:** the page (HTML, CSS, scripts, index) is about 88 KB uncompressed,
about 23 KB compressed on the wire. Candles are compact files loaded only when
you pick that bot or symbol (uncompressed): 604 KB for BTC/USD or ETH/USD 4h,
306 KB for XRP/USD 4h, 66 KB for NVDA daily, 68 KB for EUR/USD daily, about 456 KB for each 1h file (2 years), 51–81 KB for each crypto 1d file, and
912 KB for the XRP 15m file (12 months, 35,018 candles). Results are computed
in the browser for every date range and
setting (nothing precomputed), so the trade list is exact; the chart draws only
the candles in view.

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
| `data/bots.json` | Bot list: id, name, market, symbol(s), data source, enabled, wallet, profile, strategy, leverage, maker_entry. |
| `registry.py` | Reads and checks `data/bots.json`. |
| `profiles.py` | The rules profiles per market (`crypto-btceth-v2`, `crypto`, `stock`, `forex`, plus `crypto-daytrade`). |
| `daytrade.py` | Day trading rules (4h trend filter, 15m pullback-and-breakout trigger, 1.5 x ATR stop) and their backtest simulator (leverage, liquidation, funding, maker limit fills). |
| `rules.py` | Shared buy tests, ATR, exit test and stop calculation used by the profiles. |
| `strategy.py` | Bot 1's rules (v2), in one file with plain comments. |
| `config.py` | Pairs, candle size, starting balance, fees (taker 0.40%, maker 0.16%, slippage 0.05%), leverage default 2 / max 5 / warning 3, funding 8% a year, rules version, drawdown limit, news and AI limits. |
| `kraken_api.py` | Public Kraken OHLC and Ticker client with retries. |
| `data_sources.py` | Kraken candles and price, Yahoo Finance daily candles. |
| `news.py` | Free RSS feeds per bot, headline parsing and symbol filtering. |
| `ai.py` | Optional Gemini note from new headlines (off without `AI_API_KEY`). |
| `ledger.py` | Paper account: cash, long and short positions (day trading only), leverage, margin, borrowing, liquidation price, funding estimate, fees, trades, equity, drawdown. |
| `runner.py` | Multi-bot check, pause/resume (global or one bot), migration, dashboard JSON export, `--due-check` guard for scheduled runs. |
| `fees.py` | Fee maths: 0.90% taker round trip, 0.61% maker-entry round trip, 4.5% for 5 round trips a day, entry/exit cost helpers, trades per day, fast-bot fee warning text. |
| `backtest.py` | Backtest of bot 1's rules (full range or `--split`). |
| `bt_engine.py` | Backtest engine for the page and tests: calls `rules.py`, same fills as the backtest tool. |
| `docs/backtest.html`, `docs/backtest-engine.js`, `docs/backtest.js`, `docs/backtest.css` | Read-only backtest page (chart, equity, compare, trade list). |
| `tools/research.py` | Research harness: all variants, development and held-out tables. |
| `tools/fetch_history.py` | Builds `data/backtest/*.csv`: Coinbase 4h/daily candles, Yahoo daily NVDA and EUR/USD. |
| `tools/build_backtest_page.py` | Builds `docs/data/backtest/` (compact candle files per symbol, index with live defaults, venues, splits, day trading table). |
| `tools/daytrade_report.py` | Runs the day trading rules on 12 months of 15m BTC/ETH/XRP with a 4h filter (taker/maker, 1x/2x) and writes `data/backtest/daytrade_results.json` and `docs/DAYTRADING_BACKTEST.md`. |
| `.github/workflows/bot.yml` | Scheduled workflow (`*/5` cron with a 10-minute guard): ticks all bots, commits state, logs and dashboard. |
| `tools/external_tick/` | Optional free Cloudflare Worker cron that asks GitHub to start the tick every 15 minutes. Not required. |
| `.github/workflows/backtest.yml` | Manual workflow: refreshes backtest data and page files, runs tests and results, commits `data/backtest` and `docs/data/backtest`. |
| `tests/` | 167 unit tests (strategy, ledger, runner, Kraken client, backtest, platform, backtest page, timeframes, fees, schedule guard, phone pages, day trading rules, leverage maths, liquidation, maker fill/cancel, day trading backtest table). |
| `docs/` | Static phone dashboard and backtest page (GitHub Pages), `docs/STRATEGY_REVIEW.md`, `docs/PLATFORM.md`, `docs/DAYTRADING_BACKTEST.md`. |
| `data/bots/<id>/` | Per-bot state, decision log and news. |
| `data/state.json`, `data/log.jsonl` | Old single-bot files, frozen after the move into bot 1 (kept as a record). |
| `data/backtest/` | 4h and daily candles, results, research results, sources. |
| `docs/data/backtest/` | Data the backtest page loads (candles, index). Read only. |
| `data/archive/` | Old single-bot paper account kept after a rules change. |

Run locally (Python 3.12, no third-party packages):

```bash
python3 -m unittest discover -s tests   # 167 tests, no network needed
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
