/* Scoring and the plateau pick for the research loop. READ ONLY research helper.
 *
 * The owner's rule: judge the population's distribution, not the top row.
 *   * A variant's return on a block is the MEDIAN return over the coins in
 *     the market (one lucky coin cannot carry it).
 *   * A variant's fitness = min(tune return, prove return): it must be good
 *     on both blocks the loop is allowed to read.
 *   * The run summary reports the whole population: median, 10th and 90th
 *     percentile, best, worst, how many beat fees, how many beat holding, and
 *     the worst drawdown of the variant that sits at the median.
 *   * The proposed setting is NOT the top row. It is the centre of a broad
 *     cluster: the variant plus its neighbours one step away on every side
 *     must all be good (fitness > 0). A spike that stands alone is rejected.
 */
'use strict';

const bounds = require('./bounds.js');

function quantile(sorted, q) {
  if (!sorted.length) { return null; }
  if (sorted.length === 1) { return sorted[0]; }
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos), hi = Math.ceil(pos);
  if (lo === hi) { return sorted[lo]; }
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

function median(values) {
  const s = values.slice().sort(function (a, b) { return a - b; });
  return quantile(s, 0.5);
}

function round(x, digits) {
  if (x === null || x === undefined || !isFinite(x)) { return null; }
  const f = Math.pow(10, digits === undefined ? 4 : digits);
  return Math.round(x * f) / f;
}

/* Turn one variant's per-coin block results into one block score. */
function blockResult(coins) {
  const rets = coins.map(function (c) { return c.return_pct; });
  const dds = coins.map(function (c) { return c.max_drawdown_pct; });
  return {
    score: median(rets),                 // median return over the coins
    dd: dds.length ? Math.max.apply(null, dds) : 0.0, // worst drawdown over the coins
    trades: coins.reduce(function (a, c) { return a + c.trades; }, 0),
    coins: coins.map(function (c) {
      return { pair: c.pair, return_pct: round(c.return_pct), max_drawdown_pct: round(c.max_drawdown_pct),
               trades: c.trades, fees_paid: round(c.fees_paid, 2), funding_paid: round(c.funding_paid || 0, 2) };
    })
  };
}

/* Combine tune and prove into one fitness = min(tune, prove). */
function combine(tune, prove) {
  const fitness = Math.min(tune.score, prove.score);
  return { fitness: fitness };
}

/* Population summary of one list of entries {value, dd, variant}.
 *   value   = the return after fees of each variant on this view (tune,
 *             prove, or fitness = min(tune, prove));
 *   dd      = the drawdown shown for that variant on this view;
 *   holdScore = median buy-and-hold return of the coins on this view;
 *   beatHoldFn(entry) = true when the variant beats holding (default: value > holdScore).
 * The median variant is the one whose value is nearest the median (lower first). */
function summarise(entries, holdScore, beatHoldFn) {
  const n = entries.length;
  if (!n) {
    return { n: 0, median: null, p10: null, p90: null, spread: null, best: null, worst: null,
             beat_fees: 0, beat_fees_share: null, beat_hold: 0, beat_hold_share: null,
             median_variant_dd: null, worst_drawdown: null, hold_score: round(holdScore) };
  }
  const sorted = entries.slice().sort(function (a, b) { return a.value - b.value; });
  const vals = sorted.map(function (e) { return e.value; });
  const p10 = quantile(vals, 0.1), p90 = quantile(vals, 0.9);
  const mid = quantile(vals, 0.5);
  let medianEntry = sorted[0];
  let bestGap = Infinity;
  for (const e of sorted) {
    const gap = Math.abs(e.value - mid);
    if (gap < bestGap) { bestGap = gap; medianEntry = e; }
  }
  let beatFees = 0, beatHold = 0, worstDd = 0;
  for (const e of entries) {
    if (e.value > 0) { beatFees++; }
    if (beatHoldFn ? beatHoldFn(e) : (holdScore === null || holdScore === undefined || e.value > holdScore)) { beatHold++; }
    if (e.dd > worstDd) { worstDd = e.dd; }
  }
  return {
    n: n,
    median: round(mid), p10: round(p10), p90: round(p90), spread: round(p90 - p10),
    best: round(vals[n - 1]), worst: round(vals[0]),
    beat_fees: beatFees, beat_fees_share: round(beatFees / n, 4),
    beat_hold: beatHold, beat_hold_share: round(beatHold / n, 4),
    median_variant_dd: round(medianEntry.dd), worst_drawdown: round(worstDd),
    hold_score: round(holdScore)
  };
}

/* One-step neighbours of a setting set: for each numeric setting, one step
 * down and one step up (when inside the bounds); for each choice setting,
 * every other value. Returns [{settings, changed}] in a stable order. */
function neighboursOf(ruleId, settings) {
  const rule = bounds.getRule(ruleId);
  const out = [];
  for (const spec of rule.settings) {
    if (spec.type === 'choice') {
      for (const v of spec.values) {
        if (v === settings[spec.name]) { continue; }
        const s = Object.assign({}, settings);
        s[spec.name] = v;
        out.push({ settings: s, changed: spec.name + ': ' + settings[spec.name] + ' -> ' + v });
      }
    } else {
      for (const dir of [-1, 1]) {
        const raw = settings[spec.name] + dir * spec.step;
        if (raw < spec.min - 1e-12 || raw > spec.max + 1e-12) { continue; }
        const v = bounds.checkSetting(ruleId, spec.name, raw);
        if (v === settings[spec.name]) { continue; }
        const s = Object.assign({}, settings);
        s[spec.name] = v;
        out.push({ settings: s, changed: spec.name + ': ' + settings[spec.name] + ' -> ' + v });
      }
    }
  }
  return out;
}

/* Pick the proposed setting from the centre of a broad cluster of good
 * settings. `all` is a Map key -> evaluated variant (with .fitness and
 * .params). `candidates` are the best variants to inspect (good ones first).
 * A candidate wins only if itself and EVERY one-step neighbour in `all` have
 * fitness > 0. Returns {chosen, spike, good: [...], reason}. */
function pickPlateau(ruleId, candidates, all, goodThreshold) {
  const good = goodThreshold === undefined ? 0 : goodThreshold;
  const rows = [];
  for (const cand of candidates) {
    if (!cand || cand.fitness <= good) { continue; }
    const nbs = neighboursOf(ruleId, cand.params);
    let goodCount = 0;
    const missing = [];
    const bad = [];
    const vals = [cand.fitness];
    for (const nb of nbs) {
      const found = all.get(bounds.keyOf(ruleId, nb.settings));
      if (!found) { missing.push(nb.changed); continue; }
      if (found.fitness > good) { goodCount++; vals.push(found.fitness); }
      else { bad.push(nb.changed + ' (' + found.fitness.toFixed(2) + '%)'); }
    }
    rows.push({
      variant: cand, key: bounds.keyOf(ruleId, cand.params), neighbours: nbs.length,
      good_neighbours: goodCount, missing: missing, bad: bad,
      broad: nbs.length > 0 && goodCount === nbs.length,
      plateau_median: median(vals)
    });
  }
  const broad = rows.filter(function (r) { return r.broad; });
  if (broad.length) {
    broad.sort(function (a, b) {
      if (b.plateau_median !== a.plateau_median) { return b.plateau_median - a.plateau_median; }
      return b.variant.fitness - a.variant.fitness;
    });
    const win = broad[0];
    return {
      chosen: win.variant, spike: false, good: broad,
      reason: 'Centre of a broad cluster: all ' + win.neighbours + ' one-step neighbours are good too ' +
        '(plateau median ' + win.plateau_median.toFixed(2) + '%).'
    };
  }
  return {
    chosen: null, spike: rows.length > 0, good: rows,
    reason: rows.length
      ? 'No broad cluster: the best settings stand alone (a spike). ' +
        'The best candidate has ' + rows[0].good_neighbours + ' of ' + rows[0].neighbours +
        ' neighbours good' + (rows[0].bad.length ? '; bad: ' + rows[0].bad.slice(0, 3).join(', ') : '') +
        (rows[0].missing.length ? '; missing: ' + rows[0].missing.slice(0, 3).join(', ') : '') +
        '. No proposal is written.'
      : 'No setting made money after fees on both the tune and the prove block. No proposal is written.'
  };
}

module.exports = { quantile, median, round, blockResult, combine, summarise, neighboursOf, pickPlateau };
