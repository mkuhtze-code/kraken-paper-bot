# Kraken paper-trading bot (PAPER ONLY)

A 24/7 crypto **paper-trading** bot for **BTC/USD** and **ETH/USD** on 4-hour candles.
It reads live public Kraken market data, follows one simple trend rule, trades a
virtual $10,000 account and shows everything on a phone dashboard.

> **Paper only.** No real orders. No exchange API keys. No money can move.
> Nothing here is financial advice, and no profit is promised. Most mechanical
trend systems lose money in choppy or falling markets. The point of v1 is to
watch the rules work with zero money at risk.

| What | Where |
| --- | --- |
| Dashboard (phone) | https://mkuhtze-code.github.io/kraken-paper-bot/ |
| Code and state | https://github.com/mkuhtze-code/kraken-paper-bot |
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
   `BUY 0.0148 BTC/USD at $48,564.80. Trend up: 4h close 49,090.20 is above the 50-bar average 47,929.19; fresh 20-bar higher high ... Hard stop at $47,593.50 (2% below entry). Risk $100.00 = 1.00% of equity $10,000.00.`
6. The account (`data/state.json`) and the dashboard data (`docs/data/dashboard.json`)
   are committed back to the repo. Nothing is lost between runs.

## The rules (plain words)

The rules live in one file, [`strategy.py`](strategy.py), with comments. Long only,
no leverage, no shorting, one position per coin, at most two positions.

**Buy** when a closed 4-hour candle passes all three tests:

| Test | Plain meaning |
| --- | --- |
| Close above the 50-bar average | The price is in an up-trend (average of the last 50 closes). |
| Fresh higher high | The close is higher than the highest high of the 20 candles before it. Buyers are pushing to new ground. |
| 50-bar average is rising | The average is higher than it was 5 candles ago. The trend is up, not flat. |

**Hard stop:** fixed at 2% below the price paid. It is set at entry and never moved.

**Position size:** risk 1% of equity at the stop, fees included.
`qty = (equity x 1%) / ((entry - stop) + entry fee + stop fee)`. With a 2% stop
that is about 49% of the account in the coin, always less than the cash held.

**Sell** when either happens:

- **Stop hit:** the live price reaches the stop. Loss is about 1% of equity.
- **Trend break:** a 4-hour candle closes below the 50-bar average. Sell at the
  live price on the next check. (In practice this mostly closes winners that ran
  up, because a fixed 2% stop is usually hit first.)

**Fees:** every fill is a market order, so the paper account pays Kraken's
**taker** fee, 0.40% (lowest volume tier). The **maker** rate (0.25%) is in
`config.py` for a future limit-order version and is not used today.

**Kill switches**

- `data/PAUSED` file (or the `pause` workflow action): the bot still runs but
  makes no market checks and no trades.
- Drawdown limit: after a 25% fall from the equity peak, the bot takes no new
  entries. Exits still run.

## Backtest (honest numbers)

Run it yourself: `python3 backtest.py` (the 4h candle files and results are in
`data/backtest/`; rebuild them from Kraken with `python3 tools/fetch_history.py`
or the manual **backtest-data** GitHub Actions workflow).

| Item | Value |
| --- | --- |
| Data | Kraken 4h candles, **2026-01-01 00:00 UTC to 2026-12-29 00:00 UTC** |
| Candles | 2,173 per pair (BTC/USD and ETH/USD), every candle used, no date picking |
| Costs | 0.40% taker fee per fill, 0.05% slippage per fill, against us |
| Start / end | $10,000.00 to $7,635.48 |
| **Total return** | **-23.65%** |
| **Max drawdown** | **25.18%** |
| **Trades** | **34** (2 wins, 32 losses) |
| **Win rate** | **5.9%** |
| Fees paid | $840.18 |
| Profit factor | 0.08 |
| BTC/USD only | 14 trades, 7.1% win rate, -$781.46 (buy and hold: -44.75%) |
| ETH/USD only | 20 trades, 5.0% win rate, -$1,583.06 (buy and hold: -47.56%) |

How to read this:

- 2026 was a falling market for both coins (BTC about -45%, ETH about -48%).
  A long-only trend follower gets whipsawed: it buys breakouts that fail, loses
  about 1% each time, and pays fees on every round trip.
- The 25% drawdown kill switch did its job: it blocked 45 further buy signals
  after mid-July 2026, and the account sat in cash until the end of the data.
  Without it, the loss was -26.38% with 53 trades.
- The strategy lost less than simply holding the coins, but it still lost.
  **This is not a profitable system in this sample, and that is reported as-is.**

Data sources: Kraken's free OHLCVT quarterly archives for 2026 Q1, Q2 and Q3
(4-hour CSVs, fetched from the archive ZIPs with range requests by
`tools/fetch_history.py`), plus Kraken's public OHLC endpoint for the latest
720 candles (2026-08-31 to 2026-12-29). The REST endpoint alone only returns the
last 720 candles (about 120 days). Kraken's full history (about 7.3 GB, 2013
onwards) was **not** downloaded, so older years are not covered.

Assumptions: a signal at a 4h close fills at that close plus slippage (the live
bot fills at the live price within minutes of the close); inside a candle the
stop is checked before the trend-break rule; a candle that opens below the stop
fills at the open; open positions at the end are closed at the last close.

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

The page only reads `docs/data/dashboard.json`. It cannot place orders.

## Files

| File | Purpose |
| --- | --- |
| `strategy.py` | The rules, in one file with plain comments. |
| `config.py` | Pairs, candle size, starting balance, Kraken fees, drawdown limit. |
| `kraken_api.py` | Public Kraken OHLC and Ticker client with retries. |
| `ledger.py` | Paper account: cash, positions, fees, trades, equity, drawdown. |
| `runner.py` | One bot check, pause/resume, dashboard JSON export. |
| `backtest.py` | Backtest over the saved Kraken data. |
| `tools/fetch_history.py` | Rebuilds `data/backtest/*.csv` from Kraken's public archives. |
| `.github/workflows/backtest.yml` | Manual workflow: refreshes the backtest data and results. |
| `tests/` | Unit tests for strategy, ledger, runner, Kraken client. |
| `docs/` | Static phone dashboard (GitHub Pages). |
| `data/state.json`, `data/log.jsonl` | Saved account state and full decision log. |
| `data/backtest/` | 4h candles and backtest results. |

Run locally (Python 3.12, no third-party packages):

```bash
python3 -m unittest discover -s tests   # 49 tests
python3 runner.py                       # one paper check
python3 runner.py --pause --reason "stop for now"
python3 runner.py --resume
python3 backtest.py                     # prints the backtest table
python3 -m http.server 8000 --directory docs   # dashboard at http://localhost:8000
```

## What a real-money switch would need later (NOT built, OFF in v1)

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
7. Evidence from a long paper run, and acceptance that the backtest above lost
   money in its sample.

Until all of that exists, this bot stays on paper.
