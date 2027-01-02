// Unit test for the dashboard waiting-line helper in docs/app.js.
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '..', 'docs', 'app.js'), 'utf8');
const start = src.indexOf('function fmtWaitPrice(v)');
const end = src.indexOf('function pfValue(v)', start);
assert.ok(start >= 0 && end > start, 'waiting helpers exist in docs/app.js');
const ctx = {};
vm.createContext(ctx);
vm.runInContext(src.slice(start, end) + '\nthis.waitingInfo = waitingInfo;', ctx);
const f = ctx.waitingInfo;
const lc = { ts: 1798778675, ok: true, time: '2027-01-01T04:44:35Z' };
const bot = (extra) => Object.assign({ enabled: true, paused: false, stopped: false, last_check: lc, market: 'crypto' }, extra);
// close above prior high (SOL example)
assert.strictEqual(f(bot({ market_checks: [{ pair: 'SOL/USD', price: 60.88, prior_high: 60.99, ma: 60.5, above_ma: true, fresh_high: false, ma_rising: false }] })),
  'Waiting for a close above 60.99 to enter');
// trend down (NVDA example)
assert.strictEqual(f(bot({ market_checks: [{ pair: 'NVDA', price: 134.85, ma: 139.15, prior_high: 150, above_ma: false, fresh_high: false, ma_rising: false }] })),
  'Trend is down: price 134.85 is below the 139.15 average');
// two-candle confirmation with a comma price
assert.strictEqual(f(bot({ settings: { day_entry: 'confirm2' }, market_checks: [{ pair: 'BTC/USD', price: 49500, prior_high: 49597.2, ma: 48000, above_ma: true, fresh_high: false, ma_rising: true }] })),
  'Waiting for 2 closes above 49,597.20 to enter');
// average not rising
assert.strictEqual(f(bot({ market_checks: [{ pair: 'BTC/USD', price: 100, prior_high: 90, ma: 95, above_ma: true, fresh_high: true, ma_rising: false }] })),
  'Waiting for the moving average to turn up');
// multiple pairs
assert.strictEqual(f(bot({ market_checks: [
  { pair: 'BTC/USD', price: 49084.5, prior_high: 51674, ma: 47361, above_ma: true, fresh_high: false, ma_rising: true },
  { pair: 'ETH/USD', price: 1587.21, prior_high: 1657.78, ma: 1524.9, above_ma: true, fresh_high: false, ma_rising: true }
] })), 'BTC: waiting for a close above 51,674.00 to enter; ETH: waiting for a close above 1,657.78 to enter');
// state overrides
assert.strictEqual(f(bot({ stopped: true, stop_reason: 'Loss cap reached' })), 'Stopped: Loss cap reached');
assert.strictEqual(f(bot({ paused: true })), 'Paused');
assert.strictEqual(f(bot({ enabled: false })), 'Bot is off');
assert.strictEqual(f(bot({ last_check: null })), 'No check yet');
assert.strictEqual(f(bot({ last_check: { ts: 1, ok: false } })), 'Last check had a data error');
assert.strictEqual(f(bot({ market_checks: [] })), 'No fresh candle yet');
assert.strictEqual(f(bot({ open_positions: [{ pair: 'BTC/USD' }] })), 'In a trade: BTC');
// out of session for stock on an earlier UTC day
assert.strictEqual(f(bot({ market: 'stock', market_checks: [{ pair: 'NVDA', candle_time: '2026-12-30', price: 136.67, ma: 162.61, prior_high: 159.98, above_ma: false, fresh_high: false, ma_rising: false }] })),
  'Market is closed: last candle 2026-12-30');
// trend bot with shorts on explains both sides in plain words
const both = f(bot({ allow_shorts: true, strategy: 'trend', market_checks: [{ pair: 'BTC/USD', price: 82, ma: 91, prior_high: 99, prior_low: 83, above_ma: false, fresh_high: false, ma_rising: false, below_ma: true, fresh_low: false, ma_falling: true }] }));
assert.ok(both.indexOf('No entry: ') === 0, both);
assert.ok(both.indexOf('No short: ') > 0, both);
assert.ok(both.indexOf('not above') > 0 && both.indexOf('not a fresh low') > 0, both);
// both sides ready
const ready = f(bot({ allow_shorts: true, strategy: 'trend', market_checks: [{ pair: 'BTC/USD', price: 82, ma: 91, prior_low: 83, above_ma: false, fresh_high: false, ma_rising: false, below_ma: true, fresh_low: true, ma_falling: true }] }));
assert.ok(ready.indexOf('No entry: ') === 0 && ready.indexOf('short signal is ready') > 0, ready);
// open short waiting line
assert.strictEqual(f(bot({ open_positions: [{ pair: 'BTC/USD', side: 'short' }] })), 'In a SHORT trade: BTC');
console.log('waiting_unit OK');
