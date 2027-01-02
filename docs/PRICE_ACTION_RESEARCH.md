# Price Action Research

> **Note (2027-01-02):** This document keeps the original runs and the old gate as history. The pass test used from now on is Gate V2 in `docs/GATE_V2.md`; fresh old-vs-new verdicts and the full grid are in `docs/GATE_V2_RESULTS.md`. In particular, the negative median no longer decides the pass for trend and price-action rules.

Date: 2027-01-02
Status: research only. No live bot, profile or allocation was changed.

## Scope, data and method

The question was whether the shape of price itself gives a tradable edge after honest costs, and whether that edge keeps working on unseen data.

**Data used**

- Binance spot USDT 15m candles already cached in `data/research_intraday/` for BTC, ETH, SOL, XRP, BNB, DOGE and ADA, from 2021-01-01 00:00 to 2026-11-30 23:45 UTC. They were aggregated without gaps into 1h, 4h and 1d candles for every coin.
- 15m quick check on BTC and ETH only.
- Cached stock daily OHLC in `data/backtest/` for AAPL, AMZN, GOOGL, META, MSFT, NVDA and SPY. Their cached volume is all zero, so stock tests are long-only and the volume rules were skipped for stocks. Same dates were used.
- No new data was downloaded. No live code was touched.

**Splits (never choose settings on the unseen block)**

| Block | Dates (UTC) | Use |
|---|---|---|
| Tune | 2021-01-01 to 2023-12-17 | Choose settings for each family |
| Prove | 2023-12-17 to 2025-06-09 | First check with chosen settings |
| Sealed | 2025-06-09 to 2026-11-30 | Unseen final gate |

For each family, the listed candidate settings were run on the tune block only across the seven coins and 1h/4h/1d. The winner was picked by: pass tune gate first, then higher profit factor, then higher net return, then higher median trade, then lower drawdown. That single chosen setting was then run unchanged on prove and sealed. The volume family kept the original 55/20/1.5 setting from `docs/VOLUME_SIGNAL.md`; "with volume", "without volume" and "with retest" are separate rule variants, not tuned settings.

**Execution and costs**

- Binance spot taker fee 0.10% on entry and 0.10% on exit.
- Measured slippage from `config.SLIPPAGE_BY_SYMBOL_BPS`: BTC/USD 0.30 bps, ETH/USD 0.75 bps, XRP/USD 1.55 bps, SOL/USD 1.32 bps. BNB, DOGE, ADA and the stock proxy use the default 1.55 bps.
- Signals are evaluated only on a closed bar. Entry and rule-based exits fill at the next bar's open. A stop fills inside the bar when the bar range reaches it; a gap through the stop fills at that bar's open. There is no lookahead.
- 1x maximum notional. Each trade risks 1% of current equity at the stop, including entry and exit fees in the size calculation. Long and short are tested for price families 1-5 on crypto (paper short pays 0.03%/day borrow, no funding); the volume family is long-only as in the live spot model. Stocks are long-only.
- Each symbol-timeframe starts with its own $10,000 wallet. Trades are pooled across symbols. "Net return" is the average return of those symbol-timeframe wallets. "Worst drawdown" is the worst single-wallet peak-to-trough drawdown in the block. "Trades/year" is pooled trades per calendar year; for a by-timeframe row divide by 7 for the rate per coin.
- Pass gate on the sealed unseen block, unchanged: **at least 10 trades, profit factor > 1, total net return > 0, and median trade > 0.**

## Exact rule definitions

All indicators use closed bars only. ATR is 14-bar average true range. A confirmed n-bar pivot high is a bar whose high is strictly higher than the n bars before it and the n bars after it; it becomes known n bars later. Pivot lows mirror that. "Prior day high/low" means the completed previous UTC day; "prior week high/low" means the completed previous Monday-to-Sunday UTC week.

### 1. Market structure

- **Swings:** n-bar pivot highs and lows (n = 3 or 5; chosen setting 5).
- **Structure:** higher high + higher low means the newest confirmed swing high is above the previous swing high and the newest confirmed swing low is above the previous swing low. Lower high + lower low is the mirror.
- **Break and entry:** long when a bar closes above the last confirmed swing high and, when the filter is on, structure is higher-high/higher-low. Short when a bar closes below the last confirmed swing low and structure is lower-high/lower-low. Entry fills at the next open.
- **Stop:** long stop at the last confirmed swing low minus 0.25 ATR(14); short stop at the last confirmed swing high plus 0.25 ATR(14).
- **Exit:** long exits when a bar closes below the last confirmed swing low; short exits when a bar closes above the last confirmed swing high. Exit fills at the next open.
- **Chosen setting:** 5-bar pivot with the HH/HL/LH/LL filter (a break without the structure filter was also tuned and lost on tune).

### 2. Support and resistance

Levels are confirmed 3-bar swing highs/lows no older than the level life (100 or 200 bars; chosen 100), plus prior completed day high/low and prior completed week high/low. The nearest active level below the prior close is support; the nearest active level above the prior close is resistance.

**2a. Rejection at the level**

- Long: support level where the bar's low trades below the level and its close is back above the level. Short: resistance level where the high trades above the level and the close is back below it.
- Entry next open. Stop below the rejection candle's low minus 0.25 ATR(14) for longs; above its high plus 0.25 ATR(14) for shorts.
- Exit when a bar closes back through the level against the trade (long: close below support; short: close above resistance) at the next open.
- **Chosen setting:** 3-bar pivots, 100-bar level life.

**2b. Breakout with a retest that holds**

- A close above resistance (or below support) starts a retest window of 3 or 5 bars (chosen 3).
- Long retest: a bar in the window comes down to within 0.25 ATR(14) above the broken resistance, holds by closing above it, and does not dip more than 1 ATR(14) below it. Short retest mirrors this at broken support.
- Entry next open after the retest bar. Stop below the retest low minus 0.25 ATR(14) for longs, or above the retest high plus 0.25 ATR(14) for shorts.
- Exit when a bar closes back through the broken level at the next open.

### 3. Compression and expansion

**3a. Inside bar**

- Inside bar: a bar whose high is no higher than the previous bar's high and whose low is no lower than the previous bar's low.
- Long breakout: the next bar closes above the inside bar's high. Short breakout: it closes below the inside bar's low. Entry next open.
- Stop at the other side of the inside bar plus/minus 0.25 ATR(14). Exit when a bar closes back inside the inside-bar boundary (long: close below the inside high; short: close above the inside low) at the next open.

**3b. Narrow range after a strong move**

- Strong move: absolute change from the close 13 bars back to the close 10 bars back is greater than 2 or 3 ATR(14) (chosen 2).
- Compression: the next 3 bars together have a high-low range below 2 ATR(14), and each of those 3 bars has true range below 0.75 ATR(14).
- Breakout: the bar after those 3 closes above the 3-bar range high (long) or below the range low (short). Entry next open; stop at the opposite side of the 3-bar range plus/minus 0.25 ATR(14).
- Exit when a bar closes back inside the 3-bar range boundary at the next open.

### 4. False breakouts (sweeps)

- Use the last confirmed swing high/low from n-bar pivots (n = 3 or 5; chosen 5).
- Long: a bar's low trades below the last swing low, then closes back above it. Short: a bar's high trades above the last swing high, then closes back below it. Entry next open.
- Stop below the sweep low minus 0.25 ATR(14) for longs; above the sweep high plus 0.25 ATR(14) for shorts.
- Exit when structure breaks the other way: long exits when a bar closes above the last confirmed swing high; short exits when a bar closes below the last confirmed swing low. Exit next open.

### 5. Candle patterns at a significant level

No pattern counts without location. Location is an active confirmed 3-bar swing level no older than 200 bars, or a prior completed day/week high/low. For a bullish pattern, the pattern low must be at the support level or at most 0.5 ATR(14) above it, and the close must be above the level. For a bearish pattern, the high must be at the resistance level or at most 0.5 ATR(14) below it, and the close must be below it. Trend filter: longs need close above the 20- or 50-bar SMA (chosen 20); shorts need close below it.

- **5a. Engulfing:** prior bar bearish, current bar bullish, current body at least as large as the prior body, current close at or above the prior open, current open at or below the prior close. Bearish mirror.
- **5b. Pin bar / long wick:** for a bullish pin, lower wick (min(open, close) minus low) is at least 2 times the body and at least 60% of the whole range, with the close in the top third of the range. Bearish pin mirrors this with the upper wick and close in the bottom third.
- **5c. Two-candle reversal:** prior bar bearish and current bar bullish, with current low below prior low and current close above prior close. Bearish mirror: prior bullish, current bearish, current high above prior high, current close below prior close.
- Entry next open. Stop beyond the pattern low minus 0.25 ATR(14) for longs, or beyond the pattern high plus 0.25 ATR(14) for shorts.
- Exit when a bar closes below the 20-bar SMA for longs (above it for shorts) at the next open.

### 6. Volume breakout model

The original model from `docs/VOLUME_SIGNAL.md` is long-only daily:

- **6a. Volume breakout:** close above the highest high of the prior 55 bars, and the signal bar's volume above 1.5 times the average volume of the last 20 bars (including the signal bar, matching `rules.evaluate_volume_entry`). Entry next open. Stop 1.5 ATR(14) below the signal close. Exit when a bar closes below the 20-bar SMA at the next open. Same 55/20/1.5 bar counts are applied to 1h, 4h and 1d without rescaling.
- **6b. Breakout without volume:** same 55-bar high, stop and exit, but no volume condition. Long only.
- **6c. Volume breakout with retest:** after a 6a signal, wait up to 5 bars for a pullback that comes within 0.25 ATR(14) of the broken 55-bar high, holds above it with a close, and does not dip more than 1 ATR(14) below it. Entry next open. Stop 1.5 ATR(14) below the retest low. Exit close below the 20-bar SMA next open. Long only.

## Results

### Crypto: family summary (chosen settings)

The requested columns below are on the tune block (the block used to pick settings). The unseen column shows the prove block and then the sealed gate. All numbers are after 0.10%/0.10% fees, measured slippage and 1% risk sizing.

| Family / rule (chosen setting) | Trades/yr | Win % | Avg win / Avg loss | PF | Net return after fees | Worst DD | Unseen result: prove → sealed | Gate |
|---|---:|---:|---:|---:|---:|---:|---|---|
| 1. Market structure | 36.29 | 30.3% | $177 / -$69 (2.56x) | 1.11 | +5.81% | 36.09% | Prove: PF 0.96, -1.10%, n=1183; Sealed: PF 1.02, +0.61%, n=1146, median $-42.63 | FAIL (median<=0) |
| 2a. Support/resistance rejection | 7.39 | 4.4% | $7,513 / -$65 (115.11x) | 5.24 | +57.91% | 92.46% | Prove: PF 1.56, +13.77%, n=860; Sealed: PF 0.50, -11.77%, n=781, median $-63.61 | FAIL (PF<=1, return<=0, median<=0) |
| 2b. Support/resistance breakout + retest | 8.95 | 3.2% | $14,771 / -$68 (218.44x) | 7.31 | +109.28% | 94.56% | Prove: PF 1.30, +8.86%, n=1029; Sealed: PF 0.53, -8.86%, n=610, median $-66.14 | FAIL (PF<=1, return<=0, median<=0) |
| 3a. Inside bar compression | 3.54 | 9.1% | $9,020 / -$96 (93.98x) | 9.40 | +76.77% | 93.65% | Prove: PF 1.58, +10.69%, n=523; Sealed: PF 0.49, -8.10%, n=406, median $-88.49 | FAIL (PF<=1, return<=0, median<=0) |
| 3b. Narrow range after strong move | 3.59 | 6.7% | $4,365 / -$98 (44.36x) | 3.20 | +21.43% | 89.40% | Prove: PF 1.69, +7.16%, n=256; Sealed: PF 0.58, -4.85%, n=274, median $-92.71 | FAIL (PF<=1, return<=0, median<=0) |
| 4. False breakout (sweep) | 130.68 | 27.6% | $167 / -$72 (2.32x) | 0.89 | -23.21% | 80.03% | Prove: PF 0.72, -27.16%, n=4389; Sealed: PF 0.76, -24.00%, n=4596, median $-44.40 | FAIL (PF<=1, return<=0, median<=0) |
| 5a. Engulfing at a level | 143.62 | 22.1% | $173 / -$53 (3.25x) | 0.92 | -14.22% | 89.22% | Prove: PF 0.85, -12.86%, n=4415; Sealed: PF 0.86, -12.68%, n=4459, median $-38.50 | FAIL (PF<=1, return<=0, median<=0) |
| 5b. Pin bar at a level | 82.61 | 19.8% | $202 / -$56 (3.58x) | 0.88 | -12.83% | 87.05% | Prove: PF 0.82, -10.19%, n=2521; Sealed: PF 0.77, -12.23%, n=2517, median $-41.29 | FAIL (PF<=1, return<=0, median<=0) |
| 5c. Two-candle reversal at a level | 137.58 | 20.9% | $195 / -$55 (3.58x) | 0.95 | -8.97% | 89.50% | Prove: PF 0.79, -16.45%, n=4162; Sealed: PF 0.77, -18.26%, n=3990, median $-37.40 | FAIL (PF<=1, return<=0, median<=0) |
| 6a. Volume breakout (55-bar high, volume > 1.5 x 20-bar avg, long only) | 33.29 | 30.3% | $288 / -$98 (2.95x) | 1.28 | +18.74% | 53.02% | Prove: PF 1.34, +11.26%, n=1112; Sealed: PF 1.12, +3.46%, n=1016, median $-75.42 | FAIL (median<=0) |
| 6b. Breakout without volume (55-bar high, long) | 38.19 | 29.6% | $276 / -$95 (2.89x) | 1.22 | +16.41% | 54.24% | Prove: PF 1.30, +10.72%, n=1254; Sealed: PF 1.07, +2.28%, n=1144, median $-72.23 | FAIL (median<=0) |
| 6c. Volume breakout + retest within 5 bars (long) | 23.44 | 33.1% | $163 / -$67 (2.42x) | 1.20 | +6.20% | 29.13% | Prove: PF 1.47, +7.50%, n=797; Sealed: PF 0.97, -0.48%, n=737, median $-43.67 | FAIL (PF<=1, return<=0, median<=0) |

### Crypto: sealed unseen results by timeframe

All columns are on the sealed block only. Trades/year is pooled across the seven coins; divide by seven for the per-coin rate. Every row fails the gate; the failing condition is shown.

| Family / rule | TF | Trades/yr | Win % | Avg win / Avg loss | PF | Net return after fees | Worst DD | Unseen result |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 1. Market structure | 1h | 86.61 | 30.9% | $157 / -$69 (2.28x) | 1.02 | +1.24% | 23.97% | FAIL (median<=0), median $-43.87 |
| 1. Market structure | 4h | 20.49 | 31.1% | $143 / -$64 (2.24x) | 1.01 | +0.18% | 11.39% | FAIL (median<=0), median $-40.64 |
| 1. Market structure | 1d | 3.67 | 44.7% | $108 / -$73 (1.48x) | 1.20 | +0.43% | 4.52% | FAIL (median<=0), median $-19.66 |
| 2a. Support/resistance rejection | 1h | 46.98 | 1.4% | $1,233 / -$59 (20.87x) | 0.30 | -28.10% | 67.92% | FAIL (PF<=1, return<=0, median<=0), median $-57.44 |
| 2a. Support/resistance rejection | 4h | 21.36 | 3.2% | $1,741 / -$73 (23.99x) | 0.79 | -4.78% | 50.81% | FAIL (PF<=1, return<=0, median<=0), median $-76.33 |
| 2a. Support/resistance rejection | 1d | 7.15 | 9.5% | $586 / -$87 (6.77x) | 0.71 | -2.43% | 28.51% | FAIL (PF<=1, return<=0, median<=0), median $-94.69 |
| 2b. Support/resistance breakout + retest | 1h | 36.54 | 1.9% | $2,231 / -$59 (37.53x) | 0.71 | -9.19% | 73.97% | FAIL (PF<=1, return<=0, median<=0), median $-56.85 |
| 2b. Support/resistance breakout + retest | 4h | 15.85 | 4.3% | $455 / -$78 (5.86x) | 0.26 | -12.85% | 49.26% | FAIL (PF<=1, return<=0, median<=0), median $-79.68 |
| 2b. Support/resistance breakout + retest | 1d | 6.57 | 8.8% | $346 / -$85 (4.08x) | 0.40 | -4.54% | 33.75% | FAIL (PF<=1, return<=0, median<=0), median $-92.51 |
| 3a. Inside bar compression | 1h | 23.87 | 2.8% | $1,124 / -$81 (13.80x) | 0.40 | -16.69% | 58.83% | FAIL (PF<=1, return<=0, median<=0), median $-83.13 |
| 3a. Inside bar compression | 4h | 9.09 | 7.5% | $841 / -$95 (8.83x) | 0.71 | -3.43% | 61.62% | FAIL (PF<=1, return<=0, median<=0), median $-94.14 |
| 3a. Inside bar compression | 1d | 6.28 | 7.7% | $571 / -$96 (5.93x) | 0.49 | -4.18% | 36.62% | FAIL (PF<=1, return<=0, median<=0), median $-97.01 |
| 3b. Narrow range after strong move | 1h | 17.59 | 3.9% | $1,322 / -$88 (15.05x) | 0.60 | -8.74% | 57.96% | FAIL (PF<=1, return<=0, median<=0), median $-88.35 |
| 3b. Narrow range after strong move | 4h | 7.25 | 6.7% | $893 / -$101 (8.88x) | 0.63 | -3.68% | 45.23% | FAIL (PF<=1, return<=0, median<=0), median $-96.05 |
| 3b. Narrow range after strong move | 1d | 1.64 | 5.9% | $178 / -$105 (1.70x) | 0.11 | -2.14% | 6.23% | FAIL (PF<=1, return<=0, median<=0), median $-100.47 |
| 4. False breakout (sweep) | 1h | 344.78 | 26.8% | $99 / -$53 (1.87x) | 0.68 | -62.66% | 73.04% | FAIL (PF<=1, return<=0, median<=0), median $-41.24 |
| 4. False breakout (sweep) | 4h | 84.96 | 27.2% | $219 / -$93 (2.36x) | 0.88 | -9.97% | 43.49% | FAIL (PF<=1, return<=0, median<=0), median $-90.01 |
| 4. False breakout (sweep) | 1d | 14.50 | 28.7% | $263 / -$102 (2.59x) | 1.04 | +0.62% | 10.29% | FAIL (median<=0), median $-98.22 |
| 5a. Engulfing at a level | 1h | 330.19 | 21.7% | $127 / -$47 (2.67x) | 0.74 | -46.94% | 63.66% | FAIL (PF<=1, return<=0, median<=0), median $-35.12 |
| 5a. Engulfing at a level | 4h | 84.09 | 23.9% | $247 / -$74 (3.32x) | 1.04 | +3.04% | 32.99% | FAIL (median<=0), median $-57.90 |
| 5a. Engulfing at a level | 1d | 16.72 | 28.9% | $263 / -$74 (3.58x) | 1.45 | +5.87% | 12.22% | FAIL (median<=0), median $-45.74 |
| 5b. Pin bar at a level | 1h | 187.90 | 18.1% | $130 / -$49 (2.67x) | 0.59 | -45.36% | 56.54% | FAIL (PF<=1, return<=0, median<=0), median $-38.77 |
| 5b. Pin bar at a level | 4h | 46.59 | 22.0% | $277 / -$78 (3.57x) | 1.01 | +0.29% | 26.95% | FAIL (median<=0), median $-68.80 |
| 5b. Pin bar at a level | 1d | 8.80 | 33.0% | $345 / -$73 (4.69x) | 2.31 | +8.37% | 9.60% | FAIL (median<=0), median $-44.13 |
| 5c. Two-candle reversal at a level | 1h | 294.81 | 20.3% | $135 / -$47 (2.89x) | 0.73 | -43.13% | 67.13% | FAIL (PF<=1, return<=0, median<=0), median $-34.06 |
| 5c. Two-candle reversal at a level | 4h | 79.84 | 21.2% | $185 / -$68 (2.71x) | 0.73 | -17.28% | 34.82% | FAIL (PF<=1, return<=0, median<=0), median $-58.48 |
| 5c. Two-candle reversal at a level | 1d | 11.02 | 30.7% | $277 / -$73 (3.81x) | 1.69 | +5.63% | 13.91% | FAIL (median<=0), median $-45.25 |
| 6a. Volume breakout (55-bar high, volume > 1.5 x 20-bar avg, long only) | 1h | 76.55 | 26.5% | $229 / -$79 (2.89x) | 1.04 | +2.89% | 38.13% | FAIL (median<=0), median $-71.83 |
| 6a. Volume breakout (55-bar high, volume > 1.5 x 20-bar avg, long only) | 4h | 18.56 | 27.1% | $338 / -$93 (3.64x) | 1.35 | +6.53% | 17.87% | FAIL (median<=0), median $-98.01 |
| 6a. Volume breakout (55-bar high, volume > 1.5 x 20-bar avg, long only) | 1d | 3.09 | 34.4% | $233 / -$90 (2.59x) | 1.36 | +0.96% | 8.42% | FAIL (median<=0), median $-98.36 |
| 6b. Breakout without volume (55-bar high, long) | 1h | 86.99 | 25.9% | $212 / -$77 (2.77x) | 0.97 | -2.45% | 42.82% | FAIL (PF<=1, return<=0, median<=0), median $-69.68 |
| 6b. Breakout without volume (55-bar high, long) | 4h | 20.30 | 27.6% | $334 / -$91 (3.66x) | 1.40 | +7.86% | 18.18% | FAIL (median<=0), median $-97.22 |
| 6b. Breakout without volume (55-bar high, long) | 1d | 3.29 | 44.1% | $189 / -$96 (1.96x) | 1.54 | +1.42% | 7.52% | FAIL (median<=0), median $-85.06 |
| 6c. Volume breakout + retest within 5 bars (long) | 1h | 56.06 | 29.8% | $147 / -$64 (2.28x) | 0.97 | -1.14% | 30.54% | FAIL (PF<=1, return<=0, median<=0), median $-42.55 |
| 6c. Volume breakout + retest within 5 bars (long) | 4h | 13.15 | 33.8% | $145 / -$74 (1.97x) | 1.01 | +0.08% | 9.22% | FAIL (median<=0), median $-47.19 |
| 6c. Volume breakout + retest within 5 bars (long) | 1d | 2.03 | 28.6% | $103 / -$60 (1.72x) | 0.69 | -0.40% | 5.41% | FAIL (PF<=1, return<=0, median<=0), median $-36.71 |

### 15m quick check (BTC and ETH only, sealed unseen)

All twelve rules lost money on the 15m sealed block with the same crypto-chosen settings: profit factors 0.106 to 0.688 and net returns from -12.67% to -98.06%. No 15m rule came close to the gate. Details are in `data/price_action_research_20270102.json` under `fast_15m`.

### Stocks daily check (cached OHLC, long-only, volume skipped)

Cached stock daily files have OHLC but zero volume, so only families 1-5 and 6b were tested. Crypto-chosen settings were applied without re-tuning. Fees 0.10% per fill and 1.55 bps slippage are a proxy; no stock slippage is measured. All fail the sealed gate, mostly on median trade; narrow range also has only 7 sealed trades.

| Family / rule | Tune PF / return | Prove PF / return | Sealed trades | Sealed win % | Sealed avg win / Avg loss | Sealed PF | Sealed net return | Sealed worst DD | Sealed median | Gate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1. Market structure | 1.53 / +1.18% | 1.47 / +0.45% | 20 | 40.0% | $135 / -$84 (1.61x) | 1.07 | +0.11% | 2.99% | $-45.36 | FAIL (median<=0) |
| 2a. Support/resistance rejection | 1.92 / +9.53% | 3.53 / +9.58% | 45 | 15.6% | $1,070 / -$87 (12.31x) | 2.27 | +5.98% | 19.96% | $-81.80 | FAIL (median<=0) |
| 2b. Support/resistance breakout + retest | 1.56 / +5.91% | 4.62 / +12.59% | 68 | 10.3% | $949 / -$94 (10.14x) | 1.16 | +1.33% | 34.77% | $-88.61 | FAIL (median<=0) |
| 3a. Inside bar compression | 2.83 / +9.60% | 10.92 / +11.43% | 25 | 24.0% | $690 / -$104 (6.61x) | 2.09 | +3.08% | 13.19% | $-98.01 | FAIL (median<=0) |
| 3b. Narrow range after strong move | 3.01 / +3.79% | 0.78 / -0.25% | 7 | 42.9% | $631 / -$107 (5.87x) | 4.41 | +2.09% | 8.32% | $-99.00 | FAIL (trades<10, median<=0) |
| 4. False breakout (sweep) | 1.05 / +0.53% | 0.80 / -1.14% | 66 | 25.8% | $204 / -$101 (2.02x) | 0.70 | -2.11% | 10.50% | $-95.46 | FAIL (PF<=1, return<=0, median<=0) |
| 5a. Engulfing at a level | 1.29 / +1.85% | 0.91 / -0.24% | 22 | 27.3% | $336 / -$102 (3.28x) | 1.23 | +0.54% | 4.24% | $-100.00 | FAIL (median<=0) |
| 5b. Pin bar at a level | 2.27 / +9.30% | 1.81 / +4.11% | 34 | 26.5% | $249 / -$91 (2.74x) | 0.99 | -0.04% | 7.49% | $-94.61 | FAIL (PF<=1, return<=0, median<=0) |
| 5c. Two-candle reversal at a level | 1.08 / +0.44% | 1.43 / +0.98% | 27 | 40.7% | $322 / -$115 (2.81x) | 1.93 | +2.44% | 6.48% | $-80.16 | FAIL (median<=0) |
| 6b. Breakout without volume (55-bar high, long) | 1.37 / +2.80% | 2.27 / +4.34% | 49 | 30.6% | $195 / -$89 (2.18x) | 0.96 | -0.16% | 6.25% | $-82.65 | FAIL (PF<=1, return<=0, median<=0) |

## Verdict

**Nothing passed the unchanged gate.** No family, timeframe or variant had all four sealed conditions true: at least 10 trades, profit factor above 1, net return above 0 and median trade above 0.

**What worked partly and what failed**

- **Candle patterns at a level on daily candles** were the strongest cluster: pin bar, engulfing and two-candle reversal all had positive sealed profit factor and return on 1d. The same rules on 1h and 4h lost money. They fail because the **median trade is negative**: win rates are around 27-33%, average wins are 3.5-4.7 times average losses, and profit comes from a minority of large winners. The gate requires the typical trade to make money, not just the average.
- **Support/resistance rejection and retest**, **inside bars** and **narrow ranges** looked very strong on tune and often on prove, but collapsed on sealed (sealed profit factor 0.11-0.79). Their tune edges were driven by rare large winners with very low win rates, and they did not hold up on unseen data.
- **False breakouts (sweeps)** lost on every crypto timeframe (sealed profit factor 0.68-1.04, pooled return -24.0%); only the 1d row was slightly positive and it also failed median.
- **Volume breakout extension**: with volume, without volume and with retest all failed. On 4h, volume breakout was positive on all three blocks (tune/prove/sealed profit factors 1.72/1.62/1.35) but median trade was -$98.01 on sealed, and removing the volume filter did slightly better on sealed 4h (PF 1.40 vs 1.35). On 1d, the sample is thin (32 sealed trades) and return is only +0.96%. Retest entry was worse than plain breakout.
- **15m BTC/ETH** was clearly negative for every rule.
- **Stocks daily** also failed; several rules had positive sealed PF and return but all had negative median trade, and some samples were too small.

### Family that came closest and best candidate

**Closest: pin bar at a level on 1d** (20-bar trend filter, 3-bar swing plus prior day/week levels, 0.5 ATR location, stop 0.25 ATR beyond the pin, exit below the 20-bar SMA).

| Block | Trades | Trades/yr (7 coins) | Win % | Avg win / Avg loss | PF | Net return | Worst DD | Median trade |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Tune | 162 | 7.82 | 27.2% | $408 / -$87 (4.71x) | 1.76 | +11.05% | 16.46% | -$75.99 |
| Prove | 90 | 8.70 | 24.4% | $413 / -$79 (5.21x) | 1.68 | +5.28% | 10.81% | -$84.27 |
| Sealed unseen | 91 | 8.80 | 33.0% | $345 / -$73 (4.69x) | 2.31 | +8.37% | 9.60% | -$44.13 |

It meets every condition except **median trade > 0** (sealed median is -$44.13). It also has only 91 sealed trades, and roughly 36 family/timeframe combinations were examined, so a single strong sealed row is not enough to call it proven.

**Second close candidate: volume breakout on 4h** (original 55-bar high, volume > 1.5x 20-bar average, 1.5 ATR stop, close below 20-bar SMA exit, long only): sealed 192 trades, 18.56 trades/yr, 27.1% win rate, average win $338.30 vs average loss $93.00 (3.64x), PF 1.35, net return +6.53%, worst drawdown 17.87%, median trade -$98.01. Tune PF 1.72 and prove PF 1.62. It also fails only the median-trade condition. The volume filter did not beat the no-volume version on the sealed 4h block (PF 1.40, +7.86%, median -$97.22), so the volume component itself is not proven on 4h.

### Why the gate was not passed

The price-action edges found here are "few large winners, many small losses" trend/reversal payoffs. With 1% risk at the stop, the median trade is a small loss even when profit factor and total return are positive. That is a real risk: a long losing run can occur between the few large winners, and the fixed gate correctly rejects a strategy whose typical trade loses money. The strongest daily pattern result also has a thin sample and needs forward proof before any engine work is justified.

## Next step and engine needs

No live bot changes were made, and none should be made yet.

If the owner wants to pursue the closest candidate:

- **Pin bar at a level on 1d:** the engine would need a daily pin-bar-at-level signal: prior day/week and swing-level map, 0.5 ATR location check, 20-bar SMA trend filter, ATR stop, and close-below-20-SMA exit. The next step is a forward paper test with live paper fills and a larger independent daily history, checking the median-trade gate before promotion.
- **Volume breakout on 4h:** the engine would need 4h candle aggregation and the 4h signal/exit path (55-bar high, volume filter optional, 1.5 ATR stop, 20-bar SMA exit). The next step is a forward paper comparison against the existing daily volume bot; do not add it live until median trade and slippage hold up.
- Re-testing more parameter combinations on the sealed block would be cheating; if this research continues, define new rules first and reserve a fresh unseen block.

## Reproduce

- Crypto rules and results: `tools/price_action_research.py` (run with `--include-15m` for the 15m check).
- Stock daily check: `tools/price_action_stocks.py`.
- Raw results: `data/price_action_research_20270102.json`.
