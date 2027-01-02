# Intraday frequency research: can a rule trade several times a day and win?

Date: 2027-01-02. Research only. No live bot, no saved bot setting and no
protected paper-test bot was changed.

## Plain verdict

**No rule set that trades several times a day passed the gate on 5m or 15m
crypto.** The search tested 14 rule-family grids (7 families on 15m and 7 on
5m), **1,005 distinct settings** on each timeframe, over 5.9 years of 15m data
(7 coins) and 4.9 years of 5m data (4 coins), with real fees, measured
slippage and next-candle-open fills.

Out of **33,165 variant-coin-block cells** (a setting on one coin in one block),
**not one cell passed** the gate: at least 10 trades, profit factor above 1,
total return after fees above 0, and median trade after fees above 0. There was
also no passing cell on the tune block alone (where settings were chosen), so no
candidate reached the unseen test as a winner. The settings tested on prove and
sealed also lost everywhere.

This is not only a fee problem. On a fee-free, zero-slippage check (15m
BTC and ETH, tune dates), 0 of 224 breakout settings and 0 of 288 mean-reversion
settings were positive on both coins. Even before costs, the rules had no edge
in this sample.

**Decision:** do not force a rule live. Leave the bots' rules as they are. The
protected `crypto-day-median` and `challenge-50-to-1000` bots are unchanged.

## Data fetched for this study

Binance Vision public spot USDT monthly klines (free, no key; USDT is used as a
USD proxy). Missing bars are left as gaps, never filled. New files live in
`data/research_intraday/` and are not committed; run
`python3 tools/fetch_binance_multi.py` to rebuild them.

| Timeframe | Coins | Range (UTC) | Bars per coin |
| --- | --- | --- | ---: |
| 15m | BTC, ETH, SOL, XRP, BNB, DOGE, ADA | 2021-01-01 to 2026-11-30 | 207,290 |
| 5m | BTC, ETH, SOL, XRP | 2022-01-01 to 2026-11-30 | 516,944 |

The earlier repo data (Coinbase 15m/1h/4h/1d and Binance altcoin 15m) was not
enough for a multi-year intraday test: the Coinbase 15m files cover only 12
months and eight altcoin 15m files start in December 2023. The new files add 4
to 6 years per coin.

## Costs and fill rules (never loosened)

- **Fees:** Binance spot 0.10% taker on every fill, entry and exit (the owner's
  fixed rate). No maker discount, no volume tier, no BNB discount.
- **Slippage:** measured per-fill table, always against the trade: BTC 0.30 bps,
  ETH 0.75 bps, SOL 1.32 bps, XRP 1.55 bps, other coins 1.55 bps.
- **Fills:** signal on a closed candle; entry and every non-stop exit fill at
  the next candle's open. Intrabar stop fills at the stop price, or at the open
  if the candle gaps through it. A profit target touched on a candle exits at the
  next candle's open. Stop is checked before target on the same candle.
- **Sizing:** 1% of equity risked to the stop including fees. Notional capped at
  1x equity. No leverage. One position at a time. Shorts pay a paper 8% a year
  borrow on notional.
- **Start balance:** $10,000 per coin per block.
- **Median and whole curve:** every result reports the median trade after fees,
  profit factor, total return after fees and worst drawdown. A setting is never
  judged on its top trade.

## Splits (fixed before the search)

| Timeframe | Tune (settings chosen here only) | Prove (check) | Sealed / unseen |
| --- | --- | --- | --- |
| 15m | 2021-01-01 to 2023-06-30 | 2023-07-01 to 2024-12-31 | 2025-01-01 to 2026-11-30 |
| 5m | 2022-01-01 to 2023-06-30 | 2023-07-01 to 2024-12-31 | 2025-01-01 to 2026-11-30 |

The search picked settings from **tune only**. Prove and sealed are reported for
every grid setting so the unseen numbers cannot hide a failure.

## Families and settings search

All families are two-sided (long and short). Exits cover fixed R targets,
trailing ATR stops, time exits, opposite-signal/MA exits and session-close
exits, as requested.

| Family | Idea | Settings grid |
| --- | --- | --- |
| `breakout` | Donchian volatility / momentum breakout: close beyond the prior N-bar high/low. Optional trend MA filter and volume gate. | lookback 10/20/40/60; stop 1/1.5/2/3 ATR(14); exit trailing 2/3 ATR, time 8/16/32 bars, target 1.5R/2R, opposite breakout, MA exit; trend MA 100 and volume 1.5x variants. 224 settings. |
| `zmean` | Mean reversion after a stretched move: z-score of close vs rolling average. | lookback 20/50/100; z 1.5/2/2.5; stop 1.5/2/3 ATR; exit back to average, target 0.5R/1R, time 8/16/32 bars, trailing 2 ATR. 189 settings. |
| `rsi` | RSI mean reversion. | RSI 7/14; 20/80 and 30/70; stop 1.5/2/3 ATR; exit RSI 50, target 1R, time 8/16 bars. 48 settings. |
| `orb` | Session opening range breakout at 00:00, 08:00 or 16:00 UTC. One trade per session. | first 3/6/12 bars range; stop other side of range or 1.5 ATR; exit session close, target 1.5R/2R, trailing 2 ATR, time 8/16 bars. 108 settings. |
| `tod` | Time-of-day momentum or reversal around 8h funding anchors. | lookback 1/2/4/8 hours; hold 1/2/4/8 hours; momentum or reversal; stop 2/4 ATR. 64 settings. |
| `ignite` | Momentum burst: one candle moves at least 0.5/1/1.5/2 ATR, optional volume 2x. | stop 1.5/2/3 ATR; exit trailing 2 ATR, time 4/8 bars, target 1R/2R. 84 settings. |
| `stretch` | Reversal after a 1/2/3/6-bar move of at least 1/1.5/2/3 ATR. | stop 1.5/2/3 ATR; exit back to 20-bar average, target 0.5R/1R, time 4/8 bars, trailing 2 ATR. 288 settings. |

## Gate (same as the Strategy Finder)

A cell passes only if **all** of these hold in a block:

- at least 10 closed trades,
- profit factor above 1,
- total return after fees above 0,
- median trade after fees above 0.

A live winner would need to pass every slice and the unseen block. No variant
passed even the tune block.

## Results: zero pass cells in every block

`passCells` counts setting-coin cells that pass the gate. `grid median` is the
median across settings of the median-across-coins return.

### 15m (7 coins; 1,005 settings x 7 coins x 3 blocks = 21,105 cells)

| Family | Settings | Pass cells tune / prove / sealed | Grid median return tune / prove / sealed | Best single-coin tune return |
| --- | ---: | --- | --- | --- |
| breakout | 224 | 0 / 0 / 0 | -100.0% / -100.0% / -100.0% | -97.2% (XRP) |
| zmean | 189 | 0 / 0 / 0 | -100.0% / -100.0% / -100.0% | -94.7% (SOL) |
| rsi | 48 | 0 / 0 / 0 | -100.0% / -99.6% / -100.0% | -38.3% (DOGE) |
| orb | 108 | 0 / 0 / 0 | -100.0% / -99.9% / -100.0% | -81.5% (SOL) |
| tod | 64 | 0 / 0 / 0 | -100.0% / -99.9% / -100.0% | -93.7% (SOL) |
| ignite | 84 | 0 / 0 / 0 | -100.0% / -100.0% / -100.0% | -80.0% (SOL) |
| stretch | 288 | 0 / 0 / 0 | -100.0% / -100.0% / -100.0% | -35.2% (SOL) |

### 5m (4 coins; 1,005 settings x 4 coins x 3 blocks = 12,060 cells)

| Family | Settings | Pass cells tune / prove / sealed | Grid median return tune / prove / sealed | Best single-coin tune return |
| --- | ---: | --- | --- | --- |
| breakout | 224 | 0 / 0 / 0 | -100.0% / -100.0% / -100.0% | -100.0% (all) |
| zmean | 189 | 0 / 0 / 0 | -100.0% / -100.0% / -100.0% | -99.7% (SOL) |
| rsi | 48 | 0 / 0 / 0 | -100.0% / -100.0% / -100.0% | -68.2% (SOL) |
| orb | 108 | 0 / 0 / 0 | -99.4% / -99.9% / -100.0% | -84.3% (SOL) |
| tod | 64 | 0 / 0 / 0 | -99.9% / -99.9% / -100.0% | -96.8% (SOL) |
| ignite | 84 | 0 / 0 / 0 | -100.0% / -100.0% / -100.0% | -97.9% (SOL) |
| stretch | 288 | 0 / 0 / 0 | -100.0% / -100.0% / -100.0% | -67.7% (SOL) |

## Best-on-tune setting for each family, shown on all blocks

The setting below is the **best on tune only** (highest median-across-coins
return with at least 10 trades on every coin). It was not chosen on prove or
sealed. Numbers are medians across coins in each block. Every row loses on
every block; the row is shown to make the out-of-sample loss concrete.

| TF | Family | Tune-best setting (short) | Trades/day (tune) | Median return tune / prove / sealed | Median trade tune / prove / sealed | Profit factor tune / prove / sealed | Win rate (tune) |
| --- | --- | --- | ---: | --- | --- | --- | ---: |
| 15m | breakout | lookback 60, stop 3 ATR, trail 2 ATR | 2.0 | -98.5% / -96.8% / -99.3% | -0.75% / -0.63% / -0.68% | 0.50 / 0.29 / 0.35 | 26.0% |
| 15m | zmean | lookback 100, z 2.5, stop 3 ATR, time 8 bars | 1.6 | -97.3% / -92.2% / -96.2% | -0.38% / -0.44% / -0.49% | 0.46 / 0.29 / 0.32 | 37.5% |
| 15m | rsi | RSI 14, 20/80, stop 3 ATR, time 8 bars | 0.5 | -54.2% / -32.4% / -53.4% | -0.40% / -0.46% / -0.49% | 0.44 / 0.48 / 0.31 | 38.9% |
| 15m | orb | 00:00 UTC, 12-bar range, range stop, time 8 bars | 2.5 | -98.1% / -98.2% / -98.9% | -0.59% / -0.54% / -0.56% | 0.46 / 0.14 / 0.32 | 28.5% |
| 15m | tod | 4h lookback, momentum, 1h hold, stop 4 ATR | 3.0 | -97.8% / -97.2% / -97.5% | -0.41% / -0.38% / -0.36% | 0.44 / 0.17 / 0.28 | 29.6% |
| 15m | ignite | 2 ATR candle, volume 2x, stop 3 ATR, trail 2 ATR | 1.1 | -90.1% / -82.8% / -83.8% | -0.72% / -0.62% / -0.56% | 0.46 / 0.30 / 0.40 | 26.9% |
| 15m | stretch | 1-bar 3 ATR move, stop 3 ATR, time 4 bars | 0.5 | -46.7% / -36.1% / -56.8% | -0.23% / -0.23% / -0.38% | 0.46 / 0.40 / 0.29 | 40.6% |
| 5m | breakout | lookback 60, stop 3 ATR, trail 2 ATR | 6.1 | -100.0% / -100.0% / -100.0% | -0.42% / -0.38% / -0.41% | 0.37 / 0.21 / 0.29 | 20.8% |
| 5m | zmean | lookback 100, z 2.5, stop 3 ATR, time 8 bars | 5.1 | -99.9% / -99.9% / -100.0% | -0.26% / -0.25% / -0.28% | 0.32 / 0.22 / 0.37 | 31.6% |
| 5m | rsi | RSI 14, 20/80, stop 3 ATR, time 8 bars | 1.3 | -80.7% / -73.3% / -86.8% | -0.25% / -0.20% / -0.29% | 0.36 / 0.41 / 0.35 | 36.0% |
| 5m | orb | 08:00 UTC, 12-bar range, range stop, trail 2 ATR | 2.9 | -93.3% / -95.5% / -97.7% | -0.43% / -0.38% / -0.40% | 0.29 / 0.18 / 0.27 | 19.3% |
| 5m | tod | 8h lookback, reversal, 1h hold, stop 4 ATR | 3.0 | -98.8% / -99.1% / -99.9% | -0.33% / -0.34% / -0.37% | 0.29 / 0.14 / 0.20 | 26.6% |
| 5m | ignite | 2 ATR candle, volume 2x, stop 3 ATR, trail 2 ATR | 3.5 | -99.1% / -99.2% / -99.6% | -0.42% / -0.38% / -0.39% | 0.36 / 0.26 / 0.33 | 21.4% |
| 5m | stretch | 1-bar 3 ATR move, stop 1.5 ATR, target 0.5R | 1.6 | -83.2% / -82.9% / -87.0% | -0.15% / -0.18% / -0.17% | 0.31 / 0.22 / 0.26 | 30.6% |

The trade frequency target was reachable (3.0 trades/day for `tod` on 15m and
5m, 5-6 trades/day for 5m `zmean`/`breakout`, 3.5/day for 5m `ignite`), but
every one of those settings lost money. Most trades lost about 0.1% to 0.8% of
their stake after fees, with a profit factor of 0.2 to 0.5.

## Raw edge check before costs

To separate "fees ate the edge" from "there was no edge", the same simulator
was run with fees = 0 and slippage = 0 on 15m BTC and ETH, tune dates:

| Family | Settings | Positive on both coins | Best profit factor |
| --- | ---: | ---: | --- |
| breakout | 224 | 0 | 0.77 (BTC) / 0.87 (ETH) |
| stretch | 288 | 0 | 0.62 (BTC) / 0.66 (ETH) |

Even with no fees and no slippage, no setting made money on both coins. The
entry and exit rules themselves had a negative raw edge in this sample. Adding
the 0.10% fee and measured slippage makes the loss larger, but costs are not
the only cause.

## What this means for the live bots

- No proven rule exists for "3 to 10 round trips per bot per day" on 5m or 15m.
  Forcing one live would break the owner's rule that a losing rule never goes
  live and the unseen pass gate stays the same.
- `data/bots.json` was **not** changed. The challenge (`challenge-50-to-1000`)
  and protected median (`crypto-day-median`) bots are exactly as they were.
- The earlier 1d research result (volume-backed breakout on BTC/ETH) is still
  the only family that passed a multi-block test, but it trades about 7.5 times
  in 6 months across two coins (far below 10 trades per unseen slice in the
  Strategy Finder gate, and far below a few trades a day), and the live engine
  does not implement its volume-confirmed breakout rule. It is not a fit for
  the frequency goal and was not promoted here.
- Existing idle bots keep their current rules. They will trade only when their
  current rules give a signal; no rule was invented or forced to make them
  active.

## What would change the answer

1. A different, testable edge with real data: for example, funding/basis carry
   with perpetual data, cross-sectional ranking across many coins, or
   order-book/liquidation flow at 1m or tick level. The repo does not have the
   data or two-leg engine for those yet.
2. A slower holding period (hours to days per trade) where cost per trade is a
   smaller part of the move, tested with the same gate. The earlier 1d and 4h
   work points the same way: edges are thin and fragile after real costs.
3. A change to the owner's cost rule (for example, maker-only entries with a
   measured fill rate, or a different venue fee) would need its own honest fill
   model. It is not changed here.

## Files and how to rerun

- `tools/fetch_binance_multi.py` — fetch the multi-year 15m and 5m Binance
  Vision data into `data/research_intraday/`.
- `tools/frequency_research.js` — the simulator, families and grids. Examples:
  - `node tools/frequency_research.js --tf 15m --family stretch --blocks tune,prove,sealed`
  - add `--fee=0 --slipScale=0 --tag=zerocost` for the raw-edge check.
- `tools/frequency_summary.js`, `tools/frequency_report.js` — summaries and the
  cross-block table in this doc.
- `data/research_frequency/` — raw JSON grids (generated, not committed) and
  `summary.json`.

Paper only. Past results do not promise future profit.
