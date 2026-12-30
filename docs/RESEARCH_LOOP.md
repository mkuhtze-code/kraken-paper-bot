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
npm run research:xsec           # cross-sectional momentum, crypto daily, whole 144-setting space
npm run research:carry          # funding carry, crypto daily, whole 72-setting space
npm run research:oi             # open-interest regime, crypto daily, whole 48-setting space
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
| `--rule` | `day`, `trend`, `regime`, `xsec`, `carry`, `oi` (plus `orb` for forex) | Rule family (see below) |
| `--market` | day, xsec, carry and oi: `crypto` only; trend and regime: `crypto`, `stock`, `forex`; orb: `forex` | Coins or symbols to test: crypto xsec = 8 coins plus BTC/USD and XRP/USD; other crypto rules = BTC/USD, ETH/USD, XRP/USD; stock = NVDA; forex = EUR/USD |
| `--timeframe` | trend crypto: `4h` (default) or `1d`; stock, forex, regime, xsec, carry and oi: `1d` only; day: ignored; orb: `15m` | Candle size. A timeframe the rule does not have for that market is rejected |
| `--population` | day and trend: 300 to 1000; regime: 40 to 1000; xsec: 144 to 1000; carry: 72 to 1000; oi: 48 to 1000 | Variants in each generation. Values outside are rejected. If the bounded space is smaller than the population, the whole space is tried and the loop stops |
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

## The rule families and their bounds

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

### 4. Cross-sectional momentum rule (`xsec`, crypto daily, 10 coins)

The shortlisted family from `docs/STRATEGY_RESEARCH.md`: rank a basket of coins by recent
return, hold the strongest few equal weight, and optionally sit flat or short the weakest
when the market filter is off. It reads the 8 new Binance 15m files (from 2023-12-01) plus
BTC/USD and XRP/USD 15m, aggregates them inside the engine to complete UTC daily bars (96
x 15m bars; partial days are dropped, never filled), and uses existing SPY and BTC daily
closes for the 200-day market filter. Fixed (not tuned): 1x gross exposure (leverage cap 2x),
spot-style test with no funding charged (funding files cover only BTC/ETH/XRP), taker 0.40%
+ 0.05% slippage per fill, $10,000 start, no stop.

| Setting | Values | Default | What it moves |
|---|---|---|---|
| `lookback_days` | 3, 5, 10, 20 | 10 | daily return lookback for the ranking (closes through D-1 only) |
| `hold_count` | 1, 2, 3 | 2 | number of strongest (or weakest, when short) coins held |
| `rebalance` | daily, weekly (Monday UTC) | weekly | how often the book is reset to equal weight |
| `bear_mode` | flat, short | flat | what happens when the market filter fails |
| `market_filter` | off, spy_200, btc_200 | spy_200 | whether SPY or BTC must be above its 200-day average |

The bounded space is 144 settings; the search tries the whole space in generation 0 and
stops. Full report: `docs/CROSS_SECTIONAL.md` (run `xsec-crypto-20261230-1`, verdict
REJECT: 0 of 144 settings positive on both tune and prove, median fitness -72.27%, sealed
slice not opened). Re-run with `npm run research:xsec` or the manual-only research-loop
workflow (`rule = xsec`, `market = crypto`, `timeframe = 1d`, `population = 144`). The
report is rebuilt with `python3 tools/cross_sectional_report.py`.

### 5. Funding carry and open interest rules (`carry` and `oi`, crypto daily, three coins)

Both new families read the existing derivative files only: funding 8h and daily open
interest for BTC/USD, ETH/USD and XRP/USD (`data/backtest/derivatives/`), plus the cached
daily price bars. Only these three coins have funding/OI data, so this is a three-coin
test, not a general edge. Fixed (not tuned): full equity 1x per coin, $10,000 start, no
leverage, no stop, taker 0.40% + 0.05% slippage per fill (maker 0.16% stays fixed and is
not assumed); `funding_mode=spot` charges no funding, `funding_mode=perp` charges the
actual 8h funding rate on the full held notional at each event while held (long pays
positive, short receives positive; negative reverses; mark price is the prior daily
close).

| Rule | Setting | Values | Default | What it moves |
|---|---|---|---|---|
| `carry` | `entry_threshold` | 0.0001, 0.0003, 0.0005 | 0.0003 | per-8h funding threshold (0.01% / 0.03% / 0.05%) |
| `carry` | `lookback_days` | 1, 3, 7 | 3 | days of 8h rates averaged to define "high" funding |
| `carry` | `hold` | `until_flip`, 1, 3, 7 | `until_flip` | hold until the average funding crosses zero, or a fixed number of days |
| `carry` | `funding_mode` | `spot`, `perp` | `spot` | 1x spot-style (no funding) or actual 8h perp funding on the held notional |
| `oi` | `oi_lookback` | 1, 3, 7 | 3 | days for the OI and price change |
| `oi` | `quadrant` | `new_longs`, `new_shorts`, `short_covering`, `long_liquidation` | `new_longs` | OI direction x price direction regime |
| `oi` | `mode` | `gate`, `standalone` | `gate` | gate a simple long trend entry (100-day average + 20-day high) or trade the quadrant on its own |
| `oi` | `funding_mode` | `spot`, `perp` | `spot` | same two funding modes as carry |

Carry has 72 settings and OI has 48; each run scores the whole space in generation 0 and
stops. Full report: `docs/FUNDING_CARRY.md` (runs `carry-crypto-20261230-1` and
`oi-crypto-20261230-1`, verdict **REJECT for both**; carry 0/72 positive on tune+prove,
median fitness -89.92% vs buy-and-hold median +239.18% tune / +197.52% prove; OI 2/48
positive on both but both exceed 25% drawdown and the best is a lone spike, median fitness
-22.99% vs buy-and-hold -16.75% tune / +60.70% prove; no proposal, sealed block not
opened). Re-run with `npm run research:carry` / `npm run research:oi` or the manual-only
workflow (`rule = carry` or `oi`, `market = crypto`, `timeframe = 1d`, `population = 72`
or `48`). Rebuild with `python3 tools/funding_carry_report.py`.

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
  `visibleDay` / `visibleTrend` (and `visibleOrb` / `visibleXsec` / `visibleCarry` /
  `visibleOi` for the other families): every candle closing after `prove_end` and every
  derivative row not yet known by `prove_end` is dropped **before** any variant is scored.
  The sealed candles are never loaded during a search.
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

## Second batch: trend on crypto and the regime rule (29 December 2026)

These runs follow `docs/STRATEGY_RESEARCH.md` (shortlist items 1 and 2). They ran on the
GitHub runner through the research workflow (a temporary batch workflow, removed before
merge) with the same cached candles and the same costs. The search read the tune and
prove blocks only. Every run with a broad cluster had its sealed block opened **once**,
after the choice, by `node research/run.js sealed`.

| Run | Rule / market / candles | Variants tried | Generations | Median tune | Median prove | Hold tune | Hold prove | Beat fees on both blocks | Beat holding on both blocks |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `trend-crypto-4h-20261229-1` | trend / crypto / 4h | 4455 | 5 of 6 (stalled) | +2305.40% | +73.40% | +8826.12% | -11.25% | 4447 (99.8%) | 0 (0.0%) |
| `trend-crypto-1d-20261229-1` | trend / crypto / 1d | 5283 | 6 of 6 | +625.28% | +50.10% | +8711.46% | -10.87% | 5260 (99.6%) | 0 (0.0%) |
| `regime-crypto-20261229-1` | regime / crypto / 1d | 115 | 2 of 2 | +4492.14% | +39.42% | +8711.46% | -10.87% | 87 (75.7%) | 25 (21.7%) |
| `regime-stock-20261229-1` | regime / stock (NVDA) / 1d | 119 | 2 of 2 | +485.24% | +315.04% | +1023.60% | +311.80% | 119 (100.0%) | 0 (0.0%) |

Blocks (UTC): trend 4h, tune 2016-06-01 to 2021-09-14 20:00, prove to 2024-05-07 18:00,
sealed to 2026-12-29 16:00. Trend 1d and regime crypto: tune 2016-06-01 to 2021-09-14,
prove to 2024-05-06 12:00, sealed to 2026-12-28. Regime NVDA: tune 2016-12-30 14:30 to
2021-12-29 14:30, prove to 2024-06-29 02:30, sealed to 2026-12-28 14:30. Buy and hold is
the median over the coins of the market. "Beat holding on both blocks" is the fitness row:
a variant must beat holding on tune and on prove.

- **Taker vs maker entry.** Trend 4h: taker median fitness +55.33% (1273 variants),
  maker +81.36% (3182). Trend 1d: taker +36.15% (1889), maker +58.18% (3394).
  Regime crypto: taker +38.30% (58), maker +40.80% (57). Regime NVDA: taker +315.30%
  (57), maker +307.18% (62). Maker entry helps the trend rule and is even on the regime rule.
- **Trend median against holding.** The median variant made money after fees in both
  blocks, but it made far less than buy-and-hold in the tune block: +2305% vs +8826% (4h)
  and +625% vs +8711% (1d). In the falling prove block every variant beat holding (hold
  median -11.25% / -10.87%). **No trend variant beat holding on both blocks (0 of 4455;
  0 of 5283).** The median is positive, but holding a coin in the bull years was better.
- **Regime rule.** On BTC/ETH/XRP 25 of 115 variants (21.7%) beat holding on both blocks;
  on NVDA 0 of 119. The regime rule sits out big falls, so it loses less than holding in
  a falling block, but it does not beat holding in a rising one.
- **Proposals (centre of a broad cluster, all neighbours good):**
  - trend 4h, `V4067`: `entry_ma 60, exit_ma 110, breakout 60, slope_lb 10, stop_atr 1.0,
    atr_period 18, maker`; fitness +116.02% (tune +4742.26%, prove +116.02%); 11 of 11
    neighbours good (plateau median +112.12%). Top row was +119.71% (not chosen: not a plateau).
  - trend 1d, `V4150`: `entry_ma 50, exit_ma 180, breakout 10, slope_lb 2, stop_atr 1.0,
    atr_period 20, maker`; fitness +104.88% (tune +728.17%, prove +104.88%); 10 of 10
    neighbours good (plateau median +100.36%).
  - regime crypto, `V0002`: `ma_days 200, band_pct 0, maker`; fitness +87.72% (tune
    +2781.14%, prove +87.72%); 4 of 4 neighbours good (plateau median +78.97%).
  - regime NVDA, `V0052`: `ma_days 75, band_pct 3, maker`; fitness +386.99% (tune
    +654.63%, prove +386.99%); 5 of 5 neighbours good (plateau median +377.75%).
- **Sealed block, opened once per run (the last quarter of each data set above), variants tried beside it:**
  | Run | Variants tried | Sealed return after fees | Sealed buy and hold | Drawdown | Trades | Verdict |
  |---|---:|---:|---:|---:|---:|---|
  | `trend-crypto-4h-20261229-1` | 4455 | +54.36% | -23.31% | 39.91% | 128 | beats fees and holding |
  | `trend-crypto-1d-20261229-1` | 5283 | +49.32% | -21.43% | 32.50% | 37 | beats fees and holding |
  | `regime-crypto-20261229-1` | 115 | +6.22% | -21.43% | 58.15% | 35 | beats fees and holding |
  | `regime-stock-20261229-1` | 119 | **-48.99%** | +14.12% | 53.27% | 15 | **rejected: lost money and lost to holding** |

- **What the sealed result means.** Three settings made money on the sealed quarter and
  beat holding (BTC -21.43%, ETH -47.67% for the crypto runs; NVDA +14.12% for the stock
  run). The sealed quarter was a falling market for crypto, so sitting out part of the fall
  wins; this is one past path on one regime, not a promise of profit. The NVDA regime
  proposal **failed** on the sealed block (-48.99% with a 53.27% drawdown, 15 trades) and
  is rejected: do not promote it. The regime-crypto sealed gain is small (+6.22%) with a
  large drawdown (58.15%).
- **No bot was changed.** The proposal files are in `data/proposals/` and are marked as
  proposals only. Turning one into a live bot stays a manual edit of `data/bots.json`.
- **Run time on the GitHub runner:** trend crypto 4h (1000 per generation, max 6
  generations, 4455 variants) took 114.5 s; trend crypto 1d (5283 variants) took 22.9 s;
  regime crypto 0.5 s; regime NVDA 0.4 s.
