// Unit test for the position calculator maths and page wiring.
'use strict';
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const pc = require('../docs/loss-calculator.js');
const core = require('../research/core.js');
const ROOT = path.join(__dirname, '..');

// One cost core: the backtester and the page use the same calcTrade.
assert.strictEqual(core.calcTrade, pc.calcTrade, 'research core and page share calcTrade');

// Fees and measured slippage match fees.py / config.py for the cached series.
assert.strictEqual(pc.marketDetails('BTC').taker_fee, 0.0060);
assert.strictEqual(pc.marketDetails('BTC').slippage_bps, 0.30);
assert.strictEqual(pc.marketDetails('ETH').slippage_bps, 0.75);
assert.strictEqual(pc.marketDetails('XRP').slippage_bps, 1.55);
assert.strictEqual(pc.marketDetails('SOL').taker_fee, 0.0010);
assert.strictEqual(pc.marketDetails('SOL').slippage_bps, 1.32);

// Basic long trade: risk 1% of $10,000 = $100, entry 50,000, stop 49,000.
let r = pc.calculate({ balance: 10000, riskPct: 1, market: 'BTC', entry: 50000, stop: 49000,
  takeProfit: 55000, leverage: 2 });
assert.strictEqual(r.ok, true, r.reason);
assert.ok(r.qty > 0 && r.notional > 0 && r.margin > 0);
assert.ok(r.stop_loss_usd <= 100 + 1e-6 && r.stop_loss_usd > 99.8);
assert.ok(Math.abs(r.stop_loss_usd - (r.qty * Math.abs(r.entry_fill - r.stop_fill) + r.entry_fee + r.exit_fee)) < 1e-9);
assert.ok(Math.abs(r.total_cost - (r.entry_fee + r.exit_fee + r.entry_slippage_usd + r.exit_slippage_usd)) < 1e-9);
assert.ok(r.take_profit_usd > 0 && r.take_profit_pct > 0);
assert.strictEqual(r.entry_fill, 50000 * (1 + 0.30 / 10000));
assert.strictEqual(r.stop_fill, 49000 * (1 - 0.30 / 10000));
assert.strictEqual(r.warnings.length, 0, r.warnings.join('; '));

// Leverage cap: 10x input uses the 5x cap and warns.
let cap = pc.calculate({ balance: 1000, riskPct: 10, market: 'BTC', entry: 100, stop: 99.9, leverage: 10 });
assert.strictEqual(cap.leverage_used, 5);
assert.strictEqual(cap.leverage_capped, true);
assert.ok(cap.warnings.some(function (w) { return /5x cap/.test(w); }));
assert.ok(cap.cap_bound.indexOf('leverage cap') >= 0);
assert.ok(cap.notional <= 1000 * 5 + 1e-6);

// Margin cap: 2x with a tight stop uses available cash and says margin bound.
let marg = pc.calculate({ balance: 1000, riskPct: 10, market: 'SOL', entry: 100, stop: 99.9, leverage: 2 });
assert.strictEqual(marg.ok, true);
assert.ok(marg.margin + marg.entry_fee <= 1000 + 1e-6);
assert.ok(marg.cap_bound.indexOf('available margin') >= 0);
assert.ok(marg.qty < 1000 * 2 / 100 + 1e-9);

// Wrong-side stop: warning and no size.
let bad = pc.calculate({ balance: 10000, riskPct: 1, market: 'BTC', entry: 100, stop: 101 });
assert.strictEqual(bad.ok, false);
assert.ok(bad.warnings.some(function (w) { return /wrong side of entry/.test(w); }));
assert.strictEqual(bad.qty, 0);

// Very small risk: under venue minimum order warning.
let tiny = pc.calculate({ balance: 1000, riskPct: 0.001, market: 'BTC', entry: 50000, stop: 49000 });
assert.strictEqual(tiny.under_min_order, true);
assert.ok(tiny.warnings.some(function (w) { return /minimum order size/.test(w); }));

// ATR stop uses the slipped entry fill (same as rules.stop_for on a live entry).
let atr = pc.calculate({ balance: 10000, riskPct: 1, market: 'ETH', entry: 3000, stopAtr: 2, atr: 50, leverage: 2 });
assert.ok(Math.abs(atr.stop - (atr.entry_fill - 2 * 50)) < 1e-9);
assert.strictEqual(atr.ok, true);

// Page wiring: phone-first grid, inputs before results, closed info toggle, nav link.
const html = fs.readFileSync(path.join(ROOT, 'docs', 'calculator.html'), 'utf8');
const css = fs.readFileSync(path.join(ROOT, 'docs', 'calculator.css'), 'utf8');
const index = fs.readFileSync(path.join(ROOT, 'docs', 'index.html'), 'utf8');
for (const id of ['calc-balance', 'calc-risk', 'calc-market', 'calc-entry', 'calc-stop', 'calc-stop-atr',
  'calc-atr', 'calc-tp', 'calc-leverage', 'out-qty', 'out-notional', 'out-margin', 'out-risk', 'out-tp',
  'out-entry-fee', 'out-exit-fee', 'out-slippage', 'out-total-cost', 'calc-warnings', 'out-cap']) {
  assert.ok(html.indexOf('id="' + id + '"') >= 0, 'page has #' + id);
}
assert.ok(html.indexOf('calc-inputs') < html.indexOf('calc-results'), 'inputs first in DOM');
assert.ok(/<details class="calc-info">/.test(html), 'info toggle exists');
assert.ok(!/<details class="calc-info" open/.test(html), 'info toggle starts closed');
assert.ok(/grid-template-columns:\s*minmax\(0,\s*1fr\)/.test(css), 'phone-first one-column grid');
assert.ok(/@media \(min-width: 720px\)/.test(css) && /grid-template-columns:\s*minmax\(0,\s*1\.05fr\)/.test(css), 'desktop two-column grid');
assert.ok(/overflow-x:\s*hidden/.test(css), 'no sideways scrolling on phones');
assert.ok(html.indexOf('loss-calculator.js') >= 0 && html.indexOf('calculator.js') >= 0, 'page loads shared calculator');
assert.ok(index.indexOf('href="calculator.html"') >= 0, 'dashboard links to calculator');
assert.ok(/aria-label="Position calculator"/.test(index), 'dashboard nav has calculator link');

console.log('ok 1 - shared calcTrade and market fees');
console.log('ok 2 - sizing, stop-out loss and costs');
console.log('ok 3 - leverage, margin, wrong-side and minimum warnings');
console.log('ok 4 - ATR stop and page wiring');
console.log('# calculator tests finished, failures: none');
