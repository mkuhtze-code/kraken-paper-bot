# The strategy search loop (research tool)

The owner's idea in his own words:

> "an algorithm which takes a set of rules, runs backtest, finds issues, applies new
> parameters to help, runs new backtest and keeps cycling until it can not only learn
> but get better at that set of rules"
> "expedite backtesting by running say 100 or 1000 bots simultaneously"
> "don't isolate the winner. analyse the bell curve or median values to get the best
> picture. isolating the winner, as you said, isolates luck."

This is the build of that idea. It is a **research tool**. It proposes settings only. It
never changes a live bot by itself. A proposal is turned into a live bot only by a manual
edit of `data/bots.json`.

Read-only rules it follows:

- **No lever.** Leverage, risk per trade, the coin list, the fee assumptions and the
  funding rate are fixed per rule family. Only the settings listed in the bounds move.
- **No raising the fee assumptions down.** Taker 0.40%, maker 0.16%, slippage 0.05% and
  funding 8% a year stay as they are.
- **No selecting on the sealed block.** The search never reads the sealed candles. The
  sealed block is opened once, at the end, by a separate command.
- **No overwriting old run reports.** A run id that already exists is refused.

## How to run it

Plain Node (v18 or newer; no packages, no browser, no page). Cached candles only: no
network calls.

```sh
# npm scripts (package.json)
npm run research -- --rule day --market crypto --population 300 --generations 3
npm run research:day            # day rule, crypto, 300 per generation, 3 generations
npm run research:trend          # plain trend rule, crypto 4h, 300 per generation, 3 generations
npm run research:regime         # hold-above-average rule, crypto daily, 100 per generation, 2 generations
npm run research:sealed -- --run-id <run-id>
npm run research:test           # node unit tests (split, bounds, summary, plateau)

# or directly
node research/run.js search --rule day --market crypto --population 300 --generations 2 --seed 1
node research/run.js search --rule trend --market crypto --timeframe 4h --population 1000 --generations 6 --seed 1
node research/run.js search --rule regime --market stock --timeframe 1d --population 100 --generations 2 --seed 1
node research/run.js sealed --run-id day-crypto-20261229-1
```

Options for `search`:

| Option | Values | Meaning |
|---|---|---|
| `--rule` | `day`, `trend`, `regime` | Rule family (see below) |
| `--market` | `crypto` (day: crypto only); trend and regime: `crypto`, `stock`, `forex` | Coins or symbols to test: crypto = BTC/USD, ETH/USD, XRP/USD; stock = NVDA; forex = EUR/USD |
| `--timeframe` | trend crypto: `4h` (default) or `1d`; stock, forex and regime: `1d` only; day: ignored | Candle size. A timeframe the rule does not have for that market is rejected |
| `--population` | day and trend: 300 to 1000; regime: 40 to 1000 | Variants in each generation. Values outside are rejected. If the bounded space is smaller than the population, the whole space is tried and the loop stops |
| `--generations` | 1 to 8 | Maximum generations. Values outside are rejected |
| `--seed` | whole number | Random seed (a run is repeatable with the same seed) |
| `--workers` | 1 to 16 | Worker threads (default: CPU count - 1, at most 8) |
| `--run-id` | letters, numbers, `.`, `-`, `_` | Report name. Default: `<rule>-<market>-<UTC time>`. An existing id is refused: old run reports are never overwritten |

From GitHub: **Actions → research-loop → Run workflow**. The workflow is manual only
(`workflow_dispatch`, no cron) and takes `rule`, `market`, `timeframe`, `population`,
`generations` and `seed`. It runs the search, rebuilds the backtest page index, runs
the test suite and commits `data/research/`, `data/proposals/` and
`docs/data/backtest/index.json`. It does **not** open the sealed block.

### What one run costs in time

Measured on the first run (day rule, crypto, 300 per generation, 2 generations, 2 worker
threads): **300 variants in generation 0 took 144 s** (about 1 second per variant across
3 coins x 2 blocks), then about 2 more minutes for generation 1 and the plateau
neighbours: **about 6 minutes in total**. The trend rule is much faster (4h or daily
candles: tens of seconds). The GitHub runner has more cores, so the same run is quicker
there. Guidance: 300 x 2 generations is well under 10 minutes on 2 cores; for 1000 x 3
on the day rule use the GitHub workflow, not a laptop. The loop stops earlier if
nothing improves for two generations.

## The three rule families and their bounds

Every setting is bounded. A value outside its minimum/maximum, off its step grid, a
word that is not in its list, or a setting that is not in the list is **rejected with an
error, never clipped silently** (`research/bounds.js`, tested in `tests/research_unit.js`
and `tests/test_research_loop.py`).

### 1. Day trading rule (`day`, 15m trigger with a 4h trend filter, long and short)

Fixed (not tuned): $250 risk per trade (dollar setting), leverage 2x with a 50x ceiling,
1.6x liquidation gap (stop at most 60% of the distance to liquidation), confirm window 4
candles, maker fill window 3 candles, fresh-4h breakout lookback 20 and window 24 x 15m,
$10,000 start per coin.

| Setting | Min | Max | Step / values | Default (live demo bot) | What it moves |
|---|---:|---:|---|---|---|
| `filter_ma` | 50 | 200 | 10 | 100 | 4h trend-length average (bars) |
| `filter_slope_lb` | 1 | 10 | 1 | 5 | bars for the 4h average slope check |
| `breakout` | 10 | 40 | 5 | 20 | 15m breakout lookback (bars) |
| `pullback` | 1 | 4 | 1 | 3 | pullback / bounce depth (candles) |
| `stop_atr` | 1.0 | 3.0 | 0.25 | 1.5 | ATR multiple for the stop (swing still wins when further) |
| `atr_period` | 10 | 20 | 2 | 14 | ATR length on 15m candles |
| `confirm_candles` | 0 | 3 | 1 | 2 | 0 = enter on the trigger candle (current entry); n = wait for n closes beyond the signal close |
| `exit_mode` | | | `filter_flip`, `target_1.5`, `target_2`, `trail_4h`, `time_16` | `filter_flip` | exit type |
| `fee_mode` | | | `taker`, `maker` | `taker` | entry fee model |

The bounded space has 9,676,800 distinct setting sets; a run scores at most a few thousand of them.

Cached data: `data/backtest/{BTC,ETH,XRP}USD_15.csv` (15m, 12 months, Coinbase Exchange)
and `..._240.csv` (4h filter, full history). Time axis: 15m close time (`t + 900`); the
first day of 15m candles is warm-up and is in no block.

### 2. Plain trend rule (`trend`, long only: above average + fresh breakout, exit below average)

Fixed (not tuned): 1% of equity risk per trade, leverage 1x (no borrowed money, so no
funding), taker exit + slippage, 1.6x liquidation gap, $10,000 start. Entry and exit
tests are the **same functions as the backtest page** (`docs/backtest-engine.js`:
`evaluateEntry`, `evaluateExit`, `stopFor` rule profile), not a second copy.

| Setting | Min | Max | Step / values | Default (live profile) | What it moves |
|---|---:|---:|---|---|---|
| `entry_ma` | 20 | 200 | 10 | 100 | fast average for the entry (bars) |
| `exit_ma` | 20 | 200 | 10 | 100 | slow average for the exit (bars) |
| `breakout` | 10 | 120 | 5 | 55 | breakout lookback for the entry (bars) |
| `slope_lb` | 1 | 10 | 1 | 5 | bars for the fast-average slope check |
| `stop_atr` | 1.0 | 4.0 | 0.25 | 3.0 | ATR multiple for the hard stop |
| `atr_period` | 10 | 20 | 2 | 14 | ATR length (bars) |
| `fee_mode` | | | `taker`, `maker` | `taker` | entry fee model |

The bounded space has 12,952,680 distinct setting sets.

Cached data: `docs/data/backtest/btc-4h.json`, `eth-4h.json`, `xrp-4h.json` (crypto, 4h);
`btc-1d.json`, `eth-1d.json`, `xrp-1d.json` (crypto, daily); `nvda-1d.json` (stock, daily);
`eurusd-1d.json` (forex, daily). The trend rule is one portfolio over the symbols of the
market. The fast signal arrays in `research/core.js` (`trendArrays`) are checked against
`evaluateEntry` / `evaluateExit` on cached candles by `tests/test_research_loop.py`.

### 3. Regime rule (`regime`, long only: hold while the daily close is above the N-day average)

The "daily 200 regime" rule from `docs/STRATEGY_RESEARCH.md` shortlist. Buy when the
daily close is above the N-day moving average; stay long while the close stays above the
average (less the exit band); sell at the close when it closes below it. No stop, no
short, one position at a time. Fixed (not tuned): all cash in one position (100% of
equity), leverage 1x (no borrowed money, so no funding), $10,000 start per coin. Taker
entry at the signal close + 0.05% slippage with 0.40% fee, or maker limit at the signal
close with 0.16% fee (fills only if a later daily low trades through it within 3 days);
exit always taker 0.40% + 0.05% slippage.

| Setting | Min | Max | Step / values | Default | What it moves |
|---|---:|---:|---|---|---|
| `ma_days` | 50 | 300 | 25 | 200 | daily average length (days) |
| `band_pct` | 0 | 5 | 1 | 0 | exit only when the close is below the average by more than this % |
| `fee_mode` | | | `taker`, `maker` | `taker` | entry fee model |

The bounded space has 132 distinct setting sets (11 x 6 x 2).

Cached data: `btc-1d.json`, `eth-1d.json`, `xrp-1d.json` (crypto daily: BTC, ETH, XRP);
`nvda-1d.json` (stock daily: NVDA); `eurusd-1d.json` (forex daily: EUR/USD). Each coin
is scored on its own $10,000 account and the block return is the median over the coins.

## One cost core (shared with the backtest page)

`research/core.js` is the only place the research code does cost maths:

- **Fees**: taker entry 0.40%, maker entry 0.16%; exit is always taker 0.40% plus 0.05%
  slippage. Taker entry also pays 0.05% slippage. A maker entry is a limit order at the
  signal close, with no entry slippage; it fills only if a later candle trades through
  it within 3 candles, otherwise it is cancelled and the trade is missed.
- **Funding**: 8% a year on the borrowed part (notional - margin), accrued per candle
  while a position is open. At 1x the borrowed part is zero.
- **The loss calculator** (`calcTrade`): the same rules as `ledger.calc_trade` on the
  bot page. Size = risk amount / loss per unit at the stop (stop distance + entry fee +
  exit fee), cut to the leverage cap, the cash and the 1.6x liquidation gap (stop at
  most 60% of the distance to liquidation). Every trade risks the same money, not the
  same stop. If nothing fits the trade is skipped.
- The constants are checked against `config.py` by a test, `calcTrade` is checked
  against `ledger.calc_trade` on a grid of cases, and the day simulator is checked
  against `daytrade.simulate` on the same cached candles (trades, exit kinds, fees,
  funding, return, drawdown) in `tests/test_research_loop.py`.

The 15m/4h day trigger and filter are a port of `daytrade.py` (Python cannot run inside
the Node worker threads). The day and trend families call the one `calcTrade` and the
one close function layout in `research/core.js`; the trend stop uses `stopFor` and its
rule profile from `docs/backtest-engine.js`, the same file the backtest page runs. The
regime rule is full-equity at 1x with no stop, so it charges the same fee and slippage
constants directly, and the maker limit uses the same 3-candle fill window as the other
rules.

## The three time blocks (no peeking)

Each data set is cut by time into three blocks (`research/splits.js`):

| Block | Size | Who reads it |
|---|---|---|
| **tune** | oldest half | The search. All selection happens here. |
| **prove** | next quarter | The search. Fitness = the lower of the tune and prove return. |
| **sealed** | last quarter | **Nobody in the search.** Opened once, by `node research/run.js sealed --run-id ...`, after the choice. |

How no peeking is enforced:

- Before the workers start, `run.js` computes the split and passes `cutoff = prove_end`
  to the worker pool. Each worker loads the cached candles and cuts them with
  `visibleDay` / `visibleTrend`: every 15m candle closing after `prove_end` and every 4h
  candle closing after `prove_end` (trend: every bar stamped after `prove_end`) is
  dropped **before** any variant is scored. The sealed candles are never loaded during a
  search.
- The day simulator closes an open position at the last candle **inside the block**, never
  at the last candle of the file (that would peek at sealed prices).
- The `sealed` command is the only code path that passes `cutoff: null`. It refuses to
  run a second time for the same run ("it opens once only") and refuses a run that has
  no proposal.
- Tests: `tests/research_unit.js` checks the split is half / quarter / quarter with no
  gap or overlap, and that a visible copy contains no bar past the prove end while the
  full data still has the sealed bars. `tests/test_research_loop.py` checks the runner
  and worker contain the cut and no browser or network code.

The run report prints the three blocks with UTC dates and the number of variants tried.

For the first day run (12 months of 15m data): tune 2025-12-30 21:15 UTC to
2026-06-30 21:07 UTC, prove 2026-06-30 21:07 UTC to 2026-09-29 21:03 UTC, sealed
2026-09-29 21:03 UTC to 2026-12-29 21:00 UTC.

## The search

1. **Generation 0**: the rule's default settings (the live demo bot for the day rule) plus
   random settings drawn from the bounded grid, up to `population` variants.
2. **Score each variant** on the tune block and the prove block:
   - on each block and each coin, run the rule with the loss calculator, fees and funding;
   - the variant's block return = **median return over the coins** (one lucky coin cannot
     carry it);
   - the variant's block drawdown = worst drawdown over the coins;
   - **fitness = min(tune return, prove return)**. A setting that only works in one half
     is not good.
3. **Keep the best slice**: the top 15% (at least 8) of all variants so far.
4. **Breed the next generation**: the elite are kept; every other variant is a copy of an
   elite parent with one or two settings moved one step (numeric +-1 step, or a choice
   setting switched to another allowed word), always inside the bounds. No duplicate
   setting set is scored twice.
5. **Stop** after `generations` generations, or when the best fitness does not improve
   for two generations in a row. The report says which.
6. **Every variant is logged** in `data/research/<run-id>.json` with its id, generation,
   settings, parent id, the list of settings that changed (old -> new), fitness, tune and
   prove return/drawdown/trades and per-coin numbers. `variants_tried` is the number of
   distinct settings scored (population + mutation children + plateau neighbours).
7. **Plateau check**: after the loop the top 8 candidates by fitness get all their
   one-step neighbours scored (neighbours that are already in the table are reused).

## The scoring rule (the owner's point)

The report judges the **population distribution**, not the top row. For each view (tune,
prove, fitness) it reports:

| Field | Meaning |
|---|---|
| `n` | variants tried |
| `median` | median return after fees |
| `p10`, `p90`, `spread` | 10th and 90th percentile, spread = p90 - p10 (the bell curve width) |
| `best`, `worst` | the top and bottom rows (shown for information, not used as the pick) |
| `beat_fees`, `beat_fees_share` | how many variants made money after fees (return > 0) |
| `beat_hold`, `beat_hold_share` | how many beat holding. Tune/prove: return above the median buy-and-hold of the coins on that block. Fitness: beat holding on both blocks |
| `median_variant_dd` | worst drawdown (over the coins) of the variant that sits at the median return |
| `worst_drawdown` | worst drawdown of any variant (for context) |

Buy-and-hold is the simple price change from the first close to the last close of the
block, no fees, no leverage, median over the coins.

### The plateau pick (not the top row)

A high row can be luck. The pick is the **centre of a broad cluster of good settings**:

- Take the top candidates by fitness.
- A candidate is **broad** only when the candidate and **every** one-step neighbour on
  every side is good (fitness > 0 after fees). For numeric settings that means one step
  down and one step up (when inside the bounds); for a choice setting, every other
  allowed value. A neighbour that was never scored is missing and counts as not good.
- Among the broad candidates, pick the one with the highest plateau median (median
  fitness of the candidate and its good neighbours; ties go to the higher own fitness).
- **A spike that stands alone is rejected**: if no candidate has all neighbours good, no
  proposal is written and the report says why (best candidate, good/neighbour counts,
  the bad or missing neighbours).
- If nothing made money after fees on both blocks, no proposal is written either.

The proposal is written to `data/proposals/<run-id>.json` with `"status": "proposal"`,
the settings, the score (fitness with tune and prove), the population medians, the number
of good neighbours and the sealed result once opened. It is **not** a live bot. To use
it, edit `data/bots.json` by hand and run the tests.

## Reading the report

For each run id there are up to three files and one page row:

- `data/research/<run-id>.json` — every variant (settings, parent, changes, scores,
  per-coin returns, drawdowns, trades, fees, funding) and the summary, blocks, bounds,
  cost model, plateau check, proposal and sealed result.
- `data/research/<run-id>.md` — the plain-words summary: run, time blocks, population
  distribution table, proposed setting (or why not), sealed block, top 10 rows for
  information, honest note.
- `data/proposals/<run-id>.json` — the proposal only (if a broad cluster exists).
- Backtest page section **"Strategy search runs (research loop)"** (`docs/backtest.html`,
  `docs/backtest.js`, data from `docs/data/backtest/index.json`): one row per run with
  date, rule, variants tried, median, share beating fees, chosen settings and the sealed
  block result once opened. It scrolls sideways on a phone; full settings are printed
  under the table.

How to judge a run in plain words:

1. Look at the **median** and the **share beating fees** first. If most variants lose
   money and the median is negative, the rule family has no edge here; the best row is
   the lucky winner the owner warned about.
2. Look at the **spread** (p10 to p90). A wide spread with a positive median means the
   settings matter; a narrow spread around zero means noise.
3. Look at the **median variant drawdown**, not the best variant's drawdown.
4. If there is a proposal, check the **neighbours**: all of them must be good. A lone
   spike is not proposed.
5. Then open the sealed block once and compare: does it hold? See below.

## Opening the sealed block (once)

```sh
node research/run.js sealed --run-id <run-id>
# or: npm run research:sealed -- --run-id <run-id>
```

This loads the full cached candles (including the sealed quarter), runs the **already
chosen** setting on the sealed block only, and writes the result into the run JSON and
markdown (and into the proposal file):

- sealed return after fees (median over the coins) and buy-and-hold on the sealed block;
- worst drawdown over the coins and trades;
- per-coin returns, drawdowns, trades and fees;
- **the number of variants tried, printed beside the result** (so a reader can see how
  many chances the search had);
- a verdict: confirmed (made money after fees and beat holding), weak (made money but did
  not beat holding), or rejected (lost money after fees: do not promote it).

It cannot change the choice: the setting is read from the finished run report and
nothing is re-tuned. Running it a second time fails ("it opens once only"). The report
never selects on the sealed block; it can only confirm or reject the proposal. After
opening, run `python3 tools/build_backtest_page.py` so the page row shows the sealed
result.

## Honest note

**Trying 1000 settings always produces a lucky winner.** A search over a bounded grid
will find something that looks good on the tune and prove blocks even when there is no
edge: the top row of any large table is the maximum of many noisy numbers, not a
discovery. That is why:

- the run is judged by the **distribution** (median, 10th/90th percentile, share beating
  fees, drawdown of the median variant), not by the top row;
- the pick must sit in a **broad plateau**: every neighbour one step away must also be
  good, so a setting that only works at one exact point is rejected as a spike;
- the **sealed block** was never seen by the search, is opened **once**, and its result
  is printed with the number of variants tried beside it. A winner that does not hold on
  the sealed block, or that stops being good when a setting moves a small step, is not a
  real edge;
- the loop never lowers the fees, raises leverage, adds coins or tunes the risk setting
  to make a result look better;
- a proposal is only a proposal. Turning it into a live bot is always a manual edit.

Even a proposal that passes the plateau test and the sealed block is one past path. It is
not a promise of future profit.

## First run (day rule, small population)

See `data/research/day-crypto-20261229-1.md` for the full report. The numbers are in
that file and in `data/research/day-crypto-20261229-1.json`; they are summarised here
after the run.

First run: `day-crypto-20261229-1`, day rule, crypto (BTC/USD, ETH/USD, XRP/USD), population 300,
2 generations, seed 1, 2 worker threads. **671 variants tried** (300 in generation 0, 255 new in
generation 1, 116 plateau neighbours). Wall time: **430 s (7.2 min)** on 2 cores.

Blocks (UTC): tune 2025-12-30 21:15 to 2026-06-30 21:07, prove 2026-06-30 21:07 to 2026-09-29
21:03, sealed 2026-09-29 21:03 to 2026-12-29 21:00. Buy and hold (median over the three coins):
tune **-44.36%** (BTC -33.4%, ETH -46.8%, XRP -44.4%), prove **+43.91%** (BTC +42.9%, ETH +71.2%,
XRP +43.9%).

| View | Variants | Median | 10th pct | 90th pct | Best | Worst | Beat fees | Beat holding | Median variant drawdown |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Tune | 671 | -11.76% | -47.75% | +11.00% | +44.44% | -96.75% | 129 (19.2%) | 592 (88.2%) | 21.09% |
| Prove | 671 | -9.72% | -30.05% | +3.42% | +14.17% | -79.97% | 85 (12.7%) | 0 (0.0%) | 10.02% |
| Fitness = min(tune, prove) | 671 | -14.46% | -48.09% | -0.44% | +12.68% | -96.75% | 66 (9.8%) | 0 (0.0%) | 40.35% |

What the numbers say in plain words:

- **Most settings lose money after fees on both blocks.** The median variant loses 11.76% on tune
  and 9.72% on prove; only 66 of 671 (9.8%) made money on both.
- **No setting beat holding on both blocks.** Holding lost 44% in the tune half and gained 44% in
  the prove quarter; no variant beat holding on the prove quarter, so none beat it on both.
- **The winners are a cluster of maker-entry + flip-exit settings, not a broad plateau.** 63 of the
  66 positive variants use maker entry and the flip exit; most use one confirmation candle (28) or
  three (25). They sit at the edge of the bounds (`filter_ma` 200, `pullback` 1).
- **No proposal.** All 8 best candidates were checked; none had every one-step neighbour good. The
  best candidate (fitness +8.56%: tune +11.79%, prove +8.56%, maker entry, `filter_ma` 200,
  `breakout` 30, `pullback` 1, `confirm_candles` 1) had 9 of 17 neighbours good: moving
  `filter_ma` 200 -> 190 gave -3.10%, `pullback` 1 -> 2 gave -21.26%, `confirm_candles` 1 -> 0 gave
  -17.20%. The loop calls this a spike and writes no proposal and no proposal file.
- **The live demo settings scored tune +1.98%, prove -8.12%** in the same run (fitness -8.12%).
- **No bot was changed.** The demo day bot stays as it is; nothing was proposed.

What the sealed block would test next: nothing on this run, because there is no proposal to test
(the `sealed` command refuses a run without a proposal). For a future run that produces a broad
cluster, the sealed block (2026-09-29 21:03 to 2026-12-29 21:00 UTC, the last quarter) tests one
question only: does the chosen setting still make money after fees, and beat holding, on the three
months the loop never saw? For the day rule the question is open. A sensible next step is a new run
with a different seed or a larger population/generations (for example 1000 x 3 from the GitHub
workflow), and a run of the trend rule, to see whether any broad cluster exists at all.
