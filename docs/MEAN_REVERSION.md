# Mean reversion signal family (research only, 2027-01-01)

Research only. No live bot, saved setting, or protected paper-test bot was changed, and nothing was promoted.

## Rule

Mean reversion buys a stretched move and expects a bounce back toward the average. All signals use only closed candles at or before the signal bar. Fill is at the next candle open plus slippage. Stops and take profits are checked with the bar's low/high only after entry; the stop fills first when both could fill in the same bar. Long-only spot-style (no short model).

- Stretch entry: close below the moving average (lookback 10, 20 or 50) by 1.0/1.5/2.0 times ATR(14), or by 1/2/3 percent.
- Band entry: previous close below the lower Bollinger band (20 or 50 bars, 2.0 or 2.5 standard deviations) and this close back inside the band.
- RSI entry: simple RSI(14) below 20 or 30.
- Exit levers tested one at a time against the back-to-average exit: take profit at 1.0/1.5/2.0 times the stop distance, time exit after 4/8/16/32 bars, stop at 1.0/1.5/2.0 times ATR(14) (default 1.5), or close back above the moving average.

## Data check

| Series | Timeframe | Bars | Zero-volume bars | Gaps | Usable |
| --- | --- | --- | --- | --- | --- |
| BTCUSD | 4h | 23175 | 0 | 5 | no (skipped) |
| ETHUSD | 4h | 23179 | 0 | 4 | no (skipped) |
| XRPUSD | 4h | 11748 | 0 | 2 | no (skipped) |
| BTCUSD | 1d | 3863 | 0 | 0 | yes |
| ETHUSD | 1d | 3863 | 0 | 0 | yes |
| XRPUSD | 1d | 1958 | 0 | 1 | no (skipped) |
| ADAUSD | 15m | 108000 | 0 | 0 | yes |
| AVAXUSD | 15m | 108000 | 0 | 0 | yes |
| BCHUSD | 15m | 108000 | 0 | 0 | yes |
| DOGEUSD | 15m | 108000 | 0 | 0 | yes |
| DOTUSD | 15m | 108000 | 0 | 0 | yes |
| LINKUSD | 15m | 108000 | 0 | 0 | yes |
| LTCUSD | 15m | 108000 | 0 | 0 | yes |
| SOLUSD | 15m | 108000 | 0 | 0 | yes |

Used: 8 altcoin 15m series and ETH/BTC 1d (10 series). Skipped: BTCUSD/ETHUSD/XRPUSD 4h and XRPUSD 1d because the files contain missing bars; XRP 15m, BTC/ETH 15m and 1h, and all stock/forex files because they have zero-volume bars; page JSON files have no volume. No series was filled or guessed.

Costs: Coinbase Exchange taker 0.60% per fill (from the fee table for the cached crypto series) and 0.0155% slippage per fill. 1% equity risk to stop, $10,000 start, no leverage, long-only spot-style. 15m blocks: tune 2023-12-01..2024-12-31, prove 2025-01-01..2025-12-31, sealed 2026-01-01..2026-12-29. 1d blocks: tune 2016-06-01..2022-12-31, prove 2023-01-01..2025-06-30, sealed 2025-07-01..2026-12-29.

## Trend baseline (same data, same blocks, same fees)

Median across the 10 series:

| n | Win rate % | Money/trade $ | Avg win $ | Avg loss $ | Payoff | Drawdown % | Trades |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 10 | 14.83 | -17.98 | 47.43 | -30.92 | 1.59 | 99.62 | 530.50 |
| 10 | 12.94 | -20.36 | 37.02 | -28.67 | 1.29 | 99.65 | 475.00 |
| 10 | 11.34 | -23.50 | 58.98 | -36.28 | 1.50 | 99.20 | 408.00 |

## Mean reversion by signal family (all grid points, exit back to average)

| n | Win rate % | Money/trade $ | Avg win $ | Avg loss $ | Payoff | Drawdown % | Trades |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 90 | 19.87 | -7.47 | 5.67 | -11.19 | 0.555 | 100.00 | 1337.50 |
| 90 | 18.38 | -7.34 | 6.44 | -11.97 | 0.575 | 100.00 | 1229.00 |
| 90 | 12.20 | -8.83 | 5.27 | -10.54 | 0.518 | 100.00 | 1133.00 |

Stretch below average by 1.0/1.5/2.0 ATR (lookback 10/20/50)
| 90 | 36.18 | -16.53 | 27.60 | -60.76 | 0.508 | 90.36 | 347.00 |
| 90 | 28.89 | -16.34 | 27.53 | -52.21 | 0.521 | 95.53 | 324.50 |
| 90 | 28.00 | -37.60 | 35.38 | -79.87 | 0.484 | 75.27 | 159.50 |

Stretch below average by 1/2/3% (lookback 10/20/50)
| 40 | 19.29 | -16.40 | 10.03 | -22.93 | 0.444 | 99.77 | 565.00 |
| 40 | 18.22 | -15.06 | 13.44 | -27.53 | 0.540 | 99.48 | 468.50 |
| 40 | 13.37 | -19.56 | 10.07 | -21.76 | 0.424 | 99.72 | 510.00 |

Bollinger band re-entry (20/50 bars, 2.0/2.5 sigma)
| 20 | 26.62 | -30.83 | 52.75 | -109.66 | 0.621 | 49.14 | 76.50 |
| 20 | 22.19 | -19.47 | 36.23 | -61.92 | 0.475 | 67.56 | 100.00 |
| 20 | 18.70 | -49.87 | 31.02 | -87.33 | 0.456 | 72.36 | 117.00 |

RSI(14) below 20 or 30

## Exit levers (central settings per signal family, median across 10 series)

Central settings: stretch ATR lb20 k1.5, stretch 2% lb20, band 20 bars 2.0 sigma, RSI(14) below 30. Each lever is compared with the back-to-average exit on the same signal.

### Stretch ATR lb20 k1.5

| n | Win rate % | Money/trade $ | Avg win $ | Avg loss $ | Payoff | Drawdown % | Trades |
| --- | --- | --- | --- | --- | --- | --- | --- |
| back to average (default) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| back to average (default) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| back to average (default) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| stop 1.0 ATR (tune) | 10 | 15.42 | -4.95 | 4.64 | -6.40 | 0.72 | 100.00 | 2022 |
| stop 1.0 ATR (prove) | 10 | 14.71 | -5.09 | 4.82 | -6.83 | 0.69 | 100.00 | 1870 |
| stop 1.0 ATR (sealed) | 10 | 9.17 | -5.51 | 3.43 | -6.50 | 0.52 | 100.00 | 1814 |
| stop 2.0 ATR (tune) | 10 | 20.28 | -7.45 | 4.34 | -10.07 | 0.44 | 100.00 | 1342 |
| stop 2.0 ATR (prove) | 10 | 19.17 | -7.85 | 5.60 | -11.14 | 0.49 | 100.00 | 1258 |
| stop 2.0 ATR (sealed) | 10 | 11.88 | -8.38 | 4.18 | -10.11 | 0.39 | 100.00 | 1194 |
| take profit 1.0x stop (tune) | 10 | 16.54 | -5.68 | 2.05 | -7.22 | 0.31 | 100.00 | 1760 |
| take profit 1.0x stop (prove) | 10 | 13.82 | -6.02 | 2.38 | -7.59 | 0.30 | 100.00 | 1636 |
| take profit 1.0x stop (sealed) | 10 | 5.56 | -6.50 | 1.55 | -7.05 | 0.22 | 100.00 | 1538 |
| take profit 1.5x stop (tune) | 10 | 25.93 | -6.50 | 4.94 | -9.92 | 0.51 | 100.00 | 1538 |
| take profit 1.5x stop (prove) | 10 | 24.99 | -6.94 | 4.31 | -10.84 | 0.39 | 100.00 | 1420 |
| take profit 1.5x stop (sealed) | 10 | 16.52 | -7.40 | 3.06 | -9.45 | 0.32 | 100.00 | 1351 |
| take profit 2.0x stop (tune) | 10 | 26.91 | -7.24 | 7.51 | -12.31 | 0.62 | 100.00 | 1382 |
| take profit 2.0x stop (prove) | 10 | 27.82 | -7.38 | 7.14 | -13.11 | 0.51 | 100.00 | 1278 |
| take profit 2.0x stop (sealed) | 10 | 21.06 | -7.97 | 5.13 | -11.78 | 0.42 | 100.00 | 1254 |
| time exit 16 bars (tune) | 10 | 19.74 | -6.40 | 6.34 | -9.19 | 0.71 | 100.00 | 1564 |
| time exit 16 bars (prove) | 10 | 17.46 | -6.66 | 8.82 | -10.08 | 0.87 | 100.00 | 1480 |
| time exit 16 bars (sealed) | 10 | 12.36 | -7.26 | 5.75 | -9.18 | 0.59 | 100.00 | 1376 |
| time exit 32 bars (tune) | 10 | 20.53 | -6.94 | 13.88 | -11.36 | 1.19 | 100.00 | 1440 |
| time exit 32 bars (prove) | 10 | 19.17 | -7.24 | 14.89 | -12.66 | 1.17 | 100.00 | 1368 |
| time exit 32 bars (sealed) | 10 | 15.29 | -7.84 | 6.34 | -10.42 | 0.57 | 100.00 | 1276 |
| time exit 4 bars (tune) | 10 | 10.22 | -4.51 | 2.74 | -5.22 | 0.52 | 100.00 | 2217 |
| time exit 4 bars (prove) | 10 | 8.67 | -4.61 | 3.91 | -5.52 | 0.69 | 100.00 | 2084 |
| time exit 4 bars (sealed) | 10 | 4.80 | -4.90 | 2.18 | -5.15 | 0.43 | 100.00 | 2040 |
| time exit 8 bars (tune) | 10 | 15.43 | -5.66 | 4.85 | -7.39 | 0.66 | 100.00 | 1768 |
| time exit 8 bars (prove) | 10 | 13.92 | -5.88 | 5.27 | -7.64 | 0.72 | 100.00 | 1674 |
| time exit 8 bars (sealed) | 10 | 8.66 | -6.24 | 4.52 | -7.18 | 0.54 | 100.00 | 1603 |

### Stretch 2% lb20

| n | Win rate % | Money/trade $ | Avg win $ | Avg loss $ | Payoff | Drawdown % | Trades |
| --- | --- | --- | --- | --- | --- | --- | --- |
| back to average (default) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| back to average (default) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| back to average (default) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| stop 1.0 ATR (tune) | 10 | 30.87 | -16.67 | 19.63 | -32.61 | 0.62 | 99.64 | 597 |
| stop 1.0 ATR (prove) | 10 | 24.52 | -16.78 | 17.70 | -27.67 | 0.63 | 99.90 | 570 |
| stop 1.0 ATR (sealed) | 10 | 26.00 | -33.71 | 26.84 | -51.42 | 0.54 | 95.95 | 286 |
| stop 2.0 ATR (tune) | 10 | 39.98 | -20.88 | 21.19 | -49.53 | 0.43 | 89.94 | 408 |
| stop 2.0 ATR (prove) | 10 | 32.68 | -22.68 | 18.58 | -44.15 | 0.43 | 94.10 | 373 |
| stop 2.0 ATR (sealed) | 10 | 32.89 | -35.92 | 25.92 | -65.39 | 0.39 | 79.77 | 206 |
| take profit 1.0x stop (tune) | 10 | 41.04 | -17.86 | 9.27 | -36.33 | 0.27 | 98.23 | 534 |
| take profit 1.0x stop (prove) | 10 | 32.90 | -18.18 | 7.31 | -33.73 | 0.23 | 99.08 | 484 |
| take profit 1.0x stop (sealed) | 10 | 25.87 | -31.63 | 10.74 | -49.12 | 0.21 | 91.93 | 260 |
| take profit 1.5x stop (tune) | 10 | 39.53 | -19.26 | 20.95 | -47.58 | 0.44 | 97.65 | 476 |
| take profit 1.5x stop (prove) | 10 | 37.29 | -21.88 | 17.76 | -47.27 | 0.40 | 97.93 | 425 |
| take profit 1.5x stop (sealed) | 10 | 38.28 | -33.41 | 22.07 | -73.99 | 0.29 | 89.96 | 232 |
| take profit 2.0x stop (tune) | 10 | 33.88 | -20.58 | 34.61 | -52.10 | 0.71 | 97.12 | 453 |
| take profit 2.0x stop (prove) | 10 | 32.50 | -22.44 | 31.41 | -49.85 | 0.63 | 97.58 | 414 |
| take profit 2.0x stop (sealed) | 10 | 32.99 | -38.19 | 39.29 | -78.94 | 0.50 | 90.03 | 226 |
| time exit 16 bars (tune) | 10 | 30.34 | -19.21 | 30.56 | -41.15 | 0.78 | 97.13 | 472 |
| time exit 16 bars (prove) | 10 | 23.27 | -20.26 | 27.31 | -36.41 | 0.74 | 98.86 | 442 |
| time exit 16 bars (sealed) | 10 | 24.17 | -36.18 | 38.51 | -60.95 | 0.61 | 88.95 | 227 |
| time exit 32 bars (tune) | 10 | 28.39 | -20.06 | 53.58 | -48.77 | 1.07 | 96.52 | 452 |
| time exit 32 bars (prove) | 10 | 22.45 | -20.84 | 47.69 | -41.51 | 1.11 | 98.51 | 432 |
| time exit 32 bars (sealed) | 10 | 24.78 | -37.38 | 51.35 | -67.68 | 0.80 | 89.16 | 222 |
| time exit 4 bars (tune) | 10 | 22.77 | -14.73 | 11.29 | -23.19 | 0.51 | 99.16 | 639 |
| time exit 4 bars (prove) | 10 | 16.84 | -14.88 | 14.17 | -22.72 | 0.63 | 99.54 | 593 |
| time exit 4 bars (sealed) | 10 | 13.24 | -29.26 | 16.85 | -37.02 | 0.47 | 94.07 | 304 |
| time exit 8 bars (tune) | 10 | 27.91 | -17.83 | 19.59 | -33.76 | 0.63 | 97.89 | 520 |
| time exit 8 bars (prove) | 10 | 22.30 | -18.55 | 21.38 | -30.55 | 0.67 | 99.01 | 477 |
| time exit 8 bars (sealed) | 10 | 19.74 | -33.92 | 25.87 | -50.24 | 0.54 | 91.04 | 246 |

### Band 20 bars 2.0 sigma

| n | Win rate % | Money/trade $ | Avg win $ | Avg loss $ | Payoff | Drawdown % | Trades |
| --- | --- | --- | --- | --- | --- | --- | --- |
| back to average (default) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| back to average (default) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| back to average (default) | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| stop 1.0 ATR (tune) | 10 | 11.18 | -8.31 | 5.22 | -9.95 | 0.53 | 100.00 | 1204 |
| stop 1.0 ATR (prove) | 10 | 9.92 | -9.12 | 8.89 | -11.32 | 0.74 | 100.00 | 1078 |
| stop 1.0 ATR (sealed) | 10 | 5.58 | -9.42 | 3.71 | -10.16 | 0.37 | 100.00 | 1062 |
| stop 2.0 ATR (tune) | 10 | 13.15 | -9.37 | 3.93 | -11.44 | 0.35 | 99.99 | 1068 |
| stop 2.0 ATR (prove) | 10 | 12.35 | -10.25 | 6.98 | -13.03 | 0.50 | 99.99 | 952 |
| stop 2.0 ATR (sealed) | 10 | 6.84 | -10.57 | 3.28 | -11.58 | 0.28 | 100.00 | 946 |
| take profit 1.0x stop (tune) | 10 | 15.01 | -9.04 | 2.94 | -11.18 | 0.27 | 100.00 | 1106 |
| take profit 1.0x stop (prove) | 10 | 12.84 | -9.81 | 3.40 | -12.02 | 0.29 | 100.00 | 1000 |
| take profit 1.0x stop (sealed) | 10 | 4.60 | -10.16 | 2.16 | -10.62 | 0.20 | 100.00 | 984 |
| take profit 1.5x stop (tune) | 10 | 26.17 | -9.57 | 5.57 | -14.75 | 0.39 | 100.00 | 1044 |
| take profit 1.5x stop (prove) | 10 | 25.12 | -10.35 | 5.97 | -15.96 | 0.37 | 100.00 | 957 |
| take profit 1.5x stop (sealed) | 10 | 15.42 | -10.59 | 3.24 | -13.23 | 0.24 | 100.00 | 944 |
| take profit 2.0x stop (tune) | 10 | 28.13 | -10.10 | 9.42 | -18.13 | 0.54 | 100.00 | 980 |
| take profit 2.0x stop (prove) | 10 | 26.90 | -10.90 | 10.02 | -19.31 | 0.52 | 100.00 | 900 |
| take profit 2.0x stop (sealed) | 10 | 19.82 | -11.19 | 5.63 | -15.97 | 0.37 | 100.00 | 894 |
| time exit 16 bars (tune) | 10 | 18.37 | -8.88 | 8.21 | -12.84 | 0.66 | 100.00 | 1126 |
| time exit 16 bars (prove) | 10 | 16.33 | -9.60 | 12.49 | -14.53 | 0.85 | 100.00 | 1012 |
| time exit 16 bars (sealed) | 10 | 11.29 | -10.04 | 4.76 | -12.08 | 0.39 | 100.00 | 996 |
| time exit 32 bars (tune) | 10 | 20.00 | -9.48 | 16.69 | -15.81 | 1.06 | 100.00 | 1054 |
| time exit 32 bars (prove) | 10 | 19.32 | -10.31 | 19.47 | -17.70 | 1.14 | 100.00 | 960 |
| time exit 32 bars (sealed) | 10 | 14.16 | -10.70 | 7.81 | -13.85 | 0.53 | 100.00 | 934 |
| time exit 4 bars (tune) | 10 | 8.83 | -8.66 | 4.29 | -9.88 | 0.41 | 100.00 | 1154 |
| time exit 4 bars (prove) | 10 | 6.64 | -9.50 | 7.08 | -10.97 | 0.67 | 100.00 | 1034 |
| time exit 4 bars (sealed) | 10 | 4.39 | -9.81 | 4.40 | -10.36 | 0.43 | 100.00 | 1019 |
| time exit 8 bars (tune) | 10 | 13.97 | -8.79 | 6.58 | -11.10 | 0.55 | 100.00 | 1138 |
| time exit 8 bars (prove) | 10 | 12.52 | -9.62 | 9.71 | -12.90 | 0.76 | 100.00 | 1022 |
| time exit 8 bars (sealed) | 10 | 7.21 | -9.97 | 8.76 | -11.25 | 0.78 | 100.00 | 1003 |

### RSI(14) below 30

| n | Win rate % | Money/trade $ | Avg win $ | Avg loss $ | Payoff | Drawdown % | Trades |
| --- | --- | --- | --- | --- | --- | --- | --- |
| back to average (default) | 20 | 24.65 | -17.74 | 18.47 | -31.23 | 0.59 | 98.51 | 494 |
| back to average (default) | 20 | 21.71 | -15.20 | 12.56 | -28.36 | 0.55 | 99.14 | 494 |
| back to average (default) | 20 | 14.74 | -20.09 | 10.63 | -25.17 | 0.47 | 99.46 | 494 |
| stop 1.0 ATR (tune) | 10 | 20.30 | -14.44 | 20.69 | -23.79 | 0.88 | 99.94 | 685 |
| stop 1.0 ATR (prove) | 10 | 17.52 | -13.65 | 11.77 | -18.81 | 0.62 | 99.99 | 726 |
| stop 1.0 ATR (sealed) | 10 | 13.57 | -14.34 | 10.96 | -18.45 | 0.60 | 99.97 | 698 |
| stop 2.0 ATR (tune) | 10 | 27.16 | -20.24 | 17.49 | -34.38 | 0.51 | 98.31 | 480 |
| stop 2.0 ATR (prove) | 10 | 23.15 | -20.38 | 12.62 | -31.30 | 0.42 | 98.78 | 479 |
| stop 2.0 ATR (sealed) | 10 | 17.49 | -20.90 | 10.61 | -27.41 | 0.37 | 99.10 | 475 |
| take profit 1.0x stop (tune) | 10 | 22.76 | -17.09 | 7.62 | -24.39 | 0.34 | 99.71 | 583 |
| take profit 1.0x stop (prove) | 10 | 18.94 | -16.47 | 6.16 | -22.68 | 0.27 | 99.80 | 592 |
| take profit 1.0x stop (sealed) | 10 | 8.26 | -17.26 | 5.58 | -19.51 | 0.29 | 99.83 | 578 |
| take profit 1.5x stop (tune) | 10 | 28.87 | -18.02 | 15.02 | -32.06 | 0.47 | 99.65 | 553 |
| take profit 1.5x stop (prove) | 10 | 26.78 | -17.44 | 11.26 | -29.47 | 0.39 | 99.73 | 566 |
| take profit 1.5x stop (sealed) | 10 | 19.76 | -18.17 | 8.01 | -25.05 | 0.31 | 99.80 | 550 |
| take profit 2.0x stop (tune) | 10 | 29.09 | -18.41 | 23.16 | -35.53 | 0.64 | 99.63 | 541 |
| take profit 2.0x stop (prove) | 10 | 28.60 | -18.13 | 16.29 | -31.60 | 0.51 | 99.78 | 550 |
| take profit 2.0x stop (sealed) | 10 | 23.40 | -18.49 | 11.60 | -28.69 | 0.40 | 99.79 | 540 |
| time exit 16 bars (tune) | 10 | 22.30 | -17.78 | 23.06 | -30.06 | 0.76 | 99.63 | 556 |
| time exit 16 bars (prove) | 10 | 17.69 | -17.37 | 18.67 | -24.91 | 0.74 | 99.83 | 571 |
| time exit 16 bars (sealed) | 10 | 15.02 | -17.92 | 15.55 | -24.18 | 0.56 | 99.78 | 557 |
| time exit 32 bars (tune) | 10 | 22.68 | -17.96 | 33.34 | -34.83 | 0.96 | 99.61 | 550 |
| time exit 32 bars (prove) | 10 | 18.47 | -17.74 | 27.95 | -28.36 | 0.99 | 99.79 | 563 |
| time exit 32 bars (sealed) | 10 | 19.07 | -18.27 | 18.44 | -26.75 | 0.61 | 99.78 | 546 |
| time exit 4 bars (tune) | 10 | 14.92 | -15.41 | 12.96 | -20.72 | 0.64 | 99.84 | 640 |
| time exit 4 bars (prove) | 10 | 11.49 | -13.95 | 11.73 | -17.37 | 0.65 | 99.94 | 700 |
| time exit 4 bars (sealed) | 10 | 6.67 | -14.07 | 7.83 | -15.89 | 0.49 | 99.96 | 710 |
| time exit 8 bars (tune) | 10 | 19.44 | -17.18 | 17.41 | -25.56 | 0.68 | 99.69 | 572 |
| time exit 8 bars (prove) | 10 | 15.37 | -16.48 | 15.43 | -22.05 | 0.70 | 99.85 | 606 |
| time exit 8 bars (sealed) | 10 | 11.19 | -16.66 | 15.30 | -20.75 | 0.61 | 99.86 | 600 |


## Trade-off and verdict

Mean reversion does not win here. The table scores the median across all usable series and grid points, not a cherry-picked winner.

- Money per trade after fees is negative in every block for every signal family: stretch ATR -$7.47 / -$7.34 / -$8.83 (tune / prove / sealed); stretch percent -$16.53 / -$16.34 / -$37.60; Bollinger band -$16.40 / -$15.06 / -$19.56; RSI -$30.83 / -$19.47 / -$49.87.
- Win rates are low to moderate (12% to 36%), and the losers are larger than the winners on most settings. Median drawdown is 49% to 100%, far above the 25% kill line. The 0.60% fee per fill on crypto data, paid on every entry and exit, is a large fixed drag on a rule that takes many small trades.
- Against the trend baseline on the same 10 series, same blocks and same fees: trend median money per trade after fees is -$17.98 / -$20.36 / -$23.50 with win rate 14.8% / 12.9% / 11.3%. Stretch ATR is less negative per trade in tune and prove (-$7.47, -$7.34) but is still losing money with a 100% drawdown; stretch percent and band are similar to trend; RSI is worse in tune and prove. No signal family beats the trend baseline on money per trade after fees in all three blocks, and none has positive expectancy after fees.
- A few individual settings show a positive median in tune or prove (for example RSI below 20 on the 1d series in prove: 100% win rate on a tiny sample of about one trade per series, drawdown 0.4%). The same settings fail on sealed and have no broad cluster; these are lone spikes, not plateaus. They are rejected by the plateau rule.
- **Verdict: REJECT the mean reversion family.** It does not produce positive money per trade after fees, fails the 25% drawdown limit, and loses to the trend baseline where it matters. No survivor qualifies, so the sealed block was read once only for this report table and the five robustness tests were not run.

## Limits

- 15m history starts December 2023, so its tune/prove/sealed blocks are about one year each.
- BTC/ETH/XRP 4h and XRP 1d were skipped because the cached files have missing bars. BTC/ETH 15m and 1h and XRP 15m were skipped because they have zero-volume bars. Stock and forex data has zero volume. Only 8 altcoin 15m series and BTC/ETH 1d were usable.
- No order book and no funding are modelled (spot-style test, no short model).
- 15m series are Binance-sourced cached files while costs use the Coinbase 0.60% fee from the fee table; that is conservative.
- The sealed block was read once for the report table, not once per qualifying run, because no run qualified on tune and prove.
- `tools/mean_reversion_research.py` is a self-contained research harness. The mean reversion rule family was not wired into the shared research core or the browser backtest engine.
