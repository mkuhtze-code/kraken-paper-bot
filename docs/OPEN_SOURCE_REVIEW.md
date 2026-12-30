# Open-source trading bot review: what to borrow and what to leave

Paper research only. Nothing here is financial advice, no profit is promised, and no live bot, fee, risk, leverage or workflow setting was changed.

Review date: **2026-12-30**. Each repository was checked from its GitHub API record, its default-branch file tree, its README, its docs and key source files. Star counts and release dates are as of that day. Code examples are not evidence of profit.

**Bottom line:** these seven repositories give us code, tooling and a few untested strategy ideas, not a proven edge. None is worth replacing our Python/Node platform. Six concrete things are worth borrowing, mostly checks that make our own tests more honest. The highest value is a luck-and-fill audit of the one weak day-rule survivor (`confirm2` + `filter_flip`), because its best runs use maker entries and it has not been tested against random entries or partial fills.

## 1. The repositories today

| Repository | What it is | Licence | Activity (2026-12-30) | What it has today | What it does not have |
| --- | --- | --- | --- | --- | --- |
| [freqtrade](https://github.com/freqtrade/freqtrade) | Python crypto bot, backtester and optimizer | GPL-3.0 | 58.5k stars; latest release 2026.11 (2026-11-30); pushed 2026-12-29 | Dry-run, backtesting, hyperopt, FreqAI (ML and RL), protections, 20+ pairlist filters, REST/WebSocket API, Telegram, web UI, webhooks; Kraken, Binance, Bybit, OKX, Hyperliquid and others | No bundled strategy library (strategies are user files). Backtest fills at the requested price with **no slippage** if price is inside the candle range. Fee is the exchange default or `--fee`, charged twice. Dry-run market fills use live order-book volume with a 5% slippage cap. No MCP server. |
| [nautilus_trader](https://github.com/nautechsystems/nautilus_trader) | Rust-native event-driven trading engine with a Python control layer | LGPL-3.0 | 33.0k stars; v1.231.0 (2026-08-02); pushed 2026-12-30 | Deterministic backtest with bar, tick and order-book matching; 11 fill models (probabilistic, size-aware, volume-sensitive, limit partial fill and others); fixed, maker-taker, per-contract and tiered fee models; latency models; risk engine with rate limits, max notional per order and fixed-risk sizing with commission; 23 adapters including Kraken, Binance, Bybit, Coinbase, OKX, Hyperliquid, Interactive Brokers and a sandbox | No strategy library (examples are demos), no built-in MCP server or REST control found. Large Rust plus Python codebase. |
| [QuantConnect LEAN](https://github.com/QuantConnect/Lean) | C# and Python backtest and live engine | Apache-2.0 | 23.2k stars; pushed 2026-12-30; GitHub release tag is stale (v2.4.0.1 in 2017) but master is active | Fill models, slippage models (constant, volume-share, market impact, null), per-brokerage fee models (including Kraken, Binance, Bybit, Coinbase), risk models (max drawdown per security or portfolio, trailing stop, max unrealized profit, sector exposure), optimizer, local/cloud data handling; 475 Python and 903 C# algorithm files | Those algorithm files are examples and engine regression tests, not a curated profitable library. Core repo ships backtesting and paper brokerages; live brokerage plugins are separate projects. No MCP server. |
| [vectorbt](https://github.com/polakowo/vectorbt) | Python vectorized research and backtest library | Apache-2.0 with Commons Clause (cannot sell the software) | 10.4k stars; v1.2.3 (2026-12-24); pushed 2026-12-28 | Fast array backtests, large parameter sweeps, portfolio stats, walk-forward optimization, plotting, data helpers, optional Rust engine | Open-source version lacks limit orders, leverage and futures contract multipliers (README points to paid VectorBT PRO). No live trading or exchange connectors. No strategy library; examples are SMA cross and random signals. |
| [hummingbot](https://github.com/hummingbot/hummingbot) | Market-making and arbitrage bot framework | Apache-2.0 | 21.9k stars; v2.18.0 (2026-11-18); pushed 2026-12-24 | 26 exchange and 20 derivative/DEX connectors plus Gateway; scripts and controllers for market making (PMM simple/dynamic/mister, dman maker), directional (Bollinger, MACD, supertrend), grid strike, stat arb, arbitrage and a funding-rate arbitrage script; paper-trade exchange that listens to the live order book; encrypted keystore; `hbot` CLI | No MCP server in the repo. The Hummingbot API and the Condor AI harness are separate projects linked from the README. Market-making scripts are not evidence of profit after fees. |
| [jesse](https://github.com/jesse-ai/jesse) | Python strategy framework, backtester and dashboard | MIT | 8.97k stars; pushed 2026-12-29; no GitHub release | Backtest, optimization, ML pipeline, Monte Carlo analysis (trade-order shuffling and candle simulation), rule significance test, partial fills, leverage and shorts, risk helper functions, many exchange data drivers, and a built-in MCP server | Strategy folder is mostly test/regression strategies. Strategy catalog is license-gated on jesse.trade. Fee is a single config value; no slippage model is visible in the tree or backtest files checked. MCP research runs are metered by plan (guests 0, free 100 per day). |
| [OctoBot](https://github.com/Drakkar-Software/OctoBot) | Crypto bot with web/mobile interface and strategy "tentacles" | GPL-3.0 | 7.1k stars; 3.0.0 (2026-12-22); pushed 2026-12-29 | 16 trading modes including grid, DCA, basket/index, market making, arbitrage, dip analyser, staggered orders, AI and TradingView signals; TA and social evaluators; simulator that uses exchange last trades to decide fills with configured maker/taker fee %; backtesting data collector; CCXT connectors; web UI, node API and Telegram | No MCP server. README says AI and TradingView support are "coming soon" to the new UI (classic manual mode has them). Modes are strategy templates, not proven edges. |

Two counts worth naming plainly:

- **No repository ships a library of profitable strategies.** LEAN's `Algorithm.Python` folder is an engine regression suite with a few alpha examples. Nautilus examples include EMA cross, order-book imbalance, FX market making and a liquidation demo. Jesse's strategies are tests. Freqtrade and vectorbt expect the user to write the rule.
- **Cost modelling and fill realism vary a lot.** Nautilus and LEAN have the richest fill, fee, slippage and risk models. Freqtrade's backtest has **no slippage** by default. Jesse exposes one fee rate and no slippage model in the files checked. Our platform already models taker fee, maker fee, slippage, funding and liquidation more conservatively than Freqtrade and Jesse. So we borrow model shapes and checks, not their cost numbers.

## 2. Ranked: what is worth borrowing

### 1. Luck checks: random-entry permutation and trade-order Monte Carlo (jesse) — effort: medium

**What it is.** Jesse has a rule significance test (does the entry rule beat similar random entries?) and Monte Carlo analysis (shuffle trade order, and resample candles). Its MCP exposes both as research tools.

**Why borrow it.** Our five robustness attacks cover new seeds, new split cuts, wider neighbours, a cost attack and a sealed up/down week split. They do **not** answer: "Could random entries with the same number of trades and similar holding times have done as well?" Our only surviving pair, `confirm2` + `filter_flip` on the day rule, is a 2-of-3-coin result with a 28% drawdown. A permutation test is the direct check for luck.

**How it would help or not.** It can kill a false positive before promotion. It cannot create an edge or improve a return. Run it on tune and prove only; keep the sealed block closed. Use the same fee, slippage, leverage and risk rules as the original run.

### 2. Automated lookahead and recursive-bias checks (freqtrade) — effort: medium

**What it is.** Freqtrade has `lookahead-analysis` and `recursive-analysis` commands, with source under `freqtrade/optimize/analysis/`. They test whether signals use future candles and whether indicator values change as more warm-up candles arrive.

**Why borrow it.** Our method already forbids lookahead and cuts research data at the prove block. But we have no automated checker for a new indicator that quietly reads a future bar, or one whose value is unstable while warm-up candles grow. Those bugs make a losing rule look profitable.

**How it would help or not.** It protects every future rule family before scoring. It adds no edge and does not change any result already recorded. A small version can run on our Node research engine on fixed candles, with no new dependency.

### 3. Partial-fill, queue-aware maker fill model and latency (nautilus_trader) — effort: medium

**What it is.** Nautilus has separate fill models: probabilistic, size-aware, volume-sensitive, competition-aware, and limit-order partial fill, plus queue position and latency settings in its matching engine.

**Why borrow it.** Our maker entry is all-or-nothing: if a later candle trades through the limit within 3 candles, the whole order fills at the limit price and pays 0.16%. The day-rule survivor's best runs use maker entries (taker entry was also positive on BTC and ETH). Our own execution study showed maker-first saves about 29 bps per signal but loses trades. A model that fills only part of the order, or only when size and queue allow, is closer to reality.

**How it would help or not.** It can weaken or kill the maker-dependent survivor. It cannot improve the result. Port the concept into `daytrade.simulate` as a research-only fill mode; use it on tune and prove only. Do not adopt the Rust engine.

### 4. Cooldown and stop-loss streak guard (freqtrade protections; LEAN risk models) — effort: small

**What it is.** Freqtrade protections include `CooldownPeriod`, `StoplossGuard`, `MaxDrawdownProtection` and `LowProfitPairs`. LEAN has risk models for trailing stop, max drawdown per security or portfolio and max unrealized profit.

**Why borrow it.** Our bots have a hard 25% drawdown kill switch and a manual pause, but no automatic rest after a stop-out. In choppy markets our trend and day rules take small losses and pay fees each time. A cooldown after a stop-loss, or after a set number of losses in a window, could cut fee drag.

**How it would help or not.** It might reduce the number of losing round trips. It may also delay the one big trend entry that pays for the year. Test it as a pre-registered gate on tune and prove, with the same costs and a median over variants. Do not add it to a live bot without that test.

### 5. Measured-cost symbol and hour screen (freqtrade pairlist filters; our execution data) — effort: small

**What it is.** Freqtrade has `SpreadFilter`, `VolatilityFilter`, `VolumePairList` and other pairlist filters. Our `data/execution/hour_cost.csv` already holds measured spread and $1k/$10k/$100k slippage by UTC hour and symbol.

**Why borrow it.** Our execution study showed cost is very different by symbol: measured $10k p90 slippage is 0.30 bps on BTC, 0.75 on ETH, 1.55 on XRP and 1.32 on SOL. SOL's top-of-book touch is a median of about $2.2k, so $10k orders walk deeper. A measured-cost screen before adding a coin is more honest than a volume filter. The same table can flag expensive UTC hours.

**How it would help or not.** It avoids adding a coin or hour where cost is high before any strategy test. It does not improve the existing BTC/ETH bots, and it did not turn the day rule positive when we tested an hour gate (0/24 settings).

### 6. Size-aware slippage model for larger orders (LEAN slippage models) — effort: small

**What it is.** LEAN has `VolumeShareSlippageModel` and `MarketImpactSlippageModel`, which scale slippage with order size versus candle volume, and a constant model.

**Why borrow it.** Our backtest uses a flat 0.05% (5 bps) slippage per fill. Our measured $100k p90 slippage is 0.60 bps on BTC, 1.29 on ETH, 3.12 on XRP and 2.42 on SOL, all below 5 bps. So the flat number is conservative for our current $10k bot sizes and not the cause of our losses.

**How it would help or not.** It would matter only if order size grows or we add a thinner coin. The simpler first step is to read the measured cost table, not to port the model. Do not lower the flat 0.05% assumption.

## 3. Strategy ideas from these repos that we have not tested

Every idea below is a research option only. Each needs numbers written down before a run, costs first, tune and prove blocks, the median across all variants, and the sealed block opened once only if a setting survives.

### A. Grid / range trading with limit orders (OctoBot grid mode; Hummingbot `grid_strike`)

**Idea.** Place buy and sell limit orders at fixed steps inside a range. Profit from price moving back and forth; hold inventory when price leaves the range.

**Status:** not tested on our platform. Our spread-capture and maker-first tests used the Binance tape and did not model a grid or inventory.

**How to test under our rules.** Pre-register 4 numbers: range lookback (for example 100 15m bars), grid step (for example 0.5%), inventory cap as a share of equity, and a stop when price leaves the range. Maker entry 0.16% with a realistic fill model, taker exit 0.45% (0.40% fee + 0.05% slippage). Count every fill. Use cached 15m/4h data; tune 2025, prove 2026-01..06, sealed 2026-07..12. Report median return, share positive, worst drawdown and fee total.

**Expectation:** low. A grid needs several fills per cycle, and each taker exit plus maker fee costs 0.61% of the stake if both sides are maker/taker; the 16 bps maker fee is larger than the measured half-spread on BTC/ETH. Run it only if we want a clean rejection on record.

### B. Delta-neutral funding-rate arbitrage (Hummingbot `v2_funding_rate_arb.py`; OctoBot arbitrage mode)

**Idea.** Hold spot long and perpetual short (or the reverse) so price direction mostly cancels. Collect funding and basis when one leg pays the other.

**Status:** not tested. Our `FUNDING_CARRY` test was directional (long or short one perp on funding sign), not delta-neutral, and it was rejected (0/72 settings positive on tune and prove). This is a different idea.

**Data gap:** we have 8h funding for BTC, ETH and XRP only, and daily open interest. We do **not** have perp mark/index price, spot-perp basis, both-leg fees and borrow/margin costs, or multi-venue quotes. Without those, a test would be a guess.

**How to test later.** Add spot and perp 1h close plus funding for the same coins. Entry when expected funding plus basis over the holding period beats both legs' round-trip cost by a set margin. Charge four fills (two legs in, two legs out) at taker 0.90% and mark-to-market basis convergence. Tune, prove, sealed; median over settings; minimum trade count 30. Effort: large (data first). Do not test it with today's data.

### C. Triangular FX arbitrage (LEAN `TriangleExchangeRateArbitrageAlpha` example)

**Idea.** Trade EUR/USD, GBP/USD and USD/JPY around the loop when the three prices do not agree. Profit the triangle gap.

**Status:** not tested. We have 15m EUR/USD, GBP/USD and USD/JPY candles with bid and spread from a prior data pull, so the data mostly exists.

**How to test.** Use bid/ask, not mid. Each loop crosses three spreads and pays three fees. Charge the full spread plus 0.05% slippage and 0.40% fee per leg (or a stated maker assumption). Pre-register a minimum edge threshold and holding time. Tune, prove, sealed; report median and worst drawdown. Expect the three spreads to consume the gap; this is a cheap, clean rejection candidate. Effort: medium.

### D. Dip buying, gap reversion and mean reversion (OctoBot dip analyser; LEAN `GlobalEquityMeanReversionIBSAlpha`, `PriceGapMeanReversionAlpha`)

**Idea.** Buy after a sharp drop or a gap, sell when price returns toward its average.

**Status:** not tested for crypto; our regime and trend rules are trend-following. Our US stock data is only NVDA and SPY daily, too thin for a cross-sectional equity test.

**How to test.** Use crypto 4h and 15m data where history is long enough. Pre-register drop size, average lookback, exit at average or after N bars, and a stop. Long only first. Charge taker fees and slippage. Tune, prove, sealed; median across variants. Expect a falling market to punish long-only dip buying. Effort: medium.

### E. Order-book imbalance (Nautilus `crypto_orderbook_imbalance.py` example)

**Idea.** Go long when resting bids near the touch are much larger than asks, and short the reverse.

**Status:** not tested and not testable with our current execution files. `bookDepth` is a percentage-band snapshot every few minutes, not the changing top levels needed for an imbalance signal. New book-level data would be needed. Low priority: our execution study already shows fees dominate small edge.

### Already tested and rejected (do not repeat)

- Market making and spread capture (Nautilus market-making examples, Hummingbot PMM controllers, OctoBot market-making modes): our maker-first test was 0/24 positive and spread capture 0/16 positive on both tune and prove. The 16 bps maker fee is larger than the measurable half-spread on BTC/ETH.
- Liquidation cascade reversal (Nautilus `liquidation_demo.py`): our cascade test was 0/54 positive on both blocks, median -93.26 bps per event.
- Directional funding carry (OctoBot funding data, our `FUNDING_CARRY`): 0/72 positive on both blocks.
- Trend, day trading, cross-sectional momentum, forex ORB, open-interest regime: all tested here, verdicts in the other docs. No re-tuning of rejected families.

## 4. What to leave alone

- **Do not replace our engine with any of these.** Freqtrade (GPL-3.0), OctoBot (GPL-3.0), Nautilus (LGPL-3.0), LEAN (C#), Hummingbot (conda and Cython) and vectorbt (Apache plus Commons Clause, paid Pro for limit orders and leverage) add heavy dependencies, licences and complexity for no proven edge. Our platform is standard-library Python and Node and runs on free GitHub Actions.
- **Do not use FreqAI, AI agents, TradingView webhooks or LLM signal tools.** They do not fit our 3-5 fixed numbers rule, are hard to reproduce, and no evidence of profit is given. OctoBot's AI and TradingView modes are also still "coming soon" in its new interface.
- **Do not copy vectorbt for parameter sweeps.** Our research loop already does bounded sweeps, logs every setting, rejects spikes, and keeps a sealed block. Vectorbt's licence restricts selling, and the free version lacks limit orders and leverage.
- **Do not copy exchange connector sets or credentials code.** We are paper only, with no API keys and no money movement. One Kraken public client and one Coinbase/Yahoo fetch path are enough.
- **Do not adopt their dashboards, Telegram bots or MCP servers.** We already have a phone dashboard and an MCP server with read/control separation and validation. Jesse's MCP metering is a licensing feature, not a trading tool.
- **Do not copy market-making, grid, DCA or high-turnover code.** Fees are charged on the stake. A strategy that needs hundreds of fills a year pays more in fees than our measured edge can cover. Ideas from these modes go through the playbook as new research families first.
- **Do not change fee, risk or leverage assumptions to match another repo.** Our costs stay at taker 0.40%, maker 0.16%, slippage 0.05% and funding 8% a year.

## 5. Recommended next action

**Run one pre-registered luck-and-fill audit of the only surviving day-rule pair (`confirm2` + `filter_flip`) before any promotion.** Add two research-only checks to the harness: a random-entry permutation test (from Jesse's rule-significance idea) and a queue-aware partial-fill maker model (from Nautilus's limit fill models). Run on tune and prove only. Keep the sealed block closed. If the pair fails either check, park it and keep the demo bot on paper with no rule change. This is a medium task and needs no live setting change.

The rest of the list can wait. The next most useful cheap item after that is the cooldown/stop-loss guard test (small), then the measured-cost screen for any new coin.

## Sources checked

Repository pages, README files, docs and source trees were read on 2026-12-30 from the default branches: freqtrade `develop`; nautilus_trader `develop`; QuantConnect Lean `master`; vectorbt `master`; hummingbot `master`; jesse `master`; OctoBot `master`.

Key files and docs used: freqtrade `docs/backtesting.md`, `docs/configuration.md`, `docs/leverage.md`, `docs/lookahead-analysis.md`, `docs/recursive-analysis.md`, `freqtrade/optimize/analysis/`, `freqtrade/plugins/protections/`, `freqtrade/plugins/pairlist/`; nautilus `crates/execution/src/models/{fee,fill,latency}.rs`, `crates/risk/`, `crates/execution/src/matching_engine/config.rs`, `examples/backtest/`; LEAN `Common/Orders/Fills/`, `Common/Orders/Slippage/`, `Common/Orders/Fees/`, `Algorithm.Framework/Risk/`, `Algorithm.Python/`; vectorbt `README.md`, `LICENSE.md`, `pyproject.toml`; hummingbot `README.md`, `scripts/`, `controllers/`, `hummingbot/connector/exchange/paper_trade/`, connector folders; jesse `README.md`, `jesse/mcp/`, `jesse/services/simulation_assumptions.py`, `jesse/modes/backtest_mode.py`, `jesse/services/backtest_report.py`; OctoBot `README.md`, `docs/content/guides/octobot-usage/simulator.md`, `packages/tentacles/`, `packages/trading/`, `packages/backtesting/`.

Our own baselines: `docs/STRATEGY_PLAYBOOK.md`, `docs/STRATEGY_RESEARCH.md`, `docs/STRATEGY_REVIEW.md`, `docs/FUNDING_CARRY.md`, `docs/EXECUTION_EDGE.md`, `docs/DAYTRADING_BACKTEST.md`, `data/execution/hour_cost.csv`.
