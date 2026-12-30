"""Tests for the research data manifest and gap check.

Gap checks only count missing bars; they must never fill or interpolate them.
"""

import csv
import datetime as dt
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import research_data as rd  # noqa: E402


def utc(text):
    return int(dt.datetime.fromisoformat(text).replace(tzinfo=dt.timezone.utc).timestamp())


class GapCheckTests(unittest.TestCase):
    def test_24x7_gap_is_counted_and_not_filled(self):
        rep = rd.gap_report([0, 900, 2700], 900, "24x7")
        self.assertEqual(rep["bars"], 3)          # the missing bar is not added
        self.assertEqual(rep["gaps"], 1)
        self.assertEqual(rep["missing_bars"], 1)
        rep2 = rd.gap_report([0, 900, 1800, 2700, 3600], 900, "24x7")
        self.assertEqual((rep2["gaps"], rep2["missing_bars"]), (0, 0))
        rep3 = rd.gap_report([0, 900, 4500], 900, "24x7")
        self.assertEqual((rep3["bars"], rep3["gaps"], rep3["missing_bars"]), (3, 1, 3))

    def test_fx_weekend_closure_is_not_a_gap_but_weekday_hole_is(self):
        fri = utc("2026-12-04 20:45")
        sun = utc("2026-12-06 22:00")
        weekend = rd.gap_report([fri - 900, fri, sun], 900, "fx_15m")
        self.assertEqual((weekend["gaps"], weekend["missing_bars"]), (0, 0))
        mon = utc("2026-12-07 08:00")
        intraday = rd.gap_report([mon, mon + 3600], 900, "fx_15m")
        self.assertEqual((intraday["gaps"], intraday["missing_bars"]), (1, 3))
        # A gap across Sunday night into Monday is not a weekend closure.
        overnight = rd.gap_report([sun, mon], 900, "fx_15m")
        self.assertEqual(overnight["gaps"], 1)
        self.assertGreater(overnight["missing_bars"], 0)

    def test_daily_weekday_counts_exchange_holidays(self):
        mon = utc("2026-12-07 14:30")
        tue = utc("2026-12-08 14:30")
        thu = utc("2026-12-10 14:30")
        rep = rd.gap_report([mon, tue, thu], 86400, "daily_weekday")
        self.assertEqual((rep["bars"], rep["gaps"], rep["missing_bars"]), (3, 1, 1))
        self.assertEqual(rep["gap_examples"][0]["from_utc"], "2026-12-09")

    def test_daily_calendar_gap(self):
        d1 = utc("2026-12-01 00:00")
        d2 = utc("2026-12-02 00:00")
        d4 = utc("2026-12-04 00:00")
        rep = rd.gap_report([d1, d2, d4], 86400, "daily")
        self.assertEqual((rep["bars"], rep["gaps"], rep["missing_bars"]), (3, 1, 1))

    def test_funding_interval_gap(self):
        step = 28800
        rep = rd.gap_report([0, step, step * 3], step, "interval")
        self.assertEqual((rep["gaps"], rep["missing_bars"]), (1, 1))
        rep_ok = rd.gap_report([0, step, step * 2], step, "interval")
        self.assertEqual((rep_ok["gaps"], rep_ok["missing_bars"]), (0, 0))


class ManifestHelperTests(unittest.TestCase):
    def test_entry_and_check_manifest_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            bt = os.path.join(tmp, "data", "backtest")
            os.makedirs(bt)
            csv_path = os.path.join(bt, "DEMO_15.csv")
            with open(csv_path, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["t", "o", "h", "l", "c", "v"])
                for t in (0, 900, 2700):
                    w.writerow([t, "1", "2", "0.5", "1.5", "0.0"])
            entry = rd.entry_for_csv("DEMO_15.csv", [0, 900, 2700], 900, "24x7",
                                     market="crypto", symbol="DEMO", timeframe="15m", source="unit test")
            self.assertEqual((entry["bars"], entry["gaps"], entry["missing_bars"]), (3, 1, 1))
            manifest_path = os.path.join(bt, "manifest.json")
            rd.save_manifest({"files": {"DEMO_15.csv": entry}}, manifest_path)
            self.assertEqual(rd.check_manifest(manifest_path, root=tmp), [])
            # A wrong recorded bar count or gap count must fail the check.
            bad = dict(entry, bars=4)
            rd.save_manifest({"files": {"DEMO_15.csv": bad}}, manifest_path)
            errors = rd.check_manifest(manifest_path, root=tmp)
            self.assertTrue(any("bars" in e for e in errors), errors)
            bad = dict(entry, gaps=0, missing_bars=0)
            rd.save_manifest({"files": {"DEMO_15.csv": bad}}, manifest_path)
            errors = rd.check_manifest(manifest_path, root=tmp)
            self.assertTrue(any("gaps" in e for e in errors), errors)

    def test_missing_file_and_fields_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = os.path.join(tmp, "manifest.json")
            rd.save_manifest({"files": {"GONE.csv": {"path": "data/backtest/GONE.csv"}}}, manifest_path)
            errors = rd.check_manifest(manifest_path, root=tmp)
            self.assertTrue(errors)
            self.assertTrue(any("missing manifest fields" in e for e in errors))
            entry = {"path": "data/backtest/GONE.csv", "market": "fx", "symbol": "X", "timeframe": "15m",
                     "source": "test", "step_seconds": 900, "gap_kind": "24x7",
                     "range_start_utc": "2026-01-01 00:00", "range_end_utc": "2026-01-01 00:15",
                     "bars": 1, "gaps": 0, "missing_bars": 0, "updated_at": rd.now_iso()}
            rd.save_manifest({"files": {"GONE.csv": entry}}, manifest_path)
            errors = rd.check_manifest(manifest_path, root=tmp)
            self.assertTrue(any("file not found" in e for e in errors), errors)


class CommittedResearchDataTests(unittest.TestCase):
    EXPECTED = {
        "EURUSD_15.csv", "GBPUSD_15.csv", "USDJPY_15.csv",
        "SOLUSD_15.csv", "ADAUSD_15.csv", "DOGEUSD_15.csv", "AVAXUSD_15.csv",
        "LINKUSD_15.csv", "DOTUSD_15.csv", "LTCUSD_15.csv", "BCHUSD_15.csv",
        "data/backtest/derivatives/BTC_funding_8h.csv",
        "data/backtest/derivatives/ETH_funding_8h.csv",
        "data/backtest/derivatives/XRP_funding_8h.csv",
        "data/backtest/derivatives/BTC_open_interest_daily.csv",
        "data/backtest/derivatives/ETH_open_interest_daily.csv",
        "data/backtest/derivatives/XRP_open_interest_daily.csv",
        "NVDA_1440.csv", "AAPL_1440.csv", "MSFT_1440.csv", "AMZN_1440.csv",
        "GOOGL_1440.csv", "META_1440.csv", "SPY_1440.csv",
    }
    FX_SPREADS = {"EURUSD_15.csv": 0.8, "GBPUSD_15.csv": 1.2, "USDJPY_15.csv": 1.0}

    @classmethod
    def setUpClass(cls):
        cls.manifest = rd.load_manifest()
        cls.errors = rd.check_manifest()
        cls.files = cls.manifest.get("files", {})

    def test_manifest_matches_csv_files_and_gap_check(self):
        self.assertEqual(self.errors, [])

    def test_manifest_has_required_datasets_and_fields(self):
        missing = sorted(self.EXPECTED - set(self.files))
        self.assertEqual(missing, [], "missing research data files in manifest")
        for name, entry in self.files.items():
            for key in rd.REQUIRED_FIELDS:
                self.assertIn(key, entry, f"{name} missing {key}")
            self.assertTrue(entry["source"], name)
            self.assertRegex(entry["updated_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", name)
            self.assertGreater(entry["bars"], 0, name)
        self.assertRegex(self.manifest.get("generated_at", ""), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertTrue(self.manifest.get("notes"))

    def test_fx_has_five_plus_years_and_labelled_fixed_spread(self):
        for name, spread in self.FX_SPREADS.items():
            e = self.files[name]
            start = dt.datetime.strptime(e["range_start_utc"], "%Y-%m-%d %H:%M")
            end = dt.datetime.strptime(e["range_end_utc"], "%Y-%m-%d %H:%M")
            self.assertGreaterEqual((end - start).days, 5 * 365, name)
            self.assertGreater(e["bars"], 100000, name)
            self.assertEqual(e["quote_side"], "bid", name)
            self.assertEqual(e["spread_source"], "fixed_estimate", name)
            self.assertAlmostEqual(e["spread_pips"], spread, places=6, msg=name)
            self.assertIn("spread_pips", e["columns"], name)
            self.assertIn("HistData", e["source"], name)

    def test_crypto_15m_has_three_plus_years_same_shape(self):
        for name in sorted(n for n in self.EXPECTED if n.endswith("USD_15.csv") and n not in self.FX_SPREADS):
            e = self.files[name]
            start = dt.datetime.strptime(e["range_start_utc"], "%Y-%m-%d %H:%M")
            end = dt.datetime.strptime(e["range_end_utc"], "%Y-%m-%d %H:%M")
            self.assertGreaterEqual((end - start).days, 3 * 365 - 3, name)
            self.assertGreater(e["bars"], 100000, name)
            self.assertEqual(e["columns"], ["t", "o", "h", "l", "c", "v"], name)
            self.assertEqual(e["gap_kind"], "24x7", name)

    def test_derivatives_cover_already_traded_coins(self):
        for base in ("BTC", "ETH", "XRP"):
            f = self.files[f"data/backtest/derivatives/{base}_funding_8h.csv"]
            oi = self.files[f"data/backtest/derivatives/{base}_open_interest_daily.csv"]
            self.assertEqual(f["timeframe"], "8h")
            self.assertEqual(f["gap_kind"], "interval")
            self.assertGreater(f["bars"], 7000, base)
            self.assertIn("funding_rate", f["columns"])
            self.assertEqual(oi["timeframe"], "1d")
            self.assertEqual(oi["gap_kind"], "daily")
            self.assertGreater(oi["bars"], 1800, base)
            self.assertIn("open_interest_contracts", oi["columns"])

    def test_stocks_and_index_have_ten_years(self):
        for name in ("NVDA_1440.csv", "AAPL_1440.csv", "MSFT_1440.csv", "AMZN_1440.csv",
                     "GOOGL_1440.csv", "META_1440.csv", "SPY_1440.csv"):
            e = self.files[name]
            start = dt.datetime.strptime(e["range_start_utc"], "%Y-%m-%d %H:%M")
            end = dt.datetime.strptime(e["range_end_utc"], "%Y-%m-%d %H:%M")
            self.assertGreaterEqual((end - start).days, 9 * 365, name)
            self.assertGreater(e["bars"], 2400, name)
            self.assertEqual(e["columns"], ["t", "o", "h", "l", "c", "v"], name)
            self.assertEqual(e["gap_kind"], "daily_weekday", name)
        self.assertEqual(self.files["SPY_1440.csv"]["market"], "index")


if __name__ == "__main__":
    unittest.main()
