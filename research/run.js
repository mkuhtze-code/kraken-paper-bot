#!/usr/bin/env node
/* Research loop CLI (headless, plain Node on cached candles). READ ONLY.
 *
 *   node research/run.js search --rule day --market crypto --population 300 --generations 3
 *   node research/run.js sealed --run-id <run-id>
 *
 * `search` writes data/research/<run-id>.json (every variant + the summary),
 * data/research/<run-id>.md (plain-words summary) and, when a broad cluster
 * exists, data/proposals/<run-id>.json (status: proposal only).
 * `sealed` opens the sealed block ONCE for an existing run and writes the
 * result into that run's report with the number of variants tried beside it.
 * Old run reports are never overwritten.
 */
'use strict';

const fs = require('fs');
const path = require('path');
const bounds = require('./bounds.js');
const splits = require('./splits.js');
const scoring = require('./scoring.js');
const core = require('./core.js');
const search = require('./search.js');
const report = require('./report.js');
const pool = require('./pool.js');
const robustness = require('./robustness.js');

const ROOT = path.join(__dirname, '..');
const RESEARCH_DIR = path.join(ROOT, 'data', 'research');
const ROBUST_DIR = path.join(RESEARCH_DIR, 'robustness');
const PROPOSAL_DIR = path.join(ROOT, 'data', 'proposals');

function parseArgs(argv) {
  const cmd = argv[0];
  const opts = {};
  for (let i = 1; i < argv.length; i++) {
    const a = argv[i];
    if (a.slice(0, 2) !== '--') { throw new Error('unexpected argument ' + a); }
    const key = a.slice(2).replace(/-/g, '_');
    const val = argv[i + 1];
    if (val === undefined || val.slice(0, 2) === '--') { throw new Error('missing value for --' + a.slice(2)); }
    if (Object.prototype.hasOwnProperty.call(opts, key)) {
      if (!Array.isArray(opts[key])) { opts[key] = [opts[key]]; }
      opts[key].push(val);
    } else {
      opts[key] = val;
    }
    i++;
  }
  return { cmd: cmd, opts: opts };
}

function stamp(ts) {
  return new Date(ts * 1000).toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z');
}

function runIdNow(rule, market) {
  const d = new Date();
  const s = d.toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, '').replace('T', '-');
  return rule + '-' + market + '-' + s;
}

function intInRange(name, value, lo, hi) {
  const n = Number(value);
  if (!isFinite(n) || Math.floor(n) !== n || n < lo || n > hi) {
    throw new Error('--' + name + ' must be a whole number from ' + lo + ' to ' + hi + ' (got ' + JSON.stringify(value) + ')');
  }
  return n;
}

/* Timeframe of a run: null for the day rule (15m/4h files), otherwise one of
 * the rule's allowed timeframes for the market. Rejected when not available. */
function resolveTimeframe(rule, market, raw) {
  const ruleDef = bounds.getRule(rule);
  if (rule === 'day') { return null; }
  const allowed = ruleDef.timeframes[market];
  const tf = raw || (rule === 'orb' ? '15m' : (rule === 'trend' && market === 'crypto' ? '4h' : '1d'));
  if (allowed.indexOf(tf) < 0) {
    throw new Error('--timeframe ' + tf + ' is not available for the ' + rule + ' rule on ' + market +
      ' (use ' + allowed.join(' or ') + ')');
  }
  return tf;
}

function symbolsOf(rule, market, timeframe) {
  if (rule === 'day') { return core.DAY_PAIRS.map(function (p) { return p.pair; }); }
  if (rule === 'orb') { return core.ORB_SERIES.map(function (p) { return p.pair; }); }
  if (rule === 'xsec') { return core.XSEC_COINS.map(function (c) { return c.key; }); }
  if (rule === 'carry' || rule === 'oi') { return core.DERIV_SERIES.map(function (c) { return c.key; }); }
  const specs = core.TREND_SERIES[market][timeframe];
  return specs.map(function (s) { return s.pair; });
}

function dataSourceText(rule, market, timeframe) {
  if (rule === 'carry') {
    return 'data/backtest/derivatives/{BTC,ETH,XRP}_funding_8h.csv (8h funding rates; BTC/ETH from 2020-01-01, XRP from 2020-01-06; ' +
      'all end 2026-11-30 16:00 UTC; only these three coins have funding files) plus daily price bars from ' +
      'docs/data/backtest/{btc,eth,xrp}-1d.json; no new data added';
  }
  if (rule === 'oi') {
    return 'data/backtest/derivatives/{BTC,ETH,XRP}_open_interest_daily.csv (daily OI; BTC from 2021-01-01, ETH/XRP from 2021-12-01) ' +
      'and {BTC,ETH,XRP}_funding_8h.csv (funding charge in perp mode), plus daily price bars from ' +
      'docs/data/backtest/{btc,eth,xrp}-1d.json; only these three coins have derivative files; no new data added';
  }
  if (rule === 'xsec') {
    return 'data/backtest/{ADA,AVAX,BCH,DOGE,DOT,LINK,LTC,SOL}USD_15.csv (Binance Vision spot 15m, 2023-12-01 to 2026-12-29) ' +
      'plus BTCUSD_15.csv and XRPUSD_15.csv (15m, 2025-12-29 to 2026-12-29), all aggregated inside the engine to complete UTC ' +
      'daily bars (96 x 15m bars per day); market filter SPY_1440.csv and BTCUSD_1440.csv daily closes; no new data added';
  }
  if (rule === 'orb') {
    return 'data/backtest/EURUSD_15.csv, GBPUSD_15.csv, USDJPY_15.csv (15m UTC bid quotes, HistData.com, ' +
      '2021-01-03 to 2026-11-13; fixed spread estimate per pair in spread_pips; holes are skipped, never filled)';
  }
  if (rule === 'day') {
    return 'data/backtest/BTCUSD_15.csv, ETHUSD_15.csv, XRPUSD_15.csv (15m, 12 months, Coinbase Exchange) and ' +
      'data/backtest/*_240.csv (4h trend filter, full history)';
  }
  const files = core.TREND_SERIES[market][timeframe].map(function (s) { return 'docs/data/backtest/' + s.file; }).join(', ');
  return files + ' (' + timeframe + ' candles cached from data/backtest/*.csv: Coinbase Exchange or Yahoo Finance)';
}

function fixedText(rule) {
  if (rule === 'day') {
    return '$250 risk per trade (dollar setting), leverage 2x with a 50x ceiling, stop 1.5 x ATR or the swing beyond ' +
      'the entry (per variant), 1.6x liquidation gap (stop at most 60% of the distance to liquidation), maker/taker ' +
      'entry per variant, exit always taker 0.40% + 0.05% slippage, funding 8% a year on the borrowed part, $10,000 start per coin';
  }
  if (rule === 'orb') {
    return '1% of each pair\'s own $10,000 wallet risk to the stop, position size follows stop distance, ' +
      'leverage 1x with the existing cash and 1.6x liquidation gap checks, one trade per pair per day, no re-entry; ' +
      'cost = fixed spread estimate per pair (EUR/USD 0.8, GBP/USD 1.2, USD/JPY 1.0 pips; ask = bid + spread, ' +
      'not real quote history) + 0.05% slippage per fill, no taker fee';
  }
  if (rule === 'xsec') {
    return 'equal weight across the held coins, gross exposure 1x (leverage capped at 2x), long-only spot-style legs or ' +
      'synthetic short legs when bear_mode=short; no funding charged (spot-style test; funding files cover only BTC/ETH/XRP); ' +
      'taker fee 0.40% + 0.05% slippage per fill (maker rate 0.16% stays fixed in config and is not assumed); $10,000 start, no stop';
  }
  if (rule === 'carry') {
    return 'full equity in one 1x position per coin ($10,000 start each), long when the average 8h funding over the lookback is ' +
      'below -threshold, short when it is above +threshold, flat otherwise; hold until funding flips sign or for 1/3/7 days per variant; ' +
      'no leverage and no stop; taker fee 0.40% + 0.05% slippage per fill (maker 0.16% stays fixed and is not assumed); ' +
      'funding_mode=spot charges no funding (1x spot-style), funding_mode=perp charges the actual 8h funding series on the full held ' +
      'notional at every event while held (long pays positive funding, short receives it; negative rates reverse)';
  }
  if (rule === 'oi') {
    return 'full equity in one 1x position per coin ($10,000 start each), no leverage and no stop; gate mode is long-only when a ' +
      'simple trend entry (close above 100-day average and above the prior 20-day high) and the chosen OI quadrant both hold, exit on ' +
      'a close below the 100-day average; standalone mode enters in the quadrant direction (new_longs/short_covering long, ' +
      'new_shorts/long_liquidation short) and exits when the quadrant no longer holds; taker fee 0.40% + 0.05% slippage per fill ' +
      '(maker 0.16% stays fixed and is not assumed); funding_mode=spot charges no funding, funding_mode=perp charges the actual 8h ' +
      'funding series on the full held notional at every event while held (long pays positive funding, short receives it)';
  }
  if (rule === 'regime') {
    return 'all cash in one position (100% of equity), leverage 1x (no borrowed money, so no funding), no stop (exit on the ' +
      'daily close below the average), taker entry 0.40% + 0.05% slippage or maker limit at the signal close 0.16% with a ' +
      '3-candle fill window, exit always taker 0.40% + 0.05% slippage, $10,000 start per coin';
  }
  return '1% of equity risk per trade, leverage 1x (no borrowed money, so no funding), maker/taker entry per variant, ' +
    'exit always taker 0.40% + 0.05% slippage, 1.6x liquidation gap, $10,000 start';
}

function costModel(rule) {
  const ruleDef = bounds.getRule(rule);
  const out = {
    taker_fee: core.TAKER_FEE, maker_fee: core.MAKER_FEE, slippage: core.SLIPPAGE,
    funding_rate_annual: core.FUNDING_RATE_ANNUAL, liq_gap: core.LIQ_GAP, liq_stop_fraction: core.LIQ_STOP_FRACTION,
    maker_fill_candles: core.MAKER_FILL_CANDLES, starting_balance: ruleDef.startingBalance,
    risk: ruleDef.fixed, fixed_text: fixedText(rule)
  };
  if (rule === 'orb') {
    out.taker_fee = 0.0;
    out.spread_pips = { 'EUR/USD': 0.8, 'GBP/USD': 1.2, 'USD/JPY': 1.0 };
    out.spread_model = 'fixed spread estimate per pair from data/backtest/*.csv spread_pips (ask = bid + spread), not real quote history';
    out.day_start_utc = '22:00 UTC (17:00 New York standard; about 11:00 NZ in summer, 10:00 NZ in winter)';
  }
  if (rule === 'xsec') {
    out.funding_rate_annual = 0.0;
    out.funding_model = 'spot-style test: no funding charged; funding files cover only BTC/ETH/XRP, not the 10-coin basket'; // spot-style test
    out.leverage = 1.0;
    out.leverage_max = 2.0;
    out.execution = 'rebalance at UTC day open (first 15m open aggregated to daily), signals from closes through previous UTC day';
    out.fee_model = 'taker 0.40% + 0.05% slippage per fill; maker 0.16% is in config but is not assumed for rebalances';
  }
  if (rule === 'carry' || rule === 'oi') {
    out.leverage = 1.0;
    out.leverage_max = 1.0;
    out.funding_rate_annual = 0.0;
    out.funding_model = rule === 'carry'
      ? 'funding_mode=spot: no funding charged (1x spot-style). funding_mode=perp: actual 8h funding rate charged on the full held 1x notional at each funding timestamp while held; cost = side_sign * qty * mark_price * rate (long pays positive, short receives positive; negative reverse). Mark price is the prior daily close so no future price is used. No leverage and no borrowed-part estimate (the old 8% annual formula is zero at 1x).'
      : 'funding_mode=spot: no funding charged (1x spot-style). funding_mode=perp: actual 8h funding rate charged on the full held 1x notional at each funding timestamp while held; cost = side_sign * qty * mark_price * rate (long pays positive, short receives positive; negative reverse). Mark price is the prior daily close. No leverage and no borrowed-part estimate (the old 8% annual formula is zero at 1x).';
    out.fee_model = 'taker 0.40% + 0.05% slippage per fill (entry and exit); maker 0.16% remains in config but is not assumed';
    out.execution = rule === 'carry'
      ? 'daily close after funding observations through that close; average of the last lookback_days*3 8h rates; no new entry on the same close as an exit'
      : 'daily close; OI snapshot for day D is known at 23:55 UTC before the D close; OI and price changes use the same D-lookback day; no new entry on the same close as an exit';
  }
  return out;
}

function boundsDoc(rule) {
  const ruleDef = bounds.getRule(rule);
  return {
    space_size: bounds.spaceSize(rule),
    settings: ruleDef.settings.map(function (s) {
      return s.type === 'choice'
        ? { name: s.name, type: 'choice', values: s.values, default: s.default }
        : { name: s.name, type: 'number', min: s.min, max: s.max, step: s.step, default: s.default };
    })
  };
}

function axisFor(rule, market, timeframe) {
  if (rule === 'carry') { return splits.carryAxis(core.loadCarryDataset()); }
  if (rule === 'oi') { return splits.oiAxis(core.loadOiDataset()); }
  if (rule === 'xsec') { return splits.xsecAxis(core.loadXsecDataset()); }
  if (rule === 'orb') { return splits.orbAxis(core.loadOrbDataset()); }
  if (rule === 'day') {
    const ds = core.loadDayDataset();
    let t0 = Infinity, t1 = -Infinity;
    for (const pair of Object.keys(ds)) {
      const bars = ds[pair].bars15;
      t0 = Math.min(t0, bars[0].t + splits.DAY_MS);
      t1 = Math.max(t1, bars[bars.length - 1].t + splits.DAY_MS);
    }
    return { t0: t0 + splits.DAY_WARMUP, t1: t1 };
  }
  return splits.trendAxis(core.loadTrendDataset(market, timeframe));
}

function blocksDoc(sp) {
  const labels = splits.blockLabels(sp);
  const out = {};
  for (const name of ['tune', 'prove', 'sealed']) {
    out[name] = { start: sp[name].start, end: sp[name].end, start_utc: labels[name].start_utc, end_utc: labels[name].end_utc };
  }
  return out;
}

function writeNew(pathname, text) {
  if (fs.existsSync(pathname)) {
    throw new Error('refusing to overwrite existing file ' + path.relative(ROOT, pathname));
  }
  fs.writeFileSync(pathname, text);
}

async function cmdSearch(opts) {
  const rule = opts.rule || 'day';
  const market = opts.market || 'crypto';
  bounds.getRule(rule);
  const ruleDef = bounds.getRule(rule);
  if (ruleDef.markets.indexOf(market) < 0) {
    throw new Error('the ' + rule + ' rule supports markets ' + ruleDef.markets.join(', ') + ' (got ' + market + ')');
  }
  const timeframe = resolveTimeframe(rule, market, opts.timeframe);
  const defaultPop = ruleDef.default_population || 300;
  const population = intInRange('population', opts.population === undefined ? defaultPop : opts.population, ruleDef.min_population, 1000);
  const generations = intInRange('generations', opts.generations === undefined ? 3 : opts.generations, 1, 8);
  const seed = opts.seed === undefined ? 1 : intInRange('seed', opts.seed, 1, 2147483647);
  const runId = opts.run_id || runIdNow(rule, market);
  if (!/^[A-Za-z0-9._-]+$/.test(runId)) { throw new Error('run id may only use letters, numbers, dot, dash, underscore'); }
  const jsonPath = path.join(RESEARCH_DIR, runId + '.json');
  const mdPath = path.join(RESEARCH_DIR, runId + '.md');
  if (fs.existsSync(jsonPath) || fs.existsSync(mdPath)) {
    throw new Error('run id "' + runId + '" already exists; old run reports are never overwritten');
  }
  fs.mkdirSync(RESEARCH_DIR, { recursive: true });
  fs.mkdirSync(PROPOSAL_DIR, { recursive: true });

  const started = Date.now();
  const axis = axisFor(rule, market, timeframe);
  const sp = splits.makeSplits(axis.t0, axis.t1);
  const labels = splits.blockLabels(sp);
  const blocks = { tune: { start: sp.tune.start, end: sp.tune.end }, prove: { start: sp.prove.start, end: sp.prove.end } };
  const cutoff = sp.prove_end; // visible copy only: no sealed candles in the workers
  const workers = opts.workers === undefined ? undefined : intInRange('workers', opts.workers, 1, 16);

  console.log('Research search: rule ' + rule + ', market ' + market + (timeframe ? ' ' + timeframe : '') +
    ', population ' + population + ', max generations ' + generations + ', seed ' + seed + ', run id ' + runId);
  console.log('  tune  ' + labels.tune.start_utc + ' .. ' + labels.tune.end_utc);
  console.log('  prove ' + labels.prove.start_utc + ' .. ' + labels.prove.end_utc);
  console.log('  sealed ' + labels.sealed.start_utc + ' .. ' + labels.sealed.end_utc + ' (not read by the search)');

  const evaluator = pool.makeEvaluator({ rule: rule, market: market, timeframe: timeframe, blocks: blocks, cutoff: cutoff, workers: workers });
  console.log('  workers: ' + evaluator.workers);
  let res;
  try {
    res = await search.runSearch({
      rule: rule, market: market, population: population, generations: generations, seed: seed,
      evaluate: evaluator.evaluate, holds: evaluator.holds,
      log: function (msg) { console.log('  ' + msg + '  [' + ((Date.now() - started) / 1000).toFixed(1) + 's]'); }
    });
  } finally {
    await evaluator.close();
  }
  const elapsed = (Date.now() - started) / 1000;

  const proposal = res.proposed ? {
    id: res.proposed.id, settings: res.proposed.params,
    score: res.proposed.score, tune: res.proposed.tune, prove: res.proposed.prove,
    neighbours: res.proposed.neighbours.neighbours,
    median: { tune: res.summary.tune.median, prove: res.summary.prove.median, fitness: res.summary.fitness.median }
  } : null;

  let baselines = null;
  if (rule === 'xsec') {
    const visible = splits.visibleXsec(core.loadXsecDataset(), cutoff);
    baselines = {
      tune: core.xsecBaselines(visible, blocks.tune.start, blocks.tune.end),
      prove: core.xsecBaselines(visible, blocks.prove.start, blocks.prove.end)
    };
  }

  const run = {
    format: 'research-1', run_id: runId, created_at: splits.iso(Math.floor(Date.now() / 1000)),
    paper_only: true, tool: 'research/run.js', rule: rule, rule_label: ruleDef.label, market: market,
    timeframe: timeframe, symbols: symbolsOf(rule, market, timeframe), seed: seed,
    population_per_generation: population, max_generations: generations,
    generations_run: res.generations_run, stop_reason: res.stop_reason,
    best_per_generation: res.best_per_generation, elapsed_seconds: Math.round(elapsed * 10) / 10,
    variants_tried: res.variants_tried, selected_on: 'tune + prove only (sealed block not read)',
    data: { source: dataSourceText(rule, market, timeframe), note: 'cached candles; the loop reads only the tune and prove blocks' },
    blocks: blocksDoc(sp), cost_model: costModel(rule), bounds: boundsDoc(rule),
    summary: res.summary, by_fee_mode: res.by_fee_mode || null, holds: res.holds,
    baselines: baselines,
    variants: res.variants,
    top: res.top.map(function (t) {
      const v = res.variants.filter(function (x) { return x.id === t.id; })[0];
      return { id: t.id, generation: v ? v.generation : null, fitness: t.fitness, tune: t.tune, prove: t.prove, params: t.params };
    }),
    plateau: res.plateau, spike: res.plateau.spike, spike_reason: res.plateau.reason,
    proposal: proposal,
    proposal_file: proposal ? 'data/proposals/' + runId + '.json' : null,
    sealed: null
  };

  writeNew(jsonPath, JSON.stringify(run, null, 1));
  writeNew(mdPath, report.buildMarkdown(run));
  if (proposal) {
    writeNew(path.join(PROPOSAL_DIR, runId + '.json'), JSON.stringify(report.proposalDoc(run), null, 1));
  }

  console.log('Done in ' + elapsed.toFixed(1) + 's. Variants tried: ' + run.variants_tried);
  console.log('  median return after fees: tune ' + report.pct(run.summary.tune.median) + ', prove ' +
    report.pct(run.summary.prove.median) + ', fitness ' + report.pct(run.summary.fitness.median));
  if (proposal) {
    console.log('  proposal: ' + proposal.id + ' fitness ' + report.pct(proposal.score) + ' -> ' +
      bounds.settingsText(rule, proposal.settings));
  } else {
    console.log('  no proposal: ' + run.spike_reason);
  }
  console.log('  wrote data/research/' + runId + '.json and .md' + (proposal ? ' and data/proposals/' + runId + '.json' : ''));
  console.log('  sealed block not opened. Open it once with: node research/run.js sealed --run-id ' + runId);
  return run;
}

async function cmdSealed(opts) {
  const runId = opts.run_id;
  if (!runId) { throw new Error('sealed needs --run-id <run-id>'); }
  const jsonPath = path.join(RESEARCH_DIR, runId + '.json');
  const mdPath = path.join(RESEARCH_DIR, runId + '.md');
  if (!fs.existsSync(jsonPath)) { throw new Error('no run report data/research/' + runId + '.json'); }
  const run = JSON.parse(fs.readFileSync(jsonPath, 'utf8'));
  if (run.sealed) {
    throw new Error('the sealed block was already opened for ' + runId + ' at ' + run.sealed.opened_at + '; it opens once only');
  }
  if (!run.proposal) {
    throw new Error('run ' + runId + ' has no proposal (spike or no edge); there is nothing to test on the sealed block');
  }
  const workers = opts.workers === undefined ? undefined : intInRange('workers', opts.workers, 1, 16);
  const settings = bounds.validateSettings(run.rule, run.proposal.settings);
  const block = run.blocks.sealed;
  const started = Date.now();
  console.log('Opening the sealed block ONCE for ' + runId + ': ' + block.start_utc + ' .. ' + block.end_utc);
  console.log('  setting: ' + bounds.settingsText(run.rule, settings));
  const evaluator = pool.makeEvaluator({
    rule: run.rule, market: run.market, timeframe: run.timeframe || null, blocks: { sealed: { start: block.start, end: block.end } },
    cutoff: null, workers: workers
  });
  let results;
  try {
    results = await evaluator.evaluate([settings]);
  } finally {
    await evaluator.close();
  }
  const r = results[0].sealed;
  const holdMap = evaluator.holds.sealed || {};
  let holdMedian = scoring.median(Object.keys(holdMap).map(function (k) { return holdMap[k]; }));
  let xsecBase = null;
  if (run.rule === 'xsec') {
    xsecBase = core.xsecBaselines(core.loadXsecDataset(), block.start, block.end);
    holdMedian = xsecBase.basket;
  }
  const beatsFees = r.score > 0;
  const beatsHold = r.score > holdMedian;
  let verdict;
  if (beatsFees && beatsHold) {
    verdict = 'Result: the chosen setting also made money after fees on the sealed block and beat holding. ' +
      'This is the strongest evidence the loop can give. It is still one past path, not a promise of future profit.';
  } else if (beatsFees) {
    verdict = 'Result: the chosen setting made money after fees on the sealed block but did not beat holding it. Treat it as weak.';
  } else {
    verdict = 'Result: the chosen setting lost money after fees on the sealed block. The sealed block rejects the proposal; do not promote it.';
  }
  run.sealed = {
    opened_at: splits.iso(Math.floor(Date.now() / 1000)),
    variants_tried: run.variants_tried,
    settings: settings, settings_text: bounds.settingsText(run.rule, settings),
    score: scoring.round(r.score), dd: scoring.round(r.dd), trades: r.trades,
    coins: r.coins, hold_median: scoring.round(holdMedian), hold_by_symbol: holdMap,
    baselines: xsecBase,
    beats_fees: beatsFees, beats_hold: beatsHold, verdict: verdict,
    note: 'The sealed block was opened once, after the setting was chosen. It never changes the choice.'
  };
  fs.writeFileSync(jsonPath, JSON.stringify(run, null, 1));
  fs.writeFileSync(mdPath, report.buildMarkdown(run));
  const propPath = path.join(PROPOSAL_DIR, runId + '.json');
  if (fs.existsSync(propPath)) {
    const prop = JSON.parse(fs.readFileSync(propPath, 'utf8'));
    prop.sealed = {
      score_pct: run.sealed.score, hold_pct: run.sealed.hold_median, dd_pct: run.sealed.dd,
      beats_fees: beatsFees, beats_hold: beatsHold, opened_at: run.sealed.opened_at, verdict: verdict
    };
    fs.writeFileSync(propPath, JSON.stringify(prop, null, 1));
  }
  console.log('  sealed return after fees: ' + report.pct(run.sealed.score) + ' vs buy and hold ' + report.pct(run.sealed.hold_median) +
    ' (worst drawdown ' + run.sealed.dd.toFixed(2) + '%, ' + run.sealed.trades + ' trades, ' + run.variants_tried + ' variants tried)');
  console.log('  ' + verdict);
  console.log('  updated data/research/' + runId + '.json and .md in ' + ((Date.now() - started) / 1000).toFixed(1) + 's');
  return run;
}

async function cmdRobustness(opts) {
  const raw = opts.run_id;
  if (!raw) { throw new Error('robustness needs at least one --run-id <run-id>'); }
  const ids = Array.isArray(raw) ? raw : [raw];
  const seen = new Set();
  for (const id of ids) {
    if (!/^[A-Za-z0-9._-]+$/.test(id)) { throw new Error('run id may only use letters, numbers, dot, dash, underscore'); }
    if (seen.has(id)) { throw new Error('run id "' + id + '" is listed twice'); }
    seen.add(id);
    const rpath = path.join(RESEARCH_DIR, id + '.json');
    if (!fs.existsSync(rpath)) { throw new Error('no run report data/research/' + id + '.json'); }
    const apath = path.join(ROBUST_DIR, id + '.json');
    if (fs.existsSync(apath)) {
      throw new Error('robustness report data/research/robustness/' + id + '.json already exists; old robustness reports are never overwritten');
    }
    const run = JSON.parse(fs.readFileSync(rpath, 'utf8'));
    if (!run.proposal) { throw new Error('run ' + id + ' has no proposal (spike or no edge); there is nothing to attack'); }
    if (!run.sealed) { throw new Error('run ' + id + ' has no sealed block result yet; run sealed --run-id ' + id + ' first'); }
  }
  const workers = opts.workers === undefined ? undefined : intInRange('workers', opts.workers, 1, 16);
  const outArg = opts.out || 'docs/ROBUSTNESS.md';
  const outPath = path.isAbsolute(outArg) ? outArg : path.join(ROOT, outArg);
  fs.mkdirSync(ROBUST_DIR, { recursive: true });
  const results = [];
  for (const id of ids) {
    const rpath = path.join(RESEARCH_DIR, id + '.json');
    const run = JSON.parse(fs.readFileSync(rpath, 'utf8'));
    console.log('Robustness attack: ' + id + ' (' + bounds.settingsText(run.rule, bounds.validateSettings(run.rule, run.proposal.settings)) + ')');
    const evaluator = robustness.makeEvaluator({
      rule: run.rule, market: run.market, timeframe: run.timeframe || null, workers: workers
    });
    console.log('  workers: ' + evaluator.workers);
    let res;
    try {
      res = await robustness.runAttack(run, {
        evaluate: evaluator.runJobs,
        log: function (msg) { console.log('  ' + msg); }
      });
    } finally {
      await evaluator.close();
    }
    const rpathOut = path.join(ROBUST_DIR, id + '.json');
    writeNew(rpathOut, JSON.stringify(res, null, 1));
    results.push(res);
    console.log('  wrote data/research/robustness/' + id + '.json');
  }
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, robustness.buildMarkdown(results));
  console.log('Wrote ' + path.relative(ROOT, outPath) + ' (' + results.length + ' winner' + (results.length === 1 ? '' : 's') + ').');
  return results;
}

async function main() {
  const { cmd, opts } = parseArgs(process.argv.slice(2));
  if (cmd === 'search') { await cmdSearch(opts); return 0; }
  if (cmd === 'sealed') { await cmdSealed(opts); return 0; }
  if (cmd === 'robustness') { await cmdRobustness(opts); return 0; }
  console.log('Usage:');
  console.log('  node research/run.js search --rule orb|day|trend|regime|xsec|carry|oi --market crypto|stock|forex [--timeframe 15m|4h|1d] --population N --generations 1..8 [--seed 1] [--workers N] [--run-id id]');
  console.log('  node research/run.js sealed --run-id <run-id> [--workers N]');
  console.log('  node research/run.js robustness --run-id <run-id> [--run-id ...] [--out docs/ROBUSTNESS.md] [--workers N]');
  return cmd === undefined || cmd === 'help' || cmd === '--help' ? 0 : 2;
}

if (require.main === module) {
  main().then(function (code) { process.exit(code || 0); }).catch(function (err) {
    console.error('Error: ' + (err && err.message ? err.message : err));
    process.exit(1);
  });
}

module.exports = { cmdSearch, cmdSealed, cmdRobustness, parseArgs };
