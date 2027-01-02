# Multi-timeframe trend confirmation

Paper research only. No live bot rule, state, config or open position was changed. The challenge bot stays paused and untouched. The crypto-day-median paper test was not touched.

Research tool: `tools/multi_timeframe_study.py`  
Result file: `data/multi_timeframe_study_20270102.json`  
Rule code: `rules.py` (`resample_closed`, `trend_agrees`, `confirm_trend`) and `bt_engine.py`  
Engine parity: `docs/backtest-engine.js` and `tests/test_multi_timeframe.py`

## Exact rule

### Entry timeframe

The entry timeframe is where the signal fires (default 15m). It uses the existing trend rule in `rules.py` on closed entry candles:

- Long: close is above the entry average (`ma_period`), the entry average is rising over `slope_lb` bars, and the close is a fresh `breakout`-bar higher high (close above the high of the prior `breakout` candles).
- Short: the mirror: close below the entry average, entry average falling over `slope_lb` bars, fresh `breakout`-bar lower low.

### Confirmation timeframes and resampling

Confirmation timeframes are slower candles built from the entry candles: 30m, 1h, or both. A slower candle is labelled by the start of its UTC-aligned bucket and closes at `bucket start + slower timeframe length`.

No lookahead rule: a slower candle may confirm a signal only when its close time is at or before the signal close time. The signal close time is `entry candle start + entry timeframe length`. For example, a 1h candle that starts at 10:00 closes at 11:00; it can confirm a 15m signal at 10:45 (which closes at 11:00) but cannot confirm a 15m signal at 10:30 (which closes at 10:45). A slower bucket is emitted only when it has all expected entry candles and is complete. Future candles after the signal close are ignored.

### Agreement check

A slower timeframe agrees when it shows the same trend by the same average maths:

- Long agreement: `slower close > slower SMA(ma_period)` AND `slower SMA now > slower SMA slope_lb slower bars ago`.
- Short agreement: `slower close < slower SMA(ma_period)` AND `slower SMA now < slower SMA slope_lb slower bars ago`.

There is no fresh-breakout test on the slower timeframe. If a slower timeframe does not have at least `ma_period + slope_lb` closed candles, it does not agree. Every configured confirmation timeframe must agree; otherwise the entry signal is blocked. Equality on the average or slope does not count as agreement.

### Stops, exits, fills and costs

- Hard stop: ATR stop on the entry timeframe, set at entry and not moved except for the break-even variant.
- Exit: plain trend exit on the entry timeframe (long closes below the exit average; short closes above it).
- Second exit variant: break-even after +1R. After +1R of open profit (entry to best favourable price reaches the initial stop distance), the stop moves to cover both fees: `entry * (1 + 2 * fee)` for long, `entry * (1 - 2 * fee)` for short. The existing stop is checked first inside each bar; the moved stop applies from later bars.
- Fills: signal on a closed entry candle, fill at the next candle's open.
- Costs: 0.10% fee on every fill, measured symbol slippage (BTC 0.30 bps, ETH 0.75, XRP 1.55, SOL 1.32), short borrow 0.03% per day, paper funding 8% per year.

## Test setup

- Data: cached Binance spot USDT 15m in `data/research_intraday`, symbols BTC, ETH, XRP and SOL.
- Period: Gate V2 sealed unseen block only, 2025-06-09 04:15 to 2026-11-30 23:45 UTC.
- No 5m files exist in `data/research_intraday`; the 5m cases (5m alone, 5m + 15m confirm, 5m + 30m confirm) were skipped.
- Settings are fixed before looking at the unseen block; no tuning was done on unseen data.
- Gate V2 is used exactly as in `gate_v2.py`, with no change and no relabelling: at least 30 pooled unseen trades, at least 2 symbols with trades, profit factor above 1.2, net after fees above 0, average trade above 0, worst drawdown below 25%.

| Setting | Entry average | Breakout | Slope | Exit average | Stop | Risk | Leverage |
|---|---:|---:|---:|---:|---|---:|---:|
| fast_challenge (challenge review) | 10 | 3 | 2 | 10 | 2 x ATR(14) | 2% | 5x |
| slow_4h_style (4h-style) | 100 | 55 | 5 | 100 | 3 x ATR(14) | 1% | 1x |

`Raw signals` below is the number of entry-timeframe signals that reached the entry check while flat with no pending entry. `Blocked signals` is the number of those signals rejected by at least one confirmation timeframe. A signal blocked by both 30m and 1h counts once in `Blocked signals`; per-timeframe counts are in the JSON file. `Blocking effect vs 15m alone` compares the confirmed case with the same setting and exit variant's 15m-alone row: helped means profit factor, net return and average trade all improved; hurt means all three worsened; mixed means a mix.

## Results

### fast_challenge / baseline (plain trend exit)

| Case | Trades | Trades/week | Win % | PF | Net % | Avg trade $ | Worst DD % | Longest losing streak | Avg win $ | Avg loss $ | Raw signals | Blocked signals | Blocking effect vs 15m alone | Gate V2 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 15m alone | 16260 | 210.85 | 20.73 | 0.457 | -100.0 | -2.46 | 100.0 | 83 | 10.0 | 5.72 | 20887 | 0 |  | FAIL |
| 15m + 30m confirm | 11936 | 154.78 | 21.47 | 0.485 | -100.0 | -3.35 | 100.0 | 55 | 14.72 | 8.29 | 26746 | 13911 | mixed | FAIL |
| 15m + 1h confirm | 9754 | 126.48 | 20.58 | 0.439 | -100.0 | -4.1 | 100.0 | 50 | 15.6 | 9.2 | 30186 | 20432 | hurt | FAIL |
| 15m + both | 8595 | 111.45 | 21.15 | 0.453 | -99.99 | -4.65 | 100.0 | 48 | 18.21 | 10.79 | 31619 | 23024 | mixed | FAIL |
| 30m alone | 9017 | 116.93 | 24.08 | 0.625 | -99.97 | -4.43 | 100.0 | 48 | 30.69 | 15.57 | 9017 | 0 | no signals blocked | FAIL |
| 1h alone | 4362 | 56.56 | 27.17 | 0.715 | -93.78 | -8.6 | 98.22 | 45 | 79.39 | 41.42 | 4362 | 0 | no signals blocked | FAIL |

### fast_challenge / break_even_1r

| Case | Trades | Trades/week | Win % | PF | Net % | Avg trade $ | Worst DD % | Longest losing streak | Avg win $ | Avg loss $ | Raw signals | Blocked signals | Blocking effect vs 15m alone | Gate V2 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 15m alone | 16440 | 213.18 | 16.27 | 0.426 | -100.0 | -2.43 | 100.0 | 87 | 11.12 | 5.07 | 21911 | 0 |  | FAIL |
| 15m + 30m confirm | 12267 | 159.07 | 16.57 | 0.443 | -100.0 | -3.26 | 100.0 | 71 | 15.65 | 7.02 | 27426 | 13911 | mixed | FAIL |
| 15m + 1h confirm | 10080 | 130.71 | 15.69 | 0.412 | -100.0 | -3.97 | 100.0 | 60 | 17.71 | 8.0 | 30656 | 20433 | hurt | FAIL |
| 15m + both | 8954 | 116.11 | 16.06 | 0.417 | -100.0 | -4.47 | 100.0 | 55 | 19.9 | 9.13 | 31979 | 23025 | hurt | FAIL |
| 30m alone | 9262 | 120.1 | 19.43 | 0.584 | -99.97 | -4.32 | 100.0 | 69 | 31.23 | 12.89 | 9262 | 0 | no signals blocked | FAIL |
| 1h alone | 4449 | 57.69 | 22.86 | 0.701 | -93.27 | -8.39 | 98.06 | 47 | 85.98 | 36.35 | 4449 | 0 | no signals blocked | FAIL |

### slow_4h_style / baseline (plain trend exit)

| Case | Trades | Trades/week | Win % | PF | Net % | Avg trade $ | Worst DD % | Longest losing streak | Avg win $ | Avg loss $ | Raw signals | Blocked signals | Blocking effect vs 15m alone | Gate V2 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 15m alone | 2089 | 27.09 | 26.04 | 0.876 | -31.84 | -6.1 | 54.67 | 37 | 166.01 | 66.69 | 2089 | 0 |  | FAIL |
| 15m + 30m confirm | 1545 | 20.03 | 25.63 | 0.897 | -20.54 | -5.32 | 43.78 | 31 | 181.1 | 69.57 | 3544 | 1999 | helped | FAIL |
| 15m + 1h confirm | 1259 | 16.33 | 25.5 | 0.953 | -8.4 | -2.67 | 34.65 | 25 | 212.14 | 76.18 | 4364 | 3105 | helped | FAIL |
| 15m + both | 1106 | 14.34 | 26.22 | 0.982 | -2.75 | -0.99 | 29.56 | 23 | 211.83 | 76.63 | 4731 | 3625 | helped | FAIL |
| 30m alone | 1037 | 13.45 | 27.0 | 1.002 | 0.3 | 0.12 | 29.85 | 25 | 223.97 | 82.68 | 1037 | 0 | no signals blocked | FAIL |
| 1h alone | 489 | 6.34 | 26.58 | 1.177 | 13.64 | 11.16 | 25.24 | 25 | 278.78 | 85.75 | 489 | 0 | no signals blocked | FAIL |

### slow_4h_style / break_even_1r

| Case | Trades | Trades/week | Win % | PF | Net % | Avg trade $ | Worst DD % | Longest losing streak | Avg win $ | Avg loss $ | Raw signals | Blocked signals | Blocking effect vs 15m alone | Gate V2 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| 15m alone | 2349 | 30.46 | 16.56 | 0.79 | -43.4 | -7.39 | 63.78 | 79 | 167.55 | 42.11 | 2349 | 0 |  | FAIL |
| 15m + 30m confirm | 1722 | 22.33 | 17.07 | 0.829 | -28.43 | -6.6 | 49.68 | 53 | 187.06 | 46.48 | 3729 | 2007 | helped | FAIL |
| 15m + 1h confirm | 1411 | 18.3 | 16.37 | 0.85 | -22.01 | -6.24 | 44.56 | 46 | 216.72 | 49.89 | 4521 | 3110 | helped | FAIL |
| 15m + both | 1232 | 15.98 | 17.05 | 0.894 | -13.9 | -4.51 | 33.23 | 43 | 223.56 | 51.38 | 4863 | 3631 | helped | FAIL |
| 30m alone | 1135 | 14.72 | 18.24 | 0.965 | -4.51 | -1.59 | 32.9 | 76 | 238.8 | 55.21 | 1135 | 0 | no signals blocked | FAIL |
| 1h alone | 529 | 6.86 | 17.58 | 1.214 | 13.79 | 10.42 | 21.88 | 47 | 336.65 | 59.16 | 529 | 0 | no signals blocked | PASS |

## Verdict

Does confirming the trend on a slower timeframe help?

- **Not on the fast challenge rule.** With 2% risk and 5x leverage every case loses -100% and fails Gate V2. Confirming 15m with 30m changes PF from 0.457 to 0.485, but blocked 13,911 raw signals and made average trade worse (-$3.35 vs -$2.46); 1h and both made PF, net and average trade worse. Blocking did not turn a losing rule into a winning one.
- **Yes on the slow 4h-style rule, in direction and risk, but it still fails Gate V2.** On plain trend exit, adding 30m, 1h and both raises PF from 0.876 to 0.897, 0.953 and 0.982; improves net from -31.84% to -20.54%, -8.40% and -2.75%; improves average trade from -$6.10 to -$5.32, -$2.67 and -$0.99; and cuts worst drawdown from 54.67% to 43.78%, 34.65% and 29.56%. Blocking 1,999, 3,105 and 3,625 raw 15m signals helped every one of those measures. With break-even after +1R, confirmation also improves every measure against the 15m break-even baseline, but all confirmed cases still lose money and fail Gate V2.
- **Standalone slower entries were stronger than the 15m entries.** 30m alone had PF 1.002 with plain exit and 0.965 with break-even (both fail). 1h alone had PF 1.177 (net +13.64%, DD 25.24%, just failing PF and drawdown) with plain exit, and **PASSES Gate V2 with break-even after +1R**: 529 trades, 6.86 per week, win rate 17.58%, PF 1.214, net +13.79%, average trade +$10.42, worst drawdown 21.88%, longest losing streak 47, 4 symbols with trades.

Is anything good enough to pass Gate V2?

- **Yes, one case: `slow_4h_style` + `break_even_1r` + `1h alone`** passes all six Gate V2 conditions on the sealed unseen block. It is a 1h-entry case, not a 15m signal confirmed by a slower timeframe.
- **No confirmed multi-timeframe case passes Gate V2.** Every `15m + ... confirm` row fails, in both settings and both exit variants.

No live bot was changed. The owner decides what, if anything, to deploy.
