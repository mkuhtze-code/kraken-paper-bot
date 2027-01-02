# Gate V2 results: re-judge, full grid and live bot

Date: 2027-01-02

Gate definition: [docs/GATE_V2.md](GATE_V2.md). Raw files: `data/gate_v2_rejudge_20270102.json`, `data/gate_v2_grid_20270102.json`.

## Part 2: fresh re-judge of the strongest candidates

All rows are fresh runs with the same data, splits, costs, rules and code as `tools/price_action_research.py`: Binance spot USDT 15m cached data aggregated to 1h/4h/1d, 7 coins, 2021-01-01 to 2026-11-30, 0.10% taker per fill, measured slippage, next-open fills, stops inside the bar, 1% risk, 1x, short borrow 0.03%/day. The old gate verdict and the new Gate V2 verdict are both computed on the same fresh sealed unseen result.

Old gate = at least 10 trades, profit factor > 1, net return > 0, median trade > 0. Gate V2 = pooled trades >= 30 across at least 2 symbols, profit factor > 1.2, net return > 0, average trade > 0, worst drawdown < 25%, with no median condition.

| Candidate | TF | Tune trades / PF / net | Prove trades / PF / net | Sealed trades | Symbols | Sealed PF | Sealed net | Avg trade | Worst DD | Win rate | Trades/yr | Median (readout) | Old gate | Gate V2 |
|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| Pin bar at a level, 1d (pivot 3, wick 2.0, trend 20, stop 0.25 ATR beyond pin, exit 20) | | 1d | 162 / 1.757 / +11.05% | 90 / 1.684 / +5.28% | 91 | 7 | 2.307 | +8.37% | $+64.36 | 9.60% | 33.0% | 8.80 | $-44.13 | FAIL | PASS |
| 55-day high volume breakout, 1d (volume > 1.5 x 20-day average, 1.5 ATR stop, exit 20) | | 1d | 59 / 3.117 / +11.66% | 37 / 5.067 / +12.60% | 32 | 7 | 1.356 | +0.96% | $+21.04 | 8.42% | 34.4% | 3.09 | $-98.36 | FAIL | REJECTED_LUCK |
| 4h volume breakout (55-bar high, volume > 1.5 x 20-bar average, 1.5 ATR stop, exit 20) | | 4h | 411 / 1.722 / +33.27% | 228 / 1.616 / +11.92% | 192 | 7 | 1.351 | +6.53% | $+23.81 | 17.87% | 27.1% | 18.56 | $-98.01 | FAIL | PASS |
| 20/10 daily breakout (20-day high entry, exit below 10-day average, 1.5 ATR stop) | | 1d | 156 / 2.947 / +25.88% | 82 / 3.668 / +14.25% | 75 | 7 | 1.369 | +2.13% | $+19.88 | 9.03% | 30.7% | 7.25 | $-66.30 | FAIL | REJECTED_LUCK |
| 20/10 daily breakout, Donchian reading (20-day high entry, exit below 10-day low, 1.5 ATR stop) | | 1d | 122 / 3.168 / +27.88% | 64 / 3.8 / +17.46% | 63 | 7 | 0.813 | -1.12% | $-12.43 | 16.26% | 27.0% | 6.09 | $-97.56 | FAIL | FAIL |
| Best price-action family by tune: market structure, 1d (5-bar pivot + HH/HL/LL filter) | | 1d | 75 / 2.539 / +6.87% | 38 / 1.282 / +0.57% | 38 | 7 | 1.196 | +0.43% | $+7.88 | 4.52% | 44.7% | 3.67 | $-19.66 | FAIL | FAIL |
| Support/resistance rejection, 1d (3-bar pivots, 100-bar level life) | | 1d | 87 / 3.112 / +18.00% | 111 / 2.362 / +15.48% | 74 | 7 | 0.707 | -2.43% | $-22.96 | 28.51% | 9.5% | 7.15 | $-94.69 | FAIL | FAIL |
| Support/resistance breakout + retest, 1d (retest within 3 bars) | | 1d | 65 / 6.9 / +43.14% | 163 / 0.441 / -9.98% | 68 | 7 | 0.395 | -4.54% | $-46.78 | 33.75% | 8.8% | 6.57 | $-92.51 | FAIL | FAIL |
| Inside bar compression, 1d (fixed) | | 1d | 49 / 2.961 / +12.40% | 67 / 1.351 / +2.94% | 65 | 7 | 0.494 | -4.18% | $-45.03 | 36.62% | 7.7% | 6.28 | $-97.01 | FAIL | FAIL |
| False breakout (sweep), 1d (5-bar swing sweep) | | 1d | 253 / 1.016 / +0.42% | 115 / 1.314 / +3.58% | 150 | 7 | 1.04 | +0.62% | $+2.88 | 10.29% | 28.7% | 14.50 | $-98.22 | FAIL | FAIL |

**What Part 2 shows**

- **Pin bar at a level on daily candles: PASS under Gate V2.** Sealed: 91 pooled trades, 7 symbols, PF 2.307, net +8.37%, average trade +$64.36, worst DD 9.60%, win rate 33.0%, 8.80 trades/year. Median trade -$44.13 is shown but no longer decides the pass. Old gate failed only on that median.
- **55-day high volume breakout on 1d: sealed Gate V2 pass, now REJECTED_LUCK by the luck test.** Sealed: 32 trades, 7 symbols, PF 1.356, net +0.96%, average trade +$21.04, worst DD 8.42%, win rate 34.4%, 3.09 trades/year; median -$98.36 readout. Old gate failed on median only. The luck test rejected it: 16.15% of random trials match/beat net and 16.75% match/beat PF; 32 trades is thin and the 1d volume family has no valid pass left.
- **4h volume breakout: PASS under Gate V2.** Sealed: 192 trades, 7 symbols, PF 1.351, net +6.53%, average trade +$23.81, worst DD 17.87%, win rate 27.1%, 18.56 trades/year; median -$98.01 readout. Old gate failed on median only.
- **20/10 daily breakout: sealed Gate V2 pass in the moving-average reading, now REJECTED_LUCK by the luck test** (20-day high, exit below 10-day average): 75 trades, 7 symbols, PF 1.369, net +2.13%, average trade +$19.88, DD 9.03%. The luck test rejected it: 4.40% match/beat net and 5.15% match/beat PF, over the 5% line on PF; the daily 20/10 family has no valid pass left. The Donchian reading (exit below 10-day low) loses on unseen data (PF 0.813, net -1.12%) and fails Gate V2. This candidate name was not defined in the repo, so both common readings were tested and are reported.
- **Best of the price-action families (market structure, support/resistance, inside bars, sweeps): FAIL under Gate V2.** The best of those families by tune was market structure on 1d; sealed PF was 1.196 (just below 1.2), net +0.43%, DD 4.52%, 38 trades across 7 symbols. The 1h and 4h rows also fail; the full fresh rows (including 1h/4h) are in the raw JSON and all fail Gate V2.
- Other price-action families (S/R rejection, S/R retest, inside bars, sweep) also fail Gate V2 on every timeframe; their best sealed rows are shown above and the rest are in the raw JSON. None passes.

**Luck test, multiple-testing count and forward-only update (2027-01-02):** full details are in [docs/LUCK_TEST.md](LUCK_TEST.md) and `data/luck_test_20270102.json`. Of the four Part 2 Gate V2 rows, two hold the luck test and remain sealed-block passes with **sealed-block pass, forward test pending**; two are **REJECTED_LUCK** and leave every passing list and the promotion path.

- **Pin bar at a level, 1d:** holds against random entry (real net +8.37% / PF 2.307; random median net -0.63% / PF 0.946; 1.8% of 2,000 random trials match/beat net, 0.55% match/beat PF). Tried 481 settings in this family, chance-adjusted chance this is luck is 100.0% (Bonferroni). Forward block 2026-12-01 onward: 0 trades, pending.
- **55-day high volume breakout, 1d:** **REJECTED_LUCK** (real net +0.96% / PF 1.356; random median net -0.70% / PF 0.795; 16.15% match/beat net, 16.75% match/beat PF). Tried 1,441 settings in this family, chance-adjusted chance this is luck is 100.0%. Not eligible for promotion, even if the forward block later passes. Resolution: not worth trying as-is; use the held 4h volume breakout or a new daily family on a longer sample.
- **4h volume breakout:** holds against random entry (real net +6.53% / PF 1.351; random median net -4.79% / PF 0.755; 0.35% match/beat net, 0.70% match/beat PF). Tried 1,441 settings in this family, chance-adjusted chance this is luck is 100.0%. Forward: 0 trades, pending.
- **20/10 daily breakout (SMA reading):** **REJECTED_LUCK** on the profit-factor share (real net +2.13% / PF 1.369; random median net -1.57% / PF 0.768; 4.40% match/beat net, 5.15% match/beat PF, above 5%). Tried 2 settings in this family, chance-adjusted chance this is luck is 10.3%. Not eligible for promotion. The family is marked needs_replacement; this exact setting is not worth forwarding.

## Part 3: full parameter grid for the two strongest families

The two strongest families after Part 2 are **pin bar at a level** and **volume breakout**. Both were run on the full grid below, on 1d and 4h, across BTC, ETH, SOL, XRP, BNB, DOGE and ADA. Data, costs, splits and execution are the same as Part 2. Selection used tune only; top tune settings were checked on prove; the best five prove-passing settings were run once on sealed unseen. Median is kept as a readout.

**Grid dimensions**

- Volume breakout (1,440 settings per timeframe): breakout length 10, 20, 35, 55, 80, 100; exit average 10, 20, 50; volume gate off or on with factor 1.2, 1.5, 2.0 (20-bar average); ATR stop 1.0, 1.5, 2.0, 3.0; trend filter off, 20, 50, 100, 200. Long only.
- Pin bar at a level (480 settings per timeframe): swing pivot 3 or 5; wick ratio 1.5, 2.0, 2.5, 3.0; exit average 10, 20, 50; stop buffer beyond pin low/high 0.0, 0.25, 0.5, 1.0, 1.5 x ATR; trend filter 20, 50, 100, 200. Level life 200 bars, location 0.5 ATR, long and short (short borrow 0.03%/day).
- Note: some selected rows differ only in trend-filter length while producing identical trades because the filter did not block any signal. They are kept as separate grid settings; the raw JSON has all of them.

Run on the server VM with no timeout: 3,840 settings, 82.9 seconds. Tune counts: volume 1d 937/1,440 and 4h 511/1,440 met the Gate V2 shape; pin bar 1d 326/480 and 4h 56/480 met the shape. Top 25 tune settings per group were checked on prove; prove-shape passes were volume 1d 12/25, volume 4h 25/25, pin bar 1d 2/25, pin bar 4h 5/25.

### Volume breakout - 1d

| Selected setting (chosen on tune, verified prove) | Tune PF / net | Prove PF / net | Sealed trades | Symbols | Sealed PF | Sealed net | Avg trade | Worst DD | Win rate | Trades/yr | Median (readout) | Gate V2 / final status |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| breakout 35, exit 50, volume off, stop 3.0xATR, trend off | 5.248 / +17.78% | 3.973 / +8.05% | 33 | 7 | 1.694 | +1.69% | $+35.78 | 8.12% | 30.3% | 3.19 | $-56.04 | REJECTED_LUCK |
| breakout 35, exit 50, volume off, stop 3.0xATR, trend 20 | 5.248 / +17.78% | 3.973 / +8.05% | 33 | 7 | 1.694 | +1.69% | $+35.78 | 8.12% | 30.3% | 3.19 | $-56.04 | REJECTED_LUCK |
| breakout 55, exit 10, volume on>2.0x20, stop 2.0xATR, trend off | 5.085 / +9.12% | 4.638 / +6.42% | 20 | 7 | 2.648 | +1.67% | $+58.60 | 3.96% | 50.0% | 1.93 | $+19.82 | FAIL (fewer than 30 pooled trades (20)) |
| breakout 55, exit 10, volume on>2.0x20, stop 2.0xATR, trend 20 | 5.085 / +9.12% | 4.638 / +6.42% | 20 | 7 | 2.648 | +1.67% | $+58.60 | 3.96% | 50.0% | 1.93 | $+19.82 | FAIL (fewer than 30 pooled trades (20)) |
| breakout 55, exit 10, volume on>2.0x20, stop 2.0xATR, trend 50 | 5.085 / +9.12% | 4.638 / +6.42% | 20 | 7 | 2.648 | +1.67% | $+58.60 | 3.96% | 50.0% | 1.93 | $+19.82 | FAIL (fewer than 30 pooled trades (20)) |

### Volume breakout - 4h

| Selected setting (chosen on tune, verified prove) | Tune PF / net | Prove PF / net | Sealed trades | Symbols | Sealed PF | Sealed net | Avg trade | Worst DD | Win rate | Trades/yr | Median (readout) | Gate V2 / final status |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend off | 3.048 / +30.46% | 3.085 / +14.75% | 80 | 7 | 1.522 | +3.18% | $+27.82 | 12.09% | 33.8% | 7.73 | $-59.41 | PASS |
| breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 20 | 3.048 / +30.46% | 3.085 / +14.75% | 80 | 7 | 1.522 | +3.18% | $+27.82 | 12.09% | 33.8% | 7.73 | $-59.41 | PASS |
| breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 50 | 3.048 / +30.46% | 3.085 / +14.75% | 80 | 7 | 1.522 | +3.18% | $+27.82 | 12.09% | 33.8% | 7.73 | $-59.41 | PASS |
| breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 100 | 3.048 / +30.46% | 3.085 / +14.75% | 80 | 7 | 1.522 | +3.18% | $+27.82 | 12.09% | 33.8% | 7.73 | $-59.41 | PASS |
| breakout 100, exit 50, volume on>1.5x20, stop 3.0xATR, trend off | 2.963 / +34.83% | 2.758 / +15.31% | 92 | 7 | 1.585 | +4.05% | $+30.79 | 11.96% | 33.7% | 8.89 | $-59.97 | PASS |

### Pin bar at a level - 1d

| Selected setting (chosen on tune, verified prove) | Tune PF / net | Prove PF / net | Sealed trades | Symbols | Sealed PF | Sealed net | Avg trade | Worst DD | Win rate | Trades/yr | Median (readout) | Gate V2 / final status |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| pivot 5, wick 3.0, exit 50, stop low/high -/+ 0.5xATR, trend 20 | 2.637 / +14.92% | 1.823 / +5.04% | 58 | 7 | 1.795 | +3.62% | $+43.66 | 12.42% | 36.2% | 5.61 | $-66.46 | REJECTED_LUCK |
| pivot 3, wick 3.0, exit 50, stop low/high -/+ 0.5xATR, trend 20 | 2.598 / +15.68% | 1.656 / +4.42% | 70 | 7 | 1.625 | +3.50% | $+34.98 | 13.25% | 32.9% | 6.77 | $-65.76 | REJECTED_LUCK |

### Pin bar at a level - 4h

| Selected setting (chosen on tune, verified prove) | Tune PF / net | Prove PF / net | Sealed trades | Symbols | Sealed PF | Sealed net | Avg trade | Worst DD | Win rate | Trades/yr | Median (readout) | Gate V2 / final status |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| pivot 3, wick 3.0, exit 50, stop low/high -/+ 1.5xATR, trend 100 | 1.525 / +25.32% | 1.294 / +6.34% | 374 | 7 | 1.275 | +5.33% | $+9.97 | 15.74% | 28.6% | 36.15 | $-23.31 | PASS |
| pivot 3, wick 3.0, exit 50, stop low/high -/+ 1.5xATR, trend 20 | 1.481 / +22.85% | 1.427 / +8.19% | 333 | 7 | 1.185 | +3.65% | $+7.67 | 16.40% | 25.2% | 32.19 | $-34.23 | FAIL (profit factor is not above 1.2 (1.185)) |
| pivot 3, wick 2.5, exit 50, stop low/high -/+ 1.5xATR, trend 20 | 1.41 / +20.66% | 1.372 / +7.76% | 365 | 7 | 1.089 | +1.92% | $+3.67 | 16.29% | 23.8% | 35.28 | $-34.21 | FAIL (profit factor is not above 1.2 (1.089)) |
| pivot 3, wick 1.5, exit 50, stop low/high -/+ 1.5xATR, trend 20 | 1.39 / +20.71% | 1.391 / +8.37% | 397 | 7 | 1.084 | +1.97% | $+3.47 | 16.77% | 23.4% | 38.37 | $-35.41 | FAIL (profit factor is not above 1.2 (1.084)) |
| pivot 3, wick 2.0, exit 50, stop low/high -/+ 1.5xATR, trend 20 | 1.361 / +18.76% | 1.389 / +8.21% | 389 | 7 | 1.108 | +2.47% | $+4.45 | 16.48% | 23.9% | 37.60 | $-35.04 | FAIL (profit factor is not above 1.2 (1.108)) |

**Grid outcome**

- **Pin bar 1d:** top tune setting (pivot 5, wick 3.0, exit 50, stop 0.5 ATR, trend 20) passed Gate V2 on sealed: 58 trades, 7 symbols, PF 1.795, net +3.62%, average trade +$43.66, worst DD 12.42%, win rate 36.2%, 5.61 trades/year, median -$66.46 readout. Second selected setting (pivot 3) also passed: 70 trades, PF 1.625, net +3.50%, DD 13.25%. Both are now **REJECTED_LUCK** and are not passes. The live daily pin bar bot uses different settings (pivot 3, wick 2.0, stop 0.25 ATR, exit 20) and held the luck test.
- **Pin bar 4h:** one selected setting passed Gate V2 on sealed: pivot 3, wick 3.0, exit 50, stop 1.5 ATR, trend 100; 374 trades, 7 symbols, PF 1.275, net +5.33%, average trade +$9.97, worst DD 15.74%, win rate 28.6%, 36.15 trades/year, median -$23.31 readout. Four other selected prove-passing settings failed on sealed (PF 1.084-1.185).
- **Volume breakout 1d:** two selected settings passed Gate V2 on sealed, identical trades with trend off or 20: breakout 35, exit 50, volume off, stop 3.0 ATR; 33 trades, 7 symbols, PF 1.694, net +1.69%, average trade +$35.78, worst DD 8.12%, win rate 30.3%, 3.19 trades/year, median -$56.04 readout. Both are now **REJECTED_LUCK** and are not passes; no valid 1d volume-breakout pass remains. The volume-on settings selected by tune made only 20 sealed trades and failed Gate V2 on the 30-trade minimum despite PF 2.648.
- **Volume breakout 4h:** all five selected settings passed Gate V2 on sealed. Best by pre-registered tune order: breakout 100, exit 50, volume on > 2.0x20, stop 3.0 ATR, trend off; 80 trades, 7 symbols, PF 1.522, net +3.18%, average trade +$27.82, worst DD 12.09%, win rate 33.8%, 7.73 trades/year, median -$59.41 readout. The next selected row (volume on > 1.5x20) sealed at PF 1.585, net +4.05% (92 trades); it was not picked because tune ranking put it second, and no choice was made on sealed data.
- Overall, **4 family/timeframe groups have at least one Gate V2 pass and 10 selected settings pass sealed in total**. The grid is many tests on one sealed block; the sealed result is evidence, not a guarantee. The raw JSON holds every setting tried, not only winners. In the luck test, 6 of the 10 selected grid rows hold (five 4h volume rows and the 4h pin bar) and remain **sealed-block pass, forward test pending**. The other 4 rows (both 1d b35 volume rows and both 1d pinbar rows) are **REJECTED_LUCK** and leave every passing list. Multiple-testing count: volume_breakout_1d and 4h tried 1,441 each, pinbar_1d tried 481, pinbar_4h tried 480; all valid grid passes hit the 100% Bonferroni cap, so none is PROMOTED.

## Part 4: bot created from the passing rule

The strongest passing rule on the sealed unseen block is the re-judged **daily pin bar at a level** setting (Part 2): 91 sealed pooled trades across 7 symbols, PF 2.307, net +8.37%, average trade +$64.36, worst DD 9.60%, win rate 33.0%, 8.80 trades/year. Its tune and prove results were positive before sealed (tune PF 1.757 / net +11.05%, prove PF 1.684 / net +5.28%), so it was not selected on unseen data.

Created paper bot:

- **ID:** `pinbar-level-1d`
- **Name:** Pin Bar Level 1d
- **Market / data:** crypto, Binance spot daily (`data_source: binance`, `timeframe: 1d`)
- **Symbols:** BTC/USD, ETH/USD, SOL/USD, XRP/USD, BNB/USD, DOGE/USD, ADA/USD
- **Strategy:** `crypto-pinbar` (engine `pinbar`), profile `crypto-pinbar`
- **Rules:** 3-bar swing pivot plus prior UTC day/week levels; pin wick >= 2.0 x body and >= 60% of range, close in the top/bottom third; trend filter 20-bar average; low/high within 0.5 ATR of the level; stop 0.25 x ATR(14) beyond the pin extreme; exit on a close beyond the 20-bar average, filled next open. Long and short (paper short borrow 0.03%/day).
- **Wallet / pool slice:** $10,000 from the $50,000 pool; pool allocations now `{"pinbar-level-1d": 10000.0}`, free cash $40,000.
- **Sizing and costs:** 1% risk at the stop, 1x leverage, leverage ceiling 1x, taker entries, measured slippage, Binance 0.10% maker/taker fee model.
- **Challenge bot:** `challenge-50-to-1000` was left exactly as it was (wallet $50, leverage 5, risk 2%, enabled).
- **Bot note:** sealed-block Gate V2 pass, forward test pending (docs/GATE_V2.md, docs/GATE_V2_RESULTS.md, docs/LUCK_TEST.md): daily pin bar at a level across BTC, ETH, SOL, XRP, BNB, DOGE and ADA. Sealed unseen pooled: 91 trades, 7 symbols, profit factor 2.307, net return +8.37%, average trade +$64.36, worst drawdown 9.60%, win rate 33.0%, 8.80 trades/year; median trade -$44.13 is a readout only. Binance spot 0.10% taker per fill, measured slippage, next-open fills, 1% risk, 1x leverage, long and short (paper short borrow 0.03%/day). $10,000 of the $50,000 pool. Tried 481 settings in this family, chance-adjusted chance this is luck is 100.0% (Bonferroni); luck test: 1.8% of 2,000 random entry trials match/beat net return, 0.55% match/beat profit factor — holds vs random. It is not PROMOTED until it has at least 30 forward trades from 2026-12-01 onward and holds on that block; its paper live trades count toward that check.

The bot has not traded yet at the time this document was written; its first paper tick will run on the normal bot schedule. It is enabled in `data/bots.json`.

## Part 5: luck test, multiple-testing count and forward-only block (2027-01-02)

- **Luck test:** `tools/luck_test.py` rebuilds real sealed trades for all 4 Part 2 Gate V2 rows, 3 session ledger rows, 4 volatility ledger rows and 10 selected grid rows, then runs 2,000 random-entry trials per setting with the same symbol, block, trade count, side, holding-time distribution, dollar size, fees and slippage. Full table and setting-by-setting findings: [docs/LUCK_TEST.md](LUCK_TEST.md). Luck-suspect when more than 5% of random trials match or beat the real result on net return or profit factor. The 8 luck-suspect rows are **REJECTED_LUCK**; 13 valid pass rows remain and are pending on the forward block.
- **Multiple-testing count:** `tools/multiple_testing.py` counts 14,801 settings tried across 24 family rows (Edge Hunt ledger, 3,840 grid, 20 re-judge candidates, 8 research loops). Every valid pass carries the line "tried N settings in this family, chance-adjusted chance this is luck is X" with Bonferroni correction; rejected rows keep the line as history; fields are in `data/edge_hunt/ledger.json`, `data/edge_hunt/latest.json`, `docs/data/edge_hunt/latest.json`, `data/gate_v2_rejudge_20270102.json`, `data/gate_v2_grid_20270102.json` and `data/multiple_testing_20270102.json`.
- **Forward-only block:** 2026-12-01 00:00 UTC onward is never used for tuning or selection. `gate_v2.evaluate_forward` and `gate_v2.evaluate` add `forward_test` and `promotion`; thresholds are unchanged. A setting is PROMOTED only if it holds on the luck test and on the forward block after at least 30 forward trades and passes Gate V2 there; luck-suspect rows can never be promoted; paper live results count (the exact matching paper bot trades: `challenge-50-to-1000` for the Europe session pass, `pinbar-level-1d` for the daily pin bar pass). Current status: 0 forward trades, so all 13 valid passes keep their sealed label and add **sealed-block pass, forward test pending**; the 8 rejected rows leave the passing lists and the promotion path. No pass is relabelled as passed. Tools: `gate_v2.py`, `tools/edge_hunt.py`, `tools/multiple_testing.py`, tests in `tests/test_luck_test.py`.

## Files changed for this job

- New: `gate_v2.py`, `tests/test_gate_v2.py`, `tools/gate_v2_rejudge.py`, `tools/gate_v2_search.py`, `docs/GATE_V2.md`, `docs/GATE_V2_RESULTS.md`, `tests/test_pinbar.py`, raw result JSON files.
- Engine/rule additions for pin bar: `rules.py` (`evaluate_pinbar_entry`, `evaluate_pinbar_exit`), `runner.py` (`_tick_symbol_pinbar`), `profiles.py` (`crypto-pinbar`), `registry.py` (pin bar fields), `strategies.py` / `strategies.json` / `docs/data/strategies.json` / `docs/data/backtest/index.json` (`crypto-pinbar` strategy), `config.py` (BNB/USD added to supported crypto symbols so the 7-coin tested set can run).
- Bot/pool: `data/bots.json`, `data/pool.json`.
