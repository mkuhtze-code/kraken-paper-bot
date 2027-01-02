"""Tests for the dashboard control panel: create fields, live edit, switch rule, delete archive."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import ledger  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402

NOW = dt.datetime(2026, 12, 31, 12, 0, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())


def iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_bot(**extra):
    raw = {
        "id": "crypto-sol-15m", "name": "Crypto SOL 15m", "market": "crypto",
        "symbol": "SOL/USD", "data_source": "kraken", "timeframe": "15m",
        "enabled": True, "wallet": 5000, "profile": "crypto",
        "leverage": 2, "leverage_max": 5, "risk_mode": "usd", "risk_value": 250,
        "maker_entry": True, "slippage_mode": "measured",
        "duration_days": 7, "loss_cap_usd": 300,
    }
    raw.update(extra)
    return registry.normalise_bot(raw)


def open_state(bot, pair="XRP/USD", when=None):
    when = when or (NOW - dt.timedelta(hours=2))
    state = ledger.new_state(iso(when), bot["wallet"])
    state.update({
        "cash": 9000.0,
        "positions": {pair: {
            "qty": 100.0, "entry_price": 1.0, "margin": 100.0, "notional": 100.0,
            "side": "long", "leverage": 1.0, "stop_price": 0.9, "liquidation_price": None,
            "entry_fee": 0.1, "entry_time": iso(when), "last_price": 1.05,
            "risk_amount": 10.0, "risk_pct_of_equity": 0.1, "entry_reason": "test fixture",
            "fee_mode": "taker", "entry_candle": 1,
        }},
        "market": {pair: {"price": 1.05, "close": 1.05}},
        "run_started_at": iso(when), "run_started_ts": int(when.timestamp()),
        "run_start_equity": float(bot["wallet"]),
        "equity_curve": [
            {"t": iso(when), "ts": int(when.timestamp()), "e": float(bot["wallet"])},
            {"t": iso(NOW), "ts": TS, "e": 9050.0},
        ],
    })
    return state


def make_paths(tmp, *bots):
    os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
    paths = runner.Paths(tmp)
    registry.save_registry({"version": 1, "bots": list(bots)}, paths.registry)
    return paths


class CreateWithNewFieldsTests(unittest.TestCase):
    def test_delete_removes_the_bot_at_once_and_refetches_until_the_next_tick(self):
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        self.assertIn("paperbot_deleted_ids", js)
        self.assertIn("function markDeleted(", js)
        self.assertIn("function filterDeletedBots(", js)
        self.assertIn("markDeleted(bid);", js)
        self.assertIn("load();", js)
        self.assertIn("Fee model: ", js)
        self.assertIn("prices from ", js)

    def test_new_bot_with_risk_leverage_fee_and_slippage_fields(self):
        bot = new_bot()
        self.assertEqual(bot["risk_mode"], "usd")
        self.assertEqual(bot["risk_value"], 250.0)
        self.assertEqual(bot["leverage"], 2)
        self.assertEqual(bot["leverage_max"], 5)
        self.assertTrue(bot["maker_entry"])
        self.assertEqual(bot["slippage_mode"], "measured")
        self.assertEqual(bot["wallet"], 5000.0)
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, bot)
            back = registry.load_registry(paths.registry)["bots"][0]
            self.assertEqual(back["risk_mode"], "usd")
            self.assertEqual(back["risk_value"], 250.0)
            self.assertEqual(back["leverage"], 2)
            self.assertTrue(back["maker_entry"])
            self.assertEqual(back["slippage_mode"], "measured")

    def test_create_rejects_bad_values_like_the_runner(self):
        bad = [
            {"leverage": 0}, {"leverage": 51}, {"leverage": 6}, {"leverage": "lots"},
            {"risk_mode": "pct", "risk_value": 0.5}, {"risk_mode": "pct", "risk_value": 0},
            {"risk_mode": "usd", "risk_value": -1}, {"risk_mode": "lots"},
            {"maker_entry": "yes"}, {"slippage_mode": "lots"}, {"wallet": 0},
        ]
        for extra in bad:
            with self.assertRaises(registry.RegistryError, msg=str(extra)):
                new_bot(**extra)

    def test_dashboard_form_has_the_new_fields_and_defaults(self):
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        for token in ("new-risk-mode", "new-risk-value", "new-leverage", "new-fee-mode", "new-slippage-mode",
                      "new-risk-value\" type=\"number\" inputmode=\"decimal\" min=\"0.01\" step=\"0.1\" value=\"1\"",
                      "new-fee-mode\"><option value=\"taker\"", "new-slippage-mode\"><option value=\"none\""):
            self.assertIn(token, html, token)
        for token in ("risk_mode", "risk_value", "leverage_max", "maker_entry", "slippage_mode",
                      "validateCommonFields", "risk per trade", "Contents read/write"):
            self.assertIn(token.lower(), js.lower(), token)


class EditFieldsTests(unittest.TestCase):
    def test_edit_all_fields_keeps_record_and_logs_changes(self):
        bot = new_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, bot)
            old_when = NOW - dt.timedelta(hours=3)
            recs = runner.tick_bot(bot, paths, old_when, int(old_when.timestamp()), {})
            state = runner.load_state(paths.bot_state(bot["id"]), iso(old_when), bot["wallet"])
            state["trades"] = [{
                "pair": "SOL/USD", "side": "long", "qty": 1.0, "leverage": 1.0,
                "entry_price": 100.0, "entry_time": iso(old_when), "exit_price": 112.0,
                "exit_time": iso(old_when), "exit_kind": "trend_break", "exit_reason": "test exit",
                "entry_reason": "test entry", "pnl": 12.0, "pnl_pct": 12.0, "fees": 0.1,
            }]
            state["cash"] = 5012.0
            runner.save_state(paths.bot_state(bot["id"]), state)

            # The owner edits many fields at once in data/bots.json.
            doc = registry.load_registry(paths.registry)
            entry = {k: v for k, v in doc["bots"][0].items()}
            entry.update({
                "name": "Crypto SOL 1h", "symbols": ["ETH/USD"], "timeframe": "1h",
                "wallet": 7500, "duration_days": 14, "loss_cap_usd": 400,
                "risk_mode": "pct", "risk_value": 0.02, "leverage": 3,
                "maker_entry": False, "slippage_mode": "none",
            })
            stripped = dict(entry)
            stripped["symbol"] = entry["symbols"][0]
            stripped.pop("symbols")
            edited = registry.normalise_bot(stripped)
            paths = make_paths(tmp, edited)

            recs2 = runner.tick_bot(edited, paths, NOW, TS, {})
            state2 = runner.load_state(paths.bot_state(bot["id"]), iso(NOW), bot["wallet"])
            # Record and equity history kept: no reset.
            self.assertEqual(state2["trades"][0]["pnl"], 12.0)
            self.assertAlmostEqual(state2["cash"], 5012.0, places=2)
            self.assertGreaterEqual(len(state2["equity_curve"]), 2)
            snaps = runner.bot_snapshot(edited, paths, NOW)
            self.assertTrue(1 <= len(snaps["recent_changes"]) <= 5)
            changes = {c["field"]: c for c in state2["config_changes"]}
            for field in ("name", "symbols", "timeframe", "wallet", "duration_days", "loss_cap_usd",
                          "risk_mode", "risk_value", "leverage", "maker_entry", "slippage_mode"):
                self.assertIn(field, changes, field)
                self.assertIn("time", changes[field])
                self.assertIn("old", changes[field])
                self.assertIn("new", changes[field])
            self.assertEqual(changes["symbols"]["old"], ["SOL/USD"])
            self.assertEqual(changes["symbols"]["new"], ["ETH/USD"])
            self.assertEqual(changes["timeframe"]["new"], "1h")
            self.assertAlmostEqual(changes["risk_value"]["new"], 0.02, places=4)
            self.assertEqual(changes["leverage"]["new"], 3)
            self.assertTrue(any(r["action"] == "EDIT" for r in recs2))
            self.assertTrue(recs and recs is not None)

    def test_edit_invalid_values_are_rejected_by_registry(self):
        bot = new_bot()
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, bot)
            raw = {"id": bot["id"], "name": "X", "market": "crypto", "symbol": "SOL/USD",
                   "timeframe": "15m", "wallet": 5000, "leverage": 1}
            bad_edits = [
                {"timeframe": "2m"}, {"symbol": "NOPE/USD"}, {"wallet": 0},
                {"duration_days": -1}, {"loss_cap_usd": 0}, {"risk_mode": "pct", "risk_value": 0.5},
                {"risk_value": 0}, {"leverage": 0}, {"leverage": 9}, {"maker_entry": "x"},
                {"slippage_mode": "bad"},
            ]
            for edit in bad_edits:
                with self.assertRaises(registry.RegistryError, msg=str(edit)):
                    registry.normalise_bot(dict(raw, **edit))
            # Valid edit still loads.
            self.assertEqual(registry.load_registry(paths.registry)["bots"][0]["id"], bot["id"])

    def test_symbol_change_with_open_trade_closes_at_market_then_switches(self):
        bot = new_bot(symbol="XRP/USD", slippage_mode="measured")
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, bot)
            state = open_state(bot, "XRP/USD")
            state["config"] = runner._config_values(bot)
            runner.save_state(paths.bot_state(bot["id"]), state)

            edited = new_bot(symbol="SOL/USD", slippage_mode="measured")
            recs = runner.tick_bot(edited, paths, NOW, TS, {})
            saved = runner.load_state(paths.bot_state(bot["id"]), iso(NOW), bot["wallet"])
            self.assertNotIn("XRP/USD", saved["positions"])
            self.assertEqual(len(saved["trades"]), 1)
            trade = saved["trades"][0]
            self.assertEqual(trade["pair"], "XRP/USD")
            self.assertEqual(trade["exit_kind"], "config_change")
            self.assertIn("SETTING CHANGE EXIT", trade["exit_reason"])
            self.assertIn("asset changed", trade["exit_reason"])
            # Normal taker fee and measured slippage are applied on the exit.
            self.assertGreater(trade["exit_fee"], 0)
            self.assertGreater(trade["slippage_usd"], 0)
            self.assertIn("normal fee", trade["exit_reason"])
            self.assertTrue(any(r["action"] == "SWITCH" for r in recs))
            # Equity history and the closed trade record are kept.
            self.assertTrue(saved["trades"])
            snaps = runner.bot_snapshot(edited, paths, NOW)
            fields = [c["field"] for c in snaps["recent_changes"]]
            self.assertIn("symbols", fields)

    def test_timeframe_change_with_open_trade_closes_at_market_then_switches(self):
        bot = new_bot(symbol="XRP/USD", timeframe="15m", slippage_mode="none")
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, bot)
            state = open_state(bot, "XRP/USD")
            state["config"] = runner._config_values(bot)
            runner.save_state(paths.bot_state(bot["id"]), state)

            edited = new_bot(symbol="XRP/USD", timeframe="1h", slippage_mode="none")
            recs = runner.tick_bot(edited, paths, NOW, TS, {})
            saved = runner.load_state(paths.bot_state(bot["id"]), iso(NOW), bot["wallet"])
            self.assertNotIn("XRP/USD", saved["positions"])
            self.assertEqual(saved["trades"][0]["exit_kind"], "config_change")
            self.assertIn("timeframe changed from 15m to 1h", saved["trades"][0]["exit_reason"])
            self.assertGreater(saved["trades"][0]["exit_fee"], 0)
            self.assertTrue(any(r["action"] == "SWITCH" for r in recs))

    def test_edit_without_symbol_or_timeframe_change_keeps_open_trade(self):
        bot = new_bot(symbol="XRP/USD", timeframe="15m")
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, bot)
            state = open_state(bot, "XRP/USD")
            state["config"] = runner._config_values(bot)
            runner.save_state(paths.bot_state(bot["id"]), state)

            edited = new_bot(symbol="XRP/USD", timeframe="15m", name="Renamed", leverage=3)
            runner.tick_bot(edited, paths, NOW, TS, {})
            saved = runner.load_state(paths.bot_state(bot["id"]), iso(NOW), bot["wallet"])
            self.assertIn("XRP/USD", saved["positions"])

    def test_dashboard_edit_card_has_all_fields_and_delete_confirm(self):
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        for token in ("bot-edit-name", "bot-edit-symbol", "bot-edit-timeframe", "bot-edit-wallet",
                      "bot-edit-duration", "bot-edit-cap", "bot-edit-risk-mode", "bot-edit-risk-value",
                      "bot-edit-leverage", "bot-edit-fee-mode", "bot-edit-slippage-mode",
                      "bot-recent-changes", "bot-delete-btn", "bot-delete-confirm",
                      "bot-delete-confirm-btn", "bot-delete-cancel-btn", "openDeleteConfirm",
                      "deleteBotNow", "data/deleted/", "will close at market at the next check"):
            self.assertIn(token, html + js, token)
        for token in ("The GitHub token is missing or lacks Contents read/write", "github.com/settings/personal-access-tokens/new"):
            self.assertIn(token, html + js, token)


class DeleteBotTests(unittest.TestCase):
    def test_delete_removes_from_list_and_archives_state_and_open_trade(self):
        a = new_bot(id="bot-a")
        b = new_bot(id="bot-b", symbol="XRP/USD")
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, a, b)
            state = open_state(b, "XRP/USD")
            runner.save_state(paths.bot_state("bot-b"), state)
            os.makedirs(paths.bot_dir("bot-b"), exist_ok=True)
            with open(paths.bot_log("bot-b"), "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"action": "BUY", "pair": "XRP/USD"}) + "\n")

            archive = registry.delete_bot("bot-b", root=tmp, now=TS)
            self.assertEqual(os.path.relpath(archive, tmp).replace(os.sep, "/"),
                             "data/deleted/bot-b-20261231T120000Z")
            ids = [x["id"] for x in registry.load_registry(paths.registry)["bots"]]
            self.assertEqual(ids, ["bot-a"])
            # Archive keeps state, log and the open trade record.
            self.assertTrue(os.path.exists(os.path.join(archive, "state.json")))
            self.assertTrue(os.path.exists(os.path.join(archive, "log.jsonl")))
            with open(os.path.join(archive, "open_positions.json"), encoding="utf-8") as fh:
                open_positions = json.load(fh)
            self.assertEqual(open_positions[0]["pair"], "XRP/USD")
            self.assertEqual(open_positions[0]["entry_price"], 1.0)
            self.assertTrue(os.path.exists(os.path.join(archive, "deleted.json")))
            # The original folder is moved, not left behind.
            self.assertFalse(os.path.exists(paths.bot_dir("bot-b")))

    def test_delete_never_removes_the_last_bot(self):
        only = new_bot(id="only-bot")
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_paths(tmp, only)
            with self.assertRaises(registry.RegistryError):
                registry.delete_bot("only-bot", root=tmp, now=TS)
            self.assertEqual(len(registry.load_registry(paths.registry)["bots"]), 1)

    def test_delete_archives_even_when_bot_never_ticked(self):
        a = new_bot(id="bot-a")
        b = new_bot(id="bot-b")
        with tempfile.TemporaryDirectory() as tmp:
            make_paths(tmp, a, b)
            archive = registry.delete_bot("bot-b", root=tmp, now=TS)
            self.assertTrue(os.path.isdir(archive))
            self.assertTrue(os.path.exists(os.path.join(archive, "open_positions.json")))

    def test_docs_cover_edit_fields_delete_archive_and_switch_rule(self):
        for name in ("PLATFORM.md", "MCP.md"):
            doc = open(os.path.join(ROOT, "docs", name), encoding="utf-8").read()
            for token in ("data/deleted/<id>-<timestamp>/", "open_positions.json", "SETTING CHANGE EXIT",
                          "paper_bot_delete_bot", "slippage_mode", "maker_entry", "risk_value"):
                self.assertIn(token, doc, f"{token} missing from {name}")


class StrategyLibraryUiTests(unittest.TestCase):
    def test_registry_is_single_source_for_create_edit_backtest_and_docs(self):
        base = os.path.join(ROOT, "docs")
        app = open(os.path.join(base, "app.js"), encoding="utf-8").read()
        bt = open(os.path.join(base, "backtest.js"), encoding="utf-8").read()
        index = open(os.path.join(base, "index.html"), encoding="utf-8").read()
        bt_html = open(os.path.join(base, "backtest.html"), encoding="utf-8").read()
        for js in (app, bt):
            self.assertIn("data/strategies.json", js)
        self.assertIn('id="new-strategy"', index)
        self.assertIn('id="new-strategy-settings"', index)
        self.assertIn('id="new-strategy-status"', index)
        self.assertIn('id="bot-edit-strategy"', index)
        self.assertIn('id="bot-edit-strategy-settings"', index)
        self.assertIn("function renderStrategyFields", app)
        self.assertIn("function readStrategyFields", app)
        self.assertIn("function strategyChoices", app)
        self.assertIn('id="strategy-pick"', bt_html)
        self.assertIn('id="strategy-status"', bt_html)
        self.assertIn("function populateStrategies", bt)
        self.assertIn("function strategyBlocker", bt)
        self.assertIn("st.status_line", bt)
        self.assertIn("status_line", app)

    def test_docs_carry_honest_status_labels(self):
        lib = open(os.path.join(ROOT, "docs", "STRATEGY_LIBRARY.md"), encoding="utf-8").read()
        settings = open(os.path.join(ROOT, "docs", "RULE_SETTINGS.md"), encoding="utf-8").read()
        readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
        for label in ("passed on unseen data", "rejected", "not tested yet"):
            self.assertIn(label, lib)
        self.assertIn("Status: rejected", lib.replace("**Status: rejected.**", "Status: rejected"))
        self.assertIn("passed on unseen data", lib)
        self.assertIn("docs/STRATEGY_LIBRARY.md", readme)
        self.assertIn("docs/RULE_SETTINGS.md", readme)
        for token in ("ma_period", "exit_ma", "breakout", "stop_mode", "stop_value",
                      "atr_period", "slippage_mode", "fee follows the venue"):
            self.assertIn(token, settings)

    def test_old_bot_without_strategy_key_keeps_trend_rule(self):
        bot = new_bot()
        self.assertEqual(bot["strategy"], "trend")
        self.assertEqual(bot["strategy_id"], "trend-breakout")
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        self.assertIn('if (eng === "daytrade") return "daytrade";', js)
        self.assertIn('if (eng === "orb") return "orb";', js)
        self.assertIn('return (STRATEGY_DOC && STRATEGY_DOC.default_strategy) || "trend-breakout";', js)

    def test_auto_tune_and_search_follow_the_chosen_strategy_only(self):
        auto = open(os.path.join(ROOT, "docs", "auto-tune.js"), encoding="utf-8").read()
        search = open(os.path.join(ROOT, "docs", "backtest-search.js"), encoding="utf-8").read()
        app = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        bt = open(os.path.join(ROOT, "docs", "backtest.js"), encoding="utf-8").read()
        self.assertIn("strategyId", auto)
        self.assertIn("strategyId", search)
        self.assertIn("trend-volume-gated", search)
        self.assertIn("strategyId: sid", app)
        self.assertIn("strategyId: state.strategyId", bt)


if __name__ == "__main__":
    unittest.main()


class WinRateDisplayTests(unittest.TestCase):
    def test_app_js_has_win_rate_helper_on_bot_cards(self):
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        for token in ("function winRateInfo(", "botcard-win", "small sample", " (", "closed_trades"):
            self.assertIn(token, js, token)
        self.assertNotIn("app.js?v=29", html)
        self.assertIn("app.js?v=40", html)

    def test_win_rate_helper_outputs_zero_trades_and_small_sample_count(self):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        r = subprocess.run([node, os.path.join(ROOT, "tests", "win_rate_unit.js")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("win_rate_unit OK", r.stdout)


class WaitingLineTests(unittest.TestCase):
    def test_app_js_has_waiting_line_on_cards_and_bot_page(self):
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        for token in ("function waitingInfo(", "function waitSegment(", "botcard-waiting", "waitingInfo(b)"):
            self.assertIn(token, js, token)
        self.assertIn('id="bot-waiting"', html)
        self.assertIn("app.js?v=40", html)

    def test_waiting_line_helper_outputs_real_check_text(self):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        r = subprocess.run([node, os.path.join(ROOT, "tests", "waiting_unit.js")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("waiting_unit OK", r.stdout)
