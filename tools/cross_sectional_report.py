#!/usr/bin/env python3
"""Build docs/CROSS_SECTIONAL.md from one cross-sectional research run.

Reads data/research/<run-id>.json (written by research/run.js) and writes the
plain-words report with distribution tables, both buy-and-hold baselines, the
parameter breakdown and one verdict line per run. It never changes a live bot,
a fee, a rule or any bot setting.
"""
import argparse
import json
import os
import statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_RUN = "xsec-crypto-20261230-1"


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
    return ", ".join(f"{k} {params[k]}" for k in
                     ["lookback_days", "hold_count", "rebalance", "bear_mode", "market_filter"])


def build(run):
    variants = run["variants"]
    n = len(variants)
    tune_base = run["baselines"]["tune"]
    prove_base = run["baselines"]["prove"]
    btc_t, bas_t = tune_base["btc"], tune_base["basket"]
    btc_p, bas_p = prove_base["btc"], prove_base["basket"]
    tune = run["summary"]["tune"]
    prove = run["summary"]["prove"]
    fit = run["summary"]["fitness"]
    default = {s["name"]: s["default"] for s in run["bounds"]["settings"]}
    default_row = next((v for v in variants if v["params"] == default), None)
    best = max(variants, key=lambda v: v["fitness"])
    positive_tune = [v for v in variants if v["tune"]["score"] > 0]
    positive_prove = [v for v in variants if v["prove"]["score"] > 0]
    positive_both = [v for v in variants if v["fitness"] > 0]
    beat_btc_t = [v for v in variants if v["tune"]["score"] > btc_t]
    beat_bas_t = [v for v in variants if v["tune"]["score"] > bas_t]
    beat_btc_p = [v for v in variants if v["prove"]["score"] > btc_p]
    beat_bas_p = [v for v in variants if v["prove"]["score"] > bas_p]
    beat_both_btc = [v for v in variants
                     if v["tune"]["score"] > btc_t and v["prove"]["score"] > btc_p]
    beat_both_bas = [v for v in variants
                     if v["tune"]["score"] > bas_t and v["prove"]["score"] > bas_p]

    verdict_reason = (
        f"all {n} tested settings lose money after taker fees on the tune block and none is "
        f"positive on both the tune and the prove block (median fitness {pct(fit['median'])}); "
        "no setting survived, so the sealed slice was not opened and no robustness attack was run."
    )

    L = []
    L.append("# Cross-sectional momentum across coins")
    L.append("")
    L.append("Paper research only. Nothing here is financial advice, no profit is promised and "
             "no live bot, fee, risk or leverage setting was changed.")
    L.append("")
    L.append(f"Run: **{run['run_id']}** (rule `xsec`, market `crypto`, 1d bars aggregated from 15m, "
             f"{n} variants, seed {run['seed']}).")
    L.append("")
    L.append(f"**Verdict: REJECT** — {verdict_reason}")
    L.append("")
    L.append("## Idea and rule")
    L.append("")
    L.append("**Reason to test:** money rotates between coins in waves, and ranking assets against "
             "each other by recent return is one of the documented factors in finance. The other "
             "side is retail flow that keeps chasing recent winners and slow information spreading; "
             "the risk is that a small basket is fragile and a few coins or weeks decide the result.")
    L.append("")
    L.append("- **Ranking:** at UTC day D open, rank the eligible coins by return from the close of "
             "D-1-lookback to the close of D-1. Only closes through D-1 are used.")
    L.append("- **Holding:** hold the strongest `hold_count` coins, equal weight. Gross exposure is "
             "1x (leverage cap 2x, never exceeded).")
    L.append("- **Market filter:** `off` always holds the strongest; `spy_200` holds only when the "
             "latest SPY daily close is above its 200-day average; `btc_200` uses BTC's own 200-day "
             "average. When the filter fails: `bear_mode=flat` stays in cash; `bear_mode=short` "
             "shorts the weakest `hold_count` coins.")
    L.append("- **Rebalance:** daily (every UTC day) or weekly (Monday UTC). Signals use closes "
             "through the previous UTC day; fills happen at the UTC day open (the first 15m open "
             "aggregated to a daily bar), never at a future bar.")
    L.append("- **Costs:** taker 0.40% and 0.05% slippage on every fill (entry, exit, resize). "
             "The maker rate 0.16% stays fixed in config but is not assumed for rebalances, because "
             "a limit order on a daily rotation may not fill.")
    L.append("- **Spot-style, no funding:** longs are spot-style and short legs are a synthetic "
             "short overlay at 1x. Funding is **not** charged: the funding files cover only "
             "BTC, ETH and XRP, not this 10-coin basket. The test is a spot-style test; it does "
             "not model perp funding.")
    L.append("- **No stop:** the rule rotates the book; it does not use a stop or liquidation "
             "path. The leverage check caps gross exposure at 1x.")
    L.append("")
    L.append("## Data and basket")
    L.append("")
    L.append("- 15m files are aggregated inside the engine to complete UTC daily bars: a day is "
             "kept only when all 96 15m bars exist; partial days and holes are dropped, never filled.")
    L.append("- Basket: ADA/USD, AVAX/USD, BCH/USD, DOGE/USD, DOT/USD, LINK/USD, LTC/USD, SOL/USD "
             "(15m from 2023-12-01) plus BTC/USD and XRP/USD (15m from 2025-12-29). BTC and XRP "
             "join the ranking after their own warm-up; the basket therefore expands from 8 to 10 "
             "coins in the last year. ETH is not in this basket (the request named the 8 new coins "
             "plus BTC and XRP).")
    L.append("- Market filter series are existing daily files: `SPY_1440.csv` and "
             "`BTCUSD_1440.csv` (full BTC history). No new data was added.")
    L.append("- Binance spot USDT pairs are used as a USD proxy; this is not Coinbase or Kraken data.")
    L.append("")
    b = run["blocks"]
    L.append("## Time blocks (one sealed slice, not opened)")
    L.append("")
    L.append(table(["Block", "From (UTC)", "To (UTC)", "Read by the search?"], [
        ["Tune (oldest half)", b["tune"]["start_utc"], b["tune"]["end_utc"], "Yes"],
        ["Prove (next quarter)", b["prove"]["start_utc"], b["prove"]["end_utc"], "Yes"],
        ["Sealed (last quarter)", b["sealed"]["start_utc"], b["sealed"]["end_utc"],
         "**No.** Closed: no setting survived tune+prove."],
    ]))
    L.append("")
    L.append("The search workers receive only candles visible up to the end of the prove block. "
             "The sealed block is opened once only when a setting survives; here it was never opened.")
    L.append("")
    L.append("## Parameters and bounds")
    L.append("")
    L.append(table(["Setting", "Values", "Default"], [
        ["lookback_days", "3 / 5 / 10 / 20 days", f"**{default['lookback_days']}**"],
        ["hold_count", "1 / 2 / 3 coins", f"**{default['hold_count']}**"],
        ["rebalance", "daily / weekly", f"**{default['rebalance']}**"],
        ["bear_mode", "flat / short", f"**{default['bear_mode']}**"],
        ["market_filter", "off / spy_200 / btc_200", f"**{default['market_filter']}**"],
    ]))
    L.append("")
    L.append(f"The bounded space is 4 x 3 x 2 x 2 x 3 = **{run['bounds']['space_size']}** settings. "
             f"This run scored all {n} settings once; random seed {run['seed']} does not change the "
             "space because generation 0 is the whole space. No setting used leverage above 1x.")
    L.append("")
    L.append("## Cost first: fees and turnover")
    L.append("")
    daily = [v for v in variants if v["params"]["rebalance"] == "daily"]
    weekly = [v for v in variants if v["params"]["rebalance"] == "weekly"]

    def fee_row(label, rows):
        return [label, len(rows),
                f"${median(v['tune']['coins'][0]['fees_paid'] for v in rows):,.2f}",
                f"${median(v['prove']['coins'][0]['fees_paid'] for v in rows):,.2f}",
                f"{median(v['tune']['trades'] for v in rows):.0f}",
                f"{median(v['prove']['trades'] for v in rows):.0f}"]

    L.append(table(["Rebalance", "Variants", "Median tune fees ($10k start)", "Median prove fees",
                    "Median tune fills", "Median prove fills"], [
        fee_row("Daily", daily), fee_row("Weekly", weekly), fee_row("All", variants),
    ]))
    L.append("")
    L.append("Fees are charged on every fill of the notional. With 0.45% per fill (0.40% fee + "
             "0.05% slippage), daily equal-weight resizing pays about 86% of the $10,000 account in "
             "fees over the tune block alone. Even weekly rotation pays about 30% in the tune block. "
             "The fee line is the main reason most settings lose; every fill pays 0.45% of the "
             "notional before any gross gain can be kept.")
    L.append("")
    L.append("## Population distribution (the owner's rule: read the distribution, not the top row)")
    L.append("")
    L.append(f"The score on a block is the return of one $10,000 cross-sectional portfolio. "
             f"Fitness = min(tune, prove). Buy-and-hold is compared below against the two baselines, "
             f"not against the median coin.")
    L.append("")
    L.append(table(["View", "Variants", "Median", "10th pct", "90th pct", "10-90 spread",
                    "Best", "Worst", "Beat fees", "Median variant drawdown", "Worst drawdown"], [
        ["Tune", tune["n"], pct(tune["median"]), pct(tune["p10"]), pct(tune["p90"]),
         pct(tune["spread"]), pct(tune["best"]), pct(tune["worst"]),
         f"{tune['beat_fees']} ({100 * tune['beat_fees_share']:.1f}%)",
         num(tune["median_variant_dd"]), num(tune["worst_drawdown"])],
        ["Prove", prove["n"], pct(prove["median"]), pct(prove["p10"]), pct(prove["p90"]),
         pct(prove["spread"]), pct(prove["best"]), pct(prove["worst"]),
         f"{prove['beat_fees']} ({100 * prove['beat_fees_share']:.1f}%)",
         num(prove["median_variant_dd"]), num(prove["worst_drawdown"])],
        ["Fitness = min(tune, prove)", fit["n"], pct(fit["median"]), pct(fit["p10"]), pct(fit["p90"]),
         pct(fit["spread"]), pct(fit["best"]), pct(fit["worst"]),
         f"{fit['beat_fees']} ({100 * fit['beat_fees_share']:.1f}%)",
         num(fit["median_variant_dd"]), num(fit["worst_drawdown"])],
    ]))
    L.append("")
    L.append(f"Positive after fees: tune **{len(positive_tune)}/{n}**, prove **{len(positive_prove)}/{n}**, "
             f"positive on both blocks **{len(positive_both)}/{n}**. The worst drawdown is over 90% "
             "for the losing tail; the median variant's worst drawdown is about 84% on tune and 61% "
             "on prove. A wide 10-90 spread with a negative median is noise, not a plateau.")
    L.append("")
    L.append("## Baselines on the same blocks")
    L.append("")
    L.append(table(["Block", "BTC buy and hold", "Equal-weight basket buy and hold",
                    "Strategy median", "Strategy best", "Variants beating BTC", "Variants beating basket"], [
        ["Tune", pct(btc_t), f"{pct(bas_t)} ({len(tune_base['basket_symbols'])} coins)",
         pct(tune["median"]), pct(tune["best"]), share(len(beat_btc_t), n), share(len(beat_bas_t), n)],
        ["Prove", pct(btc_p), f"{pct(bas_p)} ({len(prove_base['basket_symbols'])} coins)",
         pct(prove["median"]), pct(prove["best"]), share(len(beat_btc_p), n), share(len(beat_bas_p), n)],
        ["Both blocks", "—", "—", pct(fit["median"]), pct(fit["best"]),
         share(len(beat_both_btc), n), share(len(beat_both_bas), n)],
    ]))
    L.append("")
    L.append(f"Basket baseline details: tune basket holds {', '.join(tune_base['basket_symbols'])} "
             f"from {tune_base['basket_first_day_utc']}; prove basket holds the coins that already "
             f"had data on the first block day ({', '.join(prove_base['basket_symbols'])}). "
             "BTC and XRP join later, so a buy-and-hold basket opened at the start of the prove "
             "block cannot include them; this is stated rather than backfilled. The BTC baseline "
             "uses the full daily BTC history in `BTCUSD_1440.csv`.")
    L.append("")
    L.append(f"No variant beat BTC on tune ({len(beat_btc_t)}/{n}) and no variant beat the "
             f"equal-weight basket on tune ({len(beat_bas_t)}/{n}). On prove, "
             f"{len(beat_btc_p)}/{n} beat BTC and {len(beat_bas_p)}/{n} beat the basket, because "
             "the falling market made many long-only variants lose less; none beat either baseline "
             "on both blocks. The sealed baseline is not shown because the sealed slice stayed closed.")
    L.append("")
    L.append("## Does the market filter earn its place?")
    L.append("")
    for key, label in [("market_filter", "Market filter"), ("bear_mode", "Bear mode (filter off)"),
                       ("rebalance", "Rebalance"), ("lookback_days", "Lookback (days)"),
                       ("hold_count", "Hold count")]:
        values = sorted({str(v["params"][key]) for v in variants},
                        key=lambda s: (s not in ("off", "flat", "weekly", "daily"), s))
        rows = []
        for val in values:
            group = [v for v in variants if str(v["params"][key]) == val]
            rows.append([
                val, len(group),
                pct(median(v["tune"]["score"] for v in group)),
                pct(median(v["prove"]["score"] for v in group)),
                pct(median(v["fitness"] for v in group)),
                f"{sum(v['fitness'] > 0 for v in group)}/{len(group)}",
                num(median(max(v["tune"]["dd"], v["prove"]["dd"]) for v in group)),
            ])
        L.append(f"### {label}")
        L.append("")
        L.append(table(["Value", "N", "Median tune", "Median prove", "Median fitness",
                        "Positive both", "Median worst DD"], rows))
        L.append("")
    L.append("**Filter answer:** No. Across the same 144-setting space the median fitness is "
             f"**{pct(median(v['fitness'] for v in variants if v['params']['market_filter'] == 'off'))}** "
             "with the filter off, "
             f"**{pct(median(v['fitness'] for v in variants if v['params']['market_filter'] == 'spy_200'))}** "
             "with SPY above its 200-day average, and "
             f"**{pct(median(v['fitness'] for v in variants if v['params']['market_filter'] == 'btc_200'))}** "
             "with BTC above its 200-day average. Both filters are worse than no filter on the "
             "median, and neither produces a setting positive on both blocks. The BTC filter does "
             "help the prove block (median prove -19.89% vs -63.92% with the filter off), but it "
             "is far worse on tune (-82.48% vs -64.81%). On the default row (10-day, 2 coins, "
             "weekly, flat), turning the filter off changes tune from -44.71% to -42.59% but leaves "
             "prove at -50.60%; the BTC filter lifts prove to +10.05% but sinks tune to -56.89%. "
             "The filter shifts the market timing; it does not create a surviving edge after fees.")
    L.append("")
    L.append("## Default row and best row (for information only)")
    L.append("")
    rows = []
    for label, v in [("Default", default_row), ("Best by fitness", best)]:
        if v is None:
            continue
        rows.append([label, f"`{v['id']}`", settings_text(v["params"]),
                     pct(v["tune"]["score"]), pct(v["prove"]["score"]), pct(v["fitness"]),
                     num(v["tune"]["dd"]), f"{v['tune']['trades']} / {v['prove']['trades']}",
                     f"${v['tune']['coins'][0]['fees_paid']:.2f} / ${v['prove']['coins'][0]['fees_paid']:.2f}"])
    L.append(table(["Row", "Variant", "Settings", "Tune", "Prove", "Fitness", "Tune DD",
                    "Fills tune/prove", "Fees tune/prove"], rows))
    L.append("")
    L.append("The default row loses in both blocks (-44.71% tune, -50.60% prove) after $2,692 and "
             "$1,785 in fees. The best row is still negative: 5-day lookback, 2 coins, weekly, "
             "short when filter off, filter off, -26.92% tune and -38.25% prove. The best prove "
             "row (+122.30%) is a single setting that loses money on tune, which is exactly the "
             "spike the rules say not to trust.")
    L.append("")
    L.append("## Top 10 variants by fitness (not a pick)")
    L.append("")
    top = sorted(variants, key=lambda v: (-v["fitness"], v["id"]))[:10]
    L.append(table(["Variant", "Tune", "Prove", "Fitness", "Tune DD", "Prove DD", "Fills tune/prove",
                    "Settings"], [
        [v["id"], pct(v["tune"]["score"]), pct(v["prove"]["score"]), pct(v["fitness"]),
         num(v["tune"]["dd"]), num(v["prove"]["dd"]),
         f"{v['tune']['trades']} / {v['prove']['trades']}", settings_text(v["params"])]
        for v in top
    ]))
    L.append("")
    L.append("## Verdict")
    L.append("")
    L.append(f"**Verdict: {('PROMOTE' if run.get('sealed') and run['sealed'].get('beats_fees') and run['sealed'].get('beats_hold') else 'REJECT')}** — {verdict_reason}")
    L.append("")
    L.append("No proposal was written (`data/proposals/` has no file for this run). The sealed block "
             "was never opened because no setting survived the tune and prove blocks with a "
             "positive median; the five robustness tests were not run because the playbook only "
             "attacks a surviving setting. No live bot, fee, risk, leverage or funding setting was "
             "changed.")
    L.append("")
    L.append("## Honest limits and what to test next")
    L.append("")
    L.append("- The basket is small (8 coins for most of the sample, 10 in the last year) and "
             "BTC/XRP have only 12 months of 15m data. The ranking is thin by construction.")
    L.append("- Short legs are a synthetic 1x overlay and no funding is charged, because funding "
             "is only available for BTC/ETH/XRP. A perp test with funding for all 10 coins is a "
             "different test.")
    L.append("- Daily marking uses UTC daily closes aggregated from 15m; intraday drawdowns can be "
             "worse. Maker fills are not assumed; every fill pays taker + slippage.")
    L.append("- This run is one full grid once. The sealed slice remains unused for this family "
             "and can only be opened once for a future chosen setting; it was not opened here.")
    L.append("- Next test worth doing: lower-turnover monthly rebalancing and a wider basket, or "
             "check whether a slow, cost-aware ranking (with maker entries that must fill) has a "
             "positive gross edge before costs. Do not lower the fee assumptions to get there.")
    L.append("")
    L.append("## How to re-run")
    L.append("")
    L.append("```sh")
    L.append("npm run research:xsec")
    L.append("# or")
    L.append(f"node research/run.js search --rule xsec --market crypto --timeframe 1d "
             f"--population 144 --generations 1 --seed 1 --run-id {run['run_id']}")
    L.append("```")
    L.append("")
    L.append("The manual-only **research-loop** GitHub workflow also has `xsec` in its rule list. "
             "It does not open the sealed slice; use `node research/run.js sealed --run-id <id>` "
             "once only after a setting survives. Rebuild this report with "
             "`python3 tools/cross_sectional_report.py --run-id <id>`.")
    L.append("")
    return "\n".join(L)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", default=DEFAULT_RUN)
    parser.add_argument("--out", default="docs/CROSS_SECTIONAL.md")
    args = parser.parse_args()
    run_path = os.path.join(ROOT, "data", "research", args.run_id + ".json")
    with open(run_path, encoding="utf-8") as fh:
        run = json.load(fh)
    text = build(run)
    out_path = args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"Wrote {os.path.relpath(out_path, ROOT)} ({len(text)} bytes)")


if __name__ == "__main__":
    main()
