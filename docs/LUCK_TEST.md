# Luck test, multiple-testing count and forward-only block

Date: 2027-01-02

Research only. No live bot rule, Gate V2 threshold or paper policy is changed.

## Part 1: permutation luck test

Question: could this result come from luck and fees alone?

Method: for each passing setting, rebuild the real trades on the sealed unseen block (2025-06-09 to 2026-11-30 UTC). Each random trial keeps the same symbol, side, trade count, holding-time (bar) distribution, dollar notional per trade, fees (0.10% taker per fill), measured symbol slippage and short borrow (0.03%/day). Entry bar is picked at random inside the sealed block and the exit is the close after the same number of bars. We run 2,000 trials per setting with a fixed seed (20270102). Net return is the mean wallet return over the symbols traded. Profit factor is pooled gross wins / gross losses. The real result is the committed sealed result; the rebuilt trades match it in count, net return and PF (within rounding).

Luck-suspect rule: more than 5% of random trials match or beat the real result. We use the larger of the net-return share and the profit-factor share, so a pass is luck-suspect if either metric is matched or beaten by more than 5% of random trials. Median-first: compare the whole random curve through its median and share, not only the top score. Do not tune on the forward block.

| # | Setting | Source | Trades | Real net % | Real PF | Random median net % | Random median PF | Share match/beat net % | Share match/beat PF % | Real rank net / PF | Verdict |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| 1 | Re-judge Pin bar at a level on daily candles (20-bar trend filter, 3-bar swing + day/week levels, 0.5 ATR location, stop 0.25 ATR beyond pin, exit below 20-bar SMA) | gate_v2_rejudge 1d | 91 | 8.37 | 2.307 | -0.63 | 0.946 | 1.80% | 0.55% | 37 / 12 of 2001 | holds vs random |
| 2 | Re-judge 55-day high volume breakout on 1d (volume > 1.5 x 20-day avg, 1.5 ATR stop, exit below 20-day SMA) | gate_v2_rejudge 1d | 32 | 0.96 | 1.356 | -0.70 | 0.795 | 16.15% | 16.75% | 324 / 336 of 2001 | luck-suspect |
| 3 | Re-judge 4h volume breakout (55-bar high, volume > 1.5 x 20-bar avg, 1.5 ATR stop, exit below 20-bar SMA) | gate_v2_rejudge 4h | 192 | 6.53 | 1.351 | -4.79 | 0.755 | 0.35% | 0.70% | 8 / 15 of 2001 | holds vs random |
| 4 | Re-judge 20/10 daily breakout (20-day high entry, exit below 10-day average, 1.5 ATR stop, long only) | gate_v2_rejudge 1d | 75 | 2.13 | 1.369 | -1.57 | 0.768 | 4.40% | 5.15% | 89 / 104 of 2001 | luck-suspect |
| 5 | Session-filtered 1h entry, all_day | edge_hunt_ledger 1h | 529 | 13.79 | 1.214 | -13.19 | 0.827 | 0.40% | 0.40% | 9 / 9 of 2001 | holds vs random |
| 6 | Session-filtered 1h entry, asia_00_08 | edge_hunt_ledger 1h | 247 | 16.45 | 1.594 | -6.21 | 0.836 | 0.20% | 0.20% | 5 / 5 of 2001 | holds vs random |
| 7 | Session-filtered 1h entry, europe_08_16 | edge_hunt_ledger 1h | 300 | 24.23 | 1.605 | -8.15 | 0.821 | 0.00% | 0.00% | 1 / 1 of 2001 | holds vs random |
| 8 | Vol breakout b20 exit50 atr1 | edge_hunt_ledger 1d | 51 | 6.93 | 1.778 | -3.58 | 0.736 | 3.45% | 2.65% | 70 / 54 of 2001 | holds vs random |
| 9 | Vol breakout b20 exit50 atr05 | edge_hunt_ledger 1d | 51 | 3.57 | 1.818 | -1.87 | 0.726 | 2.95% | 2.70% | 60 / 55 of 2001 | holds vs random |
| 10 | Vol breakout b55 exit20 atr1 | edge_hunt_ledger 1d | 34 | 1.36 | 1.273 | -1.42 | 0.778 | 18.10% | 17.35% | 363 / 348 of 2001 | luck-suspect |
| 11 | Vol breakout b55 exit20 atr05 | edge_hunt_ledger 1d | 34 | 0.70 | 1.282 | -0.69 | 0.785 | 18.90% | 18.70% | 379 / 375 of 2001 | luck-suspect |
| 12 | Grid volume_breakout 1d: breakout 35, exit 50, volume off, stop 3.0xATR, trend off | gate_v2_grid 1d | 33 | 1.69 | 1.694 | -0.94 | 0.716 | 5.90% | 6.20% | 119 / 125 of 2001 | luck-suspect |
| 13 | Grid volume_breakout 1d: breakout 35, exit 50, volume off, stop 3.0xATR, trend 20 | gate_v2_grid 1d | 33 | 1.69 | 1.694 | -0.90 | 0.732 | 5.95% | 6.30% | 120 / 127 of 2001 | luck-suspect |
| 14 | Grid volume_breakout 4h: breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend off | gate_v2_grid 4h | 80 | 3.18 | 1.522 | -1.60 | 0.770 | 1.45% | 2.40% | 30 / 49 of 2001 | holds vs random |
| 15 | Grid volume_breakout 4h: breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 20 | gate_v2_grid 4h | 80 | 3.18 | 1.522 | -1.43 | 0.793 | 1.25% | 2.40% | 26 / 49 of 2001 | holds vs random |
| 16 | Grid volume_breakout 4h: breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 50 | gate_v2_grid 4h | 80 | 3.18 | 1.522 | -1.52 | 0.775 | 1.45% | 2.75% | 30 / 56 of 2001 | holds vs random |
| 17 | Grid volume_breakout 4h: breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 100 | gate_v2_grid 4h | 80 | 3.18 | 1.522 | -1.53 | 0.778 | 1.05% | 1.85% | 22 / 38 of 2001 | holds vs random |
| 18 | Grid volume_breakout 4h: breakout 100, exit 50, volume on>1.5x20, stop 3.0xATR, trend off | gate_v2_grid 4h | 92 | 4.05 | 1.585 | -1.73 | 0.789 | 0.95% | 1.75% | 20 / 36 of 2001 | holds vs random |
| 19 | Grid pinbar 1d: pivot 5, wick 3.0, exit 50, stop low/high -/+ 0.5xATR, trend 20 | gate_v2_grid 1d | 58 | 3.62 | 1.795 | -0.19 | 0.972 | 12.05% | 8.65% | 242 / 174 of 2001 | luck-suspect |
| 20 | Grid pinbar 1d: pivot 3, wick 3.0, exit 50, stop low/high -/+ 0.5xATR, trend 20 | gate_v2_grid 1d | 70 | 3.50 | 1.625 | -0.04 | 0.995 | 14.65% | 12.75% | 294 / 256 of 2001 | luck-suspect |
| 21 | Grid pinbar 4h: pivot 3, wick 3.0, exit 50, stop low/high -/+ 1.5xATR, trend 100 | gate_v2_grid 4h | 374 | 5.33 | 1.275 | -3.55 | 0.868 | 2.35% | 1.60% | 48 / 33 of 2001 | holds vs random |

Note: the 10 selected grid passes include four 4h volume-breakout rows that differ only in trend filter (20/50/100) and produce the same trades; they are separate grid settings and are kept separate in the table.

### What the luck test found, setting by setting

**Gate V2 re-judge passes (docs/GATE_V2_RESULTS.md Part 2, 4 passes):**
- Re-judge Pin bar at a level on daily candles (20-bar trend filter, 3-bar swing + day/week levels, 0.5 ATR location, stop 0.25 ATR beyond pin, exit below 20-bar SMA): real net 8.37% / PF 2.307; random median net -0.63% / PF 0.946; 1.80% match/beat net, 0.55% match/beat PF (rank 37/2001 net) — holds vs random.
- Re-judge 55-day high volume breakout on 1d (volume > 1.5 x 20-day avg, 1.5 ATR stop, exit below 20-day SMA): real net 0.96% / PF 1.356; random median net -0.70% / PF 0.795; 16.15% match/beat net, 16.75% match/beat PF (rank 324/2001 net) — luck-suspect.
- Re-judge 4h volume breakout (55-bar high, volume > 1.5 x 20-bar avg, 1.5 ATR stop, exit below 20-bar SMA): real net 6.53% / PF 1.351; random median net -4.79% / PF 0.755; 0.35% match/beat net, 0.70% match/beat PF (rank 8/2001 net) — holds vs random.
- Re-judge 20/10 daily breakout (20-day high entry, exit below 10-day average, 1.5 ATR stop, long only): real net 2.13% / PF 1.369; random median net -1.57% / PF 0.768; 4.40% match/beat net, 5.15% match/beat PF (rank 89/2001 net) — luck-suspect.

**Session-filtered 1h entry (Edge Hunt ledger passes; 5 tested, 3 pass):**
- Session-filtered 1h entry, all_day: real net 13.79% / PF 1.214; random median net -13.19% / PF 0.827; 0.40% match/beat net, 0.40% match/beat PF (rank 9/2001 net) — holds vs random.
- Session-filtered 1h entry, asia_00_08: real net 16.45% / PF 1.594; random median net -6.21% / PF 0.836; 0.20% match/beat net, 0.20% match/beat PF (rank 5/2001 net) — holds vs random.
- Session-filtered 1h entry, europe_08_16: real net 24.23% / PF 1.605; random median net -8.15% / PF 0.821; 0.00% match/beat net, 0.00% match/beat PF (rank 1/2001 net) — holds vs random.
- `us_16_24` (PF 0.908, net -3.91%) and `us_open_13_21` (PF 1.155, net +7.47%) fail Gate V2, so they are not passing settings and are not in the luck test.

**Volatility-scaled daily breakout (Edge Hunt ledger passes):**
- Vol breakout b20 exit50 atr1: real net 6.93% / PF 1.778; random median net -3.58% / PF 0.736; 3.45% match/beat net, 2.65% match/beat PF (rank 70/2001 net) — holds vs random.
- Vol breakout b20 exit50 atr05: real net 3.57% / PF 1.818; random median net -1.87% / PF 0.726; 2.95% match/beat net, 2.70% match/beat PF (rank 60/2001 net) — holds vs random.
- Vol breakout b55 exit20 atr1: real net 1.36% / PF 1.273; random median net -1.42% / PF 0.778; 18.10% match/beat net, 17.35% match/beat PF (rank 363/2001 net) — luck-suspect.
- Vol breakout b55 exit20 atr05: real net 0.70% / PF 1.282; random median net -0.69% / PF 0.785; 18.90% match/beat net, 18.70% match/beat PF (rank 379/2001 net) — luck-suspect.

**Gate V2 grid selected passes (10):**
- Grid volume_breakout 1d: breakout 35, exit 50, volume off, stop 3.0xATR, trend off: real net 1.69% / PF 1.694; random median net -0.94% / PF 0.716; 5.90% match/beat net, 6.20% match/beat PF (rank 119/2001 net) — luck-suspect.
- Grid volume_breakout 1d: breakout 35, exit 50, volume off, stop 3.0xATR, trend 20: real net 1.69% / PF 1.694; random median net -0.90% / PF 0.732; 5.95% match/beat net, 6.30% match/beat PF (rank 120/2001 net) — luck-suspect.
- Grid volume_breakout 4h: breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend off: real net 3.18% / PF 1.522; random median net -1.60% / PF 0.770; 1.45% match/beat net, 2.40% match/beat PF (rank 30/2001 net) — holds vs random.
- Grid volume_breakout 4h: breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 20: real net 3.18% / PF 1.522; random median net -1.43% / PF 0.793; 1.25% match/beat net, 2.40% match/beat PF (rank 26/2001 net) — holds vs random.
- Grid volume_breakout 4h: breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 50: real net 3.18% / PF 1.522; random median net -1.52% / PF 0.775; 1.45% match/beat net, 2.75% match/beat PF (rank 30/2001 net) — holds vs random.
- Grid volume_breakout 4h: breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 100: real net 3.18% / PF 1.522; random median net -1.53% / PF 0.778; 1.05% match/beat net, 1.85% match/beat PF (rank 22/2001 net) — holds vs random.
- Grid volume_breakout 4h: breakout 100, exit 50, volume on>1.5x20, stop 3.0xATR, trend off: real net 4.05% / PF 1.585; random median net -1.73% / PF 0.789; 0.95% match/beat net, 1.75% match/beat PF (rank 20/2001 net) — holds vs random.
- Grid pinbar 1d: pivot 5, wick 3.0, exit 50, stop low/high -/+ 0.5xATR, trend 20: real net 3.62% / PF 1.795; random median net -0.19% / PF 0.972; 12.05% match/beat net, 8.65% match/beat PF (rank 242/2001 net) — luck-suspect.
- Grid pinbar 1d: pivot 3, wick 3.0, exit 50, stop low/high -/+ 0.5xATR, trend 20: real net 3.50% / PF 1.625; random median net -0.04% / PF 0.995; 14.65% match/beat net, 12.75% match/beat PF (rank 294/2001 net) — luck-suspect.
- Grid pinbar 4h: pivot 3, wick 3.0, exit 50, stop low/high -/+ 1.5xATR, trend 100: real net 5.33% / PF 1.275; random median net -3.55% / PF 0.868; 2.35% match/beat net, 1.60% match/beat PF (rank 48/2001 net) — holds vs random.

**Median-first read:** 13 of the 21 rows hold against random at the 5% line; 8 rows are luck-suspect (7 distinct trade settings because two 1d b35 grid rows are duplicates). The luck-suspect settings are: re-judged 55-day 1d volume breakout (16.2% net / 16.8% PF), re-judged 20/10 daily SMA (4.4% net / 5.15% PF, just over the line on PF), both b55/exit20 ledger settings (19.4%/17.4% net), both 1d b35/exit50 grid rows (same trades, duplicate trend settings; 5.9-6.0% net / 6.2-6.3% PF), and both pinbar 1d grid settings (12-15% net). They have a fat right tail: more than 5% of random entry paths do as well or better. Treat them as luck-suspect, not proven edges. Random median net is negative for most settings; only the pinbar 1d grid rows have a random median near zero.

## Part 2: multiple-testing count

Tool: `tools/multiple_testing.py`. It counts every setting ever tried per family across the Edge Hunt ledger (34), the 3,840-row Gate V2 grid, the 20 re-judge candidates and the genetic research loops (`variants_tried` in `data/research/*.json`). Total counted: 14801 settings across 24 family rows.

Correction: Bonferroni, stated plainly. Raw chance = larger of the luck-test share matching/beating net return and the share matching/beating PF. Adjusted chance = min(100%, raw chance x number of settings tried in that family). BH FDR is also stored as a readout only.

Key family counts: pinbar_1d = 480 grid + 1 re-judge = 481; pinbar_4h = 480 grid; volume_breakout_1d = 1,440 grid + 1 re-judge = 1,441; volume_breakout_4h = 1,440 grid + 1 re-judge = 1,441; daily_20_10 = 2 re-judge candidates; session_filtered_1h_entry = 5 ledger; volatility_scaled_breakout = 12 ledger. Research loops add: trend crypto 1d 5,283; trend crypto 4h 4,455; day crypto 671; regime crypto 115; regime stock 119; xsec crypto 144; carry crypto 72; OI crypto 48. Other ledger families: relative_strength_rotation 9; aqr_momentum_ensemble 8. Full count table is in `data/multiple_testing_20270102.json`.

Every pass carries this line in `data/edge_hunt/ledger.json`, `data/edge_hunt/latest.json`, `docs/data/edge_hunt/latest.json`, the raw grid/re-judge JSON and this document:

| Pass | Family | Tried | Raw chance | Adjusted chance | Line |
|---|---|---:|---:|---:|---|
| ledger_session_all_day | session_filtered_1h_entry | 5 | 0.40% | 2.00% | tried 5 settings in this family, chance-adjusted chance this is luck is 2.0% |
| ledger_session_asia_00_08 | session_filtered_1h_entry | 5 | 0.20% | 1.00% | tried 5 settings in this family, chance-adjusted chance this is luck is 1.0% |
| ledger_session_europe_08_16 | session_filtered_1h_entry | 5 | 0.00% | 0.00% | tried 5 settings in this family, chance-adjusted chance this is luck is 0.0% |
| ledger_vol_b20_exit50_atr1 | volatility_scaled_breakout | 12 | 3.45% | 41.40% | tried 12 settings in this family, chance-adjusted chance this is luck is 41.4% |
| ledger_vol_b20_exit50_atr05 | volatility_scaled_breakout | 12 | 2.95% | 35.40% | tried 12 settings in this family, chance-adjusted chance this is luck is 35.4% |
| ledger_vol_b55_exit20_atr1 | volatility_scaled_breakout | 12 | 18.10% | 100.00% | tried 12 settings in this family, chance-adjusted chance this is luck is 100.0% |
| ledger_vol_b55_exit20_atr05 | volatility_scaled_breakout | 12 | 18.90% | 100.00% | tried 12 settings in this family, chance-adjusted chance this is luck is 100.0% |
| grid_volume_breakout_1d_breakout 35, exit 50, volume off, stop 3.0xATR, trend off | volume_breakout_1d | 1440 | 6.20% | 100.00% | tried 1440 settings in this family, chance-adjusted chance this is luck is 100.0% |
| grid_volume_breakout_1d_breakout 35, exit 50, volume off, stop 3.0xATR, trend 20 | volume_breakout_1d | 1440 | 6.30% | 100.00% | tried 1440 settings in this family, chance-adjusted chance this is luck is 100.0% |
| grid_volume_breakout_4h_breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend off | volume_breakout_4h | 1440 | 2.40% | 100.00% | tried 1440 settings in this family, chance-adjusted chance this is luck is 100.0% |
| grid_volume_breakout_4h_breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 20 | volume_breakout_4h | 1440 | 2.40% | 100.00% | tried 1440 settings in this family, chance-adjusted chance this is luck is 100.0% |
| grid_volume_breakout_4h_breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 50 | volume_breakout_4h | 1440 | 2.75% | 100.00% | tried 1440 settings in this family, chance-adjusted chance this is luck is 100.0% |
| grid_volume_breakout_4h_breakout 100, exit 50, volume on>2.0x20, stop 3.0xATR, trend 100 | volume_breakout_4h | 1440 | 1.85% | 100.00% | tried 1440 settings in this family, chance-adjusted chance this is luck is 100.0% |
| grid_volume_breakout_4h_breakout 100, exit 50, volume on>1.5x20, stop 3.0xATR, trend off | volume_breakout_4h | 1440 | 1.75% | 100.00% | tried 1440 settings in this family, chance-adjusted chance this is luck is 100.0% |
| grid_pinbar_1d_pivot 5, wick 3.0, exit 50, stop low/high -/+ 0.5xATR, trend 20 | pinbar_1d | 481 | 12.05% | 100.00% | tried 481 settings in this family, chance-adjusted chance this is luck is 100.0% |
| grid_pinbar_1d_pivot 3, wick 3.0, exit 50, stop low/high -/+ 0.5xATR, trend 20 | pinbar_1d | 481 | 14.65% | 100.00% | tried 481 settings in this family, chance-adjusted chance this is luck is 100.0% |
| grid_pinbar_4h_pivot 3, wick 3.0, exit 50, stop low/high -/+ 1.5xATR, trend 100 | pinbar_4h | 480 | 2.35% | 100.00% | tried 480 settings in this family, chance-adjusted chance this is luck is 100.0% |
| rejudge_pinbar_1d | pinbar_1d | 481 | 1.80% | 100.00% | tried 481 settings in this family, chance-adjusted chance this is luck is 100.0% |
| rejudge_vol_breakout_55_1d | volume_breakout_1d | 1440 | 16.75% | 100.00% | tried 1440 settings in this family, chance-adjusted chance this is luck is 100.0% |
| rejudge_vol_breakout_55_4h | volume_breakout_4h | 1440 | 0.70% | 100.00% | tried 1440 settings in this family, chance-adjusted chance this is luck is 100.0% |
| rejudge_daily_20_10_sma | daily_20_10 | 2 | 5.15% | 10.30% | tried 2 settings in this family, chance-adjusted chance this is luck is 10.3% |

Reading: the session rules survive the small 5-setting family correction at 0.0-2.0% adjusted chance. The two b20 volatility ledger passes have 35-41% adjusted chance. The daily 20/10 rejudge pass has 10.3% adjusted chance. Every pass from the large grid or a large family (b55 ledger, grid volume/pinbar, rejudge pinbar/volume) hits the 100% cap after Bonferroni: with hundreds or thousands of settings tried, the sealed result alone cannot separate skill from multiple testing. That is exactly why the forward block below is required before PROMOTED.

## Part 3: fresh forward-only block

2026-12-01 00:00 UTC onward is a forward-only block. It is never used for tuning or selection. Gate V2 thresholds are unchanged. A setting is only PROMOTED when it holds on the forward block once it has at least 30 forward trades there; paper live results count toward it. Until then every existing pass keeps its sealed `PASS` label and adds the new field: **sealed-block pass, forward test pending**. No existing pass is relabelled as passed on the forward block.

Forward check fields added by `gate_v2.evaluate_forward` and `gate_v2.evaluate`: `forward_test` (status pending/promoted/failed, forward trades, checks, reasons, label) and `promotion` (pending label, PROMOTED, or sealed-block pass, forward test failed). The check uses the same Gate V2 thresholds on forward metrics and requires at least 30 forward trades.

Paper live results count through exact bot bindings in `tools/edge_hunt.py`: the live `challenge-50-to-1000` paper bot (profile `crypto-session-1h`, Europe 08:00-16:00 UTC) counts toward the `session_filtered_1h_entry` Europe pass; the live `pinbar-level-1d` paper bot (profile `crypto-pinbar`) counts toward the re-judged daily pin bar pass. Other settings do not borrow a different bot's trades.

Status on 2027-01-02: the cached research intraday data ends 2026-11-30, so there are no research trades in the forward block yet. Both live paper bots have 0 closed trades in their state files. Forward trades counted = 0 for every pass; all 7 ledger passes, all 10 selected grid passes and all 4 re-judged passes are **sealed-block pass, forward test pending**. When forward data grows and a pass reaches 30 forward trades, the same check marks it PROMOTED only if it passes Gate V2 on that forward block.

## Reproduce

```bash
python3 tools/luck_test.py                # 2,000 trials per setting -> data/luck_test_20270102.json
python3 tools/multiple_testing.py --apply # counts, Bonferroni fields -> data/multiple_testing_20270102.json + ledger/grid
python3 -m unittest tests.test_luck_test tests.test_gate_v2 tests.test_edge_hunt
```

`tools/luck_test.py` uses the local cached research intraday CSVs in `data/research_intraday/` (not committed); the raw result JSON and this table are committed. Pure research code on committed/ cached data.

