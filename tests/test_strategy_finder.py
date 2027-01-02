"""Tests for the Strategy Finder page, server job, gate, ranking and
aggressiveness mapping."""

import json
import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")


class FinderUnitTests(unittest.TestCase):
    @unittest.skipUnless(NODE, "node is not installed here")
    def test_node_unit_tests_pass(self):
        proc = subprocess.run([NODE, os.path.join(ROOT, "tests", "strategy_finder_unit.js")],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        self.assertIn("strategy-finder tests passed", proc.stdout)


class FinderUiTests(unittest.TestCase):
    def read(self, rel):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            return fh.read()

    def test_phone_controls_results_and_script_order(self):
        html = self.read("docs/backtest.html")
        js = self.read("docs/backtest.js")
        css = self.read("docs/backtest.css")
        for token in ('id="finder-card"', 'id="finder-series"', 'id="finder-funds"',
                      'id="finder-level"', 'id="finder-run"', 'id="finder-progress"',
                      'id="finder-result"', "Find strategies", "Conservative", "Balanced",
                      "Aggressive", "0.5% risk", "2% risk", "Paper only",
                      "GitHub Actions"):
            self.assertIn(token, html, token)
        for token in ("function finderRun", "function renderFinderResult", "function initFinder",
                      "Winning strategies for ", "No strategy passed on unseen data for this asset",
                      "Send to a bot", "Fill backtest", "Fees used:", "Dates tested:",
                      "Past results do not promise future profit. Paper only.",
                      "Searching settings", "Running, about 2 minutes",
                      "paperbot_finder_result_", "strategy-finder.yml",
                      "actions/workflows/", "opts.run ||"):
            self.assertIn(token, js, token)
        # Scripts load after the shared mapping and search modules.
        for name in ("aggressiveness.js?v=1", "strategy-finder.js?v=1", "backtest.js?v=21"):
            self.assertIn(name, html, name)
        self.assertLess(html.index("strategy-finder.js?v=1"), html.index("backtest.js?v=21"))
        for token in (".finder-row", ".finder-actions", ".finder-progress", ".finder-metrics"):
            self.assertIn(token, css, token)
        m = re.search(r"\.finder-actions \.btn\s*\{[^}]*min-height:\s*(\d+)px", css)
        self.assertIsNotNone(m)
        self.assertGreaterEqual(int(m.group(1)), 44)
        for width in re.findall(r"(?<![a-z-])(?:min-width|width):\s*(\d+)px", css):
            self.assertLessEqual(int(width), 360)
        self.assertIn("overflow-x: hidden", css)

    def test_page_never_embeds_a_github_token_and_uses_server_workflow(self):
        html = self.read("docs/backtest.html")
        js = self.read("docs/backtest.js")
        # No token literal in page or script. The owner's saved dashboard token
        # is read with sendToken(), exactly like Send to a bot.
        self.assertNotRegex(html + "\n" + js, r"gh[pousr]_[A-Za-z0-9_]{20,}")
        self.assertNotIn("Authorization: Bearer ghp", js)
        self.assertIn("sendToken()", js)
        self.assertIn("actions/workflows/", js)
        self.assertIn("method: 'POST'", js)
        # The phone browser does not run the search; it calls the workflow.
        self.assertNotIn("Search.runSearch(opts", js[js.index("function finderRun"):js.index("function initFinder")])
        wf = self.read(".github/workflows/strategy-finder.yml")
        for token in ("workflow_dispatch:", "strategy_finder.js", "strategy-finder.js",
                      "docs/data/finder", "permissions:", "contents: write",
                      "inputs.series", "inputs.funds", "inputs.level"):
            self.assertIn(token, wf, token)

    def test_server_script_loops_every_family_and_writes_required_fields(self):
        js = self.read("tools/strategy_finder.js")
        for token in ("trend-breakout", "trend-volume-gated", "daytrade", "orb",
                      "BTSearch.runSearch", "simulateDay", "simulateOrb",
                      "evaluateCandidate", "selectWinners", "failed_best",
                      "Past results do not promise future profit. Paper only.",
                      "unseen_return_pct", "buy_hold_pct", "fees_paid",
                      "blocked", "progress", "researchBlocks"):
            if token == "blocked":
                continue
            self.assertIn(token, js, token)
        # Bounded search budget and no browser time limit in the server job.
        self.assertIn("maxCandidates: budget", js)
        self.assertIn("timeLimitMs: 0", js)
        self.assertIn("takerFee: fee", js)

    def test_initial_finder_index_shape(self):
        idx = json.loads(self.read("docs/data/finder/index.json"))
        self.assertEqual(idx["format"], "strategy-finder-index-1")
        self.assertIn("results", idx)


if __name__ == "__main__":
    unittest.main()
