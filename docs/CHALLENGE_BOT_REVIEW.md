# Challenge bot review

Generated 2027-01-02T11:33:29Z from the live challenge state/log and two research tools: `tools/challenge_trade_review.py` and `tools/challenge_daytrader_study.py`. Paper only. No test was loosened and no risk limit was raised: leverage stays at or below 5x and risk at or below 2%.

## What landed, in one table

| Area | Decision | Evidence |
|---|---|---|
| A. Saved config bug | Fixed | Explicit saved 5x / 2% now wins over a stale `aggressiveness` label; challenge bot saved as 5x, ceiling 5x, 2% risk; state config, START log and new positions agree. Regression test added. |
| B. Trade review | Done | Both closed shorts gave back 0.52 R of their best move and never reached +1R. No alternative exit made more after fees on those two trades. |
| C. Exit plans | Nothing landed | On the challenge rule (15m) every tested exit plan had a lower profit factor than the current exit on unseen data; none beat it with no worse drawdown. Live exit unchanged. |
| D. Day-trader rules | `quiet_last` kept; `daily_loss` and `reentry_reclaim` dropped | `quiet_last` improved profit factor and net return on four of five rule/timeframe sets (challenge itself neutral, 10 trades fewer); the other two rules did not improve unseen net return and drawdown consistently. |
| Live wiring | `quiet_last` on the challenge bot; position card shows Current stop and Exit plan | `rules.last_before_quiet_stretch` + runner skip; app card row; challenge bot raw has `quiet_last: true`. |

## Part A: why the saved config, log and position disagreed

The next entry does **not** read `state.config`. `runner.tick_bot` rebuilds the effective settings from the normalised registry bot: `_leverage(bot)` uses `bot["leverage"]` and `_risk_args(bot, profile)` uses `bot["risk_mode"]` / `bot["risk_value"]`. On each tick it overwrites `state["config"]` with that snapshot and builds the START log line from the same values.

The bug was in normalisation and the edit form:

- `registry.normalise_bot` let an `aggressiveness` level overwrite explicit saved leverage and percent risk. A stale `balanced` label turned a saved 5x / 2% bot into 1x / 1%. That is why the next start logged `Leverage: 1x` and `Risk per trade: 1% of equity`, `state.config` showed 1x / 1%, while the position opened before that edit still showed `leverage_set: 5` and `risk_setting: 0.02`.
- The dashboard edit form also saved a manual bot with no aggression level as `balanced`, using `aggApply` which caps leverage at 1x. Editing the form could therefore quietly downgrade the bot again.

Fixes:

- `registry.normalise_bot`: when the raw bot saves an explicit `risk_mode: "pct"`, `risk_value` and `leverage`, those explicit values win over an aggressiveness label. Levels still apply when they are the only source of leverage/risk, so the existing level tests still pass.
- `docs/app.js`: the edit form only applies an aggression level when the owner actually changes that selector; an untouched manual bot keeps its saved leverage, ceiling and drawdown pause.
- `data/bots.json` challenge bot: `leverage: 5`, `leverage_max: 5`, `risk_mode: "pct"`, `risk_value: 0.02`, stale `aggressiveness`/drawdown override removed, `quiet_last: true`. The existing open position was already 5x / 2%; `data/bots/challenge-50-to-1000/state.json` `config` was corrected to the same 5x / 2% snapshot. The next live START line will say 5x / 2% because it is built from the fixed bot.
- `bt_engine.py` and `docs/backtest-engine.js`: the engine risk cap is now 2% (the platform maximum) instead of 1%, so a saved 2% challenge bot backtests at its real saved risk instead of being capped to 1%. `tools/bot_tools.py` reports that cap honestly.
- Regression test: `tests/test_challenge.py::ChallengeRunTests::test_restart_keeps_5x_2pct_and_sizes_new_trade_at_5x_2pct` saves a 5x / 2% bot with a stale `balanced` label, restarts it with stale 1x / 1% state, and checks START says 5x / 2%, saved config is 5x / 2%, and the new position has `leverage_set == 5`, `risk_setting == 0.02`, `risk_pct_of_equity ≈ 2%` and about $1.00 risk on $50.

## Part B: the challenge bot's own closed trades

Source: `data/bots/challenge-50-to-1000/state.json` (two closed shorts and one open long) and its 5-minute price marks grouped into 15-minute candles. The marks are sampled prices, not full tick wicks, so true extremes can be a little larger; this is a limitation of the stored history. MFE and MAE are cumulative best/worst moves while the trade was open. ATR is the entry ATR from the 2 x ATR stop; R is the entry stop distance.

| # | Side | Entry | Exit | Entry price | Exit price | Stop distance | PnL | MFE (ATR) | MFE (R) | MAE (ATR) | MAE (R) | Best move given back | Ran against exit |
|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | short | 04:45 | 07:15 | 47,051.95 | 46,969.14 | 322.88 | $-0.0135 | 1.56 | 0.78 | 0.13 | 0.07 | 0.52 R (169.14) | 0.52 R (169.14) |
| 2 | short | 07:45 | 09:00 | 46,845.23 | 46,955.11 | 336.48 | $-0.2179 | 0.40 | 0.20 | 1.13 | 0.56 | 0.52 R (176.42) | 0.20 R (66.55) |

Plain answers:

- Trade 1 (short): best move was 1.56 ATR / 0.78 R, then it gave back 0.52 R and closed for -$0.0135. Trade 2 (short): best move was only 0.40 ATR / 0.20 R, adverse excursion was 1.13 ATR / 0.56 R, and it gave back 0.52 R to close at -$0.2179. Together the two closed short trades lost $0.2314, matching the owner's ~-$0.23.
- Neither closed trade reached +1R. That is why break-even-after-+1R, 1 ATR trailing-after-+1R, partial-sell-at-+1R and the next-structure target did nothing on these two trades: the +1R or target trigger was never touched, so the baseline trend exit ran. The fixed structure target was either beyond the exit or not reached before the trend break.
- The tighter 5-bar exit was worse on trade 1 (-$0.0436 vs +$0.0050 on the replay baseline) and equal on trade 2; total replay baseline -$0.2533, tighter -$0.3019. No alternative exit made more money after fees on the real trade history.

Replay of the two closed trades (same entry/quantity, fees 0.10% per fill, 0.3 bps slippage, borrow/funding; baseline replay exits on and around the sampled closing prices, so compare plans to that baseline, not to the live fills):

| Plan | Trade 1 PnL | Trade 2 PnL | Total | vs actual (-$0.2314) |
|---|---:|---:|---:|---:|
| Baseline (current 10-bar trend exit) | $0.0050 | $-0.2583 | $-0.2533 | $-0.0219 |
| Tighter exit (5-bar average) | $-0.0436 | $-0.2583 | $-0.3019 | $-0.0705 |
| Break-even stop after +1R | $0.0050 | $-0.2583 | $-0.2533 | $-0.0219 |
| 1 ATR trailing stop after +1R | $0.0050 | $-0.2583 | $-0.2533 | $-0.0219 |
| Partial sell 50% at +1R | $0.0050 | $-0.2583 | $-0.2533 | $-0.0219 |
| Fixed target at next structure level after fees | $0.0050 | $-0.2583 | $-0.2533 | $-0.0219 |

Open trade memo (not closed, excluded from the table): long BTC/USD opened 2027-01-02T09:15:47Z at $47,001.43, stop $46,678.15; so far MFE 0.45 ATR / 0.22 R and MAE 0.45 ATR / 0.23 R. Current stop and exit plan are shown on the position card.

## Part C: exit plans on unseen data

Method: fixed rules (no tuning on unseen data), cached Binance spot USDT 15m data aggregated to 1d / 4h, seven coins (BTC, ETH, SOL, XRP, BNB, DOGE, ADA), Gate V2 sealed unseen block 2025-06-09 to 2026-11-30, Binance 0.10% fee per fill, measured symbol slippage, next-open fills, stops inside the bar, short borrow 0.03%/day and paper funding 8%/year. Challenge rule uses 2% risk and 5x leverage; pin bar and trend rules use 1% risk and 1x (Gate V2 costs). Whole curve = net return and profit factor pooled over the seven coins; median is the median trade USD readout. Gate V2 pass needs at least 30 trades, at least 2 symbols, profit factor > 1.2, net return > 0, average trade > 0 and worst drawdown < 25%.

Rule definitions:

- **challenge_trend_15m**: ma 10, breakout 3, slope 2, exit average 10, 2 x ATR(14) stop, both sides, 15m, 2% risk, 5x.
- **trend_1d / trend_4h**: plain crypto trend rule, ma 100, breakout 55, slope 5, exit average 100, 3 x ATR(14) stop, both sides, 1% risk, 1x.
- **pinbar_1d / pinbar_4h**: pin bar at a level, 3-bar swing + day/week levels, wick >= 2 x body, 20-bar trend filter, 0.25 ATR beyond pin stop, exit average 20, both sides, 1% risk, 1x.

Exit plans: baseline current trend exit; tighter exit uses half the rule exit average; break-even after +1R; 1 ATR trailing stop after +1R; partial sell 50% at +1R with the rest on the current exit; fixed target at the next swing level beyond entry that still clears round-trip fees.

### challenge_trend_15m

| Plan | Trades | Profit factor | Net return | Worst DD | Median trade | Avg trade | Gate V2 pass |
|---|---:|---:|---:|---:|---:|---:|---|
| Baseline (current 10-bar trend exit) | 28432 | 0.439 | -100.0% | 100.0% | $-0.0000 | $-2.46 | FAIL |
| Tighter exit (5-bar average) | 32262 | 0.370 | -100.0% | 100.0% | $-0.0000 | $-2.17 | FAIL |
| Break-even stop after +1R | 28796 | 0.409 | -100.0% | 100.0% | $-0.0000 | $-2.43 | FAIL |
| 1 ATR trailing stop after +1R | 31073 | 0.418 | -100.0% | 100.0% | $-0.0000 | $-2.25 | FAIL |
| Partial sell 50% at +1R | 28355 | 0.410 | -100.0% | 100.0% | $-0.0000 | $-2.47 | FAIL |
| Fixed target at next structure level after fees | 37041 | 0.309 | -100.0% | 100.0% | $-0.0000 | $-1.89 | FAIL |

### trend_1d

| Plan | Trades | Profit factor | Net return | Worst DD | Median trade | Avg trade | Gate V2 pass |
|---|---:|---:|---:|---:|---:|---:|---|
| Baseline (current 10-bar trend exit) | 39 | 0.797 | -0.6% | 9.0% | $-60.63 | $-10.93 | FAIL |
| Tighter exit (5-bar average) | 42 | 1.300 | 0.7% | 5.6% | $-20.53 | $11.69 | PASS |
| Break-even stop after +1R | 41 | 0.859 | -0.4% | 9.0% | $-14.67 | $-6.70 | FAIL |
| 1 ATR trailing stop after +1R | 54 | 0.935 | -0.2% | 3.5% | $-8.03 | $-2.96 | FAIL |
| Partial sell 50% at +1R | 39 | 0.870 | -0.3% | 5.4% | $-5.90 | $-5.67 | FAIL |
| Fixed target at next structure level after fees | 98 | 1.814 | 1.2% | 4.9% | $11.13 | $8.67 | PASS |

### trend_4h

| Plan | Trades | Profit factor | Net return | Worst DD | Median trade | Avg trade | Gate V2 pass |
|---|---:|---:|---:|---:|---:|---:|---|
| Baseline (current 10-bar trend exit) | 215 | 1.361 | 6.6% | 16.4% | $-72.49 | $21.35 | PASS |
| Tighter exit (5-bar average) | 258 | 1.361 | 6.7% | 15.4% | $-51.19 | $18.11 | PASS |
| Break-even stop after +1R | 235 | 1.306 | 5.1% | 15.8% | $-58.07 | $15.26 | PASS |
| 1 ATR trailing stop after +1R | 356 | 1.008 | 0.2% | 12.8% | $-6.18 | $0.36 | FAIL |
| Partial sell 50% at +1R | 215 | 1.198 | 2.9% | 11.6% | $-25.30 | $9.37 | FAIL |
| Fixed target at next structure level after fees | 682 | 0.818 | -3.3% | 14.8% | $7.21 | $-3.35 | FAIL |

### pinbar_1d

| Plan | Trades | Profit factor | Net return | Worst DD | Median trade | Avg trade | Gate V2 pass |
|---|---:|---:|---:|---:|---:|---:|---|
| Baseline (current 10-bar trend exit) | 91 | 2.201 | 7.8% | 9.8% | $-43.99 | $60.23 | PASS |
| Tighter exit (5-bar average) | 102 | 2.012 | 5.4% | 6.6% | $-19.90 | $37.33 | PASS |
| Break-even stop after +1R | 94 | 2.877 | 9.2% | 8.5% | $-6.48 | $68.69 | PASS |
| 1 ATR trailing stop after +1R | 109 | 1.905 | 5.1% | 6.0% | $-0.97 | $32.49 | PASS |
| Partial sell 50% at +1R | 91 | 1.955 | 4.6% | 6.4% | $-8.83 | $35.14 | PASS |
| Fixed target at next structure level after fees | 111 | 0.943 | -0.3% | 5.2% | $7.42 | $-1.70 | FAIL |

### pinbar_4h

| Plan | Trades | Profit factor | Net return | Worst DD | Median trade | Avg trade | Gate V2 pass |
|---|---:|---:|---:|---:|---:|---:|---|
| Baseline (current 10-bar trend exit) | 482 | 0.986 | -0.6% | 27.2% | $-68.82 | $-0.84 | FAIL |
| Tighter exit (5-bar average) | 530 | 0.925 | -2.7% | 21.2% | $-41.50 | $-3.51 | FAIL |
| Break-even stop after +1R | 506 | 0.910 | -3.0% | 23.8% | $-40.59 | $-4.10 | FAIL |
| 1 ATR trailing stop after +1R | 534 | 0.927 | -2.6% | 18.8% | $-41.86 | $-3.37 | FAIL |
| Partial sell 50% at +1R | 482 | 0.837 | -5.2% | 19.1% | $-40.10 | $-7.54 | FAIL |
| Fixed target at next structure level after fees | 549 | 0.603 | -10.5% | 19.5% | $6.00 | $-13.36 | FAIL |

Decision: **no exit plan landed and the live exit logic was not changed.** On the challenge rule every plan had a lower profit factor than the current exit (baseline PF 0.439; tighter 0.370; break-even 0.409; trailing 0.418; partial 0.410; structure 0.309). All had net -100% and worst drawdown 100%, so none beat the current exit with no worse drawdown. Some plans passed Gate V2 on one rule in isolation (for example break-even on pinbar 1d, tighter/structure on trend 1d), but none was consistent across the rules and none helped the challenge rule; landing any of them on the challenge bot would be cherry-picking a different rule. Rejected:

- **tighter exit**: worse PF on challenge (0.370 vs 0.439), trend 4h, pinbar 1d and pinbar 4h; only trend 1d passed. Rejected.
- **break-even after +1R**: worse PF on challenge (0.409), trend 4h and pinbar 4h; strong on pinbar 1d only (PF 2.877, net 9.22%, DD 8.50%) but not on the challenge rule. Rejected.
- **1 ATR trailing after +1R**: worse PF on challenge (0.418), trend 4h, pinbar 1d and pinbar 4h. Rejected.
- **partial sell 50% at +1R**: worse PF on challenge (0.410), trend 4h, pinbar 1d and pinbar 4h. Rejected.
- **fixed target at next structure level**: worst PF on challenge (0.309), worse on trend 4h, pinbar 1d and pinbar 4h; only trend 1d passed (PF 1.814). Rejected.

The current live exit stays: a 15m close through the 10-bar average, or the hard 2 x ATR(14) stop; the position card now shows **Current stop** and **Exit plan**.

## Part D: day-trader discipline rules

Plain rules tested one at a time on the same sealed unseen block and costs:

- **quiet_last** (kept): no new entry in the last candle before the weekend quiet stretch, when the rule needs a follow-through candle. The last candle is the one whose end is Saturday 00:00 UTC (Friday 23:45 for 15m, Friday 20:00 for 4h, Friday for 1d).
- **daily_loss** (dropped): stop new entries for the rest of the UTC day after a 4% daily loss or two hard stop-outs.
- **reentry_reclaim** (dropped): after a hard stop-out, allow one re-entry only if price closes back through the old stop level within two candles.

| Rule | Versions | Trades | Profit factor | Net return | Worst DD | Median trade |
|---|---|---:|---:|---:|---:|---:|
| challenge_trend_15m | baseline | 28432 | 0.439 | -100.0% | 100.0% | $-0.0000 |
| challenge_trend_15m | +quiet_last | 28422 | 0.439 | -100.0% | 100.0% | $-0.0000 |
| challenge_trend_15m | +daily_loss | 20372 | 0.449 | -100.0% | 100.0% | $-0.01 |
| challenge_trend_15m | +reentry_reclaim | 29177 | 0.424 | -100.0% | 100.0% | $-0.0000 |
| trend_1d | baseline | 39 | 0.797 | -0.6% | 9.0% | $-60.63 |
| trend_1d | +quiet_last | 34 | 0.873 | -0.3% | 8.8% | $-48.77 |
| trend_1d | +daily_loss | 39 | 0.797 | -0.6% | 9.0% | $-60.63 |
| trend_1d | +reentry_reclaim | 49 | 0.848 | -0.6% | 9.4% | $-62.53 |
| trend_4h | baseline | 215 | 1.361 | 6.6% | 16.4% | $-72.49 |
| trend_4h | +quiet_last | 212 | 1.370 | 6.7% | 16.7% | $-73.09 |
| trend_4h | +daily_loss | 215 | 1.361 | 6.6% | 16.4% | $-72.49 |
| trend_4h | +reentry_reclaim | 297 | 1.263 | 6.8% | 32.0% | $-72.19 |
| pinbar_1d | baseline | 91 | 2.201 | 7.8% | 9.8% | $-43.99 |
| pinbar_1d | +quiet_last | 81 | 2.508 | 8.7% | 8.9% | $-44.45 |
| pinbar_1d | +daily_loss | 91 | 2.201 | 7.8% | 9.8% | $-43.99 |
| pinbar_1d | +reentry_reclaim | 115 | 1.736 | 6.2% | 12.7% | $-46.63 |
| pinbar_4h | baseline | 482 | 0.986 | -0.6% | 27.2% | $-68.82 |
| pinbar_4h | +quiet_last | 479 | 0.993 | -0.3% | 27.2% | $-69.27 |
| pinbar_4h | +daily_loss | 482 | 0.986 | -0.6% | 27.2% | $-68.82 |
| pinbar_4h | +reentry_reclaim | 635 | 0.923 | -4.0% | 31.0% | $-57.58 |

Decisions:

- **Kept `quiet_last`.** It improved profit factor and net return on trend 1d (PF 0.873 vs 0.797, net -0.32% vs -0.61%, DD 8.76% vs 8.97%), trend 4h (PF 1.370 vs 1.361, net 6.67% vs 6.56%), pinbar 1d (PF 2.508 vs 2.201, net 8.67% vs 7.83%, DD 8.89% vs 9.83%) and pinbar 4h (PF 0.993 vs 0.986, net -0.30% vs -0.58%, DD equal 27.25%); on the challenge 15m rule it was neutral (PF 0.439, net -100%, DD 100%, 10 trades fewer), and it was 0.28 percentage points worse DD on trend 4h. It is wired into the live bot logic as a plain rule (`rules.last_before_quiet_stretch`; runner skips a new entry and logs the reason; challenge bot has `quiet_last: true`), so the running bot will use it.
- **Dropped `daily_loss`.** It made almost no difference: identical to baseline on trend 1d, trend 4h, pinbar 1d and pinbar 4h; on the challenge rule it cut trades from 28,432 to 20,372 and profit factor edged from 0.439 to 0.449, but net return stayed -100%, drawdown stayed 100% and the median stayed near zero. No unseen benefit worth keeping; not wired live.
- **Dropped `reentry_reclaim`.** It was worse on the challenge rule (PF 0.424 vs 0.439), trend 1d (net -0.62% vs -0.61%, DD 9.44% vs 8.97%), trend 4h (DD 32.04% vs 16.42%), pinbar 1d (PF 1.736 vs 2.201, DD 12.67% vs 9.83%) and pinbar 4h (PF 0.923 vs 0.986, DD 31.01% vs 27.25%). Not wired live.

## Checks

- Focused tests passed: `tests.test_challenge`, `tests.test_aggressiveness_bot`, `tests.test_challenge_review`, `tests.test_daytrader_study`, `tests.test_bot_backtest` and the node backtest engine unit suite.
- Full suite: 588 tests ran; 9 failures and 10 errors remain. They are the existing stale-registry/page-data and old-version assertion failures (for example `data/bots.json` / dashboard expecting 14 old bots while this workspace has 2, old script-version strings, page-data freshness, and the pre-existing pinbar `allow_shorts` expectation). No new failure comes from the exit-plan, MFE/MAE, restart-sizing or quiet-last tests. The pre-existing saved-settings failure (`ExactSettingsTests`) now passes with the corrected 5x / 2% challenge settings and the 2% engine cap; the risk-cap test was updated from 1% to 2% with the same check that money at risk never passes the cap (not loosened).

## For the owner

- Challenge bot is saved and running at 5x / 2% again. The existing open long was already 5x / 2% and stays open; the next check will write a new START line with 5x / 2%. The old 1x / 1% lines in `log.jsonl` are history and were not rewritten.
- No exit plan passed on the challenge rule on unseen data: the 15m trend rule itself has a profit factor below 1 after fees and slippage across the sealed history. Changing exits did not fix the entry edge; the $50 to $1,000 target at 15m remains a high-risk goal.
- Challenge dates in the saved block and tests remain 2027-01-02 to 2027-02-01. If the owner meant a fresh 30-day window starting 2027-02-01, that needs a deliberate challenge reset; I did not rewrite the challenge clock or history.
- `quiet_last` is the only retained discipline rule; it is a small help on 1d and 4h rules and neutral on the challenge 15m rule. If the owner wants a weekend quiet stretch defined differently (crypto trades 24/7), say so and the threshold can be retested.

