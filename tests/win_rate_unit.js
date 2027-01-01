// Unit test for the dashboard win-rate helper in docs/app.js.
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');
const src = fs.readFileSync(path.join(__dirname, '..', 'docs', 'app.js'), 'utf8');
const start = src.indexOf('function winRateInfo(stats)');
const end = src.indexOf('function pfValue(v)', start);
assert.ok(start >= 0 && end > start, 'winRateInfo helper exists in docs/app.js');
const ctx = {};
vm.createContext(ctx);
vm.runInContext(src.slice(start, end) + '\nthis.winRateInfo = winRateInfo;', ctx);
const f = ctx.winRateInfo;
assert.strictEqual(f({ closed_trades: 0, wins: 0, win_rate_pct: null }).text, '\u2014 (0 trades)');
assert.strictEqual(f({}).text, '\u2014 (0 trades)');
assert.strictEqual(f({ closed_trades: 7, wins: 4, win_rate_pct: 57.1 }).text, '57% (7 trades) \u00b7 small sample');
assert.strictEqual(f({ closed_trades: 20, wins: 11, win_rate_pct: 55 }).text, '55% (20 trades)');
assert.strictEqual(f({ closed_trades: 1, wins: 1, win_rate_pct: 100 }).text, '100% (1 trade) \u00b7 small sample');
// win rate is computed from wins / closed trades when win_rate_pct is missing.
assert.strictEqual(f({ closed_trades: 4, wins: 3 }).text, '75% (4 trades) \u00b7 small sample');
console.log('win_rate_unit OK');
