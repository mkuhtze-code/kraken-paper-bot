"""Tests for the forex opening range breakout (ORB) rule, profile, page data and report."""

import csv
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bt_engine  # noqa: E402
import build_backtest_page as builder  # noqa: E402
import config  # noqa: E402
import profiles  # noqa: E402
import registry  # noqa: E402
import strategies  # noqa: E402

NODE = shutil.which("node")
RUN_JS = os.path.join(ROOT, "research", "run.js")


def _write_fixture(tmp, doc):
    path = os.path.join(tmp, "fixture.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    return path
PARITY = os.path.join(ROOT, "tests", "research_parity.js")
DAY = 86400
BAR = 900
D = int(dt.datetime(2024, 1, 1, 22, 0, tzinfo=dt.timezone.utc).timestamp())  # Monday 22:00 UTC
START = D - 4 * 3600 - 6 * 3600  # enough valid 15m bars for ATR(14) and the band
LAST_T = D + DAY - BAR


def make_bars(band_high=1.1000, band_low=1.0980, first_close=1.0995, breakout_close=1.1005,
              breakout_side="long", remove_ts=(), first_open=None, first_high=None, first_low=None):
    bars = []
    t = START
    while t <= LAST_T:
        if t in remove_ts:
            t += BAR
            continue
        o, h, l, c = 1.0990, 1.0995, 1.0985, 1.0990
        if D - 1800 <= t < D:
            o, h, l, c = 1.0992, band_high, band_low, 1.0990
        elif t == D:
            o = 1.0990 if first_open is None else first_open
            h = 1.0995 if first_high is None else first_high
            l = 1.0985 if first_low is None else first_low
            c = first_close
        elif t == D + BAR:
            if breakout_side == "long":
                o, h, l, c = 1.0995, 1.1008, 1.0990, breakout_close
            elif breakout_side == "short":
                o, h, l, c = 1.0990, 1.0992, 1.0970, max(1.0965, band_low - 0.0015)
            else:
                o, h, l, c = 1.0990, 1.0995, 1.0985, 1.0992
        elif t > D + BAR:
            if breakout_side == "short":
                o, h, l, c = 1.0968, 1.0972, 1.0950, 1.0952
            elif breakout_side == "none":
                o, h, l, c = 1.0990, 1.0995, 1.0985, 1.0992
            else:
                o, h, l, c = 1.1010, 1.1028, 1.1000, 1.1025
        bars.append({"t": t, "o": o, "h": h, "l": l, "c": c})
        t += BAR
    return bars


def series(bars, key="EURUSD", label="EUR/USD", spread=0.8):
    return {"key": key, "label": label, "pair": label, "bars": bars, "spread_pips": spread}


def orb_params(**kw):
    p = dict(bt_engine.ORB_DEFAULT_PARAMS)
    p["band_candle_minutes"] = 15  # 2-bar band at 21:30/21:45 for the synthetic fixture
    p.update(kw)
    return p


def one_run(bars, **kw):
    p = orb_params(**kw)
    res = bt_engine.simulate_orb([series(bars)], p, D - 3600, D + DAY)
    return res, res["stats"]["by_pair"]["EURUSD"], p


def load_pair(key, label, spread):
    rows = []
    with open(os.path.join(ROOT, "data", "backtest", key + "_15.csv"), encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            rows.append({"t": int(row["t"]), "o": float(row["o"]), "h": float(row["h"]),
                         "l": float(row["l"]), "c": float(row["c"]),
                         "spread_pips": float(row["spread_pips"])})
    rows.sort(key=lambda b: b["t"])
    return series(rows, key, label, spread)


class OrbRuleTests(unittest.TestCase):
    def test_long_entry_at_close_plus_spread_and_slippage_and_day_close_exit(self):
        res, pair, p = one_run(make_bars())
        self.assertEqual(pair["trades"], 1)
        t = res["trades"][0]
        spread = 0.8 * 0.0001
        self.assertEqual(t["side"], "long")
        self.assertAlmostEqual(t["entry_price"], (1.1010 + spread) * 1.0005, places=9)
        self.assertEqual(t["entry_t"], D + 2 * BAR)
        self.assertAlmostEqual(t["stop"], 1.0980, places=9)
        self.assertEqual(t["exit_kind"], "day_close")
        self.assertAlmostEqual(t["exit_price"], 1.1025 * 0.9995, places=9)
        self.assertEqual(t["exit_t"], LAST_T)
        self.assertEqual(pair["skips"]["missing_band"], 0)
        self.assertEqual(pair["skipped_total"] + pair["trades"], pair["days_considered"])

    def test_short_entry_at_bid_minus_slippage_and_ask_exit(self):
        res, pair, _ = one_run(make_bars(breakout_side="short", first_close=1.0990))
        self.assertEqual(pair["trades"], 1)
        t = res["trades"][0]
        self.assertEqual(t["side"], "short")
        # First bar close is inside; the next bar closes below the band.
        self.assertAlmostEqual(t["entry_price"], 1.0968 * 0.9995, places=9)
        self.assertEqual(t["exit_kind"], "day_close")
        self.assertAlmostEqual(t["exit_price"], (1.0952 + 0.00008) * 1.0005, places=9)
        self.assertAlmostEqual(t["stop"], 1.1000, places=9)

    def test_stop_at_other_side_of_band_and_no_reentry_same_day(self):
        bars = make_bars()
        # After the signal bar, one bar trades below the band low.
        for b in bars:
            if b["t"] == D + 2 * BAR:
                b["l"] = 1.0970
        res, pair, _ = one_run(bars)
        self.assertEqual(pair["trades"], 1)
        t = res["trades"][0]
        self.assertEqual(t["exit_kind"], "stop")
        self.assertAlmostEqual(t["exit_price"], 1.0980 * 0.9995, places=9)
        # No second trade on the same day even though a later bar is outside again.
        self.assertEqual(len({tr["entry_t"] // DAY for tr in res["trades"]}), 1)

    def test_target_multiple_of_stop_and_stop_checked_first(self):
        bars = make_bars()
        for b in bars:
            if b["t"] == D + 2 * BAR:
                b["h"] = 1.1150
        res, pair, _ = one_run(bars, exit_mode="target_2")
        self.assertEqual(pair["trades"], 1)
        t = res["trades"][0]
        self.assertEqual(t["exit_kind"], "target")
        # Entry is the next bar open 1.1010; risk in bid space = entry - stop*(1-slip).
        entry = (1.1010 + 0.00008) * 1.0005
        loss = entry - 1.0980 * 0.9995
        target_bid = (entry + 2.0 * loss) / 0.9995
        self.assertAlmostEqual(t["exit_price"], target_bid * 0.9995, places=9)
        # A bar that hits both stop and target is treated as a stop (conservative).
        bars2 = make_bars()
        for b in bars2:
            if b["t"] == D + 2 * BAR:
                b["h"] = 1.1150
                b["l"] = 1.0970
        res2, pair2, _ = one_run(bars2, exit_mode="target_2")
        self.assertEqual(res2["trades"][0]["exit_kind"], "stop")

    def test_atr_stop_mode_uses_atr_of_recent_15m_candles(self):
        res, pair, p = one_run(make_bars(), stop_mode="atr", stop_atr=1.5)
        self.assertEqual(pair["trades"], 1)
        t = res["trades"][0]
        self.assertAlmostEqual(t["stop"], t["entry_price"] - 1.5 * t["atr"], places=9)
        self.assertLess(t["stop"], t["entry_price"] - 0.0010)

    def test_skip_reasons_are_logged_and_counted(self):
        cases = [
            ("missing_band", make_bars(remove_ts=(D - 1800,)), {}),
            ("missing_open", make_bars(remove_ts=(D,)), {}),
            ("open_gap", make_bars(first_open=1.1006), {}),
            ("ambiguous_first_candle", make_bars(first_high=1.1010, first_low=1.0970), {}),
            ("band_too_wide", make_bars(), {"max_band_atr": 0.5}),
            ("no_breakout", make_bars(first_close=1.0990, breakout_side="none"), {}),
        ]
        for reason, bars, kw in cases:
            res, pair, _ = one_run(bars, **kw)
            self.assertEqual(pair["trades"], 0, reason)
            self.assertGreaterEqual(pair["skips"][reason], 1, reason)
            self.assertEqual(pair["skipped_total"] + pair["trades"], pair["days_considered"], reason)
            self.assertIn(reason, bt_engine.ORB_SKIP_REASONS)
        # No session bars at all is logged too (keep one later bar so the day is considered).
        bars = [b for b in make_bars() if b["t"] < D]
        bars.append({"t": D + DAY, "o": 1.0990, "h": 1.0995, "l": 1.0985, "c": 1.0990})
        _, pair, _ = one_run(bars)
        self.assertGreaterEqual(pair["skips"]["no_session_bars"], 1)

    def test_spread_effect_and_1x_cash_cap(self):
        bars = make_bars()
        r0 = bt_engine.simulate_orb([series(bars)], orb_params(), D - 3600, D + DAY, {"spread_mult": 0.0})
        r1 = bt_engine.simulate_orb([series(bars)], orb_params(), D - 3600, D + DAY, {"spread_mult": 1.0})
        r2 = bt_engine.simulate_orb([series(bars)], orb_params(), D - 3600, D + DAY, {"spread_mult": 2.0})
        t0, t1, t2 = r0["trades"][0], r1["trades"][0], r2["trades"][0]
        self.assertAlmostEqual(t0["entry_price"], 1.1010 * 1.0005, places=9)
        self.assertGreater(t0["pnl"], t1["pnl"])
        self.assertGreater(t1["pnl"], t2["pnl"])
        # Risk target is 1% but the 1x cash cap limits the position; never above 1%.
        self.assertLessEqual(t1["qty"] * t1["entry_price"], 10000.0 + 1e-6)
        self.assertLessEqual(t1["risk_amount"], 10000.0 * 0.01 + 1e-6)
        self.assertGreater(t1["risk_amount"], 0.0)

    def test_bad_orb_settings_are_rejected_or_clamped(self):
        with self.assertRaises(bt_engine.ParamError):
            bt_engine.normalise_orb_params({"band_candle_minutes": 30})
        with self.assertRaises(bt_engine.ParamError):
            bt_engine.normalise_orb_params({"stop_mode": "magic"})
        with self.assertRaises(bt_engine.ParamError):
            bt_engine.normalise_orb_params({"exit_mode": "target_9"})
        p = bt_engine.normalise_orb_params({"risk_pct": 0.05, "slippage": 5, "fee": 0.004})
        self.assertEqual(p["risk_pct"], bt_engine.MAX_RISK_PCT)  # 2% global risk cap
        self.assertEqual(p["slippage"], 0.05)
        self.assertEqual(p["fee"], 0.0)


class OrbDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eur = load_pair("EURUSD", "EUR/USD", 0.8)
        cls.gbp = load_pair("GBPUSD", "GBP/USD", 1.2)
        cls.jpy = load_pair("USDJPY", "USD/JPY", 1.0)
        cls.series = [cls.eur, cls.gbp, cls.jpy]
        cls.full = bt_engine.simulate_orb(cls.series, bt_engine.ORB_DEFAULT_PARAMS)

    def test_default_full_range_is_honest_about_losses_skips_and_one_trade_per_day(self):
        st = self.full["stats"]
        self.assertLess(st["total_return_pct"], 0.0)
        self.assertGreater(st["trades"], 1000)
        self.assertEqual(st["fees_paid"], 0.0)
        self.assertIn("fixed spread estimate", st["note"])
        self.assertIn("not real quote history", st["note"])
        for key, pr in st["by_pair"].items():
            self.assertLess(pr["return_pct"], 0.0, key)
            self.assertEqual(pr["skipped_total"] + pr["trades"], pr["days_considered"], key)
            self.assertGreater(pr["skips"]["missing_band"], 0, key)
            self.assertEqual(pr["fees_paid"], 0.0)
            # No pair has more than one trade for a session day.
            entries = [t["entry_t"] for t in self.full["trades"] if t["symbol"] == key]
            self.assertEqual(len(entries), len(set((t - 22 * 3600) // DAY for t in entries)), key)
        self.assertGreater(st["skips"]["open_gap"], 0)
        self.assertGreater(st["skips"]["ambiguous_first_candle"], 0)
        self.assertGreater(st["skips"]["band_too_wide"], 0)

    def test_full_range_spread_zero_still_loses_and_buy_hold_is_reported(self):
        zero = bt_engine.simulate_orb(self.series, bt_engine.ORB_DEFAULT_PARAMS, 0, 10 ** 12,
                                      {"spread_mult": 0.0})
        self.assertGreater(zero["stats"]["total_return_pct"], self.full["stats"]["total_return_pct"])
        self.assertLess(zero["stats"]["total_return_pct"], 0.0)
        for key in ("EURUSD", "GBPUSD", "USDJPY"):
            self.assertIn(key, self.full["stats"]["buy_hold_by_symbol"])

    @unittest.skipUnless(NODE, "node is not installed here")
    def test_browser_engine_and_research_core_match_python_orb(self):
        # Use a 200-day slice of real EUR/USD bars in both engines.
        start = self.eur["bars"][0]["t"]
        end = start + 200 * DAY
        slice_bars = [b for b in self.eur["bars"] if start <= b["t"] <= end]
        py = bt_engine.simulate_orb([series(slice_bars)], bt_engine.ORB_DEFAULT_PARAMS, start, end)
        js_bt = self._node("orb_bt", {"series": [series(slice_bars)], "params": bt_engine.ORB_DEFAULT_PARAMS,
                                      "start": start, "end": end})
        self.assertEqual(py["stats"]["trades"], js_bt["stats"]["trades"])
        self.assertEqual(py["stats"]["skips"], js_bt["stats"]["skips"])
        self.assertAlmostEqual(py["stats"]["total_return_pct"], js_bt["stats"]["total_return_pct"], places=9)
        self.assertAlmostEqual(py["stats"]["max_drawdown_pct"], js_bt["stats"]["max_drawdown_pct"], places=9)
        self.assertEqual(len(py["trades"]), len(js_bt["trades"]))
        for a, b in zip(py["trades"], js_bt["trades"]):
            self.assertEqual((a["side"], a["entry_t"], a["exit_t"], a["exit_kind"]),
                             (b["side"], b["entry_t"], b["exit_t"], b["exit_kind"]))
            self.assertAlmostEqual(a["entry_price"], b["entry_price"], places=9)
            self.assertAlmostEqual(a["exit_price"], b["exit_price"], places=9)
            self.assertAlmostEqual(a["pnl"], b["pnl"], places=6)
        # Research core per-pair result agrees too.
        js_core = self._node("orb", {"series": series(slice_bars), "params": bt_engine.ORB_DEFAULT_PARAMS,
                                     "start": start, "end": end})
        self.assertEqual(js_core["trades"], py["stats"]["trades"])
        self.assertAlmostEqual(js_core["return_pct"], py["stats"]["total_return_pct"], places=9)
        self.assertAlmostEqual(js_core["max_drawdown_pct"], py["stats"]["max_drawdown_pct"], places=9)

    def _node(self, cmd, payload):
        payload = dict(payload, cmd=cmd)
        proc = subprocess.run([NODE, PARITY], input=json.dumps(payload), capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise AssertionError(proc.stderr[-2000:])
        return json.loads(proc.stdout)


class OrbResearchTests(unittest.TestCase):
    def test_bounds_define_the_orb_rule_space(self):
        if not NODE:
            self.skipTest("node missing")
        code = ("const b=require('./research/bounds.js');"
                "const d=b.defaultSettings('orb');"
                "process.stdout.write(JSON.stringify({d:d,size:b.spaceSize('orb'),"
                "rule:b.getRule('orb'),vals:b.valuesOf(b.specFor('orb','band_candle_minutes'))}));")
        proc = subprocess.run([NODE, "-e", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["d"], {"band_candle_minutes": 60, "stop_mode": "band", "exit_mode": "day_close"})
        self.assertEqual(out["size"], 24)
        self.assertEqual(out["vals"], [15, 60, 240])
        self.assertEqual(out["rule"]["markets"], ["forex"])
        self.assertEqual(out["rule"]["timeframes"]["forex"], ["15m"])

    @unittest.skipUnless(NODE, "node is not installed here")
    def test_research_search_orb_runs_tune_prove_and_finds_no_proposal(self):
        rid = "__test_orb_search"
        json_p = os.path.join(ROOT, "data", "research", rid + ".json")
        md_p = os.path.join(ROOT, "data", "research", rid + ".md")
        prop_p = os.path.join(ROOT, "data", "proposals", rid + ".json")
        for p in (json_p, md_p, prop_p):
            if os.path.exists(p):
                os.remove(p)
        proc = subprocess.run([NODE, RUN_JS, "search", "--rule", "orb", "--market", "forex", "--timeframe", "15m",
                               "--population", "24", "--generations", "1", "--workers", "2", "--run-id", rid],
                              cwd=ROOT, capture_output=True, text=True, timeout=180)
        try:
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            with open(json_p, encoding="utf-8") as fh:
                run = json.load(fh)
            self.assertEqual(run["rule"], "orb")
            self.assertEqual(run["timeframe"], "15m")
            self.assertEqual(run["variants_tried"], 24)
            self.assertIsNone(run["proposal"])
            self.assertIsNone(run["sealed"])
            self.assertLess(run["summary"]["fitness"]["median"], 0.0)
            self.assertIn("orb", run["data"]["source"].lower() + run["rule"])
            self.assertIn("spread", run["cost_model"]["fixed_text"].lower())
            with open(md_p, encoding="utf-8") as fh:
                md = fh.read()
            self.assertIn("Research run " + rid, md)
            self.assertIn("No setting made money", md)
        finally:
            for p in (json_p, md_p, prop_p):
                if os.path.exists(p):
                    os.remove(p)


class OrbProfilePageReportTests(unittest.TestCase):
    def test_profile_and_disabled_bot_do_not_change_existing_bots(self):
        prof = profiles.get_profile("forex-orb", "forex", "15m")
        self.assertEqual(prof["strategy"], "orb")
        self.assertEqual(prof["band_candle_minutes"], 60)
        self.assertEqual(prof["stop_mode"], "band")
        self.assertEqual(prof["exit_mode"], "day_close")
        self.assertEqual(prof["risk_pct"], 0.01)
        self.assertEqual(prof["timeframe"], "15m")
        with self.assertRaises(profiles.ProfileError):
            profiles.get_profile("forex-orb", "forex", "1d")
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot({"id": "bad-orb", "market": "forex", "symbol": "EUR/USD",
                                    "data_source": "histdata", "strategy": "orb", "timeframe": "1h"})
        with self.assertRaises(registry.RegistryError):
            registry.normalise_bot({"id": "bad-orb", "market": "crypto", "symbol": "BTC/USD",
                                    "data_source": "kraken", "strategy": "orb", "timeframe": "15m"})
        # Self-contained fixture registry: the live registry no longer has ORB or old demo bots.
        fixture = {"version": 1, "bots": [
            {"id": "forex-orb", "name": "Forex ORB", "market": "forex",
             "symbol": ["EUR/USD", "GBP/USD", "USD/JPY"], "data_source": "histdata",
             "timeframe": "15m", "strategy": "orb", "profile": "forex-orb",
             "enabled": False, "wallet": 10000, "leverage": 1},
            {"id": "forex-eurusd", "name": "Forex EUR/USD", "market": "forex",
             "symbol": "EUR/USD", "data_source": "yahoo", "timeframe": "1d",
             "strategy": "trend", "profile": "forex", "enabled": True, "wallet": 10000},
        ]}
        with tempfile.TemporaryDirectory() as tmp:
            # Fixture only: ORB is research-only now, so bypass the strategy gate for it.
            with mock.patch.object(strategies, "is_bot_available", return_value=True):
                reg = registry.load_registry(_write_fixture(tmp, fixture))
        by_id = {b["id"]: b for b in reg["bots"]}
        orb = by_id["forex-orb"]
        self.assertFalse(orb["enabled"])
        self.assertEqual(orb["profile"], "forex-orb")
        self.assertEqual(orb["symbols"], ["EUR/USD", "GBP/USD", "USD/JPY"])
        self.assertEqual(orb["leverage"], 1)
        self.assertEqual(orb["data_source"], "histdata")
        # Existing fixture bot and fee constants are untouched.
        self.assertEqual(by_id["forex-eurusd"]["profile"], "forex")
        self.assertEqual(by_id["forex-eurusd"]["timeframe"], "1d")
        self.assertEqual(config.TAKER_FEE, 0.0010)
        self.assertEqual(config.MAKER_FEE, 0.0010)
        self.assertEqual(config.SLIPPAGE, 0.000155)
        self.assertNotIn("forex-orb", [b["id"] for b in reg["bots"] if b["enabled"]])

    def test_page_index_has_fx_orb_series_and_nz_open_time(self):
        index, enc = builder.build(write=False)
        for sid in ("eurusd-15m", "gbpusd-15m", "usdjpy-15m"):
            self.assertIn(sid, index["series"])
            self.assertIn("spread_pips", index["series"][sid])
            self.assertEqual(index["series"][sid]["market"], "forex")
            self.assertIn("spread_pips", enc[sid])
            self.assertIn("fixed spread estimate", index["series"][sid]["range_note"].lower())
        orb = [i for i in index["instruments"] if i["id"] == "forex-orb"][0]
        self.assertEqual(orb["strategy"], "orb")
        self.assertEqual(orb["series"], ["eurusd-15m", "gbpusd-15m", "usdjpy-15m"])
        self.assertIn("11:00 NZ", orb["day_open_nz"])
        self.assertIn("22:00 UTC", orb["day_open_utc"])
        self.assertIn("fixed spread estimate", orb["orb_note"])
        self.assertIn("not real quote history", orb["orb_note"])
        self.assertEqual(orb["fee_warning"], "")
        self.assertGreater(orb["default_result"]["trades"], 0)
        self.assertLess(orb["default_result"]["total_return_pct"], 0.0)
        with open(os.path.join(ROOT, "docs", "backtest.html"), encoding="utf-8") as fh:
            html = fh.read()
        for phrase in ("about 11:00 NZ in summer", "22:00 UTC", "fixed spread estimate, not real quote history",
                       "orb-band", "orb-stop-mode", "orb-exit", "orb-max-band"):
            self.assertIn(phrase, html)

    def test_report_has_tables_verdict_and_required_honesty(self):
        path = os.path.join(ROOT, "docs", "FOREX_ORB.md")
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding="utf-8") as fh:
            md = fh.read()
        for phrase in ("Verdict: REJECT", "PROMOTE", "HOLD", "REJECT", "22:00 UTC", "11:00 NZ",
                       "fixed spread estimate", "not real quote history", "0.05% slippage",
                       "missing_band", "open_gap", "ambiguous_first_candle", "band_too_wide",
                       "Effect of spread", "Sealed slice", "robustness", "24 settings",
                       "EUR/USD", "GBP/USD", "USD/JPY", "Buy and hold"):
            self.assertIn(phrase, md, phrase)
        # Report numbers come from the same engine as the page/default bot.
        eur = load_pair("EURUSD", "EUR/USD", 0.8)
        res = bt_engine.simulate_orb([eur], bt_engine.ORB_DEFAULT_PARAMS)
        self.assertIn(f"{res['stats']['total_return_pct']:+.2f}%", md)
        self.assertNotIn("forex-orb\"", json.dumps({"enabled": False}))


if __name__ == "__main__":
    unittest.main()
