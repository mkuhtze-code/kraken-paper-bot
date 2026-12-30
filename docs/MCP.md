# MCP server: read and control the paper bots from an AI assistant

This is a small **MCP (Model Context Protocol)** server for the paper-bot
platform. It runs on a free Cloudflare Worker and lets an AI assistant read the
bots and ask GitHub Actions to act. **Paper only:** no real orders, no broker
keys, no money can move. The tools never change fees, risk rules, leverage
ceilings or the live strategy without an explicit input that says so. They
never change the bot code or the trading rules.

- Code: `mcp/` (TypeScript, MCP SDK v2 `@modelcontextprotocol/server`, Streamable HTTP, stateless)
- Endpoint: `https://kraken-paper-bot-mcp.<your-subdomain>.workers.dev/mcp`
- Worker name: `kraken-paper-bot-mcp`
- Secrets: `MCP_BEARER_TOKEN` (the bearer token clients send) and
  `GITHUB_TOKEN` (one fine-grained GitHub personal access token)
- Tests: `npm --prefix mcp test` (TypeScript build plus Node tests)
- Platform guide: [`docs/PLATFORM.md`](PLATFORM.md)

Every tool also takes an optional `response_format`:

| Input | Type | Default | Meaning |
| --- | --- | --- | --- |
| `response_format` | `"markdown"` or `"json"` | `"markdown"` | `markdown` returns readable text; `json` also returns `structuredContent`. Long paged results are cut to about 25,000 characters, with `has_more` and `next_offset` for paging. |

## Tools

Read tools are marked `readOnlyHint: true`. Act tools ask GitHub Actions to do
work or write `data/bots.json`; they are marked not read-only.

### Read tools

| Tool | What it does | Inputs |
| --- | --- | --- |
| `paper_bot_list_bots` | Lists every bot with equity, open position, last check time and state (`running`, `paused` or `disabled`). Reads `data/bots.json` and `docs/data/dashboard.json`. | none (only `response_format`) |
| `paper_bot_get_bot` | Gets one bot: full saved state, recent trades, the settings it runs (dashboard settings and `data/bots.json` config), equity and open positions. | `bot_id` (required, 2-32 chars); `trade_limit` (1-100, default 20) |
| `paper_bot_list_trades` | Recent closed trades across all bots, newest first, with paging. | `limit` (1-100, default 20); `offset` (0 or more, default 0) |
| `paper_bot_get_news` | Stored news headlines for one bot, plus its latest AI note (if any). News never changes a trade. | `bot_id` (required); `limit` (1-50, default 20); `offset` (default 0) |
| `paper_bot_get_latest_research` | Latest strategy research run summary (rule, settings bounds, blocks, median results, proposal, sealed result, verdict) and leaderboard rows sorted by fitness. Rows not promoted are marked rejected, so a reader sees what was tested and rejected. | `run_id` (optional; default latest by `created_at`, then `run_id`); `limit` (1-100, default 20); `offset` (default 0) |

Paged tools return `total`, `count`, `offset`, `has_more` and `next_offset`
when more rows exist. Unknown bot ids and unknown run ids return a plain error
with the available ids.

### Act tools

| Tool | What it does | Inputs |
| --- | --- | --- |
| `paper_bot_tick_now` | Dispatches the `bot.yml` workflow with `mode=run`. By default `force=true` so the 10-minute guard does not skip it. No fee, risk, leverage or strategy setting changes. | `force` (boolean, default `true`) |
| `paper_bot_pause_bot` | Pauses ONE bot: dispatches `bot.yml` with `mode=pause`, `bot=<bot_id>` and a reason. Returns the bot id and the inputs sent. Does not close an open position. | `bot_id` (required); `reason` (string, max 200, default `"Paused by owner from MCP server"`) |
| `paper_bot_resume_bot` | Resumes ONE paused bot: dispatches `bot.yml` with `mode=resume` and `bot=<bot_id>`. Returns the bot id and the inputs sent. | `bot_id` (required) |
| `paper_bot_add_bot` | Adds one bot to `data/bots.json` through the GitHub API, validated against the existing schema. Refuses unknown fields, duplicate ids and invalid combinations. Never changes fees or existing bots. | `bot` (required object; required fields `id`, `market`, `symbol`, `data_source`; other fields take schema defaults) |
| `paper_bot_edit_bot` | Edits one bot in `data/bots.json` through the GitHub API. Send only the fields to change; unknown fields are refused. See the confirmation rules below. | `bot_id` (required); `changes` (required non-empty object); `confirm_risk_change` (default `false`); `confirm_leverage_ceiling_change` (default `false`); `confirm_strategy_change` (default `false`) |
| `paper_bot_run_backtest` | Dispatches `backtest.yml` with backtest-only rule settings as workflow inputs. Default settings `{}` runs the live rules and writes `data/backtest/results.json`; custom settings or `split=true` writes `data/backtest/requests/<request_name>.json`. No live bot changes. | `settings` (optional object, default `{}`); `split` (boolean, default `false`); `request_name` (optional, lower-case letters, digits, dash, 2-41 chars; default `backtest-<UTC timestamp>`) |

Each act tool returns the action, workflow file, `ref`, the exact `inputs` sent
and a `run_url` for the Actions page. Pause and resume also return `bot_id`.
The workflow may still queue behind another run; a new run appears in the
GitHub Actions tab.

#### `paper_bot_run_backtest` settings

Only these backtest-only rule settings are accepted. Unknown settings,
including any fee, risk or leverage key, are refused with a plain error.

| Setting | Type and range | Meaning |
| --- | --- | --- |
| `entry_ma` | integer 20-200 | Entry moving average in bars |
| `exit_ma` | integer 20-200 | Exit moving average in bars |
| `breakout` | integer 5-120 | Breakout lookback in bars |
| `slope_lb` | integer 1-20 | Moving-average slope lookback in bars |
| `stop_mode` | `"pct"` or `"atr"` | Stop type |
| `stop_value` | number > 0; `pct` max 0.5, `atr` max 20 | Stop size (fraction below entry for `pct`, ATR multiple for `atr`) |
| `regime` | `true` or `false` | Adds the daily 200-day regime filter |
| `timeframe` | `"4h"` or `"1d"` | Backtest candle size (default `4h`) |

The workflow refreshes market data, runs the Python tests, runs the backtest
and commits the result file. Custom settings are backtest-only and never
change a live bot, fee, risk rule or leverage setting.

#### `paper_bot_add_bot` and `paper_bot_edit_bot` fields and refusals

Allowed bot fields are the fields of `data/bots.json`:
`id`, `name`, `market`, `symbol`, `data_source`, `source_symbol`, `timeframe`,
`enabled`, `wallet`, `profile`, `strategy`, `leverage`, `leverage_max`,
`risk_mode`, `risk_value`, `day_entry`, `day_exit`, `maker_entry`, `note`,
`paused`. Field meanings and schema limits are in
[`docs/PLATFORM.md`](PLATFORM.md) section 1. Unknown fields (for example any
fee field) are refused before any GitHub write.

- `paper_bot_add_bot` validates the whole new bot first. It refuses a duplicate
  id, an unknown field, a wrong market/data-source pair, a bad timeframe or
  profile, leverage above the bot's `leverage_max`, and any ceiling above the
  hard maximum (50; stock and forex bots are capped at 5). Then it reads
  `data/bots.json` with its current SHA and writes the new list.
- `paper_bot_edit_bot` cannot change the bot id. Unknown fields are refused.
  Changes that need an explicit confirmation input (the tool refuses and says
  which flag to send, and writes nothing):
  - `risk_mode`, `risk_value` or `leverage` need `confirm_risk_change=true`.
  - `leverage_max` needs `confirm_leverage_ceiling_change=true`.
  - `strategy`, `profile`, `timeframe`, `symbol`, `market`, `data_source`,
    `day_entry`, `day_exit` or `maker_entry` need
    `confirm_strategy_change=true`.
  - A change that raises `leverage` above the bot's **current** `leverage_max`
    is always refused, even with `confirm_risk_change=true`, unless the same
    edit also raises `leverage_max` with
    `confirm_leverage_ceiling_change=true` and the new leverage is still within
    the schema limits.
- Fees cannot be set by any tool. Existing bots are never changed by
  `paper_bot_add_bot`.
- Both tools validate the whole registry before writing, read the file fresh
  for its SHA, and write through the GitHub Contents API. If the file changed
  in between, GitHub rejects the write and the tool returns a plain error to
  try again.

## One example call

Ask your MCP client to call `paper_bot_list_bots` with
`{"response_format": "json"}`, or call the endpoint directly with `curl`:

```bash
curl -sS -X POST "$MCP_URL" \
  -H "Authorization: Bearer $MCP_BEARER_TOKEN" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"paper_bot_list_bots","arguments":{"response_format":"json"}}}'
```

`MCP_URL` is the Worker URL plus `/mcp` (for example
`https://kraken-paper-bot-mcp.<your-subdomain>.workers.dev/mcp`).
`MCP_BEARER_TOKEN` is the same value stored in the Worker secret. A full MCP
client (Claude, Cursor, Codex, or any Streamable HTTP client) connects to the
same URL with the header `Authorization: Bearer <MCP_BEARER_TOKEN>` and handles
the protocol handshake itself. A plain legacy `curl` call like the one above
receives one Server-Sent Events `event: message` line that carries the
JSON-RPC result; modern MCP clients negotiate JSON responses with the server.

## Owner setup: deploy the Worker and connect a client

These are the owner's steps on his computer. The code and Worker config are in
`mcp/`. The external ticker Worker (`tools/external_tick/`) is separate and
keeps running as before.

### 1. Make ONE fine-grained GitHub token

This is the single `GITHUB_TOKEN` secret. The same token lets the server read
repo files, edit `data/bots.json`, and dispatch the two workflows.

1. GitHub -> your picture -> **Settings -> Developer settings -> Personal
   access tokens -> Fine-grained tokens -> Generate new token**.
2. **Repository access:** Only select repositories -> `kraken-paper-bot`.
3. **Repository permissions:**
   - **Actions: Read and write** (dispatch `bot.yml` and `backtest.yml`).
   - **Contents: Read and write** (read dashboard, state, news and research
     files; read and update `data/bots.json`).
   - **Metadata: Read-only** is added automatically and is required.
   - Give no other repository or account permissions.
4. Pick a short expiry and generate it. Copy the token once. **Never put it in
   this repo, in a file, in `wrangler.toml`, or in a message.** It goes only in
   the Worker secret below.

If you already have the external ticker token and it has only Actions write,
add Contents read and write to it or make this one new token. Do not split
Actions and Contents across two tokens; this server expects one token with
both permissions.

### 2. Make the bearer token clients will send

Generate a long random value, for example with Node or OpenSSL:

```bash
node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"
# or: openssl rand -hex 32
```

Keep this value for your MCP client. It is the `MCP_BEARER_TOKEN` secret; it is
not a GitHub token and grants nothing outside this Worker. Never commit it.

### 3. Deploy the Worker

From the repo root:

```bash
cd mcp
npm ci                                      # install the exact locked packages
npx wrangler login                          # one-time browser login on your computer
npx wrangler secret put MCP_BEARER_TOKEN    # paste the bearer token from step 2
npx wrangler secret put GITHUB_TOKEN        # paste the fine-grained PAT from step 1
npx wrangler deploy                         # deploys kraken-paper-bot-mcp
```

`wrangler.toml` sets `GITHUB_REPO = "mkuhtze-code/kraken-paper-bot"` and
`GITHUB_BRANCH = "main"`. To change the per-Worker GitHub request window, set
optional vars `GITHUB_RATE_LIMIT_MAX` (default `30`) and
`GITHUB_RATE_LIMIT_WINDOW_SECONDS` (default `60`) in `wrangler.toml` before
deploy.

`npx wrangler deploy` prints the public URL, usually
`https://kraken-paper-bot-mcp.<your-subdomain>.workers.dev`. The MCP endpoint
is that URL plus `/mcp`. The root URL `/` also reaches the endpoint.

If a secret is missing, the Worker tells the caller which secret to set:
missing `MCP_BEARER_TOKEN` returns HTTP 503 with the exact
`npx wrangler secret put MCP_BEARER_TOKEN` command; a missing `GITHUB_TOKEN`
returns a tool error naming `GITHUB_TOKEN` and its `wrangler secret put`
command. No token value or stack trace is returned.

### 4. Connect your MCP client

Use Streamable HTTP with the endpoint URL and this header:

```
Authorization: Bearer <MCP_BEARER_TOKEN>
```

Generic client config (most MCP clients accept this shape; the exact key names
depend on the client):

```json
{
  "mcpServers": {
    "paper-bot": {
      "type": "http",
      "url": "https://kraken-paper-bot-mcp.<your-subdomain>.workers.dev/mcp",
      "headers": {
        "Authorization": "Bearer <MCP_BEARER_TOKEN>"
      }
    }
  }
}
```

Claude Code command-line example:

```bash
claude mcp add --transport http paper-bot "https://kraken-paper-bot-mcp.<your-subdomain>.workers.dev/mcp" \
  --header "Authorization: Bearer <MCP_BEARER_TOKEN>"
```

Then ask the assistant to list the paper bots or get one bot to check the
connection. The server is stateless: no session is kept between calls, and
JSON responses are used for modern MCP clients.

The Worker only accepts requests whose `Host` matches the Worker URL and, when
an `Origin` header is present, whose `Origin` matches the Worker URL. Normal
MCP clients send no browser `Origin` header and work without extra setup. A
browser page on another origin is refused.

## Security and GitHub API limits

- **Bearer check on every request.** `MCP_BEARER_TOKEN` is stored as a Worker
  secret and compared in constant time with a SHA-256 digest. Missing or wrong
  tokens get HTTP 401 with a plain message; no token value is echoed. Requests
  with a wrong `Host` or `Origin` get HTTP 403.
- **One GitHub token.** `GITHUB_TOKEN` is a Worker secret and is sent only to
  `api.github.com` for `mkuhtze-code/kraken-paper-bot`. It is never written to
  a file, a log, a tool result or an error message. Tool errors name the token
  permissions to check, not the token.
- **Caching.** Reads use an in-isolate cache with ETag revalidation, so repeated
  calls do not spend GitHub quota: dashboard and bot state 15 s, news 30 s,
  `data/bots.json` 30 s, research index 60 s, research run files 5 min.
  Concurrent reads of the same file share one GitHub request. Writes always
  read `data/bots.json` fresh for its SHA and update the cache after a
  successful write.
- **Rate limit.** A shared sliding-window limiter allows 30 GitHub requests per
  60 seconds per Worker (configurable with the optional vars above). A burst
  beyond that gets a plain error saying how many seconds to wait; cached reads
  still work. A failed GitHub permission check says which token permissions to
  fix.
- **No hidden setting changes.** `paper_bot_add_bot` and `paper_bot_edit_bot`
  only accept schema fields; fees and unknown fields are refused.
  `paper_bot_run_backtest` accepts only the backtest-only settings above.
  `paper_bot_tick_now`, pause and resume send only the workflow inputs listed
  above. No tool edits bot code, fees, risk rules or leverage ceilings unless
  an explicit confirmation input allows the edit.

## Local checks

```bash
npm --prefix mcp test          # build TypeScript and run the MCP tests
npm --prefix mcp run check     # type check only
python3 -m unittest tests.test_mcp -v
```

The Node tests cover the tool schemas and read-only hints, auth failures,
missing-secret errors, read tools and paging, research summaries, workflow
dispatch payloads, `data/bots.json` validation refusals, cache/ETag/single-flight
behaviour and rate limiting. They use an in-memory fake GitHub API and never
touch the real repo or send a real token.

## Limits

- The server reads the committed files on `main`; a tick or edit appears after
  the corresponding workflow run commits. Add/edit writes go directly to
  `data/bots.json` on `main` through the GitHub API.
- It does not run a tick, pause, resume or backtest itself; it dispatches the
  GitHub Actions workflows and returns the inputs sent and the workflow URL.
- It cannot change fees, risk rules, leverage ceilings or the live strategy
  without an explicit input; it never changes bot code or the trading rules.
- Research promotion is manual. The research tool reports the verdict and
  leaderboard only.
