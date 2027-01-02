#!/usr/bin/env node
/* Strategy Finder server-side search job.
 *
 * Runs where there is time to finish (GitHub Actions), never in the phone
 * browser. It reuses the existing backtest search and engine, tests every rule
 * family that fits the asset, and writes one result JSON for the page.
 *
 * Families: trend-breakout, trend-volume-gated, daytrade (crypto 15m where a
 * 4h filter can be built) and ORB (forex 15m pairs).
 *
 * READ ONLY: no bot state, no bot settings, no orders. Paper only.
 */
'use strict';

const fs = require('fs');
const path = require('path');
const BT = require('../docs/backtest-engine.js');
const BTSearch = require('../docs/backtest-search.js');
const Finder = require('../docs/strategy-finder.js');
const core = require('../research/core.js');

const ROOT = path.join(__dirname, '..');
const DATA_DIR = path.join(ROOT, 'docs', 'data', 'backtest');
const OUT_DIR = path.join(ROOT, 'docs', 'data', 'finder');
const RESULTS_DIR = path.join(OUT_DIR, 'results');
const PROGRESS_DIR = path.join(OUT_DIR, 'progress');
const INDEX_PATH = path.join(OUT_DIR, 'index.json');

function arg(name, fallback) {
  const i = process.argv.indexOf('--' + name);
  if (i >= 0 && i + 1 < process.argv.length) { return process.argv[i + 1]; }
  return fallback;
}
function iso(ts) { return new Date(ts * 1000).toISOString().slice(0, 10); }
function isoNow() { return new Date().toISOString().replace(/\.\d+Z$/, 'Z'); }
function num(v, d) { const n = Number(v); return isFinite(n) ? n : d; }
function round(v, d) { const p = Math.pow(10, d == null ? 2 : d); return Math.round(Number(v) * p) / p; }
function pct(v) { return (Number(v) * 100).toFixed(2).replace(/0+$/, '').replace(/\.$/, '') + '%'; }

const FEE_BY_VENUE = { coinbase: 0.0060, kraken: 0.0080, binance: 0.0010, bybit: 0.0010, yahoo: 0.0010 };
const MAKER_BY_VENUE = { coinbase: 0.0040, kraken: 0.0040, binance: 0.0010, bybit: 0.0010, yahoo: 0.0010 };
const DEFAULT_SLIPPAGE = 0.000155;
const ORB_SLIPPAGE = 0.0005;

function fail(msg) { console.error(msg); process.exit(1); }

const seriesId = arg('series');
const funds = Math.max(10, num(arg('funds', 10000), 10000));
const level = Finder.levelId(arg('level', 'balanced'));
const requestId = String(arg('request-id', '') || '').replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 60) ||
  ('req-' + Date.now());
if (!seriesId) { fail('missing --series'); }

const index = JSON.parse(fs.readFileSync(path.join(DATA_DIR, 'index.json'), 'utf8'));
const meta = index.series && index.series[seriesId];
if (!meta) { fail('unknown series: ' + seriesId); }
const inst = (index.instruments || []).filter(function (x) { return (x.series || []).indexOf(seriesId) >= 0; })[0] || null;
const market = meta.market;
const tf = meta.tf;
const symbol = meta.symbol || meta.label;
const venueKey = String(meta.venue_key || '').toLowerCase();
const fee = FEE_BY_VENUE[venueKey] != null ? FEE_BY_VENUE[venueKey]
  : (inst && inst.costs && inst.costs.fee != null ? Number(inst.costs.fee) : 0.001);
const makerFee = MAKER_BY_VENUE[venueKey] != null ? MAKER_BY_VENUE[venueKey]
  : (inst && inst.costs && inst.costs.maker_fee != null ? Number(inst.costs.maker_fee) : fee);
const slippage = (inst && inst.costs && inst.costs.slippage != null) ? Number(inst.costs.slippage) : DEFAULT_SLIPPAGE;
const feeLabel = meta.fee_label || (inst && inst.fee_label) || (pct(fee) + ' per fill');
const feeSource = meta.fee_source || (inst && inst.fee_source) || 'venue fee for these prices';
const assetLabel = (meta.label || symbol) + ' \u00b7 ' + tf;

function cacheKey() {
  return String(seriesId).replace(/[^a-z0-9-]/gi, '-') + '__' + Math.round(funds) + '__' + level;
}
const key = cacheKey();
const outPath = arg('out', path.join(RESULTS_DIR, key + '.json'));
const progressPath = arg('progress', path.join(PROGRESS_DIR, key + '.json'));

const progress = {
  status: 'running', stage: 'Starting', family: null,
  tried: 0, budget: 0, message: 'Running, about 2 minutes',
  request_id: requestId, cache_key: key, started_at: isoNow(), updated_at: isoNow()
};
fs.mkdirSync(path.dirname(progressPath), { recursive: true });
function writeProgress(patch) {
  Object.assign(progress, patch || {});
  progress.updated_at = isoNow();
  try { fs.writeFileSync(progressPath, JSON.stringify(progress, null, 2)); } catch (e) { /* progress is best effort */ }
}
writeProgress();

function loadSeries(id) {
  const m = index.series[id];
  if (!m) { throw new Error('series missing: ' + id); }
  const doc = JSON.parse(fs.readFileSync(path.join(DATA_DIR, m.file), 'utf8'));
  const s = BT.decodeSeries(doc);
  s.key = m.symbol || m.label || s.key;
  s.label = m.label || s.label || s.key;
  s.symbol = m.symbol || s.symbol || s.key;
  s.meta = m;
  if (m.spread_pips != null && m.spread_pips !== '') { s.spread_pips = Number(m.spread_pips); }
  if (m.pair) { s.pair = m.pair; }
  return s;
}

const series = loadSeries(seriesId);
const bars = series.bars || [];
if (bars.length < 20) { fail('not enough candles for ' + seriesId); }
const seriesStartTs = bars[0].t;
const seriesEndTs = bars[bars.length - 1].t;
const splitSource = {
  dev_start: index.splits.dev_start, dev_end: index.splits.dev_end,
  holdout_start: index.splits.holdout_start, holdout_end: index.splits.holdout_end
};
const blocks = Finder.researchBlocks(splitSource, seriesStartTs, seriesEndTs, Finder.UNSEEN_SLICES);
const searches = [];
const allCandidates = [];
const families = [];
const levelInfo = Finder.aggressiveness(level, { leverage_max: 5 });

function baseTrendSettings(family) {
  const d = (inst && inst.default_settings) || {};
  const marketDefaults = market === 'crypto'
    ? { entry_ma: 100, exit_ma: 100, breakout: 55, stop_value: 3.0, stop_mode: 'atr' }
    : { entry_ma: 50, exit_ma: 50, breakout: 20, stop_value: market === 'forex' ? 2.5 : 3.0, stop_mode: 'atr' };
  const out = {
    entry_ma: num(d.entry_ma, marketDefaults.entry_ma),
    exit_ma: num(d.exit_ma, marketDefaults.exit_ma),
    breakout: num(d.breakout, marketDefaults.breakout),
    entry_type: d.entry_type || 'breakout',
    slope_lb: num(d.slope_lb, 5),
    atr_period: num(d.atr_period, 14),
    stop_mode: (d.stop_mode === 'atr' || d.stop_mode === 'pct') ? d.stop_mode : marketDefaults.stop_mode,
    stop_value: ((d.stop_mode === 'atr' || d.stop_mode === 'pct') && d.stop_value != null) ? num(d.stop_value, marketDefaults.stop_value) : marketDefaults.stop_value,
    take_profit_r: num(d.take_profit_r, 0),
    volume_gate: family === 'trend-volume-gated',
    volume_lookback: num(d.volume_lookback, 20),
    volume_factor: num(d.volume_factor, 1.0),
    volume_direction: !!d.volume_direction,
    allow_shorts: false,
    risk_pct: 0.01,
    fee: fee,
    slippage: slippage,
    starting_balance: funds
  };
  if (family === 'trend-volume-gated') { out.volume_gate = true; }
  return BT.normaliseParams(out);
}

function baseOrbSettings() {
  return BT.normaliseOrbParams(Object.assign({}, BT.ORB_DEFAULT_PARAMS, {
    band_candle_minutes: 60, band_candles: 2, stop_mode: 'band', stop_atr: 1.5,
    atr_period: 14, exit_mode: 'day_close', max_band_atr: 6.0,
    risk_pct: 0.01, slippage: ORB_SLIPPAGE, starting_balance: funds,
    leverage: 1, leverage_max: 1, fee: 0
  }));
}

function buyHoldTrend(startTs, endTs) {
  const inRange = bars.filter(function (b) { return b.t >= startTs && b.t <= endTs; });
  if (!inRange.length) { return null; }
  return (inRange[inRange.length - 1].c / inRange[0].c - 1) * 100;
}

function trendMetrics(settings, startTs, endTs) {
  const res = BT.simulate([series], settings, startTs, endTs);
  const m = BTSearch.summariseResult(res);
  if (m.buy_hold_pct == null) { m.buy_hold_pct = buyHoldTrend(startTs, endTs); }
  return m;
}
function orbMetrics(settings, startTs, endTs) {
  const res = BT.simulateOrb([series], settings, startTs, endTs);
  const m = BTSearch.summariseResult(res);
  if (m.buy_hold_pct == null) { m.buy_hold_pct = buyHoldTrend(startTs, endTs); }
  return m;
}

function dayBars4() {
  // Prefer a matching 4h page file for the same coin when it exists.
  const hourId = String(seriesId).replace(/-15m$/, '-4h');
  if (index.series[hourId] && hourId !== seriesId) {
    try { return loadSeries(hourId).bars; } catch (e) { /* fall through */ }
  }
  const by = {};
  for (const b of bars) {
    const t = Math.floor(b.t / 14400) * 14400;
    let x = by[t];
    if (!x) { x = { t: t, o: b.o, h: b.h, l: b.l, c: b.c, n: 0 }; by[t] = x; }
    if (b.h > x.h) { x.h = b.h; }
    if (b.l < x.l) { x.l = b.l; }
    x.c = b.c; x.n++;
  }
  return Object.keys(by).map(function (k) { return by[k]; }).filter(function (x) { return x.n === 16; })
    .sort(function (a, b) { return a.t - b.t; });
}

function dayMetrics(params, bars4, startTs, endTs) {
  const res = core.simulateDay(params, bars, bars4, startTs, endTs, {
    pair: symbol, leverage: 1.0, leverageMax: 1.0, riskMode: 'pct', riskValue: 0.01,
    startingBalance: funds, takerFee: fee, makerFee: makerFee, slippage: slippage, track: true
  });
  const trades = res.trade_log || [];
  const mapped = {
    stats: {
      trades: res.trades, wins: res.wins, losses: res.losses,
      win_rate_pct: res.win_rate_pct, total_return_pct: res.return_pct,
      max_drawdown_pct: res.max_drawdown_pct, profit_factor: res.profit_factor,
      fees_paid: res.fees_paid, buy_hold_pct: buyHoldTrend(startTs, endTs),
      final_equity: res.final_equity
    },
    trades: trades
  };
  return BTSearch.summariseResult(mapped);
}

function evaluateBlocks(strategyId, settings, evalFn) {
  const tune = evalFn(settings, blocks.tune.start, blocks.tune.end);
  const prove = evalFn(settings, blocks.prove.start, blocks.prove.end);
  const unseenSlices = blocks.unseen_slices.map(function (s) {
    return { name: s.name, start: s.start, end: s.end, metrics: evalFn(settings, s.start, s.end) };
  });
  const holdout = evalFn(settings, blocks.holdout.start, blocks.holdout.end);
  const cand = {
    strategy_id: strategyId, settings: settings,
    blocks: {
      tune: tune, prove: prove,
      unseen_slices: unseenSlices.map(function (x) { return { name: x.name, metrics: x.metrics }; }),
      holdout: holdout
    }
  };
  const gate = Finder.evaluateCandidate(cand);
  return {
    slices: [
      { name: 'Tune ' + iso(blocks.tune.start) + ' to ' + iso(blocks.tune.end), metrics: tune,
        start: blocks.tune.start, end: blocks.tune.end },
      { name: 'Prove ' + iso(blocks.prove.start) + ' to ' + iso(blocks.prove.end), metrics: prove,
        start: blocks.prove.start, end: blocks.prove.end }
    ].concat(unseenSlices).concat([
      { name: 'Holdout ' + iso(blocks.holdout.start) + ' to ' + iso(blocks.holdout.end), metrics: holdout,
        start: blocks.holdout.start, end: blocks.holdout.end }
    ]),
    holdout: holdout,
    gate: gate
  };
}

function registerCandidate(strategyId, strategyName, settings, evald, familyId, extra) {
  const holdout = evald.holdout;
  const exact = Finder.exactSettings(strategyId, settings, strategyId === 'orb', BTSearch);
  const slot = {
    strategy_id: strategyId, strategy_name: strategyName, family: familyId,
    timeframe: tf, settings: settings,
    exact_settings: exact,
    exact_text: exact.map(function (x) { return x.label + ': ' + x.value; }).join('; '),
    unseen_return_pct: round(holdout.total_return_pct, 4),
    win_rate_pct: holdout.win_rate_pct == null ? null : round(holdout.win_rate_pct, 2),
    profit_factor: holdout.profit_factor == null ? null : round(holdout.profit_factor, 4),
    max_drawdown_pct: round(holdout.max_drawdown_pct, 3),
    trades: holdout.trades,
    buy_hold_pct: holdout.buy_hold_pct == null ? null : round(holdout.buy_hold_pct, 4),
    median_trade_pct: round(holdout.median_trade_pct, 4),
    fees_paid: round(holdout.fees_paid, 2),
    slices: evald.slices,
    gate: evald.gate,
    passed: !!evald.gate.passed,
    failed_slice: evald.gate.failed_slice,
    reason: evald.gate.reason,
    passed_slices: evald.slices.filter(function (s) { return Finder.passesSlice(s.metrics); }).length,
    total_slices: evald.slices.length,
    aggressiveness: levelInfo,
    level: levelInfo.level, level_label: levelInfo.label,
    risk_pct: levelInfo.risk_pct, risk_pct_100: levelInfo.risk_pct_100,
    leverage: levelInfo.leverage, leverage_max: levelInfo.leverage_max,
    drawdown_pause_pct: levelInfo.drawdown_pause_pct,
    risk_summary: levelInfo.summary
  };
  if (extra) { Object.keys(extra).forEach(function (k) { slot[k] = extra[k]; }); }
  allCandidates.push(slot);
  return slot;
}

function progressForFamily(tried, budget, family, name) {
  const pctDone = budget > 0 ? Math.round(Math.min(100, tried / budget * 100)) : 0;
  writeProgress({
    stage: 'Searching settings', family: family,
    tried: tried, budget: budget,
    message: 'Searching settings ' + tried + ' of ' + budget + ' (' + name + ', ' + pctDone + '%)'
  });
}

/* ---------------- trend families ---------------- */
function runTrendFamily(family, strategyId, name, budget) {
  const hasVolume = bars.every(function (b) { return isFinite(Number(b.v)) && Number(b.v) > 0; });
  if (family === 'trend-volume-gated' && !hasVolume) {
    families.push({ id: family, name: name, status: 'skipped', tried: 0, budget: budget,
      note: 'Skipped: this series has no usable volume data, and volume is never guessed.' });
    return;
  }
  families.push({ id: family, name: name, status: 'running', tried: 0, budget: budget, note: '' });
  writeProgress({ family: family, tried: 0, budget: budget,
    message: 'Running, about 2 minutes. ' + name + ': searching 0 of ' + budget + ' settings' });
  const base = baseTrendSettings(family);
  const searchStart = blocks.tune.start;
  const searchEnd = blocks.prove.end;
  const res = BTSearch.runSearch({
    series: [series], baseSettings: base, strategyId: strategyId,
    startTs: searchStart, endTs: searchEnd, maxCandidates: budget,
    timeLimitMs: 0, slices: 3, validateTop: 8
  });
  const fam = families[families.length - 1];
  fam.status = 'done';
  fam.tried = res.tried;
  fam.budget = res.cap;
  fam.searched_on = iso(searchStart) + ' to ' + iso(searchEnd);
  fam.internal_split = res.split ? { train: res.split.train, test: res.split.test } : null;
  searches.push({ family: family, tried: res.tried, budget: res.cap, fields: res.fields || [],
    searched_on: fam.searched_on });
  const seen = {};
  const rows = (res.rows || []).map(function (r) { return { settings: r.settings, label: r.label, isBase: r.isBase }; });
  if (res.challenger && res.challenger.settings) { rows.push({ settings: res.challenger.settings, label: res.challenger.label }); }
  let count = 0;
  rows.forEach(function (r) {
    if (!r.settings) { return; }
    const k = JSON.stringify(r.settings);
    if (seen[k]) { return; }
    seen[k] = true;
    count++;
    const evald = evaluateBlocks(strategyId, r.settings, function (s, a, b) { return trendMetrics(s, a, b); });
    registerCandidate(strategyId, name, r.settings, evald, family, {
      candidate_label: r.isBase ? 'Default settings' : (r.label || 'Searched settings')
    });
    progressForFamily(Math.min(res.cap, res.tried), res.cap, family, name);
  });
  fam.checked_on_unseen = count;
}

/* ---------------- daytrade family ---------------- */
function runDayFamily(budget) {
  const name = 'Day trade (15m entries, 4h filter)';
  const dayCompat = market === 'crypto' && tf === '15m';
  if (!dayCompat) {
    families.push({ id: 'daytrade', name: name, status: 'skipped', tried: 0, budget: budget,
      note: 'Skipped: day trading needs crypto 15m candles.' });
    return;
  }
  const bars4 = dayBars4();
  if (bars4.length < 130 || bars.length < 500) {
    families.push({ id: 'daytrade', name: name, status: 'skipped', tried: 0, budget: budget,
      note: 'Skipped: not enough 15m and 4h history for the 100-bar 4h filter.' });
    return;
  }
  families.push({ id: 'daytrade', name: name, status: 'running', tried: 0, budget: budget, note: '' });
  const base = {
    filter_ma: 100, filter_slope_lb: 5, breakout: 20, pullback: 3,
    stop_atr: 1.5, atr_period: 14, confirm_candles: 0, exit_mode: 'filter_flip', fee_mode: 'taker'
  };
  const exits = ['filter_flip', 'target_1.5', 'target_2', 'target_3', 'trail_4h', 'time_8', 'time_16', 'time_32'];
  const entries = [{ id: 'current', confirm: 0 }, { id: 'confirm2', confirm: 2 }];
  const feeModes = ['taker', 'maker'];
  const variants = [];
  exits.forEach(function (ex) {
    entries.forEach(function (en) {
      feeModes.forEach(function (fm) {
        variants.push(Object.assign({}, base, {
          exit_mode: ex, confirm_candles: en.confirm, entry_rule: en.id, fee_mode: fm
        }));
      });
    });
  });
  const cap = Math.min(budget, variants.length);
  // Rank variants on tune + prove only. The holdout is never used to choose.
  const scored = variants.map(function (v) {
    const tune = dayMetrics(v, bars4, blocks.tune.start, blocks.tune.end);
    const prove = dayMetrics(v, bars4, blocks.prove.start, blocks.prove.end);
    const passCount = [tune, prove].filter(function (m) { return Finder.passesSlice(m); }).length;
    const score = passCount * 1000 + Math.min(tune.total_return_pct, prove.total_return_pct) +
      Math.max(tune.total_return_pct, prove.total_return_pct) * 0.05;
    return { v: v, score: score };
  }).sort(function (a, b) { return b.score - a.score; });
  progressForFamily(Math.min(cap, 8), cap, 'daytrade', name);
  const top = scored.slice(0, Math.min(8, cap));
  const fam = families[families.length - 1];
  fam.status = 'done';
  fam.tried = cap;
  fam.budget = cap;
  fam.searched_on = iso(blocks.tune.start) + ' to ' + iso(blocks.prove.end);
  searches.push({ family: 'daytrade', tried: cap, budget: cap, fields: ['exit_mode', 'entry_rule', 'fee_mode'],
    searched_on: fam.searched_on });
  let count = 0;
  top.forEach(function (item) {
    count++;
    const evald = evaluateBlocks('daytrade', item.v, function (s, a, b) { return dayMetrics(s, bars4, a, b); });
    registerCandidate('daytrade', name, item.v, evald, 'daytrade', { candidate_label: item.v.entry_rule + ' / ' + item.v.exit_mode });
    progressForFamily(count + 8, cap + 8, 'daytrade', name);
  });
  fam.checked_on_unseen = count;
}

/* ---------------- ORB family ---------------- */
function runOrbFamily(budget) {
  const name = 'Forex ORB (22:00 UTC open)';
  const orbSymbols = ['EUR/USD', 'GBP/USD', 'USD/JPY'];
  if (!(market === 'forex' && tf === '15m' && orbSymbols.indexOf(symbol) >= 0)) {
    families.push({ id: 'orb', name: name, status: 'skipped', tried: 0, budget: budget,
      note: 'Skipped: ORB runs on forex 15m pairs (EUR/USD, GBP/USD, USD/JPY).' });
    return;
  }
  if (series.spread_pips == null || !isFinite(Number(series.spread_pips))) {
    families.push({ id: 'orb', name: name, status: 'skipped', tried: 0, budget: budget,
      note: 'Skipped: this forex series has no spread estimate.' });
    return;
  }
  families.push({ id: 'orb', name: name, status: 'running', tried: 0, budget: budget, note: '' });
  const base = baseOrbSettings();
  const res = BTSearch.runSearch({
    series: [series], baseSettings: base, isOrb: true,
    startTs: blocks.tune.start, endTs: blocks.prove.end,
    maxCandidates: budget, timeLimitMs: 0, slices: 3, validateTop: 8
  });
  const fam = families[families.length - 1];
  fam.status = 'done';
  fam.tried = res.tried;
  fam.budget = res.cap;
  fam.searched_on = iso(blocks.tune.start) + ' to ' + iso(blocks.prove.end);
  searches.push({ family: 'orb', tried: res.tried, budget: res.cap, fields: res.fields || [],
    searched_on: fam.searched_on });
  const seen = {};
  const rows = (res.rows || []).map(function (r) { return { settings: r.settings, label: r.label, isBase: r.isBase }; });
  if (res.challenger && res.challenger.settings) { rows.push({ settings: res.challenger.settings, label: res.challenger.label }); }
  let count = 0;
  rows.forEach(function (r) {
    if (!r.settings) { return; }
    const k = JSON.stringify(r.settings);
    if (seen[k]) { return; }
    seen[k] = true;
    count++;
    const evald = evaluateBlocks('orb', r.settings, function (s, a, b) { return orbMetrics(s, a, b); });
    registerCandidate('orb', name, r.settings, evald, 'orb', {
      candidate_label: r.isBase ? 'Default settings' : (r.label || 'Searched settings')
    });
    progressForFamily(Math.min(res.cap, res.tried), res.cap, 'orb', name);
  });
  fam.checked_on_unseen = count;
}

/* ---------------- run every family ---------------- */
const budgetFor = tf === '15m' ? 64 : (tf === '1h' ? 96 : 144);
try {
  writeProgress({ stage: 'Planning families', message: 'Running, about 2 minutes. Checking which rules fit this asset.' });
  runTrendFamily('trend-breakout', 'trend-breakout', 'Trend breakout', budgetFor);
  runTrendFamily('trend-volume-gated', 'trend-volume-gated', 'Trend breakout with volume gate', budgetFor);
  runDayFamily(32);
  runOrbFamily(budgetFor);
} catch (err) {
  writeProgress({ status: 'error', stage: 'Failed', message: String(err && err.message ? err.message : err) });
  throw err;
}

const winners = Finder.selectWinners(allCandidates).map(function (c) {
  return Object.assign({}, c, { passed: true });
});
const failed = allCandidates.filter(function (c) { return !c.passed; }).sort(function (a, b) {
  if (b.passed_slices !== a.passed_slices) { return b.passed_slices - a.passed_slices; }
  return Number(b.unseen_return_pct || 0) - Number(a.unseen_return_pct || 0);
});
const failedBest = failed.slice(0, 3).map(function (c) {
  return {
    strategy_id: c.strategy_id, strategy_name: c.strategy_name, timeframe: c.timeframe,
    settings: c.settings, exact_settings: c.exact_settings, exact_text: c.exact_text,
    failed_slice: c.failed_slice, reason: c.reason,
    unseen_return_pct: c.unseen_return_pct, win_rate_pct: c.win_rate_pct,
    profit_factor: c.profit_factor, max_drawdown_pct: c.max_drawdown_pct,
    trades: c.trades, buy_hold_pct: c.buy_hold_pct,
    passed_slices: c.passed_slices, total_slices: c.total_slices,
    slices: c.slices, gate: c.gate
  };
});

const result = {
  format: 'strategy-finder-1',
  generated_at: isoNow(),
  paper_only: true,
  cache_key: key,
  request_id: requestId,
  request: {
    series_id: seriesId, asset: assetLabel, symbol: symbol, market: market, timeframe: tf,
    funds: funds, level: level, level_label: levelInfo.label
  },
  series: {
    id: seriesId, label: meta.label, symbol: symbol, market: market, timeframe: tf,
    start_utc: meta.start_utc, end_utc: meta.end_utc, venue: meta.venue,
    bars: bars.length
  },
  fees: {
    fee: fee, fee_pct: fee * 100, maker_fee: makerFee, maker_fee_pct: makerFee * 100,
    slippage: slippage, slippage_pct: slippage * 100,
    fee_label: feeLabel, fee_source: feeSource,
    note: feeLabel + ', ' + pct(slippage) + ' slippage per fill; next-open fills where the engine fills at the next open.'
  },
  dates: {
    tune: blocks.dates.tune, prove: blocks.dates.prove, unseen: blocks.dates.unseen,
    split_mode: blocks.mode,
    tune_start: blocks.tune.start, tune_end: blocks.tune.end,
    prove_start: blocks.prove.start, prove_end: blocks.prove.end,
    holdout_start: blocks.holdout.start, holdout_end: blocks.holdout.end,
    unseen_slices: blocks.unseen_slices.map(function (s) {
      return { name: s.name, start: s.start, end: s.end, start_date: iso(s.start), end_date: iso(s.end) };
    })
  },
  title: 'Winning strategies for ' + assetLabel + ' with $' + Number(funds).toLocaleString('en-US'),
  winners: winners,
  failed_best: failedBest,
  candidates_checked: allCandidates.length,
  families: families,
  searches: searches,
  aggressiveness: levelInfo,
  disclaimer: 'Past results do not promise future profit. Paper only.',
  note: 'Only a strategy that passes every tune, prove, unseen slice and holdout test is a winner. ' +
    'The pass test is the same at Conservative, Balanced and Aggressive. The level sets money risk, leverage cap and drawdown pause only.'
};

fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, JSON.stringify(result, null, 2));

// Keep a small cache index so the page can see finished keys quickly.
if (arg('update-index', '1') !== '0') {
  let cacheIndex = { format: 'strategy-finder-index-1', updated_at: isoNow(), results: {} };
  try { cacheIndex = JSON.parse(fs.readFileSync(INDEX_PATH, 'utf8')); } catch (e) { /* new index */ }
  cacheIndex.format = 'strategy-finder-index-1';
  cacheIndex.updated_at = isoNow();
  cacheIndex.results = cacheIndex.results || {};
  cacheIndex.results[key] = {
    file: 'results/' + key + '.json', series_id: seriesId, asset: assetLabel,
    funds: funds, level: level, winners: winners.length, generated_at: result.generated_at
  };
  fs.mkdirSync(OUT_DIR, { recursive: true });
  fs.writeFileSync(INDEX_PATH, JSON.stringify(cacheIndex, null, 2));
}

writeProgress({
  status: 'done', stage: 'Finished', tried: progress.budget || progress.tried, budget: progress.budget || progress.tried,
  message: winners.length
    ? ('Done. ' + winners.length + ' winning strateg' + (winners.length === 1 ? 'y' : 'ies') + ' found.')
    : 'Done. No strategy passed on unseen data for this asset: ' + assetLabel + '.',
  winners: winners.length, result_file: 'results/' + key + '.json'
});
console.log('strategy finder done: ' + key + ' winners=' + winners.length + ' checked=' + allCandidates.length);
