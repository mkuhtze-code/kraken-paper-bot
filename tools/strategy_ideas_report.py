"""Build docs/STRATEGY_IDEAS_2027_01.md from the harness output in /tmp.

Run tools/strategy_ideas_research.py --all first. Research only.
"""

import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "STRATEGY_IDEAS_2027_01.md")


def money(x):
    if x is None:
        return "n/a"
    return f"{x:+.2f}"


def pct(x):
    if x is None:
        return "n/a"
    return f"{x:.2f}%"


def row(label, r, trades_key=True):
    if not r:
        return f"| {label} | n/a | n/a | n/a | n/a | n/a |"
    tr = r.get("trades")
    return (f"| {label} | {tr:g} | {money(r.get('expectancy'))} | {pct(r.get('win_rate'))} | "
            f"{pct(r.get('return_pct'))} | {pct(r.get('max_dd'))} |")


def dataset_table(ds):
    lines = [f"**{ds['label']}**", "",
             "| Block | Setting | Trades | Money per trade after fees | Win rate | Return | Max drawdown |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for blk in ("tune", "prove", "sealed"):
        lines.append(row(f"{blk} default", ds["default"][blk]))
        lines.append(row(f"{blk} grid median", ds["grid_median"][blk]))
        tr = ds["baseline"]["trend"][blk]
        lines.append(row(f"{blk} trend baseline", tr))
        bh = ds["baseline"]["buy_hold"][blk]
        lines.append(f"| {blk} buy and hold | - | - | - | - | {pct(bh)} | - |")
    lines.append("")
    lines.append(f"Settings with positive median money per trade in all three blocks: "
                 f"**{ds['positive_settings_all_blocks']} of {len(ds['settings'])}**.")
    lines.append("")
    return "\n".join(lines)


def load(name):
    with open(f"/tmp/ideas_{name}.json", "r", encoding="utf-8") as fh:
        return json.load(fh)


def main():
    vwap = load("vwap")
    vol = load("volbreakout")
    rsi = load("rsidiv")
    der = load("derivatives")
    ses = load("session")
    sr = load("sr")
    ema = load("emapullback")

    out = []
    A = out.append

    A("# Strategy idea research (2027-01-01)")
    A("")
    A("Research only. No live bot, saved setting, or protected paper-test bot was changed, "
      "and nothing was promoted. This is the test of the owner's strategy idea list against "
      "the cached data. Only tested ideas are added to the strategy library "
      "(`strategies.json` and `docs/data/strategies.json`); every tested idea here is rejected, "
      "so none is offered as a bot strategy.")
    A("")
    A("## 1. Data check first")
    A("")
    A("**Candle volume fields.** Every candle CSV has the same header: `t,o,h,l,c,v` (the three "
      "forex 15m files add `spread_pips`). What `v` contains:")
    A("")
    A("| Data | Files | `v` check |")
    A("| --- | --- | --- |")
    A("| Crypto 15m altcoins | ADA, AVAX, BCH, DOGE, DOT, LINK, LTC, SOL (`*_15.csv`) | positive on all 108,000 bars each, no gaps |")
    A("| Crypto 15m BTC/ETH/XRP | `BTCUSD_15.csv`, `ETHUSD_15.csv`, `XRPUSD_15.csv` | 12 zero-volume bars and 3 missing-bar gaps each; skipped, never filled |")
    A("| Crypto 1h BTC/ETH/XRP | `*_60.csv` | 3 zero-volume bars and gaps each; skipped |")
    A("| Crypto 4h BTC/ETH/XRP | `*_240.csv` | 2-5 missing-bar gaps each; skipped (volume is positive) |")
    A("| Crypto 1d BTC/ETH | `BTCUSD_1440.csv`, `ETHUSD_1440.csv` | positive on all 3,863 bars, no gaps |")
    A("| Crypto 1d XRP | `XRPUSD_1440.csv` | 1 missing bar; skipped |")
    A("| Stocks daily | AAPL, AMZN, GOOGL, META, MSFT, NVDA, SPY (`*_1440.csv`) | `v` is 0 on every bar; no usable volume |")
    A("| Forex 15m | EUR/USD, GBP/USD, USD/JPY (`*_15.csv`) | `v` is 0 on every bar; 1,007-1,013 gaps; no usable volume |")
    A("| Forex daily | `EURUSD_1440.csv` | `v` is 0 on every bar |")
    A("| Backtest page JSON | `docs/data/backtest/*.json` | no volume field at all |")
    A("")
    A("**Derivatives files.** They cover both funding and open interest, not funding only:")
    A("")
    A("| File | Columns | Rows | Range (UTC) |")
    A("| --- | --- | ---: | --- |")
    A("| `BTC_funding_8h.csv` | `t,funding_interval_hours,funding_rate` | 7,578 | 2020-01-01 to 2026-11-30 16:00 |")
    A("| `ETH_funding_8h.csv` | same | 7,578 | 2020-01-01 to 2026-11-30 16:00 |")
    A("| `XRP_funding_8h.csv` | same | 7,562 | 2020-01-06 08:00 to 2026-11-30 16:00 |")
    A("| `BTC_open_interest_daily.csv` | `t,open_interest_contracts,open_interest_usdt` | 2,188 | 2021-01-01 to 2026-12-28 |")
    A("| `ETH_open_interest_daily.csv` | same | 1,854 | 2021-12-01 to 2026-12-28 |")
    A("| `XRP_open_interest_daily.csv` | same | 1,854 | 2021-12-01 to 2026-12-28 |")
    A("")
    A("Because XRP 1d has one missing bar it is skipped under the no-gap rule, so the derivative "
      "tests use BTC/USD and ETH/USD daily only. Open interest for ETH and XRP starts 2021-12-01; "
      "the derivative blocks start 2022-03-01 to give the 90-day percentile a warm-up. There is "
      "no economic calendar, no earnings calendar and no intraday stock bars in the repo.")
    A("")
    A("## 2. What can and cannot be tested")
    A("")
    A("| Owner idea | Market | Tested? | Data used or missing |")
    A("| --- | --- | --- | --- |")
    A("| VWAP above/below | Crypto 15m and 1d | yes | Rolling VWAP from candles with volume: 8 altcoin 15m, BTC/ETH 1d |")
    A("| Volume-backed breakouts | Crypto 15m and 1d | yes | Same usable-volume series; key level is the prior N-bar high |")
    A("| Funding rate and open interest extremes | Crypto 1d | yes (separate funding and OI rules) | Funding 8h and daily OI for BTC/ETH; XRP price skipped for 1 missing bar |")
    A("| RSI divergence | Crypto 15m and 1d | yes | 8 altcoin 15m, BTC/ETH 1d |")
    A("| Session-open breakouts (London and New York) + earlier rollover variant | Forex 15m | yes | EUR/USD, GBP/USD, USD/JPY 15m bid data |")
    A("| Support and resistance (yesterday high/low, round numbers) | Forex 15m | yes | Same three FX 15m files |")
    A("| 20/50 EMA pullbacks | Forex 15m | yes | Same three FX 15m files |")
    A("| Relative volume 2x | Stocks | **no** | Stock daily candles have `v = 0` on every bar. Needs stock bars with real volume (daily or intraday) |")
    A("| Opening range breakout (first 5-30 minutes) | Stocks | **no** | Daily bars only. Needs intraday stock bars (15m or finer) including the open |")
    A("| VWAP reclaim or rejection | Stocks | **no** | Daily bars only and no stock volume. Needs intraday stock bars with volume |")
    A("| News gaps (earnings/announcements before the open) | Stocks | **no** | No earnings or announcement calendar. Needs dated earnings/announcement timestamps plus pre-open and intraday quotes |")
    A("| Economic releases (rate decisions, inflation, jobs) | Forex | **no** | No economic calendar. Needs a dated calendar (release time, currency, actual vs forecast) plus intraday FX bars around each release |")
    A("")
    A("No test was faked on data that cannot support it.")
    A("")
    A("## 3. Method (same as earlier research)")
    A("")
    A("- **Fees:** true venue taker fee per series from `fees.py`: Binance spot 0.10%/0.10% for "
      "the eight altcoin 15m files; Coinbase Exchange 0.40%/0.60% for BTC/ETH 1d; the default "
      "0.10%/0.10% for FX (fees.py has no real FX fee line). ORB's old fixed spread model is not "
      "used here; each FX fill also pays the fixed spread estimate from the bid file (EUR/USD 0.8, "
      "GBP/USD 1.2, USD/JPY 1.0 pips) on the buy side.")
    A("- **Slippage:** measured per fill, against us: BTC 0.30, ETH 0.75, XRP/SOL 1.55/1.32 bps, "
      "other crypto 1.55 bps; FX 0.05% per fill (the prior ORB level).")
    A("- **Fills:** signal at a closed candle; entry and close-based exits fill at the next candle "
      "open. Intrabar stops fill at the stop price, or at the open if the bar gaps through it. No lookahead.")
    A("- **Sizing and short side:** $10,000 start per series, 1% of equity risked to the stop, "
      "notional capped at 1x equity, no leverage. Long and short are symmetric (same fee, "
      "slippage, spread and stop treatment) wherever the rule is two-sided.")
    A("- **Blocks:** crypto 15m tune 2023-12-01..2024-12-31, prove 2025-01-01..2025-12-31, "
      "sealed 2026-01-01..2026-12-29. Crypto 1d tune 2016-06-01..2022-12-31, prove "
      "2023-01-01..2025-06-30, sealed 2025-07-01..2026-12-29. Derivatives tune "
      "2022-03-01..2024-06-01, prove 2024-06-01..2025-08-31, sealed 2025-08-31..2026-11-30 "
      "(funding/OI end 2026-11-30). Forex 15m tune 2021-01-03..2023-11-30, prove "
      "2023-12-01..2025-05-26, sealed 2025-05-27..2026-11-13 (same sealed start as the ORB report).")
    A("- **Judge the median and the whole curve:** every table shows the rule's default setting "
      "and the median across all tested settings (never a cherry-picked top row). A family passes "
      "only if it beats the fixed trend baseline and buy-and-hold on unseen (sealed) data after "
      "fees, with drawdown at or under 25% and a broad cluster of good settings.")
    A("- **Baselines on the same series, blocks, fees and fills:** the trend breakout rule "
      "(README/library default) and buy-and-hold with fees and slippage once.")
    A("")
    A("Data files: `data/backtest/*.csv`, `data/backtest/derivatives/*.csv`. Harness: "
      "`tools/strategy_ideas_research.py`; report builder: `tools/strategy_ideas_report.py`.")
    A("")

    def section(title, desc, settings_line, docs, verdict, extra=None):
        A(f"## {title}")
        A("")
        A(f"**Rule:** {desc}")
        A("")
        A(f"**Settings tested:** {settings_line}")
        A("")
        for ds in docs:
            A(dataset_table(ds))
        if extra:
            A(extra)
            A("")
        A(f"**Verdict: {verdict}**")
        A("")

    section(
        "4. Crypto: VWAP cross (15m and 1d)",
        "Two-sided. Rolling VWAP from candles: typical price `(high + low + close) / 3` weighted by "
        "the candle's volume over the last N bars (not a session VWAP; rolling VWAP stated here). "
        "Buy when a close crosses above VWAP, sell short when a close crosses below it. Exit on "
        "the opposite cross or a stop at a multiple of ATR(14); fill next open.",
        "VWAP lookback 20 / 50 / 100 bars; stop 1.5 / 2.0 x ATR(14). Default: 20 bars, 1.5 x ATR(14). "
        "8 altcoin 15m series and BTC/ETH 1d; long and short.",
        vwap["datasets"],
        "REJECT. On 15m every setting loses after fees in every block (default median -$3.67 / "
        "-$3.89 / -$3.90 per trade; grid median -$5.71 / -$6.14 / -$6.23) with drawdown near 100%. "
        "On 1d 4 of 6 settings have positive median money per trade in all three blocks, but the "
        "rule does not pass: the default is negative in prove (-$4.23) and its tune drawdown is "
        "29.78%, over the 25% limit; the family trails the fixed trend baseline (+$190.32 / "
        "+$123.95 / +$17.95) by a wide margin in tune and prove, and 2 of 6 settings lose in prove.",
    )
    section(
        "5. Crypto: volume-backed breakout (15m and 1d)",
        "Long only. Buy when the close is above the prior N-bar high and the signal candle's volume "
        "is above its 20-bar average times a factor (key level = prior N-bar high). Exit on a close "
        "below the exit average or a stop at 1.5 x ATR(14); fill next open. Volume is checked to be "
        "positive on every bar before a series is used.",
        "Breakout lookback 20 / 55 bars; volume factor 1.5 / 2.0; exit average 20 / 50 bars; stop "
        "fixed at 1.5 x ATR(14). Default: 20 bars, 1.5 factor, 20-bar exit. 8 altcoin 15m, BTC/ETH 1d.",
        vol["datasets"],
        "PASS ON UNSEEN DATA on crypto 1d BTC/ETH only (15m rejected). On 15m it loses after fees "
        "in every block (default -$12.17 / -$14.05 / -$14.96 per trade; drawdown 67-75%). On 1d all "
        "8 tested settings have positive median money per trade across BTC and ETH in tune, prove "
        "and sealed; the grid median is +$217.68 / +$149.93 / +$54.75 per trade and on unseen data "
        "(sealed) it beats the fixed trend default (+$17.95) and buy-and-hold (-46.18%). The fixed "
        "default setting (breakout 20, factor 1.5, exit 20) is positive in all blocks (+$153.36 / "
        "+$141.35 / +$8.06) but does not beat the trend rule on unseen data, so it is not the one to "
        "use. The passing cluster is exit average 20 with breakout 20-55 and volume factor 1.5-2.0 "
        "(all 4 settings under 25% drawdown, both coins positive in every block; 3 of the 4 beat the "
        "trend rule on unseen data). Exact setting to use: breakout 55 bars, volume factor 1.5, exit "
        "average 20 bars, stop 1.5 x ATR(14): median money per trade +$190.41 / +$102.82 / +$58.28, "
        "win rate 47.1% / 52.3% / 67.5%, drawdown 14.7% / 4.3% / 2.6%. Neighbours (breakout 55 "
        "factor 2.0, and breakout 20 factor 2.0) also pass, so it is a plateau, not a lone spike. The "
        "exit-average-50 settings are positive too but their tune drawdown is 48-52%, over the 25% "
        "limit, so they do not qualify.",
    )
    section(
        "6. Crypto: funding and open interest extremes (1d)",
        "Two-sided, tested as two separate rules on BTC/ETH daily (XRP 1d skipped for one missing bar). "
        "**Funding:** at each daily close average the last N days of 8-hour funding rates; when the "
        "average is at or above its trailing 90-day 90th/80th percentile (crowded longs) sell short, "
        "when at or below the matching low percentile (crowded shorts) buy. Exit when the average "
        "crosses its 90-day median, on a stop at 2 x ATR(14), or after a time exit. **Open interest:** "
        "compare the daily USDT open interest with N days back; when the change is at or above its "
        "trailing 90-day 90th/80th percentile and price also rose (new crowded longs) sell short; "
        "when price fell (new crowded shorts) buy. Exit when the OI change falls below its trailing "
        "median, a stop at 2 x ATR(14), or a time exit. Only funding/OI rows known at the daily close "
        "are used; no future data.",
        "Funding: lookback 3 / 7 days; percentile 0.8 / 0.9; hold until median cross / 3 / 7 days. "
        "Default: 3 days, 0.8, until median cross. OI: lookback 1 / 3 / 7 days; percentile 0.8 / 0.9; "
        "hold until median cross / 7 days. Default: 1 day, 0.8, until median cross.",
        der["datasets"],
        "REJECT both. Funding medians are negative in every block (-$5.58 / -$35.74 / -$4.51 per "
        "trade default; grid median -$8.54 / -$29.43 / -$5.32). OI medians are negative in every block "
        "(-$15.62 / -$8.47 / -$16.34 default; grid -$17.37 / -$14.31 / -$17.63). No setting is positive "
        "in all three blocks, and both trail the trend baseline by a wide margin. This agrees with the "
        "earlier carry/OI rejection in docs/FUNDING_CARRY.md.",
    )
    section(
        "7. Crypto: RSI divergence (15m and 1d)",
        "Two-sided. RSI(14) with swing pivots: a pivot high/low needs W bars higher/lower on each "
        "side and is confirmed W bars later (signal only at confirmation close). Compare each new "
        "swing with the previous swing no more than 60 bars back. Bearish divergence (higher price "
        "high, lower RSI high) sells short; bullish divergence (lower price low, higher RSI low) "
        "buys. Exit on the opposite divergence, a 32-bar time exit, or a stop at a multiple of "
        "ATR(14); fill next open.",
        "RSI period 7 / 14; swing window 2 / 5 bars each side; divergence lookback 60 bars; stop "
        "1.5 / 2.0 x ATR(14); time exit 32 bars. Default: RSI 14, swing 2, stop 1.5. 8 altcoin 15m, "
        "BTC/ETH 1d; long and short.",
        rsi["datasets"],
        "REJECT. On 15m every block loses (default -$10.36 / -$11.08 / -$11.51 per trade; grid median "
        "-$10.72 / -$11.61 / -$12.37) with 77-90% drawdown. On 1d the default (RSI 14, swing 2, "
        "stop 1.5) is negative in every block (-$16.57 / -$70.68 / -$3.06 per trade) and the grid "
        "median is negative in every block (-$13.65 / -$60.27 / -$19.00). No setting is positive in "
        "all three blocks.",
    )
    section(
        "8. Forex: session-open breakout (London and New York) + rollover variant",
        "Two-sided. Fixed UTC approximations: London open 07:00 UTC (session to 15:00 UTC), New York "
        "open 13:30 UTC (session to 21:30 UTC); no daylight-saving shift in the file grid. The prior "
        "range is the high/low of the `range_hours` before the open (every 15m bar must exist or the "
        "session is skipped). Enter on the first 15m close outside the range; fill next open; stop at "
        "the other side of the range or 1.5 x ATR(14); exit at the session close. One trade per "
        "session per pair. **Rollover variant (earlier ORB idea):** day open 22:00 UTC, band from the "
        "last two 1h candles (20:00-22:00 UTC), first 15m close outside the band, stop at the other "
        "side, exit at day close, one trade per pair per day.",
        "Session London / New York / both; prior range 4 / 8 hours; stop range / 1.5 x ATR(14). "
        "Default: London, 4 hours, range stop. Rollover variant run as one fixed setting. Cost: "
        "fees.py 0.10% taker + fixed spread + 0.05% slippage per fill.",
        ses["datasets"],
        "REJECT. Every block loses after cost: default -$11.94 / -$18.01 / -$18.17 per trade "
        "(grid median -$12.47 / -$18.15 / -$18.19; drawdown 67-89%). The rollover variant also loses "
        "in every block (-$15.57 / -$19.90 / -$20.45 per trade; win rate 6-8%; drawdown 62-81%), "
        "matching the earlier ORB rejection. No setting or variant is positive in any block.",
    )
    section(
        "9. Forex: support and resistance (yesterday high/low, round numbers)",
        "Two-sided rejection at a level. **Yesterday high/low:** at the 22:00 UTC day start take the "
        "previous day's high and low; if a later 15m bar trades into the level from below (within "
        "5/10 pips) and closes back below it, sell short; if it trades into the low from above and "
        "closes back above it, buy. **Round numbers:** the same rejection test at 100-pip round "
        "levels (0.0100 on EUR/USD and GBP/USD, 1.00 on USD/JPY). One trade per level per day; stop "
        "at 1.5/2.0 x ATR(14); exit at the day close or the stop; fill next open.",
        "Mode yesterday high/low or 100-pip round numbers; zone 5 / 10 pips; stop 1.5 / 2.0 x "
        "ATR(14). Default: yesterday high/low, 5 pips, 1.5 x ATR(14). EUR/USD, GBP/USD, USD/JPY 15m; "
        "long and short.",
        sr["datasets"],
        "REJECT. Both modes lose in every block with 67-93% drawdown. Yesterday high/low default "
        "-$11.15 / -$17.01 / -$17.12 per trade (grid -$10.75 / -$17.11 / -$16.78); round numbers "
        "default -$10.67 / -$18.78 / -$19.18 (grid -$10.39 / -$18.10 / -$18.62). Win rate is only "
        "3-6% because the stop is wide compared with the cost per fill. No setting is positive.",
    )
    section(
        "10. Forex: 20/50 EMA pullback",
        "Two-sided. Trend up when EMA(20) > EMA(50), trend down when EMA(20) < EMA(50). In an uptrend, "
        "buy when the 15m bar dips to or through the pullback average and closes back above it; in "
        "a downtrend, sell short on the mirror condition. Exit when the close crosses the other "
        "average (EMA50), or on a stop at a multiple of ATR(14); fill next open.",
        "Pullback average EMA20 / EMA50; stop 1.5 / 2.0 x ATR(14). Default: EMA20 pullback, 1.5 x "
        "ATR(14). EUR/USD, GBP/USD, USD/JPY 15m; long and short.",
        ema["datasets"],
        "REJECT. Every block loses heavily (default -$2.00 / -$3.28 / -$3.37 per trade; grid median "
        "-$2.64 / -$4.65 / -$4.34) with drawdown near 100% and win rate 1.6-2.6%. The rule trades "
        "3,000-5,000 times per block and each round trip pays 0.10% taker fee twice plus spread and "
        "0.05% slippage, far more than the average 15m bar range. No setting is positive.",
    )

    A("## 11. Could not be tested (no data support)")
    A("")
    A("| Idea | Why it cannot be tested here | Data needed |")
    A("| --- | --- | --- |")
    A("| Stock relative volume (2x or more) | Every stock daily CSV has `v = 0`; there is no usable volume. | Stock daily or intraday bars with real traded volume. |")
    A("| Stock opening range breakout (first 5-30 minutes) | Only daily stock bars are cached; the open range is not visible. | Intraday stock bars (15m or finer, 1m or 5m for the first 30 minutes) covering the session open. |")
    A("| Stock VWAP reclaim or rejection | Only daily stock bars and no stock volume. | Intraday stock bars with volume. |")
    A("| Stock news gaps (earnings/announcements before the open) | No earnings or announcement dates are cached. | A dated earnings/announcement calendar plus pre-open quotes and intraday bars around the event. |")
    A("| Economic releases (rate decisions, inflation, jobs) | No economic calendar is cached. | A dated calendar with release time, currency, actual and forecast, plus intraday FX bars around each release. |")
    A("")
    A("## 12. Verdict summary")
    A("")
    A("| Idea | Tested markets / timeframes | Verdict | Plain reason |")
    A("| --- | --- | --- | --- |")
    A("| VWAP cross | Crypto 15m, 1d | reject | Loses on 15m; on 1d fails the prove block and the 25% drawdown limit and trails trend. |")
    A("| Volume-backed breakout | Crypto 15m, 1d | **pass on 1d BTC/ETH only** | 1d: breakout 55, volume factor 1.5, exit average 20, stop 1.5 x ATR(14) (cluster breakout 20-55 / factor 1.5-2.0) beats the trend rule and buy-and-hold on unseen data; 15m rejected. |")
    A("| Funding extreme | Crypto 1d BTC, ETH | reject | Loses in every block; no positive setting. |")
    A("| Open interest extreme | Crypto 1d BTC, ETH | reject | Loses in every block; no positive setting. |")
    A("| RSI divergence | Crypto 15m, 1d | reject | Loses on 15m; on 1d fails tune and prove. |")
    A("| Session-open breakout (London/NY) | Forex 15m | reject | Loses in every block; rollover variant also loses. |")
    A("| Support and resistance | Forex 15m | reject | Loses in every block for both yesterday high/low and round numbers. |")
    A("| 20/50 EMA pullback | Forex 15m | reject | Loses in every block; fees and spread dwarf the bar range. |")
    A("| Relative volume, stock ORB, stock VWAP, news gaps | Stocks | not tested | No stock volume, no intraday stock bars, no earnings calendar. |")
    A("| Economic releases | Forex | not tested | No economic calendar. |")
    A("")
    A("**One idea passed on unseen data:** volume-backed breakout on **crypto 1d, BTC and ETH**, "
      "with **breakout 55 bars, volume factor 1.5, exit average 20 bars, stop 1.5 x ATR(14)** "
      "(the wider passing cluster is breakout 20-55, volume factor 1.5-2.0, exit average 20). "
      "All other tested ideas are rejected. The rest of the 15m/forex tests lose in every block. "
      "The eight tested ideas are in the strategy library with their real status; all are marked "
      "research-only in the registry for now (the live bot engine does not implement the new "
      "volume-breakout rule), so they appear in the backtest page strategy list with their verdict "
      "line but cannot be assigned to a bot. Volume-backed breakout is the only one that may be "
      "offered as a bot strategy once the engine supports it. `trend-breakout` (1d BTC/ETH) "
      "remains the only strategy already offered and passed before this turn.")
    A("")
    A("## 13. Honest limits")
    A("")
    A("- Only cached candles; no order book, no bid/ask history for crypto, and FX uses a fixed "
      "spread estimate on bid quotes with no real quote history.")
    A("- Funding and OI tests cover only BTC and ETH daily; XRP was skipped for one missing price "
      "bar. That is a two-coin median, not a broad market test.")
    A("- The 15m altcoin history starts 2023-12-01, so its blocks are short. Derivative blocks and "
      "FX blocks also differ in length; each table states its own split.")
    A("- A past result is not a promise. Paper research only; not financial advice.")
    A("")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out))
    print("wrote", OUT)


if __name__ == "__main__":
    main()
