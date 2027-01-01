# Parameter search: all trade-changing fields

Date: 2027-01-01. Read-only research. No live bot, paper test, or registry status was changed.

The Backtest page **Find best settings** button and `tools/parameter_search.js` now run the same wider search: 13 trade-changing fields, wide value lists, a 480-setting budget, and a coarse -> coordinate -> neighbours refinement. This study ran that search on every cached BTC, ETH, XRP and SOL series (13 markets/timeframes) with fixed real costs. **No market/timeframe produced a setting family that passed unseen data.** The registry is unchanged.

## What is searched

The trend rule (both `trend-breakout` and `trend-volume-gated`) searches every setting in its strategy schema, plus the volume gate fields that live configs can carry:

| Field | Values | Range / reason |
|---|---|---|
| Entry average (`entry_ma`, schema alias `ma_period`) | every whole bar 5..200 | 196 values. Below 5 is noise; above 200 on the shortest history (1d 2016-2026 has ~3,800 bars; 15m files have ~35k) leaves too few trades or is slower than the trend it measures. |
| Exit average (`exit_ma`) | every whole bar 5..200 | 196 values. Same reason as the entry average. |
| Entry type (`entry_type`) | `breakout`, `cross` | Breakout is the live default (fresh N-bar high). Cross needs a close crossing from at/below the entry average to above it while the average rises. |
| Breakout lookback (`breakout`) | every whole bar 5..100 | 96 values. 5 is the shortest usable prior-high window; above 100 bars is a long trend filter already covered by the averages. |
| Slope lookback (`slope_lb`) | every whole bar 2..30 | 29 values. 2 is the smallest slope comparison; above 30 bars is slower than typical swing entries. |
| ATR period (`atr_period`) | 7, 10, 14, 20, 30 | Standard ATR lengths: fast, common, medium, slow. |
| Stop type (`stop_mode`) | `atr`, `pct` | ATR multiple or fixed percent of entry. |
| Stop factor (`stop_value`) | 1 to 6 in 0.5 steps | 11 values. For `atr` mode this is 1x..6x ATR; for `pct` mode it is 1%..6% below entry. |
| Take profit (`take_profit_r`) | 0, 1.5, 2, 3 | 0 = off; others exit at the next candle open after price reaches that multiple of stop distance. |
| Volume gate (`volume_gate`) | off, on | Signal bar volume must beat its rolling average times the factor. Off by default on `trend-breakout`; on by default on `trend-volume-gated`. |
| Volume average (`volume_lookback`) | every whole bar 5..100 | 96 values. Matches the 5..100 bar lookback rationale; volume averages shorter than 5 are too jumpy, longer than 100 too slow. |
| Volume factor (`volume_factor`) | 1.0..3.0 in 0.1 steps | 21 values. Above 3x average volume is too rare for the 10-trade minimum. |
| Volume direction (`volume_direction`) | off, on | On also needs volume above the prior bar and close at/above open. |

ORB also searches its tunable schema fields: band candle size (15/60/240m), stop (other side of band, or ATR multiples covering stop_mode/stop_atr), ATR period, exit target and max band width. `band_candles` is fixed at 2 by the schema and engine, so it is not varied.

A Python test (`tests/test_backtest_search.py::SearchSpaceAndSweepTests::test_every_trade_changing_schema_field_is_in_the_search_space`) walks `strategies.json` and fails if any trade-changing schema field is missing from the browser search space.

## Fixed at the owner's real numbers

These are **not** search dimensions and never vary during a run:

- Risk per trade: 1.00% of equity (`MAX_RISK_PCT` cap unchanged).
- Fee per venue: from the page data / instrument default settings. Coinbase Exchange 0.60% taker for BTC/ETH/XRP; Binance spot 0.10% taker for SOL. No maker-only or cheaper fee is tried.
- Slippage: measured page default 1.55 bps per fill (`0.000155`), the same value on every series and in the browser page. Never lowered.
- Starting balance: $10,000.

The search calls the same engine as the page (`docs/backtest-engine.js` / `bt_engine.py`): fees and slippage are charged on every fill, entries fill at the next candle open, stops are checked before trend exits. A browser/Python parity test runs the browser search and compares its train and holdout numbers with `bt_engine.simulate` on the same candles and settings.

## Budget and refinement

- Budget: **480 settings per run** (`MAX_CANDIDATES = 480`, `MIN_TUNE_BUDGET = 480`, `TUNE_BAR_BUDGET = 60,000,000` bars). Before this change the cap was 144 and often 48 on 15m.
- Stage 1, coarse sweep: 35% of the budget (~168 settings) sampled jointly with a fixed seed across few wide levels of every field. This finds the broad region without spending the budget on one corner.
- Stage 2, coordinate sweep: to 80% of the budget (~216 settings) around the best coarse point, refining one field at a time to its nearest untried values; when a field improves the best point, later fields recentre on the new point.
- Stage 3, neighbours: the rest (~96 settings) from one-field neighbours of the top few tune-ranked points, exploring nearby combinations.
- Validation: the current settings and the top 6 tune-ranked settings are run on 3 walk-forward unseen slices (each starts after all older history) and on the newest 30% holdout.
- Honest ranking and reject rules: at least 10 trades per block; profit factor above 1; total return after fees above 0; median trade after fees above 0; then rank by total return, profit factor, worst drawdown (lower is better), trades. A candidate must pass every walk-forward slice and the holdout, and beat current settings on the whole curve, PF, drawdown **and** median trade. A return win with a lower median is rejected, and a lucky single top score fails the unseen slices.
- Browser time limit: 12 seconds (`BROWSER_TIME_MS`). If the browser cannot finish, the search returns `incomplete: true`, shows the number of settings tried and the stage reached, offers **no** best setting and shows no unseen verdict. The results card says this plainly.
- Offline runner: `node tools/parameter_search.js [--only id,id] [--force]` saves `data/parameter_search_20270101.json` after every series, so a run can be chunked across turns. This run used 2 chunks (no temporary workflow).

## Results

Each row is one market/timeframe. Numbers are on the **newest 30% holdout (unseen)** after fees and slippage. "Tune pick" is the top tune-block setting that passed the tune block and was validated; where no setting passed tune, current settings are shown as the reference. No row has an offered setting because none beat current settings on every unseen test with a non-lower median.

| Market (TF) | Settings (tune pick / reference) | Trades | Median trade | Return | Profit factor | Max drawdown | Buy & hold | Verdict |
|---|---|---:|---:|---:|---:|---:|---:|---|
| BTC 15m | Current settings (no setting passed tune): `entry_ma=100, exit_ma=100, entry_type=breakout, breakout=55, slope_lb=5, ATR=14, stop=atr 3, take_profit_r=0, volume_gate=off, volume_lookback=20, volume_factor=1, volume_direction=off` | 43 | -1.59% | -21.62% | 0.18 | 22.93% | -38.82% | none: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return -21.62%, median trade -1.59%, profit factor 0.18, worst stretch 22.9%, 43 trades. The current settings did better than buy and hold on the same unseen data (-21.62% vs -38.82%). |
| BTC 1h | Current settings (no setting passed tune): `entry_ma=100, exit_ma=100, entry_type=breakout, breakout=55, slope_lb=5, ATR=14, stop=atr 3, take_profit_r=0, volume_gate=off, volume_lookback=20, volume_factor=1, volume_direction=off` | 23 | -2.50% | -5.24% | 0.70 | 11.69% | -38.21% | none: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return -5.24%, median trade -2.50%, profit factor 0.70, worst stretch 11.7%, 23 trades. The current settings did better than buy and hold on the same unseen data (-5.24% vs -38.21%). |
| BTC 4h | Tune pick: `entry_ma=73, exit_ma=66, entry_type=breakout, breakout=41, slope_lb=21, ATR=7, stop=atr 2.5, take_profit_r=0, volume_gate=on, volume_lookback=22, volume_factor=1.8, volume_direction=on` | 39 | -3.53% | -6.18% | 0.74 | 11.32% | +40.07% | none: Not offered: Failed walk-forward slices: profit factor 0.71 is not above 1 (does not make money after fees) |
| BTC 1d | Tune pick: `entry_ma=43, exit_ma=49, entry_type=breakout, breakout=73, slope_lb=2, ATR=7, stop=atr 3, take_profit_r=0, volume_gate=off, volume_lookback=46, volume_factor=1.9, volume_direction=off` | 7 | +16.09% | +8.17% | 7.07 | 2.67% | +42.65% | insufficient: Not offered: Failed walk-forward slices: too few trades: 8 (need 10) |
| ETH 15m | Current settings (no setting passed tune): `entry_ma=100, exit_ma=100, entry_type=breakout, breakout=55, slope_lb=5, ATR=14, stop=atr 3, take_profit_r=0, volume_gate=off, volume_lookback=20, volume_factor=1, volume_direction=off` | 46 | -1.91% | -26.19% | 0.11 | 27.24% | -38.82% | none: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return -26.19%, median trade -1.91%, profit factor 0.11, worst stretch 27.2%, 46 trades. The current settings did better than buy and hold on the same unseen data (-26.19% vs -38.82%). |
| ETH 1h | Tune pick: `entry_ma=33, exit_ma=144, entry_type=breakout, breakout=46, slope_lb=14, ATR=7, stop=pct 0.04, take_profit_r=1.5, volume_gate=on, volume_lookback=5, volume_factor=3, volume_direction=off` | 5 | -2.39% | -1.03% | 0.49 | 1.31% | -27.55% | none: Not offered: Failed walk-forward slices: too few trades: 5 (need 10) |
| ETH 4h | Tune pick: `entry_ma=134, exit_ma=100, entry_type=breakout, breakout=65, slope_lb=19, ATR=30, stop=atr 2.5, take_profit_r=0, volume_gate=on, volume_lookback=73, volume_factor=1.1, volume_direction=off` | 26 | -4.36% | +15.09% | 1.78 | 10.22% | -14.88% | none: Not offered: Failed walk-forward slices: median trade after fees is not above 0 (-4.36%) |
| ETH 1d | Tune pick: `entry_ma=62, exit_ma=144, entry_type=breakout, breakout=36, slope_lb=18, ATR=10, stop=atr 1, take_profit_r=3, volume_gate=on, volume_lookback=86, volume_factor=1.2, volume_direction=off` | 14 | -4.45% | +5.39% | 1.68 | 4.02% | -12.71% | insufficient: Not offered: Failed walk-forward slices: median trade after fees is not above 0 (-4.45%) |
| XRP 15m | Current settings (no setting passed tune): `entry_ma=100, exit_ma=100, entry_type=breakout, breakout=55, slope_lb=5, ATR=14, stop=atr 3, take_profit_r=0, volume_gate=off, volume_lookback=20, volume_factor=1, volume_direction=off` | 42 | -2.01% | -18.34% | 0.29 | 23.10% | -45.52% | none: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return -18.34%, median trade -2.01%, profit factor 0.29, worst stretch 23.1%, 42 trades. The current settings did better than buy and hold on the same unseen data (-18.34% vs -45.52%). |
| XRP 1h | Current settings (no setting passed tune): `entry_ma=100, exit_ma=100, entry_type=breakout, breakout=55, slope_lb=5, ATR=14, stop=atr 3, take_profit_r=0, volume_gate=off, volume_lookback=20, volume_factor=1, volume_direction=off` | 16 | -3.22% | +6.47% | 1.51 | 15.36% | -45.11% | none: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return +6.47%, median trade -3.22%, profit factor 1.51, worst stretch 15.4%, 16 trades. The current settings did better than buy and hold on the same unseen data (+6.47% vs -45.11%). |
| XRP 4h | Tune pick: `entry_ma=33, exit_ma=104, entry_type=breakout, breakout=100, slope_lb=22, ATR=20, stop=pct 0.06, take_profit_r=2, volume_gate=on, volume_lookback=6, volume_factor=1.9, volume_direction=on` | 16 | +8.38% | +7.16% | 2.07 | 2.76% | +23.38% | none: Not offered: Failed walk-forward slice 1 of 3: too few trades: 8 (need 10) |
| XRP 1d | Tune pick: `entry_ma=62, exit_ma=116, entry_type=breakout, breakout=76, slope_lb=6, ATR=14, stop=pct 0.02, take_profit_r=3, volume_gate=off, volume_lookback=19, volume_factor=1.9, volume_direction=on` | 12 | -3.20% | -1.67% | 0.83 | 8.85% | +27.59% | insufficient: Not offered: Failed walk-forward slices: profit factor 0.85 is not above 1 (does not make money after fees) |
| SOL 15m | Current settings (no setting passed tune): `entry_ma=100, exit_ma=100, entry_type=breakout, breakout=55, slope_lb=5, ATR=14, stop=atr 3, take_profit_r=0, volume_gate=off, volume_lookback=20, volume_factor=1, volume_direction=off` | 162 | -1.13% | -28.96% | 0.67 | 31.03% | -51.67% | none: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return -28.96%, median trade -1.13%, profit factor 0.67, worst stretch 31.0%, 162 trades. The current settings did better than buy and hold on the same unseen data (-28.96% vs -51.67%). |

Notes:
- `eth-1h` tried 430 of 480 settings: the coordinate/neighbour pools ran out of distinct new settings for that series; it did not hit the cap early for time.
- `btc-1h`, `xrp-1h`, `btc-15m`, `eth-15m`, `xrp-15m`, `sol-15m`: none of the settings tried passed the tune block after fees, so nothing was checked out of sample and no candidate was offered.
- `btc-4h`, `eth-4h`, `xrp-4h`, `eth-1h`: tune-passed settings failed the walk-forward slices or holdout (too few trades, PF below 1, or median trade at/below 0). Some had higher holdout return than current settings (e.g. `eth-4h` +15.09% vs +12.05%) but their median trade was negative or lower, so they are not passes.
- `btc-1d`, `eth-1d`, `xrp-1d`: the current settings and tested candidates have fewer than 10 trades on the unseen holdout, so the result is "not enough trades out of sample to judge", not a pass.
- `xrp-1d` current settings on holdout: +14.24% total return, +114.86% median trade, 2 trades. All 1d rows are statistically thin (4-7 current holdout trades).

## Honest verdict by market

- **BTC:** no timeframe has a settings family that passes unseen data (15m, 1h, 4h rejected; 1d too few unseen trades). Keep current settings; registry unchanged.
- **ETH:** no timeframe passes unseen data (15m, 1h, 4h rejected; 1d too few unseen trades). Keep current settings; registry unchanged.
- **XRP:** no timeframe passes unseen data (15m, 1h, 4h rejected; 1d too few unseen trades). Keep current settings; registry unchanged.
- **SOL:** only 15m data exists; no setting passed the tune block, so nothing passed unseen data. Keep current settings; registry unchanged.

The strategy registry was **not** updated: no market/timeframe met the unseen test, so no status or evidence line was changed. No live bot rule was changed.

## Per-market details

### BTC 15m
- Verdict: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return -21.62%, median trade -1.59%, profit factor 0.18, worst stretch 22.9%, 43 trades. The current settings did better than buy and hold on the same unseen data (-21.62% vs -38.82%).
- Detail: None of the 480 settings tried on the tune block made money after fees there, so no setting was checked out of sample.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 480 rejected on the tune block.

### BTC 1h
- Verdict: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return -5.24%, median trade -2.50%, profit factor 0.70, worst stretch 11.7%, 23 trades. The current settings did better than buy and hold on the same unseen data (-5.24% vs -38.21%).
- Detail: None of the 480 settings tried on the tune block made money after fees there, so no setting was checked out of sample.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 480 rejected on the tune block.

### BTC 4h
- Verdict: No setting made money after fees on unseen data. Current settings also lost money: total return -0.92%, median trade -3.63%, profit factor 0.97, worst stretch 13.4%, 42 trades. Buy and hold did better than the current settings on the same unseen data (+40.07% vs -0.92%).
- Detail: None of the 6 tune-passed settings passed every walk-forward slice and the holdout and beat the current settings on both.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 256 rejected on the tune block.
- Tune pick settings: `entry_ma=73, exit_ma=66, entry_type=breakout, breakout=41, slope_lb=21, ATR=7, stop=atr 2.5, take_profit_r=0, volume_gate=on, volume_lookback=22, volume_factor=1.8, volume_direction=on`
- Tune pick status: Not offered: Failed walk-forward slices: profit factor 0.71 is not above 1 (does not make money after fees)
- Tune pick metrics: train trades 53, median +0.12%, return +231.64%, PF 6.58, DD 14.38%; holdout trades 39, median -3.53%, return -6.18%, PF 0.74, DD 11.32%, buy&hold +40.07%.

### BTC 1d
- Verdict: Not enough trades out of sample to judge (4 trades; need 10). Keep current settings.
- Detail: There are too few trades out of sample to judge these settings. More settings would not fix a short sample.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 154 rejected on the tune block.
- Tune pick settings: `entry_ma=43, exit_ma=49, entry_type=breakout, breakout=73, slope_lb=2, ATR=7, stop=atr 3, take_profit_r=0, volume_gate=off, volume_lookback=46, volume_factor=1.9, volume_direction=off`
- Tune pick status: Not offered: Failed walk-forward slices: too few trades: 8 (need 10)
- Tune pick metrics: train trades 17, median +1.25%, return +60.57%, PF 11.28, DD 9.25%; holdout trades 7, median +16.09%, return +8.17%, PF 7.07, DD 2.67%, buy&hold +42.65%.

### ETH 15m
- Verdict: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return -26.19%, median trade -1.91%, profit factor 0.11, worst stretch 27.2%, 46 trades. The current settings did better than buy and hold on the same unseen data (-26.19% vs -38.82%).
- Detail: None of the 480 settings tried on the tune block made money after fees there, so no setting was checked out of sample.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 480 rejected on the tune block.

### ETH 1h
- Verdict: No setting made money after fees on unseen data. Current settings also lost money: total return -4.91%, median trade -3.11%, profit factor 0.71, worst stretch 13.0%, 24 trades. The current settings did better than buy and hold on the same unseen data (-4.91% vs -27.55%).
- Detail: None of the 6 tune-passed settings passed every walk-forward slice and the holdout and beat the current settings on both.
- Tried 430 settings (stages: coarse 168, coordinate 216, neighbours 46); 397 rejected on the tune block.
- Tune pick settings: `entry_ma=33, exit_ma=144, entry_type=breakout, breakout=46, slope_lb=14, ATR=7, stop=pct 0.04, take_profit_r=1.5, volume_gate=on, volume_lookback=5, volume_factor=3, volume_direction=off`
- Tune pick status: Not offered: Failed walk-forward slices: too few trades: 5 (need 10)
- Tune pick metrics: train trades 14, median +3.26%, return +3.13%, PF 1.77, DD 2.63%; holdout trades 5, median -2.39%, return -1.03%, PF 0.49, DD 1.31%, buy&hold -27.55%.

### ETH 4h
- Verdict: No setting made money after fees on unseen data. Current settings also lost money: total return +12.05%, median trade -4.57%, profit factor 1.56, worst stretch 8.3%, 35 trades. The current settings did better than buy and hold on the same unseen data (+12.05% vs -14.88%).
- Detail: None of the 6 tune-passed settings passed every walk-forward slice and the holdout and beat the current settings on both.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 203 rejected on the tune block.
- Tune pick settings: `entry_ma=134, exit_ma=100, entry_type=breakout, breakout=65, slope_lb=19, ATR=30, stop=atr 2.5, take_profit_r=0, volume_gate=on, volume_lookback=73, volume_factor=1.1, volume_direction=off`
- Tune pick status: Not offered: Failed walk-forward slices: median trade after fees is not above 0 (-4.36%)
- Tune pick metrics: train trades 52, median +4.77%, return +329.26%, PF 5.80, DD 16.17%; holdout trades 26, median -4.36%, return +15.09%, PF 1.78, DD 10.22%, buy&hold -14.88%.

### ETH 1d
- Verdict: Not enough trades out of sample to judge (7 trades; need 10). Keep current settings.
- Detail: There are too few trades out of sample to judge these settings. More settings would not fix a short sample.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 219 rejected on the tune block.
- Tune pick settings: `entry_ma=62, exit_ma=144, entry_type=breakout, breakout=36, slope_lb=18, ATR=10, stop=atr 1, take_profit_r=3, volume_gate=on, volume_lookback=86, volume_factor=1.2, volume_direction=off`
- Tune pick status: Not offered: Failed walk-forward slices: median trade after fees is not above 0 (-4.45%)
- Tune pick metrics: train trades 39, median +5.58%, return +39.81%, PF 2.81, DD 4.39%; holdout trades 14, median -4.45%, return +5.39%, PF 1.68, DD 4.02%, buy&hold -12.71%.

### XRP 15m
- Verdict: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return -18.34%, median trade -2.01%, profit factor 0.29, worst stretch 23.1%, 42 trades. The current settings did better than buy and hold on the same unseen data (-18.34% vs -45.52%).
- Detail: None of the 480 settings tried on the tune block made money after fees there, so no setting was checked out of sample.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 480 rejected on the tune block.

### XRP 1h
- Verdict: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return +6.47%, median trade -3.22%, profit factor 1.51, worst stretch 15.4%, 16 trades. The current settings did better than buy and hold on the same unseen data (+6.47% vs -45.11%).
- Detail: None of the 480 settings tried on the tune block made money after fees there, so no setting was checked out of sample.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 480 rejected on the tune block.

### XRP 4h
- Verdict: No setting made money after fees on unseen data. Current settings also lost money: total return +31.56%, median trade -4.95%, profit factor 2.56, worst stretch 13.9%, 23 trades. The current settings did better than buy and hold on the same unseen data (+31.56% vs +23.38%).
- Detail: None of the 6 tune-passed settings passed every walk-forward slice and the holdout and beat the current settings on both.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 220 rejected on the tune block.
- Tune pick settings: `entry_ma=33, exit_ma=104, entry_type=breakout, breakout=100, slope_lb=22, ATR=20, stop=pct 0.06, take_profit_r=2, volume_gate=on, volume_lookback=6, volume_factor=1.9, volume_direction=on`
- Tune pick status: Not offered: Failed walk-forward slice 1 of 3: too few trades: 8 (need 10)
- Tune pick metrics: train trades 20, median +8.85%, return +14.61%, PF 3.24, DD 2.56%; holdout trades 16, median +8.38%, return +7.16%, PF 2.07, DD 2.76%, buy&hold +23.38%.

### XRP 1d
- Verdict: Not enough trades out of sample to judge (2 trades; need 10). Keep current settings.
- Detail: There are too few trades out of sample to judge these settings. More settings would not fix a short sample.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 204 rejected on the tune block.
- Tune pick settings: `entry_ma=62, exit_ma=116, entry_type=breakout, breakout=76, slope_lb=6, ATR=14, stop=pct 0.02, take_profit_r=3, volume_gate=off, volume_lookback=19, volume_factor=1.9, volume_direction=on`
- Tune pick status: Not offered: Failed walk-forward slices: profit factor 0.85 is not above 1 (does not make money after fees)
- Tune pick metrics: train trades 11, median +5.97%, return +27.07%, PF 8.21, DD 2.20%; holdout trades 12, median -3.20%, return -1.67%, PF 0.83, DD 8.85%, buy&hold +27.59%.

### SOL 15m
- Verdict: No setting made money after fees on unseen data. None of the 480 settings tried made money after fees on the tune block, so none was checked out of sample. Current settings also lost money: total return -28.96%, median trade -1.13%, profit factor 0.67, worst stretch 31.0%, 162 trades. The current settings did better than buy and hold on the same unseen data (-28.96% vs -51.67%).
- Detail: None of the 480 settings tried on the tune block made money after fees there, so no setting was checked out of sample.
- Tried 480 settings (stages: coarse 168, coordinate 216, neighbours 96); 480 rejected on the tune block.
