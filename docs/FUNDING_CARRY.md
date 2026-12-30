# Funding carry and open interest as trading signals

Paper research only. Nothing here is financial advice, no profit is promised and no live bot, fee, risk or leverage setting was changed. No setting was promoted.

Runs: **carry-crypto-20261230-1** (rule `carry`, market `crypto`, 1d bars, 72 variants, seed 1) and **oi-crypto-20261230-1** (rule `oi`, market `crypto`, 1d bars, 48 variants, seed 1).

**Verdict: REJECT for both families; nothing survives.**

- **Funding carry: REJECT.** 0/72 settings are positive after fees on both the tune and the prove block. Median fitness is **-89.92%** (tune -89.92% vs buy-and-hold median +239.18%; prove -21.20% vs +197.52%). The best setting still loses **-48.47%** on fitness. No proposal was written, the sealed block was not opened and the five robustness tests were not run.
- **Open-interest regime: REJECT.** 2/48 settings are positive on both blocks, but both exceed the 25% drawdown reject limit (tune DD 30.38%, 26.93%; prove DD 25.94%, 24.38%), and the best setting is a lone spike (1 of 7 one-step neighbours good). Median fitness is **-22.99%** (tune -21.60% vs buy-and-hold median -16.75%; prove -7.61% vs +60.70%). No proposal was written, the sealed block was not opened and the five robustness tests were not run.

## Data, range and the three-coin limit

**This is a three-coin test only.** Derivative files exist only for BTC, ETH and XRP in this repo. No other coin has funding or open-interest data, so the result cannot be presented as a general crypto edge. A three-coin median is thin: one coin can move it, and the same coins are used for every variant.

| Series | BTC/USD | ETH/USD | XRP/USD |
|---|---|---|---|
| Funding 8h, first timestamp | 2020-01-01 00:00Z | 2020-01-01 00:00Z | 2020-01-06 08:00Z |
| Funding 8h, last timestamp | 2026-11-30 16:00Z | 2026-11-30 16:00Z | 2026-11-30 16:00Z |
| Open interest daily, first day | 2021-01-01 | 2021-12-01 | 2021-12-01 |
| Open interest daily, last day | 2026-12-28 | 2026-12-28 | 2026-12-28 |
| Daily price bars | 2016-06-01 to 2026-12-28 | 2016-06-01 to 2026-12-28 | 2019-02-26 to 2026-12-28 |

- Funding: `data/backtest/derivatives/BTC|ETH|XRP_funding_8h.csv`. The manifest reports no gaps inside each listed range. XRP starts 5 days after BTC/ETH. All three end 2026-11-30 16:00 UTC.
- Open interest: `data/backtest/derivatives/BTC|ETH|XRP_open_interest_daily.csv`; the manifest reports no gaps inside each listed range. BTC starts 2021-01-01, but ETH and XRP start 2021-12-01, so the common OI test cannot start earlier than 2021-12-01.
- Price: cached Coinbase daily bars from `docs/data/backtest/{btc,eth,xrp}-1d.json`. Daily signals and trades use the bar close at `t + 86400`; no future bar is used.
- **Open-interest test end:** OI data runs to 2026-12-28, but funding ends 2026-11-30 16:00. The OI axis is capped at 2026-12-01 00:00 so both funding modes use the same dates and perp mode never holds a position with unknown funding. The last month of OI data is not tested.
- **Spot versus perp basis is not modelled.** There is no futures basis, no contract roll, no mark/index difference and no order-book depth. Shorts are a 1x synthetic overlay with a simple liquidation cap: if a daily high reaches twice the short entry fill, the short is closed at that level with fees and cash is floored at zero (a 100% loss). Longs cannot lose more than their 1x stake. Daily bars cannot show the exact intrabar path, so the liquidation fill is an approximation.

## Rules and parameter grids

### 1. Funding carry (`carry`)

- At each daily close, average the last `lookback_days * 3` 8h funding rates known at that close (all timestamps <= close time). Require at least that many observations.
- If the average is above `+entry_threshold`, the perp is crowded long: go **short** (or stay flat between thresholds). If it is below `-entry_threshold`, shorts pay longs: go **long**. Otherwise stay flat. There is one position per coin, full equity at 1x, $10,000 start per coin, no stop and no leverage.
- `hold=until_flip`: exit when the average funding crosses zero against the position (long exits at average >= 0; short exits at average <= 0). Fixed holds exit after 1, 3 or 7 daily closes. After an exit the rule waits for the next daily close before a new entry.
- **Fees:** taker 0.40% plus 0.05% slippage on entry and exit. Maker 0.16% stays fixed in config and is not assumed (a limit fill is not guaranteed).
- **Funding charge, exactly:** `funding_mode=spot` charges no funding (1x spot-style). `funding_mode=perp` charges the actual 8h funding series on the **full held 1x notional** at every funding timestamp while the position is open: `cost = side_sign * qty * mark_price * rate`, where `side_sign` is +1 for long and -1 for short. A long pays positive funding and receives negative funding; a short receives positive funding and pays negative funding. The mark price is the prior daily close (known before the funding event), so no future price is used. No leverage and no borrowed money are used, so the old paper formula (8% a year on the borrowed part) would charge zero at 1x; it is not used here. A negative `funding_paid` in the run data means the rule received more funding than it paid.

| Setting | Values | Default |
|---|---|---|
| `entry_threshold` (per 8h) | 0.0001 / 0.0003 / 0.0005 = 0.01% / 0.03% / 0.05% | **0.0003** |
| `lookback_days` | 1 / 3 / 7 days average of 8h rates | **3** |
| `hold` | until_flip / 1 / 3 / 7 days | **until_flip** |
| `funding_mode` | spot / perp | **spot** |

The bounded space is 3 x 3 x 4 x 2 = **72** settings; the run scored all 72 settings once in generation 0 and stopped.

### 2. Open-interest regime (`oi`)

- At each daily close, compare the OI snapshot for day D with day D - lookback and the price close for day D with day D - lookback. OI is the daily USDT notional snapshot taken at 23:55 UTC on day D, so it is known before the D close. The sign only is used (no magnitude threshold for "sharp"):
  - `new_longs`: OI up and price up (new longs).
  - `new_shorts`: OI up and price down (new shorts).
  - `short_covering`: OI down and price up (short covering).
  - `long_liquidation`: OI down and price down (long liquidation).
- `mode=gate`: long-only. Enter long when the simple trend entry holds (daily close above its 100-day average and above the prior 20-day high) **and** the chosen OI quadrant holds; exit long when the close falls below the 100-day average. Bearish quadrants therefore mostly block trend entries instead of opening shorts; zero trades means no evidence, not a neutral edge.
- `mode=standalone`: enter on the chosen quadrant and exit when it no longer holds. Direction: `new_longs` and `short_covering` are long; `new_shorts` and `long_liquidation` are short. No trend filter.
- Same 1x full-equity account, no stop, fees and funding modes as the carry family (taker 0.40% + 0.05% slippage per fill; maker 0.16% not assumed; perp funding on the full held notional at each 8h event using the prior daily close).

| Setting | Values | Default |
|---|---|---|
| `oi_lookback` | 1 / 3 / 7 days | **3** |
| `quadrant` | new_longs / new_shorts / short_covering / long_liquidation | **new_longs** |
| `mode` | gate / standalone | **gate** |
| `funding_mode` | spot / perp | **spot** |

The bounded space is 3 x 4 x 2 x 2 = **48** settings; the run scored all 48 settings once in generation 0 and stopped.

## Time blocks (sealed stayed closed)

| Family | Block | From (UTC) | To (UTC) | Read? |
|---|---|---|---|---|
| Carry | Tune | 2020-01-06T08:00:00Z | 2023-06-19T16:00:00Z | Yes |
| Carry | Prove | 2023-06-19T16:00:00Z | 2025-03-10T20:00:00Z | Yes |
| Carry | Sealed | 2025-03-10T20:00:00Z | 2026-12-01T00:00:00Z | **No** — no setting survived |
| OI | Tune | 2021-12-02T00:00:00Z | 2024-06-01T12:00:00Z | Yes |
| OI | Prove | 2024-06-01T12:00:00Z | 2025-08-31T18:00:00Z | Yes |
| OI | Sealed | 2025-08-31T18:00:00Z | 2026-12-01T00:00:00Z | **No** — no setting survived |

Search workers receive only a visible copy cut at the end of the prove block: price bars closing after the cutoff are dropped, and funding/OI rows not yet known are dropped. The sealed block is not loaded during the search and was **not opened** for either family because neither produced a qualifying plateau.

## Funding carry: honest numbers

### Population distribution

| View | Variants | Median | 10th pct | 90th pct | 10-90 spread | Best | Worst | Beat fees | Beat holding | Median variant DD | Worst DD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Tune block | 72 | -89.92% | -100.00% | -70.85% | +29.15% | -48.47% | -100.00% | 0/72 (0.0%) | 0/72 (0.0%) | 100.00% | 100.00% |
| Prove block | 72 | -21.20% | -76.14% | +1.83% | +77.96% | +30.21% | -100.00% | 9/72 (12.5%) | 0/72 (0.0%) | 32.13% | 100.00% |
| Fitness = min(tune, prove) | 72 | -89.92% | -100.00% | -70.85% | +29.15% | -48.47% | -100.00% | 0/72 (0.0%) | 0/72 (0.0%) | 100.00% | 100.00% |

Buy-and-hold baselines on the same blocks (price change only, no fees) and the strategy median:

| View | Strategy median | Buy-and-hold median |
|---|---|---|
| Tune | -89.92% | +239.18% |
| Prove | -21.20% | +197.52% |

| Coin | Buy and hold tune | Buy and hold prove |
|---|---|---|
| BTC/USD | +239.18% | +200.69% |
| ETH/USD | +1093.17% | +16.32% |
| XRP/USD | +35.32% | +197.52% |
| **Median over three coins** | **+239.18%** | **+197.52%** |

### Split by funding mode

| Funding mode | N | Median tune | Median prove | Median fitness | Positive both | Median trades tune/prove | Median tune fees (3 coins) | Median worst DD |
|---|---|---|---|---|---|---|---|---|
| spot | 36 | -92.83% | -23.11% | -92.83% | 0 | 136 / 20 | $6,139 | 100.00% |
| perp | 36 | -88.36% | -20.35% | -88.36% | 0 | 136 / 20 | $6,895 | 99.57% |

The perp funding charge is the actual funding cash flow, so shorts in high positive funding often receive funding (negative `funding_paid`). It improves the median slightly compared with spot-style, but it is small beside fees and short liquidations: the median tune fees are $6,139 (spot) and $6,895 (perp) across the three $10,000 accounts, and the best variant still loses 48.47% on fitness. The median worst drawdown is about 100% (spot 100.00%, perp 99.57%), far above the 25% reject limit.

### Split by hold, threshold and lookback

| Hold | N | Median tune | Median prove | Median fitness | Positive both | Median trades tune/prove | Median tune fees (3 coins) | Median worst DD |
|---|---|---|---|---|---|---|---|---|
| until_flip | 18 | -100.00% | -35.97% | -100.00% | 0 | 16 / 4 | $1,364 | 100.00% |
| 1 | 18 | -78.79% | -18.90% | -78.79% | 0 | 286 / 58 | $12,054 | 86.10% |
| 3 | 18 | -84.71% | -10.12% | -84.71% | 0 | 159 / 33 | $7,388 | 95.48% |
| 7 | 18 | -91.77% | -14.32% | -91.77% | 0 | 90 / 21 | $5,115 | 100.00% |

| Entry threshold | N | Median tune | Median prove | Median fitness | Positive both | Median trades tune/prove | Median tune fees (3 coins) | Median worst DD |
|---|---|---|---|---|---|---|---|---|
| 0.0001 | 24 | -96.23% | -62.09% | -96.23% | 0 | 254 / 112 | $9,258 | 100.00% |
| 0.0003 | 24 | -85.86% | -21.20% | -85.86% | 0 | 128 / 28 | $6,542 | 97.79% |
| 0.0005 | 24 | -85.62% | -2.37% | -85.62% | 0 | 80 / 10 | $4,211 | 95.39% |

| Lookback days | N | Median tune | Median prove | Median fitness | Positive both | Median trades tune/prove | Median tune fees (3 coins) | Median worst DD |
|---|---|---|---|---|---|---|---|---|
| 1 | 24 | -87.34% | -26.76% | -87.34% | 0 | 147 / 26 | $7,042 | 99.77% |
| 3 | 24 | -89.37% | -15.86% | -89.37% | 0 | 130 / 20 | $6,257 | 98.30% |
| 7 | 24 | -93.86% | -11.92% | -93.86% | 0 | 114 / 14 | $5,233 | 100.00% |

### Best five carry rows (not a pick)

| Variant | Settings | Tune | Prove | Fitness | Tune DD | Prove DD | Trades tune/prove | Fees tune+prove (3 coins) |
|---|---|---|---|---|---|---|---|---|
| V0045 | `entry_threshold 0.0003, lookback_days 7, hold 1, funding_mode perp` | -48.47% | -9.34% | -48.47% | 92.02% | 23.81% | 282 / 51 | $16,452 |
| V0004 | `entry_threshold 0.0003, lookback_days 7, hold 1, funding_mode spot` | -53.76% | -11.67% | -53.76% | 93.65% | 24.42% | 282 / 51 | $15,651 |
| V0014 | `entry_threshold 0.0005, lookback_days 3, hold 1, funding_mode perp` | -62.83% | -3.92% | -62.83% | 75.38% | 6.59% | 176 / 18 | $10,094 |
| V0056 | `entry_threshold 0.0005, lookback_days 3, hold 1, funding_mode spot` | -66.01% | -4.29% | -66.01% | 79.60% | 6.84% | 176 / 18 | $9,649 |
| V0038 | `entry_threshold 0.0005, lookback_days 7, hold 1, funding_mode perp` | -68.11% | -4.55% | -68.11% | 71.97% | 15.71% | 161 / 11 | $9,541 |

The best row is `V0045` (entry_threshold 0.0003, lookback_days 7, hold 1, funding_mode perp): tune -48.47%, prove -9.34%, fitness -48.47%. It trades 1-day holds at 0.03% / 7-day lookback and still loses heavily on tune with 92.02% drawdown. No carry setting is positive on both blocks and none passes the drawdown limit.

## Open-interest regime: honest numbers

### Population distribution

| View | Variants | Median | 10th pct | 90th pct | 10-90 spread | Best | Worst | Beat fees | Beat holding | Median variant DD | Worst DD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Tune block | 48 | -21.60% | -70.72% | +0.00% | +70.72% | +46.07% | -89.00% | 4/48 (8.3%) | 22/48 (45.8%) | 56.05% | 94.03% |
| Prove block | 48 | -7.61% | -61.11% | +93.15% | +154.26% | +102.70% | -73.78% | 10/48 (20.8%) | 6/48 (12.5%) | 37.60% | 81.56% |
| Fitness = min(tune, prove) | 48 | -22.99% | -70.72% | +0.00% | +70.72% | +21.55% | -89.00% | 2/48 (4.2%) | 2/48 (4.2%) | 56.05% | 94.03% |

Buy-and-hold baselines on the same blocks (price change only, no fees) and the strategy median:

| View | Strategy median | Buy-and-hold median |
|---|---|---|
| Tune | -21.60% | -16.75% |
| Prove | -7.61% | +60.70% |

| Coin | Buy and hold tune | Buy and hold prove |
|---|---|---|
| BTC/USD | +19.37% | +60.70% |
| ETH/USD | -16.75% | +14.74% |
| XRP/USD | -28.04% | +443.71% |
| **Median over three coins** | **-16.75%** | **+60.70%** |

### Split by funding mode

| Funding mode | N | Median tune | Median prove | Median fitness | Positive both | Median trades tune/prove | Median tune fees (3 coins) | Median worst DD |
|---|---|---|---|---|---|---|---|---|
| spot | 24 | -15.38% | -7.61% | -19.70% | 1 | 66 / 42 | $4,212 | 55.20% |
| perp | 24 | -23.85% | -7.89% | -23.85% | 1 | 66 / 42 | $4,179 | 56.12% |

### Split by mode, quadrant and lookback

| Mode | N | Median tune | Median prove | Median fitness | Positive both | Median trades tune/prove | Median tune fees (3 coins) | Median worst DD |
|---|---|---|---|---|---|---|---|---|
| gate | 24 | +0.00% | +0.00% | +0.00% | 2 | 2 / 1 | $116 | 13.46% |
| standalone | 24 | -52.32% | -43.90% | -55.32% | 0 | 227 / 125 | $13,505 | 69.43% |

| Quadrant | N | Median tune | Median prove | Median fitness | Positive both | Median trades tune/prove | Median tune fees (3 coins) | Median worst DD |
|---|---|---|---|---|---|---|---|---|
| new_longs | 12 | -35.79% | +32.54% | -36.33% | 0 | 114 / 72 | $6,022 | 60.00% |
| new_shorts | 12 | -12.41% | -12.00% | -12.41% | 0 | 79 / 38 | $5,342 | 28.10% |
| short_covering | 12 | -4.86% | -7.61% | -12.81% | 2 | 60 / 38 | $3,815 | 38.66% |
| long_liquidation | 12 | -25.25% | -27.43% | -27.43% | 0 | 98 / 61 | $7,063 | 40.75% |

| OI lookback days | N | Median tune | Median prove | Median fitness | Positive both | Median trades tune/prove | Median tune fees (3 coins) | Median worst DD |
|---|---|---|---|---|---|---|---|---|
| 1 | 16 | -39.33% | -17.87% | -39.33% | 2 | 134 / 68 | $7,028 | 59.34% |
| 3 | 16 | -25.23% | -7.61% | -25.23% | 0 | 102 / 57 | $6,771 | 55.49% |
| 7 | 16 | -10.35% | -11.03% | -22.25% | 0 | 66 / 42 | $4,171 | 48.41% |

Gate mode has a median of 0.00% because several bearish-quadrant gates never trade: a fresh long trend entry and an OI-down/price-down or OI-up/price-down condition can be mutually exclusive in this sample. A zero-trade variant pays no fees but provides no edge; "beat fees" requires a return above 0, so zero does not count. Standalone mode trades much more and pays much more in fees. The median gate worst drawdown is 13.46% (pulled down by the zero-trade rows), but both positive gate rows breach the 25% limit; standalone mode's median worst drawdown is 69.43% and every standalone quadrant loses on the median.

### Best five OI rows and the spike check (not a pick)

| Variant | Settings | Tune | Prove | Fitness | Tune DD | Prove DD | Trades tune/prove | Fees tune+prove (3 coins) |
|---|---|---|---|---|---|---|---|---|
| V0046 | `oi_lookback 1, quadrant short_covering, mode gate, funding_mode spot` | +46.07% | +21.55% | +21.55% | 26.93% | 24.38% | 8 / 5 | $1,028 |
| V0028 | `oi_lookback 1, quadrant short_covering, mode gate, funding_mode perp` | +28.13% | +16.84% | +16.84% | 30.38% | 25.94% | 8 / 5 | $1,016 |
| V0004 | `oi_lookback 3, quadrant long_liquidation, mode gate, funding_mode spot` | +0.00% | +0.00% | +0.00% | 0.00% | 0.00% | 0 / 0 | $0 |
| V0005 | `oi_lookback 1, quadrant new_shorts, mode gate, funding_mode spot` | +0.00% | +0.00% | +0.00% | 0.00% | 0.00% | 0 / 0 | $0 |
| V0009 | `oi_lookback 1, quadrant long_liquidation, mode gate, funding_mode spot` | +0.00% | +0.00% | +0.00% | 0.00% | 0.00% | 0 / 0 | $0 |

The best row is `V0046` (oi_lookback 1, quadrant short_covering, mode gate, funding_mode spot): tune +46.07%, prove +21.55%, fitness +21.55%, tune drawdown 26.93% and prove drawdown 24.38%. It is the only spot-mode short-covering gate with a positive fitness; its perp counterpart `V0028` is the only other positive fitness row (fitness +21.55% and +16.84% respectively). One-step neighbours: **1 of 7 good**; bad neighbours: oi_lookback: 1 -> 3 (0.00%), oi_lookback: 1 -> 7 (-3.48%), quadrant: short_covering -> new_longs (-17.34%), quadrant: short_covering -> new_shorts (0.00%), quadrant: short_covering -> long_liquidation (0.00%), mode: gate -> standalone (-54.50%). This is a lone spike, not a plateau. Both positive rows also breach the 25% drawdown limit on tune (and the perp row also on prove), so they fail two independent reject rules.

No proposal was written for either family (`data/proposals/` has no file for these runs). Because no qualifying plateau existed, the sealed block stayed closed and the five robustness tests were not run. Nothing was promoted and no live bot, fee, risk or leverage setting was changed.

## Limits and what would need to be tested next

- **Three coins only.** BTC, ETH and XRP are the only coins with funding/OI files. This is not a broad-market test and the median can be moved by one coin.
- **Short history.** Funding starts 2020 (XRP 2020-01-06); OI starts 2021-12-01 for ETH/XRP, and the OI test ends 2026-12-01 because funding stops there. The 2021 bull market and 2022 bear market are each in only one block, so block results are regime-sensitive.
- **Data gaps.** No gaps are reported inside the listed funding/OI ranges; the limitation is the different start dates and the funding end before OI end. Daily bars are used; intraday funding/OI paths and marks are not modelled.
- **Basis and execution.** Spot-perp basis, perp mark versus index, contract roll, funding interval changes, exchange liquidation rules and order-book depth are not modelled. Short liquidation at 2x entry is an approximation using daily highs.
- **Fees dominate.** Taker 0.40% + 0.05% slippage per fill is 0.90% per round trip; the high-turnover carry variants and all standalone OI variants pay more in fees than any funding or directional edge in this sample. Maker 0.16% is left unchanged and was not assumed because limit fills are not guaranteed.
- **What would be needed for a real edge:** a positive median across the grid (not a single row), a cluster of good one-step neighbours, drawdown under 25%, positive sealed-block return above buy-and-hold, and then all five robustness tests. None of those conditions held here. A wider basket with funding/OI data for many coins, lower-turnover holding periods, and explicit basis data would be a different test.

## How to re-run

```sh
npm run research:carry
npm run research:oi
# or directly
node research/run.js search --rule carry --market crypto --timeframe 1d --population 72 --generations 1 --seed 1 --run-id carry-crypto-20261230-1
node research/run.js search --rule oi --market crypto --timeframe 1d --population 48 --generations 1 --seed 1 --run-id oi-crypto-20261230-1
```

The manual-only **research-loop** GitHub workflow now lists `carry` and `oi` in its rule options (choose `market = crypto` and `timeframe = 1d`). It does not open the sealed block; use `node research/run.js sealed --run-id <id>` once only after a setting survives. Rebuild this report with `python3 tools/funding_carry_report.py`.
