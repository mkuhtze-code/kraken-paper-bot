/* Unit tests for docs/chart-marks.js. Run with: node tests/chart_marks_unit.js */
"use strict";
const assert = require("assert");
const CM = require("../docs/chart-marks.js");

const entryTime = "2027-01-02T04:45:46Z";
const exitTime = "2027-01-02T06:15:46Z";
const entryTs = Math.floor(Date.parse(entryTime) / 1000);
const exitTs = Math.floor(Date.parse(exitTime) / 1000);

// Symbol mapping: our pairs to the venue chart symbols.
const symbols = {
  "BTC/USD": "BINANCE:BTCUSDT",
  "ETH/USD": "BINANCE:ETHUSDT",
  "SOL/USD": "BINANCE:SOLUSDT",
  "XRP/USD": "BINANCE:XRPUSDT",
  "BNB/USD": "BINANCE:BNBUSDT",
  "DOGE/USD": "BINANCE:DOGEUSDT",
  "ADA/USD": "BINANCE:ADAUSDT",
};
Object.keys(symbols).forEach((pair) => {
  assert.strictEqual(CM.tvSymbol({ market: "crypto", data_source: "binance", symbols: [pair] }), symbols[pair], pair);
});
assert.strictEqual(CM.tvSymbol({ market: "crypto", data_source: "coinbase", symbols: ["BTC/USD"] }), "COINBASE:BTCUSD");
assert.strictEqual(CM.tvSymbol({ market: "crypto", data_source: "kraken", symbols: ["XRP/USD"] }), "KRAKEN:XRPUSD");
assert.strictEqual(CM.tvSymbol({ market: "stock", symbols: ["NVDA"] }), "NASDAQ:NVDA");
assert.strictEqual(CM.tvSymbol({ market: "forex", symbols: ["EUR/USD"] }), "FX:EURUSD");

// Timeframe mapping.
assert.strictEqual(CM.tvInterval("15m"), "15");
assert.strictEqual(CM.tvInterval("1h"), "60");
assert.strictEqual(CM.tvInterval("4h"), "240");
assert.strictEqual(CM.tvInterval("1d"), "D");
assert.strictEqual(CM.tvInterval(""), "D");

// Closed trade -> entry, stop and exit marks at their real recorded times.
const closed = {
  id: "BTC/USD|1|" + entryTime,
  pair: "BTC/USD", side: "long",
  entry_price: 50000, entry_time: entryTime,
  stop_price: 49000,
  exit_price: 51000, exit_time: exitTime, exit_kind: "trend_break",
  marks: [
    { ts: entryTs + 600, t: "2027-01-02T04:55:46Z", price: 50200 },
    { ts: entryTs + 1200, t: "2027-01-02T05:05:46Z", price: 50400 },
  ],
};
const marks = CM.mapTrade(closed, { open: false });
const byType = (list, type) => list.filter((m) => m.type === type);
const e = byType(marks, "entry");
const s = byType(marks, "stop");
const x = byType(marks, "exit");
assert.strictEqual(e.length, 1);
assert.strictEqual(e[0].ts, entryTs);
assert.strictEqual(e[0].price, 50000);
assert.strictEqual(e[0].side, "long");
assert.strictEqual(s.length, 1);
assert.strictEqual(s[0].ts, entryTs);
assert.strictEqual(s[0].endTs, exitTs);
assert.strictEqual(s[0].price, 49000);
assert.strictEqual(x.length, 1);
assert.strictEqual(x[0].ts, exitTs);
assert.strictEqual(x[0].price, 51000);
assert.strictEqual(byType(marks, "mark").length, 2);
assert.strictEqual(byType(marks, "target").length, 0);

// Short trade and a target exit.
const shortTrade = {
  id: "XRP/USD|short", pair: "XRP/USD", side: "short",
  entry_price: 2.0, entry_time: entryTime,
  stop_price: 2.2, take_profit: 1.8,
  exit_price: 1.8, exit_time: exitTime, exit_kind: "take_profit",
};
const shortMarks = CM.mapTrade(shortTrade, { open: false });
assert.strictEqual(byType(shortMarks, "entry")[0].side, "short");
assert.strictEqual(byType(shortMarks, "exit")[0].label, "Target exit");
assert.strictEqual(byType(shortMarks, "stop")[0].price, 2.2);

// Missing stop draws no stop line or marker.
[undefined, null, 0, ""].forEach((badStop) => {
  const noStop = Object.assign({}, closed, { stop_price: badStop });
  const mapped = CM.mapTrade(noStop, { open: false });
  assert.strictEqual(byType(mapped, "stop").length, 0, "bad stop " + String(badStop));
});

// Open position -> stop line and take-profit line, pinned to real times.
const open = {
  id: "BTC/USD|open", pair: "BTC/USD", side: "short",
  entry_price: 47051.95, entry_time: entryTime,
  stop_price: 47374.83, take_profit: 46000.0,
  marks: [
    { ts: entryTs + 600, price: 46900.0 },
    { ts: entryTs + 1200, price: 46800.0 },
  ],
};
const openMarks = CM.mapTrade(open, { open: true });
assert.strictEqual(byType(openMarks, "entry")[0].ts, entryTs);
assert.strictEqual(byType(openMarks, "stop")[0].price, 47374.83);
assert.strictEqual(byType(openMarks, "stop")[0].endTs, entryTs + 1200);
assert.strictEqual(byType(openMarks, "target")[0].price, 46000.0);
assert.strictEqual(byType(openMarks, "target")[0].endTs, entryTs + 1200);
assert.strictEqual(byType(openMarks, "mark").length, 2);
assert.strictEqual(byType(openMarks, "exit").length, 0);
const openNoStop = Object.assign({}, open, { stop_price: null, take_profit: null });
assert.strictEqual(byType(CM.mapTrade(openNoStop, { open: true }), "stop").length, 0);
assert.strictEqual(byType(CM.mapTrade(openNoStop, { open: true }), "target").length, 0);

// Only the pair on screen is mapped; a bot with no trades gives no marks.
const botWithTrades = {
  id: "b1", market: "crypto", data_source: "binance", symbols: ["BTC/USD"], timeframe: "15m",
  recent_trades: [closed], open_positions: [open],
};
const botEmpty = {
  id: "b2", market: "crypto", data_source: "binance", symbols: ["BTC/USD"], timeframe: "1d",
  recent_trades: [], open_positions: [],
};
assert.strictEqual(CM.buildMarks(botWithTrades, "BTC/USD").filter((m) => m.type === "entry").length, 2);
assert.strictEqual(CM.buildMarks(botWithTrades, "ETH/USD").length, 0);
assert.strictEqual(CM.buildMarks(botEmpty, "BTC/USD").length, 0);

// Widget config works for a bot with trades and one with none.
const cfgTrades = CM.widgetConfig(botWithTrades);
assert.strictEqual(cfgTrades.symbol, "BINANCE:BTCUSDT");
assert.strictEqual(cfgTrades.interval, "15");
assert.strictEqual(cfgTrades.tradeCount, 2);
assert.strictEqual(cfgTrades.emptyMarksText, "");
const cfgEmpty = CM.widgetConfig(botEmpty);
assert.strictEqual(cfgEmpty.symbol, "BINANCE:BTCUSDT");
assert.strictEqual(cfgEmpty.interval, "D");
assert.strictEqual(cfgEmpty.tradeCount, 0);
assert.ok(cfgEmpty.emptyMarksText.indexOf("No recorded trades") >= 0);

// Ruler maths.
const near = (a, b, msg) => assert.ok(Math.abs(a - b) < 1e-9, msg || `${a} != ${b}`);
const stats = CM.rulerStats(100, 102, 4);
assert.strictEqual(stats.delta, 2);
near(stats.pct, 2);
assert.strictEqual(stats.atrMultiple, 0.5);
const down = CM.rulerStats(100, 98, 4);
assert.strictEqual(down.delta, -2);
near(down.pct, -2);
assert.strictEqual(down.atrMultiple, 0.5);
assert.strictEqual(CM.rulerStats(100, 102, null).atrMultiple, null);
assert.strictEqual(CM.rulerStats(0, 102, 4), null);

// ATR from real OHLC bars.
const bars = [];
for (let i = 0; i < 20; i++) bars.push({ t: 1000 + i * 60, o: 100 + i, h: 101 + i, l: 99 + i, c: 100.5 + i });
assert.ok(CM.computeAtr(bars, 14) > 0);
assert.strictEqual(CM.computeAtr([], 14), null);

console.log("chart marks tests passed");
