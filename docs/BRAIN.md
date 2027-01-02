# Brain engine, step 1 (deterministic, paper only)

Date: 2027-01-02. Built by `brain.py` and run from `runner.py` in **shadow mode only**.

The owner asked for a deterministic background brain that behaves like the best day traders rolled into one. This is step 1. It uses only plain numbers, closed candles, stored prices and passed-in time. It has **no live AI, no LLM, no randomness and no network calls in the decision loop**. Same inputs always give the same decision.

**Shadow mode rule:** the brain writes down what it would do and changes no live bot, no state, no config, no position, no trade and no existing log. In shadow the existing tick, positions, trades, config and bot log are byte-identical to the tick with the brain switched off. The only new write is `data/bots/<id>/brain_log.jsonl`.

## What is built now and what comes later

| Part | Status |
|---|---|
| 1. GUARD | **Built now in shadow mode** (writes would-pause / would-block-entry decisions) |
| 2. TRADE MANAGER | **Built now in shadow mode** (writes would-move-stop / would-manage decisions; only evidence-backed rules are allowed) |
| 3. MARKET STATE | **Later** (exact proposed rules below, not built, no threshold active) |
| 4. ALLOCATOR | **Later** (exact proposed rules below, not built) |
| 5. NIGHTLY REVIEW | **Later** (exact proposed rules below, not built) |
| 6. DECISION LOG | **Built now** (`data/bots/<id>/brain_log.jsonl` + dashboard card) |

Mode flag: `brain.mode` is `off`, `shadow` or `on`. **Default is `shadow` for every bot.** `off` writes no brain log and makes no decisions. `shadow` evaluates and writes decisions only. `on` is reserved for a later step after each rule passes Gate V2 on unseen data; no bot uses `on` in this job, and the code never changes live trades in this step.

Every rule must pass Gate V2 on the sealed unseen block before it is allowed to act. Gate V2 (`gate_v2.py`) needs: at least 30 pooled trades, at least 2 symbols with trades, profit factor above 1.2, net return above 0 after fees and slippage, average trade above $0, and worst single-wallet drawdown under 25%. No gate is loosened. Fees and slippage are always in. Leverage and risk are unchanged (challenge stays 5x / 2%, pinbar stays 1x / 1%).

## 1. GUARD (built now, shadow only)

The guard checks each bot's own state on every tick. It never edits state or config in shadow. A triggered guard records `would_do: "PAUSE_NEW_ENTRIES"`; if the same tick also has a new entry signal or fill, it also records `would_do: "BLOCK_ENTRY"` with the entry numbers.

Exact definitions and thresholds:

1. **Daily loss cap**
   - `baseline_equity` = the last equity-curve value before today's UTC date, or the bot's starting balance if there is none.
   - `loss_pct = max(0, baseline_equity - current_equity) / baseline_equity`.
   - Trigger when `loss_pct >= daily_loss_pct`. Border: 4.00% triggers at a 4.00% cap; 3.9999% does not.
   - **Resume:** at 00:00 UTC next day. The daily baseline resets then.
   - Reason numbers saved: day, baseline equity, current equity, loss in dollars, loss percent, cap.
2. **Losing streak**
   - Count consecutive closed trades whose `pnl < 0` (a break-even or winning trade resets the count). `pnl == 0` is not a loss.
   - Trigger when `streak >= losing_streak` **and** the last loss closed on today's UTC date. Border: 2 losses trigger at a cap of 2; 1 does not.
   - **Resume:** at 00:00 UTC next day (the streak is not carried into a new UTC day). A win also resets it.
   - Reason numbers saved: streak, threshold, day, last loss date.
3. **Drawdown from equity high**
   - `peak_equity` = highest of saved peak, starting balance and all equity-curve points.
   - `drawdown_pct = max(0, (peak_equity - current_equity) / peak_equity)`.
   - Trigger when `drawdown_pct >= drawdown_pct`. Border: 10.00% triggers at a 10% cap; 9.99% does not.
   - **Resume:** when drawdown falls to `resume_drawdown_pct` or less (default 5%, half the pause level). If the bot has no open trade and cannot recover, it stays paused until the owner restarts it.
   - Reason numbers saved: peak equity, current equity, drawdown percent, pause threshold, resume threshold.
4. **Outside allowed hours**
   - `allowed_hours_utc` is `HH:MM-HH:MM` in UTC; start is inclusive, end is exclusive, `24:00` means the end of the day. Example `09:30-16:00`: 09:29 is blocked, 09:30 allowed, 15:59 allowed, 16:00 blocked. `00:00-24:00` is all day and never blocks.
   - Trigger when minute-of-day is outside the window.
   - **Resume:** at the start minute of the next allowed window.
   - Reason numbers saved: UTC time, minute of day, start and end minutes, window.

Default numbers per bot (small values to start; all are shadow proposals, **not** yet Gate V2 proven, so none may act in `on` mode yet):

| Bot | Daily loss cap | Losing streak | Drawdown pause | Drawdown resume | Allowed UTC hours |
|---|---:|---:|---:|---:|---|
| `challenge-50-to-1000` | 4% ($2.00 on $50) | 2 losses | 10% from equity high | 5% | 00:00-24:00 (all day) |
| `pinbar-level-1d` | 3% ($300 on $10,000) | 3 losses | 10% from equity high | 5% | 00:00-24:00 (all day) |
| Old bot with no `brain` section, trend rule | 4% | 2 losses | 10% | 5% | 00:00-24:00 |
| Old bot with no `brain` section, pinbar / daytrade | 3% | 3 losses | 10% | 5% | 00:00-24:00 |

Before any guard moves to `on`, it must pass Gate V2 on unseen pooled data with the same entries, fees and slippage. The guard defaults are only written to the shadow decision log now.

## 2. TRADE MANAGER (built now, shadow only; only evidence-backed rules are on)

For an open bot position (manual trades are not touched):

- `R = abs(entry_price - stop_price)` (the initial stop distance).
- `favourable_move = best_price - entry_price` for a long, or `entry_price - best_price` for a short. `best_price` is the best favourable price since entry, from stored position marks, price history and the current mark.
- `favourable_R = favourable_move / R`.
- Fee-covering break-even price at taker fee `f`: **long = entry x (1 + 2f)**, **short = entry x (1 - 2f)**. At Binance 0.10% taker (`f = 0.0010`) the buffer is 0.20% (100.00 -> 100.20 long, 100.00 -> 99.80 short). This is the same formula as `docs/CHALLENGE_BOT_REVIEW.md`.
- A stop move only ever goes in the trade's favour: long stop rises, short stop falls; never looser.

Rule definitions:

| Rule key | Exact rule | Evidence status |
|---|---|---|
| `break_even_after_r` | When `favourable_R >= break_even_after_r`, move stop to the fee-covering break-even price if that is better than the current stop. | **ON for pinbar 1d only.** Sealed unseen pooled: 94 trades, PF **2.877** vs **2.201** plain baseline, net **+9.2%** vs **+7.8%**, worst DD **8.5%** vs **9.8%**, 7 symbols. Gate V2 PASS. Source: `docs/CHALLENGE_BOT_REVIEW.md` Part C. |
| `trail_atr` | After +1R, trail stop `trail_atr x ATR` behind best price (long: `best - trail_atr x ATR`; short: `best + trail_atr x ATR`); only move if it improves the stop. | **OFF.** 1 ATR trail after +1R: challenge PF 0.418 vs 0.439 baseline FAIL; worse on pinbar 1d and pinbar 4h. No approved rule. |
| `partial_at_r` | At `favourable_R >= partial_at_r`, sell half the position at `entry +/- partial_at_r x R`; move the remainder's stop to fee-covering break-even. | **OFF.** 50% at +1R: challenge PF 0.410 vs 0.439 FAIL; worse on trend 4h, pinbar 1d and pinbar 4h. |
| `take_recorded_target` | If the position has a recorded `take_profit` target and price touches it, take the target. | **OFF.** Fixed structure target: challenge PF 0.309 vs 0.439 FAIL; trend 4h 0.818 FAIL; pinbar 4h 0.603 FAIL; pinbar 1d 0.943 FAIL. |

**Which bots have a managed exit switched on for shadow evaluation**

| Bot | Strategy / timeframe | Break-even +1R | Trail ATR | Partial +1R | Recorded target |
|---|---|---:|---:|---:|---:|
| `challenge-50-to-1000` | trend / 4h | OFF (challenge study PF 0.409 vs 0.439; exit study decided: no exit change) | OFF | OFF | OFF |
| `pinbar-level-1d` | pinbar / 1d | **ON (shadow)** — evidence above | OFF | OFF | OFF |

The evidence table is enforced in code (`brain.TRADE_MANAGER_EVIDENCE` + `rule_allowed`): a rule with no Gate V2 approval for the bot's strategy and timeframe is ignored even if a number is entered in config. The pinbar 1d evidence was measured with the review's 10-bar exit baseline; the live pinbar bot uses a 20-bar exit average, so before changing its mode from `shadow` to `on`, rerun the managed exit on the live 20-bar setting on the sealed pooled block. Until then it stays shadow-only. The challenge bot's open position and its 15m exit rule are not touched.

## 3. MARKET STATE (later, not built)

Proposed exact formula on the bot's own closed candles (no live price, no future candle):

- Lookback: **20 closed candles** (`N = 20`) and **ATR(14)**.
- Efficiency ratio: `ER = abs(close[-1] - close[-21]) / sum(abs(close[i] - close[i-1]) for i = -20..-1)`. If the denominator is 0, `ER = 0`.
- **Trend:** `ER >= 0.35`.
- **Chop:** `ER <= 0.15`.
- **Range:** `0.15 < ER < 0.35`.

Proposed rule permission per state (all must be tested before build and before `on`):

| Market state | Trend entries | Pin bar entries | Volume breakout | Daytrade |
|---|---|---|---|---|
| Trend | allowed | allowed | allowed | allowed |
| Range | allowed | allowed | blocked (to be tested) | allowed |
| Chop | **blocked only if the unseen pooled backtest shows it helps** | allowed only if tested positive, otherwise blocked | blocked | allowed only if tested positive |

The trend-entry block in chop is **not active**. It is a test candidate. If the Gate V2 unseen pooled test (same entries, fees, slippage) does not show a clear improvement, trend entries stay allowed in chop. The market state is logged with the same decision-log format before it can gate any entry.

## 4. ALLOCATOR (later, not built)

Only pool bots are in scope (the challenge bot is separate; it is never moved by the allocator). Proposed exact numbers:

- Review time: each **Monday 00:00 UTC**.
- Lookback: last **30 UTC days**, after fees and slippage.
- **Add** to a bot only if: at least **10 closed trades** in the window, net P&L **> $0**, and profit factor **> 1.2**. Move `min(10% of free cash, $2,500, 40% of pool - current slice)` to its slice.
- **Cut** from a bot only if: at least **10 closed trades** in the window and (net P&L **< $0** or profit factor **< 1.0**). Cut `min(10% of slice, $2,500)` back to free cash.
- Limits: floor per slice **$1,000**, ceiling **40% of the $50,000 pool = $20,000**, free-cash reserve **$5,000 (10%)**, no move while a bot has an open position or pending order (wait for flat).
- Never change leverage or risk per trade. Every move is one decision-log record with the numbers. The allocator itself needs Gate V2 unseen evidence before `on`.

## 5. NIGHTLY REVIEW (later, not built)

Proposed exact numbers:

- Runs **once per UTC day at 00:30 UTC** using the existing strategy finder.
- Skip a bot if it is stopped, has an open position, a pending entry or exit, or a manual open trade. Log `DEFERRED: trade open`; never change settings while a trade is open.
- Candidate settings are searched on the tune block only. A change lands **only if** on the sealed unseen pooled block with the same entries, fees and slippage the candidate:
  1. passes Gate V2, and
  2. has profit factor strictly higher than the current rule, and
  3. has net return strictly higher than the current rule, and
  4. has worst drawdown no worse than the current rule.
- If any condition fails, keep current settings and log `KEEP`. No forced change. Leverage and risk are never raised.

## 6. DECISION LOG (built now)

Each bot has `data/bots/<id>/brain_log.jsonl`. One JSON object per line, same keys every time:

```json
{
  "time": "2027-01-02T12:00:00Z",
  "bot": "challenge-50-to-1000",
  "mode": "shadow",
  "rule": "GUARD_LOSING_STREAK",
  "inputs": {"day": "2027-01-02", "losing_streak": 2, "threshold": 2, "last_loss_date": "2027-01-02"},
  "would_do": "PAUSE_NEW_ENTRIES",
  "reason": "2 closed losses in a row reached the threshold of 2. Would pause new entries for the rest of 2027-01-02 UTC and resume at 00:00 UTC next day.",
  "key": "challenge-50-to-1000:GUARD_LOSING_STREAK:2027-01-02:2"
}
```

- `time` is UTC ISO time; `bot` is the bot id; `rule` is the exact rule name (`GUARD_*`, `TM_*`); `inputs` holds the numbers behind the decision; `would_do` says what it would do; `reason` is plain English; `key` prevents the same decision being written twice on repeated ticks.
- The dashboard bot page has a **Brain** card under Positions. It shows the mode (`SHADOW` / `OFF` / `ON`) and the last 5 shadow decisions in a compact terminal-style list with time, rule, would-do and the numbers. `docs/data/dashboard.json` carries `brain.mode`, `brain.guard`, `brain.trade_manager`, `brain.allowed_manager_rules` and `brain.decisions`. The card wraps at 360px.

## Part 3: shadow report on the bots as they stand

Generated by `tools/brain_shadow_report.py` → `data/brain_shadow_report_20270102.json`. Paper only; no state, config or trade was changed.

**Stored history is very short.** The challenge bot has **2 closed trades and 1 open long**. The pinbar bot has **0 closed trades, 0 open positions and 0 stored entries**. This is an honest replay of what the shadow brain would have done on those records only; it is **not** a Gate V2 test and says nothing about future profit.

| Metric | Challenge 50 to 1000 | Pinbar Level 1d | Total |
|---|---:|---:|---:|
| Store entries seen | 3 | 0 | 3 |
| Entries shadow guard would block | **1** | 0 | **1** |
| Open positions seen | 1 (BTC/USD long) | 0 | 1 |
| Stops shadow trade manager would move | **0** | 0 | **0** |
| Trades shadow trade manager would manage | **0** | 0 | **0** |
| Current guard trigger | `GUARD_LOSING_STREAK` | none | — |
| History too short to judge | yes (2 closed trades) | yes (0 closed trades) | — |

**What would be blocked (1 entry):** the challenge long at **2027-01-02T09:15:47Z**, BTC/USD, entry **$47,001.43**. The two closed shorts before it both lost (-$0.01 at 07:15 and -$0.22 at 09:00). That is a losing streak of **2**, meeting the challenge shadow threshold of **2**, so the shadow guard would have paused new entries for the rest of **2027-01-02 UTC** and **blocked that long**. At that entry: daily loss was **0.70%** ($49.65 vs $50.00) against the 4% cap (no daily-loss trigger); drawdown from the $50.21 equity high was about **1.1%** against the 10% pause (no drawdown trigger); allowed hours 00:00-24:00 (no hours trigger). Doing nothing in live is correct for this job: the challenge bot's live behaviour and its open long's 15m exit rule are untouched.

**What the trade manager would do (0 stops, 0 managed trades):**

- Challenge open long: **no approved managed exit** for a trend 4h rule. Break-even after +1R was tested on the challenge and was worse (PF 0.409 vs 0.439), so it is OFF. For information only, the open long's numbers are: entry $47,001.43, stop $46,678.15, **R = $323.28**, +1R price **$47,324.71**, fee-covering break-even price **$47,095.43**. Current mark $47,143.46 is about **+0.44R**, so even an armed break-even rule would not have moved the stop yet. The shadow brain leaves the stop at $46,678.15.
- Pinbar 1d: break-even after +1R is the only evidence-backed managed exit and is shadow-ON, but the bot has **no open position and no closed trades**, so there is nothing to manage. History is too short to say more.

**What it would do on the current state:** the challenge bot currently triggers `GUARD_LOSING_STREAK` (2 closed losses today, threshold 2), so the next tick logs one shadow decision: would pause new entries for the rest of 2027-01-02 UTC. No live pause is applied.

## Checks for this job

- `tests/test_brain.py` (17 tests) passes: determinism, shadow mode byte-identical state/log/config, guard thresholds at borders, trade manager only switched on with Gate V2 evidence, decision log format/dedupe, dashboard read-out and backtest parity using the same managed-exit function as shadow mode.
- `tools/brain_shadow_report.py` runs and writes the report JSON above.
- Full suite: **612 tests ran; 9 failures, 10 errors and 1 skipped**. These are the same pre-existing stale-registry, committed-page-data, old-version and old node fixture failures seen before this job; no new failure comes from the brain. The known failures were left as they are (not skipped or weakened).

## Files for this job

- New: `brain.py`, `tools/brain_shadow_report.py`, `data/brain_shadow_report_20270102.json`, `tests/test_brain.py`, `docs/BRAIN.md`.
- Changed: `registry.py` (brain config validation/round-trip, backward-compatible defaults), `runner.py` (`Paths.bot_brain_log`, shadow hook after the normal tick, `brain` dashboard snapshot), `data/bots.json` (brain section per bot), `docs/app.js`, `docs/index.html`, `docs/style.css` (Brain card, terminal look, 360px wrapping), `README.md` (link to this doc).
- Not touched: live state/trade history, channel bot config/leverage/risk, the challenge open position's exit rule, the crypto-day-median paper test files.
