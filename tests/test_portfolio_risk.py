"""Pool-level portfolio risk: guard limits, kill switch, reset, exposure view."""

import copy
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import ledger  # noqa: E402
import pool  # noqa: E402
import portfolio  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402
import tests.test_runner as tr  # noqa: E402

NOW = tr.NOW


def _position(qty, entry, stop, side="long", notional=None):
    return {"pair": "BTC/USD", "side": side, "qty": qty, "entry_price": entry,
            "last_price": entry, "stop_price": stop, "risk_amount": qty * abs(entry - stop),
            "notional": qty * entry if notional is None else notional}


def _bot_state(start=10000.0, cash=None, positions=None, market=None):
    state = ledger.new_state("2027-01-01T00:00:00Z", start)
    state["cash"] = start if cash is None else cash
    state["positions"] = positions or {}
    state["market"] = market or {}
    return state


def _bots_and_pool(allocations):
    bots = []
    for bid in allocations:
        bots.append({"id": bid, "name": bid, "market": "crypto", "symbols": ["BTC/USD"],
                     "data_source": "kraken", "enabled": True, "wallet": 10000})
    pool_doc = {"version": 1, "total": 50000.0, "allocations": dict(allocations)}
    return bots, pool_doc


class SnapshotAndGuardTests(unittest.TestCase):
    def setUp(self):
        self.state_doc = portfolio.default_state()

    def _snapshot(self, states, allocations, limits=None, state_doc=None):
        bots, pool_doc = _bots_and_pool(allocations)
        sd = copy.deepcopy(state_doc or self.state_doc)
        if limits:
            sd["limits"].update(limits)
        return portfolio.build_snapshot(pool_doc, bots, states, state_doc=sd, now=NOW), sd

    def test_snapshot_sums_equity_risk_gross_and_crypto_count_from_one_source(self):
        # starting 20000, cash 9000 + positions 11000 = raw equity 20000, so P/L 0.
        states = {"b1": _bot_state(start=20000.0, cash=9000.0, positions={
            "BTC/USD": _position(100, 100.0, 90.0),
            "NVDA/USD": _position(10, 100.0, 95.0),
        })}
        snap, _ = self._snapshot(states, {"b1": 10000.0})
        # free cash 40000 + slice equity (10000 + (20000 - 20000)) = 50000
        self.assertAlmostEqual(snap["pool_equity"], 50000.0, places=2)
        self.assertAlmostEqual(snap["open_risk_usd"], 1000.0 + 50.0, places=2)
        self.assertAlmostEqual(snap["gross_notional_usd"], 11000.0, places=2)
        self.assertEqual(snap["crypto_group_count"], 1)
        self.assertEqual(snap["limits"]["max_pool_risk_pct"], 3.0)
        self.assertEqual(snap["limits"]["max_crypto_positions"], 3)
        self.assertEqual(snap["limits"]["max_gross_pct"], 40.0)
        self.assertEqual(len(snap["positions"]), 2)
        self.assertAlmostEqual(snap["usage"]["risk"]["allowed_usd"], 50000.0 * 0.03, places=2)
        self.assertAlmostEqual(snap["usage"]["gross"]["allowed_usd"], 50000.0 * 0.40, places=2)

    def test_risk_limit_blocks_over_and_allows_under(self):
        # Existing position risks 1000. Pool equity 50000, 3% allowed = 1500.
        states = {"b1": _bot_state(start=10000.0, cash=0.0, positions={"BTC/USD": _position(100, 100.0, 90.0)})}
        snap, sd = self._snapshot(states, {"b1": 10000.0})
        self.assertAlmostEqual(snap["pool_equity"], 50000.0, places=2)
        bot = {"id": "b2", "name": "Bot 2"}
        # New risk 600 -> total 1600 > 1500: blocked.
        blocked = portfolio.check_entry(snap, bot, "ETH/USD", "long", 100.0, 94.0, 100, 10000.0, sd)
        self.assertFalse(blocked["ok"])
        self.assertIn("max pool risk", blocked["reason"])
        # New risk 400 -> total 1400 <= 1500: allowed.
        allowed = portfolio.check_entry(snap, bot, "ETH/USD", "long", 100.0, 96.0, 100, 10000.0, sd)
        self.assertTrue(allowed["ok"], allowed["reason"])

    def test_crypto_group_limit_blocks_over_and_allows_under(self):
        positions = {
            "BTC/USD": _position(10, 100.0, 99.9, notional=1000.0),
            "ETH/USD": _position(10, 100.0, 99.9, notional=1000.0),
            "XRP/USD": _position(10, 100.0, 99.9, notional=1000.0),
        }
        states = {"b1": _bot_state(cash=9000.0, positions=positions)}
        snap, sd = self._snapshot(states, {"b1": 10000.0})
        bot = {"id": "b2", "name": "Bot 2"}
        blocked = portfolio.check_entry(snap, bot, "SOL/USD", "long", 100.0, 99.9, 10, 1000.0, sd)
        self.assertFalse(blocked["ok"])
        self.assertIn("max open crypto positions", blocked["reason"])
        # A non-correlated symbol does not add to the crypto group count.
        allowed = portfolio.check_entry(snap, bot, "NVDA/USD", "long", 100.0, 99.9, 10, 1000.0, sd)
        self.assertTrue(allowed["ok"], allowed["reason"])
        # Two crypto positions: a third correlated entry is allowed.
        states2 = {"b1": _bot_state(cash=9000.0, positions={
            "BTC/USD": positions["BTC/USD"], "ETH/USD": positions["ETH/USD"]})}
        snap2, sd2 = self._snapshot(states2, {"b1": 10000.0})
        allowed2 = portfolio.check_entry(snap2, bot, "SOL/USD", "long", 100.0, 99.9, 10, 1000.0, sd2)
        self.assertTrue(allowed2["ok"], allowed2["reason"])

    def test_gross_limit_blocks_over_and_allows_under(self):
        states = {"b1": _bot_state(start=30000.0, cash=12000.0, positions={
            "BTC/USD": _position(180, 100.0, 99.0, notional=18000.0)})}
        snap, sd = self._snapshot(states, {"b1": 10000.0})  # pool equity 50000, 40% = 20000
        bot = {"id": "b2", "name": "Bot 2"}
        blocked = portfolio.check_entry(snap, bot, "NVDA/USD", "long", 100.0, 99.0, 30, 3000.0, sd)
        self.assertFalse(blocked["ok"])
        self.assertIn("max gross", blocked["reason"])
        allowed = portfolio.check_entry(snap, bot, "NVDA/USD", "long", 100.0, 99.0, 10, 1000.0, sd)
        self.assertTrue(allowed["ok"], allowed["reason"])

    def test_limits_come_from_state_file_and_validate(self):
        state = portfolio.update_limits(portfolio.default_state(), max_pool_risk=2, max_gross=25,
                                        max_open_crypto_positions=2)
        self.assertEqual(state["limits"]["max_pool_risk_pct"], 2.0)
        self.assertEqual(state["limits"]["max_gross_pct"], 25.0)
        self.assertEqual(state["limits"]["max_crypto_positions"], 2)
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.update_limits(state, max_pool_risk=-1)
        with self.assertRaises(portfolio.PortfolioError):
            portfolio.update_limits(state, max_crypto_positions=1.5)

    def test_kill_switch_state_transitions_trigger_once_and_reset(self):
        sd = portfolio.default_state()
        sd, triggered = portfolio.apply_equity_check(sd, 50000.0, 50000.0, now=NOW)
        self.assertFalse(triggered)
        self.assertEqual(sd["high_water_equity"], 50000.0)
        sd, triggered = portfolio.apply_equity_check(sd, 44001.0, 50000.0, now=NOW)
        self.assertFalse(triggered)  # 11.998% fall: below 12%
        sd, triggered = portfolio.apply_equity_check(sd, 44000.0, 50000.0, now=NOW)
        self.assertTrue(triggered)
        self.assertTrue(sd["kill_switch"]["active"])
        sd, triggered_again = portfolio.apply_equity_check(sd, 43000.0, 50000.0, now=NOW)
        self.assertFalse(triggered_again)
        self.assertTrue(sd["kill_switch"]["active"])
        sd, was = portfolio.reset_kill_switch(sd, 43000.0, now=NOW, reset_by="owner")
        self.assertTrue(was)
        self.assertFalse(sd["kill_switch"]["active"])
        self.assertEqual(sd["high_water_equity"], 43000.0)


class RunnerGuardIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="paperbot-portfolio-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop("AI_API_KEY", None)

    def _paths(self, allocations):
        bots = [tr.bot(bid, "crypto", sym, "kraken", "crypto-btceth-v2")
                for bid, sym in allocations]
        paths = tr.make_paths(self.tmp, bots)
        doc = {"version": 1, "total": 50000.0,
               "allocations": {b["id"]: 10000.0 for b in bots}}
        pool.save_pool(doc, paths.pool)
        return paths, bots

    def _source(self, symbols):
        k = tr.FakeKraken()
        k.prices = {s: 230.0 for s in symbols}
        k.candles_by = {s: tr.uptrend4h() for s in symbols}
        return {"kraken": k}

    def _fill_next_4h(self, sources):
        """Advance every crypto symbol by one closed 4h candle so pending entries fill."""
        k = sources["kraken"]
        for sym in list(k.candles_by):
            bars = list(k.candles_by[sym])
            k.candles_by[sym] = bars + [tr.next_4h_bar(bars[-1])]
            k.prices[sym] = k.candles_by[sym][-1]["c"]
        return sources

    def test_crypto_limit_blocks_fourth_entry_and_shows_it_on_dashboard(self):
        paths, bots = self._paths([("bot-btc", "BTC/USD"), ("bot-eth", "ETH/USD"),
                                   ("bot-xrp", "XRP/USD"), ("bot-sol", "SOL/USD")])
        sources = self._source(["BTC/USD", "ETH/USD", "XRP/USD", "SOL/USD"])
        recs = runner.run_once(sources=sources, paths=paths, now=NOW, news_opener=tr.OfflineNews())
        # Signals queue next-open entries; the guard runs when the orders fill at the next 4h open.
        self._fill_next_4h(sources)
        recs = recs + runner.run_once(sources=sources, paths=paths, now=NOW + dt.timedelta(hours=4),
                                      news_opener=tr.OfflineNews())
        states = {b["id"]: json.load(open(paths.bot_state(b["id"]))) for b in bots}
        opened = [bid for bid, st in states.items() if st["positions"]]
        self.assertEqual(len(opened), 3)
        self.assertEqual(states["bot-sol"]["positions"], {})
        blocks = [r for r in recs if r.get("action") == "POOL_BLOCK"]
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["bot"], "bot-sol")
        self.assertIn("max open crypto positions", blocks[0]["reason"])
        logs = tr.read_jsonl(paths.bot_log("bot-sol"))
        self.assertTrue(any(r.get("action") == "POOL_BLOCK" for r in logs))
        pdoc = portfolio.load_state(paths.portfolio)
        self.assertEqual(len(pdoc["blocked_entries"]), 1)
        self.assertEqual(pdoc["blocked_entries"][0]["bot_id"], "bot-sol")
        self.assertIn("max open crypto positions", pdoc["blocked_entries"][0]["reason"])
        reg = registry.load_registry(paths.registry)
        d = runner.build_dashboard(reg, paths, NOW)
        self.assertEqual(d["portfolio"]["crypto_group_count"], 3)
        self.assertEqual(len(d["portfolio"]["positions"]), 3)
        self.assertEqual(d["portfolio"]["limits"]["max_crypto_positions"], 3)
        self.assertEqual(len(d["portfolio"]["blocked_entries"]), 1)
        # Dashboard exposure comes from the same snapshot function.
        direct = runner._portfolio_snapshot(paths, reg, NOW)
        for key in ("pool_equity", "open_risk_usd", "gross_notional_usd", "crypto_group_count",
                    "positions", "usage", "limits"):
            self.assertEqual(d["portfolio"][key], direct[key], key)

    def test_three_crypto_entries_under_limit_all_fill_unchanged(self):
        paths, bots = self._paths([("bot-btc", "BTC/USD"), ("bot-eth", "ETH/USD"),
                                   ("bot-xrp", "XRP/USD")])
        before = {}
        sources = self._source(["BTC/USD", "ETH/USD", "XRP/USD"])
        recs = runner.run_once(sources=sources, paths=paths, now=NOW, news_opener=tr.OfflineNews())
        self._fill_next_4h(sources)
        recs = recs + runner.run_once(sources=sources, paths=paths, now=NOW + dt.timedelta(hours=4),
                                      news_opener=tr.OfflineNews())
        self.assertFalse([r for r in recs if r.get("action") == "POOL_BLOCK"])
        for b in bots:
            st = json.load(open(paths.bot_state(b["id"])))
            self.assertEqual(len(st["positions"]), 1)
            pos = next(iter(st["positions"].values()))
            # Existing sizing is unchanged: 1% of the $10,000 slice is at risk at the stop.
            self.assertAlmostEqual(pos["risk_amount"], 100.0, delta=1.0)
            self.assertGreater(pos["notional"], 0.0)

    def test_risk_and_gross_limits_block_runner_entry_and_allow_under(self):
        paths, bots = self._paths([("bot-btc", "BTC/USD")])
        pdoc = portfolio.default_state()
        pdoc = portfolio.update_limits(pdoc, max_pool_risk=0.05, max_gross=40)  # $25 risk allowed
        portfolio.save_state(pdoc, paths.portfolio, now=NOW)
        sources = self._source(["BTC/USD"])
        recs = runner.run_once(sources=sources, paths=paths, now=NOW,
                               news_opener=tr.OfflineNews())
        self._fill_next_4h(sources)
        recs = recs + runner.run_once(sources=sources, paths=paths, now=NOW + dt.timedelta(hours=4),
                                      news_opener=tr.OfflineNews())
        blocks = [r for r in recs if r.get("action") == "POOL_BLOCK"]
        self.assertEqual(len(blocks), 1)
        self.assertIn("max pool risk", blocks[0]["reason"])
        st = json.load(open(paths.bot_state("bot-btc")))
        self.assertEqual(st["positions"], {})

        # Under the limit (same default 3%) the same entry fills.
        tmp_ok = tempfile.mkdtemp(prefix="paperbot-risk-ok-")
        self.addCleanup(shutil.rmtree, tmp_ok, True)
        paths_ok = tr.make_paths(tmp_ok, [tr.bot("bot-btc", "crypto", "BTC/USD", "kraken", "crypto-btceth-v2")])
        pool.save_pool({"version": 1, "total": 50000.0, "allocations": {"bot-btc": 10000.0}}, paths_ok.pool)
        portfolio.save_state(portfolio.default_state(), paths_ok.portfolio, now=NOW)
        sources_ok = self._source(["BTC/USD"])
        runner.run_once(sources=sources_ok, paths=paths_ok, now=NOW,
                        news_opener=tr.OfflineNews())
        self._fill_next_4h(sources_ok)
        runner.run_once(sources=sources_ok, paths=paths_ok, now=NOW + dt.timedelta(hours=4),
                        news_opener=tr.OfflineNews())
        st = json.load(open(paths_ok.bot_state("bot-btc")))
        self.assertEqual(len(st["positions"]), 1)

        # Gross limit blocks a new entry that would go over 40% of pool equity.
        tmp2 = tempfile.mkdtemp(prefix="paperbot-gross-")
        self.addCleanup(shutil.rmtree, tmp2, True)
        paths2 = tr.make_paths(tmp2, [tr.bot("bot-btc", "crypto", "BTC/USD", "kraken", "crypto-btceth-v2")])
        pool.save_pool({"version": 1, "total": 50000.0, "allocations": {"bot-btc": 10000.0}}, paths2.pool)
        pdoc2 = portfolio.default_state()
        pdoc2 = portfolio.update_limits(pdoc2, max_gross=1.0)  # $500 gross allowed
        portfolio.save_state(pdoc2, paths2.portfolio, now=NOW)
        sources2 = self._source(["BTC/USD"])
        recs2 = runner.run_once(sources=sources2, paths=paths2, now=NOW,
                                news_opener=tr.OfflineNews())
        self._fill_next_4h(sources2)
        recs2 = recs2 + runner.run_once(sources=sources2, paths=paths2, now=NOW + dt.timedelta(hours=4),
                                        news_opener=tr.OfflineNews())
        blocks2 = [r for r in recs2 if r.get("action") == "POOL_BLOCK"]
        self.assertEqual(len(blocks2), 1)
        self.assertIn("max gross", blocks2[0]["reason"])
        self.assertEqual(json.load(open(paths2.bot_state("bot-btc")))["positions"], {})

    def test_exit_stop_is_never_blocked_by_pool_limits(self):
        paths, bots = self._paths([("bot-btc", "BTC/USD")])
        # Tiny pool limits: the portfolio is far over both risk and gross limits.
        pdoc = portfolio.update_limits(portfolio.default_state(), max_pool_risk=0.001,
                                       max_gross=0.001, max_crypto_positions=0)
        portfolio.save_state(pdoc, paths.portfolio, now=NOW)
        state = ledger.new_state("2027-01-01T00:00:00Z", 10000.0)
        pos, msg = ledger.open_position(state, "BTC/USD", 100.0, "2027-01-01T00:00:00Z", 1,
                                        "test entry", stop=95.0, risk_pct=0.01, leverage=1.0)
        self.assertTrue(pos, msg)
        state["market"]["BTC/USD"] = {"price": 100.0}
        runner.save_state(paths.bot_state("bot-btc"), state)
        k = tr.FakeKraken()
        k.prices = {"BTC/USD": 90.0}  # below the 95 stop: stop must fire
        k.candles_by = {"BTC/USD": tr.uptrend4h()}
        recs = runner.run_once(sources={"kraken": k}, paths=paths, now=NOW,
                               news_opener=tr.OfflineNews())
        st = json.load(open(paths.bot_state("bot-btc")))
        self.assertEqual(st["positions"], {})
        self.assertTrue(st.get("trades"), "the stop exit must still close the position")
        self.assertTrue(any(r.get("kind") == "trade" and "exit_kind" in r for r in recs))
        # The guard may block a new entry, but it never blocked the exit.

    def test_pool_kill_switch_pauses_all_bots_alerts_once_and_reset_resumes(self):
        paths, bots = self._paths([("bot-one", "BTC/USD"), ("bot-two", "ETH/USD")])
        # Pool equity = 30000 free + (7000 + 7000) slices = 44000 = 12% down from 50000.
        for b in bots:
            runner.save_state(paths.bot_state(b["id"]), _bot_state(start=10000.0, cash=7000.0))
        calls = []

        def fake_alert(message, paths_arg):
            calls.append(message)
            return True

        with mock.patch.object(runner, "_send_alert", side_effect=fake_alert), \
                mock.patch.object(runner, "tick_bot", return_value=[]):
            runner.run_once(sources={}, paths=paths, now=NOW)
            self.assertEqual(len(calls), 1)
            self.assertIn("Pool kill switch", calls[0])
            self.assertIn("12.00%", calls[0])
            pdoc = portfolio.load_state(paths.portfolio)
            self.assertTrue(pdoc["kill_switch"]["active"])
            self.assertTrue(pdoc["kill_switch"]["alert_sent"])
            self.assertEqual(pdoc["high_water_equity"], 50000.0)
            self.assertTrue(os.path.exists(paths.paused_file))
            for b in bots:
                st = json.load(open(paths.bot_state(b["id"])))
                self.assertTrue(st["paused"])
                logs = tr.read_jsonl(paths.bot_log(b["id"]))
                self.assertTrue(any(r.get("action") == "PAUSE" for r in logs))
            # A second run stays paused and sends no second alert.
            runner.run_once(sources={}, paths=paths, now=NOW + dt.timedelta(minutes=5))
            self.assertEqual(len(calls), 1)
            self.assertTrue(portfolio.load_state(paths.portfolio)["kill_switch"]["active"])

            # Owner reset clears the switch, removes PAUSED, resumes bots and resets high water.
            updated = runner.reset_pool_kill_switch(paths, now=NOW + dt.timedelta(minutes=6),
                                                    reset_by="owner")
            self.assertFalse(updated["kill_switch"]["active"])
            self.assertEqual(updated["kill_switch"]["reset_by"], "owner")
            self.assertFalse(os.path.exists(paths.paused_file))
            self.assertEqual(updated["high_water_equity"], 44000.0)
            for b in bots:
                st = json.load(open(paths.bot_state(b["id"])))
                self.assertFalse(st["paused"])
                logs = tr.read_jsonl(paths.bot_log(b["id"]))
                self.assertTrue(any(r.get("action") == "RESUME" for r in logs))
            # After reset the next tick is not passed global_paused.
            with mock.patch.object(runner, "tick_bot", return_value=[]) as tick:
                runner.run_once(sources={}, paths=paths, now=NOW + dt.timedelta(minutes=7))
                self.assertTrue(tick.call_args_list)
                for call in tick.call_args_list:
                    self.assertFalse(call.kwargs.get("global_paused"))

    def test_kill_switch_does_not_touch_challenge_floor(self):
        # Challenge bot remains separate from the pool guard; its own floor stays.
        reg = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        challenge = next(b for b in reg["bots"] if b["id"] == "challenge-50-to-1000")
        self.assertFalse(pool.is_pool_member(challenge))
        triggered, reason, floor, start, pct = runner._kill_info(
            challenge, _bot_state(start=100.0, cash=39.0), {"BTC/USD": 100.0})
        self.assertTrue(triggered)
        self.assertAlmostEqual(floor, 40.0, places=2)


class ExposureUiAndDocsTests(unittest.TestCase):
    def test_exposure_view_in_more_area_reads_one_dashboard_source(self):
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        self.assertIn('id="exposurepage"', html)
        self.assertIn('id="exposure-summary"', html)
        self.assertIn('id="exposure-limits"', html)
        self.assertIn('id="exposure-positions"', html)
        self.assertIn('id="exposure-blocked"', html)
        for token in ("function renderExposure(", "renderExposure(lastData)",
                      '"#/exposure"', 'view = "exposure"', "renderExposure(lastData);"):
            self.assertIn(token, js, token)
        # The Exposure view reads d.portfolio and does not recalculate from bots.
        start = js.index("function renderExposure")
        end = js.index("function renderPortfolioRisk", start)
        fn = js[start:end]
        self.assertIn("d && d.portfolio", fn)
        self.assertIn("p.open_risk_usd", fn)
        self.assertIn("p.gross_notional_usd", fn)
        self.assertNotIn("d.bots", fn)
        self.assertIn("app.js?v=41", html)

    def test_control_panel_has_plain_limit_labels_and_kill_reset(self):
        js = open(os.path.join(ROOT, "docs", "app.js"), encoding="utf-8").read()
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        for label in ("max pool risk", "max open crypto positions", "max gross"):
            self.assertIn(label, html)
        for token in ('id="portfolio-max-risk"', 'id="portfolio-max-crypto"',
                      'id="portfolio-max-gross"', 'id="portfolio-kill-drop"',
                      'id="portfolio-save"', 'id="portfolio-reset-kill"',
                      "data/portfolio.json", "max_pool_risk_pct", "max_crypto_positions",
                      "max_gross_pct"):
            self.assertIn(token, html + js, token)
        self.assertIn("function savePortfolioLimits(", js)
        self.assertIn("function resetPoolKillSwitch(", js)
        self.assertIn("renderPortfolioRisk(d)", js)
        # No pool exposure card was added to the home page.
        home = html[:html.index('id="morepage"')]
        self.assertNotIn("exposure-summary", home)

    def test_docs_portfolio_risk_cover_rules_numbers_and_limit_behaviour(self):
        doc = open(os.path.join(ROOT, "docs", "PORTFOLIO_RISK.md"), encoding="utf-8").read()
        for token in ("max pool risk", "max open crypto positions", "max gross", "3%", "40%",
                      "12%", "BTC", "ETH", "XRP", "SOL", "BNB", "DOGE", "ADA",
                      "POOL_BLOCK", "blocked_entries", "Exposure", "kill switch",
                      "challenge-50-to-1000", "Exits", "stops", "data/portfolio.json"):
            self.assertIn(token, doc, token)


if __name__ == "__main__":
    unittest.main()
