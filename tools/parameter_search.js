/* Wide parameter search for the trend rule on the cached crypto series.
 *
 * READ ONLY research tool. Uses the same browser search code as the Backtest
 * page ("Find best settings"): docs/backtest-search.js and
 * docs/backtest-engine.js, with the same page data and the same fixed costs
 * and verdict rules. Each series uses its page default settings as the fixed
 * baseline (venue taker fee, measured page slippage, 1% risk, $10,000 start).
 *
 * Usage:
 *   node tools/parameter_search.js [--only btc-15m,eth-1h] [--force]
 *                                  [--out data/parameter_search_20270101.json]
 *
 * Results are saved after every series so a chunked run can resume. No live
 * bot, registry or paper state is changed.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const BT = require(path.join(__dirname, '..', 'docs', 'backtest-engine.js'));
const BS = require(path.join(__dirname, '..', 'docs', 'backtest-search.js'));

const ROOT = path.join(__dirname, '..');
const DATA_DIR = path.join(ROOT, 'docs', 'data', 'backtest');
const OUT_DEFAULT = path.join(ROOT, 'data', 'parameter_search_20270101.json');
const TARGETS = [
  'btc-15m', 'btc-1h', 'btc-4h', 'btc-1d',
  'eth-15m', 'eth-1h', 'eth-4h', 'eth-1d',
  'xrp-15m', 'xrp-1h', 'xrp-4h', 'xrp-1d',
  'sol-15m'
];

function arg(name, fallback) {
  const i = process.argv.indexOf(name);
  return i >= 0 && i + 1 < process.argv.length ? process.argv[i + 1] : fallback;
}
const onlyArg = arg('--only', '');
const only = onlyArg ? onlyArg.split(',').map((s) => s.trim()).filter(Boolean) : null;
const force = process.argv.indexOf('--force') >= 0;
const outPath = path.resolve(ROOT, arg('--out', OUT_DEFAULT));

function compactRow(r) {
  return {
    label: r.label, key: r.key, isBase: !!r.isBase, use: !!r.use, status: r.status || '',
    changesText: r.changesText || '', settings: r.settings,
    train: r.train || null, folds: r.folds || null, slices: r.slices || null, test: r.test || null
  };
}

const index = JSON.parse(fs.readFileSync(path.join(DATA_DIR, 'index.json'), 'utf8'));
let out = { format: 'parameter-search-1', generated_at: new Date().toISOString(), partial: true, series: {} };
if (fs.existsSync(outPath)) {
  try { out = JSON.parse(fs.readFileSync(outPath, 'utf8')); } catch (err) { /* start fresh */ }
}
out.format = 'parameter-search-1';
out.generated_at = new Date().toISOString();
out.partial = true;
out.series = out.series || {};
out.tool = 'tools/parameter_search.js (docs/backtest-search.js + docs/backtest-engine.js)';
out.budget = {
  maxCandidates: BS.MAX_CANDIDATES, minTuneBudget: BS.MIN_TUNE_BUDGET,
  tuneBarBudget: BS.TUNE_BAR_BUDGET, validateTop: BS.VALIDATE_TOP,
  walkSlices: BS.WALK_SLICES, seed: BS.SEED
};
out.fixed = 'risk_pct, fee per venue, measured slippage and starting balance come from the page default_settings for each instrument and never vary';

const targets = TARGETS.filter((id) => !only || only.indexOf(id) >= 0);
for (const id of targets) {
  if (out.series[id] && !force) {
    console.log(JSON.stringify({ id, skipped: true, tried: out.series[id].tried, verdict: out.series[id].verdict && out.series[id].verdict.kind }));
    continue;
  }
  const meta = index.series[id];
  const inst = index.instruments.find((x) => x.id === id);
  if (!meta || !inst) { console.error('missing index entry for ' + id); process.exitCode = 1; continue; }
  const doc = JSON.parse(fs.readFileSync(path.join(DATA_DIR, meta.file), 'utf8'));
  const series = BT.decodeSeries(doc);
  const base = inst.default_settings;
  const startTs = inst.range.start_ts;
  const endTs = inst.range.end_ts;
  const t0 = Date.now();
  const res = BS.runSearch({
    series: [series], baseSettings: base, isOrb: false,
    strategyId: inst.strategy_id || 'trend-breakout',
    startTs: startTs, endTs: endTs,
    maxCandidates: BS.MAX_CANDIDATES, validateTop: BS.VALIDATE_TOP
  });
  const ms = Date.now() - t0;
  const verdictKind = res.verdict ? res.verdict.kind : res.verdictKind;
  out.series[id] = {
    id: id, label: inst.menu_label || inst.label, symbol: meta.symbol, timeframe: inst.timeframe,
    venue: meta.venue, fee_model: meta.fee_model, bars: series.bars.length,
    start_ts: startTs, end_ts: endTs, has_volume: !!(series.bars[0] && series.bars[0].v != null),
    base_settings: base,
    tried: res.tried, totalRuns: res.totalRuns, cap: res.cap, incomplete: !!res.incomplete,
    stages: res.stages, budget: res.budget, split: res.split, periods: res.periods,
    variedFields: res.variedFields, fixedFields: res.fixedFields,
    rejected_train: res.rejected_train,
    verdict: res.verdict, verdictDetail: res.verdictDetail, assessment: res.assessment,
    rawVerdictKind: verdictKind,
    challenger: res.challenger, note: res.note,
    base: compactRow(res.base),
    rows: res.rows.map(compactRow),
    elapsed_ms: ms
  };
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, JSON.stringify(out, null, 1));
  console.log(JSON.stringify({
    id: id, bars: series.bars.length, tried: res.tried, cap: res.cap,
    stages: res.stages, verdict: res.verdict && res.verdict.kind,
    challenger: res.challenger, rows: res.rows.length, ms: ms
  }));
}
out.partial = TARGETS.some((id) => !out.series[id]);
out.generated_at = new Date().toISOString();
fs.writeFileSync(outPath, JSON.stringify(out, null, 1));
console.log('saved ' + path.relative(ROOT, outPath) + ' series=' + Object.keys(out.series).length + '/' + TARGETS.length);
