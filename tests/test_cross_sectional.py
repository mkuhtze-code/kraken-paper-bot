"""Tests for the cross-sectional momentum rule family (rule `xsec`).

These tests use small synthetic daily datasets through research/core.js for the
rule maths (no lookahead, fees, filters, shorts) and check the real run report,
baselines, workflow entry and docs. The engine only reads cached CSV files; no
network is used.
"""

import json
import os
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
RUN = os.path.join(ROOT, "research", "run.js")
RUN_ID = "xsec-crypto-20261230-1"
DAY = 86400


def node_js(code, payload=None, timeout=120):
    proc = subprocess.run([NODE, "-e", code], input=json.dumps(payload or {}),
                          capture_output=True, text=True, timeout=timeout, cwd=ROOT)
    if proc.returncode != 0:
        raise AssertionError("node failed: " + proc.stderr[-2000:])
    return json.loads(proc.stdout)


def run_cli(*args, timeout=120):
    return subprocess.run([NODE, RUN] + list(args), capture_output=True, text=True,
                          timeout=timeout, cwd=ROOT)


def bar(t, o, h, l, c):
    return {"t": t, "o": o, "h": h, "l": l, "c": c}


def synthetic_dataset(future_scale=1.0, day2_close_override=None):
    """Three coins, six UTC days, history days 0-1 and tradable days 2-4."""
    start = 1704067200  # 2024-01-01 00:00 UTC
    days = [start + i * DAY for i in range(6)]
    # A rises into day 2, B falls, C flat. Prices are positive and easy to reason about.
    closes = {
        "A": [100.0, 110.0, 111.0, 112.0, 113.0, 114.0],
        "B": [100.0, 95.0, 94.0, 93.0, 92.0, 91.0],
        "C": [100.0, 100.0, 100.0, 100.0, 100.0, 100.0],
    }
    coins = []
    for key in ("A", "B", "C"):
        bars = []
        for i, d in enumerate(days):
            c = closes[key][i]
            if i >= 3:
                c = c * future_scale
            o = c
            close = c
            if key == "A" and i == 2 and day2_close_override is not None:
                o = closes[key][i]
                close = day2_close_override
            bars.append(bar(d, o, o * 1.01, o * 0.99, close))
        coins.append({"key": key, "label": key, "bars": bars})
    return {"coins": coins, "spy": [], "btc": [], "start": start, "days": days}


@unittest.skipUnless(NODE, "node is not installed here; the research loop is not run")
class XsecEngineTests(unittest.TestCase):
    def test_bounds_and_space_are_small_and_bounded(self):
        out = node_js("""
          const b = require('./research/bounds.js');
          const def = b.defaultSettings('xsec');
          let bad = '';
          try { b.validateSettings('xsec', { lookback_days: 7 }); } catch (e) { bad = e.message; }
          let lev = '';
          try { b.validateSettings('xsec', { leverage: 2 }); } catch (e) { lev = e.message; }
          console.log(JSON.stringify({ space: b.spaceSize('xsec'), def: def, bad: bad, lev: lev,
            settings: b.getRule('xsec').settings.map(s => s.name),
            values: b.getRule('xsec').settings.map(s => s.values) }));
        """)
        self.assertEqual(out["space"], 144)
        self.assertEqual(out["settings"], ["lookback_days", "hold_count", "rebalance", "bear_mode", "market_filter"])
        self.assertEqual(out["values"], [[3, 5, 10, 20], [1, 2, 3], ["daily", "weekly"], ["flat", "short"],
                                          ["off", "spy_200", "btc_200"]])
        self.assertEqual(out["def"], {"lookback_days": 10, "hold_count": 2, "rebalance": "weekly",
                                      "bear_mode": "flat", "market_filter": "spy_200"})
        self.assertIn("must be one of", out["bad"])
        self.assertIn("not in the xsec rule bounds", out["lev"])

    def test_aggregate_keeps_only_complete_utc_days(self):
        start = 1704067200
        bars = []
        for i in range(96):
            t = start + i * 900
            bars.append(bar(t, 100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i))
        for i in range(95):  # incomplete second day must be dropped
            t = start + DAY + i * 900
            bars.append(bar(t, 200.0, 201.0, 199.0, 200.0))
        out = node_js("""
          const core = require('./research/core.js');
          const req = JSON.parse(require('fs').readFileSync(0, 'utf8'));
          console.log(JSON.stringify(core.aggregateXsecDaily(req)));
        """, bars)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["t"], start)
        self.assertEqual(out[0]["o"], 100.0)
        self.assertEqual(out[0]["h"], 196.0)
        self.assertEqual(out[0]["l"], 99.0)
        self.assertEqual(out[0]["c"], 195.5)

    def test_no_lookahead_ranking_entry_fill_and_fees(self):
        ds = synthetic_dataset()
        req = {"ds": ds, "start": ds["days"][2], "end": ds["days"][5],
               "params": {"lookback_days": 1, "hold_count": 1, "rebalance": "daily",
                          "bear_mode": "flat", "market_filter": "off"}}
        out = node_js("""
          const core = require('./research/core.js');
          const req = JSON.parse(require('fs').readFileSync(0, 'utf8'));
          const r = core.simulateXsec(req.params, req.ds, req.start, req.end,
            {leverage: 1, leverageMax: 2, track: true});
          console.log(JSON.stringify(r));
        """, req)
        r = out
        self.assertGreaterEqual(r["trades"], 2)
        first = r["trade_log"][0]
        self.assertEqual(first["pair"], "A", "day 2 must buy the strongest coin from closes through day 1")
        self.assertEqual(first["day"], ds["days"][2])
        self.assertEqual(first["side"], "buy")
        open_a = 111.0
        expected_fill = open_a * (1.0 + 0.000155)
        self.assertAlmostEqual(first["fill"], expected_fill, places=9)
        expected_qty = int((10000.0 / open_a) * 1e8) / 1e8
        self.assertAlmostEqual(first["qty"], expected_qty, places=8)
        self.assertAlmostEqual(first["fee"], first["qty"] * first["fill"] * 0.001, places=9)
        self.assertEqual(r["funding_paid"], 0.0)

        # Changing closes after day 2 must not change the day-2 decision or fill.
        ds2 = synthetic_dataset(future_scale=7.5)
        req2 = dict(req, ds=ds2)
        out2 = node_js("""
          const core = require('./research/core.js');
          const req = JSON.parse(require('fs').readFileSync(0, 'utf8'));
          const r = core.simulateXsec(req.params, req.ds, req.start, req.end,
            {leverage: 1, leverageMax: 2, track: true});
          console.log(JSON.stringify(r));
        """, req2)
        first2 = out2["trade_log"][0]
        self.assertEqual((first2["pair"], first2["day"], first2["fill"]), (first["pair"], first["day"], first["fill"]))
        # Changing day 2's close must not change the ranking either (ranking uses day 1 and day 0).
        ds3 = synthetic_dataset(day2_close_override=0.01)
        out3 = node_js("""
          const core = require('./research/core.js');
          const req = JSON.parse(require('fs').readFileSync(0, 'utf8'));
          const r = core.simulateXsec(req.params, req.ds, req.start, req.end,
            {leverage: 1, leverageMax: 2, track: true});
          console.log(JSON.stringify(r.trade_log[0]));
        """, dict(req, ds=ds3))
        self.assertEqual((out3["pair"], out3["day"], out3["fill"]), (first["pair"], first["day"], first["fill"]))
        # The block end closes the position, with exit slippage and fee.
        self.assertEqual(r["trade_log"][-1]["reason"], "end_of_block")

    def test_market_filter_and_flat_or_short_bear_mode(self):
        ds = synthetic_dataset()
        ds["spy"] = [bar(ds["start"] - (200 - i) * DAY, 100.0 + i, 100.0 + i, 100.0 + i, 100.0 + i)
                     for i in range(200)]
        up = dict(ds)
        down_spy = [bar(b["t"], 400.0 - i, 400.0 - i, 400.0 - i, 400.0 - i) for i, b in enumerate(ds["spy"])]
        down = dict(ds, spy=down_spy)

        def sim(dataset, bear, filt):
            return node_js("""
              const core = require('./research/core.js');
              const req = JSON.parse(require('fs').readFileSync(0, 'utf8'));
              const r = core.simulateXsec(req.params, req.ds, req.start, req.end,
                {leverage: 1, leverageMax: 2, track: true});
              console.log(JSON.stringify(r));
            """, {"ds": dataset, "start": ds["days"][2], "end": ds["days"][5],
                  "params": {"lookback_days": 1, "hold_count": 1, "rebalance": "daily",
                             "bear_mode": bear, "market_filter": filt}})

        passed = sim(up, "flat", "spy_200")
        self.assertEqual(passed["trade_log"][0]["pair"], "A")
        self.assertEqual(passed["trade_log"][0]["target"], "long")
        self.assertEqual(passed["short_days"], 0)

        flat = sim(down, "flat", "spy_200")
        self.assertEqual(flat["trades"], 0, "filter off + flat must stay in cash")
        self.assertGreater(flat["flat_days"], 0)
        self.assertEqual(flat["return_pct"], 0.0)

        short = sim(down, "short", "spy_200")
        self.assertGreater(short["trades"], 0)
        self.assertEqual(short["trade_log"][0]["pair"], "B", "the weakest coin (B) is shorted when filter is off")
        self.assertEqual(short["trade_log"][0]["target"], "short")
        self.assertGreater(short["short_days"], 0)
        self.assertEqual(short["long_days"], 0)

        off = sim(down, "flat", "off")
        self.assertEqual(off["trade_log"][0]["pair"], "A", "filter off ignores SPY and holds the strongest")

    def test_leverage_cap_and_no_funding(self):
        ds = synthetic_dataset()
        out = node_js("""
          const core = require('./research/core.js');
          const req = JSON.parse(require('fs').readFileSync(0, 'utf8'));
          let err = '';
          try {
            core.simulateXsec(req.params, req.ds, req.start, req.end, {leverage: 3, leverageMax: 3});
          } catch (e) { err = e.message; }
          const ok = core.simulateXsec(req.params, req.ds, req.start, req.end, {leverage: 2, leverageMax: 2});
          console.log(JSON.stringify({err: err, ret: ok.return_pct, funding: ok.funding_paid,
            lev: ok.leverage, levmax: ok.leverage_max, taker: core.TAKER_FEE, maker: core.MAKER_FEE,
            slip: core.SLIPPAGE, fund_rate: core.FUNDING_RATE_ANNUAL}));
        """, {"ds": ds, "start": ds["days"][2], "end": ds["days"][5],
              "params": {"lookback_days": 1, "hold_count": 1, "rebalance": "daily",
                         "bear_mode": "flat", "market_filter": "off"}})
        self.assertIn("must be 1x to 2x", out["err"])
        self.assertEqual(out["lev"], 2.0)
        self.assertEqual(out["levmax"], 2.0)
        self.assertEqual(out["funding"], 0.0)
        self.assertEqual((out["taker"], out["maker"], out["slip"]), (0.001, 0.001, 0.000155))
        self.assertEqual(out["fund_rate"], 0.08)

    def test_visible_xsec_has_no_sealed_bars(self):
        out = node_js("""
          const core = require('./research/core.js');
          const splits = require('./research/splits.js');
          const ds = core.loadXsecDataset();
          const axis = splits.xsecAxis(ds);
          const sp = splits.makeSplits(axis.t0, axis.t1);
          const vis = splits.visibleXsec(ds, sp.prove_end);
          const maxVis = splits.maxVisibleTime('xsec', vis);
          let maxFull = 0;
          for (const c of ds.coins) { maxFull = Math.max(maxFull, c.bars[c.bars.length - 1].t + 86400); }
          console.log(JSON.stringify({axis: axis, cut: sp.prove_end, maxVis: maxVis, maxFull: maxFull,
            coins: ds.coins.map(c => [c.key, c.bars.length]),
            visCoins: vis.coins.map(c => [c.key, c.bars.length]),
            maxSpy: Math.max(...vis.spy.map(b => b.t)), maxBtc: Math.max(...vis.btc.map(b => b.t))}));
        """)
        self.assertEqual(len(out["coins"]), 10)
        self.assertEqual([c[0] for c in out["coins"]],
                         ["ADA/USD", "AVAX/USD", "BCH/USD", "DOGE/USD", "DOT/USD", "LINK/USD",
                          "LTC/USD", "SOL/USD", "BTC/USD", "XRP/USD"])
        self.assertEqual(out["coins"][0][1], 1125)
        self.assertGreaterEqual(out["coins"][8][1], 362)  # grows as the 15m history rolls forward
        self.assertLessEqual(out["maxVis"], out["cut"])
        self.assertGreater(out["maxFull"], out["cut"])
        self.assertLess(out["maxSpy"], out["cut"])
        self.assertLess(out["maxBtc"], out["cut"])
        self.assertTrue(all(v[1] < f[1] for v, f in zip(out["visCoins"], out["coins"])))


@unittest.skipUnless(NODE, "node is not installed here; the research loop is not run")
class XsecDeliveryTests(unittest.TestCase):
    def test_cli_rejects_bad_xsec_inputs(self):
        cases = [
            (["search", "--rule", "xsec", "--market", "crypto", "--timeframe", "4h"], "not available for the xsec rule"),
            (["search", "--rule", "xsec", "--market", "stock"], "supports markets crypto"),
            (["search", "--rule", "xsec", "--market", "crypto", "--population", "143"], "whole number from 144 to 1000"),
        ]
        for args, msg in cases:
            proc = run_cli(*args)
            self.assertNotEqual(proc.returncode, 0, args)
            self.assertIn(msg, proc.stderr, args)

    def test_run_report_distribution_baselines_and_no_sealed(self):
        with open(os.path.join(ROOT, "data", "research", RUN_ID + ".json"), encoding="utf-8") as fh:
            run = json.load(fh)
        self.assertEqual(run["rule"], "xsec")
        self.assertEqual(run["market"], "crypto")
        self.assertEqual(run["timeframe"], "1d")
        self.assertEqual(run["variants_tried"], 144)
        self.assertEqual(len(run["variants"]), 144)
        self.assertEqual(len({v["key"] for v in run["variants"]}), 144)
        self.assertIsNone(run["proposal"])
        self.assertIsNone(run["sealed"], "sealed slice must stay closed when no setting survives")
        self.assertFalse(os.path.exists(os.path.join(ROOT, "data", "proposals", RUN_ID + ".json")))
        self.assertEqual(run["summary"]["fitness"]["beat_fees"], 0)
        self.assertEqual(run["summary"]["tune"]["beat_fees"], 0)
        self.assertGreater(run["summary"]["prove"]["beat_fees"], 0)
        self.assertTrue(run["baselines"]["tune"]["basket_symbols"])
        self.assertEqual(run["baselines"]["tune"]["btc_symbol"], "BTC/USD (BTCUSD_1440.csv)")
        self.assertEqual(run["cost_model"]["funding_rate_annual"], 0.0)
        self.assertIn("no funding charged", run["cost_model"]["funding_model"])
        self.assertIn("taker fee 0.40%", run["cost_model"]["fixed_text"])

    def test_report_has_tables_baselines_and_verdict(self):
        with open(os.path.join(ROOT, "docs", "CROSS_SECTIONAL.md"), encoding="utf-8") as fh:
            text = fh.read()
        for needle in ("# Cross-sectional momentum across coins", "**Verdict: REJECT**",
                       "## Population distribution", "## Baselines on the same blocks",
                       "BTC buy and hold", "Equal-weight basket buy and hold",
                       "## Does the market filter earn its place?",
                       "taker 0.40%", "spot-style", "Funding is **not** charged",
                       "## How to re-run", "npm run research:xsec"):
            self.assertIn(needle, text)
        self.assertIn("+172.84%", text)
        self.assertIn("+50.14%", text)
        self.assertIn("-69.31%", text)
        self.assertIn("sealed slice was not opened", text)
        with open(os.path.join(ROOT, "tools", "cross_sectional_report.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("def build(run)", src)
        self.assertIn("**Verdict:", src)

    def test_manual_only_workflow_and_flags(self):
        with open(os.path.join(ROOT, ".github", "workflows", "research.yml"), encoding="utf-8") as fh:
            wf = fh.read()
        self.assertIn("workflow_dispatch:", wf)
        self.assertNotIn("schedule:", wf)
        self.assertNotIn("cron:", wf)
        self.assertIn("options: [day, trend, regime, xsec, carry, oi]", wf)
        with open(os.path.join(ROOT, "package.json"), encoding="utf-8") as fh:
            pkg = json.load(fh)
        self.assertIn("research:xsec", pkg["scripts"])
        self.assertIn("--rule xsec", pkg["scripts"]["research:xsec"])
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        self.assertIn("docs/CROSS_SECTIONAL.md", readme)
        with open(os.path.join(ROOT, "docs", "RESEARCH_LOOP.md"), encoding="utf-8") as fh:
            loop = fh.read()
        self.assertIn("Cross-sectional momentum rule (`xsec`", loop)
        with open(os.path.join(ROOT, "docs", "PLATFORM.md"), encoding="utf-8") as fh:
            platform = fh.read()
        self.assertIn("Cross-sectional momentum result:", platform)


if __name__ == "__main__":
    unittest.main()
