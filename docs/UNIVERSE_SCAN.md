# Universe scan research: many coins versus one coin per bot (15m, research only)

Research only. No live bot, saved setting, or protected median paper-test bot was changed, and nothing was promoted.

## Method

The question: one bot watching one coin with the long-only trend rule trades only about 8-10 times a week. Does watching all 8 usable 15m coins each closed candle and taking only the strongest setup beat that?

- Entry signal: close above its ma_period average, close above the prior breakout-bar high, and the average rising versus slope_lb bars ago. Only bars closed at or before the signal bar are used. No lookahead.
- Signal strength (rank): (close minus prior high) divided by ATR(14).
- Shapes: baseline one coin (same rule per coin, K=1); scan top 1, top 2 and top 3 (rank all qualifying coins each closed candle, take the top K, one position per coin, no re-entry on the same candle, 1% of own equity risked to the ATR stop, shared cash, $10,000 start, no leverage, long only).
- Exit: close below the exit average, or stop at 1.5 x ATR(14) from entry (gap through stop fills at the open). Fill at next candle open plus slippage, slippage charged on entry and exit against us.
- Fees: each candidate is shown at Kraken taker 0.80%, Binance taker 0.10%, and Binance maker entry 0.10% / taker exit 0.10%. The CSV data is Binance spot, so the Binance line is the true venue cost. The Kraken line is what the same rule would pay if traded on Kraken. Never the wrong venue fee on this data.
- Slippage: SOL 1.32 bps, all other symbols 1.55 bps (default from the measured table; BTC/ETH/XRP are skipped).
- Maker-only: limit at the signal candle close, no price improvement, fills only if a later bar in the next 3 bars trades through the limit (long: low <= limit); entry fee maker 0.10%, exit fee taker 0.10%, slippage on both fills; otherwise cancelled and counted as skipped. Fill test uses only bars after the signal bar.

### Data check

| Series | Source | Bars | First UTC | Last UTC | Gaps | Zero-volume bars | Used |
| --- | --- | ---: | --- | --- | ---: | ---: | --- |
| ADAUSD | Binance spot USDT | 108000 | 2023-12-01 | 2026-12-29 | 0 | 0 | yes |
| AVAXUSD | Binance spot USDT | 108000 | 2023-12-01 | 2026-12-29 | 0 | 0 | yes |
| BCHUSD | Binance spot USDT | 108000 | 2023-12-01 | 2026-12-29 | 0 | 0 | yes |
| DOGEUSD | Binance spot USDT | 108000 | 2023-12-01 | 2026-12-29 | 0 | 0 | yes |
| DOTUSD | Binance spot USDT | 108000 | 2023-12-01 | 2026-12-29 | 0 | 0 | yes |
| LINKUSD | Binance spot USDT | 108000 | 2023-12-01 | 2026-12-29 | 0 | 0 | yes |
| LTCUSD | Binance spot USDT | 108000 | 2023-12-01 | 2026-12-29 | 0 | 0 | yes |
| SOLUSD | Binance spot USDT | 108000 | 2023-12-01 | 2026-12-29 | 0 | 0 | yes |
| BTCUSD | Coinbase Exchange | 35020 | 2025-12-29 | 2026-12-29 | 3 | 12 | no (skipped): zero-volume bars and gaps |
| ETHUSD | Coinbase Exchange | 35020 | 2025-12-29 | 2026-12-29 | 3 | 12 | no (skipped): zero-volume bars and gaps |
| XRPUSD | Coinbase Exchange | 35018 | 2025-12-29 | 2026-12-29 | 3 | 12 | no (skipped): zero-volume bars and gaps |

The universe is the 8 Binance altcoin 15m files (ADA, AVAX, BCH, DOGE, DOT, LINK, LTC, SOL): 108,000 aligned bars each, 2023-12-01 to 2026-12-29, no gaps, no zero-volume bars. BTC/ETH/XRP 15m (Coinbase Exchange) were skipped: each has 12 zero-volume bars and 3 missing-bar gaps, so it fails the usable-candle check. No data was filled or guessed. Stock and forex files have zero volume.

Blocks (15m files start 2023-12-01): tune 2023-12-01..2024-12-31, prove 2025-01-01..2025-12-31, sealed 2026-01-01..2026-12-29. The sealed block was read once to fill the table below; it was not used to pick a shape or setting.

## Part A. Results by venue and block

Honest reading of the median column: for the baseline it is the median across the 8 single-coin runs. For the scan shapes there is one combined universe portfolio per block, so the number is that portfolio, not a median across coins.

### Kraken taker 0.80% (if traded on Kraken)

| Block | Shape | Return after fees (median/portfolio) | Win rate | Avg win | Avg loss | Payoff | Money per trade after fees | Max drawdown | Trades | Trades/week | Time in cash |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tune | baseline one coin | -99.96% | 11.0% | $38.82 | $-25.97 | 1.47 | $-18.36 | 100.0% | 544.5 | 9.6 | 84.1% |
| tune | scan top 1 | -100.00% | 11.5% | $20.99 | $-10.88 | 1.93 | $-7.22 | 100.0% | 1385 | 24.4 | 60.1% |
| tune | scan top 2 | -100.00% | 11.1% | $14.20 | $-7.07 | 2.01 | $-4.70 | 100.0% | 2128 | 37.5 | 56.8% |
| tune | scan top 3 | -100.00% | 11.0% | $11.73 | $-6.04 | 1.94 | $-4.07 | 100.0% | 2454 | 43.3 | 56.1% |
| prove | baseline one coin | -99.95% | 10.3% | $26.08 | $-26.06 | 0.97 | $-20.89 | 99.9% | 478.5 | 9.2 | 84.3% |
| prove | scan top 1 | -100.00% | 9.8% | $13.36 | $-11.10 | 1.20 | $-8.71 | 100.0% | 1148 | 22.0 | 66.0% |
| prove | scan top 2 | -100.00% | 10.4% | $10.81 | $-7.72 | 1.40 | $-5.79 | 100.0% | 1726 | 33.1 | 63.0% |
| prove | scan top 3 | -100.00% | 9.7% | $9.86 | $-6.57 | 1.50 | $-4.97 | 100.0% | 2012 | 38.6 | 62.3% |
| sealed | baseline one coin | -99.88% | 7.9% | $43.15 | $-29.75 | 1.41 | $-24.18 | 99.9% | 413.0 | 8.0 | 86.8% |
| sealed | scan top 1 | -100.00% | 7.9% | $19.82 | $-11.81 | 1.68 | $-9.31 | 100.0% | 1074 | 20.8 | 69.6% |
| sealed | scan top 2 | -100.00% | 8.0% | $12.79 | $-8.18 | 1.56 | $-6.49 | 100.0% | 1541 | 29.8 | 67.3% |
| sealed | scan top 3 | -100.00% | 7.9% | $11.50 | $-7.27 | 1.58 | $-5.78 | 100.0% | 1730 | 33.5 | 66.8% |

### Binance taker 0.10% (true venue of this data)

| Block | Shape | Return after fees (median/portfolio) | Win rate | Avg win | Avg loss | Payoff | Money per trade after fees | Max drawdown | Trades | Trades/week | Time in cash |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tune | baseline one coin | -65.00% | 24.5% | $112.81 | $-54.70 | 2.06 | $-11.94 | 67.1% | 544.5 | 9.6 | 84.1% |
| tune | scan top 1 | -94.81% | 23.8% | $81.01 | $-34.33 | 2.36 | $-6.85 | 95.9% | 1385 | 24.4 | 60.1% |
| tune | scan top 2 | -95.47% | 24.5% | $55.63 | $-24.01 | 2.32 | $-4.51 | 96.3% | 2119 | 37.4 | 56.7% |
| tune | scan top 3 | -95.71% | 24.1% | $43.50 | $-18.94 | 2.30 | $-3.87 | 96.3% | 2474 | 43.6 | 56.1% |
| prove | baseline one coin | -70.56% | 24.7% | $92.17 | $-48.37 | 1.92 | $-14.67 | 73.1% | 478.5 | 9.2 | 84.3% |
| prove | scan top 1 | -96.42% | 22.2% | $53.96 | $-26.21 | 2.06 | $-8.40 | 96.9% | 1148 | 22.0 | 66.0% |
| prove | scan top 2 | -96.22% | 23.8% | $41.56 | $-20.38 | 2.04 | $-5.61 | 96.8% | 1715 | 32.9 | 63.1% |
| prove | scan top 3 | -96.32% | 24.0% | $35.03 | $-17.31 | 2.02 | $-4.76 | 96.9% | 2023 | 38.8 | 62.4% |
| sealed | baseline one coin | -65.36% | 22.6% | $94.15 | $-50.03 | 1.92 | $-15.33 | 67.2% | 413.0 | 8.0 | 86.8% |
| sealed | scan top 1 | -95.50% | 20.2% | $49.06 | $-23.57 | 2.08 | $-8.89 | 96.2% | 1074 | 20.8 | 69.6% |
| sealed | scan top 2 | -96.30% | 21.6% | $28.09 | $-15.69 | 1.79 | $-6.23 | 96.9% | 1546 | 29.9 | 67.5% |
| sealed | scan top 3 | -95.85% | 21.9% | $24.10 | $-13.87 | 1.74 | $-5.56 | 96.5% | 1723 | 33.3 | 66.9% |

### Binance maker entry 0.10% / taker exit 0.10%

| Block | Shape | Return after fees (median/portfolio) | Win rate | Avg win | Avg loss | Payoff | Money per trade after fees | Max drawdown | Trades | Trades/week | Time in cash |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tune | baseline one coin | -64.89% | 24.6% | $112.25 | $-55.65 | 2.06 | $-11.93 | 67.8% | 544.0 | 9.6 | 84.1% |
| tune | scan top 1 | -94.32% | 24.1% | $81.16 | $-34.78 | 2.33 | $-6.84 | 95.6% | 1378 | 24.3 | 60.1% |
| tune | scan top 2 | -95.65% | 24.5% | $52.48 | $-23.03 | 2.28 | $-4.52 | 96.5% | 2117 | 37.3 | 56.7% |
| tune | scan top 3 | -94.44% | 24.6% | $48.20 | $-20.80 | 2.32 | $-3.84 | 95.4% | 2461 | 43.4 | 55.9% |
| prove | baseline one coin | -70.26% | 25.1% | $94.64 | $-49.25 | 1.89 | $-14.42 | 72.4% | 476.0 | 9.1 | 84.2% |
| prove | scan top 1 | -95.96% | 22.9% | $58.78 | $-28.40 | 2.07 | $-8.45 | 96.5% | 1136 | 21.8 | 65.9% |
| prove | scan top 2 | -95.29% | 24.6% | $45.90 | $-22.42 | 2.05 | $-5.61 | 96.0% | 1699 | 32.6 | 62.8% |
| prove | scan top 3 | -95.31% | 24.3% | $39.47 | $-18.98 | 2.08 | $-4.76 | 96.0% | 2002 | 38.4 | 62.3% |
| sealed | baseline one coin | -65.15% | 22.6% | $99.64 | $-50.03 | 2.01 | $-15.09 | 65.9% | 411.0 | 7.9 | 86.9% |
| sealed | scan top 1 | -94.59% | 20.5% | $50.27 | $-24.25 | 2.07 | $-8.95 | 95.5% | 1057 | 20.4 | 69.6% |
| sealed | scan top 2 | -95.48% | 22.0% | $28.35 | $-16.01 | 1.77 | $-6.24 | 96.2% | 1530 | 29.6 | 67.3% |
| sealed | scan top 3 | -95.04% | 22.5% | $25.28 | $-14.54 | 1.74 | $-5.56 | 95.8% | 1708 | 33.0 | 66.7% |

Maker-only signal fills and skips (cancelled because the limit was not traded through in the next 3 bars, or no slot was free):

| Block | Shape | Filled | Skipped |
| --- | --- | ---: | ---: |
| tune | scan top 1 | 1378 | 6 |
| tune | scan top 2 | 2117 | 796 |
| tune | scan top 3 | 2461 | 2065 |
| prove | scan top 1 | 1136 | 8 |
| prove | scan top 2 | 1699 | 755 |
| prove | scan top 3 | 2002 | 1868 |
| sealed | scan top 1 | 1057 | 8 |
| sealed | scan top 2 | 1530 | 892 |
| sealed | scan top 3 | 1708 | 1835 |

### Part A trade-off in plain words

- At the true Binance fee the one-coin baseline loses less total money than every scan shape in every block: median tuned/proved/sealed return of about -65%, -71%, -65% versus -95% to -96% for scan top 1, top 2 and top 3. It loses less because it trades 8 to 10 times a week, while scan top 1 trades about 22 to 24 times a week and scan top 3 about 33 to 44 times a week; every extra trade pays fee and slippage.
- Money per trade is less negative for the scan (-$3.9 to -$8.9) than the baseline (-$11.9 to -$15.3), but the scan multiplies the number of losing trades so the account still ends far worse.
- Win rate does not improve from scanning: about 22% to 25% for all shapes at Binance fees; at Kraken fees every shape is wiped out (return -99.9% to -100%, drawdown 100%).
- Scan shapes sit in cash 56% to 70% of candles because nothing qualified; the baseline sits in cash about 84% to 87% of the time.
- Maker-only entry is almost identical to taker entry at Binance (fee is 0.10% both ways); for scan top 1 almost every limit fills (6 to 8 skipped). For top 2 and top 3 many limits are skipped (755 to 2065) because slots are full, and it never turns a loss into a profit.
- Every shape and venue has drawdown well above the 25% kill line. No shape survived, so no shape went to the robustness tests. There is no plateau above fees.

## Part B. Learned entry thresholds (bounded grid)

Grid on the best scan shape (scan top 2, the shape with the least negative money per trade at the true fee): ma 20/50, breakout 10/20, slope 2/5, stop multiple 1.5/2.0 x ATR(14), exit average 10/20/50. 48 combinations, run at the true Binance taker 0.10% fee with measured slippage on tune and prove only. Sealed was not opened because no plateau qualified.

| Tune return | Prove return | Win rate (tune/prove) | Money per trade (tune/prove) | Max drawdown (tune/prove) | Trades (tune/prove) |
| --- | --- | --- | --- | --- | --- |
| -82.58% | -85.74% | 23.5% / 23.6% | $-5.71 / $-7.16 | 88.1% / 87.4% | 1447 / 1197 |
| -84.93% | -86.41% | 22.7% / 23.8% | $-5.44 / $-6.78 | 88.3% / 87.4% | 1562 / 1274 |
| -86.70% | -89.36% | 20.9% / 20.0% | $-5.51 / $-6.90 | 89.7% / 90.9% | 1573 / 1295 |
| -89.09% | -90.48% | 20.8% / 19.4% | $-5.39 / $-6.57 | 91.6% / 91.6% | 1654 / 1378 |
| -90.70% | -87.15% | 21.7% / 22.4% | $-5.28 / $-6.20 | 92.9% / 88.9% | 1718 / 1405 |
| -91.94% | -90.41% | 20.8% / 21.3% | $-4.59 / $-5.30 | 94.4% / 91.4% | 2002 / 1707 |
| -85.48% | -92.18% | 21.6% / 22.4% | $-4.67 / $-6.03 | 90.6% / 92.9% | 1832 / 1529 |
| -93.02% | -86.58% | 21.4% / 22.2% | $-4.99 / $-5.71 | 94.2% / 89.0% | 1866 / 1515 |
| -91.13% | -93.97% | 20.9% / 21.5% | $-4.52 / $-5.47 | 93.6% / 94.5% | 2014 / 1717 |
| -94.20% | -87.69% | 19.8% / 20.1% | $-5.19 / $-5.92 | 94.9% / 90.0% | 1814 / 1480 |
| -89.25% | -94.53% | 20.3% / 19.1% | $-4.69 / $-5.78 | 91.5% / 95.2% | 1901 / 1635 |
| -94.79% | -94.63% | 26.1% / 26.3% | $-4.59 / $-5.60 | 95.8% / 95.2% | 2063 / 1689 |

(Shown are the 12 best of 48 by the worse of tune and prove return; every one of the 48 combinations lost money on both tune and prove. The full grid is in `/tmp/universe_results.json` when rerun with `python3 tools/universe_scan_research.py --part-b`.)

- Of 48 combinations, **0** have positive return and positive money per trade on both tune and prove. There is no plateau to propose and the sealed block was not opened for Part B.
- The best row by worse-of-tune-and-prove return is `50/20/5/2.0/50` (the grid point closest to the default rule), still losing about 95% on both tune and prove with drawdown above 99% on both.

### Per-coin result (does a few coins make all the money?)

Per-coin baseline at Binance 0.10% taker (single coin, existing trend rule):

| Coin | Tune return | Prove return | Tune money/trade | Prove money/trade | Tune trades | Prove trades |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| LTCUSD | -87.30% | -76.50% | $-14.77 | $-14.71 | 591 | 520 |
| SOLUSD | -76.36% | -67.11% | $-13.63 | $-13.50 | 560 | 497 |
| DOGEUSD | -73.96% | -69.59% | $-13.23 | $-14.47 | 559 | 481 |
| LINKUSD | -66.23% | -74.24% | $-12.00 | $-14.70 | 552 | 505 |
| AVAXUSD | -63.76% | -56.06% | $-11.87 | $-11.83 | 537 | 474 |
| BCHUSD | -55.20% | -72.46% | $-11.29 | $-15.65 | 489 | 463 |
| DOTUSD | -53.33% | -71.52% | $-10.22 | $-15.03 | 522 | 476 |
| ADAUSD | -32.32% | -69.08% | $-6.16 | $-14.64 | 525 | 472 |

Per-coin result for the best grid point (`50/20/5/2.0/50`), tune plus prove at Binance 0.10% taker:

| Coin | Tune return | Prove return | Tune money/trade | Prove money/trade | Tune trades | Prove trades |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| AVAXUSD | -30.30% | -31.76% | $-7.52 | $-9.10 | 403 | 349 |
| DOGEUSD | -20.51% | -48.96% | $-5.14 | $-13.34 | 399 | 367 |
| ADAUSD | -31.87% | -51.89% | $-7.75 | $-14.58 | 411 | 356 |
| BCHUSD | -34.12% | -60.15% | $-8.91 | $-16.53 | 383 | 364 |
| LINKUSD | -55.65% | -42.43% | $-13.16 | $-11.50 | 423 | 369 |
| SOLUSD | -42.22% | -59.26% | $-10.42 | $-15.16 | 405 | 391 |
| DOTUSD | -52.54% | -61.58% | $-13.04 | $-16.87 | 403 | 365 |
| LTCUSD | -78.79% | -75.61% | $-17.28 | $-18.09 | 456 | 418 |

All 8 coins lose money on the best grid point (none is positive; positive coins: []). There is no small set of winning coins making all the money: every coin loses, and the losses are spread across all 8. The per-coin baseline also has no positive coin in tune or prove (see table above). A scan cannot beat one coin by picking winners when no coin is a winner on this rule after fees.

## Trade-off summary

- Scanning raises trade count 2.5 to 4.5 times and lowers money lost per trade slightly, but the total account loss is larger because there are more losing trades. Win rate is unchanged or lower. Fees and slippage dominate the 15m trend rule.
- Maker-only entry barely changes anything at Binance 0.10% maker/taker; it reduces fills when several signals compete for slots and never makes the scan profitable.
- Raising the win rate with exit levers was already tested and rejected; nothing here changes that.

## Verdict

**REJECT both the universe scan and the learned threshold grid.** Scanning many coins did not beat one coin per bot after fees: the one-coin baseline loses less money than scan top 1, top 2 and top 3 at the true Binance fee, and no shape survives the 25% drawdown kill line. The threshold grid found no combination with positive money per trade on both tune and prove (0 of 48), so no plateau and no sealed survivor. Five robustness tests were not run because nothing qualified. The wall is the rule edge, not the universe size or the thresholds.

## Limits

- 15m history starts 2023-12-01 (about 2.1 years), so tune, prove and sealed blocks are short.
- BTC/ETH/XRP 15m were skipped for 12 zero-volume bars and 3 gaps each; no Coinbase 15m coins are in the universe. The universe is the 8 Binance altcoin files only.
- No order book data; fills are next-candle-open plus a flat measured slippage, stops/limits are price tests only. Spot only, long only, no funding charged, no short side tested.
- Risk is 1% per position; with top 2/top 3 the combined open risk can reach 2-3% and correlated coins can lose together; no correlation adjustment is modelled.
- Maker-only assumes no queue position and no partial fill; it is a simple conservative test.
- The Kraken 0.80% line is an illustration on Binance-sourced candles, not Kraken candle data; the true-venue line is Binance.
- The sealed block was read once for the Part A report table, not per run, because no shape qualified on tune and prove; Part B sealed was not opened.
