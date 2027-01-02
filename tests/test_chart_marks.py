"""Tests for the asset screen read-only chart tools:

  * TradingView symbol and timeframe mapping
  * recorded trade -> entry/stop/exit/take-profit mark mapping
  * missing stop draws no stop line
  * ruler maths and ATR
  * the chart UI and widget section exist for bots with trades and with none
"""

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
sys.path.insert(0, ROOT)

import ledger  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402


class ChartMarksUnitTests(unittest.TestCase):
    @unittest.skipUnless(NODE, "node is not installed here; chart mark unit tests are not run")
    def test_node_chart_marks_unit_tests_pass(self):
        proc = subprocess.run([NODE, os.path.join(ROOT, "tests", "chart_marks_unit.js")],
                              cwd=ROOT, capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            raise AssertionError("chart marks unit tests failed:\n" + proc.stdout[-3000:] + "\n" + proc.stderr[-3000:])
        self.assertIn("chart marks tests passed", proc.stdout)


class ChartUiTests(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as fh:
            return fh.read()

    def test_tv_widget_section_and_labels(self):
        html = self.read("index.html")
        js = self.read("app.js")
        for token in ('id="tv-chart-card"', 'id="tv-chart-widget"', 'id="tv-expand"',
                      'id="tv-chart-meta"', "Venue chart", "Data from TradingView",
                      "This is the venue's own chart, not our recorded ticks",
                      "Measure is in the drawing toolbar", "Our recorded chart"):
            self.assertIn(token, html, token)
        for token in ("function renderTradingView", "embed-widget-advanced-chart.js",
                      "hide_side_toolbar: false", "studies: []", "withdateranges: true",
                      "autosize: true", "s3.tradingview.com", "renderTradingView(b)",
                      "tv-chart-widget", "tv-expand", "TradingView"):
            self.assertIn(token, js, token)
        # The chart helper loads before app.js; the existing app stays in place.
        self.assertLess(html.index("chart-marks.js?v=1"), html.index("app.js?v=36"))
        self.assertIn("backtest-engine.js?v=6", html)

    def test_ruler_and_marks_controls_exist(self):
        html = self.read("index.html")
        js = self.read("app.js")
        css = self.read("style.css")
        for token in ('id="asset-ruler-toggle"', 'id="asset-ruler-readout"',
                      'id="asset-ruler-overlay"', 'id="asset-chart-wrap"',
                      'id="asset-marks-toggle"', 'id="asset-marks-empty"',
                      'class="marks-legend', "Long entry", "Short entry", "Stop", "Take profit",
                      "Show bot marks"):
            self.assertIn(token, html, token)
        for token in ("function drawRulerOverlay", "function rulerPointFromEvent",
                      "rulerStats", "computeAtr", "showMarks", "ChartMarks",
                      "mark-entry", "mark-short", "mark-long", "mark-exit", "mark-line",
                      "asset-marks-toggle", "asset-ruler-toggle", "tv-expand",
                      "No recorded trades", "resetRulerMeasurement", "Escape"):
            self.assertIn(token, js, token)
        for token in (".tv-chart-card.expanded", ".tv-widget-wrap", ".asset-ruler-overlay",
                      ".asset-chart-wrap.ruler-on", ".asset-tool-row", ".marks-legend",
                      ".mk-dot.long", ".mk-dot.short", ".mk-line.stop", ".mk-line.target",
                      "min-height: 44px"):
            self.assertIn(token, css, token)

    def test_widget_and_empty_marks_work_for_bot_with_trades_and_without(self):
        # widgetConfig is pure and returns the same venue chart shape for both.
        script = r"""
        const CM = require('./docs/chart-marks.js');
        const traded = { id:'a', market:'crypto', data_source:'binance', symbols:['BTC/USD'], timeframe:'4h',
          recent_trades:[{ id:'t1', pair:'BTC/USD', side:'long', entry_price:50000, entry_time:'2027-01-02T04:00:00Z',
            stop_price:49000, exit_price:51000, exit_time:'2027-01-02T08:00:00Z', exit_kind:'trend_break', marks:[] }],
          open_positions:[] };
        const empty = { id:'b', market:'crypto', data_source:'binance', symbols:['BTC/USD'], timeframe:'1d',
          recent_trades:[], open_positions:[] };
        const a = CM.widgetConfig(traded), b = CM.widgetConfig(empty);
        if (a.symbol !== 'BINANCE:BTCUSDT' || a.interval !== '240' || a.tradeCount !== 1) process.exit(2);
        if (b.symbol !== 'BINANCE:BTCUSDT' || b.interval !== 'D' || b.tradeCount !== 0) process.exit(3);
        if (!b.emptyMarksText || a.emptyMarksText) process.exit(4);
        console.log('both widget configs ok');
        """
        if not NODE:
            self.skipTest("node is not installed here")
        proc = subprocess.run([NODE, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("both widget configs ok", proc.stdout)
        js = self.read("app.js")
        # The widget is rendered before any trade-dependent chart branch; the
        # marks area shows a plain empty line when there are no marks.
        self.assertIn("renderTradingView(b);", js)
        self.assertIn("No recorded trades for ", js)
        self.assertIn("marks: marks, showMarks: assetState.showMarks !== false", js)


class SnapshotChartFieldTests(unittest.TestCase):
    def test_snapshot_exposes_recorded_stop_and_take_profit(self):
        now = dt.datetime(2027, 1, 2, 12, 0, tzinfo=dt.timezone.utc)
        iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        state = ledger.new_state(iso, 10000.0)
        pos, msg = ledger.open_position(state, "BTC/USD", 50000.0, iso, 1, "test",
                                        stop=49000.0, side="long", leverage=1.0, take_profit=52000.0)
        self.assertIsNotNone(pos, msg)
        tmp = tempfile.mkdtemp(prefix="paperbot-chart-")
        self.addCleanup(lambda: shutil.rmtree(tmp, True))
        paths = runner.Paths(tmp)
        os.makedirs(os.path.dirname(paths.bot_state("crypto-btc")), exist_ok=True)
        with open(paths.bot_state("crypto-btc"), "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        bot = registry.normalise_bot({
            "id": "crypto-btc", "name": "Crypto BTC", "market": "crypto",
            "symbol": "BTC/USD", "data_source": "binance", "timeframe": "4h",
            "enabled": True, "wallet": 10000, "profile": "crypto", "leverage": 1, "leverage_max": 5,
        })
        snap = runner.bot_snapshot(bot, paths, now)
        opened = snap["open_positions"][0]
        self.assertEqual(opened["stop_price"], 49000.0)
        self.assertEqual(opened["take_profit"], 52000.0)
        self.assertEqual(opened["entry_candle"], pos["entry_candle"])


if __name__ == "__main__":
    unittest.main()
