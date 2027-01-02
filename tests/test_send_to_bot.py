"""Tests for "Send to a bot" on the backtest page.

Node unit tests (tests/send_to_bot_unit.js) cover bot matching, blocked bots,
the auto_tune record and the no-loosening guard. These UI tests check the
buttons, confirm step, paper-only wording, token message and asset versions.
"""

import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")


class SendToBotUnitTests(unittest.TestCase):
    @unittest.skipUnless(NODE, "node is not installed here; the send unit tests are not run")
    def test_node_send_to_bot_unit_suite(self):
        proc = subprocess.run(
            [NODE, os.path.join(ROOT, "tests", "send_to_bot_unit.js")],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        self.assertIn("send-to-bot tests finished", proc.stdout)
        self.assertIn("failures: none", proc.stdout)


class SendToBotUiTests(unittest.TestCase):
    def read(self, rel):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            return fh.read()

    def test_backtest_page_has_send_buttons_confirm_card_and_scripts(self):
        html = self.read("docs/backtest.html")
        js = self.read("docs/backtest.js")
        send = self.read("docs/backtest-send.js")
        # Main result card button and candidate-row button both exist.
        self.assertIn('id="send-result-bot"', html)
        self.assertIn("Send to a bot", html)
        self.assertIn("sbtn = el('button', 'btn send-bot', 'Send to a bot')", js)
        self.assertIn("'Use these settings'", js)
        self.assertIn("actions.appendChild(btn)", js)
        self.assertIn("actions.appendChild(sbtn)", js)
        # Picker and confirm card.
        for token in (
            'id="send-card"', 'id="send-bots"', 'id="send-continue"',
            'id="send-confirm"', 'id="send-confirm-title"',
            'id="send-confirm-settings"', 'id="send-confirm-costs"',
            'id="send-write"', 'id="send-back"', 'id="send-cancel"', 'id="send-result"',
            "Send these settings to ", "Confirm and write", "Rule",
        ):
            self.assertIn(token, html + "\n" + js, token)
        # Script order: engine, search, auto-tune, send helper, page code.
        # Match any cache-busting version, not one exact number.
        eng = re.search(r"backtest-engine\.js\?v=\d+", html).start()
        search = re.search(r"backtest-search\.js\?v=\d+", html).start()
        auto = re.search(r"auto-tune\.js\?v=\d+", html).start()
        helper = re.search(r"backtest-send\.js\?v=\d+", html).start()
        page = re.search(r"backtest\.js\?v=\d+", html).start()
        self.assertLess(eng, search)
        self.assertLess(search, auto)
        self.assertLess(auto, helper)
        self.assertLess(helper, page)
        self.assertRegex(html, r"backtest\.css\?v=\d+")
        # Helper exposes the pure API and the safety/record rules.
        for token in (
            "eligibleBots", "planSend", "applyPlanToDoc", "botCostBaseline",
            "MISSING_TOKEN_MESSAGE", "backtest-to-bot", "crypto-day-median",
            "crypto-daytrade-median", "crypto-daytrade", "never loosened",
            "risk per trade", "fee per fill", "slippage per fill",
        ):
            self.assertIn(token, send, token)

    def test_picker_uses_dashboard_bots_and_only_matching_bots(self):
        js = self.read("docs/backtest.js")
        send = self.read("docs/backtest-send.js")
        self.assertIn("fetch('data/dashboard.json?t=' + Date.now()", js)
        self.assertIn("Send.eligibleBots(bots, run)", js)
        self.assertIn("botMetaText(b)", js)
        for token in ("b.name", "symbols", "timeframe", "profile", "Enabled", "Disabled"):
            self.assertIn(token, js, token)
        # Matching uses market, timeframe and strategy, not symbol names.
        for token in ("botMarket(bot)", "botTimeframe(bot)", "botStrategy(bot)", "run.market", "run.timeframe"):
            self.assertIn(token, send, token)

    def test_confirm_and_result_wording(self):
        html = self.read("docs/backtest.html")
        js = self.read("docs/backtest.js")
        send = self.read("docs/backtest-send.js")
        combined = html + "\n" + js + "\n" + send
        for token in (
            "This changes a live paper bot. It is a paper account only. No real money.",
            "This changes a live paper bot (",
            "Settings sent to ",
            "Changed fields: ",
            "The bot will use them on its next run.",
            "Save the GitHub token on the dashboard first.",
            "paperbot_github_token",
            "Rules written to auto_tune.assigned:",
            "Plain meaning: ",
            "Risk, fee mode and slippage stay at the bot's current values (never looser).",
            "Kept at the bot's current values:",
            "never get looser",
        ):
            self.assertIn(token, combined, token)

    def test_write_path_uses_github_contents_api_and_guards_again(self):
        js = self.read("docs/backtest.js")
        send = self.read("docs/backtest-send.js")
        self.assertIn("https://api.github.com/repos/' + SEND_REPO + '/contents/data/bots.json", js)
        self.assertIn("method: 'PUT'", js)
        self.assertIn("branch: SEND_BRANCH", js)
        self.assertIn("b64encodeUtf8", js)
        self.assertIn("b64decodeUtf8", js)
        self.assertIn("Send.applyPlanToDoc(s.registry.doc, chosen.id, plan)", js)
        # The plan is recomputed from the fresh registry bot, then the guard runs again.
        self.assertIn("readSendRegistry(token)", js)
        self.assertIn("Send.planSend(merged, s.settings,", js)
        # Registry write only assigns auto_tune; no risk/fee/slippage values are written.
        self.assertIn("{ auto_tune: plan.record }", send)
        self.assertNotIn("bot.risk_mode =", send)
        self.assertNotIn("bot.fee =", send)
        self.assertNotIn("bot.slippage_mode =", send)

    def test_send_styles_fit_phone_and_touch_targets(self):
        css = self.read("docs/backtest.css")
        for token in (".send-bots", ".send-bot-row", ".send-settings", ".send-result"):
            self.assertIn(token, css, token)
        m = re.search(r"\.send-bot-row\s*\{[^}]*min-height:\s*(\d+)px", css)
        self.assertIsNotNone(m)
        self.assertGreaterEqual(int(m.group(1)), 44)


if __name__ == "__main__":
    unittest.main()
