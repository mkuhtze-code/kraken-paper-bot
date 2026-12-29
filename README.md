# Kraken paper-trading bot (PAPER ONLY) — rules v2

A 24/7 crypto **paper-trading** bot for **BTC/USD** and **ETH/USD** on 4-hour candles.
It reads live public Kraken market data, follows one simple trend rule, trades a
virtual $10,000 account and shows everything on a phone dashboard.

> **Paper only.** No real orders. No exchange API keys. No money can move.
> Nothing here is financial advice, and no profit is promised. Most mechanical
> trend systems lose money in choppy or falling markets. The point of v2 is to
> watch the rules work with zero money at risk.

| What | Where |
| --- | --- |
| Dashboard (phone) | https://mkuhtze-code.github.io/kraken-paper-bot/ |
| Code and state | https://github.com/mkuhtze-code/kraken-paper-bot |
| Strategy review (why v2) | [`docs/STRATEGY_REVIEW.md`](docs/STRATEGY_REVIEW.md) |
| Full decision log | [`data/log.jsonl`](data/log.jsonl) |
| Saved account state | [`data/state.json`](data/state.json) |

## What it does

1. Every 15 minutes a free GitHub Actions job runs one check (`runner.py`).
2. It asks Kraken's public API for the live price (Ticker) and closed 4-hour
   candles (OHLC) of BTC/USD and ETH/USD. No API key is used.
3. If a position is open, it checks the two exit rules on every run (stop loss
   against the live price, trend break against the newest closed candle).
4. It checks the buy rules **once per closed 4h candle**. A rerun on the same
   candle cannot trade again.
5. Every check, signal, skip, trade and error is written to `data/log.jsonl`
   with a plain-English reason, for example:
   `BUY 0.0148 BTC/USD at $48,564.80. Trend up: 4h close 49,090.20 is above the 100-bar average 47,929.19; fresh 55-bar higher high ... Hard stop at $46,136.56 (5% below entry). Risk $100.00 = 1.00% of equity $10,000.00.`
6. The account (`data/state.json`) and the dashboard data (`docs/data/dashboard.json`)
   are committed back to the repo. Nothing is lost between runs.

## The rules (v2, plain words)

The rules live in one file, [`strategy.py`](strategy.py), with comments. Long
only, no leverage, no shorting, one position per coin, at most two positions.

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
  makes no market checks and no trades.
- Drawdown limit: after a 25% fall from the equity peak, the bot takes no new
  entries. Exits still run.

**What changed from v1, in one line:** the old rules (50-bar average, 20-bar
high, 2% stop) traded too often in a falling year and got stopped out by
normal noise (34 trades, 32 losses, -23.65% in 2026). Version 2 uses a slower
filter, a 5% stop and a slower exit. The full reasoning and every test are in
[`docs/STRATEGY_REVIEW.md`](docs/STRATEGY_REVIEW.md).

## Backtest (honest numbers)

Run it yourself: `python3 backtest.py` (full range) or
`python3 backtest.py --split` (development and held-out parts separately).
All variants: `python3 tools/research.py both`.
Data is in `data/backtest/`; rebuild it from Coinbase with
`python3 tools/fetch_history.py` or the manual **backtest-data** workflow.

**Data:** Coinbase Exchange public candles (BTC-USD, ETH-USD), 1-hour candles
resampled to 4-hour UTC candles, **2016-06-01 to 2026-12-29**, 23,172 candles
for BTC and 23,176 for ETH, every candle used. This is a different venue from
Kraken (the live bot reads Kraken): both are USD spot markets, prices track
closely but are not identical. A summary of the old 2026 Kraken backtest is
kept at `data/backtest/results_kraken_2026_v1.json`.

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
- **State:** saved in the repo (`data/state.json`, `data/log.jsonl`,
  `docs/data/dashboard.json`), committed by the workflow after every run.
- **No double trades:** the workflow has a `concurrency` group (one run at a
  time, new runs wait), and the bot trades each closed 4h candle only once
  (`last_processed_candle` plus an `entry_keys` guard in the ledger). If a run
  overlaps or retries, the second run logs a skip.
- **Bad API data:** every Kraken request retries 3 times with backoff. If it
  still fails, the error is logged and the run continues with the other pair.
  A failed candle request does not stop the stop-loss check, which only needs
  the live price.
- **Dashboard:** GitHub Pages, served from `docs/` on `main`. Every bot commit
  updates `docs/data/dashboard.json` and Pages republishes it.
- **Rules changes:** the state stores the rules version. When the bot sees a
  different version than `config.py` says, it copies the old account to
  `data/archive/` and starts a fresh $10,000 paper account, so an old-rule
  position is never managed by new rules. The live account was flat ($10,000,
  no open position, no trades) when v1 became v2, so it needed no reset: the
  first v2 check simply stamped it as version 2.

### How to pause or stop

| Goal | Do this |
| --- | --- |
| Pause trading, keep the dashboard | GitHub repo, **Actions** tab, workflow **paper-bot**, button **Run workflow**, choose `mode = pause`. The bot logs the pause, creates `data/PAUSED` and shows "Trading paused" on the dashboard. |
| Resume | Same place, choose `mode = resume`. |
| Stop completely | **Actions** tab, workflow **paper-bot**, menu `...`, **Disable workflow**. No checks run. Re-enable to start again. |
| Stop without any GitHub click | Commit a file `data/PAUSED` to `main` (GitHub web editor). Delete it to resume. |

Pausing never closes an open position; it freezes the account as it is. To
close a paper position by hand, use `resume` and let the rules exit it, or edit
`data/state.json` yourself.

## Phone dashboard

Open https://mkuhtze-code.github.io/kraken-paper-bot/ on Android (portrait,
360 px wide). It shows:

- **Read-only status:** "Last checked 2 minutes ago", green/amber/red dot, a
  warning when no check ran for more than 45 minutes. Auto-refreshes each minute,
  with a 48 px **Refresh now** button.
- **Equity and PnL since start**, cash, fees paid, max drawdown, peak, trades.
- **Equity chart** (virtual $10,000 baseline dashed).
- **Open positions:** hard stop, distance to stop (percent and dollars), live
  price, size, risk, and the reason for buying.
- **Market check:** the three buy tests per pair (pass/fail).
- **Last trades:** buy and sell price, PnL, exit tag (stop loss / trend break)
  and the full exit reason text.
- **Last decisions:** the newest log lines from the bot.
- **Rules line** in the footer: which rules version and stop are active.

The page only reads `docs/data/dashboard.json`. It cannot place orders.

## Files

| File | Purpose |
| --- | --- |
| `strategy.py` | The rules (v2), in one file with plain comments. |
| `config.py` | Pairs, candle size, starting balance, Kraken fees, rules version, drawdown limit. |
| `kraken_api.py` | Public Kraken OHLC and Ticker client with retries. |
| `ledger.py` | Paper account: cash, positions, fees, trades, equity, drawdown. |
| `runner.py` | One bot check, pause/resume, rules-version reset, dashboard JSON export. |
| `backtest.py` | Backtest of the current rules (full range or `--split`). |
| `tools/research.py` | Research harness: all variants, development and held-out tables. |
| `tools/fetch_history.py` | Builds `data/backtest/*.csv` from Coinbase public candles. |
| `.github/workflows/backtest.yml` | Manual workflow: refreshes backtest data, tests and results on its branch. |
| `tests/` | 56 unit tests (strategy, ledger, runner, Kraken client, backtest). |
| `docs/` | Static phone dashboard (GitHub Pages) and `docs/STRATEGY_REVIEW.md`. |
| `data/state.json`, `data/log.jsonl` | Saved account state and full decision log. |
| `data/backtest/` | 4h and daily candles, results, research results, sources. |
| `data/archive/` | Old paper accounts kept after a rules change. |

Run locally (Python 3.12, no third-party packages):

```bash
python3 -m unittest discover -s tests   # 56 tests
python3 runner.py                       # one paper check
python3 runner.py --pause --reason "stop for now"
python3 runner.py --resume
python3 backtest.py                     # full-range backtest of the current rules
python3 backtest.py --split             # development and held-out parts
python3 tools/research.py both          # every variant, both parts
python3 -m http.server 8000 --directory docs   # dashboard at http://localhost:8000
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
   the exchange balance against local state every run.
4. A tested recovery path for crashes between order and state save, and an
   idempotent client order ID per signal candle.
5. A human-confirmed kill switch that cancels open orders, not only stops new ones.
6. A legal and tax check for the owner's country, and a written risk limit.
7. Evidence from a long paper run, and acceptance that the edge in the
   backtest is thin (see the review doc) and the 2026 sample lost money.

Until all of that exists, this bot stays on paper.
