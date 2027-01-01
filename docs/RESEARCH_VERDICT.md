# Research verdict: retest at true venue fees (2027-01-01)

Research only. No live bot, saved settings, or the protected median paper test
bot was changed, and nothing was promoted. Fee audit table and mismatch detail:
[`docs/FEE_AUDIT.md`](FEE_AUDIT.md).

## What was retested

Harness: `tools/fee_retest.py` (long only, 1% risk per trade, $10,000 start,
next-candle-open fills plus measured slippage: BTC 0.30, ETH 0.75, XRP 1.55,
SOL 1.32 bps, others 1.55 bps). Data and true venue fee:

- Binance spot USDT 15m (maker 0.10% / taker 0.10%): ADA, AVAX, BCH, DOGE, DOT,
  LINK, LTC, SOL.
- Coinbase Exchange 1d (maker 0.40% / taker 0.60%): BTC, ETH.

Skipped: BTC/ETH/XRP 4h (missing bars), XRP 1d (1 missing bar), BTC/ETH/XRP 15m
and 1h (zero-volume bars), all stock and forex files (zero volume), page JSON
files (no volume). No data was filled or guessed.

Blocks: 1d tune 2016-06-01..2022-12-31, prove 2023-01-01..2025-06-30, sealed
2025-07-01..2026-12-29; 15m files start 2023-12-01: tune 2023-12-01..2024-12-31,
prove 2025-01-01..2025-12-31, sealed 2026-01-01..2026-12-29.

Rules:
- **Trend (1d)**: close above its 50-bar average, above the prior 20-bar high,
  and the 50-bar average is rising versus 5 bars ago; exit below the 20-bar
  average or a stop at 1.5 x ATR(14).
- **Day (15m)**: the same entry plus higher-timeframe agreement (last closed 4h
  close above its 50-bar 4h average); exit at the UTC day close, below the
  20-bar average, or a stop at 1.5 x ATR(14).

## Medians per family (win rate / money per trade after fees)

| Family and case | Tune | Prove | Sealed |
| --- | --- | --- | --- |
| Trend 1d, baseline taker (true Coinbase fee) | 42.3% / +$190.27 | 52.5% / +$123.94 | 43.8% / +$17.95 |
| Trend 1d, maker-only entry | 42.3% / +$195.33 | 55.8% / +$128.28 | 43.8% / +$22.26 |
| Day 15m, baseline taker (true Binance fee) | 27.1% / −$12.15 | 28.3% / −$14.86 | 24.1% / −$15.32 |
| Day 15m, maker-only entry | 26.8% / −$13.68 | 27.4% / −$16.13 | 24.2% / −$15.52 |

## Taker versus maker-only entry

Maker-only means a limit at the signal candle close, no price improvement, fill
only if a later bar in the next 1..3 bars trades through it; otherwise cancel and
skip. Entry fee is the maker fee, exit fee is the taker fee, slippage is charged
on both fills.

- Trend 1d: 71 filled / 0 skipped in tune, 27 / 0 in prove, 14 / 0 in sealed
  (summed over both coins). Maker entry adds about $4-5 per trade and slightly
  helps prove/sealed win rate; tune win rate is unchanged. It is a real small
  cost gain, not an edge by itself.
- Day 15m: 2,677 filled / 22 skipped in tune, 2,159 / 26 in prove, 1,755 / 10
  in sealed (all 8 coins). Maker entry does not turn the loss positive.

## Lever check at true fees

A lever qualifies only when median win rate rises AND median money per trade is
at or above baseline AND drawdown is 25% or less, on BOTH tune and prove.

- Trend 1d: two-candle confirmation raises win rate and money in tune (51.2%,
  +$239.40 vs 42.3%, +$190.27) but prove win rate is lower than baseline (50.0%
  vs 52.5%) - fails. Take profit 1.0x lifts win rate to 56.0%/60.4% but money
  per trade is negative in every block (−$5.57, −$3.79, −$21.87) - fails.
  Stop 1.0x ATR raises money per trade but lowers win rate - fails. Volume gate,
  trailing, time exits, cooldowns and the higher-timeframe filter (no trades on
  1d) fail on tune or prove. **No lever qualifies.**
- Day 15m: every lever loses money after fees in every block. Take profit 1.0x
  lifts win rate to 47.1%/46.8%/48.2% while money per trade stays negative
  (−$11.19, −$12.79, −$13.70) and drawdown rises to 52-66% - a clear fake win
  rate. **No lever qualifies.**

## Old wrong fee versus true fee (like for like)

The mismatch was on the Binance-sourced 15m files, which the earlier research
charged Coinbase 0.60% taker:

| Day 15m medians | Tune | Prove | Sealed |
| --- | --- | --- | --- |
| Old wrong fee (Coinbase 0.60%) | 14.6% / −$28.82 | 14.1% / −$34.65 | 10.3% / −$42.06 |
| True fee (Binance 0.10%) | 27.1% / −$12.15 | 28.3% / −$14.86 | 24.1% / −$15.32 |

The fee error roughly doubled the loss per trade and cut win rate by about 13
points. The true fee removes that error, but the day rule still loses money in
every block. The 1d Coinbase series did not have this mismatch (same fee before
and after); its trend baseline stays positive after true fees.

## Verdict

- **Trend 1d at true Coinbase fee: KEEP as the baseline, no added lever.** It
  is positive after fees on tune, prove and sealed with drawdown under 25%, but
  no lever passed tune and prove, and the sample is small (BTC/ETH only, 7-13
  trades per block). The 4h trend family was skipped for missing bars.
- **Day 15m at true Binance fee: REJECT.** The true fee helps a lot versus the
  wrong fee, but the rule still loses money after fees in every block with
  drawdown above 25%.
- No lever reached a plateau on tune and prove, so the sealed block was read once
  for this report table only and the five robustness tests were not run.

What this means: on these rules, the wall is the edge, not the fees. Honest fees
fix a real accounting error, but they do not create a profitable day rule.

## Limits

- 15m history starts December 2023, so its blocks are short.
- Skipped series with gaps or zero-volume bars: 4h BTC/ETH/XRP, XRP 1d,
  BTC/ETH/XRP 15m and 1h, stocks and forex. Only 8 altcoin 15m files and BTC/ETH
  1d were tested.
- Long only; no short rules, no order book, no funding for spot.
- The day rule here is a simple documented version (15m entry with 4h trend
  agreement and day-end exit), not the full leveraged day rule in
  `research/core.js`.
- Maker-only fills use the conservative rule that slippage is charged on entry
  and exit; a real maker fill at the limit with no slippage would be slightly
  better.
