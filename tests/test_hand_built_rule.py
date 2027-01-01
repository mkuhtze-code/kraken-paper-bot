import unittest
from registry import normalise_bot
from runner import _auto_tune_overrides
from profiles import get_profile


class HandBuiltRuleTests(unittest.TestCase):
    def _bot(self, extra):
        raw = {"id": "demo-hand", "market": "crypto", "symbol": "BTC/USD",
               "data_source": "kraken", "timeframe": "15m", "strategy": "trend",
               "profile": "crypto", "wallet": 10000, "leverage": 1,
               "risk_mode": "pct", "risk_value": 0.01, "enabled": True,
               "slippage_mode": "measured", "maker_entry": False}
        raw.update(extra)
        return normalise_bot(raw)

    def test_top_level_rule_fields_load_exactly(self):
        bot = self._bot({"ma_period": 10, "exit_ma": 10, "breakout": 3,
                         "stop_mode": "atr", "stop_value": 2, "atr_period": 14, "slope_lb": 2})
        self.assertEqual(bot["rule_settings"], {"ma_period": 10, "exit_ma": 10, "breakout": 3,
                                                "stop_mode": "atr", "stop_value": 2,
                                                "atr_period": 14, "slope_lb": 2})
        p = get_profile(bot["profile"], bot["market"], bot["timeframe"],
                        overrides=_auto_tune_overrides(bot))
        self.assertEqual((p["ma_period"], p["exit_ma"], p["breakout"], p["slope_lb"]), (10, 10, 3, 2))
        self.assertEqual((p["stop_mode"], p["stop_value"], p["atr_period"]), ("atr", 2, 14))

    def test_nested_settings_also_load(self):
        bot = self._bot({"settings": {"ma_period": 10, "breakout": 3, "slope_lb": 2}})
        self.assertEqual(bot["rule_settings"], {"ma_period": 10, "breakout": 3, "slope_lb": 2})
        p = get_profile(bot["profile"], bot["market"], bot["timeframe"],
                        overrides=_auto_tune_overrides(bot))
        self.assertEqual((p["ma_period"], p["breakout"], p["slope_lb"]), (10, 3, 2))

    def test_bot_without_rule_fields_keeps_profile_defaults(self):
        bot = self._bot({})
        self.assertNotIn("rule_settings", bot)
        p = get_profile(bot["profile"], bot["market"], bot["timeframe"],
                        overrides=_auto_tune_overrides(bot))
        self.assertEqual(p["ma_period"], 100)


if __name__ == "__main__":
    unittest.main()
