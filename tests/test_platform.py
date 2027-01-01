"""Tests for the platform pieces: profiles, rules, registry, data sources, news, AI."""

import datetime as dt
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import ai  # noqa: E402
import data_sources  # noqa: E402
import news  # noqa: E402
import profiles  # noqa: E402
import registry  # noqa: E402
import rules  # noqa: E402
import strategy  # noqa: E402
from config import AI_MAX_HEADLINES_PER_CALL  # noqa: E402

T0 = 1_700_000_000
STEP_4H = 4 * 3600
STEP_1D = 24 * 3600


def bars(t_start, closes, step=STEP_4H, highs=None, lows=None):
    out = []
    for i, c in enumerate(closes):
        out.append({"t": t_start + i * step, "o": c, "h": highs[i] if highs else c + 0.5,
                    "l": lows[i] if lows else c - 0.5, "c": c, "v": 1.0})
    return out


def uptrend(n=130, start=100.0):
    return bars(T0, [start + i for i in range(1, n + 1)])


class ProfileTests(unittest.TestCase):
    def test_every_market_has_a_default_profile_with_atr_stop_and_1pct_cap(self):
        for market in ("crypto", "stock", "forex"):
            name = profiles.DEFAULT_PROFILE[market]
            p = profiles.get_profile(None, market)
            self.assertEqual(p["name"], name)
            self.assertEqual(p["market"], market)
            self.assertEqual(p["stop_mode"], "atr")
            self.assertGreater(p["stop_value"], 0)
            self.assertLessEqual(p["risk_pct"], 0.01)
            self.assertIsNotNone(p["exit_ma"])

    def test_markets_do_not_share_the_same_stop(self):
        crypto = profiles.get_profile("crypto")
        stock = profiles.get_profile("stock")
        forex = profiles.get_profile("forex")
        self.assertNotEqual(stock["ma_period"], crypto["ma_period"])
        self.assertNotEqual(forex["stop_value"], stock["stop_value"])
        self.assertTrue(stock["daily_only"] and forex["daily_only"])
        self.assertFalse(crypto["daily_only"])

    def test_bot1_profile_is_rules_v2_unchanged(self):
        p = profiles.get_profile("crypto-btceth-v2", "crypto")
        self.assertEqual(p["stop_mode"], "pct")
        self.assertEqual(p["stop_value"], strategy.STOP_PCT)
        self.assertEqual(p["ma_period"], strategy.MA_PERIOD)
        self.assertEqual(p["breakout"], strategy.BREAKOUT_LOOKBACK)
        self.assertEqual(p["slope_lb"], strategy.MA_SLOPE_LOOKBACK)
        self.assertEqual(p["exit_ma"], strategy.MA_PERIOD)
        self.assertEqual(p["risk_pct"], strategy.RISK_PCT)
        self.assertFalse(p["daily_only"])

    def test_profile_for_other_market_is_rejected(self):
        with self.assertRaises(profiles.ProfileError):
            profiles.get_profile("stock", "crypto")
        with self.assertRaises(profiles.ProfileError):
            profiles.get_profile("does-not-exist", "crypto")

    def test_risk_cap_cannot_be_raised_above_1pct(self):
        p = profiles.PROFILES["stock"]
        try:
            original = p["risk_pct"]
            p["risk_pct"] = 0.05
            self.assertEqual(profiles.get_profile("stock")["risk_pct"], 0.01)
        finally:
            p["risk_pct"] = original


class RuleTests(unittest.TestCase):
    def test_atr(self):
        c = bars(T0, [10, 11, 12, 11, 13, 14, 15, 14, 16, 17, 18, 17, 19, 20, 21, 20])
        a = rules.atr(c, 14)
        self.assertIsNotNone(a)
        self.assertGreater(a, 0)
        self.assertIsNone(rules.atr(c[:5], 14))

    def test_stop_for_pct_and_atr(self):
        pct = profiles.get_profile("crypto-btceth-v2", "crypto")
        self.assertAlmostEqual(rules.stop_for(pct, 100.0), 95.0)
        p = profiles.get_profile("crypto")
        self.assertAlmostEqual(rules.stop_for(p, 100.0, 2.0), 94.0)
        self.assertIsNone(rules.stop_for(p, 100.0, None))
        self.assertIsNone(rules.stop_for(p, 100.0, 0.0))
        self.assertIsNone(rules.stop_for(p, 100.0, 50.0))  # stop below zero is not valid

    def test_bot1_profile_matches_strategy_v2_checks(self):
        p = profiles.get_profile("crypto-btceth-v2", "crypto")
        up = uptrend()
        a, b = rules.evaluate_entry(up, p), strategy.evaluate_entry(up)
        self.assertEqual(a["ok"], b["ok"])
        self.assertEqual(a["above_ma"], b["above_ma"])
        self.assertEqual(a["fresh_high"], b["fresh_high"])
        self.assertEqual(a["ma_rising"], b["ma_rising"])
        down = list(reversed(up))
        down = [dict(x, t=T0 + i * STEP_4H) for i, x in enumerate(down)]
        self.assertFalse(rules.evaluate_entry(down, p)["ok"])
        broken = up + [{"t": up[-1]["t"] + STEP_4H, "o": 230.0, "h": 230.0, "l": 100.0, "c": 101.0, "v": 1.0}]
        self.assertTrue(rules.evaluate_exit(broken, p)["broken"])
        self.assertFalse(rules.evaluate_exit(up, p)["broken"])

    def test_daily_profile_needs_its_own_history_length(self):
        stock = profiles.get_profile("stock")
        self.assertEqual(rules.min_candles(stock), stock["ma_period"] + stock["slope_lb"])
        self.assertFalse(rules.evaluate_entry(uptrend(n=50), stock)["ok"])
        self.assertTrue(rules.evaluate_entry(uptrend(n=60), stock)["ok"])


class RegistryTests(unittest.TestCase):
    def test_repo_registry_has_bot1_xrp_nvda_and_forex(self):
        reg = registry.load_registry(os.path.join(ROOT, "data", "bots.json"))
        by_id = {b["id"]: b for b in reg["bots"]}
        self.assertIn("crypto-btc-eth", by_id)
        self.assertIn("crypto-xrp", by_id)
        self.assertIn("stock-nvda", by_id)
        self.assertIn("forex-eurusd", by_id)
        bot1 = by_id["crypto-btc-eth"]
        self.assertEqual(bot1["name"], "Crypto BTC/ETH")
        self.assertEqual(bot1["symbols"], ["BTC/USD", "ETH/USD"])
        self.assertEqual(bot1["wallet"], 10000.0)
        self.assertEqual(bot1["profile"], "crypto-btceth-v2")
        self.assertEqual(bot1["data_source"], "kraken")
        self.assertEqual(by_id["stock-nvda"]["market"], "stock")
        self.assertEqual(by_id["stock-nvda"]["profile"], "stock")
        self.assertEqual(by_id["forex-eurusd"]["profile"], "forex")
        # The disabled forex ORB research bot is the only disabled entry.
        self.assertTrue(all(b["enabled"] is True for b in reg["bots"] if b["id"] != "forex-orb"))
        self.assertFalse(by_id["forex-orb"]["enabled"])
        self.assertEqual(by_id["forex-orb"]["profile"], "forex-orb")
        self.assertEqual(by_id["forex-orb"]["strategy"], "orb")
        # The existing 4 bots keep their old timeframes (default: 4h crypto, 1d stock/forex).
        self.assertEqual(bot1["timeframe"], "4h")
        self.assertEqual(by_id["crypto-xrp"]["timeframe"], "15m")
        self.assertEqual(by_id["stock-nvda"]["timeframe"], "1d")
        self.assertEqual(by_id["forex-eurusd"]["timeframe"], "1d")
        # One fast demonstration bot: XRP on closed 15m candles, $10,000 paper wallet.
        fast = by_id["crypto-xrp-15m"]
        self.assertEqual(fast["name"], "Crypto XRP 15m")
        self.assertEqual(fast["symbols"], ["XRP/USD"])
        self.assertEqual(fast["timeframe"], "15m")
        self.assertEqual(fast["wallet"], 10000.0)
        self.assertEqual(fast["profile"], "crypto")

    def test_bad_entries_are_rejected(self):
        bad = [
            {"id": "x", "market": "crypto", "symbol": "BTC/USD", "data_source": "kraken"},            # id too short
            {"id": "ok-bot", "market": "bonds", "symbol": "X", "data_source": "yahoo"},               # bad market
            {"id": "ok-bot", "market": "stock", "symbol": "NVDA", "data_source": "kraken"},           # wrong source
            {"id": "ok-bot", "market": "crypto", "symbol": "BTC/USD", "data_source": "kraken", "profile": "stock"},
            {"id": "ok-bot", "market": "crypto", "symbol": "BTC/USD", "data_source": "kraken", "wallet": 0},
        ]
        for entry in bad:
            with self.assertRaises(registry.RegistryError):
                registry.normalise_bot(entry)

    def test_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bots.json")
            doc = {"version": 1, "bots": [registry.normalise_bot(
                {"id": "stock-msft", "name": "Stock MSFT", "market": "stock", "symbol": "MSFT",
                 "data_source": "yahoo", "enabled": True, "wallet": 5000, "profile": "stock"})]}
            registry.save_registry(doc, path)
            with open(path, "r", encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["bots"][0]["symbol"], "MSFT")
            self.assertEqual(saved["bots"][0]["profile"], "stock")
            back = registry.load_registry(path)
            self.assertEqual(back["bots"][0]["wallet"], 5000.0)


class DataSourceTests(unittest.TestCase):
    def test_symbol_names(self):
        self.assertEqual(data_sources.kraken_pair_name("BTC/USD"), "XBTUSD")
        self.assertEqual(data_sources.kraken_pair_name("ETH/USD"), "ETHUSD")
        self.assertEqual(data_sources.kraken_pair_name("XRP/USD"), "XRPUSD")
        self.assertEqual(data_sources.kraken_pair_name("SOL/USD"), "SOLUSD")
        self.assertEqual(data_sources.yahoo_symbol_name("forex", "EUR/USD"), "EURUSD=X")
        self.assertEqual(data_sources.yahoo_symbol_name("stock", "NVDA"), "NVDA")

    def test_yahoo_parse_drops_today_and_empty_rows(self):
        now = 1_798_534_000  # 2026-12-29 08:06 UTC
        day = 86400
        t0 = (now // day) * day - 3 * day
        payload = {"chart": {"result": [{
            "meta": {"gmtoffset": 0},
            "timestamp": [t0, t0 + day, t0 + 2 * day, t0 + 3 * day],
            "indicators": {"quote": [{"open": [10.0, 11.0, None, 13.0], "high": [10.5, 11.5, 12.5, 13.5],
                                      "low": [9.5, 10.5, 12.0, 12.5], "close": [10.2, 11.2, 12.2, 13.2]}]},
        }]}}
        out = data_sources.parse_yahoo_daily(payload, now)
        self.assertEqual([c["c"] for c in out], [10.2, 11.2])  # empty row and today dropped
        self.assertEqual([c["t"] for c in out], [t0, t0 + day])

    def test_yahoo_parse_bad_payload_raises_source_error(self):
        with self.assertRaises(data_sources.SourceError):
            data_sources.parse_yahoo_daily({"nope": 1}, 0)


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Feed</title>
<item><title>XRP price jumps after Ripple news</title><link>http://x/1</link><pubDate>Mon, 28 Dec 2026 10:00:00 GMT</pubDate><source>Example</source></item>
<item><title>Heavy rain expected in the north</title><link>http://x/2</link><pubDate>Mon, 28 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>XRP price jumps after Ripple news</title><link>http://x/3</link></item>
<item><title>Bitcoin and Ethereum move higher</title><link>http://x/4</link></item>
</channel></rss>"""


class NewsTests(unittest.TestCase):
    def test_parse_rss(self):
        items = news.parse_rss(SAMPLE_RSS)
        self.assertEqual(len(items), 4)
        self.assertEqual(items[0]["title"], "XRP price jumps after Ripple news")
        self.assertEqual(items[0]["source"], "Example")
        self.assertEqual(news.parse_rss("not xml at all"), [])

    def test_filter_keeps_only_headlines_about_the_symbol(self):
        items = news.parse_rss(SAMPLE_RSS)
        xrp = news.filter_items(items, ["XRP/USD"])
        self.assertEqual([i["title"] for i in xrp], ["XRP price jumps after Ripple news"])  # deduped, weather dropped
        self.assertEqual(xrp[0]["matched"], "XRP/USD")
        both = news.filter_items(items, ["BTC/USD", "ETH/USD"])
        self.assertEqual([i["title"] for i in both], ["Bitcoin and Ethereum move higher"])
        self.assertEqual(news.filter_items(items, ["NVDA"]), [])

    def test_keywords_match_whole_words_only(self):
        items = [{"title": "Nvdax index falls"}, {"title": "NVDA beats estimates"}, {"title": "Nvidia shares rise"}]
        kept = news.filter_items(items, ["NVDA"])
        self.assertEqual([i["title"] for i in kept], ["NVDA beats estimates", "Nvidia shares rise"])

    def test_forex_keywords(self):
        items = [{"title": "EUR/USD slips as ECB holds rates"}, {"title": "Christmas sales up"}]
        kept = news.filter_items(items, ["EUR/USD"])
        self.assertEqual(len(kept), 1)

    def test_new_items(self):
        kept = [{"title": "A"}, {"title": "B"}, {"title": "C"}]
        self.assertEqual([i["title"] for i in news.new_items(kept, ["a", "b"])], ["C"])

    def test_feeds_per_bot(self):
        bot = registry.normalise_bot({"id": "crypto-xrp", "market": "crypto", "symbol": "XRP/USD", "data_source": "kraken"})
        urls = news.feeds_for(bot)
        self.assertTrue(any("news.google.com/rss/search" in u and "XRP" in u for u in urls))
        self.assertTrue(any("feeds.finance.yahoo.com" in u and "XRP-USD" in u for u in urls))


class FakeOpener:
    def __init__(self, body, fail=False):
        self.body = body
        self.fail = fail

    def __call__(self, req, timeout=15):
        if self.fail:
            raise OSError("network down")
        outer = self

        class Resp:
            def read(self_inner):
                return outer.body.encode("utf-8")

            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *a):
                return False
        return Resp()


class AITests(unittest.TestCase):
    def test_ai_is_off_without_the_key(self):
        old = os.environ.pop("AI_API_KEY", None)
        try:
            self.assertFalse(ai.ai_enabled())
            res = ai.GeminiAI(key=None).note("Crypto XRP", ["XRP/USD"], [{"title": "XRP news"}])
            self.assertFalse(res["ok"])
            self.assertIn("AI off", res["error"])
            self.assertEqual(res["tokens"], 0)
        finally:
            if old is not None:
                os.environ["AI_API_KEY"] = old

    def test_prompt_caps_the_number_of_headlines(self):
        heads = [{"title": f"XRP headline {i}"} for i in range(40)]
        prompt = ai.build_prompt("Crypto XRP", ["XRP/USD"], heads)
        self.assertLessEqual(prompt.count("XRP headline"), AI_MAX_HEADLINES_PER_CALL)

    def test_successful_note_reports_tokens(self):
        body = json.dumps({"candidates": [{"content": {"parts": [{"text": "Good for XRP. Normal day."}]}}],
                           "usageMetadata": {"totalTokenCount": 123}}).encode("utf-8")

        class Opener:
            def __call__(self, req, timeout=20):
                outer = self

                class Resp:
                    def read(self_inner):
                        return body

                    def __enter__(self_inner):
                        return self_inner

                    def __exit__(self_inner, *a):
                        return False
                return Resp()

        res = ai.GeminiAI(key="test-key", opener=Opener()).note("Crypto XRP", ["XRP/USD"], [{"title": "XRP news"}])
        self.assertTrue(res["ok"])
        self.assertIn("Good for XRP", res["note"])
        self.assertEqual(res["tokens"], 123)

    def test_http_error_comes_back_as_a_failed_result(self):
        import io
        import urllib.error

        class Opener:
            def __call__(self, req, timeout=20):
                raise urllib.error.HTTPError("http://x", 429, "Too Many Requests", {}, io.BytesIO(b"quota"))

        res = ai.GeminiAI(key="test-key", opener=Opener()).note("Crypto XRP", ["XRP/USD"], [{"title": "t"}])
        self.assertFalse(res["ok"])
        self.assertIn("429", res["error"])
        self.assertEqual(res["note"], "")


if __name__ == "__main__":
    unittest.main()
