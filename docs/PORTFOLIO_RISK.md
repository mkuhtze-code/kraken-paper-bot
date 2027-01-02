# Pool risk (paper only)

Pool risk guards the whole `$50,000` paper pool, not one bot. It runs in the
runner before every automatic new entry across all pool bots. Exits, stops,
liquidations, take-profits, stop moves and manual closes are never blocked.

## One source

`portfolio.py` is the single source for the limits, the entry guard, the
Exposure numbers and the pool kill switch state. The runner guard, the
dashboard JSON (`portfolio` key in `docs/data/dashboard.json`), the Exposure
view and the control panel all read the same snapshot from
`portfolio.build_snapshot`.

The challenge bot (`challenge-50-to-1000`) is separate: it is not a pool
member, its wallet is not counted in pool equity, and it does not count in
pool exposure. Its own `$40` kill floor works exactly as before.

## Pool equity

Pool equity = free cash + each pool member's slice equity (slice + that bot's
own realised and unrealised profit and loss). At the start this equals the
fixed `$50,000` pool total. Free cash is the pool total minus the sum of
allocated slices.

## The three limits

Defaults live in `data/portfolio.json` under `limits` and can be changed in
the control panel (`#/control`, "Portfolio risk"):

| Plain label | State key | Default | Meaning |
| --- | --- | --- | --- |
| max pool risk | `max_pool_risk_pct` | `3` | Total open risk at most 3% of pool equity |
| max open crypto positions | `max_crypto_positions` | `3` | At most 3 concurrent positions in the correlated crypto group |
| max gross | `max_gross_pct` | `40` | Gross notional at most 40% of pool equity |

There is also a `kill_switch_drawdown_pct` setting (default `12`) for the pool
kill switch.

### Why these numbers

- **max pool risk 3%**: each bot may risk 1% of its own slice per trade. The
  pool guard caps the sum of every open position's distance to its stop so a
  normal cluster of correlated stops cannot take a large bite of the whole
  pool at once. 3% keeps a normal three-position crypto cluster inside one
  small, survivable loss.
- **max open crypto positions 3**: crypto majors move together in a drawdown.
  Counting BTC, ETH, XRP, SOL, BNB, DOGE and ADA as one correlated group stops
  one drop from hitting many longs at the same time (for example seven 1%
  risks stacked in one direction). Three positions still lets the pool take a
  small basket of setups.
- **max gross 40%**: gross notional is the total size of all open positions
  before leverage netting. A 40% ceiling limits how much market exposure the
  pool carries at one time, even when stops are close and the dollar risk
  looks small.

### How open risk is counted

For each open pool position: open risk = quantity x distance from the current
price to its hard stop (in pool dollars, never negative). A position without a
stop uses its recorded `risk_amount` as a fallback. For a proposed new entry
the runner sizes the trade with the same `ledger.calc_trade` used by
`ledger.open_position`, then adds quantity x distance from entry to stop and
the new notional to the pool totals.

Gross notional is the sum of each open position's notional value. Correlated
count is the number of open pool positions whose base symbol is in the
correlated crypto group. The default group is BTC, ETH, XRP, SOL, BNB, DOGE
and ADA. To use a better grouping, edit `correlated_groups` in
`data/portfolio.json` (a list of base symbols, or a mapping of group name to a
list of base symbols).

## What happens when a limit is hit

The entry is refused before any position or cash changes:

- the bot log gets a record with action `POOL_BLOCK` and the plain reason
  (for example "Pool guard: the correlated crypto group would have 4 open
  positions, over max open crypto positions 3. Pinbar wanted long BTC/USD."),
  plus the usual skip record from the entry caller;
- the block is saved in `data/portfolio.json` under `blocked_entries` with the
  time, bot, pair, side, reason and the numbers that failed;
- the Exposure view in More lists recent blocked entries, so it is clear that
  the bot wanted in and the pool said no;
- the bot's own rules, fills, fees and sizing are unchanged when the guard
  allows an entry.

Exits and stops are not routed through the pool guard at all.

## Pool kill switch

The runner reads pool equity from the same exposure snapshot after each run
and keeps a high-water mark (starting at the `$50,000` pool total). If pool
equity falls 12% from its high (or the `kill_switch_drawdown_pct` setting),
the pool kill switch trips:

1. the pool kill switch is latched ON in `data/portfolio.json`;
2. every bot is paused through the global pause (all bot states get
   `paused: true`, `data/PAUSED` is written) and no market checks or new
   entries run;
3. ONE alert goes out through `notify.py` with the pool equity, high-water
   mark, drawdown and limit;
4. later runs stay paused and send no second alert.

The pool kill switch is separate from each bot's own kill floor and each bot's
own drawdown pause. Those rules stay unchanged (including the challenge bot's
`$40` floor).

The owner resets it in the control panel (`#/control`, "Reset pool kill
switch"). The reset clears the latched state, sets the high-water mark to the
current pool equity, removes `data/PAUSED`, resumes the bots and records the
reset time. The same action is available on the server as
`python runner.py --reset-pool-kill` (workflow mode `reset_pool`).

## Files

- `portfolio.py`: limits, state normalisation, exposure snapshot, entry guard,
  blocked-entry log, kill switch state transitions.
- `runner.py`: calls the guard in `_open_bot_position` (the shared entry point
  for every automatic entry path), enforces the kill switch in `run_once`,
  adds the `portfolio` snapshot to the dashboard, and implements
  `reset_pool_kill_switch`.
- `notify.py`: `format_pool_kill` sends one pool alert.
- `data/portfolio.json`: limits, correlated groups, high-water mark, kill
  switch state and recent blocked entries. The bot workflow commits it.
- `docs/index.html`, `docs/app.js`: Exposure view in More and the Portfolio
  risk card in the control panel.
