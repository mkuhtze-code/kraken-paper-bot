# Volume confirmation signal (research only, 2027-01-01)

Research only. No live bot, setting, or paper-test bot was changed.

## Rule

A trend or day entry only fires when the signal candle's volume is above the simple average of the last N closed candles ending at the signal candle, times a factor. Optional direction agreement: the signal candle volume must also be above the previous candle's volume, and the close must be at or above the open (long).

- Volume lookback: 20 or 50 bars.
- Factor: 1.0, 1.2 or 1.5.
- Direction agreement: off or on.
- No lookahead: only bars closed at or before the signal bar are read.
- Fill rule unchanged: signal on the close, fill at the next candle open plus slippage.

The gate is now an optional off-by-default switch in `bt_engine.py`, `docs/backtest-engine.js` and `tools/research.py` (`volume_gate`, `volume_lookback`, `volume_factor`, `volume_direction`). `python3 tools/research.py --volume-check` prints the data check.

## Data check

| Series | Timeframe | Volume | Result |
| --- | --- | --- | --- |
| `data/backtest/{ADA,AVAX,BCH,DOGE,DOT,LINK,LTC,SOL}USD_15.csv` | 15m | 108,000 bars, no zero bars | usable (not run this turn) |
| `data/backtest/{BTC,ETH,XRP}USD_240.csv` | 4h | full history, no zero bars | usable, run |
| `data/backtest/{BTC,ETH,XRP}USD_1440.csv` | 1d | full history, no zero bars | usable, run |
| `data/backtest/{BTC,ETH,XRP}USD_15.csv` and `_60.csv` | 15m, 1h | 12 / 4 zero-volume bars | skipped (zero volume) |
| `data/backtest/AAPL,AMZN,GOOGL,META,MSFT,NVDA,SPY_1440.csv` | 1d | all zero | skipped |
| `data/backtest/EURUSD,GBPUSD,USDJPY` (daily and 15m) | 1d, 15m | all zero | skipped |
| `docs/data/backtest/*.json` | all | no volume field at all | skipped |

The day rule has no usable series with volume (its BTC/ETH/XRP 15m files have zero-volume bars, and NVDA/EURUSD have no usable volume), so the day family is **rejected as not testable** on current data. No volume was guessed or filled.

## Trend family results

Fixed base trend settings (50-bar entry average, 20-bar breakout, 5-bar slope, 20-bar exit average, 5% stop), single coin per run, Coinbase Exchange taker 0.60% per fill (from the fee table), 1.55 bps slippage per fill. Series: BTC, ETH, XRP on 4h and 1d. Blocks: tune 2016-06-01 to 2022-12-31, prove 2023-01-01 to 2025-06-30, sealed 2025-07-01 to 2026-12-29. 12 gated variants vs 1 ungated baseline per series.

| Block | Case | Variants | Median return after fees | Beat fees | Beat holding | Spread | Worst drawdown |
| --- | --- | --- | --- | --- | --- | --- | --- |
| tune | without gate | 6 | +31.59% | 100% | 33.3% | 78.86 | 16.74% |
| tune | with gate | 72 | +27.02% | 100% | 33.3% | 70.22 | 18.40% |
| prove | without gate | 6 | +5.14% | 66.7% | 0.0% | 31.82 | 14.19% |
| prove | with gate | 72 | +3.04% | 66.7% | 0.0% | 31.90 | 15.17% |
| sealed | without gate | 6 | +0.88% | 66.7% | 100% | 18.19 | 13.11% |
| sealed | with gate | 72 | +1.18% | 66.7% | 100% | 18.64 | 12.04% |

## Distribution and verdict

- **Trend: REJECT.** The gate lowers the median in tune (+27.02% vs +31.59%) and in prove (+3.04% vs +5.14%), and the share of variants that beat fees does not change (100% tune, 66.7% prove, 66.7% sealed). The sealed median is only slightly higher (+1.18% vs +0.88%) and every variant "beat holding" there only because BTC, ETH and XRP fell in that block. There is no broad cluster above the no-gate baseline, so the plateau rule does not qualify. The five robustness tests were not run because no run qualified.
- **Day: REJECT (not testable).** No day-rule series has usable volume; skipped, never filled.

## Limits

- This turn ran the trend family on 4h and 1d BTC/ETH/XRP only, with fixed base settings and a deterministic 12-variant gate grid rather than the full genetic loop. The 15m altcoin series have usable volume but were not run.
- The sealed block was read once for the whole table, not once per qualifying run, because no run qualified on tune and prove.
- `docs/data/backtest/*.json` page series carry no volume field, so the browser backtest page cannot test this gate until the data build adds volume.
- No live promotion. Next family (mean reversion) is not started.
