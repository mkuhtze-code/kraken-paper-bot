#!/usr/bin/env python3
"""Build docs/FUNDING_CARRY.md from the funding-carry and OI research runs.

Reads data/research/carry-crypto-20261230-1.json and
data/research/oi-crypto-20261230-1.json (written by research/run.js) and writes
the plain-words report with distribution tables, buy-and-hold baselines, mode
breakdowns, spike checks, limits and one verdict line per run. It never changes
a live bot, a fee, a rule or any bot setting.
"""
import argparse
import json
import os
import statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CARRY = "carry-crypto-20261230-1"
DEFAULT_OI = "oi-crypto-20261230-1"


def pct(x, digits=2):
    if x is None:
        return "n/a"
    return f"{x:+.{digits}f}%"


def num(x, digits=2):
    if x is None:
        return "n/a"
    return f"{x:.{digits}f}%"


def share(n, d):
    return f"{n}/{d} ({100.0 * n / d:.1f}%)" if d else "n/a"


def table(headers, rows):
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        out.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(out)


def median(values):
    values = list(values)
    return statistics.median(values) if values else None


def settings_text(params):
    return ", ".join(f"{k} {params[k]}" for k in params)


def fee_sum(v, block):
    return sum(c["fees_paid"] for c in v[block]["coins"])


def funding_sum(v, block):
    return sum(c.get("funding_paid", 0.0) for c in v[block]["coins"])


def block_of(run):
    return run["blocks"]


def summary_rows(run):
    s = run["summary"]
    rows = []
    for label, key in [("Tune block", "tune"), ("Prove block", "prove"),
                       ("Fitness = min(tune, prove)", "fitness")]:
        x = s[key]
        rows.append([label, x["n"], pct(x["median"]), pct(x["p10"]), pct(x["p90"]),
                     pct(x["spread"]), pct(x["best"]), pct(x["worst"]),
                     share(x["beat_fees"], x["n"]), share(x["beat_hold"], x["n"]),
                     num(x["median_variant_dd"]), num(x["worst_drawdown"])])
    return table(["View", "Variants", "Median", "10th pct", "90th pct", "10-90 spread",
                  "Best", "Worst", "Beat fees", "Beat holding", "Median variant DD",
                  "Worst DD"], rows)


def baseline_rows(run):
    holds = run["holds"]
    keys = sorted(holds["tune"].keys())
    rows = []
    for k in keys:
        rows.append([k, pct(holds["tune"][k]), pct(holds["prove"][k])])
    rows.append(["**Median over three coins**",
                 f"**{pct(median(holds['tune'].values()))}**",
                 f"**{pct(median(holds['prove'].values()))}**"])
    return table(["Coin", "Buy and hold tune", "Buy and hold prove"], rows)


def group_table(run, key, order=None, label=None):
    variants = run["variants"]
    values = order or sorted({str(v["params"][key]) for v in variants})
    rows = []
    for val in values:
        group = [v for v in variants if str(v["params"][key]) == str(val)]
        if not group:
            continue
        rows.append([
            val, len(group),
            pct(median(v["tune"]["score"] for v in group)),
            pct(median(v["prove"]["score"] for v in group)),
            pct(median(v["fitness"] for v in group)),
            sum(v["fitness"] > 0 for v in group),
            f"{median(v['tune']['trades'] for v in group):.0f} / "
            f"{median(v['prove']['trades'] for v in group):.0f}",
            f"${median(fee_sum(v, 'tune') for v in group):,.0f}",
            num(median(max(v["tune"]["dd"], v["prove"]["dd"]) for v in group)),
        ])
    return table([label or key, "N", "Median tune", "Median prove", "Median fitness",
                  "Positive both", "Median trades tune/prove", "Median tune fees (3 coins)",
                  "Median worst DD"], rows)


def top_rows(run, limit=5):
    variants = sorted(run["variants"], key=lambda v: (-v["fitness"], v["id"]))[:limit]
    rows = []
    for v in variants:
        rows.append([
            v["id"], f"`{settings_text(v['params'])}`",
            pct(v["tune"]["score"]), pct(v["prove"]["score"]), pct(v["fitness"]),
            num(v["tune"]["dd"]), num(v["prove"]["dd"]),
            f"{v['tune']['trades']} / {v['prove']['trades']}",
            f"${fee_sum(v, 'tune') + fee_sum(v, 'prove'):,.0f}",
        ])
    return table(["Variant", "Settings", "Tune", "Prove", "Fitness", "Tune DD", "Prove DD",
                  "Trades tune/prove", "Fees tune+prove (3 coins)"], rows)


def funding_mode_rows(run):
    return group_table(run, "funding_mode", ["spot", "perp"], "Funding mode")


def build(carry, oi):
    cv = carry["variants"]
    ov = oi["variants"]
    cn, on = len(cv), len(ov)
    cbest = max(cv, key=lambda v: v["fitness"])
    obest = max(ov, key=lambda v: v["fitness"])
    cpos = [v for v in cv if v["fitness"] > 0]
    opos = [v for v in ov if v["fitness"] > 0]
    cfit = carry["summary"]["fitness"]
    ofit = oi["summary"]["fitness"]
    chold_t = median(carry["holds"]["tune"].values())
    chold_p = median(carry["holds"]["prove"].values())
    ohold_t = median(oi["holds"]["tune"].values())
    ohold_p = median(oi["holds"]["prove"].values())
    opos_dd = [(v["id"], v["tune"]["dd"], v["prove"]["dd"]) for v in opos]
    oi_spike = oi["plateau"]
    oi_cand = oi_spike["candidates_checked"][0] if oi_spike.get("candidates_checked") else None

    L = []
    L.append("# Funding carry and open interest as trading signals")
    L.append("")
    L.append("Paper research only. Nothing here is financial advice, no profit is promised and "
             "no live bot, fee, risk or leverage setting was changed. No setting was promoted.")
    L.append("")
    L.append("Runs: **" + carry["run_id"] + "** (rule `carry`, market `crypto`, 1d bars, "
             + str(cn) + " variants, seed " + str(carry["seed"]) + ") and **" + oi["run_id"]
             + "** (rule `oi`, market `crypto`, 1d bars, " + str(on) + " variants, seed "
             + str(oi["seed"]) + ").")
    L.append("")
    L.append("**Verdict: REJECT for both families; nothing survives.**")
    L.append("")
    L.append(f"- **Funding carry: REJECT.** {len(cpos)}/{cn} settings are positive after fees on "
             f"both the tune and the prove block. Median fitness is **{pct(cfit['median'])}** "
             f"(tune {pct(carry['summary']['tune']['median'])} vs buy-and-hold median "
             f"{pct(chold_t)}; prove {pct(carry['summary']['prove']['median'])} vs "
             f"{pct(chold_p)}). The best setting still loses **{pct(cbest['fitness'])}** on fitness. "
             "No proposal was written, the sealed block was not opened and the five robustness "
             "tests were not run.")
    L.append(f"- **Open-interest regime: REJECT.** {len(opos)}/{on} settings are positive on "
             f"both blocks, but both exceed the 25% drawdown reject limit (tune DD "
             f"{', '.join(num(d[1]) for d in opos_dd)}; prove DD "
             f"{', '.join(num(d[2]) for d in opos_dd)}), and the best setting is a lone spike "
             f"({oi_cand['good_neighbours'] if oi_cand else 0} of "
             f"{oi_cand['neighbours'] if oi_cand else 0} one-step neighbours good). Median "
             f"fitness is **{pct(ofit['median'])}** (tune "
             f"{pct(oi['summary']['tune']['median'])} vs buy-and-hold median {pct(ohold_t)}; "
             f"prove {pct(oi['summary']['prove']['median'])} vs {pct(ohold_p)}). No proposal was "
             "written, the sealed block was not opened and the five robustness tests were not run.")
    L.append("")
    L.append("## Data, range and the three-coin limit")
    L.append("")
    L.append("**This is a three-coin test only.** Derivative files exist only for BTC, ETH and XRP "
             "in this repo. No other coin has funding or open-interest data, so the result cannot "
             "be presented as a general crypto edge. A three-coin median is thin: one coin can "
             "move it, and the same coins are used for every variant.")
    L.append("")
    L.append(table(["Series", "BTC/USD", "ETH/USD", "XRP/USD"], [
        ["Funding 8h, first timestamp", "2020-01-01 00:00Z", "2020-01-01 00:00Z", "2020-01-06 08:00Z"],
        ["Funding 8h, last timestamp", "2026-11-30 16:00Z", "2026-11-30 16:00Z", "2026-11-30 16:00Z"],
        ["Open interest daily, first day", "2021-01-01", "2021-12-01", "2021-12-01"],
        ["Open interest daily, last day", "2026-12-28", "2026-12-28", "2026-12-28"],
        ["Daily price bars", "2016-06-01 to 2026-12-28", "2016-06-01 to 2026-12-28",
         "2019-02-26 to 2026-12-28"],
    ]))
    L.append("")
    L.append("- Funding: `data/backtest/derivatives/BTC|ETH|XRP_funding_8h.csv`. The manifest reports "
             "no gaps inside each listed range. XRP starts 5 days after BTC/ETH. All three end "
             "2026-11-30 16:00 UTC.")
    L.append("- Open interest: `data/backtest/derivatives/BTC|ETH|XRP_open_interest_daily.csv`; the "
             "manifest reports no gaps inside each listed range. BTC starts 2021-01-01, but ETH and "
             "XRP start 2021-12-01, so the common OI test cannot start earlier than 2021-12-01.")
    L.append("- Price: cached Coinbase daily bars from `docs/data/backtest/{btc,eth,xrp}-1d.json`. "
             "Daily signals and trades use the bar close at `t + 86400`; no future bar is used.")
    L.append("- **Open-interest test end:** OI data runs to 2026-12-28, but funding ends 2026-11-30 "
             "16:00. The OI axis is capped at 2026-12-01 00:00 so both funding modes use the same "
             "dates and perp mode never holds a position with unknown funding. The last month of "
             "OI data is not tested.")
    L.append("- **Spot versus perp basis is not modelled.** There is no futures basis, no contract "
             "roll, no mark/index difference and no order-book depth. Shorts are a 1x synthetic "
             "overlay with a simple liquidation cap: if a daily high reaches twice the short entry "
             "fill, the short is closed at that level with fees and cash is floored at zero (a "
             "100% loss). Longs cannot lose more than their 1x stake. Daily bars cannot show the "
             "exact intrabar path, so the liquidation fill is an approximation.")
    L.append("")
    L.append("## Rules and parameter grids")
    L.append("")
    L.append("### 1. Funding carry (`carry`)")
    L.append("")
    L.append("- At each daily close, average the last `lookback_days * 3` 8h funding rates known at "
             "that close (all timestamps <= close time). Require at least that many observations.")
    L.append("- If the average is above `+entry_threshold`, the perp is crowded long: go **short** "
             "(or stay flat between thresholds). If it is below `-entry_threshold`, shorts pay "
             "longs: go **long**. Otherwise stay flat. There is one position per coin, full equity "
             "at 1x, $10,000 start per coin, no stop and no leverage.")
    L.append("- `hold=until_flip`: exit when the average funding crosses zero against the position "
             "(long exits at average >= 0; short exits at average <= 0). Fixed holds exit after "
             "1, 3 or 7 daily closes. After an exit the rule waits for the next daily close before "
             "a new entry.")
    L.append("- **Fees:** taker 0.40% plus 0.05% slippage on entry and exit. Maker 0.16% stays fixed "
             "in config and is not assumed (a limit fill is not guaranteed).")
    L.append("- **Funding charge, exactly:** `funding_mode=spot` charges no funding (1x spot-style). "
             "`funding_mode=perp` charges the actual 8h funding series on the **full held 1x "
             "notional** at every funding timestamp while the position is open: "
             "`cost = side_sign * qty * mark_price * rate`, where `side_sign` is +1 for long and "
             "-1 for short. A long pays positive funding and receives negative funding; a short "
             "receives positive funding and pays negative funding. The mark price is the prior "
             "daily close (known before the funding event), so no future price is used. No "
             "leverage and no borrowed money are used, so the old paper formula (8% a year on the "
             "borrowed part) would charge zero at 1x; it is not used here. A negative "
             "`funding_paid` in the run data means the rule received more funding than it paid.")
    L.append("")
    L.append(table(["Setting", "Values", "Default"], [
        ["`entry_threshold` (per 8h)", "0.0001 / 0.0003 / 0.0005 = 0.01% / 0.03% / 0.05%", "**0.0003**"],
        ["`lookback_days`", "1 / 3 / 7 days average of 8h rates", "**3**"],
        ["`hold`", "until_flip / 1 / 3 / 7 days", "**until_flip**"],
        ["`funding_mode`", "spot / perp", "**spot**"],
    ]))
    L.append("")
    L.append(f"The bounded space is 3 x 3 x 4 x 2 = **{carry['bounds']['space_size']}** settings; "
             f"the run scored all {cn} settings once in generation 0 and stopped.")
    L.append("")
    L.append("### 2. Open-interest regime (`oi`)")
    L.append("")
    L.append("- At each daily close, compare the OI snapshot for day D with day D - lookback and the "
             "price close for day D with day D - lookback. OI is the daily USDT notional snapshot "
             "taken at 23:55 UTC on day D, so it is known before the D close. The sign only is "
             "used (no magnitude threshold for \"sharp\"):")
    L.append("  - `new_longs`: OI up and price up (new longs).")
    L.append("  - `new_shorts`: OI up and price down (new shorts).")
    L.append("  - `short_covering`: OI down and price up (short covering).")
    L.append("  - `long_liquidation`: OI down and price down (long liquidation).")
    L.append("- `mode=gate`: long-only. Enter long when the simple trend entry holds (daily close "
             "above its 100-day average and above the prior 20-day high) **and** the chosen OI "
             "quadrant holds; exit long when the close falls below the 100-day average. Bearish "
             "quadrants therefore mostly block trend entries instead of opening shorts; zero "
             "trades means no evidence, not a neutral edge.")
    L.append("- `mode=standalone`: enter on the chosen quadrant and exit when it no longer holds. "
             "Direction: `new_longs` and `short_covering` are long; `new_shorts` and "
             "`long_liquidation` are short. No trend filter.")
    L.append("- Same 1x full-equity account, no stop, fees and funding modes as the carry family "
             "(taker 0.40% + 0.05% slippage per fill; maker 0.16% not assumed; perp funding on the "
             "full held notional at each 8h event using the prior daily close).")
    L.append("")
    L.append(table(["Setting", "Values", "Default"], [
        ["`oi_lookback`", "1 / 3 / 7 days", "**3**"],
        ["`quadrant`", "new_longs / new_shorts / short_covering / long_liquidation", "**new_longs**"],
        ["`mode`", "gate / standalone", "**gate**"],
        ["`funding_mode`", "spot / perp", "**spot**"],
    ]))
    L.append("")
    L.append(f"The bounded space is 3 x 4 x 2 x 2 = **{oi['bounds']['space_size']}** settings; "
             f"the run scored all {on} settings once in generation 0 and stopped.")
    L.append("")
    L.append("## Time blocks (sealed stayed closed)")
    L.append("")
    rows = []
    for name, run in [("Carry", carry), ("OI", oi)]:
        b = run["blocks"]
        rows.append([name, "Tune", b["tune"]["start_utc"], b["tune"]["end_utc"], "Yes"])
        rows.append([name, "Prove", b["prove"]["start_utc"], b["prove"]["end_utc"], "Yes"])
        rows.append([name, "Sealed", b["sealed"]["start_utc"], b["sealed"]["end_utc"],
                     "**No** — no setting survived"])
    L.append(table(["Family", "Block", "From (UTC)", "To (UTC)", "Read?"], rows))
    L.append("")
    L.append("Search workers receive only a visible copy cut at the end of the prove block: price "
             "bars closing after the cutoff are dropped, and funding/OI rows not yet known are "
             "dropped. The sealed block is not loaded during the search and was **not opened** "
             "for either family because neither produced a qualifying plateau.")
    L.append("")
    L.append("## Funding carry: honest numbers")
    L.append("")
    L.append("### Population distribution")
    L.append("")
    L.append(summary_rows(carry))
    L.append("")
    L.append("Buy-and-hold baselines on the same blocks (price change only, no fees) and the "
             "strategy median:")
    L.append("")
    L.append(table(["View", "Strategy median", "Buy-and-hold median"], [
        ["Tune", pct(carry["summary"]["tune"]["median"]), pct(chold_t)],
        ["Prove", pct(carry["summary"]["prove"]["median"]), pct(chold_p)],
    ]))
    L.append("")
    L.append(baseline_rows(carry))
    L.append("")
    L.append("### Split by funding mode")
    L.append("")
    L.append(funding_mode_rows(carry))
    L.append("")
    spot_fee = median(fee_sum(v, 'tune') for v in cv if v['params']['funding_mode'] == 'spot')
    perp_fee = median(fee_sum(v, 'tune') for v in cv if v['params']['funding_mode'] == 'perp')
    L.append("The perp funding charge is the actual funding cash flow, so shorts in high positive "
             "funding often receive funding (negative `funding_paid`). It improves the median "
             "slightly compared with spot-style, but it is small beside fees and short "
             f"liquidations: the median tune fees are ${spot_fee:,.0f} (spot) and ${perp_fee:,.0f} "
             "(perp) across the three $10,000 accounts, and the best variant still loses "
             f"{abs(cbest['fitness']):.2f}% on fitness. The median worst drawdown is about 100% "
             "(spot 100.00%, perp 99.57%), far above the 25% reject limit.")
    L.append("")
    L.append("### Split by hold, threshold and lookback")
    L.append("")
    L.append(group_table(carry, "hold", ["until_flip", "1", "3", "7"], "Hold"))
    L.append("")
    L.append(group_table(carry, "entry_threshold", ["0.0001", "0.0003", "0.0005"], "Entry threshold"))
    L.append("")
    L.append(group_table(carry, "lookback_days", ["1", "3", "7"], "Lookback days"))
    L.append("")
    L.append("### Best five carry rows (not a pick)")
    L.append("")
    L.append(top_rows(carry, 5))
    L.append("")
    L.append(f"The best row is `{cbest['id']}` ({settings_text(cbest['params'])}): tune "
             f"{pct(cbest['tune']['score'])}, prove {pct(cbest['prove']['score'])}, fitness "
             f"{pct(cbest['fitness'])}. It trades 1-day holds at 0.03% / 7-day lookback and still "
             f"loses heavily on tune with {num(cbest['tune']['dd'])} drawdown. No carry setting is "
             "positive on both blocks and none passes the drawdown limit.")
    L.append("")
    L.append("## Open-interest regime: honest numbers")
    L.append("")
    L.append("### Population distribution")
    L.append("")
    L.append(summary_rows(oi))
    L.append("")
    L.append("Buy-and-hold baselines on the same blocks (price change only, no fees) and the "
             "strategy median:")
    L.append("")
    L.append(table(["View", "Strategy median", "Buy-and-hold median"], [
        ["Tune", pct(oi["summary"]["tune"]["median"]), pct(ohold_t)],
        ["Prove", pct(oi["summary"]["prove"]["median"]), pct(ohold_p)],
    ]))
    L.append("")
    L.append(baseline_rows(oi))
    L.append("")
    L.append("### Split by funding mode")
    L.append("")
    L.append(funding_mode_rows(oi))
    L.append("")
    L.append("### Split by mode, quadrant and lookback")
    L.append("")
    L.append(group_table(oi, "mode", ["gate", "standalone"], "Mode"))
    L.append("")
    L.append(group_table(oi, "quadrant", ["new_longs", "new_shorts", "short_covering",
                                           "long_liquidation"], "Quadrant"))
    L.append("")
    L.append(group_table(oi, "oi_lookback", ["1", "3", "7"], "OI lookback days"))
    L.append("")
    gate_dd = median(max(v['tune']['dd'], v['prove']['dd']) for v in ov
                     if v['params']['mode'] == 'gate')
    stand_dd = median(max(v['tune']['dd'], v['prove']['dd']) for v in ov
                      if v['params']['mode'] == 'standalone')
    L.append("Gate mode has a median of 0.00% because several bearish-quadrant gates never trade: "
             "a fresh long trend entry and an OI-down/price-down or OI-up/price-down condition can "
             "be mutually exclusive in this sample. A zero-trade variant pays no fees but provides "
             "no edge; \"beat fees\" requires a return above 0, so zero does not count. Standalone "
             "mode trades much more and pays much more in fees. The median gate worst drawdown is "
             f"{num(gate_dd)} (pulled down by the zero-trade rows), but both positive gate rows "
             f"breach the 25% limit; standalone mode's median worst drawdown is {num(stand_dd)} and "
             "every standalone quadrant loses on the median.")
    L.append("")
    L.append("### Best five OI rows and the spike check (not a pick)")
    L.append("")
    L.append(top_rows(oi, 5))
    L.append("")
    if oi_cand:
        L.append(f"The best row is `{obest['id']}` ({settings_text(obest['params'])}): tune "
                 f"{pct(obest['tune']['score'])}, prove {pct(obest['prove']['score'])}, fitness "
                 f"{pct(obest['fitness'])}, tune drawdown {num(obest['tune']['dd'])} and prove "
                 f"drawdown {num(obest['prove']['dd'])}. It is the only spot-mode short-covering "
                 "gate with a positive fitness; its perp counterpart `V0028` is the only other "
                 f"positive fitness row (fitness +{obest['fitness']:.2f}% and +16.84% respectively). "
                 f"One-step neighbours: **{oi_cand['good_neighbours']} of {oi_cand['neighbours']} "
                 f"good**; bad neighbours: {', '.join(oi_cand['bad'])}. This is a lone spike, not "
                 "a plateau. Both positive rows also breach the 25% drawdown limit on tune (and "
                 "the perp row also on prove), so they fail two independent reject rules.")
        L.append("")
    L.append("No proposal was written for either family (`data/proposals/` has no file for these "
             "runs). Because no qualifying plateau existed, the sealed block stayed closed and the "
             "five robustness tests were not run. Nothing was promoted and no live bot, fee, risk "
             "or leverage setting was changed.")
    L.append("")
    L.append("## Limits and what would need to be tested next")
    L.append("")
    L.append("- **Three coins only.** BTC, ETH and XRP are the only coins with funding/OI files. "
             "This is not a broad-market test and the median can be moved by one coin.")
    L.append("- **Short history.** Funding starts 2020 (XRP 2020-01-06); OI starts 2021-12-01 for "
             "ETH/XRP, and the OI test ends 2026-12-01 because funding stops there. The 2021 bull "
             "market and 2022 bear market are each in only one block, so block results are "
             "regime-sensitive.")
    L.append("- **Data gaps.** No gaps are reported inside the listed funding/OI ranges; the "
             "limitation is the different start dates and the funding end before OI end. Daily "
             "bars are used; intraday funding/OI paths and marks are not modelled.")
    L.append("- **Basis and execution.** Spot-perp basis, perp mark versus index, contract "
             "roll, funding interval changes, exchange liquidation rules and order-book depth are "
             "not modelled. Short liquidation at 2x entry is an approximation using daily highs.")
    L.append("- **Fees dominate.** Taker 0.40% + 0.05% slippage per fill is 0.90% per round trip; "
             "the high-turnover carry variants and all standalone OI variants pay more in fees "
             "than any funding or directional edge in this sample. Maker 0.16% is left unchanged "
             "and was not assumed because limit fills are not guaranteed.")
    L.append("- **What would be needed for a real edge:** a positive median across the grid (not a "
             "single row), a cluster of good one-step neighbours, drawdown under 25%, positive "
             "sealed-block return above buy-and-hold, and then all five robustness tests. None of "
             "those conditions held here. A wider basket with funding/OI data for many coins, "
             "lower-turnover holding periods, and explicit basis data would be a different test.")
    L.append("")
    L.append("## How to re-run")
    L.append("")
    L.append("```sh")
    L.append("npm run research:carry")
    L.append("npm run research:oi")
    L.append("# or directly")
    L.append(f"node research/run.js search --rule carry --market crypto --timeframe 1d "
             f"--population 72 --generations 1 --seed 1 --run-id {carry['run_id']}")
    L.append(f"node research/run.js search --rule oi --market crypto --timeframe 1d "
             f"--population 48 --generations 1 --seed 1 --run-id {oi['run_id']}")
    L.append("```")
    L.append("")
    L.append("The manual-only **research-loop** GitHub workflow now lists `carry` and `oi` in its "
             "rule options (choose `market = crypto` and `timeframe = 1d`). It does not open the "
             "sealed block; use `node research/run.js sealed --run-id <id>` once only after a "
             "setting survives. Rebuild this report with `python3 tools/funding_carry_report.py`.")
    L.append("")
    return "\n".join(L)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--carry-run-id", default=DEFAULT_CARRY)
    parser.add_argument("--oi-run-id", default=DEFAULT_OI)
    parser.add_argument("--out", default="docs/FUNDING_CARRY.md")
    args = parser.parse_args()
    with open(os.path.join(ROOT, "data", "research", args.carry_run_id + ".json"), encoding="utf-8") as fh:
        carry = json.load(fh)
    with open(os.path.join(ROOT, "data", "research", args.oi_run_id + ".json"), encoding="utf-8") as fh:
        oi = json.load(fh)
    text = build(carry, oi)
    out_path = args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"Wrote {os.path.relpath(out_path, ROOT)} ({len(text)} bytes)")


if __name__ == "__main__":
    main()
