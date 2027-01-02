# Challenge rule choice: BTC/USD alone at 5x and 2% risk

Generated 2027-01-02 from `tools/challenge_rule_choice.py` and `data/challenge_rule_choice_20270102.json`. Paper only. This replaces the 15m trend entry rule in `docs/CHALLENGE_BOT_REVIEW.md`, which lost 100% on the sealed unseen history (profit factor 0.439 over 28,432 trades across seven coins).

## Test setup

- **Symbol:** BTC/USD alone, Binance spot USDT 15m data aggregated to 4h and 1d.
- **Sizing:** 5x leverage (ceiling 5x), 2% risk per trade, $10,000 research wallet per run (then scaled to $50 for the challenge maths).
- **Block:** Gate V2 sealed unseen block, 2025-06-09 to 2026-11-30 (about 17.6 months).
- **Costs:** Binance 0.10% taker per fill, measured BTC slippage 0.30 bps per fill, next-open fills, stops inside the bar, gap through stop at open, short borrow 0.03%/day and paper funding 8%/year. Shorts are on.
- **Exits:** plain trend exit for the trend rules; break-even stop after +1R (fee-covering price) for the pin bar rules, as the review showed.
- No parameter was tuned on the sealed block. The four sets are the fixed rules from the review.

## Comparison on BTC/USD alone at 5x / 2%

| Rule and timeframe | Exit | Trades | Profit factor | Net return | Worst drawdown | Longest losing streak | Average win | Average loss | Win/loss ratio | Trades per month | Gate V2 on BTC alone* | Strict Gate V2** |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| **trend 4h** | plain trend | 35 | **1.025** | **+1.10%** | **20.57%** | 8 | $507.51 | -$171.43 | 2.96 | 1.97 | FAIL (PF below 1.2) | FAIL (1 symbol) |
| trend 1d | plain trend | 5 | 0.518 | -3.48% | 7.41% | 2 | $186.77 | -$240.48 | 0.78 | 0.28 | FAIL (trades, PF, net, avg) | FAIL |
| pin bar 4h | break-even after +1R | 74 | 0.664 | -20.11% | 42.97% | 20 | $567.84 | -$89.34 | 6.36 | 4.17 | FAIL (PF, net, avg, DD) | FAIL |
| pin bar 1d | break-even after +1R | 16 | 0.163 | -11.97% | 14.46% | 13 | $77.69 | -$109.99 | 0.71 | 0.90 | FAIL (trades, PF, net, avg) | FAIL |

\* Same Gate V2 performance thresholds (at least 30 trades, profit factor above 1.2, net return above 0, average trade above 0, worst drawdown under 25%), judging BTC alone. Gate V2 itself also needs 2 symbols, so no single-symbol set can pass strict Gate V2.

\** Literal Gate V2 including the two-symbol condition.

The plain pin bar exits are also shown for completeness in the JSON: pin bar 4h plain 68 trades, PF 0.958, net -3.78%, DD 44.86%, streak 17; pin bar 1d plain 15 trades, PF 0.115, net -13.94%, DD 16.25%, streak 13. Both are worse than the break-even versions on profit factor, net and drawdown. The 1d trend rule has only 5 BTC trades, so it is not a usable sample.

## Honest result: none of the four passes on BTC alone

The seven-coin result did not carry to BTC/USD alone. The review's passing trend 4h (pooled PF 1.361, net +6.56%, DD 16.42%) and pin bar 1d (pooled break-even PF 2.877, net +9.22%) both fail on BTC alone at 5x / 2%. The pin bar results were carried by the other coins; BTC alone had a long losing streak and low win rate. The plain 15m rule is far worse still (PF 0.439, 100% loss), so doing nothing is not a safe option.

No set meets strict Gate V2 on BTC alone (one symbol cannot meet the two-symbol condition). No set meets the stated fallback of profit factor above 1.2 and drawdown below 25% either: trend 4h comes closest with profit factor 1.025, net +1.10% and drawdown 20.57%, but its profit factor is below 1.2.

## Choice: trend 4h with the plain trend exit

I chose **trend 4h** because it is the only one of the four with a positive whole-curve result and a drawdown under 25% at 5x / 2% on BTC alone: 35 trades, PF 1.025, net +1.10%, DD 20.57%, average win $507.51 against average loss $171.43. It replaces a rule with PF 0.439 and 100% loss. It is not a Gate V2 pass and it does not meet the PF above 1.2 fallback; it is the least-bad tested option, and the kill rule limits further damage. The owner must decide whether to keep the challenge on this rule or stop it.

Rejected:
- **trend 1d:** only 5 BTC trades in the sealed block and it lost (-3.48%, PF 0.518).
- **pin bar 4h, break-even after +1R:** lost 20.11%, PF 0.664, DD 42.97% and 20 losses in a row.
- **pin bar 1d, break-even after +1R:** only 16 BTC trades and it lost 11.97%, PF 0.163, 13 losses in a row.
- **All other exit plans from the review:** they did not beat the plain trend exit on unseen data for trend 4h across the seven coins; no exit plan passed on the challenge rule. No plan has been added to the live challenge bot.

## What $50 over 30 days does with the chosen rule

Real unseen average trade on the $10,000 study wallet: **$3.15** per trade. Real trade count: **1.97 trades per month** (35 trades in 17.6 months).

- Average trade scaled to $50: $3.15 x ($50 / $10,000) = **$0.0158 per trade**.
- 30-day profit: 1.97 x $0.0158 = **about $0.03**.
- Simple maths: $50 + $0.03 = **$50.03** after 30 days.
- Compounded at the same average trade: about **$50.12** after 30 days.

The target is $1,000, a gain of $950 (1,900%). The chosen rule makes about **$0.03 to $0.12 in 30 days on $50**, which is not close. **At 5x and 2% risk, no tested rule that passes Gate V2 on BTC alone reaches $50 to $1,000 in 30 days.** The target cannot be reached by any of these rules without raising leverage, risk or both, and I did not raise either.

## Live change

- Bot id `challenge-50-to-1000` keeps its $50 start, 5x / 5x ceiling, 2% risk, shorting, challenge clock (2027-01-02 to 2027-02-01), equity and trade history. It is switched to BTC/USD 4h trend: ma 100, breakout 55, slope 5, exit average 100, 3 x ATR(14) stop, plain trend exit, Binance fees and measured slippage.
- The open BTC/USD long was opened under the 15m rule. It is tagged with its 15m exit rule (10-bar average on 15m candles, fixed stop) and closes under that rule. The 4h rule takes the next entry after it closes.
- A hard kill rule was added: if the bot's equity falls 20% below its $50 starting equity (to $40 or less), it stops taking new entries. Open positions keep their stop and exit rules so they can close cleanly. The dashboard shows the reason.
- The Strategy page picker already offers Trend breakout (`trend-breakout`), the rule used here. Its Gate V2 card in `docs/data/strategies.json` now shows the BTC/USD 4h, 5x / 2% result: FAIL on BTC alone (35 trades, PF 1.025, net +1.10%, DD 20.57%, 8-loss streak, 1.97 trades/month).

## $50 in 30 days compared with the target

| Rule | Unseen PF | Average trade on $50 | Trades/month | 30-day equity | vs $1,000 target |
|---|---:|---:|---:|---:|---|
| chosen trend 4h | 1.025 | $0.016 | 1.97 | about $50.03 (simple) / $50.12 (compounded) | short by about $950 |
| target | - | - | - | $1,000 | - |

This is a paper challenge and no promise is made that these historical numbers repeat.

## Checks

- Focused tests for the new 4h rule in the live runner, its 5x / 2% size, its 3 x ATR(14) stop, its exit on a close below the 100-bar average, the old 15m position exit snapshot, and the 20% kill rule all pass: `tests/test_challenge_rule_choice.py` (7 tests), `tests/test_challenge.py`, `tests/test_bot_backtest.py`, `tests/test_strategy_library.py` and the volume runner test.
- Full suite: 595 tests ran; 9 failures and 10 errors remain. They are the same pre-existing stale-registry/page-data and old-version failures as before this change (old bot list expectations, committed page data, old script versions, node send-to-bot old fixtures, pre-existing pinbar `allow_shorts` expectation). No new failure comes from this rule choice, the position exit snapshot or the kill rule.
- I did not view the rendered dashboard in a browser. The kill-rule text and banner are covered by unit tests and the dashboard snapshot fields.
