# Forex opening range breakout (ORB): test and verdict

**Verdict: REJECT** — all 24 tested settings lose money after the fixed spread estimate and 0.05% slippage per fill; the default rule has a median return of -72.57% across EUR/USD, GBP/USD and USD/JPY, no proposal is made and the sealed slice confirms the loss. One reason: the edge is not there after cost.

This report is research only. It does not change fees, risk, leverage or any live bot, and it does not promote a bot. The rule is implemented in `bt_engine.py` (`simulate_orb`), mirrored in `docs/backtest-engine.js` (`simulateOrb`) for the backtest page, and available to the research loop as rule `orb` on market `forex`, timeframe `15m`. A disabled profile/bot `forex-orb` is in `profiles.py` and `data/bots.json` (`enabled: false`).

## 1. Data, day open and costs

| Data | Range (UTC) | Bars | Spread estimate | Holes |
| --- | --- | ---: | ---: | --- |
| `data/backtest/EURUSD_15.csv` | 2021-01-03 22:00 to 2026-11-13 21:45 | 142,984 | 0.8 pips | 707 gaps / 3,592 missing 15m bars |
| `data/backtest/GBPUSD_15.csv` | 2021-01-03 22:00 to 2026-11-13 21:45 | 142,906 | 1.2 pips | 702 gaps / 3,632 missing 15m bars |
| `data/backtest/USDJPY_15.csv` | 2021-01-03 22:00 to 2026-11-13 21:45 | 142,900 | 1.0 pips | 708 gaps / 3,646 missing 15m bars |

- **Day open:** 17:00 New York. On the fixed UTC grid in this data that is **22:00 UTC** (17:00 New York standard). On the page this is shown in New Zealand time: **about 11:00 NZ in summer (NZDT) and 10:00 NZ in winter (NZST)**. The data does not shift for New York daylight saving; the fixed 22:00 UTC boundary is used in every test, so in the New York summer the real 17:00 open is 21:00 UTC. This is a known approximation and it does not change the verdict.
- **Known holes:** missing 15m bars are never filled or invented. The band needs every 15m bar in its window; if any is missing the day is skipped with reason `missing_band`. A missing opening bar is `missing_open`; a session with no bars is `no_session_bars`. ATR uses only the valid 15m bars before the open.
- **Cost:** the data is HistData.com free ASCII M1 **bid** quotes. **The FX ask is modelled from a fixed spread estimate, not real quote history**: ask = bid + spread (EUR/USD 0.8, GBP/USD 1.2, USD/JPY 1.0 pips). Each fill also pays **0.05% slippage**: long entry at ask plus slippage; long exit at bid minus slippage; short entry at bid minus slippage; short exit at ask plus slippage. There is **no 0.40% taker fee** for FX ORB; the platform fee constants (`0.40%` taker, `0.16%` maker, `0.05%` slippage) are unchanged for the existing rules.
- **Sizing and checks:** each pair has its own $10,000 paper wallet. Risk target is 1% of that wallet to the stop; quantity follows stop distance and is then capped by the existing 1x leverage / cash limit and the 1.6x liquidation gap check. At 1x the tight band stop usually hits the cash cap: the average planned-at-stop risk was 0.24% of the wallet (median 0.22%), not 1%. This is the platform's leverage check working, not a loosened rule; it makes the test conservative.

## 2. Rule tested

1. Day start 22:00 UTC, Sunday-Thursday (the trading week opens Sunday 22:00 UTC and closes Friday).
2. Band = high and low of the last two candles of the previous day. Candle size is a setting: 15m (30m band), 1h (2h band, default) or 4h (8h band).
3. Skip the day if the open gaps outside the band (`open_gap`), if the first 15m candle ranges through both lines so direction cannot be resolved (`ambiguous_first_candle`), if the band width is more than 6.0 x ATR(14) (`band_too_wide`), if band bars are missing (`missing_band`), or if no 15m close breaks out (`no_breakout`).
4. Entry on the first 15m close outside the band after the open, in the direction of that close. Fill at the close plus spread/slippage as above. One trade per pair per day; no re-entry after a stop.
5. Stop at the other side of the band by default; alternative setting ATR(14) x 1.5 of recent 15m candles. Target settings are 1.5x, 2x and 3x the stop distance; a separate setting exits at the day close (default). A target exit uses the stop multiple in bid-price terms. Stops are checked before targets inside a candle.
6. Day close exit is the last valid 15m bar before the next 22:00 UTC open (normally 21:45 UTC). Open positions are not carried overnight and no swap/rollover is charged.

## 3. Default rule: full range, after spread

Default: two 1-hour band candles, stop at the other side of the band, exit at day close, max band 6.0 x ATR(14), ATR(14), 1% risk, 1x leverage. Full range 2021-01-03 to 2026-11-13 (1,530 candidate session days per pair).

| Pair | Return | Final equity | Trades | Trades / year | Win rate | Avg win | Avg loss | Profit factor | Worst drawdown | Buy and hold | Beats buy and hold? |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| EUR/USD | -74.72% | $2,528 | 1107 | 188.9 | 15.2% | $20.72 | $11.66 | 0.32 | 74.78% | -9.90% | no |
| GBP/USD | -72.57% | $2,743 | 1104 | 188.4 | 18.3% | $21.16 | $12.78 | 0.37 | 72.62% | -3.22% | no |
| USD/JPY | -63.67% | $3,633 | 1073 | 183.1 | 20.1% | $30.96 | $15.23 | 0.51 | 63.77% | +54.73% | no |
| **Median / all pairs** | **-72.57%** | | **3284** | **186.8 per pair** | **17.8%** | **$24.65** | **$13.17** | | | | **0 of 3 pairs beat buy and hold** |

Default distribution facts:

- Median return across the three pairs: **-72.57%**; range -74.72% to -63.67%.
- Pairs beating buy and hold: **0 of 3** (buy and hold: EUR/USD -9.90%, GBP/USD -3.22%, USD/JPY +54.73%).
- Pair-years (3 pairs x 6 calendar years, 2026 partial) beating buy and hold: **0 of 18**.
- Win rate: median pair 18.3% (range 15.2% to 20.1%).
- Exit kinds across all pairs: day_close 721, stop 2559, stop_gap 4. Most trades hit the opposite side of the small band; the few day-close winners are not enough to pay for the losses.
- Worst drawdown: median pair 72.6%, worst 74.8%.

### Year by pair: ORB vs buy and hold

| Pair | Year | ORB after spread | Buy and hold | ORB beats B&H? |
| --- | ---: | ---: | ---: | --- |
| EUR/USD | 2021 | -17.08% | -7.05% | no |
| EUR/USD | 2022 | -22.55% | -5.86% | no |
| EUR/USD | 2023 | -16.26% | +3.24% | no |
| EUR/USD | 2024 | -25.00% | -6.25% | no |
| EUR/USD | 2025 | -18.52% | +13.50% | no |
| EUR/USD | 2026 | -23.06% | -6.19% | no |
| GBP/USD | 2021 | -22.67% | -0.94% | no |
| GBP/USD | 2022 | -20.93% | -10.55% | no |
| GBP/USD | 2023 | -13.85% | +5.50% | no |
| GBP/USD | 2024 | -21.15% | -1.66% | no |
| GBP/USD | 2025 | -18.22% | +7.69% | no |
| GBP/USD | 2026 | -19.25% | -1.89% | no |
| USD/JPY | 2021 | -19.50% | +11.52% | no |
| USD/JPY | 2022 | -5.32% | +13.99% | no |
| USD/JPY | 2023 | -7.15% | +7.79% | no |
| USD/JPY | 2024 | -22.40% | +11.61% | no |
| USD/JPY | 2025 | -18.61% | -0.34% | no |
| USD/JPY | 2026 | -18.73% | +2.02% | no |

## 4. Small grid: band candle size x stop mode x target/exit (24 settings)

All 24 settings were run over the full range with the fixed spread estimate and 0.05% slippage per fill. The table shows each pair's return after cost, the median across pairs, total trades, median pair win rate, worst pair drawdown, and how many of the 3 pairs beat buy and hold.

| Band | Stop | Exit / target | EUR/USD | GBP/USD | USD/JPY | Median | Trades (E/G/J) | Trades/yr | Win rate (median) | Worst DD | Pairs beating B&H |
| ---: | --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 240m | atr | day close | -3.34% | -9.93% | -2.71% | -3.34% | 48/109/106 | 44.9 | 11.3% | 10.0% | 1/3 |
| 240m | atr | 3x stop | -3.74% | -9.72% | -8.84% | -8.84% | 48/109/106 | 44.9 | 11.0% | 9.7% | 1/3 |
| 240m | atr | 2x stop | -4.55% | -11.07% | -9.89% | -9.89% | 48/109/106 | 44.9 | 9.4% | 11.1% | 1/3 |
| 240m | atr | 1.5x stop | -5.04% | -11.67% | -10.17% | -10.17% | 48/109/106 | 44.9 | 7.5% | 11.7% | 1/3 |
| 240m | band | day close | -12.36% | -17.90% | -8.21% | -12.36% | 88/148/185 | 71.8 | 29.7% | 17.9% | 0/3 |
| 240m | band | 2x stop | -10.32% | -17.23% | -12.56% | -12.56% | 88/148/185 | 71.8 | 32.4% | 17.3% | 0/3 |
| 240m | band | 3x stop | -12.63% | -18.17% | -10.75% | -12.63% | 88/148/185 | 71.8 | 29.7% | 18.2% | 0/3 |
| 240m | band | 1.5x stop | -10.43% | -16.89% | -14.20% | -14.20% | 88/148/185 | 71.8 | 34.5% | 16.9% | 0/3 |
| 15m | atr | 3x stop | -43.67% | -54.13% | -46.27% | -46.27% | 506/698/603 | 308.4 | 6.4% | 54.1% | 0/3 |
| 15m | atr | day close | -41.89% | -54.26% | -46.57% | -46.57% | 506/698/603 | 308.4 | 4.0% | 54.3% | 0/3 |
| 60m | atr | 3x stop | -43.93% | -53.59% | -46.85% | -46.85% | 530/695/630 | 316.6 | 6.8% | 53.6% | 0/3 |
| 15m | atr | 2x stop | -44.01% | -54.54% | -47.09% | -47.09% | 506/698/603 | 308.4 | 4.4% | 54.6% | 0/3 |
| 60m | atr | day close | -44.51% | -53.18% | -47.09% | -47.09% | 530/695/630 | 316.6 | 4.2% | 53.2% | 0/3 |
| 60m | atr | 2x stop | -44.42% | -54.26% | -47.55% | -47.55% | 530/695/630 | 316.6 | 5.7% | 54.3% | 0/3 |
| 15m | atr | 1.5x stop | -43.83% | -54.92% | -47.94% | -47.94% | 506/698/603 | 308.4 | 3.6% | 54.9% | 0/3 |
| 60m | atr | 1.5x stop | -44.36% | -54.24% | -48.33% | -48.33% | 530/695/630 | 316.6 | 4.3% | 54.2% | 0/3 |
| 15m | band | 3x stop | -69.63% | -70.67% | -68.45% | -69.63% | 1071/1078/1005 | 538.2 | 19.9% | 70.7% | 0/3 |
| 15m | band | 2x stop | -69.79% | -70.66% | -69.29% | -69.79% | 1071/1078/1005 | 538.2 | 18.4% | 70.7% | 0/3 |
| 15m | band | 1.5x stop | -69.98% | -71.08% | -69.87% | -69.98% | 1071/1078/1005 | 538.2 | 13.6% | 71.1% | 0/3 |
| 60m | band | 1.5x stop | -71.50% | -72.90% | -67.41% | -71.50% | 1107/1104/1073 | 560.4 | 32.4% | 73.0% | 0/3 |
| 15m | band | day close | -71.51% | -72.73% | -68.35% | -71.51% | 1071/1078/1005 | 538.2 | 9.6% | 72.7% | 0/3 |
| 60m | band | 3x stop | -74.49% | -71.97% | -65.77% | -71.97% | 1107/1104/1073 | 560.4 | 25.5% | 74.5% | 0/3 |
| 60m | band | day close | -74.72% | -72.57% | -63.67% | -72.57% | 1107/1104/1073 | 560.4 | 18.3% | 74.8% | 0/3 |
| 60m | band | 2x stop | -72.60% | -73.30% | -66.91% | -72.60% | 1107/1104/1073 | 560.4 | 30.0% | 73.4% | 0/3 |

Grid distribution and best-per-pair numbers after spread:

- Variant median returns: best -3.34%, median of the 24 medians -47.09%, worst -72.60%. Settings with a positive median return: **0 of 24**.
- Pair-variant returns beating buy and hold: **4 of 72**.
- Best per pair (least bad setting; all still losses):
  - **EUR/USD: -3.34%** — 240m band, atr stop, day close (48 trades, 12.5% win rate, 3.5% max drawdown).
  - **GBP/USD: -9.72%** — 240m band, atr stop, 3x stop (109 trades, 11.0% win rate, 9.7% max drawdown).
  - **USD/JPY: -2.71%** — 240m band, atr stop, day close (106 trades, 11.3% win rate, 5.0% max drawdown).
- The 4h band settings look least bad only because most days are skipped for `missing_band` (an 8h band needs 32 consecutive valid 15m bars, and the HistData holes make that rare): they trade far fewer days and still lose. None of the 24 settings makes money, so there is no plateau to promote and no robustness candidate.

## 5. Skipped days and reasons

Default rule (1h band candles). Counts are candidate session days (Sunday-Thursday 22:00 UTC starts) over the full range.

| Reason | EUR/USD | GBP/USD | USD/JPY | Total |
| --- | ---: | ---: | ---: | ---: |
| `missing_band` | 387 | 385 | 387 | 1159 |
| `no_session_bars` | 2 | 2 | 2 | 6 |
| `missing_open` | 2 | 5 | 3 | 10 |
| `open_gap` | 26 | 28 | 49 | 103 |
| `ambiguous_first_candle` | 1 | 5 | 8 | 14 |
| `band_too_wide` | 5 | 1 | 8 | 14 |
| **Total skipped** | **1306** | | | **1306** |

Days considered: 4590 total (1530 per pair); trades: 3284; total skips: 1306 (28.5% of candidate days). The largest skip reason is `missing_band` because known data holes fall inside many required band windows. A day is skipped, not filled or guessed. `no_breakout`, `invalid_stop` and `no_size` were zero in the default run.

| Band candle size | Trades | Days considered | missing_band | open_gap | ambiguous_first_candle | band_too_wide | missing_open / no_session / no_atr | no_breakout / invalid / no_size |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 15m | 3154 | 4590 | 514 | 317 | 479 | 0 | 126 | 0 |
| 60m | 3284 | 4590 | 1159 | 103 | 14 | 14 | 16 | 0 |
| 240m | 421 | 4590 | 1229 | 8 | 0 | 2915 | 7 | 10 |

## 6. Effect of spread

Default rule run three ways: spread = 0 (no spread charged), 1x (the fixed spread estimate from the data) and 2x that estimate. Slippage stays at 0.05% per fill in all three.

| Spread case | EUR/USD | GBP/USD | USD/JPY | Median |
| --- | ---: | ---: | ---: | ---: |
| 0x (no spread) | -72.62% | -69.63% | -60.72% | -69.63% |
| 1x estimate (reported) | -74.72% | -72.57% | -63.67% | -72.57% |
| 2x estimate | -76.66% | -75.23% | -66.40% | -75.23% |

Spread matters but does not flip the sign: moving from 0x to 1x costs about 1 to 3 percentage points per pair over the full range, and doubling it costs another 1.5 to 3 points. The 0.05% slippage per fill is much larger than the 0.8-1.2 pip spread on these tight band stops (0.05% of EUR/USD near 1.10 is about 5.5 pips per fill). The rule loses money even with zero spread, so the verdict is not a spread-data artefact.

## 7. Sealed slice (opened once) and robustness

The research loop splits the ORB time axis into tune (oldest half), prove (next quarter) and sealed (last quarter). The search uses only tune + prove, and the sealed slice was opened **once** for this report after the grid was fixed: **2025-05-27T22:03:45Z to 2026-11-13T22:00:00Z**. No setting was tuned on it.

| Pair | Sealed return | Trades | Win rate | Worst drawdown |
| --- | ---: | ---: | ---: | ---: |
| EUR/USD | -34.23% | 300 | 15.0% | 34.23% |
| GBP/USD | -29.60% | 292 | 18.8% | 29.60% |
| USD/JPY | -30.40% | 295 | 18.3% | 30.40% |
| **Median** | **-30.40%** | | | |

Sealed slice result: all three pairs lose money in the held-back last quarter too. The research loop `search` run for rule `orb` (24-variant space, tune/prove only) found no setting that made money on both tune and prove, so it wrote **no proposal** (`spike`/no-edge). Per the playbook, the five robustness tests (new seeds, new block splits, wider neighbours, cost attack, sealed win split) are only run on a setting that looks good; there is none here. The cost attack would only make these negative results worse, so it was not run. No PROMOTE or HOLD is possible.

## 8. Honest limits

- HistData free bid quotes with a fixed spread estimate and known source holes; the ask is not real quote history.
- Fixed 22:00 UTC day boundary instead of a New York daylight-saving-aware 17:00 boundary; close is the last 15m bar before 22:00 UTC, not an exact 22:00 auction.
- No swap/rollover, commissions, weekend gap risk or real slippage distribution; slippage is a flat 0.05% per fill as requested, which is large for FX.
- 1x leverage and the cash cap mean realised risk is usually below the 1% target; higher leverage would make the losses larger, not smaller, and the existing checks were kept.
- One trade per pair per day; overlapping pairs are treated as independent wallets per pair, not one portfolio.
- Past results are not a forecast. Paper only. Not financial advice.

**Verdict: REJECT** — no tested setting (default or 24-variant grid) made money after the fixed spread estimate and 0.05% slippage per fill; default median -72.57% vs buy and hold; sealed slice also negative; no robustness candidate.
