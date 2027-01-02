"""Tests for owner alerts: formatting, missing secret, failed sends, heartbeat, daily summary."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import notify  # noqa: E402
import runner  # noqa: E402

NOW = dt.datetime(2027, 1, 2, 12, 0, 0, tzinfo=dt.timezone.utc)
TS = int(NOW.timestamp())


class FormattingTests(unittest.TestCase):
    def test_every_message_starts_with_bot_name_and_is_short(self):
        name = "Challenge 100 to 1000"
        msgs = [
            notify.format_entry(name, "BTC/USD", "long", qty=0.01, price=95000, notional=950),
            notify.format_close(name, "BTC/USD", "long", -5.12, "stop", price=94000),
            notify.format_close(name, "ETH/USD", "short", 12.5, "trend_break", price=3000),
            notify.format_pause(name, "Paused by owner", by="owner"),
            notify.format_pause(name, "Drawdown rule fired", by="scorecard"),
            notify.format_kill(name, "KILL RULE: equity $39.80 touched the $40.00 floor", kind="kill_floor"),
            notify.format_kill(name, "Stopped: loss cap $20 reached", kind="loss_cap"),
            notify.format_kill(name, "Stopped: 30 day run ended", kind="duration"),
            notify.format_error(name, "SourceError: timeout"),
        ]
        for msg in msgs:
            self.assertTrue(msg.startswith(name + "\n"), msg)
            self.assertLessEqual(len(msg.splitlines()), 4, msg)
            self.assertNotIn("{", msg)
            self.assertNotIn("😀", msg)
        self.assertIn("New entry: LONG BTC/USD", msgs[0])
        self.assertIn("size $950.00", msgs[0])
        self.assertIn("Stop hit: LONG BTC/USD", msgs[1])
        self.assertIn("P/L: $-5.12", msgs[1])
        self.assertIn("Trade closed: SHORT ETH/USD", msgs[2])
        self.assertIn("Paused by owner", msgs[3])
        self.assertIn("Bot paused by scorecard", msgs[4])
        self.assertIn("Bot killed: floor reached", msgs[5])
        self.assertIn("Bot killed: loss cap reached", msgs[6])
        self.assertIn("Bot killed: time up", msgs[7])
        self.assertIn("Tick failed", msgs[8])


class SendSafetyTests(unittest.TestCase):
    def test_missing_secret_skips_and_logs_once_without_raising(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = os.path.join(tmp, "alerts.json")
            old = notify._MISSING_LOGGED
            notify._MISSING_LOGGED = False
            try:
                with mock.patch.dict(os.environ, {"NOTIFY_STORE": store}, clear=False):
                    os.environ.pop("NOTIFY_WEBHOOK_URL", None)
                    self.assertFalse(notify.send("Bot A\nPaused", store=store))
                    self.assertFalse(notify.send("Bot A\nPaused", store=store))
            finally:
                notify._MISSING_LOGGED = old
            doc = notify.load_store(store)
            self.assertEqual(len(doc["recent"]), 1)
            self.assertTrue(doc["last_result"]["skipped"])
            self.assertTrue(doc["missing_logged"])

    def test_failed_send_returns_false_and_logs_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = os.path.join(tmp, "alerts.json")
            with mock.patch("urllib.request.urlopen", side_effect=OSError("network down")):
                self.assertFalse(notify.send("Bot A\nTick failed", url="https://example.test/hook",
                                             store=store, timeout=1))
            doc = notify.load_store(store)
            self.assertFalse(doc["last_result"]["ok"])
            self.assertIn("network down", doc["last_result"]["detail"])
            self.assertEqual(len(doc["recent"]), 1)

    def test_json_url_posts_json_and_plain_url_posts_plain_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = os.path.join(tmp, "alerts.json")
            bodies = []

            class Resp:
                status = 200

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def getcode(self):
                    return 200

            def fake_urlopen(req, timeout=None):
                bodies.append((req.full_url, req.headers.get("Content-type"), req.data))
                return Resp()

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                self.assertTrue(notify.send("Bot A\nHi", url="https://ntfy.sh/topic", store=store))
                self.assertTrue(notify.send("Bot A\nHi", url="https://example.test/hook.json", store=store))
            self.assertEqual(bodies[0][1], "text/plain; charset=utf-8")
            self.assertEqual(bodies[0][2], b"Bot A\nHi")
            self.assertEqual(bodies[1][1], "application/json")
            self.assertEqual(json.loads(bodies[1][2])["text"], "Bot A\nHi")

    def test_failed_send_does_not_break_a_tick(self):
        sys.path.insert(0, os.path.join(ROOT, "tests"))
        from test_challenge import FakeBinance
        doc = json.load(open(os.path.join(ROOT, "data", "bots.json"), encoding="utf-8"))
        bot = next(b for b in doc["bots"] if b["id"] == "challenge-50-to-1000")
        bot = dict(bot)
        bot["symbols"] = ["BTC/USD"]
        with tempfile.TemporaryDirectory() as tmp:
            paths = runner.Paths(tmp)
            os.makedirs(os.path.dirname(paths.registry), exist_ok=True)
            with open(paths.registry, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "bots": [bot]}, fh)
            store = os.path.join(tmp, "data", "alerts.json")
            with mock.patch.dict(os.environ, {"NOTIFY_WEBHOOK_URL": "http://127.0.0.1:1/fail",
                                              "NOTIFY_STORE": store}):
                records = runner.tick_bot(bot, paths, NOW, TS, {bot["data_source"]: FakeBinance()})
            self.assertTrue(records)
            saved = json.load(open(paths.bot_state(bot["id"]), encoding="utf-8"))
            self.assertIn("last_check", saved)


class HeartbeatTests(unittest.TestCase):
    def test_silence_alerts_once_then_recovery_once_and_repeat_after_six_hours(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "heartbeat.json")
            store = os.path.join(tmp, "alerts.json")
            sent = []

            def fake_send(msg, url=None, store=None, timeout=5):
                sent.append(msg)
                return True

            doc = {"bots": [{"id": "b1", "last_check": {"ok": True, "ts": TS}}]}
            with mock.patch.object(notify, "send", side_effect=fake_send):
                # Fresh check: quiet.
                res = notify.heartbeat_check(NOW + dt.timedelta(minutes=10), doc,
                                             state_path, store=store, url="http://x")
                self.assertEqual(sent, [])
                self.assertFalse(res["alerting"])
                # Gap passes 45 minutes: one alert.
                res = notify.heartbeat_check(NOW + dt.timedelta(minutes=50), doc,
                                             state_path, store=store, url="http://x")
                self.assertEqual(len(sent), 1)
                self.assertIn("Heartbeat miss", sent[0])
                self.assertTrue(res["alerting"])
                # Next 15 minute checks stay quiet (no repeat spam).
                notify.heartbeat_check(NOW + dt.timedelta(minutes=65), doc,
                                       state_path, store=store, url="http://x")
                notify.heartbeat_check(NOW + dt.timedelta(minutes=80), doc,
                                       state_path, store=store, url="http://x")
                self.assertEqual(len(sent), 1)
                # After 6 hours of silence: one repeat.
                notify.heartbeat_check(NOW + dt.timedelta(minutes=50, hours=6, seconds=1), doc,
                                       state_path, store=store, url="http://x")
                self.assertEqual(len(sent), 2)
                self.assertIn("Heartbeat miss", sent[1])
                # Recovery: one alert, then quiet.
                good_doc = {"bots": [{"id": "b1",
                                      "last_check": {"ok": True, "ts": int((NOW + dt.timedelta(hours=7)).timestamp())}}]}
                res = notify.heartbeat_check(NOW + dt.timedelta(hours=7, minutes=5), good_doc,
                                             state_path, store=store, url="http://x")
                self.assertEqual(len(sent), 3)
                self.assertIn("Heartbeat recovered", sent[2])
                self.assertFalse(res["alerting"])
                notify.heartbeat_check(NOW + dt.timedelta(hours=7, minutes=20), good_doc,
                                       state_path, store=store, url="http://x")
                self.assertEqual(len(sent), 3)


class DailySummaryTests(unittest.TestCase):
    def test_daily_summary_numbers_from_fixture(self):
        doc = {
            "pool": {"total": 10120.4},
            "bots": [
                {"id": "challenge-50-to-1000", "name": "Challenge 100 to 1000", "equity": 104.2,
                 "open_positions": [{"pair": "ETH/USD", "side": "short"}],
                 "recent_trades": [{"exit_time": "2027-01-02T11:00:00Z", "pnl": 4.2},
                                   {"exit_time": "2027-01-01T11:00:00Z", "pnl": -1.0}],
                 "challenge": {"distance_to_floor_pct": 4.2}},
                {"id": "pinbar-level-1d", "name": "Pin Bar Level 1d", "equity": 10016.2,
                 "open_positions": [], "recent_trades": [],
                 "loss_cap_used_usd": 85.0, "loss_cap_remaining_usd": 15.0},
            ],
        }
        msg = notify.format_daily_summary(doc, NOW)
        self.assertTrue(msg.startswith("Paper bots\n"))
        self.assertIn("Pool equity: $10,120.40", msg)
        self.assertIn("Challenge 100 to 1000: $104.20 | open: 1 (SHORT ETH/USD)", msg)
        self.assertIn("Pin Bar Level 1d: $10,016.20 | open: 0 (none)", msg)
        self.assertIn("Trades today: 1", msg)
        self.assertIn("Near a limit:", msg)
        self.assertIn("4.2% above kill floor", msg)
        self.assertIn("loss cap $15.00 left", msg)


if __name__ == "__main__":
    unittest.main()
