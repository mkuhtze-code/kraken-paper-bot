# Strategy review (December 2026): what lost, what changed, what the data says

Plain-English summary for the owner. Everything here was tested with the same
costs as the live paper bot: **0.40% taker fee plus 0.05% slippage on every
fill**. Paper only. Past results are not a forecast.

## Bottom line first

- The old rules lost **-23.65%** in 2026 because they traded too often in a
  falling market, with a stop so tight that normal 4-hour noise hit it.
- The new rules (**v2**) trade about half as often, use a **5% hard stop**
  instead of 2%, and use a slower **100-bar** trend filter.
- On 9 years of development data the new rules returned **+750%** with a
  **18.9% max drawdown**, against **+772%** and **32.4%** for the old rules.
- On the **held-out** 18 months (July 2025 to December 2026) the new rules
  returned **+0.83%** with a **12.8% max drawdown**. The old rules lost
  **-21.52%**; buy-and-hold lost **-45.79%**.
- **Honest verdict: the edge is thin.** The new rules clearly beat the old
  rules and beat holding in the falling test period, but +0.83% in 18 months
  is close to cash, and the profit factor on the held-out part is 1.06.
  I would not call this proven. I would call it "less bad, and worth watching
  on paper".

## 1. Why the first backtest lost (2026, Kraken data, old rules)

From the 34 closed trades in the first backtest (`data/backtest/results_kraken_2026_v1.json`):

| What happened | Number |
| --- | --- |
| Trades | 34 (about 2.8 per month) |
| Winners / losers | 2 wins (+$219 in total), 32 losses |
| Stopped out by the 2% stop | **26 of 34** (average loss -$88.35, total -$2,297) |
| Wins from the trend-break exit | both wins; the other 6 trend-break exits lost |
| Fees paid | **$840.18 = 8.4% of the starting $10,000** (about $24.71 per trade) |
| Result before fees | -$1,524 |
| Result after fees | -$2,365 (-23.65%) |
| Median time in a trade | **5 candles = 20 hours** |
| Closed within 4 candles (16 hours) | 15 of 34 |
| Median best move in favour | **+1.43%** (before the trade closed) |
| Trades that were up more than 1% at some point | 21 of 34; **19 of those still lost** |
| Entry price vs previous 20-candle high | +1.01% on median (entries were not late) |
| Buy-and-hold, same dates | BTC -44.75%, ETH -47.56% |

Four causes, in order of size:

1. **Too many trades in a falling year.** 2026 was a down year for both coins.
   A long-only trend rule gets "whipsawed": it buys small rallies that fail,
   about three times a month.
2. **The 2% stop sat inside normal noise.** Crypto moves 1–2% in hours. The
   median trade was stopped within 20 hours, and 19 trades that were first up
   more than 1% ended as losses. A 2% stop on 4-hour candles is close to a
   coin toss.
3. **Fee drag.** A round trip costs about 0.9% (0.40% + 0.40% fees plus two
   slips). The average trade never made 1%. Fees alone ate 8.4% of the account.
4. **Little to work with.** With both coins down 45–48%, a long-only rule could
   only make money in the few strong bounces. Cash was a perfectly good
   position for most of the year.

## 2. More data, so the test covers rising and falling years

Kraken's public candle endpoint only returns the last 720 candles (120 days at
4h), and Kraken's full archive is a 7.3 GB download. So the research data now
comes from **Coinbase Exchange public candles** (no key needed), which page back
to 2015:

- Source: `GET https://api.exchange.coinbase.com/products/{BTC-USD,ETH-USD}/candles`,
  1-hour candles, 300 per request, fetched forward by `tools/fetch_history.py`.
- Resampled in this repo to **4-hour** and **daily** UTC candles.
- Range used: **2016-06-01 to 2026-12-29 UTC** (both pairs start on the same
  date because ETH-USD has no Coinbase data before May 2016).
- Size: 23,172 4h candles (BTC), 23,176 (ETH); 3,863 daily candles each;
  5 and 4 missing 4h candles in the whole series.
- **Different venue:** these are Coinbase prices, not Kraken prices. Both are
  USD spot markets and track closely, but they are not identical. The live bot
  still reads Kraken. The first 2026 backtest was on Kraken data; the numbers
  in this review are on Coinbase data.
- The summary of the older 2026 Kraken results is kept as
  `data/backtest/results_kraken_2026_v1.json` for reference.

**Split, fixed before testing:**

- **Development part (used to choose):** 2016-06-01 to 2025-06-30 (9 years,
  includes the 2017 mania, the 2018 and 2022 bear markets, and the 2020 crash).
- **Held-out part (final test):** 2025-07-01 to 2026-12-29 (18 months, a down
  period: BTC -54.61%, ETH -36.97%).

Full honesty note: I saw the 2026 result before this review (it was the first
backtest), so the held-out part is not 100% blind to me. I did not look at the
held-out numbers for any new rule variant until after the choice was made, and
the choice rule below was written down before that run.

## 3. Variants tested (one idea at a time, then combined)

12 variants in total: 10 rule variants plus 2 simple benchmarks. Each rule
variant changes one idea and uses 3–6 parameters; there was no grid search.
All results come from `python3 tools/research.py both` (saved in
`data/backtest/research_results.json`).

Columns: trades, win rate, total return, maximum drawdown (peak-to-trough fall
of the account), fees paid, profit factor (gross profit / gross loss; above 1
means it made money).

| Variant | What it changes | DEV trades | DEV win % | DEV return % | DEV max DD % | DEV fees $ | DEV PF | HOLDOUT trades | HOLDOUT win % | HOLDOUT return % | HOLDOUT max DD % | HOLDOUT fees $ | HOLDOUT PF |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v0_baseline` | Old rules (v1): 50-bar avg, 20-bar high, 2% stop, exit below 50-bar avg | 497 | 22.5 | +771.97 | 32.43 | 89,490 | 1.32 | 76 | 18.4 | -21.52 | 37.33 | 2,026 | 0.60 |
| `v1_wide_stop_5pct` | Old entry, 5% fixed stop | 391 | 32.0 | +310.98 | 21.24 | 17,754 | 1.47 | 64 | 23.4 | -8.87 | 16.78 | 867 | 0.66 |
| `v2_trailing_8pct` | 5% initial stop + 8% trailing stop from highest close | 442 | 33.3 | +127.12 | 24.09 | 12,810 | 1.28 | 65 | 24.6 | -9.53 | 17.38 | 876 | 0.65 |
| `v3_wide_stop_10pct` | 10% disaster stop; trend-break exit (50-bar) does the work | 373 | 34.3 | +146.16 | 11.54 | 5,890 | 1.64 | 63 | 23.8 | -4.46 | 9.77 | 465 | 0.68 |
| `v4_slow_filter` | **100-bar avg, 55-bar high, 5% stop, exit below 100-bar avg** | 197 | 36.5 | +750.11 | 18.91 | 15,549 | 2.15 | 30 | 36.7 | +0.83 | 12.78 | 423 | 1.06 |
| `v5_atr_stop_3x` | Old entry, stop at 3 x ATR(14), size follows the stop | 380 | 32.9 | +393.29 | 17.51 | 20,035 | 1.58 | 65 | 23.1 | -9.87 | 19.41 | 1,112 | 0.68 |
| `v6_daily200_regime` | Old entry + trade only while daily close is above its 200-day avg | 263 | 31.2 | +229.41 | 15.16 | 10,276 | 1.59 | 24 | 41.7 | +5.81 | 4.65 | 352 | 1.78 |
| `v7_combined` | Slow filter + daily 200 regime + 3 x ATR stop + 100-bar exit | 136 | 36.0 | +471.92 | 17.39 | 8,023 | 2.48 | 14 | 42.9 | +6.04 | 8.15 | 249 | 1.95 |
| `v8_slow_regime` | Slow filter + daily 200 regime + 5% stop + 100-bar exit | 146 | 33.6 | +489.91 | 18.91 | 9,176 | 2.25 | 14 | 42.9 | +6.01 | 7.14 | 205 | 2.11 |
| `v9_daily_candles` | Daily candles: 50-day avg, 20-day high, 3 x ATR stop, exit below 50-day | 58 | 51.7 | +201.50 | 80.67 | 857 | 6.38 | 9 | 55.6 | +4.21 | 5.98 | 81 | 2.31 |
| `b1_hold_btc_above_200d` | Benchmark: hold BTC while its daily close is above the 200-day avg | 32 | n/a | +5932.91 | 71.58 | 79,568 | n/a | 5 | n/a | -6.09 | 22.01 | 386 | n/a |
| `b2_hold_both_above_200d` | Benchmark: same rule on BTC and ETH, half the money each | 56 | n/a | +29257.21 | 77.79 | 223,602 | n/a | 11 | n/a | -0.99 | 33.53 | 462 | n/a |

Reference for the same dates (fees and slippage once):

| | DEV 2016-06 .. 2025-06 | HOLDOUT 2025-07 .. 2026-12 |
| --- | --- | --- |
| Buy and hold BTC | +19,893% | -54.61% |
| Buy and hold ETH | +17,313% | -36.97% |
| Buy and hold average (half each) | +18,603% | -45.79% |

What the table says:

- **A wider stop helps a lot** (v1 vs v0): fees fall from $89k to $18k, drawdown
  from 32% to 21%, and the holdout loss shrinks from -21.5% to -8.9%. A 2% stop
  was the main bug.
- **A trailing stop did not help** (v2): it cut winners short.
- **Fewer, slower trades help** (v4): about 2.5x fewer trades than v0, similar
  dev return, 42% less drawdown, much lower fees, and it is the only old-style
  rule that did not lose in the held-out part.
- **Volatility-sized stops** (v5) and a **daily 200-average regime filter** (v6)
  improve on v0, but on their own they still lose on holdout.
- **The daily-candle variant** (v9) looks great on win rate and profit factor,
  but its dev drawdown is 81%: too few trades, too much riding on a few big
  moves. It does not fit a 1%-risk paper account.
- **The simple benchmark is not a free lunch.** "Hold while above the 200-day
  average" made 6,000–29,000% in dev with 72–78% drawdowns (it goes all-in and
  rides every crash) and still lost 1–6% on holdout. It has far more return but
  far more risk than this bot's rules allow (1% risk per trade, 25% drawdown
  kill switch). It is not comparable, and it is not what a conservative paper
  account should run.

## 4. What I chose, and why

**Selection rule, written before the held-out run:** among the rule variants
with at least 100 development trades and a development max drawdown of 25% or
less, take the highest development total return. (100 trades and 25% drawdown
are the bot's own limits: about 1 trade a month, and the kill-switch level.)

The only variant that tops the table under that rule is **`v4_slow_filter`**:
100-bar average, 55-bar high, 5% hard stop, exit on a close below the 100-bar
average, risk 1% per trade. It is simple (four numbers, same structure as the
old rules), so it is what the bot now runs.

Other variants did a little better on the held-out part (v6 +5.8%, v7 +6.0%,
v8 +6.0%). I did **not** switch to them: they looked worse on the data used to
choose (dev), and picking a rule because it won on the test part is exactly the
curve fitting this review is meant to avoid. Keep that in mind: several
variants "beat" the chosen one on holdout by about 5 points over 18 months.
That is how thin the differences are.

## 5. Held-out result of the chosen rules (final test)

Held-out period: 2025-07-01 to 2026-12-29 (18 months).

| | Old rules (v1) | **New rules (v2)** | Buy and hold (half BTC, half ETH) | Hold BTC above 200d |
| --- | ---: | ---: | ---: | ---: |
| Trades | 76 | 30 | 1 | 5 |
| Win rate | 18.4% | 36.7% | n/a | n/a |
| Total return | -21.52% | **+0.83%** | -45.79% | -6.09% |
| Max drawdown | 37.33% | **12.78%** | about -47% | 22.01% |
| Fees paid | $2,026 | **$423** | once | $386 |
| Profit factor | 0.60 | 1.06 | n/a | n/a |

Full range 2016-06-01 to 2026-12-29 (dev + holdout, for reference only):
227 trades, 36.6% win rate, **+754.75%** (22.5% a year), max drawdown
**18.91%**, fees $19,137, profit factor 1.96, in the market 32% of the time.
Buy-and-hold average over the same dates was +10,016%, with drawdowns above 70%.

Read the held-out result as: in a bad 18 months the new rules kept the account
flat to slightly up while the coins halved. That is a real improvement over the
old rules, but it is not evidence of a strong edge.

## 6. What changed in the bot

- `strategy.py`: rules v2 as above. The 1% risk cap, the hard stop and both
  kill switches are unchanged.
- `config.py`: `RULES_VERSION = 2`, `RULES_NAME`.
- `backtest.py`: now uses the same simulator as `tools/research.py` and the
  Coinbase data. `python3 backtest.py` runs the full range;
  `python3 backtest.py --split` runs dev and holdout separately. The 25%
  drawdown kill switch is not simulated in the backtest (it needs an owner
  reset and would stop a 10-year test for good); live it still applies.
- `tools/research.py`: the variant harness. `tools/fetch_history.py`: now
  downloads Coinbase history.
- Tests: 56 (strategy, ledger, runner, Kraken client, backtest rules sync,
  and a test that an old-rules account is archived and reset).
- **Paper account handling (what really happened on main):** the live account
  was flat at $10,000 (cash only, no open position, no closed trades) and its
  state file had no rules-version field, so the first v2 check
  (2026-12-29 09:09 UTC) stamped it as rules version 2 and carried on with the
  same $10,000. Nothing had to be closed or reset. For any account that does
  carry an older rules version (for example one holding a position), the code
  copies it to `data/archive/state_rules_v<old>_to_v<new>_<timestamp>.json`,
  logs a `RESET` line and starts a fresh $10,000 paper account, so an old-rule
  position is never managed by rules it was not opened with. Old log lines
  stay in `data/log.jsonl`.
- Dashboard: unchanged layout; a footer line now says which rules and stop are
  active, and the market check chips use the 100-bar / 55-bar numbers.

## 7. What would still make it fail

- **Another long chop or slow bear market.** The rule is still long only. In a
  falling market it will sit in cash and make nothing, or take small losses.
  The held-out profit factor of 1.06 means a handful of trades decide the year.
- **Fees.** At 0.40% taker per fill a round trip costs about 0.9%. With 30
  trades in 18 months that was $423 (4.2% of the starting account). If the
  account grows or trade frequency rises, fees rise too.
- **A handful of trades.** 30 trades on holdout (14–24 for the regime-filtered
  variants) is a small sample. One or two big winners can flip the result.
- **Slippage and gaps.** Real fills can be worse than 0.05% slippage, above all
  in crashes; a stop that gaps through fills lower than the stop price.
- **Coinbase vs Kraken prices.** Small price differences between venues change
  fills a little; the holdout edge (+0.83%) is smaller than that noise.
- **The test is not fully blind.** I had seen 2026 before the review.
- **The rule can be flattered by 2017–2021.** That bull run (and the 2017
  mania in particular) dominates the 9-year development return. The last 18
  months are the more realistic guide to the future.

## 8. Bottom line for the owner

The new rules are better than the old ones and simpler to live with: fewer
trades, much smaller drawdowns, far less in fees, and in the held-out falling
market they roughly broke even instead of losing a fifth of the account. But
**I do not think this has a proven edge**. It is a disciplined way to stay
mostly in cash and catch part of a strong up-trend when one comes. Watch it on
paper for several more months before trusting it with anything real.
