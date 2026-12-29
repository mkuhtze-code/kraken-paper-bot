/* The strategy search loop: generate -> score -> keep the best slice -> breed.
 *
 * READ ONLY research logic. It proposes settings only; it never changes a bot.
 * The evaluate function is injected (the worker pool in run.js, or a fake one
 * in tests). The evaluator only ever sees the tune and prove data.
 *
 * Stop rule: after `generations` generations, or when the best fitness does
 * not improve for two generations in a row.
 */
'use strict';

const bounds = require('./bounds.js');
const scoring = require('./scoring.js');

function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a = (a + 0x6D2B79F5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function randomSettings(ruleId, rand) {
  const rule = bounds.getRule(ruleId);
  const out = {};
  for (const spec of rule.settings) {
    const vals = bounds.valuesOf(spec);
    out[spec.name] = vals[Math.floor(rand() * vals.length) % vals.length];
  }
  return out;
}

/* Change one or two settings of a parent by one small step (inside the bounds). */
function mutate(ruleId, parent, rand) {
  const rule = bounds.getRule(ruleId);
  const out = Object.assign({}, parent);
  const changes = [];
  const howMany = rand() < 0.3 && rule.settings.length > 1 ? 2 : 1;
  const idxs = [];
  while (idxs.length < howMany) {
    const k = Math.floor(rand() * rule.settings.length);
    if (idxs.indexOf(k) < 0) { idxs.push(k); }
  }
  idxs.sort(function (a, b) { return a - b; });
  for (const k of idxs) {
    const spec = rule.settings[k];
    const old = out[spec.name];
    let v = old;
    if (spec.type === 'choice') {
      const others = spec.values.filter(function (x) { return x !== old; });
      v = others[Math.floor(rand() * others.length) % others.length];
    } else {
      const span = Math.round((spec.max - spec.min) / spec.step);
      const cur = Math.round((old - spec.min) / spec.step);
      const ways = [];
      for (const d of [-1, 1]) {
        const nxt = cur + d;
        if (nxt >= 0 && nxt <= span) { ways.push(nxt); }
      }
      if (!ways.length) { continue; }
      const pick = ways[Math.floor(rand() * ways.length) % ways.length];
      v = bounds.checkSetting(ruleId, spec.name, spec.min + pick * spec.step);
    }
    if (v !== old) {
      out[spec.name] = v;
      changes.push(spec.name + ': ' + old + ' -> ' + v);
    }
  }
  return { settings: out, changes: changes };
}

function medianOfMap(map) {
  const vals = Object.keys(map || {}).map(function (k) { return map[k]; });
  return vals.length ? scoring.median(vals) : null;
}

function topCandidates(variants, k) {
  return variants.slice().sort(function (a, b) {
    if (b.fitness !== a.fitness) { return b.fitness - a.fitness; }
    return a.key < b.key ? -1 : 1;
  }).slice(0, k);
}

/* Run the loop. opts:
 *   rule, population, generations, seed,
 *   evaluate(variants) -> Promise<[{tune, prove}]> (aligned with input),
 *   holdTune, holdProve (maps pair -> buy&hold %),
 *   topK (plateau candidates, default 8), log(message)
 * Returns {variants, generations_run, stop_reason, best_per_generation,
 *          summary, plateau, proposed (variant or null), spike, spike_reason}.
 */
async function runSearch(opts) {
  const ruleId = opts.rule;
  const rule = bounds.getRule(ruleId);
  const population = opts.population;
  const maxGenerations = opts.generations;
  const rand = mulberry32(opts.seed || 1);
  const log = opts.log || function () {};
  const topK = opts.topK === undefined ? 8 : opts.topK;
  const all = new Map();     // key -> variant
  const ordered = [];        // every distinct variant, in the order tried
  let nextId = 1;

  function addVariant(gen, params, parent, changes, result) {
    const key = bounds.keyOf(ruleId, params);
    const v = {
      id: 'V' + String(nextId++).padStart(4, '0'), generation: gen, params: params, key: key,
      parent: parent || null, changes: changes,
      tune: result.tune, prove: result.prove, fitness: result.fitness
    };
    all.set(key, v);
    ordered.push(v);
    return v;
  }

  async function evaluateBatch(list, gen, parentOf, changesOf) {
    // list: [{params, parent, changes}] -> fetches only keys not evaluated yet
    const fresh = [];
    for (const item of list) {
      const key = bounds.keyOf(ruleId, item.params);
      if (all.has(key)) { continue; }
      fresh.push({ key: key, params: item.params, parent: item.parent, changes: item.changes });
    }
    if (!fresh.length) { return; }
    const results = await opts.evaluate(fresh.map(function (f) { return f.params; }));
    for (let i = 0; i < fresh.length; i++) {
      const r = results[i];
      const res = {
        tune: r.tune, prove: r.prove,
        fitness: scoring.combine(r.tune, r.prove).fitness
      };
      addVariant(gen, fresh[i].params, fresh[i].parent, fresh[i].changes, res);
    }
  }

  // ---- generation 0 ----
  const gen0 = [];
  const defaults = bounds.defaultSettings(ruleId);
  gen0.push({ params: defaults, parent: null, changes: ['seed: live demo settings (default for this rule)'] });
  let guard0 = 0;
  // A small bounded space (for example the regime rule) can hold fewer
  // settings than `population`: then generation 0 is the whole space.
  while (gen0.length < population && guard0 < population * 100 + 1000) {
    guard0++;
    const s = randomSettings(ruleId, rand);
    const key = bounds.keyOf(ruleId, s);
    if (all.has(key) || gen0.some(function (g) { return bounds.keyOf(ruleId, g.params) === key; })) { continue; }
    gen0.push({ params: s, parent: null, changes: ['random start'] });
  }
  await evaluateBatch(gen0, 0, null, null);
  log('generation 0: ' + all.size + ' variants scored');

  let generation = 0;
  let bestBefore = Math.max.apply(null, ordered.map(function (v) { return v.fitness; }));
  let stall = 0;
  const bestPerGeneration = [scoring.round(bestBefore)];
  let stopReason = 'fixed number of generations reached';

  while (generation + 1 < maxGenerations) {
    generation++;
    const ranked = topCandidates(ordered, ordered.length);
    const eliteCount = Math.max(8, Math.min(population - 1, Math.round(population * 0.15)));
    const elites = ranked.slice(0, eliteCount);
    const children = [];
    let guard = 0;
    while (elites.length + children.length < population && guard < population * 40) {
      guard++;
      const parent = elites[Math.floor(rand() * elites.length) % elites.length];
      const mut = mutate(ruleId, parent.params, rand);
      if (!mut.changes.length) { continue; }
      const key = bounds.keyOf(ruleId, mut.settings);
      if (all.has(key) || children.some(function (c) { return bounds.keyOf(ruleId, c.params) === key; })) { continue; }
      children.push({ params: mut.settings, parent: parent.id, changes: mut.changes });
    }
    if (!children.length) {
      stopReason = 'the whole bounded space was tried';
      generation--;
      break;
    }
    await evaluateBatch(children, generation, null, null);
    log('generation ' + generation + ': ' + children.length + ' new variants scored (best kept: ' + elites.length + ')');

    let bestNow = -Infinity;
    for (const v of ordered) { if (v.fitness > bestNow) { bestNow = v.fitness; } }
    bestPerGeneration.push(scoring.round(bestNow));
    if (bestNow > bestBefore + 1e-9) { stall = 0; } else { stall++; }
    bestBefore = bestNow;
    if (stall >= 2) {
      stopReason = 'no improvement for two generations';
      break;
    }
  }

  // ---- plateau check: evaluate one-step neighbours of the best candidates ----
  // Candidates are fixed BEFORE the neighbours are added (a neighbour must not
  // push its own parent out of the candidate list).
  const cands = topCandidates(ordered, topK);
  const nbItems = [];
  for (const cand of cands) {
    if (cand.fitness <= 0) { continue; }
    for (const nb of scoring.neighboursOf(ruleId, cand.params)) {
      const key = bounds.keyOf(ruleId, nb.settings);
      if (all.has(key) || nbItems.some(function (x) { return bounds.keyOf(ruleId, x.params) === key; })) { continue; }
      nbItems.push({ params: nb.settings, parent: cand.id, changes: ['plateau neighbour of ' + cand.id, nb.changed] });
    }
  }
  if (nbItems.length) {
    await evaluateBatch(nbItems, 'plateau', null, null);
    log('plateau check: ' + nbItems.length + ' neighbour variants scored');
  }
  const pick = scoring.pickPlateau(ruleId, cands, all, 0);

  // ---- population summaries (owner's rule: the distribution, not the top row) ----
  // Hold maps may be filled by the evaluator while it runs, so read them now.
  const holdTuneMap = (opts.holds && opts.holds.tune) || opts.holdTune || {};
  const holdProveMap = (opts.holds && opts.holds.prove) || opts.holdProve || {};
  opts.holdTune = holdTuneMap;
  opts.holdProve = holdProveMap;
  const holdTuneMed = medianOfMap(holdTuneMap);
  const holdProveMed = medianOfMap(holdProveMap);
  const tuneSummary = scoring.summarise(ordered.map(function (v) {
    return { value: v.tune.score, dd: v.tune.dd, variant: v };
  }), holdTuneMed);
  const proveSummary = scoring.summarise(ordered.map(function (v) {
    return { value: v.prove.score, dd: v.prove.dd, variant: v };
  }), holdProveMed);
  const fitnessSummary = scoring.summarise(ordered.map(function (v) {
    return { value: v.fitness, dd: Math.max(v.tune.dd, v.prove.dd), variant: v };
  }), Math.min(holdTuneMed === null ? -Infinity : holdTuneMed, holdProveMed === null ? -Infinity : holdProveMed),
  function (e) {
    return e.variant.tune.score > holdTuneMed && e.variant.prove.score > holdProveMed;
  });
  if (holdTuneMed !== null) {
    // Show the pair of holding returns in the fitness view's hold_score field.
    fitnessSummary.hold_score = scoring.round(holdTuneMed);
    fitnessSummary.hold_tune = scoring.round(holdTuneMed);
    fitnessSummary.hold_prove = scoring.round(holdProveMed);
  }

  // Optional breakdown by entry fee model (taker vs maker) when the rule has one.
  function feeBreakdown(mode) {
    const rows = ordered.filter(function (v) { return v.params && v.params.fee_mode === mode; });
    if (!rows.length) { return null; }
    const fit = rows.map(function (v) { return v.fitness; });
    const holdBoth = holdTuneMed === null ? 0 : rows.filter(function (v) {
      return v.tune.score > holdTuneMed && v.prove.score > holdProveMed;
    }).length;
    return {
      n: rows.length,
      median_tune: scoring.round(scoring.median(rows.map(function (v) { return v.tune.score; }))),
      median_prove: scoring.round(scoring.median(rows.map(function (v) { return v.prove.score; }))),
      median_fitness: scoring.round(scoring.median(fit)),
      best_fitness: scoring.round(Math.max.apply(null, fit)),
      beat_fees: fit.filter(function (x) { return x > 0; }).length,
      beat_hold_both: holdBoth, beat_hold_both_share: scoring.round(holdBoth / rows.length, 4)
    };
  }
  let byFeeMode = null;
  if (bounds.specFor(ruleId, 'fee_mode')) {
    byFeeMode = { taker: feeBreakdown('taker'), maker: feeBreakdown('maker') };
  }

  const winner = pick.chosen;
  return {
    rule: ruleId, market: opts.market, seed: opts.seed,
    population_per_generation: population, max_generations: maxGenerations,
    generations_run: generation + 1, stop_reason: stopReason,
    best_per_generation: bestPerGeneration,
    variants_tried: ordered.length,
    variants: ordered,
    summary: { tune: tuneSummary, prove: proveSummary, fitness: fitnessSummary },
    by_fee_mode: byFeeMode,
    holds: { tune: holdTuneMap, prove: holdProveMap },
    top: topCandidates(ordered, 10).map(function (v) {
      return { id: v.id, fitness: scoring.round(v.fitness), tune: scoring.round(v.tune.score),
               prove: scoring.round(v.prove.score), params: v.params };
    }),
    plateau: {
      candidates_checked: pick.good.map(function (r) {
        return { id: r.variant.id, fitness: scoring.round(r.variant.fitness),
                 tune: scoring.round(r.variant.tune.score), prove: scoring.round(r.variant.prove.score),
                 neighbours: r.neighbours, good_neighbours: r.good_neighbours, broad: r.broad,
                 bad: r.bad.slice(0, 6), missing: r.missing.slice(0, 6),
                 plateau_median: scoring.round(r.plateau_median), params: r.variant.params };
      }),
      spike: pick.spike, reason: pick.reason,
      chosen_id: winner ? winner.id : null,
      chosen_params: winner ? winner.params : null
    },
    proposed: winner ? {
      id: winner.id, params: winner.params,
      score: scoring.round(winner.fitness), tune: scoring.round(winner.tune.score),
      prove: scoring.round(winner.prove.score),
      neighbours: pick.good.filter(function (r) { return r.variant === winner; })[0]
    } : null
  };
}

module.exports = { mulberry32, randomSettings, mutate, runSearch, topCandidates, medianOfMap };
