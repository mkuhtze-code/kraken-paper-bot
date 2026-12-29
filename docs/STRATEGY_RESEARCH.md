# Strategy research: what already works in crypto, forex and stocks

Deep dive for the owner, 29 December 2026. Paper research only. Nothing here
is financial advice, and no profit is promised.

This doc answers two questions:

1. Which strategies already exist for our three markets, and what does the
   published evidence say about them, including where they stopped working?
2. Which of them can we test honestly on this platform now, and what data
   should we fetch next?

The method for testing any idea is in
[`STRATEGY_PLAYBOOK.md`](STRATEGY_PLAYBOOK.md). Read this page for the "what",
read that page for the "how".

## Our costs: the bar every idea must clear

These are the costs the live paper bots and the backtest use. They do not
change to make a result look better.

- **Taker entry and taker exit:** 0.40% fee + 0.05% slippage per fill =
  **0.90% of the stake per round trip**.
- **Maker entry and taker exit:** 0.16% fee on entry (no entry slippage,
  0.40% + 0.05% on exit) = **0.61% per filled round trip**. A limit order may
  not fill.
- **Live paper fills:** 0.40% fee per fill (0.80% per round trip), no
  slippage. The backtest adds 0.05% slippage per fill. The backtest is the
  stricter test.
- **Leverage:** default 2, hard maximum 5 in `data/bots.json`. Funding is a
  paper estimate, 8% a year on the borrowed part. 1x borrows nothing.
- **Risk:** 1% of the bot's own equity to the stop, fees inside that 1%.

The fee is charged on the **stake**, not on the 1% you risk. With a 5% stop
the stake is about 17% of the account, so one round trip costs about 0.15% of
the account. With a 1% stop the stake is about half the account, so one round
trip costs about 0.45% of the account. A strategy that trades 100 times a
year at 0.90% of the stake needs a very large raw edge just to break even.

## Reading rule

Every strategy below is judged on the **distribution of results**, not on one
curve: the median result, the spread, the share of variants that beat fees,
and the share that beat simply holding. Our own results so far are in
[`STRATEGY_REVIEW.md`](STRATEGY_REVIEW.md) (trend rules) and
[`DAYTRADING_BACKTEST.md`](DAYTRADING_BACKTEST.md) (day trading rules).

## Crypto

**The sample problem, stated plainly.** Our crypto history is 2016-06-01 to
2026-12-29 for BTC and ETH (XRP from 2019), and 15m candles only for the last
12 months: about ten years and two full cycles. From the start to June 2025,
buy-and-hold made **+19,893%** on BTC and **+17,313%** on ETH. From July 2025
to December 2026 it made **-54.61%** on BTC and **-36.97%** on ETH. The
12-month 15m window (Dec 2025 to Dec 2026) was down 45% to 60% on all three
coins.

So: **any long-only crypto result must beat buy-and-hold over the same
dates, or it is not a result.** A rule that made +50% in a year when the coin
made +300% lost to doing nothing. Crypto has not had enough bear or sideways
markets yet for a long-only strategy to prove itself. Treat it with
suspicion until it survives a falling and a flat market.

### 1. Time-series trend following and breakout

**The idea.** Follow the price of one coin against itself. Buy when price is
above its long average and at a fresh high, sell when the trend breaks or the
stop is hit.

**Why the edge should exist.** Information spreads slowly, and a large share
of crypto buyers are momentum-driven retail flow. Crowds keep pushing in the
same direction for weeks. Trend following also has a long record in other
markets as a way to earn part of an asset's big up-moves while sitting out
deep falls. The cost is many small losses in choppy markets.

**Holding period and frequency.** Days to months. On 4h candles our slow
rules took 30 trades in 18 months (about 1.7 a month). Fast trend rules on
15m take several trades a day.

**What the evidence says.**
- Time-series momentum predicts Bitcoin returns in and out of sample:
  Cheah, Luo and Zhang (2020), *European Journal of Finance*,
  [doi:10.1080/1351847x.2020.1835685](https://doi.org/10.1080/1351847x.2020.1835685).
- A decade of crypto trend following reported positive results: Rozario,
  Holt and West (2020), SSRN working paper,
  [doi:10.2139/ssrn.3697981](https://doi.org/10.2139/ssrn.3697981).
  Working paper, not peer reviewed.
- Bitcoin also shows *intraday* time-series momentum: the first half-hour
  predicts the last half-hour. Shen, Urquhart and Wang (2021),
  [doi:10.1111/fire.12290](https://doi.org/10.1111/fire.12290). This needs 1m
  or 5m data, not 15m.
- It fades. Our trend rules (v2) made **+750%** on 9 years of development
  data but only **+0.83%** on the 18-month held-out test, profit factor 1.06
  (essentially break-even). The old, faster rules lost **-21.52%** on the
  same test. The day trading derivative (15m entry, 4h filter) lost on 10 of
  12 runs in a falling year.
- It is a small-edge, many-small-losses game: a 36% win rate is normal, and
  a handful of trades decide the year.

**What it costs us.** At 0.90% of the stake per round trip and about 17% of
equity in the stake, one round trip costs about 0.15% of the account. Our
v2 held-out run paid $423 of fees on $10,000 over 18 months (4.2%). A faster
version at 100+ trades a year pays 10% to 60% of the account in fees; the day
trading table shows $4,000 to $5,900 of fees per year per coin. **Maker entry
cuts the round trip from 0.90% to 0.61%** and improved every symbol in the
day trading test, but some limit orders never fill.

**Can we test it now?** Yes, the best-supported case on the platform.
`tools/research.py` and the backtest page already run this rule family with
the same code as the live bots, on 4h and 1d history back to 2016 (crypto)
and 2016 (NVDA daily), 1h for 2 years, and 15m for 12 months.

### 2. Cross-sectional momentum across coins

**The idea.** Instead of timing one coin, rank a basket of coins by recent
return and hold the strongest, rotating regularly. Sell or avoid the weakest,
and optionally short them.

**Why the edge should exist.** Money rotates between coins in waves. New
narratives pull flow into a few names for months. Ranking assets against each
other is one of the most durable findings in finance (Jegadeesh and Titman,
1993; Asness, Moskowitz and Pedersen, 2013).

**Holding period and frequency.** Weeks to months; rebalance weekly or
monthly. Turnover is driven by how many names change rank.

**What the evidence says.**
- Momentum is one of the three priced crypto factors: Liu, Tsyvinski and Wu
  (2022), *Journal of Finance*,
  [doi:10.1111/jofi.13119](https://doi.org/10.1111/jofi.13119) (the others
  are the market and size). Their sample is mostly pre-2021.
- It is fragile in small baskets. Grobys, Kolari and Sandretto (2025) find
  crypto momentum "is subject to severe crashes" and that "even a single
  cryptocurrency can cause insignificant momentum portfolio returns",
  [doi:10.1007/s11408-025-00474-9](https://doi.org/10.1007/s11408-025-00474-9).
- It has decayed recently. A working paper on 63 Binance perpetuals reports
  the Top-30 momentum Sharpe falling from **1.67** (2020-2023) to **0.46**
  (2024-2026): Dong (2026), Zenodo preprint,
  [doi:10.5281/zenodo.25529039](https://doi.org/10.5281/zenodo.25529039).
  Single preprint, not peer reviewed, but the direction matches other
  evidence.
- Our own 2026 review found the *same* on 2 coins: slow trend worked in the
  9-year development block and barely worked in the last 18 months.

**What it costs us.** Every swap sells one coin and buys another: two round
trips, about **1.80% of the stake** per name changed at taker rates (1.22%
with maker entries that fill). With 5 coins and 3 swaps a month that is
roughly 5% of the stake a month in fees. With our 0.40% fee this kills most
weekly rotation on a small basket. It needs low turnover (monthly or slower),
a wide basket, and ideally maker entries.

**Can we test it now?** Partly. We have only 3 coins with history (BTC, ETH,
XRP; XRP from 2019). Ranking 3 assets is too thin to trust. Our rule engines
run one trend rule per symbol (bot 1 runs two symbols on shared cash), long
only. Ranking coins needs more coins (see the data list) and a small new rule
family. Do not judge it on 3 coins.

### 3. Funding-rate carry (long spot / short perp, or the reverse)

**The idea.** Perpetual futures pay a **funding rate** between longs and
shorts every few hours to keep the perp price near spot. When funding is
positive (the common case in bull markets), longs pay shorts: buy spot and
short the same amount of perp, the price move cancels, and you collect
funding. When funding is negative (panic or heavy shorting), the reverse
collects it, if borrowing the coin is possible.

**Why the edge should exist.** Levered longs want exposure and pay for it.
The carry is payment for providing that leverage and for the risk that the
short perp leg is liquidated or funding flips in a crash.

**Holding period and frequency.** Days to weeks; one entry and one exit, but
funding is paid or received 3 times a day. Low turnover, high fixed hurdle
(fees on two legs).

**What the evidence says.**
- Funding anchors perp to spot by design: He, Manela and Ross (2022),
  [doi:10.2139/ssrn.4301150](https://doi.org/10.2139/ssrn.4301150); Ackerer,
  Hugonnier and Jermann (2025), *Mathematical Finance*,
  [doi:10.1111/mafi.70018](https://doi.org/10.1111/mafi.70018).
- The yield has compressed. Dong (2026), same preprint as above, reports
  market-wide funding falling from **12.28% a year (2020-2023)** to **2.89% a
year (2024-2026)**, below the 4.26% average 3-month US Treasury bill yield
  in that period. Cross-sectional funding carry held up better than momentum.
- Negative funding episodes are real and violent. Lim (2026) documents
  Bitcoin falling 12.6% in ten minutes on 10 October 2025, the futures basis
  swinging from -$534 to +$833 in eight minutes, intra-minute spreads up to
  6.79%, [doi:10.1504/ijbc.2026.157782](https://doi.org/10.1504/ijbc.2026.157782).
  A short perp leg can be liquidated or forced to close at the worst moment.
- The older, simpler version (buy on one exchange, sell on another) has
  largely closed: Makarov and Schoar (2020),
  [doi:10.1016/j.jfineco.2019.07.001](https://doi.org/10.1016/j.jfineco.2019.07.001);
  Crépellière, Pelster and Zeisberger (2023) find cross-exchange gaps shrank
  greatly after April 2018,
  [doi:10.1016/j.finmar.2023.100817](https://doi.org/10.1016/j.finmar.2023.100817).

**What it costs us.** Two legs, each bought and sold. If both pay our taker
fee and slippage, that is 2 x 0.90% = about **1.8% of the notional** per round
trip (about 1.1% if the perp leg pays a smaller exchange fee). At a 2.89% a
year yield, 1.8% takes about 225 days of funding to repay (about 140 days at
1.1%). With maker entries on the spot leg the entry cost drops, but a
market-neutral book still needs months of holding. Below a ~5% annual funding
yield, after fees and a Treasury bill benchmark, little is left.

**Can we test it now?** No. No funding-rate history, no perpetual prices, no
two-leg (spot + perp) positions, and the 8% funding rate in `config.py` is a
fixed paper estimate, not real market funding. Worth building only after the
data exists.

### 4. Mean reversion in ranges and after liquidation cascades

**The idea.** Two trades share one name. In a range, buy after a sharp drop
toward the bottom and sell the bounce back to the middle. After a liquidation
cascade, buy once forced selling stops, expecting a snap-back.

**Why the edge should exist.** Forced sellers (liquidated longs) cannot
choose their price, so they push price below fair value; when the forced
selling ends, buyers step back in. In quiet ranges price oscillates around a
level because there is no new information.

**Holding period and frequency.** Minutes to a few days. High frequency:
many signals, many round trips.

**What the evidence says.**
- Daily cross-sectional reversal exists, but mostly in **illiquid** coins:
  Zaremba, Bilgin and Long (2021) find the last day's losers beat last day's
  winners across 3,600+ coins, driven by illiquidity, while the largest,
  most tradable coins show daily *momentum* instead,
  [doi:10.1016/j.irfa.2021.101908](https://doi.org/10.1016/j.irfa.2021.101908).
  On BTC/ETH/XRP the effect runs the other way.
- Cascades are violent and fast. Lim (2026) (above) shows the 10 October
  2025 event was over in minutes, with spreads up to 6.79% and futures
  leading spot. A 15m candle is far too slow to buy the exact low, and the
  spread alone would exceed a small bounce target.
- The mean-reversion backtests we could find are blog and working-paper
  level, often on 15m perpetual futures, with strong evidence of
  out-of-sample decay. No peer-reviewed result to lean on.

**What it costs us.** The worst case for fees: many round trips, each 0.90%
of the stake. Our day trading test on 15m candles (a trend variant with the
same cost structure) made 88 to 152 trades a year and paid $3,955 to $5,905
in fees on $10,000. Mean reversion would trade at least that often. A 1%
bounce target is smaller than the 0.90% round trip.

**Can we test it now?** Partly. The backtest engine is long-only trend and
the day trade engine is a trend variant; there is no range or cascade rule.
We have 12 months of 15m crypto (one falling year) and no liquidation,
open-interest, mark-price or bid/ask spread data. A 15m test would not
capture the minutes that matter. Not worth testing until better data exists.

### 5. Buy and hold (the benchmark)

**The idea.** Buy the coin and hold it. No rules, no stops, one round trip
ever.

**Why it should be a benchmark.** It is the simplest thing an owner could
do, so it is the bar every long-only strategy must clear. A strategy that
cannot beat it after fees is a costly way to hold.

**What the evidence says.** Holding BTC made +19,893% from 2016 to mid-2025
and **-54.61%** from mid-2025 to December 2026. Holding both coins lost
45.79% over the held-out 18 months, and holding survived two 70%+ drawdowns.
In a rising decade holding is nearly impossible to beat; in a falling 18
months it is easy to beat. A strategy must be judged on **both** blocks and
on drawdown: our v2 rules made +0.83% with a 12.78% max drawdown in the 18
months when holding lost 45.79%.

**What it costs us.** One round trip ever: about 0.90% (or 0.61% with a maker
entry). Almost no fee drag.

**Can we test it now?** Yes. The backtest page shows buy-and-hold for the
same dates on every result, and `tools/research.py` reports it per block.

### Crypto: quick check of what we can test now

- Trend following and breakout on 4h / 1d: **yes**, 10 years of data.
- Trend following on 15m: **yes**, but only 12 months (one falling year).
- Buy and hold: **yes**, it is already the benchmark on every result.
- Cross-sectional momentum: **not honestly yet**; only 3 coins.
- Funding-rate carry: **no**; no funding or perp data, no two-leg engine.
- Mean reversion / cascade: **no**; wrong engine, wrong granularity.

## Forex

**Honest note first.** FX is the hardest of the three markets for a retail fee
schedule. EUR/USD moves about 0.5% on a normal day; a 15m candle often moves
0.05%. Our 0.90% round trip at taker rates is larger than any single
intraday move we would try to catch on 15m. A real broker spread on EUR/USD
is usually a small fraction of a cent (roughly 1 pip), far below 0.40% per
side, but our paper platform charges the crypto fee scale. **Every FX
intraday idea we test here must beat 0.90% per round trip, which is far
stricter than the real broker market.** That is a fair reason to test, but a
losing 15m FX test at our fees would not prove the idea fails at real FX
costs. Say so when we report it. Also: FX ranges and trends come and go.
EUR/USD trended in 2022 and ranged in 2023-2024 (a plain reading of the daily
candles on our backtest page). Any FX rule must be tested on more than one
pair and more than one regime.

### 1. Opening range breakout and session breakouts (the owner's idea)

**The idea.** Mark the high and low of the first N minutes of a session (for
EUR/USD the London or New York open). Buy when price breaks above the range,
sell when it breaks below, with a stop at the other side or a fixed stop. Exit
at the end of the session.

**Why the edge should exist.** Volatility and order flow cluster at session
opens when Europe and the US start trading (Ito and Hashimoto, 2006,
[doi:10.1016/j.jjie.2006.06.005](https://doi.org/10.1016/j.jjie.2006.06.005)).
A break out of the opening range can signal one-sided flow for the day. The
counter-argument is the same: many breaks are false, and they happen when
the spread is widest.

**Holding period and frequency.** Minutes to hours. At most a couple of
setups per pair per session.

**What the evidence says.**
- Opening range breakout has published support on **index futures**: Tsai,
  Wu and Syu (2019), *IEEE Access*,
  [doi:10.1109/access.2019.2899177](https://doi.org/10.1109/access.2019.2899177).
- It became famous through equities: Zarattini and Aziz (2023), "Can Day
  Trading Really Be Profitable?"
  [doi:10.2139/ssrn.4898296](https://doi.org/10.2139/ssrn.4898296), and
  Zarattini, Barbon and Aziz (2024),
  [doi:10.2139/ssrn.4729284](https://doi.org/10.2139/ssrn.4729284).
  Replication: Demirev (2025),
  [doi:10.2139/ssrn.5325376](https://doi.org/10.2139/ssrn.5325376).
- The pattern is real before costs and dies after them. Elangovan (2026)
  re-tests the stock rule with real spreads: average trade +0.083% before
  costs and **-0.200% after spreads**, negative in every year,
  [doi:10.5281/zenodo.25454711](https://doi.org/10.5281/zenodo.25454711).
  Fetna (2026) runs a pre-registered 225-cell test on 16 years of index
  futures, titled "Opening-Range Breakout Does Not Survive Trading Costs",
  [doi:10.2139/ssrn.7428398](https://doi.org/10.2139/ssrn.7428398). Both are
  recent working papers, not yet peer reviewed, but both point the same way
  as our own day trading result.
- We found no peer-reviewed study showing a durable opening range edge on
  EUR/USD after realistic costs.

**What it costs us.** At our 0.90% round trip, a 15m FX trade must gain more
than 0.90% on average to break even. EUR/USD does not move that much on a
typical day. Even at a realistic broker spread (say 0.01% a side), ORB needs
a good fill model; and the paper platform charges the full 0.40% taker fee.

**Can we test it now?** No. Our forex data is **daily only** (Yahoo). The
engine has no session or opening-range logic. The owner's idea is in the
queue and needs the data and rule code listed at the end.

**What 15m FX data would be needed.** At minimum:
- 15m (better 1m) candles for EUR/USD, GBP/USD and USD/JPY, at least 5 years,
  ideally 2015 to now so it covers trend, range and shock regimes.
- Bid and ask, or a realistic spread by hour of day. Midpoint-only candles
  overstate fills.
- A clear UTC session calendar with daylight saving (London opens about 08:00
  UTC in winter, 07:00 UTC in summer; New York 14:30 vs 13:30 UTC).
- Rollover / swap rates if any position is held overnight.
- Weekend gap handling, and a rule for trading around CPI, payrolls and
  central bank decisions.

### 2. Carry

**The idea.** Hold a currency with a higher interest rate and fund it in one
with a lower rate. The return is the interest difference; the risk is that
the high-yield currency falls.

**Why the edge should exist.** It is the classic "forward premium puzzle":
high-rate currencies do not depreciate as much as theory says. The premium
is widely read as payment for crash risk.

**Holding period and frequency.** Weeks to months; rebalanced monthly.
Low turnover.

**What the evidence says.** Lustig, Roussanov and Verdelhan (2011), *Review of
Financial Studies*, [doi:10.1093/rfs/hhr068](https://doi.org/10.1093/rfs/hhr068):
currency portfolios sorted by interest rates have common, priced risk factors,
and the carry premium pays for global risk. It crashes: Brunnermeier, Nagel
and Pedersen (2008), *NBER Macroeconomics Annual*,
[doi:10.1086/593088](https://doi.org/10.1086/593088), show carry returns are
negatively skewed and unwind when risk appetite and funding liquidity drop.
A retail spot account needs forward points or swap rates. Our data has
neither.

**What it costs us.** One or two round trips a year; low fee drag. The real
hurdle is the interest differential itself, and whether our broker pays it.

**Can we test it now?** No. No interest-rate, forward-point or swap data,
and no multi-currency carry rule.

### 3. Trend following on major pairs

**The idea.** The same trend rules we run on crypto, on daily EUR/USD,
GBP/USD, USD/JPY: buy above a long average at a fresh high, sell on a trend
break.

**Why the edge should exist.** Time-series momentum is one of the most
documented regularities across futures and currencies. Hurst, Ooi and
Pedersen (2017), *Journal of Portfolio Management*,
[doi:10.3905/jpm.2017.44.1.015](https://doi.org/10.3905/jpm.2017.44.1.015),
find positive trend returns in every decade since 1880 across global markets;
Moskowitz, Ooi and Pedersen (2012),
[doi:10.1016/j.jfineco.2011.11.003](https://doi.org/10.1016/j.jfineco.2011.11.003),
show time-series momentum is pervasive; Menkhoff et al. (2012),
[doi:10.1016/j.jfineco.2012.06.009](https://doi.org/10.1016/j.jfineco.2012.06.009),
document currency momentum.

**Holding period and frequency.** Weeks to months, on daily candles. A few
trades a year per pair.

**What the evidence says.** Strong for **diversified** portfolios across many
majors; weak for one pair. Currency momentum carries high turnover, high
costs and crash risk; FX trend earns over decades mostly by spreading across
many markets and horizons. Our single EUR/USD daily bot is a sample of one.

**What it costs us.** Few trades, so fees are small in absolute terms. The
risk is too few trades in ten years to tell skill from luck.

**Can we test it now?** Partly. The daily trend engine and 10 years of
EUR/USD exist, and NVDA proves the daily path. But we have only one FX pair.
We need at least GBP/USD and USD/JPY to test a small basket.

### 4. Mean reversion

**The idea.** In a range, sell rallies toward the top and buy dips toward the
bottom. Fade big moves and expect a snap-back to the mean.

**Why the edge could exist.** Order-flow imbalances and short-term liquidity
shocks reverse; liquidity providers earn a fee for taking the other side.

**Holding period and frequency.** Minutes to days. High frequency and
fee-sensitive.

**What the evidence says.** FX reversals and intraday patterns exist in the
literature, but they are not a simple "sell overbought" retail rule, and any
that survives is very cost-sensitive (Ito and Hashimoto, 2006; Ederington
and Lee, 2001, [doi:10.1002/fut.1602](https://doi.org/10.1002/fut.1602)).
Fading a strong move during news or intervention can produce large, repeated
losses.

**What it costs us.** Too much. Many round trips at 0.90% each on a currency
that moves fractions of a percent per candle.

**Can we test it now?** No. Daily data only, no range or reversion rule.

### Forex: quick check of what we can test now

- Trend following on daily EUR/USD: **yes**, but one pair only.
- Buy and hold: **yes**, as the benchmark.
- Opening range / session breakout: **no**; daily data only, no rule code.
- Carry and mean reversion: **no**; data missing.

## Stocks

### 1. Momentum

**The idea.** Rank stocks by past 3-12 month return, buy the winners, sell or
short the losers, rebalance monthly.

**Why the edge should exist.** Investors underreact to news and adjust
slowly. Jegadeesh and Titman (1993), *Journal of Finance*, reported about
**1% a month** before costs for a 6-month winners-minus-losers portfolio,
[doi:10.1111/j.1540-6261.1993.tb04702.x](https://doi.org/10.1111/j.1540-6261.1993.tb04702.x);
it exists across asset classes (Asness, Moskowitz and Pedersen, 2013,
[doi:10.1111/jofi.12021](https://doi.org/10.1111/jofi.12021)).

**Holding period and frequency.** Months; rebalance monthly. Moderate
turnover.

**What the evidence says.** Strong in a wide cross-section of stocks and
weak, even dangerous, in a short list. Daniel and Moskowitz (2016),
[doi:10.1016/j.jfineco.2015.12.002](https://doi.org/10.1016/j.jfineco.2015.12.002),
show momentum crashes in panic states and after market bottoms. Short legs
need borrow, which we do not have. One stock cannot support a cross-section.

**What it costs us.** Monthly rebalancing of a small book, 0.90% of each
changed position at our paper fees. A US broker is far cheaper (no commission,
a cent of spread), so our test is strict.

**Can we test it now?** No. One stock (NVDA) and a single-symbol engine. We
need 20+ names, delisted ones included.

### 2. Trend following

**The idea.** Hold NVDA while it is above a long moving average and at a
fresh high, exit on a trend break or stop. This is what the `stock` profile
does now on daily candles.

**Why the edge should exist.** The same trend and slow-diffusion reasons as
crypto and FX. Faber (2007), *Journal of Wealth Management*,
[doi:10.3905/jwm.2007.674809](https://doi.org/10.3905/jwm.2007.674809),
tested a 10-month moving-average rule on US and 20+ other markets and found
"equity-like returns with bond-like volatility and drawdown". Evidence for a
**diversified** allocation, not for one name.

**Holding period and frequency.** Months, on daily candles. A handful of
trades in 10 years.

**What the evidence says.** Strong for indices and portfolios, untested for
one stock. Faber's results depend on the assets and sample and do not
promise protection in every fall. Our daily NVDA bot is a live sample of one.

**What it costs us.** A handful of trades, so small fees, but also a tiny
sample. Ten trades cannot prove an edge.

**Can we test it now?** Yes on NVDA daily (2016-2026, about 2,500 candles,
backtest page and `tools/research.py`). A single-name test: treat it as a
pilot, not proof.

### 3. Buy and hold

**The idea.** Buy a broad index or the stock and hold it for years.

**Why it exists.** The equity risk premium: shareholders are paid for bearing
the risk of owning a business. Low fees and low effort.

**What the evidence says.** The premium is real in a **diversified**
portfolio, not in one stock. Bessembinder (2018),
[doi:10.1016/j.jfineco.2018.06.004](https://doi.org/10.1016/j.jfineco.2018.06.004),
finds a small minority of listed firms accounts for most of the net wealth
created by US stocks; most single stocks did not beat Treasury bills over
their lifetimes. Active retail traders underperform: Barber and Odean (2000),
[doi:10.1111/0022-1082.00226](https://doi.org/10.1111/0022-1082.00226),
the most active households earned 11.4% a year vs 17.9% for the market.

**What it costs us.** One round trip ever.

**Can we test it now?** Yes, NVDA daily is on the backtest page with the
buy-and-hold comparison. We do not have an index (SPY or QQQ) as a fair
benchmark for a diversified hold.

### 4. Earnings drift (PEAD)

**The idea.** After a positive earnings surprise the stock tends to keep
drifting up for weeks or months; after a negative surprise it keeps drifting
down. Buy good surprises, short bad ones, hold for weeks.

**Why the edge should exist.** Investors underreact to earnings news and
adjust over several weeks. Bernard and Thomas (1989), *Journal of Accounting
Research*, [doi:10.2307/2491062](https://doi.org/10.2307/2491062),
documented the drift; it is one of the oldest anomalies in accounting
research.

**Holding period and frequency.** Weeks to about 6 months. Four events a
year per stock, so very low frequency on one name.

**What the evidence says.** Profitable in large diversified samples. It
weakens when the surprise measure, timestamps or costs change, and it needs a
wide cross-section. One stock gives four data points a year.

**What it costs us.** Low, because it trades rarely.

**Can we test it now?** No. No earnings dates, no surprise data, only daily
candles. We need timestamped earnings dates and analyst expected earnings.

### 5. The special risk of one stock (NVDA)

**The idea.** A single stock is a bet on one company, one product cycle and
one story. NVDA's price is tied to one demand cycle (AI chips) and the mood
around it.

**Why it matters.** An index spreads company risk across hundreds of names;
a single stock does not. Bessembinder (2018) shows market wealth is
concentrated in a few firms, so one name can win big or lose big by chance,
not by rule. A trend rule can avoid some falls but cannot see a gap or a
story change coming. Splits and dividends must be adjusted in the price
history (Yahoo data is split-adjusted). Shorting a single stock adds borrow
fees and recall risk, which our platform does not model.

**Can we test it honestly?** Only as a pilot. We need 20 to 50 names,
including ones that fell or delisted, plus an index benchmark.

## Ranked shortlist: test these first with the data we have

1. **Slow trend following on 4h and 1d crypto (BTC, ETH, XRP), maker entry
   compared to taker entry, judged against buy-and-hold.** Strongest published
   support, 10 years of data, low trade counts, small fee drag. Test the whole
   family on the development block, check that neighbours are good too (a
   plateau), open the held-out block once. Maker entry lowers the round trip
   from 0.90% to 0.61% and improved every symbol in the day trading test.
2. **Buy-and-hold with a 200-day regime filter (hold only above the 200-day
   average), on BTC, ETH and NVDA daily.** Simple, cheap, already implemented
   as the "daily 200 regime" variant in `tools/research.py`. It is both a
   candidate and a fair benchmark; our review shows it made +5,933% on BTC in
   development and lost -6.09% on the held-out block. Test whether the trend
   rules add anything over it.
3. **Opening range / session breakout on 15m XRP (12 months) as a pilot for
   the owner's idea.** We can run a simple range-break rule on the existing
   15m data. Pilot only: one year, one coin, one falling market, and published
   evidence says the raw edge usually disappears after real costs. The
   pilot's job is to prove the data pipeline and fee maths before we buy 15m
   FX history.
4. **Cross-sectional momentum across coins (needs more coins; 3 is the
   floor).** Ranking BTC, ETH and XRP against each other is too thin to trust.
   Add 6-10 coins first, then test a monthly rotation with maker entries. Do
   not promote anything from a 3-coin basket.

Not on the shortlist yet: funding-rate carry (no data, best long-run
potential), FX intraday breakout (no 15m FX data), FX trend on a basket (one
pair only), mean reversion after cascades (no liquidation data, fees too high
at 15m), earnings drift (no earnings data), stock momentum (one stock).

## Data to fetch next, in order

1. **Funding rates, perp prices and open interest** for BTC, ETH and XRP
   perpetuals (8-hourly funding, several years, from Binance, Bybit or
   Kraken). Unlocks funding-rate carry and shows whether our fixed 8% a year
   funding estimate is anywhere near reality.
2. **15m (or 1m) FX candles with bid/ask** for EUR/USD, GBP/USD and USD/JPY,
   5+ years, with a UTC session calendar. Unlocks the owner's opening range
   idea. Free archives exist (for example HistData, Dukascopy); check the
   licence and date quality.
3. **Longer 15m crypto** (3-5 years for BTC, ETH, XRP). Our 12 months is one
   falling market and cannot show how a 15m rule behaves across regimes.
4. **More coins on 4h and 1d** (SOL, ADA, DOGE, LTC, BCH and others; 6-10
   coins) with delisted coins where possible. Unlocks cross-sectional momentum
   and makes trend tests less dependent on three names.
5. **NVDA earnings dates and expected earnings**, plus 20-50 other stocks
   (including fallen ones) and an index (SPY or QQQ) daily. Unlocks earnings
   drift, real stock momentum and a fair benchmark for a single-stock test.
6. **Liquidation, mark-price and spread data**, or 1m candles, for a cascade
   study. Without it, mean reversion after liquidations cannot be tested
   honestly.
7. **FX swap/rollover rates and more daily pairs** (GBP/USD, USD/JPY,
   AUD/USD) for a small FX trend basket and for carry.

## Sources

Every paper is linked inline above at first mention (DOI links go to the
publisher record). The two method papers used in the playbook are Bailey,
Borwein, López de Prado and Zhu (2016) on backtest overfitting
([doi:10.21314/jcf.2016.322](https://doi.org/10.21314/jcf.2016.322)) and
Bailey and López de Prado (2014) on the Deflated Sharpe Ratio
([doi:10.3905/jpm.2014.40.5.094](https://doi.org/10.3905/jpm.2014.40.5.094)).
