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
trip costs about 0.45% of the account. A strategy that trades 100 times
a year at 0.90% of the stake needs a very large raw edge just to break even.
This is why "how often does it trade?" comes before "does it look good?".

## Reading rule

Every strategy below is judged on the **distribution of results**, not on one
curve: the median result, the spread, the share of variants that beat fees,
and the share that beat simply holding. Our own results so far are in
[`STRATEGY_REVIEW.md`](STRATEGY_REVIEW.md) (trend rules) and
[`DAYTRADING_BACKTEST.md`](DAYTRADING_BACKTEST.md) (day trading rules).

## Crypto

**The sample problem, stated plainly.** Our crypto history is 2016-06-01 to
2026-12-29 for BTC and ETH (XRP from 2019), and 15m candles only for the last
12 months. That is about ten years and roughly two full cycles. From the
start to June 2025, buy-and-hold made **+19,893%** on BTC and **+17,313%** on
ETH (mean annual return is dominated by 2017 and 2020-2021). From July 2025 to
December 2026, buy-and-hold made **-54.61%** on BTC and **-36.97%** on ETH.
The 12-month 15m window (Dec 2025 to Dec 2026) was down 45% to 60% on all
three coins.

So: **any long-only crypto result must beat buy-and-hold over the same
dates, or it is not a result.** A rule that made +50% in a year when the coin
made +300% lost to doing nothing. Crypto has not had enough bear or sideways
markets yet for a long-only strategy to prove itself. Treat every long-only
backtest with suspicion until it also survives a falling and a flat market.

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
rules took 30 trades in 18 months (about 1.7 a month). Faster trend rules on
15m take several trades a day.

**What the evidence says.**
- Time-series momentum predicts Bitcoin returns in-sample and out-of-sample:
  Cheah, Luo and Zhang (2020), *European Journal of Finance*,
  [doi:10.1080/1351847x.2020.1835685](https://doi.org/10.1080/1351847x.2020.1835685).
- A decade of trend following on crypto reported positive results:
  Rozario, Holt and West (2020), SSRN working paper,
  [doi:10.2139/ssrn.3697981](https://doi.org/10.2139/ssrn.3697981).
  Working paper, not peer reviewed.
- Bitcoin also shows *intraday* time-series momentum: the first half-hour
  predicts the last half-hour. Shen, Urquhart and Wang (2021),
  [doi:10.1111/fire.12290](https://doi.org/10.1111/fire.12290). This needs 1m
  or 5m data, not 15m.
- It fades. Our own trend rules (v2) made **+750%** on 9 years of
  development data but only **+0.83%** on the 18-month held-out test, with a
  profit factor of 1.06 (essentially break-even). The old, faster rules lost
  **-21.52%** on the same test. The day trading derivative (15m entry, 4h
  filter) lost on 10 of 12 runs in a falling year.
- Trend following is a small-edge, many-small-losses game: a 36% win rate is
  normal, and a handful of trades decide the year.

**What it costs us.** At 0.90% of the stake per round trip and about 17% of
equity in the stake, one round trip costs about 0.15% of the account. Our
v2 held-out run paid $423 of fees on $10,000 over 18 months (4.2%). That is
survivable. A faster version at 100+ trades a year pays 10% to 60% of the
account in fees; the day trading table shows $4,000 to $5,900 of fees per
year per coin. **Maker entry cuts the round trip from 0.90% to 0.61%** and
improved every symbol in the day trading test, but some limit orders never
fill.

**Can we test it now?** Yes, best-supported case on the platform.
`tools/research.py` and the backtest page already run this rule family with
the same code as the live bots, on 4h and 1d history back to 2016 (crypto)
and 2016 (NVDA daily), 1h for 2 years, and 15m for 12 months.

### 2. Cross-sectional momentum across coins

**The idea.** Instead of timing one coin, rank a basket of coins by their
recent return and hold the strongest, rotating regularly. Sell or avoid the
weakest, and optionally short them.

**Why the edge should exist.** Money rotates between coins in waves. New
narratives pull flow into a few names for months. Ranking assets against each
other is one of the most durable findings in finance (Jegadeesh and Titman,
1993; Asness, Moskowitz and Pedersen, 2013).

**Holding period and frequency.** Weeks to months; rebalance weekly or
monthly. Turnover is driven by how many names change rank, not by the candle
size.

**What the evidence says.**
- Momentum is one of the three priced factors in crypto: Liu, Tsyvinski and
  Wu (2022), *Journal of Finance*,
  [doi:10.1111/jofi.13119](https://doi.org/10.1111/jofi.13119). The other two
  are the market and size. Their sample is mostly pre-2021.
- It is fragile in small baskets. Grobys, Kolari and Sandretto (2025) find
  crypto momentum "is subject to severe crashes" and that "even a single
  cryptocurrency can cause insignificant momentum portfolio returns",
  [doi:10.1007/s11408-025-00474-9](https://doi.org/10.1007/s11408-025-00474-9).
- It has decayed recently. One working paper on 63 Binance perpetuals
  reports the Top-30 momentum Sharpe falling from **1.67** (2020-2023) to
  **0.46** (2024-2026): Dong (2026), Zenodo preprint,
  [doi:10.5281/zenodo.25529039](https://doi.org/10.5281/zenodo.25529039).
  Single preprint, not peer reviewed, but the direction matches other
  evidence.
- Our own 2026 review found the *same* on 2 coins: slow trend worked in the
  9-year development block and barely worked in the last 18 months.

**What it costs us.** Every rotation sells one coin and buys another: two
round trips per swap, about **1.80% of the stake** per name changed at taker
rates (1.22% with maker entries that fill). With 5 coins and 3 swaps a month
that is roughly 5% of the stake a month in fees. With our 0.40% fee this
kills most weekly rotation on a small basket. It needs low turnover
(monthly or slower), a wide basket, and ideally maker entries.

**Can we test it now?** Partly. We have only 3 coins with history (BTC, ETH,
XRP; XRP from 2019). Ranking 3 assets is too thin to trust. Our rule engines
run one trend rule per symbol (bot 1 runs two symbols on shared cash), long
only. A rule that ranks coins against each other needs more coins (see the
data list) and a small new rule family. Do not judge it on 3 coins.

### 3. Funding-rate carry (long spot / short perp, or the reverse)

**The idea.** Perpetual futures pay a **funding rate** between longs and
shorts every few hours to keep the perp price near spot. When funding is
positive (the common case in bull markets), longs pay shorts. Buy spot and
short the same amount of perp: the price move cancels, and you collect
funding. When funding is negative (panic or heavy shorting), the reverse
(short spot / long perp) collects it, if borrowing the coin is possible.

**Why the edge should exist.** Levered longs want exposure and pay for it.
The carry is compensation for providing that leverage and for the risk that
the short perp leg gets liquidated or funding flips during a crash.

**Holding period and frequency.** Days to weeks; one entry and one exit, but
funding is paid or received 3 times a day. Essentially a low-turnover
strategy with a high fixed hurdle (fees on two legs).

**What the evidence says.**
- Funding anchors perp to spot by design: He, Manela and Ross (2022),
  [doi:10.2139/ssrn.4301150](https://doi.org/10.2139/ssrn.4301150); Ackerer,
  Hugonnier and Jermann (2025), *Mathematical Finance*,
  [doi:10.1111/mafi.70018](https://doi.org/10.1111/mafi.70018).
- The yield has compressed. Dong (2026), same preprint as above, reports
  market-wide funding yields falling from **12.28% a year (2020-2023)** to
  **2.89% a year (2024-2026)**, below the average 3-month US Treasury bill
  yield of 4.26% in that period. The same paper reports cross-sectional
  funding carry held up better than momentum.
- Negative funding episodes are real and violent. Lim (2026) documents
  Bitcoin falling 12.6% in ten minutes on 10 October 2025, with the futures
  basis swinging from -$534 to +$833 in eight minutes and intra-minute
  spreads reaching 6.79%, [doi:10.1504/ijbc.2026.157782](https://doi.org/10.1504/ijbc.2026.157782).
  A short perp leg can be liquidated or forced to close at the worst moment.
- The older, simpler version of this trade (buy on one exchange, sell on
  another) has largely closed: Makarov and Schoar (2020),
  [doi:10.1016/j.jfineco.2019.07.001](https://doi.org/10.1016/j.jfineco.2019.07.001);
  Crépellière, Pelster and Zeisberger (2023) find cross-exchange gaps shrank
  greatly after April 2018,
  [doi:10.1016/j.finmar.2023.100817](https://doi.org/10.1016/j.finmar.2023.100817).

**What it costs us.** Two legs, each bought and sold. If both legs pay our
taker fee and slippage on entry and exit, that is 2 x 0.90% = about **1.8% of
the notional** per round trip (about 1.1% if the perp leg pays a smaller
exchange fee). At a 2.89% a year funding yield, a 1.8% round trip takes about
225 days of funding to repay (about 140 days at 1.1%). With maker entries on
the spot leg the entry cost drops, but a market-neutral book still needs
months of holding to make sense. Below a ~5% annual funding yield, after
fees and a Treasury bill benchmark, there is little left.

**Can we test it now?** No. We have no funding-rate history, no perpetual
prices, no two-leg (spot + perp) positions, and the 8% funding rate in
`config.py` is a fixed paper estimate, not real market funding. This is worth
building only after the data exists.

### 4. Mean reversion in ranges and after liquidation cascades

**The idea.** Two different trades share one name. In a range, buy after a
sharp drop toward the bottom of the range and sell the bounce back to the
middle. After a liquidation cascade, buy once forced selling stops, expecting
a snap-back.

**Why the edge should exist.** Forced sellers (liquidated longs) cannot
choose their price, so they push price below fair value. When the forced
selling ends, buyers step back in. In quiet ranges, price oscillates around
a level because there is no new information.

**Holding period and frequency.** Minutes to a few days. High frequency:
many signals, many round trips.

**What the evidence says.**
- Daily cross-sectional reversal exists, but mostly in **illiquid** coins:
  Zaremba, Bilgin and Long (2021) find the last day's losers beat last day's
  winners across 3,600+ coins, driven by illiquidity; the largest, most
  tradable coins show daily *momentum* instead,
  [doi:10.1016/j.irfa.2021.101908](https://doi.org/10.1016/j.irfa.2021.101908).
  That is a warning for us: on BTC/ETH/XRP the effect runs the other way.
- Cascades are violent and fast. Lim (2026) (above) shows the 10 October
  2025 event was over in minutes, with spreads up to 6.79% and futures
  leading spot. A 15m candle is far too slow to buy the exact low, and the
  spread alone would exceed a small bounce target.
- The published mean-reversion backtests we could find are blog and
  working-paper level, often on 15m perpetual futures, with strong evidence
  of out-of-sample decay. There is no peer-reviewed result we can lean on.

**What it costs us.** This is the worst case for fees: many round trips, each
0.90% of the stake. Our day trading test on 15m candles (a trend variant, but
the same cost structure) made 88 to 152 trades a year and paid $3,955 to
$5,905 in fees on a $10,000 account. A mean-reversion rule would trade at
least that often. A 1% bounce target is smaller than the 0.90% round trip.

**Can we test it now?** Partly. The backtest engine is long-only trend and
the day trade engine is a trend variant; there is no range or cascade rule.
We have 12 months of 15m crypto (one falling year) and no liquidation,
open-interest, mark-price, or bid/ask spread data. A 15m test would not
capture the minutes that matter. Not worth testing until better data exists.

### 5. Buy and hold (the benchmark)

**The idea.** Buy the coin and hold it. No rules, no stops, one round trip
ever.

**Why it should be a benchmark.** It is the simplest thing an owner could
do, so it is the bar every long-only strategy must clear. Any strategy that
cannot beat it after fees is a costly way to hold.

**What the evidence says.** Over our full data, holding BTC made +19,893%
from 2016 to mid-2025 and **-54.61%** from mid-2025 to December 2026. Holding
both coins lost 45.79% over the held-out 18 months. Holding also survived
two 70%+ drawdowns. So in a rising decade holding is nearly impossible to
beat; in a falling 18 months it is easy to beat. A strategy must be judged on
**both** blocks, and on drawdown: our v2 rules made +0.83% with a 12.78% max
drawdown during the 18 months when holding lost 45.79%.

**What it costs us.** One round trip ever: about 0.90% (or 0.61% with a maker
entry). Almost no fee drag.

**Can we test it now?** Yes. The backtest page shows buy-and-hold for the
same dates on every result, and `tools/research.py` reports it per block.
