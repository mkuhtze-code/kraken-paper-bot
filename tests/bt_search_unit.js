/* Node unit tests for the thorough backtest parameter search (plain assert).
 * Run directly: node tests/bt_search_unit.js
 * Also run from tests/test_backtest_search.py so the Python suite covers it.
 *
 * Covers: the 70/30 split, the reject rules, ranking by median trade and whole
 * curve, the out-of-sample beat check, joint parameter space (all rule fields),
 * deterministic fixed-seed sampling with no 24 cap, staged coarse + zoom runs,
 * validation across walk-forward unseen slices plus the newest 30% holdout,
 * cost/risk safety (never cheaper, never higher risk), and verdict text.
 */
'use strict';

const assert = require('assert');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const BT = require(path.join(ROOT, 'docs', 'backtest-engine.js'));
const BS = require(path.join(ROOT, 'docs', 'backtest-search.js'));

let passed = 0;
function test(name, fn) {
  try {
    fn();
    passed++;
    console.log('ok ' + passed + ' - ' + name);
  } catch (err) {
    console.error('FAIL - ' + name);
    console.error(err && err.stack ? err.stack : err);
    process.exitCode = 1;
  }
}

function metric(over) {
  const m = Object.assign({ trades: 30, median_trade_pct: 1, profit_factor: 1.2,
    max_drawdown_pct: 10, total_return_pct: 5, win_rate_pct: 50, fees_paid: 1 }, over || {});
  m.reject = BS.rejectReason(m);
  return m;
}

function fakeResult(trades, medianPct, pf, dd, ret, pnlPerTrade, buyHold) {
  const list = [];
  const pnl = pnlPerTrade === undefined ? 10 : pnlPerTrade;
  for (let i = 0; i < trades; i++) {
    list.push({ pnl_pct: i === 0 ? medianPct + 100 : medianPct, pnl: i === 0 ? pnl * 3 : (i % 2 ? -pnl : pnl) });
  }
  return {
    trades: list,
    stats: { trades: trades, wins: Math.floor(trades / 2), losses: Math.ceil(trades / 2),
      win_rate_pct: 50, total_return_pct: ret, final_equity: 10000, cagr_pct: 1,
      max_drawdown_pct: dd, fees_paid: 1, profit_factor: pf, bars_in_range: 100,
      buy_hold_pct: buyHold === undefined ? null : buyHold,
      biggest_wins: [], biggest_losses: [] }
  };
}

// ---------- split ----------

test('splitRange: first 70% by time, last 30% unseen, no overlap', function () {
  const sp = BS.splitRange(1000, 11000);
  assert.strictEqual(sp.frac, 0.7);
  assert.strictEqual(sp.train.start, 1000);
  assert.strictEqual(sp.train.end, 8000);
  assert.strictEqual(sp.test.start, 8001);
  assert.strictEqual(sp.test.end, 11000);
  assert.ok(sp.train.end < sp.test.start);
});

test('splitRange: rejects a bad range or fraction', function () {
  assert.throws(function () { BS.splitRange(100, 100); }, /after/);
  assert.throws(function () { BS.splitRange(200, 100); }, /after/);
  assert.throws(function () { BS.splitRange(0, 10, 0); }, /between/);
  assert.throws(function () { BS.splitRange(0, 10, 1); }, /between/);
});

test('periods: 3 walk-forward unseen slices plus the newest 30% holdout', function () {
  const info = BS.buildPeriods(1000, 11000, 3);
  assert.strictEqual(info.slices.length, 3);
  assert.strictEqual(info.periods.length, 4);
  assert.strictEqual(info.periods[3].kind, 'holdout');
  assert.strictEqual(info.periods[3].start, info.split.test.start);
  assert.strictEqual(info.periods[3].end, info.split.test.end);
  // Slices cover the holdout with no overlap and stay after the tune block.
  assert.strictEqual(info.slices[0].start, info.split.test.start);
  assert.strictEqual(info.slices[2].end, info.split.test.end);
  for (let i = 1; i < info.slices.length; i++) {
    assert.ok(info.slices[i].start > info.slices[i - 1].end);
  }
  info.slices.forEach(function (s) { assert.ok(s.start > info.split.train.end); });
});

// ---------- reject rules ----------

test('reject: fewer than the minimum trades is rejected', function () {
  assert.strictEqual(BS.MIN_TRADES, 10);
  const r = BS.rejectReason(metric({ trades: 9 }));
  assert.ok(r && r.indexOf('too few trades: 9') >= 0, r);
  assert.strictEqual(BS.rejectReason(metric({ trades: 10 })), null);
});

test('reject: a missing profit factor (no losing trades) is rejected', function () {
  const r = BS.rejectReason(metric({ profit_factor: null }));
  assert.ok(r && r.indexOf('profit factor not defined') >= 0, r);
});

test('reject: a setting must make money after fees on that block', function () {
  let r = BS.rejectReason(metric({ profit_factor: 0.0, total_return_pct: -100, median_trade_pct: -1.5 }));
  assert.ok(r && r.indexOf('profit factor 0.00 is not above 1') >= 0, r);
  r = BS.rejectReason(metric({ profit_factor: 0.9, total_return_pct: -2, median_trade_pct: 1.2 }));
  assert.ok(r && r.indexOf('profit factor 0.90 is not above 1') >= 0, r);
  r = BS.rejectReason(metric({ profit_factor: 1.2, total_return_pct: 0, median_trade_pct: 0.5 }));
  assert.ok(r && r.indexOf('total return after fees is not above 0') >= 0, r);
  r = BS.rejectReason(metric({ profit_factor: 1.2, total_return_pct: 5, median_trade_pct: 0 }));
  assert.ok(r && r.indexOf('median trade after fees is not above 0') >= 0, r);
  assert.strictEqual(BS.rejectReason(metric({ profit_factor: 1.01, total_return_pct: 0.01, median_trade_pct: 0.01 })), null);
});

// ---------- ranking ----------

test('ranking: total return first, then profit factor, drawdown, trades; median is not a key', function () {
  const a = { id: 'a', metrics: metric({ median_trade_pct: 2.0, profit_factor: 1.1, max_drawdown_pct: 20, total_return_pct: 5, trades: 30 }) };
  const b = { id: 'b', metrics: metric({ median_trade_pct: 1.0, profit_factor: 9.0, max_drawdown_pct: 1, total_return_pct: 5, trades: 90 }) };
  const c = { id: 'c', metrics: metric({ median_trade_pct: 0.1, profit_factor: 1.5, max_drawdown_pct: 25, total_return_pct: 7, trades: 30 }) };
  const d = { id: 'd', metrics: metric({ median_trade_pct: 1.0, profit_factor: 9.0, max_drawdown_pct: 1, total_return_pct: 5, trades: 10 }) };
  const ranked = BS.rankCandidates([b, d, a, c]).map(function (x) { return x.id; });
  assert.deepStrictEqual(ranked, ['c', 'b', 'd', 'a']);

  const e = { id: 'e', metrics: metric({ median_trade_pct: 2.0, profit_factor: 1.5, max_drawdown_pct: 5, total_return_pct: 5, trades: 30 }) };
  const f = { id: 'f', metrics: metric({ median_trade_pct: 2.0, profit_factor: 1.5, max_drawdown_pct: 15, total_return_pct: 5, trades: 30 }) };
  assert.deepStrictEqual(BS.rankCandidates([f, e]).map(function (x) { return x.id; }), ['e', 'f']);

  const g = { id: 'g', metrics: metric({ median_trade_pct: 2.0, profit_factor: 1.5, max_drawdown_pct: 5, total_return_pct: 5, trades: 50 }) };
  const h = { id: 'h', metrics: metric({ median_trade_pct: 2.0, profit_factor: 1.5, max_drawdown_pct: 5, total_return_pct: 5, trades: 20 }) };
  assert.deepStrictEqual(BS.rankCandidates([h, g]).map(function (x) { return x.id; }), ['g', 'h']);
});

test('ranking: rejected candidates are left out, including a better median with profit factor below 1', function () {
  const good = { id: 'good', metrics: metric({ median_trade_pct: 1.0 }) };
  const tooFew = { id: 'few', metrics: metric({ trades: 4, median_trade_pct: 9.0 }) };
  const noPf = { id: 'nopf', metrics: metric({ profit_factor: null, median_trade_pct: 8.0 }) };
  const losingBetterMedian = { id: 'lose', metrics: metric({ median_trade_pct: 5.0, profit_factor: 0.0, total_return_pct: -100, max_drawdown_pct: 100 }) };
  const ranked = BS.rankCandidates([losingBetterMedian, tooFew, noPf, good]);
  assert.deepStrictEqual(ranked.map(function (x) { return x.id; }), ['good']);
  assert.ok(losingBetterMedian.metrics.reject.indexOf('profit factor 0.00 is not above 1') >= 0, losingBetterMedian.metrics.reject);
});

// ---------- out-of-sample beat ----------

test('beatsOnUnseen: return win with lower median is not a pass; better curve, PF, drawdown and median wins', function () {
  const base = metric({ median_trade_pct: 0.5, profit_factor: 1.2, max_drawdown_pct: 10, trades: 30, total_return_pct: 5 });
  const lowerMedian = metric({ median_trade_pct: 0.3, profit_factor: 1.3, max_drawdown_pct: 8, trades: 20, total_return_pct: 7 });
  const bLower = BS.beatsOnUnseen(lowerMedian, base);
  assert.strictEqual(bLower.beat, false);
  assert.ok(bLower.reason.indexOf('median trade is lower') >= 0, bLower.reason);
  assert.ok(Math.abs(bLower.delta_return - 2) < 1e-12);
  assert.ok(Math.abs(bLower.delta_median + 0.2) < 1e-12);
  const win = metric({ median_trade_pct: 0.5, profit_factor: 1.3, max_drawdown_pct: 8, trades: 20, total_return_pct: 7 });
  assert.strictEqual(BS.beatsOnUnseen(win, base).beat, true);

  assert.strictEqual(BS.beatsOnUnseen(metric({ median_trade_pct: 0.5, total_return_pct: 4 }), base).beat, false);
  assert.strictEqual(BS.beatsOnUnseen(metric({ median_trade_pct: 0.9, total_return_pct: 7, profit_factor: 1.1 }), base).beat, false);
  assert.strictEqual(BS.beatsOnUnseen(metric({ median_trade_pct: 0.9, total_return_pct: 7, max_drawdown_pct: 12 }), base).beat, false);
  assert.strictEqual(BS.beatsOnUnseen(metric({ median_trade_pct: 0.9, total_return_pct: 4, profit_factor: 1.3 }), base).beat, false);
  assert.strictEqual(BS.beatsOnUnseen(metric({ median_trade_pct: 0.9, total_return_pct: 7, reject: 'too few trades: 3 (need 10)', trades: 3 }), base).beat, false);
});

test('beatsOnUnseen: cannot judge when current settings have too few unseen trades', function () {
  const base = metric({ trades: 5 });
  const cand = metric({ trades: 30, median_trade_pct: 2 });
  const b = BS.beatsOnUnseen(cand, base);
  assert.strictEqual(b.beat, false);
  assert.ok(b.reason.indexOf('not enough current-setting trades') >= 0, b.reason);
});

test('summariseResults: pools median per-trade and PF, uses worst drawdown and median return, not best slice', function () {
  const res = BS.summariseResults([
    fakeResult(12, 1.0, 1.5, 5, 10, 10),
    fakeResult(12, 3.0, 2.0, 25, 30, 10),
    fakeResult(12, 0.0, 0.8, 8, -5, 10)
  ]);
  assert.strictEqual(res.trades, 36);
  assert.strictEqual(res.median_trade_pct, 1.0);
  assert.strictEqual(res.max_drawdown_pct, 25);
  assert.strictEqual(res.total_return_pct, 10);
  assert.ok(res.profit_factor > 1 && res.profit_factor < 2, String(res.profit_factor));
  assert.strictEqual(res.reject, null);
});

// ---------- joint space and grids ----------

test('space: every tunable rule field is in the joint search for both rule families', function () {
  const trend = BS.buildSpace(BT.DEFAULT_PARAMS, false);
  const trendKeys = trend.dims.map(function (d) { return d.key; }).sort();
  assert.deepStrictEqual(trendKeys, ['atr_period', 'breakout', 'entry_ma', 'entry_type', 'exit_ma',
    'slope_lb', 'stop_mode', 'stop_value', 'take_profit_r', 'volume_direction', 'volume_factor',
    'volume_gate', 'volume_lookback']);

  const orb = BS.buildSpace(BT.ORB_DEFAULT_PARAMS, true);
  const orbKeys = orb.dims.map(function (d) { return d.key; }).sort();
  assert.deepStrictEqual(orbKeys, ['atr_period', 'band_candle_minutes', 'exit_mode', 'max_band_atr', 'stop']);
  const band = orb.dims.find(function (d) { return d.key === 'band_candle_minutes'; });
  assert.deepStrictEqual(band.values, [15, 60, 240]);
  const exits = orb.dims.find(function (d) { return d.key === 'exit_mode'; });
  assert.deepStrictEqual(exits.values, ['day_close', 'target_1.5', 'target_2', 'target_3']);

  const info = BS.describeSpace(trend);
  const labels = info.fields.map(function (f) { return f.label; }).join('|');
  for (const token of ['Fast average', 'Slow average', 'Entry type', 'Entry lookback', 'Slope lookback',
    'ATR period', 'Stop type', 'Stop factor', 'Take profit', 'Volume gate', 'Volume average', 'Volume factor',
    'Volume direction']) {
    assert.ok(labels.indexOf(token) >= 0, token + ' missing from ' + labels);
  }
  info.fields.forEach(function (f) { assert.ok(f.range && f.range.length > 0, f.label); });
  const fixed = info.fixed.map(function (f) { return f.label + ':' + f.note; }).join('|');
  assert.ok(fixed.indexOf('Risk per trade:held fixed, never varied and never higher') >= 0, fixed);
  assert.ok(fixed.indexOf('Fee per fill:held fixed, never cheaper') >= 0, fixed);
  assert.ok(fixed.indexOf('Slippage per fill:held fixed, never cheaper') >= 0, fixed);
  assert.ok(fixed.indexOf('Starting balance:held fixed') >= 0, fixed);
});

test('space: deterministic fixed-seed joint sample mixes several fields at once', function () {
  const base = Object.assign({}, BT.DEFAULT_PARAMS, { fee: 0.001, slippage: 0.0005, risk_pct: 0.005 });
  const space = BS.buildSpace(base, false);
  const a = BS.sampleSpace(space, 40, BS.SEED);
  const b = BS.sampleSpace(space, 40, BS.SEED);
  assert.deepStrictEqual(a.map(function (x) { return x.key; }), b.map(function (x) { return x.key; }));
  assert.strictEqual(new Set(a.map(function (x) { return x.key; })).size, a.length);
  let multi = 0;
  a.forEach(function (x) {
    const p = BT.normaliseParams(x.settings);
    // Cost and risk fields never move from the base value.
    assert.strictEqual(p.fee, base.fee);
    assert.strictEqual(p.slippage, base.slippage);
    assert.strictEqual(p.risk_pct, base.risk_pct);
    if (BS.diffSettings(base, x.settings, false).length >= 3) { multi++; }
  });
  assert.ok(multi >= 20, 'joint sample changed several fields together in only ' + multi + ' of 40 rows');
});

test('grids: bounded values, and fee/slippage/risk never go to a cheaper or higher-risk value', function () {
  const base = Object.assign({}, BT.DEFAULT_PARAMS, { fee: 0.001, slippage: 0.0005, risk_pct: 0.005 });
  const coords = BS.buildCoords(base, false);
  const names = coords.map(function (c) { return c.name; }).sort();
  assert.deepStrictEqual(names, ['atr_period', 'breakout', 'entry_ma', 'entry_type', 'exit_ma', 'fee', 'risk_pct',
    'slippage', 'slope_lb', 'stop_mode', 'stop_value', 'take_profit_r', 'volume_direction', 'volume_factor',
    'volume_gate', 'volume_lookback']);
  const dim = function (name) {
    const d = BS.buildSpace(base, false).dims.find(function (x) { return x.key === name; });
    return d.values;
  };
  // Wide value lists required by the owner.
  const avg = dim('entry_ma');
  assert.deepStrictEqual(avg, Array.from({ length: 196 }, function (_, i) { return i + 5; }));
  assert.deepStrictEqual(dim('exit_ma'), avg);
  assert.deepStrictEqual(dim('breakout'), Array.from({ length: 96 }, function (_, i) { return i + 5; }));
  assert.deepStrictEqual(dim('slope_lb'), Array.from({ length: 29 }, function (_, i) { return i + 2; }));
  assert.deepStrictEqual(dim('atr_period'), [7, 10, 14, 20, 30]);
  assert.deepStrictEqual(dim('stop_value').map(Number), [1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6].filter(function (v) { return v >= 0; }));
  assert.deepStrictEqual(dim('take_profit_r'), [0, 1.5, 2, 3]);
  assert.ok(dim('entry_type').indexOf('breakout') >= 0 && dim('entry_type').indexOf('cross') >= 0);
  assert.ok(dim('volume_lookback').length >= 20 && dim('volume_factor').length >= 10);
  // Risk, fee and slippage are fixed single values in the grid; never cheaper or higher risk.
  const fee = coords.find(function (c) { return c.name === 'fee'; });
  assert.deepStrictEqual(fee.values, [base.fee]);
  const slip = coords.find(function (c) { return c.name === 'slippage'; });
  assert.deepStrictEqual(slip.values, [base.slippage]);
  const risk = coords.find(function (c) { return c.name === 'risk_pct'; });
  assert.deepStrictEqual(risk.values, [base.risk_pct]);
});

test('neighbours: one-field changes, bounded, no duplicates, no current setting', function () {
  const base = Object.assign({}, BT.ORB_DEFAULT_PARAMS);
  const coords = BS.buildCoords(base, true);
  const nbs = BS.neighboursOf(base, coords, true);
  const keys = new Set([BS.settingsKey(base, true)]);
  nbs.forEach(function (nb) {
    const p = BT.normaliseOrbParams(nb.settings);
    assert.ok([15, 60, 240].indexOf(p.band_candle_minutes) >= 0);
    assert.ok(p.slippage >= base.slippage);
    assert.ok(p.risk_pct >= base.risk_pct && p.risk_pct <= BT.MAX_RISK_PCT);
    assert.ok(!keys.has(nb.key), 'duplicate neighbour');
    keys.add(nb.key);
  });
  assert.ok(nbs.length > 0 && nbs.length <= 20);
});

// ---------- staged search with a fake engine ----------

function fakeSearch(opts) {
  opts = opts || {};
  const calls = [];
  const base = Object.assign({}, {
    entry_ma: 100, exit_ma: 100, breakout: 55, slope_lb: 5, atr_period: 14,
    stop_mode: 'pct', stop_value: 0.05, risk_pct: 0.01, fee: 0.001,
    slippage: 0.000155, starting_balance: 10000
  }, opts.base || {});
  const sp = BS.splitRange(1000, 11000);
  function isTune(start) { return start === sp.train.start; }
  function isHoldout(start, end) { return start === sp.test.start && end === sp.test.end; }
  function isMultiField(s) {
    return s.entry_ma !== 100 && s.exit_ma !== 100;
  }
  const simulate = function (settings, startTs, endTs) {
    const tune = isTune(startTs);
    const holdout = isHoldout(startTs, endTs);
    calls.push({ settings: settings, isTune: tune, isHoldout: holdout, startTs: startTs, endTs: endTs });
    const cand = isMultiField(settings);
    if (opts.allLose) {
      return fakeResult(25, -1.5, 0.0, 100, -100, -10, -46);
    }
    if (opts.tooFew && isMultiField(settings)) {
      return fakeResult(4, 5.0, 2.0, 3, 1);
    }
    if (cand) {
      if (opts.candFailsFolds && !tune && !holdout) { return fakeResult(15, 0.1, 0.9, 20, -5); }
      if (opts.candFailsOneSlice && !tune && !holdout && startTs > 7000) { return fakeResult(15, -0.1, 0.8, 25, -4); }
      if (opts.candFailsTest && holdout) { return fakeResult(25, 0.2, 0.5, 15, -5, -10, -46); }
      return tune ? fakeResult(40, 2.0, 1.5, 8, 20) : fakeResult(25, 1.5, 1.3, 9, 12);
    }
    if (opts.baseLosesTest && holdout) { return fakeResult(25, -1.5, 0.15, 90, -9.31, -10, -46); }
    if (opts.baseTooFewTest && holdout) { return fakeResult(5, 0.8, 1.1, 12, 2); }
    return tune ? fakeResult(30, 1.0, 1.2, 10, 5) : fakeResult(20, 0.8, 1.1, 12, 3);
  };
  const res = BS.runSearch({
    series: [], baseSettings: base, isOrb: false, startTs: 1000, endTs: 11000,
    maxCandidates: opts.maxCandidates === undefined ? 40 : opts.maxCandidates,
    validateTop: opts.validateTop === undefined ? 2 : opts.validateTop,
    timeLimitMs: opts.timeLimitMs,
    simulate: simulate
  });
  return { res: res, calls: calls, sp: sp };
}

test('search: thorough joint search has no 24 cap and shows counts, periods, fields and ranges', function () {
  const out = fakeSearch({ maxCandidates: 60, validateTop: 2 });
  const res = out.res;
  assert.ok(BS.MAX_CANDIDATES > 24, 'max candidates ' + BS.MAX_CANDIDATES);
  assert.ok(res.tried > 24, 'expected more than 24 settings tried, got ' + res.tried);
  assert.ok(res.tried <= 60, 'budget respected: ' + res.tried);
  assert.strictEqual(res.totalRuns, 1 + res.tried + (1 + (res.rows.length - 1)) * 4);
  assert.strictEqual(res.periods.length, 4);
  assert.strictEqual(res.sliceCount, 3);
  assert.strictEqual(res.budget.seed, BS.SEED);
  assert.strictEqual(res.cap, 60);
  assert.ok(res.stages.coarse > 0 && res.stages.coordinate > 0 && res.stages.neighbours > 0, JSON.stringify(res.stages));
  assert.ok(res.stages.zoom === res.stages.neighbours);
  assert.strictEqual(res.stages.coarse + res.stages.coordinate + res.stages.neighbours, res.tried);
  assert.ok(res.variedFields.length >= 13);
  assert.strictEqual(res.incomplete, false);
  // Every tune-block call keeps risk, fee, slippage and starting balance fixed.
  out.calls.forEach(function (c) {
    if (!c.isTune) { return; }
    const p = BT.normaliseParams(c.settings);
    assert.strictEqual(p.risk_pct, 0.01);
    assert.strictEqual(p.fee, 0.001);
    assert.strictEqual(p.slippage, 0.000155);
    assert.strictEqual(p.starting_balance, 10000);
  });
  res.variedFields.forEach(function (f) { assert.ok(f.label && f.range, JSON.stringify(f)); });
  // Top candidates change several rule fields together, not one field at a time.
  assert.ok(res.rows.length >= 2 && res.rows.length <= 3);
  res.rows.slice(1).forEach(function (row) {
    assert.ok(row.changes.length >= 2, 'one-field candidate: ' + row.changesText);
    assert.ok(row.folds && row.test && row.train, 'missing period metrics');
  });
  assert.ok(out.calls.some(function (c) { return !c.isTune && !c.isHoldout; }), 'walk-forward slices were not run');
});

test('search: fixed seed gives the same settings and verdict on the same bot', function () {
  const a = fakeSearch({ maxCandidates: 30, validateTop: 2 });
  const b = fakeSearch({ maxCandidates: 30, validateTop: 2 });
  const key = function (res) {
    return res.rows.map(function (r) { return r.key + '|' + r.train.median_trade_pct + '|' + r.test.median_trade_pct; }).join(';') +
      '|' + res.verdict.kind + '|' + res.verdict.text + '|' + res.tried;
  };
  assert.strictEqual(key(a.res), key(b.res));
});

test('search: verdict names the offered setting, the total-return gain and the unseen trade count', function () {
  const out = fakeSearch({ maxCandidates: 30, validateTop: 2 });
  const res = out.res;
  assert.strictEqual(res.verdict.kind, 'beat');
  assert.ok(/^Tune setting \d+ beats current settings out of sample by \+9\.00% total return \(\+12\.00% vs \+3\.00%\), with 25 trades\.$/.test(res.verdict.text),
    res.verdict.text);
  assert.ok(res.challenger, 'challenger key missing');
  assert.strictEqual(res.rows[0].label, 'Current settings');
  const ch = res.rows.find(function (r) { return r.key === res.challenger; });
  assert.ok(ch && !ch.isBase);
  assert.strictEqual(ch.test.median_trade_pct, 1.5);
  assert.strictEqual(ch.use, true);
  assert.ok(ch.status.indexOf('Offered:') === 0, ch.status);
  res.rows.slice(1).forEach(function (r) {
    assert.ok(r.label.indexOf('Candidate 1') < 0, 'losing or tested rows must not be called Candidate 1');
    assert.ok(r.test && typeof r.test.total_return_pct === 'number');
    assert.ok(r.status.indexOf('Offered:') === 0 || r.status.indexOf('Not offered:') === 0, r.status);
  });
  assert.ok(res.verdictDetail.indexOf('walk-forward slices') >= 0, res.verdictDetail);
});

test('search: tunes only on the train block; unseen slices and holdout run after tuning', function () {
  const out = fakeSearch({ maxCandidates: 20, validateTop: 2 });
  let firstUnseen = -1, lastTune = -1;
  out.calls.forEach(function (c, i) {
    if (c.isTune) { lastTune = i; } else if (firstUnseen < 0) { firstUnseen = i; }
  });
  assert.ok(lastTune > 0 && firstUnseen > 0);
  assert.ok(lastTune < firstUnseen, 'an unseen run happened before tuning finished');
  const unseen = out.calls.filter(function (c) { return !c.isTune; });
  // Baseline + top rows, each on 3 slices + holdout.
  assert.strictEqual(unseen.length, (1 + (out.res.rows.length - 1)) * 4);
  assert.strictEqual(unseen.filter(function (c) { return c.isHoldout; }).length, 1 + (out.res.rows.length - 1));
});

test('search: budget is hard on the tune block', function () {
  const out = fakeSearch({ maxCandidates: 3, validateTop: 1 });
  assert.ok(out.res.tried <= 3, 'tried ' + out.res.tried);
  assert.ok(out.calls.filter(function (c) { return c.isTune; }).length <= 1 + 3);
});

test('search: challenger that fails the newest holdout is not offered and no row has use buttons', function () {
  const out = fakeSearch({ maxCandidates: 30, candFailsTest: true });
  assert.strictEqual(out.res.verdict.kind, 'keep');
  assert.ok(out.res.verdict.text.indexOf('No searched setting passed every unseen test') === 0, out.res.verdict.text);
  assert.strictEqual(out.res.challenger, null);
  out.res.rows.forEach(function (r) { assert.notStrictEqual(r.use, true, 'row offered: ' + r.label); });
  const candRow = out.res.rows.find(function (r) { return !r.isBase; });
  assert.ok(candRow && candRow.status.indexOf('Not offered:') === 0, candRow && candRow.status);
  assert.ok(candRow.status.indexOf('newest 30% holdout') >= 0, candRow.status);
});

test('search: setting that fails one walk-forward slice is rejected even if pooled folds look good', function () {
  const out = fakeSearch({ maxCandidates: 30, candFailsOneSlice: true });
  assert.strictEqual(out.res.challenger, null);
  const candRow = out.res.rows.find(function (r) { return !r.isBase; });
  assert.ok(candRow && candRow.status.indexOf('Failed walk-forward slice') >= 0, candRow && candRow.status);
});

test('search: candidate that fails the walk-forward slices is rejected, not chosen on the best fold', function () {
  const out = fakeSearch({ maxCandidates: 30, candFailsFolds: true });
  assert.strictEqual(out.res.verdict.kind, 'keep');
  assert.strictEqual(out.res.challenger, null);
  const candRow = out.res.rows.find(function (r) { return !r.isBase; });
  assert.ok(candRow && candRow.status.indexOf('Failed walk-forward slice') >= 0, candRow && candRow.status);
});

test('search: block where every setting loses says nothing passed and offers no candidate', function () {
  const out = fakeSearch({ maxCandidates: 30, allLose: true, validateTop: 2 });
  const res = out.res;
  assert.strictEqual(res.verdict.kind, 'none');
  assert.ok(res.verdict.text.indexOf('No setting made money after fees on unseen data.') === 0, res.verdict.text);
  assert.ok(res.verdict.text.indexOf('Current settings also lost money') >= 0, res.verdict.text);
  assert.ok(res.verdict.text.indexOf('-100.00%') >= 0, res.verdict.text);
  assert.ok(res.verdict.text.indexOf('Buy and hold did better') >= 0, res.verdict.text);
  assert.strictEqual(res.challenger, null);
  assert.strictEqual(res.rows.length, 1);
  res.rows.forEach(function (r) { assert.notStrictEqual(r.use, true); });
  assert.ok(res.assessment.indexOf('No setting made money after fees on unseen data') >= 0, res.assessment);
});

test('search: losing current settings are never described as the winner', function () {
  const out = fakeSearch({ maxCandidates: 30, baseLosesTest: true, candFailsTest: true });
  const res = out.res;
  assert.strictEqual(res.verdict.kind, 'none');
  assert.ok(res.verdict.text.indexOf('No setting made money after fees on unseen data.') === 0, res.verdict.text);
  assert.ok(res.verdict.text.indexOf('Current settings also lost money') >= 0, res.verdict.text);
  assert.ok(res.verdict.text.indexOf('-9.31%') >= 0, res.verdict.text);
  assert.ok(res.verdict.text.indexOf('The current settings did better than buy and hold') >= 0, res.verdict.text);
  assert.ok(!/win on unseen|keep them/i.test(res.verdict.text), res.verdict.text);
  assert.ok(!/win on unseen/i.test(res.verdictDetail), res.verdictDetail);
  assert.strictEqual(res.challenger, null);
  res.rows.forEach(function (r) { assert.notStrictEqual(r.use, true); });
});

test('search: too few unseen trades says so and keeps current settings', function () {
  const out = fakeSearch({ maxCandidates: 20, baseTooFewTest: true });
  assert.strictEqual(out.res.verdict.kind, 'insufficient');
  assert.ok(out.res.verdict.text.indexOf('Not enough trades out of sample to judge') === 0, out.res.verdict.text);
  assert.ok(out.res.verdict.text.indexOf('Keep current settings.') >= 0, out.res.verdict.text);
});

test('search: candidates with too few trades are rejected, counted and left out of the table', function () {
  const out = fakeSearch({ maxCandidates: 40, tooFew: true, validateTop: 2 });
  assert.ok(out.res.rejected_train >= 1, 'rejected ' + out.res.rejected_train);
  const found = out.res.rows.some(function (r) { return r.changesText.indexOf('Fast average (bars): 100 -> 75') >= 0; });
  assert.strictEqual(found, false, 'too-few-trades candidate must not be in the table');
});

test('search: time limit returns partial progress honestly and offers no setting', function () {
  const out = fakeSearch({ maxCandidates: 100, validateTop: 2, timeLimitMs: 1 });
  const res = out.res;
  assert.strictEqual(res.incomplete, true);
  assert.strictEqual(res.verdict.kind, 'incomplete');
  assert.ok(res.verdict.text.indexOf('Partial progress') >= 0 || res.tried === 0, res.verdict.text);
  assert.strictEqual(res.rows.length, 0);
  assert.strictEqual(res.challenger, null);
  assert.ok(res.partial && res.partial.stage, 'partial stage missing');
  assert.ok(res.tried <= res.cap);
  assert.ok(out.calls.filter(function (c) { return !c.isTune; }).length === 0, 'no unseen run may start on a partial result');
});

test('search: real engine smoke test on tiny candles returns a plain thorough verdict', function () {
  const bars = [];
  let price = 100, t = 1700000000;
  for (let i = 0; i < 700; i++) {
    const o = price;
    const c = o * (1 + ((i % 37) - 18) * 0.0008);
    const h = Math.max(o, c) * 1.003, l = Math.min(o, c) * 0.997;
    bars.push({ t: t, o: o, h: h, l: l, c: c });
    price = c;
    t += 4 * 3600;
  }
  const series = [{ key: 'TEST', label: 'TEST', bars: bars }];
  const res = BS.runSearch({ series: series, baseSettings: BT.DEFAULT_PARAMS, isOrb: false,
    startTs: bars[0].t, endTs: bars[bars.length - 1].t, maxCandidates: 8, validateTop: 1 });
  assert.ok(res.tried >= 1 && res.tried <= 8);
  assert.strictEqual(res.periods.length, 4);
  assert.ok(res.variedFields.length >= 6);
  assert.ok(res.rows.length >= 1);
  assert.ok(typeof res.verdict.text === 'string' && res.verdict.text.length > 10);
  assert.ok(res.note.indexOf('Fee, spread and slippage are modelled') >= 0);
  assert.ok(res.note.indexOf('never cheaper costs') >= 0);
  assert.ok(res.note.indexOf('No live bot or paper test was changed.') >= 0);
});

test('clipping: period-clipped series gives the same trades as the full series', function () {
  const bars = [];
  let price = 100, t = 1700000000;
  for (let i = 0; i < 600; i++) {
    const o = price;
    const c = o * (1 + ((i % 23) - 11) * 0.0012);
    const h = Math.max(o, c) * 1.004, l = Math.min(o, c) * 0.996;
    bars.push({ t: t, o: o, h: h, l: l, c: c });
    price = c;
    t += 4 * 3600;
  }
  const series = [{ key: 'TEST', label: 'TEST', bars: bars }];
  const a = bars[150].t, b = bars[500].t;
  const clipped = BS.clippedSeries(series, a, b);
  const full = BT.simulate(series, BT.DEFAULT_PARAMS, a, b);
  const cut = BT.simulate(clipped, BT.DEFAULT_PARAMS, a, b);
  assert.strictEqual(cut.stats.trades, full.stats.trades);
  assert.strictEqual(cut.stats.total_return_pct, full.stats.total_return_pct);
  assert.strictEqual(cut.stats.max_drawdown_pct, full.stats.max_drawdown_pct);
});

console.log(passed + ' tests passed' + (process.exitCode ? ' (with failures)' : ''));
