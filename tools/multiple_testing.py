"""Multiple-testing count and chance adjustment for every passing setting.

Counts settings tried per family across the Edge Hunt ledger, the 3,840-row
Gate V2 grid, the Gate V2 re-judge candidates and the genetic research loops.
Every pass gets a Bonferroni adjusted chance that it is luck:
    adjusted = min(1, raw_chance * tried_in_family)
where raw_chance is the luck-test share of random trials that match or beat
the real result (the larger of the net-return and profit-factor shares).

Run:
  python3 tools/multiple_testing.py            # print table
  python3 tools/multiple_testing.py --apply    # write ledger/grid/docs JSON
Output: data/multiple_testing_20270102.json
"""
import argparse
import datetime as dt
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import edge_hunt  # noqa: E402
import gate_v2  # noqa: E402

LEDGER_PATH = os.path.join(ROOT, "data", "edge_hunt", "ledger.json")
LATEST_PATH = os.path.join(ROOT, "data", "edge_hunt", "latest.json")
PAGE_LATEST_PATH = os.path.join(ROOT, "docs", "data", "edge_hunt", "latest.json")
GRID_PATH = os.path.join(ROOT, "data", "gate_v2_grid_20270102.json")
REJUDGE_PATH = os.path.join(ROOT, "data", "gate_v2_rejudge_20270102.json")
LUCK_PATH = os.path.join(ROOT, "data", "luck_test_20270102.json")
RESEARCH_DIR = os.path.join(ROOT, "data", "research")
OUT_PATH = os.path.join(ROOT, "data", "multiple_testing_20270102.json")


def adjust_bonferroni(raw_chance, tried):
    """Bonferroni: multiply the raw chance by the number of settings tried."""
    raw = max(0.0, min(1.0, float(raw_chance)))
    n = max(1, int(tried))
    return min(1.0, raw * n)


def benjamini_hochberg(pvalues):
    """Benjamini-Hochberg FDR adjusted values, same order as input."""
    m = len(pvalues)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: pvalues[i])
    out = [0.0] * m
    prev = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        val = min(prev, max(0.0, min(1.0, float(pvalues[i]))) * m / rank)
        out[i] = min(1.0, val)
        prev = out[i]
    return out


def _research_key(doc, path):
    rule = doc.get("rule") or os.path.basename(path)
    market = doc.get("market") or "unknown"
    tf = doc.get("timeframe") or "none"
    return "%s_%s_%s" % (rule, market, tf)


def family_counts(ledger_path=LEDGER_PATH, grid_path=GRID_PATH,
                  rejudge_path=REJUDGE_PATH, research_dir=RESEARCH_DIR):
    """Count every setting ever tried per family and keep the sources."""
    sources = {}
    def add(name, n):
        if n:
            sources[name] = sources.get(name, 0) + int(n)

    ledger = json.load(open(ledger_path, encoding="utf-8"))
    ledger_counts = {}
    for e in (ledger.get("tested") or {}).values():
        fam = e.get("family") or "unknown"
        ledger_counts[fam] = ledger_counts.get(fam, 0) + 1
    for fam, n in ledger_counts.items():
        add(fam, n)

    grid = json.load(open(grid_path, encoding="utf-8"))
    for fam in ("volume_breakout", "pinbar"):
        for tf, obj in (grid.get("results", {}).get(fam) or {}).items():
            add("%s_%s" % (fam, tf), len(obj.get("all_tune") or []))

    rej = json.load(open(rejudge_path, encoding="utf-8"))
    rej_counts = {}
    for key in (rej.get("candidates") or {}):
        # Map the 20 re-judge candidates into their strategy/timeframe family.
        m = re.match(r"^(pinbar|vol_breakout)_(1d|4h|1h)$", key)
        if m:
            fam = "pinbar_%s" % m.group(2) if m.group(1) == "pinbar" else "volume_breakout_%s" % m.group(2)
        elif key.startswith("daily_20_10_"):
            fam = "daily_20_10"
        elif key.startswith(("structure_", "sr_rejection_", "sr_retest_", "inside_bar_", "sweep_")):
            fam = key.rsplit("_", 1)[0]
        else:
            fam = key
        rej_counts[fam] = rej_counts.get(fam, 0) + 1
    for fam, n in rej_counts.items():
        add(fam, n)

    if research_dir and os.path.isdir(research_dir):
        for path in sorted(glob.glob(os.path.join(research_dir, "*.json"))):
            try:
                doc = json.load(open(path, encoding="utf-8"))
            except (OSError, ValueError):
                continue
            n = doc.get("variants_tried")
            if n is None:
                n = len(doc.get("variants") or [])
            add(_research_key(doc, path), n)

    rows = []
    for fam in sorted(sources):
        n = sources[fam]
        if fam in ledger_counts:
            kind = "edge_hunt_ledger"
        elif fam.startswith(("volume_breakout_", "pinbar_")):
            kind = "grid + rejudge"
        else:
            kind = "research_loop"
        rows.append({"family": fam, "kind": kind, "tried": n})
    return {"total": sum(r["tried"] for r in rows), "families": rows,
            "sources": sources}


def _pass_family_group(family, timeframe):
    if family == "volume_breakout":
        return "volume_breakout_%s" % timeframe
    if family == "pinbar":
        return "pinbar_%s" % timeframe
    return family


def _luck_brief(lt):
    return {
        "trials": lt["trials"],
        "real_net_return_pct": lt["real_net_return_pct"],
        "real_profit_factor": lt["real_profit_factor"],
        "random_median_net_return_pct": lt["random_median_net_return_pct"],
        "random_median_profit_factor": lt["random_median_profit_factor"],
        "share_match_or_beat_net": lt["share_match_or_beat_net"],
        "share_match_or_beat_pf": lt["share_match_or_beat_pf"],
        "rank_net": lt["rank_net"],
        "rank_pf": lt["rank_pf"],
        "verdict": lt["verdict"],
    }


def _mt_block(group, tried, luck, extra_note=None):
    raw = max(float(luck["share_match_or_beat_net"]),
              float(luck["share_match_or_beat_pf"]))
    adj = adjust_bonferroni(raw, tried)
    pct = 100.0 * adj
    line = ("tried %d settings in this family, chance-adjusted chance this is luck is %.1f%%" %
            (tried, pct))
    note = "Bonferroni: %.1f%% raw x %d, capped at 100%%" % (100.0 * raw, tried)
    if extra_note:
        note += "; " + extra_note
    return {
        "family": group, "tried_settings_in_family": tried,
        "raw_chance_luck": round(raw, 6),
        "raw_chance_definition": "larger of luck-test share matching/beating net return and profit factor",
        "correction": "bonferroni",
        "adjusted_chance_luck": round(adj, 6),
        "adjusted_chance_luck_pct": round(pct, 2),
        "line": line,
        "detail": note,
        "fdr_bh_adjusted_chance_luck": None,
    }


def _is_luck_suspect(lt):
    return (lt.get("verdict") in ("luck-suspect", "REJECTED_LUCK")
            or lt.get("status") == "REJECTED_LUCK"
            or lt.get("luck_verdict") == "luck-suspect")


def _looks_luck_brief(lt):
    out = _luck_brief(lt)
    out["status"] = "REJECTED_LUCK" if _is_luck_suspect(lt) else "PASS"
    out["luck_verdict"] = "luck-suspect" if _is_luck_suspect(lt) else "holds vs random"
    if lt.get("resolution"):
        out["resolution"] = lt["resolution"]
    return out


def _forward_for_ledger(e, lt):
    fwd = edge_hunt.forward_metrics_for_setting(
        e.get("family"), e.get("settings") or {}, cache=None)
    return gate_v2.evaluate_forward(fwd, lt)


def _forward_for_rejudge(lt):
    fwd = edge_hunt.forward_metrics_for_setting(
        "pinbar_level_daily", {"profile": "crypto-pinbar"}, cache=None)
    return gate_v2.evaluate_forward(fwd, lt)


def _forward_pending(group, lt):
    return gate_v2.evaluate_forward(edge_hunt._false_start_metrics(), lt)


def _rejection_block(lt):
    return {
        "status": gate_v2.REJECTED_LUCK_LABEL,
        "reason": "luck-suspect: more than 5% of random trials matched or beat the real result",
        "real_net_return_pct": lt.get("real_net_return_pct"),
        "real_profit_factor": lt.get("real_profit_factor"),
        "random_median_net_return_pct": lt.get("random_median_net_return_pct"),
        "random_median_profit_factor": lt.get("random_median_profit_factor"),
        "share_match_or_beat_net": lt.get("share_match_or_beat_net"),
        "share_match_or_beat_pf": lt.get("share_match_or_beat_pf"),
        "resolution": lt.get("resolution"),
    }


def _status_fields(lt, ft):
    suspect = _is_luck_suspect(lt)
    out = {
        "status": gate_v2.REJECTED_LUCK_LABEL if suspect else "PASS",
        "promotion": gate_v2.REJECTED_LUCK_LABEL if suspect else ft["label"],
        "eligible_for_promotion": not suspect,
        "luck_test": _looks_luck_brief(lt),
        "forward_test": ft,
    }
    if suspect:
        out["rejection"] = _rejection_block(lt)
    return out


def build(luck_path=LUCK_PATH, ledger_path=LEDGER_PATH, grid_path=GRID_PATH,
          rejudge_path=REJUDGE_PATH, research_dir=RESEARCH_DIR):
    counts = family_counts(ledger_path, grid_path, rejudge_path, research_dir)
    tried_by_family = {r["family"]: r["tried"] for r in counts["families"]}
    luck_doc = json.load(open(luck_path, encoding="utf-8"))
    luck_by_id = {r["id"]: r for r in luck_doc.get("results") or []}

    ledger = json.load(open(ledger_path, encoding="utf-8"))
    updates = []
    # Ledger rows that passed Gate V2 (accepted or already REJECTED_LUCK).
    for key, e in (ledger.get("tested") or {}).items():
        if e.get("verdict") not in ("PASS", gate_v2.REJECTED_LUCK_LABEL):
            continue
        fam = e.get("family")
        settings = e.get("settings") or {}
        if fam == "session_filtered_1h_entry":
            lid = "ledger_session_%s" % settings.get("session")
            group = fam
        elif fam == "volatility_scaled_breakout":
            lid = "ledger_vol_b%s_exit%s_%s" % (
                settings.get("breakout"), settings.get("exit_ma"), settings.get("sizing"))
            group = fam
        else:
            lid = None
            group = fam
        if lid not in luck_by_id:
            continue
        lt = luck_by_id[lid]
        tried = tried_by_family.get(group, 1)
        mt = _mt_block(group, tried, lt)
        ft = _forward_for_ledger(e, lt)
        fields = _status_fields(lt, ft)
        updates.append({
            "target": "ledger", "key": key, "id": lid, "group": group,
            "tried": tried, "luck_test": fields["luck_test"],
            "multiple_testing": mt, "forward_test": ft,
            "status": fields["status"], "promotion": fields["promotion"],
            "eligible_for_promotion": fields["eligible_for_promotion"],
            **({"rejection": fields["rejection"]} if "rejection" in fields else {}),
        })

    # Grid selected rows that passed sealed Gate V2 (accepted or rejected).
    grid = json.load(open(grid_path, encoding="utf-8"))
    grid_results = []
    for fam in ("volume_breakout", "pinbar"):
        for tf, obj in (grid.get("results", {}).get(fam) or {}).items():
            for idx, s in enumerate(obj.get("selected") or []):
                if not (s.get("gate_v2") or {}).get("passed"):
                    continue
                match = None
                for r in luck_doc.get("results") or []:
                    if (r.get("source") == "gate_v2_grid" and r.get("family") == fam
                            and r.get("timeframe") == tf and r.get("params") == s.get("params")):
                        match = r
                        break
                if not match:
                    continue
                group = _pass_family_group(fam, tf)
                tried = tried_by_family.get(group, 1)
                mt = _mt_block(group, tried, match)
                ft = _forward_pending(group, match)
                fields = _status_fields(match, ft)
                item = {
                    "target": "grid", "family": fam, "timeframe": tf, "index": idx,
                    "id": match["id"], "group": group, "tried": tried,
                    "luck_test": fields["luck_test"], "multiple_testing": mt,
                    "forward_test": ft, "status": fields["status"],
                    "promotion": fields["promotion"],
                    "eligible_for_promotion": fields["eligible_for_promotion"],
                    **({"rejection": fields["rejection"]} if "rejection" in fields else {}),
                }
                updates.append(item)
                grid_results.append(item)

    # Re-judge rows that passed sealed Gate V2.
    rej = json.load(open(rejudge_path, encoding="utf-8"))
    rej_items = []
    for cid, cand in (rej.get("candidates") or {}).items():
        if not ((cand.get("splits", {}).get("sealed", {}).get("gate_v2") or {}).get("passed")):
            continue
        lid = "rejudge_" + cid
        if lid not in luck_by_id:
            continue
        lt = luck_by_id[lid]
        if cid == "pinbar_1d":
            group = "pinbar_1d"
            ft = _forward_for_rejudge(lt)
            note = "Pinbar 1d family = 480 grid settings + 1 re-judge pinbar_1d candidate"
        elif cid.startswith("vol_breakout_"):
            group = "volume_breakout_%s" % cand.get("timeframe")
            ft = _forward_pending(group, lt)
            note = None
        else:
            group = "daily_20_10"
            ft = _forward_pending(group, lt)
            note = "daily_20_10 family = re-judge SMA and Donchian candidates (2)"
        tried = tried_by_family.get(group, 1)
        mt = _mt_block(group, tried, lt, note)
        fields = _status_fields(lt, ft)
        item = {
            "target": "rejudge", "key": cid, "id": lid,
            "group": group, "tried": tried, "luck_test": fields["luck_test"],
            "multiple_testing": mt, "forward_test": ft, "status": fields["status"],
            "promotion": fields["promotion"],
            "eligible_for_promotion": fields["eligible_for_promotion"],
            **({"rejection": fields["rejection"]} if "rejection" in fields else {}),
        }
        updates.append(item)
        rej_items.append(item)
    rej_item = rej_items[0] if rej_items else None

    # BH FDR across all pass-level raw chances (readout only; Bonferroni is the line).
    raws = [u["multiple_testing"]["raw_chance_luck"] for u in updates]
    bh = benjamini_hochberg(raws)
    for u, q in zip(updates, bh):
        u["multiple_testing"]["fdr_bh_adjusted_chance_luck"] = round(q, 6)

    valid = [u for u in updates if u["status"] == "PASS"]
    rejected = [u for u in updates if u["status"] == gate_v2.REJECTED_LUCK_LABEL]
    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": "Count all settings tried per family across Edge Hunt ledger, 3,840 grid, "
                  "20 re-judge candidates and genetic research loop variant counts. "
                  "Adjust each pass with Bonferroni: adjusted = min(1, raw_chance x tried), "
                  "where raw_chance is the larger luck-test share matching/beating real net return or PF. "
                  "Luck-suspect rows get status REJECTED_LUCK, leave every passing list and cannot be promoted. "
                  "BH FDR is included as a readout only.",
        "correction": "bonferroni",
        "counts": counts,
        "passes": valid,
        "rejected_luck": rejected,
        "grid_passes": [u for u in grid_results if u["status"] == "PASS"],
        "grid_rejected_luck": [u for u in grid_results if u["status"] == gate_v2.REJECTED_LUCK_LABEL],
        "rejudge_pass": next((u for u in rej_items if u["status"] == "PASS"), None),
        "rejudge_passes": [u for u in rej_items if u["status"] == "PASS"],
        "rejudge_rejected_luck": [u for u in rej_items if u["status"] == gate_v2.REJECTED_LUCK_LABEL],
        "_ledger": ledger,
        "_grid": grid,
        "_rejudge": rej,
        "_updates": updates,
    }


def _apply(report):
    ledger = report["_ledger"]
    updates = report["_updates"]
    for u in updates:
        f = {"luck_test": u["luck_test"], "multiple_testing": u["multiple_testing"],
             "forward_test": u["forward_test"], "promotion": u["promotion"],
             "status": u["status"], "eligible_for_promotion": u["eligible_for_promotion"]}
        if u.get("rejection"):
            f["rejection"] = u["rejection"]
        if u["target"] == "ledger":
            e = ledger["tested"][u["key"]]
            e.update(f)
            if u["status"] == gate_v2.REJECTED_LUCK_LABEL:
                e["verdict"] = gate_v2.REJECTED_LUCK_LABEL
            elif e.get("verdict") == gate_v2.REJECTED_LUCK_LABEL:
                e["verdict"] = "PASS"
        elif u["target"] == "rejudge":
            s = report["_rejudge"]["candidates"][u["key"]]["splits"]["sealed"]
            s.update(f)
            report["_rejudge"]["candidates"][u["key"]]["status"] = u["status"]
    ledger["multiple_testing_applied_at"] = report["generated_at"]
    ledger["forward_policy"] = {
        "start": gate_v2.FORWARD_START_ISO,
        "min_trades": gate_v2.FORWARD_MIN_TRADES,
        "pending_label": gate_v2.FORWARD_PENDING_LABEL,
        "promoted_label": gate_v2.FORWARD_PROMOTED_LABEL,
        "paper_live_results_count": True,
        "luck_test_required": True,
        "note": "A setting is only PROMOTED if it holds on the luck test and on the forward block; luck-suspect rows are REJECTED_LUCK.",
    }
    # Rebuild latest pass list from ledger; rejected rows leave every passing list.
    ledger_passes = [e for e in (ledger.get("tested") or {}).values()
                     if e.get("verdict") == "PASS"
                     and e.get("status") != gate_v2.REJECTED_LUCK_LABEL
                     and e.get("promotion") != gate_v2.REJECTED_LUCK_LABEL]
    ledger_passes.sort(key=lambda x: (str(x.get("date") or ""), str(x.get("family")), str(x.get("setting_key"))))
    compact_passes = [edge_hunt._compact_pass(e) for e in ledger_passes]
    rejected_entries = [e for e in (ledger.get("tested") or {}).values()
                        if e.get("verdict") == gate_v2.REJECTED_LUCK_LABEL]
    rejected_compact = []
    for e in rejected_entries:
        rejected_compact.append({
            "family": e.get("family"), "family_label": e.get("family_label"),
            "settings": e.get("settings") or {}, "setting_key": e.get("setting_key"),
            "status": gate_v2.REJECTED_LUCK_LABEL, "verdict": e.get("verdict"),
            "luck_test": e.get("luck_test"), "rejection": e.get("rejection"),
            "promotion": e.get("promotion"),
        })
    try:
        reg = edge_hunt.load_registry()
        repl = edge_hunt.needs_replacement_families(reg)
    except Exception:
        repl = []
    for path in (LATEST_PATH, PAGE_LATEST_PATH):
        if not os.path.exists(path):
            continue
        latest = json.load(open(path, encoding="utf-8"))
        latest["passes"] = compact_passes
        latest["pass_count"] = len(compact_passes)
        latest["rejected_luck"] = rejected_compact
        latest["rejected_luck_count"] = len(rejected_compact)
        latest["families_needing_replacement"] = repl
        latest["families_needing_replacement_count"] = len(repl)
        latest["forward_policy"] = ledger["forward_policy"]
        latest["multiple_testing_report"] = "data/multiple_testing_20270102.json"
        latest["luck_test_report"] = "data/luck_test_20270102.json"
        latest["luck_test_doc"] = "docs/LUCK_TEST.md"
        _write_json(path, latest)

    # Grid selected rows: add status/rejection fields; keep sealed Gate V2 history.
    for u in updates:
        if u["target"] != "grid":
            continue
        obj = report["_grid"]["results"][u["family"]][u["timeframe"]]
        s = obj["selected"][u["index"]]
        for k in ("luck_test", "multiple_testing", "forward_test", "promotion",
                  "status", "eligible_for_promotion"):
            s[k] = u[k]
        s["luck_verdict"] = u["luck_test"]["luck_verdict"]
        if u.get("rejection"):
            s["rejection"] = u["rejection"]
    for fam in ("volume_breakout", "pinbar"):
        for tf, obj in (report["_grid"]["results"].get(fam) or {}).items():
            passed = [s for s in (obj.get("selected") or [])
                      if (s.get("gate_v2") or {}).get("passed")]
            obj["passing_selected"] = [s for s in passed if s.get("status") == "PASS"]
            obj["rejected_luck_selected"] = [s for s in passed if s.get("status") == gate_v2.REJECTED_LUCK_LABEL]
    report["_grid"]["multiple_testing"] = {
        "report": "data/multiple_testing_20270102.json",
        "luck_test_report": "data/luck_test_20270102.json",
        "rejected_luck_status": gate_v2.REJECTED_LUCK_LABEL,
    }
    # Keep all 10 selected rows in JSON history, but expose valid/rejected lists.
    all_sel = []
    for fam in ("volume_breakout", "pinbar"):
        for tf, obj in (report["_grid"]["results"].get(fam) or {}).items():
            for s in obj.get("selected") or []:
                if (s.get("gate_v2") or {}).get("passed"):
                    all_sel.append({
                        "family": fam, "timeframe": tf, "params": s.get("params"),
                        "status": s.get("status"),
                        "promotion": s.get("promotion"),
                    })
    report["_grid"]["passing_selected"] = [x for x in all_sel if x.get("status") == "PASS"]
    report["_grid"]["rejected_luck_selected"] = [x for x in all_sel if x.get("status") == gate_v2.REJECTED_LUCK_LABEL]
    _write_json(GRID_PATH, report["_grid"], indent=1)
    _write_json(REJUDGE_PATH, report["_rejudge"], indent=1)
    _write_json(LEDGER_PATH, ledger)

    clean = {k: v for k, v in report.items() if not k.startswith("_")}
    _write_json(OUT_PATH, clean)
    return clean


def _write_json(path, data, indent=2):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=indent, sort_keys=False)
        fh.write("\n")
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--out", default=OUT_PATH)
    args = ap.parse_args(argv)
    report = build()
    clean = _apply(report) if args.apply else {
        k: v for k, v in report.items() if not k.startswith("_")}
    if not args.apply:
        _write_json(args.out, clean)
    print("Families tried: %d; settings tried: %d" % (
        len(clean["counts"]["families"]), clean["counts"]["total"]))
    for u in clean["passes"]:
        print(u["id"], "|", u["multiple_testing"]["line"], "|", u["promotion"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
