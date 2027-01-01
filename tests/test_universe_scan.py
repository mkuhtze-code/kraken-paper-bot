import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import universe_scan_research as u  # noqa: E402


class UniverseScanResearchTests(unittest.TestCase):
    def test_data_check_skips_series_with_gaps_or_zero_volume(self):
        rows = {r["pair"]: r for r in u.data_check()}
        for pair in u.ALTS:
            self.assertTrue(rows[pair]["usable"], pair)
            self.assertEqual(rows[pair]["gaps"], 0, pair)
            self.assertEqual(rows[pair]["zero_volume"], 0, pair)
        for pair in u.COINBASE_SHORT:
            self.assertFalse(rows[pair]["usable"], pair)
            self.assertGreater(rows[pair]["zero_volume"], 0, pair)
            self.assertGreater(rows[pair]["gaps"], 0, pair)

    def test_signal_uses_only_closed_bars_up_to_signal_bar(self):
        # Build synthetic bars where the spike appears only on the last bar.
        bars = []
        t = 1701388800
        for i in range(60):
            c = 100.0 + i * 0.05
            bars.append({"t": t + i * 900, "o": c - 0.1, "h": c + 0.2, "l": c - 0.3, "c": c, "v": 10.0})
        pre = u.precompute(bars)
        # Last bar: strong close above average and prior high with rising average.
        bars[-1].update({"o": 103.0, "h": 110.0, "l": 102.5, "c": 109.0})
        pre = u.precompute(bars)
        i = len(bars) - 1
        # check the same precomputed condition the engine uses
        ma = pre["ma50"][i]
        ph = pre["ph20"][i]
        self.assertGreater(bars[i]["c"], ma)
        self.assertGreater(bars[i]["c"], ph)
        # Prior bar must not see the future spike (its close is below the prior high of its own time).
        self.assertLess(pre["c"][i - 1], ph)

    def test_doc_and_readme_link(self):
        doc = open(os.path.join(ROOT, "docs", "UNIVERSE_SCAN.md"), encoding="utf-8").read()
        self.assertIn("REJECT both the universe scan and the learned threshold grid", doc)
        self.assertIn("Binance spot USDT", doc)
        self.assertIn("Kraken taker 0.80%", doc)
        readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
        self.assertIn("docs/UNIVERSE_SCAN.md", readme)

    def test_tradeoff_flags(self):
        self.assertEqual(u.VENUES["kraken_taker"]["entry"], 0.008)
        self.assertEqual(u.VENUES["binance_taker"]["entry"], 0.001)
        self.assertEqual(u.slip_for("SOLUSD"), 0.000132)
        self.assertEqual(u.slip_for("ADAUSD"), 0.000155)


if __name__ == "__main__":
    unittest.main()
