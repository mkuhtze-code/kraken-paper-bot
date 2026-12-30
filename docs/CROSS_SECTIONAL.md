# Cross-sectional momentum across coins

Paper research only. Nothing here is financial advice, no profit is promised and no live bot, fee, risk or leverage setting was changed.

Run: **xsec-crypto-20261230-1** (rule `xsec`, market `crypto`, 1d bars aggregated from 15m, 144 variants, seed 1).

**Verdict: REJECT** — all 144 tested settings lose money after taker fees on the tune block and none is positive on both the tune and the prove block (median fitness -72.27%); no setting survived, so the sealed slice was not opened and no robustness attack was run.

## Idea and rule

**Reason to test:** money rotates between coins in waves, and ranking assets against each other by recent return is one of the documented factors in finance. The other side is retail flow that keeps chasing recent winners and slow information spreading; the risk is that a small basket is fragile and a few coins or weeks decide the result.

- **Ranking:** at UTC day D open, rank the eligible coins by return from the close of D-1-lookback to the close of D-1. Only closes through D-1 are used.
- **Holding:** hold the strongest `hold_count` coins, equal weight. Gross exposure is 1x (leverage cap 2x, never exceeded).
- **Market filter:** `off` always holds the strongest; `spy_200` holds only when the latest SPY daily close is above its 200-day average; `btc_200` uses BTC's own 200-day average. When the filter fails: `bear_mode=flat` stays in cash; `bear_mode=short` shorts the weakest `hold_count` coins.
- **Rebalance:** daily (every UTC day) or weekly (Monday UTC). Signals use closes through the previous UTC day; fills happen at the UTC day open (the first 15m open aggregated to a daily bar), never at a future bar.
- **Costs:** taker 0.40% and 0.05% slippage on every fill (entry, exit, resize). The maker rate 0.16% stays fixed in config but is not assumed for rebalances, because a limit order on a daily rotation may not fill.
- **Spot-style, no funding:** longs are spot-style and short legs are a synthetic short overlay at 1x. Funding is **not** charged: the funding files cover only BTC, ETH and XRP, not this 10-coin basket. The test is a spot-style test; it does not model perp funding.
- **No stop:** the rule rotates the book; it does not use a stop or liquidation path. The leverage check caps gross exposure at 1x.

## Data and basket

- 15m files are aggregated inside the engine to complete UTC daily bars: a day is kept only when all 96 15m bars exist; partial days and holes are dropped, never filled.
- Basket: ADA/USD, AVAX/USD, BCH/USD, DOGE/USD, DOT/USD, LINK/USD, LTC/USD, SOL/USD (15m from 2023-12-01) plus BTC/USD and XRP/USD (15m from 2025-12-29). BTC and XRP join the ranking after their own warm-up; the basket therefore expands from 8 to 10 coins in the last year. ETH is not in this basket (the request named the 8 new coins plus BTC and XRP).
- Market filter series are existing daily files: `SPY_1440.csv` and `BTCUSD_1440.csv` (full BTC history). No new data was added.
- Binance spot USDT pairs are used as a USD proxy; this is not Coinbase or Kraken data.

## Time blocks (one sealed slice, not opened)

| Block | From (UTC) | To (UTC) | Read by the search? |
|---|---|---|---|
| Tune (oldest half) | 2023-12-01T00:00:00Z | 2025-06-15T12:00:00Z | Yes |
| Prove (next quarter) | 2025-06-15T12:00:00Z | 2026-03-23T18:00:00Z | Yes |
| Sealed (last quarter) | 2026-03-23T18:00:00Z | 2026-12-30T00:00:00Z | **No.** Closed: no setting survived tune+prove. |

The search workers receive only candles visible up to the end of the prove block. The sealed block is opened once only when a setting survives; here it was never opened.

## Parameters and bounds

| Setting | Values | Default |
|---|---|---|
| lookback_days | 3 / 5 / 10 / 20 days | **10** |
| hold_count | 1 / 2 / 3 coins | **2** |
| rebalance | daily / weekly | **weekly** |
| bear_mode | flat / short | **flat** |
| market_filter | off / spy_200 / btc_200 | **spy_200** |

The bounded space is 4 x 3 x 2 x 2 x 3 = **144** settings. This run scored all 144 settings once; random seed 1 does not change the space because generation 0 is the whole space. No setting used leverage above 1x.

## Cost first: fees and turnover

| Rebalance | Variants | Median tune fees ($10k start) | Median prove fees | Median tune fills | Median prove fills |
|---|---|---|---|---|---|
| Daily | 72 | $8,581.38 | $5,105.77 | 1372 | 669 |
| Weekly | 72 | $2,990.73 | $1,785.25 | 248 | 118 |
| All | 144 | $4,355.12 | $2,941.40 | 388 | 198 |

Fees are charged on every fill of the notional. With 0.45% per fill (0.40% fee + 0.05% slippage), daily equal-weight resizing pays about 86% of the $10,000 account in fees over the tune block alone. Even weekly rotation pays about 30% in the tune block. The fee line is the main reason most settings lose; every fill pays 0.45% of the notional before any gross gain can be kept.

## Population distribution (the owner's rule: read the distribution, not the top row)

The score on a block is the return of one $10,000 cross-sectional portfolio. Fitness = min(tune, prove). Buy-and-hold is compared below against the two baselines, not against the median coin.

| View | Variants | Median | 10th pct | 90th pct | 10-90 spread | Best | Worst | Beat fees | Median variant drawdown | Worst drawdown |
|---|---|---|---|---|---|---|---|---|---|---|
| Tune | 144 | -69.31% | -92.34% | -38.86% | +53.48% | -8.96% | -98.30% | 0 (0.0%) | 84.38% | 99.35% |
| Prove | 144 | -55.58% | -83.36% | +9.18% | +92.54% | +122.30% | -86.57% | 16 (11.1%) | 60.60% | 91.68% |
| Fitness = min(tune, prove) | 144 | -72.27% | -92.34% | -50.45% | +41.89% | -38.25% | -98.30% | 0 (0.0%) | 85.02% | 99.35% |

Positive after fees: tune **0/144**, prove **16/144**, positive on both blocks **0/144**. The worst drawdown is over 90% for the losing tail; the median variant's worst drawdown is about 84% on tune and 61% on prove. A wide 10-90 spread with a negative median is noise, not a plateau.

## Baselines on the same blocks

| Block | BTC buy and hold | Equal-weight basket buy and hold | Strategy median | Strategy best | Variants beating BTC | Variants beating basket |
|---|---|---|---|---|---|---|
| Tune | +172.84% | +50.14% (8 coins) | -69.31% | -8.96% | 0/144 (0.0%) | 0/144 (0.0%) |
| Prove | -33.67% | -42.52% (8 coins) | -55.58% | +122.30% | 39/144 (27.1%) | 50/144 (34.7%) |
| Both blocks | — | — | -72.27% | -38.25% | 0/144 (0.0%) | 0/144 (0.0%) |

Basket baseline details: tune basket holds ADA/USD, AVAX/USD, BCH/USD, DOGE/USD, DOT/USD, LINK/USD, LTC/USD, SOL/USD from 2023-12-01T00:00:00Z; prove basket holds the coins that already had data on the first block day (ADA/USD, AVAX/USD, BCH/USD, DOGE/USD, DOT/USD, LINK/USD, LTC/USD, SOL/USD). BTC and XRP join later, so a buy-and-hold basket opened at the start of the prove block cannot include them; this is stated rather than backfilled. The BTC baseline uses the full daily BTC history in `BTCUSD_1440.csv`.

No variant beat BTC on tune (0/144) and no variant beat the equal-weight basket on tune (0/144). On prove, 39/144 beat BTC and 50/144 beat the basket, because the falling market made many long-only variants lose less; none beat either baseline on both blocks. The sealed baseline is not shown because the sealed slice stayed closed.

## Does the market filter earn its place?

### Market filter

| Value | N | Median tune | Median prove | Median fitness | Positive both | Median worst DD |
|---|---|---|---|---|---|---|
| off | 48 | -64.81% | -63.92% | -66.66% | 0/48 | 81.08% |
| btc_200 | 48 | -82.48% | -19.89% | -82.48% | 0/48 | 89.86% |
| spy_200 | 48 | -70.23% | -61.90% | -72.01% | 0/48 | 83.42% |

### Bear mode (filter off)

| Value | N | Median tune | Median prove | Median fitness | Positive both | Median worst DD |
|---|---|---|---|---|---|---|
| flat | 72 | -65.22% | -51.81% | -68.40% | 0/72 | 81.33% |
| short | 72 | -81.09% | -56.05% | -81.87% | 0/72 | 89.24% |

### Rebalance

| Value | N | Median tune | Median prove | Median fitness | Positive both | Median worst DD |
|---|---|---|---|---|---|---|
| daily | 72 | -81.42% | -65.95% | -83.49% | 0/72 | 90.40% |
| weekly | 72 | -60.95% | -42.65% | -65.31% | 0/72 | 78.23% |

### Lookback (days)

| Value | N | Median tune | Median prove | Median fitness | Positive both | Median worst DD |
|---|---|---|---|---|---|---|
| 10 | 36 | -66.25% | -50.60% | -66.25% | 0/36 | 82.00% |
| 20 | 36 | -65.14% | -57.31% | -69.01% | 0/36 | 76.82% |
| 3 | 36 | -79.63% | -50.39% | -83.98% | 0/36 | 86.57% |
| 5 | 36 | -72.90% | -53.44% | -73.17% | 0/36 | 86.65% |

### Hold count

| Value | N | Median tune | Median prove | Median fitness | Positive both | Median worst DD |
|---|---|---|---|---|---|---|
| 1 | 48 | -79.47% | -61.90% | -79.47% | 0/48 | 88.49% |
| 2 | 48 | -68.71% | -50.60% | -70.10% | 0/48 | 82.17% |
| 3 | 48 | -66.20% | -50.39% | -66.20% | 0/48 | 80.58% |

**Filter answer:** No. Across the same 144-setting space the median fitness is **-66.66%** with the filter off, **-72.01%** with SPY above its 200-day average, and **-82.48%** with BTC above its 200-day average. Both filters are worse than no filter on the median, and neither produces a setting positive on both blocks. The BTC filter does help the prove block (median prove -19.89% vs -63.92% with the filter off), but it is far worse on tune (-82.48% vs -64.81%). On the default row (10-day, 2 coins, weekly, flat), turning the filter off changes tune from -44.71% to -42.59% but leaves prove at -50.60%; the BTC filter lifts prove to +10.05% but sinks tune to -56.89%. The filter shifts the market timing; it does not create a surviving edge after fees.

## Default row and best row (for information only)

| Row | Variant | Settings | Tune | Prove | Fitness | Tune DD | Fills tune/prove | Fees tune/prove |
|---|---|---|---|---|---|---|---|---|
| Default | `V0001` | lookback_days 10, hold_count 2, rebalance weekly, bear_mode flat, market_filter spy_200 | -44.71% | -50.60% | -50.60% | 68.51% | 219 / 127 | $2692.27 / $1785.25 |
| Best by fitness | `V0069` | lookback_days 5, hold_count 2, rebalance weekly, bear_mode short, market_filter off | -26.92% | -38.25% | -38.25% | 77.11% | 273 / 132 | $5239.79 / $2278.43 |

The default row loses in both blocks (-44.71% tune, -50.60% prove) after $2,692 and $1,785 in fees. The best row is still negative: 5-day lookback, 2 coins, weekly, short when filter off, filter off, -26.92% tune and -38.25% prove. The best prove row (+122.30%) is a single setting that loses money on tune, which is exactly the spike the rules say not to trust.

## Top 10 variants by fitness (not a pick)

| Variant | Tune | Prove | Fitness | Tune DD | Prove DD | Fills tune/prove | Settings |
|---|---|---|---|---|---|---|---|
| V0069 | -26.92% | -38.25% | -38.25% | 77.11% | 62.91% | 273 / 132 | lookback_days 5, hold_count 2, rebalance weekly, bear_mode short, market_filter off |
| V0074 | -34.66% | -38.25% | -38.25% | 77.11% | 62.91% | 241 / 132 | lookback_days 5, hold_count 2, rebalance weekly, bear_mode flat, market_filter spy_200 |
| V0132 | -26.92% | -38.25% | -38.25% | 77.11% | 62.91% | 273 / 132 | lookback_days 5, hold_count 2, rebalance weekly, bear_mode flat, market_filter off |
| V0050 | -22.88% | -42.09% | -42.09% | 66.99% | 62.69% | 389 / 194 | lookback_days 5, hold_count 3, rebalance weekly, bear_mode flat, market_filter off |
| V0097 | -22.88% | -42.09% | -42.09% | 66.99% | 62.69% | 389 / 194 | lookback_days 5, hold_count 3, rebalance weekly, bear_mode short, market_filter off |
| V0143 | -28.40% | -42.09% | -42.09% | 66.99% | 62.69% | 343 / 194 | lookback_days 5, hold_count 3, rebalance weekly, bear_mode flat, market_filter spy_200 |
| V0003 | -42.10% | +18.56% | -42.10% | 78.91% | 40.25% | 218 / 70 | lookback_days 5, hold_count 2, rebalance weekly, bear_mode flat, market_filter btc_200 |
| V0056 | -28.41% | -43.22% | -43.22% | 66.67% | 65.49% | 359 / 180 | lookback_days 10, hold_count 3, rebalance weekly, bear_mode flat, market_filter off |
| V0117 | -29.03% | -43.22% | -43.22% | 66.67% | 65.49% | 315 / 180 | lookback_days 10, hold_count 3, rebalance weekly, bear_mode flat, market_filter spy_200 |
| V0142 | -28.41% | -43.22% | -43.22% | 66.67% | 65.49% | 359 / 180 | lookback_days 10, hold_count 3, rebalance weekly, bear_mode short, market_filter off |

## Verdict

**Verdict: REJECT** — all 144 tested settings lose money after taker fees on the tune block and none is positive on both the tune and the prove block (median fitness -72.27%); no setting survived, so the sealed slice was not opened and no robustness attack was run.

No proposal was written (`data/proposals/` has no file for this run). The sealed block was never opened because no setting survived the tune and prove blocks with a positive median; the five robustness tests were not run because the playbook only attacks a surviving setting. No live bot, fee, risk, leverage or funding setting was changed.

## Honest limits and what to test next

- The basket is small (8 coins for most of the sample, 10 in the last year) and BTC/XRP have only 12 months of 15m data. The ranking is thin by construction.
- Short legs are a synthetic 1x overlay and no funding is charged, because funding is only available for BTC/ETH/XRP. A perp test with funding for all 10 coins is a different test.
- Daily marking uses UTC daily closes aggregated from 15m; intraday drawdowns can be worse. Maker fills are not assumed; every fill pays taker + slippage.
- This run is one full grid once. The sealed slice remains unused for this family and can only be opened once for a future chosen setting; it was not opened here.
- Next test worth doing: lower-turnover monthly rebalancing and a wider basket, or check whether a slow, cost-aware ranking (with maker entries that must fill) has a positive gross edge before costs. Do not lower the fee assumptions to get there.

## How to re-run

```sh
npm run research:xsec
# or
node research/run.js search --rule xsec --market crypto --timeframe 1d --population 144 --generations 1 --seed 1 --run-id xsec-crypto-20261230-1
```

The manual-only **research-loop** GitHub workflow also has `xsec` in its rule list. It does not open the sealed slice; use `node research/run.js sealed --run-id <id>` once only after a setting survives. Rebuild this report with `python3 tools/cross_sectional_report.py --run-id <id>`.
