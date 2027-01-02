# Strategy Finder

One place on the Backtest page where the owner picks one asset, enters starting
money, picks an aggressiveness level and presses **Find strategies**. It returns
the strategies from the library that passed an honest test on that asset, with
the exact settings to use.

Paper only. Nothing here changes a live bot, writes a bot setting or places an
order. Past results do not promise future profit.

## Why the search runs off the phone

The browser search stopped at 51 of 480 settings on a phone because of the
browser time limit. The Strategy Finder therefore does **not** run the search in
the phone browser.

1. The Backtest page collects the asset (one of the 31 series in
   `docs/data/backtest/index.json`, grouped by market and timeframe), the
   starting money and the level.
2. **Find strategies** asks GitHub Actions to start
   `.github/workflows/strategy-finder.yml` with `workflow_dispatch`. The page
   uses the owner's saved dashboard GitHub token from `localStorage`, the same
   token the existing **Send to a bot** action uses. No token is embedded in the
   page or its scripts.
3. The workflow runs `tools/strategy_finder.js` on the server with Node. It has
   no browser time limit and uses the same backtest engine and settings search.
4. The job writes live progress to
   `docs/data/finder/progress/<key>.json` and the result to
   `docs/data/finder/results/<key>.json`, updates
   `docs/data/finder/index.json`, and commits them on `main`.
5. The page polls those JSON files and shows a live progress line such as
   `Searching settings 120 of 480 (...)` or `Running, about 2 minutes.`
6. Finished results are saved on the server and also cached in the browser keyed
   by asset, starting money and level. The same choice is then instant next
   time.

The cache key is `<series-id>__<rounded funds>__<level>`, for example
`btc-1d__10000__balanced`.

## What it tests

For the selected series, the server loops over every rule family the engine can
run on that asset:

- `trend-breakout` (all markets and timeframes in the data index),
- `trend-volume-gated` (same, only when the series has usable volume; volume is
  never invented or filled),
- `daytrade` (crypto 15m where enough 15m and 4h history exists for the 100-bar
  4h filter),
- `orb` (forex 15m pairs EUR/USD, GBP/USD, USD/JPY, using the modelled spread).

Searches reuse `docs/backtest-search.js` with a bounded server budget
(`144` settings for 4h/1d, `96` for 1h, `64` for 15m; day trade tries its fixed
32-variant grid and checks the top 8 chosen on tune and prove only). Search
selection sees only tune and prove data. The holdout is used only for the final
honest gate.

The dates use the research split in `index.json`:

- **Tune:** first half of `dev_start .. dev_end`
- **Prove:** second half of `dev_start .. dev_end`
- **Unseen / holdout:** `holdout_start .. holdout_end`, split into 3 unseen
  slices plus the whole holdout

Series that only exist inside the holdout window (the 15m files) use the same
half / quarter / quarter proportions over their own data range, so they still
get tune, prove and unseen blocks instead of an empty test.

Costs come from the venue of the prices: Coinbase Exchange 0.60% taker / 0.40%
maker for Coinbase crypto candles, Binance 0.10% / 0.10% for Binance candles
and the default stock/forex series, plus measured/default slippage. The engine
uses next-open fills where it fills at the next open, fees on every fill and
slippage against the trade. ORB uses the modelled FX spread and 0.05% slippage
per fill, with no taker fee.

### Winner gate

A strategy counts as a winner only if **every** slice (tune, prove, all 3 unseen
slices) **and** the whole holdout passes:

- at least 10 trades,
- profit factor above 1,
- total return after fees above 0,
- median trade after fees above 0.

The gate is in `docs/strategy-finder.js` (`sliceReject`, `evaluateCandidate`,
`selectWinners`) and is tested in `tests/strategy_finder_unit.js` and
`tests/test_strategy_finder.py`. A lucky top score is never promoted: one failed
slice or a failed holdout rejects the candidate.

Winners are ranked by unseen-slice return first, then profit factor, then
shallower worst drawdown, then more trades (`rankWinners`, `compareWinners`).

If nothing passes, the result says plainly: `No strategy passed on unseen data
for <asset>.` It also shows the best 3 failed candidates with the slice that
failed and the exact reason.

## Aggressiveness levels

The level sets money risk, leverage cap and the drawdown pause only. The pass
test is identical at every level, so Aggressive never lets a losing rule
through.

| Level | Risk per trade | Leverage | Drawdown pause |
| --- | --- | --- | --- |
| Conservative | 0.5% of equity | 1x | 10% |
| Balanced | 1% of equity | 1x | 25% |
| Aggressive | 2% of equity | up to 2x, never above the bot's `leverage_max` | 40% |

Each result row shows the level and its risk numbers. The same three-level
control is on bot create/edit. It sets `risk_mode`, `risk_value`, `leverage`,
`leverage_max` and `drawdown_pause_pct`, and the bot card shows the level. Old
bots without these fields keep their current values and the 25% drawdown
default. The protected `crypto-day-median` bot is never changed.

## Results screen

Title: `Winning strategies for <asset> with $<funds>`.

Each winning row shows:

- strategy name and timeframe,
- exact settings,
- return % after fees on the unseen dates,
- win rate,
- profit factor,
- worst drawdown,
- trades,
- buy and hold over the same unseen dates,
- aggressiveness level with its risk, leverage and drawdown pause,
- **Send to a bot** (the existing picker and confirm step; the write happens
  only after the owner presses confirm, and day-trade/protected bots are never
  offered) and **Fill backtest** (fills the trend or ORB form; it never runs a
  live bot).

The screen also always shows the fees used, the dates tested and one short
line: past results do not promise future profit. Paper only.

## Files

- `docs/strategy-finder.js` — pure gate, ranking, split and aggressiveness
  helpers shared by the browser and server.
- `docs/backtest.html`, `docs/backtest.js`, `docs/backtest.css` — phone controls,
  live progress, result rows and actions.
- `tools/strategy_finder.js` — server-side search job.
- `.github/workflows/strategy-finder.yml` — GitHub Actions job that runs the
  search and commits progress and result JSON.
- `docs/data/finder/` — result cache, progress files and `index.json`.
- `tests/strategy_finder_unit.js`, `tests/test_strategy_finder.py` — tests.

## What to try on the phone

1. Open the Backtest page.
2. In **Strategy Finder**, pick one asset (grouped by market and timeframe).
3. Enter starting money (default $10,000).
4. Pick Conservative, Balanced or Aggressive.
5. Press **Find strategies**.
6. Watch the progress line. The first run takes about 2 minutes. The same
   choice after that is instant.
7. Read the winning rows, or the plain "no strategy passed" message and best 3.
8. Use **Fill backtest** to inspect one in the full backtest, or **Send to a
   bot** and confirm to queue it to a matching paper bot.
