/* Node unit tests for the backtest parameter search (plain assert, no packages).
 * Run directly: node tests/bt_search_unit.js
 * Also run from tests/test_backtest_search.py so the Python suite covers it.
 *
 * Covers: the 70/30 time split, the reject rules (too few trades, no profit
 * factor), the ranking order, the out-of-sample beat check, the bounded
 * search grids (cost fields never cheaper), and the search loop with a fake
 * engine (candidate cap, tuning only on the tune block, verdict text).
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

function fakeResult(trades, medianPct, pf, dd, ret) {
  const list = [];
  for (let i = 0; i < trades; i++) {
    list.push({ pnl_pct: i === 0 ? medianPct + 100 : medianPct });
  }
  return {
    trades: list,
    stats: { trades: trades, wins: Math.floor(trades / 2), losses: Math.ceil(trades / 2),
      win_rate_pct: 50, total_return_pct: ret, final_equity: 10000, cagr_pct: 1,
      max_drawdown_pct: dd, fees_paid: 1, profit_factor: pf, bars_in_range: 100,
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
  assert.ok(sp.train.end - sp.train.start === 7000);
  assert.ok(sp.test.end - sp.test.start === 2999);
});

test('splitRange: rejects a bad range or fraction', function () {
  assert.throws(function () { BS.splitRange(100, 100); }, /after/);
  assert.throws(function () { BS.splitRange(200, 100); }, /after/);
  assert.throws(function () { BS.splitRange(0, 10, 0); }, /between/);
  assert.throws(function () { BS.splitRange(0, 10, 1); }, /between/);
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

// ---------- ranking ----------

test('ranking: median result per trade first, then profit factor, drawdown, trades', function () {
  const a = { id: 'a', metrics: metric({ median_trade_pct: 2.0, profit_factor: 1.1, max_drawdown_pct: 20, trades: 30 }) };
  const b = { id: 'b', metrics: metric({ median_trade_pct: 1.0, profit_factor: 9.0, max_drawdown_pct: 1, trades: 90 }) };
  const c = { id: 'c', metrics: metric({ median_trade_pct: 2.0, profit_factor: 1.5, max_drawdown_pct: 25, trades: 30 }) };
  const d = { id: 'd', metrics: metric({ median_trade_pct: 1.0, profit_factor: 9.0, max_drawdown_pct: 1, trades: 10 }) };
  const ranked = BS.rankCandidates([b, d, a, c]).map(function (x) { return x.id; });
  assert.deepStrictEqual(ranked, ['c', 'a', 'b', 'd']);

  // Same median and profit factor: smaller worst stretch wins.
  const e = { id: 'e', metrics: metric({ median_trade_pct: 2.0, profit_factor: 1.5, max_drawdown_pct: 5, trades: 30 }) };
  const f = { id: 'f', metrics: metric({ median_trade_pct: 2.0, profit_factor: 1.5, max_drawdown_pct: 15, trades: 30 }) };
  assert.deepStrictEqual(BS.rankCandidates([f, e]).map(function (x) { return x.id; }), ['e', 'f']);

  // Same median, profit factor and drawdown: more trades wins.
  const g = { id: 'g', metrics: metric({ median_trade_pct: 2.0, profit_factor: 1.5, max_drawdown_pct: 5, trades: 50 }) };
  const h = { id: 'h', metrics: metric({ median_trade_pct: 2.0, profit_factor: 1.5, max_drawdown_pct: 5, trades: 20 }) };
  assert.deepStrictEqual(BS.rankCandidates([h, g]).map(function (x) { return x.id; }), ['g', 'h']);
});

test('ranking: rejected candidates are left out', function () {
  const good = { id: 'good', metrics: metric({ median_trade_pct: 1.0 }) };
  const tooFew = { id: 'few', metrics: metric({ trades: 4, median_trade_pct: 9.0 }) };
  const noPf = { id: 'nopf', metrics: metric({ profit_factor: null, median_trade_pct: 8.0 }) };
  const ranked = BS.rankCandidates([tooFew, noPf, good]);
  assert.deepStrictEqual(ranked.map(function (x) { return x.id; }), ['good']);
});

// ---------- out-of-sample beat ----------

test('beatsOnUnseen: needs higher median, at least the same profit factor and no deeper stretch', function () {
  const base = metric({ median_trade_pct: 0.5, profit_factor: 1.2, max_drawdown_pct: 10, trades: 30 });
  const win = metric({ median_trade_pct: 0.8, profit_factor: 1.2, max_drawdown_pct: 10, trades: 20 });
  const b = BS.beatsOnUnseen(win, base);
  assert.strictEqual(b.beat, true);
  assert.ok(Math.abs(b.delta_median - 0.3) < 1e-12);

  assert.strictEqual(BS.beatsOnUnseen(metric({ median_trade_pct: 0.5 }), base).beat, false);
  assert.strictEqual(BS.beatsOnUnseen(metric({ median_trade_pct: 0.9, profit_factor: 1.1 }), base).beat, false);
  assert.strictEqual(BS.beatsOnUnseen(metric({ median_trade_pct: 0.9, max_drawdown_pct: 12 }), base).beat, false);
  assert.strictEqual(BS.beatsOnUnseen(metric({ median_trade_pct: 0.9, reject: 'too few trades: 3 (need 10)', trades: 3 }), base).beat, false);
});

test('beatsOnUnseen: cannot judge when current settings have too few unseen trades', function () {
  const base = metric({ trades: 5 });
  const cand = metric({ trades: 30, median_trade_pct: 2 });
  const b = BS.beatsOnUnseen(cand, base);
  assert.strictEqual(b.beat, false);
  assert.ok(b.reason.indexOf('not enough current-setting trades') >= 0, b.reason);
});

// ---------- bounded grids ----------

test('grids: every form field is in the search for both rule families', function () {
  const orb = BS.buildCoords(BT.ORB_DEFAULT_PARAMS, true);
  const orbNames = orb.map(function (c) { return c.name; }).sort();
  assert.deepStrictEqual(orbNames, ['atr_period', 'band_candle_minutes', 'exit_mode', 'max_band_atr', 'risk_pct', 'slippage', 'stop']);
  const band = orb.find(function (c) { return c.name === 'band_candle_minutes'; });
  assert.deepStrictEqual(band.values, [15, 60, 240]);
  const exits = orb.find(function (c) { return c.name === 'exit_mode'; });
  assert.deepStrictEqual(exits.values, ['day_close', 'target_1.5', 'target_2', 'target_3']);

  const baseTrend = Object.assign({}, BT.DEFAULT_PARAMS);
  const trend = BS.buildCoords(baseTrend, false);
  const trendNames = trend.map(function (c) { return c.name; }).sort();
  assert.deepStrictEqual(trendNames, ['breakout', 'entry_ma', 'exit_ma', 'fee', 'risk_pct', 'slippage', 'stop']);
  const stop = trend.find(function (c) { return c.name === 'stop'; });
  assert.ok(stop.variants.some(function (v) { return v.set.stop_mode === 'pct'; }));
  assert.ok(stop.variants.some(function (v) { return v.set.stop_mode === 'atr'; }));
});

test('grids: bounded values, and fee/slippage/risk never go to a cheaper or higher-risk value', function () {
  const base = Object.assign({}, BT.DEFAULT_PARAMS, { fee: 0.001, slippage: 0.0005, risk_pct: 0.005 });
  const coords = BS.buildCoords(base, false);
  coords.forEach(function (c) {
    if (c.values) {
      c.values.forEach(function (v) {
        if (c.name === 'entry_ma' || c.name === 'exit_ma' || c.name === 'breakout') {
          assert.ok(Number.isInteger(v) && v >= 2 && v <= 400, c.name + '=' + v);
        }
      });
    }
  });
  const fee = coords.find(function (c) { return c.name === 'fee'; });
  fee.values.forEach(function (v) { assert.ok(v >= base.fee && v <= 0.05, 'fee ' + v); });
  const slip = coords.find(function (c) { return c.name === 'slippage'; });
  slip.values.forEach(function (v) { assert.ok(v >= base.slippage && v <= 0.05, 'slip ' + v); });
  const risk = coords.find(function (c) { return c.name === 'risk_pct'; });
  risk.values.forEach(function (v) { assert.ok(v >= base.risk_pct && v <= BT.MAX_RISK_PCT, 'risk ' + v); });
  // At the 1% risk cap the risk field has no other safe value.
  const capped = BS.buildCoords(Object.assign({}, base, { risk_pct: 0.01 }), false);
  assert.deepStrictEqual(capped.find(function (c) { return c.name === 'risk_pct'; }).values, [0.01]);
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

// ---------- search loop with a fake engine ----------

function fakeSearch(opts) {
  const calls = [];
  const baseTrend = {
    entry_ma: 100, exit_ma: 100, breakout: 55, slope_lb: 5, atr_period: 14,
    stop_mode: 'pct', stop_value: 0.05, risk_pct: 0.01, fee: 0.001,
    slippage: 0.000155, starting_balance: 10000
  };
  const base = Object.assign({}, baseTrend, (opts && opts.base) || {});
  const sp = BS.splitRange(1000, 11000);
  const simulate = function (settings, startTs, endTs) {
    const isTrain = startTs === sp.train.start && endTs === sp.train.end;
    calls.push({ settings: settings, isTest: !isTrain });
    const cand = settings.entry_ma === 50 && settings.exit_ma === 100 &&
      settings.breakout === 55 && settings.stop_mode === 'pct' && Number(settings.stop_value) === 0.05;
    if (opts && opts.tooFew && settings.entry_ma === 75) {
      return fakeResult(4, 5.0, 2.0, 3, 1);
    }
    if (cand) {
      if (opts && opts.candFailsTest && !isTrain) { return fakeResult(25, 0.2, 1.0, 15, -1); }
      return isTrain ? fakeResult(40, 2.0, 1.5, 8, 20) : fakeResult(25, 1.5, 1.3, 9, 12);
    }
    if (opts && opts.baseTooFewTest && !isTrain) { return fakeResult(5, 0.8, 1.1, 12, 2); }
    return isTrain ? fakeResult(30, 1.0, 1.2, 10, 5) : fakeResult(20, 0.8, 1.1, 12, 3);
  };
  const res = BS.runSearch({ series: [], baseSettings: base, isOrb: false, startTs: 1000, endTs: 11000,
    maxCandidates: (opts && opts.maxCandidates) || 6, simulate: simulate });
  return { res: res, calls: calls, sp: sp };
}

test('search: verdict names the candidate, the gain per trade and the unseen trade count', function () {
  const out = fakeSearch({});
  assert.ok(out.res.tried <= 6, 'cap respected: ' + out.res.tried);
  assert.strictEqual(out.res.verdict.kind, 'beat');
  assert.strictEqual(out.res.verdict.text,
    'Candidate 1 beats current settings out of sample by +0.70 points per trade, with 25 trades.');
  assert.ok(out.res.rows.length >= 2 && out.res.rows.length <= 1 + 3);
  assert.strictEqual(out.res.rows[0].label, 'Current settings');
  assert.strictEqual(out.res.rows[1].label, 'Candidate 1');
  assert.ok(out.res.rows[1].train.median_trade_pct === 2.0);
  assert.ok(out.res.rows[1].test.median_trade_pct === 1.5);
});

test('search: tunes only on the train block; unseen block is used once at the end', function () {
  const out = fakeSearch({});
  let firstTest = -1, lastTrain = -1;
  out.calls.forEach(function (c, i) {
    if (c.isTest) { if (firstTest < 0) { firstTest = i; } } else { lastTrain = i; }
  });
  assert.ok(firstTest > 0);
  assert.ok(lastTrain < firstTest, 'a tune-block run happened after an unseen run');
  // Test block runs: baseline plus the top rows (up to 3 candidates).
  assert.ok(out.calls.filter(function (c) { return c.isTest; }).length <= 1 + 3);
});

test('search: candidate cap is hard', function () {
  const out = fakeSearch({ maxCandidates: 3 });
  assert.ok(out.res.tried <= 3, 'tried ' + out.res.tried);
  assert.ok(out.calls.length <= 1 + 3 + 1 + 3);
});

test('search: candidate that wins on tune but fails unseen keeps the current settings', function () {
  const out = fakeSearch({ candFailsTest: true });
  assert.strictEqual(out.res.verdict.kind, 'keep');
  assert.strictEqual(out.res.verdict.text, 'Current settings win on unseen data, keep them.');
  assert.ok(out.res.verdictDetail.indexOf('did not hold out of sample') >= 0, out.res.verdictDetail);
});

test('search: too few unseen trades says so and keeps current settings', function () {
  const out = fakeSearch({ baseTooFewTest: true });
  assert.strictEqual(out.res.verdict.kind, 'insufficient');
  assert.ok(out.res.verdict.text.indexOf('Not enough trades out of sample to judge') === 0, out.res.verdict.text);
  assert.ok(out.res.verdict.text.indexOf('Keep current settings.') >= 0);
});

test('search: candidates with too few trades are rejected and counted', function () {
  const out = fakeSearch({ tooFew: true, maxCandidates: 12 });
  assert.ok(out.res.rejected_train >= 1, 'rejected ' + out.res.rejected_train);
  const found = out.res.rows.some(function (r) { return r.changesText.indexOf('Fast average (bars): 100 -> 75') >= 0; });
  assert.strictEqual(found, false, 'too-few-trades candidate must not be in the table');
});

test('search: real engine smoke test on tiny candles returns a plain verdict', function () {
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
    startTs: bars[0].t, endTs: bars[bars.length - 1].t, maxCandidates: 4 });
  assert.ok(res.tried >= 1 && res.tried <= 4);
  assert.ok(res.rows.length >= 1);
  assert.ok(typeof res.verdict.text === 'string' && res.verdict.text.length > 10);
  assert.ok(res.note.indexOf('Fee, spread and slippage are modelled') >= 0);
});

console.log(passed + ' tests passed' + (process.exitCode ? ' (with failures)' : ''));
