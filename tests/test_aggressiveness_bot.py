"""Tests for the three-level Aggressiveness mapping and per-bot drawdown pause."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402
import ledger  # noqa: E402
import registry  # noqa: E402
import runner  # noqa: E402
import scorecard  # noqa: E402

NOW = dt.datetime(2026, 12, 31, 12, 0, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())


def iso(when):
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def bot(**extra):
    raw = {
        "id": "agg-test", "name": "Agg Test", "market": "crypto", "symbol": "BTC/USD",
        "data_source": "kraken", "enabled": True, "wallet": 10000,
        "profile": "crypto", "leverage": 1,
    }
    raw.update(extra)
    return registry.normalise_bot(raw)


def state_at(drop_pct, started_days=5):
    started = NOW - dt.timedelta(days=started_days)
    st = ledger.new_state(iso(started), 10000.0)
    equity = 10000.0 * (1.0 - drop_pct / 100.0)
    st.update({
        "stopped": False, "stop_kind": "", "stop_reason": "", "stopped_at": "",
        "paused": False, "paused_reason": "",
        "run_started_at": iso(started), "run_started_ts": int(started.timestamp()),
        "run_start_equity": 10000.0, "cash": equity, "trades": [],
        "equity_curve": [
            {"t": iso(started), "ts": int(started.timestamp()), "e": 10000.0},
            {"t": iso(NOW), "ts": TS, "e": equity},
        ],
    })
    return st


class MappingTests(unittest.TestCase):
    def test_levels_map_to_risk_leverage_and_drawdown_pause(self):
        cons = config.aggressiveness_settings("conservative", 5)
        bal = config.aggressiveness_settings("balanced", 5)
        agg = config.aggressiveness_settings("aggressive", 5)
        self.assertEqual((cons["risk_value"], cons["leverage"], cons["drawdown_pause_pct"]), (0.005, 1, 10.0))
        self.assertEqual((bal["risk_value"], bal["leverage"], bal["drawdown_pause_pct"]), (0.01, 1, 25.0))
        self.assertEqual((agg["risk_value"], agg["leverage"], agg["drawdown_pause_pct"]), (0.02, 2, 40.0))

    def test_aggressive_never_goes_above_bot_leverage_max(self):
        one = config.aggressiveness_settings("aggressive", 1)
        self.assertEqual(one["leverage"], 1)
        self.assertEqual(config.aggressiveness_settings("aggressive", 1.5)["leverage"], 1.5)

    def test_registry_applies_aggressiveness_and_validates(self):
        b = bot(aggressiveness="aggressive", leverage_max=5, leverage=5, risk_mode="usd", risk_value=250)
        self.assertEqual(b["aggressiveness"], "aggressive")
        self.assertEqual((b["risk_mode"], b["risk_value"], b["leverage"], b["drawdown_pause_pct"]),
                         ("pct", 0.02, 2, 40.0))
        capped = bot(aggressiveness="aggressive", leverage_max=1, leverage=1)
        self.assertEqual(capped["leverage"], 1)
        with self.assertRaises(registry.RegistryError):
            bot(aggressiveness="reckless")
        with self.assertRaises(registry.RegistryError):
            bot(drawdown_pause_pct=0)
        with self.assertRaises(registry.RegistryError):
            bot(drawdown_pause_pct=True)

    def test_old_bot_is_unchanged_and_keeps_25_pct_pause(self):
        legacy = bot(risk_mode="pct", risk_value=0.04, leverage=2)
        self.assertNotIn("aggressiveness", legacy)
        self.assertNotIn("drawdown_pause_pct", legacy)
        self.assertEqual(legacy["risk_value"], 0.04)
        self.assertEqual(config.drawdown_pause_pct_for_bot(legacy), 25.0)

    def test_save_round_trip_preserves_aggressiveness(self):
        b = bot(aggressiveness="conservative", leverage_max=5)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bots.json")
            registry.save_registry({"version": 1, "bots": [b]}, path)
            loaded = registry.load_registry(path)["bots"][0]
        self.assertEqual(loaded["aggressiveness"], "conservative")
        self.assertEqual((loaded["risk_value"], loaded["leverage"], loaded["drawdown_pause_pct"]), (0.005, 1, 10.0))


class DrawdownPauseTests(unittest.TestCase):
    def test_conservative_pauses_at_10_percent_and_balanced_does_not(self):
        st = state_at(12.0)
        cons = bot(aggressiveness="conservative")
        bal = bot(aggressiveness="balanced")
        m = scorecard.metrics(cons, st, st["cash"], NOW)
        rule = scorecard.pause_rule(cons, m)
        self.assertIsNotNone(rule)
        self.assertEqual(rule["rule"], "drawdown")
        self.assertEqual(rule["numbers"]["limit_pct"], 10.0)
        self.assertIsNone(scorecard.pause_rule(bal, m))

    def test_balanced_pauses_at_25_and_aggressive_allows_to_40(self):
        st = state_at(26.0)
        bal = bot(aggressiveness="balanced")
        agg = bot(aggressiveness="aggressive")
        m = scorecard.metrics(bal, st, st["cash"], NOW)
        self.assertEqual(scorecard.pause_rule(bal, m)["numbers"]["limit_pct"], 25.0)
        self.assertIsNone(scorecard.pause_rule(agg, m))

    def test_runner_auto_pause_uses_bot_level(self):
        b = bot(aggressiveness="conservative")
        st = state_at(11.0)
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
            paths = runner.Paths(tmp)
            registry.save_registry({"version": 1, "bots": [b]}, paths.registry)
            runner.save_state(paths.bot_state(b["id"]), st)
            recs = runner.tick_bot(b, paths, NOW, TS, {})
            saved = runner.load_state(paths.bot_state(b["id"]), iso(NOW), b["wallet"])
        self.assertTrue(saved["stopped"])
        self.assertEqual(saved["stop_kind"], "auto_pause")
        self.assertTrue(any(r["action"] == "AUTO_PAUSE" for r in recs))


if __name__ == "__main__":
    unittest.main()
