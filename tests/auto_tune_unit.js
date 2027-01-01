/* Node unit tests for dashboard auto-tune (plain assert, no packages).
 * Run directly: node tests/auto_tune_unit.js
 * Also run from tests/test_auto_tune.py so the Python suite covers it.
 *
 * Covers assign-or-keep on the unseen block, conservative cost/risk guard,
 * missing-history fallback, search error/timeout fallback, edit-path record,
 * ORB wording, profile override mapping and the search grid risk rule.
 */
'use strict';

const assert = require('assert');
const path = require('path');
const ROOT = path.join(__dirname, '..');
const BT = require(path.join(ROOT, 'docs', 'backtest-engine.js'));
const BS = require(path.join(ROOT, 'docs', 'backtest-search.js'));
const AT = require(path.join(ROOT, 'docs', 'auto-tune.js'));

let passed = 0;
function test(name, fn) {
  try {
    const out = fn();
    if (out && typeof out.then === 'function') {
      return out.then(function () {
        passed++;
        console.log('ok ' + passed + ' - ' + name);
      }, function (err) {
        console.error('FAIL - ' + name);
        console.error(err && err.stack ? err.stack : err);
        process.exitCode = 1;
      });
    }
    passed++;
    console.log('ok ' + passed + ' - ' + name);
  } catch (err) {
    console.error('FAIL - ' + name);
    console.error(err && err.stack ? err.stack : err);
    process.exitCode = 1;
  }
  return Promise.resolve();
}

function fakeResult(trades, medianPct, pf, dd, ret) {
  const list = [];
  for (let i = 0; i < trades; i++) list.push({ pnl_pct: i === 0 ? medianPct + 100 : medianPct });
  return {
    trades: list,
    stats: {
      trades: trades, wins: Math.floor(trades / 2), losses: Math.ceil(trades / 2),
      win_rate_pct: 50, total_return_pct: ret, final_equity: 10000, cagr_pct: 1,
      max_drawdown_pct: dd, fees_paid: 1, profit_factor: pf, bars_in_range: 100,
      biggest_wins: [], biggest_losses: []
    }
  };
}
function summary(trades, medianPct, pf, dd, ret) {
  return BS.summariseResult(fakeResult(trades, medianPct, pf, dd, ret === undefined ? 5 : ret));
}
function baseSettings() {
  return AT.buildSearchSettings({
    market: 'crypto', profile: 'crypto', strategy: 'trend', symbols: ['BTC/USD'], timeframe: '4h',
    wallet: 10000, riskMode: 'pct', riskValue: 0.01, leverage: 1, feeMode: 'taker', slippageMode: 'none'
  });
}
function fakeSearch(base, cand, baseTest, candTest, verdictKind) {
  return {
    base: { label: 'Current settings', settings: base },
    candidates: [{ label: 'Candidate 1', settings: cand, tune: summary(30, 1.5, 1.4, 8), test: candTest }],
    rows: [
      { isBase: true, label: 'Current settings', settings: base, tune: summary(30, 1.0, 1.2, 10), test: baseTest },
      { label: 'Candidate 1', settings: cand, tune: summary(30, 1.5, 1.4, 8), test: candTest }
    ],
    challenger: BS.settingsKey(cand, false),
    verdict: { kind: verdictKind || 'beat' }
  };
}

async function main() {
  await test('search grid: risk never rises; fee and slippage never get cheaper', function () {
    const base = baseSettings();
    const coords = BS.buildCoords(base, false);
    const risk = coords.filter(function (c) { return c.name === 'risk_pct'; })[0];
    assert.deepStrictEqual(risk.values, [base.risk_pct]);
    coords.forEach(function (c) {
      if (c.name === 'fee' || c.name === 'slippage') {
        c.values.forEach(function (v) { assert.ok(v >= base[c.name] - 1e-12, c.name + '=' + v); });
      }
    });
  });

  await test('assign: candidate that beats current settings on unseen is assigned', function () {
    const base = baseSettings();
    const cand = Object.assign({}, base, { entry_ma: 75, stop_mode: 'atr', stop_value: 1.5 });
    const out = AT.decideAssignment(fakeSearch(base, cand, summary(20, 0.5, 1.2, 10, 5), summary(20, 0.8, 1.2, 10, 7)), { baseSettings: base });
    assert.strictEqual(out.action, 'assigned');
    assert.strictEqual(out.assigned.ma_period, 75);
    assert.strictEqual(out.assigned.stop_mode, 'atr');
    assert.strictEqual(out.assigned.stop_value, 1.5);
    assert.strictEqual(out.assigned.risk_pct, undefined);
    assert.strictEqual(out.assigned.fee, undefined);
    assert.strictEqual(out.assigned.slippage, undefined);
    assert.ok(out.summary.indexOf('Assigned tuned settings:') === 0, out.summary);
    assert.ok(out.summary.indexOf('Fast average 75 bars') >= 0, out.summary);
    assert.ok(out.summary.indexOf('Stop 1.5 x ATR(14)') >= 0, out.summary);
    const rec = AT.recordForCreate(out, '2027-01-01T00:00:00Z');
    assert.strictEqual(rec.action, 'assigned');
    assert.strictEqual(rec.assigned.ma_period, 75);
    assert.strictEqual(rec.at, '2027-01-01T00:00:00Z');
  });

  await test('keep: candidate that wins tune block but not unseen block is not assigned', function () {
    const base = baseSettings();
    const cand = Object.assign({}, base, { entry_ma: 75 });
    const out = AT.decideAssignment(fakeSearch(base, cand, summary(20, 0.5, 1.2, 10, 5), summary(20, 0.4, 1.2, 10, 4), 'beat'), { baseSettings: base });
    assert.strictEqual(out.action, 'kept');
    assert.deepStrictEqual(out.assigned, {});
    assert.strictEqual(out.summary, 'Kept your settings, nothing beat them on unseen data.');
    assert.deepStrictEqual(AT.recordForCreate(out, '2027-01-01T00:00:00Z').assigned, {});
  });

  await test('keep: candidate must also hold across walk-forward unseen slices', function () {
    const base = baseSettings();
    const cand = Object.assign({}, base, { entry_ma: 75 });
    const search = fakeSearch(base, cand, summary(20, 0.5, 1.2, 10, 5), summary(20, 0.8, 1.2, 10, 7));
    search.rows[0].folds = summary(30, 0.6, 1.2, 10, 5);
    search.rows[1].folds = summary(30, 0.4, 1.2, 10, 3);
    const out = AT.decideAssignment(search, { baseSettings: base });
    assert.strictEqual(out.action, 'kept');
    assert.strictEqual(out.summary, 'Kept your settings, nothing beat them on unseen data.');
  });

  await test('assign: slope lookback is mapped and described', function () {
    const base = baseSettings();
    const cand = Object.assign({}, base, { slope_lb: 10 });
    const out = AT.decideAssignment(fakeSearch(base, cand, summary(20, 0.5, 1.2, 10, 5), summary(20, 0.8, 1.2, 10, 7)), { baseSettings: base });
    assert.strictEqual(out.action, 'assigned');
    assert.strictEqual(out.assigned.slope_lb, 10);
    assert.ok(out.summary.indexOf('Slope lookback 10 bars') >= 0, out.summary);
  });

  await test('keep: too few unseen trades is not enough to assign', function () {
    const base = baseSettings();
    const cand = Object.assign({}, base, { entry_ma: 75 });
    const out = AT.decideAssignment(fakeSearch(base, cand, summary(20, 0.5, 1.2, 10), summary(4, 9, 5, 1)), { baseSettings: base });
    assert.strictEqual(out.action, 'kept');
    assert.ok(out.summary.indexOf('Kept your settings') === 0, out.summary);
    const ins = AT.decideAssignment(Object.assign(fakeSearch(base, cand, summary(20, 0.5, 1.2, 10), summary(20, 0.9, 1.2, 10)), { verdict: { kind: 'insufficient' } }), { baseSettings: base });
    assert.strictEqual(ins.action, 'kept');
    assert.ok(ins.summary.indexOf('not enough unseen trades') >= 0, ins.summary);
  });

  await test('guard: looser risk, fee or slippage is rejected even with better unseen metrics', function () {
    const base = baseSettings();
    base.risk_pct = 0.005;
    const better = summary(20, 0.9, 1.5, 8, 7);
    const baseTest = summary(20, 0.5, 1.2, 10);
    const higherRisk = Object.assign({}, base, { entry_ma: 75, risk_pct: 0.009 });
    assert.strictEqual(AT.decideAssignment(fakeSearch(base, higherRisk, baseTest, better), { baseSettings: base }).action, 'kept');
    const lowerFee = Object.assign({}, base, { entry_ma: 75, fee: 0.0005 });
    assert.strictEqual(AT.decideAssignment(fakeSearch(base, lowerFee, baseTest, better), { baseSettings: base }).action, 'kept');
    const lowerSlip = Object.assign({}, base, { entry_ma: 75, slippage: 0.0001 });
    assert.strictEqual(AT.decideAssignment(fakeSearch(base, lowerSlip, baseTest, better), { baseSettings: base }).action, 'kept');
  });

  await test('kept settings: candidate with higher stress fee may win and only rule fields are assigned', function () {
    const base = baseSettings();
    const cand = Object.assign({}, base, { entry_ma: 75, fee: 0.008 }); // more expensive than Coinbase 0.60%
    const out = AT.decideAssignment(fakeSearch(base, cand, summary(20, 0.5, 1.2, 10, 5), summary(20, 0.8, 1.2, 10, 7)), { baseSettings: base });
    assert.strictEqual(out.action, 'assigned');
    assert.deepStrictEqual(Object.keys(out.assigned), ['ma_period']);
    assert.strictEqual(out.assigned.ma_period, 75);
  });

  await test('ORB assign wording includes ATR period and stop, and maps ORB fields', function () {
    const base = AT.buildSearchSettings({
      market: 'forex', profile: 'forex-orb', strategy: 'orb', symbols: ['EUR/USD', 'GBP/USD', 'USD/JPY'],
      timeframe: '15m', wallet: 10000, riskMode: 'pct', riskValue: 0.01, leverage: 1
    });
    assert.strictEqual(base.fee, 0);
    assert.strictEqual(base.slippage, 0.0005);
    const cand = Object.assign({}, base, { band_candle_minutes: 15, stop_mode: 'atr', stop_atr: 1.5, exit_mode: 'target_2' });
    const search = {
      rows: [
        { isBase: true, label: 'Current settings', settings: base, test: summary(20, 0.5, 1.2, 10) },
        { label: 'Candidate 1', settings: cand, test: summary(20, 0.8, 1.2, 10, 7) }
      ],
      challenger: BS.settingsKey(cand, true),
      verdict: { kind: 'beat' }
    };
    const out = AT.decideAssignment(search, { baseSettings: base, isOrb: true });
    assert.strictEqual(out.action, 'assigned');
    assert.strictEqual(out.assigned.band_candle_minutes, 15);
    assert.strictEqual(out.assigned.stop_mode, 'atr');
    assert.strictEqual(out.assigned.stop_atr, 1.5);
    assert.strictEqual(out.assigned.exit_mode, 'target_2');
    assert.ok(out.summary.indexOf('ATR period 14') >= 0, out.summary);
    assert.ok(out.summary.indexOf('Stop 1.5 x ATR') >= 0, out.summary);
  });

  await test('missing data: no history series skips the search with a plain line', function () {
    const index = { series: { 'btc-4h': { symbol: 'BTC/USD', tf: '4h', market: 'crypto', file: 'btc-4h.json', start_ts: 100, end_ts: 200 } } };
    const sel = AT.seriesIdsFor(index, { symbols: ['SOL/USD'], timeframe: '15m', market: 'crypto' });
    assert.strictEqual(sel.ok, false);
    assert.deepStrictEqual(sel.missing, ['SOL/USD']);
    const out = AT.noHistoryOutcome(sel.missing, '15m');
    assert.strictEqual(out.action, 'skipped');
    assert.ok(out.summary.indexOf('No history file for SOL/USD on 15m') >= 0, out.summary);
    assert.ok(out.summary.indexOf('skipped') >= 0, out.summary);
    assert.deepStrictEqual(out.assigned, {});
    const ok = AT.seriesIdsFor(index, { symbols: ['BTC/USD'], timeframe: '4h', market: 'crypto' });
    assert.deepStrictEqual(ok, { ok: true, ids: ['btc-4h'], startTs: 100, endTs: 200 });
  });

  await test('search error and timeout fall back to owner values without rejecting', async function () {
    const syn = await AT.runWithTimeout(function () { throw new Error('boom'); }, 50);
    assert.strictEqual(syn.action, 'failed');
    assert.ok(syn.summary.indexOf('The search did not finish') === 0, syn.summary);
    assert.ok(syn.summary.indexOf('boom') >= 0, syn.summary);
    assert.ok(syn.summary.indexOf('your values were used') >= 0, syn.summary);
    const timed = await AT.runWithTimeout(function () { return new Promise(function () {}); }, 20);
    assert.strictEqual(timed.action, 'failed');
    assert.ok(timed.summary.indexOf('did not finish (timed out)') >= 0, timed.summary);
  });

  await test('edit path: kept search preserves old auto-assigned overrides; new win merges them', function () {
    const existing = AT.recordForCreate({
      action: 'assigned', summary: 'Assigned tuned settings: Fast average 80 bars',
      assigned: { ma_period: 80 }, verdict: 'beat'
    }, '2026-12-31T00:00:00Z');
    const kept = AT.recordForEdit(existing, AT.keptOutcome(), '2027-01-01T00:00:00Z');
    assert.strictEqual(kept.action, 'kept');
    assert.strictEqual(kept.assigned.ma_period, 80);
    assert.strictEqual(kept.summary, 'Kept your settings, nothing beat them on unseen data.');
    const skipped = AT.recordForEdit(existing, AT.noHistoryOutcome('SOL/USD', '15m'), '2027-01-01T00:00:00Z');
    assert.strictEqual(skipped.action, 'skipped');
    assert.strictEqual(skipped.assigned.ma_period, 80);
    const failed = AT.recordForEdit(existing, AT.failedOutcome('timed out'), '2027-01-01T00:00:00Z');
    assert.strictEqual(failed.action, 'failed');
    assert.strictEqual(failed.assigned.ma_period, 80);
    const merged = AT.recordForEdit(existing, {
      action: 'assigned', summary: 'Assigned tuned settings: Entry lookback 40 bars',
      assigned: { breakout: 40 }, verdict: 'beat'
    }, '2027-01-01T00:00:00Z');
    assert.strictEqual(merged.assigned.ma_period, 80);
    assert.strictEqual(merged.assigned.breakout, 40);
  });

  await test('edit path: baseline uses current effective profile plus new owner risk/cost', function () {
    const bot = {
      market: 'crypto', profile: 'crypto', strategy: 'trend', symbols: ['BTC/USD'], timeframe: '4h',
      auto_tune: { assigned: { ma_period: 80, stop_value: 1.5 } },
      settings: { ma_period: 80, exit_ma: 100, breakout: 55, stop_mode: 'atr', stop_value: 1.5,
        atr_period: 14, slope_lb: 5, risk_mode: 'pct', risk_value: 0.01 }
    };
    const ps = AT.profileSettingsForBot(bot);
    assert.strictEqual(ps.ma_period, 80);
    assert.strictEqual(ps.stop_value, 1.5);
    const base = AT.buildSearchSettings({
      market: 'crypto', profile: 'crypto', strategy: 'trend', symbols: ['BTC/USD'], timeframe: '4h',
      profileSettings: ps, wallet: 10000, riskMode: 'pct', riskValue: 0.005, slippageMode: 'measured'
    });
    assert.strictEqual(base.entry_ma, 80);
    assert.strictEqual(base.stop_value, 1.5);
    assert.strictEqual(base.risk_pct, 0.005);
    assert.ok(Math.abs(base.slippage - 0.00003) < 1e-12, String(base.slippage)); // BTC measured 0.30 bps
    assert.strictEqual(base.fee, 0.006); // Coinbase Exchange taker rate for crypto backtest candles
  });

  await test('build baseline mirrors series-venue fees and measured slippage', function () {
    const btc = baseSettings();
    assert.strictEqual(btc.fee, 0.006); // crypto search uses the Coinbase Exchange series fee
    assert.strictEqual(btc.slippage, 0.000155);
    assert.strictEqual(btc.entry_ma, 100);
    assert.strictEqual(btc.breakout, 55);
    assert.strictEqual(btc.stop_value, 3);
    const xrpMeasured = AT.buildSearchSettings({
      market: 'crypto', profile: 'crypto', strategy: 'trend', symbols: ['XRP/USD'], timeframe: '15m',
      wallet: 5000, riskMode: 'usd', riskValue: 250, slippageMode: 'measured'
    });
    assert.strictEqual(xrpMeasured.risk_pct, 0.01); // capped at search max
    assert.strictEqual(xrpMeasured.slippage, 0.000155);
    assert.strictEqual(xrpMeasured.starting_balance, 5000);
    const stock = AT.buildSearchSettings({
      market: 'stock', profile: 'stock', strategy: 'trend', symbols: ['NVDA'], timeframe: '1d',
      wallet: 10000, riskMode: 'pct', riskValue: 0.01, slippageMode: 'measured'
    });
    assert.strictEqual(stock.entry_ma, 50);
    assert.strictEqual(stock.breakout, 20);
    assert.strictEqual(stock.fee, 0.001); // no venue line for Yahoo candles -> 0.10% default
    assert.strictEqual(stock.slippage, 0.000155); // no measured line -> conservative default
  });

  await test('search failure wrapper leaves owner values and does not throw', async function () {
    const res = await AT.runWithTimeout(function () { return AT.runSearchAndDecide({ series: [], baseSettings: {}, startTs: 1, endTs: 2 }); }, 100);
    assert.ok(res.action === 'failed' || res.action === 'kept', res.action);
    if (res.action === 'failed') assert.ok(res.summary.indexOf('did not finish') >= 0, res.summary);
  });

  console.log('# auto-tune tests finished, failures: ' + (process.exitCode ? 'yes' : 'none'));
}

main().catch(function (err) {
  console.error(err && err.stack ? err.stack : err);
  process.exitCode = 1;
});
