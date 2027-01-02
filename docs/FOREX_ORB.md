# Forex opening range breakout (ORB): test and verdict

**Verdict: REJECT** — all 24 tested settings lose money after the fixed spread estimate and 0.05% slippage per fill; the default rule has a median return of -72.47% across EUR/USD, GBP/USD and USD/JPY, no proposal is made and the sealed slice confirms the loss. One reason: the edge is not there after cost.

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
4. Entry signal on the first 15m close outside the band after the open, in the direction of that close. Fill at the NEXT valid 15m candle's open plus spread/slippage as above (no fill if the signal is on the last candle of the session). One trade per pair per day; no re-entry after a stop.
5. Stop at the other side of the band by default; alternative setting ATR(14) x 1.5 of recent 15m candles. Target settings are 1.5x, 2x and 3x the stop distance; a separate setting exits at the day close (default). A target exit uses the stop multiple in bid-price terms. Stops are checked before targets inside a candle.
6. Day close exit is the last valid 15m bar before the next 22:00 UTC open (normally 21:45 UTC). Open positions are not carried overnight and no swap/rollover is charged.

## 3. Default rule: full range, after spread

Default: two 1-hour band candles, stop at the other side of the band, exit at day close, max band 6.0 x ATR(14), ATR(14), 1% risk, 1x leverage. Full range 2021-01-03 to 2026-11-13 (1,530 candidate session days per pair).

| Pair | Return | Final equity | Trades | Trades / year | Win rate | Avg win | Avg loss | Profit factor | Worst drawdown | Buy and hold | Beats buy and hold? |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| EUR/USD | -74.69% | $2,531 | 1107 | 188.9 | 15.3% | $20.61 | $11.68 | 0.32 | 74.76% | -9.90% | no |
| GBP/USD | -72.47% | $2,753 | 1104 | 188.4 | 18.3% | $21.19 | $12.78 | 0.37 | 72.52% | -3.22% | no |
| USD/JPY | -63.62% | $3,638 | 1073 | 183.1 | 20.1% | $31.00 | $15.24 | 0.51 | 63.72% | +54.73% | no |
| **Median / all pairs** | **-72.47%** | | **3284** | **186.8 per pair** | **17.9%** | **$24.63** | **$13.18** | | | | **0 of 3 pairs beat buy and hold** |

Default distribution facts:

- Median return across the three pairs: **-72.47%**; range -74.69% to -63.62%.
- Pairs beating buy and hold: **0 of 3** (buy and hold: EUR/USD -9.90%, GBP/USD -3.22%, USD/JPY +54.73%).
- Pair-years (3 pairs x 6 calendar years, 2026 partial) beating buy and hold: **0 of 18**.
- Win rate: median pair 18.3% (range 15.3% to 20.1%).
- Exit kinds across all pairs: day_close 721, stop 2559, stop_gap 4. Most trades hit the opposite side of the small band; the few day-close winners are not enough to pay for the losses.
- Worst drawdown: median pair 72.5%, worst 74.8%.

### Year by pair: ORB vs buy and hold

| Pair | Year | ORB after spread | Buy and hold | ORB beats B&H? |
| --- | ---: | ---: | ---: | --- |
| EUR/USD | 2021 | -17.06% | -7.05% | no |
| EUR/USD | 2022 | -22.53% | -5.86% | no |
| EUR/USD | 2023 | -16.27% | +3.24% | no |
| EUR/USD | 2024 | -24.99% | -6.25% | no |
| EUR/USD | 2025 | -18.52% | +13.50% | no |
| EUR/USD | 2026 | -23.04% | -6.19% | no |
| GBP/USD | 2021 | -22.67% | -0.94% | no |
| GBP/USD | 2022 | -20.82% | -10.55% | no |
| GBP/USD | 2023 | -13.80% | +5.50% | no |
| GBP/USD | 2024 | -21.13% | -1.66% | no |
| GBP/USD | 2025 | -18.14% | +7.69% | no |
| GBP/USD | 2026 | -19.21% | -1.89% | no |
| USD/JPY | 2021 | -19.46% | +11.52% | no |
| USD/JPY | 2022 | -5.30% | +13.99% | no |
| USD/JPY | 2023 | -7.14% | +7.79% | no |
| USD/JPY | 2024 | -22.40% | +11.61% | no |
| USD/JPY | 2025 | -18.58% | -0.34% | no |
| USD/JPY | 2026 | -18.71% | +2.02% | no |

## 4. Small grid: band candle size x stop mode x target/exit (24 settings)

All 24 settings were run over the full range with the fixed spread estimate and 0.05% slippage per fill. The table shows each pair's return after cost, the median across pairs, total trades, median pair win rate, worst pair drawdown, and how many of the 3 pairs beat buy and hold.

| Band | Stop | Exit / target | EUR/USD | GBP/USD | USD/JPY | Median | Trades (E/G/J) | Trades/yr | Win rate (median) | Worst DD | Pairs beating B&H |
| ---: | --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 240m | atr | day close | -7.39% | -14.29% | -10.64% | -10.64% | 88/148/185 | 71.8 | 6.5% | 14.3% | 1/3 |
| 240m | band | 1.5x stop | -11.59% | -17.33% | -11.84% | -11.84% | 88/148/185 | 71.8 | 29.7% | 17.4% | 0/3 |
| 240m | band | day close | -12.34% | -17.89% | -8.23% | -12.34% | 88/148/185 | 71.8 | 29.7% | 17.9% | 0/3 |
| 240m | band | 3x stop | -12.34% | -17.77% | -7.98% | -12.34% | 88/148/185 | 71.8 | 29.7% | 17.8% | 0/3 |
| 240m | band | 2x stop | -12.47% | -17.76% | -10.00% | -12.47% | 88/148/185 | 71.8 | 29.7% | 17.8% | 0/3 |
| 240m | atr | 3x stop | -6.60% | -13.54% | -13.75% | -13.54% | 88/148/185 | 71.8 | 6.5% | 13.8% | 1/3 |
| 240m | atr | 2x stop | -7.52% | -13.74% | -15.30% | -13.74% | 88/148/185 | 71.8 | 6.8% | 15.3% | 1/3 |
| 240m | atr | 1.5x stop | -7.95% | -13.89% | -15.94% | -13.89% | 88/148/185 | 71.8 | 7.0% | 15.9% | 1/3 |
| 15m | atr | 3x stop | -67.68% | -69.23% | -65.31% | -67.68% | 1071/1078/1005 | 538.2 | 2.9% | 69.2% | 0/3 |
| 15m | atr | day close | -68.33% | -69.80% | -65.33% | -68.33% | 1071/1078/1005 | 538.2 | 2.3% | 69.8% | 0/3 |
| 15m | atr | 2x stop | -68.76% | -69.81% | -65.68% | -68.76% | 1071/1078/1005 | 538.2 | 3.3% | 69.8% | 0/3 |
| 15m | atr | 1.5x stop | -68.86% | -70.04% | -66.09% | -68.86% | 1071/1078/1005 | 538.2 | 3.9% | 70.0% | 0/3 |
| 60m | atr | 3x stop | -68.96% | -70.03% | -67.18% | -68.96% | 1107/1104/1073 | 560.4 | 3.0% | 70.0% | 0/3 |
| 15m | band | 3x stop | -69.25% | -71.96% | -66.77% | -69.25% | 1071/1078/1005 | 538.2 | 10.2% | 72.0% | 0/3 |
| 60m | atr | 2x stop | -69.46% | -69.93% | -66.70% | -69.46% | 1107/1104/1073 | 560.4 | 3.8% | 69.9% | 0/3 |
| 60m | atr | day close | -70.09% | -69.52% | -67.50% | -69.52% | 1107/1104/1073 | 560.4 | 2.6% | 70.1% | 0/3 |
| 60m | atr | 1.5x stop | -69.66% | -69.96% | -67.76% | -69.66% | 1107/1104/1073 | 560.4 | 4.6% | 70.0% | 0/3 |
| 15m | band | 2x stop | -70.53% | -72.51% | -68.06% | -70.53% | 1071/1078/1005 | 538.2 | 11.2% | 72.5% | 0/3 |
| 15m | band | 1.5x stop | -70.59% | -72.85% | -67.64% | -70.59% | 1071/1078/1005 | 538.2 | 12.5% | 72.9% | 0/3 |
| 60m | band | 2x stop | -73.43% | -71.18% | -64.33% | -71.18% | 1107/1104/1073 | 560.4 | 19.9% | 73.5% | 0/3 |
| 15m | band | day close | -71.49% | -72.66% | -68.34% | -71.49% | 1071/1078/1005 | 538.2 | 9.6% | 72.7% | 0/3 |
| 60m | band | 3x stop | -74.20% | -72.29% | -62.75% | -72.29% | 1107/1104/1073 | 560.4 | 18.7% | 74.3% | 0/3 |
| 60m | band | 1.5x stop | -73.98% | -72.41% | -65.63% | -72.41% | 1107/1104/1073 | 560.4 | 21.0% | 74.1% | 0/3 |
| 60m | band | day close | -74.69% | -72.47% | -63.62% | -72.47% | 1107/1104/1073 | 560.4 | 18.3% | 74.8% | 0/3 |

Grid distribution and best-per-pair numbers after spread:

- Variant median returns: best -10.64%, median of the 24 medians -68.91%, worst -72.47%. Settings with a positive median return: **0 of 24**.
- Pair-variant returns beating buy and hold: **4 of 72**.
- Best per pair (least bad setting; all still losses):
  - **EUR/USD: -6.60%** — 240m band, atr stop, 3x stop (88 trades, 6.8% win rate, 6.6% max drawdown).
  - **GBP/USD: -13.54%** — 240m band, atr stop, 3x stop (148 trades, 6.1% win rate, 13.6% max drawdown).
  - **USD/JPY: -7.98%** — 240m band, band stop, 3x stop (185 trades, 34.6% win rate, 9.3% max drawdown).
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
| 0x (no spread) | -72.59% | -69.52% | -60.66% | -69.52% |
| 1x estimate (reported) | -74.69% | -72.47% | -63.62% | -72.47% |
| 2x estimate | -76.63% | -75.14% | -66.35% | -75.14% |

Spread matters but does not flip the sign: moving from 0x to 1x costs about 1 to 3 percentage points per pair over the full range, and doubling it costs another 1.5 to 3 points. The 0.05% slippage per fill is much larger than the 0.8-1.2 pip spread on these tight band stops (0.05% of EUR/USD near 1.10 is about 5.5 pips per fill). The rule loses money even with zero spread, so the verdict is not a spread-data artefact.

## 7. Sealed slice (opened once) and robustness

The research loop splits the ORB time axis into tune (oldest half), prove (next quarter) and sealed (last quarter). The search uses only tune + prove, and the sealed slice was opened **once** for this report after the grid was fixed: **2025-05-27T22:03:45Z to 2026-11-13T22:00:00Z**. No setting was tuned on it.

| Pair | Sealed return | Trades | Win rate | Worst drawdown |
| --- | ---: | ---: | ---: | ---: |
| EUR/USD | -34.20% | 300 | 15.0% | 34.20% |
| GBP/USD | -29.48% | 292 | 18.8% | 29.48% |
| USD/JPY | -30.36% | 295 | 18.3% | 30.36% |
| **Median** | **-30.36%** | | | |

Sealed slice result: all three pairs lose money in the held-back last quarter too. The research loop `search` run for rule `orb` (24-variant space, tune/prove only) found no setting that made money on both tune and prove, so it wrote **no proposal** (`spike`/no-edge). Per the playbook, the five robustness tests (new seeds, new block splits, wider neighbours, cost attack, sealed win split) are only run on a setting that looks good; there is none here. The cost attack would only make these negative results worse, so it was not run. No PROMOTE or HOLD is possible.

## 8. Honest limits

- HistData free bid quotes with a fixed spread estimate and known source holes; the ask is not real quote history.
- Fixed 22:00 UTC day boundary instead of a New York daylight-saving-aware 17:00 boundary; close is the last 15m bar before 22:00 UTC, not an exact 22:00 auction.
- No swap/rollover, commissions, weekend gap risk or real slippage distribution; slippage is a flat 0.05% per fill as requested, which is large for FX.
- 1x leverage and the cash cap mean realised risk is usually below the 1% target; higher leverage would make the losses larger, not smaller, and the existing checks were kept.
- One trade per pair per day; overlapping pairs are treated as independent wallets per pair, not one portfolio.
- Past results are not a forecast. Paper only. Not financial advice.

**Verdict: REJECT** — no tested setting (default or 24-variant grid) made money after the fixed spread estimate and 0.05% slippage per fill; default median -72.47% vs buy and hold; sealed slice also negative; no robustness candidate.
