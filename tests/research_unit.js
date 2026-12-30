/* Node unit tests for the research loop core logic (plain assert, no packages).
 * Run directly: node tests/research_unit.js
 * Also run from tests/test_research_loop.py so the Python suite covers it.
 *
 * Covers: the time split and no-peek cut, the bounds, the population summary
 * and the plateau pick, plus the evolution stop rule with a fake evaluator.
 */
'use strict';

const assert = require('assert');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const bounds = require(path.join(ROOT, 'research', 'bounds.js'));
const splits = require(path.join(ROOT, 'research', 'splits.js'));
const scoring = require(path.join(ROOT, 'research', 'scoring.js'));
const search = require(path.join(ROOT, 'research', 'search.js'));
const core = require(path.join(ROOT, 'research', 'core.js'));
const robustness = require(path.join(ROOT, 'research', 'robustness.js'));

let passed = 0;
function test(name, fn) {
  try {
    fn();
    passed++;
    console.log('ok ' + (passed) + ' - ' + name);
  } catch (err) {
    console.error('FAIL - ' + name);
    console.error(err && err.stack ? err.stack : err);
    process.exitCode = 1;
  }
}

async function asyncTest(name, fn) {
  try {
    await fn();
    passed++;
    console.log('ok ' + (passed) + ' - ' + name);
  } catch (err) {
    console.error('FAIL - ' + name);
    console.error(err && err.stack ? err.stack : err);
    process.exitCode = 1;
  }
}

// ---------- time split and no-peek ----------

test('split cuts the range into half, quarter, quarter with no overlap', function () {
  const sp = splits.makeSplits(1000, 5000);
  assert.strictEqual(sp.tune.start, 1000);
  assert.strictEqual(sp.tune.end, 3000);
  assert.strictEqual(sp.prove.start, 3000);
  assert.strictEqual(sp.prove.end, 4000);
  assert.strictEqual(sp.sealed.start, 4000);
  assert.strictEqual(sp.sealed.end, 5000);
  // contiguous and ordered: no gap, no overlap
  assert.strictEqual(sp.tune.end, sp.prove.start);
  assert.strictEqual(sp.prove.end, sp.sealed.start);
  assert.ok(sp.tune.end - sp.tune.start === (sp.prove.end - sp.prove.start) * 2);
  assert.strictEqual(sp.prove.end - sp.prove.start, sp.sealed.end - sp.sealed.start);
});

test('day axis starts after one day of 15m warm-up and ends at the last close', function () {
  const bars = [{ t: 0 }, { t: 900 }, { t: 99000 }];
  const ax = splits.dayAxis(bars);
  assert.strictEqual(ax.t0, 0 + 900 + 86400);
  assert.strictEqual(ax.t1, 99000 + 900);
});

test('visible day data has no candle that closes after the prove end (no peeking)', function () {
  const cutoff = 4000 + 900; // prove_end at 4000, close time of a 15m bar
  const ds = {
    'A/B': {
      bars15: [0, 900, 1000, 3910, 4000, 4900, 89900].map(function (t) { return { t: t, o: 1, h: 1, l: 1, c: 1 }; }),
      bars4: [0, 400, 800, 4000].map(function (t) { return { t: t, o: 1, h: 1, l: 1, c: 1 }; })
    }
  };
  const vis = splits.visibleDay(ds, cutoff);
  for (const b of vis['A/B'].bars15) { assert.ok(b.t + 900 <= cutoff, 'bar ' + b.t); }
  for (const b of vis['A/B'].bars4) { assert.ok(b.t + 14400 <= cutoff, '4h bar ' + b.t); }
  assert.ok(splits.maxVisibleTime('day', vis) <= cutoff);
  // bars in the sealed part exist in the full data, not in the visible copy
  assert.ok(ds['A/B'].bars15.some(function (b) { return b.t + 900 > cutoff; }));
  assert.ok(!vis['A/B'].bars15.some(function (b) { return b.t + 900 > cutoff; }));
  // warm-up bars before the block are kept
  assert.strictEqual(vis['A/B'].bars15[0].t, 0);
});

test('visible trend data drops bars stamped after the prove end', function () {
  const series = [{ key: 'X', label: 'X', bars: [0, 100, 200, 300, 400, 500].map(function (t) { return { t: t, c: 1 }; }) }];
  const vis = splits.visibleTrend(series, 300);
  assert.deepStrictEqual(vis[0].bars.map(function (b) { return b.t; }), [0, 100, 200, 300]);
  assert.ok(splits.maxVisibleTime('trend', vis) <= 300);
  assert.strictEqual(series[0].bars.length, 6, 'the full data is not changed');
});

// ---------- bounds ----------

test('defaults of all rule families sit on the grid', function () {
  for (const rule of ['day', 'trend', 'regime']) {
    const d = bounds.defaultSettings(rule);
    assert.deepStrictEqual(bounds.validateSettings(rule, d), d);
    for (const spec of bounds.getRule(rule).settings) {
      assert.ok(bounds.valuesOf(spec).indexOf(d[spec.name]) >= 0, rule + ' ' + spec.name + '=' + d[spec.name]);
    }
  }
});

test('values outside the bounds are rejected, not clipped', function () {
  const cases = [
    ['day', { filter_ma: 40 }],          // below min 50
    ['day', { filter_ma: 250 }],         // above max 200
    ['day', { filter_ma: 105 }],         // off the step grid (50 + n x 10)
    ['day', { stop_atr: 1.6 }],          // off the step grid (1.0 + n x 0.25)
    ['day', { stop_atr: 9 }],            // above max 3
    ['day', { pullback: 0 }],            // below min 1
    ['day', { confirm_candles: 4 }],     // above max 3
    ['day', { exit_mode: 'target_9' }],  // not a choice
    ['day', { fee_mode: 'free' }],       // not a choice
    ['day', { leverage: 50 }],           // fixed setting, not in the bounds
    ['day', { risk_value: 1000 }],       // risk is fixed by the rule, not tuned
    ['trend', { breakout: 56 }],         // off the grid (10 + n x 5)
    ['trend', { entry_ma: 10 }],         // below min 20
    ['trend', { filter_ma: 100 }],       // belongs to the other rule family
    ['trend', { atr_period: '14' }],     // wrong type
    ['trend', { stop_atr: NaN }]
  ];
  for (const [rule, input] of cases) {
    assert.throws(function () { bounds.validateSettings(rule, input); }, bounds.SettingsError,
      rule + ' ' + JSON.stringify(input) + ' must be rejected');
  }
});

test('regime bounds: three settings, out-of-bounds rejected, small finite space', function () {
  assert.deepStrictEqual(bounds.getRule('regime').settings.map(function (s) { return s.name; }),
    ['ma_days', 'band_pct', 'fee_mode']);
  const d = bounds.defaultSettings('regime');
  assert.deepStrictEqual(d, { ma_days: 200, band_pct: 0, fee_mode: 'taker' });
  const bad = [{ ma_days: 210 }, { ma_days: 25 }, { ma_days: 325 }, { band_pct: 6 }, { band_pct: 0.5 },
               { fee_mode: 'free' }, { entry_ma: 100 }, { leverage: 2 }];
  for (const input of bad) {
    assert.throws(function () { bounds.validateSettings('regime', input); }, bounds.SettingsError,
      'regime ' + JSON.stringify(input) + ' must be rejected');
  }
  assert.strictEqual(bounds.spaceSize('regime'), 11 * 6 * 2);
  // One-step neighbours of the default: ma_days x2, band_pct 0 -> 1, fee_mode taker -> maker.
  assert.strictEqual(scoring.neighboursOf('regime', d).length, 4);
  assert.ok(bounds.getRule('regime').min_population < bounds.spaceSize('regime'));
});

test('a valid override keeps the other defaults and the space is finite', function () {
  const s = bounds.validateSettings('day', { filter_ma: 120, fee_mode: 'maker' });
  assert.strictEqual(s.filter_ma, 120);
  assert.strictEqual(s.fee_mode, 'maker');
  assert.strictEqual(s.stop_atr, 1.5);
  assert.ok(bounds.spaceSize('day') > 1000);
  assert.ok(bounds.spaceSize('trend') > 1000);
  for (const rule of ['day', 'trend', 'regime']) {
    let n = 1;
    for (const spec of bounds.getRule(rule).settings) { n *= bounds.valuesOf(spec).length; }
    assert.strictEqual(n, bounds.spaceSize(rule));
  }
});

// ---------- regime rule simulator ----------

function dailyBars(closes, lowAt) {
  return closes.map(function (c, i) {
    const t = 1500000000 + i * 86400;
    const l = lowAt && lowAt[i] !== undefined ? lowAt[i] : c;
    return { t: t, o: c, h: c, l: l, c: c };
  });
}

test('regime rule holds above the average, exits below it, and maker limit can miss', function () {
  // 60 rising days, then 10 falling days: one entry above the 50-day average, one exit below it.
  const closes = [];
  for (let i = 0; i < 60; i++) { closes.push(100 + i); }
  for (let i = 1; i <= 10; i++) { closes.push(160 - 3 * i); }
  const bars = dailyBars(closes);
  const start = bars[10].t, end = bars[69].t;
  const taker = core.simulateRegime({ ma_days: 50, band_pct: 0, fee_mode: 'taker' }, bars, start, end, { pair: 'TEST' });
  assert.strictEqual(taker.trades, 1);
  assert.strictEqual(taker.exit_kinds.below_average, 1);
  assert.ok(taker.return_pct < 0, 'bought at 150 and sold lower: ' + taker.return_pct);
  assert.ok(taker.fees_paid > 0);
  assert.ok(taker.max_drawdown_pct > 0);
  // maker on the falling series: the limit fills when a later day's low trades through it;
  // the entry fee is lower than the taker fee
  const fill = core.simulateRegime({ ma_days: 50, band_pct: 0, fee_mode: 'maker' }, bars, start, end, { pair: 'TEST' });
  assert.strictEqual(fill.trades, 1);
  assert.ok(fill.fees_paid < taker.fees_paid, 'maker entry pays less fee');
  // maker in a market that only rises: a limit below the close is never filled, so no trade
  const rising = [];
  for (let i = 0; i < 70; i++) { rising.push(100 + i); }
  const riseBars = dailyBars(rising);
  const miss = core.simulateRegime({ ma_days: 50, band_pct: 0, fee_mode: 'maker' }, riseBars, riseBars[10].t, riseBars[69].t, { pair: 'TEST' });
  assert.strictEqual(miss.trades, 0);
  assert.strictEqual(miss.return_pct, 0);
  // the exit band keeps the position through a small dip below the average and sells later
  const banded = core.simulateRegime({ ma_days: 50, band_pct: 5, fee_mode: 'taker' }, bars, start, end, { pair: 'TEST' });
  assert.strictEqual(banded.trades, 1);
  assert.ok(banded.return_pct <= taker.return_pct, 'the band sells later in the fall, not earlier');
});

// ---------- population summary ----------

test('summary reports the distribution, not the top row', function () {
  const entries = [-10, 0, 5, 10, 20].map(function (v, i) {
    return { value: v, dd: [50, 40, 30, 20, 10][i], variant: null };
  });
  const s = scoring.summarise(entries, 4);
  assert.strictEqual(s.n, 5);
  assert.strictEqual(s.median, 5);
  assert.strictEqual(s.p10, -6);          // quantile at 0.4 between -10 and 0
  assert.strictEqual(s.p90, 16);          // quantile at 0.6 between 10 and 20
  assert.strictEqual(s.spread, 22);
  assert.strictEqual(s.best, 20);
  assert.strictEqual(s.worst, -10);
  assert.strictEqual(s.beat_fees, 3);     // 5, 10, 20
  assert.strictEqual(s.beat_hold, 3);     // 5, 10, 20 are above holding 4
  assert.strictEqual(s.median_variant_dd, 30); // dd of the variant at the median (value 5)
  assert.strictEqual(s.worst_drawdown, 50);
});

test('summary beats-holding can use a custom rule and handles an empty list', function () {
  const entries = [1, 2, 3].map(function (v) { return { value: v, dd: 1, variant: { v: v } }; });
  const s = scoring.summarise(entries, 0, function (e) { return e.variant.v > 2; });
  assert.strictEqual(s.beat_hold, 1);
  assert.strictEqual(s.beat_hold_share, 0.3333);
  assert.strictEqual(scoring.summarise([], 0).n, 0);
  assert.strictEqual(scoring.summarise([], 0).median, null);
});

test('block score is the median over the coins and the drawdown is the worst coin', function () {
  const b = scoring.blockResult([
    { pair: 'A', return_pct: 30, max_drawdown_pct: 5, trades: 2, fees_paid: 10, funding_paid: 1 },
    { pair: 'B', return_pct: -10, max_drawdown_pct: 40, trades: 4, fees_paid: 20, funding_paid: 2 },
    { pair: 'C', return_pct: 10, max_drawdown_pct: 15, trades: 3, fees_paid: 30, funding_paid: 3 }
  ]);
  assert.strictEqual(b.score, 10);
  assert.strictEqual(b.dd, 40);
  assert.strictEqual(b.trades, 9);
  assert.strictEqual(b.coins.length, 3);
  assert.strictEqual(scoring.combine({ score: 10 }, { score: -2 }).fitness, -2);
});

// ---------- plateau pick ----------

function variant(rule, params, fitness) {
  return { id: bounds.keyOf(rule, params).slice(0, 12), params: params, key: bounds.keyOf(rule, params),
           fitness: fitness, tune: { score: fitness, dd: 5 }, prove: { score: fitness, dd: 5 } };
}

test('neighbour count: every side of every movable setting, none outside the bounds', function () {
  const t = bounds.defaultSettings('trend'); // all values interior except stop_atr 3.0
  const nt = scoring.neighboursOf('trend', t);
  // 6 numeric x 2 sides = 12, plus fee_mode 1 other value
  assert.strictEqual(nt.length, 13);
  const d = bounds.defaultSettings('day');
  const nd = scoring.neighboursOf('day', d);
  // 7 numeric x 2 = 14, but confirm_candles=2 interior and filter_ma 100 interior, breakout 20 interior,
  // pullback 3 interior, atr_period 14 interior (10..20 step 2); exit 5 values -> 4 others; fee 2 -> 1 other
  assert.strictEqual(nd.length, 14 + 4 + 1);
  // at a bound only the inward side counts
  const edge = Object.assign({}, t, { stop_atr: 4.0, entry_ma: 20 });
  const ne = scoring.neighboursOf('trend', edge);
  assert.strictEqual(ne.length, 13 - 2); // stop_atr +0.25 is outside 4.0, entry_ma -10 is outside 20
});

test('plateau pick rejects a lone spike and picks the centre of a broad cluster', function () {
  const rule = 'trend';
  const centreParams = Object.assign(bounds.defaultSettings(rule), { entry_ma: 100, stop_atr: 2.0 });
  const all = new Map();
  const centre = variant(rule, centreParams, 8);
  all.set(centre.key, centre);
  for (const nb of scoring.neighboursOf(rule, centreParams)) {
    const v = variant(rule, nb.settings, 6);
    all.set(v.key, v);
  }
  // a lone spike far away: high fitness, all its neighbours bad
  const spikeParams = Object.assign(bounds.defaultSettings(rule), {
    entry_ma: 40, exit_ma: 180, breakout: 100, slope_lb: 9, stop_atr: 1.25, atr_period: 20, fee_mode: 'maker'
  });
  const spike = variant(rule, spikeParams, 40);
  all.set(spike.key, spike);
  for (const nb of scoring.neighboursOf(rule, spikeParams)) {
    const v = variant(rule, nb.settings, -3);
    all.set(v.key, v);
  }
  const pick = scoring.pickPlateau(rule, [spike, centre], all, 0);
  assert.strictEqual(pick.chosen, centre, 'the broad cluster beats the higher spike');
  assert.strictEqual(pick.spike, false);
  assert.ok(/broad cluster/.test(pick.reason));
  const row = pick.good.filter(function (r) { return r.variant === centre; })[0];
  assert.strictEqual(row.broad, true);
  assert.strictEqual(row.good_neighbours, row.neighbours);
});

test('plateau pick with only spikes returns no choice and says so', function () {
  const rule = 'trend';
  const spikeParams = Object.assign(bounds.defaultSettings(rule), { entry_ma: 40, breakout: 100 });
  const all = new Map();
  const spike = variant(rule, spikeParams, 30);
  all.set(spike.key, spike);
  for (const nb of scoring.neighboursOf(rule, spikeParams)) {
    if (nb.changed.indexOf('fee_mode') === 0) { continue; } // one neighbour was never scored (missing)
    const v = variant(rule, nb.settings, -3);
    all.set(v.key, v);
  }
  const pick = scoring.pickPlateau(rule, [spike], all, 0);
  assert.strictEqual(pick.chosen, null);
  assert.strictEqual(pick.spike, true);
  assert.ok(/spike/i.test(pick.reason));
  assert.ok(/No proposal/.test(pick.reason));
});

test('plateau pick with no positive variant says no edge', function () {
  const rule = 'trend';
  const p = bounds.defaultSettings(rule);
  const all = new Map();
  const v = variant(rule, p, -5);
  all.set(v.key, v);
  const pick = scoring.pickPlateau(rule, [v], all, 0);
  assert.strictEqual(pick.chosen, null);
  assert.strictEqual(pick.spike, false);
  assert.ok(/No setting made money/.test(pick.reason));
});

// ---------- robustness attack helpers ----------

const ROBUST_WIN_4H = { entry_ma: 60, exit_ma: 110, breakout: 60, slope_lb: 10, stop_atr: 1.0, atr_period: 18, fee_mode: 'maker' };
const ROBUST_WIN_1D = { entry_ma: 50, exit_ma: 180, breakout: 10, slope_lb: 2, stop_atr: 1.0, atr_period: 20, fee_mode: 'maker' };
const ROBUST_WEEK = 7 * 86400;

test('robustness: new seeded splits and alternative cuts stay inside the data range', function () {
  const t0 = Date.UTC(2016, 5, 1) / 1000, t1 = Date.UTC(2026, 11, 29) / 1000;
  const span = t1 - t0;
  const seen = new Set();
  for (const seed of robustness.DEFAULT_SEEDS) {
    const sp = robustness.randomSplit(t0, t1, seed);
    assert.ok(sp.tune.start >= t0 && sp.sealed.end <= t1, 'seed ' + seed + ' stays in range');
    const total = sp.sealed.end - sp.tune.start;
    assert.ok(total >= span * 0.70 - 2 && total <= span, 'window length 70-100%: ' + total / span);
    assert.ok(Math.abs((sp.sealed.end - sp.sealed.start) - total / 4) <= 2, 'sealed is a quarter');
    assert.strictEqual(sp.tune.end, sp.prove.start);
    assert.strictEqual(sp.prove.end, sp.sealed.start);
    assert.ok(!seen.has(sp.sealed.start), 'each seed gives a different split');
    seen.add(sp.sealed.start);
  }
  // deterministic for the same seed
  assert.deepStrictEqual(robustness.randomSplit(t0, t1, 3), robustness.randomSplit(t0, t1, 3));
  const cuts = robustness.altCuts(t0, t1);
  assert.ok(cuts.length >= 3, 'at least three other sealed cuts');
  const starts = new Set(), lengths = new Set();
  for (const c of cuts) {
    assert.ok(c.start >= t0 && c.end <= t1 && c.end > c.start, c.id + ' in range');
    starts.add(c.start); lengths.add(c.end - c.start);
  }
  assert.strictEqual(starts.size, cuts.length, 'different start offsets');
  assert.ok(lengths.size >= 3, 'different lengths');
});

test('robustness: wider neighbours cover one and two steps inside the bounds', function () {
  const nbs = robustness.widerNeighbours('trend', ROBUST_WIN_4H);
  assert.strictEqual(nbs.length, 20, '4h winner has 20 in-bound neighbours');
  const has = function (changed, steps) { return nbs.some(function (n) { return n.changed === changed && n.steps === steps; }); };
  assert.ok(has('entry_ma: 60 -> 50', 1) && has('entry_ma: 60 -> 40', 2));
  assert.ok(has('stop_atr: 1 -> 1.25', 1) && has('stop_atr: 1 -> 1.5', 2));
  assert.ok(has('slope_lb: 10 -> 9', 1) && has('slope_lb: 10 -> 8', 2));
  assert.ok(!nbs.some(function (n) { return n.setting === 'slope_lb' && n.settings.slope_lb > 10; }), 'no value over the bound');
  assert.ok(has('fee_mode: maker -> taker', 1));
  for (const n of nbs) { assert.deepStrictEqual(bounds.validateSettings('trend', n.settings), n.settings); }
  assert.strictEqual(robustness.widerNeighbours('trend', ROBUST_WIN_1D).length, 18);
});

test('robustness: sealed week split buckets P&L and flags a handful of good weeks', function () {
  const t0 = robustness.weekStartSec(Date.UTC(2024, 0, 1) / 1000);
  assert.strictEqual(robustness.weekStartSec(t0), t0, 'Monday stays Monday');
  assert.strictEqual(robustness.weekStartSec(t0 + 6 * 86400 + 3600), t0, 'Sunday is the same week');
  assert.strictEqual(robustness.weekStartSec(t0 + 7 * 86400), t0 + ROBUST_WEEK, 'next Monday is a new week');
  function curveFor(pnls) {
    const curve = [{ t: t0, e: 10000 }];
    let eq = 10000;
    for (let i = 0; i < pnls.length; i++) {
      eq += pnls[i];
      curve.push({ t: t0 + i * ROBUST_WEEK + 3600, e: eq });
    }
    return curve;
  }
  function marketFor(n) {
    const out = [];
    for (let i = 0; i < n; i++) { out.push({ week_start: t0 + i * ROBUST_WEEK, return_pct: i % 2 === 0 ? 1 : -1 }); }
    return out;
  }
  const steadyPnl = [];
  for (let i = 0; i < 12; i++) { steadyPnl.push(100); }
  const steady = robustness.weeksSummary(
    robustness.attachMarket(robustness.weeklyFromCurve(curveFor(steadyPnl), t0, t0 + 12 * ROBUST_WEEK), marketFor(12)),
    { source: 'test', start_equity: 10000, end_equity: 11200 });
  assert.strictEqual(steady.weeks, 12);
  assert.strictEqual(steady.positive_weeks, 12);
  assert.strictEqual(steady.top3_share_pct, 25);
  assert.strictEqual(steady.up.n, 6);
  assert.strictEqual(steady.down.n, 6);
  assert.strictEqual(steady.pass, true);
  const spikePnl = [1200, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
  const spike = robustness.weeksSummary(
    robustness.attachMarket(robustness.weeklyFromCurve(curveFor(spikePnl), t0, t0 + 12 * ROBUST_WEEK), marketFor(12)),
    { source: 'test', start_equity: 10000, end_equity: 11200 });
  assert.strictEqual(spike.top3_share_pct, 100);
  assert.strictEqual(spike.positive_weeks, 1);
  assert.strictEqual(spike.pass, false, 'one good week is not a broad edge');
});

test('robustness: cost overrides raise costs and keep the default constants', function () {
  assert.strictEqual(core.TAKER_FEE, 0.0010);
  assert.strictEqual(core.MAKER_FEE, 0.0010);
  assert.strictEqual(core.SLIPPAGE, 0.000155);
  const closes = [];
  for (let i = 0; i < 60; i++) { closes.push(100 + i); }
  for (let i = 1; i <= 10; i++) { closes.push(160 - 3 * i); }
  const bars = dailyBars(closes);
  const start = bars[10].t, end = bars[69].t;
  const params = { ma_days: 50, band_pct: 0, fee_mode: 'taker' };
  const base = core.simulateRegime(params, bars, start, end, { pair: 'TEST' });
  const explicit = core.simulateRegime(params, bars, start, end, {
    pair: 'TEST', takerFee: core.TAKER_FEE, makerFee: core.MAKER_FEE, slippage: core.SLIPPAGE
  });
  assert.strictEqual(explicit.return_pct, base.return_pct, 'explicit default costs equal the default run');
  const free = core.simulateRegime(params, bars, start, end, { pair: 'TEST', takerFee: 0 });
  assert.ok(free.return_pct > base.return_pct, 'a zero taker fee must not lower the return');
  const worse = core.simulateRegime(params, bars, start, end, { pair: 'TEST', slippage: core.SLIPPAGE * 2 });
  assert.ok(worse.return_pct < base.return_pct, 'doubled slippage must lower the return');
  const tracked = core.simulateRegime(params, bars, start, end, { pair: 'TEST', track: true });
  assert.ok(Array.isArray(tracked.equity_curve) && tracked.equity_curve.length > 10, 'tracked curve for the week split');
  assert.ok(Array.isArray(tracked.trade_log) && tracked.trade_log.length === tracked.trades);
});

// ---------- evolution loop with a fake evaluator ----------

function fakeEval(scoreFn) {
  const seen = [];
  function evaluate(variants) {
    const out = variants.map(function (params) {
      seen.push(params);
      const s = scoreFn(params);
      return { tune: { score: s, dd: 5, trades: 2, coins: [] }, prove: { score: s, dd: 6, trades: 2, coins: [] } };
    });
    return Promise.resolve(out);
  }
  evaluate.seen = seen;
  return evaluate;
}

const ROBUST_FAKE_WIN = ROBUST_WIN_4H;
function fakeRobustnessRun(dd) {
  const t0 = Date.UTC(2020, 0, 1) / 1000, t1 = Date.UTC(2024, 0, 1) / 1000;
  const sp = splits.makeSplits(t0, t1);
  const lab = splits.blockLabels(sp);
  return {
    run_id: '__fake_robustness', rule: 'trend', rule_label: 'Plain trend rule', market: 'crypto', timeframe: '4h',
    symbols: ['BTC/USD', 'ETH/USD', 'XRP/USD'], variants_tried: 50,
    blocks: {
      tune: Object.assign({ start: sp.tune.start, end: sp.tune.end }, lab.tune),
      prove: Object.assign({ start: sp.prove.start, end: sp.prove.end }, lab.prove),
      sealed: Object.assign({ start: sp.sealed.start, end: sp.sealed.end }, lab.sealed)
    },
    proposal: { settings: ROBUST_FAKE_WIN },
    sealed: { score: 30, hold_median: -10, dd: dd, trades: 40 }
  };
}

function fakeRobustnessEvaluate(mode) {
  return function (jobs) {
    return Promise.resolve(jobs.map(function (job) {
      const out = { blocks: {}, holds: {}, tracks: {}, market_weeks: {} };
      for (const name of Object.keys(job.blocks)) {
        const b = job.blocks[name];
        out.holds[name] = { A: -8, B: -12, C: -10 };
        let score = 8;
        if (job.params.fee_mode === 'taker') { score -= 2; }
        if (job.cost && job.cost.slippage > core.SLIPPAGE) { score -= 1; }
        if (job.params.entry_ma === 50) { score += 0.5; }
        const isCentre = job.params.entry_ma === 60 && job.params.exit_ma === 110 && job.params.breakout === 60 &&
          job.params.slope_lb === 10 && job.params.stop_atr === 1.0 && job.params.atr_period === 18;
        if (mode === 'weak-cost-neighbours' && job.params.fee_mode === 'taker' && !isCentre) { score -= 10; }
        out.blocks[name] = { score: score, dd: name === 'sealed' ? 15 : 12, trades: 10, coins: [] };
        if (job.track && name === 'sealed') {
          let startW = robustness.weekStartSec(b.start);
          if (startW < b.start) { startW += ROBUST_WEEK; }
          const curve = [{ t: startW, e: 10000 }];
          const market = [];
          let eq = 10000;
          for (let w = 0; w < 12; w++) {
            const pnl = mode === 'concentrated' ? (w === 0 ? 1200 : 0) : 100;
            eq += pnl;
            curve.push({ t: startW + w * ROBUST_WEEK + 3600, e: eq });
            market.push({ week_start: startW + w * ROBUST_WEEK, week_end: startW + (w + 1) * ROBUST_WEEK,
                          return_pct: w % 2 === 0 ? 1 : -1 });
          }
          out.tracks[name] = { equity_curve: curve, trade_log: [] };
          out.market_weeks[name] = market;
        }
      }
      return out;
    }));
  };
}

async function main() {
  // stop when nothing improves for two generations
  let calls = 0;
  const flat = fakeEval(function () { calls++; return 3; });
  const r1 = await search.runSearch({
    rule: 'trend', market: 'stock', population: 30, generations: 6, seed: 3, evaluate: flat,
    holds: { tune: { X: 1 }, prove: { X: 1 } }, topK: 2
  });
  assert.strictEqual(r1.stop_reason, 'no improvement for two generations');
  assert.strictEqual(r1.generations_run, 3, 'gen 0, 1 and 2, then stop');
  assert.deepStrictEqual(r1.best_per_generation, [3, 3, 3]);
  // every variant logged with a score, valid settings, parent and changes
  assert.ok(r1.variants.length >= 30);
  const keys = new Set();
  for (const v of r1.variants) {
    assert.strictEqual(typeof v.fitness, 'number');
    assert.deepStrictEqual(bounds.validateSettings('trend', v.params), v.params);
    assert.ok(Array.isArray(v.changes) && v.changes.length > 0, v.id + ' changes');
    assert.ok(!keys.has(v.key), 'no duplicate settings');
    keys.add(v.key);
    if (v.generation > 0 && v.generation !== 'plateau') { assert.ok(v.parent, v.id + ' parent'); }
  }
  assert.strictEqual(r1.variants_tried, r1.variants.length);
  for (const v of r1.variants) { if (v.generation === 'plateau') { assert.ok(v.changes[0].indexOf('plateau neighbour') === 0); } }

  // keeps improving (a step-by-step climb toward a hidden target) -> runs every generation
  const target = Object.assign(bounds.defaultSettings('trend'), {
    entry_ma: 200, exit_ma: 60, breakout: 90, slope_lb: 2, stop_atr: 1.0, atr_period: 18, fee_mode: 'maker'
  });
  const rising = fakeEval(function (p) {
    let d = 0;
    for (const spec of bounds.getRule('trend').settings) {
      const w = spec.type === 'choice' ? (p[spec.name] === target[spec.name] ? 0 : 3) : Math.abs(p[spec.name] - target[spec.name]) / spec.step;
      d += w;
    }
    return -d; // closer to the target is better; a one-step mutation can always improve it
  });
  const r2 = await search.runSearch({
    rule: 'trend', market: 'stock', population: 30, generations: 4, seed: 5, evaluate: rising,
    holds: { tune: { X: 1 }, prove: { X: 1 } }, topK: 1
  });
  assert.strictEqual(r2.stop_reason, 'fixed number of generations reached');
  assert.strictEqual(r2.generations_run, 4);
  assert.ok(r2.best_per_generation[1] > r2.best_per_generation[0], 'generation 1 finds a better variant: ' + r2.best_per_generation.join(','));
  assert.ok(r2.variants.some(function (v) { return v.generation === 1 && v.parent; }));

  // a broad winner gives a proposal; the fake score is the same on every side
  const broad = fakeEval(function (p) { return 5 + (p.fee_mode === 'maker' ? 0 : p.entry_ma / 1000); });
  const r3 = await search.runSearch({
    rule: 'trend', market: 'stock', population: 30, generations: 1, seed: 9, evaluate: broad,
    holds: { tune: { X: 1 }, prove: { X: 1 } }, topK: 1
  });
  assert.ok(r3.proposed, 'a broad cluster must give a proposal');
  assert.strictEqual(r3.plateau.spike, false);
  assert.ok(r3.summary.tune.n === r3.variants_tried);
  assert.strictEqual(r3.summary.fitness.n, r3.variants_tried);

  // a small bounded space (regime: 132 settings) is tried out and stops cleanly
  const small = fakeEval(function () { return 5; });
  const r4 = await search.runSearch({
    rule: 'regime', market: 'crypto', population: 200, generations: 3, seed: 2, evaluate: small,
    holds: { tune: { A: 1 }, prove: { A: 1 } }, topK: 1
  });
  assert.ok(r4.variants_tried <= bounds.spaceSize('regime'), 'never more than the space: ' + r4.variants_tried);
  assert.strictEqual(r4.stop_reason, 'the whole bounded space was tried');
  assert.strictEqual(r4.generations_run, 1);

  await asyncTest('robustness: attack runs five tests and promotes only when all gates pass', async function () {
    const run = fakeRobustnessRun(20);
    const res = await robustness.runAttack(run, {
      seeds: [2, 3], population: 8, evaluate: fakeRobustnessEvaluate('steady')
    });
    assert.strictEqual(res.format, 'robustness-1');
    assert.strictEqual(res.seeds.rows.length, 2);
    assert.strictEqual(res.splits.cuts.length, 4);
    assert.strictEqual(res.neighbours.rows.length, 20);
    assert.strictEqual(res.cost.taker.id, 'taker');
    assert.strictEqual(res.cost.taker2x.id, 'taker2x');
    assert.strictEqual(res.weeks.weeks, 12);
    assert.strictEqual(res.verdict.verdict, 'PROMOTE', res.verdict.reason);
    for (const k of ['seeds', 'splits', 'neighbours', 'cost', 'weeks', 'drawdown']) {
      assert.strictEqual(res.verdict.gates[k], true, k);
    }
    const md = robustness.buildMarkdown([res]);
    for (const h of ['### Test 1', '### Test 2', '### Test 3', '### Test 4', '### Test 5']) {
      assert.ok(md.indexOf(h) >= 0, h);
    }
    assert.ok(md.indexOf('**Verdict: PROMOTE**') >= 0);
    // A sealed drawdown over the playbook limit rejects the winner.
    const overDd = await robustness.runAttack(fakeRobustnessRun(30), {
      seeds: [2, 3], population: 8, evaluate: fakeRobustnessEvaluate('steady')
    });
    assert.strictEqual(overDd.verdict.verdict, 'REJECT', overDd.verdict.reason);
    assert.strictEqual(overDd.verdict.gates.drawdown, false);
    assert.ok(/drawdown/.test(overDd.verdict.reason));
    // A failed median neighbour under the cost attack holds the winner instead of rejecting it.
    const held = await robustness.runAttack(fakeRobustnessRun(20), {
      seeds: [2, 3], population: 8, evaluate: fakeRobustnessEvaluate('weak-cost-neighbours')
    });
    assert.strictEqual(held.verdict.verdict, 'HOLD', held.verdict.reason);
    assert.strictEqual(held.verdict.gates.cost, false);
    assert.ok(/cost attack/.test(held.verdict.reason));
  });

  await asyncTest('robustness: concentrated weekly gain rejects the winner', async function () {
    const res = await robustness.runAttack(fakeRobustnessRun(20), {
      seeds: [2, 3], population: 8, evaluate: fakeRobustnessEvaluate('concentrated')
    });
    assert.strictEqual(res.weeks.top3_share_pct, 100);
    assert.strictEqual(res.weeks.pass, false);
    assert.strictEqual(res.verdict.verdict, 'REJECT', res.verdict.reason);
    assert.ok(/handful of weeks/.test(res.verdict.reason));
  });

  if (!process.exitCode) { console.log('all ' + passed + ' research unit tests passed'); }
}

main().catch(function (err) {
  console.error(err && err.stack ? err.stack : err);
  process.exit(1);
});
