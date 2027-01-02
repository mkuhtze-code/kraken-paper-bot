'use strict';
/* Unit tests for the Strategy Finder pure logic: gate, ranking, splits and
   aggressiveness mapping. Run with: node tests/strategy_finder_unit.js */
const assert = require('assert');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const F = require(path.join(ROOT, 'docs', 'strategy-finder.js'));

let passed = 0;
function test(name, fn) {
  try { fn(); passed++; console.log('ok - ' + name); }
  catch (e) { console.error('FAIL - ' + name); throw e; }
}
function m(over) {
  return Object.assign({ trades: 20, profit_factor: 1.5, total_return_pct: 5, median_trade_pct: 0.5, max_drawdown_pct: 10 }, over || {});
}
function cand(over) {
  return Object.assign({
    slices: [
      { name: 'Tune', metrics: m() },
      { name: 'Prove', metrics: m() },
      { name: 'Unseen slice 1 of 3', metrics: m({ total_return_pct: 4 }) },
      { name: 'Unseen slice 2 of 3', metrics: m({ total_return_pct: 6 }) },
      { name: 'Unseen slice 3 of 3', metrics: m({ total_return_pct: 5 }) }
    ],
    holdout: m({ total_return_pct: 8 })
  }, over || {});
}

test('aggressiveness mapping: Conservative, Balanced, Aggressive exact numbers', function () {
  const c = F.aggressiveness('conservative');
  assert.strictEqual(c.risk_pct, 0.005);
  assert.strictEqual(c.leverage, 1);
  assert.strictEqual(c.leverage_max, 1);
  assert.strictEqual(c.drawdown_pause_pct, 10);
  const b = F.aggressiveness('balanced');
  assert.strictEqual(b.risk_pct, 0.01);
  assert.strictEqual(b.leverage, 1);
  assert.strictEqual(b.drawdown_pause_pct, 25);
  const a = F.aggressiveness('aggressive');
  assert.strictEqual(a.risk_pct, 0.02);
  assert.strictEqual(a.leverage, 2);
  assert.strictEqual(a.leverage_max, 2);
  assert.strictEqual(a.drawdown_pause_pct, 40);
  // Aggressive never goes above the bot's leverage_max.
  const capped = F.aggressiveness('aggressive', { leverage_max: 1 });
  assert.strictEqual(capped.leverage, 1);
  assert.strictEqual(capped.leverage_max, 1);
  assert.strictEqual(F.aggressiveness('unknown').level, 'balanced');
  assert.ok(a.summary.indexOf('2.0% risk') >= 0);
  assert.ok(a.summary.indexOf('40% drawdown') >= 0);
});

test('pass gate requires every slice and holdout to pass each rule', function () {
  assert.strictEqual(F.evaluateCandidate(cand()).passed, true);
  const cases = [
    [{ trades: 9 }, /too few trades/],
    [{ profit_factor: 1.0 }, /profit factor/],
    [{ profit_factor: null }, /profit factor not defined/],
    [{ total_return_pct: 0 }, /total return/],
    [{ total_return_pct: -1 }, /total return/],
    [{ median_trade_pct: 0 }, /median trade/],
    [{ median_trade_pct: -0.2 }, /median trade/]
  ];
  cases.forEach(function (c) {
    const bad = cand();
    bad.slices[2].metrics = m(c[0]);
    const got = F.evaluateCandidate(bad);
    assert.strictEqual(got.passed, false, JSON.stringify(c[0]));
    assert.strictEqual(got.failed_slice, 'Unseen slice 1 of 3');
    assert.ok(c[1].test(got.reason), got.reason);
  });
  // Holdout failure is also a failure, even when every other slice passes.
  const noHold = cand();
  noHold.holdout = m({ profit_factor: 0.8 });
  const got = F.evaluateCandidate(noHold);
  assert.strictEqual(got.passed, false);
  assert.strictEqual(got.failed_slice, 'Holdout');
  assert.ok(/profit factor 0.80 is not above 1/.test(got.reason));
  // No slices at all cannot pass.
  assert.strictEqual(F.evaluateCandidate({}).passed, false);
  // Aggressiveness level is not part of the gate: same candidate passes at all levels.
  ['conservative', 'balanced', 'aggressive'].forEach(function (lv) {
    const x = cand(); x.aggressiveness = F.aggressiveness(lv);
    assert.strictEqual(F.evaluateCandidate(x).passed, true);
  });
});

test('ranking: unseen return, then profit factor, then drawdown, then trades', function () {
  const a = { id: 'a', unseen_return_pct: 10, profit_factor: 1.4, max_drawdown_pct: 8, trades: 20 };
  const b = { id: 'b', unseen_return_pct: 12, profit_factor: 1.1, max_drawdown_pct: 20, trades: 20 };
  const c = { id: 'c', unseen_return_pct: 12, profit_factor: 1.6, max_drawdown_pct: 20, trades: 20 };
  const d = { id: 'd', unseen_return_pct: 12, profit_factor: 1.6, max_drawdown_pct: 5, trades: 20 };
  const e = { id: 'e', unseen_return_pct: 12, profit_factor: 1.6, max_drawdown_pct: 5, trades: 40 };
  const ranked = F.rankWinners([a, b, c, d, e]);
  assert.deepStrictEqual(ranked.map(function (x) { return x.id; }), ['e', 'd', 'c', 'b', 'a']);
  // Holdout metrics shape also works.
  const h1 = { id: 'h1', holdout: m({ total_return_pct: 3, profit_factor: 2 }) };
  const h2 = { id: 'h2', holdout: m({ total_return_pct: 4, profit_factor: 1.1 }) };
  assert.deepStrictEqual(F.rankWinners([h1, h2]).map(function (x) { return x.id; }), ['h2', 'h1']);
});

test('selectWinners keeps only passing candidates and ranks them', function () {
  const good = cand({ id: 'good', unseen_return_pct: 5 });
  const better = cand({ id: 'better', unseen_return_pct: 9 });
  const bad = cand({ id: 'bad', unseen_return_pct: 50 });
  bad.slices[0].metrics = m({ profit_factor: 0.5 });
  const out = F.selectWinners([good, bad, better]);
  assert.deepStrictEqual(out.map(function (x) { return x.id; }), ['better', 'good']);
  assert.strictEqual(bad.gate.passed, false);
  assert.strictEqual(bad.gate.failed_slice, 'Tune');
});

test('research splits use dev dates for tune/prove and holdout for unseen', function () {
  const splits = { dev_start: 1464739200, dev_end: 1751327999, holdout_start: 1751328000, holdout_end: 1798502400 };
  const b = F.researchBlocks(splits, 1464739200, 1798577999, 3);
  assert.strictEqual(b.mode, 'index');
  assert.strictEqual(b.tune.start, 1464739200);
  assert.strictEqual(b.prove.end, 1751327999);
  assert.strictEqual(b.holdout.start, 1751328000);
  assert.strictEqual(b.holdout.end, 1798502400);
  assert.strictEqual(b.unseen_slices.length, 3);
  // A 15m file that exists only inside the holdout still gets honest blocks.
  const short = F.researchBlocks(splits, 1767042000, 1798577999, 3);
  assert.strictEqual(short.mode, 'series');
  assert.ok(short.tune.end < short.prove.start);
  assert.ok(short.prove.end < short.holdout.start);
  assert.strictEqual(short.unseen_slices.length, 3);
});

test('exactSettings lists the exact daytrade settings', function () {
  const spec = F.exactSettings('daytrade', {
    filter_ma: 100, filter_slope_lb: 5, breakout: 20, pullback: 3, stop_atr: 1.5,
    atr_period: 14, confirm_candles: 2, exit_mode: 'filter_flip', fee_mode: 'taker'
  }, false, null);
  assert.ok(spec.some(function (x) { return x.label === 'Entry rule' && x.value === 'confirm2'; }));
  assert.ok(spec.some(function (x) { return x.label === 'Exit' && x.value === 'filter_flip'; }));
});

console.log(passed + ' strategy-finder tests passed');
