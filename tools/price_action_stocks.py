"""Stock daily check for the price-action research (READ ONLY).

The cached stock daily files have OHLC but zero volume, so only the price
families (1-5) and the no-volume breakout (6b) are tested, long-only. Costs
are a proxy: 0.10% per fill and the 1.55 bps default slippage (no measured
stock slippage). Same date splits as the crypto study; crypto-chosen settings
are applied without re-tuning on stocks. Appends a `stocks_daily` block to the
price-action research JSON.
"""
import csv
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import price_action_research as pa  # noqa: E402

STOCKS = ["AAPL", "AMZN", "GOOGL", "META", "MSFT", "NVDA", "SPY"]


def load_stock(sym):
    path = os.path.join(ROOT, "data", "backtest", f"{sym}_1440.csv")
    t, o, h, l, c, v = [], [], [], [], [], []
    with open(path, newline="", encoding="utf-8") as fh:
        r = csv.reader(fh)
        next(r)
        for row in r:
            if not row:
                continue
            try:
                ti = int(float(row[0]))
                oi, hi, li, ci = (float(row[k]) for k in (1, 2, 3, 4))
                vi = float(row[5]) if len(row) > 5 else 0.0
            except (ValueError, IndexError):
                continue
            if min(oi, hi, li, ci) <= 0 or hi < li:
                continue
            t.append(ti); o.append(oi); h.append(hi); l.append(li); c.append(ci); v.append(vi)
    return {"t": t, "o": o, "h": h, "l": l, "c": c, "v": v}


def main():
    out_path = os.path.join(ROOT, "data", "price_action_research_20270102.json")
    with open(out_path, encoding="utf-8") as fh:
        out = json.load(fh)
    data = {}
    pairs = []
    for sym in STOCKS:
        s = load_stock(sym)
        tf = "1d"
        data[(sym, tf)] = s
        data[("__ind__", sym, tf)] = pa.build_ind(s, tf)
        pairs.append((sym, tf))
        pa.SLIP[sym] = 1.55
    families = pa.make_family_builders()
    stock_res = {
        "note": "Cached stock daily OHLC 2017-01 to 2027-01, tested 2021-01-01 to 2026-11-30, long-only; cached volume is zero so volume filters (6a/6c) are skipped; fees 0.10% and 1.55 bps slippage proxy; crypto-chosen settings applied without re-tuning.",
        "coins": STOCKS, "splits": pa.SPLITS, "families": {}, "volume_variants": {},
    }
    for fam, spec in families.items():
        cfg = out["families"][fam]["chosen_cfg"]
        row = {}
        for block in ("tune", "prove", "sealed"):
            m, _ = pa.eval_rule_on_data(data, pairs, block, spec["build"], cfg, side_mode="long")
            row[block] = {k: v for k, v in m.items() if k != "trades_list"}
        stock_res["families"][fam] = {"label": spec["label"], "chosen": out["families"][fam]["chosen"],
                                       "chosen_cfg": cfg, "splits": row}
        print("STOCK", fam, "sealed PF", row["sealed"]["profit_factor"], "ret", row["sealed"]["net_return_pct"], "n", row["sealed"]["trades"], flush=True)
    cfg = out["volume_variants"]["breakout_no_volume"]["cfg"]
    row = {}
    for block in ("tune", "prove", "sealed"):
        m, _ = pa.eval_rule_on_data(data, pairs, block, pa.build_volume_breakout, cfg, side_mode="long")
        row[block] = {k: v for k, v in m.items() if k != "trades_list"}
    stock_res["volume_variants"]["breakout_no_volume"] = {
        "label": "6b. Breakout without volume (55-bar high, long)", "chosen_cfg": cfg, "splits": row}
    print("STOCK breakout_no_volume sealed PF", row["sealed"]["profit_factor"], "ret", row["sealed"]["net_return_pct"], "n", row["sealed"]["trades"], flush=True)
    out["stocks_daily"] = stock_res
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
        fh.write("\n")
    print("UPDATED", out_path, flush=True)


if __name__ == "__main__":
    main()
