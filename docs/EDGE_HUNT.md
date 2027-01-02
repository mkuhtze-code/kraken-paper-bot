# EDGE HUNT — piece 1 of the holistic engine

> **Paper research only.** EDGE HUNT reads cached candles, writes research
> files and never changes a live bot, profile, state, config or open position.
> A passing setting is a research result only. **Nothing goes live without the
> owner's explicit say.**

EDGE HUNT is the tractor, not a single trade idea: a small, reliable loop that
keeps testing bounded rule families on its own, remembers every test it has
paid for, and reports honestly under Gate V2. If one rule stops working, the
hunt keeps looking without depending on any one family.

## Files

| File | What it is |
| --- | --- |
| `data/edge_hunt/registry.json` | Bounded family registry: each family, its small parameter grid and fixed settings. |
| `tools/edge_hunt.py` | Server-side runner: expands the registry, skips tested settings, evaluates the rest, writes ledger/report/latest. |
| `data/edge_hunt/ledger.json` | The memory of the hunt: every family/setting tried, with date, data window, pooled trades, PF, net, average trade, worst drawdown and verdict. |
| `data/edge_hunt/latest.json` | Small rollup for the dashboard (last run, untested families, passes with numbers). |
| `docs/data/edge_hunt/latest.json` | Copy served by the static GitHub Pages dashboard. |
| `docs/EDGE_HUNT/<date>.md` | Run report: what was tested, what passed, what failed and why, what is still untested. |
| `.github/workflows/edge-hunt.yml` | Manual dispatch + weekly Monday 06:17 UTC run, `contents: write`, commits the results. |
| `tests/test_edge_hunt.py` | Ledger skip, hand-checked fixtures for the new families, Gate V2 borders, workflow valid, report writer, `node --check`, Python compile. |
| `tools/luck_test.py` | Permutation luck test for every pass: 2,000 random-entry trials on the same symbol, block, trade count, holding-time distribution, size, fees and slippage. |
| `tools/multiple_testing.py` | Counts settings tried per family across the ledger, grid, re-judge and research loops; adds Bonferroni-adjusted chance lines to every pass. |
| `docs/LUCK_TEST.md` | Luck test table per setting, multiple-testing lines and forward-only block status. |

## How the loop works

1. **Registry.** `data/edge_hunt/registry.json` lists each candidate family and
   an explicit, small list of allowed values for each parameter. The runner
   expands only the Cartesian product of those lists; there is no free search
   and no unbounded grid.
2. **Ledger first.** The runner loads `data/edge_hunt/ledger.json` and skips
   any family/setting whose canonical key is already in `tested`. It never
   pays for the same test twice. The ledger is saved after every setting, so a
   stopped chunk keeps its progress.
3. **Chunk.** One run tests at most `--limit` untested settings (default 34)
   and stops softly at `--time-budget` seconds (default 240), so it finishes
   inside a normal GitHub Actions run. The weekly workflow continues with the
   next untested chunk. Manual dispatch can set a different limit.
4. **Evaluate on the sealed unseen block.** Every family uses the same
   sealed block (2025-06-09 to 2026-11-30 UTC), next-open fills, 0.10% taker
   fee per fill, measured symbol slippage (BTC 0.30 bps, ETH 0.75, SOL 1.32,
   XRP/BNB/DOGE/ADA 1.55) and 0.03%/day short borrow where a short is held.
   No future bars are used by a signal.
5. **Gate V2 exactly as it is.** The runner passes the pooled result to
   `gate_v2.evaluate` without changing thresholds or labels:
   - at least 30 pooled unseen trades across symbols,
   - trades from at least 2 symbols,
   - profit factor above 1.2,
   - net return after fees above 0,
   - average trade above 0,
   - worst drawdown under 25%.
   There is no loosening and no relabelling. Gate V2 is imported from
   `gate_v2.py` as-is.
6. **Record.** Every tested setting is appended to the ledger with its date,
   data window, pooled trades, PF, net, average trade, worst drawdown, full
   metrics and the Gate V2 checks/reasons plus a `PASS` or `FAIL` verdict.
   Each entry also gets `forward_test` and `promotion`; a sealed-block pass
   adds `sealed-block pass, forward test pending` until the forward-only block
   from 2026-12-01 has at least 30 trades there and it holds on that block and
   on the luck test. Paper live results count toward the forward check. Passes
   also carry the multiple-testing line "tried N settings in this family,
   chance-adjusted chance this is luck is X" and the luck-test fields. A
   luck-suspect row gets `status`/`verdict`/`promotion` = `REJECTED_LUCK`,
   leaves the passing lists and cannot be promoted even if forward passes; it
   stays in the ledger as history. Families with no valid pass left are
   marked `needs_replacement` in the registry with a replacement idea.
7. **Report and page data.** The runner writes `docs/EDGE_HUNT/<date>.md`,
   `data/edge_hunt/latest.json` and the copy at
   `docs/data/edge_hunt/latest.json`. The dashboard "HUNT" card reads the
   latest rollup and shows the last run time, untested families and any passes
   with their numbers.

The weekly workflow commits `data/edge_hunt/ledger.json`,
`data/edge_hunt/latest.json`, `docs/data/edge_hunt/latest.json` and
`docs/EDGE_HUNT/` back to `main`. It uses the same `contents: write`
permission as the other manual research workflows and never changes a bot.

## Families in the registry

Start set (9 families, bounded and small):

| Family | Status | What it tests |
| --- | --- | --- |
| `aqr_momentum_ensemble` | new | Equal-weight sign of 1, 3 and 12 month returns (30/90/365 days together); monthly/weekly; long-only or long+short; raw or 1% realized-vol sizing. |
| `session_filtered_1h_entry` | new | Existing passing 1h rule (`slow_4h_style` + break-even +1R, 1h alone, BTC/ETH/XRP/SOL) with a UTC time-of-day session filter on the signal close; `all_day` is the baseline. |
| `relative_strength_rotation` | new | 7-coin universe; hold top 1, 2 or 3 coins by 30/90/180 day return; weekly rebalance; flat when the equal-weight 7-coin market index is below its 200-day average. |
| `volatility_scaled_breakout` | new | Daily long-only breakout above the prior 20/55 day high with 50-day trend filter, 2x ATR(14) stop, exit below 20/50 day average; raw or 1%/0.5% daily ATR target exposure. |
| `acfr_28d_top_third` | existing | ACFR 28-day top-third / 5-day hold on BTC, each coin or the equal-weight index. |
| `risk_slow_fast` | existing | Risk-management Bitcoin weekly slow 12w / 4w / fast 1w / blend momentum. |
| `volume_breakout_daily` | existing | Volume-backed daily breakout family. |
| `pinbar_level_daily` | existing | Pin bar at a level on daily candles. |
| `trend_breakout_daily` | existing | Daily trend breakout family. |

## How to add a family

1. **Add the bounded family to `data/edge_hunt/registry.json`**: an `id`, a
   plain `label` and `description`, `universe`, `data`, `params` mapping each
   parameter to a short explicit list of allowed values (keep it small), and
   `fixed` for constants. Do not add ranges, formulas or unbounded values.
2. **Add an evaluator in `tools/edge_hunt.py`**:
   - write `eval_<family>(settings, cache)` that returns the Gate V2 metrics
     dictionary (`trades`, `symbols_with_trades`, `profit_factor`,
     `net_return_pct`, `avg_trade_usd`, `worst_drawdown_pct`, plus optional
     readouts);
   - fees and slippage must always be charged; entries fill at the next open;
     signals may use only bars closed at or before the signal close;
   - use the existing cached data helpers (`cache.daily()`, `cache.index()`,
     `cache.hourly()`) and the existing engines where possible (`bt_engine`,
     `time_series_momentum_study`, `multi_timeframe_study` helpers) rather
     than copying rules;
   - register the evaluator in `EVALUATORS`.
3. **Do not edit `gate_v2.py`.** The runner calls `gate_v2.evaluate` on the
   result; a family never decides its own verdict.
4. **Add tests in `tests/test_edge_hunt.py`**: at least one hand-checked
   fixture for the new family (signal, timing and costs) and the registry
   bounds. Run `python3 -m unittest tests.test_edge_hunt`.
5. **Do not edit the ledger by hand to mark something tested.** Let the
   runner test it; the ledger records what was actually tried. If a bug fix
   invalidates old results, document the new family/setting or a new registry
   version rather than silently relabelling old verdicts.

## How a pass enters the rule library

A `PASS` in the ledger is a research result on the sealed block only. It keeps
its sealed `PASS` label and adds **sealed-block pass, forward test pending**.
It is not a live change and it does not automatically create or edit a bot.

A setting is only **PROMOTED** when it holds on the luck test and on the
forward-only block from 2026-12-01 00:00 UTC onward once it has at least 30
forward trades there; the same Gate V2 thresholds apply and paper live results
count toward the forward trades. The forward block is never used for tuning or
selection. A luck-suspect row is `REJECTED_LUCK` and cannot be promoted even
if it later passes forward. Until then every valid pass stays pending, and no
pass is relabelled as passed on the forward block.

To enter the rule library / paper-bot process:

1. The owner reviews the pass in `docs/EDGE_HUNT/<date>.md`: family, exact
   settings, sealed window, pooled trades, symbols, PF, net after fees,
   average trade and worst drawdown, plus the full Gate V2 check list.
2. The owner explicitly says to promote it. Only then is it added to
   `docs/STRATEGY_LIBRARY.md` and, if requested, implemented as a **paper**
   profile/bot with its own paper wallet and tests. Any change to a live bot's
   rule needs the owner's separate direct instruction; EDGE HUNT itself never
   changes live rules, profiles, config or state.
3. A single sealed-block pass is still only one sample. Check the luck test
   and the multiple-testing line first; a pass can be luck-suspect or hit the
   100% Bonferroni cap. A luck-suspect row is `REJECTED_LUCK`, is not a pass
   and cannot be promoted. Prefer a repeatable edge, paper-only observation
   beside existing bots, a forward-block PROMOTED result, and no increase in
   risk or live trading without the owner's say.

## Running locally

```bash
python3 tools/edge_hunt.py --limit 34 --time-budget 240
# or a specific report date:
python3 tools/edge_hunt.py --limit 34 --date 2027-01-02
python3 -m unittest tests.test_edge_hunt
node --check docs/app.js
python3 -m py_compile tools/edge_hunt.py
```

The runner refuses to invent data: if cached candles are missing, the run
fails loudly rather than filling in results. It does not touch the paused
challenge bot, the crypto-day-median test, or any live bot rule.
