/* Symbol/timeframe mapping for the TradingView venue chart, and pure helpers
   for turning recorded bot trades into chart marks and ruler measurements.
   Read-only helpers: this file does not fetch prices or place orders. */
(function (root) {
  "use strict";

  var TV_INTERVAL = { "15m": "15", "1h": "60", "4h": "240", "1d": "D" };
  var TV_DEFAULT_INTERVAL = "D";

  function firstSymbol(bot) {
    if (!bot) return "";
    if (Array.isArray(bot.symbols) && bot.symbols.length) return String(bot.symbols[0] || "");
    if (Array.isArray(bot.symbol) && bot.symbol.length) return String(bot.symbol[0] || "");
    return String(bot.symbol || "");
  }

  function tvSymbol(bot) {
    var market = String((bot && bot.market) || "").toLowerCase();
    var pair = firstSymbol(bot).trim();
    if (!pair) return "";
    var venue = String((bot && bot.data_source) || "").toLowerCase();
    if (market === "crypto") {
      var parts = pair.split("/");
      var base = String(parts[0] || "").toUpperCase();
      var quote = String(parts[1] || "USD").toUpperCase();
      if (!base) return "";
      if (venue === "coinbase") return "COINBASE:" + base + (quote === "USD" ? "USD" : quote);
      if (venue === "kraken") return "KRAKEN:" + base + (quote === "USD" ? "USD" : quote);
      // Binance spot is the venue for our live crypto bots; a USD pair uses
      // Binance's USDT market as the closest real venue chart.
      return "BINANCE:" + base + (quote === "USD" ? "USDT" : quote);
    }
    if (market === "stock") {
      if (pair === "SPY") return "AMEX:SPY";
      return "NASDAQ:" + pair.toUpperCase();
    }
    if (market === "forex") {
      return "FX:" + pair.replace("/", "").toUpperCase();
    }
    return pair;
  }

  function tvInterval(tf) {
    var key = String(tf || "").toLowerCase();
    return TV_INTERVAL[key] || TV_DEFAULT_INTERVAL;
  }

  function widgetConfig(bot) {
    var pair = firstSymbol(bot);
    var tf = (bot && (bot.timeframe || (bot.settings && bot.settings.timeframe))) || "1d";
    var marks = buildMarks(bot, pair);
    var entryCount = 0;
    marks.forEach(function (m) { if (m.type === "entry") entryCount += 1; });
    return {
      symbol: tvSymbol(bot),
      interval: tvInterval(tf),
      intervalLabel: String(tf),
      pair: pair,
      sourceLabel: "Data from TradingView",
      tradeCount: entryCount,
      emptyMarksText: entryCount ? "" : ("No recorded trades for " + (pair || "this pair") + " yet. No trade marks are drawn."),
    };
  }

  function parseTs(value) {
    if (value == null || value === "") return null;
    if (typeof value === "number") {
      if (!isFinite(value) || value <= 0) return null;
      // Accept seconds or milliseconds; recorded times are seconds.
      return value > 1e11 ? Math.floor(value / 1000) : Math.floor(value);
    }
    var text = String(value).trim();
    if (/^\d+(\.\d+)?$/.test(text)) {
      var n = Number(text);
      if (!isFinite(n) || n <= 0) return null;
      return n > 1e11 ? Math.floor(n / 1000) : Math.floor(n);
    }
    var ms = Date.parse(text);
    return isNaN(ms) ? null : Math.floor(ms / 1000);
  }

  function numberValue(value) {
    if (value == null || value === "") return null;
    var n = Number(value);
    return isFinite(n) ? n : null;
  }

  function positivePrice(value) {
    var n = numberValue(value);
    return n != null && n > 0 ? n : null;
  }

  function sideOf(item) {
    return item && item.side === "short" ? "short" : "long";
  }

  // Map one recorded closed trade or open position to marks/lines.
  // opts.open = true for an open position. Missing stop means no stop line.
  function mapTrade(trade, opts) {
    opts = opts || {};
    var t = trade || {};
    var open = !!opts.open;
    var side = sideOf(t);
    var out = [];
    var entryPrice = positivePrice(t.entry_price);
    var entryTs = parseTs(t.entry_time);
    if (entryTs == null) entryTs = parseTs(t.entry_candle);
    var exitTs = parseTs(t.exit_time);
    var exitPrice = positivePrice(t.exit_price);
    var stop = positivePrice(t.stop_price);
    var target = positivePrice(t.take_profit != null ? t.take_profit : t.target_price);
    var tradeId = t.id != null ? String(t.id) : null;
    var tickMarks = [];
    (t.marks || []).forEach(function (m) {
      var ts = parseTs(m && (m.ts != null ? m.ts : m.t));
      var price = positivePrice(m && m.price);
      if (ts != null && price != null) {
        tickMarks.push({ type: "mark", ts: ts, price: price, side: side, tradeId: tradeId });
      }
    });
    tickMarks.sort(function (a, b) { return a.ts - b.ts; });
    var lastMarkTs = tickMarks.length ? tickMarks[tickMarks.length - 1].ts : null;
    var lineEnd = open ? lastMarkTs : exitTs;

    if (entryTs != null && entryPrice != null) {
      out.push({
        type: "entry", ts: entryTs, price: entryPrice, side: side,
        label: side === "short" ? "Short entry" : "Long entry", tradeId: tradeId,
      });
    }
    if (stop != null && entryTs != null) {
      out.push({
        type: "stop", ts: entryTs, endTs: lineEnd, price: stop, side: side,
        label: "Stop", tradeId: tradeId,
      });
    }
    if (target != null && entryTs != null && open) {
      out.push({
        type: "target", ts: entryTs, endTs: lineEnd, price: target, side: side,
        label: "Take profit", tradeId: tradeId,
      });
    }
    if (!open && exitTs != null && exitPrice != null) {
      out.push({
        type: "exit", ts: exitTs, price: exitPrice, side: side,
        label: t.exit_kind === "take_profit" ? "Target exit" : "Exit",
        exitKind: t.exit_kind || "", tradeId: tradeId,
      });
    }
    return out.concat(tickMarks);
  }

  // All recorded marks for the pair shown on the asset screen.
  function buildMarks(bot, pair) {
    if (!bot) return [];
    var wanted = pair || firstSymbol(bot);
    var out = [];
    (bot.recent_trades || []).forEach(function (t) {
      if (t && String(t.pair || "") === String(wanted)) {
        out = out.concat(mapTrade(t, { open: false }));
      }
    });
    (bot.open_positions || []).forEach(function (p) {
      if (p && String(p.pair || "") === String(wanted)) {
        out = out.concat(mapTrade(p, { open: true }));
      }
    });
    return out;
  }

  // Ruler maths: price change in dollars/points, percent, and ATR multiples.
  function rulerStats(a, b, atr) {
    var start = numberValue(a), end = numberValue(b), atrN = positivePrice(atr);
    if (start == null || end == null || start === 0) return null;
    var delta = end - start;
    return {
      start: start,
      end: end,
      delta: delta,
      pct: (end / start - 1) * 100,
      atrMultiple: atrN ? Math.abs(delta) / atrN : null,
    };
  }

  // ATR(14) from real OHLC bars. Returns null when there is not enough data.
  function computeAtr(bars, period) {
    if (!Array.isArray(bars) || bars.length < 2) return null;
    var n = Math.max(2, parseInt(period, 10) || 14);
    var trs = [];
    for (var i = 1; i < bars.length; i++) {
      var b = bars[i], prev = bars[i - 1];
      var h = Number(b && b.h), l = Number(b && b.l), pc = Number(prev && prev.c);
      if (!isFinite(h) || !isFinite(l) || !isFinite(pc)) continue;
      trs.push(Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc)));
    }
    if (!trs.length) return null;
    var use = trs.slice(-n);
    var sum = 0;
    for (var j = 0; j < use.length; j++) sum += use[j];
    return sum / use.length;
  }

  var api = {
    TV_INTERVAL: TV_INTERVAL,
    tvSymbol: tvSymbol,
    tvInterval: tvInterval,
    widgetConfig: widgetConfig,
    parseTs: parseTs,
    mapTrade: mapTrade,
    buildMarks: buildMarks,
    rulerStats: rulerStats,
    computeAtr: computeAtr,
  };
  root.ChartMarks = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
