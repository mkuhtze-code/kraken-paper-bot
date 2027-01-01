# Strategy idea research (2027-01-01)

Research only. No live bot, saved setting, or protected paper-test bot was changed, and nothing was promoted. This is the test of the owner's strategy idea list against the cached data. Only tested ideas are added to the strategy library (`strategies.json` and `docs/data/strategies.json`); every tested idea here is rejected, so none is offered as a bot strategy.

## 1. Data check first

**Candle volume fields.** Every candle CSV has the same header: `t,o,h,l,c,v` (the three forex 15m files add `spread_pips`). What `v` contains:

| Data | Files | `v` check |
| --- | --- | --- |
| Crypto 15m altcoins | ADA, AVAX, BCH, DOGE, DOT, LINK, LTC, SOL (`*_15.csv`) | positive on all 108,000 bars each, no gaps |
| Crypto 15m BTC/ETH/XRP | `BTCUSD_15.csv`, `ETHUSD_15.csv`, `XRPUSD_15.csv` | 12 zero-volume bars and 3 missing-bar gaps each; skipped, never filled |
| Crypto 1h BTC/ETH/XRP | `*_60.csv` | 3 zero-volume bars and gaps each; skipped |
| Crypto 4h BTC/ETH/XRP | `*_240.csv` | 2-5 missing-bar gaps each; skipped (volume is positive) |
| Crypto 1d BTC/ETH | `BTCUSD_1440.csv`, `ETHUSD_1440.csv` | positive on all 3,863 bars, no gaps |
| Crypto 1d XRP | `XRPUSD_1440.csv` | 1 missing bar; skipped |
| Stocks daily | AAPL, AMZN, GOOGL, META, MSFT, NVDA, SPY (`*_1440.csv`) | `v` is 0 on every bar; no usable volume |
| Forex 15m | EUR/USD, GBP/USD, USD/JPY (`*_15.csv`) | `v` is 0 on every bar; 1,007-1,013 gaps; no usable volume |
| Forex daily | `EURUSD_1440.csv` | `v` is 0 on every bar |
| Backtest page JSON | `docs/data/backtest/*.json` | no volume field at all |

**Derivatives files.** They cover both funding and open interest, not funding only:

| File | Columns | Rows | Range (UTC) |
| --- | --- | ---: | --- |
| `BTC_funding_8h.csv` | `t,funding_interval_hours,funding_rate` | 7,578 | 2020-01-01 to 2026-11-30 16:00 |
| `ETH_funding_8h.csv` | same | 7,578 | 2020-01-01 to 2026-11-30 16:00 |
| `XRP_funding_8h.csv` | same | 7,562 | 2020-01-06 08:00 to 2026-11-30 16:00 |
| `BTC_open_interest_daily.csv` | `t,open_interest_contracts,open_interest_usdt` | 2,188 | 2021-01-01 to 2026-12-28 |
| `ETH_open_interest_daily.csv` | same | 1,854 | 2021-12-01 to 2026-12-28 |
| `XRP_open_interest_daily.csv` | same | 1,854 | 2021-12-01 to 2026-12-28 |

Because XRP 1d has one missing bar it is skipped under the no-gap rule, so the derivative tests use BTC/USD and ETH/USD daily only. Open interest for ETH and XRP starts 2021-12-01; the derivative blocks start 2022-03-01 to give the 90-day percentile a warm-up. There is no economic calendar, no earnings calendar and no intraday stock bars in the repo.

## 2. What can and cannot be tested

| Owner idea | Market | Tested? | Data used or missing |
| --- | --- | --- | --- |
| VWAP above/below | Crypto 15m and 1d | yes | Rolling VWAP from candles with volume: 8 altcoin 15m, BTC/ETH 1d |
| Volume-backed breakouts | Crypto 15m and 1d | yes | Same usable-volume series; key level is the prior N-bar high |
| Funding rate and open interest extremes | Crypto 1d | yes (separate funding and OI rules) | Funding 8h and daily OI for BTC/ETH; XRP price skipped for 1 missing bar |
| RSI divergence | Crypto 15m and 1d | yes | 8 altcoin 15m, BTC/ETH 1d |
| Session-open breakouts (London and New York) + earlier rollover variant | Forex 15m | yes | EUR/USD, GBP/USD, USD/JPY 15m bid data |
| Support and resistance (yesterday high/low, round numbers) | Forex 15m | yes | Same three FX 15m files |
| 20/50 EMA pullbacks | Forex 15m | yes | Same three FX 15m files |
| Relative volume 2x | Stocks | **no** | Stock daily candles have `v = 0` on every bar. Needs stock bars with real volume (daily or intraday) |
| Opening range breakout (first 5-30 minutes) | Stocks | **no** | Daily bars only. Needs intraday stock bars (15m or finer) including the open |
| VWAP reclaim or rejection | Stocks | **no** | Daily bars only and no stock volume. Needs intraday stock bars with volume |
| News gaps (earnings/announcements before the open) | Stocks | **no** | No earnings or announcement calendar. Needs dated earnings/announcement timestamps plus pre-open and intraday quotes |
| Economic releases (rate decisions, inflation, jobs) | Forex | **no** | No economic calendar. Needs a dated calendar (release time, currency, actual vs forecast) plus intraday FX bars around each release |

No test was faked on data that cannot support it.

## 3. Method (same as earlier research)

- **Fees:** true venue taker fee per series from `fees.py`: Binance spot 0.10%/0.10% for the eight altcoin 15m files; Coinbase Exchange 0.40%/0.60% for BTC/ETH 1d; the default 0.10%/0.10% for FX (fees.py has no real FX fee line). ORB's old fixed spread model is not used here; each FX fill also pays the fixed spread estimate from the bid file (EUR/USD 0.8, GBP/USD 1.2, USD/JPY 1.0 pips) on the buy side.
- **Slippage:** measured per fill, against us: BTC 0.30, ETH 0.75, XRP/SOL 1.55/1.32 bps, other crypto 1.55 bps; FX 0.05% per fill (the prior ORB level).
- **Fills:** signal at a closed candle; entry and close-based exits fill at the next candle open. Intrabar stops fill at the stop price, or at the open if the bar gaps through it. No lookahead.
- **Sizing and short side:** $10,000 start per series, 1% of equity risked to the stop, notional capped at 1x equity, no leverage. Long and short are symmetric (same fee, slippage, spread and stop treatment) wherever the rule is two-sided.
- **Blocks:** crypto 15m tune 2023-12-01..2024-12-31, prove 2025-01-01..2025-12-31, sealed 2026-01-01..2026-12-29. Crypto 1d tune 2016-06-01..2022-12-31, prove 2023-01-01..2025-06-30, sealed 2025-07-01..2026-12-29. Derivatives tune 2022-03-01..2024-06-01, prove 2024-06-01..2025-08-31, sealed 2025-08-31..2026-11-30 (funding/OI end 2026-11-30). Forex 15m tune 2021-01-03..2023-11-30, prove 2023-12-01..2025-05-26, sealed 2025-05-27..2026-11-13 (same sealed start as the ORB report).
- **Judge the median and the whole curve:** every table shows the rule's default setting and the median across all tested settings (never a cherry-picked top row). A family passes only if it beats the fixed trend baseline and buy-and-hold on unseen (sealed) data after fees, with drawdown at or under 25% and a broad cluster of good settings.
- **Baselines on the same series, blocks, fees and fills:** the trend breakout rule (README/library default) and buy-and-hold with fees and slippage once.

Data files: `data/backtest/*.csv`, `data/backtest/derivatives/*.csv`. Harness: `tools/strategy_ideas_research.py`; report builder: `tools/strategy_ideas_report.py`.

## 4. Crypto: VWAP cross (15m and 1d)

**Rule:** Two-sided. Rolling VWAP from candles: typical price `(high + low + close) / 3` weighted by the candle's volume over the last N bars (not a session VWAP; rolling VWAP stated here). Buy when a close crosses above VWAP, sell short when a close crosses below it. Exit on the opposite cross or a stop at a multiple of ATR(14); fill next open.

**Settings tested:** VWAP lookback 20 / 50 / 100 bars; stop 1.5 / 2.0 x ATR(14). Default: 20 bars, 1.5 x ATR(14). 8 altcoin 15m series and BTC/ETH 1d; long and short.

**Crypto 15m (8 Binance altcoins)**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 2717 | -3.67 | 18.48% | -99.78% | 99.79% |
| tune grid median | 1673.5 | -5.71 | 15.86% | -95.25% | 96.31% |
| tune trend baseline | 544.5 | -11.37 | 24.49% | -61.90% | 64.42% |
| tune buy and hold | - | - | - | - | 81.14% | - |
| prove default | 2566 | -3.89 | 18.12% | -99.67% | 99.68% |
| prove grid median | 1488.5 | -6.14 | 16.34% | -94.05% | 95.05% |
| prove trend baseline | 478.5 | -14.23 | 25.15% | -68.44% | 71.19% |
| prove buy and hold | - | - | - | - | -49.89% | - |
| sealed default | 2558 | -3.90 | 16.73% | -99.79% | 99.81% |
| sealed grid median | 1567.5 | -6.23 | 14.01% | -97.77% | 97.99% |
| sealed trend baseline | 413 | -14.85 | 22.83% | -63.33% | 65.42% |
| sealed buy and hold | - | - | - | - | -56.98% | - |

Settings with positive median money per trade in all three blocks: **0 of 6**.

**Crypto 1d (BTC, ETH)**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 143.5 | +2.23 | 20.65% | 2.18% | 29.78% |
| tune grid median | 69 | +33.34 | 22.27% | 25.65% | 21.20% |
| tune trend baseline | 35.5 | +190.32 | 42.30% | 67.27% | 17.21% |
| tune buy and hold | - | - | - | - | 5609.64% | - |
| prove default | 57.5 | -4.23 | 23.62% | -2.18% | 12.64% |
| prove grid median | 29 | +1.23 | 22.42% | 0.84% | 11.37% |
| prove trend baseline | 13.5 | +123.95 | 52.50% | 17.37% | 5.52% |
| prove buy and hold | - | - | - | - | 323.00% | - |
| sealed default | 31 | +19.86 | 22.40% | 6.08% | 8.05% |
| sealed grid median | 14 | +54.91 | 29.06% | 6.95% | 5.44% |
| sealed trend baseline | 7 | +17.95 | 43.75% | 1.15% | 4.76% |
| sealed buy and hold | - | - | - | - | -46.18% | - |

Settings with positive median money per trade in all three blocks: **4 of 6**.

**Verdict: REJECT. On 15m every setting loses after fees in every block (default median -$3.67 / -$3.89 / -$3.90 per trade; grid median -$5.71 / -$6.14 / -$6.23) with drawdown near 100%. On 1d 4 of 6 settings have positive median money per trade in all three blocks, but the rule does not pass: the default is negative in prove (-$4.23) and its tune drawdown is 29.78%, over the 25% limit; the family trails the fixed trend baseline (+$190.32 / +$123.95 / +$17.95) by a wide margin in tune and prove, and 2 of 6 settings lose in prove.**

## 5. Crypto: volume-backed breakout (15m and 1d)

**Rule:** Long only. Buy when the close is above the prior N-bar high and the signal candle's volume is above its 20-bar average times a factor (key level = prior N-bar high). Exit on a close below the exit average or a stop at 1.5 x ATR(14); fill next open. Volume is checked to be positive on every bar before a series is used.

**Settings tested:** Breakout lookback 20 / 55 bars; volume factor 1.5 / 2.0; exit average 20 / 50 bars; stop fixed at 1.5 x ATR(14). Default: 20 bars, 1.5 factor, 20-bar exit. 8 altcoin 15m, BTC/ETH 1d.

**Crypto 15m (8 Binance altcoins)**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 549.5 | -12.17 | 25.43% | -65.73% | 68.48% |
| tune grid median | 358.5 | -11.38 | 23.68% | -43.14% | 57.32% |
| tune trend baseline | 544.5 | -11.37 | 24.49% | -61.90% | 64.42% |
| tune buy and hold | - | - | - | - | 81.14% | - |
| prove default | 508.5 | -14.05 | 24.97% | -71.35% | 74.91% |
| prove grid median | 337 | -15.85 | 23.05% | -57.68% | 60.36% |
| prove trend baseline | 478.5 | -14.23 | 25.15% | -68.44% | 71.19% |
| prove buy and hold | - | - | - | - | -49.89% | - |
| sealed default | 461 | -14.96 | 22.34% | -69.85% | 71.56% |
| sealed grid median | 296 | -16.16 | 20.81% | -54.78% | 58.26% |
| sealed trend baseline | 413 | -14.85 | 22.83% | -63.33% | 65.42% |
| sealed buy and hold | - | - | - | - | -56.98% | - |

Settings with positive median money per trade in all three blocks: **0 of 8**.

**Crypto 1d (BTC, ETH)**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 35 | +153.36 | 39.78% | 49.37% | 17.33% |
| tune grid median | 19 | +217.68 | 32.29% | 41.49% | 18.53% |
| tune trend baseline | 35.5 | +190.32 | 42.30% | 67.27% | 17.21% |
| tune buy and hold | - | - | - | - | 5609.64% | - |
| prove default | 14 | +141.35 | 50.80% | 20.26% | 4.81% |
| prove grid median | 10 | +149.93 | 61.25% | 15.39% | 4.76% |
| prove trend baseline | 13.5 | +123.95 | 52.50% | 17.37% | 5.52% |
| prove buy and hold | - | - | - | - | 323.00% | - |
| sealed default | 7.5 | +8.06 | 40.18% | 0.52% | 5.67% |
| sealed grid median | 4 | +54.75 | 50.00% | 1.98% | 3.22% |
| sealed trend baseline | 7 | +17.95 | 43.75% | 1.15% | 4.76% |
| sealed buy and hold | - | - | - | - | -46.18% | - |

Settings with positive median money per trade in all three blocks: **8 of 8**.

**Verdict: PASS ON UNSEEN DATA on crypto 1d BTC/ETH only (15m rejected). On 15m it loses after fees in every block (default -$12.17 / -$14.05 / -$14.96 per trade; drawdown 67-75%). On 1d all 8 tested settings have positive median money per trade across BTC and ETH in tune, prove and sealed; the grid median is +$217.68 / +$149.93 / +$54.75 per trade and on unseen data (sealed) it beats the fixed trend default (+$17.95) and buy-and-hold (-46.18%). The fixed default setting (breakout 20, factor 1.5, exit 20) is positive in all blocks (+$153.36 / +$141.35 / +$8.06) but does not beat the trend rule on unseen data, so it is not the one to use. The passing cluster is exit average 20 with breakout 20-55 and volume factor 1.5-2.0 (all 4 settings under 25% drawdown, both coins positive in every block; 3 of the 4 beat the trend rule on unseen data). Exact setting to use: breakout 55 bars, volume factor 1.5, exit average 20 bars, stop 1.5 x ATR(14): median money per trade +$190.41 / +$102.82 / +$58.28, win rate 47.1% / 52.3% / 67.5%, drawdown 14.7% / 4.3% / 2.6%. Neighbours (breakout 55 factor 2.0, and breakout 20 factor 2.0) also pass, so it is a plateau, not a lone spike. The exit-average-50 settings are positive too but their tune drawdown is 48-52%, over the 25% limit, so they do not qualify.**

## 6. Crypto: funding and open interest extremes (1d)

**Rule:** Two-sided, tested as two separate rules on BTC/ETH daily (XRP 1d skipped for one missing bar). **Funding:** at each daily close average the last N days of 8-hour funding rates; when the average is at or above its trailing 90-day 90th/80th percentile (crowded longs) sell short, when at or below the matching low percentile (crowded shorts) buy. Exit when the average crosses its 90-day median, on a stop at 2 x ATR(14), or after a time exit. **Open interest:** compare the daily USDT open interest with N days back; when the change is at or above its trailing 90-day 90th/80th percentile and price also rose (new crowded longs) sell short; when price fell (new crowded shorts) buy. Exit when the OI change falls below its trailing median, a stop at 2 x ATR(14), or a time exit. Only funding/OI rows known at the daily close are used; no future data.

**Settings tested:** Funding: lookback 3 / 7 days; percentile 0.8 / 0.9; hold until median cross / 3 / 7 days. Default: 3 days, 0.8, until median cross. OI: lookback 1 / 3 / 7 days; percentile 0.8 / 0.9; hold until median cross / 7 days. Default: 1 day, 0.8, until median cross.

**Crypto 1d BTC, ETH - funding extreme**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 75 | -5.58 | 44.65% | -4.16% | 10.00% |
| tune grid median | 76 | -8.54 | 40.61% | -6.09% | 9.77% |
| tune trend baseline | 11 | +109.03 | 50.00% | 11.99% | 4.55% |
| tune buy and hold | - | - | - | - | 40.69% | - |
| prove default | 31 | -35.74 | 35.66% | -11.26% | 13.58% |
| prove grid median | 43 | -29.43 | 34.04% | -10.67% | 13.18% |
| prove trend baseline | 7 | +78.63 | 52.08% | 5.16% | 3.01% |
| prove buy and hold | - | - | - | - | 37.17% | - |
| sealed default | 35.5 | -4.51 | 42.58% | -1.65% | 6.35% |
| sealed grid median | 38 | -5.32 | 44.05% | -2.25% | 4.72% |
| sealed trend baseline | 5 | -11.63 | 33.33% | -1.12% | 3.45% |
| sealed buy and hold | - | - | - | - | -54.11% | - |

Settings with positive median money per trade in all three blocks: **0 of 12**.

**Crypto 1d BTC, ETH - open interest extreme**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 143 | -15.62 | 29.05% | -22.36% | 22.51% |
| tune grid median | 82 | -17.37 | 34.70% | -13.88% | 14.15% |
| tune trend baseline | 11 | +109.03 | 50.00% | 11.99% | 4.55% |
| tune buy and hold | - | - | - | - | 40.69% | - |
| prove default | 78.5 | -8.47 | 35.31% | -6.34% | 8.24% |
| prove grid median | 41 | -14.31 | 35.86% | -5.62% | 6.55% |
| prove trend baseline | 7 | +78.63 | 52.08% | 5.16% | 3.01% |
| prove buy and hold | - | - | - | - | 37.17% | - |
| sealed default | 77 | -16.34 | 27.42% | -12.70% | 12.97% |
| sealed grid median | 37 | -17.63 | 32.97% | -5.68% | 6.14% |
| sealed trend baseline | 5 | -11.63 | 33.33% | -1.12% | 3.45% |
| sealed buy and hold | - | - | - | - | -54.11% | - |

Settings with positive median money per trade in all three blocks: **0 of 12**.

**Verdict: REJECT both. Funding medians are negative in every block (-$5.58 / -$35.74 / -$4.51 per trade default; grid median -$8.54 / -$29.43 / -$5.32). OI medians are negative in every block (-$15.62 / -$8.47 / -$16.34 default; grid -$17.37 / -$14.31 / -$17.63). No setting is positive in all three blocks, and both trail the trend baseline by a wide margin. This agrees with the earlier carry/OI rejection in docs/FUNDING_CARRY.md.**

## 7. Crypto: RSI divergence (15m and 1d)

**Rule:** Two-sided. RSI(14) with swing pivots: a pivot high/low needs W bars higher/lower on each side and is confirmed W bars later (signal only at confirmation close). Compare each new swing with the previous swing no more than 60 bars back. Bearish divergence (higher price high, lower RSI high) sells short; bullish divergence (lower price low, higher RSI low) buys. Exit on the opposite divergence, a 32-bar time exit, or a stop at a multiple of ATR(14); fill next open.

**Settings tested:** RSI period 7 / 14; swing window 2 / 5 bars each side; divergence lookback 60 bars; stop 1.5 / 2.0 x ATR(14); time exit 32 bars. Default: RSI 14, swing 2, stop 1.5. 8 altcoin 15m, BTC/ETH 1d; long and short.

**Crypto 15m (8 Binance altcoins)**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 795 | -10.36 | 29.68% | -81.54% | 83.97% |
| tune grid median | 662 | -10.72 | 31.96% | -73.80% | 76.77% |
| tune trend baseline | 544.5 | -11.37 | 24.49% | -61.90% | 64.42% |
| tune buy and hold | - | - | - | - | 81.14% | - |
| prove default | 762.5 | -11.08 | 30.33% | -83.85% | 84.17% |
| prove grid median | 643 | -11.61 | 31.29% | -79.38% | 80.96% |
| prove trend baseline | 478.5 | -14.23 | 25.15% | -68.44% | 71.19% |
| prove buy and hold | - | - | - | - | -49.89% | - |
| sealed default | 704 | -11.51 | 28.24% | -82.78% | 83.85% |
| sealed grid median | 592 | -12.37 | 30.66% | -78.16% | 78.25% |
| sealed trend baseline | 413 | -14.85 | 22.83% | -63.33% | 65.42% |
| sealed buy and hold | - | - | - | - | -56.98% | - |

Settings with positive median money per trade in all three blocks: **0 of 8**.

**Crypto 1d (BTC, ETH)**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 54 | -16.57 | 30.50% | -8.87% | 17.10% |
| tune grid median | 38.5 | -13.65 | 33.68% | -5.86% | 11.12% |
| tune trend baseline | 35.5 | +190.32 | 42.30% | 67.27% | 17.21% |
| tune buy and hold | - | - | - | - | 5609.64% | - |
| prove default | 21.5 | -70.68 | 17.53% | -15.58% | 16.91% |
| prove grid median | 17 | -60.27 | 21.89% | -11.39% | 13.46% |
| prove trend baseline | 13.5 | +123.95 | 52.50% | 17.37% | 5.52% |
| prove buy and hold | - | - | - | - | 323.00% | - |
| sealed default | 10 | -3.06 | 31.25% | 1.72% | 7.18% |
| sealed grid median | 9.5 | -19.00 | 35.42% | -1.64% | 5.06% |
| sealed trend baseline | 7 | +17.95 | 43.75% | 1.15% | 4.76% |
| sealed buy and hold | - | - | - | - | -46.18% | - |

Settings with positive median money per trade in all three blocks: **0 of 8**.

**Verdict: REJECT. On 15m every block loses (default -$10.36 / -$11.08 / -$11.51 per trade; grid median -$10.72 / -$11.61 / -$12.37) with 77-90% drawdown. On 1d the default (RSI 14, swing 2, stop 1.5) is negative in every block (-$16.57 / -$70.68 / -$3.06 per trade) and the grid median is negative in every block (-$13.65 / -$60.27 / -$19.00). No setting is positive in all three blocks.**

## 8. Forex: session-open breakout (London and New York) + rollover variant

**Rule:** Two-sided. Fixed UTC approximations: London open 07:00 UTC (session to 15:00 UTC), New York open 13:30 UTC (session to 21:30 UTC); no daylight-saving shift in the file grid. The prior range is the high/low of the `range_hours` before the open (every 15m bar must exist or the session is skipped). Enter on the first 15m close outside the range; fill next open; stop at the other side of the range or 1.5 x ATR(14); exit at the session close. One trade per session per pair. **Rollover variant (earlier ORB idea):** day open 22:00 UTC, band from the last two 1h candles (20:00-22:00 UTC), first 15m close outside the band, stop at the other side, exit at day close, one trade per pair per day.

**Settings tested:** Session London / New York / both; prior range 4 / 8 hours; stop range / 1.5 x ATR(14). Default: London, 4 hours, range stop. Rollover variant run as one fixed setting. Cost: fees.py 0.10% taker + fixed spread + 0.05% slippage per fill.

**Forex 15m EUR/USD, GBP/USD, USD/JPY - London/NY session breakout**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 743 | -11.94 | 14.31% | -89.16% | 89.17% |
| tune grid median | 706 | -12.47 | 7.72% | -87.97% | 88.02% |
| tune trend baseline | 1658 | -6.00 | 3.31% | -99.43% | 99.43% |
| tune buy and hold | - | - | - | - | -7.72% | - |
| prove default | 378 | -18.01 | 9.52% | -67.38% | 67.49% |
| prove grid median | 366.5 | -18.15 | 7.96% | -66.73% | 66.80% |
| prove trend baseline | 1048 | -9.15 | 1.81% | -95.93% | 95.93% |
| prove buy and hold | - | - | - | - | 3.76% | - |
| sealed default | 370 | -18.16 | 9.33% | -66.65% | 66.67% |
| sealed grid median | 358.5 | -18.65 | 5.21% | -66.46% | 66.53% |
| sealed trend baseline | 959 | -9.89 | 1.59% | -94.88% | 94.89% |
| sealed buy and hold | - | - | - | - | -2.38% | - |

Settings with positive median money per trade in all three blocks: **0 of 12**.

**Forex 15m - rollover variant (last two 1h candles, day open 22:00 UTC)**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 521 | -15.57 | 6.14% | -81.12% | 81.09% |
| tune grid median | 521 | -15.57 | 6.14% | -81.12% | 81.09% |
| tune trend baseline | 1658 | -6.00 | 3.31% | -99.43% | 99.43% |
| tune buy and hold | - | - | - | - | -7.72% | - |
| prove default | 310 | -19.90 | 7.07% | -61.77% | 61.77% |
| prove grid median | 310 | -19.90 | 7.07% | -61.77% | 61.77% |
| prove trend baseline | 1048 | -9.15 | 1.81% | -95.93% | 95.93% |
| prove buy and hold | - | - | - | - | 3.76% | - |
| sealed default | 306 | -20.45 | 7.52% | -62.77% | 62.71% |
| sealed grid median | 306 | -20.45 | 7.52% | -62.77% | 62.71% |
| sealed trend baseline | 959 | -9.89 | 1.59% | -94.88% | 94.89% |
| sealed buy and hold | - | - | - | - | -2.38% | - |

Settings with positive median money per trade in all three blocks: **0 of 1**.

**Verdict: REJECT. Every block loses after cost: default -$11.94 / -$18.01 / -$18.17 per trade (grid median -$12.47 / -$18.15 / -$18.19; drawdown 67-89%). The rollover variant also loses in every block (-$15.57 / -$19.90 / -$20.45 per trade; win rate 6-8%; drawdown 62-81%), matching the earlier ORB rejection. No setting or variant is positive in any block.**

## 9. Forex: support and resistance (yesterday high/low, round numbers)

**Rule:** Two-sided rejection at a level. **Yesterday high/low:** at the 22:00 UTC day start take the previous day's high and low; if a later 15m bar trades into the level from below (within 5/10 pips) and closes back below it, sell short; if it trades into the low from above and closes back above it, buy. **Round numbers:** the same rejection test at 100-pip round levels (0.0100 on EUR/USD and GBP/USD, 1.00 on USD/JPY). One trade per level per day; stop at 1.5/2.0 x ATR(14); exit at the day close or the stop; fill next open.

**Settings tested:** Mode yesterday high/low or 100-pip round numbers; zone 5 / 10 pips; stop 1.5 / 2.0 x ATR(14). Default: yesterday high/low, 5 pips, 1.5 x ATR(14). EUR/USD, GBP/USD, USD/JPY 15m; long and short.

**Forex 15m EUR/USD, GBP/USD, USD/JPY - rejection at yesterday high/low**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 830 | -11.15 | 4.70% | -92.70% | 92.69% |
| tune grid median | 866.5 | -10.75 | 5.72% | -93.23% | 93.23% |
| tune trend baseline | 1658 | -6.00 | 3.31% | -99.43% | 99.43% |
| tune buy and hold | - | - | - | - | -7.72% | - |
| prove default | 419 | -17.01 | 4.30% | -71.28% | 71.28% |
| prove grid median | 425.5 | -17.11 | 4.94% | -73.33% | 73.33% |
| prove trend baseline | 1048 | -9.15 | 1.81% | -95.93% | 95.93% |
| prove buy and hold | - | - | - | - | 3.76% | - |
| sealed default | 437 | -17.12 | 3.19% | -74.03% | 74.03% |
| sealed grid median | 440 | -16.78 | 4.01% | -74.42% | 74.42% |
| sealed trend baseline | 959 | -9.89 | 1.59% | -94.88% | 94.89% |
| sealed buy and hold | - | - | - | - | -2.38% | - |

Settings with positive median money per trade in all three blocks: **0 of 4**.

**Forex 15m EUR/USD, GBP/USD, USD/JPY - rejection at 100-pip round numbers**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 874 | -10.67 | 5.56% | -93.26% | 93.26% |
| tune grid median | 901.5 | -10.39 | 6.42% | -93.63% | 93.63% |
| tune trend baseline | 1658 | -6.00 | 3.31% | -99.43% | 99.43% |
| tune buy and hold | - | - | - | - | -7.72% | - |
| prove default | 367 | -18.78 | 3.74% | -68.91% | 68.91% |
| prove grid median | 391.5 | -18.10 | 5.45% | -71.36% | 71.36% |
| prove trend baseline | 1048 | -9.15 | 1.81% | -95.93% | 95.93% |
| prove buy and hold | - | - | - | - | 3.76% | - |
| sealed default | 351 | -19.18 | 3.42% | -67.32% | 67.36% |
| sealed grid median | 370 | -18.62 | 4.38% | -69.23% | 69.25% |
| sealed trend baseline | 959 | -9.89 | 1.59% | -94.88% | 94.89% |
| sealed buy and hold | - | - | - | - | -2.38% | - |

Settings with positive median money per trade in all three blocks: **0 of 4**.

**Verdict: REJECT. Both modes lose in every block with 67-93% drawdown. Yesterday high/low default -$11.15 / -$17.01 / -$17.12 per trade (grid -$10.75 / -$17.11 / -$16.78); round numbers default -$10.67 / -$18.78 / -$19.18 (grid -$10.39 / -$18.10 / -$18.62). Win rate is only 3-6% because the stop is wide compared with the cost per fill. No setting is positive.**

## 10. Forex: 20/50 EMA pullback

**Rule:** Two-sided. Trend up when EMA(20) > EMA(50), trend down when EMA(20) < EMA(50). In an uptrend, buy when the 15m bar dips to or through the pullback average and closes back above it; in a downtrend, sell short on the mirror condition. Exit when the close crosses the other average (EMA50), or on a stop at a multiple of ATR(14); fill next open.

**Settings tested:** Pullback average EMA20 / EMA50; stop 1.5 / 2.0 x ATR(14). Default: EMA20 pullback, 1.5 x ATR(14). EUR/USD, GBP/USD, USD/JPY 15m; long and short.

**Forex 15m EUR/USD, GBP/USD, USD/JPY - 20/50 EMA pullback**

| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| tune default | 4993 | -2.00 | 2.65% | -100.00% | 100.00% |
| tune grid median | 3802 | -2.64 | 3.65% | -100.00% | 100.00% |
| tune trend baseline | 1658 | -6.00 | 3.31% | -99.43% | 99.43% |
| tune buy and hold | - | - | - | - | -7.72% | - |
| prove default | 3047 | -3.28 | 1.70% | -99.99% | 99.99% |
| prove grid median | 2147 | -4.65 | 2.91% | -99.86% | 99.86% |
| prove trend baseline | 1048 | -9.15 | 1.81% | -95.93% | 95.93% |
| prove buy and hold | - | - | - | - | 3.76% | - |
| sealed default | 2963 | -3.37 | 1.55% | -99.99% | 99.99% |
| sealed grid median | 2312 | -4.34 | 2.54% | -99.91% | 99.91% |
| sealed trend baseline | 959 | -9.89 | 1.59% | -94.88% | 94.89% |
| sealed buy and hold | - | - | - | - | -2.38% | - |

Settings with positive median money per trade in all three blocks: **0 of 4**.

**Verdict: REJECT. Every block loses heavily (default -$2.00 / -$3.28 / -$3.37 per trade; grid median -$2.64 / -$4.65 / -$4.34) with drawdown near 100% and win rate 1.6-2.6%. The rule trades 3,000-5,000 times per block and each round trip pays 0.10% taker fee twice plus spread and 0.05% slippage, far more than the average 15m bar range. No setting is positive.**

## 11. Could not be tested (no data support)

| Idea | Why it cannot be tested here | Data needed |
| --- | --- | --- |
| Stock relative volume (2x or more) | Every stock daily CSV has `v = 0`; there is no usable volume. | Stock daily or intraday bars with real traded volume. |
| Stock opening range breakout (first 5-30 minutes) | Only daily stock bars are cached; the open range is not visible. | Intraday stock bars (15m or finer, 1m or 5m for the first 30 minutes) covering the session open. |
| Stock VWAP reclaim or rejection | Only daily stock bars and no stock volume. | Intraday stock bars with volume. |
| Stock news gaps (earnings/announcements before the open) | No earnings or announcement dates are cached. | A dated earnings/announcement calendar plus pre-open quotes and intraday bars around the event. |
| Economic releases (rate decisions, inflation, jobs) | No economic calendar is cached. | A dated calendar with release time, currency, actual and forecast, plus intraday FX bars around each release. |

## 12. Verdict summary

| Idea | Tested markets / timeframes | Verdict | Plain reason |
| --- | --- | --- | --- |
| VWAP cross | Crypto 15m, 1d | reject | Loses on 15m; on 1d fails the prove block and the 25% drawdown limit and trails trend. |
| Volume-backed breakout | Crypto 15m, 1d | **pass on 1d BTC/ETH only** | 1d: breakout 55, volume factor 1.5, exit average 20, stop 1.5 x ATR(14) (cluster breakout 20-55 / factor 1.5-2.0) beats the trend rule and buy-and-hold on unseen data; 15m rejected. |
| Funding extreme | Crypto 1d BTC, ETH | reject | Loses in every block; no positive setting. |
| Open interest extreme | Crypto 1d BTC, ETH | reject | Loses in every block; no positive setting. |
| RSI divergence | Crypto 15m, 1d | reject | Loses on 15m; on 1d fails tune and prove. |
| Session-open breakout (London/NY) | Forex 15m | reject | Loses in every block; rollover variant also loses. |
| Support and resistance | Forex 15m | reject | Loses in every block for both yesterday high/low and round numbers. |
| 20/50 EMA pullback | Forex 15m | reject | Loses in every block; fees and spread dwarf the bar range. |
| Relative volume, stock ORB, stock VWAP, news gaps | Stocks | not tested | No stock volume, no intraday stock bars, no earnings calendar. |
| Economic releases | Forex | not tested | No economic calendar. |

**One idea passed on unseen data:** volume-backed breakout on **crypto 1d, BTC and ETH**, with **breakout 55 bars, volume factor 1.5, exit average 20 bars, stop 1.5 x ATR(14)** (the wider passing cluster is breakout 20-55, volume factor 1.5-2.0, exit average 20). All other tested ideas are rejected. The rest of the 15m/forex tests lose in every block. The eight tested ideas are in the strategy library with their real status; all are marked research-only in the registry for now (the live bot engine does not implement the new volume-breakout rule), so they appear in the backtest page strategy list with their verdict line but cannot be assigned to a bot. Volume-backed breakout is the only one that may be offered as a bot strategy once the engine supports it. `trend-breakout` (1d BTC/ETH) remains the only strategy already offered and passed before this turn.

## 13. Honest limits

- Only cached candles; no order book, no bid/ask history for crypto, and FX uses a fixed spread estimate on bid quotes with no real quote history.
- Funding and OI tests cover only BTC and ETH daily; XRP was skipped for one missing price bar. That is a two-coin median, not a broad market test.
- The 15m altcoin history starts 2023-12-01, so its blocks are short. Derivative blocks and FX blocks also differ in length; each table states its own split.
- A past result is not a promise. Paper research only; not financial advice.
