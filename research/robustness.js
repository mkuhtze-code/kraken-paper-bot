/* Robustness attack for one research winner. READ ONLY research helper.
 *
 * The winner settings are fixed. The attack tries to break the result with
 * five tests (new seeds + split, new sealed cuts, wider neighbours, cost
 * attack, sealed up/down week split). It never changes a fee constant, a rule
 * or a live bot. Every test reports a distribution, never one lucky row.
 *
 * Re-run on any winner run report:
 *   node research/run.js robustness --run-id <run-id> [--run-id ...] [--out docs/ROBUSTNESS.md]
 */
'use strict';

const os = require('os');
const path = require('path');
const { Worker } = require('worker_threads');
const bounds = require('./bounds.js');
const scoring = require('./scoring.js');
const search = require('./search.js');
const splits = require('./splits.js');
const core = require('./core.js');

const DEFAULT_SEEDS = [2, 3, 4, 5];
const DEFAULT_POPULATION = 200;
const WEEK_SEC = 7 * 86400;
const DAY_SEC = 86400;
const DRAWDOWN_LIMIT = 25.0;       // playbook kill rule: worst drawdown over 25%
const TOP3_SHARE_LIMIT = 50.0;    // top three weeks may not be half of the gain
const MIN_POSITIVE_WEEKS = 5;

/* ------------------------------------------------------------------------- */
/* Worker pool */

function defaultWorkers() {
  const n = typeof os.availableParallelism === 'function' ? os.availableParallelism() : os.cpus().length;
  return Math.max(1, Math.min(8, Math.max(1, n)));
}

/* cfg: {rule, market, timeframe, workers}. Jobs: {params, blocks, cost, track}.
 * Returns {runJobs(jobs) -> Promise<results aligned>, close(), workers}. */
function makeEvaluator(cfg) {
  const nWorkers = Math.max(1, Math.min(cfg.workers || defaultWorkers(), 16));
  const workerFile = path.join(__dirname, 'robustness_worker.js');
  const workers = [];
  let readyCount = 0;
  let nextJob = 1;
  const pending = new Map();

  function spawn() {
    const w = new Worker(workerFile, {
      workerData: { rule: cfg.rule, market: cfg.market, timeframe: cfg.timeframe || null }
    });
    w.on('message', function (msg) {
      if (msg.ready) { readyCount++; return; }
      const job = pending.get(msg.id);
      if (!job) { return; }
      pending.delete(msg.id);
      if (msg.error) { job.reject(new Error(msg.error)); } else { job.resolve(msg.result); }
    });
    w.on('error', function (err) {
      for (const [id, job] of Array.from(pending.entries())) {
        pending.delete(id);
        job.reject(err);
      }
    });
    workers.push(w);
    return w;
  }
  for (let i = 0; i < nWorkers; i++) { spawn(); }

  function waitReady() {
    return new Promise(function (resolve) {
      (function check() {
        if (readyCount >= nWorkers) { resolve(); } else { setTimeout(check, 5); }
      })();
    });
  }

  async function runJobs(jobs) {
    await waitReady();
    const results = new Array(jobs.length);
    let next = 0;
    const active = new Set();
    return new Promise(function (resolve, reject) {
      let failed = false;
      let done = 0;
      function fail(err) { if (!failed) { failed = true; reject(err); } }
      function dispatch() {
        if (failed) { return; }
        for (let wi = 0; wi < workers.length; wi++) {
          if (active.has(wi)) { continue; }
          if (next >= jobs.length) { break; }
          const idx = next++;
          active.add(wi);
          const id = nextJob++;
          pending.set(id, {
            resolve: function (res) {
              active.delete(wi);
              results[idx] = res;
              done++;
              if (done === jobs.length) { resolve(results); } else { dispatch(); }
            },
            reject: function (err) { active.delete(wi); fail(err); }
          });
          const job = jobs[idx];
          workers[wi].postMessage({
            id: id, params: job.params, blocks: job.blocks, cost: job.cost || null, track: !!job.track
          });
        }
        if (jobs.length === 0) { resolve(results); }
      }
      dispatch();
    });
  }

  async function close() {
    await Promise.all(workers.map(function (w) { return w.terminate(); }));
  }

  return { runJobs: runJobs, close: close, workers: nWorkers };
}

/* ------------------------------------------------------------------------- */
/* Small helpers */

function iso(ts) { return splits.iso(ts); }
function round(x, d) { return scoring.round(x, d === undefined ? 2 : d); }
function medianOfValues(vals) { return vals.length ? scoring.median(vals) : null; }
function medianOfMap(map) { return medianOfValues(Object.keys(map || {}).map(function (k) { return map[k]; })); }

function blockNames(sp) {
  return {
    tune: { start: sp.tune.start, end: sp.tune.end },
    prove: { start: sp.prove.start, end: sp.prove.end },
    sealed: { start: sp.sealed.start, end: sp.sealed.end }
  };
}

function holdMedianOf(result) {
  return medianOfMap(result.holds && result.holds.sealed);
}

function blockSummary(result, name) {
  const r = result.blocks[name];
  return {
    score: scoring.round(r.score), dd: scoring.round(r.dd), trades: r.trades,
    hold: scoring.round(medianOfMap(result.holds[name]))
  };
}

/* Monday 00:00 UTC of the week that holds timestamp t (seconds). */
function weekStartSec(t) {
  const day = Math.floor(t / DAY_SEC);
  const monday = day - ((((day - 4) % 7) + 7) % 7);
  return monday * DAY_SEC;
}

/* ------------------------------------------------------------------------- */
/* Test 1: new seeds for the population and the split */

/* Random split with the same 50 / 25 / 25 shape but a random window length
 * (70% to 100% of the full range) and a random start offset. */
function randomSplit(t0, t1, seed) {
  const span = t1 - t0;
  const rand = search.mulberry32(((seed * 2654435761) >>> 0));
  const lenFrac = 0.70 + 0.30 * rand();
  const startFrac = rand() * (1 - lenFrac);
  const start = Math.floor(t0 + span * startFrac);
  const end = Math.floor(start + span * lenFrac);
  return splits.makeSplits(start, end);
}

async function testSeeds(run, winner, originalBlocks, opts, evaluate, log) {
  const rule = run.rule;
  const t0 = originalBlocks.tune.start;
  const t1 = originalBlocks.sealed.end;
  const seeds = opts.seeds || DEFAULT_SEEDS;
  const popSize = opts.population || DEFAULT_POPULATION;
  const jobs = [];
  const meta = [];
  for (const seed of seeds) {
    const sp = randomSplit(t0, t1, seed);
    const blocks = blockNames(sp);
    const rand = search.mulberry32(((seed * 1000003 + 7) >>> 0));
    const seen = new Set([bounds.keyOf(rule, winner)]);
    const pop = [];
    let guard = 0;
    while (pop.length < popSize && guard < popSize * 200) {
      guard++;
      const p = search.randomSettings(rule, rand);
      const k = bounds.keyOf(rule, p);
      if (seen.has(k)) { continue; }
      seen.add(k);
      pop.push(p);
    }
    const start = jobs.length;
    jobs.push({ params: winner, blocks: blocks, cost: null, track: false });
    for (const p of pop) { jobs.push({ params: p, blocks: blocks, cost: null, track: false }); }
    meta.push({ seed: seed, blocks: blocks, start: start, n: 1 + pop.length });
  }
  const results = await evaluate(jobs);
  const rows = [];
  for (const m of meta) {
    const wRes = results[m.start];
    const wTune = blockSummary(wRes, 'tune');
    const wProve = blockSummary(wRes, 'prove');
    const wSealed = blockSummary(wRes, 'sealed');
    const wFitness = Math.min(wTune.score, wProve.score);
    const hold = wSealed.hold;
    const popResults = results.slice(m.start + 1, m.start + m.n);
    const popFit = popResults.map(function (r) { return Math.min(r.blocks.tune.score, r.blocks.prove.score); });
    const popSealed = popResults.map(function (r) { return r.blocks.sealed.score; });
    const popSealedSummary = scoring.summarise(popSealed.map(function (v, i) {
      return { value: v, dd: popResults[i].blocks.sealed.dd, variant: null };
    }), hold);
    const popFitSummary = scoring.summarise(popFit.map(function (v, i) {
      return { value: v, dd: Math.max(popResults[i].blocks.tune.dd, popResults[i].blocks.prove.dd), variant: null };
    }), null, function () { return false; });
    const belowSealed = popSealed.filter(function (v) { return v < wSealed.score; }).length;
    const belowFit = popFit.filter(function (v) { return v < wFitness; }).length;
    rows.push({
      seed: m.seed,
      split: {
        tune_start_utc: iso(m.blocks.tune.start), tune_end_utc: iso(m.blocks.tune.end),
        prove_end_utc: iso(m.blocks.prove.end), sealed_end_utc: iso(m.blocks.sealed.end),
        sealed_start_utc: iso(m.blocks.sealed.start), days: Math.round((m.blocks.sealed.end - m.blocks.sealed.start) / DAY_SEC)
      },
      winner: {
        tune: wTune.score, prove: wProve.score, sealed: wSealed.score, fitness: scoring.round(wFitness),
        hold: wSealed.hold, dd: wSealed.dd, trades: wSealed.trades,
        beats_fees: wSealed.score > 0, beats_hold: wSealed.score > hold && wSealed.score > 0
      },
      above_population: {
        sealed_share: scoring.round(belowSealed / popSize, 4), fitness_share: scoring.round(belowFit / popSize, 4)
      },
      population: {
        fitness: popFitSummary, sealed: popSealedSummary,
        median_fitness: scoring.round(medianOfValues(popFit)),
        median_sealed: scoring.round(medianOfValues(popSealed))
      }
    });
  }
  const sealedVals = rows.map(function (r) { return r.winner.sealed; });
  const fitVals = rows.map(function (r) { return r.winner.fitness; });
  const best = Math.max.apply(null, sealedVals);
  const worst = Math.min.apply(null, sealedVals);
  const entries = rows.map(function (r) {
    return { value: r.winner.sealed, dd: r.winner.dd, variant: { hold: r.winner.hold, fitness: r.winner.fitness } };
  });
  const summary = scoring.summarise(entries, null, function (e) { return e.value > e.variant.hold && e.value > 0; });
  summary.median_fitness = scoring.round(medianOfValues(fitVals));
  summary.fitness_p10 = scoring.round(scoring.quantile(fitVals.slice().sort(function (a, b) { return a - b; }), 0.1));
  summary.fitness_p90 = scoring.round(scoring.quantile(fitVals.slice().sort(function (a, b) { return a - b; }), 0.9));
  summary.pop_fitness_median = scoring.round(medianOfValues(rows.map(function (r) { return r.population.median_fitness; })));
  summary.pop_sealed_median = scoring.round(medianOfValues(rows.map(function (r) { return r.population.median_sealed; })));
  summary.range = scoring.round(best - worst);
  const swingPct = Math.abs(medianOfValues(sealedVals)) > 1e-9
    ? Math.abs(summary.range / medianOfValues(sealedVals)) * 100 : null;
  const pass = summary.median !== null && summary.median > 0 && summary.beat_fees_share >= 0.5;
  log('test 1 seeds: winner sealed median ' + (summary.median === null ? 'n/a' : summary.median.toFixed(2) + '%') +
    ', range ' + round(worst).toFixed(2) + '% .. ' + round(best).toFixed(2) + '%, beats fees in ' +
    summary.beat_fees + '/' + summary.n + ' seeds');
  return {
    seeds: seeds, population_per_seed: popSize, rows: rows, summary: summary,
    swing_pct_of_median: scoring.round(swingPct), pass: pass
  };
}

/* ------------------------------------------------------------------------- */
/* Test 2: new cuts of the sealed block */

function altCuts(t0, t1) {
  const span = t1 - t0;
  function cut(id, name, a, b) {
    return { id: id, name: name, start: Math.floor(t0 + span * a), end: Math.floor(t0 + span * b) };
  }
  return [
    cut('early-25', 'Early 25% (2017 bull, 2018 bear)', 0.08, 0.33),
    cut('middle-20', 'Middle 20% (2020-2022 bull and bear)', 0.40, 0.60),
    cut('recent-15', 'Short recent 15%', 0.85, 1.00),
    cut('long-35', 'Long last 35%', 0.65, 1.00)
  ];
}

async function testSplits(run, winner, originalBlocks, evaluate, log) {
  const t0 = originalBlocks.tune.start;
  const t1 = originalBlocks.sealed.end;
  const cuts = altCuts(t0, t1);
  const jobs = cuts.map(function (c) {
    return { params: winner, blocks: { sealed: { start: c.start, end: c.end } }, cost: null, track: false };
  });
  const results = await evaluate(jobs);
  const rows = cuts.map(function (c, i) {
    const r = results[i];
    const s = blockSummary(r, 'sealed');
    return {
      id: c.id, name: c.name, start_utc: iso(c.start), end_utc: iso(c.end),
      days: Math.round((c.end - c.start) / DAY_SEC),
      score: s.score, hold: s.hold, dd: s.dd, trades: s.trades,
      beats_fees: s.score > 0, beats_hold: s.score > s.hold && s.score > 0
    };
  });
  const entries = rows.map(function (r) {
    return { value: r.score, dd: r.dd, variant: { hold: r.hold } };
  });
  const summary = scoring.summarise(entries, null, function (e) { return e.value > e.variant.hold && e.value > 0; });
  summary.median_excess = scoring.round(medianOfValues(rows.map(function (r) { return r.score - r.hold; })));
  const original = {
    score: run.sealed.score, hold: run.sealed.hold_median, dd: run.sealed.dd, trades: run.sealed.trades,
    start_utc: run.blocks.sealed.start_utc, end_utc: run.blocks.sealed.end_utc
  };
  const pass = summary.median !== null && summary.median > 0 && summary.beat_fees_share >= 0.5;
  log('test 2 splits: median return ' + (summary.median === null ? 'n/a' : summary.median.toFixed(2) + '%') +
    ' across ' + rows.length + ' cuts, beats fees in ' + summary.beat_fees + '/' + rows.length +
    ', worst drawdown ' + (summary.worst_drawdown === null ? 'n/a' : summary.worst_drawdown.toFixed(2) + '%'));
  return { cuts: rows, original: original, summary: summary, pass: pass };
}

/* ------------------------------------------------------------------------- */
/* Test 3: wider neighbour stress (one and two steps each way) */

function widerNeighbours(ruleId, settings) {
  const rule = bounds.getRule(ruleId);
  const out = [];
  for (const spec of rule.settings) {
    const old = settings[spec.name];
    if (spec.type === 'choice') {
      for (const v of spec.values) {
        if (v === old) { continue; }
        const s = Object.assign({}, settings);
        s[spec.name] = v;
        out.push({
          settings: s, changed: spec.name + ': ' + old + ' -> ' + v, setting: spec.name, steps: 1,
          direction: 'choice'
        });
      }
    } else {
      for (const steps of [1, 2]) {
        for (const dir of [-1, 1]) {
          const raw = old + dir * steps * spec.step;
          if (raw < spec.min - 1e-12 || raw > spec.max + 1e-12) { continue; }
          const v = bounds.checkSetting(ruleId, spec.name, raw);
          if (v === old) { continue; }
          const s = Object.assign({}, settings);
          s[spec.name] = v;
          out.push({
            settings: s, changed: spec.name + ': ' + old + ' -> ' + v, setting: spec.name, steps: steps,
            direction: dir > 0 ? 'up' : 'down'
          });
        }
      }
    }
  }
  return out;
}

function neighbourStats(rows, holdMedian) {
  const n = rows.length;
  if (!n) {
    return { n: 0, median_tune: null, median_prove: null, median_fitness: null, median_sealed: null,
             p10_sealed: null, p90_sealed: null, spread_sealed: null, p10_fitness: null, p90_fitness: null,
             beat_fees: 0, beat_fees_share: null, beat_hold: 0, beat_hold_share: null,
             beat_both: 0, beat_both_share: null, median_dd: null, worst_dd: null, hold: holdMedian === null ? null : round(holdMedian) };
  }
  function q(vals, p) { return scoring.quantile(vals.slice().sort(function (a, b) { return a - b; }), p); }
  const sealed = rows.map(function (r) { return r.sealed; });
  const fit = rows.map(function (r) { return r.fitness; });
  const dds = rows.map(function (r) { return r.dd; });
  const beatFees = rows.filter(function (r) { return r.sealed > 0; }).length;
  const beatHold = rows.filter(function (r) { return r.sealed > holdMedian; }).length;
  const beatBoth = rows.filter(function (r) { return r.sealed > 0 && r.sealed > holdMedian; }).length;
  return {
    n: n,
    median_tune: round(medianOfValues(rows.map(function (r) { return r.tune; }))),
    median_prove: round(medianOfValues(rows.map(function (r) { return r.prove; }))),
    median_fitness: round(medianOfValues(fit)),
    median_sealed: round(medianOfValues(sealed)),
    p10_sealed: round(q(sealed, 0.1)), p90_sealed: round(q(sealed, 0.9)),
    spread_sealed: round(q(sealed, 0.9) - q(sealed, 0.1)),
    p10_fitness: round(q(fit, 0.1)), p90_fitness: round(q(fit, 0.9)),
    beat_fees: beatFees, beat_fees_share: round(beatFees / n, 4),
    beat_hold: beatHold, beat_hold_share: round(beatHold / n, 4),
    beat_both: beatBoth, beat_both_share: round(beatBoth / n, 4),
    median_dd: round(medianOfValues(dds)), worst_dd: round(Math.max.apply(null, dds)),
    hold: holdMedian === null ? null : round(holdMedian)
  };
}

function neighbourRow(nb, res, holdMed) {
  const tune = blockSummary(res, 'tune');
  const prove = blockSummary(res, 'prove');
  const sealed = blockSummary(res, 'sealed');
  const fitness = Math.min(tune.score, prove.score);
  return {
    changed: nb.changed, setting: nb.setting, steps: nb.steps, direction: nb.direction,
    settings: nb.settings,
    tune: tune.score, prove: prove.score, fitness: scoring.round(fitness),
    sealed: sealed.score, hold: sealed.hold, dd: sealed.dd, trades: sealed.trades,
    beats_fees: sealed.score > 0, beats_hold: sealed.score > holdMed && sealed.score > 0
  };
}

async function testNeighbours(run, winner, originalBlocks, evaluate, log) {
  const rule = run.rule;
  const base = widerNeighbours(rule, winner).map(function (nb) {
    return Object.assign({ key: bounds.keyOf(rule, nb.settings) }, nb);
  });
  const jobs = [{ params: winner, blocks: originalBlocks, cost: null, track: false }].concat(
    base.map(function (nb) { return { params: nb.settings, blocks: originalBlocks, cost: null, track: false }; }));
  const results = await evaluate(jobs);
  const holdMed = holdMedianOf(results[0]);
  const winnerRes = results[0];
  const wTune = blockSummary(winnerRes, 'tune');
  const wProve = blockSummary(winnerRes, 'prove');
  const wSealed = blockSummary(winnerRes, 'sealed');
  const winnerRow = {
    settings: winner, tune: wTune.score, prove: wProve.score,
    fitness: scoring.round(Math.min(wTune.score, wProve.score)),
    sealed: wSealed.score, hold: wSealed.hold, dd: wSealed.dd, trades: wSealed.trades,
    beats_fees: wSealed.score > 0, beats_hold: wSealed.score > holdMed && wSealed.score > 0
  };
  const rows = base.map(function (nb, i) { return neighbourRow(nb, results[i + 1], holdMed); });
  const oneStep = rows.filter(function (r) { return r.steps === 1; });
  const allStats = neighbourStats(rows, holdMed);
  const oneStats = neighbourStats(oneStep, holdMed);
  const goodOne = oneStep.filter(function (r) { return r.fitness > 0; }).length;
  const allOneStepGood = oneStep.length > 0 && goodOne === oneStep.length;
  const medianGood = allStats.median_fitness !== null && allStats.median_fitness > 0 && allStats.median_sealed !== null && allStats.median_sealed > 0;
  const holdShareGood = allStats.beat_both_share !== null && allStats.beat_both_share >= 0.5;
  const plateauPass = allOneStepGood && medianGood && holdShareGood;
  const spike = !medianGood || oneStats.median_fitness === null || oneStats.median_fitness <= 0 ||
    (oneStep.length > 0 && goodOne < Math.ceil(oneStep.length / 2));
  log('test 3 neighbours: ' + allStats.n + ' neighbours, median fitness ' +
    (allStats.median_fitness === null ? 'n/a' : allStats.median_fitness.toFixed(2) + '%') +
    ', median sealed ' + (allStats.median_sealed === null ? 'n/a' : allStats.median_sealed.toFixed(2) + '%') +
    ', beat hold after fees ' + allStats.beat_both + '/' + allStats.n +
    ', one-step good ' + goodOne + '/' + oneStep.length);
  return {
    rows: rows, winner: winnerRow, hold: round(holdMed),
    all: allStats, one_step: oneStats,
    one_step_good: goodOne, one_step_n: oneStep.length,
    one_step_all_good: allOneStepGood,
    plateau: { pass: plateauPass, all_one_step_good: allOneStepGood, median_good: medianGood, hold_share_good: holdShareGood },
    spike: spike, pass: plateauPass
  };
}

/* ------------------------------------------------------------------------- */
/* Test 4: cost attack (taker fees only, then taker fees + doubled slippage) */

function hasFeeMode(rule) { return !!bounds.specFor(rule, 'fee_mode'); }

function takerVersion(rule, settings) {
  const out = Object.assign({}, settings);
  if (hasFeeMode(rule)) { out.fee_mode = 'taker'; }
  return bounds.validateSettings(rule, out);
}

async function testCost(run, winner, originalBlocks, neighboursTest, evaluate, log) {
  const rule = run.rule;
  const winnerTaker = takerVersion(rule, winner);
  const winnerTakerKey = bounds.keyOf(rule, winnerTaker);
  const neighbourTakerMap = new Map();
  for (const r of neighboursTest.rows) {
    const p = takerVersion(rule, r.settings);
    const k = bounds.keyOf(rule, p);
    if (k === winnerTakerKey || neighbourTakerMap.has(k)) { continue; }
    neighbourTakerMap.set(k, p);
  }
  const nbsTaker = Array.from(neighbourTakerMap.values());
  const jobs = [];
  // Cases: taker (standard slippage) and taker2x (doubled slippage).
  for (const c of [{ id: 'taker', cost: null }, { id: 'taker2x', cost: { slippage: core.SLIPPAGE * 2 } }]) {
    jobs.push({ params: winnerTaker, blocks: originalBlocks, cost: c.cost, track: false });
    for (const p of nbsTaker) { jobs.push({ params: p, blocks: originalBlocks, cost: c.cost, track: false }); }
  }
  const results = await evaluate(jobs);
  function caseFrom(id, label, cost, offset) {
    const wRes = results[offset];
    const holdMed = holdMedianOf(wRes);
    const wTune = blockSummary(wRes, 'tune');
    const wProve = blockSummary(wRes, 'prove');
    const wSealed = blockSummary(wRes, 'sealed');
    const wFitness = Math.min(wTune.score, wProve.score);
    const wRow = {
      tune: wTune.score, prove: wProve.score, sealed: wSealed.score, fitness: scoring.round(wFitness),
      hold: wSealed.hold, dd: wSealed.dd, trades: wSealed.trades,
      beats_fees: wSealed.score > 0 && wFitness > 0,
      beats_hold: wSealed.score > holdMed && wSealed.score > 0
    };
    const rows = nbsTaker.map(function (p, i) {
      const r = results[offset + 1 + i];
      const tune = blockSummary(r, 'tune');
      const prove = blockSummary(r, 'prove');
      const sealed = blockSummary(r, 'sealed');
      const fit = Math.min(tune.score, prove.score);
      return {
        tune: tune.score, prove: prove.score, fitness: scoring.round(fit), sealed: sealed.score,
        dd: sealed.dd, trades: sealed.trades,
        beats_fees: sealed.score > 0 && fit > 0,
        beats_hold: sealed.score > holdMed && sealed.score > 0
      };
    });
    const stats = neighbourStats(rows, holdMed);
    const winnerPass = wRow.beats_fees && wRow.beats_hold;
    const medianPass = stats.median_fitness !== null && stats.median_fitness > 0 && stats.median_sealed !== null && stats.median_sealed > 0;
    return {
      id: id, label: label, cost: cost, settings: winnerTaker,
      winner: wRow, neighbours: stats, rows: rows,
      pass: winnerPass && medianPass,
      winner_pass: winnerPass, median_pass: medianPass
    };
  }
  const n = 1 + nbsTaker.length;
  const base = {
    id: 'base', label: hasFeeMode(rule) ? 'Maker entry (original run cost model)' : 'Original run cost model',
    cost: null, settings: winner,
    winner: neighboursTest.winner,
    neighbours: neighboursTest.all,
    rows: neighboursTest.rows.map(function (r) {
      return { tune: r.tune, prove: r.prove, fitness: r.fitness, sealed: r.sealed, dd: r.dd,
               trades: r.trades, beats_fees: r.beats_fees, beats_hold: r.beats_hold };
    }),
    pass: neighboursTest.pass, winner_pass: neighboursTest.winner.beats_fees && neighboursTest.winner.beats_hold,
    median_pass: neighboursTest.all.median_fitness > 0 && neighboursTest.all.median_sealed > 0,
    note: 'The maker neighbourhood is the wider neighbourhood from test 3 (' + neighboursTest.all.n + ' settings).'
  };
  const taker = caseFrom('taker', 'Taker fees only (all entries taker, normal slippage)', null, 0);
  const taker2x = caseFrom('taker2x', 'Taker fees + doubled slippage (0.10% per fill)', { slippage: core.SLIPPAGE * 2 }, n);
  taker.neighbours_note = 'Neighbourhood forced to taker entry (' + nbsTaker.length + ' settings, centre excluded).';
  taker2x.neighbours_note = taker.neighbours_note;
  const costPass = taker.pass && taker2x.pass;
  const costWinnerPass = taker.winner_pass && taker2x.winner_pass;
  log('test 4 cost: taker sealed ' + taker.winner.sealed.toFixed(2) + '% (fit ' + taker.winner.fitness.toFixed(2) +
    '%), taker+2x slippage sealed ' + taker2x.winner.sealed.toFixed(2) + '% (fit ' +
    taker2x.winner.fitness.toFixed(2) + '%), median neighbour fitness ' + taker.neighbours.median_fitness +
    '% / ' + taker2x.neighbours.median_fitness + '%');
  return {
    base: base, taker: taker, taker2x: taker2x,
    pass: costPass, cost_winner_pass: costWinnerPass,
    median_pass: !!(taker.median_pass && taker2x.median_pass)
  };
}

/* ------------------------------------------------------------------------- */
/* Test 5: sealed win split into up weeks and down weeks */

/* Weekly mark-to-market returns from an equity curve. */
function weeklyFromCurve(curve, blockStart, blockEnd) {
  const byWeek = new Map();
  for (const p of curve) {
    if (p.t < blockStart || p.t > blockEnd) { continue; }
    const ws = weekStartSec(p.t);
    let w = byWeek.get(ws);
    if (!w) { w = { week_start: ws, week_end: ws + WEEK_SEC, first: p.e, last: p.e }; byWeek.set(ws, w); }
    w.last = p.e;
  }
  const out = [];
  let prevEnd = null;
  for (const ws of Array.from(byWeek.keys()).sort(function (a, b) { return a - b; })) {
    const w = byWeek.get(ws);
    const startEq = prevEnd === null ? w.first : prevEnd;
    const endEq = w.last;
    out.push({
      week_start: ws, week_end: w.week_end,
      return_pct: startEq > 0 ? scoring.round((endEq / startEq - 1) * 100) : 0,
      pnl: scoring.round(endEq - startEq, 2),
      start_equity: scoring.round(startEq, 2), end_equity: scoring.round(endEq, 2)
    });
    prevEnd = endEq;
  }
  return out;
}

/* Fallback for a rule that has no equity curve: bucket closed-trade P&L by
 * the week each trade closed. */
function weeklyFromTrades(trades, blockStart, blockEnd) {
  const byWeek = new Map();
  for (const t of trades) {
    if (t.exit_t === undefined || t.exit_t < blockStart || t.exit_t > blockEnd) { continue; }
    const ws = weekStartSec(t.exit_t);
    if (!byWeek.has(ws)) { byWeek.set(ws, 0); }
    byWeek.set(ws, byWeek.get(ws) + t.pnl);
  }
  return Array.from(byWeek.keys()).sort(function (a, b) { return a - b; }).map(function (ws) {
    return { week_start: ws, week_end: ws + WEEK_SEC, return_pct: null,
             pnl: scoring.round(byWeek.get(ws), 2) };
  });
}

function attachMarket(weekly, marketWeeks) {
  const mm = new Map((marketWeeks || []).map(function (w) { return [w.week_start, w.return_pct]; }));
  return weekly.map(function (w) {
    const m = mm.has(w.week_start) ? mm.get(w.week_start) : null;
    return Object.assign({}, w, {
      market_return_pct: m === null ? null : scoring.round(m),
      direction: m === null ? 'unknown' : (m > 0 ? 'up' : 'down')
    });
  });
}

function weekGroupStats(rows, totalPnl) {
  const n = rows.length;
  const rets = rows.map(function (r) { return r.return_pct; }).filter(function (v) { return v !== null; });
  const pnls = rows.map(function (r) { return r.pnl; });
  const total = pnls.reduce(function (a, b) { return a + b; }, 0);
  return {
    n: n, total_pnl: scoring.round(total, 2),
    median_week_return: rets.length ? scoring.round(medianOfValues(rets)) : null,
    worst_week_return: rets.length ? scoring.round(Math.min.apply(null, rets)) : null,
    best_week_return: rets.length ? scoring.round(Math.max.apply(null, rets)) : null,
    share_of_total_pnl_pct: Math.abs(totalPnl) > 1e-9 ? scoring.round(total / totalPnl * 100, 1) : null
  };
}

function weeksSummary(weeklyRows, meta) {
  const totalPnl = weeklyRows.reduce(function (a, r) { return a + r.pnl; }, 0);
  const up = weeklyRows.filter(function (r) { return r.direction === 'up'; });
  const down = weeklyRows.filter(function (r) { return r.direction === 'down'; });
  const unknown = weeklyRows.filter(function (r) { return r.direction === 'unknown'; });
  const positive = weeklyRows.filter(function (r) { return r.pnl > 0; });
  const negative = weeklyRows.filter(function (r) { return r.pnl < 0; });
  const top = weeklyRows.slice().sort(function (a, b) { return b.pnl - a.pnl; });
  function topSum(k) { return top.slice(0, k).reduce(function (a, r) { return a + r.pnl; }, 0); }
  const topShare = function (k) { return totalPnl > 1e-9 ? scoring.round(topSum(k) / totalPnl * 100, 1) : null; };
  const rets = weeklyRows.map(function (r) { return r.return_pct; }).filter(function (v) { return v !== null; });
  const medianWeekReturn = rets.length ? scoring.round(medianOfValues(rets)) : null;
  const top3Share = topShare(3);
  const pass = totalPnl > 0 && top3Share !== null && top3Share < TOP3_SHARE_LIMIT &&
    positive.length >= MIN_POSITIVE_WEEKS && (medianWeekReturn === null || medianWeekReturn > 0);
  return {
    source: meta.source, weeks: weeklyRows.length, total_pnl: scoring.round(totalPnl, 2),
    start_equity: meta.start_equity, end_equity: meta.end_equity,
    up: Object.assign({}, weekGroupStats(up, totalPnl), { directions: 'up' }),
    down: Object.assign({}, weekGroupStats(down, totalPnl), { directions: 'down' }),
    unknown: Object.assign({}, weekGroupStats(unknown, totalPnl), { directions: 'unknown' }),
    positive_weeks: positive.length, negative_weeks: negative.length, flat_weeks: weeklyRows.length - positive.length - negative.length,
    positive_share: weeklyRows.length ? scoring.round(positive.length / weeklyRows.length, 4) : null,
    median_week_return: medianWeekReturn,
    top1_pnl: scoring.round(topSum(1), 2), top3_pnl: scoring.round(topSum(3), 2), top5_pnl: scoring.round(topSum(5), 2),
    top1_share_pct: topShare(1), top3_share_pct: top3Share, top5_share_pct: topShare(5),
    top_weeks: top.slice(0, 5), rows: weeklyRows,
    pass: pass
  };
}

async function testWeeks(run, winner, originalBlocks, evaluate, log) {
  const block = originalBlocks.sealed;
  const results = await evaluate([{ params: winner, blocks: { sealed: block }, cost: null, track: true }]);
  const res = results[0];
  const track = (res.tracks && res.tracks.sealed) || {};
  const marketWeeks = (res.market_weeks && res.market_weeks.sealed) || [];
  let weekly;
  let source;
  let startEq = null;
  let endEq = null;
  if (track.equity_curve && track.equity_curve.length > 1) {
    source = 'weekly mark-to-market equity curve';
    startEq = track.equity_curve[0].e;
    endEq = track.equity_curve[track.equity_curve.length - 1].e;
    weekly = weeklyFromCurve(track.equity_curve, block.start, block.end);
  } else {
    source = 'closed-trade P&L bucketed by exit week (this rule has no equity curve)';
    weekly = weeklyFromTrades(track.trade_log || [], block.start, block.end);
  }
  const rows = attachMarket(weekly, marketWeeks);
  const meta = { source: source, start_equity: startEq === null ? null : scoring.round(startEq, 2),
                 end_equity: endEq === null ? null : scoring.round(endEq, 2) };
  const summary = weeksSummary(rows, meta);
  log('test 5 weeks: ' + summary.positive_weeks + '/' + summary.weeks + ' positive weeks, top 3 weeks = ' +
    (summary.top3_share_pct === null ? 'n/a' : summary.top3_share_pct + '%') + ' of gain, up weeks P&L ' +
    summary.up.total_pnl + ', down weeks P&L ' + summary.down.total_pnl);
  return summary;
}

/* ------------------------------------------------------------------------- */
/* Verdict */

function fmtPct(x) { return x === null || x === undefined ? 'n/a' : Number(x).toFixed(2) + '%'; }

function decideVerdict(run, tests) {
  const gates = {
    seeds: tests.seeds.pass,
    splits: tests.splits.pass,
    neighbours: tests.neighbours.plateau.pass,
    cost: tests.cost.pass,
    weeks: tests.weeks.pass,
    drawdown: run.sealed.dd <= DRAWDOWN_LIMIT
  };
  const rejectReasons = [];
  if (!tests.cost.cost_winner_pass) {
    rejectReasons.push('the cost attack fails: the winner sealed return is ' + fmtPct(tests.cost.taker.winner.sealed) +
      ' at taker fees and ' + fmtPct(tests.cost.taker2x.winner.sealed) + ' with doubled slippage');
  }
  if (tests.neighbours.spike) {
    rejectReasons.push('the neighbourhood is a spike: median neighbour fitness ' +
      fmtPct(tests.neighbours.all.median_fitness) + ' and ' + tests.neighbours.one_step_good + ' of ' +
      tests.neighbours.one_step_n + ' one-step neighbours stay above fees');
  }
  if (tests.seeds.summary.median !== null && tests.seeds.summary.median <= 0) {
    rejectReasons.push('the median across new seeds is ' + fmtPct(tests.seeds.summary.median) +
      ' (' + tests.seeds.summary.beat_fees + ' of ' + tests.seeds.summary.n + ' seeds beat fees)');
  }
  if (tests.splits.summary.median !== null && tests.splits.summary.median <= 0) {
    rejectReasons.push('the median across new sealed cuts is ' + fmtPct(tests.splits.summary.median) +
      ' (' + tests.splits.summary.beat_fees + ' of ' + tests.splits.summary.n + ' cuts beat fees)');
  }
  if (tests.weeks.top3_share_pct !== null && tests.weeks.top3_share_pct >= 80) {
    rejectReasons.push('all of the sealed gain came from a handful of weeks (the top 3 weeks made ' +
      tests.weeks.top3_share_pct + '% of the ' + tests.weeks.total_pnl.toFixed(2) + ' dollar gain)');
  }
  if (run.sealed.dd > DRAWDOWN_LIMIT) {
    rejectReasons.push('the sealed drawdown was ' + fmtPct(run.sealed.dd) + ', over the ' + DRAWDOWN_LIMIT + '% playbook limit');
  }

  const failed = [];
  if (!gates.seeds) { failed.push('new seeds (median ' + fmtPct(tests.seeds.summary.median) + ', beats fees ' + tests.seeds.summary.beat_fees + '/' + tests.seeds.summary.n + ')'); }
  if (!gates.splits) { failed.push('new splits (median ' + fmtPct(tests.splits.summary.median) + ', beats fees ' + tests.splits.summary.beat_fees + '/' + tests.splits.summary.n + ')'); }
  if (!gates.neighbours) { failed.push('wider neighbourhood (median neighbour fitness ' + fmtPct(tests.neighbours.all.median_fitness) + ', one-step good ' + tests.neighbours.one_step_good + '/' + tests.neighbours.one_step_n + ')'); }
  if (!gates.cost) { failed.push('cost attack (median neighbour fitness ' + fmtPct(tests.cost.taker.neighbours.median_fitness) + ' at taker fees, ' + fmtPct(tests.cost.taker2x.neighbours.median_fitness) + ' with doubled slippage; winner sealed ' + fmtPct(tests.cost.taker2x.winner.sealed) + ')'); }
  if (!gates.weeks) { failed.push('week split (top 3 weeks ' + (tests.weeks.top3_share_pct === null ? 'n/a' : tests.weeks.top3_share_pct + '%') + ' of gain, positive weeks ' + tests.weeks.positive_weeks + '/' + tests.weeks.weeks + ', median week ' + fmtPct(tests.weeks.median_week_return) + ')'); }
  if (!gates.drawdown) { failed.push('drawdown (sealed ' + fmtPct(run.sealed.dd) + ' is over the ' + DRAWDOWN_LIMIT + '% playbook limit)'); }

  let verdict;
  let reason;
  if (rejectReasons.length) {
    verdict = 'REJECT';
    const joined = rejectReasons.join('; ');
    reason = joined.charAt(0).toUpperCase() + joined.slice(1) + '.';
  } else if (failed.length === 0) {
    verdict = 'PROMOTE';
    reason = 'All five tests pass: new seeds median ' + fmtPct(tests.seeds.summary.median) + ', new cuts median ' +
      fmtPct(tests.splits.summary.median) + ', neighbour median fitness ' + fmtPct(tests.neighbours.all.median_fitness) +
      ', taker + doubled slippage sealed ' + fmtPct(tests.cost.taker2x.winner.sealed) + ', top 3 weeks ' +
      tests.weeks.top3_share_pct + '% of gain, sealed drawdown ' + fmtPct(run.sealed.dd) + '.';
  } else {
    verdict = 'HOLD';
    reason = 'Not promoted: ' + failed.join('; ') + '.';
  }
  return { verdict: verdict, gates: gates, failed: failed, reject_reasons: rejectReasons, reason: reason };
}

/* ------------------------------------------------------------------------- */
/* One winner: run all five tests */

async function runAttack(run, opts) {
  const rule = run.rule;
  const evaluate = opts.evaluate;
  const log = opts.log || function () {};
  if (!run.proposal || !run.proposal.settings) { throw new Error('run ' + run.run_id + ' has no proposal'); }
  if (!run.sealed) { throw new Error('run ' + run.run_id + ' has no sealed block result; run sealed first'); }
  const winner = bounds.validateSettings(rule, run.proposal.settings);
  const originalBlocks = {
    tune: { start: run.blocks.tune.start, end: run.blocks.tune.end },
    prove: { start: run.blocks.prove.start, end: run.blocks.prove.end },
    sealed: { start: run.blocks.sealed.start, end: run.blocks.sealed.end }
  };
  const seeds = await testSeeds(run, winner, originalBlocks, opts, evaluate, log);
  const splitsRes = await testSplits(run, winner, originalBlocks, evaluate, log);
  const neighbours = await testNeighbours(run, winner, originalBlocks, evaluate, log);
  const cost = await testCost(run, winner, originalBlocks, neighbours, evaluate, log);
  const weeks = await testWeeks(run, winner, originalBlocks, evaluate, log);
  const tests = { seeds: seeds, splits: splitsRes, neighbours: neighbours, cost: cost, weeks: weeks };
  const verdict = decideVerdict(run, tests);
  log('verdict: ' + verdict.verdict + ' - ' + verdict.reason);
  return {
    format: 'robustness-1', created_at: iso(Math.floor(Date.now() / 1000)),
    run_id: run.run_id, rule: rule, rule_label: run.rule_label, market: run.market, timeframe: run.timeframe || null,
    symbols: run.symbols, settings: winner, settings_text: bounds.settingsText(rule, winner),
    variants_tried_before: run.variants_tried, sealed_reference: {
      score: run.sealed.score, hold_median: run.sealed.hold_median, dd: run.sealed.dd, trades: run.sealed.trades,
      start_utc: run.blocks.sealed.start_utc, end_utc: run.blocks.sealed.end_utc
    },
    blocks_reference: {
      tune_start_utc: run.blocks.tune.start_utc, tune_end_utc: run.blocks.tune.end_utc,
      prove_end_utc: run.blocks.prove.end_utc, sealed_start_utc: run.blocks.sealed.start_utc,
      sealed_end_utc: run.blocks.sealed.end_utc
    },
    bounds: { settings: bounds.getRule(rule).settings.map(function (s) { return s.name; }) },
    cost_constants: { taker_fee: core.TAKER_FEE, maker_fee: core.MAKER_FEE, slippage: core.SLIPPAGE,
                      doubled_slippage: core.SLIPPAGE * 2 },
    gate_limits: { drawdown_limit_pct: DRAWDOWN_LIMIT, top3_share_limit_pct: TOP3_SHARE_LIMIT,
                   min_positive_weeks: MIN_POSITIVE_WEEKS },
    seeds: seeds, splits: splitsRes, neighbours: neighbours, cost: cost, weeks: weeks,
    verdict: verdict,
    note: 'Robustness attack only. It does not change fees, rules or any live bot setting.'
  };
}

/* ------------------------------------------------------------------------- */
/* Markdown report */

function table(headers, rows) {
  const out = ['| ' + headers.join(' | ') + ' |', '|' + headers.map(function () { return '---'; }).join('|') + '|'];
  for (const r of rows) { out.push('| ' + r.join(' | ') + ' |'); }
  return out.join('\n');
}

function pctCell(x) { return x === null || x === undefined ? 'n/a' : Number(x).toFixed(2) + '%'; }
function yesNo(b) { return b ? 'yes' : 'no'; }
function shortDate(isoText) { return isoText ? isoText.slice(0, 10) : 'n/a'; }

function buildMarkdown(results) {
  const L = [];
  L.push('# Robustness attack: research winners');
  L.push('');
  L.push('This report attacks ' + results.map(winnerName).join(' and ') + '. ' +
    'It is the gate before any promotion. It never changes fees, rules or any live bot setting. ' +
    'It does not add a proposal. The numbers are after the same fee model as the loop ' +
    '(taker 0.40% on exits, maker 0.16% on maker entries, 0.05% slippage per fill) unless a test says otherwise.');
  L.push('');
  L.push('Method (the same for every winner):');
  L.push('');
  L.push('1. **New seeds.** Four new seeds (2, 3, 4, 5) draw a new random split and a new random population of 200 variants each. The winner settings stay fixed. The split keeps the 50/25/25 shape, with a random window length (70% to 100% of the full range) and a random start offset.');
  L.push('2. **New block splits.** Four other sealed cuts (start offsets and lengths) cover different market conditions. The winner settings stay fixed.');
  L.push('3. **Wider neighbour stress.** Every setting moves one and two steps each way (choice settings take their other value) inside the bounds. All neighbours are scored on the original tune, prove and sealed blocks. The centre is shown only for reference; the summary is the whole neighbourhood.');
  L.push('4. **Cost attack.** The winner and its neighbourhood are rerun with taker entries only, then with taker entries and doubled slippage (0.10% per fill).');
  L.push('5. **Sealed win split.** The sealed block is cut by UTC week (Monday start). The market week is up when the median coin buy-and-hold return in that week is above zero, down when it is below zero. Weekly P&L is mark-to-market from the winner equity curve.');
  L.push('');
  L.push('Scoring rule: judge the distribution, not one row. Each table shows the median, the share beating fees, the share beating hold after fees, the 10-90 spread and drawdown. ' +
    'A **PROMOTE** needs all five tests to pass with a positive median, the winner to beat fees after both cost cases, the centre to sit on a plateau, and sealed drawdown at or below ' +
    DRAWDOWN_LIMIT + '% (playbook kill rule). A failed cost attack, a spike, a non-positive median on new seeds or cuts, or 80% or more of the gain from three weeks is **REJECT**. Other failures are **HOLD**.');
  L.push('');
  L.push('Re-run on any winner run report: `node research/run.js robustness --run-id <run-id> [--run-id ...] --out docs/ROBUSTNESS.md`, ' +
    'or start the manual-only **robustness-attack** workflow (.github/workflows/robustness.yml). ' +
    'Each run saves its numbers in `data/research/robustness/<run-id>.json`; old robustness reports are never overwritten.');
  L.push('');
  L.push('## Verdicts');
  L.push('');
  L.push(table(['Winner', 'Verdict', 'Reason (one sentence)'], results.map(function (res) {
    return [winnerName(res), '**' + res.verdict.verdict + '**', res.verdict.reason];
  })));
  L.push('');
  for (const res of results) {
    L.push('## ' + winnerName(res));
    L.push('');
    L.push('- Settings: ' + res.settings_text + ' (' + res.rule + ', ' + res.market + ' ' + (res.timeframe || '') + ')');
    L.push('- Original sealed result: ' + pctCell(res.sealed_reference.score) + ' against hold ' +
      pctCell(res.sealed_reference.hold_median) + ', drawdown ' + pctCell(res.sealed_reference.dd) + ', ' +
      res.sealed_reference.trades + ' trades, ' + res.variants_tried_before + ' variants tried before the choice.');
    L.push('- Original blocks: tune ' + shortDate(res.blocks_reference ? res.blocks_reference.tune_start_utc : '') + ', prove ends ' + shortDate(res.blocks_reference ? res.blocks_reference.prove_end_utc : '') + ', sealed ' + shortDate(res.sealed_reference.start_utc) + ' .. ' + shortDate(res.sealed_reference.end_utc) + '.');
    L.push('');
    L.push('**Verdict: ' + res.verdict.verdict + '** — ' + res.verdict.reason);
    L.push('');
    L.push('Gate check: ' + Object.keys(res.verdict.gates).map(function (k) { return k + ' ' + (res.verdict.gates[k] ? 'pass' : 'FAIL'); }).join(', ') + '.');
    L.push('');

    // ---- test 1 ----
    L.push('### Test 1: new seeds (population and split)');
    L.push('');
    L.push('Population: ' + res.seeds.population_per_seed + ' random variants per seed, winner fixed. Seeds: ' +
      res.seeds.seeds.join(', ') + '.');
    L.push('');
    L.push(table(
      ['Seed', 'Split (tune start .. sealed end)', 'Sealed days', 'Winner tune', 'Winner prove', 'Winner sealed', 'Winner fitness', 'Hold sealed', 'Winner DD', 'Beats fees', 'Beats hold', 'Pop median fitness', 'Pop median sealed', 'Winner above pop (sealed)'],
      res.seeds.rows.map(function (r) {
        return [r.seed, shortDate(r.split.tune_start_utc) + ' .. ' + shortDate(r.split.sealed_end_utc), r.split.days,
                pctCell(r.winner.tune), pctCell(r.winner.prove), pctCell(r.winner.sealed), pctCell(r.winner.fitness),
                pctCell(r.winner.hold), pctCell(r.winner.dd), yesNo(r.winner.beats_fees), yesNo(r.winner.beats_hold),
                pctCell(r.population.median_fitness), pctCell(r.population.median_sealed),
                (r.above_population.sealed_share * 100).toFixed(1) + '%'];
      })));
    L.push('');
    L.push('Summary over ' + res.seeds.summary.n + ' seeds: winner sealed median **' + pctCell(res.seeds.summary.median) +
      '**, 10-90 spread ' + pctCell(res.seeds.summary.spread) + ' (range ' + pctCell(res.seeds.summary.worst) + ' to ' +
      pctCell(res.seeds.summary.best) + ', swing ' + (res.seeds.swing_pct_of_median === null ? 'n/a' : res.seeds.swing_pct_of_median.toFixed(1) + '% of the median') +
      '), beats fees in ' + res.seeds.summary.beat_fees + '/' + res.seeds.summary.n + ', beats hold after fees in ' +
      res.seeds.summary.beat_hold + '/' + res.seeds.summary.n + ', winner fitness median ' + pctCell(res.seeds.summary.median_fitness) +
      ', population median fitness ' + pctCell(res.seeds.summary.pop_fitness_median) + ', population median sealed ' +
      pctCell(res.seeds.summary.pop_sealed_median) + '. Pass: ' + (res.seeds.pass ? 'yes' : 'no') + '. ' +
      (res.seeds.swing_pct_of_median !== null && res.seeds.swing_pct_of_median >= 50
        ? '**The result swings wildly with the seed.**'
        : 'The result does not swing wildly with the seed.'));
    L.push('');

    // ---- test 2 ----
    L.push('### Test 2: new block splits (other sealed cuts)');
    L.push('');
    L.push(table(
      ['Cut', 'Sealed window', 'Days', 'Winner return', 'Hold', 'Return minus hold', 'DD', 'Trades', 'Beats fees', 'Beats hold'],
      res.splits.cuts.map(function (r) {
        return [r.name, shortDate(r.start_utc) + ' .. ' + shortDate(r.end_utc), r.days, pctCell(r.score), pctCell(r.hold),
                pctCell(r.score - r.hold), pctCell(r.dd), r.trades, yesNo(r.beats_fees), yesNo(r.beats_hold)];
      }).concat([['Original sealed (reference, not counted)', shortDate(res.splits.original.start_utc) + ' .. ' + shortDate(res.splits.original.end_utc), 'n/a',
                   pctCell(res.splits.original.score), pctCell(res.splits.original.hold), pctCell(res.splits.original.score - res.splits.original.hold),
                   pctCell(res.splits.original.dd), res.splits.original.trades, yesNo(res.splits.original.score > 0),
                   yesNo(res.splits.original.score > res.splits.original.hold && res.splits.original.score > 0)]])));
    L.push('');
    L.push('Summary over ' + res.splits.summary.n + ' new cuts: winner return median **' + pctCell(res.splits.summary.median) +
      '**, 10-90 spread ' + pctCell(res.splits.summary.spread) + ' (range ' + pctCell(res.splits.summary.worst) + ' to ' +
      pctCell(res.splits.summary.best) + '), median excess over hold ' + pctCell(res.splits.summary.median_excess) +
      ', beats fees in ' + res.splits.summary.beat_fees + '/' + res.splits.summary.n + ', beats hold after fees in ' +
      res.splits.summary.beat_hold + '/' + res.splits.summary.n + ', median DD ' + pctCell(res.splits.summary.median_variant_dd) +
      ', worst DD ' + pctCell(res.splits.summary.worst_drawdown) + '. Pass: ' + (res.splits.pass ? 'yes' : 'no') + '. ' +
      (res.splits.summary.beat_fees < res.splits.summary.n
        ? (res.splits.summary.n - res.splits.summary.beat_fees) + ' of ' + res.splits.summary.n + ' new cuts lost money after fees.'
        : 'Every new cut made money after fees.'));
    L.push('');

    // ---- test 3 ----
    L.push('### Test 3: wider neighbour stress (one and two steps each way)');
    L.push('');
    L.push('Whole neighbourhood on the original blocks. Centre row is for reference only; the summary below excludes it. ' +
      'Pass needs every one-step neighbour above fees, a positive median neighbour, and at least half of all neighbours beating hold after fees.');
    L.push('');
    const nbRows = [['**Centre (winner)**', '—', pctCell(res.neighbours.winner.tune), pctCell(res.neighbours.winner.prove),
      pctCell(res.neighbours.winner.fitness), pctCell(res.neighbours.winner.sealed), pctCell(res.neighbours.winner.hold),
      pctCell(res.neighbours.winner.dd), yesNo(res.neighbours.winner.beats_fees), yesNo(res.neighbours.winner.beats_hold)]];
    for (const r of res.neighbours.rows) {
      nbRows.push([r.changed, r.steps, pctCell(r.tune), pctCell(r.prove), pctCell(r.fitness), pctCell(r.sealed),
                   pctCell(r.hold), pctCell(r.dd), yesNo(r.beats_fees), yesNo(r.beats_hold)]);
    }
    L.push(table(['Setting change', 'Steps', 'Tune', 'Prove', 'Fitness', 'Sealed', 'Hold', 'DD', 'Beats fees', 'Beats hold'], nbRows));
    L.push('');
    L.push('Neighbourhood summary (' + res.neighbours.all.n + ' neighbours): median fitness **' + pctCell(res.neighbours.all.median_fitness) +
      '**, median sealed **' + pctCell(res.neighbours.all.median_sealed) + '**, sealed 10-90 spread ' + pctCell(res.neighbours.all.spread_sealed) +
      ' (' + pctCell(res.neighbours.all.p10_sealed) + ' to ' + pctCell(res.neighbours.all.p90_sealed) + '), beats fees on sealed ' +
      res.neighbours.all.beat_fees + '/' + res.neighbours.all.n + ', beats hold on sealed ' + res.neighbours.all.beat_hold + '/' +
      res.neighbours.all.n + ', beats both ' + res.neighbours.all.beat_both + '/' + res.neighbours.all.n + ' (' +
      (res.neighbours.all.beat_both_share * 100).toFixed(1) + '%), median DD ' + pctCell(res.neighbours.all.median_dd) +
      ', worst DD ' + pctCell(res.neighbours.all.worst_dd) + '.');
    L.push('One-step neighbours only (' + res.neighbours.one_step.n + '): median fitness ' + pctCell(res.neighbours.one_step.median_fitness) +
      ', median sealed ' + pctCell(res.neighbours.one_step.median_sealed) + ', above fees ' + res.neighbours.one_step_good + '/' +
      res.neighbours.one_step_n + ', beats hold after fees ' + res.neighbours.one_step.beat_both + '/' + res.neighbours.one_step_n +
      '. Plateau: ' + (res.neighbours.plateau.pass ? 'yes' : 'no') + ' (one-step all good: ' + (res.neighbours.plateau.all_one_step_good ? 'yes' : 'no') +
      ', median good: ' + (res.neighbours.plateau.median_good ? 'yes' : 'no') + ', hold share good: ' +
      (res.neighbours.plateau.hold_share_good ? 'yes' : 'no') + '). Spike: ' + (res.neighbours.spike ? 'yes' : 'no') + '.');
    L.push('');

    // ---- test 4 ----
    L.push('### Test 4: cost attack');
    L.push('');
    L.push('Winner row is the fixed setting under each cost model. The neighbourhood distribution is all wider-neighbour settings ' +
      '(forced to taker entry for the taker cases, centre excluded). Base is the maker neighbourhood from test 3.');
    L.push('');
    L.push(table(
      ['Cost case', 'Winner tune', 'Winner prove', 'Winner sealed', 'Winner fitness', 'Hold sealed', 'Winner DD', 'Winner beats fees', 'Winner beats hold', 'Neighbours N', 'Median neighbour fitness', 'Median neighbour sealed', 'Neighbours beat fees on sealed', 'Neighbours beat hold after fees', 'Median neighbour DD', 'Worst neighbour DD'],
      [res.cost.base, res.cost.taker, res.cost.taker2x].map(function (c) {
        return [c.label, pctCell(c.winner.tune), pctCell(c.winner.prove), pctCell(c.winner.sealed), pctCell(c.winner.fitness),
                pctCell(c.winner.hold), pctCell(c.winner.dd), yesNo(c.winner.beats_fees), yesNo(c.winner.beats_hold),
                c.neighbours.n, pctCell(c.neighbours.median_fitness), pctCell(c.neighbours.median_sealed),
                c.neighbours.beat_fees + '/' + c.neighbours.n, c.neighbours.beat_both + '/' + c.neighbours.n,
                pctCell(c.neighbours.median_dd), pctCell(c.neighbours.worst_dd)];
      })));
    L.push('');
    L.push('Cost attack result: winner beats fees and hold at taker fees: ' + yesNo(res.cost.taker.winner_pass) +
      '; at taker fees with doubled slippage: ' + yesNo(res.cost.taker2x.winner_pass) +
      '; neighbour median fitness stays positive at taker fees: ' + yesNo(res.cost.taker.median_pass) +
      ' and with doubled slippage: ' + yesNo(res.cost.taker2x.median_pass) + '. Pass: ' + (res.cost.pass ? 'yes' : 'no') + '.');
    L.push('');

    // ---- test 5 ----
    L.push('### Test 5: sealed win split (up weeks and down weeks)');
    L.push('');
    L.push('Source: ' + res.weeks.source + '. Sealed block: ' + shortDate(res.sealed_reference.start_utc || '') + ' .. ' +
      shortDate(res.sealed_reference.end_utc || '') + '. Total weekly P&L: ' + (res.weeks.total_pnl >= 0 ? '+' : '') + res.weeks.total_pnl.toFixed(2) + ' dollars over ' +
      res.weeks.weeks + ' weeks (' + res.weeks.positive_weeks + ' positive, ' + res.weeks.negative_weeks + ' negative, ' +
      res.weeks.flat_weeks + ' flat).');
    L.push('');
    L.push(table(
      ['Market week direction', 'Weeks', 'Total P&L ($)', 'Median week return', 'Worst week', 'Best week', 'Share of total P&L'],
      [
        ['Up weeks (median coin return > 0)', res.weeks.up.n, res.weeks.up.total_pnl.toFixed(2), pctCell(res.weeks.up.median_week_return), pctCell(res.weeks.up.worst_week_return), pctCell(res.weeks.up.best_week_return), res.weeks.up.share_of_total_pnl_pct === null ? 'n/a' : res.weeks.up.share_of_total_pnl_pct.toFixed(1) + '%'],
        ['Down weeks (median coin return < 0)', res.weeks.down.n, res.weeks.down.total_pnl.toFixed(2), pctCell(res.weeks.down.median_week_return), pctCell(res.weeks.down.worst_week_return), pctCell(res.weeks.down.best_week_return), res.weeks.down.share_of_total_pnl_pct === null ? 'n/a' : res.weeks.down.share_of_total_pnl_pct.toFixed(1) + '%']
      ].concat(res.weeks.unknown.n ? [['Unknown market direction', res.weeks.unknown.n, res.weeks.unknown.total_pnl.toFixed(2), pctCell(res.weeks.unknown.median_week_return), pctCell(res.weeks.unknown.worst_week_return), pctCell(res.weeks.unknown.best_week_return), res.weeks.unknown.share_of_total_pnl_pct === null ? 'n/a' : res.weeks.unknown.share_of_total_pnl_pct.toFixed(1) + '%']] : [])));
    L.push('');
    L.push('Best weeks (top 5 of ' + res.weeks.weeks + '):');
    L.push('');
    L.push(table(
      ['Week starting (UTC)', 'Market return', 'Winner return', 'P&L ($)'],
      res.weeks.top_weeks.map(function (w) {
        return [shortDate(iso(w.week_start)), pctCell(w.market_return_pct), pctCell(w.return_pct), (w.pnl >= 0 ? '+' : '') + w.pnl.toFixed(2)];
      })));
    L.push('');
    L.push('Concentration: top 1 week made ' + (res.weeks.top1_share_pct === null ? 'n/a' : res.weeks.top1_share_pct.toFixed(1) + '%') +
      ' of the sealed gain, top 3 weeks ' + (res.weeks.top3_share_pct === null ? 'n/a' : res.weeks.top3_share_pct.toFixed(1) + '%') +
      ', top 5 weeks ' + (res.weeks.top5_share_pct === null ? 'n/a' : res.weeks.top5_share_pct.toFixed(1) + '%') +
      '. Median week return ' + pctCell(res.weeks.median_week_return) + '. Positive weeks: ' + res.weeks.positive_weeks + '/' + res.weeks.weeks + '. ' +
      (res.weeks.top3_share_pct !== null && res.weeks.top3_share_pct >= 80
        ? '**All of the gain came from a handful of good weeks.** The top 3 weeks made ' +
          (res.weeks.top3_pnl >= 0 ? '+' : '') + res.weeks.top3_pnl.toFixed(2) + ' dollars while the whole sealed block made ' +
          (res.weeks.total_pnl >= 0 ? '+' : '') + res.weeks.total_pnl.toFixed(2) + ' dollars; the other ' +
          (res.weeks.weeks - 3) + ' weeks together made ' + (res.weeks.total_pnl - res.weeks.top3_pnl >= 0 ? '+' : '') +
          (res.weeks.total_pnl - res.weeks.top3_pnl).toFixed(2) + ' dollars.'
        : (res.weeks.pass ? 'The gain is spread over many weeks, not a handful.' : 'The week split gate did not pass; see the table.')) +
      ' Pass: ' + (res.weeks.pass ? 'yes' : 'no') + '.');
    L.push('');
  }
  return L.join('\n');
}

function winnerName(res) {
  return res.rule + ' ' + res.market + ' ' + (res.timeframe || '') + ' (' + res.run_id + ')';
}

module.exports = {
  DEFAULT_SEEDS, DEFAULT_POPULATION, DRAWDOWN_LIMIT, TOP3_SHARE_LIMIT, MIN_POSITIVE_WEEKS,
  makeEvaluator, randomSplit, altCuts, widerNeighbours, testSeeds, testSplits, testNeighbours, testCost, testWeeks,
  weeklyFromCurve, weeklyFromTrades, attachMarket, weeksSummary, neighbourStats, decideVerdict, runAttack,
  buildMarkdown, weekStartSec, defaultWorkers
};
