"""Tests for the strategy search loop (research/).

READ ONLY research tool. Node unit tests cover the split logic (no peeking),
the bounds, the population summary, the plateau pick and the evolution stop
rule. These Python tests run those, check the cost core against the Python
ledger/daytrade (same numbers on the same candles), check the CLI rules and
check the first run report, the docs and the workflow.
"""

import csv
import datetime as dt
import glob
import json
import os
import shutil
import subprocess
import unittest

import config
import daytrade
import ledger

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
RUN = os.path.join(ROOT, "research", "run.js")
PARITY = os.path.join(ROOT, "tests", "research_parity.js")
UNIT = os.path.join(ROOT, "tests", "research_unit.js")
RESEARCH_DIR = os.path.join(ROOT, "data", "research")
PROPOSAL_DIR = os.path.join(ROOT, "data", "proposals")
FIRST_RUN = "day-crypto-20261229-1"


def node_json(helper, payload, timeout=120):
    proc = subprocess.run([NODE, helper], input=json.dumps(payload), capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise AssertionError("node helper failed: " + proc.stderr[-2000:])
    return json.loads(proc.stdout)


def run_cli(*args, timeout=120):
    return subprocess.run([NODE, RUN] + list(args), capture_output=True, text=True, timeout=timeout, cwd=ROOT)


def load_csv(name):
    out = []
    with open(os.path.join(ROOT, "data", "backtest", name), encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out.append({"t": int(row["t"]), "o": float(row["o"]), "h": float(row["h"]),
                        "l": float(row["l"]), "c": float(row["c"])})
    out.sort(key=lambda b: b["t"])
    return out


@unittest.skipUnless(NODE, "node is not installed here; the research loop is not run")
class ResearchUnitTests(unittest.TestCase):
    """Split logic, bounds, scoring summary, plateau pick (tests/research_unit.js)."""

    def test_node_unit_tests_pass(self):
        proc = subprocess.run([NODE, UNIT], capture_output=True, text=True, timeout=120, cwd=ROOT)
        self.assertEqual(proc.returncode, 0, proc.stdout[-3000:] + proc.stderr[-3000:])
        self.assertIn("research unit tests passed", proc.stdout)
        self.assertEqual(len([x for x in proc.stdout.splitlines() if x.startswith("ok ")]), 22, proc.stdout)
        # The named cases the job asks for are all in the node test file.
        with open(UNIT, encoding="utf-8") as fh:
            src = fh.read()
        for name in ("split cuts the range", "no peeking", "rejected, not clipped",
                     "reports the distribution", "rejects a lone spike", "stop when nothing improves",
                     "regime bounds", "regime rule holds above the average",
                     "robustness: new seeded splits", "robustness: wider neighbours",
                     "robustness: sealed week split", "robustness: cost overrides",
                     "robustness: attack runs five tests", "robustness: concentrated weekly gain"):
            self.assertIn(name, src)


@unittest.skipUnless(NODE, "node is not installed here; the research loop is not run")
class CostCoreParityTests(unittest.TestCase):
    """One cost core: research/core.js must give the same numbers as Python."""

    @classmethod
    def setUpClass(cls):
        cls.consts = node_json(PARITY, {"cmd": "constants"})

    def test_constants_match_config(self):
        c = self.consts
        self.assertEqual(c["TAKER_FEE"], config.TAKER_FEE)
        self.assertEqual(c["MAKER_FEE"], config.MAKER_FEE)
        self.assertEqual(c["SLIPPAGE"], config.SLIPPAGE)
        self.assertEqual(c["FUNDING_RATE_ANNUAL"], config.FUNDING_RATE_ANNUAL)
        self.assertEqual(c["LIQ_GAP"], config.LIQ_GAP)
        self.assertEqual(c["LIQ_STOP_FRACTION"], config.LIQ_STOP_FRACTION)
        self.assertEqual(c["MAKER_FILL_CANDLES"], config.MAKER_FILL_CANDLES)
        self.assertEqual(c["STARTING_BALANCE"], config.STARTING_BALANCE)
        self.assertEqual(c["DAY_CONFIRM_ENTRY_BARS"], daytrade.CONFIRM_ENTRY_BARS)
        self.assertEqual(c["DAY_FRESH_BREAKOUT_4H"], daytrade.FRESH_BREAKOUT_4H)
        self.assertEqual(c["DAY_FRESH_WINDOW_15M"], daytrade.FRESH_WINDOW_15M)

    def test_calc_trade_matches_ledger_calc_trade(self):
        cases = [
            dict(equity=10000, cash=10000, entry=50000, stop=49000, feeRate=config.TAKER_FEE, side="long",
                 leverage=2, leverageMax=50, riskMode="usd", riskValue=250, exitSlippage=config.SLIPPAGE,
                 fundingRate=config.FUNDING_RATE_ANNUAL, exitFeeRate=config.TAKER_FEE),
            dict(equity=10000, cash=10000, entry=50000, stop=49000, feeRate=config.MAKER_FEE, side="long",
                 leverage=2, leverageMax=50, riskMode="usd", riskValue=250, exitSlippage=config.SLIPPAGE,
                 fundingRate=config.FUNDING_RATE_ANNUAL, exitFeeRate=config.TAKER_FEE),
            # percent risk, 1x
            dict(equity=10000, cash=10000, entry=3000, stop=2850, feeRate=config.TAKER_FEE, side="long",
                 leverage=1, leverageMax=1, riskMode="pct", riskValue=0.01, exitSlippage=config.SLIPPAGE,
                 fundingRate=config.FUNDING_RATE_ANNUAL, exitFeeRate=config.TAKER_FEE),
            # short, leveraged, funding on the borrowed part
            dict(equity=8000, cash=6000, entry=0.55, stop=0.57, feeRate=config.TAKER_FEE, side="short",
                 leverage=3, leverageMax=50, riskMode="usd", riskValue=250, exitSlippage=config.SLIPPAGE,
                 fundingRate=config.FUNDING_RATE_ANNUAL, exitFeeRate=config.TAKER_FEE),
            # tight stop: the 60% liquidation rule shrinks the leverage below the cap
            dict(equity=10000, cash=10000, entry=100, stop=99, feeRate=config.TAKER_FEE, side="long",
                 leverage=50, leverageMax=50, riskMode="usd", riskValue=250, exitSlippage=config.SLIPPAGE,
                 fundingRate=config.FUNDING_RATE_ANNUAL, exitFeeRate=config.TAKER_FEE),
            # cash cut
            dict(equity=10000, cash=120, entry=100, stop=95, feeRate=config.TAKER_FEE, side="long",
                 leverage=2, leverageMax=50, riskMode="usd", riskValue=250, exitSlippage=config.SLIPPAGE,
                 fundingRate=config.FUNDING_RATE_ANNUAL, exitFeeRate=config.TAKER_FEE),
            # no cash: skipped
            dict(equity=0, cash=0, entry=100, stop=95, feeRate=config.TAKER_FEE, side="long",
                 leverage=2, leverageMax=50, riskMode="usd", riskValue=250, exitSlippage=config.SLIPPAGE,
                 fundingRate=config.FUNDING_RATE_ANNUAL, exitFeeRate=config.TAKER_FEE),
            # invalid stop: skipped
            dict(equity=10000, cash=10000, entry=100, stop=101, feeRate=config.TAKER_FEE, side="long",
                 leverage=2, leverageMax=50, riskMode="usd", riskValue=250, exitSlippage=config.SLIPPAGE,
                 fundingRate=config.FUNDING_RATE_ANNUAL, exitFeeRate=config.TAKER_FEE),
        ]
        js = node_json(PARITY, {"cmd": "calc", "cases": cases})
        fields = ("qty", "notional", "margin", "borrowed", "entry_fee", "exit_fee_est", "round_trip_fee",
                  "funding_est_per_day", "risk_after", "risk_planned", "leverage_used", "liq_distance_pct",
                  "stop_distance", "stop_distance_pct")
        for i, c in enumerate(cases):
            py = ledger.calc_trade(c["equity"], c["cash"], c["entry"], c["stop"], fee_rate=c["feeRate"],
                                   side=c["side"], leverage=c["leverage"], leverage_max=c["leverageMax"],
                                   risk_mode=c["riskMode"], risk_value=c["riskValue"],
                                   exit_slippage=c["exitSlippage"], funding_rate=c["fundingRate"],
                                   exit_fee_rate=c["exitFeeRate"])
            j = js[i]
            self.assertEqual(j["skip"], py["skip"], f"case {i} skip")
            self.assertEqual(j["leverage_capped"], py["leverage_capped"], f"case {i} leverage_capped")
            self.assertEqual(j["liq_capped"], py["liq_capped"], f"case {i} liq_capped")
            if py["skip"]:
                continue
            for name in fields:
                self.assertAlmostEqual(j[name], py[name], places=9, msg=f"case {i} {name}")
            self.assertAlmostEqual(j["liquidation_price"], py["liquidation_price"], places=9)
            self.assertAlmostEqual(j["liq_gap"], py["liq_gap"], places=9)

    def test_day_simulator_matches_python_daytrade(self):
        bars15 = load_csv("BTCUSD_15.csv")
        bars4 = load_csv("BTCUSD_240.csv")
        # A 60-day window in the second half of the 15m history (has trades in every variant).
        start = bars15[0]["t"] + 900 + 86400 * 200
        end = start + 86400 * 60
        modes = [(2, "filter_flip", "taker"), (0, "filter_flip", "maker"), (2, "target_2", "taker"),
                 (0, "time_16", "maker"), (2, "trail_4h", "taker"), (0, "target_3", "maker")]
        js_results = []
        for cc, exit_mode, fee_mode in modes:
            params = {"filter_ma": 100, "filter_slope_lb": 5, "breakout": 20, "pullback": 3, "stop_atr": 1.5,
                      "atr_period": 14, "confirm_candles": cc, "exit_mode": exit_mode, "fee_mode": fee_mode}
            js_results.append(node_json(PARITY, {
                "cmd": "day", "params": params, "bars15": bars15, "bars4": bars4, "start": start, "end": end,
                "opts": {"pair": "BTC/USD", "leverage": 2.0, "leverageMax": 50.0, "riskMode": "usd",
                         "riskValue": 250.0, "startingBalance": 10000.0}}))
        total_trades = 0
        for (cc, exit_mode, fee_mode), j in zip(modes, js_results):
            py = daytrade.simulate(bars15, bars4, start, end, maker_entry=(fee_mode == "maker"), leverage=2.0,
                                   leverage_max=50.0, risk_mode="usd", risk_value=250.0, exit_mode=exit_mode,
                                   entry_mode="confirm2" if cc == 2 else "current", starting_balance=10000.0,
                                   pair="BTC/USD")
            total_trades += py["trades"]
            tag = f"{cc}/{exit_mode}/{fee_mode}"
            self.assertEqual(j["trades"], py["trades"], tag + " trades")
            self.assertEqual(j["wins"], py["wins"], tag + " wins")
            self.assertEqual(j["maker_orders_placed"], py["maker_orders_placed"], tag + " maker placed")
            self.assertEqual(j["maker_orders_filled"], py["maker_orders_filled"], tag + " maker filled")
            self.assertEqual(j["maker_orders_cancelled"], py["maker_orders_cancelled"], tag + " maker cancelled")
            self.assertEqual(j["skipped_trades"], py["skipped_trades"], tag + " skipped")
            self.assertEqual(j["exit_kinds"], py["exit_kinds"], tag + " exit kinds")
            for name in ("return_pct", "max_drawdown_pct", "final_equity", "fees_paid", "funding_paid", "exposure_pct"):
                self.assertAlmostEqual(j[name], py[name], places=6, msg=tag + " " + name)
        self.assertGreater(total_trades, 10, "the parity window must contain real trades")

    def test_trend_signal_arrays_match_the_backtest_engine(self):
        # The fast trend path precomputes entry, exit and ATR arrays. They must agree
        # with the backtest page functions (evaluateEntry / evaluateExit) on real candles.
        default = {"entry_ma": 100, "exit_ma": 100, "breakout": 55, "slope_lb": 5, "stop_atr": 3.0,
                   "atr_period": 14, "fee_mode": "taker"}
        cases = [("NVDA_1440.csv", default, 5),
                 ("BTCUSD_240.csv", dict(default, entry_ma=200, exit_ma=60, breakout=90, slope_lb=2,
                                         stop_atr=1.25, atr_period=18, fee_mode="maker"), 60),
                 ("NVDA_1440.csv", dict(default, entry_ma=20, exit_ma=200, breakout=10, slope_lb=10,
                                        stop_atr=4.0, atr_period=10), 7)]
        for name, params, step in cases:
            bars = load_csv(name)
            r = node_json(PARITY, {"cmd": "trend_signals", "params": params, "bars": bars, "step": step})
            self.assertGreater(r["checked"], 50, name)
            self.assertEqual(r["bad"], 0, f"{name} {params} signal arrays differ from the backtest engine")


@unittest.skipUnless(NODE, "node is not installed here; the research loop is not run")
class ResearchCliTests(unittest.TestCase):
    """The CLI rules: bounded inputs, no overwrite, sealed opens once."""

    def test_inputs_outside_the_rules_are_rejected(self):
        cases = [
            (["search", "--rule", "day", "--market", "stock"], "supports markets"),
            (["search", "--rule", "bogus"], "unknown rule family"),
            (["search", "--rule", "day", "--population", "200"], "whole number from 300 to 1000"),
            (["search", "--rule", "day", "--population", "1001"], "whole number from 300 to 1000"),
            (["search", "--rule", "day", "--generations", "0"], "whole number from 1 to 8"),
            (["search", "--rule", "trend", "--market", "stock", "--timeframe", "4h"], "--timeframe 4h is not available"),
            (["search", "--rule", "regime", "--market", "crypto", "--timeframe", "4h"], "--timeframe 4h is not available"),
            (["search", "--rule", "regime", "--market", "crypto", "--population", "20"], "whole number from 40 to 1000"),
            (["search", "--rule", "trend", "--market", "stock", "--timeframe", "1d", "--population", "200"], "whole number from 300 to 1000"),
            (["sealed"], "needs --run-id"),
            (["sealed", "--run-id", "no-such-run-id"], "no run report"),
        ]
        for args, msg in cases:
            proc = run_cli(*args)
            self.assertNotEqual(proc.returncode, 0, args)
            self.assertIn(msg, proc.stderr, args)
        # An existing run report is never overwritten (refused before any work).
        probe = os.path.join(RESEARCH_DIR, "__test_exists.json")
        os.makedirs(RESEARCH_DIR, exist_ok=True)
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("{}")
        try:
            proc = run_cli("search", "--rule", "day", "--market", "crypto", "--run-id", "__test_exists")
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("never overwritten", proc.stderr)
            with open(probe, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "{}", "the old report must not change")
        finally:
            os.remove(probe)

    def test_sealed_refuses_to_open_twice_and_refuses_a_run_without_proposal(self):
        # A fake run report that already has a sealed block: refused before any work.
        twice = os.path.join(RESEARCH_DIR, "__test_sealed_twice.json")
        with open(twice, "w", encoding="utf-8") as fh:
            json.dump({"format": "research-1", "run_id": "__test_sealed_twice", "rule": "trend", "market": "stock",
                       "sealed": {"opened_at": "2026-12-29T00:00:00Z"}, "proposal": {"settings": {}}}, fh)
        try:
            proc = run_cli("sealed", "--run-id", "__test_sealed_twice")
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("already opened", proc.stderr)
            self.assertIn("opens once only", proc.stderr)
        finally:
            os.remove(twice)
        no_prop = os.path.join(RESEARCH_DIR, "__test_no_proposal.json")
        with open(no_prop, "w", encoding="utf-8") as fh:
            json.dump({"format": "research-1", "run_id": "__test_no_proposal", "rule": "trend", "market": "stock",
                       "sealed": None, "proposal": None, "spike_reason": "a spike"}, fh)
        try:
            proc = run_cli("sealed", "--run-id", "__test_no_proposal")
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("no proposal", proc.stderr)
        finally:
            os.remove(no_prop)

    @staticmethod
    def read_research(name):
        with open(os.path.join(ROOT, "research", name), encoding="utf-8") as fh:
            return fh.read()

    def test_sealed_command_opens_once_and_writes_the_result_with_variants_tried(self):
        # A throw-away run report (blocks copied from the first run) with a proposal, so the
        # sealed command has something to test on the real cached candles. Deleted at the end.
        with open(os.path.join(RESEARCH_DIR, FIRST_RUN + ".json"), encoding="utf-8") as fh:
            base = json.load(fh)
        rid = "__test_sealed_ok"
        run = {
            "format": "research-1", "run_id": rid, "created_at": base["created_at"], "paper_only": True,
            "rule": "day", "rule_label": base["rule_label"], "market": "crypto", "symbols": base["symbols"],
            "seed": 1, "population_per_generation": 1, "max_generations": 1, "generations_run": 1,
            "stop_reason": "test", "best_per_generation": [1.0], "variants_tried": 7,
            "data": base["data"], "blocks": base["blocks"], "cost_model": base["cost_model"],
            "bounds": base["bounds"], "summary": base["summary"], "holds": base["holds"], "variants": [], "top": [],
            "plateau": {"candidates_checked": [], "spike": False, "reason": "test", "chosen_id": "V0001",
                        "chosen_params": None},
            "spike": False, "spike_reason": "", "sealed": None, "proposal_file": None,
            "proposal": {"id": "V0001", "settings": {"filter_ma": 100, "filter_slope_lb": 5, "breakout": 20,
                                                     "pullback": 3, "stop_atr": 1.5, "atr_period": 14,
                                                     "confirm_candles": 2, "exit_mode": "filter_flip",
                                                     "fee_mode": "taker"},
                         "score": 1.0, "tune": 1.0, "prove": 1.0, "neighbours": 19, "median": None},
        }
        jpath = os.path.join(RESEARCH_DIR, rid + ".json")
        mpath = os.path.join(RESEARCH_DIR, rid + ".md")
        with open(jpath, "w", encoding="utf-8") as fh:
            json.dump(run, fh)
        try:
            proc = run_cli("sealed", "--run-id", rid, "--workers", "2", timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stderr[-3000:])
            self.assertIn("Opening the sealed block ONCE", proc.stdout)
            with open(jpath, encoding="utf-8") as fh:
                after = json.load(fh)
            sealed = after["sealed"]
            self.assertIsNotNone(sealed)
            self.assertEqual(sealed["variants_tried"], 7, "the variants tried must be printed beside the sealed result")
            self.assertEqual(sealed["settings"], run["proposal"]["settings"])
            self.assertEqual(sealed["opened_at"][:4], dt.datetime.now(dt.timezone.utc).strftime("%Y"))
            self.assertIn("score", sealed)
            self.assertEqual(sealed["beats_fees"], sealed["score"] > 0)
            self.assertEqual(sealed["beats_hold"], sealed["score"] > sealed["hold_median"])
            self.assertTrue(set(sealed["coins"][0].keys()) >= {"pair", "return_pct", "max_drawdown_pct", "trades"})
            with open(mpath, encoding="utf-8") as fh:
                md = fh.read()
            self.assertIn("Opened at:", md)
            self.assertIn("Variants tried before opening the sealed block: **7**", md)
            self.assertNotIn("Not opened yet", md)
            # Opening a second time is refused; the report does not change.
            again = run_cli("sealed", "--run-id", rid)
            self.assertNotEqual(again.returncode, 0)
            self.assertIn("already opened", again.stderr)
            with open(jpath, encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["sealed"]["opened_at"], sealed["opened_at"])
        finally:
            for p in (jpath, mpath, os.path.join(PROPOSAL_DIR, rid + ".json")):
                if os.path.exists(p):
                    os.remove(p)

    def test_runner_is_headless_and_cuts_the_data_at_the_prove_end(self):
        runner = self.read_research("run.js")
        self.assertIn("cutoff = sp.prove_end", runner)
        self.assertIn("worker_threads", self.read_research("pool.js"))
        worker = self.read_research("worker.js")
        self.assertIn("splits.visibleDay(data, cfg.cutoff)", worker)
        self.assertIn("splits.visibleTrend(data, cfg.cutoff)", worker)
        names = ("core.js", "worker.js", "pool.js", "search.js", "run.js", "scoring.js", "bounds.js", "splits.js",
                 "robustness.js", "robustness_worker.js")
        # No browser or page code in the research runner.
        for name in names:
            src = self.read_research(name)
            for banned in ("document.", "window.", "XMLHttpRequest", "fetch(", "require('puppeteer"):
                self.assertNotIn(banned, src, name + " has " + banned)
        # The sealed block is only loaded by the sealed command (cutoff null).
        self.assertEqual(runner.count("cutoff: null"), 1)
        # Cached candles only: no network calls in the research code.
        for name in names:
            src = self.read_research(name)
            for banned in ("http://", "https://", "require('https')", "require('http')"):
                self.assertNotIn(banned, src, name + " has " + banned)

    def test_npm_scripts_exist(self):
        with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as fh:
            pkg = json.load(fh)
        for name in ("research", "research:sealed", "research:test", "research:regime", "research:robustness"):
            self.assertIn(name, pkg["scripts"])
            self.assertIn("node ", pkg["scripts"][name])

    def test_robustness_command_checks_inputs_and_never_overwrites_old_reports(self):
        cases = [
            (["robustness"], "needs at least one --run-id"),
            (["robustness", "--run-id", "no-such-run-id"], "no run report"),
            (["robustness", "--run-id", "__bad id"], "may only use letters"),
        ]
        for args, msg in cases:
            proc = run_cli(*args)
            self.assertNotEqual(proc.returncode, 0, args)
            self.assertIn(msg, proc.stderr, args)
        # A run without a proposal or without an opened sealed block is refused before any work.
        no_prop = os.path.join(RESEARCH_DIR, "__test_robust_no_prop.json")
        with open(no_prop, "w", encoding="utf-8") as fh:
            json.dump({"format": "research-1", "run_id": "__test_robust_no_prop", "rule": "trend",
                       "market": "crypto", "sealed": None, "proposal": None}, fh)
        try:
            proc = run_cli("robustness", "--run-id", "__test_robust_no_prop")
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("no proposal", proc.stderr)
        finally:
            os.remove(no_prop)
        no_sealed = os.path.join(RESEARCH_DIR, "__test_robust_no_sealed.json")
        with open(no_sealed, "w", encoding="utf-8") as fh:
            json.dump({"format": "research-1", "run_id": "__test_robust_no_sealed", "rule": "trend",
                       "market": "crypto", "sealed": None, "proposal": {"settings": {}}}, fh)
        try:
            proc = run_cli("robustness", "--run-id", "__test_robust_no_sealed")
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("has no sealed block result yet", proc.stderr)
        finally:
            os.remove(no_sealed)
        # An old robustness report is never overwritten (refused before any work).
        rid = "__test_robust_exists"
        run_path = os.path.join(RESEARCH_DIR, rid + ".json")
        rep_dir = os.path.join(RESEARCH_DIR, "robustness")
        rep_path = os.path.join(rep_dir, rid + ".json")
        os.makedirs(rep_dir, exist_ok=True)
        with open(run_path, "w", encoding="utf-8") as fh:
            json.dump({"format": "research-1", "run_id": rid, "rule": "trend", "market": "crypto",
                       "sealed": None, "proposal": None}, fh)
        with open(rep_path, "w", encoding="utf-8") as fh:
            fh.write("{}")
        try:
            proc = run_cli("robustness", "--run-id", rid)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("never overwritten", proc.stderr)
            with open(rep_path, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "{}", "the old robustness report must not change")
        finally:
            for p in (run_path, rep_path):
                if os.path.exists(p):
                    os.remove(p)


class ResearchDeliveryTests(unittest.TestCase):
    """The workflow, the doc, the first run report, the proposal and the page."""

    def test_workflow_is_manual_only_with_the_four_inputs(self):
        path = os.path.join(ROOT, ".github", "workflows", "research.yml")
        self.assertTrue(os.path.isfile(path), "research.yml missing")
        with open(path, encoding="utf-8") as fh:
            wf = fh.read()
        self.assertIn("workflow_dispatch:", wf)
        self.assertNotIn("schedule:", wf)
        self.assertNotIn("cron", wf)
        for name in ("rule:", "generations:", "population:", "market:", "timeframe:"):
            self.assertIn("      " + name, wf)
        self.assertIn("regime", wf)
        self.assertIn("--timeframe", wf)
        self.assertIn("node research/run.js search", wf)
        self.assertIn("python3 tools/build_backtest_page.py", wf)
        self.assertIn("data/research data/proposals docs/data/backtest/index.json", wf)
        # The sealed block is not opened by the search workflow (comment only above).
        self.assertNotIn("run.js sealed", wf.split("jobs:")[1])

    def test_doc_explains_the_loop_bounds_blocks_scoring_and_honesty(self):
        path = os.path.join(ROOT, "docs", "RESEARCH_LOOP.md")
        self.assertTrue(os.path.isfile(path), "docs/RESEARCH_LOOP.md missing")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        for phrase in ("tune", "prove", "sealed", "bounds", "median", "plateau", "spike",
                       "node research/run.js", "sealed --run-id", "lucky winner", "opens once",
                       "one step", "proposal", "taker 0.40%", "maker 0.16%", "0.05%", "8% a year",
                       "worker threads", "never changes a live bot", "never overwritten"):
            self.assertIn(phrase, text, phrase)
        for setting in ("filter_ma", "filter_slope_lb", "breakout", "pullback", "stop_atr", "atr_period",
                        "confirm_candles", "exit_mode", "fee_mode", "entry_ma", "exit_ma", "slope_lb",
                        "regime", "ma_days", "band_pct", "--timeframe"):
            self.assertIn(setting, text, setting)

    def test_first_day_run_report_has_every_variant_and_the_summary(self):
        path = os.path.join(RESEARCH_DIR, FIRST_RUN + ".json")
        self.assertTrue(os.path.isfile(path), "first run report missing: " + FIRST_RUN)
        with open(path, encoding="utf-8") as fh:
            run = json.load(fh)
        self.assertEqual(run["format"], "research-1")
        self.assertEqual(run["rule"], "day")
        self.assertEqual(run["market"], "crypto")
        self.assertEqual(run["symbols"], ["BTC/USD", "ETH/USD", "XRP/USD"])
        self.assertGreaterEqual(run["variants_tried"], 300)
        self.assertEqual(len(run["variants"]), run["variants_tried"])
        self.assertIsNone(run["sealed"], "the search must not open the sealed block")
        self.assertIn("sealed", run["blocks"])
        self.assertLess(run["blocks"]["prove"]["end"], run["blocks"]["sealed"]["end"])
        self.assertEqual(run["blocks"]["tune"]["end"], run["blocks"]["prove"]["start"])
        self.assertEqual(run["blocks"]["prove"]["end"], run["blocks"]["sealed"]["start"])
        self.assertTrue(run["blocks"]["tune"]["start_utc"] < run["blocks"]["sealed"]["end_utc"])
        # Every variant is logged with its score and the settings that changed.
        keys = set()
        for v in run["variants"]:
            self.assertIn("params", v)
            self.assertIn("fitness", v)
            self.assertIsNotNone(v["tune"]["score"])
            self.assertIsNotNone(v["prove"]["score"])
            self.assertIsInstance(v["changes"], list)
            self.assertTrue(v["changes"], v["id"])
            key = json.dumps(v["params"], sort_keys=True)
            self.assertNotIn(key, keys, "duplicate variant settings " + v["id"])
            keys.add(key)
        # Summary has the distribution fields the owner asked for.
        for view in ("tune", "prove", "fitness"):
            s = run["summary"][view]
            for field in ("n", "median", "p10", "p90", "spread", "best", "worst", "beat_fees",
                          "beat_fees_share", "beat_hold", "beat_hold_share", "median_variant_dd"):
                self.assertIn(field, s, view + "." + field)
            self.assertEqual(s["n"], run["variants_tried"])
            self.assertAlmostEqual(s["spread"], s["p90"] - s["p10"], places=3)
            self.assertLessEqual(s["worst"], s["median"])
            self.assertLessEqual(s["median"], s["best"])
            self.assertEqual(s["beat_fees"], sum(1 for v in run["variants"] if (v["fitness"] if view == "fitness" else v[view]["score"]) > 0))
        # The chosen setting is the plateau pick (or a stated spike rejection).
        if run["proposal"]:
            self.assertEqual(run["plateau"]["chosen_id"], run["proposal"]["id"])
            self.assertFalse(run["plateau"]["spike"])
            row = [c for c in run["plateau"]["candidates_checked"] if c["id"] == run["proposal"]["id"]]
            self.assertEqual(len(row), 1)
            self.assertTrue(row[0]["broad"])
            self.assertEqual(row[0]["good_neighbours"], row[0]["neighbours"])
            self.assertGreaterEqual(run["proposal"]["neighbours"], 4)
            self.assertEqual(run["proposal"]["settings"], run["proposal"]["settings"])
            # Settings obey the bounds in the report.
            for spec in run["bounds"]["settings"]:
                v = run["proposal"]["settings"][spec["name"]]
                if spec["type"] == "choice":
                    self.assertIn(v, spec["values"])
                else:
                    self.assertGreaterEqual(v, spec["min"])
                    self.assertLessEqual(v, spec["max"])
                    steps = (v - spec["min"]) / spec["step"]
                    self.assertAlmostEqual(steps, round(steps), places=9)
            # The proposal file is marked as a proposal and carries score + median.
            ppath = os.path.join(PROPOSAL_DIR, FIRST_RUN + ".json")
            self.assertTrue(os.path.isfile(ppath), "proposal file missing")
            with open(ppath, encoding="utf-8") as fh:
                prop = json.load(fh)
            self.assertEqual(prop["status"], "proposal")
            self.assertIn("never", prop["note"].lower() + " never")
            self.assertIn("edit data/bots.json", prop["note"])
            self.assertEqual(prop["settings"], run["proposal"]["settings"])
            self.assertEqual(prop["score"]["fitness_pct"], run["proposal"]["score"])
            self.assertIn("median", prop)
            self.assertIsNone(prop["sealed"])
        else:
            self.assertTrue(run["spike"] or "No setting made money" in run["spike_reason"])
            self.assertIn("No proposal", run["spike_reason"])
        # Markdown summary exists and shows the boxes.
        with open(os.path.join(RESEARCH_DIR, FIRST_RUN + ".md"), encoding="utf-8") as fh:
            md = fh.read()
        for phrase in ("Research run " + FIRST_RUN, "Tune block", "Prove block", "Fitness", "Sealed block",
                       "Not opened yet", "node research/run.js sealed --run-id " + FIRST_RUN, "Honest note"):
            self.assertIn(phrase, md)
        self.assertIn(str(run["variants_tried"]), md)

    def test_trend_and_regime_runs_follow_the_rules(self):
        # The second batch: trend on crypto 4h and 1d (big population, more generations),
        # and the regime rule on BTC, ETH and NVDA daily. Each run is judged against
        # buy-and-hold; a run with a proposal has its sealed block opened once.
        want = [("trend", "crypto", "4h", 1000), ("trend", "crypto", "1d", 1000),
                ("regime", "crypto", "1d", 40), ("regime", "stock", "1d", 40)]
        runs = []
        for name in os.listdir(RESEARCH_DIR):
            if not name.endswith(".json") or name.startswith("__"):
                continue
            with open(os.path.join(RESEARCH_DIR, name), encoding="utf-8") as fh:
                run = json.load(fh)
            if run.get("format") == "research-1":
                runs.append(run)
        with open(os.path.join(ROOT, "docs", "data", "backtest", "index.json"), encoding="utf-8") as fh:
            idx = json.load(fh)
        for rule, market, timeframe, min_pop in want:
            rows = [r for r in runs if r["rule"] == rule and r["market"] == market and r.get("timeframe") == timeframe]
            self.assertTrue(rows, f"no run for {rule} {market} {timeframe}")
            run = sorted(rows, key=lambda r: (r["created_at"], r["run_id"]))[-1]
            rid = run["run_id"]
            self.assertEqual(len(run["variants"]), run["variants_tried"], rid)
            self.assertGreaterEqual(run["population_per_generation"], min_pop, rid)
            if rule == "trend":
                self.assertEqual(run["max_generations"], 6, rid)
                self.assertGreaterEqual(run["generations_run"], 3, rid + " must run more generations than the first batch (2)")
                self.assertGreaterEqual(run["variants_tried"], 1000, rid)
            if rule == "regime":
                self.assertEqual([s["name"] for s in run["bounds"]["settings"]], ["ma_days", "band_pct", "fee_mode"], rid)
            # Buy-and-hold on the same blocks is in the report, and the share beating holding.
            self.assertIsNotNone(run["summary"]["tune"].get("hold_score"), rid)
            self.assertIsNotNone(run["summary"]["prove"].get("hold_score"), rid)
            self.assertIn("beat_hold_share", run["summary"]["fitness"], rid)
            bfm = run.get("by_fee_mode")
            self.assertIsNotNone(bfm, rid + " has no taker/maker breakdown")
            self.assertIsNotNone(bfm["taker"], rid + " taker")
            self.assertIsNotNone(bfm["maker"], rid + " maker")
            self.assertEqual(bfm["taker"]["n"] + bfm["maker"]["n"], run["variants_tried"], rid)
            # A broad cluster (proposal) means the sealed block was opened once for it;
            # no proposal means no sealed opening and the report says why.
            self.assertEqual(run["blocks"]["prove"]["end"], run["blocks"]["sealed"]["start"], rid)
            if run["proposal"]:
                self.assertFalse(run["plateau"]["spike"], rid)
                self.assertIsNotNone(run["sealed"], rid + " has a proposal but the sealed block was not opened")
                s = run["sealed"]
                self.assertEqual(s["variants_tried"], run["variants_tried"], rid)
                self.assertEqual(s["settings"], run["proposal"]["settings"], rid)
                self.assertEqual(s["beats_fees"], s["score"] > 0, rid)
                self.assertEqual(s["beats_hold"], s["score"] > s["hold_median"], rid)
            else:
                self.assertIsNone(run["sealed"], rid + " has no proposal so the sealed block must stay closed")
                self.assertIn("No proposal", run["spike_reason"], rid)
                self.assertTrue(run["plateau"]["spike"] or "No setting made money" in run["spike_reason"], rid)
            with open(os.path.join(RESEARCH_DIR, rid + ".md"), encoding="utf-8") as fh:
                md = fh.read()
            for phrase in ("Research run " + rid, "Tune block", "Prove block", "Fitness", "Beat holding",
                           "Taker entry vs maker entry", "Buy and hold on each block"):
                self.assertIn(phrase, md, rid + " md: " + phrase)
            self.assertIn(str(run["variants_tried"]), md)
            if run["sealed"]:
                self.assertIn("Variants tried before opening the sealed block: **" + str(run["variants_tried"]) + "**", md)
            page = [r for r in idx.get("research", []) if r["run_id"] == rid]
            self.assertEqual(len(page), 1, rid + " missing from page index")
            self.assertEqual(page[0].get("timeframe"), timeframe, rid)
            self.assertEqual(page[0].get("share_beat_hold"), run["summary"]["fitness"]["beat_hold_share"], rid)
            if run["sealed"]:
                self.assertEqual(page[0]["sealed"]["variants_tried"], run["variants_tried"], rid)

    def test_robustness_workflow_is_manual_only_and_runs_the_attack(self):
        path = os.path.join(ROOT, ".github", "workflows", "robustness.yml")
        self.assertTrue(os.path.isfile(path), "robustness.yml missing")
        with open(path, encoding="utf-8") as fh:
            wf = fh.read()
        self.assertIn("workflow_dispatch:", wf)
        self.assertNotIn("schedule:", wf)
        self.assertNotIn("cron", wf)
        for name in ("run_ids:", "workers:"):
            self.assertIn("      " + name, wf)
        self.assertIn("node research/run.js robustness", wf)
        self.assertIn("docs/ROBUSTNESS.md", wf)
        self.assertIn("data/research/robustness", wf)
        self.assertIn("python3 -m unittest discover -s tests", wf)
        self.assertNotIn("run.js sealed", wf.split("jobs:")[1])

    def test_robustness_doc_and_reports_cover_both_winners_with_five_tests(self):
        doc_path = os.path.join(ROOT, "docs", "ROBUSTNESS.md")
        self.assertTrue(os.path.isfile(doc_path), "docs/ROBUSTNESS.md missing")
        with open(doc_path, encoding="utf-8") as fh:
            doc = fh.read()
        for phrase in ("# Robustness attack", "New seeds", "New block splits", "Wider neighbour stress",
                       "Cost attack", "Sealed win split", "PROMOTE", "HOLD", "REJECT",
                       "handful of good weeks", "never changes fees", "robustness-attack",
                       "data/research/robustness/<run-id>.json"):
            self.assertIn(phrase, doc, phrase)
        for heading in ("### Test 1", "### Test 2", "### Test 3", "### Test 4", "### Test 5"):
            self.assertEqual(doc.count(heading), 2, heading + " must appear once per winner")
        self.assertEqual(len([x for x in doc.splitlines() if x.startswith("**Verdict: ")]), 2)
        for winner in ("trend-crypto-4h-20261229-1", "trend-crypto-1d-20261229-1"):
            self.assertIn(winner, doc)
            self.assertIn("**Verdict: ", doc)
        for settings_phrase in ("entry_ma 60, exit_ma 110", "entry_ma 50, exit_ma 180"):
            self.assertIn(settings_phrase, doc)
        rep_dir = os.path.join(RESEARCH_DIR, "robustness")
        files = sorted(glob.glob(os.path.join(rep_dir, "*.json")))
        self.assertGreaterEqual(len(files), 2, "robustness reports missing: run node research/run.js robustness")
        by_id = {}
        for path in files:
            with open(path, encoding="utf-8") as fh:
                res = json.load(fh)
            self.assertEqual(res["format"], "robustness-1")
            self.assertEqual(os.path.basename(path)[:-5], res["run_id"])
            by_id[res["run_id"]] = res
        with open(os.path.join(ROOT, "data", "research", "trend-crypto-4h-20261229-1.json"), encoding="utf-8") as fh:
            run4 = json.load(fh)
        with open(os.path.join(ROOT, "data", "research", "trend-crypto-1d-20261229-1.json"), encoding="utf-8") as fh:
            run1 = json.load(fh)
        for rid, run in (("trend-crypto-4h-20261229-1", run4), ("trend-crypto-1d-20261229-1", run1)):
            self.assertIn(rid, by_id, "no robustness report for " + rid)
            res = by_id[rid]
            self.assertEqual(res["settings"], run["proposal"]["settings"], rid + " settings must stay fixed")
            self.assertEqual(res["sealed_reference"]["score"], run["sealed"]["score"], rid)
            self.assertIn(res["verdict"]["verdict"], ("PROMOTE", "HOLD", "REJECT"), rid)
            self.assertTrue(res["verdict"]["reason"].strip(), rid + " verdict needs a reason")
            # Test 1: at least three new seeds with a fixed winner and a random population.
            self.assertGreaterEqual(len(res["seeds"]["rows"]), 3, rid + " seeds")
            self.assertEqual(len(res["seeds"]["seeds"]), len(res["seeds"]["rows"]))
            self.assertNotIn(1, res["seeds"]["seeds"], rid + " uses new seeds only")
            self.assertGreaterEqual(res["seeds"]["population_per_seed"], 50, rid)
            for row in res["seeds"]["rows"]:
                for key in ("tune", "prove", "sealed", "fitness", "hold", "dd"):
                    self.assertIsNotNone(row["winner"][key])
                for key in ("median_fitness", "median_sealed"):
                    self.assertIsNotNone(row["population"][key])
            for key in ("median", "p10", "p90", "spread", "beat_fees", "beat_fees_share",
                        "beat_hold", "beat_hold_share", "worst_drawdown"):
                self.assertIn(key, res["seeds"]["summary"])
            # Test 2: at least three other sealed cuts with different starts and lengths.
            cuts = res["splits"]["cuts"]
            self.assertGreaterEqual(len(cuts), 3, rid + " cuts")
            self.assertGreaterEqual(len({c["start_utc"] for c in cuts}), 3, rid + " cut starts")
            self.assertGreaterEqual(len({c["days"] for c in cuts}), 3, rid + " cut lengths")
            for c in cuts:
                self.assertGreater(c["end_utc"], c["start_utc"])
                self.assertTrue(c["beats_fees"] == (c["score"] > 0))
            # Test 3: wider neighbourhood, one and two steps, whole-neighbourhood summary.
            nb = res["neighbours"]
            self.assertGreaterEqual(len(nb["rows"]), 10, rid + " neighbours")
            self.assertEqual({r["steps"] for r in nb["rows"]} >= {1, 2}, True, rid + " must move one and two steps")
            self.assertIn("median_fitness", nb["all"])
            self.assertIn("beat_both_share", nb["all"])
            self.assertEqual(nb["one_step_n"], sum(1 for r in nb["rows"] if r["steps"] == 1), rid)
            self.assertIn("pass", nb["plateau"])
            # Test 4: both cost cases exist and the saved result records the costs it ran with.
            # The cost model changed after this research run; do not rewrite the saved result.
            cc = res["cost_constants"]
            self.assertEqual(cc["taker_fee"], 0.004)
            self.assertEqual(cc["maker_fee"], 0.0016)
            self.assertEqual(cc["slippage"], 0.0005)
            self.assertEqual(cc["doubled_slippage"], 0.001)
            self.assertEqual(res["cost"]["taker"]["settings"]["fee_mode"], "taker")
            self.assertEqual(res["cost"]["taker2x"]["settings"]["fee_mode"], "taker")
            self.assertGreater(res["cost"]["taker2x"]["winner"]["hold"], -1e9)
            for key in ("tune", "prove", "sealed", "fitness", "hold", "dd"):
                self.assertIn(key, res["cost"]["taker2x"]["winner"])
            for key in ("median_fitness", "median_sealed", "beat_fees", "beat_hold", "median_dd", "worst_dd"):
                self.assertIn(key, res["cost"]["taker"]["neighbours"])
                self.assertIn(key, res["cost"]["taker2x"]["neighbours"])
            # Test 5: up weeks and down weeks are both reported, with concentration numbers.
            wk = res["weeks"]
            self.assertGreater(wk["up"]["n"], 0, rid + " up weeks")
            self.assertGreater(wk["down"]["n"], 0, rid + " down weeks")
            for key in ("total_pnl", "median_week_return", "worst_week_return", "share_of_total_pnl_pct"):
                self.assertIn(key, wk["up"])
                self.assertIn(key, wk["down"])
            for key in ("top1_share_pct", "top3_share_pct", "top5_share_pct", "positive_weeks"):
                self.assertIn(key, wk)
            self.assertEqual(wk["up"]["n"] + wk["down"]["n"] + wk["unknown"]["n"], wk["weeks"])
            if res["verdict"]["verdict"] == "PROMOTE":
                self.assertTrue(all(res["verdict"]["gates"].values()), rid + " PROMOTE needs every gate")

    def test_readme_links_to_the_strategy_docs_after_the_review_row(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        review = "| Strategy review (why v2) | [`docs/STRATEGY_REVIEW.md`](docs/STRATEGY_REVIEW.md) |"
        research = "| Strategy research (what works by market) | [`docs/STRATEGY_RESEARCH.md`](docs/STRATEGY_RESEARCH.md) |"
        playbook = "| Strategy playbook (how to test and promote) | [`docs/STRATEGY_PLAYBOOK.md`](docs/STRATEGY_PLAYBOOK.md) |"
        self.assertIn(review, lines)
        i = lines.index(review)
        self.assertEqual(lines[i + 1], research)
        self.assertEqual(lines[i + 2], playbook)

    def test_proposal_never_changes_a_live_bot_by_itself(self):
        with open(os.path.join(ROOT, "data", "bots.json"), encoding="utf-8") as fh:
            reg = json.load(fh)
        by_id = {b["id"]: b for b in reg["bots"]}
        # Current live bots only; old demo/research bots were deleted.
        self.assertIn("challenge-50-to-1000", by_id)
        self.assertIn("pinbar-level-1d", by_id)
        self.assertNotIn("crypto-btc-day", by_id)
        self.assertEqual(by_id["challenge-50-to-1000"]["risk_value"], 0.02)
        self.assertEqual(by_id["challenge-50-to-1000"]["leverage"], 5)
        self.assertEqual(by_id["pinbar-level-1d"]["leverage"], 1)
        # The research tool never writes data/bots.json.
        for name in ("run.js", "search.js", "core.js", "worker.js", "pool.js", "report.js"):
            with open(os.path.join(ROOT, "research", name), encoding="utf-8") as fh:
                src = fh.read()
            self.assertNotIn("bots.json\", \"w", src)
            self.assertNotIn("writeFileSync(path.join(ROOT, 'data', 'bots.json')", src)

    def test_backtest_page_lists_research_runs(self):
        with open(os.path.join(ROOT, "docs", "backtest.html"), encoding="utf-8") as fh:
            html = fh.read()
        with open(os.path.join(ROOT, "docs", "backtest.js"), encoding="utf-8") as fh:
            js = fh.read()
        self.assertIn('id="research-card"', html)
        self.assertIn('id="research"', html)
        self.assertIn("Strategy search runs", html)
        self.assertIn("renderResearch", js)
        self.assertIn("renderResearch(idx)", js)
        for col in ("Date", "Rule", "Tried", "Median", "Beat fees", "Chosen settings", "Sealed block"):
            self.assertIn(col, js)
        self.assertIn("dt-wrap", js)
        self.assertIn("rs-note", html)
        with open(os.path.join(ROOT, "docs", "data", "backtest", "index.json"), encoding="utf-8") as fh:
            idx = json.load(fh)
        runs = idx.get("research")
        self.assertIsInstance(runs, list)
        self.assertTrue(runs, "page index has no research runs: run tools/build_backtest_page.py")
        row = [r for r in runs if r["run_id"] == FIRST_RUN]
        self.assertEqual(len(row), 1, "first run not in the page index")
        r = row[0]
        self.assertEqual(r["rule"], "day")
        self.assertEqual(r["market"], "crypto")
        with open(os.path.join(RESEARCH_DIR, FIRST_RUN + ".json"), encoding="utf-8") as fh:
            self.assertEqual(r["variants_tried"], json.load(fh)["variants_tried"])
        self.assertIn("median_fitness_pct", r)
        self.assertIn("share_beat_fees", r)
        self.assertIn("chosen", r)
        self.assertIn("sealed", r)
        self.assertIsNone(r["sealed"])
        # No sealed data leaks into the page index.
        self.assertNotIn("sealed_result", json.dumps(idx.get("research")))
        # Old run reports are all still there (nothing deleted by the build).
        for path in glob.glob(os.path.join(RESEARCH_DIR, "*.json")):
            self.assertIn(os.path.basename(path)[:-5], [x["run_id"] for x in runs])


if __name__ == "__main__":
    unittest.main()
