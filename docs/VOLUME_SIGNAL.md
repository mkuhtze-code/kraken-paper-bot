# Volume-backed breakout and volume confirmation signal

Live update: 2027-01-02. The volume-backed daily breakout rule that passed an
unseen test now runs on two paper bots. The older volume-gate research below is
kept as history.

## Live rule: volume-backed daily breakout

Bots: `volume-breakout-btc` (BTC/USD) and `volume-breakout-eth` (ETH/USD).
Both are paper bots with $10,000 each, daily candles, Binance spot data, and
1x leverage. Each bot has its own wallet and one position per coin.

The rule uses exactly the setting that passed the unseen test. It is not
re-tuned or widened:

- Long only, on closed daily candles, one position per coin.
- Entry: the daily close is above the prior 55-day high AND the signal day's
  volume is above 1.5 times the average volume of the last 20 closed days.
  Both tests use closed candles only. The signal is on the daily close, and
  the buy fills at the next daily open with measured slippage.
- Exit: a daily close below the 20-day average queues a sale at the next daily
  open with measured slippage. The hard stop is 1.5 times ATR(14) at the signal
  day, set at entry and never moved. A gap through the stop exits at the open.
- Costs: Binance spot 0.10% maker / 0.10% taker. These bots use taker fills and
  measured slippage (BTC 0.30 bps, ETH 0.75 bps per fill).
- Sizing: 1% of that bot's equity risked at the stop, 1x leverage, no
  borrowing. The position is capped by the bot's cash.
- Daily path: a daily candle closes once a day. The bot checks the volume
  condition on closed daily candles only and logs a plain reason on every
  check. A rerun on the same closed candle logs a skip and cannot trade the
  same candle twice.

### Honest expectation

- Plan for about **7 to 8 trades in 6 months across both coins**. Trading is
  bursty: quiet weeks can pass with no trade. The sealed unseen block made 9
  trades in 18 months across both coins (5 BTC, 4 ETH), so it can be slower.
- Unseen test (sealed block 2025-07-01 to 2026-12-29, the result that passed):
  - BTC: 5 trades, 60.0% win rate, +$22.62 average per trade after fees,
    +1.13% return on the $10,000 test wallet, worst drawdown 2.88%.
  - ETH: 4 trades, 75.0% win rate, +$93.93 average per trade after fees,
    +3.76% return on the $10,000 test wallet, worst drawdown 2.36%.
  - Across both: median +$58.28 per trade, 67.5% win rate, and median worst
    drawdown 2.6%. The unseen test charged the true Coinbase 0.60% taker fee
    on the Coinbase daily candles; the live paper bots charge Binance 0.10%.
    The test made 9 trades across both coins, so the sample is thin.
- For context, the prove block made 23 trades across both coins (BTC +15.53%,
  ETH +8.38%), and tune made 44 trades (BTC +42.04%, ETH +40.95%). Drawdowns
  there were 3.7% to 18.1%. A past result on unseen data is not a promise.

## How the live rule is wired

- Live runner: `runner.py` has `_tick_symbol_volume`, selected by the
  `volume-breakout` strategy. The rule checks live in `rules.py`:
  `evaluate_volume_entry`, `evaluate_volume_exit`, `volume_min_candles`.
- Profile: `crypto-volume-breakout` in `profiles.py` (daily, 55-day high, 20-day
  volume average, 1.5 factor, 20-day exit average, 1.5 x ATR(14) stop, 1% risk).
- Backtester: `bt_engine.py` and `docs/backtest-engine.js` accept
  `strategy: "volume-breakout"` (or the strategy id `crypto-volume-breakout`)
  with the same settings, next-open fills and next-open exit below the 20-day
  average. The backtest page lists the strategy by name.
- Data source: `binance` (closed daily candles with volume). `BinanceSource.daily`
  returns closed 1d candles and drops the unfinished day.

## Older research: volume confirmation gate (2027-01-01)

This earlier study tested a volume gate on the trend rule. It was rejected and
does not change the live bots. It is kept below as history.

A trend or day entry only fires when the signal candle's volume is above the
simple average of the last N closed candles ending at the signal candle, times
a factor. Optional direction agreement: the signal candle volume must also be
above the previous candle's volume, and the close must be at or above the open
(long).

- Volume lookback: 20 or 50 bars.
- Factor: 1.0, 1.2 or 1.5.
- Direction agreement: off or on.
- No lookahead: only bars closed at or before the signal bar are read.
- Fill rule unchanged: signal on the close, fill at the next candle open plus
  slippage.

The gate is an optional off-by-default switch in `bt_engine.py`,
`docs/backtest-engine.js` and `tools/research.py` (`volume_gate`,
`volume_lookback`, `volume_factor`, `volume_direction`).
`python3 tools/research.py --volume-check` prints the data check.

### Data check

| Series | Timeframe | Volume | Result |
| --- | --- | --- | --- |
| `data/backtest/{ADA,AVAX,BCH,DOGE,DOT,LINK,LTC,SOL}USD_15.csv` | 15m | 108,000 bars, no zero bars | usable (not run) |
| `data/backtest/{BTC,ETH,XRP}USD_240.csv` | 4h | full history, no zero bars | usable, run |
| `data/backtest/{BTC,ETH,XRP}USD_1440.csv` | 1d | full history, no zero bars | usable, run |
| `data/backtest/{BTC,ETH,XRP}USD_15.csv` and `_60.csv` | 15m, 1h | 12 / 4 zero-volume bars | skipped (zero volume) |
| `data/backtest/AAPL,AMZN,GOOGL,META,MSFT,NVDA,SPY_1440.csv` | 1d | all zero | skipped |
| `data/backtest/EURUSD,GBPUSD,USDJPY` (daily and 15m) | 1d, 15m | all zero | skipped |
| `docs/data/backtest/*.json` | all | no volume field | skipped |

The day rule has no usable series with volume, so the day family is
**rejected as not testable** on current data. No volume was guessed or filled.

### Trend family results

Fixed base trend settings (50-bar entry average, 20-bar breakout, 5-bar slope,
20-bar exit average, 5% stop), single coin per run, Coinbase Exchange taker
0.60% per fill, 1.55 bps slippage per fill. Series: BTC, ETH, XRP on 4h and 1d.
Blocks: tune 2016-06-01 to 2022-12-31, prove 2023-01-01 to 2025-06-30, sealed
2025-07-01 to 2026-12-29. 12 gated variants vs 1 ungated baseline per series.

| Block | Case | Variants | Median return after fees | Beat fees | Beat holding | Spread | Worst drawdown |
| --- | --- | --- | --- | --- | --- | --- | --- |
| tune | without gate | 6 | +31.59% | 100% | 33.3% | 78.86 | 16.74% |
| tune | with gate | 72 | +27.02% | 100% | 33.3% | 70.22 | 18.40% |
| prove | without gate | 6 | +5.14% | 66.7% | 0.0% | 31.82 | 14.19% |
| prove | with gate | 72 | +3.04% | 66.7% | 0.0% | 31.90 | 15.17% |
| sealed | without gate | 6 | +0.88% | 66.7% | 100% | 18.19 | 13.11% |
| sealed | with gate | 72 | +1.18% | 66.7% | 100% | 18.64 | 12.04% |

### Distribution and verdict

- **Trend: REJECT.** The gate lowers the median in tune (+27.02% vs +31.59%)
  and in prove (+3.04% vs +5.14%), and the share of variants that beat fees does
  not change. The sealed median is only slightly higher (+1.18% vs +0.88%) and
  every variant "beat holding" there only because BTC, ETH and XRP fell in that
  block. No broad cluster qualified.
- **Day: REJECT (not testable).** No day-rule series has usable volume.

## Limits

- The live rule's unseen evidence is thin: 9 sealed trades across two coins.
  It is a slower rule than the failed intraday families. It is not a promise.
- The live paper bots charge Binance 0.10%/0.10% fees with measured slippage.
  The passed test used Coinbase 0.60% taker fees because those daily candles
  came from Coinbase; the same rule was more expensive to run there, not less.
- Older volume-gate research ran on 4h and 1d BTC/ETH/XRP only. The 15m
  altcoin series were not run for the gate. The volume-backed breakout study
  did run 15m altcoins and rejected them there (`docs/STRATEGY_IDEAS_2027_01.md`).
