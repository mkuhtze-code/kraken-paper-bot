# Challenge bot exit study

Generated 2027-01-02T06:38:16Z from `tools/challenge_exit_study.py`; raw results: `data/challenge_exit_study_20270102.json`.

## Question

Does a take-profit, break-even, or trailing-stop exit beat the current challenge exit (trend break only) on unseen data, with the same entry? The entry is the challenge rule: BTC/USD 15m trend short, close below the 10-bar average, a fresh 3-bar low, and a falling 10-bar average; 2 ATR(14) stop; shorts on. The baseline exit closes the short when a 15m candle closes back above the 10-bar average, with no take profit.

## Method

- Data: Binance 15m candles, 2021-01-01 to 2026-11-30 for BTC, ETH, XRP and SOL.
- Costs: Binance 0.10% maker / 0.10% taker, counted as 0.10% per fill; measured slippage per pair (BTC 0.30 bps, ETH 0.75 bps, XRP 1.55 bps, SOL 1.32 bps); short borrow 0.03%/day and paper funding 8%/year; entries and queued exits fill at the next candle open; stops fill inside the candle.
- Sizing: $10,000 start, 2% risk, 5x leverage (ceiling 5x).
- Variants: baseline (trend exit only); take profit at 1R, 1.5R, 2R and 3R, where R is the 2 ATR stop distance; break-even after the open gain covers the round-trip fees (2 x 0.10% = 0.20% gain), then the normal exit; break-even plus a trailing stop 1 ATR and 2 ATR behind the best price, starting after break-even arms; take profit at 1R or 1.5R with break-even after fees.
- Splits: tune is the first half (2021-01-01 to 2023-12-17), prove is the next quarter (2023-12-17 to 2025-06-09), sealed is the unseen final quarter (2025-06-09 to 2026-11-30). The choice is made on tune, checked on prove, and decided on sealed only. No variant was applied to the live bot unless it clearly beat the baseline on sealed.
- Judged on median trade R, profit factor, worst drawdown, and net return after all costs, not one best trade.

## Sealed unseen results (decisive block)

### BTC/USD (slippage 0.3 bps; sealed 2025-06-09 to 2026-11-30)

| Variant | Trades | Median R | Profit factor | Worst DD | Net return | Win rate |
|---|---:|---:|---:|---:|---:|---:|
| Baseline: trend exit only (no take profit) | 2341 | -0.530 | 0.208 | 100.0% | -100.0% | 17.4% |
| Take profit at 1R | 2718 | -0.478 | 0.175 | 100.0% | -100.0% | 27.3% |
| Take profit at 1.5R | 2585 | -0.508 | 0.209 | 100.0% | -100.0% | 22.0% |
| Take profit at 2R | 2501 | -0.517 | 0.207 | 100.0% | -100.0% | 19.4% |
| Take profit at 3R | 2427 | -0.522 | 0.194 | 100.0% | -100.0% | 18.2% |
| Break-even after fees, then normal exit | 2611 | -0.366 | 0.166 | 100.0% | -100.0% | 12.3% |
| Break-even + 1 ATR trailing stop | 3073 | -0.254 | 0.152 | 100.0% | -100.0% | 21.4% |
| Break-even + 2 ATR trailing stop | 2731 | -0.332 | 0.154 | 100.0% | -100.0% | 14.4% |
| Take profit at 1R + break-even after fees | 2869 | -0.317 | 0.157 | 100.0% | -100.0% | 20.9% |
| Take profit at 1.5R + break-even after fees | 2787 | -0.338 | 0.168 | 100.0% | -100.0% | 16.0% |

### ETH/USD (slippage 0.7499999999999999 bps; sealed 2025-06-09 to 2026-11-30)

| Variant | Trades | Median R | Profit factor | Worst DD | Net return | Win rate |
|---|---:|---:|---:|---:|---:|---:|
| Baseline: trend exit only (no take profit) | 2206 | -0.460 | 0.362 | 100.0% | -100.0% | 21.1% |
| Take profit at 1R | 2561 | -0.425 | 0.369 | 100.0% | -100.0% | 29.1% |
| Take profit at 1.5R | 2424 | -0.449 | 0.385 | 100.0% | -100.0% | 24.1% |
| Take profit at 2R | 2361 | -0.454 | 0.394 | 100.0% | -100.0% | 22.6% |
| Take profit at 3R | 2291 | -0.455 | 0.353 | 100.0% | -100.0% | 21.5% |
| Break-even after fees, then normal exit | 2604 | -0.238 | 0.280 | 100.0% | -100.0% | 12.4% |
| Break-even + 1 ATR trailing stop | 3086 | -0.182 | 0.324 | 100.0% | -100.0% | 23.1% |
| Break-even + 2 ATR trailing stop | 2735 | -0.224 | 0.293 | 100.0% | -100.0% | 15.6% |
| Take profit at 1R + break-even after fees | 2906 | -0.215 | 0.278 | 100.0% | -100.0% | 19.3% |
| Take profit at 1.5R + break-even after fees | 2813 | -0.227 | 0.284 | 100.0% | -100.0% | 15.5% |

### XRP/USD (slippage 1.55 bps; sealed 2025-06-09 to 2026-11-30)

| Variant | Trades | Median R | Profit factor | Worst DD | Net return | Win rate |
|---|---:|---:|---:|---:|---:|---:|
| Baseline: trend exit only (no take profit) | 2296 | -0.464 | 0.421 | 100.0% | -100.0% | 22.5% |
| Take profit at 1R | 2671 | -0.440 | 0.378 | 100.0% | -100.0% | 29.7% |
| Take profit at 1.5R | 2518 | -0.452 | 0.412 | 100.0% | -100.0% | 25.1% |
| Take profit at 2R | 2436 | -0.457 | 0.432 | 100.0% | -100.0% | 24.0% |
| Take profit at 3R | 2370 | -0.461 | 0.414 | 100.0% | -100.0% | 22.9% |
| Break-even after fees, then normal exit | 2765 | -0.222 | 0.339 | 100.0% | -100.0% | 13.1% |
| Break-even + 1 ATR trailing stop | 3259 | -0.178 | 0.337 | 100.0% | -100.0% | 22.6% |
| Break-even + 2 ATR trailing stop | 2875 | -0.214 | 0.379 | 100.0% | -100.0% | 15.4% |
| Take profit at 1R + break-even after fees | 3087 | -0.206 | 0.334 | 100.0% | -100.0% | 19.3% |
| Take profit at 1.5R + break-even after fees | 2973 | -0.217 | 0.365 | 100.0% | -100.0% | 15.0% |

### SOL/USD (slippage 1.32 bps; sealed 2025-06-09 to 2026-11-30)

| Variant | Trades | Median R | Profit factor | Worst DD | Net return | Win rate |
|---|---:|---:|---:|---:|---:|---:|
| Baseline: trend exit only (no take profit) | 2248 | -0.451 | 0.421 | 100.0% | -100.0% | 22.4% |
| Take profit at 1R | 2588 | -0.426 | 0.467 | 100.0% | -100.0% | 30.9% |
| Take profit at 1.5R | 2448 | -0.443 | 0.483 | 100.0% | -100.0% | 25.2% |
| Take profit at 2R | 2383 | -0.447 | 0.457 | 100.0% | -100.0% | 23.4% |
| Take profit at 3R | 2316 | -0.447 | 0.452 | 100.0% | -100.0% | 22.8% |
| Break-even after fees, then normal exit | 2690 | -0.202 | 0.399 | 100.0% | -100.0% | 13.3% |
| Break-even + 1 ATR trailing stop | 3176 | -0.167 | 0.425 | 100.0% | -100.0% | 23.2% |
| Break-even + 2 ATR trailing stop | 2801 | -0.194 | 0.431 | 100.0% | -100.0% | 15.7% |
| Take profit at 1R + break-even after fees | 2993 | -0.189 | 0.421 | 100.0% | -100.0% | 20.2% |
| Take profit at 1.5R + break-even after fees | 2885 | -0.196 | 0.417 | 100.0% | -100.0% | 15.7% |

## Verdict

No variant clearly beats the baseline on unseen data. Every variant and the baseline lose about 100% of the starting equity in the sealed block, with 100% worst drawdown, because the rule takes thousands of trades with a negative edge and pays fees, slippage, borrow and funding on each one. Some variants change the median trade or profit factor in one pair, but none improves the whole curve, worst drawdown and net return together on sealed. Applying an exit change would be curve-fitting to a losing sample.

**Decision: leave the challenge exit rule unchanged.** The challenge bot keeps the trend exit only: no take profit, no break-even and no trailing stop. The owner’s complaint (a +$0.22 win gave back to about $0.01) is real, but the study does not support a change: every tested exit still loses on unseen data. Any future rule change needs a different edge or entry first, then a fresh study.

Variants that beat baseline on all three sealed metrics in at least one pair (not a clear win overall because losses remain ~100%): SOL:be_trail_1atr, SOL:be_trail_2atr.

## All splits (tune / prove / sealed)

### BTC/USD — all blocks

| Variant | Split | Trades | Median R | Profit factor | Worst DD | Net return |
|---|---|---:|---:|---:|---:|---:|
| Baseline: trend exit only (no take profit) | tune | 3801 | -0.442 | 0.520 | 100.0% | -100.0% |
| Baseline: trend exit only (no take profit) | prove | 2317 | -0.502 | 0.363 | 100.0% | -100.0% |
| Baseline: trend exit only (no take profit) | sealed | 2341 | -0.530 | 0.208 | 100.0% | -100.0% |
| Take profit at 1R | tune | 4231 | -0.403 | 0.643 | 100.0% | -100.0% |
| Take profit at 1R | prove | 2637 | -0.466 | 0.291 | 100.0% | -100.0% |
| Take profit at 1R | sealed | 2718 | -0.478 | 0.175 | 100.0% | -100.0% |
| Take profit at 1.5R | tune | 4050 | -0.427 | 0.604 | 100.0% | -100.0% |
| Take profit at 1.5R | prove | 2518 | -0.491 | 0.314 | 100.0% | -100.0% |
| Take profit at 1.5R | sealed | 2585 | -0.508 | 0.209 | 100.0% | -100.0% |
| Take profit at 2R | tune | 3964 | -0.435 | 0.615 | 100.0% | -100.0% |
| Take profit at 2R | prove | 2448 | -0.497 | 0.357 | 100.0% | -100.0% |
| Take profit at 2R | sealed | 2501 | -0.517 | 0.207 | 100.0% | -100.0% |
| Take profit at 3R | tune | 3855 | -0.435 | 0.548 | 100.0% | -100.0% |
| Take profit at 3R | prove | 2393 | -0.500 | 0.329 | 100.0% | -100.0% |
| Take profit at 3R | sealed | 2427 | -0.522 | 0.194 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | tune | 4550 | -0.203 | 0.390 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | prove | 2621 | -0.304 | 0.321 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | sealed | 2611 | -0.366 | 0.166 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | tune | 5288 | -0.156 | 0.481 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | prove | 3105 | -0.220 | 0.281 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | sealed | 3073 | -0.254 | 0.152 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | tune | 4726 | -0.194 | 0.424 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | prove | 2738 | -0.283 | 0.331 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | sealed | 2731 | -0.332 | 0.154 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | tune | 4948 | -0.182 | 0.521 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | prove | 2915 | -0.266 | 0.265 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | sealed | 2869 | -0.317 | 0.157 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | tune | 4826 | -0.194 | 0.505 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | prove | 2819 | -0.287 | 0.294 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | sealed | 2787 | -0.338 | 0.168 | 100.0% | -100.0% |

### ETH/USD — all blocks

| Variant | Split | Trades | Median R | Profit factor | Worst DD | Net return |
|---|---|---:|---:|---:|---:|---:|
| Baseline: trend exit only (no take profit) | tune | 4458 | -0.447 | 0.603 | 100.0% | -100.0% |
| Baseline: trend exit only (no take profit) | prove | 2213 | -0.455 | 0.444 | 100.0% | -100.0% |
| Baseline: trend exit only (no take profit) | sealed | 2206 | -0.460 | 0.362 | 100.0% | -100.0% |
| Take profit at 1R | tune | 4913 | -0.416 | 0.656 | 100.0% | -100.0% |
| Take profit at 1R | prove | 2541 | -0.414 | 0.387 | 100.0% | -100.0% |
| Take profit at 1R | sealed | 2561 | -0.425 | 0.369 | 100.0% | -100.0% |
| Take profit at 1.5R | tune | 4750 | -0.437 | 0.641 | 100.0% | -100.0% |
| Take profit at 1.5R | prove | 2434 | -0.444 | 0.398 | 100.0% | -100.0% |
| Take profit at 1.5R | sealed | 2424 | -0.449 | 0.385 | 100.0% | -100.0% |
| Take profit at 2R | tune | 4618 | -0.442 | 0.645 | 100.0% | -100.0% |
| Take profit at 2R | prove | 2361 | -0.450 | 0.407 | 100.0% | -100.0% |
| Take profit at 2R | sealed | 2361 | -0.454 | 0.394 | 100.0% | -100.0% |
| Take profit at 3R | tune | 4570 | -0.443 | 0.680 | 100.0% | -100.0% |
| Take profit at 3R | prove | 2288 | -0.453 | 0.461 | 100.0% | -100.0% |
| Take profit at 3R | sealed | 2291 | -0.455 | 0.353 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | tune | 5373 | -0.184 | 0.567 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | prove | 2649 | -0.216 | 0.402 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | sealed | 2604 | -0.238 | 0.280 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | tune | 6309 | -0.142 | 0.648 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | prove | 3180 | -0.166 | 0.391 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | sealed | 3086 | -0.182 | 0.324 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | tune | 5596 | -0.173 | 0.600 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | prove | 2791 | -0.201 | 0.419 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | sealed | 2735 | -0.224 | 0.293 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | tune | 5873 | -0.162 | 0.605 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | prove | 2944 | -0.195 | 0.309 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | sealed | 2906 | -0.215 | 0.278 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | tune | 5703 | -0.173 | 0.654 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | prove | 2850 | -0.204 | 0.352 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | sealed | 2813 | -0.227 | 0.284 | 100.0% | -100.0% |

### XRP/USD — all blocks

| Variant | Split | Trades | Median R | Profit factor | Worst DD | Net return |
|---|---|---:|---:|---:|---:|---:|
| Baseline: trend exit only (no take profit) | tune | 4386 | -0.421 | 0.479 | 100.0% | -100.0% |
| Baseline: trend exit only (no take profit) | prove | 2208 | -0.423 | 0.434 | 100.0% | -100.0% |
| Baseline: trend exit only (no take profit) | sealed | 2296 | -0.464 | 0.421 | 100.0% | -100.0% |
| Take profit at 1R | tune | 4953 | -0.397 | 0.692 | 100.0% | -100.0% |
| Take profit at 1R | prove | 2542 | -0.408 | 0.411 | 100.0% | -100.0% |
| Take profit at 1R | sealed | 2671 | -0.440 | 0.378 | 100.0% | -100.0% |
| Take profit at 1.5R | tune | 4711 | -0.416 | 0.658 | 100.0% | -100.0% |
| Take profit at 1.5R | prove | 2402 | -0.416 | 0.423 | 100.0% | -100.0% |
| Take profit at 1.5R | sealed | 2518 | -0.452 | 0.412 | 100.0% | -100.0% |
| Take profit at 2R | tune | 4595 | -0.421 | 0.640 | 100.0% | -100.0% |
| Take profit at 2R | prove | 2336 | -0.423 | 0.432 | 100.0% | -100.0% |
| Take profit at 2R | sealed | 2436 | -0.457 | 0.432 | 100.0% | -100.0% |
| Take profit at 3R | tune | 4499 | -0.419 | 0.573 | 100.0% | -100.0% |
| Take profit at 3R | prove | 2280 | -0.426 | 0.491 | 100.0% | -100.0% |
| Take profit at 3R | sealed | 2370 | -0.461 | 0.414 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | tune | 5401 | -0.171 | 0.508 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | prove | 2680 | -0.196 | 0.328 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | sealed | 2765 | -0.222 | 0.339 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | tune | 6285 | -0.131 | 0.770 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | prove | 3193 | -0.150 | 0.428 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | sealed | 3259 | -0.178 | 0.337 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | tune | 5635 | -0.162 | 0.645 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | prove | 2813 | -0.184 | 0.370 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | sealed | 2875 | -0.214 | 0.379 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | tune | 5840 | -0.157 | 0.753 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | prove | 2961 | -0.178 | 0.391 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | sealed | 3087 | -0.206 | 0.334 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | tune | 5682 | -0.165 | 0.726 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | prove | 2864 | -0.189 | 0.390 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | sealed | 2973 | -0.217 | 0.365 | 100.0% | -100.0% |

### SOL/USD — all blocks

| Variant | Split | Trades | Median R | Profit factor | Worst DD | Net return |
|---|---|---:|---:|---:|---:|---:|
| Baseline: trend exit only (no take profit) | tune | 4391 | -0.365 | 0.754 | 100.0% | -100.0% |
| Baseline: trend exit only (no take profit) | prove | 2249 | -0.398 | 0.537 | 100.0% | -100.0% |
| Baseline: trend exit only (no take profit) | sealed | 2248 | -0.451 | 0.421 | 100.0% | -100.0% |
| Take profit at 1R | tune | 5034 | -0.345 | 0.842 | 100.0% | -100.0% |
| Take profit at 1R | prove | 2589 | -0.370 | 0.620 | 100.0% | -100.0% |
| Take profit at 1R | sealed | 2588 | -0.426 | 0.467 | 100.0% | -100.0% |
| Take profit at 1.5R | tune | 4782 | -0.358 | 0.833 | 100.0% | -100.0% |
| Take profit at 1.5R | prove | 2443 | -0.395 | 0.601 | 100.0% | -100.0% |
| Take profit at 1.5R | sealed | 2448 | -0.443 | 0.483 | 100.0% | -100.0% |
| Take profit at 2R | tune | 4635 | -0.366 | 0.824 | 100.0% | -100.0% |
| Take profit at 2R | prove | 2374 | -0.398 | 0.576 | 100.0% | -100.0% |
| Take profit at 2R | sealed | 2383 | -0.447 | 0.457 | 100.0% | -100.0% |
| Take profit at 3R | tune | 4500 | -0.366 | 0.807 | 100.0% | -100.0% |
| Take profit at 3R | prove | 2307 | -0.399 | 0.570 | 100.0% | -100.0% |
| Take profit at 3R | sealed | 2316 | -0.447 | 0.452 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | tune | 5763 | -0.119 | 0.674 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | prove | 2868 | -0.154 | 0.448 | 100.0% | -100.0% |
| Break-even after fees, then normal exit | sealed | 2690 | -0.202 | 0.399 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | tune | 6595 | -0.099 | 0.796 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | prove | 3325 | -0.128 | 0.548 | 100.0% | -100.0% |
| Break-even + 1 ATR trailing stop | sealed | 3176 | -0.167 | 0.425 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | tune | 5950 | -0.115 | 0.717 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | prove | 2962 | -0.149 | 0.488 | 100.0% | -100.0% |
| Break-even + 2 ATR trailing stop | sealed | 2801 | -0.194 | 0.431 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | tune | 6255 | -0.111 | 0.795 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | prove | 3170 | -0.146 | 0.490 | 100.0% | -100.0% |
| Take profit at 1R + break-even after fees | sealed | 2993 | -0.189 | 0.421 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | tune | 6083 | -0.116 | 0.766 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | prove | 3050 | -0.151 | 0.500 | 100.0% | -100.0% |
| Take profit at 1.5R + break-even after fees | sealed | 2885 | -0.196 | 0.417 | 100.0% | -100.0% |

## Notes

- Baseline and variants all start each split from $10,000, so a wiped-out first half does not hide a later result; this measures the edge on each block, not a single compounded path.
- Break-even trigger uses the fee round trip only (0.20% gross gain). Trailing uses current ATR and moves only in the trade’s favour; it starts after break-even arms.
- Fees are charged on both fills; stop exits and trend exits both pay measured slippage and taker fee. Short borrow and paper funding are charged for time in the trade.
