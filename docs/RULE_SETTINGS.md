# Rule settings reference

This page explains every rule setting used by the **backtest page** and the
**live paper bots**. The same names and defaults come from the shared strategy
list (`strategies.json`). A blank field in the live bot registry means "use the
default" unless a row says otherwise.

## 1. Backtest page settings (per strategy)

### Trend breakout

| Field on the page | Config name | Default | Allowed range | Meaning and effect |
| --- | --- | --- | --- | --- |
| Fast average (bars) | `entry_ma` / `ma_period` | 100 | 2 to 400 | Entry moving average. Longer = fewer entries, slower; shorter = more entries, more false starts. A non-number or out-of-range value is rejected with a message. |
| Slow average (bars) | `exit_ma` | 100 | 2 to 400 | Exit average. Price closing below it exits the trade. |
| Entry lookback (bars) | `breakout` | 55 | 2 to 400 | The close must be above the prior N-bar high. Longer = only strong breakouts. |
| Stop type | `stop_mode` | `atr` | `pct` or `atr` | Percent stop or ATR multiple stop. |
| Stop size | `stop_value` | 3 (ATR) / 5% (pct) | 0.1 to 10 (ATR) or 0.0001 to 0.5 (pct, i.e. 0.01% to 50%) | Bigger stop multiple = fewer stop-outs, smaller position for the same risk. Smaller stop = bigger position, more stop-outs. |
| Risk per trade (%) | `risk_pct` | 1% | 0.01% to 2% | Share of equity risked to the stop. The backtest caps it at 2%. |
| Fee per fill (%) | `fee` | follows the data venue | 0 to 5 | Charged on entry and exit. Filled automatically from the venue of the chosen candle series: Binance spot 0.10%, Coinbase Exchange 0.60% taker, stocks/forex default 0.10%. You can type another number to compare, but the fee line shows the true venue fee. |
| Slippage per fill (%) | `slippage` | 0.0155% (1.55 bps) | 0 to 5 | Charged on every fill against you. Measured per symbol on live bots: BTC 0.30, ETH 0.75, XRP 1.55, SOL 1.32 bps; 1.55 bps where no measured line exists. |
| Slope lookback (fixed on page) | `slope_lb` | 5 | 1 to 60 | Compares the average with N bars ago to check it is rising. |
| ATR period (fixed on page) | `atr_period` | 14 | 2 to 100 | Bars in the ATR average for the stop. |
| Allow trend shorts | `allow_shorts` | off (false) | off or on | Off keeps the long-only rule and today's numbers. On mirrors the long rule for shorts: close below the fast average, a fresh lower low over the `breakout` lookback, and the fast average falling over `slope_lb`. Exit when the close goes back above `exit_ma` or the hard stop above entry is hit. Size from the same risk to the stop; fees and slippage are charged against the position on both sides, and fills are at the next candle open, the same as longs. A simple borrow cost of **0.03% of the short notional per calendar day** (about 10.95% a year) is charged while the short is open. This rate is a **stated paper assumption**, not a real borrow rate. |

### Forex opening range breakout

| Field on the page | Config name | Default | Allowed range | Meaning and effect |
| --- | --- | --- | --- | --- |
| Band candle size | `band_candle_minutes` | 60 | 15, 60 or 240 | The last two candles of the previous day before the open make the band. |
| Stop mode | `stop_mode` | `band` | `band` or `atr` | Other side of the band, or an ATR multiple. |
| ATR multiple for stop | `stop_atr` | 1.5 | 0.1 to 10 | Stop distance when stop mode is ATR. |
| ATR period | `atr_period` | 14 | 2 to 100 | Bars in the ATR average. |
| Exit | `exit_mode` | `day_close` | `day_close`, `target_1.5`, `target_2`, `target_3` | Exit at the day close or at a fixed multiple of the stop. |
| Max band width (ATR) | `max_band_atr` | 6.0 | 0.5 to 50 | Skips days when the band is too wide. |
| Risk per trade (% of pair wallet) | `risk_pct` | 1% | 0.01% to 2% | Risked to the stop; size follows stop distance, capped at 1x cash. |
| Slippage per fill (%) | `slippage` | 0.05% | 0 to 5 | Added to the fixed spread estimate (EUR/USD 0.8, GBP/USD 1.2, USD/JPY 1.0 pips). No taker fee. |

### Day trading

The interactive backtest above stays the long-only trend rule unless **Allow
trend shorts** is turned on (off by default). With shorts on, short trades
mirror the long rule and pay the stated 0.03%-per-day borrow assumption on the
short notional. Day trading is shown in the precomputed table on the backtest page (entry variants `current`,
`confirm2`, `fresh4h`; exit variants `filter_flip`, `target_1.5`, `target_2`,
`target_3`, `trail_4h`, `time_8`, `time_16`, `time_32`). Only `current` and
`confirm2` entries and `filter_flip` exit run live.

## 2. Live bot settings

| Registry field | Default when blank | Allowed values | What it does |
| --- | --- | --- | --- |
| `strategy` | `trend` | `trend`, `daytrade`, `orb` | Which rule family the bot runs. Old bots with no key keep the trend rule. The strategy library maps each friendly strategy id to one of these engine rules. |
| `market` | required | crypto, stock, forex | Market of the bot. |
| `symbol` / `symbols` | required | from the supported list | One or more pairs. One bot can watch several assets. |
| `timeframe` | 4h crypto, 1d stock/forex | 15m, 1h, 4h, 1d | Candle size checked. Day trading and ORB need 15m. Stock is 1d only. |
| `data_source` | kraken crypto, yahoo stock/forex, histdata forex intraday | as supported | Where live prices come from. It also sets the live fee model (Kraken 0.40% maker / 0.80% taker; Binance 0.10%/0.10%; Yahoo/HistData default 0.10%/0.10%). The protected median test bot keeps Binance 0.10%/0.10%. |
| `wallet` | 10000 | greater than 0 | Starting paper money. |
| `risk_mode` | `pct` | `pct` or `usd` | Risk a share of equity or a fixed dollar amount per trade. |
| `risk_value` | 0.01 (pct) or 250 (usd) | above 0; pct at most 0.10 | Risk per trade. The stop distance sets the position size; size is cut to the leverage ceiling and 1.6x liquidation gap. |
| `leverage` | 2 | 1 to `leverage_max` | Most leverage the calculator may use. 1 means no borrowing. |
| `leverage_max` | 5 | 1 to 50 (crypto), 1 to 5 (stock/forex) | Per-bot ceiling. Above 50 rejected. |
| `maker_entry` | false | true or false | True = limit at the signal price, filled only if a later candle trades through within 3 candles, otherwise cancelled. False = taker entry. |
| `slippage_mode` | measured for crypto bots, none for stock/forex and exempt test bots | `measured` or `none` | Measured = measured $10k p90 slippage per fill by symbol; none = 1.55 bps default. |
| `allow_shorts` | false | true or false | Trend rule only. Default false keeps every bot on the long-only rule with the same numbers. True lets the bot also go SHORT on the mirror rule: close below the fast average, a fresh lower low over the `breakout` lookback, and the fast average falling over `slope_lb`; exit when a close goes above `exit_ma` or the 2-ATR stop above entry is hit. A simple borrow cost of **0.03% of the short notional per calendar day** (about 10.95% a year) is charged while a short is open. This rate is a **stated paper assumption**, not a real borrow rate. Bot logs show `No entry: ...` for the long side and `No short: ...` for the short side; the dashboard shows SHORT on the bot card and in the trade feed. Only `challenge-50-to-1000` has it on. |
| Rule overrides (`ma_period`, `exit_ma`, `breakout`, `slope_lb`, `stop_mode`, `stop_value`, `atr_period`) | profile defaults (100/100/55/5/ATR/3/14 for crypto) | `ma_period`, `exit_ma`, `breakout` 2 to 400; `slope_lb` 1 to 60; `atr_period` 2 to 100; `stop_value` 0.1 to 10 (ATR) or 0.0001 to 0.5 (pct) | Hand-written rule fields load exactly as written (top level of the bot in `data/bots.json` or inside a `settings` object). Out-of-range values are ignored and the profile default is used. |
| `day_entry` | `current` | `current`, `confirm2`, `fresh4h` | Day trading only. Only `current` and `confirm2` run live. |
| `day_exit` | `filter_flip` | `filter_flip` live | Day trading only; the other exits are backtest-only. |
| `duration_days` | no limit | greater than 0 or blank | Stops the bot when the time is up. |
| `loss_cap_usd` | no cap | greater than 0 or blank | Stops the bot when losses reach the cap. |
| `enabled` | true | true or false | Off bots are not checked. |
| `paused` | false | true or false | Paused bots are not checked. |
| `note` | empty | text | Short label shown under the bot name. |

## 3. Fees and slippage

- **The fee follows the venue of the data, never one flat rate.** Binance
  altcoin 15m candles: 0.10% maker / 0.10% taker. Coinbase Exchange
  BTC/ETH/XRP candles: 0.40% maker / 0.60% taker. Yahoo and HistData series:
  0.10% / 0.10% default assumption. Forex ORB: fixed spread estimate, no taker
  fee. Kraken live bots: 0.40% maker / 0.80% taker. Full table and sources:
  `docs/FEE_AUDIT.md`.
- **Fees are charged on both entry and exit** in the backtest and live fills.
- **Short borrow (paper assumption).** When `allow_shorts` is on, a simple
  daily borrow cost of 0.03% of the short notional per calendar day (about
  10.95% a year) is charged while the short is open. This is a stated
  assumption, not a real borrow rate. It is included in the trade's PnL and
  shown on the bot card and trade record.
- **Slippage** is charged on every fill against us. Live crypto bots use the
  measured table (BTC 0.30, ETH 0.75, XRP 1.55, SOL 1.32 bps; 1.55 bps default).
  The backtest page default is 1.55 bps (0.0155%) and can be edited to compare.
- **Next-open fills.** A signal on a closed candle fills at the next candle's
  open plus slippage. A gap through the stop fills at the open, not the stop
  price.
- **Fee on the backtest page when the asset changes** is refilled from the new
  asset's venue. The fee line shows the venue name and source. Typing another
  fee overrides only that run; it is not saved to any bot.

## 4. What happens when a value is left blank or bad

- Blank optional bot fields use the defaults above.
- Bad values (out-of-range stop, average shorter than 2 bars, non-numeric
  leverage, wrong timeframe for a strategy) are rejected with a clear message
  when creating, editing or saving a bot.
- On the backtest page, bad values show a message in the status line and the
  run does not start.
