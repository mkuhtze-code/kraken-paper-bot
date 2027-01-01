# 50 EMA breakout pullback: research test

Date: 2027-01-01. Read-only research. No live bot, no live setting, no `data/` file, no protected bot and no paper test was changed. A research-only entry (`fifty-ema-breakout`) is registered in `strategies.json` and `bot_available` stays false.

The owner's rule: *"when there is a breakout above it, wait for a 2 candle pullback, draw a line at the high point and when it closes above it again, buy."*

**Verdict: at least one exit passed every slice and the holdout; it is registered as a research-only strategy.**

## Plain English for the owner

The rule is a long-only buy after a 50 EMA breakout and pullback. The close first crosses above the 50 EMA. Price then pulls back for two candles, stays above the EMA, and makes at least one lower close or a low near the EMA. A line is drawn at the highest high of the pullback candles. A later close above that line is the buy, and the buy fills at the next candle's open. The stop is below the pullback low or 1.5 x ATR(14). Exits were tested one at a time: a close back below the EMA, a 1/3/5 candle time exit, and a 1.5/2/3 R target.

The test ran every combination on 21 usable price files: BTC/ETH/XRP on 15m, 1h, 4h and 1d, SOL on 15m, EUR/USD daily, and NVDA/AAPL/AMZN/GOOGL/META/MSFT/SPY daily. It used real venue fees, measured slippage, 1% risk and $10,000 start money. It cut each file into three time blocks: tune (first 50%), prove (next 25%) and sealed (last 25%). A setting only counts as a pass if it has at least 10 trades and makes money after fees with a positive median trade on all three blocks. Buy and hold and our existing trend-breakout rule are shown on the same blocks for comparison.

Passing rows: NVDA 1d with max_hold_3: 11 sealed trades, +1.05% sealed return, PF 1.26, median trade +1.11%; buy and hold +13.22%; AAPL 1d with max_hold_5: 16 sealed trades, +1.19% sealed return, PF 1.28, median trade +0.66%; buy and hold +61.54%. These pass the stated test, but the edge is weak and the sample is thin: sealed returns are around +1%, trade counts are 10-16, and none beat buy and hold on the same block. Registered as research-only; no live bot uses it yet.

## Exact definition

- **Long only.** No short trade is opened.
- **EMA(50).** Standard EMA of closes: seeded with the simple average of the first 50 closes, then `EMA = close * 2/51 + prior EMA * 49/51`.
- **Setup candle.** Close is strictly above the EMA. With `fresh_breakout=on` (default), the prior candle must close at or below the EMA, so this is a fresh breakout. With `fresh_breakout=off`, any close above the EMA can start a setup.
- **Pullback window.** The next `N` candles (default 2; tested 1, 2, 3). Every pullback candle must close strictly above the EMA. A close at or below the EMA during this window cancels the setup; this is counted as `cancelled_during_pullback` (the owner's "closes below the 50 EMA" cancel).
- **Pullback test (setting `pullback_test`).** The window must contain one of:
  - `lower_close`: at least one pullback close is strictly below the setup candle's close.
  - `dip_ema`: at least one pullback low is at or below `EMA + 0.5 * ATR(14)`. A wick may dip below the EMA while the close stays above it.
  - `either` (default): either condition above.
  If none is met, the setup is dropped and counted as `pullback_failed`.
- **Trigger line.** Highest high of the N pullback candles. A later candle must close strictly above that line. Before the trigger, a close at or below the EMA cancels the setup and is counted as `cancelled_after_pullback`.
- **Entry.** Next candle's open plus slippage. No same-close entry.
- **Stop (setting `stop_mode`).** `pullback_low` (default): stop at the pullback window's lowest low. `atr`: stop at entry minus 1.5 x ATR(14) at the trigger bar. ATR(14) is the simple average of true range over the last 14 bars, matching the existing backtest engine. Stops are checked before exits; a gap through the stop fills at the open minus slippage.
- **Exit (setting `exit_mode`, tested separately).** `ema_break` (default): close below the 50 EMA, sold at that close minus slippage. `max_hold_1/3/5`: sold at the close of the Nth candle after entry (entry candle is candle 1). `take_profit_1.5/2/3`: next open minus slippage after the high reaches `entry + R * (entry - stop)`; a close below the EMA stays as a fallback exit.
- **Fills, costs and sizing.** Venue taker fee from `fees.py`; measured page default slippage 1.55 bps per fill; 1% equity risk per trade; $10,000 starting balance; quantity capped by cash; open trade closed at the last close minus slippage at the end of each slice.

## Parameter grid

| Field | Values | Why |
|---|---|---|
| EMA length | 50 fixed | This is the owner's 50 EMA rule. |
| Fresh breakout | on (default), off | The owner said "breakout above it"; on needs a fresh cross, off tests any close above EMA. |
| Pullback candles (`N`) | 1, 2 (default), 3 | The owner said 2; 1 and 3 check sensitivity. |
| Pullback test | `either` (default), `lower_close`, `dip_ema` | The owner said lower close *or* low toward EMA; both exact tests were tried alone and together. |
| Stop | `pullback_low` (default), `atr` (1.5 x ATR(14)) | The two stop variants the owner asked to compare. |
| Exit | `ema_break` (default), `max_hold_1`, `max_hold_3`, `max_hold_5`, `take_profit_1.5`, `take_profit_2`, `take_profit_3` | The owner asked to test the exits separately and report each. |
| Fixed | risk 1%, starting balance $10,000, venue fee, measured slippage 1.55 bps, no shorts | Same real costs as the wide search; these never vary. |

Total settings per series: **252** (2 x 3 x 3 x 2 x 7). For each exit family (36 settings), the grid is searched on **tune** only. The top 6 tune-passing settings are checked on **prove**; the best prove-passing setting is checked once on **sealed**. When none passes tune or prove, the best tune setting is shown as a reference only and its failing reason is stated.

## Headline results per market and timeframe

Each row shows the best exit family pick for that series on the **sealed** holdout (last 25%), with buy and hold and the existing trend-breakout rule on the same sealed block. "Pass?" is yes only when that family passed tune, prove and sealed.

| Market (TF) | Best exit / setup | Trades | Median | Return | PF | DD | Buy & hold | Trend baseline | Pass? |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| BTC 15m | ema_break; fresh=on, N=3, pullback=lower_close, stop=pullback_low | 45 | -1.44% | -22.22% | 0.15 | 22.22% | -43.48% | -18.77% (33 trades) | no |
| BTC 1h | take_profit_1.5; fresh=on, N=3, pullback=lower_close, stop=pullback_low | 18 | -1.60% | -7.80% | 0.21 | 8.21% | -20.08% | -4.52% (21 trades) | no |
| BTC 4h | max_hold_1; fresh=on, N=3, pullback=lower_close, stop=pullback_low | 27 | -1.18% | -7.81% | 0.07 | 8.03% | -25.12% | -6.30% (32 trades) | no |
| BTC 1d | take_profit_2; fresh=off, N=3, pullback=either, stop=pullback_low | 14 | -3.72% | -1.16% | 0.83 | 3.93% | -23.43% | +3.14% (3 trades) | no |
| ETH 15m | take_profit_3; fresh=on, N=3, pullback=lower_close, stop=pullback_low | 30 | -1.68% | -16.39% | 0.13 | 16.40% | -44.11% | -21.92% (35 trades) | no |
| ETH 1h | ema_break; fresh=on, N=3, pullback=lower_close, stop=atr | 26 | -1.97% | -9.58% | 0.55 | 18.69% | -4.20% | -3.11% (21 trades) | no |
| ETH 4h | ema_break; fresh=off, N=2, pullback=either, stop=atr | 75 | -2.91% | -2.79% | 0.94 | 17.10% | -50.47% | +3.96% (29 trades) | no |
| ETH 1d | take_profit_1.5; fresh=off, N=2, pullback=lower_close, stop=pullback_low | 14 | -6.29% | -2.17% | 0.76 | 4.56% | -49.27% | -1.88% (5 trades) | no |
| XRP 15m | max_hold_1; fresh=on, N=3, pullback=lower_close, stop=pullback_low | 17 | -1.39% | -10.28% | 0.00 | 10.28% | -52.30% | -19.46% (33 trades) | no |
| XRP 1h | ema_break; fresh=on, N=3, pullback=either, stop=pullback_low | 39 | -2.20% | -1.77% | 0.94 | 21.81% | -29.33% | +6.53% (15 trades) | no |
| XRP 4h | take_profit_1.5; fresh=on, N=3, pullback=either, stop=pullback_low | 38 | -2.70% | -5.28% | 0.72 | 7.99% | -70.54% | -4.19% (17 trades) | no |
| XRP 1d | max_hold_3; fresh=off, N=1, pullback=either, stop=atr | 9 | -4.37% | -0.39% | 0.91 | 3.59% | -70.38% | -0.25% (2 trades) | no |
| SOL 15m | max_hold_3; fresh=on, N=3, pullback=lower_close, stop=pullback_low | 107 | -0.24% | -20.68% | 0.22 | 21.40% | -35.13% | -25.89% (140 trades) | no |
| EUR/USD 1d | max_hold_5; fresh=on, N=1, pullback=lower_close, stop=pullback_low | 3 | +0.08% | +0.19% | 1.82 | 0.71% | -0.57% | -1.33% (3 trades) | no |
| NVDA 1d | max_hold_3; fresh=off, N=3, pullback=dip_ema, stop=atr | 11 | +1.11% | +1.05% | 1.26 | 2.73% | +13.22% | -1.18% (10 trades) | YES |
| AAPL 1d | max_hold_5; fresh=off, N=1, pullback=dip_ema, stop=atr | 16 | +0.66% | +1.19% | 1.28 | 2.34% | +61.54% | +0.02% (10 trades) | YES |
| AMZN 1d | take_profit_2; fresh=off, N=2, pullback=either, stop=pullback_low | 15 | -3.97% | -3.52% | 0.63 | 6.72% | +41.28% | -1.86% (10 trades) | no |
| GOOGL 1d | ema_break; fresh=off, N=3, pullback=lower_close, stop=pullback_low | 5 | -0.21% | +15.89% | 12.19 | 3.48% | +55.65% | +6.76% (6 trades) | no |
| META 1d | take_profit_3; fresh=off, N=3, pullback=lower_close, stop=pullback_low | 6 | +0.27% | +2.41% | 1.89 | 2.36% | +42.67% | -3.23% (10 trades) | no |
| MSFT 1d | take_profit_1.5; fresh=off, N=2, pullback=dip_ema, stop=atr | 7 | -2.53% | +0.03% | 1.01 | 3.33% | +2.70% | -2.86% (9 trades) | no |
| SPY 1d | max_hold_3; fresh=on, N=1, pullback=either, stop=atr | 12 | +0.54% | -0.03% | 0.99 | 1.83% | +34.63% | +0.13% (10 trades) | no |

## Results by exit family (all series)

Every exit is reported separately. Metrics are on the chosen setting for that exit family; sealed is the holdout. `Trades` in each block is in the format tune/prove/sealed.

| Market (TF) | Exit | Setup | Trades (t/p/s) | Median (t/p/s) | Return (t/p/s) | PF (t/p/s) | DD (t/p/s) | Verdict |
|---|---|---|---|---|---|---|---|---|
| BTC 15m | ema_break | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 81 / 37 / 45 | -1.60% / -1.56% / -1.44% | -42.67% / -22.79% / -22.22% | 0.10 / 0.15 / 0.15 | 43.24% / 24.30% / 22.22% | no: tune: profit factor 0.10 is not above 1 (does not make money after fees) |
| BTC 15m | max_hold_1 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 81 / 37 / 45 | -1.25% / -1.25% / -1.25% | -42.42% / -23.38% / -25.10% | 0.00 / 0.00 / 0.00 | 42.42% / 23.38% / 25.10% | no: tune: profit factor 0.00 is not above 1 (does not make money after fees) |
| BTC 15m | max_hold_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 81 / 37 / 45 | -1.27% / -1.25% / -1.25% | -42.90% / -24.65% / -25.18% | 0.00 / 0.00 / 0.00 | 42.90% / 24.65% / 25.18% | no: tune: profit factor 0.00 is not above 1 (does not make money after fees) |
| BTC 15m | max_hold_5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 81 / 37 / 45 | -1.32% / -1.32% / -1.23% | -43.11% / -24.80% / -25.26% | 0.00 / 0.00 / 0.01 | 43.11% / 24.80% / 25.26% | no: tune: profit factor 0.00 is not above 1 (does not make money after fees) |
| BTC 15m | take_profit_1.5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 81 / 37 / 45 | -1.57% / -1.56% / -1.42% | -44.15% / -26.62% / -24.71% | 0.02 / 0.00 / 0.04 | 44.15% / 26.62% / 24.71% | no: tune: profit factor 0.02 is not above 1 (does not make money after fees) |
| BTC 15m | take_profit_2 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 81 / 37 / 45 | -1.59% / -1.56% / -1.44% | -43.40% / -26.11% / -24.87% | 0.05 / 0.02 / 0.07 | 43.40% / 26.11% / 24.87% | no: tune: profit factor 0.05 is not above 1 (does not make money after fees) |
| BTC 15m | take_profit_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 81 / 37 / 45 | -1.59% / -1.56% / -1.44% | -43.35% / -26.08% / -22.85% | 0.07 / 0.02 / 0.13 | 43.39% / 26.08% / 22.85% | no: tune: profit factor 0.07 is not above 1 (does not make money after fees) |
| BTC 1h | ema_break | fresh=on, N=3, pullback=lower_close, stop=atr | 29 / 16 / 18 | -1.91% / -1.88% / -1.68% | -12.27% / -8.28% / -11.01% | 0.35 / 0.22 / 0.17 | 14.07% / 10.74% / 11.53% | no: tune: profit factor 0.35 is not above 1 (does not make money after fees) |
| BTC 1h | max_hold_1 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 29 / 16 / 18 | -1.24% / -1.19% / -1.27% | -14.19% / -6.95% / -10.13% | 0.00 / 0.00 / 0.00 | 14.19% / 6.95% / 10.13% | no: tune: profit factor 0.00 is not above 1 (does not make money after fees) |
| BTC 1h | max_hold_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 29 / 16 / 18 | -1.19% / -1.08% / -1.38% | -12.64% / -5.22% / -9.09% | 0.02 / 0.12 / 0.09 | 12.64% / 5.22% / 9.09% | no: tune: profit factor 0.02 is not above 1 (does not make money after fees) |
| BTC 1h | max_hold_5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 29 / 16 / 18 | -1.27% / -1.11% / -1.49% | -14.13% / -5.58% / -8.86% | 0.00 / 0.11 / 0.11 | 14.13% / 5.58% / 8.98% | no: tune: profit factor 0.00 is not above 1 (does not make money after fees) |
| BTC 1h | take_profit_1.5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 29 / 16 / 18 | -0.93% / -1.37% / -1.60% | -10.86% / -6.00% / -7.80% | 0.25 / 0.18 / 0.21 | 10.86% / 6.00% / 8.21% | no: tune: profit factor 0.25 is not above 1 (does not make money after fees) |
| BTC 1h | take_profit_2 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 29 / 16 / 18 | -1.84% / -1.80% / -1.62% | -12.54% / -6.89% / -8.99% | 0.25 / 0.17 / 0.13 | 12.54% / 6.89% / 9.45% | no: tune: profit factor 0.25 is not above 1 (does not make money after fees) |
| BTC 1h | take_profit_3 | fresh=on, N=3, pullback=lower_close, stop=atr | 29 / 16 / 18 | -1.91% / -1.88% / -1.66% | -11.39% / -8.61% / -10.55% | 0.33 / 0.12 / 0.12 | 11.39% / 8.61% / 11.07% | no: tune: profit factor 0.33 is not above 1 (does not make money after fees) |
| BTC 4h | ema_break | fresh=off, N=3, pullback=lower_close, stop=atr | 113 / 44 / 63 | -2.48% / -2.76% / -2.13% | +259.99% / +25.69% / -18.16% | 2.84 / 1.79 / 0.50 | 15.98% / 11.54% / 21.51% | no: tune: median trade after fees is not above 0 (-2.48%) |
| BTC 4h | max_hold_1 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 59 / 16 / 27 | -1.27% / -1.34% / -1.18% | -15.12% / -2.30% / -7.81% | 0.09 / 0.48 / 0.07 | 15.27% / 3.53% / 8.03% | no: tune: profit factor 0.09 is not above 1 (does not make money after fees) |
| BTC 4h | max_hold_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 59 / 16 / 27 | -1.36% / -1.30% / -1.69% | -16.17% / -3.43% / -9.48% | 0.23 / 0.46 / 0.10 | 17.60% / 5.29% / 9.71% | no: tune: profit factor 0.23 is not above 1 (does not make money after fees) |
| BTC 4h | max_hold_5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 59 / 16 / 27 | -1.61% / -0.82% / -1.92% | -11.58% / -2.02% / -9.32% | 0.46 / 0.65 / 0.21 | 12.55% / 4.22% / 9.80% | no: tune: profit factor 0.46 is not above 1 (does not make money after fees) |
| BTC 4h | take_profit_1.5 | fresh=off, N=3, pullback=lower_close, stop=pullback_low | 185 / 59 / 79 | -0.84% / -3.10% / -2.27% | +8.11% / -12.13% / -20.20% | 1.09 / 0.57 / 0.46 | 13.33% / 14.04% / 21.00% | no: tune: median trade after fees is not above 0 (-0.84%) |
| BTC 4h | take_profit_2 | fresh=off, N=3, pullback=lower_close, stop=pullback_low | 171 / 59 / 71 | -1.04% / -2.95% / -2.27% | +19.89% / -7.74% / -18.45% | 1.23 / 0.74 / 0.47 | 13.20% / 11.85% / 19.72% | no: tune: median trade after fees is not above 0 (-1.04%) |
| BTC 4h | take_profit_3 | fresh=off, N=3, pullback=lower_close, stop=pullback_low | 157 / 53 / 68 | -2.46% / -3.10% / -2.27% | +22.80% / -9.49% / -18.67% | 1.24 / 0.67 / 0.47 | 11.25% / 13.30% / 20.14% | no: tune: median trade after fees is not above 0 (-2.46%) |
| BTC 1d | ema_break | fresh=off, N=3, pullback=dip_ema, stop=atr | 18 / 7 / 14 | +3.42% / -1.95% / -4.51% | +202.91% / +18.01% / -1.25% | 16.84 / 9.38 / 0.86 | 16.54% / 4.22% / 6.42% | no: prove: too few trades: 7 (need 10) |
| BTC 1d | max_hold_1 | fresh=on, N=3, pullback=dip_ema, stop=pullback_low | 13 / 7 / 13 | -0.57% / +1.35% / -1.93% | -0.74% / +1.74% / -3.06% | 0.52 / 9.03 / 0.09 | 0.89% / 0.14% / 3.06% | no: tune: profit factor 0.52 is not above 1 (does not make money after fees) |
| BTC 1d | max_hold_3 | fresh=off, N=1, pullback=lower_close, stop=pullback_low | 85 / 33 / 34 | +0.24% / -2.65% / -2.77% | +8.21% / -8.15% / -12.03% | 1.31 / 0.52 / 0.31 | 7.40% / 10.32% / 13.22% | no: prove: profit factor 0.52 is not above 1 (does not make money after fees) |
| BTC 1d | max_hold_5 | fresh=off, N=1, pullback=either, stop=pullback_low | 85 / 37 / 33 | +0.61% / -3.49% / -1.44% | +16.34% / -3.24% / -5.20% | 1.46 / 0.84 / 0.62 | 5.46% / 8.21% / 6.59% | no: prove: profit factor 0.84 is not above 1 (does not make money after fees) |
| BTC 1d | take_profit_1.5 | fresh=off, N=3, pullback=either, stop=pullback_low | 40 / 16 / 15 | +4.23% / +2.99% / -4.36% | +15.36% / +3.26% / -1.67% | 1.96 / 1.49 / 0.77 | 5.40% / 2.20% / 3.93% | no: sealed: profit factor 0.77 is not above 1 (does not make money after fees) |
| BTC 1d | take_profit_2 | fresh=off, N=3, pullback=either, stop=pullback_low | 34 / 14 / 14 | +6.23% / +3.15% / -3.72% | +30.13% / +6.73% / -1.16% | 3.43 / 2.32 / 0.83 | 5.38% / 2.62% / 3.93% | no: sealed: profit factor 0.83 is not above 1 (does not make money after fees) |
| BTC 1d | take_profit_3 | fresh=off, N=3, pullback=either, stop=pullback_low | 37 / 14 / 15 | +4.20% / -4.53% / -4.14% | +27.34% / +2.02% / -1.44% | 2.50 / 1.25 / 0.81 | 5.43% / 3.10% / 4.26% | no: prove: median trade after fees is not above 0 (-4.53%) |
| ETH 15m | ema_break | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 67 / 36 / 30 | -1.61% / -1.50% / -1.68% | -33.88% / -25.12% / -17.71% | 0.18 / 0.00 / 0.12 | 33.88% / 25.14% / 17.71% | no: tune: profit factor 0.18 is not above 1 (does not make money after fees) |
| ETH 15m | max_hold_1 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 67 / 36 / 30 | -1.29% / -1.31% / -1.29% | -35.36% / -22.29% / -17.11% | 0.00 / 0.00 / 0.00 | 35.36% / 22.29% / 17.11% | no: tune: profit factor 0.00 is not above 1 (does not make money after fees) |
| ETH 15m | max_hold_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 67 / 36 / 30 | -1.27% / -1.31% / -1.29% | -35.51% / -22.64% / -16.52% | 0.00 / 0.00 / 0.03 | 35.51% / 22.64% / 16.52% | no: tune: profit factor 0.00 is not above 1 (does not make money after fees) |
| ETH 15m | max_hold_5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 67 / 36 / 30 | -1.37% / -1.27% / -1.36% | -35.48% / -22.18% / -16.97% | 0.02 / 0.00 / 0.05 | 35.48% / 22.18% / 16.97% | no: tune: profit factor 0.02 is not above 1 (does not make money after fees) |
| ETH 15m | take_profit_1.5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 67 / 36 / 30 | -1.56% / -1.46% / -1.68% | -32.77% / -23.08% / -18.85% | 0.11 / 0.00 / 0.03 | 32.77% / 23.11% / 18.85% | no: tune: profit factor 0.11 is not above 1 (does not make money after fees) |
| ETH 15m | take_profit_2 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 67 / 36 / 30 | -1.60% / -1.46% / -1.68% | -31.85% / -23.10% / -18.33% | 0.17 / 0.01 / 0.03 | 31.85% / 23.13% / 18.34% | no: tune: profit factor 0.17 is not above 1 (does not make money after fees) |
| ETH 15m | take_profit_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 67 / 36 / 30 | -1.60% / -1.50% / -1.68% | -31.09% / -24.99% / -16.39% | 0.19 / 0.00 / 0.13 | 31.09% / 25.01% / 16.40% | no: tune: profit factor 0.19 is not above 1 (does not make money after fees) |
| ETH 1h | ema_break | fresh=on, N=3, pullback=lower_close, stop=atr | 26 / 18 / 26 | -2.01% / -1.82% / -1.97% | -4.43% / -5.65% / -9.58% | 0.75 / 0.54 / 0.55 | 10.43% / 10.10% / 18.69% | no: tune: profit factor 0.75 is not above 1 (does not make money after fees) |
| ETH 1h | max_hold_1 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 26 / 18 / 26 | -1.33% / -1.18% / -1.33% | -12.50% / -7.74% / -13.38% | 0.00 / 0.03 / 0.00 | 12.50% / 7.74% / 13.38% | no: tune: profit factor 0.00 is not above 1 (does not make money after fees) |
| ETH 1h | max_hold_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 26 / 18 / 26 | -1.34% / -1.12% / -1.66% | -10.49% / -7.85% / -15.71% | 0.14 / 0.06 / 0.00 | 10.49% / 7.85% / 15.71% | no: tune: profit factor 0.14 is not above 1 (does not make money after fees) |
| ETH 1h | max_hold_5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 26 / 18 / 26 | -1.35% / -1.29% / -1.95% | -9.37% / -6.86% / -16.43% | 0.31 / 0.17 / 0.00 | 9.66% / 6.86% / 16.43% | no: tune: profit factor 0.31 is not above 1 (does not make money after fees) |
| ETH 1h | take_profit_1.5 | fresh=on, N=3, pullback=lower_close, stop=atr | 26 / 18 / 26 | -1.89% / -1.37% / -1.97% | -10.95% / -9.05% / -16.61% | 0.24 / 0.14 / 0.07 | 10.95% / 9.10% / 16.61% | no: tune: profit factor 0.24 is not above 1 (does not make money after fees) |
| ETH 1h | take_profit_2 | fresh=on, N=3, pullback=lower_close, stop=atr | 26 / 18 / 26 | -1.91% / -1.82% / -1.97% | -10.21% / -10.62% / -17.26% | 0.33 / 0.09 / 0.06 | 10.21% / 10.67% / 17.26% | no: tune: profit factor 0.33 is not above 1 (does not make money after fees) |
| ETH 1h | take_profit_3 | fresh=on, N=3, pullback=lower_close, stop=atr | 26 / 18 / 26 | -2.01% / -1.82% / -1.97% | -9.41% / -8.80% / -15.78% | 0.44 / 0.27 / 0.16 | 9.43% / 8.85% / 16.34% | no: tune: profit factor 0.44 is not above 1 (does not make money after fees) |
| ETH 4h | ema_break | fresh=off, N=2, pullback=either, stop=atr | 167 / 81 / 75 | -3.56% / -3.09% / -2.91% | +150.05% / -11.25% / -2.79% | 1.79 / 0.79 / 0.94 | 18.91% / 20.74% / 17.10% | no: tune: median trade after fees is not above 0 (-3.56%) |
| ETH 4h | max_hold_1 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 43 / 27 / 24 | -1.16% / -1.35% / -1.37% | -7.87% / -7.97% / -8.49% | 0.25 / 0.04 / 0.06 | 8.08% / 7.97% / 8.49% | no: tune: profit factor 0.25 is not above 1 (does not make money after fees) |
| ETH 4h | max_hold_3 | fresh=on, N=3, pullback=lower_close, stop=atr | 43 / 27 / 24 | -1.77% / -1.47% / -1.69% | -5.53% / -9.77% / -10.53% | 0.67 / 0.11 / 0.11 | 7.63% / 9.79% / 10.53% | no: tune: profit factor 0.67 is not above 1 (does not make money after fees) |
| ETH 4h | max_hold_5 | fresh=off, N=3, pullback=lower_close, stop=pullback_low | 229 / 97 / 85 | -0.50% / -0.93% / -1.93% | +6.60% / -17.08% / -25.94% | 1.09 / 0.42 / 0.22 | 9.63% / 17.36% / 26.55% | no: tune: median trade after fees is not above 0 (-0.50%) |
| ETH 4h | take_profit_1.5 | fresh=off, N=3, pullback=lower_close, stop=pullback_low | 171 / 71 / 66 | -3.26% / -3.29% / -3.46% | +4.24% / -19.70% / -17.54% | 1.05 / 0.48 / 0.50 | 11.32% / 20.65% / 18.52% | no: tune: median trade after fees is not above 0 (-3.26%) |
| ETH 4h | take_profit_2 | fresh=off, N=3, pullback=either, stop=pullback_low | 188 / 80 / 70 | -3.89% / -3.42% / -3.35% | +3.42% / -20.60% / -14.09% | 1.03 / 0.50 / 0.62 | 14.87% / 21.49% / 15.21% | no: tune: median trade after fees is not above 0 (-3.89%) |
| ETH 4h | take_profit_3 | fresh=off, N=3, pullback=either, stop=pullback_low | 176 / 71 / 65 | -3.89% / -3.58% / -3.40% | +25.65% / -18.05% / -13.82% | 1.24 / 0.52 / 0.62 | 13.73% / 21.01% / 14.97% | no: tune: median trade after fees is not above 0 (-3.89%) |
| ETH 1d | ema_break | fresh=off, N=2, pullback=lower_close, stop=pullback_low | 16 / 11 / 10 | +9.59% / -1.97% / -6.12% | +89.30% / +3.93% / +3.01% | 14.55 / 1.90 / 1.49 | 75.17% / 4.27% / 4.52% | no: prove: median trade after fees is not above 0 (-1.97%) |
| ETH 1d | max_hold_1 | fresh=off, N=1, pullback=either, stop=pullback_low | 91 / 48 / 27 | -1.13% / -1.44% / -2.33% | +3.25% / -12.73% / -6.44% | 1.17 / 0.13 / 0.26 | 6.85% / 12.86% / 6.60% | no: tune: median trade after fees is not above 0 (-1.13%) |
| ETH 1d | max_hold_3 | fresh=off, N=1, pullback=lower_close, stop=atr | 67 / 40 / 25 | +0.80% / -1.62% / -3.07% | +27.90% / -6.94% / -4.57% | 2.60 / 0.53 / 0.58 | 5.27% / 7.60% / 6.46% | no: prove: profit factor 0.53 is not above 1 (does not make money after fees) |
| ETH 1d | max_hold_5 | fresh=off, N=1, pullback=either, stop=atr | 73 / 36 / 25 | +0.14% / -2.68% / -3.70% | +26.44% / -6.36% / -4.16% | 1.90 / 0.59 / 0.69 | 4.36% / 7.56% / 9.27% | no: prove: profit factor 0.59 is not above 1 (does not make money after fees) |
| ETH 1d | take_profit_1.5 | fresh=off, N=2, pullback=lower_close, stop=pullback_low | 38 / 19 / 14 | +13.39% / +6.43% / -6.29% | +28.42% / +6.51% / -2.17% | 3.01 / 1.82 / 0.76 | 2.55% / 2.16% / 4.56% | no: sealed: profit factor 0.76 is not above 1 (does not make money after fees) |
| ETH 1d | take_profit_2 | fresh=off, N=1, pullback=either, stop=atr | 58 / 32 / 20 | +12.63% / -6.67% / -6.63% | +45.42% / -4.15% / -7.12% | 2.62 / 0.78 / 0.49 | 3.35% / 9.67% / 9.13% | no: prove: profit factor 0.78 is not above 1 (does not make money after fees) |
| ETH 1d | take_profit_3 | fresh=off, N=2, pullback=lower_close, stop=pullback_low | 28 / 15 / 13 | +15.09% / -3.14% / -6.18% | +38.30% / +4.71% / -0.45% | 4.63 / 1.64 / 0.94 | 4.28% / 4.18% / 3.91% | no: prove: median trade after fees is not above 0 (-3.14%) |
| XRP 15m | ema_break | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 71 / 39 / 17 | -1.72% / -1.56% / -1.67% | -30.91% / -24.91% / -10.69% | 0.33 / 0.11 / 0.09 | 30.91% / 26.46% / 12.90% | no: tune: profit factor 0.33 is not above 1 (does not make money after fees) |
| XRP 15m | max_hold_1 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 71 / 39 / 17 | -1.28% / -1.29% / -1.39% | -35.88% / -23.83% / -10.28% | 0.00 / 0.01 / 0.00 | 35.88% / 23.83% / 10.28% | no: tune: profit factor 0.00 is not above 1 (does not make money after fees) |
| XRP 15m | max_hold_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 71 / 39 / 17 | -1.32% / -1.33% / -1.51% | -36.20% / -24.17% / -11.40% | 0.01 / 0.03 / 0.00 | 36.20% / 24.17% / 11.40% | no: tune: profit factor 0.01 is not above 1 (does not make money after fees) |
| XRP 15m | max_hold_5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 71 / 39 / 17 | -1.46% / -1.47% / -1.59% | -36.22% / -24.27% / -12.14% | 0.05 / 0.05 / 0.00 | 36.22% / 24.46% / 12.14% | no: tune: profit factor 0.05 is not above 1 (does not make money after fees) |
| XRP 15m | take_profit_1.5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 71 / 39 / 17 | -1.72% / -1.56% / -1.67% | -39.76% / -25.72% / -10.69% | 0.05 / 0.02 / 0.11 | 39.76% / 25.72% / 11.98% | no: tune: profit factor 0.05 is not above 1 (does not make money after fees) |
| XRP 15m | take_profit_2 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 71 / 39 / 17 | -1.72% / -1.56% / -1.67% | -37.89% / -26.79% / -11.16% | 0.11 / 0.03 / 0.07 | 37.89% / 26.79% / 11.98% | no: tune: profit factor 0.11 is not above 1 (does not make money after fees) |
| XRP 15m | take_profit_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 71 / 39 / 17 | -1.72% / -1.56% / -1.67% | -36.90% / -26.47% / -10.61% | 0.13 / 0.05 / 0.14 | 36.90% / 26.47% / 12.02% | no: tune: profit factor 0.13 is not above 1 (does not make money after fees) |
| XRP 1h | ema_break | fresh=on, N=3, pullback=either, stop=pullback_low | 72 / 33 / 39 | -2.19% / -2.31% / -2.20% | -11.60% / -11.47% / -1.77% | 0.69 / 0.47 / 0.94 | 15.93% / 21.64% / 21.81% | no: tune: profit factor 0.69 is not above 1 (does not make money after fees) |
| XRP 1h | max_hold_1 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 26 / 10 / 20 | -1.29% / -1.18% / -1.43% | -11.21% / -4.95% / -9.86% | 0.00 / 0.00 / 0.03 | 11.24% / 4.95% / 9.86% | no: tune: profit factor 0.00 is not above 1 (does not make money after fees) |
| XRP 1h | max_hold_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 26 / 10 / 20 | -1.01% / -1.59% / -1.27% | -10.57% / -5.24% / -8.62% | 0.03 / 0.05 / 0.06 | 10.75% / 5.24% / 9.08% | no: tune: profit factor 0.03 is not above 1 (does not make money after fees) |
| XRP 1h | max_hold_5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 26 / 10 / 20 | -1.65% / -1.62% / -1.17% | -11.50% / -5.60% / -9.31% | 0.16 / 0.00 / 0.03 | 11.68% / 5.60% / 9.55% | no: tune: profit factor 0.16 is not above 1 (does not make money after fees) |
| XRP 1h | take_profit_1.5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 26 / 10 / 20 | -2.25% / -2.23% / -1.86% | -8.46% / -4.75% / -10.06% | 0.40 / 0.15 / 0.10 | 9.18% / 5.15% / 10.69% | no: tune: profit factor 0.40 is not above 1 (does not make money after fees) |
| XRP 1h | take_profit_2 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 26 / 10 / 20 | -2.25% / -2.33% / -1.88% | -7.11% / -5.75% / -10.50% | 0.52 / 0.04 / 0.12 | 8.56% / 6.16% / 11.35% | no: tune: profit factor 0.52 is not above 1 (does not make money after fees) |
| XRP 1h | take_profit_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 26 / 10 / 20 | -2.30% / -2.33% / -1.88% | -6.59% / -5.94% / -11.89% | 0.58 / 0.10 / 0.11 | 8.51% / 6.82% / 11.89% | no: tune: profit factor 0.58 is not above 1 (does not make money after fees) |
| XRP 4h | ema_break | fresh=on, N=1, pullback=dip_ema, stop=pullback_low | 56 / 31 / 54 | -2.84% / -2.70% / -2.54% | +10.03% / +31.15% / -12.54% | 1.26 / 2.44 / 0.69 | 22.43% / 16.48% / 27.50% | no: tune: median trade after fees is not above 0 (-2.84%) |
| XRP 4h | max_hold_1 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 17 / 7 / 19 | -1.90% / -1.46% / -1.21% | -5.25% / -2.31% / -3.04% | 0.02 / 0.02 / 0.46 | 5.25% / 2.31% / 3.04% | no: tune: profit factor 0.02 is not above 1 (does not make money after fees) |
| XRP 4h | max_hold_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 17 / 7 / 19 | -2.99% / +0.00% / -1.34% | -7.18% / -0.23% / -3.47% | 0.07 / 0.87 / 0.45 | 7.18% / 1.86% / 5.55% | no: tune: profit factor 0.07 is not above 1 (does not make money after fees) |
| XRP 4h | max_hold_5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 17 / 7 / 19 | -2.59% / +0.22% / -2.18% | -6.75% / -0.17% / -3.96% | 0.19 / 0.92 / 0.49 | 6.88% / 1.59% / 6.81% | no: tune: profit factor 0.19 is not above 1 (does not make money after fees) |
| XRP 4h | take_profit_1.5 | fresh=on, N=3, pullback=either, stop=pullback_low | 38 / 23 / 38 | -3.45% / +1.62% / -2.70% | -4.86% / +2.61% / -5.28% | 0.74 / 1.29 / 0.72 | 7.66% / 2.73% / 7.99% | no: tune: profit factor 0.74 is not above 1 (does not make money after fees) |
| XRP 4h | take_profit_2 | fresh=on, N=3, pullback=either, stop=pullback_low | 38 / 23 / 38 | -3.88% / -1.66% / -2.88% | -3.46% / -0.00% / -11.31% | 0.83 / 1.00 / 0.48 | 8.17% / 4.21% / 13.39% | no: tune: profit factor 0.83 is not above 1 (does not make money after fees) |
| XRP 4h | take_profit_3 | fresh=on, N=3, pullback=either, stop=pullback_low | 38 / 23 / 38 | -3.88% / -2.74% / -2.88% | -0.25% / -2.35% / -9.63% | 0.99 / 0.82 / 0.58 | 6.52% / 6.45% / 12.64% | no: tune: profit factor 0.99 is not above 1 (does not make money after fees) |
| XRP 1d | ema_break | fresh=on, N=1, pullback=lower_close, stop=atr | 4 / 3 / 2 | +8.37% / -10.16% / -4.40% | +9.44% / -1.29% / -1.25% | 10.44 / 0.35 / 0.00 | 9.80% / 4.92% / 1.57% | no: tune: too few trades: 4 (need 10) |
| XRP 1d | max_hold_1 | fresh=off, N=1, pullback=dip_ema, stop=pullback_low | 15 / 9 / 10 | +0.04% / -1.74% / -0.85% | +1.23% / -0.47% / -1.90% | 1.68 / 0.77 / 0.29 | 1.20% / 1.45% / 1.99% | no: prove: too few trades: 9 (need 10) |
| XRP 1d | max_hold_3 | fresh=off, N=1, pullback=either, stop=atr | 11 / 14 / 9 | +0.14% / +0.80% / -4.37% | +11.10% / +3.37% / -0.39% | 6.68 / 1.80 / 0.91 | 3.27% / 4.20% / 3.59% | no: sealed: too few trades: 9 (need 10) |
| XRP 1d | max_hold_5 | fresh=off, N=1, pullback=dip_ema, stop=pullback_low | 13 / 7 / 9 | +1.12% / -1.77% / -3.39% | +3.10% / +4.38% / -1.46% | 1.84 / 2.71 / 0.68 | 1.83% / 2.17% / 3.06% | no: prove: too few trades: 7 (need 10) |
| XRP 1d | take_profit_1.5 | fresh=off, N=1, pullback=dip_ema, stop=atr | 11 / 7 / 8 | +4.42% / +7.96% / -6.96% | +1.72% / +5.24% / -3.06% | 1.37 / 3.56 / 0.46 | 2.31% / 2.14% / 4.04% | no: prove: too few trades: 7 (need 10) |
| XRP 1d | take_profit_2 | fresh=off, N=1, pullback=either, stop=atr | 12 / 12 / 8 | +6.16% / -7.23% / -5.94% | +5.34% / +1.19% / -1.12% | 2.32 / 1.17 / 0.78 | 2.60% / 4.41% / 4.02% | no: prove: median trade after fees is not above 0 (-7.23%) |
| XRP 1d | take_profit_3 | fresh=on, N=2, pullback=lower_close, stop=pullback_low | 4 / 3 / 3 | +28.90% / -12.49% / -4.71% | +13.00% / +1.41% / +0.53% | 151.07 / 1.70 / 1.31 | 0.93% / 1.60% / 2.07% | no: tune: too few trades: 4 (need 10) |
| SOL 15m | ema_break | fresh=off, N=3, pullback=lower_close, stop=pullback_low | 503 / 270 / 246 | -0.82% / -0.73% / -0.69% | -35.20% / -39.66% / -43.42% | 0.86 / 0.67 / 0.57 | 49.57% / 46.11% / 43.79% | no: tune: profit factor 0.86 is not above 1 (does not make money after fees) |
| SOL 15m | max_hold_1 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 191 / 98 / 107 | -0.26% / -0.32% / -0.28% | -28.19% / -19.51% / -21.00% | 0.26 / 0.13 / 0.11 | 28.19% / 20.12% / 21.00% | no: tune: profit factor 0.26 is not above 1 (does not make money after fees) |
| SOL 15m | max_hold_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 191 / 98 / 107 | -0.26% / -0.29% / -0.24% | -25.54% / -18.25% / -20.68% | 0.46 / 0.29 / 0.22 | 26.49% / 19.45% / 21.40% | no: tune: profit factor 0.46 is not above 1 (does not make money after fees) |
| SOL 15m | max_hold_5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 190 / 98 / 107 | -0.30% / -0.43% / -0.34% | -24.81% / -20.37% / -21.35% | 0.54 / 0.37 / 0.31 | 28.69% / 22.09% / 22.81% | no: tune: profit factor 0.54 is not above 1 (does not make money after fees) |
| SOL 15m | take_profit_1.5 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 191 / 98 / 107 | -0.74% / -0.72% / -0.60% | -27.73% / -20.25% / -23.14% | 0.66 / 0.56 / 0.48 | 30.80% / 22.64% / 26.67% | no: tune: profit factor 0.66 is not above 1 (does not make money after fees) |
| SOL 15m | take_profit_2 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 191 / 98 / 107 | -0.76% / -0.72% / -0.62% | -30.55% / -22.50% / -24.52% | 0.64 / 0.51 / 0.49 | 34.54% / 26.06% / 28.73% | no: tune: profit factor 0.64 is not above 1 (does not make money after fees) |
| SOL 15m | take_profit_3 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 191 / 98 / 107 | -0.77% / -0.72% / -0.67% | -31.85% / -22.65% / -24.24% | 0.64 / 0.51 / 0.50 | 37.69% / 24.83% / 30.49% | no: tune: profit factor 0.64 is not above 1 (does not make money after fees) |
| EUR/USD 1d | ema_break | fresh=off, N=3, pullback=either, stop=atr | 11 / 5 / 9 | -0.72% / -0.99% / -0.92% | +4.42% / -1.93% / -2.31% | 1.76 / 0.38 / 0.57 | 5.12% / 4.39% / 5.54% | no: tune: median trade after fees is not above 0 (-0.72%) |
| EUR/USD 1d | max_hold_1 | fresh=on, N=3, pullback=lower_close, stop=pullback_low | 6 / 2 / 4 | -0.24% / -0.23% / -0.23% | -0.93% / -0.31% / -0.66% | 0.00 / 0.00 / 0.00 | 0.93% / 0.31% / 0.66% | no: tune: too few trades: 6 (need 10) |
| EUR/USD 1d | max_hold_3 | fresh=on, N=3, pullback=dip_ema, stop=pullback_low | 8 / 5 / 5 | -0.11% / -0.14% / -0.12% | -1.40% / -0.51% / -0.35% | 0.18 / 0.21 / 0.60 | 1.64% / 0.58% / 1.32% | no: tune: too few trades: 8 (need 10) |
| EUR/USD 1d | max_hold_5 | fresh=on, N=1, pullback=lower_close, stop=pullback_low | 5 / 2 / 3 | -0.49% / -0.10% / +0.08% | -1.25% / -0.22% / +0.19% | 0.29 / 0.44 / 1.82 | 2.05% / 0.59% / 0.71% | no: tune: too few trades: 5 (need 10) |
| EUR/USD 1d | take_profit_1.5 | fresh=on, N=3, pullback=dip_ema, stop=atr | 8 / 5 / 5 | -0.19% / -0.99% / -0.97% | +0.75% / -2.03% / -2.38% | 1.19 / 0.35 / 0.21 | 2.97% / 3.91% / 4.12% | no: tune: too few trades: 8 (need 10) |
| EUR/USD 1d | take_profit_2 | fresh=on, N=3, pullback=dip_ema, stop=pullback_low | 8 / 5 / 5 | -0.52% / -1.04% / -0.78% | +1.58% / -2.09% / -2.98% | 1.44 / 0.27 / 0.00 | 2.81% / 3.66% / 4.31% | no: tune: too few trades: 8 (need 10) |
| EUR/USD 1d | take_profit_3 | fresh=on, N=3, pullback=dip_ema, stop=atr | 8 / 5 / 5 | -0.45% / -0.99% / -0.97% | +3.34% / -1.93% / -3.54% | 1.83 / 0.38 / 0.00 | 2.97% / 4.39% / 4.49% | no: tune: too few trades: 8 (need 10) |
| NVDA 1d | ema_break | fresh=off, N=1, pullback=either, stop=pullback_low | 25 / 14 / 20 | -2.44% / -2.86% / -3.24% | +23.38% / +49.19% / -7.23% | 2.41 / 5.78 / 0.59 | 9.76% / 9.13% / 11.77% | no: tune: median trade after fees is not above 0 (-2.44%) |
| NVDA 1d | max_hold_1 | fresh=on, N=1, pullback=either, stop=atr | 17 / 9 / 12 | -0.23% / +0.29% / +0.43% | -0.07% / +0.45% / +0.27% | 0.97 / 1.69 / 1.29 | 1.23% / 0.44% / 0.66% | no: tune: profit factor 0.97 is not above 1 (does not make money after fees) |
| NVDA 1d | max_hold_3 | fresh=off, N=3, pullback=dip_ema, stop=atr | 24 / 10 / 11 | +0.28% / +0.57% / +1.11% | +3.07% / +1.05% / +1.05% | 1.50 / 1.47 / 1.26 | 1.53% / 1.68% / 2.73% | PASS all slices |
| NVDA 1d | max_hold_5 | fresh=off, N=2, pullback=either, stop=atr | 55 / 28 / 26 | +0.75% / +0.21% / -1.25% | +2.06% / +9.10% / -3.58% | 1.09 / 2.19 / 0.71 | 5.86% / 2.71% / 6.38% | no: sealed: profit factor 0.71 is not above 1 (does not make money after fees) |
| NVDA 1d | take_profit_1.5 | fresh=off, N=1, pullback=either, stop=pullback_low | 53 / 28 / 28 | -1.58% / +0.41% / -3.10% | +9.58% / +7.17% / -4.70% | 1.34 / 1.52 / 0.76 | 5.27% / 7.01% / 9.81% | no: tune: median trade after fees is not above 0 (-1.58%) |
| NVDA 1d | take_profit_2 | fresh=off, N=1, pullback=either, stop=pullback_low | 48 / 25 / 27 | -1.93% / -1.71% / -3.34% | +12.76% / +11.95% / -7.23% | 1.45 / 1.99 / 0.64 | 7.00% / 7.01% / 9.81% | no: tune: median trade after fees is not above 0 (-1.93%) |
| NVDA 1d | take_profit_3 | fresh=off, N=1, pullback=either, stop=pullback_low | 44 / 23 / 24 | -2.66% / -1.71% / -3.10% | +12.59% / +12.84% / -8.56% | 1.45 / 2.05 / 0.55 | 10.40% / 7.73% / 11.77% | no: tune: median trade after fees is not above 0 (-2.66%) |
| AAPL 1d | ema_break | fresh=on, N=1, pullback=dip_ema, stop=pullback_low | 14 / 7 / 7 | +5.11% / -3.05% / -1.46% | +64.87% / +2.39% / +0.16% | 11.16 / 1.45 / 1.07 | 10.39% / 3.88% / 4.11% | no: prove: too few trades: 7 (need 10) |
| AAPL 1d | max_hold_1 | fresh=off, N=2, pullback=dip_ema, stop=atr | 27 / 10 / 14 | +0.22% / -0.15% / -0.08% | +3.64% / -1.27% / -0.25% | 2.31 / 0.32 / 0.82 | 1.21% / 1.29% / 0.77% | no: prove: profit factor 0.32 is not above 1 (does not make money after fees) |
| AAPL 1d | max_hold_3 | fresh=off, N=2, pullback=dip_ema, stop=atr | 26 / 9 / 13 | +0.83% / -0.83% / +0.21% | +11.05% / -1.07% / +0.60% | 4.16 / 0.64 / 1.23 | 1.65% / 1.75% / 2.00% | no: prove: too few trades: 9 (need 10) |
| AAPL 1d | max_hold_5 | fresh=off, N=1, pullback=dip_ema, stop=atr | 28 / 11 / 16 | +1.76% / +1.25% / +0.66% | +15.92% / +3.09% / +1.19% | 4.11 / 1.97 / 1.28 | 2.39% / 1.36% / 2.34% | PASS all slices |
| AAPL 1d | take_profit_1.5 | fresh=off, N=3, pullback=lower_close, stop=pullback_low | 33 / 10 / 12 | +3.98% / +1.17% / -2.50% | +17.86% / +3.61% / -2.63% | 2.39 / 1.75 / 0.63 | 5.18% / 3.43% / 4.16% | no: sealed: profit factor 0.63 is not above 1 (does not make money after fees) |
| AAPL 1d | take_profit_2 | fresh=off, N=2, pullback=either, stop=atr | 40 / 17 / 23 | +1.00% / -2.15% / -3.03% | +19.61% / +5.24% / -3.09% | 1.93 / 1.54 / 0.80 | 5.78% / 3.48% / 6.64% | no: prove: median trade after fees is not above 0 (-2.15%) |
| AAPL 1d | take_profit_3 | fresh=off, N=3, pullback=lower_close, stop=pullback_low | 27 / 7 / 10 | +0.58% / +1.23% / -2.77% | +28.95% / +4.83% / -3.54% | 3.23 / 3.19 / 0.50 | 5.18% / 3.51% / 5.58% | no: prove: too few trades: 7 (need 10) |
| AMZN 1d | ema_break | fresh=off, N=1, pullback=lower_close, stop=pullback_low | 23 / 13 / 11 | -1.97% / -1.87% / -2.97% | +34.21% / -2.09% / -5.37% | 2.60 / 0.78 / 0.40 | 11.52% / 7.09% / 9.59% | no: tune: median trade after fees is not above 0 (-1.97%) |
| AMZN 1d | max_hold_1 | fresh=on, N=1, pullback=lower_close, stop=atr | 4 / 0 / 0 | -0.00% / n/a / n/a | +0.14% / +0.00% / +0.00% | 1.20 / n/a / n/a | 0.73% / 0.00% / 0.00% | no: tune: too few trades: 4 (need 10) |
| AMZN 1d | max_hold_3 | fresh=off, N=1, pullback=lower_close, stop=pullback_low | 55 / 31 / 21 | +0.48% / -0.84% / -1.03% | +13.36% / -8.53% / -7.80% | 1.89 / 0.33 / 0.37 | 3.98% / 9.71% / 8.95% | no: prove: profit factor 0.33 is not above 1 (does not make money after fees) |
| AMZN 1d | max_hold_5 | fresh=off, N=1, pullback=lower_close, stop=pullback_low | 54 / 24 / 19 | +0.24% / -1.15% / -1.03% | +10.90% / -5.37% / -5.54% | 1.47 / 0.55 / 0.41 | 8.55% / 7.25% / 7.39% | no: prove: profit factor 0.55 is not above 1 (does not make money after fees) |
| AMZN 1d | take_profit_1.5 | fresh=off, N=1, pullback=lower_close, stop=pullback_low | 41 / 18 / 18 | +0.27% / -1.09% / -2.31% | +11.68% / -0.30% / -5.52% | 1.55 / 0.97 / 0.56 | 5.88% / 4.40% / 6.21% | no: prove: profit factor 0.97 is not above 1 (does not make money after fees) |
| AMZN 1d | take_profit_2 | fresh=off, N=2, pullback=either, stop=pullback_low | 28 / 13 / 15 | +0.01% / -3.20% / -3.97% | +15.68% / +1.74% / -3.52% | 2.26 / 1.30 / 0.63 | 4.29% / 3.50% / 6.72% | no: prove: median trade after fees is not above 0 (-3.20%) |
| AMZN 1d | take_profit_3 | fresh=off, N=1, pullback=lower_close, stop=pullback_low | 33 / 17 / 14 | -0.65% / -1.13% / -2.69% | +13.03% / +2.69% / -8.58% | 1.71 / 1.27 / 0.25 | 7.00% / 5.14% / 9.85% | no: tune: median trade after fees is not above 0 (-0.65%) |
| GOOGL 1d | ema_break | fresh=off, N=3, pullback=lower_close, stop=pullback_low | 16 / 9 / 5 | -2.55% / -3.58% / -0.21% | +14.69% / -2.83% / +15.89% | 2.68 / 0.53 / 12.19 | 9.26% / 5.09% / 3.48% | no: tune: median trade after fees is not above 0 (-2.55%) |
| GOOGL 1d | max_hold_1 | fresh=off, N=2, pullback=lower_close, stop=pullback_low | 60 / 24 / 25 | -0.15% / +0.02% / +0.72% | +0.88% / -0.97% / -1.18% | 1.13 / 0.68 / 0.74 | 1.40% / 1.56% / 2.39% | no: tune: median trade after fees is not above 0 (-0.15%) |
| GOOGL 1d | max_hold_3 | fresh=on, N=3, pullback=lower_close, stop=atr | 3 / 4 / 2 | -0.53% / +0.33% / +1.96% | +0.14% / +0.25% / +0.91% | 1.43 / 1.43 / n/a | 0.43% / 0.81% / 0.92% | no: tune: too few trades: 3 (need 10) |
| GOOGL 1d | max_hold_5 | fresh=on, N=3, pullback=lower_close, stop=atr | 3 / 4 / 2 | +1.90% / +0.46% / +3.28% | +3.31% / +0.87% / +1.67% | 8.88 / 2.78 / n/a | 0.79% / 1.06% / 0.81% | no: tune: too few trades: 3 (need 10) |
| GOOGL 1d | take_profit_1.5 | fresh=on, N=3, pullback=lower_close, stop=atr | 3 / 4 / 2 | -1.62% / -3.72% / +1.67% | +1.18% / -0.87% / +1.05% | 1.87 / 0.75 / 4.47 | 2.45% / 4.15% / 1.28% | no: tune: too few trades: 3 (need 10) |
| GOOGL 1d | take_profit_2 | fresh=off, N=1, pullback=either, stop=atr | 51 / 15 / 22 | -2.40% / -2.82% / -3.29% | +7.00% / -2.23% / -2.26% | 1.23 / 0.75 / 0.85 | 5.62% / 7.63% / 4.88% | no: tune: median trade after fees is not above 0 (-2.40%) |
| GOOGL 1d | take_profit_3 | fresh=off, N=3, pullback=lower_close, stop=atr | 29 / 12 / 12 | -2.17% / -3.42% / -2.84% | +9.55% / -2.04% / +6.44% | 1.52 / 0.77 / 1.82 | 8.19% / 6.75% / 4.14% | no: tune: median trade after fees is not above 0 (-2.17%) |
| META 1d | ema_break | fresh=off, N=2, pullback=either, stop=pullback_low | 18 / 6 / 10 | -1.44% / -0.00% / -2.65% | +7.31% / +27.91% / -5.13% | 1.78 / 14.53 / 0.34 | 7.52% / 5.57% / 7.23% | no: tune: median trade after fees is not above 0 (-1.44%) |
| META 1d | max_hold_1 | fresh=on, N=2, pullback=lower_close, stop=pullback_low | 3 / 5 / 3 | +0.52% / +0.01% / +1.39% | +0.77% / -0.69% / +0.36% | n/a / 0.27 / 6.37 | 0.00% / 0.94% / 0.07% | no: tune: too few trades: 3 (need 10) |
| META 1d | max_hold_3 | fresh=off, N=2, pullback=dip_ema, stop=atr | 23 / 7 / 11 | -0.17% / +1.53% / -0.49% | +1.83% / +2.06% / -2.23% | 1.37 / 4.87 / 0.53 | 3.10% / 0.56% / 4.96% | no: tune: median trade after fees is not above 0 (-0.17%) |
| META 1d | max_hold_5 | fresh=off, N=2, pullback=either, stop=pullback_low | 48 / 26 / 21 | +0.38% / +1.11% / -0.21% | +4.07% / +8.07% / -4.82% | 1.28 / 2.85 / 0.61 | 4.42% / 2.11% / 9.47% | no: sealed: profit factor 0.61 is not above 1 (does not make money after fees) |
| META 1d | take_profit_1.5 | fresh=off, N=2, pullback=lower_close, stop=pullback_low | 33 / 17 / 9 | +1.63% / +4.89% / -2.46% | +10.04% / +12.00% / +0.64% | 1.61 / 3.10 / 1.16 | 4.13% / 2.17% / 3.17% | no: sealed: too few trades: 9 (need 10) |
| META 1d | take_profit_2 | fresh=off, N=2, pullback=dip_ema, stop=atr | 21 / 6 / 10 | +4.35% / -0.00% / -3.23% | +12.89% / +2.58% / -2.66% | 2.50 / 2.62 / 0.69 | 3.69% / 2.29% / 8.45% | no: prove: too few trades: 6 (need 10) |
| META 1d | take_profit_3 | fresh=off, N=3, pullback=lower_close, stop=pullback_low | 17 / 11 / 6 | +1.17% / +0.99% / +0.27% | +6.22% / +12.16% / +2.41% | 1.70 / 7.10 / 1.89 | 4.27% / 4.09% / 2.36% | no: sealed: too few trades: 6 (need 10) |
| MSFT 1d | ema_break | fresh=off, N=1, pullback=either, stop=pullback_low | 29 / 10 / 13 | -1.10% / -0.80% / -2.37% | +22.54% / +13.71% / -2.33% | 2.24 / 3.88 / 0.77 | 9.52% / 5.71% / 9.38% | no: tune: median trade after fees is not above 0 (-1.10%) |
| MSFT 1d | max_hold_1 | fresh=on, N=1, pullback=either, stop=pullback_low | 19 / 9 / 6 | -0.00% / -0.56% / -0.61% | +0.17% / -2.04% / -1.24% | 1.04 / 0.00 / 0.17 | 3.42% / 2.04% / 1.24% | no: tune: median trade after fees is not above 0 (-0.00%) |
| MSFT 1d | max_hold_3 | fresh=off, N=1, pullback=either, stop=atr | 89 / 34 / 26 | +0.28% / +0.20% / -1.01% | +6.29% / -1.56% / -6.87% | 1.31 / 0.80 / 0.46 | 3.75% / 4.21% / 7.25% | no: prove: profit factor 0.80 is not above 1 (does not make money after fees) |
| MSFT 1d | max_hold_5 | fresh=off, N=1, pullback=dip_ema, stop=pullback_low | 38 / 14 / 10 | +0.23% / +0.98% / -1.63% | +3.40% / +5.76% / -2.14% | 1.27 / 2.62 / 0.65 | 5.79% / 2.89% / 3.29% | no: sealed: profit factor 0.65 is not above 1 (does not make money after fees) |
| MSFT 1d | take_profit_1.5 | fresh=off, N=2, pullback=dip_ema, stop=atr | 28 / 12 / 7 | +0.35% / +0.88% / -2.53% | +4.53% / +2.94% / +0.03% | 1.35 / 1.65 / 1.01 | 4.51% / 3.69% / 3.33% | no: sealed: too few trades: 7 (need 10) |
| MSFT 1d | take_profit_2 | fresh=off, N=2, pullback=either, stop=pullback_low | 42 / 14 / 13 | -0.68% / +0.28% / -1.89% | +18.38% / +6.23% / +1.41% | 1.85 / 2.13 / 1.17 | 5.23% / 3.45% / 3.96% | no: tune: median trade after fees is not above 0 (-0.68%) |
| MSFT 1d | take_profit_3 | fresh=off, N=2, pullback=lower_close, stop=atr | 35 / 16 / 9 | -2.12% / -2.99% / -0.07% | +24.03% / -2.38% / +2.87% | 2.12 / 0.78 / 1.59 | 6.12% / 4.23% / 3.79% | no: tune: median trade after fees is not above 0 (-2.12%) |
| SPY 1d | ema_break | fresh=on, N=1, pullback=either, stop=pullback_low | 14 / 5 / 12 | +0.46% / -1.79% / -1.39% | +14.09% / +8.48% / -4.13% | 4.23 / 3.80 / 0.40 | 7.59% / 5.02% / 5.20% | no: prove: too few trades: 5 (need 10) |
| SPY 1d | max_hold_1 | fresh=on, N=1, pullback=either, stop=pullback_low | 14 / 5 / 12 | -0.01% / -0.30% / +0.15% | +0.30% / -0.86% / -0.31% | 1.25 / 0.06 / 0.81 | 1.10% / 0.86% / 1.00% | no: tune: median trade after fees is not above 0 (-0.01%) |
| SPY 1d | max_hold_3 | fresh=on, N=1, pullback=either, stop=atr | 14 / 5 / 12 | +0.13% / +0.47% / +0.54% | +1.41% / +0.52% / -0.03% | 2.57 / 2.25 / 0.99 | 0.80% / 0.98% / 1.83% | no: prove: too few trades: 5 (need 10) |
| SPY 1d | max_hold_5 | fresh=off, N=2, pullback=dip_ema, stop=atr | 23 / 10 / 16 | +0.41% / -0.09% / -0.17% | +3.89% / -0.50% / -2.37% | 2.16 / 0.89 / 0.57 | 1.47% / 2.98% / 2.87% | no: prove: profit factor 0.89 is not above 1 (does not make money after fees) |
| SPY 1d | take_profit_1.5 | fresh=on, N=1, pullback=either, stop=atr | 14 / 5 / 12 | +2.14% / -1.79% / -0.98% | +9.82% / +0.05% / -2.65% | 4.11 / 1.02 / 0.57 | 1.71% / 2.60% / 3.45% | no: prove: too few trades: 5 (need 10) |
| SPY 1d | take_profit_2 | fresh=off, N=2, pullback=either, stop=atr | 38 / 18 / 18 | +0.81% / -1.54% / -1.47% | +14.35% / +1.04% / -0.16% | 1.75 / 1.11 / 0.99 | 3.69% / 7.05% / 4.40% | no: prove: median trade after fees is not above 0 (-1.54%) |
| SPY 1d | take_profit_3 | fresh=on, N=1, pullback=either, stop=atr | 14 / 5 / 12 | +1.31% / -1.79% / -0.98% | +10.68% / +0.00% / -3.39% | 3.35 / 1.00 / 0.49 | 2.81% / 4.25% / 5.12% | no: prove: too few trades: 5 (need 10) |

## Cancellations and setup counts

Counts are for the chosen setting of each exit family on the sealed holdout. `cancelled_during` is the owner's invalidation inside the pullback window; `cancelled_after` is a close at/below the EMA after the pullback but before the trigger. `failed` means the N candles did not meet the chosen pullback test.

| Market (TF) | Exit | Setups | Cancelled during | Cancelled after | Pullback failed | Triggered | Trades |
|---|---|---:|---:|---:|---:|---:|---:|
| BTC 15m | ema_break | 335 | 171 | 40 | 79 | 45 | 45 |
| BTC 15m | max_hold_1 | 335 | 171 | 40 | 79 | 45 | 45 |
| BTC 15m | max_hold_3 | 335 | 171 | 40 | 79 | 45 | 45 |
| BTC 15m | max_hold_5 | 335 | 171 | 40 | 79 | 45 | 45 |
| BTC 15m | take_profit_1.5 | 335 | 171 | 40 | 79 | 45 | 45 |
| BTC 15m | take_profit_2 | 335 | 171 | 40 | 79 | 45 | 45 |
| BTC 15m | take_profit_3 | 335 | 171 | 40 | 79 | 45 | 45 |
| BTC 1h | ema_break | 163 | 69 | 20 | 56 | 18 | 18 |
| BTC 1h | max_hold_1 | 163 | 69 | 20 | 56 | 18 | 18 |
| BTC 1h | max_hold_3 | 163 | 69 | 20 | 56 | 18 | 18 |
| BTC 1h | max_hold_5 | 163 | 69 | 20 | 56 | 18 | 18 |
| BTC 1h | take_profit_1.5 | 163 | 69 | 20 | 56 | 18 | 18 |
| BTC 1h | take_profit_2 | 163 | 69 | 20 | 56 | 18 | 18 |
| BTC 1h | take_profit_3 | 163 | 69 | 20 | 56 | 18 | 18 |
| BTC 4h | ema_break | 320 | 125 | 48 | 84 | 63 | 63 |
| BTC 4h | max_hold_1 | 220 | 107 | 29 | 57 | 27 | 27 |
| BTC 4h | max_hold_3 | 220 | 107 | 29 | 57 | 27 | 27 |
| BTC 4h | max_hold_5 | 219 | 106 | 29 | 57 | 27 | 27 |
| BTC 4h | take_profit_1.5 | 364 | 126 | 61 | 98 | 79 | 79 |
| BTC 4h | take_profit_2 | 345 | 124 | 57 | 93 | 71 | 71 |
| BTC 4h | take_profit_3 | 333 | 124 | 52 | 89 | 68 | 68 |
| BTC 1d | ema_break | 44 | 16 | 4 | 10 | 14 | 14 |
| BTC 1d | max_hold_1 | 29 | 13 | 2 | 1 | 13 | 13 |
| BTC 1d | max_hold_3 | 132 | 7 | 21 | 70 | 34 | 34 |
| BTC 1d | max_hold_5 | 94 | 5 | 23 | 33 | 33 | 33 |
| BTC 1d | take_profit_1.5 | 42 | 15 | 8 | 4 | 15 | 15 |
| BTC 1d | take_profit_2 | 38 | 15 | 6 | 3 | 14 | 14 |
| BTC 1d | take_profit_3 | 37 | 15 | 4 | 3 | 15 | 15 |
| ETH 15m | ema_break | 361 | 186 | 43 | 102 | 30 | 30 |
| ETH 15m | max_hold_1 | 361 | 186 | 43 | 102 | 30 | 30 |
| ETH 15m | max_hold_3 | 361 | 186 | 43 | 102 | 30 | 30 |
| ETH 15m | max_hold_5 | 361 | 186 | 43 | 102 | 30 | 30 |
| ETH 15m | take_profit_1.5 | 361 | 186 | 43 | 102 | 30 | 30 |
| ETH 15m | take_profit_2 | 361 | 186 | 43 | 102 | 30 | 30 |
| ETH 15m | take_profit_3 | 361 | 186 | 43 | 102 | 30 | 30 |
| ETH 1h | ema_break | 194 | 93 | 18 | 57 | 26 | 26 |
| ETH 1h | max_hold_1 | 194 | 93 | 18 | 57 | 26 | 26 |
| ETH 1h | max_hold_3 | 194 | 93 | 18 | 57 | 26 | 26 |
| ETH 1h | max_hold_5 | 194 | 93 | 18 | 57 | 26 | 26 |
| ETH 1h | take_profit_1.5 | 194 | 93 | 18 | 57 | 26 | 26 |
| ETH 1h | take_profit_2 | 194 | 93 | 18 | 57 | 26 | 26 |
| ETH 1h | take_profit_3 | 194 | 93 | 18 | 57 | 26 | 26 |
| ETH 4h | ema_break | 293 | 123 | 76 | 19 | 75 | 75 |
| ETH 4h | max_hold_1 | 253 | 130 | 35 | 64 | 24 | 24 |
| ETH 4h | max_hold_3 | 253 | 130 | 35 | 64 | 24 | 24 |
| ETH 4h | max_hold_5 | 461 | 164 | 83 | 129 | 85 | 85 |
| ETH 4h | take_profit_1.5 | 400 | 156 | 69 | 109 | 66 | 66 |
| ETH 4h | take_profit_2 | 311 | 135 | 78 | 28 | 70 | 70 |
| ETH 4h | take_profit_3 | 301 | 134 | 76 | 26 | 65 | 65 |
| ETH 1d | ema_break | 51 | 19 | 8 | 14 | 10 | 10 |
| ETH 1d | max_hold_1 | 102 | 11 | 22 | 42 | 27 | 27 |
| ETH 1d | max_hold_3 | 106 | 17 | 15 | 49 | 25 | 25 |
| ETH 1d | max_hold_5 | 89 | 12 | 18 | 34 | 25 | 25 |
| ETH 1d | take_profit_1.5 | 64 | 19 | 10 | 21 | 14 | 14 |
| ETH 1d | take_profit_2 | 66 | 11 | 14 | 21 | 20 | 20 |
| ETH 1d | take_profit_3 | 58 | 19 | 9 | 17 | 13 | 13 |
| XRP 15m | ema_break | 387 | 206 | 51 | 113 | 17 | 17 |
| XRP 15m | max_hold_1 | 387 | 206 | 51 | 113 | 17 | 17 |
| XRP 15m | max_hold_3 | 387 | 206 | 51 | 113 | 17 | 17 |
| XRP 15m | max_hold_5 | 387 | 206 | 51 | 113 | 17 | 17 |
| XRP 15m | take_profit_1.5 | 387 | 206 | 51 | 113 | 17 | 17 |
| XRP 15m | take_profit_2 | 387 | 206 | 51 | 113 | 17 | 17 |
| XRP 15m | take_profit_3 | 387 | 206 | 51 | 113 | 17 | 17 |
| XRP 1h | ema_break | 197 | 106 | 42 | 10 | 39 | 39 |
| XRP 1h | max_hold_1 | 197 | 106 | 21 | 50 | 20 | 20 |
| XRP 1h | max_hold_3 | 197 | 106 | 21 | 50 | 20 | 20 |
| XRP 1h | max_hold_5 | 197 | 106 | 21 | 50 | 20 | 20 |
| XRP 1h | take_profit_1.5 | 197 | 106 | 21 | 50 | 20 | 20 |
| XRP 1h | take_profit_2 | 197 | 106 | 21 | 50 | 20 | 20 |
| XRP 1h | take_profit_3 | 197 | 106 | 21 | 50 | 20 | 20 |
| XRP 4h | ema_break | 182 | 55 | 55 | 18 | 54 | 54 |
| XRP 4h | max_hold_1 | 182 | 96 | 23 | 44 | 19 | 19 |
| XRP 4h | max_hold_3 | 182 | 96 | 23 | 44 | 19 | 19 |
| XRP 4h | max_hold_5 | 182 | 96 | 23 | 44 | 19 | 19 |
| XRP 4h | take_profit_1.5 | 182 | 96 | 43 | 5 | 38 | 38 |
| XRP 4h | take_profit_2 | 182 | 96 | 43 | 5 | 38 | 38 |
| XRP 4h | take_profit_3 | 182 | 96 | 43 | 5 | 38 | 38 |
| XRP 1d | ema_break | 30 | 5 | 7 | 16 | 2 | 2 |
| XRP 1d | max_hold_1 | 135 | 8 | 23 | 94 | 10 | 10 |
| XRP 1d | max_hold_3 | 55 | 5 | 26 | 15 | 9 | 9 |
| XRP 1d | max_hold_5 | 113 | 7 | 23 | 74 | 9 | 9 |
| XRP 1d | take_profit_1.5 | 115 | 7 | 20 | 80 | 8 | 8 |
| XRP 1d | take_profit_2 | 53 | 5 | 24 | 16 | 8 | 8 |
| XRP 1d | take_profit_3 | 30 | 11 | 7 | 9 | 3 | 3 |
| SOL 15m | ema_break | 1680 | 656 | 260 | 518 | 246 | 246 |
| SOL 15m | max_hold_1 | 1119 | 550 | 111 | 351 | 107 | 107 |
| SOL 15m | max_hold_3 | 1119 | 550 | 111 | 351 | 107 | 107 |
| SOL 15m | max_hold_5 | 1119 | 550 | 111 | 351 | 107 | 107 |
| SOL 15m | take_profit_1.5 | 1119 | 550 | 111 | 351 | 107 | 107 |
| SOL 15m | take_profit_2 | 1119 | 550 | 111 | 351 | 107 | 107 |
| SOL 15m | take_profit_3 | 1119 | 550 | 111 | 351 | 107 | 107 |
| EUR/USD 1d | ema_break | 24 | 7 | 4 | 4 | 9 | 9 |
| EUR/USD 1d | max_hold_1 | 17 | 6 | 2 | 5 | 4 | 4 |
| EUR/USD 1d | max_hold_3 | 17 | 6 | 3 | 3 | 5 | 5 |
| EUR/USD 1d | max_hold_5 | 17 | 4 | 3 | 7 | 3 | 3 |
| EUR/USD 1d | take_profit_1.5 | 17 | 6 | 3 | 3 | 5 | 5 |
| EUR/USD 1d | take_profit_2 | 17 | 6 | 3 | 3 | 5 | 5 |
| EUR/USD 1d | take_profit_3 | 17 | 6 | 3 | 3 | 5 | 5 |
| NVDA 1d | ema_break | 62 | 11 | 16 | 15 | 20 | 20 |
| NVDA 1d | max_hold_1 | 36 | 9 | 11 | 4 | 12 | 12 |
| NVDA 1d | max_hold_3 | 106 | 23 | 13 | 59 | 11 | 11 |
| NVDA 1d | max_hold_5 | 71 | 18 | 15 | 12 | 26 | 26 |
| NVDA 1d | take_profit_1.5 | 80 | 11 | 20 | 21 | 28 | 28 |
| NVDA 1d | take_profit_2 | 78 | 11 | 19 | 21 | 27 | 27 |
| NVDA 1d | take_profit_3 | 73 | 11 | 17 | 21 | 24 | 24 |
| AAPL 1d | ema_break | 23 | 4 | 6 | 5 | 7 | 7 |
| AAPL 1d | max_hold_1 | 169 | 10 | 13 | 131 | 14 | 14 |
| AAPL 1d | max_hold_3 | 159 | 10 | 12 | 123 | 13 | 13 |
| AAPL 1d | max_hold_5 | 288 | 7 | 14 | 250 | 16 | 16 |
| AAPL 1d | take_profit_1.5 | 61 | 10 | 10 | 28 | 12 | 12 |
| AAPL 1d | take_profit_2 | 55 | 7 | 11 | 13 | 23 | 23 |
| AAPL 1d | take_profit_3 | 55 | 10 | 8 | 26 | 10 | 10 |
| AMZN 1d | ema_break | 80 | 13 | 15 | 40 | 11 | 11 |
| AMZN 1d | max_hold_1 | 33 | 11 | 4 | 18 | 0 | 0 |
| AMZN 1d | max_hold_3 | 111 | 13 | 18 | 57 | 22 | 21 |
| AMZN 1d | max_hold_5 | 104 | 15 | 17 | 52 | 19 | 19 |
| AMZN 1d | take_profit_1.5 | 99 | 13 | 18 | 49 | 18 | 18 |
| AMZN 1d | take_profit_2 | 55 | 16 | 10 | 14 | 15 | 15 |
| AMZN 1d | take_profit_3 | 91 | 13 | 16 | 47 | 14 | 14 |
| GOOGL 1d | ema_break | 31 | 11 | 5 | 10 | 5 | 5 |
| GOOGL 1d | max_hold_1 | 74 | 8 | 13 | 28 | 25 | 25 |
| GOOGL 1d | max_hold_3 | 20 | 8 | 3 | 7 | 2 | 2 |
| GOOGL 1d | max_hold_5 | 20 | 8 | 3 | 7 | 2 | 2 |
| GOOGL 1d | take_profit_1.5 | 20 | 8 | 3 | 7 | 2 | 2 |
| GOOGL 1d | take_profit_2 | 61 | 4 | 12 | 23 | 22 | 22 |
| GOOGL 1d | take_profit_3 | 48 | 13 | 7 | 16 | 12 | 12 |
| META 1d | ema_break | 36 | 9 | 7 | 10 | 10 | 10 |
| META 1d | max_hold_1 | 25 | 9 | 3 | 10 | 3 | 3 |
| META 1d | max_hold_3 | 133 | 11 | 13 | 97 | 11 | 11 |
| META 1d | max_hold_5 | 69 | 10 | 13 | 24 | 21 | 21 |
| META 1d | take_profit_1.5 | 59 | 11 | 11 | 28 | 9 | 9 |
| META 1d | take_profit_2 | 91 | 10 | 11 | 60 | 10 | 10 |
| META 1d | take_profit_3 | 48 | 14 | 8 | 20 | 6 | 6 |
| MSFT 1d | ema_break | 41 | 1 | 9 | 18 | 13 | 13 |
| MSFT 1d | max_hold_1 | 16 | 1 | 5 | 4 | 6 | 6 |
| MSFT 1d | max_hold_3 | 78 | 1 | 15 | 36 | 26 | 26 |
| MSFT 1d | max_hold_5 | 204 | 1 | 14 | 179 | 10 | 10 |
| MSFT 1d | take_profit_1.5 | 102 | 7 | 7 | 81 | 7 | 7 |
| MSFT 1d | take_profit_2 | 37 | 6 | 8 | 10 | 13 | 13 |
| MSFT 1d | take_profit_3 | 35 | 6 | 7 | 13 | 9 | 9 |
| SPY 1d | ema_break | 26 | 4 | 6 | 3 | 12 | 12 |
| SPY 1d | max_hold_1 | 26 | 4 | 6 | 3 | 12 | 12 |
| SPY 1d | max_hold_3 | 26 | 4 | 6 | 3 | 12 | 12 |
| SPY 1d | max_hold_5 | 168 | 14 | 12 | 125 | 16 | 16 |
| SPY 1d | take_profit_1.5 | 26 | 4 | 6 | 3 | 12 | 12 |
| SPY 1d | take_profit_2 | 50 | 8 | 12 | 11 | 18 | 18 |
| SPY 1d | take_profit_3 | 26 | 4 | 6 | 3 | 12 | 12 |

## Verdict per series

- **BTC 15m (btc-15m):** no exit passed every slice and the holdout.
  - 3 exit family/families: tune: profit factor 0.00 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.02 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.05 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.07 is not above 1 (does not make money after fees).
- **BTC 1h (btc-1h):** no exit passed every slice and the holdout.
  - 2 exit family/families: tune: profit factor 0.00 is not above 1 (does not make money after fees).
  - 2 exit family/families: tune: profit factor 0.25 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.02 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.33 is not above 1 (does not make money after fees).
- **BTC 4h (btc-4h):** no exit passed every slice and the holdout.
  - 1 exit family/families: tune: median trade after fees is not above 0 (-0.84%).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-1.04%).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-2.46%).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-2.48%).
- **BTC 1d (btc-1d):** no exit passed every slice and the holdout.
  - 1 exit family/families: prove: median trade after fees is not above 0 (-4.53%).
  - 1 exit family/families: prove: profit factor 0.52 is not above 1 (does not make money after fees).
  - 1 exit family/families: prove: profit factor 0.84 is not above 1 (does not make money after fees).
  - 1 exit family/families: prove: too few trades: 7 (need 10).
- **ETH 15m (eth-15m):** no exit passed every slice and the holdout.
  - 2 exit family/families: tune: profit factor 0.00 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.02 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.11 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.17 is not above 1 (does not make money after fees).
- **ETH 1h (eth-1h):** no exit passed every slice and the holdout.
  - 1 exit family/families: tune: profit factor 0.00 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.14 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.24 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.31 is not above 1 (does not make money after fees).
- **ETH 4h (eth-4h):** no exit passed every slice and the holdout.
  - 2 exit family/families: tune: median trade after fees is not above 0 (-3.89%).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-0.50%).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-3.26%).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-3.56%).
- **ETH 1d (eth-1d):** no exit passed every slice and the holdout.
  - 1 exit family/families: prove: median trade after fees is not above 0 (-1.97%).
  - 1 exit family/families: prove: median trade after fees is not above 0 (-3.14%).
  - 1 exit family/families: prove: profit factor 0.53 is not above 1 (does not make money after fees).
  - 1 exit family/families: prove: profit factor 0.59 is not above 1 (does not make money after fees).
- **XRP 15m (xrp-15m):** no exit passed every slice and the holdout.
  - 2 exit family/families: tune: profit factor 0.05 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.00 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.01 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.11 is not above 1 (does not make money after fees).
- **XRP 1h (xrp-1h):** no exit passed every slice and the holdout.
  - 1 exit family/families: tune: profit factor 0.00 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.03 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.16 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.40 is not above 1 (does not make money after fees).
- **XRP 4h (xrp-4h):** no exit passed every slice and the holdout.
  - 1 exit family/families: tune: median trade after fees is not above 0 (-2.84%).
  - 1 exit family/families: tune: profit factor 0.02 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.07 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.19 is not above 1 (does not make money after fees).
- **XRP 1d (xrp-1d):** no exit passed every slice and the holdout (some exits are too thin on sealed: fewer than 10 trades).
  - Sealed holdout has fewer than 10 trades for 6 of 7 exit families; those rows are too thin to judge.
  - 2 exit family/families: prove: too few trades: 7 (need 10).
  - 2 exit family/families: tune: too few trades: 4 (need 10).
  - 1 exit family/families: prove: median trade after fees is not above 0 (-7.23%).
  - 1 exit family/families: prove: too few trades: 9 (need 10).
- **SOL 15m (sol-15m):** no exit passed every slice and the holdout.
  - 2 exit family/families: tune: profit factor 0.64 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.26 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.46 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: profit factor 0.54 is not above 1 (does not make money after fees).
- **EUR/USD 1d (eurusd-1d):** no exit passed every slice and the holdout (some exits are too thin on sealed: fewer than 10 trades).
  - Sealed holdout has fewer than 10 trades for 7 of 7 exit families; those rows are too thin to judge.
  - 4 exit family/families: tune: too few trades: 8 (need 10).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-0.72%).
  - 1 exit family/families: tune: too few trades: 5 (need 10).
  - 1 exit family/families: tune: too few trades: 6 (need 10).
- **NVDA 1d (nvda-1d):** passed on unseen data by exit(s): max_hold_3.
- **AAPL 1d (aapl-1d):** passed on unseen data by exit(s): max_hold_5.
- **AMZN 1d (amzn-1d):** no exit passed every slice and the holdout (some exits are too thin on sealed: fewer than 10 trades).
  - Sealed holdout has fewer than 10 trades for 1 of 7 exit families; those rows are too thin to judge.
  - 1 exit family/families: prove: median trade after fees is not above 0 (-3.20%).
  - 1 exit family/families: prove: profit factor 0.33 is not above 1 (does not make money after fees).
  - 1 exit family/families: prove: profit factor 0.55 is not above 1 (does not make money after fees).
  - 1 exit family/families: prove: profit factor 0.97 is not above 1 (does not make money after fees).
- **GOOGL 1d (googl-1d):** no exit passed every slice and the holdout (some exits are too thin on sealed: fewer than 10 trades).
  - Sealed holdout has fewer than 10 trades for 4 of 7 exit families; those rows are too thin to judge.
  - 3 exit family/families: tune: too few trades: 3 (need 10).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-0.15%).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-2.17%).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-2.40%).
- **META 1d (meta-1d):** no exit passed every slice and the holdout (some exits are too thin on sealed: fewer than 10 trades).
  - Sealed holdout has fewer than 10 trades for 3 of 7 exit families; those rows are too thin to judge.
  - 1 exit family/families: prove: too few trades: 6 (need 10).
  - 1 exit family/families: sealed: profit factor 0.61 is not above 1 (does not make money after fees).
  - 1 exit family/families: sealed: too few trades: 6 (need 10).
  - 1 exit family/families: sealed: too few trades: 9 (need 10).
- **MSFT 1d (msft-1d):** no exit passed every slice and the holdout (some exits are too thin on sealed: fewer than 10 trades).
  - Sealed holdout has fewer than 10 trades for 3 of 7 exit families; those rows are too thin to judge.
  - 1 exit family/families: prove: profit factor 0.80 is not above 1 (does not make money after fees).
  - 1 exit family/families: sealed: profit factor 0.65 is not above 1 (does not make money after fees).
  - 1 exit family/families: sealed: too few trades: 7 (need 10).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-0.00%).
- **SPY 1d (spy-1d):** no exit passed every slice and the holdout.
  - 4 exit family/families: prove: too few trades: 5 (need 10).
  - 1 exit family/families: prove: median trade after fees is not above 0 (-1.54%).
  - 1 exit family/families: prove: profit factor 0.89 is not above 1 (does not make money after fees).
  - 1 exit family/families: tune: median trade after fees is not above 0 (-0.01%).

## Baseline details

Buy and hold and the existing trend-breakout rule use the same slices, fees and slippage. Trend-breakout uses each instrument's page default settings.

| Market (TF) | Baseline | Trades (t/p/s) | Median (t/p/s) | Return (t/p/s) | PF (t/p/s) | DD (t/p/s) |
|---|---|---|---|---|---|---|
| BTC 15m | Buy & hold | 0 / 0 / 0 | n/a | -32.84% / +39.67% / -43.48% | n/a | n/a |
| BTC 15m | Trend breakout | 85 / 45 / 33 | -1.65% / -1.48% / -1.59% | -40.87% / -13.10% / -18.77% | 0.12 / 0.54 / 0.08 | 41.12% / 16.05% / 19.12% |
| BTC 1h | Buy & hold | 0 / 0 / 0 | n/a | -8.17% / -32.84% / -20.08% | n/a | n/a |
| BTC 1h | Trend breakout | 52 / 20 / 21 | -2.31% / -2.56% / -2.50% | -22.59% / -12.66% / -4.52% | 0.28 / 0.02 / 0.73 | 24.13% / 13.71% / 11.69% |
| BTC 4h | Buy & hold | 0 / 0 / 0 | n/a | +8662.47% / +33.98% / -25.12% | n/a | n/a |
| BTC 4h | Trend breakout | 50 / 32 / 32 | -2.44% / -4.08% / -3.39% | +132.73% / +13.61% / -6.30% | 4.34 / 1.64 / 0.69 | 13.20% / 9.94% / 12.42% |
| BTC 1d | Buy & hold | 0 / 0 / 0 | n/a | +8662.47% / +38.79% / -23.43% | n/a | n/a |
| BTC 1d | Trend breakout | 10 / 5 / 3 | +10.24% / -5.33% / +2.16% | +61.47% / +2.20% / +3.14% | 10.89 / 1.85 / 4.02 | 11.42% / 4.05% / 2.39% |
| ETH 15m | Buy & hold | 0 / 0 / 0 | n/a | -46.62% / +69.31% / -44.11% | n/a | n/a |
| ETH 15m | Trend breakout | 83 / 48 / 35 | -1.88% / -1.59% / -1.93% | -39.89% / -10.16% / -21.92% | 0.18 / 0.68 / 0.06 | 40.02% / 15.35% / 21.92% |
| ETH 1h | Buy & hold | 0 / 0 / 0 | n/a | -13.79% / -46.62% / -4.20% | n/a | n/a |
| ETH 1h | Trend breakout | 45 / 20 / 21 | -3.10% / -3.35% / -3.13% | -10.57% / -11.78% / -3.11% | 0.64 / 0.13 / 0.80 | 17.63% / 14.19% / 13.00% |
| ETH 4h | Buy & hold | 0 / 0 / 0 | n/a | +23887.62% / -10.11% / -50.47% | n/a | n/a |
| ETH 4h | Trend breakout | 49 / 27 / 29 | -1.41% / -4.63% / -4.89% | +174.17% / +11.85% / +3.96% | 4.86 / 1.73 / 1.22 | 10.88% / 7.25% / 8.25% |
| ETH 1d | Buy & hold | 0 / 0 / 0 | n/a | +23887.62% / -7.93% / -49.27% | n/a | n/a |
| ETH 1d | Trend breakout | 9 / 6 / 5 | +15.88% / -5.49% / -13.87% | +29.38% / +0.88% / -1.88% | 8.25 / 1.35 / 0.52 | 67.59% / 4.29% / 3.45% |
| XRP 15m | Buy & hold | 0 / 0 / 0 | n/a | -44.21% / +46.31% / -52.30% | n/a | n/a |
| XRP 15m | Trend breakout | 73 / 43 / 33 | -1.92% / -1.71% / -2.03% | -28.29% / +3.36% / -19.46% | 0.38 / 1.12 / 0.07 | 36.04% / 18.75% / 20.97% |
| XRP 1h | Buy & hold | 0 / 0 / 0 | n/a | -14.42% / -44.21% / -29.33% | n/a | n/a |
| XRP 1h | Trend breakout | 41 / 15 / 15 | -3.62% / -2.67% / -3.32% | -3.49% / -3.96% / +6.53% | 0.88 / 0.58 / 1.52 | 14.91% / 12.52% / 15.36% |
| XRP 4h | Buy & hold | 0 / 0 / 0 | n/a | -11.66% / +177.83% / -70.54% | n/a | n/a |
| XRP 4h | Trend breakout | 21 / 18 / 17 | -5.61% / -5.69% / -4.79% | +11.51% / +31.77% / -4.19% | 1.82 / 3.51 / 0.60 | 11.81% / 13.08% / 9.62% |
| XRP 1d | Buy & hold | 0 / 0 / 0 | n/a | -11.66% / +211.33% / -70.38% | n/a | n/a |
| XRP 1d | Trend breakout | 2 / 3 / 2 | -5.22% / -21.64% / -4.49% | -0.50% / +13.85% / -0.25% | 0.50 / 8.68 / 0.75 | 7.10% / 4.94% / 2.39% |
| SOL 15m | Buy & hold | 0 / 0 / 0 | n/a | +146.24% / -37.77% / -35.13% | n/a | n/a |
| SOL 15m | Trend breakout | 270 / 152 / 140 | -1.26% / -1.19% / -1.12% | +4.15% / -27.51% / -25.89% | 1.03 / 0.67 / 0.66 | 25.73% / 34.69% / 26.06% |
| EUR/USD 1d | Buy & hold | 0 / 0 / 0 | n/a | +8.51% / -5.57% / -0.57% | n/a | n/a |
| EUR/USD 1d | Trend breakout | 5 / 3 / 3 | +0.01% / -2.38% / -1.97% | +0.25% / -1.69% / -1.33% | 1.18 / 0.15 / 0.28 | 2.93% / 2.82% / 1.55% |
| NVDA 1d | Buy & hold | 0 / 0 / 0 | n/a | +976.65% / +313.19% / +13.22% | n/a | n/a |
| NVDA 1d | Trend breakout | 17 / 8 / 10 | -1.52% / -8.30% / -3.69% | +10.94% / +14.76% / -1.18% | 2.65 / 4.10 / 0.71 | 4.79% / 4.46% / 3.78% |
| AAPL 1d | Buy & hold | 0 / 0 / 0 | n/a | +513.74% / +17.09% / +61.54% | n/a | n/a |
| AAPL 1d | Trend breakout | 17 / 6 / 10 | +0.58% / -1.81% / -2.38% | +19.15% / +1.62% / +0.02% | 5.26 / 1.73 / 1.01 | 5.37% / 2.45% / 3.57% |
| AMZN 1d | Buy & hold | 0 / 0 / 0 | n/a | +340.53% / +13.61% / +41.28% | n/a | n/a |
| AMZN 1d | Trend breakout | 18 / 7 / 10 | -3.44% / +0.65% / -3.44% | +6.83% / +3.39% / -1.86% | 1.73 / 2.54 / 0.63 | 4.75% / 3.07% / 5.27% |
| GOOGL 1d | Buy & hold | 0 / 0 / 0 | n/a | +264.32% / +23.89% / +55.65% | n/a | n/a |
| GOOGL 1d | Trend breakout | 16 / 9 / 6 | -2.43% / -4.21% / -2.65% | +6.98% / -0.31% / +6.76% | 2.21 / 0.94 / 3.25 | 3.62% / 4.67% / 3.17% |
| META 1d | Buy & hold | 0 / 0 / 0 | n/a | +193.44% / +46.24% / +42.67% | n/a | n/a |
| META 1d | Trend breakout | 16 / 6 / 10 | -1.91% / -2.16% / -4.05% | -0.71% / +16.36% / -3.23% | 0.88 / 11.24 / 0.29 | 5.66% / 3.22% / 3.29% |
| MSFT 1d | Buy & hold | 0 / 0 / 0 | n/a | +441.87% / +30.42% / +2.70% | n/a | n/a |
| MSFT 1d | Trend breakout | 19 / 7 / 9 | -0.37% / -1.32% / -4.15% | +7.67% / +4.36% / -2.86% | 2.45 / 3.57 / 0.43 | 4.97% / 2.26% / 3.48% |
| SPY 1d | Buy & hold | 0 / 0 / 0 | n/a | +111.98% / +13.61% / +34.63% | n/a | n/a |
| SPY 1d | Trend breakout | 18 / 6 / 10 | -0.08% / +1.60% / -1.74% | +6.02% / +4.58% / +0.13% | 2.35 / 3.84 / 1.03 | 4.55% / 2.77% / 2.54% |

## Honest limits and fields the engine does not support yet

- The existing backtest engine (`docs/backtest-engine.js` / `bt_engine.py`) and the live bot config do not support this rule. It has no schema field for `fresh_breakout`, `pullback_n`, `pullback_test`, `dip_atr`, `stop_mode=pullback_low`, `max_hold` or the `exit_mode` choices. This study uses a standalone research simulator (`tools/fifty_ema_breakout.py`) that follows the same fills, fees, slippage and sizing rules.
- The rule is long only. Shorts and leverage were not tested.
- Daily files have few trades. A block with fewer than 10 trades is reported as too thin, not as a pass. A positive return on a few trades is not proof of an edge.
- The grid used one EMA length (50), one ATR length (14), 1.5 x ATR stop and 0.5 x ATR dip threshold, as requested. Other values could change the result.
- Sealed was opened once for the chosen setting of each exit family after tune and prove selection; the grid itself was chosen on tune only. No setting was selected using sealed data.
- Costs are charged on every fill. Buy and hold pays one buy and one sell at the same fee and slippage. No live bot or paper test was changed.

