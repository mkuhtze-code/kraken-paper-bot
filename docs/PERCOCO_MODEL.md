# Craig Percoco change-of-character + fair-value-gap model

Paper research only. No live bot, rule, config, state or open position was changed. The paused challenge bot and the crypto-day-median paper test were not touched. This model was not promoted to a bot.

Research tool: `tools/percoco_study.py`  
Result file: `data/percoco_study_20270102.json`  
Rule code: `rules.py` (`percoco_setups`) and `bt_engine.py` (`_simulate_percoco`, the Gate V2 research engine path)  
Engine parity: `docs/backtest-engine.js` (`percocoSetups`, `simulatePercoco`) checked by `tests/test_percoco.py`

## Exact rules

### Data and no-lookahead

- Chart: 15m closed candles only, cached Binance spot USDT candles in `data/research_intraday` for BTC, ETH and XRP. The sealed unseen block is used only: 2025-06-09 04:15 to 2026-11-30 23:45 UTC. Earlier bars are warm-up only for pivots and ATR; no trade is opened outside the sealed block.
- Faster data check: no `BTCUSDT_5m.csv`, `ETHUSDT_5m.csv`, `XRPUSDT_5m.csv`, or matching 1m files exist in `data/research_intraday`. **No 5m or 1m test was run and no faster data was invented.**
- Every setup is known only after the third gap candle (bar `c`) closes. The first possible fill bar is `c + 1`. The engine walks closed bars in time order. A future bar cannot change an earlier setup or trade.
- Backtest open position at the end of the sealed block is closed at the last close with fees and slippage.

### Structure: change of character (CHOCH)

Swings are confirmed pivots with `pivot_n = 2`:

- A swing high at bar `p` needs `high[p]` strictly above the two bars on each side. It is confirmed only at bar `p + 2` (right edge).
- A swing low mirrors this and is also confirmed at `p + 2`.
- Swing highs and lows are therefore never used before the confirmation bar closes.

At the close of displacement bar `d`, using only pivots confirmed by then:

- **Long CHOCH:** the last two confirmed swing highs are lower (`sh[-1] < sh[-2]`) and the last two confirmed swing lows are lower (`sl[-1] < sl[-2]`); bar `d` closes above the last confirmed swing high, the previous close was at or below that level, and bar `d` is an up candle (`close[d] > open[d]`).
- **Short CHOCH:** the mirror: last two confirmed swing highs are higher and last two confirmed swing lows are higher; bar `d` closes below the last confirmed swing low, the previous close was at or above it, and bar `d` is a down candle.

### Fair value gap (FVG)

Bar `d` is the middle displacement candle. The third candle is `c = d + 1` and must be closed.

- **Bullish gap:** `low[c] > high[d - 1]` strictly. Wicks must not touch. Gap bottom is `high[d - 1]`, gap top is `low[c]`, midpoint is `(top + bottom) / 2`.
- **Bearish gap:** `high[c] < low[d - 1]` strictly. Gap top is `low[d - 1]`, gap bottom is `high[c]`, midpoint is `(top + bottom) / 2`.
- Gap size in ATR = `(gap_top - gap_bottom) / ATR(14)` at bar `c`. A setup needs gap size at least `min_gap_atr`; baseline 0.25 ATR.
- The event is created only after `c` closes, with event bar `c`.

### Stops

`stop_buffer_atr` is 0.1 in every test.

- **Gap stop (`stop_type = gap`):** long = lowest low of the three gap candles `d-1, d, c` minus `0.1 x ATR(14)`; short = highest high of those three candles plus `0.1 x ATR(14)`.
- **Swing stop (`stop_type = swing`):** long = last confirmed swing low minus `0.1 x ATR(14)`; short = last confirmed swing high plus `0.1 x ATR(14)`.
- If the stop is not on the correct side of the entry, the setup is skipped.

### Entry, age limit and session window

- Entry is a **limit order at the gap midpoint (50% consequent encroachment)**. No chase.
- One pending setup and one open position per symbol. A newer setup replaces an older pending setup. Events that appear while a position is open are ignored.
- Fill bar `j` must satisfy `1 <= j - c <= gap_age_limit` (baseline 16 bars, i.e. up to four hours on 15m). A bar that cannot fill because of the session filter still uses up the age limit.
- Long fill: `low[j] <= mid <= high[j]`, entry at `mid` plus measured slippage. Short fill: `high[j] >= mid >= low[j]`, entry at `mid` minus measured slippage.
- Before fill, a long gap is cancelled if a closed bar closes below `gap_bottom`; a short gap is cancelled if a closed bar closes above `gap_top`.
- **Session `all_day`:** no time filter. **Session `ny_open`:** the fill bar must start 09:30-11:30 America/New_York (the first two hours after the New York cash open, DST-aware). The filter applies to the fill bar, not the event bar.
- The fill bar only fills the order. Stop, target and break-even management begin on the next bar.

### Target, break-even and exits

- Initial risk distance = `|entry - initial stop|`.
- Target = `entry + target_r x risk distance` for longs, `entry - target_r x risk distance` for shorts. Tested targets: 2R, 3R and 4R; baseline 4R.
- **Break-even rule:** after entry, when the first new confirmed swing high forms with a pivot high strictly above entry (long), or the first new confirmed swing low forms with a pivot low strictly below entry (short), the stop moves to the entry price. The pivot must be strictly after the entry fill bar and is confirmed at its right-edge bar close; the moved stop applies from later bars. The exit kind is `break_even`. The stop is moved to raw entry, not entry plus fees, so a break-even exit is a small loss after costs.
- Inside each bar after entry: (1) stop gap at the bar open, (2) stop touch, (3) target touch. Stop is checked before target if both are touched in the same bar. Long stop gap fills at the open with slippage; short mirrors.
- End of data closes at the last close with slippage. Exit kinds are `target`, `stop`, `stop_gap`, `break_even` and `end_of_data`.
- R multiple = net P&L after fees, slippage and borrow / `(qty x initial risk distance)`. Average win R is the mean R of trades with positive net P&L; average loss R is the mean R of trades with net P&L <= 0.

### Sizing and costs

- Each symbol runs its own independent $10,000 paper wallet, 1% risk per trade, 1x leverage, one position per symbol. Sizing uses the same `ledger.calc_trade` path as the backtest engine (risk at the stop plus fees, capped by cash and leverage). At 1x funding is zero; short notional pays 0.03% per day borrow.
- **Taker mode:** 0.10% fee on every entry and exit fill.
- **Maker mode:** 0.02% maker fee on the limit entry and on a target limit exit; 0.055% taker fee on stop, stop-gap, break-even and end-of-data exits (Bybit Futures Regular tier recorded in `docs/DAILY_PROFIT_FEASIBILITY.md`).
- **Both modes charge measured symbol slippage on every fill:** BTC 0.30 bps, ETH 0.75 bps, XRP 1.55 bps. There is no zero-fee run in this report; every number is after fees and slippage.

### Fixed test grid

No setting was tuned on the sealed block. Baseline: `gap_age_limit = 16`, `min_gap_atr = 0.25`, `session = all_day`, `target_r = 4`, `stop_type = gap`, `stop_buffer_atr = 0.1`.

- Main grid (24 cases): session `all_day` / `ny_open` x target 2R / 3R / 4R x stop `gap` / `swing` x fee `taker` / `maker`.
- Gap-age table (8 cases): age 8, 16, 32, 64 x fee mode, with all-day, 4R, gap stop, min gap 0.25 ATR.
- Minimum-gap table (10 cases): min gap 0, 0.1, 0.25, 0.5, 1.0 ATR x fee mode, with all-day, 4R, gap stop, age 16.
- Shared baseline rows appear once in the JSON and in each relevant table. 38 unique configurations total; all are reported here.

### Gate V2 (unchanged)

Evaluated exactly in `gate_v2.py` on the sealed block, pooled across BTC, ETH and XRP:

- at least 30 pooled trades;
- at least 2 symbols with trades;
- profit factor > 1.2;
- net after fees > 0%;
- average trade > $0;
- worst drawdown < 25%.

Net % is the average of the three per-symbol total returns. Worst drawdown is the worst single-symbol max drawdown. Average trade $ is pooled P&L divided by pooled trades. Longest losing streak is pooled and ordered by exit time.

## Results

In all tables, setups are the number of structure+FVG events in the sealed block that passed `min_gap_atr` and short permission (1,844 total at baseline min gap 0.25 ATR; the same events are reused by every config). Entries are filled limit orders. `Gate V2` is PASS only if every threshold above is met. **No case passes Gate V2 (0 of 38).**

### Main grid: session x target x stop x fees

Baseline age 16 bars, minimum gap 0.25 ATR, stop buffer 0.1 ATR. Sealed 2025-06-09 to 2026-11-30. `NY open` is 09:30-11:30 ET.

| Session | Target | Stop | Fees | Trades | Trades/week | Win % | PF | Net % | Avg trade $ | Avg win R | Avg loss R | Worst DD % | Longest losing streak | Gate V2 |
|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| All day | 2R | gap | taker | 773 | 10.02 | 21.35 | 0.409 | -43.60 | -16.92 | 1.397 | -1.294 | 53.11 | 20 | FAIL |
| All day | 2R | gap | maker | 773 | 10.02 | 22.38 | 0.667 | -21.69 | -8.42 | 1.836 | -0.925 | 32.25 | 15 | FAIL |
| All day | 2R | swing | taker | 769 | 9.97 | 17.95 | 0.487 | -38.01 | -14.83 | 1.530 | -0.850 | 52.93 | 22 | FAIL |
| All day | 2R | swing | maker | 769 | 9.97 | 17.95 | 0.742 | -17.12 | -6.68 | 1.886 | -0.619 | 34.22 | 22 | FAIL |
| All day | 3R | gap | taker | 760 | 9.86 | 15.66 | 0.463 | -40.98 | -16.18 | 2.325 | -1.274 | 55.78 | 31 | FAIL |
| All day | 3R | gap | maker | 760 | 9.86 | 15.66 | 0.714 | -19.01 | -7.50 | 2.835 | -0.889 | 36.82 | 31 | FAIL |
| All day | 3R | swing | taker | 760 | 9.86 | 12.89 | 0.572 | -33.81 | -13.35 | 2.551 | -0.839 | 52.82 | 43 | FAIL |
| All day | 3R | swing | maker | 760 | 9.86 | 12.89 | 0.828 | -12.04 | -4.75 | 2.886 | -0.603 | 34.64 | 43 | FAIL |
| All day | 4R | gap | taker | 749 | 9.71 | 12.42 | 0.467 | -40.58 | -16.26 | 3.317 | -1.257 | 53.76 | 36 | FAIL |
| All day | 4R | gap | maker | 749 | 9.71 | 12.42 | 0.709 | -19.02 | -7.62 | 3.828 | -0.870 | 34.15 | 36 | FAIL |
| All day | 4R | swing | taker | 747 | 9.69 | 9.50 | 0.568 | -34.26 | -13.76 | 3.564 | -0.830 | 55.59 | 43 | FAIL |
| All day | 4R | swing | maker | 747 | 9.69 | 9.50 | 0.806 | -13.52 | -5.43 | 3.883 | -0.591 | 38.77 | 43 | FAIL |
| NY open 09:30-11:30 ET | 2R | gap | taker | 241 | 3.13 | 24.07 | 0.394 | -19.10 | -23.77 | 1.400 | -1.384 | 25.83 | 17 | FAIL |
| NY open 09:30-11:30 ET | 2R | gap | maker | 241 | 3.13 | 24.90 | 0.602 | -10.68 | -13.29 | 1.847 | -1.071 | 15.68 | 17 | FAIL |
| NY open 09:30-11:30 ET | 2R | swing | taker | 239 | 3.10 | 22.18 | 0.406 | -18.47 | -23.18 | 1.455 | -0.961 | 25.36 | 17 | FAIL |
| NY open 09:30-11:30 ET | 2R | swing | maker | 239 | 3.10 | 22.18 | 0.595 | -11.03 | -13.84 | 1.874 | -0.757 | 16.10 | 17 | FAIL |
| NY open 09:30-11:30 ET | 3R | gap | taker | 240 | 3.11 | 18.33 | 0.469 | -17.48 | -21.85 | 2.353 | -1.348 | 28.73 | 30 | FAIL |
| NY open 09:30-11:30 ET | 3R | gap | maker | 240 | 3.11 | 18.33 | 0.669 | -9.14 | -11.43 | 2.846 | -1.016 | 19.33 | 30 | FAIL |
| NY open 09:30-11:30 ET | 3R | swing | taker | 239 | 3.10 | 14.64 | 0.406 | -19.30 | -24.22 | 2.424 | -0.931 | 24.60 | 20 | FAIL |
| NY open 09:30-11:30 ET | 3R | swing | maker | 239 | 3.10 | 14.64 | 0.568 | -12.07 | -15.15 | 2.866 | -0.719 | 15.75 | 20 | FAIL |
| NY open 09:30-11:30 ET | 4R | gap | taker | 238 | 3.09 | 15.13 | 0.504 | -16.52 | -20.82 | 3.309 | -1.311 | 26.81 | 30 | FAIL |
| NY open 09:30-11:30 ET | 4R | gap | maker | 238 | 3.09 | 15.13 | 0.703 | -8.23 | -10.38 | 3.830 | -0.982 | 17.29 | 30 | FAIL |
| NY open 09:30-11:30 ET | 4R | swing | taker | 238 | 3.09 | 11.76 | 0.480 | -17.31 | -21.81 | 3.480 | -0.928 | 23.79 | 33 | FAIL |
| NY open 09:30-11:30 ET | 4R | swing | maker | 238 | 3.09 | 11.76 | 0.650 | -9.96 | -12.55 | 3.869 | -0.709 | 16.58 | 33 | FAIL |

### Gap age sensitivity

All-day, 4R, gap stop, minimum gap 0.25 ATR. Age is the maximum number of 15m bars after the gap confirmation bar (`c`) in which the midpoint limit may fill.

| Gap age limit (bars) | Fees | Trades | Trades/week | Win % | PF | Net % | Avg trade $ | Avg win R | Avg loss R | Worst DD % | Longest losing streak | Gate V2 |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 8 | taker | 697 | 9.04 | 11.91 | 0.439 | -39.62 | -17.05 | 3.337 | -1.249 | 49.40 | 31 | FAIL |
| 8 | maker | 697 | 9.04 | 11.91 | 0.676 | -19.33 | -8.32 | 3.820 | -0.858 | 29.88 | 31 | FAIL |
| 16 | taker | 749 | 9.71 | 12.42 | 0.467 | -40.58 | -16.26 | 3.317 | -1.257 | 53.76 | 36 | FAIL |
| 16 | maker | 749 | 9.71 | 12.42 | 0.709 | -19.02 | -7.62 | 3.828 | -0.870 | 34.15 | 36 | FAIL |
| 32 | taker | 788 | 10.22 | 11.93 | 0.470 | -42.30 | -16.10 | 3.352 | -1.258 | 58.37 | 37 | FAIL |
| 32 | maker | 788 | 10.22 | 11.93 | 0.710 | -19.98 | -7.61 | 3.837 | -0.870 | 39.56 | 37 | FAIL |
| 64 | taker | 810 | 10.50 | 11.98 | 0.482 | -42.70 | -15.81 | 3.376 | -1.264 | 56.22 | 37 | FAIL |
| 64 | maker | 810 | 10.50 | 11.98 | 0.727 | -19.61 | -7.26 | 3.842 | -0.877 | 35.83 | 37 | FAIL |

### Minimum gap size sensitivity

All-day, 4R, gap stop, age 16 bars. Minimum gap is the gap height in ATR(14) at the confirmation bar.

| Minimum gap (ATR) | Fees | Trades | Trades/week | Win % | PF | Net % | Avg trade $ | Avg win R | Avg loss R | Worst DD % | Longest losing streak | Gate V2 |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 0.00 | taker | 1049 | 13.60 | 12.96 | 0.506 | -48.54 | -13.88 | 3.280 | -1.323 | 61.25 | 41 | FAIL |
| 0.00 | maker | 1049 | 13.60 | 12.96 | 0.772 | -20.10 | -5.75 | 3.814 | -0.903 | 36.83 | 41 | FAIL |
| 0.10 | taker | 925 | 11.99 | 12.76 | 0.499 | -45.91 | -14.89 | 3.293 | -1.304 | 58.65 | 36 | FAIL |
| 0.10 | maker | 925 | 11.99 | 12.76 | 0.746 | -20.66 | -6.70 | 3.824 | -0.902 | 35.96 | 36 | FAIL |
| 0.25 | taker | 749 | 9.71 | 12.42 | 0.467 | -40.58 | -16.26 | 3.317 | -1.257 | 53.76 | 36 | FAIL |
| 0.25 | maker | 749 | 9.71 | 12.42 | 0.709 | -19.02 | -7.62 | 3.828 | -0.870 | 34.15 | 36 | FAIL |
| 0.50 | taker | 492 | 6.38 | 12.60 | 0.553 | -25.28 | -15.41 | 3.392 | -1.209 | 36.15 | 44 | FAIL |
| 0.50 | maker | 492 | 6.38 | 12.60 | 0.821 | -8.29 | -5.05 | 3.844 | -0.830 | 20.21 | 44 | FAIL |
| 1.00 | taker | 157 | 2.04 | 7.01 | 0.306 | -14.97 | -28.60 | 3.304 | -1.229 | 21.11 | 30 | FAIL |
| 1.00 | maker | 157 | 2.04 | 7.01 | 0.444 | -9.54 | -18.23 | 3.819 | -0.871 | 15.66 | 30 | FAIL |

### Baseline exit breakdown

Baseline all-day, 4R, gap stop, age 16, min gap 0.25 ATR:

| Fee mode | Trades | Target | Break-even | Stop | Stop gap | End of data |
|---|---:|---:|---:|---:|---:|---:|
| Taker | 749 | 93 | 317 | 297 | 42 | 0 |
| Maker | 749 | 93 | 317 | 297 | 42 | 0 |

Most trades end at break-even or at a stop, not at target. The maker/taker difference is cost, not direction: taker PF is 0.467, maker PF is 0.709 for the same 749 trades.

## Random-entry payoff test (exit geometry only)

This test removes the Percoco structure, gap and midpoint entry. It keeps the same **4R target and break-even-at-new-swing-high exit** on the same sealed 15m data.

- 3,000 independent random entries per symbol = **9,000 samples per fee mode**, fixed seed 20270102.
- Side is random long/short. Entry is at the next bar open with measured adverse slippage. Initial stop is 1 x ATR(14); target is 4R from entry. Break-even uses the same confirmed `pivot_n = 2` new swing high/low strictly after entry. Exits use the same bar ordering (stop before target). Fees, slippage and short borrow are included.
- `Required win % after fees` is solved from the sample's own average win R and average loss R: `w = -avg_loss_r / (avg_win_r - avg_loss_r)`. It includes fee drag and gap/BE losses. `Zero-fee required win %` is the pure 4R geometry `1 / (1 + 4) = 20%`, ignoring fees.
- The exit structure is identical for both fee modes; the trade outcomes and exit-kind mix are the same, only the cost changes.

| Fee mode | Samples | Random win % | Required win % after fees | Zero-fee required win % | Avg win R | Avg loss R | Avg R | PF | Total R | Target / BE / Stop / Gap stop % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Taker 0.10% every fill | 9000 | 14.10 | 30.55 | 20.00 | 3.224 | -1.418 | -0.764 | 0.373 | -6874.51 | 14.16/36.46/42.94/6.44 |
| Maker 0.02% limit / 0.055% taker stop | 9000 | 14.16 | 20.22 | 20.00 | 3.813 | -0.966 | -0.290 | 0.651 | -2608.44 | 14.16/36.46/42.94/6.44 |

Exit mix (both fee modes): target 14.16%, break-even 36.46%, stop 42.94%, stop gap 6.44%. Total R is the sum of per-trade R across all samples (no compounding).

## Verdict

**Reject for now: this model shows no edge on our data after fees and slippage.**

- **Gate V2: 0 of 38 cases pass.** Every session, target, stop, gap-age and minimum-gap setting fails. Net return is negative in all 38 cases, profit factor is below 1.0 in all 38, and no row has both positive net and PF above 1.2.
- **The best headline case is still a loss.** Best net after fees: NY open, 4R, gap stop, maker = **-8.23%** (238 trades, 3.09/week, win rate 15.13%, PF 0.703, avg trade -$10.38, worst DD 17.29%, longest losing streak 30) and it fails Gate V2 on net, PF and avg trade. Best all-day net: minimum gap 0.5 ATR, gap stop, maker = **-8.29%** (492 trades, PF 0.821, DD 20.21%). Highest PF: all-day, 3R, swing stop, maker = **0.828** (net -12.04%). Highest win rate: NY open, 2R, gap stop, maker = **24.90%** (PF 0.602, net -10.68%); its small average win R does not cover its average loss R.
- **Fees are not the only problem.** Even with maker fees (the cheaper fee path tested) every case loses. Baseline all-day 4R gap is -40.58% taker and -19.02% maker over the sealed block. Taker mode adds roughly 20-25 percentage points of loss versus maker mode in most rows because it pays 0.10% on both sides of every trade.
- **Every case's actual win rate is below its own fee-adjusted break-even win rate.** For example, baseline all-day 4R gap maker: win rate 12.42%, required 18.52%; baseline 4R swing maker: 9.50%, required 13.21%; NY open 4R gap maker: 15.13%, required 20.41%. The closest case still misses its required win rate by 3.7 percentage points. Break-even stops are small losses after fees, not free exits.
- **The exit geometry alone does not pay.** Random entries with the same 4R target and break-even rule hit target 14.16% of the time and win 14.1-14.16% overall. Pure 4R geometry needs 20% before costs; in this sample, after fees and gap losses it needs **30.55% in taker mode** and **20.22% in maker mode**. Random entries average -0.764R taker and -0.290R maker (PF 0.373 / 0.651).
- **The Percoco entry does not beat random entries.** The main 4R model cases win 9.50-15.13%, essentially the same as the 14.1% random-entry win rate, and all have negative average R. On this evidence, the loss comes from both the costs and the exit shape needing a win rate that neither the pattern entry nor random entries reach.
- **Limits of this test.** Only 15m data exists for BTC/ETH/XRP; no 5m or 1m data was available, so the faster-timeframe version and the public 1-minute Bybit test could not be reproduced here. This run includes fees and slippage by design; it does not claim a zero-fee result. Results are on Binance spot USDT cached data and the sealed period only. No live bot was changed.

## What the owner needs to decide

1. **Accept the reject or ask for a different test.** No bot, config, state or live rule was changed. If the owner wants a faster test, the repo needs cached BTC/ETH/XRP 5m or 1m files (we will not invent them); 15m is all that exists now.
2. **Fee venue choice if retested.** The report covers both taker 0.10% spot and maker 0.02%/taker 0.055% futures assumptions. If the owner wants a different fee tier or a zero-fee diagnostic, say which venue and tier to use.

Past results on historical data are not a forecast.
