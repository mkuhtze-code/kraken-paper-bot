"""Fee audit: each cached series pays the fee of the venue it came from."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import fees  # noqa: E402


class FeeAuditTests(unittest.TestCase):
    def test_binance_altcoin_15m_is_binance_fee(self):
        for f in fees.BINANCE_ALT_15M:
            m = fees.fee_model_for_series(f)
            self.assertEqual(m["key"], "binance", f)
            self.assertEqual((m["maker_fee"], m["taker_fee"]), (0.0010, 0.0010), f)

    def test_coinbase_btc_eth_xrp_series_is_coinbase_fee(self):
        for f in ("BTCUSD_15.csv", "ETHUSD_15.csv", "XRPUSD_15.csv", "BTCUSD_240.csv",
                  "ETHUSD_1440.csv", "XRPUSD_60.csv", "btc-4h.json", "xrp-1d.json", "eth-1h.json"):
            m = fees.fee_model_for_series(f)
            self.assertEqual(m["key"], "coinbase", f)
            self.assertEqual((m["maker_fee"], m["taker_fee"]), (0.0040, 0.0060), f)

    def test_stocks_and_forex_use_default_not_coinbase(self):
        for f in ("NVDA_1440.csv", "SPY_1440.csv", "EURUSD_1440.csv", "EURUSD_15.csv",
                  "GBPUSD_15.csv", "USDJPY_15.csv", "nvda-1d.json", "eurusd-15m.json"):
            m = fees.fee_model_for_series(f)
            self.assertEqual(m["key"], "binance", f)
            self.assertEqual((m["maker_fee"], m["taker_fee"]), (0.0010, 0.0010), f)

    def test_protected_median_rule_fee_unchanged(self):
        m = fees.fee_model_for("binance")
        self.assertEqual((m["maker_fee"], m["taker_fee"]), (0.0010, 0.0010))


if __name__ == "__main__":
    unittest.main()
