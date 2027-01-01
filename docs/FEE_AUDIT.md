# Fee audit and retest at true venue fees (research only, 2027-01-01)

Research only. No live bot, saved bot setting, or the protected `crypto-day-median` paper test bot was changed. The protected median bot keeps its Binance 0.10% maker / 0.10% taker model.

## A. Fee audit: real source of every candle series

Sources checked: `tools/fetch_binance_15m.py`, `tools/fetch_history.py`, `tools/fetch_yahoo_research.py`, `tools/fetch_histdata_fx.py`, `data/backtest/manifest.json`, `data/backtest/sources.json`, and `tools/build_backtest_page.py` (which builds the page JSON from the CSVs).

Fees come from `config.FEE_MODELS` and `fees.fee_model_for_venue`, read 2026-12-30 and recorded in `docs/DAILY_PROFIT_FEASIBILITY.md` Part A: Kraken Pro spot Tier 1 0.40% maker / 0.80% taker; Coinbase Exchange $0K-$10K tier 0.40% maker / 0.60% taker; Binance spot Regular User 0.10% maker / 0.10% taker; Bybit spot Regular User 0.10% maker / 0.10% taker. Slippage: measured table in `docs/EXECUTION_EDGE.md` (BTC 0.30, ETH 0.75, XRP 1.55, SOL 1.32 bps; 1.55 bps default), charged on entry and exit. Yahoo Finance and HistData are not exchanges with a fee line, so they keep the default 0.10% / 0.10% assumption (ORB uses its own fixed spread model and zero taker fee).

| Series | Real source | Date range | Maker fee | Taker fee | Slippage | Fee source (read 2026-12-30) |
| --- | --- | --- | --- | --- | --- | --- |
| `data/backtest/ADAUSD_15.csv` | Binance spot (USDT pair) | 2023-12-01 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/AVAXUSD_15.csv` | Binance spot (USDT pair) | 2023-12-01 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/BCHUSD_15.csv` | Binance spot (USDT pair) | 2023-12-01 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/BTCUSD_15.csv` | Coinbase Exchange | 2025-12-29 to 2026-12-29 | 0.40% | 0.60% | 0.30 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `data/backtest/DOGEUSD_15.csv` | Binance spot (USDT pair) | 2023-12-01 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/DOTUSD_15.csv` | Binance spot (USDT pair) | 2023-12-01 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/ETHUSD_15.csv` | Coinbase Exchange | 2025-12-29 to 2026-12-29 | 0.40% | 0.60% | 0.75 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `data/backtest/EURUSD_15.csv` | Kraken | 2021-01-03 to 2026-11-13 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/GBPUSD_15.csv` | Kraken | 2021-01-03 to 2026-11-13 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/LINKUSD_15.csv` | Binance spot (USDT pair) | 2023-12-01 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/LTCUSD_15.csv` | Binance spot (USDT pair) | 2023-12-01 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/SOLUSD_15.csv` | Binance spot (USDT pair) | 2023-12-01 to 2026-12-29 | 0.10% | 0.10% | 1.32 bps (measured) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/USDJPY_15.csv` | Kraken | 2021-01-03 to 2026-11-13 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/XRPUSD_15.csv` | Coinbase Exchange | 2025-12-29 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `data/backtest/BTCUSD_60.csv` | Coinbase Exchange | 2024-12-29 to 2026-12-29 | 0.40% | 0.60% | 0.30 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `data/backtest/ETHUSD_60.csv` | Coinbase Exchange | 2024-12-29 to 2026-12-29 | 0.40% | 0.60% | 0.75 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `data/backtest/XRPUSD_60.csv` | Coinbase Exchange | 2024-12-29 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `data/backtest/BTCUSD_240.csv` | Coinbase Exchange | 2016-06-01 to 2026-12-29 | 0.40% | 0.60% | 0.30 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `data/backtest/ETHUSD_240.csv` | Coinbase Exchange | 2016-06-01 to 2026-12-29 | 0.40% | 0.60% | 0.75 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `data/backtest/XRPUSD_240.csv` | Coinbase Exchange | 2019-02-26 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `data/backtest/AAPL_1440.csv` | Kraken | 2016-12-30 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/AMZN_1440.csv` | Kraken | 2016-12-30 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/BTCUSD_1440.csv` | Coinbase Exchange | 2016-06-01 to 2026-12-28 | 0.40% | 0.60% | 0.30 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `data/backtest/ETHUSD_1440.csv` | Coinbase Exchange | 2016-06-01 to 2026-12-28 | 0.40% | 0.60% | 0.75 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `data/backtest/EURUSD_1440.csv` | Kraken | 2016-12-29 to 2026-12-28 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/GOOGL_1440.csv` | Kraken | 2016-12-30 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/META_1440.csv` | Kraken | 2016-12-30 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/MSFT_1440.csv` | Kraken | 2016-12-30 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/NVDA_1440.csv` | Kraken | 2016-12-30 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/SPY_1440.csv` | Kraken | 2016-12-30 to 2026-12-29 | 0.10% | 0.10% | 1.55 bps default (measured table, docs/EXECUTION_EDGE.md) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `data/backtest/XRPUSD_1440.csv` | Coinbase Exchange | 2019-02-26 to 2026-12-28 | 0.40% | 0.60% | 1.55 bps (measured) | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `docs/data/backtest/btc-4h.json` | Coinbase Exchange | 2016-06-01 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps default | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `docs/data/backtest/eth-4h.json` | Coinbase Exchange | 2016-06-01 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps default | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `docs/data/backtest/xrp-4h.json` | Coinbase Exchange | 2019-02-26 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps default | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `docs/data/backtest/nvda-1d.json` | Kraken | 2016-12-30 to 2026-12-30 | 0.10% | 0.10% | 1.55 bps default | Binance spot Regular User 0.10% maker / 0.10% taker |
| `docs/data/backtest/eurusd-1d.json` | Kraken | 2016-12-29 to 2026-12-29 | 0.10% | 0.10% | 0.05% in ORB model | Binance spot Regular User 0.10% maker / 0.10% taker |
| `docs/data/backtest/eurusd-15m.json` | Kraken | 2021-01-03 to 2026-11-13 | 0.10% | 0.10% | none (ORB uses fixed spread) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `docs/data/backtest/gbpusd-15m.json` | Kraken | 2021-01-03 to 2026-11-13 | 0.10% | 0.10% | none (ORB uses fixed spread) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `docs/data/backtest/usdjpy-15m.json` | Kraken | 2021-01-03 to 2026-11-13 | 0.10% | 0.10% | none (ORB uses fixed spread) | Binance spot Regular User 0.10% maker / 0.10% taker |
| `docs/data/backtest/xrp-15m.json` | Coinbase Exchange | 2025-12-29 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps default | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `docs/data/backtest/btc-1h.json` | Coinbase Exchange | 2024-12-29 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps default | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `docs/data/backtest/eth-1h.json` | Coinbase Exchange | 2024-12-29 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps default | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `docs/data/backtest/xrp-1h.json` | Coinbase Exchange | 2024-12-29 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps default | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `docs/data/backtest/btc-1d.json` | Coinbase Exchange | 2016-06-01 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps default | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `docs/data/backtest/eth-1d.json` | Coinbase Exchange | 2016-06-01 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps default | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |
| `docs/data/backtest/xrp-1d.json` | Coinbase Exchange | 2019-02-26 to 2026-12-29 | 0.40% | 0.60% | 1.55 bps default | Coinbase Exchange $0K-$10K 0.40% maker / 0.60% taker |

## Mismatches found

1. **Altcoin 15m CSVs are Binance spot but were charged Coinbase 0.60% taker in the research harnesses.** `data/backtest/{ADA,AVAX,BCH,DOGE,DOT,LINK,LTC,SOL}USD_15.csv` come from Binance Vision spot USDT pairs (`tools/fetch_binance_15m.py`, `data/backtest/manifest.json`: "Crypto 15m files are Binance spot USDT pairs (USDT is used as a USD proxy)"). The win-rate harness (`tools/winrate_research.py`) and the mean-reversion harness (`tools/mean_reversion_research.py`) set one flat fee, `FEE = fee_model_for_venue("Coinbase Exchange")["taker_fee"] = 0.006`, for every series. So the 8 altcoin 15m series paid **0.60% taker instead of the true Binance 0.10% taker** on every fill. That made those results look worse than the true venue cost. This is fixed: `fees.venue_for_series` and `fees.fee_model_for_series` now return Binance 0.10%/0.10% for those 8 files and Coinbase 0.40%/0.60% for Coinbase files. `tests/test_fee_audit.py` locks it.
2. **BTC/ETH/XRP 15m and 1h files are NOT Binance.** The request said they came from Binance spot, but the provenance shows otherwise: `tools/fetch_history.py` and `data/backtest/sources.json` fetch BTC/ETH/XRP 15m (35,020 bars, 2025-12-29 to 2026-12-29) and 1h from **Coinbase Exchange** (`api.exchange.coinbase.com/products/{pair}/candles`), and the bar counts and timestamps match the Coinbase sources file. Only the 8 altcoin 15m files start 2023-12-01 and come from Binance Vision. So the Coinbase 0.60% taker fee is the true venue fee for BTC/ETH/XRP 15m and 1h; it was not lowered. No venue was invented.
3. **Page JSON and `docs/data/backtest/index.json`.** The page series are built from the same CSVs, and `tools/build_backtest_page.py` already picks the fee from the series venue label: Coinbase 0.40%/0.60% for all crypto page series (which are Coinbase-sourced), Binance default 0.10%/0.10% for Yahoo/HistData, zero taker for ORB. No mismatch remained there; the fee labels in `index.json` were verified per instrument.
4. **No gap in the live runner.** Live bots read Kraken data and pay Kraken Pro 0.40%/0.80%, the protected median bot reads Binance and pays 0.10%/0.10%. Those were changed correctly in the earlier accuracy work and are untouched here.

## B. Retest at true venue fees

See "Part B. Retest at true venue fees" below and `docs/RESEARCH_VERDICT.md` for the retest numbers.

## Limits

- Fees are the published tier-1/regular-user rates read 2026-12-30; they do not model volume tiers, BNB discounts, or maker rebates.
- Slippage is the measured $10k p90 table, not a per-order book simulation; 1.55 bps is used for symbols without a measured line.
- Binance USDT pairs use USDT as a USD proxy; a USDT/USD basis is not modelled.
- No funding is charged for spot series. No order book data was used.

## Part B. Retest at true venue fees

Run by `tools/fee_retest.py`; full numbers in `docs/RESEARCH_VERDICT.md`.

| Family | Fee | Tune median money / win rate | Prove median money / win rate | Sealed median money / win rate |
| --- | --- | --- | --- | --- |
| Trend 1d (BTC, ETH) | Coinbase 0.60% taker (true, unchanged) | +$190.27 / 42.3% | +$123.94 / 52.5% | +$17.95 / 43.8% |
| Trend 1d maker-only | Coinbase 0.40% maker | +$195.33 / 42.3% | +$128.28 / 55.8% | +$22.26 / 43.8% |
| Day 15m (8 altcoins) | Binance 0.10% taker (true) | -$12.15 / 27.1% | -$14.86 / 28.3% | -$15.32 / 24.1% |
| Day 15m maker-only | Binance 0.10% maker | -$13.68 / 26.8% | -$16.13 / 27.4% | -$15.52 / 24.2% |
| Day 15m at old wrong fee | Coinbase 0.60% taker (wrong) | -$28.82 / 14.6% | -$34.65 / 14.1% | -$42.06 / 10.3% |

Finding: the only fee mismatch was charging Coinbase 0.60% on the 8 Binance altcoin 15m files. Fixing it roughly halves the day-rule loss and adds about 13 win-rate points, but the day rule still loses after fees. BTC/ETH/XRP 15m and 1h, and the 4h/1d CSVs, are Coinbase Exchange data and were already charged correctly. Trend 1d stays positive after fees; maker-only entry adds a small gain. No lever qualified on tune and prove at honest fees, so no survivor went to robustness tests. The wall is the edge, not the fees.
