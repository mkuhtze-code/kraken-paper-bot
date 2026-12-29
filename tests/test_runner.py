"""End-to-end tests for one bot run: trades, reruns, errors, kill switch."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner  # noqa: E402
from kraken_api import KrakenError  # noqa: E402

T0 = 1_700_000_000
STEP = 4 * 3600


def series(t_start, closes, highs=None):
    out = []
    for i, c in enumerate(closes):
        out.append({"t": t_start + i * STEP, "o": c, "h": highs[i] if highs else c + 0.5,
                    "l": c - 0.5, "c": c, "v": 1.0})
    return out


def uptrend(t_start=T0, n=130, start=100.0, step=1.0):
    return series(t_start, [start + step * i for i in range(1, n + 1)])


def flat(t_start=T0, n=130, level=100.0):
    return series(t_start, [level] * n)


class FakeClient:
    """Stands in for Kraken. Returns stored candles and prices."""

    def __init__(self, prices, candles):
        self.prices = prices
        self.candles_by_pair = candles
        self.calls = []

    def price(self, pair):
        self.calls.append(("price", pair))
        value = self.prices[pair]
        if isinstance(value, Exception):
            raise value
        return value

    def candles(self, pair):
        self.calls.append(("candles", pair))
        value = self.candles_by_pair[pair]
        if isinstance(value, Exception):
            raise value
        return [dict(c) for c in value]


def actions(records, pair=None):
    return [(r["pair"], r["kind"], r["action"]) for r in records if pair is None or r["pair"] == pair]


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = self.tmp.name
        self.paths = runner.Paths(
            state=os.path.join(base, "data", "state.json"),
            log=os.path.join(base, "data", "log.jsonl"),
            paused_file=os.path.join(base, "data", "PAUSED"),
            dashboard=os.path.join(base, "docs", "data", "dashboard.json"),
        )
        self.t = 1_800_000_000  # wall clock (not the candle clock)
        self.btc_up = uptrend()          # closes 101..230, last close 230
        self.eth_flat = flat(level=100.0)
        self.prices = {"BTC/USD": 230.0, "ETH/USD": 100.0}
        self.candles = {"BTC/USD": self.btc_up, "ETH/USD": self.eth_flat}
        self.last_btc_ts = self.btc_up[-1]["t"]

    def tearDown(self):
        self.tmp.cleanup()

    def now(self, minutes=0):
        import datetime as dt
        return dt.datetime.fromtimestamp(self.t + minutes * 60, dt.timezone.utc)

    def test_buy_signal_opens_position_with_stop_and_one_percent_risk(self):
        rec = runner.run_once(FakeClient(self.prices, self.candles), self.paths, self.now())
        state = runner.load_state(self.paths.state, runner.iso(self.now()))

        self.assertIn(("BTC/USD", "trade", "BUY"), actions(rec))
        self.assertNotIn(("ETH/USD", "trade", "BUY"), actions(rec))
        pos = state["positions"]["BTC/USD"]
        self.assertAlmostEqual(pos["entry_price"], 230.0)
        self.assertAlmostEqual(pos["stop_price"], 230.0 * 0.95)   # 5% hard stop (rules v2)
        self.assertLess(pos["risk_amount"], 100.0 + 1e-6)  # 1% of $10,000, less or equal
        self.assertLessEqual(pos["risk_pct_of_equity"], 1.0)
        self.assertEqual(state["trades"], [])
        self.assertEqual(len(state["positions"]), 1)
        self.assertEqual(state["last_processed_candle"]["BTC/USD"], self.last_btc_ts)

        buy = [r for r in rec if r["kind"] == "trade" and r["action"] == "BUY"][0]
        self.assertIn("Hard stop", buy["reason"])
        self.assertIn("5% below entry", buy["reason"])
        self.assertIn("1.00% of equity", buy["reason"])
        self.assertIn("100-bar average", buy["reason"])

    def test_rerun_with_same_candle_does_not_duplicate_trade(self):
        client = FakeClient(self.prices, self.candles)
        runner.run_once(client, self.paths, self.now())
        rec2 = runner.run_once(client, self.paths, self.now(15))
        rec3 = runner.run_once(client, self.paths, self.now(30))
        state = runner.load_state(self.paths.state, runner.iso(self.now()))

        self.assertEqual(list(state["positions"].keys()), ["BTC/USD"])
        self.assertEqual(len(state["positions"]), 1)
        self.assertEqual(state["trades"], [])
        # Only one BUY in the whole log.
        log = runner.tail_jsonl(self.paths.log, 500)
        buys = [r for r in log if r["kind"] == "trade" and r["action"] == "BUY"]
        self.assertEqual(len(buys), 1)
        for rec in (rec2, rec3):
            skips = [r for r in rec if r["kind"] == "skip" and r["pair"] == "BTC/USD"]
            self.assertTrue(any("No new closed 4h candle" in r["reason"] for r in skips))
        self.assertIn(("BTC/USD", "check", "HOLD"), actions(rec2))

    def test_trend_break_closes_position_while_price_is_above_stop(self):
        client = FakeClient(self.prices, self.candles)
        runner.run_once(client, self.paths, self.now())
        # Price runs up a lot (so the 100-bar average rises well above the fixed
        # stop), then a new 4h candle closes below the average but still above
        # the stop. The exit must be the trend-break rule, not the stop.
        last_ts = self.last_btc_ts
        extra = series(last_ts + STEP, [234.0 + 12.0 * i for i in range(60)])
        drop = {"t": extra[-1]["t"] + STEP, "o": 405.0, "h": 405.0, "l": 399.0, "c": 400.0, "v": 1.0}
        self.candles["BTC/USD"] = self.btc_up + extra + [drop]
        client.prices["BTC/USD"] = 400.0
        rec = runner.run_once(client, self.paths, self.now(15))
        state = runner.load_state(self.paths.state, runner.iso(self.now()))

        self.assertIn(("BTC/USD", "trade", "SELL"), actions(rec))
        self.assertEqual(state["positions"], {})
        self.assertEqual(len(state["trades"]), 1)
        trade = state["trades"][0]
        self.assertEqual(trade["exit_kind"], "trend_break")
        self.assertIn("Trend broken", trade["exit_reason"])
        self.assertAlmostEqual(trade["exit_price"], 400.0)
        self.assertGreater(trade["exit_price"], trade["stop_price"])
        self.assertGreater(trade["pnl"], 0)

    def test_stop_hit_closes_position_and_loss_is_about_one_percent(self):
        client = FakeClient(self.prices, self.candles)
        runner.run_once(client, self.paths, self.now())
        state = runner.load_state(self.paths.state, runner.iso(self.now()))
        pos = state["positions"]["BTC/USD"]
        equity_at_entry = pos["equity_at_entry"]
        stop = pos["stop_price"]

        # New candle exists but price is at the stop: the stop must fire.
        new_bar = {"t": self.last_btc_ts + STEP, "o": 150.0, "h": 158.0, "l": 140.0, "c": 155.0, "v": 1.0}
        self.candles["BTC/USD"] = self.btc_up + [new_bar]
        client.prices["BTC/USD"] = stop
        rec = runner.run_once(client, self.paths, self.now(15))
        state = runner.load_state(self.paths.state, runner.iso(self.now()))

        self.assertIn(("BTC/USD", "trade", "SELL"), actions(rec))
        trade = state["trades"][0]
        self.assertEqual(trade["exit_kind"], "stop")
        self.assertIn("STOP HIT", trade["exit_reason"])
        self.assertAlmostEqual(trade["pnl"], -pos["risk_amount"], places=6)
        self.assertLessEqual(-trade["pnl"], -pos["risk_amount"] + 1e-6)
        self.assertLessEqual(-trade["pnl"], equity_at_entry * 0.01 + 1e-6)
        self.assertEqual(state["positions"], {})

        # A later rerun on the same data must not sell again.
        rec2 = runner.run_once(client, self.paths, self.now(30))
        state = runner.load_state(self.paths.state, runner.iso(self.now()))
        self.assertEqual(len(state["trades"]), 1)
        self.assertNotIn(("BTC/USD", "trade", "SELL"), actions(rec2))
        self.assertEqual(state["positions"], {})

    def test_price_error_is_logged_and_run_does_not_crash(self):
        self.candles["ETH/USD"] = KrakenError("Ticker timeout")
        self.prices["BTC/USD"] = KrakenError("HTTP 503")
        rec = runner.run_once(FakeClient(self.prices, self.candles), self.paths, self.now())
        state = runner.load_state(self.paths.state, runner.iso(self.now()))

        errors = [r for r in rec if r["kind"] == "error"]
        self.assertGreaterEqual(len(errors), 2)
        self.assertTrue(any("live price" in r["reason"] for r in errors))
        self.assertEqual(state["positions"], {})
        self.assertFalse(state["last_check"]["ok"])
        self.assertTrue(os.path.exists(self.paths.state))
        self.assertTrue(os.path.exists(self.paths.dashboard))

        # Next run with healthy data works normally.
        good = FakeClient({"BTC/USD": 230.0, "ETH/USD": 100.0}, {"BTC/USD": self.btc_up, "ETH/USD": self.eth_flat})
        rec2 = runner.run_once(good, self.paths, self.now(15))
        state = runner.load_state(self.paths.state, runner.iso(self.now()))
        self.assertIn(("BTC/USD", "trade", "BUY"), actions(rec2))
        self.assertTrue(state["last_check"]["ok"])
        self.assertNotIn(("ETH/USD", "trade", "BUY"), actions(rec2))

    def test_candle_error_is_logged_and_stop_still_works(self):
        client = FakeClient(self.prices, self.candles)
        runner.run_once(client, self.paths, self.now())
        state = runner.load_state(self.paths.state, runner.iso(self.now()))
        stop = state["positions"]["BTC/USD"]["stop_price"]

        broken = FakeClient({"BTC/USD": stop - 1.0, "ETH/USD": 100.0},
                            {"BTC/USD": KrakenError("bad json"), "ETH/USD": KrakenError("bad json")})
        rec = runner.run_once(broken, self.paths, self.now(15))
        state = runner.load_state(self.paths.state, runner.iso(self.now()))
        self.assertTrue(any(r["kind"] == "error" and r["pair"] == "BTC/USD" for r in rec))
        self.assertIn(("BTC/USD", "trade", "SELL"), actions(rec))
        self.assertEqual(state["trades"][0]["exit_kind"], "stop")
        self.assertFalse(state["last_check"]["ok"])

    def test_candle_error_without_position_does_nothing(self):
        client = FakeClient({"BTC/USD": 230.0, "ETH/USD": 100.0},
                            {"BTC/USD": KrakenError("bad json"), "ETH/USD": KrakenError("bad json")})
        rec = runner.run_once(client, self.paths, self.now())
        state = runner.load_state(self.paths.state, runner.iso(self.now()))
        self.assertEqual(state["positions"], {})
        self.assertEqual(state["trades"], [])
        self.assertTrue(any("candles" in r["reason"] for r in rec if r["kind"] == "error"))
        # Candle not processed, so the next good run can still trade that candle.
        good = FakeClient(self.prices, self.candles)
        rec2 = runner.run_once(good, self.paths, self.now(15))
        self.assertIn(("BTC/USD", "trade", "BUY"), actions(rec2))

    def test_pause_blocks_all_trades_and_resume_restores(self):
        runner.set_pause(self.paths, True, "owner test", self.now())
        self.assertTrue(os.path.exists(self.paths.paused_file))
        rec = runner.run_once(FakeClient(self.prices, self.candles), self.paths, self.now(15))
        state = runner.load_state(self.paths.state, runner.iso(self.now()))
        self.assertEqual(state["positions"], {})
        self.assertEqual(state["trades"], [])
        self.assertIn(("ALL", "system", "PAUSED"), actions(rec))
        with open(self.paths.dashboard, "r", encoding="utf-8") as fh:
            dash = json.load(fh)
        self.assertTrue(dash["paused"])

        runner.set_pause(self.paths, False, "", self.now(30))
        self.assertFalse(os.path.exists(self.paths.paused_file))
        rec2 = runner.run_once(FakeClient(self.prices, self.candles), self.paths, self.now(45))
        self.assertIn(("BTC/USD", "trade", "BUY"), actions(rec2))
        state = runner.load_state(self.paths.state, runner.iso(self.now()))
        self.assertFalse(state["paused"])
        self.assertEqual(len(state["positions"]), 1)

    def test_drawdown_kill_switch_blocks_new_entries(self):
        state = runner.load_state(self.paths.state, runner.iso(self.now()))
        state["peak_equity"] = runner.STARTING_BALANCE
        state["max_drawdown_pct"] = 30.0  # above the 25% limit
        state["cash"] = 7000.0
        runner.save_state(self.paths.state, state)
        rec = runner.run_once(FakeClient(self.prices, self.candles), self.paths, self.now())
        state = runner.load_state(self.paths.state, runner.iso(self.now()))
        self.assertEqual(state["positions"], {})
        self.assertTrue(any("kill switch" in r["reason"] for r in rec if r["kind"] == "skip"))
        with open(self.paths.dashboard, "r", encoding="utf-8") as fh:
            dash = json.load(fh)
        self.assertTrue(dash["entries_blocked_by_drawdown"])

    def test_dashboard_snapshot_has_everything_the_phone_needs(self):
        client = FakeClient(self.prices, self.candles)
        runner.run_once(client, self.paths, self.now())
        client.prices["BTC/USD"] = 240.0
        runner.run_once(client, self.paths, self.now(15))
        with open(self.paths.dashboard, "r", encoding="utf-8") as fh:
            dash = json.load(fh)

        for key in ("equity", "pnl", "pnl_pct", "starting_balance", "max_drawdown_pct", "fees_paid",
                    "open_positions", "recent_trades", "curve", "market", "recent_log", "last_check",
                    "paused", "paper_only", "stats"):
            self.assertIn(key, dash)
        self.assertTrue(dash["paper_only"])
        self.assertEqual(dash["starting_balance"], 10000.0)
        self.assertGreater(dash["equity"], dash["starting_balance"])
        pos = dash["open_positions"][0]
        self.assertEqual(pos["pair"], "BTC/USD")
        self.assertLess(pos["stop_price"], pos["last_price"])
        self.assertGreater(pos["distance_to_stop_pct"], 0)
        self.assertTrue(dash["last_check"]["ok"])
        self.assertGreaterEqual(len(dash["curve"]), 2)
        self.assertGreaterEqual(len(dash["recent_log"]), 2)
        self.assertEqual(len(dash["market"]), 2)

        # Data survives a reload from disk (nothing is lost between runs).
        state = runner.load_state(self.paths.state, runner.iso(self.now()))
        self.assertEqual(len(state["equity_curve"]), 2)
        self.assertEqual(state["last_processed_candle"]["BTC/USD"], self.last_btc_ts)
        self.assertEqual(state["rules_version"], runner.RULES_VERSION)
        self.assertEqual(dash["rules"]["version"], runner.RULES_VERSION)
        self.assertEqual(dash["settings"]["stop_pct"], 5.0)
        self.assertEqual(dash["settings"]["ma_period"], 100)

    def test_old_rules_account_is_archived_and_reset_not_managed_by_new_rules(self):
        # An account opened under rules v1 that still holds a position.
        old = runner.ledger.new_state("2026-12-01T00:00:00Z")
        old["rules_version"] = 1
        old["cash"] = 5000.0
        old["positions"]["ETH/USD"] = {
            "pair": "ETH/USD", "qty": 1.0, "entry_price": 3000.0, "entry_time": "2026-12-01T00:00:00Z",
            "entry_candle": 1, "stop_price": 2940.0, "entry_fee": 12.0, "risk_amount": 72.0,
            "risk_pct_of_equity": 0.72, "equity_at_entry": 10000.0, "entry_reason": "old rule buy",
            "last_price": 3000.0,
        }
        runner.save_state(self.paths.state, old)

        rec = runner.run_once(FakeClient(self.prices, self.candles), self.paths, self.now())
        state = runner.load_state(self.paths.state, runner.iso(self.now()))

        # The log says what happened, in plain words.
        resets = [r for r in rec if r["action"] == "RESET"]
        self.assertEqual(len(resets), 1)
        self.assertIn("Rules changed from version 1 to 2", resets[0]["reason"])
        self.assertIn("archived", resets[0]["reason"])
        self.assertIn("ETH/USD", resets[0]["reason"])

        # The old account is kept in data/archive/ with its old-rule position.
        archive_dir = os.path.join(os.path.dirname(self.paths.state), "archive")
        files = os.listdir(archive_dir)
        self.assertEqual(len(files), 1)
        with open(os.path.join(archive_dir, files[0]), "r", encoding="utf-8") as fh:
            archived = json.load(fh)
        self.assertEqual(archived["rules_version"], 1)
        self.assertIn("ETH/USD", archived["positions"])
        self.assertEqual(archived["positions"]["ETH/USD"]["entry_reason"], "old rule buy")

        # The fresh account starts at $10,000 under the new rules; the old ETH
        # position was NOT closed or managed by the new rules; only the new
        # BTC/USD signal trades.
        self.assertEqual(state["rules_version"], 2)
        self.assertEqual(state["starting_balance"], 10000.0)
        self.assertNotIn("ETH/USD", state["positions"])
        self.assertIn("BTC/USD", state["positions"])
        self.assertEqual(state["trades"], [])
        self.assertEqual(state["positions"]["BTC/USD"]["entry_price"], 230.0)
        log = runner.tail_jsonl(self.paths.log, 500)
        self.assertFalse(any(r["pair"] == "ETH/USD" and r["kind"] == "trade" for r in log))

        # A second run does not reset again.
        rec2 = runner.run_once(FakeClient(self.prices, self.candles), self.paths, self.now(15))
        self.assertFalse(any(r["action"] == "RESET" for r in rec2))
        self.assertEqual(len(os.listdir(archive_dir)), 1)


if __name__ == "__main__":
    unittest.main()
