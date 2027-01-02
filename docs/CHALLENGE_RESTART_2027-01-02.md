# Challenge restart on the EDGE HUNT pass (2027-01-02)

Paper only. No real orders, no keys. This documents the restart of the 30-day challenge bot from scratch on the rule that passed the unseen-data test. The old run is archived, not deleted.

## What changed

- Old challenge run (`$50`, BTC/USD 4h rule, 2% risk) was stopped by the owner and archived to `data/archive/challenge-50-to-1000-20270102/` (`state.json`, `log.jsonl`, `README.md`, plus the other old bot files).
- New challenge bot (same id `challenge-50-to-1000` for the stable dashboard URL; name `Challenge 100 to 1000`):
  - start equity `$100.00`, start date `2027-01-03` Pacific/Auckland (= 2027-01-02 UTC, now), end date `2027-02-02` Pacific/Auckland, 30 days
  - 5% risk per trade, 5x leverage (owner sizing)
  - kill floor `$40` (`equity_kill_pct` 0.6): touching `$40` stops the run and marks it dead
  - no auto-pause (challenge is exempt; no silent stop by scorecard/drawdown)
  - shorts allowed (long and short, same as the tested rule)
  - fees (Binance spot 0.10% maker / 0.10% taker), measured slippage and funding maths unchanged; Gate V2 unchanged; `pinbar-level-1d` untouched
- Fresh account state: `data/bots/challenge-50-to-1000/state.json` starts at `$100.00` cash, no positions, no trades, no old log. Old trades do not count in the new scorecard.
- Dashboard challenge card shows the new rule in one plain line, equity, days left, trades, win rate, distance to the `$40` floor and a link to the old run (`archive/challenge-50-to-1000-20270102.html`, also readable from the dashboard card).

## Tested setting source

- EDGE HUNT report: `docs/EDGE_HUNT/2027-01-02.md`
- Registry: `data/edge_hunt/registry.json`, family `session_filtered_1h_entry`
- Rule and study: `docs/MULTI_TIMEFRAME.md`, `data/multi_timeframe_study_20270102.json`
- Code: `tools/edge_hunt.py` (`eval_session`, `SESSIONS`, `session_allows`, `_SessionFilter`) and `tools/multi_timeframe_study.py` (`trend_params`, `SYMBOLS`)
- Pass entry: `data/edge_hunt/latest.json`, family `session_filtered_1h_entry`, settings `{"session": "europe_08_16"}`: 300 pooled unseen trades, symbols with trades 4, PF 1.605, net +24.23%, average trade $32.30, worst drawdown 19.34%, PASS.

## Field-by-field mapping (tested -> live)

Live profile: `profiles.py` `crypto-session-1h`. Bot: `data/bots.json` `challenge-50-to-1000`. `tests/test_challenge_restart.py` asserts every rule field below against the registry and the tested study settings so later edits cannot silently drift the bot into an untested rule.

| Field | Tested source value | Live value | Where |
|---|---|---|---|
| family / setting | `session_filtered_1h_entry`, `session=europe_08_16` | profile `crypto-session-1h`, rule setting `session=europe_08_16` | registry/latest -> `profiles.py`, `data/bots.json` |
| entry timeframe | `timeframe: "1h"`, `confirm_timeframes: []` (1h alone, no confirmation timeframes) | `timeframe: "1h"`, `candle_minutes: 60`, no confirmation filter | registry fixed + study `trend_params("slow_4h_style", "1h", [], "break_even_1r")` |
| entry average | `entry_ma: 100` | `ma_period: 100` | profile / rule setting |
| breakout | `breakout: 55` | `breakout: 55` | profile / rule setting |
| slope lookback | `slope_lb: 5` | `slope_lb: 5` | profile / rule setting |
| entry type | fresh 55-bar high/low (`entry_type: "breakout"` in study) | `entry_type: "breakout"` | study `trend_params` -> profile / rule setting |
| exit average | `exit_ma: 100` | `exit_ma: 100` | profile / rule setting |
| stop | `stop_atr: 3.0`, `stop_mode: "atr"` on ATR(14) | `stop_value: 3.0`, `stop_mode: "atr"`, `atr_period: 14` | registry fixed / profile / rule setting |
| ATR period | `atr_period: 14` | `atr_period: 14` | profile / rule setting |
| break-even | `break_even_after_r: 1.0` (after +1R, stop moves to `entry * (1 + 2 * fee)` long / `entry * (1 - 2 * fee)` short) | `break_even_after_r: 1.0` (`runner._maybe_arm_break_even` uses 2 x the bot's taker fee, 0.20% round trip) | registry fixed / study + `docs/MULTI_TIMEFRAME.md` -> profile / rule setting / live runner |
| session | `session: europe_08_16` = UTC hours start 8 inclusive, end 16 exclusive, applied to the closed 1h signal bar close time (`bar t + 3600s`) | `session: "europe_08_16"`; `runner.SESSIONS` is a copy of `tools.edge_hunt.SESSIONS`; `_session_allows(t + 3600, session)` gates new entries only (exits and stops always run) | registry + `tools/edge_hunt.py` -> profile / rule setting / live runner |
| sides | `allow_shorts: True` (long and short) | `allow_shorts: true`; short is the mirror rule | study `trend_params` -> bot |
| universe | registry `universe: ["BTC","ETH","XRP","SOL"]`; study `SYMBOLS = ("BTC","ETH","XRP","SOL")`; pass `symbols_with_trades: 4` | `symbol: ["BTC/USD","ETH/USD","XRP/USD","SOL/USD"]` | registry/study -> bot |
| data / venue | Binance spot USDT 15m resampled to closed 1h bars | `data_source: "binance"` | registry/study -> bot |
| fees | 0.10% per fill | Binance spot 0.10% maker / 0.10% taker | unchanged platform fee model |
| slippage | measured per symbol: BTC 0.30, ETH 0.75, XRP 1.55, SOL 1.32 bps | `slippage_mode: "measured"` (same per-symbol table) | unchanged platform slippage model |
| borrow / funding | short borrow 0.03%/day; paper funding 8%/year | unchanged platform maths | unchanged |
| exits | plain trend exit on 1h closed candles: long close below 100-bar average, short close above; hard stop 3 x ATR(14) | `exit_ma: 100`, trend break exit on closed 1h candles, hard stop 3 x ATR(14) | study/rules -> live runner |

### What is intentionally different from the research pass (owner sizing, not rule fields)

- The research pass used `risk_pct: 1.0` and `leverage: 1.0` to compare settings under Gate V2. The owner set the live challenge to **5% risk per trade** and **5x leverage**. This changes position size, not the entry, filter, stop, exit or break-even rule fields.
- The research pass fills at the next 1h open. The live paper platform checks every 5 minutes and enters on the first check after the 1h candle closes, at the live ticker price with normal fee/slippage (the existing live convention). Exits and break-even are checked on every live tick; the backtest checks the stop first inside a bar and then arms break-even from that bar's high/low. Both use the same 1R trigger and the same fee-covering stop price.
- `quiet_last`, which was on the old challenge, is **not** part of this tested rule and is not set on the new bot.

## Universe: 4 tested coins, not 7

The request mentioned 7 coins (BTC, ETH, XRP, SOL, BNB, DOGE, ADA) "per the registry". The registry's `session_filtered_1h_entry` family actually lists **4** coins: BTC, ETH, XRP, SOL. The 7-coin universe belongs to other families (`aqr_momentum_ensemble`, `relative_strength_rotation`, `volatility_scaled_breakout`, etc.). The `europe_08_16` pass was computed on those 4 symbols (`symbols_with_trades: 4` in `latest.json` and `docs/EDGE_HUNT/2027-01-02.md`), so the bot trades **BTC/USD, ETH/USD, XRP/USD and SOL/USD** to stay the tested setting. Trading BNB, DOGE or ADA on this `europe_08_16` setting has not been tested on the unseen block; adding them would be a new untested rule variation. Owner decision needed if they want a 7-coin version tested first.

## Archive and reset

- Old run archive: `data/archive/challenge-50-to-1000-20270102/` with `README.md` naming the old BTC/USD 4h rule, dates, the two closed short trades, and the owner-closed long (closed `2027-01-02T14:53:38Z`, PnL `-$0.93`). Old state, log and other files are kept.
- Readable page: `docs/archive/challenge-50-to-1000-20270102.html`, linked from the dashboard card as "Old run (archived, not counted)".
- New run: `data/bots/challenge-50-to-1000/state.json` is a fresh state (`$100.00` starting cash, no positions, empty trade list, no old log). The dashboard snapshot challenge payload reads trades and win rate from the new scorecard only; old trades are not copied into the new state.
- Reset test: `tests/test_challenge_restart.py` checks archive contents and that the new state/scorecard start at `$100`, zero trades, zero return.

## Kill floor

- `equity_kill_pct: 0.6` on a `$100` start gives floor `100 * (1 - 0.6) = $40.00`.
- `runner._enforce_kill_floor` runs before any trade and again after tick marks. When equity touches `$40.00` or below it latches `kill_triggered`, sets `dead: true`, stops the bot (`stop_kind: "kill_floor"`) and logs the reason. Later ticks stay stopped (`STOPPED`) and no new entries are opened. The dashboard shows DEAD / the kill reason and the distance to the `$40` floor.
- Test: `tests/test_challenge_restart.py` checks `$40.01` is not killed, exactly `$40.00` stops and marks dead, and a following tick stays stopped.
