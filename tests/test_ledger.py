"""Tests for the paper ledger: stops, risk cap, exits, no duplicate trades."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ledger  # noqa: E402
from config import STARTING_BALANCE, TAKER_FEE  # noqa: E402
from strategy import RISK_PCT, STOP_PCT  # noqa: E402

NOW = "2026-12-29T00:00:00Z"


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.state = ledger.new_state(NOW)

    def open(self, pair="BTC/USD", price=78000.0, candle=1000, reason="test signal"):
        pos, msg = ledger.open_position(self.state, pair, price, NOW, candle, reason)
        self.assertIsNotNone(pos, msg)
        return pos

    # --- stop always set ---------------------------------------------------
    def test_open_always_sets_hard_stop_below_entry(self):
        pos = self.open(price=61230.0)
        self.assertIsNotNone(pos["stop_price"])
        self.assertLess(pos["stop_price"], pos["entry_price"])
        self.assertAlmostEqual(pos["stop_price"], 61230.0 * (1 - STOP_PCT), places=6)

    def test_open_refuses_bad_price(self):
        for bad in (0, -5, None):
            pos, msg = ledger.open_position(self.state, "BTC/USD", bad, NOW, 1, "x")
            self.assertIsNone(pos)
            self.assertIn("Refused", msg)
        self.assertEqual(self.state["positions"], {})

    # --- risk never above 1% -----------------------------------------------
    def test_risk_never_above_one_percent(self):
        for price in (0.01, 1.0, 25.5, 1567.28, 48812.0, 250000.0):
            state = ledger.new_state(NOW)
            pos, msg = ledger.open_position(state, "BTC/USD", price, NOW, 5, "signal")
            self.assertIsNotNone(pos, msg)
            self.assertLessEqual(pos["risk_amount"], STARTING_BALANCE * RISK_PCT + 1e-6)
            self.assertLessEqual(pos["risk_pct_of_equity"], 1.0 + 1e-9)

    def test_actual_loss_at_stop_is_within_one_percent_of_equity(self):
        pos = self.open(price=48812.0)
        equity_before = STARTING_BALANCE
        worst_loss = pos["risk_amount"]
        trade, msg = ledger.close_position(self.state, "BTC/USD", pos["stop_price"], NOW, "stop", "stop hit")
        self.assertIsNotNone(trade, msg)
        # Fees are inside the risk budget, so the loss at the stop is <= 1%.
        self.assertLessEqual(-trade["pnl"], equity_before * RISK_PCT + 1e-6)
        self.assertAlmostEqual(-trade["pnl"], worst_loss, places=6)

    def test_position_never_uses_more_cash_than_available(self):
        pos = self.open(price=100.0)
        spent = pos["qty"] * pos["entry_price"] + pos["entry_fee"]
        self.assertLessEqual(spent, STARTING_BALANCE + 1e-9)
        self.assertGreaterEqual(self.state["cash"], 0.0)

    def test_small_account_does_not_go_negative(self):
        state = ledger.new_state(NOW, starting_balance=20.0)
        pos, msg = ledger.open_position(state, "ETH/USD", 1567.0, NOW, 1, "signal")
        self.assertIsNotNone(pos, msg)
        self.assertGreaterEqual(state["cash"], 0.0)
        self.assertLessEqual(pos["risk_amount"], 20.0 * RISK_PCT + 1e-6)

    def test_size_position_math(self):
        qty, loss = ledger.size_position(10000.0, 100.0, 98.0, fee_rate=0.004, risk_pct=0.01)
        # Worst case per coin = 2.00 + 0.40 + 0.392 = 2.792; 100 / 2.792 = 35.8 coins.
        self.assertAlmostEqual(qty, 35.81661891, places=6)
        self.assertLessEqual(loss, 100.0 + 1e-9)

    # --- no trade without an exit ------------------------------------------
    def test_every_closed_trade_has_an_exit(self):
        pos = self.open()
        trade, _ = ledger.close_position(self.state, "BTC/USD", pos["entry_price"] * 1.05, NOW, "trend_break", "close below average")
        for key in ("exit_price", "exit_time", "exit_kind", "exit_reason", "pnl"):
            self.assertIn(key, trade)
            self.assertNotEqual(trade[key], None)
        self.assertEqual(trade["exit_kind"], "trend_break")
        self.assertEqual(trade["stop_price"], pos["stop_price"])
        self.assertIn("entry_reason", trade)

    def test_close_without_position_is_refused(self):
        trade, msg = ledger.close_position(self.state, "BTC/USD", 100.0, NOW, "stop", "x")
        self.assertIsNone(trade)
        self.assertEqual(self.state["trades"], [])
        self.assertAlmostEqual(self.state["cash"], STARTING_BALANCE)

    def test_fees_are_tracked_and_charged_both_ways(self):
        pos = self.open(price=1000.0)
        entry_fee = pos["entry_fee"]
        self.assertAlmostEqual(entry_fee, pos["qty"] * 1000.0 * TAKER_FEE, places=9)
        trade, _ = ledger.close_position(self.state, "BTC/USD", 1100.0, NOW, "trend_break", "exit")
        self.assertAlmostEqual(trade["exit_fee"], pos["qty"] * 1100.0 * TAKER_FEE, places=9)
        self.assertAlmostEqual(self.state["fees_paid"], trade["entry_fee"] + trade["exit_fee"], places=9)
        expected_pnl = pos["qty"] * 100.0 - trade["entry_fee"] - trade["exit_fee"]
        self.assertAlmostEqual(trade["pnl"], expected_pnl, places=6)
        self.assertAlmostEqual(self.state["cash"], STARTING_BALANCE + trade["pnl"], places=6)

    # --- reruns do not duplicate trades ------------------------------------
    def test_same_signal_candle_is_traded_only_once(self):
        self.open(candle=111)
        pos2, msg = ledger.open_position(self.state, "BTC/USD", 79000.0, NOW, 111, "signal again")
        self.assertIsNone(pos2)
        self.assertIn("already", msg.lower())
        self.assertEqual(len(self.state["positions"]), 1)

    def test_same_candle_cannot_reopen_after_close(self):
        pos = self.open(candle=222)
        ledger.close_position(self.state, "BTC/USD", 79000.0, NOW, "stop", "stop hit")
        pos2, msg = ledger.open_position(self.state, "BTC/USD", 78500.0, NOW, 222, "signal again")
        self.assertIsNone(pos2)
        self.assertIn("already traded", msg)
        self.assertEqual(len(self.state["trades"]), 1)
        self.assertEqual(self.state["positions"], {})

    def test_one_position_per_pair(self):
        self.open(pair="BTC/USD", candle=1)
        pos2, msg = ledger.open_position(self.state, "BTC/USD", 79000.0, NOW, 2, "signal")
        self.assertIsNone(pos2)
        self.assertIn("already have an open position", msg)
        # A different pair is allowed (max one per pair).
        pos3, msg3 = ledger.open_position(self.state, "ETH/USD", 3000.0, NOW, 2, "signal")
        self.assertIsNotNone(pos3, msg3)
        self.assertEqual(len(self.state["positions"]), 2)

    # --- equity and drawdown ------------------------------------------------
    def test_equity_and_drawdown(self):
        ledger.mark(self.state, NOW, 1, {})
        self.assertAlmostEqual(ledger.current_equity(self.state), STARTING_BALANCE)
        self.assertEqual(self.state["max_drawdown_pct"], 0.0)

        pos = self.open(price=100.0, candle=10)
        # Price falls 20% (stop would have fired in the runner, but mark still works).
        ledger.mark(self.state, NOW, 2, {"BTC/USD": 80.0})
        equity = ledger.current_equity(self.state, {"BTC/USD": 80.0})
        self.assertLess(equity, STARTING_BALANCE)
        expected_dd = (STARTING_BALANCE - equity) / STARTING_BALANCE * 100.0
        self.assertAlmostEqual(self.state["max_drawdown_pct"], expected_dd, places=6)
        self.assertEqual(self.state["peak_equity"], STARTING_BALANCE)
        self.assertGreater(pos["qty"], 0)

        # A new high lowers the current drawdown but the max drawdown stays.
        ledger.mark(self.state, NOW, 3, {"BTC/USD": 130.0})
        self.assertGreater(self.state["peak_equity"], STARTING_BALANCE)
        self.assertAlmostEqual(self.state["max_drawdown_pct"], expected_dd, places=6)

    def test_equity_curve_is_thinned_not_lost(self):
        self.state["curve_limit"] = 10
        for i in range(60):
            ledger.mark(self.state, NOW, i, {})
        self.assertLessEqual(len(self.state["equity_curve"]), 11)
        self.assertEqual(self.state["equity_curve"][-1]["ts"], 59)
        self.assertEqual(self.state["equity_curve"][0]["ts"], 0)


if __name__ == "__main__":
    unittest.main()
