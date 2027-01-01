# Daily profit feasibility: what the bots would need to trade most days and make money

Paper research only. No live bot, fee, risk, leverage, workflow or rule was changed. All exchange pages and APIs below were read on **2026-12-30** (UTC). Numbers with no source are from this repo's cached data and simulators. Unknown means unknown.

**Short answer:**

- **Costs:** a small account pays a **0.20% round trip** on Binance and Bybit spot, **0.40%–0.70%** on OKX, and **0.80%–1.60%** on Kraken Pro Tier 1 and Coinbase Exchange, before slippage and funding. Our paper cost (0.40% taker / 0.16% maker) is not the published Kraken Tier 1 rate; Kraken Tier 1 is **0.40% maker / 0.80% taker** (1.60% taker round trip).
- **Fee sensitivity:** the **day rule** is the only frequent-trade family that is close to fee-bound. Its median tune return goes from **-10.88%** at our paper cost to **+1.63%** at 0.10%/0.05% and **+5.05%** at 0.05%/0.02%; its prove median stays negative (**-3.15%**, **-1.24%**). **Trend** is positive at every fee level. **Cross-sectional, funding carry and ORB are dead anyway** (negative even at 0.05%/0.02%; ORB has no taker fee). **OI** reaches 0.00% but not positive.
- **Daily activity:** no bot profile trades on more than half of all calendar days. The highest is the median ORB setting at **47.2%** of days; the enabled bots trade on **0.5%–38.3%** of days. So **more green days than non-green days is not reachable on all calendar days, whatever the win rate**. Even on days they do trade, green-day share is **2.9%–38.2%**; a majority would need a **43.2%–50.0%** win rate at the observed win/loss sizes.
- **Cheapest next test:** a 4-week paper run of the existing median day rule on a low-fee venue (Binance or Bybit spot, published **0.10% maker / 0.10% taker**) to measure the two things the repo lacks: a verified fee tier and actual fills/trade frequency. Estimated cost: **$0 cash**; about 1–2 days of setup plus 4 weeks. It is a screening test and most likely fails on trade count.

---

## Part A. Published fees, perp funding and spread (read 2026-12-30)

> **Applied to the paper bots and backtest page (2027-01-01 update).** The fee
> now matches the exchange the prices come from. Kraken-priced crypto bots pay
> Kraken Pro Tier 1 **0.40% maker / 0.80% taker** (kraken.com/pro/fees, read
> 2026-12-30). Binance/Bybit-priced bots pay **0.10% / 0.10%**. The backtest
> page's crypto candles are Coinbase Exchange data, so they pay Coinbase
> Exchange **0.40% maker / 0.60% taker** (help.coinbase.com Exchange fees, read
> 2026-12-30); stock and forex series keep the 0.10% / 0.10% default. Entries
> fill at the next candle's open after the signal candle, and crypto bots apply
> the measured per-symbol slippage by default. The protected
> `crypto-day-median` test bot keeps its own rules and fees.

### A1. Spot maker and taker fees, and round-trip cost

Round trip = one entry fee plus one exit fee at the same rate, as a percent of notional. It excludes spread, slippage and funding. The tier shown is the lowest standard tier a small account sits in.

| Venue | Product and tier | Maker fee | Taker fee | Round trip at maker | Round trip at taker | Source (read 2026-12-30) |
|---|---|---:|---:|---:|---:|---|
| **Kraken** | Pro spot, Tier 1 ($0+ 30-day spot volume) | 0.40% | 0.80% | 0.80% | 1.60% | [kraken.com/pro/fees](https://www.kraken.com/pro/fees) |
| Kraken | Pro spot, Tier 2 ($2.5k+) / Tier 3 ($10k+) | 0.30% / 0.22% | 0.60% / 0.38% | 0.60% / 0.44% | 1.20% / 0.76% | [kraken.com/pro/fees](https://www.kraken.com/pro/fees) |
| **Binance** | Spot Regular User (<$1M 30-day volume or ≥0 BNB) | 0.100% | 0.100% | 0.200% | 0.200% | [binance.com/en/fee/schedule](https://www.binance.com/en/fee/schedule), read on the official `binance.info` mirror because the main site returned HTTP 202 with no content from this network |
| **Bybit** | Spot Regular User, crypto pairs | 0.10% | 0.10% | 0.20% | 0.20% | [bybit.com/en/fee/spot](https://www.bybit.com/en/fee/spot) |
| **Coinbase** | Exchange, $0K–$10K 30-day volume | 0.40% | 0.60% | 0.80% | 1.20% | [help.coinbase.com — Exchange fees](https://help.coinbase.com/en/exchange/trading-and-funding/exchange-fees) |
| **OKX** | Spot Standard, Regular user level 0 | 0.20% | 0.35% | 0.40% | 0.70% | [okx.com/fees](https://www.okx.com/fees) |

Notes on the fee table:

- **Kraken:** the page is titled Kraken Pro fees. Instant/app fees are separate and were not read. Our paper assumption (0.40% taker, 0.16% maker) does not match Kraken Pro Tier 1. On Tier 1, a taker round trip costs **1.60%**, twice the paper 0.80%; a maker entry plus taker exit costs **1.20%**, versus 0.56% in the paper model.
- **Binance:** the Regular User row is 0.100% / 0.100%. The table also shows a 25% BNB discount (0.07500% / 0.07500%) and separate USDC pair rates; neither is assumed here.
- **Bybit:** crypto pairs are 0.10% maker / 0.10% taker. Fiat pairs have a separate volume-tiered schedule and are not used here. Bybit Futures Standard Regular User is 0.02% maker / 0.055% taker (0.04% / 0.11% round trip).
- **Coinbase:** the **Coinbase Advanced** fee table at `coinbase.com/advanced-fees` asks for sign-in through the browser and its rates were not readable; Coinbase Advanced fees are **unknown** here. The table uses Coinbase Exchange's public fee schedule ($0K–$10K tier: 60 bps taker, 40 bps maker). Coinbase's help page for Advanced fees also says the rates vary by tier and are shown when signed in.
- **OKX:** Standard Spot tab, Regular user level 0. Volume bucket is <$100,000. The table also shows a Stablecoins tab not used here.
- **Kraken perps:** Pro futures Tier 1 is 0.02% maker / 0.05% taker (0.04% / 0.10% round trip), from the same Kraken page. This is separate from spot.

### A2. Perp funding cost per 8 hours (live snapshot)

One funding interval is paid only while a perp position is open. Long pays a positive rate; short receives it (and the reverse for a negative rate). This is one live snapshot, not an average.

| Venue | Contract | Funding per 8h | Cost per $10,000 notional per 8h | Source and note (read 2026-12-30) |
|---|---|---:|---:|---|
| **Kraken** | PF_XBTUSD | +0.00104% | $0.10 | [futures.kraken.com tickers](https://futures.kraken.com/derivatives/api/v3/tickers): `relativeFundingRate` = 1.0435070833333e-05 per interval; next prediction +0.000925%. `fundingRateCoefficient` = 8 on the instrument. |
| **Binance** | BTCUSDT | +0.0100% | $1.00 | [binance.info premiumIndex](https://www.binance.info/fapi/v1/premiumIndex?symbol=BTCUSDT): `lastFundingRate` = 0.00010000. Binance main API was geo-blocked from this network. |
| **Bybit** | BTCUSDT | +0.00762% | $0.76 | [CoinGecko derivatives](https://api.coingecko.com/api/v3/derivatives?include_tickers=unexpired): Bybit (Futures) BTCUSDT `funding_rate` = 0.007619. Bybit's own API returned a CloudFront geo-block. |
| **OKX** | BTC-USDT-SWAP | +0.00105% | $0.10 | [OKX funding-rate API](https://www.okx.com/api/v5/public/funding-rate?instId=BTC-USDT-SWAP): `fundingRate` = 0.0000104680035154. |
| **Coinbase** | BTC perp | unknown | unknown | No public Coinbase perp funding value was found: Coinbase International's API redirected to Deribit from this network, and the Coinbase brokerage endpoint required auth. |

Funding is small next to fees at these rates: $0.10–$1.00 per $10,000 per 8h. A position held for a day pays about 3 intervals, or $0.30–$3.00 per $10,000. The fees in A1 are the larger cost.

### A3. Spread we can expect

Live top-of-book spread in basis points (bps), one snapshot on 2026-12-30 around 09:51 UTC, from each venue's public order-book API. Bybit's API was geo-blocked, so its live spread is unknown. "Measured median" is the 2025–2026 Binance USDT-M **perp** tape estimate from `docs/EXECUTION_EDGE.md`; it is not spot and not Kraken.

| Symbol | Kraken spot | Coinbase Exchange spot | Binance spot | OKX spot | Bybit spot | Measured median spread, Binance perp (bps) |
|---|---:|---:|---:|---:|---:|---:|
| BTC/USD | 0.021 | 0.002 | 0.002 | 0.021 | unknown | 0.012 |
| ETH/USD | 0.064 | 0.827 | 0.064 | 0.064 | unknown | 0.046 |
| XRP/USD | 0.132 | 1.325 | 1.323 | 1.323 | unknown | 0.597 |
| SOL/USD | 1.661 | 1.661 | 1.659 | 1.659 | unknown | 0.744 |

Read as an order of magnitude, not a promise: top-of-book spreads are one moment and widen in stress. BTC and ETH spreads are fractions of a basis point on most venues here; XRP and SOL are around 0.1–1.7 bps. The measured tape spread is a rough estimate (EXECUTION_EDGE calibration says the tape method can be several times high or low by symbol). Slippage in Part B is measured against mid, so it already includes half-spread plus impact; do not add these spreads a second time.

Sources for the live order books: Kraken `api.kraken.com/0/public/Depth`, Coinbase Exchange `api.exchange.coinbase.com/products/*/book?level=1`, Binance `data-api.binance.vision/api/v3/ticker/bookTicker`, OKX `www.okx.com/api/v5/market/books`.

---

## Part B. Fee sensitivity re-run of the saved settings

### Method

- Families: day rule (671 saved settings), trend 4h (4,455), trend 1d (5,283), forex ORB (24 settings), cross-sectional (144), funding carry (72), OI regime (48). No rule or parameter was changed. The sealed block was not opened.
- Cost levels: **0.40% taker / 0.16% maker** (current paper), **0.10% / 0.05%**, **0.05% / 0.02%**.
- Slippage: measured $10k p90 from `docs/EXECUTION_EDGE.md` instead of the old 5 bps flat. Per coin: BTC **0.30 bps**, ETH **0.75 bps**, XRP **1.55 bps**, SOL **1.32 bps**. Day, carry and OI use the value for each coin. Trend and cross-sectional take one portfolio input; they use **1.55 bps** (the largest measured p90). For cross-sectional coins with no measured line (ADA, AVAX, BCH, DOGE, DOT, LINK, LTC), the same **1.55 bps** is used as a stated proxy, not a new measurement.
- Forex ORB has no taker/maker fee in its rule (cost is fixed spread 0.8/1.2/1.0 pips plus 5 bps slippage). `EXECUTION_EDGE.md` measured no FX slippage, so the old 5 bps stays and is **unknown for FX**; the three fee levels therefore give the same ORB result. This is a data gap, not a claim that FX slippage is 5 bps.
- For each setting, block return is the median across the coins in that family (the same scoring as the saved runs). The table reports the median of those setting returns and how many settings are positive.
- Script: `node tools/daily_profit_report.js --part B` (runs all families; `--family day` etc. runs one).

Block dates: day tune 2025-12-30 to 2026-06-30, prove 2026-06-30 to 2026-09-29. Trend 4h/1d tune 2016-06-01 to 2021-09-14, prove to 2024-05-07 (4h) / 2024-05-06 (1d). ORB tune 2021-01-03 to 2023-12-09, prove to 2025-05-27. Cross-sectional tune 2023-12-01 to 2025-06-15, prove to 2026-03-23. Carry tune 2020-01-06 to 2023-06-19, prove to 2025-03-10. OI tune 2021-12-02 to 2024-06-01, prove to 2025-08-31. Return lengths differ by block, so compare signs and fee levels within a row, not across families.

| Family (settings) | Fee level (taker / maker) | Median tune | Median prove | Positive tune | Positive prove | Positive both blocks | Turn point |
|---|---:|---:|---:|---:|---:|---:|---|
| Day rule (671) | 0.40% / 0.16% | -10.88% | -9.39% | 136 (20.3%) | 87 (13.0%) | 66 (9.8%) | Tune turns positive at 0.10/0.05; prove never (best -1.24%) |
| Day rule (671) | 0.10% / 0.05% | +1.63% | -3.15% | 372 (55.4%) | 229 (34.1%) | 147 (21.9%) | — |
| Day rule (671) | 0.05% / 0.02% | +5.05% | -1.24% | 435 (64.8%) | 290 (43.2%) | 190 (28.3%) | — |
| Trend 4h (4,455) | 0.40% / 0.16% | +2,400.76% | +76.28% | 4,455 (100%) | 4,450 (99.9%) | 4,450 (99.9%) | Already positive at 0.40/0.16 |
| Trend 4h (4,455) | 0.10% / 0.05% | +3,782.51% | +103.19% | 4,455 (100%) | 4,455 (100%) | 4,455 (100%) | — |
| Trend 4h (4,455) | 0.05% / 0.02% | +4,154.87% | +108.18% | 4,455 (100%) | 4,455 (100%) | 4,455 (100%) | — |
| Trend 1d (5,283) | 0.40% / 0.16% | +635.36% | +51.06% | 5,283 (100%) | 5,261 (99.6%) | 5,261 (99.6%) | Already positive at 0.40/0.16 |
| Trend 1d (5,283) | 0.10% / 0.05% | +770.42% | +64.89% | 5,283 (100%) | 5,273 (99.8%) | 5,273 (99.8%) | — |
| Trend 1d (5,283) | 0.05% / 0.02% | +794.25% | +67.80% | 5,283 (100%) | 5,276 (99.9%) | 5,276 (99.9%) | — |
| Forex ORB (24) | 0.40% / 0.16% | -27.07% | -16.51% | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | Never (no fee in rule; spread/slippage keep it negative) |
| Forex ORB (24) | 0.10% / 0.05% | -27.07% | -16.51% | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | — |
| Forex ORB (24) | 0.05% / 0.02% | -27.07% | -16.51% | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | — |
| Cross-sectional (144) | 0.40% / 0.16% | -67.71% | -54.01% | 0 (0.0%) | 16 (11.1%) | 0 (0.0%) | Never |
| Cross-sectional (144) | 0.10% / 0.05% | -43.64% | -39.69% | 10 (6.9%) | 32 (22.2%) | 0 (0.0%) | — |
| Cross-sectional (144) | 0.05% / 0.02% | -36.93% | -36.41% | 20 (13.9%) | 32 (22.2%) | 0 (0.0%) | — |
| Funding carry (72) | 0.40% / 0.16% | -89.22% | -20.27% | 0 (0.0%) | 10 (13.9%) | 0 (0.0%) | Never |
| Funding carry (72) | 0.10% / 0.05% | -83.38% | -11.85% | 0 (0.0%) | 19 (26.4%) | 0 (0.0%) | — |
| Funding carry (72) | 0.05% / 0.02% | -81.94% | -10.51% | 0 (0.0%) | 21 (29.2%) | 0 (0.0%) | — |
| OI regime (48) | 0.40% / 0.16% | -20.91% | -6.72% | 4 (8.3%) | 10 (20.8%) | 2 (4.2%) | Reaches 0.00% on both blocks at 0.05/0.02; not positive |
| OI regime (48) | 0.10% / 0.05% | -1.22% | 0.00% | 12 (25.0%) | 12 (25.0%) | 4 (8.3%) | — |
| OI regime (48) | 0.05% / 0.02% | 0.00% | 0.00% | 14 (29.2%) | 15 (31.2%) | 4 (8.3%) | — |

**Read the 0.05%/0.02% column as a sensitivity bound, not a price a small account can get.** Part A's lowest published small-account spot fee is **0.10% maker / 0.10% taker** on Binance and Bybit (0.20% taker round trip), close to the 0.10%/0.05% level for taker entries and worse for maker entries. No venue in Part A offers 0.05%/0.02% without VIP volume or a rebate programme. At Kraken Pro Tier 1 (0.40% maker / 0.80% taker) the real cost is worse than our paper 0.40% taker / 0.16% maker.

### What Part B says

- **Alive already, not fee-limited: Trend 4h and Trend 1d.** Both are positive on the median at the current paper cost (4h: +2,400.76% tune, +76.28% prove; 1d: +635.36% tune, +51.06% prove) with 99.6%–100% of settings positive. Lower fees add to the result but are not the difference between life and death. This is a long crypto beta run over 2016–2024, not daily trading: in Part C the live single-setting profiles (Bot 1, XRP 4h, NVDA daily, EUR/USD daily) trade on 0.5%–5.2% of days.
- **Fee-bound and not proven: Day rule and OI regime.** The day rule is the only family where fees clearly change the sign on one block: tune goes from -10.88% to +1.63% at 0.10%/0.05% and +5.05% at 0.05%/0.02%; prove goes from -9.39% to -3.15% and -1.24%, still negative. Positive on both blocks rises from 9.8% to 28.3%, but the median never turns positive on both blocks at any tested level. OI goes from -20.91%/-6.72% to exactly 0.00%/0.00% at the lowest level; positive on both blocks stays at 4 of 48 (8.3%). Neither is "only dead because of fees" in a proven sense: no tested cost makes either median positive on tune and prove together.
- **Dead anyway: Cross-sectional, Funding carry and Forex ORB.** Even at 0.05%/0.02%, the cross-sectional median is -36.93% tune and -36.41% prove with 0 of 144 positive on both blocks; funding carry is -81.94% tune and -10.51% prove with 0 of 72 positive on both; ORB has no taker/maker fee at all and is -27.07% tune and -16.51% prove with 0 of 24 positive at every level. Cutting fees does not rescue them. Their gross edge is negative or the costs that hurt them are spread/slippage, not commissions.
- **Plain classification:** no family is proven dead only because of fees. The day rule is the one family whose loss is mostly fees and whose tune median turns positive at a lower fee, but its prove median stays below zero. OI reaches zero but does not cross it. The only family positive on both blocks at any level is trend, and that is already positive at current fees; the rest are dead anyway.

---

## Part C. Daily activity and green-day maths for each bot profile

### Method and definitions

- Bot profiles are the seven bots in `data/bots.json`. Where a research family has a variant grid, the **median variant by tune/prove fitness** is used: day (671 settings) and ORB (24 settings). The other live profiles have one setting and no variant grid, so their only setting is used; there is no best-of pick. Bot 1 uses its published backtest trade list; XRP 4h, NVDA daily, EUR/USD daily and XRP 15m are simulated with their live profile settings on the cached candles.
- Costs in Part C are the existing research costs (0.40% taker, 0.16% maker, 5 bps slippage) so trade counts and win rates match the saved runs. Part B shows the measured-slippage result is close; it does not fix the daily green gap.
- Windows differ because data and research blocks differ. Each window is shown in the table.
- **Green day:** closed net P&L is above zero on that UTC calendar day. Flat/no-trade days count as **not green** in "green (all days)". "Green on traded days" divides by days with at least one closed trade.
- **Weeks and months:** calendar UTC weeks/months in the window, including flat ones; green means summed P&L above zero.
- **Longest red streak:** longest run of consecutive calendar days with negative P&L. Flat days are not losses and break the streak.
- **Worst run of green days lost** (worst giveback): the largest peak-to-trough fall in cumulative closed P&L from a running high, and the number of calendar days from that high to the trough. The percent is the dollar fall divided by equity at that high (starting wallet plus cumulative P&L at the high). This is realised P&L, not mark-to-market drawdown. The longest green run is also shown.
- Trades are booked on the exit day. Trades closed at the end of a research block are included on that day. ORB uses a combined 3-pair start of $30,000; all other rows use $10,000.

### Table C1. Daily activity of the median variant / live setting

| Bot (profile) | Source and window | Trades | Trades / day | Days with ≥1 trade | Green, all days | Green on traded days | Weeks green | Months green | Longest red streak (days) | Longest green run (days) | Worst giveback (% of peak equity / days / $) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| crypto-btc-eth (crypto-btceth-v2) | Bot 1 published backtest trade list; 2016-06-01 to 2026-12-29; 3,864 days | 227 | 0.059 | 5.2% | 1.9% | 37.5% | 12.1% | 38.6% | 2 | 2 | 10.4% / 248 d / $8,218 |
| crypto-xrp (crypto) | Live profile, XRP 4h; 2019-02-26 to 2026-12-29; 2,864 days | 57 | 0.020 | 2.0% | 0.4% | 19.3% | 2.7% | 10.5% | 1 | 1 | 5.7% / 521 d / $836 |
| stock-nvda (stock) | Live profile, NVDA daily; 2016-12-30 to 2026-12-29; 3,652 days | 34 | 0.009 | 0.9% | 0.4% | 38.2% | 2.5% | 10.7% | 1 | 1 | 3.1% / 407 d / $389 |
| forex-eurusd (forex) | Live profile, EUR/USD daily; 2016-12-29 to 2026-12-28; 3,652 days | 18 | 0.005 | 0.5% | 0.1% | 22.2% | 0.8% | 3.3% | 1 | 1 | 5.9% / 2,564 d / $597 |
| crypto-xrp-15m (crypto) | Live profile, XRP 15m; 2025-12-29 to 2026-12-29; 366 days | 151 | 0.413 | 38.3% | 6.0% | 15.7% | 22.6% | 23.1% | 4 | 1 | 41.3% / 225 d / $4,596 |
| forex-orb (forex-orb) | Median of 24 ORB settings by tune/prove fitness, 3 pairs; 2021-01-03 to 2025-05-27; 1,606 days | 1,332 | 0.829 | 47.2% | 1.4% | 2.9% | 0.9% | 0.0% | 6 | 3 | 42.5% / 1,605 d / $12,746 (on $30k) |
| crypto-btc-day (crypto-daytrade) | Median of 671 day-rule settings by fitness, BTC; 2025-12-30 to 2026-09-29; 274 days | 33 | 0.120 | 11.3% | 1.5% | 12.9% | 10.0% | 20.0% | 2 | 1 | 30.1% / 268 d / $3,011 |

The day median setting is `filter_ma 70, filter_slope_lb 8, breakout 15, pullback 3, stop_atr 1.5, atr_period 16, confirm_candles 3, exit_mode filter_flip, fee_mode taker`; its tune/prove fitness is -14.46%. The ORB median setting is `band_candle_minutes 15, stop_mode atr, stop_atr 1.5, exit_mode target_2`; its fitness is -26.84%. Both are the middle rows of their own distributions, not the best.

### Table C2. What must be true for most days to be green

Win rate and average win/loss are net of fees and slippage per trade. Break-even win rate = average loss / (average win + average loss). "Required win rate, traded days" is the win rate needed for more than 50% of **traded** days to be green, using each bot's actual daily trade counts and its average win/loss sizes. "Required win rate, all days" is blank where the bot already trades on 50% or fewer of all calendar days: no win rate can fix that.

| Bot | Win rate | Avg win / avg loss | Avg win ÷ avg loss | Break-even win rate | Ratio needed at actual win rate | Cost per trade (fees, % of notional) | Avg fees per trade | Required win rate, all days | Required win rate, traded days | Majority of days green reachable? |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---|
| crypto-btc-eth | 36.6% | $1,853 / $544 | 3.41 | 22.7% | 1.73 | 0.82% | $84.30 | impossible (trades 5.2% of days) | 46.7% | No |
| crypto-xrp | 19.3% | $744 / $97 | 7.66 | 11.5% | 4.18 | 0.82% | $15.10 | impossible (2.0% of days) | 50.0% | No |
| stock-nvda | 38.2% | $307 / $80 | 3.85 | 20.6% | 1.62 | 0.83% | $9.13 | impossible (0.9% of days) | 50.0% | No |
| forex-eurusd | 22.2% | $156 / $63 | 2.48 | 28.7% | 3.50 | 0.80% | $28.74 | impossible (0.5% of days) | 50.0% | No; also below break-even |
| crypto-xrp-15m | 15.2% | $242 / $68 | 3.54 | 22.0% | 5.57 | 0.80% | $33.78 | impossible (38.3% of days) | 48.1% | No; also below break-even |
| forex-orb | 5.5% | $11 / $11 | 1.00 | 49.9% | 17.25 | unknown (spread + 5 bps slippage inside fills; no taker fee) | $0 explicit | impossible (47.2% of days) | 43.2% | No; also below break-even |
| crypto-btc-day | 12.1% | $879 / $225 | 3.91 | 20.4% | 7.25 | 0.80% | $119.93 | impossible (11.3% of days) | 48.4% | No; also below break-even |

### Plain answer for Part C

1. **Trade most days first.** To have more green days than non-green days on the calendar, a bot must close a winning day on at least half of all days, which requires trading on more than half of all days. None does. The best is the median ORB setting at **47.2%** of days; the enabled bots are far below (crypto-btc-day 11.3%, XRP 15m 38.3%, the rest 0.5%–5.2%). So majority-green days is **not reachable with the current bots and windows, regardless of win rate**.
2. **Even on traded days, the hurdle is high.** Using the actual daily trade counts and each bot's average win/loss, the required win rate to make more than half of traded days green is **43.2%–50.0%**. Actual win rates are **5.5%–38.2%**. No profile reaches it.
3. **Three profiles beat break-even per trade but still do not produce green days.** crypto-btc-eth (36.6% vs 22.7% break-even), crypto-xrp (19.3% vs 11.5%) and stock-nvda (38.2% vs 20.6%) make money over their windows from rare large wins. That is not daily profit: their green share on traded days is 19.3%–38.2%, and they trade on 0.9%–5.2% of days. forex-eurusd, crypto-xrp-15m, forex-orb and crypto-btc-day are below break-even on top of trading too rarely.
4. **Cost per trade is about 0.8% of notional** under the paper model (0.40% entry + 0.40% exit, plus 5 bps slippage in price). At Kraken Pro Tier 1, taker round trip is **1.60%** (Part A), so a taker crypto bot would pay about twice this. ORB's commission is $0, but spread and 5 bps slippage are inside the fill and not itemised; that cost is unknown as a separate number.
5. **What would have to change for a majority of all days to be green:** the bot must trade on more than 50% of calendar days, and on those days the win rate must exceed roughly 50% (or have an average win/loss ratio large enough to make a majority of multi-trade days positive). None of the tested rules has both. Lower fees help the per-trade maths but cannot make a bot green on days it does not trade.

---

## Part D. Cheapest next experiment

### Recommended experiment (one only): 4-week paper run of the median day rule on a low-fee venue

**Name.** Low-fee venue paper replication of the median day rule (Binance or Bybit spot, published 0.10% maker / 0.10% taker).

**What it is.** Run the existing median day setting from Part C — same rule and same parameters (`filter_ma 70`, `filter_slope_lb 8`, `breakout 15`, `pullback 3`, `stop_atr 1.5`, `atr_period 16`, `confirm_candles 3`, `exit_mode filter_flip`) — as a separate **paper-only** copy using Binance or Bybit spot market data and that venue's real fee schedule. Do not change the live bots, configs, fees, risk or leverage; no live orders. The point is to replace assumptions with two missing facts: the actual fee tier of a usable account, and actual fill prices, fill rate and trade count on the low-fee venue.

**Cost to run.** $0 in trading capital and $0 for market data (public feeds and a free paper/demo account). About 1–2 days of work to point a paper copy at the venue's public data and log orders/fills, plus **20 trading days (about 4 weeks)** of elapsed time. No new hardware, paid data or live keys.

**Data it needs that we do not have now.**

1. The venue's actual fee tier for the owner's account (published Regular User is 0.10%/0.10%, but the account rate must be confirmed).
2. Twenty days of real venue order-book/fill logs at the bot's order size: fill price vs signal price, and whether maker limits fill at all.
3. The account's real fee statement for those fills (not the paper 0.40%/0.16% model and not a VIP assumption).
4. A venue/account the owner is willing to use for a future small live test, plus working network access to that venue. The repo currently uses Kraken data only, and direct Binance/Bybit sites and APIs were geo-blocked from the research VM during this study (an official Binance mirror and help pages were used for Part A).

None of items 1–4 is in the repo today. Coinbase Advanced fees and FX slippage are still unknown and are not needed for this test.

**Pass criterion (all three must hold over the 20 trading days).**

1. The rule closes at least one trade on **10 or more of the 20 days** (50%+ of days), because Part C proves majority-green days is impossible otherwise. The historical median day setting traded on 11.3% of days, so this is the hard gate.
2. Total paper P&L after the venue's **actual** fees is **above zero**.
3. Average actual round-trip cost (fees + spread + slippage, as a percent of notional) is **0.25% or less**. This is near the best published small-account fee (0.20% taker round trip on Binance/Bybit) and would show the real cost is not far above the Part B 0.10%/0.05% level.

This is a cheap screening test with low statistical power (20 days), not proof of an edge. Given the 11.3% traded-day rate, it most likely fails gate 1; that is useful because it kills the daily-profit goal for this rule set for $0.

**Next step on a pass.** Repeat for 8 weeks on the same venue paper account. If trade count and net P&L hold, ask the owner for approval for a small live pilot at the minimum size under the existing risk limits; do not scale on a 20-day sample. If it fails gate 1 (likely), stop work on daily trading for the day rule and do not search more parameters on these blocks. If it passes gates 2–3 but fails gate 1, the result is useful for the existing low-frequency bots, not for a daily-profit bot.

### Options ranked honestly

| Rank | Option | Cost | Why this rank |
|---:|---|---|---|
| **1 (chosen)** | 4-week paper run of the median day rule on Binance/Bybit spot at 0.10%/0.10% | $0 cash; 1–2 days setup + 4 weeks | Directly tests the one family that is fee-bound and close to break-even (Part B), and measures the missing fill/fee data. Cheapest path that can distinguish "cost model too pessimistic" from "rule cannot trade most days". |
| 2 | Confirm actual fee tier and venue access with the owner first | $0 cash; 1–2 days waiting | Needed before option 1 and can kill it sooner if the owner cannot use Binance/Bybit or the account rate is worse. Not an experiment by itself; run this as a prerequisite to option 1. |
| 3 | New higher-frequency rule search on existing 15m data | $0 data; weeks of compute + overfit risk | Changing rules is outside this study. Part B already says looking for a better rule at a fee level a small account cannot get is wasted work. |
| 4 | Historical order-book/fill study or paid L2 data | $0–unknown data cost; days to weeks | Needs 2025–2026 top-of-book/queue history that is not in the repo; free archives are incomplete for queue position. More expensive and less direct than a 4-week free paper run. |
| 5 | Switch a live bot to a low-fee venue now | Real money at risk | Not allowed in this study. Live P&L and fills are not justified by a median that is still negative on prove at the realistic fee. |

Coinbase Advanced and a venue-wide live switch are not recommended: Coinbase Advanced fees are unknown, and a venue switch cannot fix the trade-frequency gate that no test has passed.

---

## How to re-run

```sh
node tools/daily_profit_report.js --part B
node tools/daily_profit_report.js --part C
python3 -m unittest discover -s tests
npm run research:test
```

The script only reads cached data and saved research settings. It never changes a bot, fee, risk, leverage or rule, and it never opens the sealed block.
