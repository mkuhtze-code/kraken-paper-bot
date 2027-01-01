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

**Status: rejected.**

## 4. Buy and hold (`buy-hold`, benchmark)

**What it does.** Buys at the start of the period and holds to the end. It is
the comparison, not a trading rule; the backtest page already shows buy and
hold beside every result.

**Settings.** None. Shown on the backtest page as the "Buy and hold" stat with
one fee charged.

**Honest evidence.** Used as the benchmark in every test. On the sealed 1d
crypto block buy and hold was −21.4% (median BTC/ETH/XRP) while the trend rule
made +$17.95 per trade. The rule has not been tested as a live bot strategy.

**Status: not tested yet.**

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
- **Backtest page:** the same strategy list appears near the top. Choose a
  strategy to see only its settings and a short status line with its tested
  verdict. Rejected strategies say so before you run them.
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
- A past result on unseen data is not a promise. Only the 1d trend baseline has
  passed unseen data so far, and it is not promoted.
