# Slow Momentum on Daily Crypto — Test Report

Generated: 2027-01-02T13:22:34Z  
Source data: `data/time_series_momentum_study_20270102.json`  
Tool: `tools/time_series_momentum_study.py` (read-only research; paper only)  
Tests: `tests/test_time_series_momentum.py`

This study changes no live bot, config, state or open position. The paused challenge bot, the crypto-day-median test and all live/paper bot files are untouched.

## 1. Verdict

**AQR time-series momentum is a weak, fragile edge on this crypto sample, not the strong edge the survey hoped for. Three of 40 variants pass Gate V2 on the sealed block; only two of those also make money over the full period, and none profits in most weeks or months.**

The two defensible candidates are both **weekly long-only AQR TSMOM (30/90/365-day equal-weight sign) with ATR volatility targeting**:

- `tsmom_weekly_long_only_atr1`: full net **+21.58%**, PF **1.416**, worst wallet DD **12.68%**, green weeks **31.94%**, green months **36.62%**. Sealed (unseen 2025-06-09..2026-11-30, Gate V2 **PASS**): net **+3.16%**, PF **1.220**, 205 trades, avg trade **$10.79**, worst DD **10.08%**, longest losing streak **15**, **11.58** trades/month, green weeks **34.62%**, green months **22.22%**.
- `tsmom_weekly_long_only_atr05`: full net **+10.56%**, PF **1.437**, worst wallet DD **6.48%**, green weeks **31.94%**, green months **35.21%**. Sealed (Gate V2 **PASS**): net **+1.63%**, PF **1.235**, 205 trades, avg trade **$5.56**, worst DD **5.12%**, longest losing streak **15**, **11.58** trades/month, green weeks **34.62%**, green months **22.22%**.
- `tsmom_monthly_long_short_rv05` also passes Gate V2 sealed (net **+3.84%**, PF **1.324**, 119 trades, avg **$22.59**, DD **15.75%**, green weeks **60.26%**, green months **55.56%**), but it loses **-7.57%** over the full period with PF **0.856**, worst wallet DD **70.75%**, and **$1976.83** of short borrow. It is a sealed-block short bounce, not a candidate.

**Against the owner's "profit most weeks" goal:** even the passing weekly long-only versions have only **34.62%** green weeks and **22.22%** green months on the sealed block (full period: 31.94% green weeks, 36.62% / 35.21% green months). Buy and hold on the same sealed block was deeply negative for every coin, so the momentum cash filter preserved capital, but the strategy did not deliver frequent positive weeks.

**Shorts:** the crypto studies are right that shorts hurt. Every weekly long+short AQR variant fails Gate V2, and on the full period long+short is worse than long-only within each sizing pair; the full-period long+short monthly raw loses -67.42%. The one sealed-passing short variant (`tsmom_monthly_long_short_rv05`) loses on the full sample and pays large borrow. Proved: adding shorts did not create a robust edge.

**Published studies:** ACFR 2024 does not survive our fees on the sealed block as written: BTC long only -19.16% (PF 0.479) and market-index long only -3.73% (PF 0.930). BTC long+short and market long+short are positive sealed (+22.74% and +43.80%) but fail Gate V2 only because each trades one symbol; they do not qualify pooled. The Risk Management paper's slow-12-week rule does **not** beat the fast 1-week rule on our full sample in raw BTC long-only: slow +22.88% (PF 1.051) versus fast +69.62% (PF 1.123); both lose on the sealed block (-29.48% and -17.63%). The fast each-coin raw full return is dominated by DOGE/SOL/BNB beta and carries $145,867 of fees; it is not evidence of an edge.

### Plain list: what deserves a $10,000 paper bot?

- **Recommended if the owner wants one paper test:** `tsmom_weekly_long_only_atr05` — it passes Gate V2, has the smallest drawdowns (full 6.48% / sealed 5.12%) and PF 1.437 full / 1.235 sealed, on a $10,000-per-coin paper slice (the study uses seven separate $10,000 wallets). The edge is thin: +1.63% sealed over ~18 months, avg trade $5.56, 34.62% green weeks, 22.22% green months. Treat it as a low-expectation experiment, not a proven money-maker.
- **Also passes Gate V2:** `tsmom_weekly_long_only_atr1` — higher return (+3.16% sealed, +21.58% full) and higher DD (10.08% sealed, 12.68% full); same weak green-week/month profile. Second choice only.
- **Do not deploy:** `tsmom_monthly_long_short_rv05` despite its sealed Gate pass (full-period loss, 70.75% wallet DD, $1,976.83 borrow); all 37 other variants fail Gate V2 on the sealed block.
- **No variant deserves a "profit most weeks" bot.** The owner must decide whether 34.6% green weeks / 22.2% green months is acceptable; if not, do not start any of these.
- **No bot was created or changed.** This is a recommendation only.

### What I need from the owner

- A yes/no on whether to paper-test `tsmom_weekly_long_only_atr05` (preferred) or `tsmom_weekly_long_only_atr1` on a $10,000 paper slice; no live bot has been created.
- Confirmation that the seven-coin Binance USDT universe (BTC, ETH, SOL, XRP, BNB, DOGE, ADA) is the intended universe, or provide the longer-history Coinbase series for BTC/ETH/XRP if a longer full-period test is wanted.
- The full text of the 2026 Risk Management paper if the owner has access; only the abstract, public table notes and figure notes were accessible, so the weekly 12-week/1-week test is a documented adaptation, not a line-by-line replication.
- Acceptance (or rejection) of the weak green-week/month profile; Gate V2 alone passes these strategies, but the owner's stated preference for profit most weeks does not.

## 2. Data, execution and costs

- **Universe:** BTC, ETH, SOL, XRP, BNB, DOGE, ADA. Daily bars aggregated from cached Binance spot USDT 15-minute files in `data/research_intraday` to complete UTC daily bars (96 x 15m bars per day); 2021-01-01 to 2026-11-30 (2,160 days). Same venue and sample for every coin. Longer Coinbase daily files exist only for BTC/ETH/XRP and were not used.
- **Periods:** full 2021-01-01..2026-11-30; sealed unseen block 2025-06-09..2026-11-30. Gate V2 is evaluated only on the sealed block, with a fresh $10,000 per symbol and no pre-start positions; history before the sealed start is used for signals and volatility.
- **Wallet model:** separate $10,000 wallet per symbol for pooled variants. Pooled net return is the equal-weight average of the seven wallet returns. "Worst DD" is the worst single-wallet drawdown; "pooled DD" is the drawdown of the equal-weight average equity curve. Green weeks/months are measured on that equal-weight average curve. A trade is one rebalance-to-rebalance (or entry-to-exit) holding interval while the position is non-zero; P&L includes costs.
- **Execution:** all signals use closes through the signal bar; all fills are at the next daily open. No same-bar close execution. No maker mode. End-of-data open positions are liquidated at the last close with fee and slippage. No funding is charged (exposure stays at or below 1x in the raw/vol-targeted AQR variants; exposure cap 3x only limits the volatility scalar).
- **Costs:** taker fee **0.10%** on every fill, plus measured symbol slippage: BTC 0.3 bps, ETH 0.75 bps, SOL 1.32 bps, XRP 1.55 bps, BNB 1.55 bps, DOGE 1.55 bps, ADA 1.55 bps. Short borrow **0.03%/day**. No funding. Maker mode: not used.

**Splits (UTC):**

| Split | Start UTC | End UTC |
|---|---|---|
| tune | 2021-01-01 | 2023-12-17 |
| prove | 2023-12-17 | 2025-06-09 |
| sealed | 2025-06-09 | 2026-11-30 |

**Limitations:**
- AQR time-series momentum was documented on a diversified multi-asset futures universe; this is a seven-coin crypto adaptation, not a replication of the original portfolio.
- ACFR (Han, Kang, Ryu; 2024 working paper / 2026 Review of Asset Pricing Studies) uses a value-weighted all-coin market index. Our market variant is an equal-weight index of the seven coins with daily rebalancing; we also test BTC-only and each-coin pooled versions so Gate V2 can be applied across symbols. The paper's 15bp cost assumption is not our cost model; our 10bp fee plus measured slippage is applied to every fill.
- The 2026 Risk Management paper (Kang & Ryu) full text is paywalled. The public abstract, table notes and figure notes identify SLOW=12-week and FAST=1-week signals; the weekly sign rules here are a documented adaptation, with 4-week intermediate and 50/50 slow+fast blend added as checks. Treat the comparison as evidence from our proxy, not an exact replication.

## 3. Part 1 — AQR time-series momentum

### 3.1 Exact rules

- **Signal:** for each lookback L in {30, 90, 365} calendar days, `r_L(t) = close(t) / close(t-L) - 1`; `s(t) = (sign(r30) + sign(r90) + sign(r365)) / 3`. If any lookback lacks history (t-L < 0) the signal is unavailable and no trade is made; 365-day lookback therefore needs one year of data. Equal weight across the three lookbacks.
- **Side:** long-only target weight `max(0, s) * size_scalar`; long+short target weight `s * size_scalar`. A zero signal means flat. `sign` is -1, 0 or +1.
- **Sizing:** raw uses scalar 1. Realized-vol target uses `min(3, target / sigma30)`, where `sigma30` is the sample standard deviation of the last 30 daily log returns ending at the signal close. ATR target uses `min(3, target / (ATR14 / close))`, where ATR14 is the simple average of true range over the last 14 bars (true range includes the prior close). Targets tested: 1% and 0.5% daily; exposure scalar capped at 3x. "Raw" is 1x notional.
- **Rebalance and fills:** monthly rebalance uses the last UTC calendar day of each month at that day's close; weekly uses UTC Sunday close. The signal is computed on that close and the actual coin-quantity change is traded at the **next daily open**. Rebalances are skipped when the signal or volatility scalar is unavailable.
- **Costs:** 0.10% taker fee plus measured slippage on the traded notional; short borrow 0.03%/day on the absolute short notional; no funding; no maker mode. Trade P&L is the wallet equity change between rebalances after all costs. No lookahead: signal at bar i uses only closes/bars through i, and execution is at bar i+1 open.
- **Phase-in:** with the 365-day lookback, no 30/90/365 signal exists until after the first 365 daily bars; hence 2021 equity is flat for most variants in the yearly table.

### 3.2 Pooled results — full period

| Variant | Net % | PF | Trades | Win % | Avg trade $ | Worst DD % | Pooled DD % | Losing streak | Trades/mo | Green weeks % | Green months % | Fees $ | Borrow $ | Max exp | Avg exp |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| tsmom_monthly_long_only_raw | 9.88 | 1.050 | 181 | 48.07 | 38.21 | 65.97 | 40.06 | 12 | 2.55 | 30.65 | 26.76 | 1280.43 | 0.00 | 1.000 | 0.278 |
| tsmom_monthly_long_only_rv1 | 19.32 | 1.489 | 181 | 48.07 | 74.71 | 21.39 | 9.97 | 12 | 2.55 | 30.00 | 29.58 | 440.41 | 0.00 | 0.781 | 0.092 |
| tsmom_monthly_long_only_rv05 | 9.85 | 1.548 | 181 | 48.07 | 38.09 | 11.32 | 5.00 | 12 | 2.55 | 30.32 | 29.58 | 206.82 | 0.00 | 0.390 | 0.046 |
| tsmom_monthly_long_only_atr1 | 10.02 | 1.411 | 181 | 48.07 | 38.76 | 16.11 | 6.78 | 12 | 2.55 | 30.65 | 29.58 | 255.12 | 0.00 | 0.503 | 0.059 |
| tsmom_monthly_long_only_atr05 | 5.09 | 1.442 | 181 | 48.07 | 19.69 | 8.36 | 3.39 | 12 | 2.55 | 30.65 | 28.17 | 122.99 | 0.00 | 0.251 | 0.030 |
| tsmom_monthly_long_short_raw | -67.42 | 0.775 | 406 | 46.55 | -116.25 | 269.88 | 80.95 | 8 | 5.72 | 39.03 | 33.80 | 1892.07 | 10972.95 | 1.000 | 0.621 |
| tsmom_monthly_long_short_rv1 | -15.34 | 0.845 | 406 | 48.52 | -26.46 | 106.03 | 25.97 | 8 | 5.72 | 39.68 | 38.03 | 786.49 | 3803.49 | 0.957 | 0.202 |
| tsmom_monthly_long_short_rv05 | -7.57 | 0.856 | 406 | 49.75 | -13.04 | 70.75 | 14.68 | 9 | 5.72 | 40.32 | 38.03 | 415.86 | 1976.83 | 0.478 | 0.101 |
| tsmom_monthly_long_short_atr1 | -13.85 | 0.802 | 406 | 50.00 | -23.87 | 93.19 | 21.60 | 9 | 5.72 | 40.00 | 38.03 | 514.30 | 2607.43 | 0.588 | 0.132 |
| tsmom_monthly_long_short_atr05 | -6.98 | 0.808 | 406 | 50.00 | -12.03 | 56.90 | 11.32 | 9 | 5.72 | 40.32 | 38.03 | 267.21 | 1338.60 | 0.294 | 0.066 |
| tsmom_weekly_long_only_raw | 87.67 | 1.193 | 809 | 46.72 | 75.86 | 63.94 | 35.79 | 19 | 11.41 | 30.65 | 39.44 | 3151.36 | 0.00 | 1.000 | 0.274 |
| tsmom_weekly_long_only_rv1 | 41.41 | 1.456 | 809 | 46.72 | 35.83 | 18.20 | 9.06 | 19 | 11.41 | 31.94 | 38.03 | 1054.06 | 0.00 | 0.855 | 0.092 |
| tsmom_weekly_long_only_rv05 | 20.00 | 1.501 | 809 | 46.72 | 17.31 | 9.38 | 4.57 | 19 | 11.41 | 31.94 | 38.03 | 479.26 | 0.00 | 0.427 | 0.046 |
| tsmom_weekly_long_only_atr1 | 21.58 | 1.416 | 809 | 46.72 | 18.67 | 12.68 | 5.69 | 19 | 11.41 | 31.94 | 36.62 | 665.79 | 0.00 | 0.574 | 0.058 |
| tsmom_weekly_long_only_atr05 | 10.56 | 1.437 | 809 | 46.72 | 9.13 | 6.48 | 2.86 | 19 | 11.41 | 31.94 | 35.21 | 314.97 | 0.00 | 0.287 | 0.029 |
| tsmom_weekly_long_short_raw | 19.90 | 1.030 | 1799 | 50.64 | 7.74 | 101.13 | 56.79 | 20 | 25.36 | 44.52 | 36.62 | 5623.18 | 14767.54 | 1.000 | 0.620 |
| tsmom_weekly_long_short_rv1 | 15.56 | 1.079 | 1799 | 50.58 | 6.05 | 51.99 | 22.75 | 20 | 25.36 | 44.84 | 35.21 | 2135.87 | 4573.09 | 0.925 | 0.204 |
| tsmom_weekly_long_short_rv05 | 9.59 | 1.102 | 1799 | 50.58 | 3.73 | 27.86 | 11.67 | 20 | 25.36 | 44.52 | 36.62 | 1042.34 | 2206.37 | 0.463 | 0.102 |
| tsmom_weekly_long_short_atr1 | 6.51 | 1.054 | 1799 | 50.64 | 2.53 | 31.03 | 14.34 | 20 | 25.36 | 44.19 | 35.21 | 1370.33 | 2701.27 | 0.734 | 0.127 |
| tsmom_weekly_long_short_atr05 | 4.04 | 1.069 | 1799 | 50.64 | 1.57 | 16.06 | 7.23 | 20 | 25.36 | 44.19 | 35.21 | 677.23 | 1322.37 | 0.367 | 0.063 |

### 3.3 Pooled results — sealed period and Gate V2

| Variant | Net % | PF | Trades | Win % | Avg trade $ | Worst DD % | Pooled DD % | Losing streak | Trades/mo | Green weeks % | Green months % | Fees $ | Borrow $ | Max exp | Avg exp | Gate V2 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| tsmom_monthly_long_only_raw | -4.91 | 0.837 | 45 | 46.67 | -76.42 | 50.77 | 26.48 | 7 | 2.54 | 34.62 | 27.78 | 242.56 | 0.00 | 1.000 | 0.244 | fail |
| tsmom_monthly_long_only_rv1 | 0.02 | 1.002 | 45 | 46.67 | 0.32 | 21.39 | 9.71 | 7 | 2.54 | 35.90 | 27.78 | 107.35 | 0.00 | 0.781 | 0.089 | fail |
| tsmom_monthly_long_only_rv05 | 0.11 | 1.025 | 45 | 46.67 | 1.73 | 11.32 | 4.92 | 7 | 2.54 | 35.90 | 27.78 | 52.77 | 0.00 | 0.390 | 0.044 | fail |
| tsmom_monthly_long_only_atr1 | -0.94 | 0.846 | 45 | 46.67 | -14.62 | 16.11 | 6.63 | 7 | 2.54 | 35.90 | 27.78 | 60.32 | 0.00 | 0.503 | 0.054 | fail |
| tsmom_monthly_long_only_atr05 | -0.43 | 0.857 | 45 | 46.67 | -6.69 | 8.36 | 3.35 | 7 | 2.54 | 35.90 | 27.78 | 29.85 | 0.00 | 0.251 | 0.027 | fail |
| tsmom_monthly_long_short_raw | 12.41 | 1.160 | 119 | 55.46 | 72.98 | 58.01 | 28.94 | 9 | 6.72 | 56.41 | 50.00 | 706.70 | 5663.49 | 1.000 | 0.664 | fail |
| tsmom_monthly_long_short_rv1 | 7.08 | 1.284 | 119 | 55.46 | 41.63 | 30.38 | 12.07 | 9 | 6.72 | 58.97 | 55.56 | 266.30 | 1701.30 | 0.781 | 0.236 | fail |
| tsmom_monthly_long_short_rv05 | 3.84 | 1.324 | 119 | 55.46 | 22.59 | 15.75 | 6.11 | 9 | 6.72 | 60.26 | 55.56 | 130.02 | 817.87 | 0.390 | 0.117 | PASS |
| tsmom_monthly_long_short_atr1 | 2.52 | 1.160 | 119 | 55.46 | 14.84 | 22.06 | 8.03 | 9 | 6.72 | 58.97 | 55.56 | 152.63 | 1056.12 | 0.503 | 0.148 | fail |
| tsmom_monthly_long_short_atr05 | 1.36 | 1.177 | 119 | 55.46 | 8.01 | 11.64 | 4.05 | 9 | 6.72 | 58.97 | 55.56 | 75.15 | 516.39 | 0.251 | 0.074 | fail |
| tsmom_weekly_long_only_raw | 2.16 | 1.027 | 205 | 45.37 | 7.39 | 39.90 | 24.67 | 15 | 11.58 | 33.33 | 27.78 | 542.12 | 0.00 | 1.000 | 0.229 | fail |
| tsmom_weekly_long_only_rv1 | 4.04 | 1.171 | 205 | 45.37 | 13.81 | 14.07 | 8.74 | 15 | 11.58 | 34.62 | 27.78 | 237.52 | 0.00 | 0.855 | 0.086 | fail |
| tsmom_weekly_long_only_rv05 | 2.18 | 1.194 | 205 | 45.37 | 7.43 | 7.18 | 4.41 | 15 | 11.58 | 34.62 | 27.78 | 115.13 | 0.00 | 0.427 | 0.043 | fail |
| tsmom_weekly_long_only_atr1 | 3.16 | 1.220 | 205 | 45.37 | 10.79 | 10.08 | 5.73 | 15 | 11.58 | 34.62 | 22.22 | 168.04 | 0.00 | 0.574 | 0.056 | PASS |
| tsmom_weekly_long_only_atr05 | 1.63 | 1.235 | 205 | 45.37 | 5.56 | 5.12 | 2.88 | 15 | 11.58 | 34.62 | 22.22 | 81.94 | 0.00 | 0.287 | 0.028 | PASS |
| tsmom_weekly_long_short_raw | 8.19 | 1.040 | 539 | 53.25 | 10.64 | 60.34 | 39.84 | 15 | 30.44 | 57.69 | 50.00 | 1812.84 | 6081.03 | 1.000 | 0.669 | fail |
| tsmom_weekly_long_short_rv1 | 2.37 | 1.036 | 539 | 53.25 | 3.08 | 35.59 | 19.57 | 15 | 30.44 | 58.97 | 50.00 | 682.88 | 1879.83 | 0.871 | 0.241 | fail |
| tsmom_weekly_long_short_rv05 | 1.98 | 1.062 | 539 | 53.25 | 2.57 | 18.07 | 9.94 | 15 | 30.44 | 57.69 | 50.00 | 328.60 | 898.21 | 0.435 | 0.121 | fail |
| tsmom_weekly_long_short_atr1 | 0.62 | 1.015 | 539 | 53.25 | 0.81 | 23.83 | 13.34 | 15 | 30.44 | 58.97 | 50.00 | 441.51 | 1077.28 | 0.601 | 0.147 | fail |
| tsmom_weekly_long_short_atr05 | 0.62 | 1.032 | 539 | 53.25 | 0.81 | 12.05 | 6.74 | 15 | 30.44 | 57.69 | 50.00 | 214.69 | 521.15 | 0.301 | 0.073 | fail |

### 3.4 Per-coin results — all AQR variants

Each table shows the separate $10,000 wallet per coin. `B&H full %` and `B&H sealed %` are buy-and-hold returns on the same coin and period (fees and slippage included on entry/exit).

#### `tsmom_monthly_long_only_raw` — AQR TSMOM 30/90/365d, monthly, long+only, raw 1x

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 58.18 | 1.498 | 28 | 33.31 | 19.68 | 22.54 | -1.89 | 0.862 | 6 | 16.73 | 15.38 | 16.67 | 105.68 | -43.74 |
| ETH | -3.69 | 0.966 | 31 | 43.55 | 21.94 | 22.54 | -2.99 | 0.889 | 8 | 25.76 | 20.51 | 16.67 | 125.67 | -33.78 |
| SOL | 82.16 | 1.153 | 27 | 65.17 | 18.06 | 21.13 | -0.14 | 0.995 | 7 | 33.06 | 17.95 | 22.22 | 4698.91 | -52.51 |
| XRP | -60.02 | 0.398 | 28 | 65.97 | 18.06 | 16.90 | 6.79 | 1.212 | 6 | 36.59 | 15.38 | 16.67 | 328.56 | -58.50 |
| BNB | 48.13 | 1.322 | 30 | 50.77 | 21.61 | 19.72 | -11.60 | 0.815 | 10 | 50.77 | 32.05 | 27.78 | 1381.39 | -15.12 |
| DOGE | -17.21 | 0.932 | 20 | 65.66 | 12.26 | 12.68 | -17.30 | 0.387 | 4 | 40.05 | 8.97 | 11.11 | 1167.08 | -67.86 |
| ADA | -38.40 | 0.675 | 17 | 64.07 | 10.97 | 8.45 | -7.27 | 0.570 | 4 | 28.84 | 8.97 | 5.56 | -18.96 | -78.08 |

#### `tsmom_monthly_long_only_rv1` — AQR TSMOM 30/90/365d, monthly, long+only, realized vol 1%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 34.11 | 1.784 | 28 | 13.10 | 19.68 | 22.54 | -2.70 | 0.709 | 6 | 13.10 | 15.38 | 16.67 | 105.68 | -43.74 |
| ETH | 8.40 | 1.285 | 31 | 14.61 | 21.61 | 22.54 | 0.13 | 1.016 | 8 | 9.76 | 20.51 | 16.67 | 125.67 | -33.78 |
| SOL | 44.63 | 1.792 | 27 | 13.71 | 18.06 | 21.13 | 1.47 | 1.205 | 7 | 9.25 | 17.95 | 22.22 | 4698.91 | -52.51 |
| XRP | -14.64 | 0.639 | 28 | 21.11 | 18.39 | 16.90 | 4.39 | 1.452 | 6 | 16.99 | 15.38 | 16.67 | 328.56 | -58.50 |
| BNB | 33.75 | 1.874 | 30 | 21.39 | 21.61 | 19.72 | 3.94 | 1.206 | 10 | 21.39 | 32.05 | 27.78 | 1381.39 | -15.12 |
| DOGE | 30.20 | 1.686 | 20 | 15.77 | 12.26 | 12.68 | -4.78 | 0.307 | 4 | 11.27 | 8.97 | 11.11 | 1167.08 | -67.86 |
| ADA | -1.22 | 0.949 | 17 | 19.70 | 10.97 | 8.45 | -2.32 | 0.517 | 4 | 9.37 | 8.97 | 5.56 | -18.96 | -78.08 |

#### `tsmom_monthly_long_only_rv05` — AQR TSMOM 30/90/365d, monthly, long+only, realized vol 0.5%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 16.83 | 1.879 | 28 | 6.74 | 19.68 | 22.54 | -1.29 | 0.719 | 6 | 6.74 | 15.38 | 16.67 | 105.68 | -43.74 |
| ETH | 4.39 | 1.315 | 31 | 7.57 | 21.61 | 22.54 | 0.14 | 1.034 | 8 | 5.07 | 20.51 | 16.67 | 125.67 | -33.78 |
| SOL | 21.74 | 1.922 | 27 | 7.10 | 18.06 | 21.13 | 0.79 | 1.225 | 7 | 4.75 | 17.95 | 22.22 | 4698.91 | -52.51 |
| XRP | -7.05 | 0.665 | 28 | 11.00 | 18.39 | 16.90 | 2.42 | 1.523 | 6 | 9.08 | 15.38 | 16.67 | 328.56 | -58.50 |
| BNB | 16.66 | 1.997 | 30 | 11.32 | 21.61 | 19.72 | 2.24 | 1.251 | 10 | 11.32 | 32.05 | 27.78 | 1381.39 | -15.12 |
| DOGE | 16.55 | 1.838 | 20 | 8.10 | 12.26 | 12.68 | -2.38 | 0.308 | 4 | 5.81 | 8.97 | 11.11 | 1167.08 | -67.86 |
| ADA | -0.18 | 0.984 | 17 | 10.34 | 10.97 | 8.45 | -1.14 | 0.520 | 4 | 4.85 | 8.97 | 5.56 | -18.96 | -78.08 |

#### `tsmom_monthly_long_only_atr1` — AQR TSMOM 30/90/365d, monthly, long+only, ATR 1%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 23.73 | 1.913 | 28 | 9.37 | 19.68 | 22.54 | -1.55 | 0.730 | 6 | 8.11 | 15.38 | 16.67 | 105.68 | -43.74 |
| ETH | 3.87 | 1.194 | 31 | 9.55 | 21.94 | 22.54 | -0.90 | 0.843 | 8 | 6.74 | 20.51 | 16.67 | 125.67 | -33.78 |
| SOL | 27.34 | 1.865 | 27 | 9.44 | 18.39 | 21.13 | -0.49 | 0.900 | 7 | 6.55 | 19.23 | 22.22 | 4698.91 | -52.51 |
| XRP | -11.67 | 0.568 | 28 | 15.07 | 18.39 | 16.90 | 2.64 | 1.510 | 6 | 9.81 | 15.38 | 16.67 | 328.56 | -58.50 |
| BNB | 12.40 | 1.493 | 30 | 16.11 | 21.61 | 19.72 | -2.02 | 0.860 | 10 | 16.11 | 32.05 | 27.78 | 1381.39 | -15.12 |
| DOGE | 14.64 | 1.564 | 20 | 9.93 | 12.26 | 12.68 | -2.73 | 0.345 | 4 | 7.52 | 8.97 | 11.11 | 1167.08 | -67.86 |
| ADA | -0.16 | 0.989 | 17 | 12.51 | 10.97 | 8.45 | -1.53 | 0.431 | 4 | 5.00 | 8.97 | 5.56 | -18.96 | -78.08 |

#### `tsmom_monthly_long_only_atr05` — AQR TSMOM 30/90/365d, monthly, long+only, ATR 0.5%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 11.66 | 1.976 | 28 | 4.77 | 19.68 | 22.54 | -0.75 | 0.737 | 6 | 4.12 | 15.38 | 16.67 | 105.68 | -43.74 |
| ETH | 2.04 | 1.211 | 31 | 4.87 | 21.94 | 22.54 | -0.42 | 0.850 | 8 | 3.45 | 20.51 | 16.67 | 125.67 | -33.78 |
| SOL | 13.42 | 1.958 | 27 | 4.79 | 18.39 | 21.13 | -0.23 | 0.906 | 7 | 3.33 | 19.23 | 22.22 | 4698.91 | -52.51 |
| XRP | -5.81 | 0.584 | 28 | 7.71 | 18.39 | 16.90 | 1.39 | 1.553 | 6 | 5.10 | 15.38 | 16.67 | 328.56 | -58.50 |
| BNB | 6.38 | 1.549 | 30 | 8.36 | 21.61 | 19.72 | -0.88 | 0.874 | 10 | 8.36 | 32.05 | 27.78 | 1381.39 | -15.12 |
| DOGE | 7.87 | 1.642 | 20 | 5.05 | 12.58 | 12.68 | -1.36 | 0.346 | 4 | 3.85 | 8.97 | 11.11 | 1167.08 | -67.86 |
| ADA | 0.10 | 1.014 | 17 | 6.51 | 10.97 | 8.45 | -0.76 | 0.432 | 4 | 2.54 | 8.97 | 5.56 | -18.96 | -78.08 |

#### `tsmom_monthly_long_short_raw` — AQR TSMOM 30/90/365d, monthly, long+short, raw 1x

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 18.94 | 1.082 | 58 | 58.89 | 40.65 | 43.66 | 11.24 | 1.261 | 17 | 21.99 | 51.28 | 55.56 | 105.68 | -43.74 |
| ETH | -70.44 | 0.683 | 58 | 83.46 | 39.35 | 42.25 | -13.53 | 0.835 | 17 | 32.79 | 44.87 | 38.89 | 125.67 | -33.78 |
| SOL | -178.97 | 0.683 | 58 | 269.88 | 8.06 | 8.45 | -2.87 | 0.971 | 17 | 56.37 | 50.00 | 61.11 | 4698.91 | -52.51 |
| XRP | -128.02 | 0.369 | 58 | 122.23 | 20.65 | 16.90 | 65.86 | 2.034 | 17 | 45.26 | 56.41 | 61.11 | 328.56 | -58.50 |
| BNB | -10.79 | 0.953 | 58 | 58.01 | 40.97 | 32.39 | -18.96 | 0.770 | 17 | 58.01 | 52.56 | 38.89 | 1381.39 | -15.12 |
| DOGE | -18.06 | 0.950 | 58 | 69.85 | 38.71 | 43.66 | -0.06 | 0.999 | 17 | 42.32 | 52.56 | 61.11 | 1167.08 | -67.86 |
| ADA | -84.62 | 0.702 | 58 | 98.88 | 42.90 | 42.25 | 45.17 | 1.476 | 17 | 35.41 | 50.00 | 50.00 | -18.96 | -78.08 |

#### `tsmom_monthly_long_short_rv1` — AQR TSMOM 30/90/365d, monthly, long+short, realized vol 1%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 12.17 | 1.129 | 58 | 36.67 | 39.35 | 43.66 | 7.16 | 1.329 | 17 | 13.10 | 48.72 | 55.56 | 105.68 | -43.74 |
| ETH | 0.85 | 1.010 | 58 | 22.07 | 39.35 | 42.25 | 7.05 | 1.264 | 17 | 13.22 | 44.87 | 38.89 | 125.67 | -33.78 |
| SOL | -13.38 | 0.883 | 58 | 40.73 | 40.65 | 46.48 | -3.74 | 0.888 | 17 | 30.38 | 51.28 | 61.11 | 4698.91 | -52.51 |
| XRP | -106.23 | 0.175 | 58 | 106.03 | 20.00 | 16.90 | 24.17 | 2.248 | 17 | 21.88 | 56.41 | 61.11 | 328.56 | -58.50 |
| BNB | 10.37 | 1.126 | 58 | 28.67 | 40.00 | 33.80 | -2.13 | 0.932 | 17 | 28.67 | 52.56 | 38.89 | 1381.39 | -15.12 |
| DOGE | 20.93 | 1.235 | 58 | 24.26 | 38.71 | 43.66 | -0.88 | 0.962 | 17 | 16.33 | 52.56 | 61.11 | 1167.08 | -67.86 |
| ADA | -32.11 | 0.685 | 58 | 59.70 | 42.90 | 42.25 | 17.90 | 1.943 | 17 | 9.56 | 50.00 | 50.00 | -18.96 | -78.08 |

#### `tsmom_monthly_long_short_rv05` — AQR TSMOM 30/90/365d, monthly, long+short, realized vol 0.5%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 8.67 | 1.187 | 58 | 19.33 | 39.35 | 43.66 | 3.78 | 1.358 | 17 | 6.74 | 48.72 | 55.56 | 105.68 | -43.74 |
| ETH | 1.72 | 1.042 | 58 | 11.55 | 39.35 | 42.25 | 3.93 | 1.303 | 17 | 6.78 | 44.87 | 38.89 | 125.67 | -33.78 |
| SOL | -2.55 | 0.957 | 58 | 20.38 | 40.65 | 46.48 | -1.00 | 0.936 | 17 | 15.75 | 51.28 | 61.11 | 4698.91 | -52.51 |
| XRP | -65.49 | 0.226 | 58 | 70.75 | 38.71 | 36.62 | 11.97 | 2.347 | 17 | 11.69 | 56.41 | 61.11 | 328.56 | -58.50 |
| BNB | 6.50 | 1.165 | 58 | 15.46 | 40.00 | 33.80 | -0.71 | 0.952 | 17 | 15.46 | 52.56 | 38.89 | 1381.39 | -15.12 |
| DOGE | 12.90 | 1.303 | 58 | 12.75 | 38.71 | 43.66 | -0.18 | 0.983 | 17 | 8.17 | 52.56 | 61.11 | 1167.08 | -67.86 |
| ADA | -14.72 | 0.729 | 58 | 34.40 | 42.90 | 42.25 | 9.08 | 2.017 | 17 | 4.88 | 50.00 | 50.00 | -18.96 | -78.08 |

#### `tsmom_monthly_long_short_atr1` — AQR TSMOM 30/90/365d, monthly, long+short, ATR 1%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 4.52 | 1.068 | 58 | 30.07 | 39.68 | 43.66 | 3.68 | 1.270 | 17 | 8.11 | 48.72 | 55.56 | 105.68 | -43.74 |
| ETH | -10.50 | 0.829 | 58 | 20.64 | 40.00 | 40.85 | -0.78 | 0.957 | 17 | 9.10 | 44.87 | 38.89 | 125.67 | -33.78 |
| SOL | 0.56 | 1.007 | 58 | 20.94 | 40.65 | 45.07 | -4.28 | 0.789 | 17 | 19.71 | 51.28 | 61.11 | 4698.91 | -52.51 |
| XRP | -91.55 | 0.156 | 58 | 93.19 | 40.00 | 35.21 | 13.94 | 2.269 | 17 | 13.91 | 56.41 | 61.11 | 328.56 | -58.50 |
| BNB | -1.03 | 0.982 | 58 | 22.06 | 40.65 | 33.80 | -6.70 | 0.703 | 17 | 22.06 | 52.56 | 38.89 | 1381.39 | -15.12 |
| DOGE | 12.74 | 1.234 | 58 | 15.37 | 38.71 | 43.66 | -0.02 | 0.998 | 17 | 10.16 | 52.56 | 61.11 | 1167.08 | -67.86 |
| ADA | -11.66 | 0.825 | 58 | 37.69 | 42.90 | 42.25 | 11.81 | 2.062 | 17 | 6.37 | 50.00 | 50.00 | -18.96 | -78.08 |

#### `tsmom_monthly_long_short_atr05` — AQR TSMOM 30/90/365d, monthly, long+short, ATR 0.5%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 3.80 | 1.115 | 58 | 15.56 | 39.68 | 43.66 | 1.92 | 1.287 | 17 | 4.12 | 48.72 | 55.56 | 105.68 | -43.74 |
| ETH | -4.70 | 0.848 | 58 | 10.44 | 40.00 | 40.85 | -0.25 | 0.972 | 17 | 4.62 | 44.87 | 38.89 | 125.67 | -33.78 |
| SOL | 1.62 | 1.045 | 58 | 10.65 | 40.65 | 45.07 | -1.84 | 0.813 | 17 | 10.07 | 51.28 | 61.11 | 4698.91 | -52.51 |
| XRP | -51.95 | 0.212 | 58 | 56.90 | 40.00 | 36.62 | 6.92 | 2.331 | 17 | 7.22 | 56.41 | 61.11 | 328.56 | -58.50 |
| BNB | 0.13 | 1.005 | 58 | 11.64 | 40.65 | 33.80 | -3.24 | 0.709 | 17 | 11.64 | 52.56 | 38.89 | 1381.39 | -15.12 |
| DOGE | 7.18 | 1.272 | 58 | 7.94 | 39.03 | 43.66 | 0.08 | 1.012 | 17 | 5.08 | 52.56 | 61.11 | 1167.08 | -67.86 |
| ADA | -4.91 | 0.855 | 58 | 20.25 | 42.90 | 42.25 | 5.92 | 2.115 | 17 | 3.22 | 50.00 | 50.00 | -18.96 | -78.08 |

#### `tsmom_weekly_long_only_raw` — AQR TSMOM 30/90/365d, weekly, long+only, raw 1x

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 186.80 | 1.692 | 131 | 27.20 | 21.29 | 32.39 | 4.19 | 1.129 | 29 | 11.79 | 15.38 | 27.78 | 105.68 | -43.74 |
| ETH | 86.76 | 1.257 | 131 | 27.21 | 20.00 | 26.76 | 7.95 | 1.109 | 36 | 24.80 | 23.08 | 27.78 | 125.67 | -33.78 |
| SOL | 208.22 | 1.198 | 115 | 48.86 | 17.42 | 32.39 | 10.55 | 1.121 | 29 | 30.86 | 16.67 | 27.78 | 4698.91 | -52.51 |
| XRP | 68.35 | 1.189 | 118 | 51.02 | 17.74 | 22.54 | 9.79 | 1.140 | 23 | 31.89 | 12.82 | 22.22 | 328.56 | -58.50 |
| BNB | 57.06 | 1.178 | 129 | 39.90 | 17.74 | 22.54 | 16.29 | 1.135 | 44 | 39.90 | 29.49 | 33.33 | 1381.39 | -15.12 |
| DOGE | 8.28 | 1.017 | 102 | 63.88 | 15.16 | 18.31 | -14.78 | 0.855 | 25 | 38.58 | 11.54 | 11.11 | 1167.08 | -67.86 |
| ADA | -1.77 | 0.995 | 83 | 63.94 | 12.26 | 14.08 | -18.85 | 0.716 | 19 | 35.49 | 10.26 | 11.11 | -18.96 | -78.08 |

#### `tsmom_weekly_long_only_rv1` — AQR TSMOM 30/90/365d, weekly, long+only, realized vol 1%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 73.28 | 1.814 | 131 | 11.66 | 21.29 | 33.80 | 3.82 | 1.188 | 29 | 7.84 | 15.38 | 33.33 | 105.68 | -43.74 |
| ETH | 40.34 | 1.469 | 131 | 8.98 | 20.00 | 26.76 | 3.30 | 1.160 | 36 | 8.00 | 23.08 | 27.78 | 125.67 | -33.78 |
| SOL | 50.19 | 1.464 | 115 | 14.41 | 17.42 | 32.39 | 3.14 | 1.147 | 29 | 9.36 | 16.67 | 27.78 | 4698.91 | -52.51 |
| XRP | 25.21 | 1.316 | 118 | 18.20 | 17.74 | 23.94 | 6.51 | 1.344 | 23 | 11.81 | 12.82 | 16.67 | 328.56 | -58.50 |
| BNB | 46.86 | 1.425 | 129 | 14.84 | 17.74 | 23.94 | 18.22 | 1.418 | 44 | 14.07 | 29.49 | 33.33 | 1381.39 | -15.12 |
| DOGE | 38.47 | 1.410 | 102 | 15.22 | 15.16 | 18.31 | -1.02 | 0.954 | 25 | 10.66 | 11.54 | 11.11 | 1167.08 | -67.86 |
| ADA | 15.50 | 1.232 | 83 | 16.68 | 12.26 | 16.90 | -5.67 | 0.691 | 19 | 11.53 | 10.26 | 16.67 | -18.96 | -78.08 |

#### `tsmom_weekly_long_only_rv05` — AQR TSMOM 30/90/365d, weekly, long+only, realized vol 0.5%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 32.86 | 1.891 | 131 | 5.95 | 21.29 | 33.80 | 2.09 | 1.212 | 29 | 3.93 | 15.38 | 33.33 | 105.68 | -43.74 |
| ETH | 19.34 | 1.502 | 131 | 4.57 | 20.00 | 26.76 | 1.78 | 1.178 | 36 | 4.02 | 23.08 | 27.78 | 125.67 | -33.78 |
| SOL | 23.79 | 1.524 | 115 | 7.41 | 17.42 | 32.39 | 1.69 | 1.164 | 29 | 4.75 | 16.67 | 27.78 | 4698.91 | -52.51 |
| XRP | 12.90 | 1.341 | 118 | 9.38 | 17.74 | 23.94 | 3.47 | 1.393 | 23 | 6.02 | 12.82 | 16.67 | 328.56 | -58.50 |
| BNB | 22.56 | 1.462 | 129 | 7.71 | 17.74 | 23.94 | 9.25 | 1.471 | 44 | 7.18 | 29.49 | 33.33 | 1381.39 | -15.12 |
| DOGE | 20.32 | 1.491 | 102 | 7.86 | 15.16 | 18.31 | -0.29 | 0.973 | 25 | 5.39 | 11.54 | 11.11 | 1167.08 | -67.86 |
| ADA | 8.25 | 1.271 | 83 | 8.53 | 12.26 | 16.90 | -2.76 | 0.696 | 19 | 5.81 | 10.26 | 16.67 | -18.96 | -78.08 |

#### `tsmom_weekly_long_only_atr1` — AQR TSMOM 30/90/365d, weekly, long+only, ATR 1%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 45.20 | 1.913 | 131 | 7.97 | 21.29 | 33.80 | 3.01 | 1.237 | 29 | 4.98 | 15.38 | 33.33 | 105.68 | -43.74 |
| ETH | 22.67 | 1.420 | 131 | 6.29 | 20.00 | 25.35 | 1.36 | 1.095 | 36 | 6.19 | 23.08 | 22.22 | 125.67 | -33.78 |
| SOL | 23.89 | 1.398 | 115 | 8.21 | 17.42 | 32.39 | 1.93 | 1.136 | 29 | 7.36 | 16.67 | 27.78 | 4698.91 | -52.51 |
| XRP | 10.75 | 1.224 | 118 | 12.68 | 17.42 | 21.13 | 3.86 | 1.365 | 23 | 6.97 | 12.82 | 16.67 | 328.56 | -58.50 |
| BNB | 26.18 | 1.421 | 129 | 10.32 | 17.74 | 23.94 | 14.52 | 1.578 | 44 | 10.08 | 29.49 | 33.33 | 1381.39 | -15.12 |
| DOGE | 14.19 | 1.283 | 102 | 9.26 | 15.16 | 18.31 | -0.11 | 0.992 | 25 | 6.87 | 11.54 | 11.11 | 1167.08 | -67.86 |
| ADA | 8.17 | 1.208 | 83 | 10.75 | 12.26 | 15.49 | -2.46 | 0.761 | 19 | 6.08 | 10.26 | 16.67 | -18.96 | -78.08 |

#### `tsmom_weekly_long_only_atr05` — AQR TSMOM 30/90/365d, weekly, long+only, ATR 0.5%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 20.92 | 1.963 | 131 | 4.04 | 21.29 | 33.80 | 1.58 | 1.253 | 29 | 2.51 | 15.38 | 33.33 | 105.68 | -43.74 |
| ETH | 11.08 | 1.442 | 131 | 3.18 | 20.00 | 25.35 | 0.73 | 1.105 | 36 | 3.13 | 23.08 | 22.22 | 125.67 | -33.78 |
| SOL | 11.70 | 1.429 | 115 | 4.16 | 17.42 | 32.39 | 1.02 | 1.147 | 29 | 3.73 | 16.67 | 27.78 | 4698.91 | -52.51 |
| XRP | 5.57 | 1.237 | 118 | 6.48 | 17.42 | 21.13 | 2.00 | 1.394 | 23 | 3.53 | 12.82 | 16.67 | 328.56 | -58.50 |
| BNB | 12.81 | 1.441 | 129 | 5.30 | 17.74 | 23.94 | 7.23 | 1.625 | 44 | 5.12 | 29.49 | 33.33 | 1381.39 | -15.12 |
| DOGE | 7.49 | 1.315 | 102 | 4.72 | 15.16 | 18.31 | 0.03 | 1.005 | 25 | 3.48 | 11.54 | 11.11 | 1167.08 | -67.86 |
| ADA | 4.32 | 1.231 | 83 | 5.48 | 12.26 | 15.49 | -1.20 | 0.765 | 19 | 3.08 | 10.26 | 16.67 | -18.96 | -78.08 |

#### `tsmom_weekly_long_short_raw` — AQR TSMOM 30/90/365d, weekly, long+short, raw 1x

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 187.01 | 1.257 | 257 | 38.59 | 42.58 | 47.89 | -3.03 | 0.974 | 77 | 38.59 | 50.00 | 50.00 | 105.68 | -43.74 |
| ETH | 90.36 | 1.115 | 257 | 56.63 | 40.97 | 35.21 | 36.97 | 1.230 | 77 | 27.62 | 53.85 | 50.00 | 125.67 | -33.78 |
| SOL | 19.13 | 1.016 | 257 | 66.59 | 43.23 | 43.66 | -12.47 | 0.942 | 77 | 51.97 | 52.56 | 55.56 | 4698.91 | -52.51 |
| XRP | -20.15 | 0.971 | 257 | 75.52 | 42.26 | 33.80 | -18.79 | 0.926 | 77 | 60.34 | 56.41 | 44.44 | 328.56 | -58.50 |
| BNB | -27.20 | 0.924 | 257 | 67.68 | 35.16 | 29.58 | 11.17 | 1.070 | 77 | 47.10 | 50.00 | 44.44 | 1381.39 | -15.12 |
| DOGE | -95.22 | 0.638 | 257 | 101.13 | 41.61 | 32.39 | -6.42 | 0.975 | 77 | 47.98 | 51.28 | 44.44 | 1167.08 | -67.86 |
| ADA | -14.64 | 0.975 | 257 | 74.57 | 45.16 | 35.21 | 49.91 | 1.185 | 77 | 45.07 | 52.56 | 55.56 | -18.96 | -78.08 |

#### `tsmom_weekly_long_short_rv1` — AQR TSMOM 30/90/365d, weekly, long+short, realized vol 1%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 46.57 | 1.214 | 257 | 27.72 | 42.58 | 49.30 | -6.16 | 0.909 | 77 | 27.72 | 50.00 | 55.56 | 105.68 | -43.74 |
| ETH | 61.81 | 1.323 | 257 | 15.69 | 40.97 | 39.44 | 17.68 | 1.362 | 77 | 14.02 | 53.85 | 55.56 | 125.67 | -33.78 |
| SOL | 19.21 | 1.080 | 257 | 26.99 | 43.23 | 43.66 | -7.72 | 0.888 | 77 | 25.69 | 52.56 | 61.11 | 4698.91 | -52.51 |
| XRP | -18.38 | 0.907 | 257 | 35.59 | 42.26 | 33.80 | -15.15 | 0.826 | 77 | 35.59 | 56.41 | 38.89 | 328.56 | -58.50 |
| BNB | 4.99 | 1.029 | 257 | 34.06 | 35.48 | 30.99 | 10.51 | 1.162 | 77 | 22.96 | 50.00 | 44.44 | 1381.39 | -15.12 |
| DOGE | -25.24 | 0.860 | 257 | 51.99 | 41.61 | 30.99 | -3.87 | 0.947 | 77 | 22.60 | 51.28 | 44.44 | 1167.08 | -67.86 |
| ADA | 19.96 | 1.108 | 257 | 23.45 | 45.16 | 36.62 | 21.33 | 1.368 | 77 | 12.54 | 52.56 | 61.11 | -18.96 | -78.08 |

#### `tsmom_weekly_long_short_rv05` — AQR TSMOM 30/90/365d, weekly, long+short, realized vol 0.5%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 24.01 | 1.262 | 257 | 14.33 | 42.58 | 49.30 | -2.10 | 0.936 | 77 | 14.33 | 50.00 | 55.56 | 105.68 | -43.74 |
| ETH | 29.07 | 1.346 | 257 | 8.08 | 40.97 | 39.44 | 9.00 | 1.389 | 77 | 7.29 | 53.85 | 55.56 | 125.67 | -33.78 |
| SOL | 11.89 | 1.110 | 257 | 13.68 | 43.23 | 43.66 | -3.05 | 0.910 | 77 | 13.40 | 52.56 | 61.11 | 4698.91 | -52.51 |
| XRP | -6.36 | 0.934 | 257 | 18.25 | 42.26 | 33.80 | -5.52 | 0.862 | 77 | 18.07 | 56.41 | 38.89 | 328.56 | -58.50 |
| BNB | 4.04 | 1.047 | 257 | 18.55 | 35.48 | 30.99 | 5.71 | 1.191 | 77 | 12.08 | 50.00 | 44.44 | 1381.39 | -15.12 |
| DOGE | -7.22 | 0.929 | 257 | 27.86 | 41.61 | 30.99 | -1.00 | 0.971 | 77 | 11.55 | 51.28 | 44.44 | 1167.08 | -67.86 |
| ADA | 11.67 | 1.127 | 257 | 12.29 | 45.16 | 36.62 | 10.80 | 1.392 | 77 | 6.38 | 52.56 | 61.11 | -18.96 | -78.08 |

#### `tsmom_weekly_long_short_atr1` — AQR TSMOM 30/90/365d, weekly, long+short, ATR 1%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 21.63 | 1.175 | 257 | 20.64 | 42.58 | 50.70 | -4.40 | 0.895 | 77 | 18.25 | 50.00 | 55.56 | 105.68 | -43.74 |
| ETH | 23.12 | 1.201 | 257 | 12.78 | 40.97 | 38.03 | 5.80 | 1.188 | 77 | 8.88 | 53.85 | 50.00 | 125.67 | -33.78 |
| SOL | 13.56 | 1.099 | 257 | 16.37 | 43.23 | 43.66 | -5.68 | 0.866 | 77 | 16.37 | 52.56 | 55.56 | 4698.91 | -52.51 |
| XRP | -11.70 | 0.902 | 257 | 23.83 | 41.94 | 33.80 | -9.41 | 0.814 | 77 | 23.83 | 56.41 | 44.44 | 328.56 | -58.50 |
| BNB | 2.49 | 1.023 | 257 | 23.29 | 35.16 | 30.99 | 10.18 | 1.264 | 77 | 15.48 | 50.00 | 44.44 | 1381.39 | -15.12 |
| DOGE | -15.66 | 0.871 | 257 | 31.03 | 41.61 | 33.80 | -4.36 | 0.903 | 77 | 16.55 | 51.28 | 44.44 | 1167.08 | -67.86 |
| ADA | 12.14 | 1.106 | 257 | 14.64 | 45.16 | 38.03 | 12.23 | 1.366 | 77 | 8.23 | 52.56 | 61.11 | -18.96 | -78.08 |

#### `tsmom_weekly_long_short_atr05` — AQR TSMOM 30/90/365d, weekly, long+short, ATR 0.5%

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 11.62 | 1.205 | 257 | 10.51 | 42.58 | 50.70 | -1.79 | 0.912 | 77 | 9.28 | 50.00 | 55.56 | 105.68 | -43.74 |
| ETH | 11.66 | 1.216 | 257 | 6.52 | 40.97 | 38.03 | 3.03 | 1.202 | 77 | 4.51 | 53.85 | 50.00 | 125.67 | -33.78 |
| SOL | 7.47 | 1.118 | 257 | 8.39 | 43.23 | 43.66 | -2.55 | 0.877 | 77 | 8.39 | 52.56 | 55.56 | 4698.91 | -52.51 |
| XRP | -4.80 | 0.918 | 257 | 12.05 | 41.94 | 33.80 | -3.92 | 0.836 | 77 | 12.05 | 56.41 | 44.44 | 328.56 | -58.50 |
| BNB | 1.87 | 1.035 | 257 | 12.29 | 35.16 | 30.99 | 5.22 | 1.290 | 77 | 8.00 | 50.00 | 44.44 | 1381.39 | -15.12 |
| DOGE | -6.29 | 0.901 | 257 | 16.06 | 41.61 | 33.80 | -1.78 | 0.918 | 77 | 8.39 | 51.28 | 44.44 | 1167.08 | -67.86 |
| ADA | 6.73 | 1.119 | 257 | 7.53 | 45.16 | 38.03 | 6.16 | 1.382 | 77 | 4.16 | 52.56 | 61.11 | -18.96 | -78.08 |

### 3.5 What Part 1 shows

- **Monthly long-only is weak:** raw full +9.88% (PF 1.050) and sealed -4.91% (PF 0.837, DD 50.77%); realized-vol 1% full +19.32% (PF 1.489) but sealed +0.02% (PF 1.002) fails Gate; 0.5% full +9.85% and sealed +0.11% fail Gate on PF/net.
- **Weekly long-only is better, mainly because it cuts drawdowns:** raw full +87.67% (PF 1.193) but sealed PF only 1.027 and DD 39.90%; realized-vol 1% full +41.41% (PF 1.456) and sealed +4.04% (PF 1.171) fails Gate only on PF; realized-vol 0.5% sealed +2.18% (PF 1.194) also fails only on PF (1.194 < 1.2); ATR 1% and ATR 0.5% pass Gate. Vol targeting shrinks the worst wallet drawdown sharply (from 63.94% raw to 9.38%/12.68%/6.48% depending on sizing) at the cost of lower raw return.
- **Long+short does not work here:** weekly long+short variants fail Gate V2 and have worse full-period PF than their long-only counterparts; monthly long+short raw loses -67.42% full with 269.9% worst wallet DD; only monthly long+short 0.5% vol passes sealed (+3.84%, PF 1.324, GW 60.26% / GM 55.56%) but loses -7.57% full with 70.75% DD and $1,976.83 borrow. Short borrow is a real drag. The studies' "shorts lose" claim is supported by our full sample.
- **Raw vs vol-targeted:** raw has larger headlines on the full period (weekly long-only +87.67%) but much deeper drawdowns and fails sealed Gate; volatility targeting both 1% and 0.5% ATR pass sealed Gate. Vol targeting is position sizing, not a free edge: ATR 0.5% returns only +1.63% sealed, with avg trade $5.56 and 34.62% green weeks.
- **Vs buy and hold:** full-period buy-and-hold returns are far higher for SOL (+4,698.90%), BNB (+1,381.39%), DOGE (+1,167.08%), XRP (+328.56%), ETH (+125.67%) and BTC (+105.68%); ADA loses -18.96%. Every strategy here underperforms the big winners over the full period. On the sealed block, every coin's buy-and-hold is negative (MKT7 -51.29%), so long-only momentum's cash filter avoids most of that bear market, but not all (DOGE and ADA are slightly negative even on weekly long-only ATR).

## 4. Part 2 — Published crypto momentum studies

### 4.1 ACFR 2024: 28-day top third, hold 5 days, five tranches

- **Rule as coded:** at each daily close, compute the 28-day return `close(t)/close(t-28)-1`. Keep an expanding history of all prior 28-day returns (after the 28-day warmup). Rank `rank = count(history <= r) / len(history)`. If `rank >= 2/3`, go long; if `rank <= 1/3` and the variant allows shorts, go short; otherwise flat. When history is empty, no signal.
- **Execution and tranching:** signal at close t, entry at open t+1. Each entry is one of five equal tranches (1/5 of current open equity); each tranche exits at the open exactly 5 days after entry. Overlapping signals are allowed, so up to five tranches are active. Long-only variants ignore bottom-third signals; long+short variants take both. End-of-data open tranches are liquidated at the last close. 0.10% fee + slippage per fill; short borrow 0.03%/day.
- **Universes:** BTC only; equal-weight seven-coin market index (`MKT7`, daily close-to-close equal-weight returns, average slip); and each coin pooled across the seven symbols. The paper uses a value-weighted all-coin index; see limitations.

### 4.2 Risk Management 2026: slow vs fast weekly Bitcoin momentum

- **Rule as coded (proxy from public abstract/table notes):** weekly rebalance at UTC Sunday close; next open execution. Signal = sign of the lookback return: SLOW = 84 days (12 weeks), FAST = 7 days (1 week), plus intermediate 28 days (4 weeks) and a 50/50 blend of 7-day and 84-day signs. Long-only uses `max(0, sign)`; long+short uses sign. Raw 1x and 1% realized-vol (30-day) sizing are tested. Same fee/slippage/borrow model as Part 1. The paper's full methodology is paywalled; these are the public SLOW/FAST definitions adapted to our engine.

### 4.3 Pooled results — full period

| Variant | Net % | PF | Trades | Win % | Avg trade $ | Worst DD % | Pooled DD % | Losing streak | Trades/mo | Green weeks % | Green months % | Fees $ | Borrow $ | Max exp | Avg exp |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| acfr_btc_long | 74.20 | 1.206 | 637 | 49.92 | 11.65 | 38.53 | 38.53 | 16 | 8.98 | 22.90 | 29.58 | 1941.99 | 0.00 | 1.000 | 0.295 |
| acfr_btc_long_short | 43.34 | 1.070 | 1327 | 49.06 | 3.27 | 42.63 | 42.63 | 13 | 18.71 | 41.94 | 43.66 | 2728.39 | 2129.29 | 1.322 | 0.607 |
| acfr_each_coin_long | 345.40 | 1.279 | 3823 | 47.76 | 63.24 | 71.72 | 32.73 | 47 | 53.90 | 31.61 | 39.44 | 26291.86 | 0.00 | 1.000 | 0.252 |
| acfr_each_coin_long_short | 41.77 | 1.044 | 8967 | 49.06 | 3.26 | 88.50 | 48.51 | 42 | 126.42 | 46.77 | 40.85 | 19314.77 | 16523.94 | 6.713 | 0.587 |
| acfr_market_long | 185.01 | 1.358 | 462 | 50.65 | 40.05 | 37.42 | 37.42 | 14 | 6.51 | 18.06 | 23.94 | 2024.81 | 0.00 | 1.000 | 0.214 |
| acfr_market_long_short | 3.73 | 1.006 | 1231 | 48.42 | 0.30 | 59.72 | 59.72 | 15 | 17.35 | 40.00 | 40.85 | 1957.43 | 1838.62 | 1.649 | 0.566 |
| risk_btc_slow_12w_long_only_raw | 22.88 | 1.051 | 156 | 46.15 | 14.67 | 47.47 | 47.47 | 6 | 2.20 | 23.55 | 36.62 | 406.22 | 0.00 | 1.000 | 0.525 |
| risk_btc_slow_12w_long_short_raw | -54.22 | 0.913 | 297 | 46.80 | -18.25 | 64.11 | 64.11 | 6 | 4.19 | 44.52 | 43.66 | 611.19 | 2349.68 | 1.000 | 1.000 |
| risk_btc_intermediate_4w_long_only_raw | 672.85 | 1.481 | 157 | 52.87 | 428.57 | 33.25 | 33.25 | 4 | 2.21 | 27.10 | 40.85 | 3674.28 | 0.00 | 1.000 | 0.515 |
| risk_btc_intermediate_4w_long_short_raw | 921.23 | 1.214 | 305 | 52.79 | 302.04 | 43.24 | 43.24 | 5 | 4.30 | 51.61 | 53.52 | 10358.83 | 19247.64 | 1.000 | 1.000 |
| risk_btc_fast_1w_long_only_raw | 69.62 | 1.123 | 153 | 47.06 | 45.51 | 55.37 | 55.37 | 8 | 2.16 | 23.23 | 40.85 | 2249.30 | 0.00 | 1.000 | 0.497 |
| risk_btc_fast_1w_long_short_raw | -42.46 | 0.946 | 308 | 48.38 | -13.78 | 76.25 | 76.25 | 8 | 4.34 | 46.45 | 46.48 | 2711.51 | 2654.81 | 1.000 | 1.000 |
| risk_btc_blend_slow_fast_long_only_raw | -29.97 | 0.833 | 86 | 44.19 | -34.85 | 52.81 | 52.81 | 7 | 1.21 | 12.26 | 21.13 | 719.18 | 0.00 | 1.000 | 0.290 |
| risk_btc_blend_slow_fast_long_short_raw | -25.99 | 0.934 | 167 | 46.11 | -15.56 | 55.30 | 55.30 | 5 | 2.35 | 24.52 | 38.03 | 1688.11 | 1520.58 | 1.000 | 0.562 |
| risk_btc_slow_12w_long_only_rv1 | 6.12 | 1.032 | 156 | 46.15 | 3.92 | 29.69 | 29.69 | 6 | 2.20 | 23.55 | 38.03 | 255.48 | 0.00 | 1.140 | 0.239 |
| risk_btc_slow_12w_long_short_rv1 | -37.72 | 0.881 | 297 | 46.80 | -12.70 | 47.41 | 47.41 | 6 | 4.19 | 44.19 | 43.66 | 408.85 | 1099.95 | 1.140 | 0.432 |
| risk_btc_fast_1w_long_only_rv1 | 22.34 | 1.118 | 152 | 47.37 | 14.70 | 24.99 | 24.99 | 8 | 2.14 | 23.23 | 40.85 | 838.23 | 0.00 | 1.140 | 0.209 |
| risk_btc_fast_1w_long_short_rv1 | -27.01 | 0.919 | 305 | 48.52 | -8.86 | 49.41 | 49.41 | 8 | 4.30 | 46.13 | 45.07 | 1297.39 | 1232.41 | 1.140 | 0.426 |
| risk_each_coin_slow_12w_long_raw | 36.36 | 1.025 | 1009 | 45.39 | 25.23 | 91.66 | 77.18 | 25 | 14.22 | 31.29 | 33.80 | 5063.87 | 0.00 | 1.000 | 0.485 |
| risk_each_coin_fast_1w_long_raw | 1758.60 | 1.199 | 1018 | 48.43 | 1209.25 | 83.83 | 49.79 | 15 | 14.35 | 35.48 | 42.25 | 145867.02 | 0.00 | 1.000 | 0.472 |

### 4.4 Pooled results — sealed period and Gate V2

| Variant | Net % | PF | Trades | Win % | Avg trade $ | Worst DD % | Pooled DD % | Losing streak | Trades/mo | Green weeks % | Green months % | Fees $ | Borrow $ | Max exp | Avg exp | Gate V2 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| acfr_btc_long | -19.16 | 0.479 | 117 | 39.32 | -16.37 | 23.25 | 23.25 | 16 | 6.61 | 16.67 | 22.22 | 200.14 | 0.00 | 1.000 | 0.216 | fail |
| acfr_btc_long_short | 22.74 | 1.243 | 303 | 49.83 | 7.50 | 20.18 | 20.18 | 11 | 17.11 | 42.31 | 55.56 | 584.05 | 534.52 | 1.181 | 0.546 | fail |
| acfr_each_coin_long | -11.90 | 0.849 | 906 | 40.29 | -9.20 | 46.94 | 29.39 | 47 | 51.16 | 28.21 | 27.78 | 1830.23 | 0.00 | 1.000 | 0.239 | fail |
| acfr_each_coin_long_short | 22.90 | 1.129 | 2289 | 50.15 | 7.00 | 66.69 | 27.64 | 40 | 129.26 | 46.15 | 50.00 | 4920.83 | 4485.11 | 1.449 | 0.591 | fail |
| acfr_market_long | -3.73 | 0.930 | 99 | 38.38 | -3.77 | 23.74 | 23.74 | 14 | 5.59 | 15.38 | 16.67 | 208.15 | 0.00 | 1.000 | 0.183 | fail |
| acfr_market_long_short | 43.80 | 1.297 | 294 | 50.00 | 14.90 | 23.85 | 23.85 | 13 | 16.60 | 41.03 | 50.00 | 693.96 | 695.43 | 1.166 | 0.531 | fail |
| risk_btc_slow_12w_long_only_raw | -29.48 | 0.669 | 36 | 36.11 | -81.89 | 41.24 | 41.24 | 6 | 2.03 | 16.67 | 33.33 | 76.59 | 0.00 | 1.000 | 0.468 | fail |
| risk_btc_slow_12w_long_short_raw | -31.07 | 0.846 | 77 | 45.45 | -40.36 | 61.93 | 61.93 | 6 | 4.35 | 44.87 | 44.44 | 198.69 | 1011.67 | 1.000 | 1.000 | fail |
| risk_btc_intermediate_4w_long_only_raw | -7.63 | 0.889 | 38 | 39.47 | -20.07 | 25.33 | 25.33 | 4 | 2.15 | 20.51 | 27.78 | 212.37 | 0.00 | 1.000 | 0.494 | fail |
| risk_btc_intermediate_4w_long_short_raw | 14.88 | 1.087 | 77 | 48.05 | 19.32 | 38.85 | 38.85 | 5 | 4.35 | 47.44 | 55.56 | 533.67 | 873.72 | 1.000 | 1.000 | fail |
| risk_btc_fast_1w_long_only_raw | -17.63 | 0.700 | 32 | 37.50 | -55.08 | 27.79 | 27.79 | 8 | 1.81 | 15.38 | 33.33 | 349.81 | 0.00 | 1.000 | 0.416 | fail |
| risk_btc_fast_1w_long_short_raw | -10.72 | 0.934 | 77 | 50.65 | -13.93 | 46.19 | 46.19 | 8 | 4.35 | 47.44 | 50.00 | 752.05 | 839.51 | 1.000 | 1.000 | fail |
| risk_btc_blend_slow_fast_long_only_raw | -13.92 | 0.575 | 16 | 31.25 | -87.00 | 24.54 | 24.54 | 7 | 0.90 | 6.41 | 22.22 | 210.91 | 0.00 | 1.000 | 0.208 | fail |
| risk_btc_blend_slow_fast_long_short_raw | -13.92 | 0.866 | 41 | 46.34 | -33.95 | 41.75 | 41.75 | 5 | 2.32 | 24.36 | 44.44 | 499.78 | 550.71 | 1.000 | 0.532 | fail |
| risk_btc_slow_12w_long_only_rv1 | -20.37 | 0.642 | 36 | 36.11 | -56.59 | 29.69 | 29.69 | 6 | 2.03 | 16.67 | 33.33 | 62.90 | 0.00 | 0.855 | 0.284 | fail |
| risk_btc_slow_12w_long_short_rv1 | -27.12 | 0.760 | 77 | 45.45 | -35.22 | 47.41 | 47.41 | 6 | 4.35 | 44.87 | 44.44 | 126.24 | 443.80 | 0.871 | 0.541 | fail |
| risk_btc_fast_1w_long_only_rv1 | -13.55 | 0.608 | 32 | 37.50 | -42.36 | 20.06 | 20.06 | 8 | 1.81 | 15.38 | 27.78 | 208.75 | 0.00 | 0.855 | 0.230 | fail |
| risk_btc_fast_1w_long_short_rv1 | -17.17 | 0.821 | 77 | 50.65 | -22.29 | 33.50 | 33.50 | 8 | 4.35 | 47.44 | 50.00 | 422.38 | 437.68 | 0.871 | 0.541 | fail |
| risk_each_coin_slow_12w_long_raw | -30.71 | 0.787 | 230 | 41.30 | -93.48 | 70.40 | 52.20 | 21 | 12.99 | 20.51 | 22.22 | 582.22 | 0.00 | 1.000 | 0.427 | fail |
| risk_each_coin_fast_1w_long_raw | -21.82 | 0.810 | 224 | 41.52 | -68.17 | 74.43 | 45.95 | 11 | 12.65 | 28.21 | 38.89 | 2620.13 | 0.00 | 1.000 | 0.416 | fail |

### 4.5 Per-coin pooled-symbol variants

#### `acfr_each_coin_long` — ACFR 2024: each coin 28d top third, hold 5d, long only (pooled)

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 74.20 | 1.206 | 637 | 38.53 | 22.90 | 29.58 | -19.16 | 0.479 | 117 | 23.25 | 16.67 | 22.22 | 105.68 | -43.74 |
| ETH | 53.31 | 1.146 | 563 | 48.46 | 20.65 | 33.80 | 7.15 | 1.084 | 157 | 32.64 | 20.51 | 33.33 | 125.67 | -33.78 |
| SOL | 1535.45 | 1.377 | 457 | 46.09 | 15.16 | 25.35 | -13.00 | 0.752 | 90 | 34.96 | 11.54 | 11.11 | 4698.91 | -52.51 |
| XRP | 11.54 | 1.022 | 539 | 58.27 | 15.48 | 22.54 | -27.66 | 0.631 | 108 | 43.84 | 12.82 | 11.11 | 328.56 | -58.50 |
| BNB | 520.24 | 1.420 | 470 | 44.78 | 16.77 | 29.58 | 23.83 | 1.276 | 160 | 35.90 | 20.51 | 44.44 | 1381.39 | -15.12 |
| DOGE | 192.00 | 1.166 | 557 | 58.05 | 18.71 | 29.58 | -22.88 | 0.776 | 124 | 46.94 | 14.10 | 22.22 | 1167.08 | -67.86 |
| ADA | 31.07 | 1.032 | 600 | 71.72 | 20.65 | 25.35 | -31.62 | 0.721 | 150 | 46.47 | 20.51 | 27.78 | -18.96 | -78.08 |

#### `acfr_each_coin_long_short` — ACFR 2024: each coin 28d top/bottom third, hold 5d, long+short (pooled)

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 43.34 | 1.070 | 1327 | 42.63 | 41.94 | 43.66 | 22.74 | 1.243 | 303 | 20.18 | 42.31 | 55.56 | 105.68 | -43.74 |
| ETH | 101.22 | 1.155 | 1356 | 63.18 | 41.29 | 47.89 | 75.82 | 1.383 | 349 | 25.12 | 43.59 | 50.00 | 125.67 | -33.78 |
| SOL | 173.72 | 1.094 | 1237 | 76.31 | 37.42 | 42.25 | 18.18 | 1.126 | 277 | 38.30 | 34.62 | 33.33 | 4698.91 | -52.51 |
| XRP | -49.88 | 0.939 | 1206 | 82.98 | 37.42 | 40.85 | -43.08 | 0.753 | 313 | 66.69 | 42.31 | 38.89 | 328.56 | -58.50 |
| BNB | 141.81 | 1.083 | 1137 | 73.25 | 38.71 | 38.03 | 57.60 | 1.350 | 348 | 33.03 | 44.87 | 61.11 | 1381.39 | -15.12 |
| DOGE | -33.69 | 0.928 | 1280 | 84.92 | 40.32 | 45.07 | 26.16 | 1.125 | 342 | 43.17 | 48.72 | 61.11 | 1167.08 | -67.86 |
| ADA | -84.16 | 0.840 | 1424 | 88.50 | 43.55 | 39.44 | 2.92 | 1.011 | 357 | 51.40 | 41.03 | 55.56 | -18.96 | -78.08 |

#### `risk_each_coin_slow_12w_long_raw` — Risk Mgmt 2026 rule on each coin: weekly slow_12w, long only, raw (pooled)

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 22.88 | 1.051 | 156 | 47.47 | 23.55 | 36.62 | -29.48 | 0.669 | 36 | 41.24 | 16.67 | 33.33 | 105.68 | -43.74 |
| ETH | -36.40 | 0.942 | 157 | 75.17 | 23.55 | 30.99 | -19.03 | 0.897 | 38 | 58.75 | 20.51 | 27.78 | 125.67 | -33.78 |
| SOL | 203.32 | 1.051 | 152 | 83.96 | 21.61 | 32.39 | -56.23 | 0.651 | 36 | 70.40 | 17.95 | 33.33 | 4698.91 | -52.51 |
| XRP | -25.10 | 0.967 | 146 | 91.66 | 21.29 | 28.17 | -29.74 | 0.772 | 28 | 58.92 | 14.10 | 22.22 | 328.56 | -58.50 |
| BNB | -18.76 | 0.971 | 163 | 85.59 | 23.87 | 33.80 | 2.61 | 1.015 | 38 | 50.28 | 26.92 | 44.44 | 1381.39 | -15.12 |
| DOGE | 142.05 | 1.045 | 122 | 88.32 | 17.42 | 23.94 | -51.68 | 0.660 | 30 | 65.17 | 12.82 | 16.67 | 1167.08 | -67.86 |
| ADA | -33.45 | 0.943 | 113 | 80.02 | 16.77 | 19.72 | -31.46 | 0.731 | 24 | 47.41 | 12.82 | 16.67 | -18.96 | -78.08 |

#### `risk_each_coin_fast_1w_long_raw` — Risk Mgmt 2026 rule on each coin: weekly fast_1w, long only, raw (pooled)

| Coin | Full net % | Full PF | Full trades | Full DD % | Full GW % | Full GM % | Sealed net % | Sealed PF | Sealed trades | Sealed DD % | Sealed GW % | Sealed GM % | B&H full % | B&H sealed % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 69.62 | 1.123 | 153 | 55.37 | 23.23 | 40.85 | -17.63 | 0.700 | 32 | 27.79 | 15.38 | 33.33 | 105.68 | -43.74 |
| ETH | 275.77 | 1.173 | 149 | 45.75 | 23.87 | 47.89 | -23.18 | 0.786 | 34 | 45.75 | 20.51 | 27.78 | 125.67 | -33.78 |
| SOL | 2454.27 | 1.097 | 149 | 72.04 | 23.87 | 47.89 | -32.55 | 0.653 | 33 | 47.50 | 15.38 | 50.00 | 4698.91 | -52.51 |
| XRP | 168.77 | 1.105 | 137 | 70.69 | 20.00 | 40.85 | -31.50 | 0.697 | 26 | 58.30 | 11.54 | 27.78 | 328.56 | -58.50 |
| BNB | 1888.52 | 1.244 | 159 | 54.39 | 26.45 | 45.07 | -1.48 | 0.988 | 39 | 40.02 | 26.92 | 50.00 | 1381.39 | -15.12 |
| DOGE | 7484.64 | 1.314 | 138 | 52.87 | 22.58 | 40.85 | 2.54 | 1.017 | 29 | 52.87 | 15.38 | 38.89 | 1167.08 | -67.86 |
| ADA | -31.39 | 0.977 | 133 | 83.83 | 19.03 | 32.39 | -48.92 | 0.692 | 31 | 74.43 | 14.10 | 33.33 | -18.96 | -78.08 |

### 4.6 What Part 2 shows

- **ACFR BTC as written does not pass our test:** full +74.20% (PF 1.206) but sealed -19.16% (PF 0.479, 117 trades, avg -$16.37, DD 23.25%, green weeks 16.67%, green months 22.22%); Gate fails symbols (1), PF, net and avg trade. BTC buy-and-hold was +105.68% full and -43.74% sealed; the rule beat buy-and-hold sealed but still lost money.
- **ACFR BTC long+short is positive sealed** (+22.74%, PF 1.243, 303 trades, avg $7.50, DD 20.18%, green weeks 42.31%, green months 55.56%) but fails Gate only on "fewer than 2 symbols with trades". Full +43.34% (PF 1.070). It is a single-symbol strategy, so it cannot pass the pooled Gate; not a Gate pass.
- **ACFR market index:** long-only full +185.01% (PF 1.358) vs MKT7 buy-and-hold +1,490.13% full; sealed -3.73% (PF 0.930); Gate fails symbols, PF, net, avg. Long+short full +3.73% (PF 1.006), sealed +43.80% (PF 1.297, 294 trades, avg $14.90, DD 23.85%, green weeks 40.97%, green months 50.00%); Gate fails only symbols (1).
- **ACFR each coin pooled:** long-only full +345.40% (PF 1.279) but sealed -11.90% (PF 0.849, DD 46.94%, 906 trades, avg -$9.20); fails PF, net, avg, DD. Long+short full +41.77% (PF 1.044), sealed +22.90% (PF 1.129, DD 66.69%, 2,289 trades, avg $7.00); fails PF and DD. Neither passes Gate V2.
- **Risk paper slow vs fast:** on our full sample raw BTC long-only FAST (+69.62%, PF 1.123) beats SLOW (+22.88%, PF 1.051); on sealed both lose (slow -29.48% PF 0.669; fast -17.63% PF 0.700). Adding 4-week intermediate gives full +672.85% long-only / +921.23% long+short, but sealed is -7.63% / +14.88% and long+short fails Gate on symbols, PF and DD. The each-coin fast raw full return (+1,758.60%) is driven by DOGE +7,484.64%, SOL +2,454.27% and BNB +1,888.52% and pays $145,867.02 in fees; sealed each-coin slow is -30.71% and fast -21.82%. Our proxy does not support "slow 12-week beats fast 1-week" on our data.
- **Costs matter:** ACFR each-coin long+short runs 2,289 trades in the sealed block (129.3/month) and still only +22.90% with 66.69% DD; high turnover is not a free option.

## 5. Part 3 — Scoring and comparison

### 5.1 Gate V2 thresholds (evaluated exactly as `gate_v2.py`)

| Threshold key | Value |
|---|---|
| min_pooled_trades | 30 |
| min_symbols_with_trades | 2 |
| min_profit_factor | 1.2 |
| min_net_return_pct | 0.0 |
| min_avg_trade_usd | 0.0 |
| max_worst_drawdown_pct | 25.0 |

Gate V2 is applied to the sealed block only, pooled across symbols, with fees and slippage included; the median trade readout does not decide the pass.

### 5.2 Gate V2 result for every variant (sealed block)

| Variant | Gate V2 | Failed checks |
|---|---|---|
| tsmom_monthly_long_only_raw | fail | profit factor is not above 1.2 (0.837); net return is not above 0 (-4.91); average trade is not above 0 (-76.42); worst drawdown is not under 25% (50.77) |
| tsmom_monthly_long_only_rv1 | fail | profit factor is not above 1.2 (1.002) |
| tsmom_monthly_long_only_rv05 | fail | profit factor is not above 1.2 (1.025) |
| tsmom_monthly_long_only_atr1 | fail | profit factor is not above 1.2 (0.846); net return is not above 0 (-0.94); average trade is not above 0 (-14.62) |
| tsmom_monthly_long_only_atr05 | fail | profit factor is not above 1.2 (0.857); net return is not above 0 (-0.43); average trade is not above 0 (-6.69) |
| tsmom_monthly_long_short_raw | fail | profit factor is not above 1.2 (1.16); worst drawdown is not under 25% (58.01) |
| tsmom_monthly_long_short_rv1 | fail | worst drawdown is not under 25% (30.38) |
| tsmom_monthly_long_short_rv05 | PASS | all checks pass |
| tsmom_monthly_long_short_atr1 | fail | profit factor is not above 1.2 (1.16) |
| tsmom_monthly_long_short_atr05 | fail | profit factor is not above 1.2 (1.177) |
| tsmom_weekly_long_only_raw | fail | profit factor is not above 1.2 (1.027); worst drawdown is not under 25% (39.9) |
| tsmom_weekly_long_only_rv1 | fail | profit factor is not above 1.2 (1.171) |
| tsmom_weekly_long_only_rv05 | fail | profit factor is not above 1.2 (1.194) |
| tsmom_weekly_long_only_atr1 | PASS | all checks pass |
| tsmom_weekly_long_only_atr05 | PASS | all checks pass |
| tsmom_weekly_long_short_raw | fail | profit factor is not above 1.2 (1.04); worst drawdown is not under 25% (60.34) |
| tsmom_weekly_long_short_rv1 | fail | profit factor is not above 1.2 (1.036); worst drawdown is not under 25% (35.59) |
| tsmom_weekly_long_short_rv05 | fail | profit factor is not above 1.2 (1.062) |
| tsmom_weekly_long_short_atr1 | fail | profit factor is not above 1.2 (1.015) |
| tsmom_weekly_long_short_atr05 | fail | profit factor is not above 1.2 (1.032) |
| acfr_btc_long | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.479); net return is not above 0 (-19.16); average trade is not above 0 (-16.37) |
| acfr_btc_long_short | fail | fewer than 2 symbols with trades (1) |
| acfr_each_coin_long | fail | profit factor is not above 1.2 (0.849); net return is not above 0 (-11.9); average trade is not above 0 (-9.2); worst drawdown is not under 25% (46.94) |
| acfr_each_coin_long_short | fail | profit factor is not above 1.2 (1.129); worst drawdown is not under 25% (66.69) |
| acfr_market_long | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.93); net return is not above 0 (-3.73); average trade is not above 0 (-3.77) |
| acfr_market_long_short | fail | fewer than 2 symbols with trades (1) |
| risk_btc_slow_12w_long_only_raw | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.669); net return is not above 0 (-29.48); average trade is not above 0 (-81.89); worst drawdown is not under 25% (41.24) |
| risk_btc_slow_12w_long_short_raw | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.846); net return is not above 0 (-31.07); average trade is not above 0 (-40.36); worst drawdown is not under 25% (61.93) |
| risk_btc_intermediate_4w_long_only_raw | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.889); net return is not above 0 (-7.63); average trade is not above 0 (-20.07); worst drawdown is not under 25% (25.33) |
| risk_btc_intermediate_4w_long_short_raw | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (1.087); worst drawdown is not under 25% (38.85) |
| risk_btc_fast_1w_long_only_raw | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.7); net return is not above 0 (-17.63); average trade is not above 0 (-55.08); worst drawdown is not under 25% (27.79) |
| risk_btc_fast_1w_long_short_raw | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.934); net return is not above 0 (-10.72); average trade is not above 0 (-13.93); worst drawdown is not under 25% (46.19) |
| risk_btc_blend_slow_fast_long_only_raw | fail | fewer than 30 pooled trades (16); fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.575); net return is not above 0 (-13.92); average trade is not above 0 (-87.0) |
| risk_btc_blend_slow_fast_long_short_raw | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.866); net return is not above 0 (-13.92); average trade is not above 0 (-33.95); worst drawdown is not under 25% (41.75) |
| risk_btc_slow_12w_long_only_rv1 | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.642); net return is not above 0 (-20.37); average trade is not above 0 (-56.59); worst drawdown is not under 25% (29.69) |
| risk_btc_slow_12w_long_short_rv1 | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.76); net return is not above 0 (-27.12); average trade is not above 0 (-35.22); worst drawdown is not under 25% (47.41) |
| risk_btc_fast_1w_long_only_rv1 | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.608); net return is not above 0 (-13.55); average trade is not above 0 (-42.36) |
| risk_btc_fast_1w_long_short_rv1 | fail | fewer than 2 symbols with trades (1); profit factor is not above 1.2 (0.821); net return is not above 0 (-17.17); average trade is not above 0 (-22.29); worst drawdown is not under 25% (33.5) |
| risk_each_coin_slow_12w_long_raw | fail | profit factor is not above 1.2 (0.787); net return is not above 0 (-30.71); average trade is not above 0 (-93.48); worst drawdown is not under 25% (70.4) |
| risk_each_coin_fast_1w_long_raw | fail | profit factor is not above 1.2 (0.81); net return is not above 0 (-21.82); average trade is not above 0 (-68.17); worst drawdown is not under 25% (74.43) |

**Gate V2 passing variants (3 of 40), with full and sealed detail:**

- `tsmom_monthly_long_short_rv05` — full: net -7.57%, PF 0.856, trades 406, avg $-13.04, worst DD 70.75%, green weeks 40.32%, green months 38.03%. Sealed PASS: net 3.84%, PF 1.324, trades 119, avg $22.59, worst DD 15.75%, losing streak 9, 6.72 trades/mo, green weeks 60.26%, green months 55.56%.
- `tsmom_weekly_long_only_atr1` — full: net 21.58%, PF 1.416, trades 809, avg $18.67, worst DD 12.68%, green weeks 31.94%, green months 36.62%. Sealed PASS: net 3.16%, PF 1.220, trades 205, avg $10.79, worst DD 10.08%, losing streak 15, 11.58 trades/mo, green weeks 34.62%, green months 22.22%.
- `tsmom_weekly_long_only_atr05` — full: net 10.56%, PF 1.437, trades 809, avg $9.13, worst DD 6.48%, green weeks 31.94%, green months 35.21%. Sealed PASS: net 1.63%, PF 1.235, trades 205, avg $5.56, worst DD 5.12%, losing streak 15, 11.58 trades/mo, green weeks 34.62%, green months 22.22%.

### 5.3 Buy and hold per coin (same costs, separate $10,000 wallet)

| Period | Coin | Return % | Worst DD % | Green weeks % | Green months % |
|---|---|---|---|---|---|
| full | BTC | 105.68 | 76.63 | 49.68 | 53.52 |
| full | ETH | 125.67 | 79.30 | 48.71 | 50.70 |
| full | SOL | 4698.91 | 96.27 | 48.71 | 50.70 |
| full | XRP | 328.56 | 83.24 | 44.84 | 47.89 |
| full | BNB | 1381.39 | 70.86 | 51.61 | 53.52 |
| full | DOGE | 1167.08 | 92.33 | 45.16 | 43.66 |
| full | ADA | -18.96 | 95.18 | 43.55 | 38.03 |
| full | MKT7 | 1490.13 | 79.41 | 49.03 | 52.11 |
| sealed | BTC | -43.74 | 52.97 | 41.03 | 44.44 |
| sealed | ETH | -33.78 | 67.55 | 44.87 | 38.89 |
| sealed | SOL | -52.51 | 74.87 | 43.59 | 33.33 |
| sealed | XRP | -58.50 | 74.35 | 34.62 | 33.33 |
| sealed | BNB | -15.12 | 58.63 | 50.00 | 55.56 |
| sealed | DOGE | -67.86 | 81.20 | 38.46 | 33.33 |
| sealed | ADA | -78.08 | 85.11 | 41.03 | 33.33 |
| sealed | MKT7 | -51.29 | 68.80 | 38.46 | 38.89 |

### 5.4 Equity curve by year — pooled average wallet returns

Returns are annual percentage changes of the equal-weight average of the seven $10,000 wallets (ending equity is the average wallet equity, not a sum of the seven wallets). The sealed block starts 2025-06-09, so its 2025 entry is a partial year; 2026 is full year 2026 through 2026-11-30. `—` means no curve for that year.

| Variant | Full 2021 % | Full 2022 % | Full 2023 % | Full 2024 % | Full 2025 % | Full 2026 % | Full end 2026 $ | Sealed 2025 % | Sealed 2026 % | Sealed end 2026 $ |
|---|---|---|---|---|---|---|---|---|---|---|
| tsmom_monthly_long_only_raw | 0.00 | -4.32 | 39.70 | 11.02 | -19.21 | -8.36 | 10987.89 | 2.61 | -7.33 | 9508.74 |
| tsmom_monthly_long_only_rv1 | 0.00 | -1.21 | 10.60 | 15.03 | -2.39 | -2.74 | 11931.85 | 2.76 | -2.66 | 10002.05 |
| tsmom_monthly_long_only_rv05 | 0.00 | -0.61 | 5.21 | 7.58 | -1.07 | -1.30 | 10984.85 | 1.42 | -1.29 | 10011.14 |
| tsmom_monthly_long_only_atr1 | 0.00 | -0.81 | 6.82 | 7.52 | -1.46 | -1.99 | 11002.20 | 1.05 | -1.97 | 9905.98 |
| tsmom_monthly_long_only_atr05 | 0.00 | -0.40 | 3.36 | 3.80 | -0.68 | -0.98 | 10509.25 | 0.55 | -0.97 | 9957.00 |
| tsmom_monthly_long_short_raw | 0.00 | 13.85 | -61.99 | 6.92 | -16.61 | -15.56 | 3257.62 | 7.87 | 4.21 | 11240.74 |
| tsmom_monthly_long_short_rv1 | 0.00 | 3.65 | -15.76 | 0.78 | -3.23 | -0.57 | 8465.58 | 3.83 | 3.13 | 10707.69 |
| tsmom_monthly_long_short_rv05 | 0.00 | 1.91 | -7.41 | -1.49 | -1.38 | 0.83 | 9243.40 | 1.97 | 1.84 | 10384.01 |
| tsmom_monthly_long_short_atr1 | 0.00 | 5.36 | -10.04 | -5.09 | -2.97 | -1.30 | 8615.41 | 1.99 | 0.52 | 10252.25 |
| tsmom_monthly_long_short_atr05 | 0.00 | 2.69 | -4.81 | -3.45 | -1.30 | -0.14 | 9302.30 | 1.02 | 0.34 | 10136.17 |
| tsmom_weekly_long_only_raw | 0.00 | -12.05 | 48.88 | 63.89 | -6.55 | -6.42 | 18767.19 | 11.00 | -7.96 | 10216.50 |
| tsmom_weekly_long_only_rv1 | 0.00 | -3.34 | 11.31 | 30.87 | 3.52 | -2.99 | 14140.57 | 7.42 | -3.14 | 10404.44 |
| tsmom_weekly_long_only_rv05 | 0.00 | -1.68 | 5.52 | 15.18 | 1.93 | -1.49 | 12000.04 | 3.76 | -1.52 | 10217.50 |
| tsmom_weekly_long_only_atr1 | 0.00 | -2.05 | 6.87 | 15.03 | 3.10 | -2.06 | 12157.86 | 5.42 | -2.15 | 10315.93 |
| tsmom_weekly_long_only_atr05 | 0.00 | -1.02 | 3.38 | 7.47 | 1.59 | -1.03 | 11055.57 | 2.70 | -1.05 | 10162.80 |
| tsmom_weekly_long_short_raw | 0.00 | 11.26 | -12.36 | 46.42 | -5.93 | -10.72 | 11989.73 | 25.16 | -13.56 | 10819.15 |
| tsmom_weekly_long_short_rv1 | 0.00 | 0.83 | -5.44 | 26.06 | 2.94 | -6.60 | 11556.00 | 10.50 | -7.35 | 10237.46 |
| tsmom_weekly_long_short_rv05 | 0.00 | 0.48 | -2.43 | 13.23 | 1.74 | -2.98 | 10958.57 | 5.29 | -3.15 | 10197.79 |
| tsmom_weekly_long_short_atr1 | 0.00 | 1.68 | -4.27 | 13.31 | 3.00 | -6.24 | 10651.20 | 7.54 | -6.43 | 10062.35 |
| tsmom_weekly_long_short_atr05 | 0.00 | 0.88 | -2.01 | 6.72 | 1.62 | -2.97 | 10403.66 | 3.75 | -3.02 | 10062.46 |
| acfr_btc_long | 42.71 | -33.35 | 49.79 | 41.41 | -3.45 | -10.46 | 17419.84 | -9.71 | -10.46 | 8084.26 |
| acfr_btc_long_short | 11.95 | -31.31 | 36.77 | 9.38 | -2.78 | 28.15 | 14333.95 | -4.22 | 28.15 | 12273.76 |
| acfr_each_coin_long | 118.42 | -18.81 | 149.78 | 19.05 | -6.76 | -9.41 | 44540.03 | 6.64 | -17.39 | 8809.57 |
| acfr_each_coin_long_short | -2.80 | -3.36 | 41.68 | 3.52 | -6.05 | 9.53 | 14176.56 | 21.37 | 1.27 | 12290.44 |
| acfr_market_long | 55.05 | -28.41 | 64.74 | 67.93 | 4.53 | -11.21 | 28500.87 | 8.43 | -11.21 | 9626.90 |
| acfr_market_long_short | -24.49 | -15.21 | 20.86 | 36.29 | -9.98 | 9.27 | 10372.77 | 31.60 | 9.27 | 14379.67 |
| risk_btc_slow_12w_long_only_raw | -18.35 | -20.43 | 48.09 | 74.03 | 8.87 | -32.59 | 12288.35 | 4.61 | -32.59 | 7051.78 |
| risk_btc_slow_12w_long_short_raw | -31.62 | 18.94 | -24.19 | 21.84 | 11.13 | -45.16 | 4578.29 | 25.68 | -45.16 | 6892.61 |
| risk_btc_intermediate_4w_long_only_raw | 134.91 | -22.54 | 148.65 | 69.42 | 8.27 | -6.88 | 77284.87 | -0.80 | -6.88 | 9237.36 |
| risk_btc_intermediate_4w_long_short_raw | 187.75 | 26.73 | 121.03 | 13.14 | 7.46 | 4.20 | 102123.16 | 10.24 | 4.20 | 11487.93 |
| risk_btc_fast_1w_long_only_raw | 23.52 | -36.50 | 59.44 | 46.16 | 1.76 | -8.80 | 16962.38 | -9.67 | -8.80 | 8237.43 |
| risk_btc_fast_1w_long_short_raw | -1.78 | -8.88 | -17.22 | -18.14 | -4.31 | -0.84 | 5754.46 | -9.97 | -0.84 | 8927.55 |
| risk_btc_blend_slow_fast_long_only_raw | -32.77 | -9.27 | 14.69 | 24.86 | -12.73 | -8.13 | 7002.77 | -6.30 | -8.13 | 8607.98 |
| risk_btc_blend_slow_fast_long_short_raw | -22.96 | 16.25 | -11.14 | 8.24 | 9.08 | -21.23 | 7401.39 | 9.28 | -21.23 | 8608.13 |
| risk_btc_slow_12w_long_only_rv1 | -5.29 | -7.17 | 10.18 | 35.33 | 6.13 | -23.73 | 10611.60 | 4.40 | -23.73 | 7962.84 |
| risk_btc_slow_12w_long_short_rv1 | -10.96 | 15.08 | -26.60 | 17.43 | 10.62 | -36.25 | 6227.95 | 14.33 | -36.25 | 7288.38 |
| risk_btc_fast_1w_long_only_rv1 | 5.88 | -16.38 | 24.31 | 24.20 | -3.00 | -7.73 | 12234.01 | -6.31 | -7.73 | 8644.62 |
| risk_btc_fast_1w_long_short_rv1 | -1.05 | -2.45 | -6.08 | -3.56 | -9.53 | -7.72 | 7298.98 | -10.24 | -7.72 | 8283.31 |
| risk_each_coin_slow_12w_long_raw | 116.00 | -39.00 | 14.67 | 80.10 | -14.41 | -41.45 | 13636.33 | 8.28 | -36.01 | 6928.56 |
| risk_each_coin_fast_1w_long_raw | 955.62 | -29.31 | 87.51 | 95.45 | -20.38 | -14.63 | 185860.18 | 5.23 | -25.70 | 7818.46 |

### 5.5 Reading Part 3

- **Green weeks/months:** the best sealed green-week share is `tsmom_monthly_long_short_rv05` at 60.26% weeks / 55.56% months, but that variant loses on the full period and does not meet the "profit most weeks" goal over the full period either (40.32% / 38.03%). The Gate-passing weekly long-only variants sit at 34.62% green weeks / 22.22% green months sealed.
- **Drawdown:** worst wallet drawdowns for the Gate passers are 10.08% (ATR 1%) and 5.12% (ATR 0.5%) sealed; raw weekly long-only has 39.90% sealed and 63.94% full. The monthly long+short sealed passer has 15.75% sealed but 70.75% full.
- **Losing streaks:** the Gate-passing weekly long-only variants have a 15-trade losing streak sealed (19 full); trades/month are 11.58 sealed (11.41 full). Expect frequent small losses; average trade is only $10.79 (ATR 1%) or $5.56 (ATR 0.5%) sealed.
- **Yearly:** the sealed 2025 partial year and 2026 are negative for most variants and all buy-and-hold; only the two weekly long-only ATR variants and monthly long+short 0.5% vol finish the sealed block positive among Gate passers. See section 5.4 for every variant.

## 6. Tests and reproducibility

- `tests/test_time_series_momentum.py` covers: (1) no lookahead on the monthly rebalance and lookback window (mutating future bars does not change the Jan 31 signal or the Feb 1 equity; the fill is at the next open; the 30/90/365-day equal-weight signal is 1/3 in a hand-built mixed case); (2) a hand-checked synthetic-candle fixture (monthly AQR trade: 10,000 / 110 units sold at 132 = +$2,000; ACFR expanding rank signals and 5-day hold with hand-computed P&L); (3) volatility scalar edge cases; (4) `node --check docs/backtest-engine.js`.
- The page engine (`docs/backtest-engine.js`) is not involved in this study and was not changed; Python/Node parity is therefore not applicable, but `node --check` passes. The gate is the unchanged `gate_v2.py`.
- Run the study with `python3 tools/time_series_momentum_study.py`; it writes the JSON used for every table. Known full-suite baseline failures are unchanged; see the repository test log.

