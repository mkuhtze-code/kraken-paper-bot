# Execution and liquidity edge test (real order-flow data)

Paper research only. Nothing here is financial advice, no profit is promised, and no live bot, fee, risk or leverage setting was changed. No new live bot was added.

Data: Binance USDT-M perpetual futures public archives (not Kraken, not spot). Raw files are streamed at run time and never committed; compact summaries live in `data/execution/` with `manifest.json`.

**Verdicts in one line each:**

- **Measured cost vs flat assumptions:** the real cost of trading the tape is far smaller than the 0.05% slippage assumption for BTC and ETH, small for XRP and SOL at $1k-$10k, and the assumed 0.40% taker / 0.16% maker fees are exchange-tier prices, not order-book costs. The fees still dominate every edge tested. Details below.
- **1. Maker-first entry: REJECT as a profit edge.** Maker-first saves about 29.0 bps per signal versus taker entry after measured adverse selection, but no setting has a positive net return on both tune and prove (0/24 settings positive on both).
- **2. Liquidation cascade reversal: REJECT.** 0/54 settings positive on both tune and prove; median fitness -93.26 bps per event after fees and measured spread.
- **3. Spread capture: REJECT.** 0/16 settings positive on both tune and prove; the half-spread earned is tiny against the 16 bps maker fee.
- **4. Time-of-day liquidity gate: REJECT.** 0/24 settings positive on both tune and prove; gating the day rule to the cheapest measured hours does not turn the losing settings positive.

No setting in any of the four tests was positive on both tune and prove, so the sealed block was not opened and the robustness attacks were not run. Every test and setting is listed in `data/execution/results.json`; total settings counted: **118**.

## 1. What data exists and what was fetched

Archive check on 2026-12-30 (Binance Vision `data/futures/um/daily/`):

| Dataset | What the archive has |
|---|---|
| aggTrades | daily 2019-12 .. 2026-12-28, all four symbols |
| bookDepth | daily 2023-01 .. 2026-12-28 (percentage bands 1..5%, snapshots) |
| metrics | daily 2023-01 .. 2026-12-28 (open interest, long/short ratios) |
| bookTicker (best bid/ask) | **daily 2023-05-16 .. 2024-03-30 ONLY (no top-of-book for 2025-2026)** |
| liquidationSnapshot | **does not exist in the futures/um daily or monthly archive** |

Because no top-of-book file exists for 2025-2026 and no liquidation file exists at all:

- The 2025-2026 cost figures come from `aggTrades` (every trade with the taker side) and `bookDepth` (depth in 1% and 5% price bands every few minutes).
- Two 2023 `bookTicker` days (one stress day 2023-08-17, one calm day 2023-12-15) are used only to check the tape spread estimate against the real quoted spread. They are outside the 2025-2026 sample.
- Forced liquidations are not published, so the liquidation test uses large aggressive prints and 1-second aggressive flow as a proxy. This is stated in every table below.

**Sampling.** 6 four-month blocks per symbol across 2025-01-01..2026-12-28; in each block the largest daily high-low range day (stress) and the smallest (calm), from data/backtest candles (60m for BTC/ETH/XRP, 15m for SOL). 12 days per symbol. No gap is filled or interpolated. Raw files are read in memory; the committed summaries are 1438 KB (anchors, events, hour cost, day rows, manifest).

| Symbol | Calm days | Stress days | Calm days (UTC) | Stress days (UTC) |
|---|---|---|---|---|
| BTCUSDT | 6 | 6 | 2025-02-15, 2025-07-05, 2025-09-21, 2026-01-10, 2026-08-15, 2026-09-12 | 2025-02-03, 2025-05-08, 2025-10-10, 2026-02-06, 2026-08-19, 2026-12-04 |
| ETHUSDT | 6 | 6 | 2025-04-18, 2025-07-05, 2025-12-20, 2026-01-10, 2026-08-15, 2026-10-03 | 2025-02-03, 2025-05-08, 2025-10-10, 2026-01-31, 2026-08-19, 2026-12-04 |
| XRPUSDT | 6 | 6 | 2025-04-19, 2025-07-05, 2025-09-06, 2026-01-24, 2026-08-15, 2026-10-03 | 2025-02-03, 2025-07-17, 2025-10-10, 2026-02-06, 2026-08-22, 2026-12-04 |
| SOLUSDT | 6 | 6 | 2025-01-04, 2025-07-05, 2025-12-20, 2026-01-17, 2026-08-15, 2026-10-03 | 2025-03-03, 2025-08-25, 2025-10-10, 2026-02-06, 2026-08-22, 2026-12-04 |

Stress = largest daily high-low range in its four-month block; calm = smallest. Selection used candles already in `data/backtest/` (60m for BTC/ETH/XRP, 15m for SOL).

## 2. Measured cost (no strategy yet)

**How it is measured.** Mid = average of the last aggressive-buy and last aggressive-sell trade price, carried forward inside the day (1-second resolution). Spread = (aggressive-buy VWAP - aggressive-sell VWAP) / mid on seconds where both sides traded. Slippage for size $Q = a market order that consumes the next 10 seconds of same-side aggressive prints, VWAP versus mid, in bps against the order side (positive = cost). This is a tape estimate: it includes half-spread and the price impact visible in traded prices, but it cannot see hidden or untouched levels deeper in the book.

| Symbol | Spread median (bps) | $1k slip median / p90 (bps) | $10k slip median / p90 (bps) | $100k slip median / p90 (bps) | $100k fill rate | Hourly vol median (bps) |
|---|---|---|---|---|---|---|
| BTCUSDT | +0.012 | 0.005 / 0.29 | 0.005 / 0.30 | 0.005 / 0.60 | 0.612 | 22.4 |
| ETHUSDT | +0.046 | 0.021 / 0.60 | 0.019 / 0.75 | 0.027 / 1.29 | 0.605 | 37.5 |
| XRPUSDT | +0.597 | 0.259 / 1.23 | 0.251 / 1.55 | 0.782 / 3.12 | 0.332 | 44.2 |
| SOLUSDT | +0.744 | 0.372 / 1.22 | 0.371 / 1.32 | 0.579 / 2.42 | 0.416 | 53.7 |

Cheapest and dearest UTC hours by measured $10k cost = average of median and p90 slippage in bps (median across sampled days):

| Symbol | 4 cheapest hours (bps) | 4 dearest hours (bps) | Spread median (bps) |
|---|---|---|---|
| BTCUSDT | 11h (0.01), 04h (0.01), 06h (0.02), 07h (0.02) | 15h (0.23), 21h (0.22), 16h (0.15), 23h (0.15) | +0.012 |
| ETHUSDT | 10h (0.13), 11h (0.14), 02h (0.14), 04h (0.15) | 21h (0.56), 15h (0.49), 20h (0.38), 16h (0.36) | +0.046 |
| XRPUSDT | 10h (0.59), 02h (0.62), 09h (0.63), 14h (0.63) | 21h (1.05), 22h (0.98), 23h (0.91), 19h (0.87) | +0.597 |
| SOLUSDT | 12h (0.64), 07h (0.64), 11h (0.64), 09h (0.66) | 15h (0.92), 20h (0.89), 21h (0.86), 19h (0.80) | +0.744 |

Cost by volatility, split inside each symbol so the four symbols' different tick sizes do not mix (8 hour rows per bucket):

| Symbol | Vol bucket | Hours | Spread med (bps) | $10k slip med (bps) | $10k p90 (bps) | $100k slip med (bps) | $100k p90 (bps) |
|---|---|---|---|---|---|---|---|
| BTCUSDT | Low vol | 8 | +0.011 | 0.005 | 0.07 | 0.005 | 0.35 |
| BTCUSDT | Mid vol | 8 | +0.012 | 0.005 | 0.20 | 0.005 | 0.42 |
| BTCUSDT | High vol | 8 | +0.012 | 0.005 | 0.44 | 0.005 | 0.60 |
| ETHUSDT | Low vol | 8 | +0.046 | 0.019 | 0.35 | 0.029 | 0.78 |
| ETHUSDT | Mid vol | 8 | +0.046 | 0.019 | 0.54 | 0.029 | 1.02 |
| ETHUSDT | High vol | 8 | +0.051 | 0.019 | 0.95 | 0.025 | 1.51 |
| XRPUSDT | Low vol | 8 | +0.597 | 0.240 | 1.22 | 0.782 | 2.83 |
| XRPUSDT | Mid vol | 8 | +0.597 | 0.251 | 1.28 | 0.792 | 2.75 |
| XRPUSDT | High vol | 8 | +0.597 | 0.253 | 1.71 | 0.713 | 3.42 |
| SOLUSDT | Low vol | 8 | +0.760 | 0.372 | 1.26 | 0.581 | 2.42 |
| SOLUSDT | Mid vol | 8 | +0.744 | 0.371 | 1.09 | 0.601 | 2.18 |
| SOLUSDT | High vol | 8 | +0.744 | 0.370 | 1.32 | 0.560 | 2.42 |

Higher volatility raises the tail cost (p90) clearly on BTC, ETH and XRP; SOL is noisy and flat. The median at $10k barely moves because the spread is a tick and the tail fills are where the cost shows.

Book depth from `bookDepth` (median notional within 1% and 5% of mid, USDT):

| Symbol | Bid within 1% | Ask within 1% | Bid within 5% | Ask within 5% |
|---|---|---|---|---|
| BTCUSDT | 190217286 | 171957866 | 648968069 | 614147981 |
| ETHUSDT | 92272217 | 86968473 | 337979372 | 254735983 |
| XRPUSDT | 15400630 | 13213283 | 37780294 | 32976915 |
| SOLUSDT | 22483144 | 22694155 | 70201567 | 64154780 |

Even the 1% band holds tens of millions of dollars on BTC/ETH and about $17-20 million on XRP/SOL, so $1k-$100k orders are small against resting depth. The tape estimate therefore shows very small impact at these sizes.

**Check against real top-of-book (2023 bookTicker days, outside the main sample):**

| Symbol | Quoted spread median (bps) | Tape-estimated spread median (bps) | Touch notional median (USDT) | Touch >= $1k | Touch >= $10k |
|---|---|---|---|---|---|
| BTCUSDT | +0.030 | +0.283 | 198622 | 93.2% | 82.4% |
| ETHUSDT | +0.050 | +0.342 | 63991 | 90.4% | 78.0% |
| XRPUSDT | +1.657 | +0.631 | 35107 | 99.5% | 91.3% |
| SOLUSDT | +0.346 | +0.480 | 2193 | 74.8% | 7.3% |

**Calibration says the tape spread estimate is biased, so treat the spread numbers as an order of magnitude, not exact.** On the 2023 days the tape estimate was about 10x too high for BTC and 7x too high for ETH (price movement inside a one-second bucket inflates the buy-minus-sell VWAP), and about 2.6x too low for XRP (a tick-wide quoted spread with overlapping prints). SOL was within 1.4x. The slippage measure is less exposed to this because it compares the real 10-second fill VWAP with the mid, but it is still a tape estimate. The top level alone covers $1k and $10k most of the time on BTC/ETH/XRP; SOL top-level touch is small (median about $2k), so $10k SOL orders walk deeper.

### How far the flat assumptions are from the measured cost

| Cost item | Paper assumption | Measured (median across symbols) | Honest gap |
|---|---|---|---|
| Spread (crossing the book) | not modelled separately | 0.01 bps BTC, 0.05 ETH, 0.6 XRP, 0.7 SOL | Tiny for BTC/ETH; under 1 bp for XRP/SOL. |
| Slippage per fill | 0.05% = 5 bps, every symbol | median 0.005-0.37 bps; p90 0.4-2.7 bps at $1k-$10k; $100k p90 0.7-3.3 bps | Assumption is **much higher** than measured on Binance perp at these sizes. It is conservative, not too low. |
| Taker fee | 0.40% = 40 bps | Not measurable from the order book; Binance VIP0 perp taker is about 0.05% (5 bps) | 8x higher than the Binance lowest-tier fee; matches a Kraken low-tier taker fee, not Binance. |
| Maker fee | 0.16% = 16 bps | Not measurable from the order book; Binance VIP0 perp maker is about 0.02% (2 bps) | 8x higher than the Binance lowest-tier fee; still far above the half-spread earned. |

**Plain answer:** the 0.05% slippage assumption is not too small; on this venue and these sizes the measured spread plus slippage is well under it (about 0.01-0.4 bps typical, a few bps at the 90th percentile). The fee assumptions are the real cost: at 40 bps taker and 16 bps maker per fill, one round trip costs 56-80 bps before any price move, while the measured liquidity cost is 1-5 bps. The tests below keep the paper fee assumptions unchanged; lowering them would not be honest for Kraken and would change live rules, which is not allowed.

## 3. Idea 1: Maker-first entry

**Model.** Every 5 minutes on every sampled day, quote a passive buy at the touch bid and a passive sell at the touch ask. Fill = aggressive flow trades through the limit within the fill window (queue 0 = first flow through; queue 1 = one median second of same-side flow ahead). Compare on the same anchor: maker entry (0.16% fee) versus taker entry (0.40% fee). Exit at the horizon mid and pay the taker 0.40% fee. Taker entry also pays the measured spread both ways. Maker markout is measured 1s/5s/30s after the fill; adverse selection is the part of that markout below the half-spread earned.

Grid: fill window 5/15/30/60 s x queue 0/1 x horizon 1/5/15 min = **24 settings**.

| View | Settings | Median (bps per signal) | 10th pct (bps per signal) | 90th pct (bps per signal) | Best | Worst | Positive |
|---|---|---|---|---|---|---|---|
| Tune | 24 | -51.61 | -53.95 | -45.87 | -45.02 | -54.04 | 0/24 (0.0%) |
| Prove | 24 | -51.68 | -53.58 | -45.87 | -45.49 | -53.78 | 0/24 (0.0%) |
| Fitness = min(tune, prove) | 24 | -51.69 | -53.95 | -45.87 | -45.65 | -54.04 | 0/24 (0.0%) |
Maker-first net PnL per signal after fees (bps):

Best three settings by maker-versus-taker edge (not a pick):

| ID | Window / queue / horizon | Maker tune | Maker prove | Taker tune | Taker prove | Edge tune | Edge prove | Fill share | Adverse sel. tune (bps) | Filled-minus-all tune (bps) |
|---|---|---|---|---|---|---|---|---|---|---|
| M05 | 5s / q1 / 300s | -45.02 | -45.65 | -80.59 | -80.63 | +35.57 | +35.08 | 0.79 | -1.05 | -0.58 |
| M04 | 5s / q1 / 60s | -45.45 | -45.87 | -80.59 | -80.63 | +35.14 | +34.87 | 0.79 | -1.05 | -1.00 |
| M06 | 5s / q1 / 900s | -45.87 | -45.49 | -80.59 | -80.63 | +34.72 | +35.18 | 0.79 | -1.05 | -0.07 |

- Fill share within the window: median **0.91** across settings.
- Adverse selection (post-fill markout minus half-spread) at 30s: median **-0.84 bps**, ranging -1.07 to -0.62 bps across settings.
- Maker-first saves the fee difference (24 bps) and the spread, and it also avoids the 0.40% taker loss on the roughly 10% of signals that never fill (late-window settings fill more, so their edge is smaller). Adverse selection at 30s is small and similar across symbols (about -0.5 bps BTC, -0.9 ETH, -1.4 XRP, -1.0 SOL at queue 1, 30s window), far below the fee saving. Even so, the median net per signal is negative on both blocks and 0 settings are positive on both: **maker-first cuts cost, it does not create a profitable edge on its own.**

## 4. Idea 2: Liquidation cascade reversion

**Model.** No liquidation file exists in the archive, so an event is a 1-second burst of aggressive flow at or above a floor (BTC/ETH $100k, XRP/SOL $25k), top 60 bursts per side per day. After a sell burst, buy at the next mid proxy and sell at the horizon; after a buy burst, mirror the short. Pay taker 0.40% each way plus the measured hourly spread. No gap is filled: an event without a later mid at the horizon is dropped.

Grid: threshold 1x/10x/40x floor (about $0.1M/$1M/$4M on BTC/ETH, $25k/$250k/$1M on XRP/SOL) x horizon 10s/30s/60s/5m/15m/60m x side both/sell/buy = **54 settings** (minimum 8 events per block per setting). Only the top 60 bursts per side per day are stored, so thresholds below the 60th-largest burst of a day do not filter anything.

| View | Settings | Median (bps per event) | 10th pct (bps per event) | 90th pct (bps per event) | Best | Worst | Positive |
|---|---|---|---|---|---|---|---|
| Tune | 54 | -91.93 | -108.02 | -68.63 | -23.55 | -194.48 | 0/54 (0.0%) |
| Prove | 54 | -87.38 | -103.19 | -69.29 | +7.70 | -140.63 | 1/54 (1.9%) |
| Fitness = min(tune, prove) | 54 | -93.26 | -108.02 | -88.21 | -23.55 | -194.48 | 0/54 (0.0%) |
Cascade reversion net per event after fees and spread (bps):

Best three settings by fitness (not a pick):

| ID | Threshold / horizon / side | Tune (bps) | Prove (bps) | Events tune | Events prove | Tune by symbol (bps) |
|---|---|---|---|---|---|---|
| C53 | 40x / 3600s / sell | -23.55 | +7.70 | 936 | 302 | BTCUSDT:-22.0, ETHUSDT:-25.1, SOLUSDT:-61.5, XRPUSDT:+45.9 |
| C17 | 1x / 3600s / sell | -39.79 | -24.22 | 1405 | 466 | BTCUSDT:-38.9, ETHUSDT:-40.7, SOLUSDT:-64.7, XRPUSDT:-11.9 |
| C35 | 10x / 3600s / sell | -39.79 | -24.22 | 1405 | 466 | BTCUSDT:-38.9, ETHUSDT:-40.7, SOLUSDT:-64.7, XRPUSDT:-11.9 |

A 40 bps fee on each side (80 bps round trip) plus spread is a large hurdle for a bounce that lasts seconds to minutes. Whatever bounce exists does not clear it on the median across symbols and both blocks.

## 5. Idea 3: Spread capture (two-sided quoting)

**Model.** At each 5-minute anchor, quote both sides at the touch for size Q: buy at bid, sell at ask. A side fills when aggressive flow crosses that quote within the fill window (queue 0 or 1), with filled notional capped at Q. Earn half-spread on fills, mark remaining inventory to mid at the horizon, pay the maker fee (0.16%) on every fill.

Grid: size $1k/$10k x queue 0/1 x fill window 10s/60s x horizon 60s/300s = **16 settings**.

| View | Settings | Median (bps of Q per anchor) | 10th pct (bps of Q per anchor) | 90th pct (bps of Q per anchor) | Best | Worst | Positive |
|---|---|---|---|---|---|---|---|
| Tune | 16 | -28.76 | -30.80 | -23.58 | -23.52 | -31.04 | 0/16 (0.0%) |
| Prove | 16 | -28.55 | -30.31 | -22.83 | -22.28 | -30.43 | 0/16 (0.0%) |
| Fitness = min(tune, prove) | 16 | -28.81 | -30.80 | -23.58 | -23.55 | -31.04 | 0/16 (0.0%) |
Spread capture net per anchor after maker fees (bps of quoted size):

Best three settings by fitness (not a pick):

| ID | Size / queue / window / horizon | Tune (bps of Q) | Prove (bps of Q) | Tune net $/anchor | Spread earned $ | Fees $ | Mean |inventory| $ |
|---|---|---|---|---|---|---|---|
| S10 | $10,000 / q0 / 10s / 300s | -23.52 | -23.55 | -23.5222 | +0.4119 | +23.4591 | 4312 |
| S14 | $10,000 / q1 / 10s / 300s | -23.58 | -22.28 | -23.5824 | +0.3999 | +22.8989 | 4677 |
| S13 | $10,000 / q1 / 10s / 60s | -24.25 | -22.83 | -24.2468 | +0.3999 | +22.8989 | 4677 |

The half-spread earned at the touch is a fraction of a basis point for BTC/ETH and under a basis point for XRP/SOL, while the maker fee is 16 bps per fill. Spread capture loses on every setting before inventory risk is even counted. Even with Binance's 2 bps maker fee it would not clear BTC/ETH; the measured half-spread is smaller than the fee.

## 6. Idea 4: Time-of-day liquidity gate on the existing day rule

**Model.** Use the measured hourly cost ranking from section 2 (lowest average of median and p90 $10k slippage hours first) and allow the existing day-trading rule to open new entries only in the cheapest 4/6/8/12/16 UTC hours (or all 24). Same data and sizing as the day trading report (12 months of Coinbase 15m candles, BTC/ETH/XRP, $10,000 each, $250 risk, 2x leverage). Tune = first 6 months, prove = next 3 months, sealed = last 3 months. Venue caveat: the hour ranking comes from Binance perp data, the day rule runs on Coinbase spot candles.

Measured cheapest hours by symbol (ranking used by the gate):

| Symbol | 8 cheapest hours (UTC) | 4 dearest hours (UTC) |
|---|---|---|
| BTCUSDT | 11, 04, 06, 07, 08, 09, 05, 10 | 23, 16, 21, 15 |
| ETHUSDT | 10, 11, 02, 04, 07, 08, 09, 06 | 16, 20, 15, 21 |
| XRPUSDT | 10, 02, 09, 14, 05, 04, 12, 07 | 19, 23, 22, 21 |

Grid: entry rule current/confirm2 x entry fee taker/maker x gate all/4/6/8/12/16 hours = **24 settings** per symbol.

| View | Settings | Median (% median return) | 10th pct (% median return) | 90th pct (% median return) | Best | Worst | Positive |
|---|---|---|---|---|---|---|---|
| Tune | 24 | -4.81 | -12.70 | +9.72 | +14.70 | -27.36 | 7/24 (29.2%) |
| Prove | 24 | -4.40 | -37.61 | +2.53 | +25.62 | -46.49 | 7/24 (29.2%) |
| Fitness = min(tune, prove) | 24 | -9.98 | -37.61 | -3.78 | -1.14 | -46.49 | 0/24 (0.0%) |
Median across BTC/ETH/XRP of block return (%):

Best three settings by fitness (not a pick):

| ID | Entry / fee / gate | Tune median | Prove median | Tune by symbol | Prove by symbol |
|---|---|---|---|---|---|
| H24 | confirm2 / maker / gate 16 | +14.70% | -1.14% | BTCUSDT:+14.70%, ETHUSDT:+13.35%, XRPUSDT:+34.00% | BTCUSDT:-1.14%, ETHUSDT:+38.99%, XRPUSDT:-11.84% |
| H09 | current / maker / gate 6 | -1.21% | +25.62% | BTCUSDT:-1.21%, ETHUSDT:+10.88%, XRPUSDT:-20.69% | BTCUSDT:+25.62%, ETHUSDT:+25.90%, XRPUSDT:-19.91% |
| H18 | confirm2 / taker / gate 16 | +8.39% | -3.78% | BTCUSDT:+4.90%, ETHUSDT:+8.39%, XRPUSDT:+24.14% | BTCUSDT:-3.78%, ETHUSDT:+36.90%, XRPUSDT:-14.13% |

All-hours baseline versus the best gated setting for the same entry rule and fee mode:

| Entry / fee | Baseline tune | Baseline prove | Best gate | Gated tune | Gated prove |
|---|---|---|---|---|---|
| current / taker | -27.36% | -37.61% | gate 6 | -8.48% | +21.61% |
| confirm2 / taker | +5.91% | -8.12% | gate 16 | +8.39% | -3.78% |
| confirm2 / maker | +14.34% | -5.01% | gate 16 | +14.70% | -1.14% |

Gating to the cheapest hours changes the returns in both directions. It helps the current rule and the confirm2 maker rows slightly on tune or prove, and hurts confirm2 taker on prove, but it does not remove the fee drag: no gate setting is positive on both tune and prove on the median across the three coins. The day-rule block returns here are lower than the full 12-month table in `docs/DAYTRADING_BACKTEST.md` because the 12 months are split into three shorter blocks; the full-year confirm2 maker row is positive on BTC/ETH and negative on XRP.

## 7. Limits and what would be needed next

- **Venue**: Binance USDT-M perpetual futures, not Kraken spot and not the Coinbase candles in the day rule. Fees and tick sizes differ. The measured spread/slippage is evidence about this venue and these sizes, not a promise for Kraken.
- **No top-of-book for 2025-2026 and no liquidation file.** The cost estimates come from trades and percentage-band depth; forced liquidations are proxied by large aggressive flow. Queue position is modelled with two crude levels (0 and one median second of flow). The 2023 calibration above shows the tape spread estimate can be several times too high or too low by symbol; the slippage numbers include real fill prices but not untouched book levels.
- **Sampling**: 12 days per symbol (48 symbol-days) chosen calm/stress across 2025-2026, not every day. Events are 5-minute quotes and top 60 bursts per side per day. No gaps were filled.
- **Maker fills** use trade-through logic at 1-second resolution; real queue priority, cancel/replace latency and hidden orders are not modelled.
- **Fees kept at the paper values** (0.40% taker, 0.16% maker) on purpose. They dominate all four tests. Lowering them would change live assumptions and is not allowed here.
- **What would be needed for an edge to survive**: a positive median across a grid on tune and prove, enough events, a positive sealed block, and then the same fixes to fees and risk. None of that happened here. The next honest step is not more indicator rules; it would be a venue with lower fees or a signal with an edge larger than 80 bps per round trip.

## How to re-run

```sh
python3 tools/fetch_execution_data.py      # downloads raw archives in memory, writes data/execution/
python3 tools/execution_edge_report.py     # writes data/execution/results.json and docs/EXECUTION_EDGE.md
```

The manual-only workflow **execution-edge** (`.github/workflows/execution.yml`) runs the same two commands and commits the compact summaries, results and this report. It never changes a live bot.

## Live paper fill rule (next-open fills)

The live paper bots now fill the way the backtest fills. A signal that appears on a closed candle does not trade at that candle's close. It becomes a pending order and fills at the open of the next candle. That next open is the fill price, plus the usual paper fee and measured slippage, for both entries and rule-based exits. The signal candle itself is never used as a fill candle.

Stops and liquidation are unchanged and still work inside the bar. A stop can fill mid-candle, and a gap through a stop still fills at the stop or the gap price under the existing rules. When a pending entry meets a stop on the same fill candle, the stop has priority: a gap through the stop skips the entry, and a stop hit after entry still closes the position on that candle. The bot never opens and closes on a candle in a way the backtest engine cannot also do.

Pending orders are saved in each bot's state file (`pending_entry` / `pending_exit`), so a workflow restart does not lose or duplicate them. The positions view lists each one with a "fills at next open" line. If the bot misses a tick and the next candle has already closed when it runs, the order fills at the first candle open after the signal and the log marks it `LATE FILL`. One signal fills at most once. Maker limit orders and the paper policy, bot rules, fees and pool guard are unchanged.

Each bot scorecard has a comparison line: trades closed since this change count as **next-open fills**, while older trades keep their old same-candle label, so old and new results are not mixed without a note.

This matches the backtest engine (`bt_engine`, and the JavaScript engine in `docs/backtest-engine.js`) because both wait for a closed candle to produce a signal and then execute at the next candle's open with the same fee and slippage model. Live results are no longer flattered by an impossible fill at the signal candle's close.
