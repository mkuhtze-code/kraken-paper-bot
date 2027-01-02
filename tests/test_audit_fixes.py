"""Regression tests for the 13 audit fixes (dashboard, docs, pool, workflows, owner close)."""

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import ledger  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402
import tools.paper_test_report as paper_report  # noqa: E402

try:
    import tests.test_runner as tr
except Exception:  # pragma: no cover - only if test helpers cannot import
    tr = None

try:
    from tests.test_pool_brackets import make_pool_paths, open_btc_bot
except Exception:  # pragma: no cover
    make_pool_paths = open_btc_bot = None

NODE = shutil.which("node")
NOW = dt.datetime(2027, 1, 2, 14, 0, 0, tzinfo=dt.timezone.utc)
ISO = "2027-01-02T14:00:00Z"


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def extract_js_function(source, name):
    """Return the source text of a function by matching its braces."""
    start = source.index(name)
    brace = source.index("{", start)
    depth = 0
    quote = None
    escape = False
    i = brace
    while i < len(source):
        ch = source[i]
        if quote:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == quote:
                quote = None
        else:
            if ch in ("'", '"', "`"):
                quote = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return source[start:i + 1]
        i += 1
    raise AssertionError("unclosed JavaScript function " + name)


def run_node(script, payload=None):
    if not NODE:
        raise unittest.SkipTest("node is not installed")
    proc = subprocess.run([NODE, "-e", script], cwd=ROOT, input=json.dumps(payload) if payload is not None else None,
                          capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise AssertionError(proc.stdout + proc.stderr)
    return proc.stdout.strip()


class DashboardFixTests(unittest.TestCase):
    def test_worker_loads_missing_scripts_and_runs_one_auto_tune_call(self):
        if not NODE:
            self.skipTest("node is not installed")
        proc = subprocess.run([NODE, os.path.join(ROOT, "tests", "auto_tune_worker_unit.js")],
                              cwd=ROOT, capture_output=True, text=True, timeout=90)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("auto-tune worker loaded", proc.stdout)
        self.assertIn("auto-tune worker result:", proc.stdout)

    def test_aggressiveness_summary_uses_bot_pct_risk_without_key(self):
        js = read("docs/aggressiveness.js")
        # The worker/browser module must read risk_value even when aggressiveness is absent.
        self.assertIn('if (bot.risk_mode === "pct" && bot.risk_value != null)', js)
        script = """
const Agg = require('./docs/aggressiveness.js');
const bot = JSON.parse(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify(Agg.forBot(bot)));
"""
        out = json.loads(run_node(script, {"risk_mode": "pct", "risk_value": 0.02,
                                          "leverage": 2, "leverage_max": 5}))
        self.assertEqual(out["risk_pct_100"], 2.0)
        self.assertIn("2.0% risk", out["summary"])
        self.assertNotIn("1.0% risk", out["summary"])

    def test_card_and_scorecard_use_same_trade_source_after_restart(self):
        app = read("docs/app.js")
        # Card and scorecard now share tradeSource; challenge old stats must not win over scorecard.
        self.assertIn("function tradeSource(b)", app)
        self.assertIn("var s = tradeSource(b);", app)
        self.assertIn("winRateInfo(tradeSource(b))", app)
        helpers = (extract_js_function(app, "function tradeSource") + "\n" +
                   extract_js_function(app, "function winRateInfo"))
        bot = {
            "stats": {"closed_trades": 2, "wins": 0, "win_rate_pct": 0.0},
            "scorecard": {"trades": 0, "wins": 0, "win_rate_pct": None},
        }
        script = helpers + """
const bot = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const s = tradeSource(bot);
console.log(JSON.stringify({source: s, info: winRateInfo(s)}));
"""
        out = json.loads(run_node(script, bot))
        self.assertEqual(out["source"]["closed_trades"], 0)
        self.assertEqual(out["info"]["n"], 0)

    def test_hunt_card_has_next_chunk_and_untested_settings_line(self):
        app = read("docs/app.js")
        self.assertIn("Next chunk:", app)
        self.assertIn("settings untested", app)
        fn = extract_js_function(app, "function renderHunt")
        script = """
const box = { innerHTML: '' };
function $(id) { return id === 'hunt-body' ? box : { textContent: '' }; }
function esc(v) { return String(v == null ? '' : v); }
""" + fn + """
const h = JSON.parse(require('fs').readFileSync(0, 'utf8'));
renderHunt(h);
console.log(box.innerHTML);
"""
        html = run_node(script, {"last_run": "2027-01-02T06:17:00Z", "last_run_date": "2027-01-02",
                                 "next_run": "2027-01-04T06:17:00Z", "settings_untested": 321,
                                 "families_untested": 4, "families_total": 9, "passes": []})
        self.assertIn("Next chunk: 2027-01-04 06:17 UTC", html)
        self.assertIn("321 settings untested", html)

    def test_cache_busting_versions_match_and_favicon_present(self):
        files = ("docs/index.html", "docs/calculator.html", "docs/backtest.html")
        versions = set()
        for rel in files:
            html = read(rel)
            found = re.findall(r'loss-calculator\.js\?v=(\d+)', html)
            self.assertTrue(found, rel + " must load loss-calculator.js with a version")
            versions.update(found)
            self.assertRegex(html, r'<link[^>]+rel="icon"[^>]+href="favicon\.svg"', rel + " favicon link")
        self.assertEqual(len(versions), 1, "loss-calculator version mismatch: %r" % sorted(versions))
        self.assertTrue(os.path.exists(os.path.join(ROOT, "docs", "favicon.svg")))


class ReportAndRegistryFixTests(unittest.TestCase):
    def test_median_report_records_deleted_abort_not_running(self):
        text = paper_report.build_report(NOW)
        for phrase in ("DELETED", "not running", "Owner deleted it during the audit cleanup",
                       "12.7 hours", "0 closed trades", "Not a result"):
            self.assertIn(phrase, text)
        self.assertNotIn("IN PROGRESS", text)
        doc = read("docs/PAPER_TEST_MEDIAN_DAY.md")
        for phrase in ("DELETED", "not running", "Owner deleted it during the audit cleanup",
                       "12.7 hours", "0 closed trades", "Not a result"):
            self.assertIn(phrase, doc)

    def test_save_registry_persists_paused_true_and_keeps_false(self):
        raw = {"id": "audit-pause", "name": "Audit Pause", "market": "crypto", "symbol": "BTC/USD",
               "data_source": "kraken", "profile": "crypto", "wallet": 10000, "paused": True}
        bot = registry.normalise_bot(raw)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bots.json")
            registry.save_registry({"version": 1, "bots": [bot]}, path)
            loaded = registry.load_registry(path)["bots"][0]
            self.assertTrue(loaded.get("paused") is True)
            raw2 = dict(raw, id="audit-unpaused", paused=False)
            bot2 = registry.normalise_bot(raw2)
            registry.save_registry({"version": 1, "bots": [bot2]}, path)
            loaded2 = registry.load_registry(path)["bots"][0]
            self.assertFalse(loaded2.get("paused", False))

    def test_workflow_inputs_go_through_env_not_run_interpolation(self):
        checks = {
            ".github/workflows/bot.yml": ("MODE", "BOT", "REASON"),
            ".github/workflows/research.yml": ("RULE", "MARKET", "TIMEFRAME", "POPULATION", "GENERATIONS", "SEED"),
            ".github/workflows/robustness.yml": ("RUN_IDS", "WORKERS"),
        }
        for rel, names in checks.items():
            lines = read(rel).splitlines()
            run_blocks = []
            i = 0
            while i < len(lines):
                line = lines[i]
                m = re.match(r"^(\s*)run:\s*(.*)$", line)
                if not m:
                    i += 1
                    continue
                indent = len(m.group(1))
                block = [m.group(2)]
                i += 1
                while i < len(lines):
                    nxt = lines[i]
                    if not nxt.strip():
                        block.append(nxt)
                        i += 1
                        continue
                    nindent = len(nxt) - len(nxt.lstrip())
                    if nindent <= indent:
                        break
                    block.append(nxt)
                    i += 1
                run_blocks.append("\n".join(block))
            for block in run_blocks:
                self.assertNotIn("github.event.inputs", block, rel + " interpolates input directly in run")
                self.assertNotIn("${{ inputs.", block, rel)
            text = read(rel)
            run_text = "\n".join(run_blocks)
            for name in names:
                self.assertRegex(text, r"(?m)^\s*" + re.escape(name) +
                                 r":\s*\$\{\{\s*(?:github\.event\.inputs|inputs)\.",
                                 rel + " env " + name)
                self.assertIn("$" + name, run_text, rel + " run must use $" + name)


class PoolDrawdownFixTests(unittest.TestCase):
    def test_pool_drawdown_uses_slice_equity_not_raw_equity(self):
        if make_pool_paths is None:
            self.skipTest("runner test helpers unavailable")
        tmp = tempfile.mkdtemp(prefix="paperbot-audit-dd-")
        self.addCleanup(shutil.rmtree, tmp, True)
        bot = open_btc_bot("bot-slice")
        paths = make_pool_paths(tmp, [bot], {"bot-slice": 5000.0})
        st = ledger.new_state("2027-01-01T00:00:00Z", 10000.0)
        t1 = int(dt.datetime(2027, 1, 1, 0, 0, tzinfo=dt.timezone.utc).timestamp())
        t2 = int(dt.datetime(2027, 1, 2, 12, 0, tzinfo=dt.timezone.utc).timestamp())
        ledger.mark(st, "2027-01-01T00:00:00Z", t1, {})
        st["cash"] = 9000.0  # raw equity drops $1,000 = 10% of $10k, but 20% of a $5k slice
        ledger.mark(st, "2027-01-02T12:00:00Z", t2, {})
        os.makedirs(os.path.dirname(paths.bot_state("bot-slice")), exist_ok=True)
        with open(paths.bot_state("bot-slice"), "w", encoding="utf-8") as fh:
            json.dump(st, fh)
        reg = registry.load_registry(paths.registry)
        d = runner.build_dashboard(reg, paths, NOW)
        b = next(x for x in d["bots"] if x["id"] == "bot-slice")
        self.assertAlmostEqual(b["equity"], 4000.0, places=2)
        self.assertAlmostEqual(b["max_drawdown_pct"], 20.0, places=2)
        self.assertAlmostEqual(b["scorecard"]["max_drawdown_pct"], 20.0, places=2)
        self.assertAlmostEqual(b["scorecard"]["return_pct"], -20.0, places=2)


class OwnerCloseFixTests(unittest.TestCase):
    def test_close_leftover_position_on_paused_bot_uses_normal_maths_and_stays_paused(self):
        if make_pool_paths is None:
            self.skipTest("runner test helpers unavailable")
        tmp = tempfile.mkdtemp(prefix="paperbot-owner-close-")
        self.addCleanup(shutil.rmtree, tmp, True)
        bot = tr.bot("owner-close", "crypto", "BTC/USD", "binance", "crypto-btceth-v2")
        paths = tr.make_paths(tmp, [bot])
        bid = "owner-close"
        os.makedirs(os.path.dirname(paths.bot_state(bid)), exist_ok=True)
        entry = "2027-01-01T09:00:00Z"
        st = ledger.new_state("2027-01-01T00:00:00Z", 10000.0)
        pos, msg = ledger.open_position(st, "BTC/USD", 100.0, entry, 1, "test entry", fee_rate=0.001,
                                        risk_pct=0.01, stop=90.0, side="long", leverage=2.0,
                                        fee_mode="taker", risk_mode="pct", risk_value=0.01)
        self.assertIsNotNone(pos, msg)
        pos["funding_paid"] = 0.02
        # Add an older history trade and paused state; closure must keep both.
        st["trades"].append({"pair": "ETH/USD", "side": "long", "exit_kind": "test",
                             "exit_reason": "old history", "pnl": 1.0})
        st["paused"] = True
        st["paused_reason"] = "Owner stopped it"
        st["stopped"] = True
        with open(paths.bot_state(bid), "w", encoding="utf-8") as fh:
            json.dump(st, fh)
        paused_file = paths.bot_paused(bid)
        with open(paused_file, "w", encoding="utf-8") as fh:
            fh.write("Owner stopped it\n")
        old_log = paths.bot_log(bid)
        with open(old_log, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": entry, "bot": bid, "kind": "system", "action": "START"}) + "\n")
        recs = runner.close_paused_bot_positions(bot, paths, NOW, {"BTC/USD": 100.0},
                                                  update_dashboard=False)
        self.assertTrue(recs, "owner close must write log records")
        state = json.load(open(paths.bot_state(bid), encoding="utf-8"))
        self.assertEqual(state["positions"], {})
        self.assertTrue(state["paused"])
        self.assertTrue(state["stopped"])
        self.assertTrue(os.path.exists(paused_file))
        self.assertEqual(len(state["trades"]), 2)
        trade = state["trades"][-1]
        self.assertEqual(trade["exit_kind"], "owner_close")
        self.assertEqual(trade["exit_reason"], runner.OWNER_STOPPED_CLOSE_REASON)
        self.assertEqual(trade["exit_reason"], "CLOSED BY OWNER: bot stopped, position left open")
        slip = runner._slip_rate(bot, "BTC/USD")
        self.assertGreater(slip, 0)
        self.assertAlmostEqual(trade["exit_price"], 100.0 * (1.0 - slip), places=8)
        self.assertAlmostEqual(trade["exit_fee"], trade["qty"] * trade["exit_price"] * 0.001, places=8)
        self.assertAlmostEqual(trade["exit_slippage_usd"], trade["qty"] * trade["exit_price"] * slip, places=5)
        self.assertAlmostEqual(trade["funding"], 0.02, places=9)
        log = [json.loads(line) for line in open(old_log, encoding="utf-8") if line.strip()]
        self.assertEqual(log[0]["action"], "START")
        self.assertTrue(any(r.get("action") == "SELL" and r.get("reason") == runner.OWNER_STOPPED_CLOSE_REASON
                            for r in log))
        self.assertTrue(any(r.get("action") == "OWNER_CLOSE" for r in log))


if __name__ == "__main__":
    unittest.main()
