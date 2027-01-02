"""Tests for the one-screen home dashboard, selected-bot switch and bot More area."""
import json
import os
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def extract_js_function(source, name):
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
    proc = subprocess.run([NODE, "-e", script], cwd=ROOT,
                          input=json.dumps(payload) if payload is not None else None,
                          capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise AssertionError(proc.stdout + proc.stderr)
    return proc.stdout.strip()


class HomeLayoutTests(unittest.TestCase):
    def setUp(self):
        self.html = read("docs/index.html")
        self.js = read("docs/app.js")
        self.css = read("docs/style.css")

    def _home(self):
        start = self.html.index('<div id="home"')
        end = self.html.index("<!-- BOT TERMINAL -->")
        return self.html[start:end]

    def test_home_has_one_selected_block_chart_and_compact_list(self):
        home = self._home()
        for token in ('id="challenge-card"', 'id="home-selected"', 'id="home-chart-card"',
                      'id="home-chart"', 'data-chart="home"', 'data-range="1D"',
                      'data-range="1W"', 'data-range="1M"', 'data-range="All"',
                      'id="home-bots"'):
            self.assertIn(token, home, token)
        # Order: challenge block, selected bot block, chart, then the short list.
        self.assertLess(home.index('id="challenge-card"'), home.index('id="home-selected"'))
        self.assertLess(home.index('id="home-selected"'), home.index('id="home-chart-card"'))
        self.assertLess(home.index('id="home-chart-card"'), home.index('id="home-bots"'))
        for token in ("function renderHomeSelected(", "function renderHomeBotList(",
                      "function resolveHomeBot(", "function botRuleLine(",
                      "function homeStatusDot(", "function runStatusText(",
                      "data-home-bot", "homeBotId = t.getAttribute(\"data-home-bot\")",
                      "renderHomeSelected(lastData)", "renderHomeBotList(lastData, b)",
                      "home-bot-switch", "home-bot-name", "home-bot-eq", "home-bot-chg",
                      "selected-link", "selected-rule", "selected-nums", "selected-more",
                      "#/more/"):
            self.assertIn(token, self.js, token)
        for token in (".selected-block", ".home-bot-list", ".home-bot-row",
                      ".home-bot-switch", ".home-bot-more", ".more-list", ".more-row",
                      "@media (min-width: 55em)", "grid-template-columns: minmax(0, 1fr) 300px",
                      "min-height: 44px", "min-height: 50px", "min-height: 56px"):
            self.assertIn(token, self.css, token)

    def test_hunt_archive_pool_and_totals_left_the_home_screen(self):
        home = self._home()
        for token in ('id="hunt-card"', 'id="pool-card"', 'id="saved-profiles-card"',
                      'id="total-equity"', 'id="total-chart"', 'class="botcard"'):
            self.assertNotIn(token, home, token)
        # Moved views still exist and keep their IDs.
        self.assertIn('id="morepage"', self.html)
        self.assertIn('id="huntpage"', self.html)
        self.assertIn('id="controlpage"', self.html)
        hunt_start = self.html.index('id="huntpage"')
        control_start = self.html.index('id="controlpage"')
        score_start = self.html.index('id="scorepage"')
        self.assertIn('id="hunt-card"', self.html[hunt_start:control_start])
        for token in ('id="pool-card"', 'id="saved-profiles-card"', 'id="total-equity"', 'id="total-chart"'):
            self.assertIn(token, self.html[control_start:score_start], token)

    def test_challenge_block_stays_at_top_with_floor_and_archive_link(self):
        home = self._home()
        self.assertIn('id="challenge-card"', home)
        for token in ("function renderChallengeCard(", "renderChallengeCard(d);",
                      "challenge-old", "ARCHIVED", "Distance to ", " floor"):
            self.assertIn(token, self.js, token)
        # The challenge block opens its More area, and the archive link stays inside the block.
        self.assertIn("challenge-link\" href=\"#/more/", self.js)
        self.assertIn("oldLink", self.js)

    def test_routes_for_more_hunt_control_and_bot_subviews(self):
        for token in ('view = "more"', 'view = "hunt"', 'view = "control"',
                      'more: "morepage"', 'hunt: "huntpage"', 'control: "controlpage"',
                      'setBotTab(tab)', 'tab === "backtest"', 'tab === "brain"',
                      "renderMore(lastData, bid)", "renderTotals(lastData)"):
            self.assertIn(token, self.js, token)


class SelectedBotSwitchTests(unittest.TestCase):
    def test_resolve_home_bot_prefers_saved_then_challenge_then_first(self):
        js = read("docs/app.js")
        fn = extract_js_function(js, "function resolveHomeBot")
        script = "function resolveHomeBot" + fn[fn.index("("):] + """
const bots = [
  { id: "pinbar-level-1d", name: "Pinbar" },
  { id: "challenge-50-to-1000", name: "Challenge", challenge: {} }
];
console.log(JSON.stringify({
  saved: resolveHomeBot(bots, "pinbar-level-1d").id,
  fallback: resolveHomeBot(bots, "").id,
  missing: resolveHomeBot(bots, "gone").id,
  empty: resolveHomeBot([], "x")
}));
"""
        out = json.loads(run_node(script))
        self.assertEqual(out["saved"], "pinbar-level-1d")
        self.assertEqual(out["fallback"], "challenge-50-to-1000")
        self.assertEqual(out["missing"], "challenge-50-to-1000")
        self.assertIsNone(out["empty"])


class MoreReachabilityTests(unittest.TestCase):
    def test_every_moved_item_has_a_row_and_view(self):
        js = read("docs/app.js")
        names = ("function resolveHomeBot", "function botRuleLine", "function huntNextText",
                 "function huntShortLine", "function moreRow", "function renderMore")
        funcs = "\n".join(extract_js_function(js, n) for n in names)
        payload = {
            "bots": [{
                "id": "challenge-50-to-1000", "name": "Challenge 100 to 1000",
                "market": "crypto", "profile": "crypto-session-1h",
                "profile_label": "crypto session-filtered 1h entry",
                "challenge": {
                    "rule_line": "1h breakout in Europe session",
                    "old_run": {"href": "archive/challenge-50-to-1000-20270102.html"}
                }
            }],
            "hunt": {"last_run": "2027-01-02T06:17:00Z",
                     "next_run": "2027-01-04T06:17:00Z", "settings_untested": 321},
            "alerts": {"recent": [{"time": "2027-01-02T12:00:00Z", "bot": "Challenge 100 to 1000",
                                    "message": "Challenge 100 to 1000\nBot paused by owner", "ok": True}],
                       "last_result": {"time": "2027-01-02T12:00:00Z", "ok": True,
                                       "detail": "sent (HTTP 200)"}}
        }
        script = "const payload = JSON.parse(require('fs').readFileSync(0, 'utf8'));\nlet lastHunt = payload.hunt;\n" + """
const boxes = {};
function $(id) { boxes[id] = boxes[id] || { innerHTML: "", textContent: "" }; return boxes[id]; }
function esc(v) { return String(v == null ? "" : v).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
""" + funcs + """
renderMore(payload.data, "challenge-50-to-1000");
console.log(JSON.stringify({ title: boxes["more-title"].textContent, rule: boxes["more-rule"].textContent, rows: boxes["more-rows"].innerHTML }));
"""
        out = json.loads(run_node(script, {"data": {"bots": payload["bots"], "alerts": payload["alerts"]}, "hunt": payload["hunt"]}))
        rows = out["rows"]
        self.assertIn("Challenge 100 to 1000", out["title"])
        self.assertIn("1h breakout in Europe session", out["rule"])
        for href in ("#/bot/challenge-50-to-1000/positions",
                     "#/bot/challenge-50-to-1000/trades",
                     "#/bot/challenge-50-to-1000/market",
                     "#/bot/challenge-50-to-1000/news",
                     "#/bot/challenge-50-to-1000/log",
                     "#/bot/challenge-50-to-1000/score",
                     "#/bot/challenge-50-to-1000/brain",
                     "#/bot/challenge-50-to-1000/backtest",
                     "#/bot/challenge-50-to-1000/manage",
                     "#/hunt", "#/control",
                     "archive/challenge-50-to-1000-20270102.html"):
            self.assertIn('href="' + href + '"', rows, href)
        for label in ("Positions and chart", "Trades", "Market check", "News", "Log",
                      "Scorecard and Gate V2", "Brain", "Backtest",
                      "Settings and control panel", "HUNT", "Old run (archive)",
                      "Pool, totals and profiles"):
            self.assertIn("<b>" + label + "</b>", rows, label)
        self.assertIn("Next run 2027-01-04 06:17 UTC", rows)
        self.assertIn("321 settings untested", rows)
        self.assertIn('id="more-alerts"', rows)
        self.assertIn("Last send result: Sent", rows)
        self.assertIn("Challenge 100 to 1000 / Bot paused by owner", rows)
        home_start = read("docs/index.html").index('<div id="home"')
        home_end = read("docs/index.html").index("<!-- BOT TERMINAL -->")
        self.assertNotIn("more-alerts", read("docs/index.html")[home_start:home_end])


if __name__ == "__main__":
    unittest.main()
