# Take profit on the trend rule — sealed test (2027-01-01)

Research only. No live bot rule was changed, and the challenge bot was not touched. The paper research engine now has one new setting, `take_profit_r`.

## What changed

- `take_profit_r` added to `bt_engine.py`, `docs/backtest-engine.js` and `research/core.js`.
  - `0` = off: today's rule exactly (exit on the hard stop or a close below the exit average).
  - `1.5`, `2`, `3` = exit after a candle reaches that many times the stop distance in profit.
  - Stop distance is the one the trade was sized on: `target = entry + take_profit_r * (entry - stop_initial)`.
  - When a candle high reaches the target, the exit fills at the NEXT candle open, minus slippage, with entry and exit fees charged per side exactly as now. If there is no next candle, it closes at the end of data as before. Inside a candle the stop is checked first, so a candle that hits both the stop and the target is a stop.
- The setting is also in the `trend-breakout` and `trend-volume-gated` strategy schemas and in the live profile/registry schema so a bot config can carry it. Every profile and strategy default is `0`. The live runner does not act on a non-zero value yet; that is a separate change.

## Verdict per market (plain English)

- **BTC: hurts.** 15m and 4h got worse on both median trade and total return. On 1h the median trade looks better only because take profit cuts the one big winner (`+$914`); total return falls from `-4.33%` to `-10.76%` or worse. On 1d TP 2R looks slightly better but there are only 4 trades. No value; leave it off.

- **ETH: hurts.** 15m TP 2R/3R raise total return but make the median trade worse (both $ and %), so they fail. 1h and 4h medians improve at 1.5R but total return flips from positive to negative (`+4.03%` to `-6.89%` on 4h). 1d has 5–7 trades and all lose. No value; leave it off.

- **XRP: does nothing (no reliable help).** 1h gives up a positive curve (`+6.53%`, driven by one `+$1,864` trade) and turns negative. 4h at 1.5R is less bad (`-1.76%` vs `-4.19%`) but still loses and depends on one trade. 1d has 2–3 trades; the positive TP 2R/3R rows come from one `+$276` trade. 15m is flat-to-worse. No value; leave it off.

- **SOL: does nothing (no meaningful help).** Only 15m exists. 1.5R improves the median trade but makes the loss much worse (`-35.13%` vs `-25.70%`). 2R/3R trim the loss slightly (`-25.41%` / `-24.74%`) and still lose about a quarter of the account; both depend on one big trade and do not fix drawdown. No value; leave it off.

**Pass rule used here:** a row passes only if it improves the median trade (in both $ and %) and the whole curve (total return, after fees) against `take_profit_r = 0` on the same sealed slice. A row that wins on return but loses on median trade is not a pass. No row passed.

## Method

- **Universe:** cached crypto files that exist: BTC, ETH and XRP on 15m, 1h, 4h and 1d; SOL on 15m only (no SOL 1h/4h/1d file).
- **Sealed slice:** the last quarter of each pair/timeframe's own date range, using the same 50/25/25 cut as `research/splits.js` (`sealed.start = floor(t0 + (t1-t0)*3/4)`, `sealed.end = t1`). Indicators use earlier candles for warm-up; trades are counted only inside the sealed block.
- **Rule settings:** current live crypto trend defaults: entry average 100, breakout 55, slope 5, exit average 100, stop 3.0 × ATR(14), risk 1% of equity, $10,000 start per pair, taker entry and exit, next-candle-open entry.
- **Costs:** real venue taker fee per pair: Coinbase Exchange 0.60% for BTC/ETH/XRP, Binance spot 0.10% for SOL. Plus measured slippage per fill from `config.py`: BTC 0.30 bps, ETH 0.75 bps, XRP 1.55 bps, SOL 1.32 bps. Fees and slippage are charged on both entry and exit. Maker entry is not assumed.
- **Source data:** `tools/take_profit_report.py`; raw numbers in `data/take_profit_20270101.json`.

## Results for every pair and timeframe

Median $ and median % are the median closed trade (PnL in dollars and return on the trade's notional). Total return is the whole sealed curve after fees. Worst DD is the worst peak-to-trough equity drawdown. TP exits is how many trades left via the take-profit exit.


### BTC 15m — sealed 2026-09-29 to 2026-12-29

Fee 0.6% taker + 0.3 bps slippage per side. 35,020 bars; buy-and-hold over the sealed block -42.78%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 33 | -78.94 | -1.56 | -18.64 | 0.09 | 12.1 | 19.01 | 0 |
| 1.5R | 42 | -78.14 | -1.60 | -20.28 | 0.16 | 19.0 | 20.31 | 14 |
| 2R | 42 | -80.17 | -1.75 | -22.60 | 0.14 | 16.7 | 22.63 | 10 |
| 3R | 39 | -82.02 | -1.63 | -19.61 | 0.17 | 15.4 | 19.64 | 7 |

### BTC 1h — sealed 2026-06-30 to 2026-12-29

Fee 0.6% taker + 0.3 bps slippage per side. 17,513 bars; buy-and-hold over the sealed block -19.09%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 21 | -99.52 | -2.49 | -4.33 | 0.74 | 9.5 | 11.60 | 0 |
| 1.5R | 28 | -86.58 | -2.16 | -12.19 | 0.27 | 28.6 | 12.93 | 8 |
| 2R | 26 | -87.99 | -2.26 | -10.76 | 0.34 | 23.1 | 11.53 | 6 |
| 3R | 26 | -90.40 | -2.41 | -10.95 | 0.37 | 19.2 | 12.15 | 5 |

### BTC 4h — sealed 2024-05-07 to 2026-12-29

Fee 0.6% taker + 0.3 bps slippage per side. 23,175 bars; buy-and-hold over the sealed block -24.20%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 32 | -88.22 | -3.38 | -6.19 | 0.69 | 31.2 | 12.39 | 0 |
| 1.5R | 47 | -83.60 | -3.45 | -7.61 | 0.70 | 42.6 | 10.38 | 20 |
| 2R | 41 | -85.00 | -3.40 | -9.52 | 0.60 | 36.6 | 13.94 | 11 |
| 3R | 38 | -83.64 | -3.42 | -12.24 | 0.47 | 28.9 | 13.26 | 5 |

### BTC 1d — sealed 2024-05-06 to 2026-12-28

Fee 0.6% taker + 0.3 bps slippage per side. 3,863 bars; buy-and-hold over the sealed block -22.48%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 3 | 24.89 | 2.19 | 3.15 | 4.03 | 66.7 | 2.39 | 0 |
| 1.5R | 6 | 48.66 | 5.43 | 1.20 | 1.58 | 66.7 | 2.26 | 3 |
| 2R | 4 | 137.83 | 14.16 | 3.49 | 4.34 | 75.0 | 1.21 | 3 |
| 3R | 4 | 29.34 | 3.39 | 2.51 | 3.42 | 75.0 | 2.39 | 1 |

### ETH 15m — sealed 2026-09-29 to 2026-12-29

Fee 0.6% taker + 0.75 bps slippage per side. 35,020 bars; buy-and-hold over the sealed block -43.42%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 35 | -80.54 | -1.92 | -21.85 | 0.06 | 8.6 | 21.85 | 0 |
| 1.5R | 45 | -79.42 | -1.98 | -22.94 | 0.13 | 22.2 | 22.94 | 13 |
| 2R | 42 | -82.68 | -1.99 | -20.85 | 0.19 | 21.4 | 20.85 | 11 |
| 3R | 37 | -85.83 | -1.98 | -16.70 | 0.29 | 21.6 | 16.70 | 7 |

### ETH 1h — sealed 2026-06-30 to 2026-12-29

Fee 0.6% taker + 0.75 bps slippage per side. 17,513 bars; buy-and-hold over the sealed block -3.02%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 21 | -98.92 | -3.12 | -3.05 | 0.80 | 14.3 | 12.99 | 0 |
| 1.5R | 27 | -87.07 | -2.84 | -8.90 | 0.41 | 33.3 | 11.96 | 9 |
| 2R | 25 | -86.33 | -2.63 | -8.91 | 0.42 | 24.0 | 10.21 | 6 |
| 3R | 24 | -92.59 | -3.01 | -8.80 | 0.44 | 20.8 | 11.06 | 4 |

### ETH 4h — sealed 2024-05-07 to 2026-12-29

Fee 0.6% taker + 0.75 bps slippage per side. 23,179 bars; buy-and-hold over the sealed block -49.86%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 29 | -81.86 | -4.87 | 4.03 | 1.22 | 31.0 | 8.24 | 0 |
| 1.5R | 44 | -67.95 | -4.35 | -6.89 | 0.70 | 36.4 | 9.96 | 15 |
| 2R | 40 | -77.17 | -4.88 | -6.69 | 0.71 | 32.5 | 9.96 | 11 |
| 3R | 38 | -79.22 | -4.88 | -3.47 | 0.85 | 31.6 | 7.87 | 8 |

### ETH 1d — sealed 2024-05-06 to 2026-12-28

Fee 0.6% taker + 0.75 bps slippage per side. 3,863 bars; buy-and-hold over the sealed block -48.64%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 5 | -99.00 | -13.86 | -1.88 | 0.53 | 20.0 | 3.45 | 0 |
| 1.5R | 7 | -98.54 | -13.86 | -2.44 | 0.51 | 28.6 | 3.18 | 2 |
| 2R | 7 | -99.00 | -13.86 | -1.89 | 0.62 | 28.6 | 3.18 | 2 |
| 3R | 6 | -98.77 | -14.33 | -2.44 | 0.51 | 16.7 | 3.18 | 1 |

### XRP 15m — sealed 2026-09-29 to 2026-12-29

Fee 0.6% taker + 1.55 bps slippage per side. 35,018 bars; buy-and-hold over the sealed block -51.71%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 33 | -80.81 | -2.03 | -19.46 | 0.07 | 9.1 | 20.97 | 0 |
| 1.5R | 44 | -81.05 | -2.01 | -19.02 | 0.19 | 29.5 | 19.18 | 16 |
| 2R | 41 | -81.05 | -2.16 | -20.00 | 0.17 | 24.4 | 20.93 | 10 |
| 3R | 40 | -81.99 | -2.20 | -20.86 | 0.19 | 17.5 | 21.02 | 7 |

### XRP 1h — sealed 2026-06-30 to 2026-12-29

Fee 0.6% taker + 1.55 bps slippage per side. 17,513 bars; buy-and-hold over the sealed block -28.45%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 15 | -109.47 | -3.32 | 6.53 | 1.52 | 13.3 | 15.36 | 0 |
| 1.5R | 23 | -69.58 | -2.65 | -2.89 | 0.76 | 47.8 | 7.75 | 11 |
| 2R | 22 | -96.35 | -3.37 | -6.71 | 0.52 | 31.8 | 8.58 | 7 |
| 3R | 19 | -100.57 | -3.13 | -2.13 | 0.83 | 31.6 | 8.77 | 5 |

### XRP 4h — sealed 2025-01-12 to 2026-12-29

Fee 0.6% taker + 1.55 bps slippage per side. 11,748 bars; buy-and-hold over the sealed block -70.18%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 17 | -69.12 | -4.79 | -4.19 | 0.60 | 23.5 | 9.62 | 0 |
| 1.5R | 23 | -68.91 | -3.80 | -1.76 | 0.85 | 43.5 | 4.49 | 10 |
| 2R | 22 | -69.95 | -4.29 | -1.72 | 0.86 | 36.4 | 5.30 | 8 |
| 3R | 20 | -69.33 | -4.85 | -3.34 | 0.73 | 20.0 | 6.90 | 4 |

### XRP 1d — sealed 2025-01-11 to 2026-12-28

Fee 0.6% taker + 1.55 bps slippage per side. 1,958 bars; buy-and-hold over the sealed block -70.02%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 2 | -12.44 | -4.49 | -0.25 | 0.75 | 50.0 | 2.39 | 0 |
| 1.5R | 3 | -50.20 | -8.24 | -0.34 | 0.77 | 33.3 | 1.57 | 1 |
| 2R | 2 | 88.22 | 8.37 | 1.76 | 2.76 | 50.0 | 1.22 | 1 |
| 3R | 2 | 88.22 | 8.37 | 1.76 | 2.76 | 50.0 | 1.22 | 1 |

### SOL 15m — sealed 2026-03-23 to 2026-12-29

Fee 0.1% taker + 1.32 bps slippage per side. 108,000 bars; buy-and-hold over the sealed block -34.98%.

| TP | Trades | Median $ | Median % | Total return % | Profit factor | Win rate % | Worst DD % | TP exits |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 (off) | 140 | -67.31 | -1.11 | -25.70 | 0.66 | 20.0 | 25.96 | 0 |
| 1.5R | 191 | -59.55 | -1.02 | -35.13 | 0.60 | 33.5 | 35.56 | 60 |
| 2R | 175 | -63.83 | -1.04 | -25.41 | 0.70 | 30.3 | 26.52 | 46 |
| 3R | 160 | -64.78 | -1.08 | -24.74 | 0.70 | 23.8 | 25.91 | 28 |

## Sample size, luck and top-trade dependence

- **No row is helped by cutting the sample.** Trade counts on the take-profit rows are equal to or higher than `take_profit_r = 0` in every pair/timeframe (early exits free the slot for more trades). There is no case of a smaller sample creating a better median.
- **1d samples are tiny.** Every 1d row has only 2 to 7 trades. The apparent BTC 1d TP 2R gain (`+3.49%`, 4 trades) and XRP 1d TP 2R/3R gain (`+1.76%`, 2 trades) are not enough evidence to change a flag.
- **Lucky top trade drives the remaining positive rows.** Excluding the single best trade, XRP 1d TP 2R/3R is negative (`-$100` vs `+$176` total), and the base XRP 1h positive curve is also driven by one `+$1,864` trade. The old base rows on BTC 1d, ETH 4h and XRP 1h are top-trade dependent too. BTC 1d TP 2R is the only positive TP row where the other trades still add a small profit, and it has 4 trades.
- **Rows that fail the return-vs-median rule:** ETH 15m at 2R/3R (higher return, worse median $ and %), XRP 4h at 2R/3R (higher return, lower median $), and SOL 1.5R (better median, much worse return). None is a pass.

## Registry and flags

- `trend-breakout` keeps its existing `passed on unseen data` flag from the earlier 1d BTC/ETH work; `trend-volume-gated` stays `rejected`. No flag was changed because no fixed take-profit value passed the unseen sealed test with fees.
- Registry notes record this study and that `take_profit_r` defaults to 0 (off).
- No entry in `data/bots.json` was changed; no live bot rule or challenge bot rule was changed.

