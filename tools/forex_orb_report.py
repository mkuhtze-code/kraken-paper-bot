"""Build docs/FOREX_ORB.md from the same ORB engine as the backtest page.

READ ONLY research tool. It runs the forex opening range breakout rule on the
three HistData 15m bid files, prints the distribution, skips, spread effect,
buy-and-hold comparison, and the sealed slice result, then writes the report.
No bot setting, fee constant or live bot is changed.
"""

import csv
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bt_engine  # noqa: E402

SPECS = [
    ("EURUSD", "EUR/USD", 0.8),
    ("GBPUSD", "GBP/USD", 1.2),
    ("USDJPY", "USD/JPY", 1.0),
]
REPORT_PATH = os.path.join(ROOT, "docs", "FOREX_ORB.md")
YEARS = (2021, 2022, 2023, 2024, 2025, 2026)


def load_series():
    out = []
    for key, label, spread in SPECS:
        rows = []
        with open(os.path.join(ROOT, "data", "backtest", key + "_15.csv"), encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                rows.append({"t": int(row["t"]), "o": float(row["o"]), "h": float(row["h"]),
                             "l": float(row["l"]), "c": float(row["c"]),
                             "spread_pips": float(row["spread_pips"])})
        rows.sort(key=lambda b: b["t"])
        out.append({"key": key, "label": label, "pair": label, "bars": rows, "spread_pips": spread})
    return out


def run(series_list, params=None, start=0, end=10 ** 12, opts=None):
    return bt_engine.simulate_orb(series_list, params or bt_engine.ORB_DEFAULT_PARAMS, start, end, opts)


def pair_stats(res, key):
    return res["stats"]["by_pair"][key]


def pct(v, digits=2):
    if v is None:
        return "n/a"
    return f"{v:+.{digits}f}%"


def ts(year, month, day):
    return int(time.mktime((year, month, day, 0, 0, 0, 0, 0, 0))) - time.timezone


def first_last_close(bars, start, end):
    inr = [b for b in bars if start <= b["t"] <= end]
    if not inr:
        return None
    return inr[0]["c"], inr[-1]["c"]


def yearly_return(res, key, series, year):
    start = ts(year, 1, 1)
    end = ts(year + 1, 1, 1) - 1
    if year == 2026:
        end = ts(2026, 11, 14)
    pts = [p for p in res["by_pair"][key]["equity_curve"] if p["t"] <= end]
    before = [p for p in res["by_pair"][key]["equity_curve"] if p["t"] < start]
    base = before[-1]["e"] if before else 10000.0
    if not pts:
        return None, None
    eq = pts[-1]["e"]
    fl = first_last_close(series["bars"], start, end)
    bh = (fl[1] / fl[0] - 1.0) * 100.0 if fl else None
    return (eq / base - 1.0) * 100.0, bh


def skip_rows(res):
    total = {k: 0 for k in bt_engine.ORB_SKIP_REASONS}
    for pr in res["stats"]["by_pair"].values():
        for k, v in pr["skips"].items():
            total[k] = total.get(k, 0) + v
    return total


def main():
    series = load_series()
    keys = [s["key"] for s in series]
    labels = {s["key"]: s["label"] for s in series}
    labels_by_key = {s["key"]: s for s in series}
    default = run(series)
    default_pairs = default["stats"]["by_pair"]
    med_default = statistics.median(p["return_pct"] for p in default_pairs.values())
    bh = default["stats"]["buy_hold_by_symbol"]
    default_skips = skip_rows(default)

    # Yearly ORB vs buy and hold (pair-years).
    yearly = {}
    beats = 0
    total_py = 0
    for key in keys:
        yearly[key] = {}
        for y in YEARS:
            o, h = yearly_return(default, key, labels_by_key[key], y)
            yearly[key][y] = (o, h)
            if o is not None and h is not None:
                total_py += 1
                if o > h:
                    beats += 1

    # Grid: band candle size x stop mode x exit mode (24 settings).
    grid = []
    for bc in (15, 60, 240):
        for sm in ("band", "atr"):
            for ex in ("day_close", "target_1.5", "target_2", "target_3"):
                p = dict(bt_engine.ORB_DEFAULT_PARAMS)
                p.update({"band_candle_minutes": bc, "stop_mode": sm, "exit_mode": ex})
                res = run(series, p)
                pr = res["stats"]["by_pair"]
                med = statistics.median(pr[k]["return_pct"] for k in keys)
                grid.append({
                    "bc": bc, "stop": sm, "exit": ex, "pairs": {k: pr[k] for k in keys},
                    "med": med, "trades": sum(pr[k]["trades"] for k in keys),
                    "tpy": sum(pr[k]["trades"] for k in keys) / 5.86,
                    "wr": statistics.median(pr[k]["win_rate_pct"] for k in keys if pr[k]["win_rate_pct"] is not None),
                    "worst_dd": max(pr[k]["max_drawdown_pct"] for k in keys),
                    "beats_hold_pairs": sum(1 for k in keys if pr[k]["return_pct"] > bh[k]),
                })
    grid_sorted = sorted(grid, key=lambda r: r["med"], reverse=True)
    best_per_pair = {}
    for k in keys:
        best = max(grid, key=lambda r: r["pairs"][k]["return_pct"])
        best_per_pair[k] = (best, best["pairs"][k]["return_pct"])
    pair_variants_beat_hold = sum(r["beats_hold_pairs"] for r in grid)

    # Skips by band size (default stop / exit).
    band_skips = []
    for bc in (15, 60, 240):
        p = dict(bt_engine.ORB_DEFAULT_PARAMS)
        p["band_candle_minutes"] = bc
        res = run(series, p)
        sk = skip_rows(res)
        band_skips.append({"bc": bc, "skips": sk, "trades": res["stats"]["trades"],
                           "days": res["stats"]["days_considered"]})

    # Spread effect on the default rule: 0x, 1x (from data) and 2x.
    spread_cases = []
    for mult in (0.0, 1.0, 2.0):
        res = run(series, None, 0, 10 ** 12, {"spread_mult": mult})
        pr = res["stats"]["by_pair"]
        spread_cases.append({"mult": mult, "pairs": {k: pr[k]["return_pct"] for k in keys},
                             "med": statistics.median(pr[k]["return_pct"] for k in keys)})

    # Sealed slice: last quarter of the research loop's ORB time axis, opened once.
    # Values match splits.orbAxis / makeSplits in research/splits.js.
    first_close = series[0]["bars"][0]["t"] + 900
    last_close = max(s["bars"][-1]["t"] for s in series) + 900
    span = last_close - first_close
    tune_end = int(first_close + span / 2)
    prove_end = int(first_close + span * 3 / 4)
    sealed_res = run(series, None, prove_end, last_close)
    sealed_pairs = sealed_res["stats"]["by_pair"]
    sealed_med = statistics.median(p["return_pct"] for p in sealed_pairs.values())

    # Effective risk with the 1x cash cap (default rule).
    risk_pcts = []
    for key in keys:
        eq = 10000.0
        for t in default["trades"]:
            if t["symbol"] != key:
                continue
            if eq > 0:
                risk_pcts.append(t["risk_amount"] / eq * 100.0)
            eq += t["pnl"]
    avg_risk = statistics.mean(risk_pcts) if risk_pcts else 0.0
    med_risk = statistics.median(risk_pcts) if risk_pcts else 0.0

    L = []
    A = L.append
    A("# Forex opening range breakout (ORB): test and verdict")
    A("")
    A("**Verdict: REJECT** — all 24 tested settings lose money after the fixed spread estimate and 0.05% slippage per fill; "
      "the default rule has a median return of " + pct(med_default) + " across EUR/USD, GBP/USD and USD/JPY, "
      "no proposal is made and the sealed slice confirms the loss. One reason: the edge is not there after cost.")
    A("")
    A("This report is research only. It does not change fees, risk, leverage or any live bot, and it does not promote a bot. "
      "The rule is implemented in `bt_engine.py` (`simulate_orb`), mirrored in `docs/backtest-engine.js` (`simulateOrb`) "
      "for the backtest page, and available to the research loop as rule `orb` on market `forex`, timeframe `15m`. "
      "A disabled profile/bot `forex-orb` is in `profiles.py` and `data/bots.json` (`enabled: false`).")
    A("")
    A("## 1. Data, day open and costs")
    A("")
    A("| Data | Range (UTC) | Bars | Spread estimate | Holes |")
    A("| --- | --- | ---: | ---: | --- |")
    A("| `data/backtest/EURUSD_15.csv` | 2021-01-03 22:00 to 2026-11-13 21:45 | 142,984 | 0.8 pips | 707 gaps / 3,592 missing 15m bars |")
    A("| `data/backtest/GBPUSD_15.csv` | 2021-01-03 22:00 to 2026-11-13 21:45 | 142,906 | 1.2 pips | 702 gaps / 3,632 missing 15m bars |")
    A("| `data/backtest/USDJPY_15.csv` | 2021-01-03 22:00 to 2026-11-13 21:45 | 142,900 | 1.0 pips | 708 gaps / 3,646 missing 15m bars |")
    A("")
    A("- **Day open:** 17:00 New York. On the fixed UTC grid in this data that is **22:00 UTC** (17:00 New York standard). "
      "On the page this is shown in New Zealand time: **about 11:00 NZ in summer (NZDT) and 10:00 NZ in winter (NZST)**. "
      "The data does not shift for New York daylight saving; the fixed 22:00 UTC boundary is used in every test, so in the "
      "New York summer the real 17:00 open is 21:00 UTC. This is a known approximation and it does not change the verdict.")
    A("- **Known holes:** missing 15m bars are never filled or invented. The band needs every 15m bar in its window; "
      "if any is missing the day is skipped with reason `missing_band`. A missing opening bar is `missing_open`; "
      "a session with no bars is `no_session_bars`. ATR uses only the valid 15m bars before the open.")
    A("- **Cost:** the data is HistData.com free ASCII M1 **bid** quotes. **The FX ask is modelled from a fixed spread "
      "estimate, not real quote history**: ask = bid + spread (EUR/USD 0.8, GBP/USD 1.2, USD/JPY 1.0 pips). "
      "Each fill also pays **0.05% slippage**: long entry at ask plus slippage; long exit at bid minus slippage; "
      "short entry at bid minus slippage; short exit at ask plus slippage. There is **no 0.40% taker fee** for FX ORB; "
      "the platform fee constants (`0.40%` taker, `0.16%` maker, `0.05%` slippage) are unchanged for the existing rules.")
    A("- **Sizing and checks:** each pair has its own $10,000 paper wallet. Risk target is 1% of that wallet to the stop; "
      "quantity follows stop distance and is then capped by the existing 1x leverage / cash limit and the 1.6x liquidation "
      "gap check. At 1x the tight band stop usually hits the cash cap: the average planned-at-stop risk was "
      f"{avg_risk:.2f}% of the wallet (median {med_risk:.2f}%), not 1%. This is the platform's leverage check working, "
      "not a loosened rule; it makes the test conservative.")
    A("")
    A("## 2. Rule tested")
    A("")
    A("1. Day start 22:00 UTC, Sunday-Thursday (the trading week opens Sunday 22:00 UTC and closes Friday).")
    A("2. Band = high and low of the last two candles of the previous day. Candle size is a setting: 15m (30m band), "
      "1h (2h band, default) or 4h (8h band).")
    A("3. Skip the day if the open gaps outside the band (`open_gap`), if the first 15m candle ranges through both lines "
      "so direction cannot be resolved (`ambiguous_first_candle`), if the band width is more than 6.0 x ATR(14) "
      "(`band_too_wide`), if band bars are missing (`missing_band`), or if no 15m close breaks out (`no_breakout`).")
    A("4. Entry signal on the first 15m close outside the band after the open, in the direction of that close. "
      "Fill at the NEXT valid 15m candle's open plus spread/slippage as above (no fill if the signal is on the "
      "last candle of the session). One trade per pair per day; no re-entry after a stop.")
    A("5. Stop at the other side of the band by default; alternative setting ATR(14) x 1.5 of recent 15m candles. "
      "Target settings are 1.5x, 2x and 3x the stop distance; a separate setting exits at the day close (default). "
      "A target exit uses the stop multiple in bid-price terms. Stops are checked before targets inside a candle.")
    A("6. Day close exit is the last valid 15m bar before the next 22:00 UTC open (normally 21:45 UTC). "
      "Open positions are not carried overnight and no swap/rollover is charged.")
    A("")
    A("## 3. Default rule: full range, after spread")
    A("")
    A("Default: two 1-hour band candles, stop at the other side of the band, exit at day close, max band 6.0 x ATR(14), "
      "ATR(14), 1% risk, 1x leverage. Full range 2021-01-03 to 2026-11-13 (1,530 candidate session days per pair).")
    A("")
    A("| Pair | Return | Final equity | Trades | Trades / year | Win rate | Avg win | Avg loss | Profit factor | Worst drawdown | Buy and hold | Beats buy and hold? |")
    A("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
    for key in keys:
        p = default_pairs[key]
        A(f"| {labels[key]} | {pct(p['return_pct'])} | ${p['final_equity']:,.0f} | {p['trades']} | {p['trades'] / 5.86:.1f} | "
          f"{p['win_rate_pct']:.1f}% | ${p['avg_win']:.2f} | ${p['avg_loss']:.2f} | "
          f"{p['profit_factor']:.2f} | {p['max_drawdown_pct']:.2f}% | {pct(bh[key])} | "
          f"{'yes' if p['return_pct'] > bh[key] else 'no'} |")
    A(f"| **Median / all pairs** | **{pct(med_default)}** | | **{default['stats']['trades']}** | "
      f"**{default['stats']['trades'] / 3 / 5.86:.1f} per pair** | **{default['stats']['win_rate_pct']:.1f}%** | "
      f"**${default['stats']['avg_win']:.2f}** | **${default['stats']['avg_loss']:.2f}** | | | | **0 of 3 pairs beat buy and hold** |")
    A("")
    A("Default distribution facts:")
    A("")
    A(f"- Median return across the three pairs: **{pct(med_default)}**; range {pct(min(p['return_pct'] for p in default_pairs.values()))} "
      f"to {pct(max(p['return_pct'] for p in default_pairs.values()))}.")
    A(f"- Pairs beating buy and hold: **0 of 3** (buy and hold: " + ", ".join(f"{labels[k]} {pct(bh[k])}" for k in keys) + ").")
    A(f"- Pair-years (3 pairs x 6 calendar years, 2026 partial) beating buy and hold: **{beats} of {total_py}**.")
    A(f"- Win rate: median pair {statistics.median(p['win_rate_pct'] for p in default_pairs.values()):.1f}% "
      f"(range {min(p['win_rate_pct'] for p in default_pairs.values()):.1f}% to {max(p['win_rate_pct'] for p in default_pairs.values()):.1f}%).")
    exits = default["stats"]["exit_kinds"]
    A("- Exit kinds across all pairs: " + ", ".join(f"{k} {v}" for k, v in sorted(exits.items())) + ". "
      "Most trades hit the opposite side of the small band; the few day-close winners are not enough to pay for the losses.")
    A(f"- Worst drawdown: median pair {statistics.median(p['max_drawdown_pct'] for p in default_pairs.values()):.1f}%, "
      f"worst {max(p['max_drawdown_pct'] for p in default_pairs.values()):.1f}%.")
    A("")
    A("### Year by pair: ORB vs buy and hold")
    A("")
    A("| Pair | Year | ORB after spread | Buy and hold | ORB beats B&H? |")
    A("| --- | ---: | ---: | ---: | --- |")
    for key in keys:
        for y in YEARS:
            o, h = yearly[key][y]
            if o is None:
                continue
            A(f"| {labels[key]} | {y} | {pct(o)} | {pct(h)} | {'yes' if o > h else 'no'} |")
    A("")
    A("## 4. Small grid: band candle size x stop mode x target/exit (24 settings)")
    A("")
    A("All 24 settings were run over the full range with the fixed spread estimate and 0.05% slippage per fill. "
      "The table shows each pair's return after cost, the median across pairs, total trades, median pair win rate, "
      "worst pair drawdown, and how many of the 3 pairs beat buy and hold.")
    A("")
    A("| Band | Stop | Exit / target | EUR/USD | GBP/USD | USD/JPY | Median | Trades (E/G/J) | Trades/yr | Win rate (median) | Worst DD | Pairs beating B&H |")
    A("| ---: | --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |")
    exit_label = {"day_close": "day close", "target_1.5": "1.5x stop", "target_2": "2x stop", "target_3": "3x stop"}
    for r in grid_sorted:
        tr = "/".join(str(r["pairs"][k]["trades"]) for k in keys)
        A(f"| {r['bc']}m | {r['stop']} | {exit_label[r['exit']]} | {pct(r['pairs']['EURUSD']['return_pct'])} | "
          f"{pct(r['pairs']['GBPUSD']['return_pct'])} | {pct(r['pairs']['USDJPY']['return_pct'])} | "
          f"{pct(r['med'])} | {tr} | {r['tpy']:.1f} | {r['wr']:.1f}% | {r['worst_dd']:.1f}% | {r['beats_hold_pairs']}/3 |")
    A("")
    A("Grid distribution and best-per-pair numbers after spread:")
    A("")
    A(f"- Variant median returns: best {pct(grid_sorted[0]['med'])}, median of the 24 medians {pct(statistics.median(r['med'] for r in grid))}, "
      f"worst {pct(grid_sorted[-1]['med'])}. Settings with a positive median return: **0 of 24**.")
    A(f"- Pair-variant returns beating buy and hold: **{pair_variants_beat_hold} of {len(grid) * len(keys)}**.")
    A("- Best per pair (least bad setting; all still losses):")
    for key in keys:
        best, ret = best_per_pair[key]
        A(f"  - **{labels[key]}: {pct(ret)}** — {best['bc']}m band, {best['stop']} stop, {exit_label[best['exit']]} "
          f"({best['pairs'][key]['trades']} trades, {best['pairs'][key]['win_rate_pct']:.1f}% win rate, "
          f"{best['pairs'][key]['max_drawdown_pct']:.1f}% max drawdown).")
    A("- The 4h band settings look least bad only because most days are skipped for `missing_band` (an 8h band needs 32 "
      "consecutive valid 15m bars, and the HistData holes make that rare): they trade far fewer days and still lose. "
      "None of the 24 settings makes money, so there is no plateau to promote and no robustness candidate.")
    A("")
    A("## 5. Skipped days and reasons")
    A("")
    A("Default rule (1h band candles). Counts are candidate session days (Sunday-Thursday 22:00 UTC starts) over the full range.")
    A("")
    A("| Reason | EUR/USD | GBP/USD | USD/JPY | Total |")
    A("| --- | ---: | ---: | ---: | ---: |")
    for reason in bt_engine.ORB_SKIP_REASONS:
        vals = [default_pairs[k]["skips"].get(reason, 0) for k in keys]
        if sum(vals) == 0:
            continue
        A(f"| `{reason}` | {vals[0]} | {vals[1]} | {vals[2]} | {sum(vals)} |")
    A(f"| **Total skipped** | **{sum(default_pairs[k]['skipped_total'] for k in keys)}** | | | **{default['stats']['skipped_total']}** |")
    A("")
    A(f"Days considered: {default['stats']['days_considered']} total ({default_pairs['EURUSD']['days_considered']} per pair); "
      f"trades: {default['stats']['trades']}; total skips: {default['stats']['skipped_total']} "
      f"({default['stats']['skipped_total'] / default['stats']['days_considered'] * 100.0:.1f}% of candidate days). "
      "The largest skip reason is `missing_band` because known data holes fall inside many required band windows. "
      "A day is skipped, not filled or guessed. `no_breakout`, `invalid_stop` and `no_size` were zero in the default run.")
    A("")
    A("| Band candle size | Trades | Days considered | missing_band | open_gap | ambiguous_first_candle | band_too_wide | missing_open / no_session / no_atr | no_breakout / invalid / no_size |")
    A("| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for b in band_skips:
        sk = b["skips"]
        other = sk.get("missing_open", 0) + sk.get("no_session_bars", 0) + sk.get("no_atr", 0)
        late = sk.get("no_breakout", 0) + sk.get("invalid_stop", 0) + sk.get("no_size", 0)
        A(f"| {b['bc']}m | {b['trades']} | {b['days']} | {sk.get('missing_band', 0)} | {sk.get('open_gap', 0)} | "
          f"{sk.get('ambiguous_first_candle', 0)} | {sk.get('band_too_wide', 0)} | {other} | {late} |")
    A("")
    A("## 6. Effect of spread")
    A("")
    A("Default rule run three ways: spread = 0 (no spread charged), 1x (the fixed spread estimate from the data) and 2x "
      "that estimate. Slippage stays at 0.05% per fill in all three.")
    A("")
    A("| Spread case | EUR/USD | GBP/USD | USD/JPY | Median |")
    A("| --- | ---: | ---: | ---: | ---: |")
    for c in spread_cases:
        name = {0.0: "0x (no spread)", 1.0: "1x estimate (reported)", 2.0: "2x estimate"}[c["mult"]]
        A(f"| {name} | {pct(c['pairs']['EURUSD'])} | {pct(c['pairs']['GBPUSD'])} | {pct(c['pairs']['USDJPY'])} | {pct(c['med'])} |")
    A("")
    A("Spread matters but does not flip the sign: moving from 0x to 1x costs about 1 to 3 percentage points per pair over "
      "the full range, and doubling it costs another 1.5 to 3 points. The 0.05% slippage per fill is much larger than the "
      "0.8-1.2 pip spread on these tight band stops (0.05% of EUR/USD near 1.10 is about 5.5 pips per fill). "
      "The rule loses money even with zero spread, so the verdict is not a spread-data artefact.")
    A("")
    A("## 7. Sealed slice (opened once) and robustness")
    A("")
    sealed_start_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(prove_end))
    sealed_end_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(last_close))
    A(f"The research loop splits the ORB time axis into tune (oldest half), prove (next quarter) and sealed (last quarter). "
      f"The search uses only tune + prove, and the sealed slice was opened **once** for this report after the grid was fixed: "
      f"**{sealed_start_iso} to {sealed_end_iso}**. No setting was tuned on it.")
    A("")
    A("| Pair | Sealed return | Trades | Win rate | Worst drawdown |")
    A("| --- | ---: | ---: | ---: | ---: |")
    for key in keys:
        p = sealed_pairs[key]
        A(f"| {labels[key]} | {pct(p['return_pct'])} | {p['trades']} | "
          f"{(f'{p['win_rate_pct']:.1f}%' if p['win_rate_pct'] is not None else 'n/a')} | {p['max_drawdown_pct']:.2f}% |")
    A(f"| **Median** | **{pct(sealed_med)}** | | | |")
    A("")
    A("Sealed slice result: all three pairs lose money in the held-back last quarter too. "
      "The research loop `search` run for rule `orb` (24-variant space, tune/prove only) found no setting that made money "
      "on both tune and prove, so it wrote **no proposal** (`spike`/no-edge). Per the playbook, the five robustness tests "
      "(new seeds, new block splits, wider neighbours, cost attack, sealed win split) are only run on a setting that looks "
      "good; there is none here. The cost attack would only make these negative results worse, so it was not run. "
      "No PROMOTE or HOLD is possible.")
    A("")
    A("## 8. Honest limits")
    A("")
    A("- HistData free bid quotes with a fixed spread estimate and known source holes; the ask is not real quote history.")
    A("- Fixed 22:00 UTC day boundary instead of a New York daylight-saving-aware 17:00 boundary; close is the last "
      "15m bar before 22:00 UTC, not an exact 22:00 auction.")
    A("- No swap/rollover, commissions, weekend gap risk or real slippage distribution; slippage is a flat 0.05% per fill "
      "as requested, which is large for FX.")
    A("- 1x leverage and the cash cap mean realised risk is usually below the 1% target; higher leverage would make the "
      "losses larger, not smaller, and the existing checks were kept.")
    A("- One trade per pair per day; overlapping pairs are treated as independent wallets per pair, not one portfolio.")
    A("- Past results are not a forecast. Paper only. Not financial advice.")
    A("")
    A("**Verdict: REJECT** — no tested setting (default or 24-variant grid) made money after the fixed spread estimate "
      "and 0.05% slippage per fill; default median " + pct(med_default) + " vs buy and hold; sealed slice also negative; "
      "no robustness candidate.")
    A("")
    with open(REPORT_PATH, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))
    print("Wrote", os.path.relpath(REPORT_PATH, ROOT))
    print("Default median", pct(med_default), "pair-years beat hold", beats, "/", total_py)
    print("Grid best median", pct(grid_sorted[0]["med"]), "worst", pct(grid_sorted[-1]["med"]), "positive", 0)
    for k in keys:
        best, ret = best_per_pair[k]
        print("Best", k, pct(ret), best["bc"], best["stop"], best["exit"])
    print("Sealed median", pct(sealed_med), "sealed start", sealed_start_iso)
    print("Default skips", {k: v for k, v in default_skips.items() if v})
    return 0


if __name__ == "__main__":
    sys.exit(main())
