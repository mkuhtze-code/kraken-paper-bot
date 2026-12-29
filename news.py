"""Free RSS news per bot: fetch, filter to the symbol, store, deduplicate.

Feeds per bot (all free, no key):
  * Google News RSS search: one query built from the symbol and its name.
  * Yahoo Finance RSS headlines for the symbol (stock/forex/crypto ticker).

Cost control: the runner calls this at most once every
NEWS_MIN_MINUTES_BETWEEN_FETCHES minutes (20 -> at most 3 times an hour).
Only headlines whose TITLE really names the symbol (word match) are kept.

News never changes a buy or sell decision. It is shown on the dashboard and
written to the bot's log only.
"""

import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

USER_AGENT = "Mozilla/5.0 (paper-bot platform; public RSS)"

# Words that show a headline is about the symbol. Matched on the whole word
# (case-insensitive) in the title.
KEYWORDS = {
    "BTC/USD": ["bitcoin", "btc"],
    "ETH/USD": ["ethereum", "eth", "ether"],
    "XRP/USD": ["xrp", "ripple"],
    "NVDA": ["nvidia", "nvda", "jensen huang"],
    "EUR/USD": ["eur/usd", "eurusd", "euro", "ecb", "eurozone", "euro area"],
}

# Search words for the Google News query (the symbol plus common names).
QUERIES = {
    "BTC/USD": "bitcoin BTC",
    "ETH/USD": "ethereum ETH",
    "XRP/USD": "XRP Ripple",
    "NVDA": "Nvidia NVDA stock",
    "EUR/USD": "EUR USD euro forex",
}

# Yahoo Finance ticker for its headline RSS.
YAHOO_FEED_SYMBOL = {"BTC/USD": "BTC-USD", "ETH/USD": "ETH-USD", "XRP/USD": "XRP-USD",
                     "NVDA": "NVDA", "EUR/USD": "EURUSD=X"}


def keywords_for(symbol):
    return KEYWORDS.get(symbol) or [symbol.replace("/USD", "").replace("/", " ").lower()]


def query_for(symbol):
    return QUERIES.get(symbol) or symbol.replace("/", " ")


def feeds_for(bot):
    """RSS feed URLs for one bot (one Google News search per symbol, one Yahoo feed)."""
    urls = []
    for sym in bot["symbols"]:
        q = urllib.parse.quote_plus(query_for(sym) + " when:7d")
        urls.append(f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en")
    first = bot["symbols"][0]
    ysym = YAHOO_FEED_SYMBOL.get(first)
    if ysym:
        urls.append(f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={urllib.parse.quote(ysym)}&region=US&lang=en-US")
    return urls


def parse_rss(xml_text):
    """Parse RSS XML into [{title, link, published, source}]. Bad XML -> []."""
    try:
        root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    except Exception:  # noqa: BLE001
        return []
    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        source = (item.findtext("source") or "").strip()
        link = (item.findtext("link") or "").strip()
        published = (item.findtext("pubDate") or "").strip()
        items.append({"title": title, "link": link, "published": published, "source": source})
    return items


def _matches(title, words):
    for w in words:
        if re.search(r"(?<![a-z0-9])" + re.escape(w.lower()) + r"(?![a-z0-9])", title.lower()):
            return True
    return False


def filter_items(items, symbols):
    """Keep only headlines whose title names one of the bot's symbols.

    Returns items with a "matched" symbol added. Duplicates (same title, any
    case) are dropped.
    """
    kept, seen = [], set()
    for it in items:
        title = " ".join(it.get("title", "").split())
        if not title:
            continue
        hit = None
        for sym in symbols:
            if _matches(title, keywords_for(sym)):
                hit = sym
                break
        if not hit:
            continue
        key = title.lower()
        if key in seen:
            continue
        seen.add(key)
        kept.append({"title": title, "link": it.get("link", ""), "published": it.get("published", ""),
                     "source": it.get("source", ""), "matched": hit})
    return kept


def fetch_feed(url, opener=urllib.request.urlopen, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml"})
    with opener(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def fetch_headlines(bot, opener=urllib.request.urlopen):
    """Fetch all feeds of a bot and return (kept filtered items, count fetched, errors)."""
    raw, errors = [], []
    for url in feeds_for(bot):
        try:
            raw.extend(parse_rss(fetch_feed(url, opener=opener)))
        except Exception as exc:  # noqa: BLE001 - one bad feed must not stop the bot
            errors.append(f"{url.split('/')[2]}: {type(exc).__name__}")
    kept = filter_items(raw, bot["symbols"])
    return kept, len(raw), errors


def new_items(kept, seen_titles):
    """Items not stored before (by lower-case title)."""
    seen = set(seen_titles)
    out = []
    for it in kept:
        key = it["title"].lower()
        if key not in seen:
            seen.add(key)
            out.append(it)
    return out
