import json
import os
import tempfile
import unittest

import profiles
import registry
import strategies
from tools import build_backtest_page as btpage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class StrategyLibraryTests(unittest.TestCase):
    def test_required_strategies_and_statuses(self):
        ids = strategies.strategy_ids()
        for required in ("trend-breakout", "trend-volume-gated", "daytrade", "orb", "buy-hold",
                         "crypto-vwap", "crypto-volume-breakout", "crypto-funding-extreme",
                         "crypto-oi-extreme", "crypto-rsi-divergence", "forex-session-breakout",
                         "forex-support-resistance", "forex-ema-pullback"):
            self.assertIn(required, ids)
        by_id = {s["id"]: s for s in strategies.strategy_list()}
        self.assertEqual(by_id["trend-breakout"]["status"], "passed on unseen data")
        self.assertEqual(by_id["crypto-volume-breakout"]["status"], "passed on unseen data")
        self.assertEqual(by_id["daytrade"]["status"], "rejected")
        self.assertEqual(by_id["orb"]["status"], "rejected")
        self.assertEqual(by_id["trend-volume-gated"]["status"], "rejected")
        self.assertEqual(by_id["buy-hold"]["status"], "not tested yet")
        for sid in ("crypto-vwap", "crypto-funding-extreme", "crypto-oi-extreme",
                    "crypto-rsi-divergence", "forex-session-breakout",
                    "forex-support-resistance", "forex-ema-pullback"):
            self.assertEqual(by_id[sid]["status"], "rejected")
            self.assertFalse(strategies.is_bot_available(sid))
        self.assertFalse(strategies.is_bot_available("crypto-volume-breakout"))
        self.assertIn("1d BTC and ETH", by_id["crypto-volume-breakout"]["status_line"])
        self.assertIn("breakout 55", by_id["crypto-volume-breakout"]["status_line"])
        for s in strategies.strategy_list():
            self.assertIn(s["status"], strategies.STATUS_VALUES)
            self.assertTrue(s["description"] and s["status_line"])
            self.assertTrue(s["markets"] and s["timeframes"])
            for item in s["settings"]:
                self.assertTrue(item["help"])
                self.assertIn(item["type"], ("int", "number", "choice", "bool"))

    def test_registry_is_single_source_for_docs_and_backtest(self):
        root_doc = strategies.doc()
        with open(strategies.DOC_COPY_PATH, "r", encoding="utf-8") as fh:
            copy_doc = json.load(fh)
        self.assertEqual(copy_doc, root_doc)
        with open(os.path.join(ROOT, "docs", "data", "backtest", "index.json"), "r", encoding="utf-8") as fh:
            index = json.load(fh)
        self.assertEqual([s["id"] for s in index["strategies"]], strategies.strategy_ids())
        for st in index["strategies"]:
            self.assertEqual(st["status"], strategies.get_strategy(st["id"])["status"])
            self.assertEqual([x["name"] for x in st["settings"]],
                             strategies.setting_names(st["id"]))
        # The page copy is refreshed by the build.
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "backtest"))
        strategies.sync_doc_copy(os.path.join(tmp, "strategies.json"))
        with open(os.path.join(tmp, "strategies.json"), "r", encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), root_doc)

    def test_trend_defaults_match_live_crypto_profile(self):
        defaults = strategies.defaults_for("trend-breakout")
        prof = profiles.get_profile("crypto", "crypto", "4h")
        self.assertEqual(defaults["ma_period"], prof["ma_period"])
        self.assertEqual(defaults["breakout"], prof["breakout"])
        self.assertEqual(defaults["slope_lb"], prof["slope_lb"])
        self.assertEqual(defaults["exit_ma"], prof["exit_ma"])
        self.assertEqual(defaults["stop_mode"], prof["stop_mode"])
        self.assertEqual(defaults["stop_value"], prof["stop_value"])
        self.assertEqual(defaults["atr_period"], prof["atr_period"])

    def test_old_bot_without_strategy_key_keeps_trend_rule(self):
        raw = {"id": "old-bot", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken",
               "profile": "crypto", "wallet": 10000, "enabled": True}
        bot = registry.normalise_bot(raw)
        self.assertEqual(bot["strategy"], "trend")
        self.assertEqual(bot["strategy_id"], "trend-breakout")
        self.assertNotIn("rule_settings", bot)
        p = profiles.get_profile(bot["profile"], bot["market"], bot["timeframe"])
        self.assertEqual((p["ma_period"], p["breakout"], p["stop_value"]), (100, 55, 3.0))
        raw2 = dict(raw, strategy="trend")
        bot2 = registry.normalise_bot(raw2)
        self.assertEqual((bot2["strategy"], bot2["strategy_id"]), ("trend", "trend-breakout"))

    def test_create_edit_and_backtest_share_the_strategy_list(self):
        doc = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        for sid in strategies.strategy_ids():
            if strategies.is_benchmark(sid) or not strategies.is_bot_available(sid):
                continue
            sdef = strategies.get_strategy(sid)
            market = sdef["markets"][0]
            timeframe = sdef["timeframes"][0]
            if market == "crypto":
                symbol, source, profile = "BTC/USD", "kraken", ("crypto-daytrade" if sdef["engine"] == "daytrade" else "crypto")
            elif market == "stock":
                symbol, source, profile = "NVDA", "yahoo", "stock"
            else:
                symbol, source, profile = "EUR/USD", "histdata", ("forex-orb" if sdef["engine"] == "orb" else "forex")
            raw = {"id": "new-" + sid[:20], "market": market, "symbol": symbol, "data_source": source,
                   "timeframe": timeframe, "profile": profile, "wallet": 10000, "enabled": True,
                   "strategy_id": sid}
            bot = registry.normalise_bot(raw)
            self.assertEqual(bot["strategy_id"], sid)
            saved = registry.save_registry({"bots": doc["bots"] + [bot]},
                                           path=os.path.join(tempfile.mkdtemp(), "bots.json"))
            written = [b for b in saved["bots"] if b["id"] == raw["id"]][0]
            self.assertEqual(written["strategy_id"], sid)
        built = [i["strategy_id"] for i in btpage.instruments_from_registry(
            {"bots": [registry.normalise_bot({"id": "xx", "market": "crypto", "symbol": "BTC/USD",
                                              "data_source": "kraken", "profile": "crypto"})]})]
        self.assertIn("trend-breakout", built)
        self.assertTrue(set(built) <= set(strategies.strategy_ids()))

    def test_benchmark_and_bad_settings_are_rejected(self):
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot({"id": "bh", "market": "crypto", "symbol": "BTC/USD",
                                    "strategy_id": "buy-hold"})
        for sid in ("crypto-volume-breakout", "crypto-vwap", "forex-session-breakout"):
            market = "crypto" if sid.startswith("crypto") else "forex"
            symbol = "BTC/USD" if market == "crypto" else "EUR/USD"
            source = "kraken" if market == "crypto" else "histdata"
            with self.assertRaises(registry.RegistryError):
                registry.normalise_bot({"id": "ro-" + sid[:12], "market": market, "symbol": symbol,
                                        "data_source": source, "timeframe": "1d" if "crypto" in sid else "15m",
                                        "strategy_id": sid})
        with self.assertRaises(strategies.StrategyError):
            strategies.validate_settings("trend-breakout", {"breakout": 1})
        with self.assertRaises(strategies.StrategyError):
            strategies.validate_settings("trend-breakout", {"filter_ma": 50})
        clean = strategies.validate_settings("trend-breakout", {"breakout": 20})
        self.assertEqual(clean["breakout"], 20)
        self.assertEqual(clean["ma_period"], 100)

    def test_auto_tune_only_takes_chosen_strategy_settings(self):
        raw = {"id": "tuned", "market": "crypto", "symbol": "BTC/USD", "data_source": "kraken",
               "profile": "crypto", "strategy_id": "trend-breakout",
               "auto_tune": {"assigned": {"ma_period": 50, "filter_ma": 70, "exit_mode": "target_2"}}}
        bot = registry.normalise_bot(raw)
        self.assertEqual(bot["auto_tune"]["assigned"], {"ma_period": 50})
        p = profiles.get_profile("crypto", "crypto", "4h", overrides={"ma_period": 50})
        self.assertEqual(p["ma_period"], 50)

    def test_daytrade_settings_apply_to_profile(self):
        raw = {"id": "dt", "market": "crypto", "symbol": "BTC/USD", "data_source": "kraken",
               "timeframe": "15m", "strategy_id": "daytrade", "profile": "crypto-daytrade",
               "entry_mode": "confirm2", "exit_mode": "filter_flip",
               "settings": {"filter_ma": 70, "pullback": 3}}
        bot = registry.normalise_bot(raw)
        self.assertEqual(bot["strategy_id"], "daytrade")
        self.assertEqual(bot["day_entry"], "confirm2")
        self.assertEqual(bot["rule_settings"]["filter_ma"], 70)
        p = profiles.get_profile("crypto-daytrade", "crypto", "15m", overrides=bot["rule_settings"])
        self.assertEqual(p["filter_ma"], 70)


if __name__ == "__main__":
    unittest.main()
