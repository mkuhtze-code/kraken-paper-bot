"""Tests for the funding-carry and open-interest research families (`carry`, `oi`).

Small synthetic daily datasets check the signal maths, funding charge, short
liquidation cap, OI quadrants, trend gate, fees and no-lookahead cuts. Delivery
tests check the two full runs, the report, the manual-only workflow entry, the
npm scripts and the docs. Only cached CSV/JSON data is read; no network is used.
"""

import json
import os
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
RUN = os.path.join(ROOT, "research", "run.js")
CARRY_ID = "carry-crypto-20261230-1"
OI_ID = "oi-crypto-20261230-1"
DAY = 86400


def node_js(code, payload=None, timeout=120):
    proc = subprocess.run([NODE, "-e", code], input=json.dumps(payload or {}),
                          capture_output=True, text=True, timeout=timeout, cwd=ROOT)
    if proc.returncode != 0:
        raise AssertionError("node failed: " + proc.stderr[-3000:])
    return json.loads(proc.stdout)


def run_cli(*args, timeout=120):
    return subprocess.run([NODE, RUN] + list(args), capture_output=True, text=True,
                          timeout=timeout, cwd=ROOT)


def bar(t, c, h=None, l=None):
    return {"t": t, "o": c, "h": c if h is None else h, "l": c if l is None else l, "c": c}


@unittest.skipUnless(NODE, "node is not installed here; the research loop is not run")
class DerivativeEngineTests(unittest.TestCase):
    def test_bounds_are_small_bounded_and_reject_bad_settings(self):
        out = node_js("""
          const b = require('./research/bounds.js');
          const bad = {};
          for (const [rule, input] of [['carry', { entry_threshold: 0.0002 }],
              ['carry', { lookback_days: 2 }], ['carry', { hold: '2' }],
              ['carry', { funding_mode: 'borrow' }], ['carry', { leverage: 2 }],
              ['oi', { oi_lookback: 2 }], ['oi', { quadrant: 'bull' }],
              ['oi', { mode: 'filter' }], ['oi', { leverage: 2 }]]) {
            const key = rule + ':' + Object.keys(input)[0];
            try { b.validateSettings(rule, input); bad[key] = ''; }
            catch (e) { bad[key] = e.message; }
          }
          console.log(JSON.stringify({
            carrySpace: b.spaceSize('carry'), oiSpace: b.spaceSize('oi'),
            carryDef: b.defaultSettings('carry'), oiDef: b.defaultSettings('oi'),
            carryNames: b.getRule('carry').settings.map(s => s.name),
            oiNames: b.getRule('oi').settings.map(s => s.name),
            carryValues: b.getRule('carry').settings.map(s => s.values),
            oiValues: b.getRule('oi').settings.map(s => s.values), bad: bad
          }));
        """)
        self.assertEqual(out["carrySpace"], 72)
        self.assertEqual(out["oiSpace"], 48)
        self.assertEqual(out["carryNames"], ["entry_threshold", "lookback_days", "hold", "funding_mode"])
        self.assertEqual(out["oiNames"], ["oi_lookback", "quadrant", "mode", "funding_mode"])
        self.assertEqual(out["carryValues"], [[0.0001, 0.0003, 0.0005], [1, 3, 7],
                                              ["until_flip", "1", "3", "7"], ["spot", "perp"]])
        self.assertEqual(out["oiValues"], [[1, 3, 7],
                                           ["new_longs", "new_shorts", "short_covering", "long_liquidation"],
                                           ["gate", "standalone"], ["spot", "perp"]])
        self.assertEqual(out["carryDef"], {"entry_threshold": 0.0003, "lookback_days": 3,
                                           "hold": "until_flip", "funding_mode": "spot"})
        self.assertEqual(out["oiDef"], {"oi_lookback": 3, "quadrant": "new_longs",
                                        "mode": "gate", "funding_mode": "spot"})
        for key, msg in out["bad"].items():
            if key.endswith(":leverage"):
                self.assertIn("not in the", msg, key)
            else:
                self.assertIn("must be one of", msg, key)

    def test_carry_signal_short_high_funding_and_perp_funding_sign(self):
        out = node_js("""
          const core = require('./research/core.js');
          const start = 1704067200, day = 86400;
          const bars = [];
          for (let i = 0; i < 6; i++) bars.push({t: start + i * day, o: 100, h: 100, l: 100, c: 100});
          const funding = [];
          for (let j = 0; j < 7; j++) for (const h of [0, 8, 16]) funding.push({t: start + j * day + h * 3600, rate: 0.001});
          const coin = {key: 'TEST', label: 'TEST', bars: bars, funding: funding};
          const spot = core.simulateCarry({entry_threshold: 0.0003, lookback_days: 1, hold: '1', funding_mode: 'spot'},
            coin, start, start + 4 * day, {startingBalance: 10000, track: true});
          const perp = core.simulateCarry({entry_threshold: 0.0003, lookback_days: 1, hold: '1', funding_mode: 'perp'},
            coin, start, start + 4 * day, {startingBalance: 10000, track: true});
          console.log(JSON.stringify({spot: spot, perp: perp}));
        """)
        spot, perp = out["spot"], out["perp"]
        self.assertGreaterEqual(spot["trades"], 1)
        self.assertEqual(spot["trade_log"][0]["side"], "short")
        self.assertEqual(spot["funding_paid"], 0.0)
        self.assertEqual(spot["funding_mode"], "spot")
        # A short in positive funding receives funding: funding_paid is negative and return is better.
        self.assertLess(perp["funding_paid"], 0.0)
        self.assertGreater(perp["return_pct"], spot["return_pct"])
        self.assertGreater(abs(perp["funding_paid"]), 10.0)
        self.assertEqual(perp["leverage"], 1.0)
        self.assertEqual(perp["leverage_max"], 1.0)
        # Taker fee + slippage on entry and exit: the flat-price spot result is negative.
        self.assertLess(spot["return_pct"], 0.0)
        self.assertAlmostEqual(core_constants()["TAKER_FEE"], 0.001)
        self.assertEqual(core_constants()["MAKER_FEE"], 0.001)
        self.assertEqual(core_constants()["SLIPPAGE"], 0.000155)

    def test_carry_negative_funding_goes_long_and_until_flip_exits_on_zero(self):
        out = node_js("""
          const core = require('./research/core.js');
          const start = 1704067200, day = 86400;
          const bars = [];
          for (let i = 0; i < 8; i++) bars.push({t: start + i * day, o: 100, h: 100, l: 100, c: 100});
          const funding = [];
          for (let j = 0; j < 8; j++) {
            const rate = j < 4 ? -0.002 : 0.0001;
            for (const h of [0, 8, 16]) funding.push({t: start + j * day + h * 3600, rate: rate});
          }
          const coin = {key: 'TEST', label: 'TEST', bars: bars, funding: funding};
          const r = core.simulateCarry({entry_threshold: 0.0003, lookback_days: 1, hold: 'until_flip', funding_mode: 'spot'},
            coin, start, start + 7 * day, {startingBalance: 10000, track: true});
          console.log(JSON.stringify(r));
        """)
        self.assertGreaterEqual(out["trades"], 1)
        self.assertEqual(out["trade_log"][0]["side"], "long")
        self.assertIn("funding_flip", out["exit_kinds"])

    def test_short_liquidation_caps_loss_at_one_x_stake(self):
        out = node_js("""
          const core = require('./research/core.js');
          const start = 1704067200, day = 86400;
          const bars = [];
          for (let i = 0; i < 6; i++) {
            const h = i === 3 ? 250 : 100, c = i === 3 ? 240 : 100;
            bars.push({t: start + i * day, o: 100, h: h, l: 100, c: c});
          }
          const funding = [];
          for (let j = 0; j < 7; j++) for (const h of [0, 8, 16]) funding.push({t: start + j * day + h * 3600, rate: 0.001});
          const coin = {key: 'TEST', label: 'TEST', bars: bars, funding: funding};
          const r = core.simulateCarry({entry_threshold: 0.0003, lookback_days: 1, hold: '1', funding_mode: 'spot'},
            coin, start, start + 5 * day, {startingBalance: 10000, track: true});
          console.log(JSON.stringify(r));
        """)
        self.assertGreaterEqual(out["exit_kinds"].get("liquidation", 0), 1)
        self.assertLessEqual(out["return_pct"], -99.9)
        self.assertGreaterEqual(out["return_pct"], -100.0)
        self.assertGreaterEqual(out["final_equity"], 0.0)
        self.assertLessEqual(out["max_drawdown_pct"], 100.0)

    def test_oi_quadrants_standalone_direction_and_trend_gate(self):
        out = node_js("""
          const core = require('./research/core.js');
          const start = 1704067200, day = 86400;
          // Rising series: OI up + price up (new_longs), and a fresh trend entry after warm-up.
          const risingBars = [], risingOi = [];
          for (let i = 0; i < 140; i++) {
            const c = 100 + i;
            risingBars.push({t: start + i * day, o: c, h: c * 1.001, l: c * 0.999, c: c});
            risingOi.push({t: start + i * day, contracts: 1000 + i, usdt: 1000 + i * 10});
          }
          const rising = {key: 'TEST', label: 'TEST', bars: risingBars, oi: risingOi, funding: []};
          const gateLong = core.simulateOi({oi_lookback: 1, quadrant: 'new_longs', mode: 'gate', funding_mode: 'spot'},
            rising, start, risingBars[130].t + day, {startingBalance: 10000, track: true});
          const gateShorts = core.simulateOi({oi_lookback: 1, quadrant: 'new_shorts', mode: 'gate', funding_mode: 'spot'},
            rising, start, risingBars[130].t + day, {startingBalance: 10000, track: true});
          const standaloneLong = core.simulateOi({oi_lookback: 1, quadrant: 'new_longs', mode: 'standalone', funding_mode: 'spot'},
            rising, start, risingBars[10].t + day, {startingBalance: 10000, track: true});
          // Falling price with falling OI: long_liquidation standalone is short.
          const closes = [100, 101, 102, 103, 102, 101, 100, 99, 98, 97];
          const oiVals = [1000, 1010, 1020, 1030, 1020, 1010, 1000, 990, 980, 970];
          const fallBars = closes.map((c, i) => ({t: start + i * day, o: c, h: c, l: c, c: c}));
          const fallOi = oiVals.map((v, i) => ({t: start + i * day, contracts: v / 10, usdt: v}));
          const fall = {key: 'TEST', label: 'TEST', bars: fallBars, oi: fallOi, funding: []};
          const standaloneShort = core.simulateOi({oi_lookback: 1, quadrant: 'long_liquidation', mode: 'standalone', funding_mode: 'spot'},
            fall, start, fallBars[9].t + day, {startingBalance: 10000, track: true});
          console.log(JSON.stringify({gateLong: gateLong, gateShorts: gateShorts,
            standaloneLong: standaloneLong, standaloneShort: standaloneShort}));
        """)
        gate_long, gate_shorts = out["gateLong"], out["gateShorts"]
        self.assertGreaterEqual(gate_long["trades"], 1)
        self.assertEqual(gate_long["trade_log"][0]["side"], "long")
        self.assertEqual(gate_long["trade_log"][0]["exit_kind"], "end_of_data")
        self.assertEqual(gate_shorts["trades"], 0, "new_shorts cannot match a strictly rising price series")
        self.assertEqual(gate_shorts["return_pct"], 0.0)
        self.assertEqual(out["standaloneLong"]["trade_log"][0]["side"], "long")
        self.assertEqual(out["standaloneShort"]["trade_log"][0]["side"], "short")
        self.assertEqual(out["standaloneLong"]["funding_paid"], 0.0)

    def test_visible_carry_and_oi_have_no_sealed_rows(self):
        out = node_js("""
          const core = require('./research/core.js');
          const splits = require('./research/splits.js');
          const cd = core.loadCarryDataset(), od = core.loadOiDataset();
          const ca = splits.carryAxis(cd), cs = splits.makeSplits(ca.t0, ca.t1);
          const cv = splits.visibleCarry(cd, cs.prove_end);
          const oa = splits.oiAxis(od), os = splits.makeSplits(oa.t0, oa.t1);
          const ov = splits.visibleOi(od, os.prove_end);
          let fullMaxC = 0, fullMaxO = 0;
          for (const c of cd) {
            for (const b of c.bars) fullMaxC = Math.max(fullMaxC, b.t + 86400);
            for (const f of c.funding) fullMaxC = Math.max(fullMaxC, f.t);
          }
          for (const c of od) {
            for (const b of c.bars) fullMaxO = Math.max(fullMaxO, b.t + 86400);
            for (const o of c.oi) fullMaxO = Math.max(fullMaxO, o.t + 86400);
            for (const f of c.funding) fullMaxO = Math.max(fullMaxO, f.t);
          }
          console.log(JSON.stringify({
            carryCoins: cd.map(c => [c.key, c.bars.length, c.funding.length]),
            oiCoins: od.map(c => [c.key, c.bars.length, c.oi.length, c.funding.length]),
            ca: ca, oa: oa, cs: cs, os: os,
            maxC: splits.maxVisibleTime('carry', cv), maxO: splits.maxVisibleTime('oi', ov),
            fullMaxC: fullMaxC, fullMaxO: fullMaxO,
            visCarryBars: cv.map(c => [c.bars.length, c.funding.length]),
            visOi: ov.map(c => [c.bars.length, c.oi.length, c.funding.length])
          }));
        """)
        self.assertEqual([c[0] for c in out["carryCoins"]], ["BTC/USD", "ETH/USD", "XRP/USD"])
        self.assertEqual([c[0] for c in out["oiCoins"]], ["BTC/USD", "ETH/USD", "XRP/USD"])
        self.assertLessEqual(out["maxC"], out["cs"]["prove_end"])
        self.assertLessEqual(out["maxO"], out["os"]["prove_end"])
        self.assertGreater(out["fullMaxC"], out["cs"]["prove_end"])
        self.assertGreater(out["fullMaxO"], out["os"]["prove_end"])
        self.assertTrue(all(v[0] < f[1] for v, f in zip(out["visCarryBars"], out["carryCoins"])))
        self.assertTrue(all(v[0] < f[1] for v, f in zip(out["visOi"], out["oiCoins"])))
        self.assertTrue(all(v[1] < f[2] for v, f in zip(out["visCarryBars"], out["carryCoins"])))
        self.assertTrue(all(v[1] < f[2] for v, f in zip(out["visOi"], out["oiCoins"])))
        self.assertTrue(all(v[2] < f[3] for v, f in zip(out["visOi"], out["oiCoins"])))
        # Common axis starts: XRP funding starts later; ETH/XRP OI starts later and is capped by funding end.
        self.assertEqual(out["ca"]["t0"], 1578297600)   # 2020-01-06 08:00 UTC (first XRP funding)
        self.assertEqual(out["oa"]["t0"], 1638403200)   # 2021-12-02 00:00 UTC (first close after first OI day)
        self.assertEqual(out["ca"]["t1"], out["oa"]["t1"])  # both capped at 2026-12-01 00:00 UTC


def core_constants():
    return node_js("""
      const c = require('./research/core.js');
      console.log(JSON.stringify({TAKER_FEE: c.TAKER_FEE, MAKER_FEE: c.MAKER_FEE,
        SLIPPAGE: c.SLIPPAGE, FUNDING_RATE_ANNUAL: c.FUNDING_RATE_ANNUAL}));
    """)


@unittest.skipUnless(NODE, "node is not installed here; the research loop is not run")
class DerivativeDeliveryTests(unittest.TestCase):
    def test_cli_rejects_bad_carry_and_oi_inputs(self):
        cases = [
            (["search", "--rule", "carry", "--market", "crypto", "--timeframe", "4h"],
             "not available for the carry rule"),
            (["search", "--rule", "oi", "--market", "crypto", "--timeframe", "4h"],
             "not available for the oi rule"),
            (["search", "--rule", "carry", "--market", "stock"], "supports markets crypto"),
            (["search", "--rule", "oi", "--market", "stock"], "supports markets crypto"),
            (["search", "--rule", "carry", "--market", "crypto", "--population", "71"],
             "whole number from 72 to 1000"),
            (["search", "--rule", "oi", "--market", "crypto", "--population", "47"],
             "whole number from 48 to 1000"),
        ]
        for args, msg in cases:
            proc = run_cli(*args)
            self.assertNotEqual(proc.returncode, 0, args)
            self.assertIn(msg, proc.stderr, args)

    def test_both_runs_reject_with_no_proposal_and_no_sealed(self):
        with open(os.path.join(ROOT, "data", "research", CARRY_ID + ".json"), encoding="utf-8") as fh:
            carry = json.load(fh)
        with open(os.path.join(ROOT, "data", "research", OI_ID + ".json"), encoding="utf-8") as fh:
            oi = json.load(fh)

        self.assertEqual(carry["rule"], "carry")
        self.assertEqual(carry["variants_tried"], 72)
        self.assertEqual(len(carry["variants"]), 72)
        self.assertEqual(len({v["key"] for v in carry["variants"]}), 72)
        self.assertIsNone(carry["proposal"])
        self.assertIsNone(carry["sealed"])
        self.assertFalse(os.path.exists(os.path.join(ROOT, "data", "proposals", CARRY_ID + ".json")))
        self.assertEqual(carry["summary"]["fitness"]["beat_fees"], 0)
        self.assertEqual(carry["summary"]["fitness"]["beat_hold"], 0)
        self.assertLess(carry["summary"]["fitness"]["median"], -80)
        self.assertEqual(set(carry["holds"]["tune"].keys()), {"BTC/USD", "ETH/USD", "XRP/USD"})
        self.assertEqual(carry["cost_model"]["leverage"], 1.0)
        self.assertEqual(carry["cost_model"]["funding_rate_annual"], 0.0)
        self.assertIn("funding_mode=spot", carry["cost_model"]["funding_model"])
        self.assertIn("full held 1x notional", carry["cost_model"]["funding_model"])
        self.assertIn("taker fee 0.40%", carry["cost_model"]["fixed_text"])
        self.assertIn("three coins", carry["data"]["source"])

        self.assertEqual(oi["rule"], "oi")
        self.assertEqual(oi["variants_tried"], 48)
        self.assertEqual(len(oi["variants"]), 48)
        self.assertEqual(len({v["key"] for v in oi["variants"]}), 48)
        self.assertIsNone(oi["proposal"])
        self.assertIsNone(oi["sealed"])
        self.assertFalse(os.path.exists(os.path.join(ROOT, "data", "proposals", OI_ID + ".json")))
        self.assertTrue(oi["plateau"]["spike"])
        self.assertEqual(oi["summary"]["fitness"]["beat_fees"], 2)
        positive = [v for v in oi["variants"] if v["fitness"] > 0]
        self.assertEqual(len(positive), 2)
        for v in positive:
            self.assertGreater(v["tune"]["dd"], 25.0)
        self.assertLess(oi["summary"]["fitness"]["median"], 0)
        self.assertEqual(set(oi["holds"]["prove"].keys()), {"BTC/USD", "ETH/USD", "XRP/USD"})
        self.assertGreater(carry["summary"]["tune"]["hold_score"], 200.0)

    def test_report_has_verdict_numbers_limits_and_rerun(self):
        with open(os.path.join(ROOT, "docs", "FUNDING_CARRY.md"), encoding="utf-8") as fh:
            text = fh.read()
        for needle in ("# Funding carry and open interest as trading signals",
                       "**Verdict: REJECT for both families; nothing survives.**",
                       "Funding carry: REJECT", "Open-interest regime: REJECT",
                       "three-coin test only", "Three coins only",
                       "Spot versus perp basis is not modelled",
                       "funding_mode=perp", "full held 1x notional",
                       "taker 0.40%", "Maker 0.16% stays fixed",
                       "No gaps are reported", "sealed block was", "robustness tests were not run",
                       "Verdict: REJECT", "## How to re-run", "npm run research:carry",
                       "npm run research:oi", "tools/funding_carry_report.py"):
            self.assertIn(needle, text)
        self.assertIn("-89.92%", text)
        self.assertIn("+239.18%", text)
        self.assertIn("+197.52%", text)
        self.assertIn("-22.99%", text)
        self.assertIn("-16.75%", text)
        self.assertIn("+60.70%", text)
        self.assertIn("V0046", text)
        self.assertIn("V0028", text)
        self.assertIn("25% drawdown", text)

    def test_manual_only_workflow_scripts_and_docs_link(self):
        with open(os.path.join(ROOT, ".github", "workflows", "research.yml"), encoding="utf-8") as fh:
            wf = fh.read()
        self.assertIn("workflow_dispatch:", wf)
        self.assertNotIn("schedule:", wf)
        self.assertNotIn("cron:", wf)
        self.assertIn("options: [day, trend, regime, xsec, carry, oi]", wf)
        with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as fh:
            pkg = json.load(fh)
        self.assertIn("research:carry", pkg["scripts"])
        self.assertIn("research:oi", pkg["scripts"])
        self.assertIn("--rule carry", pkg["scripts"]["research:carry"])
        self.assertIn("--rule oi", pkg["scripts"]["research:oi"])
        self.assertIn("--population 72", pkg["scripts"]["research:carry"])
        self.assertIn("--population 48", pkg["scripts"]["research:oi"])
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        self.assertIn("docs/FUNDING_CARRY.md", readme)
        with open(os.path.join(ROOT, "docs", "RESEARCH_LOOP.md"), encoding="utf-8") as fh:
            loop = fh.read()
        self.assertIn("Funding carry and open interest rules (`carry` and `oi`", loop)
        self.assertIn("research:carry", loop)
        self.assertIn("research:oi", loop)
        with open(os.path.join(ROOT, "docs", "PLATFORM.md"), encoding="utf-8") as fh:
            platform = fh.read()
        self.assertIn("Funding carry and open-interest result:", platform)
        with open(os.path.join(ROOT, "tools", "funding_carry_report.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("def build(carry, oi)", src)
        self.assertIn("**Verdict: REJECT", src)


if __name__ == "__main__":
    unittest.main()
