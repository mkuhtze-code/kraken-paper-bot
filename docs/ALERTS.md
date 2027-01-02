# Alerts (phone / webhook notices)

The paper bot platform sends short plain-text alerts to one webhook so the
owner hears about trouble instead of finding it later. Alerts never change a
trade decision, never block a tick, and never crash a bot. If the secret is
missing, the notifier skips sending and logs that once.

## One setup step

Add one GitHub Actions secret to the repository:

1. Open the repo on GitHub: **Settings → Secrets and variables → Actions →
   New repository secret**.
2. Name: **`NOTIFY_WEBHOOK_URL`**
3. Value: a webhook URL. For a free phone push, use an **ntfy.sh** topic:

   - Install the free **ntfy** app (iOS / Android) or open
     `https://ntfy.sh/app` in a browser.
   - Pick a private, hard-to-guess topic name, for example
     `paper-bot-alerts-yourname-7f3k9q`.
   - Subscribe to that topic in the ntfy app.
   - Paste the topic URL as the secret value:
     `https://ntfy.sh/paper-bot-alerts-yourname-7f3k9q`

Plain text is posted by default, which ntfy.sh accepts directly. A URL that
contains `json` (for example a JSON webhook endpoint such as
`https://example.com/hook.json`) receives a JSON body with `text`, `message`
and `title` fields. No URL or secret is stored in the repo.

## What sends

| Event | When | Message shape |
| --- | --- | --- |
| Bot paused | Owner pauses one bot or the global switch, or the scorecard auto-pauses a bot | Bot name / Paused by owner or scorecard / reason |
| Bot killed | Challenge $40 floor, loss cap reached, or run time up | Bot name / Killed: floor, loss cap or time up / reason |
| Stop hit or trade closed | A hard stop, liquidation, trend/volume exit, owner close or manual close | Bot name / Stop hit or Trade closed: SIDE PAIR / P/L |
| New entry opened | Any bot path fills a new long or short | Bot name / New entry: LONG or SHORT SYMBOL / size and entry price |
| Tick failed | A check throws or logs a data error | Bot name / Tick failed / short error line |
| Heartbeat miss | No successful check for more than 45 minutes (15-minute workflow) | Paper bots / Heartbeat miss / last good check time |
| Heartbeat recovered | A check succeeds again after a miss | Paper bots / Heartbeat recovered |
| Daily summary | 20:00 UTC each day (about 08:00 NZ in summer) | Paper bots / Daily summary / pool equity, each bot equity and open positions, trades today, any bot near a limit |

Heartbeat quiet rule: one miss alert is sent when the gap passes 45 minutes.
It does not repeat every 15 minutes. It sends again only after recovery, or
after 6 hours of continued silence.

Every message starts with the bot name (or `Paper bots` for platform-wide
messages), uses a few short lines, has no JSON dump and no emoji.

## Example messages

```text
Challenge 100 to 1000
Bot paused by owner
Paused by owner from GitHub Actions
```

```text
Challenge 100 to 1000
Bot killed: floor reached
KILL RULE: equity $39.80 touched the $40.00 floor
```

```text
Challenge 100 to 1000
Stop hit: LONG BTC/USD
P/L: $-5.12
```

```text
Pin Bar Level 1d
New entry: SHORT ETH/USD | size $1,000.00, qty 0.42
Entry price: 3120.5
```

```text
Paper bots
Heartbeat miss: no successful check for 48 minutes
Last good check: 2027-01-02T11:00:00Z
```

```text
Paper bots
Daily summary (20:00 UTC)
Pool equity: $10,120.40
Challenge 100 to 1000: $104.20 | open: 1 (SHORT ETH/USD)
Pin Bar Level 1d: $10,016.20 | open: 0 (none)
Trades today: 2
Near a limit: none
```

## Where to see it working

On the phone dashboard, open any bot → **More** → **Alerts** at the bottom of
the list. It shows the last 5 alerts and the last send result (sent, failed or
skipped). There is no Alerts card on the home screen.

## Files and workflows

- `notify.py` — one send function plus message formatters and the heartbeat
  check. Alert history and last result live in `data/alerts.json`.
- `.github/workflows/bot.yml` — every 5-minute tick passes `NOTIFY_WEBHOOK_URL`
  and commits `data/alerts.json`.
- `.github/workflows/heartbeat.yml` — 15-minute heartbeat check. State lives
  in `data/heartbeat.json`.
- `.github/workflows/daily-summary.yml` — 20:00 UTC daily summary.
- `docs/app.js` — renders the Alerts section inside the per-bot More area.
