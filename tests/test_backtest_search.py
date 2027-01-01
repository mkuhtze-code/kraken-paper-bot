"""Tests for the backtest page parameter search ("Find best settings").

Unit tests (node, tests/bt_search_unit.js) cover the 70/30 time split, the
reject rules, the ranking order, the out-of-sample beat check, the bounded
grids and the search loop. The UI tests check the search panel, its wording
and its wiring on the read-only backtest page.
"""

import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")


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
        eng = html.index("backtest-engine.js?v=4")
        search = html.index("backtest-search.js?v=3")
        page = html.index("backtest.js?v=20")
        self.assertLess(eng, search)
        self.assertLess(search, page)

    def test_search_module_is_honest_about_split_ranking_and_reject(self):
        js = self.read("backtest-search.js")
        for token in ("SPLIT_FRAC = 0.7", "MIN_TRADES = 10", "MAX_CANDIDATES = 144",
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
        # Cost and sizing fields are never tried at a cheaper or higher-risk value.
        self.assertIn("stressValues(b.slippage, 0.05)", js)
        self.assertIn("[b.risk_pct, BT.MAX_RISK_PCT]", js)
        self.assertIn("never cheaper costs", js)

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


if __name__ == "__main__":
    unittest.main()
