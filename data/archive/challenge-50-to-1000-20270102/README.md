# Archived challenge run: old $50 4h rule

This folder is the old 30-day challenge run, archived on 2027-01-02 (UTC) when the owner stopped it and restarted the challenge on the EDGE HUNT pass. Paper only. Nothing here is deleted and none of these trades count in the new challenge scorecard.

- Old bot id: `challenge-50-to-1000` (new run reuses the id for the dashboard URL only; this archive is its history).
- Dates: started 2027-01-02T00:00 Pacific/Auckland (first check 2027-01-01T19:50:46Z UTC); stopped 2027-01-02T14:53:38Z UTC (2027-01-03 Pacific/Auckland).
- Old rule: BTC/USD 4h trend breakout, close above the 100-bar average, 55-bar high, slope 5, exit below the 100-bar average, 3 x ATR(14) stop, 5x leverage, 2% risk, long and short, Binance spot fees, measured slippage. It did not pass the unseen-data test (`docs/CHALLENGE_RULE_CHOICE.md`).
- Starting equity: $50.00. Final equity after the owner close: $48.83. It was paused by the owner before the close.

## Trades (all BTC/USD, paper)

| # | Side | Entry (UTC) | Entry price | Exit (UTC) | Exit price | Qty | PnL | Exit reason |
|---|---|---|---:|---|---:|---:|---:|---|
| 1 | short | 2027-01-02T04:45:46Z | $47,051.95 | 2027-01-02T07:15:48Z | $46,969.14 | 0.00106159 | -$0.01 | trend_break |
| 2 | short | 2027-01-02T07:45:47Z | $46,845.23 | 2027-01-02T09:00:47Z | $46,955.11 | 0.00106599 | -$0.22 | trend_break |
| 3 | long | 2027-01-02T09:15:47Z | $47,001.43 | 2027-01-02T14:53:38Z | $46,703.64 | 0.00237925 | -$0.93 | owner_close |

Two closed short trades plus one owner-closed long. The owner-closed long was closed at market at 2027-01-02T14:53:38Z with PnL -$0.93 (exit fill $46,703.64, exit kind `owner_close`, reason "CLOSED BY OWNER: bot stopped, position left open"). The bot was paused by the owner and was not restarted.

## Files

- `state.json` - the old bot state (starting balance, cash, 3 trades, equity curve, config, last market checks).
- `log.jsonl` - the old bot's full check and trade log.
- `PAUSED`, `backtest.json`, `brain_log.jsonl`, `news.json` - the other files from the old bot folder, kept for history.

Readable page: `docs/archive/challenge-50-to-1000-20270102.html` (linked from the dashboard challenge card under "Old run").
