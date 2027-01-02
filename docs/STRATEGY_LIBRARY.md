# Strategy library

Every rule the platform can run is a named strategy with a stable id, its own
settings schema, the markets and timeframes it suits, and an honest status from
the research we have already done. The same list (exported from `strategies.json`
to `docs/data/strategies.json`) is used by the bot create/edit form, the bot
page and the backtest page, so a bot and a backtest cannot drift apart.

Status labels used in this doc:

- **passed on unseen data**: made money after fees at the true venue fee on the
  tune, prove and sealed blocks.
- **rejected**: tested honestly and failed (loses after fees, fails the unseen
  block, or fails the robustness tests / 25% drawdown limit).
- **not tested yet**: not yet tested honestly on unseen data.

A bot that stores no strategy key keeps the current default rule
(`trend-breakout`, the trend rule). No live bot's saved settings were changed
to create this library.

## Backtest page picker: exact passing list

The backtest page offers only strategies that passed the unseen test (Gate V2)
and that the page engine can actually run. The pickable list is exactly:

1. `trend-breakout` (Trend breakout)
2. `crypto-volume-breakout` (Crypto volume breakout, daily crypto)
3. `crypto-pinbar` (Crypto pin bar at a level, 1d and 4h)
4. `fifty-ema-breakout` (50 EMA breakout pullback)

Every rejected strategy stays in the library and its research files stay as a
written record, but it is not in the backtest picker, not in any bot create or
edit picker, and no bot can be created from it: `trend-volume-gated`,
`daytrade`, `orb`, `crypto-vwap`, `crypto-funding-extreme`,
`crypto-oi-extreme`, `crypto-rsi-divergence`, `forex-session-breakout`,
`forex-support-resistance`, `forex-ema-pullback`. `buy-hold` is only the
benchmark column on results, never a pickable strategy. A rejected family only
returns by passing Gate V2 (`docs/GATE_V2.md`); nothing was relabelled passed.
`fifty-ema-breakout` is pickable on the backtest page, but it remains
`bot_available: false`: the live paper bot runner does not use this rule yet.
`crypto-pinbar` is pickable on the page and can be used for live paper bots.

## 1. Trend breakout (`trend-breakout`)

**What it does.** Long only. Buys when a closed candle closes above its moving
average, above the prior N-bar high, and the average is rising. Exits when a
candle closes below the exit average, or on the stop. Entry fills at the next
candle open plus slippage.

**Settings** (backtest names in brackets):

| Setting | Default | Range | What changing it does |
| --- | --- | --- | --- |
| Entry average, bars (`ma_period`) | 100 (1d/4h), 75 on some bots | 2 to 400 | Longer average = fewer, slower entries and fewer whipsaws; shorter = more signals and more false starts. |
| Exit average, bars (`exit_ma`) | 100 | 2 to 400 | Longer exit average holds longer and gives back more profit before exiting; shorter exits sooner. |
| Breakout lookback, bars (`breakout`) | 55 | 2 to 400 | Must be a fresh N-bar high. Shorter = more entries; longer = only strong breakouts. |
| Slope lookback, bars (`slope_lb`) | 5 | 1 to 60 | Compares the average with N bars ago. Shorter reacts faster; longer is stricter. |
| Stop type (`stop_mode`) | ATR | Percent or ATR | Percent = fixed percent below entry. ATR = multiple of average true range (normal bar size). |
| Stop size (`stop_value`) | 3 x ATR | 0.0001 to 0.5 (percent) or 0.1 to 10 (ATR) | A bigger stop multiple means fewer stop-outs but a smaller position for the same 1% risk. A tighter stop means a larger position and more stop-outs. |
| ATR period (`atr_period`) | 14 | 2 to 100 | Bars in the ATR average. Longer = smoother, slower stop. |

**Markets and timeframes.** Crypto (BTC, ETH, XRP; altcoins), stocks (daily) and
forex (daily) on the backtest page. Live bots can use 15m, 1h, 4h or 1d crypto;
stock is 1d only; forex intraday uses HistData bid data.

**Honest evidence.** The 1d rule on BTC and ETH at the true Coinbase Exchange
venue fee (0.60% taker per fill) plus measured slippage: tune 42.3% win rate and
+$190.27 per trade after fees; prove 52.5% and +$123.94; sealed 43.8% and
+$17.95. Maker-only entry does slightly better: 42.3% / +$195.33, 55.8% /
+$128.28, 43.8% / +$22.26 (71, 27 and 14 fills, 0 skipped). Tested setting range
for that retest: 50-bar entry average, 20-bar breakout, 5-bar slope, 20-bar exit
average, 1.5 x ATR stop. 4h was not testable on the clean files (missing bars).
The 15m altcoin trend rule loses after fees in every block at either fee; the
universe scan and learned-threshold grid were rejected (more trades, worse
total); volume-gated trend and every win-rate lever (take profit, trailing,
time exits, confirmation, cooldown, ATR stop, higher-timeframe filter, volume
gate) were rejected. Note: the older research-loop trend 1d winner was rejected
by the robustness attack (gain concentrated in a few weeks, sealed drawdown
32.5%), so treat 1d trend as positive but thin and not promoted.

**Status: passed on unseen data** (1d BTC and ETH only, baseline rule; maker-only
entry slightly better).

## 2. Day trading (`daytrade`)

**What it does.** Crypto only, 15m entries with a 4h trend filter. Can go long
and short. Entry and exit variants already in the engine: entry `current`
(default), `confirm2` (two closes beyond the signal close) and `fresh4h` (first
6 hours after a fresh 4h breakout); exit `filter_flip` (default and the only live
exit). Backtest-only exits tested: `target_1.5`, `target_2`, `target_3`,
`trail_4h`, `time_8`, `time_16`, `time_32`. Stop is 1.5 x ATR(14) or the swing
beyond entry.

**Settings** (live): `day_entry` (current, confirm2, fresh4h), `day_exit`
(filter_flip live), risk (default $250 per trade in the demo bot), leverage,
timeframe fixed at 15m.

**Honest evidence.** At the true Binance 0.10% taker fee plus slippage on the
eight altcoin 15m files: baseline medians tune 27.1% win / −$12.15 per trade,
prove 28.3% / −$14.86, sealed 24.1% / −$15.32; drawdown 40% to 45%. Maker-only
entry is no better (26.8% / −$13.68, 27.4% / −$16.13, 24.2% / −$15.52). The old
wrong Coinbase 0.60% fee made it look worse (−$28.82 / −$34.65 / −$42.06) but
the true fee did not turn it positive. Take-profit 1.0x lifts win rate to about
47% while money per trade stays negative and drawdown rises to 52–66% (a clear
fake win rate). No exit or entry lever qualified.

**Status: rejected.**

## 3. Forex opening range breakout (`orb`)

**What it does.** Forex only, 15m bid data from HistData. Day open is 22:00 UTC
(17:00 New York standard; about 11:00 NZ in summer). The band is the high/low
of the last two candles of the previous day. Enters on the first 15m close
outside the band after the open; one trade per pair per day; no re-entry after
a stop. Stop is the other side of the band or ATR x 1.5; target is a fixed
multiple of the stop or exit at the day close. Cost is a fixed spread estimate
per pair (EUR/USD 0.8, GBP/USD 1.2, USD/JPY 1.0 pips) plus 0.05% slippage per
fill; no taker fee. The FX ask is modelled, not real quote history.

**Settings** (backtest): `band_candle_minutes` (15/60/240), `stop_mode`
(band/atr), `stop_atr` (1.5 default), `atr_period` (14), `exit_mode`
(day_close, target_1.5, target_2, target_3), `max_band_atr` (6.0), `risk_pct`
(1%), `slippage` (0.05%).

**Honest evidence.** All 24 tested settings lose money after the spread and
slippage. The default rule has a median return of −72.57% across EUR/USD,
GBP/USD and USD/JPY; the sealed slice confirms the loss; no proposal was made.

**Status: rejected.** Not pickable on the backtest page and no bot can be created from it.

## 4. Crypto pin bar at a level (`crypto-pinbar`)

**What it does.** Long or short pin bar at a confirmed swing or prior day/week
level on crypto 1d or 4h candles. A bullish pin has a long lower wick (at least
`wick_ratio` x body and 60% of range), closes in the top third, sits above the
trend average, and tests a lower level. A bearish pin mirrors this. The hard
stop is `stop_atr` x ATR(14) beyond the pin; the exit is a close beyond the
exit average, filled at the next open. Same rule as `rules.py`, now implemented
in the page engine (`docs/backtest-engine.js`) and Python engine (`bt_engine.py`).

**Settings**: `pivot_n`, `wick_ratio`, `trend_ma`, `exit_ma`, `stop_atr`,
`atr_period` (1d defaults: pivot 3, wick 2.0, trend 20, exit 20, stop 0.25 ATR,
ATR 14; 1x, 1% risk, long and short).

**Honest evidence.** Passed Gate V2 on sealed unseen daily candles across BTC,
ETH, SOL, XRP, BNB, DOGE and ADA (pooled): 91 trades, 7 symbols, profit factor
2.307, net return +8.37%, average trade +$64.36, worst drawdown 9.60%. A 4h grid
setting also passed Gate V2. See `docs/GATE_V2.md` and `docs/GATE_V2_RESULTS.md`.
The live paper bot `pinbar-level-1d` runs the daily setting.

**Status: passed on unseen data.** Pickable on the backtest page on crypto 1d
and 4h; usable for live paper bots.

## 5. Buy and hold (`buy-hold`, benchmark)

**What it does.** Buys at the start of the period and holds to the end. It is
the comparison, not a trading rule; the backtest page already shows buy and
hold beside every result.

**Settings.** None. Shown on the backtest page as the "Buy and hold" stat with
one fee charged.

**Honest evidence.** Used as the benchmark in every test. On the sealed 1d
crypto block buy and hold was −21.4% (median BTC/ETH/XRP) while the trend rule
made +$17.95 per trade. The rule has not been tested as a live bot strategy.

**Status: not tested yet.**

## 6. Strategy ideas tested 2027-01-01 (record and rejected list)

Full rules, settings grids and per-split tables are in
[`docs/STRATEGY_IDEAS_2027_01.md`](STRATEGY_IDEAS_2027_01.md). None of these is a
live bot engine strategy; rejected ideas are hidden from the bot create/edit
pickers (`bot_available: false`) and from the backtest picker. They stay in the
registry and their research files stay as a written record. `crypto-volume-breakout`
passed and is pickable; `fifty-ema-breakout` passed weakly and is pickable on
the backtest page only (`bot_available: false`).

| Id | Idea | Tested on | Status | Verdict in plain words |
| --- | --- | --- | --- | --- |
| `crypto-volume-breakout` | Close above prior N-bar high and volume above its 20-bar average times a factor; exit below the exit average or ATR stop | Crypto 15m and 1d; **pass on 1d BTC/ETH only** | **passed on unseen data** | 1d: all 8 settings positive in all three blocks; grid median +$217.68 / +$149.93 / +$54.75 per trade; sealed beats trend (+$17.95) and buy-and-hold. Exact passing setting: breakout 55, volume factor 1.5, exit average 20, stop 1.5 x ATR(14) (cluster breakout 20-55, factor 1.5-2.0, exit 20). 15m rejected. Live on the volume-breakout-btc and volume-breakout-eth paper bots; see docs/VOLUME_SIGNAL.md. |
| `crypto-vwap` | Rolling VWAP cross from candles; long above, short below, exit opposite cross | Crypto 15m and 1d | rejected | 15m loses every block; 1d fails prove and the 25% drawdown limit and trails trend. |
| `crypto-funding-extreme` | Funding average at trailing 90-day high/low percentile: short crowded longs, buy crowded shorts | Crypto 1d BTC/ETH | rejected | Loses every block; 0 of 12 settings positive in all three blocks. |
| `crypto-oi-extreme` | Open-interest change at trailing 90-day high percentile with price direction: fade the crowded side | Crypto 1d BTC/ETH | rejected | Loses every block; 0 of 12 settings positive in all three blocks. |
| `crypto-rsi-divergence` | RSI swing divergence with W-bar pivots and a 60-bar lookback | Crypto 15m and 1d | rejected | Loses every block on 15m and 1d; 0 settings positive in all three blocks. |
| `forex-session-breakout` | First 15m close outside the prior 4/8-hour range at London (07:00 UTC) or New York (13:30 UTC) open | Forex 15m | rejected | Loses every block; rollover variant also loses. |
| `forex-support-resistance` | Fade a test of yesterday high/low or a 100-pip round number when the bar closes back on the same side | Forex 15m | rejected | Loses every block for both modes. |
| `forex-ema-pullback` | 20/50 EMA trend pullback to EMA20/EMA50, exit on EMA50 cross | Forex 15m | rejected | Loses every block; fees and spread dwarf the bar range. |
| `fifty-ema-breakout` | 50 EMA fresh breakout, N candle pullback, buy close above pullback high, stop pullback low or 1.5 x ATR(14), exits tested separately | Crypto BTC/ETH/XRP 15m-1d, SOL 15m, EUR/USD 1d, US stocks 1d | **passed on unseen data (weak)** | Only NVDA 1d (`max_hold_3`) and AAPL 1d (`max_hold_5`) passed all three slices: sealed +1.05% / +1.19% on 11 / 16 trades, PF 1.26 / 1.28, but both trail buy and hold. All crypto and other series failed or were too thin. Pickable on the backtest page now; no live paper bot uses it yet (`bot_available: false`). See [`docs/FIFTY_EMA_BREAKOUT.md`](FIFTY_EMA_BREAKOUT.md). |

Stock relative volume, stock opening-range breakout, stock VWAP reclaim and news
gaps, and forex economic releases could not be tested: the repo has no stock
volume, no intraday stock bars, no earnings calendar and no economic calendar.
The data each one needs is listed in
[`docs/STRATEGY_IDEAS_2027_01.md`](STRATEGY_IDEAS_2027_01.md).

## Other named rules already in the engines (research catalogue)

These families exist in the research loop or research harnesses. None are live
strategies and none are offered as a bot strategy.

| Rule | What it is | Evidence | Status |
| --- | --- | --- | --- |
| Regime filter (`regime`) | Hold while daily close is above an N-day average; exit below it | Crypto research run: sealed median +6.22% vs hold −21.43%; stock NVDA sealed −49.00% vs hold +14.12%. Not robustness-tested, not wired into live or the backtest page. | not tested yet |
| Cross-sectional momentum (`xsec`) | Hold the strongest coins in a basket | No setting made money after fees on both tune and prove (`docs/CROSS_SECTIONAL.md`). | rejected |
| Funding carry (`carry`) | Long when funding is very negative, short when very positive | No setting made money on tune and prove (`docs/FUNDING_CARRY.md`). | rejected |
| Open interest (`oi`) | Enter when a trend and an OI quadrant agree | Best setting is a lone spike; fails the plateau rule (`docs/FUNDING_CARRY.md`). | rejected |
| Volume-confirmed trend | Trend entry only when signal-bar volume is above its rolling average by a factor | Lower median than no gate in tune (+27.02% vs +31.59%) and prove (+3.04% vs +5.14%) (`docs/VOLUME_SIGNAL.md`). | rejected |
| Mean reversion (stretch, Bollinger band, RSI) | Buy stretched moves back toward the average | Every family loses after fees; drawdown 49–100% (`docs/MEAN_REVERSION.md`). | rejected |
| Maker-first / cascade / spread capture / time-of-day | Execution edge on real order flow | All rejected; costs are dominated by fee, not slippage (`docs/EXECUTION_EDGE.md`). | rejected |

## How to pick and change a strategy

- **Phone dashboard:** Create bot or a bot's Manage tab. Pick the strategy
  first; only that strategy's settings are shown. Saving stores the strategy
  id with the bot. Old bots with no strategy key keep the trend rule unchanged.
- **Backtest page:** only the four passed, runnable strategies appear near the
  top: `trend-breakout`, `crypto-volume-breakout`, `crypto-pinbar` (1d and 4h)
  and `fifty-ema-breakout`. Choose one to see only its settings and status line.
  Rejected strategies are not in the picker; the page blocks them with a plain
  message if selected by an old link, and it never runs a different rule under
  a strategy's name.
- **Auto-tune and search:** only the chosen strategy's settings are tuned; a
  search never mixes two strategies. Day trading and fixed paper-test bots are
  skipped by the search.

## Limits

- Evidence comes from cached candle data only: no order book, spot only, no
  funding. 15m history starts December 2023 for the altcoins and December 2025
  for BTC/ETH/XRP.
- Fees follow the venue of the candle series (Binance altcoin 15m 0.10%/0.10%,
  Coinbase BTC/ETH/XRP 0.40%/0.60%, stocks/forex 0.10%/0.10%, ORB fixed spread).
  Measured slippage is charged per fill.
- A past result on unseen data is not a promise. On the library list,
  `trend-breakout` (1d BTC/ETH) and `crypto-volume-breakout` (1d BTC/ETH) have
  passed unseen data. `crypto-volume-breakout` runs live on the
  `volume-breakout-btc` and `volume-breakout-eth` paper bots.
