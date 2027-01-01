# Win-rate research (research only, 2027-01-01)

Research only. No live bot, saved setting, or paper-test bot was changed.

## Question and rule

Can the win rate go up while the money per trade after fees stays the same or better and drawdown stays at or below 25%? A higher win rate bought with bigger losses is rejected.

Base rule: trend entry when the close is above its 50-bar average, above the prior 20-bar high, and the average is rising versus 5 bars ago. Exit on a close below the 20-bar average or a stop at 1.5 x ATR(14). Fill at the next candle open plus slippage. Signal only on closed candles at or before the signal bar, so no lookahead. Cost: Coinbase Exchange taker 0.60% per fill (from the fee table: `config.FEE_MODELS`) and 0.0155% slippage per fill. Risk 1% of equity to the stop, no leverage, $10,000 start.

Levers tested one at a time against the same baseline: take profit at 1.0/1.5/2/3 times the stop distance; trailing stop at 0.5 and 1.0 times the stop; time exit after 4/8/16/32 bars; two-candle close confirmation; the volume gate (signal volume above its 20-bar average, factor 1.0, direction off); higher-timeframe trend agreement (15m uses 4h, 4h uses 1d, 1d uses its own 200-day average); cooldown of 1/3/5 bars after a loss; stop at 1.0 and 2.0 times ATR(14).

Harness: `tools/winrate_research.py`. Run: `python3 tools/winrate_research.py` (writes `/tmp/winrate_results.json`; no data files written).

## Data check

| Series group | Timeframe | Volume | Used |
| --- | --- | --- | --- |
| BTC/ETH/XRP 4h and 1d (`data/backtest/*_240.csv`, `*_1440.csv`) | 4h, 1d | present, no zero bars | yes |
| ADA/AVAX/BCH/DOGE/DOT/LINK/LTC/SOL 15m | 15m | present, no zero bars | yes |
| XRPUSD_15, BTC/ETH/XRP_15 and _60 | 15m, 1h | zero-volume bars | skipped |
| Stock and forex CSVs | 1d, 15m | all zero | skipped |

14 series in total (6 slow, 8 fast). Never filled volume with a guess.

Blocks: 4h and 1d use tune 2016-06-01..2022-12-31, prove 2023-01-01..2025-06-30, sealed 2025-07-01..2026-12-29. The 15m files start 2023-12-01, so they use tune 2023-12-01..2024-12-31, prove 2025-01-01..2025-12-31, sealed 2026-01-01..2026-12-29. The sealed block was read once for the whole table below and never used to choose a setting.

## Results: slow family (BTC/ETH/XRP 4h and 1d, median of 6 series)

| Lever | Block | Win rate | Expectancy after fees | Avg win | Avg loss | Payoff | Drawdown | Trades |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | tune | 36.3% | $101.18 | $641.11 | $-161.14 | 3.69 | 20.9% | 40 |
| baseline | prove | 29.5% | $40.28 | $428.99 | $-123.13 | 3.04 | 15.4% | 34 |
| baseline | sealed | 32.5% | $15.18 | $206.44 | $-120.07 | 1.85 | 10.8% | 18 |
| take profit 1.0x stop | tune | 55.5% | $-10.94 | $63.40 | $-111.78 | 0.58 | 19.4% | 113 |
| take profit 1.0x stop | prove | 50.6% | $-23.30 | $60.11 | $-110.27 | 0.52 | 19.8% | 71 |
| take profit 1.0x stop | sealed | 47.8% | $-32.52 | $57.73 | $-121.45 | 0.46 | 14.4% | 46 |
| take profit 1.5x stop | tune | 47.9% | $-7.02 | $113.40 | $-115.52 | 0.99 | 15.4% | 96 |
| take profit 1.5x stop | prove | 45.4% | $-14.82 | $107.05 | $-112.34 | 0.90 | 18.2% | 62 |
| take profit 1.5x stop | sealed | 38.0% | $-23.11 | $107.33 | $-120.36 | 0.95 | 10.6% | 38 |
| take profit 2.0x stop | tune | 43.7% | $4.82 | $166.34 | $-119.17 | 1.35 | 12.4% | 83 |
| take profit 2.0x stop | prove | 42.0% | $-5.10 | $142.50 | $-110.42 | 1.35 | 16.1% | 52 |
| take profit 2.0x stop | sealed | 32.8% | $-24.34 | $158.24 | $-116.23 | 1.33 | 8.4% | 34 |
| take profit 3.0x stop | tune | 37.7% | $12.87 | $252.75 | $-120.17 | 2.07 | 12.8% | 70 |
| take profit 3.0x stop | prove | 32.3% | $-7.05 | $189.12 | $-113.46 | 1.84 | 19.3% | 46 |
| take profit 3.0x stop | sealed | 38.8% | $6.62 | $209.74 | $-117.72 | 1.73 | 7.4% | 28 |
| trailing 0.5x stop | tune | 31.8% | $-8.22 | $104.71 | $-61.08 | 1.64 | 19.4% | 82 |
| trailing 0.5x stop | prove | 23.8% | $-25.11 | $109.75 | $-63.64 | 1.61 | 18.5% | 55 |
| trailing 0.5x stop | sealed | 29.3% | $2.22 | $114.51 | $-70.64 | 1.82 | 7.6% | 32 |
| trailing 1.0x stop | tune | 41.2% | $21.78 | $206.74 | $-104.46 | 2.05 | 12.2% | 59 |
| trailing 1.0x stop | prove | 32.1% | $-6.02 | $182.00 | $-100.76 | 1.75 | 17.5% | 42 |
| trailing 1.0x stop | sealed | 40.0% | $0.21 | $207.80 | $-108.36 | 1.96 | 6.6% | 22 |
| time exit 4 bars | tune | 42.8% | $6.22 | $148.44 | $-84.48 | 1.44 | 15.6% | 84 |
| time exit 4 bars | prove | 29.9% | $-16.21 | $107.00 | $-84.41 | 1.27 | 17.7% | 58 |
| time exit 4 bars | sealed | 34.2% | $-11.20 | $131.65 | $-83.70 | 1.49 | 10.1% | 36 |
| time exit 8 bars | tune | 37.0% | $28.86 | $239.26 | $-115.09 | 1.98 | 10.7% | 66 |
| time exit 8 bars | prove | 35.9% | $1.32 | $173.77 | $-102.89 | 1.59 | 15.5% | 46 |
| time exit 8 bars | sealed | 39.6% | $11.44 | $200.93 | $-105.77 | 1.72 | 9.3% | 26 |
| time exit 16 bars | tune | 39.0% | $49.71 | $359.55 | $-142.46 | 2.49 | 12.6% | 53 |
| time exit 16 bars | prove | 36.1% | $23.55 | $251.41 | $-119.35 | 2.09 | 16.1% | 38 |
| time exit 16 bars | sealed | 33.3% | $18.07 | $210.95 | $-117.33 | 1.78 | 8.8% | 21 |
| time exit 32 bars | tune | 36.9% | $114.37 | $634.93 | $-164.12 | 3.56 | 15.5% | 44 |
| time exit 32 bars | prove | 30.0% | $59.08 | $398.12 | $-124.38 | 3.05 | 13.7% | 35 |
| time exit 32 bars | sealed | 33.3% | $15.18 | $231.08 | $-121.76 | 2.05 | 10.1% | 20 |
| two-candle confirm | tune | 32.5% | $32.87 | $507.09 | $-151.81 | 3.43 | 15.2% | 23 |
| two-candle confirm | prove | 38.8% | $100.31 | $384.61 | $-124.91 | 3.47 | 7.3% | 11 |
| two-candle confirm | sealed | 27.3% | $-32.20 | $173.55 | $-121.12 | 1.58 | 9.2% | 8 |
| volume gate on | tune | 38.2% | $111.32 | $590.29 | $-152.16 | 3.73 | 20.0% | 38 |
| volume gate on | prove | 30.2% | $35.67 | $428.51 | $-121.53 | 3.16 | 14.3% | 34 |
| volume gate on | sealed | 33.6% | $15.18 | $208.92 | $-125.20 | 1.80 | 10.4% | 18 |
| higher-timeframe filter on | tune | 38.3% | $131.47 | $622.66 | $-155.61 | 3.83 | 18.9% | 32 |
| higher-timeframe filter on | prove | 30.3% | $41.64 | $410.67 | $-118.19 | 3.26 | 16.6% | 28 |
| higher-timeframe filter on | sealed | 26.7% | $17.34 | $245.05 | $-126.58 | 1.89 | 8.2% | 10 |
| cooldown 1 bar | tune | 36.4% | $101.61 | $642.58 | $-163.52 | 3.69 | 20.9% | 40 |
| cooldown 1 bar | prove | 29.5% | $40.28 | $428.99 | $-123.13 | 3.04 | 15.4% | 34 |
| cooldown 1 bar | sealed | 32.5% | $15.18 | $206.44 | $-120.62 | 1.85 | 10.8% | 18 |
| cooldown 3 bars | tune | 36.7% | $103.42 | $644.34 | $-163.39 | 3.69 | 20.9% | 40 |
| cooldown 3 bars | prove | 29.5% | $29.87 | $380.68 | $-122.90 | 3.05 | 15.7% | 34 |
| cooldown 3 bars | sealed | 32.5% | $15.18 | $205.68 | $-120.62 | 1.82 | 10.8% | 18 |
| cooldown 5 bars | tune | 37.2% | $102.32 | $629.41 | $-163.82 | 3.58 | 21.4% | 40 |
| cooldown 5 bars | prove | 27.8% | $1.14 | $340.17 | $-122.90 | 2.93 | 15.9% | 34 |
| cooldown 5 bars | sealed | 33.0% | $15.18 | $207.48 | $-121.55 | 1.82 | 10.8% | 18 |
| stop 1.0x ATR | tune | 29.3% | $110.54 | $1017.40 | $-198.20 | 4.89 | 26.5% | 47 |
| stop 1.0x ATR | prove | 25.2% | $51.81 | $545.36 | $-138.51 | 3.34 | 20.3% | 38 |
| stop 1.0x ATR | sealed | 29.0% | $32.12 | $329.07 | $-143.40 | 2.54 | 17.7% | 21 |
| stop 2.0x ATR | tune | 42.4% | $115.66 | $504.36 | $-140.91 | 3.44 | 17.3% | 38 |
| stop 2.0x ATR | prove | 32.6% | $29.09 | $327.56 | $-105.83 | 3.05 | 12.0% | 32 |
| stop 2.0x ATR | sealed | 35.4% | $3.73 | $157.54 | $-98.64 | 1.65 | 8.9% | 18 |

## Results: fast family (eight altcoin 15m series, median of 8 series)

| Lever | Block | Win rate | Expectancy after fees | Avg win | Avg loss | Payoff | Drawdown | Trades |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | tune | 14.3% | $-18.33 | $45.63 | $-29.43 | 1.53 | 99.7% | 544 |
| baseline | prove | 12.4% | $-20.83 | $33.80 | $-28.54 | 1.16 | 99.7% | 478 |
| baseline | sealed | 10.7% | $-24.03 | $46.39 | $-32.31 | 1.42 | 99.4% | 413 |
| take profit 1.0x stop | tune | 11.1% | $-10.16 | $2.18 | $-11.97 | 0.17 | 100.0% | 984 |
| take profit 1.0x stop | prove | 8.1% | $-11.62 | $3.12 | $-12.99 | 0.23 | 100.0% | 860 |
| take profit 1.0x stop | sealed | 4.5% | $-13.61 | $1.88 | $-14.23 | 0.14 | 100.0% | 734 |
| take profit 1.5x stop | tune | 20.1% | $-12.01 | $5.34 | $-16.67 | 0.31 | 100.0% | 832 |
| take profit 1.5x stop | prove | 18.5% | $-13.88 | $6.51 | $-18.39 | 0.35 | 100.0% | 720 |
| take profit 1.5x stop | sealed | 12.3% | $-15.82 | $5.27 | $-18.93 | 0.26 | 99.9% | 632 |
| take profit 2.0x stop | tune | 21.7% | $-13.44 | $10.18 | $-20.74 | 0.49 | 100.0% | 744 |
| take profit 2.0x stop | prove | 21.3% | $-15.34 | $9.80 | $-22.07 | 0.43 | 99.9% | 652 |
| take profit 2.0x stop | sealed | 17.9% | $-17.58 | $9.28 | $-23.18 | 0.38 | 99.9% | 568 |
| take profit 3.0x stop | tune | 18.5% | $-15.27 | $20.23 | $-25.10 | 0.84 | 99.9% | 654 |
| take profit 3.0x stop | prove | 17.5% | $-17.41 | $19.36 | $-25.19 | 0.77 | 99.9% | 574 |
| take profit 3.0x stop | sealed | 17.7% | $-19.77 | $14.87 | $-27.20 | 0.55 | 99.8% | 504 |
| trailing 0.5x stop | tune | 6.5% | $-11.24 | $5.68 | $-12.26 | 0.48 | 100.0% | 890 |
| trailing 0.5x stop | prove | 5.8% | $-13.32 | $9.05 | $-14.72 | 0.57 | 100.0% | 750 |
| trailing 0.5x stop | sealed | 6.6% | $-16.21 | $9.80 | $-18.53 | 0.53 | 99.9% | 616 |
| trailing 1.0x stop | tune | 12.6% | $-15.75 | $19.16 | $-20.97 | 0.93 | 99.9% | 634 |
| trailing 1.0x stop | prove | 11.0% | $-18.39 | $18.03 | $-23.39 | 0.78 | 99.8% | 542 |
| trailing 1.0x stop | sealed | 10.5% | $-21.33 | $26.24 | $-27.35 | 0.94 | 99.6% | 467 |
| time exit 4 bars | tune | 9.5% | $-11.26 | $9.73 | $-13.97 | 0.70 | 100.0% | 888 |
| time exit 4 bars | prove | 7.9% | $-12.60 | $8.86 | $-14.60 | 0.60 | 100.0% | 794 |
| time exit 4 bars | sealed | 8.3% | $-15.85 | $7.90 | $-18.55 | 0.42 | 99.9% | 630 |
| time exit 8 bars | tune | 13.3% | $-13.63 | $17.73 | $-18.62 | 0.96 | 100.0% | 734 |
| time exit 8 bars | prove | 11.4% | $-15.56 | $16.50 | $-19.86 | 0.83 | 99.9% | 642 |
| time exit 8 bars | sealed | 11.0% | $-18.86 | $17.88 | $-23.10 | 0.75 | 99.8% | 529 |
| time exit 16 bars | tune | 15.1% | $-16.11 | $26.32 | $-24.32 | 1.06 | 99.9% | 620 |
| time exit 16 bars | prove | 15.6% | $-18.40 | $20.13 | $-25.69 | 0.79 | 99.8% | 542 |
| time exit 16 bars | sealed | 12.2% | $-21.70 | $27.05 | $-29.23 | 0.94 | 99.6% | 459 |
| time exit 32 bars | tune | 14.3% | $-17.88 | $44.41 | $-28.60 | 1.54 | 99.7% | 558 |
| time exit 32 bars | prove | 12.6% | $-20.30 | $34.56 | $-28.14 | 1.19 | 99.7% | 491 |
| time exit 32 bars | sealed | 11.4% | $-23.46 | $39.78 | $-31.71 | 1.25 | 99.4% | 424 |
| two-candle confirm | tune | 16.4% | $-34.83 | $71.67 | $-53.91 | 1.28 | 94.0% | 266 |
| two-candle confirm | prove | 13.7% | $-40.44 | $60.16 | $-57.82 | 1.10 | 93.0% | 228 |
| two-candle confirm | sealed | 10.2% | $-52.23 | $110.06 | $-71.76 | 1.61 | 86.0% | 164 |
| volume gate on | tune | 14.5% | $-19.48 | $47.12 | $-31.44 | 1.50 | 99.6% | 512 |
| volume gate on | prove | 13.1% | $-22.61 | $36.18 | $-31.34 | 1.20 | 99.4% | 439 |
| volume gate on | sealed | 11.0% | $-25.79 | $50.42 | $-35.49 | 1.39 | 98.9% | 383 |
| higher-timeframe filter on | tune | 14.1% | $-30.59 | $60.02 | $-46.79 | 1.28 | 96.5% | 316 |
| higher-timeframe filter on | prove | 13.3% | $-36.35 | $58.71 | $-52.72 | 1.14 | 95.0% | 262 |
| higher-timeframe filter on | sealed | 10.5% | $-43.84 | $71.83 | $-54.81 | 1.22 | 93.1% | 214 |
| cooldown 1 bar | tune | 14.3% | $-18.33 | $45.63 | $-29.46 | 1.53 | 99.7% | 544 |
| cooldown 1 bar | prove | 12.5% | $-20.85 | $33.79 | $-28.60 | 1.16 | 99.7% | 478 |
| cooldown 1 bar | sealed | 10.7% | $-24.09 | $46.39 | $-32.39 | 1.42 | 99.4% | 412 |
| cooldown 3 bars | tune | 14.1% | $-18.42 | $45.83 | $-29.64 | 1.51 | 99.7% | 542 |
| cooldown 3 bars | prove | 12.6% | $-21.06 | $33.84 | $-28.74 | 1.15 | 99.6% | 472 |
| cooldown 3 bars | sealed | 10.6% | $-24.49 | $46.86 | $-33.06 | 1.42 | 99.3% | 405 |
| cooldown 5 bars | tune | 14.3% | $-18.76 | $43.96 | $-29.96 | 1.43 | 99.7% | 532 |
| cooldown 5 bars | prove | 12.7% | $-21.55 | $33.13 | $-29.67 | 1.11 | 99.6% | 462 |
| cooldown 5 bars | sealed | 10.7% | $-24.90 | $46.62 | $-33.55 | 1.39 | 99.3% | 398 |
| stop 1.0x ATR | tune | 10.9% | $-16.23 | $35.28 | $-22.26 | 1.63 | 99.9% | 616 |
| stop 1.0x ATR | prove | 10.0% | $-18.67 | $27.36 | $-24.24 | 1.13 | 99.9% | 535 |
| stop 1.0x ATR | sealed | 8.9% | $-21.54 | $40.24 | $-27.07 | 1.48 | 99.7% | 463 |
| stop 2.0x ATR | tune | 15.5% | $-19.16 | $42.68 | $-31.10 | 1.37 | 99.3% | 518 |
| stop 2.0x ATR | prove | 13.8% | $-21.66 | $36.03 | $-30.79 | 1.17 | 99.2% | 456 |
| stop 2.0x ATR | sealed | 11.5% | $-25.04 | $45.69 | $-34.23 | 1.34 | 98.9% | 394 |

## The trade-off, plainly

- **Take profit raises win rate and loses money.** On the slow family, take profit at 1.0 x stop lifts the tune win rate from 36.3% to 55.5%, but money per trade after fees falls from +$101.18 to -$10.94. Every take-profit setting (1.0, 1.5, 2, 3) cuts average win below average loss (payoff 0.18 to 1.22) and turns expectancy negative in tune or prove. This is the fake win rate the rule warns about.
- **Trailing, time exits, cooldowns and tighter/wider stops** do not clear the bar across tune and prove: either win rate does not rise, or expectancy falls below baseline, or drawdown rises.
- **Volume gate**: slow family tune win rate 38.2% vs 36.3% and expectancy +$111.32 vs +$101.18, but prove win rate 30.2% vs 29.5% with expectancy +$35.67 vs +$40.28 - below baseline. Fast family: win rate only slightly higher, expectancy worse. Fails the "expectancy at or above baseline" condition in prove.
- **Higher-timeframe trend filter**: slow family tune win rate 38.3% vs 36.3%, expectancy +$131.47 vs +$101.18, drawdown 18.9%; prove win rate 30.3% vs 29.5%, expectancy +$41.64 vs +$40.28, drawdown 16.6%. It passed tune and prove with drawdown below 25%, so the sealed block was opened for it: win rate 26.7% vs 32.5% baseline (lower), expectancy +$17.34 vs +$15.18. It fails the win-rate condition on the sealed block and is rejected.
- **Fast 15m altcoins**: the base trend rule itself loses heavily at the 0.60% Coinbase taker fee; every lever has negative expectancy in every block. No lever comes close.

## Verdict per lever

| Lever | Verdict | Reason |
| --- | --- | --- |
| Take profit 1.0/1.5/2/3 x stop | Reject | Lifts win rate on slow family, but expectancy falls below baseline (negative in tune/prove except 3x in tune only). |
| Trailing 0.5 / 1.0 x stop | Reject | Win rate not above baseline in tune and prove, expectancy below baseline. |
| Time exit 4/8/16/32 bars | Reject | Win rate does not rise on both tune and prove, or expectancy below baseline. |
| Two-candle confirmation | Reject | Win rate unchanged or lower, expectancy much worse. |
| Volume gate on | Reject | Expectancy below baseline in prove (slow) and worse on fast family. |
| Higher-timeframe filter on | Reject | Passed tune and prove, failed sealed win rate (26.7% vs 32.5%). |
| Cooldown 1/3/5 bars | Reject | No material change in win rate; expectancy slightly lower. |
| Stop 1.0 / 2.0 x ATR | Reject | 2.0x raises win rate but expectancy below baseline in prove; 1.0x lowers win rate. |

No lever survived all three blocks. Under the rule ("keep means win rate up, expectancy at or above baseline and drawdown <= 25% on tune, prove and sealed, then the five robustness tests"), there are no survivors, so no robustness runs were needed. Worst median drawdown was above 25% only on the fast 15m family; on the slow family all settings stayed below 25% except stop 1.0x ATR in tune (26.5%).

## Dashboard and trade feed

Already present and unchanged: the dashboard and bot page show win rate per bot from closed trades, with the trade count next to it, and mark a sample as small when there are fewer than 10 trades (`winRateInfo` in `docs/app.js`). No invented numbers.

## Limits

- One fixed base trend rule and one factor for the volume gate (lookback 20, factor 1.0, direction off). Other base settings were not searched.
- The 15m cached files come from the altcoin set; they are charged the Coinbase 0.60% taker fee used for cached backtest data. At that fee the fast trend rule is not viable, so the fast-family numbers show the fee effect as much as the lever effect.
- XRPUSD_15 was skipped because of zero-volume bars, so XRP and SOL 15m could not both be included.
- No genetic search or plateau cluster analysis was run; each lever is a single fixed grid point per value. No promotion, no live change.
