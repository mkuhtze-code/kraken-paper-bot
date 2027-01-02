# Bot platform: how it works (plain English)

This page explains the multi-bot paper-trading platform. **Paper only:** no real
orders, no broker keys, no money can move. Leverage, liquidation prices,
funding and maker fills are paper estimates only. Nothing here is financial
advice.

The platform runs several independent bots from one repo. Each bot has its own
paper wallet, its own rules profile, its own state and log, its own news feed
and its own page on the dashboard. Each bot also carries its own **name,
market, asset, timeframe, run length (or no limit) and total loss cap (or no
cap)**. The owner can create and edit bots from the phone dashboard or the MCP
tools.

- Bot list: `data/bots.json`
- One check: `runner.py` (GitHub Actions: the primary ticker is a free Cloudflare Worker cron that asks GitHub to start the workflow every 5 minutes; GitHub's own 5-minute cron stays as a backup. There is no time-based skip: every run checks every enabled bot, one run at a time through a workflow concurrency queue, and each bot's last-candle record stops double trading)
- Dashboard: `docs/index.html` (GitHub Pages, phone first)
- Old single-bot guide: `README.md`

## 1. How to add a bot

1. Open `data/bots.json` on GitHub (web editor is fine).
2. Add one object to the `bots` list. Copy an existing bot and change the
   fields.

```json
{
  "id": "crypto-xrp-15m",
  "name": "Crypto XRP 15m",
  "market": "crypto",
  "symbol": "XRP/USD",
  "data_source": "kraken",
  "timeframe": "15m",
  "enabled": true,
  "wallet": 10000,
  "profile": "crypto",
  "duration_days": 2,
  "loss_cap_usd": 500
}
```

| Field | Meaning |
| --- | --- |
| `id` | Short unique name. Lower-case letters, numbers and `-`. 2 to 32 characters. It is the folder name under `data/bots/`. Do not change it later. |
| `name` | Name shown on the dashboard. |
| `market` | `crypto`, `stock` (alias `stocks` accepted by the MCP tools) or `forex`. |
| `symbol` | One supported symbol, or a list for one bot (bot 1 uses `["BTC/USD", "ETH/USD"]`). Crypto: `BTC/USD`, `ETH/USD`, `XRP/USD`, `SOL/USD`, `ADA/USD`, `DOGE/USD`, `AVAX/USD`, `LINK/USD`, `DOT/USD`, `LTC/USD`, `BCH/USD`. Stock: `NVDA`, `AAPL`, `MSFT`, `AMZN`, `GOOGL`, `META`, `SPY`. Forex: `EUR/USD`, `GBP/USD`, `USD/JPY`. A symbol with no data in that market is refused with a clear reason. |
| `source_symbol` | Optional, stock or forex only. The ticker used by the data source. By default it is worked out from `symbol`: `NVDA` stays `NVDA`, and `EUR/USD` becomes `EURUSD=X` (`GBP/USD` -> `GBPUSD=X`, `USD/JPY` -> `USDJPY=X`). Add it only if you need a different ticker. |
| `data_source` | Optional at add/edit time: auto-chosen when left out. `kraken` for crypto (default), `binance` for crypto spot (public market data, no keys), `yahoo` for stock and forex `1d`, `histdata` for forex intraday (`15m`, `1h`, `4h`): 15m bid data from `data/backtest` resampled up to the bot's timeframe. The runner refuses a wrong pairing. |
| `timeframe` | Optional. Size of the **closed candles** the bot looks at: `15m`, `1h`, `4h` or `1d`. Crypto can use all four. Stock is `1d` only. Forex can use all four (intraday uses `histdata` 15m bid data, resampled to `1h`, `4h` or `1d`). Default when left out: `4h` for crypto, `1d` for stock and forex, so the first four bots keep working as before. The rule follows the timeframe: the bot picks the trend rule that fits the chosen timeframe, with the same rule numbers. `15m` is the fastest the 5-minute tick can support; this is not high-frequency trading. |
| `enabled` | `true` runs the bot. `false` keeps it on the dashboard as OFF and never ticks it. |
| `wallet` | Paper wallet balance in virtual dollars at the start. |
| `profile` | Rules profile name: `crypto`, `stock`, `forex`, `crypto-pinbar` for the daily pin bar bot, or `crypto-daytrade` for day trading bots. `crypto-daytrade-median` is kept only for the historical pre-registered median day-rule paper test (`docs/PAPER_TEST_MEDIAN_DAY.md`); that bot was deleted on 2027-01-02. When left out it is chosen from the market. |
| `duration_days` | Optional number of days greater than 0, or `null`/left out for no limit. The run starts on the first tick after the bot is created, enabled or restarted. When the time is up the bot stops by itself with the reason `Stopped: 2 day run ended`. |
| `loss_cap_usd` | Optional dollar amount greater than 0, or `null`/left out for no cap. Checked on **every tick before any trade** at the current mark-to-market equity against the run-start equity. At or over the cap the bot stops with the reason `Stopped: loss cap $500 reached`. |
| `restart_token` | Optional internal marker (set by the dashboard Restart button and the MCP edit tool). A new value makes the next tick start a fresh loss cap and duration from that tick's equity, keep the bot's record and open positions, and clear the stopped state. |
| `strategy` | Optional: `trend` (default, the rules above, long only unless `allow_shorts` is true) or `daytrade` (day trading: 15m entries, 4h trend filter, long AND short). Day trading is crypto only, needs `timeframe: "15m"` and profile `crypto-daytrade`; anything else is rejected with a clear error. |
| `leverage` | Optional number, default **2**. The most leverage the calculator may use. Must be at least 1 and not above `leverage_max`. `1` means no borrowing. The challenge bot is set to `5x` and the pinbar bot to `1x`. The challenge rule and restart mapping are in `docs/CHALLENGE_RESTART_2027-01-02.md`. |
| `leverage_max` | Optional per-bot ceiling, default **5** for new bots. Crypto bots may set up to the hard maximum of **50**; stock and forex bots stay at 5; anything above 50 is rejected with a clear error ("leverage_max 51 is above the hard maximum of 50"). `leverage` above this bot's `leverage_max` is rejected too. At 3x or more the bot page shows a plain warning and the funding cost. The calculator cuts the size (less leverage) so the stop stays at least 1.6x nearer than the liquidation price. |
| `risk_mode` | Optional `"pct"` (default) or `"usd"`. `"pct"`: `risk_value` is a share of the bot's equity (`0.01` = 1%), the default on the old bots. `"usd"`: `risk_value` is a dollar amount per trade (for example `250`), the default `$250` on the demo day bot. Every trade risks the same money; the stop distance sets the size. |
| `risk_value` | Optional number for `risk_mode` (default `0.01` for pct, `250` for usd). For `"pct"` it must be at most 0.10 (10%). |
| `day_entry` | Day trading only, optional: `current` (default), `confirm2` (two closes beyond the signal close) or `fresh4h` (first 6 hours after a fresh 4h breakout). Only `current` and `confirm2` run live. |
| `day_exit` | Day trading only, optional: `filter_flip` (default, the only live exit). The other tested exits (`target_1.5`, `target_2`, `target_3`, `trail_4h`, `time_8`, `time_16`, `time_32`) are backtest-only and rejected in `data/bots.json`. |
| `note` | Optional short label shown under the bot name (plain words), for example "demonstration only, loses to fees". |
| `maker_entry` | Optional `true` or `false`, default `false` (taker entry 0.10%). `true` places the entry as a limit order at the signal price (maker fee 0.10%), filled only if a later candle trades through it within 3 candles, otherwise cancelled. |
| `slippage_mode` | Optional `measured` (default for crypto bots) or `none`. `measured` applies the measured $10k p90 slippage per fill from `docs/EXECUTION_EDGE.md` by symbol (BTC 0.30 bps, ETH 0.75 bps, XRP 1.55 bps, SOL 1.32 bps; 1.55 bps where no line exists) on every entry and exit fill, logs it on every trade and stores `slippage_usd` and `slippage_bps` on the trade. Stock/forex bots default to `none`. |
| `allow_shorts` | Optional `true` or `false`, default `false`. Trend and pinbar bots only; false leaves the long-only rule and all existing results unchanged. True lets the bot go SHORT (paper only) on the mirror rule: for trend bots, close below the fast average, a fresh lower low over the `breakout` lookback, and the fast average falling over `slope_lb`; exit when the close goes above `exit_ma` or the hard stop is hit. Size uses the same risk to the stop; fees per side, slippage against the position on both sides, and the bot's normal fill rule work the same as longs. A simple borrow cost of **0.03% of the short notional per calendar day** (about 10.95% a year) is charged while the short is open. This rate is a **stated paper assumption**, not a real borrow rate. Logs explain both sides (`No entry: ...` for a long, `No short: ...` for a short), and an open short shows SHORT on the bot card and in the trade feed with its own profit path. Currently on for `challenge-50-to-1000` and `pinbar-level-1d`. |
| `scorecard_exempt` | Optional `true` or `false`, default `false`. `true` marks a bot that is part of a **running pre-registered fixed test**. No live bot uses it now: the former `crypto-day-median` 28-day test was deleted on 2027-01-02 and is not running (`docs/PAPER_TEST_MEDIAN_DAY.md`). See "Scorecard and automatic pause rules" below. |

3. Commit. The next scheduled run starts the new bot with its own
   `data/bots/<id>/` folder (state, log, news). It shows up on the dashboard
   after that run.

### Create, edit, delete and restart from the phone dashboard

The dashboard (`docs/index.html`) is a full control panel. The **Create a bot**
form has name, market, asset, timeframe, starting money, run length in days
(empty = no limit), total loss cap in dollars (empty = no cap), risk per trade
(percent of equity or dollars), leverage (1 to 5 for a new bot, ceiling 5;
crypto hard maximum 50), fee mode (taker or maker entry) and slippage mode
(`measured` or `none`). Defaults are filled in: $10,000 start, 1% risk per
trade, 1x leverage, taker fee, no slippage model. The asset and timeframe
lists only offer pairs that have data, and a pair with no data is blocked with
the same plain reason the runner gives. Leverage at 3x or more shows a plain
warning and adds funding cost on the borrowed part.

Each bot page has **Edit bot** with the current values filled in: name, asset,
timeframe, starting money, run days, loss cap, risk per trade, leverage, fee
mode (maker/taker) and slippage mode. One save writes all changes to
`data/bots.json` and the card shows the new values at once. `allow_shorts` is
a per-bot registry setting (default false) edited in the registry, not in the
basic form; an edit keeps the bot's existing `allow_shorts` value. The edit keeps the
bot's record and equity history; it does not reset the bot. Use **Restart**
only for a fresh run (fresh loss cap and duration from current equity).

**Asset or timeframe change with an open trade:** if the asset or timeframe
changes while a trade is open, the bot closes the open trade at the next
check at market with the normal taker fee and the bot's slippage mode, then
switches to the new asset or timeframe. Waiting maker limit orders for the old
setting are cancelled. The log record says `SETTING CHANGE EXIT` and the save
result on the page tells the owner this will happen. A multi-asset bot keeps
its list; change that list in `data/bots.json`.

**Change log:** every edit is compared with the bot's saved settings on the
next tick and logged with time, field, old value and new value (`EDIT` in the
bot log, and `recent_changes` in the bot state). The bot page shows the last
few changes under **Last changes**. This covers dashboard edits, MCP edits and
hand edits to `data/bots.json`.

**Delete bot:** the bot page has a two-step **Delete this bot** button: tap
once to see what will be lost, then confirm. A successful delete removes the
bot from the page list at once and re-fetches the list; this browser remembers
the deleted id and keeps it out of the still-stale dashboard file until the
next tick lands, then clears the marker (the tick stays the long-term source). Delete removes the bot from
`data/bots.json` (so it leaves the dashboard and the MCP list) and moves its
state, trade record, log, news and any open trade record to
`data/deleted/<id>-<timestamp>/` (UTC stamp, for example
`data/deleted/crypto-xrp-20261230T195500Z/`). The folder keeps `state.json`,
`log.jsonl`, `news.json` and adds `open_positions.json` and `deleted.json`, so
the history is kept and a mistake can be undone by hand. The last bot cannot
be deleted.

Creating, editing, deleting and restarting write `data/bots.json` and the
archive folder through the GitHub Contents API (`main` branch). The owner
supplies one fine-grained GitHub token for this repo only with Contents read
and write (and Metadata read-only). It is stored only in this browser's
`localStorage` under `paperbot_github_token`; it is never committed or shown
in a URL. If a save fails on auth, the page says the token is missing or lacks
Contents read/write, not a raw status code. The same add, edit (all fields
above) and delete actions work from MCP for a client that has the token; see
`docs/MCP.md` (`paper_bot_add_bot`, `paper_bot_edit_bot`,
`paper_bot_delete_bot`). On each bot card the dashboard shows the name, asset,
timeframe, money left, loss cap used of total, time left and the stop reason
when stopped.

### Two automatic stops

Both stops are checked in `runner.py` on every tick, before any trade:

- **Time up:** at or after the run end the bot is marked stopped and the state
  stores `Stopped: <n> day run ended` (for example `Stopped: 2 day run ended`).
- **Loss cap hit:** current equity is marked to market (open positions at the
  latest available price, not only closed trades) and compared with the
  run-start equity. At or over the cap the bot is marked stopped and the state
  stores `Stopped: loss cap $500 reached`.

A stopped bot stays stopped, keeps its record and does not reopen on its own.
It is skipped by ticks (no new trades) and shows the reason on the dashboard.
**Restart** on the dashboard (or a new `restart_token` through MCP) starts a
fresh cap and duration from the current equity. The existing 25% drawdown
kill switch stays separate and unchanged.

### Scorecard and automatic pause rules

Every bot gets a scorecard from its own record **since its run start**
(`scorecard.py`). The numbers are: return % after fees and slippage, profit
factor (sum of winning trades divided by the absolute sum of losing trades),
win rate, closed trade count and trades per week, max drawdown over the whole
equity curve since run start, fees paid and slippage paid as a share of
run-start money, days without a closed trade, and a grade. The grade judges the
whole curve and all closed trades, never one best trade. The same thresholds
are shown on the dashboard and returned by the read-only MCP tool
`paper_bot_get_scorecard`.

**Grades (fixed):**

- **failing:** any auto-pause rule below is met.
- **weak:** not failing, and any of: return at or below 0% with at least one
  closed trade; profit factor below 1.25 over 10 or more trades; max drawdown
  at or above 12%; or no closed trade for 7 days or more while enabled.
- **strong:** at least 10 closed trades, return above 0%, profit factor at
  least 1.5, and max drawdown at most 10%.
- **ok:** everything else, for example too few trades to grade. A new bot with
  no closed trades yet is **ok**, not failing.

**Auto-pause rules (fixed, checked on every tick before any trade and again
after the tick's mark):**

1. **Drawdown:** max drawdown since run start at or above the existing **25%**
   kill level. Reason: `Auto-paused: drawdown 25.40% reached the 25% kill level.`
2. **Loss cap nearly used:** loss cap used at or above **90%** of the cap
   (mark to market against run-start equity, only when the bot has a loss cap).
   Reason: `Auto-paused: loss cap 92.0% used ($460.00 of $500.00) is at or above the 90% near-cap level.`
3. **Negative return:** return below 0% after at least **10** closed trades.
   Reason: `Auto-paused: return -3.25% after 12 closed trades (minimum 10 trades for this rule).`
4. **No closed trades:** no closed trade for **14 days or more** while the bot
   is enabled. Reason: `Auto-paused: no closed trade for 14.2 days (limit 14 days while enabled).`

When a rule fires, the bot is marked stopped (`stop_kind: auto_pause`) with a
plain `stop_reason` that begins `Auto-paused:`. It keeps its record and stays
stopped until the owner restarts it (dashboard Restart button or a new
`restart_token` through MCP). The stop is written to the small log
`data/auto_pause_log.jsonl` with `time`, `bot`, `rule`, `reason` and `numbers`,
and shown in the dashboard auto-pause log. It also appears in the bot's own
log. Rules, fees, risk and leverage do not change.

**Pre-registered test exemption:** a bot with `"scorecard_exempt": true` is
part of a running fixed test. No live bot is currently exempt: the former
`crypto-day-median` 28-day test was deleted by the owner during the audit
cleanup on 2027-01-02 at 12.7 hours with 0 trades, so it is not a result
(`docs/PAPER_TEST_MEDIAN_DAY.md`). An exempt bot still gets the full scorecard
every tick and can grade failing, but the auto-pause rules do **not** stop it
during its test. Disabled bots are not auto-paused (they are already off).

### Paper cost model (owner-approved 2026-12-30; fee source per venue 2027-01-01)

- **The fee must match the exchange the prices come from.** The fee model is
  picked from each bot's `data_source` (and, on the backtest page, from the
  venue of the candle series):
  - `kraken` prices: **Kraken Pro spot Tier 1, 0.40% maker / 0.80% taker**
    ([kraken.com/pro/fees](https://www.kraken.com/pro/fees), read 2026-12-30;
    `docs/DAILY_PROFIT_FEASIBILITY.md` Part A). Taker round trip 1.60%.
  - `binance` prices: **Binance spot Regular User, 0.10% maker / 0.10% taker**
    (binance.com/en/fee/schedule, read 2026-12-30). Bybit spot is the same
    0.10% / 0.10% (bybit.com/en/fee/spot, read 2026-12-30).
  - Backtest series: crypto candles are **Coinbase Exchange** data, so they
    use **Coinbase Exchange $0K-$10K, 0.40% maker / 0.60% taker**
    (help.coinbase.com Exchange fees, read 2026-12-30). Stock and forex series
    (Yahoo Finance, HistData) keep the 0.10% / 0.10% default assumption.
  - FX ORB keeps no taker fee (fixed spread estimate + 5 bps slippage).
- **Slippage: measured per symbol, default for crypto bots.** BTC 0.30, ETH
  0.75, XRP 1.55, SOL 1.32 bps; 1.55 bps where no line exists (measured $10k
  p90 values in `docs/EXECUTION_EDGE.md`). It is applied to every entry and
  exit fill when `slippage_mode` is `measured`, and a crypto bot without the
  field now defaults to `measured`. Crypto trend bots fill at the live ticker
  at check time (with slippage); volume breakout, pinbar and day-trade bots use
  next-open entries; the backtest engine always fills at the next candle open.
- **Fill price differs by rule, on purpose (for now).** The backtest page and
  Python engine fill at the open of the next candle after a signal. Volume
  breakout, pinbar and day-trade live bots do the same. Crypto trend bots
  (including the challenge bot) instead use the live ticker price at check
  time, with the existing fee and slippage. Making live trend fills next-open
  as well is a change to discuss, not done in this fix.
- **The bot page and dashboard show the fee model, fee source and slippage.**
  Existing trade history is not rewritten; new fills use the new rules.

Other useful commands (run from the repo root):

```bash
python3 runner.py --list                              # show all bots and their profile
python3 runner.py                                     # tick every enabled bot once
python3 runner.py --pause --bot crypto-xrp --reason "testing"   # pause one bot
python3 runner.py --resume --bot crypto-xrp                     # resume one bot
python3 runner.py --pause --reason "market chaos"     # global kill switch (all bots)
python3 runner.py --resume                            # release the global kill switch
```

On GitHub: **Actions -> paper-bot -> Run workflow**. Pick `mode = pause` or
`resume`. Put a bot id in `bot` to pause or resume only that bot; leave it
empty for the global switch. You can also commit or delete `data/PAUSED` for
the global switch, or `data/bots/<id>/PAUSED` for one bot.

Pausing never closes an open position. It freezes that account. Exits resume
when the bot is resumed.

### External ticker: the owner's setup steps (plain words)

The bots need one thing from the owner: a ticker outside GitHub. Do these steps
once. (The full external ticker is the primary source of ticks; GitHub's own
cron stays as a backup.)

1. **Make the token (GitHub).** GitHub -> your picture -> **Settings ->
   Developer settings -> Personal access tokens -> Fine-grained tokens ->
   Generate new token**.
   - **Repository access:** Only select repositories -> `kraken-paper-bot`.
   - **Repository permissions -> Actions: Read and write.** That is the
     "Actions: write" permission for this repo only.
   - Pick a short expiry (for example 90 days) and generate it. Copy the token.
   - **Never put the token in this repo, in a file, or in `data/bots.json`.**
     It goes only in the Worker secret below, or in the cron-job.org header.
2. **Pick one ticker.**

   **Option A (primary): Cloudflare Worker cron (free).** The code is in
   `tools/external_tick/worker.js` and `tools/external_tick/wrangler.toml`. It
   asks GitHub to start the `paper-bot` workflow every 5 minutes. From the
   repo folder:

   ```bash
   cd tools/external_tick
   npx wrangler login                     # one-time browser login on your computer
   npx wrangler secret put GITHUB_TOKEN   # paste the token when asked
   npx wrangler deploy                    # cron */5 * * * * is in wrangler.toml
   ```

   Open the Worker URL in a browser to see "paper-bot tick worker is running".
   That page does not call GitHub; only the 5-minute cron does.

   **Option B (free second option): cron-job.org.**
   1. Make a free account at https://cron-job.org and choose **Create cronjob**.
   2. **Title:** `paper-bot tick`. **Schedule:** every 5 minutes
      (`*/5 * * * *`).
   3. **URL:** `https://api.github.com/repos/mkuhtze-code/kraken-paper-bot/actions/workflows/bot.yml/dispatches`
      **Method:** `POST`.
   4. **Headers:** `Authorization: Bearer <your token>`,
      `Accept: application/vnd.github+json`, `Content-Type: application/json`.
   5. **Body:** `{"ref":"main"}`.
   6. Save it.
3. **Test it once.** For cron-job.org press **Test run**. For the Cloudflare
   Worker, wait for the next 5-minute cron, or open Cloudflare -> Workers &
   Pages -> `paper-bot-tick` -> **Triggers** -> test. Then open the GitHub
   **Actions** tab: a new **paper-bot** run should appear with event
   `workflow_dispatch`. A good answer from the API is HTTP 204 (no content).
   Every dispatch runs the full check; no run is skipped for time. A doubled
   dispatch (two runs close together) only logs a brief idle skip for a candle
   already processed, because each bot records its last processed candle and
   never trades the same candle twice. That is correct and safe.
4. **Done.** The external ticker is the main tick now. GitHub's own `*/5` cron
   in `.github/workflows/bot.yml` stays as a backup. To stop a ticker, disable
   or delete the cron job, or run `npx wrangler delete`.

### AI assistant (MCP server): the owner's setup steps (plain words)

The repo has an MCP server in `mcp/` so an AI assistant can read the bots and
ask GitHub Actions to tick, pause, resume, add or edit a bot and run a
backtest. It runs as a separate free Cloudflare Worker named
`kraken-paper-bot-mcp`. Full tool list, inputs, limits and the example call are
in [`docs/MCP.md`](MCP.md). Do these steps once on your computer:

1. **Make one fine-grained GitHub token.** GitHub -> your picture ->
   **Settings -> Developer settings -> Personal access tokens -> Fine-grained
   tokens -> Generate new token**. Repository access: Only select repositories
   -> `kraken-paper-bot`. Repository permissions: **Actions: Read and write**
   and **Contents: Read and write**. No other permissions. Never put the token
   in this repo or in a file.
2. **Make a bearer token** (a long random value, for example
   `node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"`).
   Your MCP client sends it; it is not a GitHub token.
3. **Deploy the Worker.** From the repo folder:

   ```bash
   cd mcp
   npm ci
   npx wrangler login
   npx wrangler secret put MCP_BEARER_TOKEN   # paste the bearer token
   npx wrangler secret put GITHUB_TOKEN       # paste the GitHub token
   npx wrangler deploy
   ```

   The deploy prints the Worker URL, usually
   `https://kraken-paper-bot-mcp.<your-subdomain>.workers.dev`. The endpoint is
   that URL plus `/mcp`.
4. **Connect the client.** URL:
   `https://kraken-paper-bot-mcp.<your-subdomain>.workers.dev/mcp`; header:
   `Authorization: Bearer <MCP_BEARER_TOKEN>`. The client must use Streamable
   HTTP. Ask it to list the paper bots to test the connection.

If `MCP_BEARER_TOKEN` or `GITHUB_TOKEN` is missing, the server returns a clear
error that names the secret and the `wrangler secret put` command; it never
returns a token or a stack trace.

### How bots work alone and together

- Every enabled bot gets one check per run. Each has its own wallet cash,
  positions, trades, equity curve and log: `data/bots/<id>/state.json`,
  `data/bots/<id>/log.jsonl`, `data/bots/<id>/news.json`.
- Bots never share money or positions. One bot losing does not touch another.
- A broken data source for one bot is logged as an error for that bot only.
  The other bots still run.
- **No double trades:** a bot records the last candle it processed
  (`last_processed_candle`) and trades a candle once. A rerun, an overlapping
  run or a retry logs a skip instead of a second trade. The ledger also keeps
  `entry_keys` (pair + candle time), so the same pair and candle can never be
  traded twice. The workflow also runs one job at a time. When a bot's
  `timeframe` changes, the last-candle guard is reset and the change is logged
  (`TIMEFRAME`); the entry keys are kept.
- **Ticks (primary: external ticker):** GitHub's own schedule is best effort.
  On 2026-12-29 the `*/15` cron fired only once in about 8 hours, so the bots
  sat idle for more than 12 hours. A free external ticker now does the main
  ticking: a Cloudflare Worker cron (`tools/external_tick/worker.js`) calls the
  GitHub workflow_dispatch API for `bot.yml` every 5 minutes. The in-repo
  `*/5 * * * *` cron in `.github/workflows/bot.yml` stays as a backup only.
  Exact setup steps are in the next section.
- **No time-based skip (5-minute ticks do real work):** every dispatched run
  checks every enabled bot. A 15m bot acts on a new closed candle at the first
  tick after that candle closes, so a candle is picked up within 5 minutes of
  closing. The 10-minute "last tick finished less than N seconds ago" guard was
  removed. A doubled tick (two dispatches near each other, or the Worker plus
  GitHub's cron) is still safe in two ways: only one run works at a time (the
  workflow concurrency group `paper-bot-tick` with `cancel-in-progress:
  false`, so a second dispatch waits in the queue instead of colliding or
  racing on commits), and each bot records its last processed candle, so the
  same closed candle is never traded twice. A check with no new candle logs
  one short idle skip line and still runs exit checks on the live price.
- **Gaps are reported honestly:** when a bot wakes after a gap (more than 45
  minutes since its last check), it records the gap in its own state under
  `last_gap` (start, end, seconds, minutes) and logs a `GAP` line. The dashboard
  shows "Last gap: <start> to <end> (<length>)" on the home page and the bot
  page. It does not catch up missed trades: it only looks at the newest closed
  candle for a new entry, and each candle can trade at most once.
- The 25% drawdown rule is per bot. After a 25% fall from that bot's own equity
  peak it takes no new entries. Exits still run.

## 2. The market profiles

One default profile per market. They are conservative starting points, not
fitted to any single symbol. They share the same idea: buy strength in an
up-trend, use a hard stop based on how much the market normally moves (ATR),
size the position so a stop-out costs at most 1% of that bot's equity, and exit
when the trend breaks.

| Profile | Market | Candles | Buy tests | Hard stop | Exit | Risk per trade | Trades |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `crypto-btceth-v2` | crypto (bot 1 only) | closed candles of the bot's timeframe (4h today) | close above 100-bar average, fresh 55-bar high, average rising vs 5 bars ago | fixed 5% below entry (rules v2, unchanged) | price at or below stop, or a close below the 100-bar average | 1% | any hour |
| `crypto` | crypto (XRP and other coins) | closed candles of the bot's timeframe (`15m`, `1h`, `4h` default, or `1d`) | close above 100-bar average, fresh 55-bar high, average rising vs 5 bars ago | 3 x ATR(14) below entry | price at or below stop, or a close below the 100-bar average | 1% | any hour |
| `stock` | stock | closed daily (1d only) | close above 50-day average, fresh 20-day high, average rising vs 5 days ago | 3 x ATR(14) below entry | daily open or low at the stop, or a daily close below the 50-day average | 1% | on a new trading day only |
| `forex` | forex | closed candles of the bot's timeframe (`15m`, `1h`, `4h` from resampled HistData 15m bid data, or `1d`) | close above 50-bar average, fresh 20-bar high, average rising vs 5 bars ago | 2.5 x ATR(14) below entry | at or below stop, or a close below the 50-bar average | 1% | every new closed candle |
| `crypto-daytrade` | crypto day trading (`strategy: daytrade`) | 4h trend filter + 15m trigger | 4h close above 100-bar average and the average rising over 5 bars = long only; below and falling = short only. Then on 15m: 3-candle pullback and a close above the 20-bar high (long), or 3-candle bounce and a close below the 20-bar low (short) | 1.5 x ATR(14) of the 15m candles, above entry for a short and below for a long | hard stop, the liquidation price, or the 4h filter no longer allows the direction | 1% | any hour, once per closed 15m candle |
| `crypto-daytrade-median` | crypto day trading, median day-rule variant V0022 from the fee sensitivity run (`strategy: daytrade`) | 4h trend filter + 15m trigger | 4h close above 70-bar average and the average rising over 8 bars = long only; below and falling = short only. Then on 15m: 3-candle pullback and a close above the 15-bar high (long), or 3-candle bounce and a close below the 15-bar low (short); 3 confirmation closes | 1.5 x ATR(16) of the 15m candles, above entry for a short and below for a long | hard stop, the liquidation price, or the 4h filter no longer allows the direction | 1% | any hour, once per closed 15m candle |

Details:

- **Position size** comes from the stop distance. `qty = risk dollars /
  (entry - stop + fees)`. Risk defaults to 1% of that bot's equity at entry, capped at 2%
  in code (`profiles.py`). A wide stop gives a smaller position.
- **Hard stop always set.** If a valid stop cannot be computed (not enough
  history, strange ATR), the bot logs a skip and does not buy.
- **ATR** is the 14-bar average true range: the normal size of a bar's move.
  A quiet market gets a tight stop, a jumpy market a wide one, and the position
  size adjusts with it.
- **Crypto bots run any hour.** Every tick (every 5 minutes) they
  check the live price for exits (stop hit) and the trend-break exit on the
  newest closed candle of their timeframe. A buy is checked once per new closed
  candle of that timeframe (15m, 1h, 4h or 1d). Kraken is asked for that
  interval and returns the last 720 candles (7.5 days at 15m, 30 days at 1h,
  120 days at 4h, 720 days at 1d) with the unfinished candle dropped.
- **Timeframe and stops:** the rule numbers stay the same on every timeframe.
  Stops and size come from the ATR(14) of that timeframe's candles, so a 15m
  stop is much tighter than a 4h stop, and the 2% risk cap and hard stop always
  apply. The 15m demo bot (`crypto-xrp-15m`, "Crypto XRP 15m") is XRP/USD on
  closed 15m candles with the `crypto` profile and a $10,000 paper wallet.
- **Trades per day:** the dashboard shows closed trades per day (closed trades
  divided by days since the bot started, one day minimum). It shows 0.00 for a
  new bot until its first closed trade.
- **Fee trap on fast bots:** under the owner-approved paper cost model one
  fill pays 0.10% (maker or taker) plus up to 1.55 bps measured slippage, from
  `docs/DAILY_PROFIT_FEASIBILITY.md` and `docs/EXECUTION_EDGE.md`. A round trip
  is about 2 x (0.10% + 0.0155%) = 0.231% of the stake. Five round trips a day
  cost about 1.16% of the stake a day. The cost is charged on the whole stake,
  not on the 1% risked at the stop. The fee warning on the dashboard names the
  fast bot's own timeframe and trades per day. A bot can use **maker entry**
  (limit order at the signal price: 0.10% entry, exit still taker 0.10% plus
  0.0155% exit slippage = 0.216% per filled round trip); see the "maker entry"
  field. Existing bots keep the taker default.
- **Stock and forex bots trade on market days only.** They use closed daily
  candles and never a live price. When the newest closed daily candle is the
  same as last time, the bot logs: "No new trading day for ... since the last
  check ... it acts on a fresh daily candle only, on market days". On a new
  trading day it first manages an open position (a gap below the stop exits at
  the open; a low at or below the stop exits at the stop; a close below the
  average is a trend-break exit at the close), then checks the buy tests at the
  daily close. Weekend and holiday gaps are normal for these bots.
- **Bot 1** keeps rules v2 exactly (5% fixed stop, $10,000, 4h BTC/USD and
  ETH/USD on Kraken). Its old account is copied on first run: balance, trades,
  equity history and the whole old log.
- **Rules version changes:** if a bot's saved `rules_version` differs from the
  code, that bot's account is archived under `data/bots/<id>/archive/` and a
  fresh paper account starts. Other bots are not touched.

### Day trading bots (PART A)

A bot with `"strategy": "daytrade"`, `"timeframe": "15m"` and profile
`crypto-daytrade` (or `crypto-daytrade-median`) runs the rules in `daytrade.py`.
The default day profile uses five rule numbers (plus ATR 14, 2 confirms); the
`crypto-daytrade-median` profile uses the median day-rule setting from the fee
sensitivity run (70-bar filter, 8-bar slope, 15-bar breakout, 3-candle pullback,
1.5 x ATR(16) stop, 3 confirms, `filter_flip` exit). Existing day bots keep the
default numbers unchanged. The pre-registered 4-week paper test of the median
profile on Binance spot is in `docs/PAPER_TEST_MEDIAN_DAY.md`:

1. **4h trend filter** on closed 4h candles (last 100 closed 4h candles):
   - long allowed only when the 4h close is **above** its 100-bar average and
     that average is higher than 5 bars ago (rising);
   - short allowed only when the 4h close is **below** its 100-bar average and
     that average is lower than 5 bars ago (falling);
   - otherwise no trade.
2. **15m trigger** on the last closed 15m candle (the signal candle), only in
   the direction the 4h filter allows:
   - long: the 3 candles before the signal made a pullback (their lowest low
     is below the lowest low of the 3 candles before them) and the signal
     closes above the highest high of the 20 candles before it (fresh 20-bar
     high);
   - short: the 3 candles before the signal made a bounce (their highest high
     is above the high of the 3 before them) and the signal closes below the
     lowest low of the 20 candles before it (fresh 20-bar low).
3. **Hard stop from the trade's own range:** `1.5 x ATR(14)` of the 15m
   candles, **or** the pullback/bounce swing beyond the entry (the lowest low
   of the 3 pullback candles for a long, the highest high of the 3 bounce
   candles for a short) when that swing is further away than the ATR stop. Set
   at entry, never moved. It is not a fixed number for every trade.
4. **Exit (current rule):** the hard stop, **or** the 4h filter no longer
   allows the direction (closed at the live price / next 15m close), **or** the
   liquidation price.
5. **Risk per trade:** `risk_mode` / `risk_value` (a dollar amount or a share
   of the bot's equity). Size = risk amount / stop distance (fees included),
   then cut to fit the bot's leverage ceiling and the cash, and cut again so
   the stop keeps the liquidation gap (see PART B). Shorts are allowed ONLY in
   this day trading mode and are always labelled.

- **Entries only on a new closed 15m candle**, once per candle (a rerun cannot
  repeat a trade). The 4h filter uses closed 4h candles only.
- **The demo bot `crypto-btc-day`** (Crypto BTC Day, note "day trading demo")
  is BTC/USD, 15m, 4h filter, **$250 risk per trade**, leverage 2x with a
  ceiling of 50x, taker entry, $10,000, entry rule **confirm2**, exit rule
  **filter_flip**. The former demo bot is no longer in the registry; the
  current live challenge and pinbar bots keep their own accounts, rules and
  wallets.
- **Variant test (PART D, 12 months of 15m Coinbase candles, $10,000 each,
  not tuned):** 24 fixed variants (8 exits x 3 entry rules), taker and maker
  = 48 rows per coin, all in `docs/DAYTRADING_BACKTEST.md` and on the backtest
  page. 19 of 144 runs made money after fees; 125 lost.
  - **Only one rule pair made money on more than one coin, with both fee
    modes: `confirm2` + `filter_flip`.** BTC: taker +46.46%, maker +71.81%
    (30/29 trades, win rate 16.7%/20.7%, worst drawdown 28%/24%). ETH: taker
    +82.86%, maker +104.93% (27 trades, worst drawdown 26%/28%). It lost on
    XRP: taker -45.23%, maker -34.80%.
  - **ETH with the current trigger and flip exit** also made money: taker
    +40.85%, maker +70.09% (57/59 trades). On BTC and XRP the current trigger
    lost (BTC taker -43.61%, maker -13.38%; XRP taker -83.30%, maker -73.42%).
  - **Every profit target (1.5x, 2x, 3x stop), the 4h trailing stop and every
    time exit (8, 16, 32 candles) lost on BTC and XRP.** On ETH a few small
    fresh-breakout combinations stayed green with 8 trades (+1% to +9%): too
    small to count as an edge.
  - **XRP:** none of the 48 runs made money; the best was -4.35% (maker,
    fresh4h + target 2x).
  - **Holding** over the same window: BTC -45.56%, ETH -48.16%, XRP -60.06%.
    88 of 144 runs beat holding, but holding lost, so beating it is not a profit.
  - **Decision:** day trading stays on as a **paper demonstration bot only**,
    set to the one variant that survived (confirm2 + filter_flip). It is a
    weak edge: 2 of 3 coins, and the worst drawdown was 28%. Do not describe
    it as profitable. Do not raise leverage or add coins to hide that.

### Leverage, loss calculator and liquidation gap (PART B)

- **How the calculator sizes one trade** (`ledger.calc_trade`, the same code
  in live and backtest):
  1. Stop distance = `|entry - stop|`, from the trade's own range (PART A step 3).
  2. Risk amount = `risk_value` dollars, or `risk_value x equity` for a percent.
     Never more than the equity.
  3. `qty = risk amount / (stop distance + entry fee + exit fee)` (fees per
     unit). A wider stop gives a smaller position; every trade risks the same
     money, not the same stop.
  4. Cut the notional to fit the bot's leverage ceiling (`min(leverage,
     leverage_max)`) and the cash: `margin = notional / leverage`,
     `margin + entry fee <= cash`.
  5. **Liquidation gap:** the stop distance must be at most 60% of the
     distance to the liquidation price (a 1.67x gap, at least the 1.6x gap).
     If not, lesser leverage is used (`leverage_used`) until it fits. At 2x a
     long is liquidated at `entry x (1 - 1/2)`; at 5x at 80% of the entry; at
     50x at 98% of it.
  6. Skip the trade and log the plain reason if no size fits (no cash, zero
     risk amount, or a bad stop).
- **Liquidation price (paper estimate, isolated margin, no maintenance
  margin):** long = `entry x (1 - 1/leverage)`, short = `entry x (1 + 1/leverage)`.
- **Runner liquidation check:** on every tick, for every open position, if the
  price has reached the liquidation price (before the stop) the runner closes
  the position **at the liquidation price**, logs `LIQUIDATION` with the reason,
  and records the trade with exit kind `liquidation`. Never silent. Because of
  the gap rule this should only happen on a gap straight through the stop.
- **Funding (paper estimate):** `FUNDING_RATE_ANNUAL = 0.08` in `config.py`,
  i.e. 8% a year on the borrowed part (`notional - margin`), accrued each tick,
  about $0.22 per $1,000 borrowed per day. Shown in the calculator block and in
  the 3x+ warning. 1x borrows nothing, so funding is 0.
- **3x or more:** the bot page shows a plain warning banner naming the
  leverage, the move that reaches liquidation, the funding cost per $1,000
  borrowed per day, and the risk setting. The home card tags the bot with its
  leverage.
- **Calculator block on the bot page** (`bot-calc`): it leads with the worst
  case in dollars and percent ("If the stop is hit you lose $X (Y% of your $Z)"),
  then the build (position size x stop distance, plus round-trip fee and
  slippage), then the per-coin stop move as a small detail line ("stop move on
  1 BTC: $X (Y%)"). When the leverage ceiling cuts the size below the risk
  setting it says so in plain words ("At 1x leverage the largest position is
  $X, so this trade risks Y% of equity. Your setting is Z%."). Below that:
  entry, stop price, position size (qty and dollars), margin, leverage used (set
  and ceiling), liquidation price and distance to it (and the gap in multiples
  of the stop distance), the round-trip fee in dollars, and the funding
  estimate per day. With an open position it shows that position; for a flat
  day trading bot it shows the next-trade example from the latest market check.
  Position cards use the same worst-case and stop-move wording.

#### The owner's worked example (plain words)

You have **$500** of your own money and you use **50x** leverage. That lets you
open a position of **$25,000** (50 x $500).

You set the calculator to risk **$250**, which is 1% of the $25,000 position
and half of your own money. So the stop distance is **1%** from the entry
(a 1% stop). The calculator works this out from the stop distance first, then
buys the size that loses $250 at that stop.

Fees are charged on the whole $25,000, both on the way in and on the way out:
- **Taker fees** (0.10% each way under the owner-approved paper model): about
  **$25 in and $25 out = $50**, plus measured slippage (about $8 round trip at
  1.55 bps on $25,000), so about **$58**. A stop-out therefore costs about
  **$308**: the $250 stop loss plus about $58 of costs.
- **Maker entry** (0.10%) and taker exit (0.10%): about **$25 in and $25 out =
  $50**, with no entry slippage and exit slippage only, about **$54**. A
  stop-out costs about **$304**.

At **50x** the price-only liquidation sits **2% from the entry** (`100 / 50`).
Once the taker fees are counted the real margin runs out sooner: liquidation is
**about 1.2% away**. The 1% stop is still **closer than 1.2%**, so the stop must
fire first. The gap rule (stop at most 60% of the distance to the price-only
liquidation) agrees: 1% is 50% of 2%, so 50x is allowed on this trade. The gap
rule uses the price-only liquidation price, so treat the 1.2% figure as a
warning: at high leverage, fees move the real liquidation price closer.

What this example shows: at high leverage the fees and the funding are a big
part of the money at risk. A $250 stop loss is not a $250 loss when the fees are
added, and 50x only gives a 2% room to liquidation before fees.

### Maker entries (PART C)

- Per-bot setting `"maker_entry": true|false` (default `false`: taker market
  entry 0.10%; the existing bots keep their default).
- With maker entry the signal places a paper **limit order at the signal
  price** (the signal close), with no entry slippage. It fills only if a
  **later** candle trades through it (`low <= limit` for a long, `high >= limit`
  for a short) within **3 candles** (`MAKER_FILL_CANDLES`), at the limit price
  with the **maker fee 0.10%**. If no candle trades through it in 3 candles the
  order is **cancelled** and the trade is missed.
- The **exit is always taker**: 0.10% fee plus 0.0155% measured slippage.
- Round trip: **0.216%** with a filled maker entry (0.10% + 0.10% + 0.0155%)
  instead of **0.231%** with taker both ways (0.10% + 0.0155% twice).
- The bot page labels the mode ("maker entry" or "taker entry"), shows any
  waiting limit order (limit, stop if filled, candles left), and the log records
  `LIMIT` (placed), `MAKER LIMIT FILLED` and `CANCEL` (not filled in time).
- The backtest page shows **both fee paths** for the same day trading rules
  side by side (taker and maker) in a precomputed table: 8 exits x 3 entry rules x taker/maker.

## 3. Where the data comes from

| Market | Source | What | Key needed |
| --- | --- | --- | --- |
| crypto | Kraken public API | live Ticker price and closed OHLC candles at the bot's timeframe (15m, 1h, 4h or 1d) | no |
| crypto spot (`binance`) | Binance public market data (`data-api.binance.vision/api/v3/klines` and `/ticker/price`) | USDT spot pair as a USD proxy; closed klines at the bot's timeframe (15m, 1h, 4h or 1d), unfinished candle dropped; live last price | no |
| stock | Yahoo Finance chart JSON (`query1.finance.yahoo.com/v8/finance/chart/<TICKER>?range=2y&interval=1d`) | 2 years of daily candles; today's unfinished bar is dropped | no |
| forex (1d) | Yahoo Finance chart JSON (`EURUSD=X`, `GBPUSD=X`, ...) | 2 years of daily candles; today's unfinished bar is dropped | no |
| forex (15m/1h/4h) | `histdata` (`data/backtest/EURUSD_15.csv`, `GBPUSD_15.csv`, `USDJPY_15.csv`) | committed 15m bid candles, resampled in code to `1h`, `4h` or `1d`; last close is the paper price | no |

- **Stooq was tried and does not work.** Its CSV download answers with a
  JavaScript proof-of-work challenge page (bot protection), not CSV data, so
  the bot cannot read it. Yahoo Finance chart JSON was verified working for
  stocks (NVDA) and forex (EURUSD=X) with about 500 daily bars each, free and
  without a key. That is the stock and forex source.
- Stock and forex bots need at least 80 daily candles of history before they
  trade (about 4 months). The 2-year range covers that.
- The source is recorded per bot: `data_source` in `data/bots.json`, printed in
  every `START` log line and shown on the bot page.
- A source problem is logged as an error for that bot and never stops the run.
- **Binance spot (`binance`)**: used by the pre-registered median day-rule paper
test (`docs/PAPER_TEST_MEDIAN_DAY.md`). It reads only public market data from
`data-api.binance.vision`; no API keys, no account and no orders. Pair mapping
is `BTC/USD` -> `BTCUSDT` (USDT as a USD proxy), the same convention as the
committed Binance spot 15m files in `data/backtest/`.
- **Limits:** free data is daily candles for stock. Stock therefore signals at
  most once a day, after the market has closed. Forex intraday uses committed
  15m bid data resampled in code, so new candles stop at the file end
  (2026-11-13); it is a paper source only. Crypto uses closed candles of its
  own timeframe (15m, 1h, 4h or 1d) plus a live price, so
  a stop can be checked on each tick (every 5 minutes). 15m is the
  fastest timeframe this runner can support; it is not high-frequency trading.

## 4. News per bot

Each bot watches its own feeds and only keeps headlines about its own symbol:

- **Google News RSS search** for each symbol and name (for example "XRP",
  "Nvidia", "EUR/USD"), limited to the last 7 days, and
- **one Yahoo Finance headline RSS feed** for the first symbol of the bot.

Feeds used (all free, no key):

- `https://news.google.com/rss/search?q=<query>+when:7d&hl=en-US&gl=US&ceid=US:en`
- `https://feeds.finance.yahoo.com/rss/2.0/headline?s=<symbol>&region=US&lang=en-US`

How it works:

- **Fetch rate:** at most once every 20 minutes per bot (about 3 times an
  hour), not on every run. The last fetch time is saved in
  `data/bots/<id>/news.json`.
- **Filter:** a headline is kept only if its title contains the symbol or a
  known name for it as a whole word: `BTC/USD` <-> "bitcoin", "btc";
  `ETH/USD` <-> "ethereum", "ether", "eth"; `XRP/USD` <-> "xrp", "ripple";
  `NVDA` <-> "nvidia", "nvda", "jensen huang"; `EUR/USD` <-> "eur/usd", "euro",
  "ecb". Other symbols match their own ticker word (for example `SOL/USD` ->
  "sol", `ADA/USD` -> "ada"). The list is in `news.py` (`KEYWORDS`).
  Matching is on the title only. Duplicates are dropped. The matched symbol is
  saved with each headline.
- **Store:** newest 30 headlines per bot in `data/bots/<id>/news.json`. The bot
  page shows the newest 12.
- **Failures:** a feed error is logged (`NEWS_ERROR`) and the other feeds still
  work. A news failure never fails a tick.
- **News never changes a buy or sell decision.** It is for reading only. The
  trading rules use prices only. This is true with or without AI.

The dashboard shows the news list on each bot's page, and the log lines sit
beside the decisions in that bot's log and in the "Last decisions" card.

## 5. AI notes: what they do and what they cost

- **Key name:** `AI_API_KEY`. Add it in GitHub: repository **Settings ->
  Secrets and variables -> Actions -> New repository secret**, name
  `AI_API_KEY`, value = a Google Gemini API key (free tier is fine, from
  Google AI Studio). Do not put the key in a file.
- **What it does:** when new headlines arrive, the AI reads up to 12 of them
  and writes a short plain note: what happened, good or bad for this symbol,
  how big a deal. The note is saved in `data/bots/<id>/news.json`, shown on the
  bot page and logged. It never changes a buy or sell decision.
- **Model:** `gemini-2.5-flash` via the Gemini API
  (`generativelanguage.googleapis.com`). The model name is in `config.py`
  (`AI_MODEL`).
- **Without the key:** no AI call is made. Raw headlines are shown, the log
  says `AI_OFF` ("AI notes are off: no AI_API_KEY is set") and nothing else
  changes.
- **If AI fails:** the error is logged (`AI_ERROR`) and the tick continues.
  Raw headlines are still shown. AI can never fail a tick.
- **Cost control:**
  - one AI call only when there are new headlines since the last one;
  - at most one AI call per bot per candle (4 hours for crypto, 1 day for
    stock and forex);
  - at most 12 headlines per call (`AI_MAX_HEADLINES_PER_CALL` in `config.py`);
  - the token count Gemini reports is logged with every call (`AI_NOTE ... N
    tokens`) and saved on the dashboard next to the note.
- **Rough cost:** the prompt is about 12 short headlines plus a few fixed
  instructions, roughly 500 to 900 tokens per call. With 4 bots and up to 6
  calls per bot per day, that is under about 25,000 tokens a day. Gemini's
  free tier costs $0; on a paid tier a flash model is a few cents per million
  tokens, so the daily cost is well under $0.01. Check Google's current price
  page before you rely on this. The logged token counts are the real measure.

## 6. Dashboard

Open https://mkuhtze-code.github.io/kraken-paper-bot/ on a phone (360 px wide,
no sideways scroll, all buttons at least 44 px tall). The page only reads
`docs/data/dashboard.json`. It cannot place orders.

**Home**

- Combined total equity across all bots, total profit or loss since start and
  today's change, open positions, bots on, fees paid, closed trades.
- One combined equity line across all bots (dashed line = total start).
- **Scorecard summary** table at the top: every bot by grade, worst first
  (failing, weak, ok, strong), with return, profit factor, trades, max
  drawdown, days without a closed trade and the one-line reason. The fixed
  grade and auto-pause thresholds are shown in a "Fixed rules" block below it,
  followed by the auto-pause log (time, bot, rule, numbers and reason).
- A card per bot: equity, profit or loss since start, today's change, ON /
  PAUSED / AUTO-PAUSED / OFF badge, scorecard grade, reason and key numbers,
  and "last checked X ago". Tap a card to open the bot.
- A status card ("Last checked X ago", green/amber/red dot) with the **bot
  state on its own line** (for example "Bot state: 5 of 5 ON, not paused"), a
  "Refresh now" button, a refresh result line, and a warning when a pause is on.
  When the last check is older than 45 minutes the page says "No check since
  HH:MM, the automatic ticker is not running" and the banner says plainly that
  the bots are alive but idle (on and not paused) and will check the market
  when the next tick runs. The bot state stays visible separately so an old
  check time is not read as a pause. The page also shows the last gap (start,
  end, length) after a bot wakes from a long quiet period.
- **Refresh now:** the button shows "Checking..." and fetches the newest
  `docs/data/dashboard.json` straight from the GitHub API with the cache
  bypassed (fallback: the page data file uncached, so an old browser or Pages
  cache is not reused). It then shows a clear result with the check time and
  the data time. If nothing has changed it says so plainly, for example "No new
  check since 10:49 (6 hours ago). Data time: ...". If the fetch fails it says
  so and keeps the old data on screen.

**Bot page**

- **Scorecard** block: grade pill, one-line reason, return after fees and
  slippage, profit factor, win rate, closed trades, trades per week, max
  drawdown, fees and slippage paid as a share of run-start money, days without
  a closed trade, and whether an auto-pause rule is met or the bot is exempt
  (pre-registered test).
- Equity chart with the starting balance as a dashed line.
- Numbers: equity, PnL since start, today's change, cash, fees paid, max
  drawdown, trades, **trades per day**, **timeframe**, **round trip cost**
  (0.231% taker, 0.216% maker entry), the fee rate and source, **money left**,
  **loss cap used of total**, **time left** and any stop reason, **leverage**
  (with the bot ceiling and the 50x hard max), **maker entry** (yes/no and fee)
  and **funding paid** (paper estimate, 8% a year on the borrowed part). For a
  15m or 1h bot a plain **fee warning** sits above the numbers: 0.10% fee +
  1.55 bps measured slippage per fill = about 0.231% per round trip, 5 round
  trips a day costs about 1.16% of the stake a day. A bot at 3x or more also
  gets a plain **leverage warning** banner.
- Open positions: leverage, position size in dollars, margin used, liquidation
  price and distance to it (paper estimate), funding cost so far with the rate,
  entry mode, hard stop, distance to stop in percent, last price, entry price,
  size, money at risk, and why the bot bought (or shorted: positions and trades
  carry a **SHORT** tag). A waiting maker limit order is shown too.
- Market check: pass or fail for each buy test, with the numbers behind it.
  For day trading bots: the 4h trend (long/short/flat) and the 15m trigger.
- Last trades: buy and sell price, side (SHORT tag for shorts), leverage,
  profit or loss, exit tag (stop loss, stop gap, trend break, 4h flip,
  **liquidation**) and the plain exit reason.
- News list with the newest AI note (or "AI notes are off") and matched symbol.
- Last decisions: the newest log lines for that bot, including the news and
  AI lines.

## 7. Backtest page (read only)

The backtest page is at https://mkuhtze-code.github.io/kraken-paper-bot/backtest.html
(link: **Backtest page** on the dashboard home). It tests the rules on past
prices. It never trades and never reads or changes a bot's wallet or state.
Nothing on this page can place an order or move paper money.

**What you can pick**

- Each live bot with its own timeframe: Bot 1 (Crypto BTC/ETH: BTC/USD and
  ETH/USD together, 4h), Crypto XRP (XRP/USD, 4h), Stock NVDA (NVDA, daily),
  Forex EUR/USD (EUR/USD, daily) and Crypto XRP 15m (XRP/USD, 15m).
- Standalone picks (no live bot uses them): BTC/USD or ETH/USD alone on 4h,
  BTC/USD, ETH/USD or XRP/USD alone on 1h, and BTC/USD, ETH/USD or XRP/USD
  alone on 1d.
- The date range (UTC days, both ends included).
- The rule settings, kept to the real ones:

| Setting | What it means | Live value |
| --- | --- | --- |
| Fast average (bars) | Buy only when the close is above this average and the average is rising. | 100 (crypto), 50 (stock, forex) |
| Slow average (bars) | Sell when a candle closes below this average (trend break). | 100 (crypto), 50 (stock, forex) |
| Entry lookback (bars) | A buy also needs a close above the highest high of this many bars before it. | 55 (crypto), 20 (stock, forex) |
| Stop type and size | The hard stop, set at entry and never moved: a percent below entry, or a multiple of ATR(14). | bot 1: 5%; crypto: 3 x ATR; stock: 3 x ATR; forex: 2.5 x ATR |
| Risk per trade (%) | How much of the bot's equity the stop may cost. Capped at 2%, same as live. | 1% |
| Fee and slippage per fill (%) | Costs charged on every buy and sell fill. The default fee matches the data venue (Coinbase Exchange for crypto backtest candles: 0.40% maker / 0.60% taker; 0.10% for the others). Slippage is measured per symbol (BTC 0.30, ETH 0.75, XRP 1.55, SOL 1.32 bps; 1.55 default). | 0.60% / 0.0155% on Coinbase crypto, 0.10% / 0.0155% default |

Fixed, same as live: the average slope check uses 5 bars, ATR uses 14 bars,
long only, no leverage in this interactive backtest, one position per symbol.
**Reset to live bot settings** puts the settings of the selected bot back (the
dates stay). The day trading rules (15m entries, 4h filter, long and short, 1x
and 2x, taker vs maker) are precomputed in a separate table on the same page.

**What it shows**

- A candlestick chart: fast and slow averages, a green triangle under every
  buy, an orange triangle above every sell, and the red dashed hard stop while
  the trade was open. Drag to pan, pinch or + / - to zoom, tap a candle for
  its price.
- The account equity under it on the same dates, with the start balance as a
  dashed line.
- The numbers: trades, win rate, total return, max drawdown, fees paid,
  profit factor, time in market, CAGR, and buy-and-hold for the same dates.
- Every trade, with the plain reason it bought and the plain reason it sold,
  and the biggest wins and losses.
- **Add to compare** (up to three settings, A, B, C) shows a table side by
  side so you can see whether a change helps or just fits the past.
- The venue, the data range and the candle counts are printed above the
  result (Coinbase Exchange for crypto, Yahoo Finance for stock and forex).

**How it is built (and what it costs to load)**

The page runs the rules in your browser on the candle file you pick. The
engine in `docs/backtest-engine.js` is a line-by-line copy of `bt_engine.py`,
which calls the live rule functions in `rules.py` (`rules.evaluate_entry`,
`rules.evaluate_exit`, `rules.stop_for`). `docs/backtest.js` is the page code. Tests check that the browser
engine, `bt_engine.py` and the backtest tool (`tools/research.py`) give the
same trades on the same candles and settings, and that bot 1's default run
is the published backtest (+754.75%, 227 trades, 18.91% max drawdown).

I did not precompute results: every date range and setting is computed for
real, so the trade list is exact. To keep it light on a phone, the candles are
stored as compact binary files, one per symbol and timeframe, and loaded only
when you pick that bot or symbol. The chart draws only the candles in view.

Page and data sizes (uncompressed; GitHub Pages also compresses them on the
wire):

| File | Size |
| --- | --- |
| Page: HTML, CSS, scripts, index | about 88 KB uncompressed (HTML 6 KB, CSS 14 KB, scripts 58 KB, index 9 KB, plus the index file); about 24 KB compressed on the wire in the test browser |
| BTC/USD or ETH/USD, 4h (23,178 candles) | 604 KB each |
| XRP/USD, 4h (11,747 candles) | 306 KB |
| NVDA, daily (2,512 candles) | 66 KB |
| EUR/USD, daily (2,599 candles) | 68 KB |
| XRP/USD, 15m, last 12 months (35,018 candles) | 912 KB |
| BTC/USD, ETH/USD or XRP/USD, 1h, last 2 years (17,513 candles) | 456 KB each |
| BTC/USD, ETH/USD or XRP/USD, daily, full range | 51 to 81 KB each |

So the first pick (bot 1) loads about 1.2 MB of candle data at most once (the
browser caches it); XRP 4h loads 306 KB; NVDA and EUR/USD load about 67 KB
each; the XRP 15m demo bot loads 912 KB; a 1h pick loads 456 KB. Only one pick
is loaded at a time. The page footer shows the size of what was loaded.

**Data and range on the page**

- Crypto 4h: Coinbase Exchange hourly candles resampled to 4h UTC. BTC/USD and
  ETH/USD from 2016-06-01; XRP/USD from 2019-02-26 (its Coinbase listing).
- Crypto daily: the same hourly candles resampled to 1d UTC (full range).
- Crypto **1h**: Coinbase hourly candles, **last 2 years only**
  (BTC/USD, ETH/USD, XRP/USD).
- Crypto **15m**: Coinbase 15m candles, **last 12 months only**, XRP/USD only.
  Ten years of 15m candles is too big for a phone page, so the 15m history is
  one year; the page prints "15m history covers the last 12 months only" above
  every result.
- Stock and forex daily: Yahoo Finance chart JSON, 10 years: NVDA from
  2016-12-29, EUR/USD from 2016-12-29. Today's unfinished bar is dropped.
- Prices in the page files are rounded: BTC, ETH and NVDA to 2 decimals,
  XRP to 4, EUR/USD to 5. Fees, slippage, risk and the rules are exact.
- The pages are rebuilt by the **backtest-data** workflow
  (`tools/fetch_history.py` then `tools/build_backtest_page.py`).

**Research data for the next strategy tests (added 2026-12-30)**

These files are committed under `data/backtest/` and
`data/backtest/derivatives/` and tracked in `data/backtest/manifest.json`
(source, range, bars, gaps, missing bars, last updated). They are stored for the
research loop and the next strategy tests. All are free, no-key sources. The
three FX 15m bid files are also loaded by the backtest page for the disabled
`forex-orb` profile (fixed spread estimate per pair, not real quote history);
the other research files are not loaded by the page.

| Data | Source | Range (UTC) | Files / bars | Notes |
| --- | --- | --- | --- | --- |
| FX 15m, EUR/USD, GBP/USD, USD/JPY | HistData.com free ASCII M1 (bid), resampled to 15m UTC | 2021-01-03 to 2026-11-13 | 3 files: EURUSD 142,984; GBPUSD 142,906; USDJPY 142,900 bars | Bid quotes only; fixed spread estimate per pair: EUR/USD 0.8 pips, GBP/USD 1.2 pips, USD/JPY 1.0 pips (`spread_pips`, labelled `fixed_estimate`; ask = bid + spread). HistData free archive ends 2026-11-13 and has recurring source holes: EURUSD 707 gaps / 3,592 missing 15m bars; GBPUSD 702 / 3,632; USDJPY 708 / 3,646 (weekend closures excluded from gap count). |
| Crypto 15m, 8 more coins | Binance Vision public spot 15m klines (USDT pairs) | 2023-12-01 to 2026-12-29 | 8 files (SOL, ADA, DOGE, AVAX, LINK, DOT, LTC, BCH), 108,000 bars each | Same shape as `XRPUSD_15.csv` (`t,o,h,l,c,v`); no gaps; USDT used as USD proxy; not Coinbase/Kraken. |
| Funding, BTC/ETH/XRP perpetuals | Binance Vision USDT-M monthly fundingRate | 2020-01-01 (XRP 2020-01-06) to 2026-11-30 | 3 files, 7,578 bars each (XRP 7,562), 8-hourly | `t,funding_interval_hours,funding_rate`; no gaps. |
| Open interest, BTC/ETH/XRP perpetuals | Binance Vision USDT-M daily metrics (last 5-minute snapshot each day) | BTC 2021-01-01, ETH/XRP 2021-12-01 to 2026-12-28 | BTC 2,188; ETH 1,854; XRP 1,854 daily bars | `t,open_interest_contracts,open_interest_usdt`; no gaps inside the listed range; earlier ETH/XRP metrics files do not exist. |
| US stocks + SPY daily | Yahoo Finance public chart JSON | 2016-12-30 to 2026-12-29 | 7 files (NVDA updated; AAPL, MSFT, AMZN, GOOGL, META, SPY new), 2,512 bars each | Same shape as old `NVDA_1440.csv`; 96 weekday gaps are exchange holidays, not filled. |

Data size after this fetch: `data/` is about 87 MB (`data/backtest/` about
75 MB); the largest file is 7.1 MB, under GitHub's 100 MB per-file limit, so
the files are committed directly (no Git LFS or external storage).

**How to refresh the research data** (run from the repo root; needs network,
not used by research code or tests):

```bash
python3 tools/fetch_histdata_fx.py        # FX 15m bid + fixed spread estimate
python3 tools/fetch_binance_15m.py        # 8 crypto 15m files
python3 tools/fetch_binance_derivatives.py  # funding 8h + daily open interest
python3 tools/fetch_yahoo_research.py     # NVDA/AAPL/MSFT/AMZN/GOOGL/META + SPY daily
python3 tools/build_backtest_page.py      # only needed because NVDA changed
python3 tools/research_data.py --check    # manifest vs CSVs + gap checks
python3 -m unittest discover -s tests
```

**Forex opening range breakout (ORB) result:** the owner's FX ORB rule is in the
backtest core (`bt_engine.simulate_orb`, `docs/backtest-engine.js` `simulateOrb`)
and the research loop (`--rule orb --market forex --timeframe 15m`). The disabled
profile/bot `forex-orb` is in `profiles.py` and `data/bots.json` (`enabled: false`).
The rule opens the day at 22:00 UTC (17:00 New York standard; about 11:00 NZ in
summer, 10:00 NZ in winter), uses the last two candles of the previous day as
the band, enters on the first 15m close outside it, and charges the fixed spread
estimate per pair plus 0.05% slippage per fill. The full test and its tables are
in `docs/FOREX_ORB.md`; the verdict is **REJECT** (all 24 tested settings lose
money after cost; no proposal; sealed slice also negative). No live bot, fee,
risk or leverage setting was changed.

**Cross-sectional momentum result:** the cross-sectional family is in the research loop
(`--rule xsec --market crypto --timeframe 1d`, 144-setting bounded space) and uses the 8
new 15m coin files plus BTC/XRP 15m aggregated to UTC daily bars, with SPY and BTC daily
closes as 200-day filters. It is a spot-style test at 1x with no funding charged, taker
0.40% + 0.05% slippage per fill. The full test and its tables are in
`docs/CROSS_SECTIONAL.md`; the verdict is **REJECT** (0 of 144 settings positive on both
tune and prove, median fitness -72.27%, best -38.25%, sealed slice not opened). No live
bot, fee, risk or leverage setting was changed.

**Funding carry and open-interest result:** two more manual-only research families are in
the loop (`--rule carry` and `--rule oi`, crypto daily, on the existing BTC/ETH/XRP
funding 8h and daily OI files plus cached daily prices; three coins only). Carry tests 72
settings (entry threshold, 1/3/7 day funding average, hold until flip or 1/3/7 days,
spot-style vs actual 8h perp funding on the held notional). OI tests 48 settings (four
OI/price quadrants, 1/3/7 day lookback, trend gate or standalone, spot vs perp funding).
The full test, baselines, distributions and limits are in `docs/FUNDING_CARRY.md`; the
verdict is **REJECT for both** (carry: 0/72 positive on tune+prove, median fitness
-89.92% vs buy-and-hold median +239.18% tune / +197.52% prove; OI: 2/48 positive on both
but both exceed 25% drawdown and the best is a lone spike, median fitness -22.99% vs
buy-and-hold -16.75% tune / +60.70% prove). No proposal, sealed block not opened, no
robustness run, and no live bot, fee, risk, leverage or funding setting was changed.

Gap policy: no bar is invented or interpolated. Missing bars stay missing and
are counted per file in `data/backtest/manifest.json` (`gaps`, `missing_bars`,
`gap_examples`). The gap check reports gaps only; `tools/research_data.py
--check` fails if the manifest no longer matches the CSVs. `data/backtest/sources.json`
remains the older Coinbase/Yahoo manifest; the new manifest is the one for the
files above. FX bid/ask history for 5+ years was not available free: Dukascopy
minute files needed about 11,000 requests and timed out too often, and the
Twelve Data free demo is limited to EUR/USD and USD/JPY with no GBP/USD or
bid/ask, so HistData bid quotes plus the documented fixed spread are used.

**Fast bots and fees on the page**

When you pick a 15m or 1h bot, the page shows a plain fee warning above the
result: 0.10% fee + 1.55 bps measured slippage per fill = about 0.231% of the
stake per round trip, and 5 round trips a day costs about 1.16% of the stake a
day. It also shows trades a day next to trades, and the same warning text on
each fast bot's dashboard page. The cost model is not lowered for fast bots:
0.10% taker and 1.55 bps measured slippage stay. A **Use maker fee 0.10% to
compare** button labels a maker-fee comparison (0.216% per round trip: maker
entry 0.10% + taker exit 0.10% + 0.0155% exit slippage; limit orders only, and
a maker fill may not happen); press Reset to live bot settings to go back to
the taker model.

**Day trading table on the page**

A section under the setup card shows the day trading rules (15m entries, 4h
trend filter) precomputed by `tools/daytrade_report.py` on 12 months of 15m
candles for BTC/USD, ETH/USD and XRP/USD: 8 exits x 3 entry rules x taker/maker
(all 48 rows per coin), sized with the same loss calculator as the live bot
($250 risk per trade, 2x leverage, 50x ceiling, 1.6x liquidation gap), with
trades, win rate, average win, average loss, fees, worst drawdown, return and
the buy-and-hold line for the same window. It is honest about losses: 125 of
144 runs lost money. The table scrolls
sideways on a phone (`dt-wrap`), inside the page, with no sideways scroll of
the page itself. The same numbers are in `docs/DAYTRADING_BACKTEST.md`.

**The warning on shared data**

The current rules were chosen on **2016-06-01 to 2025-06-30** (the
development part) and checked once on **2025-07-01 to 2026-12-29** (the
held-out part). The page shows a warning when your dates overlap the span the
rules were chosen on, and a note when the dates are in the held-out part (trying
many settings there makes it fitted data too). It also says plainly: a good
result on shared data is not proof.

**What a backtest cannot tell you**

- It cannot tell you what prices will do next. It runs one past path.
- If you try many settings and keep the best, the best one is fitted to the
  past. That is why the compare view exists, and why the page warns.
- Fills are a model: buy at the signal close plus slippage, stop at the stop
  price (or at the open if the candle gaps below it), sell at the close minus
  slippage. Real fills can be worse.
- The venue is not the live venue for crypto (Coinbase history, Kraken live).
- Stock and forex history is daily and 10 years long; the 25% drawdown kill
  switch is not simulated; and open positions at the end are closed at the
  last close so the numbers are complete.
- Past results are not a forecast. Paper only. Not financial advice.

## 8. Tests

```bash
python3 -m unittest discover -s tests
```

650+ tests, no network needed. They cover: two bots running independently
without sharing state; a paused bot does not trade while another bot does; the
global kill switch; risk never over 2% per bot (all four profiles); the 25%
drawdown rule per bot; no duplicate trade for the same candle on reruns; stock
and forex bots acting only on a new trading day (gap stop, stop, trend break);
news filtering and dedupe; news fetch rate limit; AI off without a key; AI
called once per candle on new headlines only with capped headlines and logged
tokens; AI and news failures never failing a tick; news never changing a
decision; the old account migrating into bot 1 with its history intact; the
rules-version archive; and the dashboard data shape. The strategy, ledger,
Kraken client and backtest tests from before are unchanged and still pass.

The backtest page tests (14 more) check: the page engine and the backtest
tool give the same trades on fixed candles and settings; bot 1's default run
matches the published backtest on the repo data; the browser engine (run
under node) gives the same numbers as the Python engine; the engine calls
`rules.py` for entry, exit and stop and its trades are the live strategy v2
signals; risk is capped at 2% and the money at risk per trade never passes it;
the page candle files match the CSV prices within rounding; the default
settings equal the live bot settings; the venue and split dates are recorded.

The fast-bot tests (19 more) check: the `timeframe` field (defaults keep the
old bots as they are; crypto accepts 15m, 1h, 4h, 1d; stock and forex only 1d;
bad values rejected); the profile keeps the same rules, ATR stop and 2% risk cap
on a new timeframe; the runner asks Kraken for the bot's own interval; a 15m bot
trades once per closed 15m candle (reruns on the same candle and a rerun after a
stop-out do nothing, a new candle can trade); the stop and size come from the
15m ATR; changing timeframe resets the last-candle guard and logs it; the
dashboard snapshot has trades per day, timeframe, fast flag and the fee
warning; the fee maths (0.231% per round trip, 1.16% for 5 a day, maker entry
0.216%); the workflow has the 5-minute cron with no time-based skip and a
concurrency queue (`paper-bot-tick`, `cancel-in-progress: false`), and the
next closed 15m candle is processed on the next 5-minute tick; the
dashboard wording ("No check since HH:MM, the schedule may be delayed", bot
state on its own line, Refresh now works); the backtest page fee warning and
maker comparison; and both pages fit 360 px with touch targets of 44 px or
more and no fixed width wider than the phone. Day trading additions
(`tests/test_daytrade.py`): the 4h filter (long, short, flat, not enough
history, rising average required), the 15m pullback-and-breakout trigger (long
and short, no trigger without pullback or breakout close), combined entry
(direction must match; shorts refused against an up-trending 4h filter and
longs against a falling one), the 1.5 x ATR stop, registry leverage (default 2,
5 allowed, 6 / 0 / text rejected with "hard maximum of 5"), maker_entry boolean
check, day trading only for crypto 15m with the daytrade profile, the five
original bots unchanged at 1x / trend / taker and the demo bot in
`data/bots.json`; leverage maths (liquidation price long and short at 2x and
5x, margin = notional / leverage, cash, borrowed part), the 2% risk cap under
1x to 5x, leverage capping the position (tight stop: 2x bigger than 1x) without
raising risk above 2%, short position maths, stop-closer-than-liquidation
flag, rejected bad stops and duplicate candles, funding estimate on the
borrowed part (8% a year, 0 at 1x); maker fee maths (0.10% maker, 0.10% taker,
1.55 bps slippage, 0.216% vs 0.231%); the simulator (taker/maker, 1x/2x, 1% risk on every trade,
liquidation before stop); the runner (day long with leverage/margin/liquidation
shown, labelled short, trend bot never shorts, liquidation at the liquidation
price logged as LIQUIDATION, stop above liquidation is a stop, 4h flip exit,
maker limit fill at the limit with maker fee, maker limit cancelled after 3
candles, snapshot fields and the 3x warning); the dashboard page fields and the
backtest page day trading table; and the day trading table in
`docs/data/backtest/index.json` (3 symbols, taker/maker, 1x/2x, fees, win
rate, drawdown, buy and hold).

## 9. Limits and what is not here

- **Paper only.** No real orders, no broker or exchange keys, no money.
  Leverage, liquidation prices, funding and maker fills are paper estimates:
  there is no exchange, no order book, no maintenance margin and no real
  funding rate. Shorting exists only for bots with `allow_shorts: true`
  (currently the challenge and pinbar bots) and in day trading mode.
- **Stock and forex trade on market days only**, from daily candles. Signals
  are checked once a day after the close. A stop for a stock or forex bot is
  tested against the next day's open and low, not against live prices.
- **Free data is daily candles** for stock and forex. Crypto is 4h candles plus
  a live price from Kraken.
- **Yahoo Finance is an unofficial free endpoint.** It works now, needs no key
  and no sign-up, but it can change or rate limit without notice. If it does,
  the bot logs an error for those bots only; crypto bots are not affected.
- **News headlines are title-only.** The bot does not read article text. A
  headline can be about the company but not the stock, or about a namesake.
  That is accepted because news is for reading only.
- **One position per symbol per bot.** No pyramiding. No new buy while a
  position is open.
- **Profiles are conservative defaults, not proven winners.** Bot 1's rules
  were reviewed before (see `docs/STRATEGY_REVIEW.md`); the stock and forex
  profiles use the same trend idea with slower daily candles and are shown on
  the backtest page. Watch them on paper first.
- **The backtest page is a test on past prices.** It cannot see the future and
  it never trades. A good result, especially on the dates the rules were
  chosen on, is not proof.
- **The AI note is text from a language model.** It can be wrong or miss
  context. It is not advice and not a signal.
- **GitHub Actions schedule** is best effort and can be late or skip ticks;
  on 2026-12-29 the `*/15` cron fired once in about 8 hours. The workflow now
  runs on a `*/5` cron with no time-based skip, so each run does the full check
  when GitHub is on time; a concurrency queue stops two runs overlapping. Because
  GitHub's schedule skipped almost all runs on 2026-12-29, the primary ticker is
  now a free Cloudflare Worker cron every 5 minutes (steps in section 1); the
  in-repo cron is a backup and cron-job.org is a free second option. After 45
  minutes without a check the dashboard says "No check since HH:MM, the
  automatic ticker is not running" and shows the bot state and the last gap
  separately.
- **Fast bots are not high-frequency trading.** The runner ticks every 5
  minutes, so 15m candles are the fastest supported. A 15m or 1h bot trades the
  same rules more often, and costs of about 0.231% of the stake per round trip
  (0.10% maker / 0.10% taker plus 1.55 bps measured slippage per fill; about
  0.216% with a filled maker entry) can eat an account that trades many times
  a day. Fees are shown on every fast bot page and on the backtest page. The
  day trading rules lost money on 12 months of data under the earlier cost
  model; see `docs/DAYTRADING_BACKTEST.md`.
- **Liquidation is checked against the live price on each tick, not every
  trade.** Between ticks the price can pass the liquidation price; the paper
  loss is booked at the liquidation price on the next tick.
- **No per-bot deposit/withdraw or editing of balances from the dashboard.**
  Change `wallet` in `data/bots.json` before a bot's first run if you want
  another starting balance.
