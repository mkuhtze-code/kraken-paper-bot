"""Tests for the backtest page parameter search ("Find best settings").

Unit tests (node, tests/bt_search_unit.js) cover the 70/30 time split, the
reject rules, the ranking order, the out-of-sample beat check, the bounded
grids and the search loop. The UI tests check the search panel, its wording
and its wiring on the read-only backtest page.
"""

import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import bt_engine  # noqa: E402


class SearchUnitTests(unittest.TestCase):
    @unittest.skipUnless(NODE, "node is not installed here; the search unit tests are not run")
    def test_node_unit_tests_pass(self):
        proc = subprocess.run([NODE, os.path.join(ROOT, "tests", "bt_search_unit.js")],
                              capture_output=True, text=True, timeout=180)
        if proc.returncode != 0:
            raise AssertionError("search unit tests failed:\n" + proc.stdout[-3000:] + "\n" + proc.stderr[-3000:])
        self.assertIn("tests passed", proc.stdout)


class SearchPanelUITests(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as fh:
            return fh.read()

    def test_search_panel_elements_and_scripts_exist(self):
        html = self.read("backtest.html")
        for token in ('id="find-best"', "Find best settings", 'id="search-card"', 'id="search-verdict"',
                      'id="search-detail"', 'id="search-split"', 'id="search-fields"',
                      'id="search-note"', 'id="search-table"', 'id="search-status"',
                      "Use these settings", "first 70%", "last 30%", "walk-forward",
                      "never changes a live bot", "only fills the form",
                      "Fees, spread and slippage are modelled in every run"):
            self.assertIn(token, html, token)
        # The search script loads after the engine and before the page code.
        # Match any cache-busting version, not one exact number.
        eng = re.search(r"backtest-engine\.js\?v=\d+", html).start()
        search = re.search(r"backtest-search\.js\?v=\d+", html).start()
        page = re.search(r"backtest\.js\?v=\d+", html).start()
        self.assertLess(eng, search)
        self.assertLess(search, page)

    def test_search_module_is_honest_about_split_ranking_and_reject(self):
        js = self.read("backtest-search.js")
        for token in ("SPLIT_FRAC = 0.7", "MIN_TRADES = 10", "MAX_CANDIDATES = 480",
                      "SEED = 20270101", "WALK_SLICES = 3", "VALIDATE_TOP = 6",
                      "No setting made money after fees on unseen data.",
                      "No searched setting passed every unseen test.",
                      "beats current settings out of sample by ",
                      "Not enough trades out of sample to judge",
                      "too few trades", "profit factor not defined",
                      "profit factor ", "is not above 1",
                      "total return after fees is not above 0",
                      "median trade after fees is not above 0",
                      "Buy and hold did better",
                      "profit factor", "worst stretch",
                      "walk-forward slices", "whole curve", "Not offered:", "Offered:",
                      "Fields varied jointly", "No live bot or paper test was changed."):
            self.assertIn(token, js, token)
        # The engine (with fees, spread and slippage) is the only way a run is judged.
        self.assertIn("BT.simulateOrb(", js)
        self.assertIn("BT.simulate(", js)
        # Cost and sizing fields are not dimensions: they stay fixed at the owner's values.
        self.assertIn("Risk per trade, fee, slippage and starting balance stayed fixed", js)
        self.assertIn("never cheaper costs", js)
        self.assertNotIn("stressValues(b.slippage", js)

    def test_search_panel_is_wired_to_the_form_not_to_a_live_bot(self):
        js = self.read("backtest.js")
        for token in ("Search.runSearch", "find-best", "function findBestSettings",
                      "function renderSearch", "function useSearchSettings",
                      "fillForm(row.settings)", "No live bot was changed",
                      "Tune block (in sample)", "Walk-forward slices (unseen)",
                      "holdout (unseen)", "Fields varied jointly",
                      "compute budget", "fixed seed", "walk-forward slices",
                      "Use these settings"):
            self.assertIn(token, js, token)
        # The panel must not write to a bot, the registry, or an API.
        self.assertNotIn("fetch(", js[js.index("function findBestSettings"):js.index("function initUI")])
        self.assertNotIn("github", js[js.index("function findBestSettings"):js.index("function initUI")].lower())

    def test_search_styles_fit_the_terminal_look_and_a_phone(self):
        css = self.read("backtest.css")
        for token in (".btnrow.one", ".verdict", ".search-table td.search-settings", ".use-settings"):
            self.assertIn(token, css, token)
        m = re.search(r"\.use-settings\s*\{[^}]*min-height:\s*(\d+)px", css)
        self.assertIsNotNone(m)
        self.assertGreaterEqual(int(m.group(1)), 44)
        for width in re.findall(r"(?<![a-z-])(?:min-width|width):\s*(\d+)px", css):
            self.assertLessEqual(int(width), 360)
        self.assertIn("overflow-x: hidden", css)


class SearchSpaceAndSweepTests(unittest.TestCase):
    """Schema coverage, wide lists, staged sweep, fixed costs and parity."""

    def node_json(self, helper, code=None, payload=None):
        cmd = [NODE, helper] if helper else [NODE, "-e", code]
        proc = subprocess.run(cmd, input=json.dumps(payload or {}), capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise AssertionError("node helper failed:\n" + proc.stdout[-2000:] + "\n" + proc.stderr[-2000:])
        return json.loads(proc.stdout)

    @unittest.skipUnless(NODE, "node is not installed here")
    def test_every_trade_changing_schema_field_is_in_the_search_space(self):
        with open(os.path.join(ROOT, "strategies.json"), encoding="utf-8") as fh:
            strategies = {st["id"]: st for st in json.load(fh)["strategies"]}
        code = (
            "const BS=require('./docs/backtest-search.js'), BT=require('./docs/backtest-engine.js');"
            "const base=Object.assign({},BT.DEFAULT_PARAMS);"
            "const gated=Object.assign({},base,{volume_gate:true});"
            "console.log(JSON.stringify({"
            "trend:BS.buildSpace(base,false).dims.map(d=>d.key),"
            "gated:BS.buildSpace(gated,false,'trend-volume-gated').dims.map(d=>d.key),"
            "orb:BS.buildSpace(BT.ORB_DEFAULT_PARAMS,true).dims.map(d=>d.key)}));"
        )
        spaces = self.node_json(None, code=code, payload=None)
        aliases = {"ma_period": "entry_ma", "stop_mode": "stop", "stop_atr": "stop"}
        for sid, key in (("trend-breakout", "trend"), ("trend-volume-gated", "gated")):
            dims = set(spaces[key])
            settings = strategies[sid]["settings"]
            self.assertEqual(len(settings), 13, sid)
            for spec in settings:
                name = spec["name"]
                target = name if name in dims else aliases.get(name, name)
                self.assertIn(target, dims, sid + " schema field " + name + " is not searched")
            # The two trend schemas carry the same trade-changing fields.
            self.assertEqual([x["name"] for x in settings],
                             [x["name"] for x in strategies["trend-breakout"]["settings"]])
        orb_dims = set(spaces["orb"])
        for spec in strategies["orb"]["settings"]:
            name = spec["name"]
            if name == "band_candles":
                # The engine fixes band_candles at 2 (schema min == max == 2); it is not tunable.
                self.assertEqual(spec["min"], 2)
                self.assertEqual(spec["max"], 2)
                continue
            target = name if name in orb_dims else aliases.get(name, name)
            self.assertIn(target, orb_dims, "orb schema field " + name + " is not searched")

    @unittest.skipUnless(NODE, "node is not installed here")
    def test_coarse_to_coordinate_to_neighbours_sweep_with_fixed_costs(self):
        code = r"""
const BS=require('./docs/backtest-search.js'), BT=require('./docs/backtest-engine.js');
const base={entry_ma:100,exit_ma:100,breakout:55,slope_lb:5,atr_period:14,stop_mode:'pct',stop_value:0.05,
  risk_pct:0.01,fee:0.001,slippage:0.000155,starting_balance:10000};
const sp=BS.splitRange(1000,11000);
const calls=[];
function result(trades,median,pf,dd,ret){
  const list=[]; for(let i=0;i<trades;i++) list.push({pnl_pct:median,pnl:i<Math.ceil(trades/2)?12:-10});
  return {trades:list,stats:{trades:trades,total_return_pct:ret,max_drawdown_pct:dd,profit_factor:pf,
    fees_paid:1,win_rate_pct:50,buy_hold_pct:2}};
}
function simulate(s,a,b){
  calls.push(s);
  const tune=a===sp.train.start;
  const multi=s.entry_ma!==100 && s.exit_ma!==100;
  if(multi) return tune?result(40,2,1.5,8,20):result(25,1.5,1.3,9,12);
  return tune?result(30,1,1.2,10,5):result(20,0.8,1.1,12,3);
}
const res=BS.runSearch({series:[],baseSettings:base,isOrb:false,startTs:1000,endTs:11000,
  maxCandidates:120,validateTop:2,simulate:simulate});
const fixedOk=calls.every(s=>s.risk_pct===0.01 && s.fee===0.001 && s.slippage===0.000155 && s.starting_balance===10000);
console.log(JSON.stringify({incomplete:res.incomplete,tried:res.tried,cap:res.cap,stages:res.stages,
  varied:res.variedFields.length,fixed:res.fixedFields.map(f=>f.label+':'+f.value),fixedOk:fixedOk,
  verdict:res.verdict.kind,rows:res.rows.length}));
"""
        out = self.node_json(None, code=code, payload=None)
        self.assertFalse(out["incomplete"])
        self.assertEqual(out["cap"], 120)
        self.assertGreater(out["stages"]["coarse"], 0)
        self.assertGreater(out["stages"]["coordinate"], 0)
        self.assertGreater(out["stages"]["neighbours"], 0)
        self.assertEqual(out["stages"]["coarse"] + out["stages"]["coordinate"] + out["stages"]["neighbours"],
                         out["tried"])
        self.assertGreaterEqual(out["varied"], 13)
        self.assertTrue(out["fixedOk"], "risk, fee, slippage or starting balance varied in the sweep")
        self.assertEqual(out["verdict"], "beat")

    @unittest.skipUnless(NODE, "node is not installed here")
    def test_browser_and_python_search_parity(self):
        from test_backtest_page import page_doc, random_walk
        bars = random_walk(7, 900, 100.0)
        doc = page_doc("BTC/USD", "BTC/USD", bars)
        base = dict(bt_engine.DEFAULT_PARAMS)
        base.update({"entry_ma": 30, "exit_ma": 40, "breakout": 20, "slope_lb": 5,
                     "atr_period": 14, "stop_mode": "atr", "stop_value": 2.5,
                     "fee": 0.006, "slippage": 0.000155, "risk_pct": 0.01,
                     "starting_balance": 10000.0, "volume_gate": False,
                     "entry_type": "breakout", "take_profit_r": 0.0})
        start = bars[0]["t"]
        end = bars[-1]["t"] + 4 * 3600
        helper = os.path.join(ROOT, "tests", "search_parity.js")
        res = self.node_json(helper, payload={
            "docs": [doc], "baseSettings": base, "strategyId": "trend-breakout",
            "startTs": start, "endTs": end, "maxCandidates": 24, "validateTop": 2})
        self.assertFalse(res["incomplete"])
        self.assertEqual(res["cap"], 24)
        self.assertGreaterEqual(len(res["variedFields"]), 13)
        series = [bt_engine.decode_series(doc)]
        train = res["split"]["train"]
        hold = res["split"]["test"]

        def check(metrics, settings, a, b):
            mine = bt_engine.simulate(series, settings, a, b)
            st = mine["stats"]
            self.assertEqual(metrics["trades"], st["trades"])
            self.assertAlmostEqual(metrics["total_return_pct"], st["total_return_pct"], places=6)
            self.assertAlmostEqual(metrics["max_drawdown_pct"], st["max_drawdown_pct"], places=6)
            if st["profit_factor"] is not None:
                self.assertAlmostEqual(metrics["profit_factor"], st["profit_factor"], places=6)
            if mine["trades"]:
                med = statistics.median([t["pnl_pct"] for t in mine["trades"]])
                self.assertAlmostEqual(metrics["median_trade_pct"], med, places=6)

        check(res["base"]["train"], res["base"]["settings"], train["start"], train["end"])
        check(res["base"]["test"], res["base"]["settings"], hold["start"], hold["end"])
        for row in res["rows"][1:]:
            check(row["train"], row["settings"], train["start"], train["end"])
            check(row["test"], row["settings"], hold["start"], hold["end"])
        # Fixed costs from the form are carried into every searched setting.
        self.assertEqual(res["base"]["settings"]["fee"], 0.006)
        self.assertEqual(res["base"]["settings"]["slippage"], 0.000155)
        self.assertEqual(res["base"]["settings"]["risk_pct"], 0.01)
        self.assertEqual(res["base"]["settings"]["starting_balance"], 10000.0)


if __name__ == "__main__":
    unittest.main()
