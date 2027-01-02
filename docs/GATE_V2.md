# Gate V2: the pass test used from now on

Date: 2027-01-02

This is the new pass test for trend and price-action rules. The old gate code
is kept in `tools/price_action_research.py` (`passes_gate`), `docs/backtest-search.js`
and `docs/strategy-finder.js` for history, but new research uses Gate V2
(`gate_v2.py`). Results from the first Gate V2 run are in
[docs/GATE_V2_RESULTS.md](GATE_V2_RESULTS.md).

## Why there is a new test

The old gate required a median trade above zero. That rejects any rule that
makes money from a few large winners and many small losses, even when the
pooled result is strong after real costs. It also required at least 10 trades
per symbol-timeframe, so slow daily rules on seven coins never reached the
minimum even when the pooled sample was large. Gate V2 fixes those two
problems and nothing else. It does not make the costs cheaper and it does not
allow tuning on unseen data.

## What Gate V2 checks

A rule is tested on the same sealed unseen block that was never used to choose
settings. Trades are pooled across every symbol the rule is tested on. The
rule passes only when **all** of these are true on that sealed block:

| Condition | Threshold |
|---|---:|
| Pooled trades across all tested symbols | at least 30 |
| Symbols that actually produced trades | at least 2 |
| Profit factor (gross profit / gross loss) | above 1.2 |
| Net return after fees and slippage | above 0% |
| Average trade in dollars after costs | above $0 |
| Worst single-wallet drawdown | under 25% of the account |

The **median trade is still reported** in every table so the shape of the rule
is visible (for example, whether it wins often for small amounts or rarely for
large amounts), **but it does not decide the pass** for trend and price-action
rules. There is no median-trade condition in Gate V2.

## How the blocks are used

| Block | Dates (UTC) | Use |
|---|---|---|
| Tune | 2021-01-01 00:00 to 2023-12-17 08:30 | Choose settings only here |
| Prove | 2023-12-17 08:30 to 2025-06-09 04:00 | Check the chosen settings once |
| Sealed unseen | 2025-06-09 04:00 to 2026-11-30 23:45 | Decide the pass; never used to choose |
| Forward-only | 2026-12-01 00:00 onward | Promotion check only; never used to tune or select |

No setting is chosen on the sealed block, ever. In the grid search the top 25
tune settings that meet the Gate V2 shape on tune are checked on prove; the
top 5 that also meet the shape on prove are then run once on sealed. Ranking
uses profit factor, then net return, then lower drawdown. If fewer than five
settings pass a stage, only the ones that did are carried forward. A setting
that fails prove is not rescued by a good sealed number.

## Forward-only check and pass labels

A sealed-block Gate V2 pass keeps its label and adds `forward_test` and
`promotion`. It is **PROMOTED** only when it also holds on the forward-only
block from 2026-12-01 00:00 UTC onward once it has at least 30 forward trades
there; paper live results count. With fewer than 30 forward trades it is
`sealed-block pass, forward test pending`. If it fails Gate V2 on the forward
block after 30 trades it is `sealed-block pass, forward test failed`. Gate V2
thresholds are unchanged. See `docs/LUCK_TEST.md` for the luck test and the
multiple-testing count per pass.

## Same test at every risk level

Conservative, balanced and aggressive are labels for position size only. The
Gate V2 thresholds above are constants and do not take a risk level, leverage
or aggressiveness argument. Risk level changes how large a position is, never
what the test requires. The live bot created from this run uses 1% risk at the
stop and 1x leverage, the same sizing used in the research runs.

## Costs and execution used by Gate V2 research

- Binance spot taker fee 0.10% on entry and 0.10% on exit.
- Measured slippage per symbol: BTC 0.30 bps, ETH 0.75 bps, SOL 1.32 bps,
  XRP/BNB/DOGE/ADA 1.55 bps per fill.
- Signals use closed candles only. Entries and rule-based exits fill at the
  next candle's open. A stop fills inside the candle when its range reaches
  the stop; a gap through the stop fills at the open. No lookahead.
- 1x maximum notional. Each trade risks 1% of current equity at the stop,
  including entry and exit fees in the size calculation. Shorts in the pin bar
  rule pay the same paper borrow assumption as the other research: 0.03% of
  short notional per day.
- Each symbol-timeframe starts with its own $10,000 wallet. "Net return" is the
  average return of those wallets. "Worst drawdown" is the worst single-wallet
  peak-to-trough drawdown in the block. "Average trade" is total pooled profit
  divided by pooled trade count. "Trades per year" is pooled trades divided by
  pooled calendar years.

## Where Gate V2 lives

- `gate_v2.py`: thresholds, `evaluate(metrics)` and `passes(metrics)`. No
  aggressiveness parameter exists in the test.
- `tests/test_gate_v2.py`: checks each threshold, checks that a negative median
  can still pass, and checks the old gate code is still present.
- `tools/gate_v2_rejudge.py`: fresh old-vs-new re-judge of candidates.
- `tools/gate_v2_search.py`: full server-side parameter grid.
- `data/gate_v2_rejudge_20270102.json` and `data/gate_v2_grid_20270102.json`:
  raw results with every metric and every grid setting tried on tune.

Reproduce:

```bash
python3 -m unittest tests.test_gate_v2
python3 tools/gate_v2_rejudge.py
python3 tools/gate_v2_search.py
```

The grid ran on the server VM with no browser timeout (about 83 seconds for
3,840 settings: 1,440 volume-breakout settings x 1d and 4h, and 480 pin-bar
settings x 1d and 4h). Data was the cached Binance spot USDT 15m research set
in `data/research_intraday/`, aggregated to 4h and 1d; that folder is local
research data and is not committed. The committed results JSON and docs hold
the numbers needed to audit the conclusions.
