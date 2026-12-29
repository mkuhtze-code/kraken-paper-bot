# Strategy playbook: the clean way to build a strategy we trust

A short checklist to follow for every new trading idea. It turns "this looks
good on a chart" into a decision with numbers, with a written reason to say
no. Paper only. Nothing here is financial advice.

Use it with [`STRATEGY_RESEARCH.md`](STRATEGY_RESEARCH.md) (which strategies
to test) and the platform docs: the backtest page, `data/bots.json`,
[`STRATEGY_REVIEW.md`](STRATEGY_REVIEW.md) and
[`PLATFORM.md`](PLATFORM.md).

## The eight rules in one screen

1. Start from a reason, not a chart pattern.
2. Write the rule with 3 to 5 numbers, before testing.
3. Costs first: beat 0.90% taker and 0.61% maker round trips first.
4. Test on three time blocks, one market it never saw, and check neighbours.
5. Read the distribution, not the top curve.
6. Climb the ladder: idea, backtest, four weeks paper, small size.
7. Run a weekly loop: generate, score, breed, review.
8. Do not do the things that fool people.

The one rule that matters most is **number 3: costs first**. If an idea
cannot beat fees on the first honest look, nothing else about it matters.

---

## Step 1. Start from a reason, not a chart pattern

Write one sentence, before any test:

> "We take this trade because __________ is willing to lose, and here is why
> they keep doing it."

Examples of a reason: forced sellers after liquidations cannot choose their
price; levered longs pay funding to hold a perp; slow information spreads
over weeks; a long-term uptrend earns part of a big move while sitting out
deep falls. "The chart looks like it always bounces here" is not a reason.

**Kill this step if** you cannot name the other side and why they lose. **Kill
it if** the reason only appears after you looked at the results.

**Where it lives:** one paragraph in the idea note (the PR description or a
short file under `docs/research/ideas/`; that folder is created with the
first idea).

## Step 2. Write the rule with 3 to 5 numbers, before testing

Pick at least 3 and at most 5 numbers (for example: fast average, entry
lookback, stop, exit average). Write them down with the entry, stop and exit
sentences and the market and timeframe. Then do not change them while you
look at results.

Our live rules already follow this: bot 1's v2 has four numbers (100, 55, 5,
5) and a fixed ATR length of 14. Fewer numbers means fewer ways to fit the
past by accident.

**Kill this step if** the rule needs 7 numbers, if a rule changed after you
saw a result, or if two changes are made at once (you cannot tell which one
helped).

**Where it lives:** the rule table in the note, the backtest page settings
(fast average, slow average, entry lookback, stop, risk), `profiles.py` and
`data/bots.json` when it is promoted.

## Step 3. Costs first

Before looking at return, curve or win rate: put our real costs in and check
the round trip.

- Taker entry + taker exit: **0.90% of the stake** (0.40% + 0.05% each way).
- Maker entry + taker exit: **0.61% of the stake** (0.16% entry; the limit
  order may not fill).
- Our backtest uses 0.40% fee + 0.05% slippage per fill. The live paper bots
  pay 0.40% per fill with no slippage. Never lower these numbers.
- Count the trades. A rule with 100+ round trips a year at 0.90% of a stake
  that is 30-45% of the account pays 27-40% of the account in fees in a
  year. State that number in the note before anything else.

**Kill this step if** the idea needs a lower fee to look positive, if maker
fills are assumed for every order, or if the fee line is missing from the
summary.

**Where it lives:** the backtest page "Fee and slippage per fill (%)"
setting; the day trading table (taker vs maker, 1x vs 2x); `fees.py`;
`docs/DAYTRADING_BACKTEST.md`.

## Step 4. Test on three blocks of time and one market it never saw

Split the history into three blocks and write the dates down first:

- **Tune:** the oldest block (our current development block is 2016-06-01 to
  2025-06-30).
- **Prove:** a later block used to check the tuned rule. Our platform split
  has two blocks today; until it changes, use the first two-thirds of the
  development block to tune and the last third to prove.
- **Sealed holdout:** 2025-07-01 onward in the current split. Open it
  **once**, after the choice is made, and record the result. Once opened, it
  is used up for that family of rules.

Also test **one coin or pair the rule was never tuned on**. If you tuned on
BTC, check ETH or XRP as a cold test. And check the **neighbours** of the
chosen setting: if 100 is good, 80 and 120 must also be good (a plateau). A
single great spike surrounded by bad settings is a fit to noise, not an edge.

**Kill this step if** the rule only works on the tune block, if the chosen
setting is a spike, or if the holdout was looked at before the choice was
written down.

**Where it lives:** `tools/research.py both` (development and held-out
tables), `python3 backtest.py --split`, the backtest page dates and its
warning when dates overlap the block the rules were chosen on, the split
shown in `docs/data/backtest/index.json`, and the method note in
`STRATEGY_REVIEW.md` section 2.

## Step 5. Read the distribution, not the top curve

For every batch of variants, write down five numbers:

- **Median return** after fees (the middle result, not the best).
- **Share that beat fees** (share of variants with a positive net result).
- **Share that beat holding** on the same dates.
- **Spread** (worst to best, or the middle 80% of results).
- **Worst drawdown** and the number of trades.

A top curve of 1,000 variants is not skill. With enough tries, one will look
great by luck. Published method work says exactly this: Bailey, Borwein, López
de Prado and Zhu (2016) on the probability of backtest overfitting
([doi:10.21314/jcf.2016.322](https://doi.org/10.21314/jcf.2016.322)), and
Bailey and López de Prado (2014) on the Deflated Sharpe Ratio
([doi:10.3905/jpm.2014.40.5.094](https://doi.org/10.3905/jpm.2014.40.5.094)).
A high score only counts if the neighbours score well too, and if the number
of variants tried is small enough to state in the note.

**Kill this step if** the note shows one curve, if the trade count is too low
to mean anything (under about 30 trades on the tune block), or if the result
depends on one or two trades. A ratio such as profit factor above 2 from 9
trades is not a signal.

**Where it lives:** the tables in `docs/STRATEGY_REVIEW.md` and
`docs/DAYTRADING_BACKTEST.md` (median, spread, worst drawdown, fees, share
beating holding). A scorecard page that shows the same for a batch of
variants is being built alongside the backtest page.

## Step 6. The promotion ladder

Each step has a written kill criterion. Kill = stop, write the reason in the
note, and archive the result. Do not re-tune on the same data to pass a step.

**A. Idea (1 page).**
- Pass: one reason sentence (Step 1), 3-5 numbers (Step 2), market and
  timeframe, and the data it needs already exist.
- Kill: no reason, no numbers, or the data does not exist yet (move it to the
  data list in `STRATEGY_RESEARCH.md`).

**B. Backtest (the distribution).**
- Pass: positive after taker fees on the tune block and the prove block;
  neighbours are good; at least 30 trades; worst drawdown 25% or less; beats
  holding, or loses less with a clearly lower drawdown in a falling block;
  positive after fees on the sealed holdout, opened once.
- Kill: needs maker fees to be positive without counting missed fills; one
  number away from the choice is negative; holdout is negative; drawdown is
  over 25%; the result rests on 1-2 trades.

**C. Paper (four weeks, live bot in `data/bots.json`).**
- Pass: four weeks, at least 2 closed trades, fills and exits match the rule,
  no liquidation, net result inside the backtest's spread.
- Kill: wallet down more than 5% from start; drawdown reaches 15% (the 25%
  kill switch auto-stops the bot first); fewer than 2 trades in four weeks
  when the backtest expected more (treat as a rule or data bug); any exit that
  the rule did not call for; the reason sentence stops being true (for example
  funding falls below the Treasury bill yield).

**D. Small size (future; not built, the platform is paper only).**
- Entry: after a clean paper run, at 1x leverage, 0.25% risk per trade, one
  bot, a fixed 3-month review date, and the owner's written approval.
- Kill: drawdown over 10%; realised slippage above the 0.05% modelled; a
  rolling 20-trade result below the backtest's worst 10%; any rule change
  needed to keep it alive.

**Where it lives:** `data/bots.json` (add or pause a bot; `enabled`,
`maker_entry`, `leverage`), `data/bots/<id>/log.jsonl` (every decision,
skip and exit with its reason), `runner.py` (the 25% drawdown kill switch and
per-bot pause), `state.json` (trades, equity, drawdown). The ladder and the
approval are written in the candidate's review doc, like
`STRATEGY_REVIEW.md`.

## Step 7. The weekly research loop

One loop per week, on the development block only. The sealed holdout stays
closed until the owner opens it.

**1. Pick and write (30 minutes).** Take 1-3 ideas from the shortlist in
`STRATEGY_RESEARCH.md`, or from a failure note in a past review. Write the
reason sentence and the 3-5 numbers before any run.

**2. Generate the batch.** A small grid around the current setting, one
number at a time: for example fast average {50, 100, 150, 200}, entry
lookback {20, 40, 55, 80}, stop {3%, 4%, 5%}. Cap a week's batch at about
100 variants and write down how many you tried. Today this is the `VARIANTS`
list in `tools/research.py`; a generator script for a parameter grid is the
next small tool to add.

**3. Score.** For each variant, on tune and prove blocks only: median
return after fees, share beating fees, share beating holding, spread, worst
drawdown, trade count. Score a variant against its neighbours, not on rank
alone.

**4. Breed.** Keep the plateau (the variants whose neighbours are also
good). Change one number at a time, record which variant came from which
(parent -> child), and rerun. Do not pick the single top of 1000; the
Deflated Sharpe Ratio exists for exactly that trap.

**5. Open the holdout (rare, by the owner).** When the owner decides a
candidate is ready, open the held-out block once. Log the date, the exact
settings and the result in the candidate note. After that the holdout is
used up for that family.

**6. Approve, park or kill.** The repo owner approves a promotion. The
person or agent who generated the variants does not approve it. The
decision, with the kill reason if it is a no, goes in the review doc.

**Where the leaderboard lives:** `data/backtest/research_results.json`
(the file that `python3 tools/research.py both --json
data/backtest/research_results.json` writes; it is re-created on each run, so
commit it with the weekly note) and the readable table in
`docs/STRATEGY_REVIEW.md`. A scorecard page on the same data is being built
alongside the backtest page; until it lands, those two files are the
leaderboard.

## Step 8. What we will not do

These things fool people. Each is a rule, not a preference.

1. **No tuning on the holdout.** It is opened once, after the choice is
   written down. If you look, it is burned.
2. **No lowering fee assumptions.** 0.40% taker, 0.16% maker, 0.05% slippage
   per fill. No "maker fee for all fills", no zero slippage, no ignoring
   missed maker fills.
3. **No leverage on an unproven edge.** 1x until a strategy has passed the
   paper step. The platform's leverage cap (default 2, hard max 5) is not a
   target.
4. **No reading a 1000-variant top score as skill.** Show the median, the
   spread and the share that beat fees and holding, and say how many variants
   were tried.
5. **No long-only result that loses to holding in a rising market.** Crypto
   history is mostly a bull run; holding is the bar.
6. **No changing several numbers at once, no deleting losing variants, no
   changing the dates or the split after seeing the result,** no rewriting
   the rule to match the trades.
7. **No single-curve screenshots.** Every decision shows the distribution.
8. **No news or AI notes as a signal.** They are reading only and never
   change a buy or sell.
9. **No real money.** This platform is paper only; a real-money switch is a
   separate, deliberate project (see the README).

## Where each step lives on the platform

- **Step 1, reason.** Idea note (PR description, or a file under
  `docs/research/ideas/` once the first idea exists).
- **Step 2, rule and numbers.** Backtest page settings; `profiles.py`;
  `data/bots.json` (`timeframe`, `profile`, `strategy`, `maker_entry`);
  `rules.py` and `daytrade.py` for the shared rule code.
- **Step 3, costs.** Backtest page fee and slippage fields; taker vs maker
  day trading table; `fees.py`; `config.py` (0.40%, 0.16%, 0.05%).
- **Step 4, three blocks and plateau.** `tools/research.py both`;
  `backtest.py --split`; backtest page date warning; split in
  `docs/data/backtest/index.json`; method in `STRATEGY_REVIEW.md`.
- **Step 5, distribution.** Tables in `STRATEGY_REVIEW.md` and
  `DAYTRADING_BACKTEST.md`; scorecard page (being built) on top of
  `docs/data/backtest/index.json` and `data/backtest/research_results.json`.
- **Step 6, promotion ladder.** `data/bots.json` (add, `enabled`, pause);
  `data/bots/<id>/log.jsonl` and `state.json`; `runner.py` (25% drawdown
  stop, per-bot pause); the `data/PAUSED` and `data/bots/<id>/PAUSED` kill
  switches.
- **Step 7, weekly loop.** `tools/research.py` (batch);
  `data/backtest/research_results.json` (leaderboard); scorecard page;
  `STRATEGY_REVIEW.md` tables; owner approval in the PR or review doc.
- **Step 8, never-do list.** Enforced by review, by the fixed fee constants
  in `config.py`, by the leverage cap in `registry.py`/`config.py`, and by
  the fact that the platform is paper only.

## One-page checklist (copy this into a PR or note)

- [ ] Reason: one sentence, names the other side and why they lose.
- [ ] Rule: 3 to 5 numbers written down before the first run.
- [ ] Cost: taker 0.90% and maker 0.61% per round trip shown first.
- [ ] Trades and fees per year stated (fees as % of the account).
- [ ] Blocks: tune, prove, sealed holdout dates written down.
- [ ] One unseen coin or pair checked.
- [ ] Neighbours of the chosen setting checked (plateau, not a spike).
- [ ] Distribution: median, share above fees, share above holding, spread,
      worst drawdown, trade count.
- [ ] Number of variants tried is stated.
- [ ] Holdout opened once, after the choice, result logged.
- [ ] Kill criteria for the next step written before starting it.
- [ ] Decision: promote / park / kill, signed by the owner.
