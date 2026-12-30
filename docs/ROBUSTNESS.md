# Robustness attack: research winners

This report attacks trend crypto 4h (trend-crypto-4h-20261229-1) and trend crypto 1d (trend-crypto-1d-20261229-1). It is the gate before any promotion. It never changes fees, rules or any live bot setting. It does not add a proposal. The numbers are after the same fee model as the loop (taker 0.40% on exits, maker 0.16% on maker entries, 0.05% slippage per fill) unless a test says otherwise.

Method (the same for every winner):

1. **New seeds.** Four new seeds (2, 3, 4, 5) draw a new random split and a new random population of 200 variants each. The winner settings stay fixed. The split keeps the 50/25/25 shape, with a random window length (70% to 100% of the full range) and a random start offset.
2. **New block splits.** Four other sealed cuts (start offsets and lengths) cover different market conditions. The winner settings stay fixed.
3. **Wider neighbour stress.** Every setting moves one and two steps each way (choice settings take their other value) inside the bounds. All neighbours are scored on the original tune, prove and sealed blocks. The centre is shown only for reference; the summary is the whole neighbourhood.
4. **Cost attack.** The winner and its neighbourhood are rerun with taker entries only, then with taker entries and doubled slippage (0.10% per fill).
5. **Sealed win split.** The sealed block is cut by UTC week (Monday start). The market week is up when the median coin buy-and-hold return in that week is above zero, down when it is below zero. Weekly P&L is mark-to-market from the winner equity curve.

Scoring rule: judge the distribution, not one row. Each table shows the median, the share beating fees, the share beating hold after fees, the 10-90 spread and drawdown. A **PROMOTE** needs all five tests to pass with a positive median, the winner to beat fees after both cost cases, the centre to sit on a plateau, and sealed drawdown at or below 25% (playbook kill rule). A failed cost attack, a spike, a non-positive median on new seeds or cuts, or 80% or more of the gain from three weeks is **REJECT**. Other failures are **HOLD**.

Re-run on any winner run report: `node research/run.js robustness --run-id <run-id> [--run-id ...] --out docs/ROBUSTNESS.md`, or start the manual-only **robustness-attack** workflow (.github/workflows/robustness.yml). Each run saves its numbers in `data/research/robustness/<run-id>.json`; old robustness reports are never overwritten.

## Verdicts

| Winner | Verdict | Reason (one sentence) |
|---|---|---|
| trend crypto 4h (trend-crypto-4h-20261229-1) | **REJECT** | All of the sealed gain came from a handful of weeks (the top 3 weeks made 198.1% of the 5435.99 dollar gain); the sealed drawdown was 39.91%, over the 25% playbook limit. |
| trend crypto 1d (trend-crypto-1d-20261229-1) | **REJECT** | All of the sealed gain came from a handful of weeks (the top 3 weeks made 165.8% of the 4931.85 dollar gain); the sealed drawdown was 32.50%, over the 25% playbook limit. |

## trend crypto 4h (trend-crypto-4h-20261229-1)

- Settings: entry_ma 60, exit_ma 110, breakout 60, slope_lb 10, stop_atr 1, atr_period 18, fee_mode maker (trend, crypto 4h)
- Original sealed result: 54.36% against hold -23.31%, drawdown 39.91%, 128 trades, 4455 variants tried before the choice.
- Original blocks: tune 2016-06-01, prove ends 2024-05-07, sealed 2024-05-07 .. 2026-12-29.

**Verdict: REJECT** — All of the sealed gain came from a handful of weeks (the top 3 weeks made 198.1% of the 5435.99 dollar gain); the sealed drawdown was 39.91%, over the 25% playbook limit.

Gate check: seeds pass, splits pass, neighbours pass, cost pass, weeks FAIL, drawdown FAIL.

### Test 1: new seeds (population and split)

Population: 200 random variants per seed, winner fixed. Seeds: 2, 3, 4, 5.

| Seed | Split (tune start .. sealed end) | Sealed days | Winner tune | Winner prove | Winner sealed | Winner fitness | Hold sealed | Winner DD | Beats fees | Beats hold | Pop median fitness | Pop median sealed | Winner above pop (sealed) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2 | 2016-08-31 .. 2026-10-14 | 924 | 5058.13% | 125.73% | 53.58% | 125.73% | 23.88% | 39.91% | yes | yes | 37.21% | 36.29% | 81.5% |
| 3 | 2017-05-11 .. 2025-08-09 | 753 | 1393.95% | 72.63% | 228.64% | 72.63% | 293.35% | 19.85% | yes | no | 18.92% | 103.45% | 95.5% |
| 4 | 2016-12-16 .. 2026-10-27 | 901 | 5622.98% | 88.31% | 60.48% | 88.31% | 27.95% | 39.91% | yes | yes | 30.34% | 42.55% | 80.5% |
| 5 | 2018-08-10 .. 2026-09-15 | 740 | 396.30% | 70.75% | 68.81% | 70.75% | 35.97% | 39.91% | yes | yes | 32.12% | 42.97% | 87.0% |

Summary over 4 seeds: winner sealed median **64.64%**, 10-90 spread 125.04% (range 53.58% to 228.64%, swing 270.8% of the median), beats fees in 4/4, beats hold after fees in 3/4, winner fitness median 80.47%, population median fitness 31.23%, population median sealed 42.76%. Pass: yes. **The result swings wildly with the seed.**

### Test 2: new block splits (other sealed cuts)

| Cut | Sealed window | Days | Winner return | Hold | Return minus hold | DD | Trades | Beats fees | Beats hold |
|---|---|---|---|---|---|---|---|---|---|
| Early 25% (2017 bull, 2018 bear) | 2017-04-06 .. 2019-11-28 | 966 | 696.09% | 235.60% | 460.49% | 31.20% | 89 | yes | yes |
| Middle 20% (2020-2022 bull and bear) | 2020-08-24 .. 2022-10-06 | 773 | 193.72% | 71.82% | 121.90% | 24.97% | 61 | yes | yes |
| Short recent 15% | 2025-05-29 .. 2026-12-29 | 580 | -17.17% | -55.72% | 38.55% | 39.91% | 77 | no | no |
| Long last 35% | 2023-04-17 .. 2026-12-29 | 1352 | 126.02% | -8.68% | 134.70% | 39.91% | 168 | yes | yes |
| Original sealed (reference, not counted) | 2024-05-07 .. 2026-12-29 | n/a | 54.36% | -23.31% | 77.66% | 39.91% | 128 | yes | yes |

Summary over 4 new cuts: winner return median **159.87%**, 10-90 spread 519.59% (range -17.17% to 696.09%), median excess over hold 128.30%, beats fees in 3/4, beats hold after fees in 3/4, median DD 39.91%, worst DD 39.91%. Pass: yes. 1 of 4 new cuts lost money after fees.

### Test 3: wider neighbour stress (one and two steps each way)

Whole neighbourhood on the original blocks. Centre row is for reference only; the summary below excludes it. Pass needs every one-step neighbour above fees, a positive median neighbour, and at least half of all neighbours beating hold after fees.

| Setting change | Steps | Tune | Prove | Fitness | Sealed | Hold | DD | Beats fees | Beats hold |
|---|---|---|---|---|---|---|---|---|---|
| **Centre (winner)** | — | 4742.26% | 116.02% | 116.02% | 54.36% | -23.31% | 39.91% | yes | yes |
| entry_ma: 60 -> 50 | 1 | 4918.12% | 102.52% | 102.52% | 89.19% | -23.31% | 35.05% | yes | yes |
| entry_ma: 60 -> 70 | 1 | 4372.94% | 85.29% | 85.29% | 47.15% | -23.31% | 36.85% | yes | yes |
| entry_ma: 60 -> 40 | 2 | 5125.56% | 89.74% | 89.74% | 93.62% | -23.31% | 34.94% | yes | yes |
| entry_ma: 60 -> 80 | 2 | 4922.06% | 71.86% | 71.86% | 63.66% | -23.31% | 33.28% | yes | yes |
| exit_ma: 110 -> 100 | 1 | 4165.03% | 117.39% | 117.39% | 47.65% | -23.31% | 39.62% | yes | yes |
| exit_ma: 110 -> 120 | 1 | 2663.07% | 109.51% | 109.51% | 54.03% | -23.31% | 37.59% | yes | yes |
| exit_ma: 110 -> 90 | 2 | 3366.74% | 89.77% | 89.77% | 34.20% | -23.31% | 38.04% | yes | yes |
| exit_ma: 110 -> 130 | 2 | 3065.23% | 103.03% | 103.03% | 45.34% | -23.31% | 38.86% | yes | yes |
| breakout: 60 -> 55 | 1 | 4832.34% | 116.02% | 116.02% | 54.36% | -23.31% | 39.91% | yes | yes |
| breakout: 60 -> 65 | 1 | 4795.14% | 118.33% | 118.33% | 55.92% | -23.31% | 39.91% | yes | yes |
| breakout: 60 -> 50 | 2 | 4355.25% | 113.92% | 113.92% | 51.28% | -23.31% | 39.91% | yes | yes |
| breakout: 60 -> 70 | 2 | 3905.14% | 78.28% | 78.28% | 50.14% | -23.31% | 40.21% | yes | yes |
| slope_lb: 10 -> 9 | 1 | 4540.89% | 114.73% | 114.73% | 52.10% | -23.31% | 40.16% | yes | yes |
| slope_lb: 10 -> 8 | 2 | 4287.99% | 106.25% | 106.25% | 137.88% | -23.31% | 40.15% | yes | yes |
| stop_atr: 1 -> 1.25 | 1 | 3825.53% | 99.35% | 99.35% | 39.59% | -23.31% | 38.40% | yes | yes |
| stop_atr: 1 -> 1.5 | 2 | 3284.45% | 84.70% | 84.70% | 66.76% | -23.31% | 31.93% | yes | yes |
| atr_period: 18 -> 16 | 1 | 4722.39% | 102.12% | 102.12% | 59.30% | -23.31% | 39.98% | yes | yes |
| atr_period: 18 -> 20 | 1 | 4836.39% | 118.80% | 118.80% | 61.68% | -23.31% | 37.58% | yes | yes |
| atr_period: 18 -> 14 | 2 | 4894.85% | 100.35% | 100.35% | 53.13% | -23.31% | 39.83% | yes | yes |
| fee_mode: maker -> taker | 1 | 3025.09% | 90.26% | 90.26% | 31.87% | -23.31% | 43.42% | yes | yes |

Neighbourhood summary (20 neighbours): median fitness **102.32%**, median sealed **53.58%**, sealed 10-90 spread 50.58% (39.05% to 89.63%), beats fees on sealed 20/20, beats hold on sealed 20/20, beats both 20/20 (100.0%), median DD 39.24%, worst DD 43.42%.
One-step neighbours only (11): median fitness 109.51%, median sealed 54.03%, above fees 11/11, beats hold after fees 11/11. Plateau: yes (one-step all good: yes, median good: yes, hold share good: yes). Spike: no.

### Test 4: cost attack

Winner row is the fixed setting under each cost model. The neighbourhood distribution is all wider-neighbour settings (forced to taker entry for the taker cases, centre excluded). Base is the maker neighbourhood from test 3.

| Cost case | Winner tune | Winner prove | Winner sealed | Winner fitness | Hold sealed | Winner DD | Winner beats fees | Winner beats hold | Neighbours N | Median neighbour fitness | Median neighbour sealed | Neighbours beat fees on sealed | Neighbours beat hold after fees | Median neighbour DD | Worst neighbour DD |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Maker entry (original run cost model) | 4742.26% | 116.02% | 54.36% | 116.02% | -23.31% | 39.91% | yes | yes | 20 | 102.32% | 53.58% | 20/20 | 20/20 | 39.24% | 43.42% |
| Taker fees only (all entries taker, normal slippage) | 3025.09% | 90.26% | 31.87% | 90.26% | -23.31% | 43.42% | yes | yes | 19 | 84.96% | 31.31% | 19/19 | 19/19 | 42.11% | 43.61% |
| Taker fees + doubled slippage (0.10% per fill) | 2715.36% | 84.78% | 26.63% | 84.78% | -23.31% | 43.79% | yes | yes | 19 | 79.66% | 24.89% | 19/19 | 19/19 | 42.62% | 44.42% |

Cost attack result: winner beats fees and hold at taker fees: yes; at taker fees with doubled slippage: yes; neighbour median fitness stays positive at taker fees: yes and with doubled slippage: yes. Pass: yes.

### Test 5: sealed win split (up weeks and down weeks)

Source: weekly mark-to-market equity curve. Sealed block: 2024-05-07 .. 2026-12-29. Total weekly P&L: +5435.99 dollars over 139 weeks (26 positive, 53 negative, 60 flat).

| Market week direction | Weeks | Total P&L ($) | Median week return | Worst week | Best week | Share of total P&L |
|---|---|---|---|---|---|---|
| Up weeks (median coin return > 0) | 66 | 15879.99 | 0.00% | -7.04% | 23.64% | 292.1% |
| Down weeks (median coin return < 0) | 73 | -10444.00 | 0.00% | -5.42% | 0.38% | -192.1% |

Best weeks (top 5 of 139):

| Week starting (UTC) | Market return | Winner return | P&L ($) |
|---|---|---|---|
| 2025-07-14 | 18.03% | 22.94% | +4407.68 |
| 2024-11-25 | 10.23% | 23.64% | +3182.23 |
| 2025-05-05 | 10.73% | 20.69% | +3177.42 |
| 2025-07-07 | 15.36% | 13.29% | +2254.34 |
| 2024-11-18 | 8.15% | 17.23% | +1979.15 |

Concentration: top 1 week made 81.1% of the sealed gain, top 3 weeks 198.1%, top 5 weeks 276.0%. Median week return 0.00%. Positive weeks: 26/139. **All of the gain came from a handful of good weeks.** The top 3 weeks made +10767.33 dollars while the whole sealed block made +5435.99 dollars; the other 136 weeks together made -5331.34 dollars. Pass: no.

## trend crypto 1d (trend-crypto-1d-20261229-1)

- Settings: entry_ma 50, exit_ma 180, breakout 10, slope_lb 2, stop_atr 1, atr_period 20, fee_mode maker (trend, crypto 1d)
- Original sealed result: 49.32% against hold -21.43%, drawdown 32.50%, 37 trades, 5283 variants tried before the choice.
- Original blocks: tune 2016-06-01, prove ends 2024-05-06, sealed 2024-05-06 .. 2026-12-28.

**Verdict: REJECT** — All of the sealed gain came from a handful of weeks (the top 3 weeks made 165.8% of the 4931.85 dollar gain); the sealed drawdown was 32.50%, over the 25% playbook limit.

Gate check: seeds pass, splits pass, neighbours pass, cost pass, weeks FAIL, drawdown FAIL.

### Test 1: new seeds (population and split)

Population: 200 random variants per seed, winner fixed. Seeds: 2, 3, 4, 5.

| Seed | Split (tune start .. sealed end) | Sealed days | Winner tune | Winner prove | Winner sealed | Winner fitness | Hold sealed | Winner DD | Beats fees | Beats hold | Pop median fitness | Pop median sealed | Winner above pop (sealed) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2 | 2016-08-31 .. 2026-10-12 | 924 | 693.36% | 113.56% | 63.27% | 113.56% | 23.87% | 32.50% | yes | yes | 8.68% | 16.53% | 98.5% |
| 3 | 2017-05-11 .. 2025-08-08 | 753 | 315.61% | 40.41% | 174.89% | 40.41% | 290.74% | 30.62% | yes | no | -2.44% | 36.01% | 100.0% |
| 4 | 2016-12-16 .. 2026-10-26 | 900 | 765.66% | 98.41% | 61.50% | 98.41% | 26.85% | 32.50% | yes | yes | 8.33% | 17.93% | 98.0% |
| 5 | 2018-08-10 .. 2026-09-14 | 739 | 265.06% | 93.73% | 75.51% | 93.73% | 39.21% | 32.50% | yes | yes | 7.30% | 18.59% | 99.5% |

Summary over 4 seeds: winner sealed median **69.39%**, 10-90 spread 83.04% (range 61.50% to 174.89%, swing 163.4% of the median), beats fees in 4/4, beats hold after fees in 3/4, winner fitness median 96.07%, population median fitness 7.81%, population median sealed 18.26%. Pass: yes. **The result swings wildly with the seed.**

### Test 2: new block splits (other sealed cuts)

| Cut | Sealed window | Days | Winner return | Hold | Return minus hold | DD | Trades | Beats fees | Beats hold |
|---|---|---|---|---|---|---|---|---|---|
| Early 25% (2017 bull, 2018 bear) | 2017-04-05 .. 2019-11-27 | 966 | 111.11% | 253.35% | -142.24% | 49.18% | 32 | yes | no |
| Middle 20% (2020-2022 bull and bear) | 2020-08-23 .. 2022-10-05 | 772 | 136.53% | 71.53% | 65.00% | 42.52% | 27 | yes | yes |
| Short recent 15% | 2025-05-27 .. 2026-12-28 | 579 | -4.95% | -54.59% | 49.63% | 22.90% | 23 | no | no |
| Long last 35% | 2023-04-16 .. 2026-12-28 | 1352 | 124.08% | 7.46% | 116.62% | 32.50% | 44 | yes | yes |
| Original sealed (reference, not counted) | 2024-05-06 .. 2026-12-28 | n/a | 49.32% | -21.43% | 70.74% | 32.50% | 37 | yes | yes |

Summary over 4 new cuts: winner return median **117.59%**, 10-90 spread 102.93% (range -4.95% to 136.53%), median excess over hold 57.32%, beats fees in 3/4, beats hold after fees in 2/4, median DD 49.18%, worst DD 49.18%. Pass: yes. 1 of 4 new cuts lost money after fees.

### Test 3: wider neighbour stress (one and two steps each way)

Whole neighbourhood on the original blocks. Centre row is for reference only; the summary below excludes it. Pass needs every one-step neighbour above fees, a positive median neighbour, and at least half of all neighbours beating hold after fees.

| Setting change | Steps | Tune | Prove | Fitness | Sealed | Hold | DD | Beats fees | Beats hold |
|---|---|---|---|---|---|---|---|---|---|
| **Centre (winner)** | — | 728.17% | 104.88% | 104.88% | 49.32% | -21.43% | 32.50% | yes | yes |
| entry_ma: 50 -> 40 | 1 | 681.27% | 90.50% | 90.50% | 40.71% | -21.43% | 33.23% | yes | yes |
| entry_ma: 50 -> 60 | 1 | 817.10% | 97.11% | 97.11% | 54.86% | -21.43% | 33.09% | yes | yes |
| entry_ma: 50 -> 30 | 2 | 671.10% | 98.43% | 98.43% | 51.09% | -21.43% | 35.01% | yes | yes |
| entry_ma: 50 -> 70 | 2 | 817.96% | 27.15% | 27.15% | 45.86% | -21.43% | 35.12% | yes | yes |
| exit_ma: 180 -> 170 | 1 | 863.53% | 104.88% | 104.88% | 52.71% | -21.43% | 30.97% | yes | yes |
| exit_ma: 180 -> 190 | 1 | 731.78% | 103.93% | 103.93% | 47.41% | -21.43% | 33.11% | yes | yes |
| exit_ma: 180 -> 160 | 2 | 917.64% | 97.68% | 97.68% | 56.11% | -21.43% | 29.43% | yes | yes |
| exit_ma: 180 -> 200 | 2 | 595.88% | 97.42% | 97.42% | 43.88% | -21.43% | 34.71% | yes | yes |
| breakout: 10 -> 15 | 1 | 746.49% | 88.39% | 88.39% | 53.65% | -21.43% | 31.24% | yes | yes |
| breakout: 10 -> 20 | 2 | 759.13% | 77.68% | 77.68% | 51.00% | -21.43% | 31.07% | yes | yes |
| slope_lb: 2 -> 1 | 1 | 752.08% | 103.39% | 103.39% | 46.30% | -21.43% | 33.18% | yes | yes |
| slope_lb: 2 -> 3 | 1 | 773.17% | 100.36% | 100.36% | 32.80% | -21.43% | 31.80% | yes | yes |
| slope_lb: 2 -> 4 | 2 | 765.96% | 98.48% | 98.48% | 35.51% | -21.43% | 30.97% | yes | yes |
| stop_atr: 1 -> 1.25 | 1 | 579.68% | 86.05% | 86.05% | 37.53% | -21.43% | 29.80% | yes | yes |
| stop_atr: 1 -> 1.5 | 2 | 427.17% | 72.18% | 72.18% | 30.00% | -21.43% | 27.41% | yes | yes |
| atr_period: 20 -> 18 | 1 | 725.86% | 102.90% | 102.90% | 47.42% | -21.43% | 32.41% | yes | yes |
| atr_period: 20 -> 16 | 2 | 667.20% | 100.31% | 100.31% | 49.27% | -21.43% | 32.15% | yes | yes |
| fee_mode: maker -> taker | 1 | 632.15% | 72.96% | 72.96% | 19.32% | -21.43% | 28.62% | yes | yes |

Neighbourhood summary (18 neighbours): median fitness **97.55%**, median sealed **46.85%**, sealed 10-90 spread 22.05% (31.96% to 54.01%), beats fees on sealed 18/18, beats hold on sealed 18/18, beats both 18/18 (100.0%), median DD 31.97%, worst DD 35.12%.
One-step neighbours only (10): median fitness 98.73%, median sealed 46.85%, above fees 10/10, beats hold after fees 10/10. Plateau: yes (one-step all good: yes, median good: yes, hold share good: yes). Spike: no.

### Test 4: cost attack

Winner row is the fixed setting under each cost model. The neighbourhood distribution is all wider-neighbour settings (forced to taker entry for the taker cases, centre excluded). Base is the maker neighbourhood from test 3.

| Cost case | Winner tune | Winner prove | Winner sealed | Winner fitness | Hold sealed | Winner DD | Winner beats fees | Winner beats hold | Neighbours N | Median neighbour fitness | Median neighbour sealed | Neighbours beat fees on sealed | Neighbours beat hold after fees | Median neighbour DD | Worst neighbour DD |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Maker entry (original run cost model) | 728.17% | 104.88% | 49.32% | 104.88% | -21.43% | 32.50% | yes | yes | 18 | 97.55% | 46.85% | 18/18 | 18/18 | 31.97% | 35.12% |
| Taker fees only (all entries taker, normal slippage) | 632.15% | 72.96% | 19.32% | 72.96% | -21.43% | 28.62% | yes | yes | 17 | 67.62% | 21.57% | 17/17 | 17/17 | 29.32% | 35.49% |
| Taker fees + doubled slippage (0.10% per fill) | 612.27% | 70.19% | 18.24% | 70.19% | -21.43% | 28.87% | yes | yes | 17 | 65.10% | 20.58% | 17/17 | 17/17 | 29.57% | 35.79% |

Cost attack result: winner beats fees and hold at taker fees: yes; at taker fees with doubled slippage: yes; neighbour median fitness stays positive at taker fees: yes and with doubled slippage: yes. Pass: yes.

### Test 5: sealed win split (up weeks and down weeks)

Source: weekly mark-to-market equity curve. Sealed block: 2024-05-06 .. 2026-12-28. Total weekly P&L: +4931.85 dollars over 139 weeks (36 positive, 44 negative, 59 flat).

| Market week direction | Weeks | Total P&L ($) | Median week return | Worst week | Best week | Share of total P&L |
|---|---|---|---|---|---|---|
| Up weeks (median coin return > 0) | 62 | 24840.39 | 0.00% | -3.09% | 24.75% | 503.7% |
| Down weeks (median coin return < 0) | 77 | -19908.54 | 0.00% | -16.09% | 7.26% | -403.7% |

Best weeks (top 5 of 139):

| Week starting (UTC) | Market return | Winner return | P&L ($) |
|---|---|---|---|
| 2024-11-25 | 8.65% | 24.75% | +3483.89 |
| 2026-08-17 | 28.84% | 18.89% | +2730.34 |
| 2024-11-18 | 8.29% | 16.21% | +1962.65 |
| 2025-01-13 | 7.09% | 10.78% | +1929.80 |
| 2024-11-11 | 1.26% | 18.79% | +1915.53 |

Concentration: top 1 week made 70.6% of the sealed gain, top 3 weeks 165.8%, top 5 weeks 243.8%. Median week return 0.00%. Positive weeks: 36/139. **All of the gain came from a handful of good weeks.** The top 3 weeks made +8176.88 dollars while the whole sealed block made +4931.85 dollars; the other 136 weeks together made -3245.03 dollars. Pass: no.
