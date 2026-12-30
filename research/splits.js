/* Time blocks for the research loop. READ ONLY research helper.
 *
 * Each data set is cut by time into three blocks:
 *   tune  = oldest half      (the loop reads it to search)
 *   prove = the next quarter (the loop reads it to check the fit)
 *   sealed = the last quarter (the loop NEVER reads it; a separate command opens it once)
 *
 * The search runner receives only a visible copy of the data, cut at the end
 * of the prove block (see visibleDay / visibleTrend). The sealed candles are
 * not in memory of the search at all, so the search cannot peek at them.
 */
'use strict';

const DAY_MS = 900;          // 15m candle
const H4_MS = 4 * 3600;      // 4h candle
const DAY_WARMUP = 24 * 3600; // first day of 15m data is warm-up (trigger history)

function iso(ts) {
  return new Date(ts * 1000).toISOString().replace('.000Z', 'Z');
}

/* Cut [t0, t1] into tune, prove, sealed. Half, then a quarter, then a quarter. */
function makeSplits(t0, t1) {
  if (!(t1 > t0)) { throw new Error('empty data range'); }
  const span = t1 - t0;
  const tuneEnd = Math.floor(t0 + span / 2);
  const proveEnd = Math.floor(t0 + span * 3 / 4);
  return {
    tune: { start: t0, end: tuneEnd },
    prove: { start: tuneEnd, end: proveEnd },
    sealed: { start: proveEnd, end: t1 },
    tune_end: tuneEnd, prove_end: proveEnd
  };
}

/* Day rule time axis: close time of each 15m candle (t + 900).
 * The first day of 15m candles is warm-up and is not part of any block. */
function dayAxis(bars15) {
  if (!bars15.length) { throw new Error('no 15m candles'); }
  const t0 = bars15[0].t + DAY_MS + DAY_WARMUP;
  const t1 = bars15[bars15.length - 1].t + DAY_MS;
  return { t0: t0, t1: t1 };
}

/* Forex ORB rule time axis: close time of each 15m bar (t + 900). */
function orbAxis(series) {
  let t0 = Infinity, t1 = -Infinity;
  for (const s of series) {
    for (const b of s.bars) {
      const closeT = b.t + DAY_MS;
      if (closeT < t0) { t0 = closeT; }
      if (closeT > t1) { t1 = closeT; }
    }
  }
  if (!isFinite(t0)) { throw new Error('no candles'); }
  return { t0: t0, t1: t1 };
}

/* Visible copy for ORB: drop every 15m candle that closes after `cutoff`. */
function visibleOrb(seriesList, cutoff) {
  return seriesList.map(function (s) {
    return {
      key: s.key, label: s.label, pair: s.pair, spread_pips: s.spread_pips,
      bars: s.bars.filter(function (b) { return b.t + DAY_MS <= cutoff; })
    };
  });
}

/* Cross-sectional momentum time axis: UTC daily bars aggregated from 15m
 * (day start t, close t + 86400). */
function xsecAxis(dataset) {
  let t0 = Infinity, t1 = -Infinity;
  for (const c of dataset.coins) {
    for (const b of c.bars) {
      if (b.t < t0) { t0 = b.t; }
      if (b.t + 86400 > t1) { t1 = b.t + 86400; }
    }
  }
  if (!isFinite(t0)) { throw new Error('no candles'); }
  return { t0: t0, t1: t1 };
}

/* Visible copy for the xsec search: keep only daily coins whose UTC day has
 * closed by `cutoff`; keep filter bars stamped strictly before `cutoff`. */
function visibleXsec(dataset, cutoff) {
  return {
    coins: dataset.coins.map(function (c) {
      return { key: c.key, label: c.label,
        bars: c.bars.filter(function (b) { return b.t + 86400 <= cutoff; }) };
    }),
    spy: dataset.spy.filter(function (b) { return b.t < cutoff; }),
    btc: dataset.btc.filter(function (b) { return b.t < cutoff; })
  };
}

/* Trend rule time axis: the bar timestamps the trend engine uses (bar close). */
function trendAxis(series) {
  let t0 = Infinity, t1 = -Infinity;
  for (const s of series) {
    for (const b of s.bars) {
      if (b.t < t0) { t0 = b.t; }
      if (b.t > t1) { t1 = b.t; }
    }
  }
  if (!isFinite(t0)) { throw new Error('no candles'); }
  return { t0: t0, t1: t1 };
}

/* Visible copy for the search: drop every 15m candle that closes after
 * `cutoff` and every 4h candle that closes after `cutoff`. */
function visibleDay(dataset, cutoff) {
  const out = {};
  for (const pair of Object.keys(dataset)) {
    const d = dataset[pair];
    out[pair] = {
      bars15: d.bars15.filter(function (b) { return b.t + DAY_MS <= cutoff; }),
      bars4: d.bars4.filter(function (b) { return b.t + H4_MS <= cutoff; })
    };
  }
  return out;
}

/* Visible copy for the trend rule: drop bars stamped after `cutoff`. */
function visibleTrend(seriesList, cutoff) {
  return seriesList.map(function (s) {
    return { key: s.key, label: s.label, bars: s.bars.filter(function (b) { return b.t <= cutoff; }) };
  });
}

/* Highest candle time still present in a visible data set (for the no-peek test). */
function maxVisibleTime(rule, dataset) {
  let hi = -Infinity;
  if (rule === 'day') {
    for (const pair of Object.keys(dataset)) {
      for (const b of dataset[pair].bars15) { hi = Math.max(hi, b.t + DAY_MS); }
      for (const b of dataset[pair].bars4) { hi = Math.max(hi, b.t + H4_MS); }
    }
  } else if (rule === 'orb') {
    for (const s of dataset) {
      for (const b of s.bars) { hi = Math.max(hi, b.t + DAY_MS); }
    }
  } else if (rule === 'xsec') {
    for (const c of dataset.coins) {
      for (const b of c.bars) { hi = Math.max(hi, b.t + 86400); }
    }
    for (const b of dataset.spy) { hi = Math.max(hi, b.t); }
    for (const b of dataset.btc) { hi = Math.max(hi, b.t); }
  } else {
    for (const s of dataset) {
      for (const b of s.bars) { hi = Math.max(hi, b.t); }
    }
  }
  return hi;
}

function blockLabels(splits) {
  return {
    tune: { start_utc: iso(splits.tune.start), end_utc: iso(splits.tune.end) },
    prove: { start_utc: iso(splits.prove.start), end_utc: iso(splits.prove.end) },
    sealed: { start_utc: iso(splits.sealed.start), end_utc: iso(splits.sealed.end) }
  };
}

module.exports = {
  DAY_MS, H4_MS, DAY_WARMUP, iso, makeSplits, dayAxis, orbAxis, trendAxis, xsecAxis, visibleDay, visibleOrb, visibleTrend, visibleXsec,
  maxVisibleTime, blockLabels
};
