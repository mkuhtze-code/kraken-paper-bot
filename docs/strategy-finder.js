/* Strategy Finder shared logic (browser, Node server job and tests).
 *
 * Pure functions only: no DOM, no fetch, no GitHub calls.
 *
 * Honest gate: a strategy is a winner only when EVERY block passes:
 *   * at least 10 trades
 *   * profit factor above 1
 *   * total return after fees above 0
 *   * median trade after fees above 0
 * Fees, slippage and next-open fills come from the backtest engine.
 *
 * The aggressiveness level sets money risk, leverage cap and the drawdown
 * pause only. It never changes the pass gate, so Aggressive cannot let a
 * losing rule through.
 */
(function (global) {
  'use strict';

  var MIN_TRADES = 10;
  var UNSEEN_SLICES = 3;
  var Agg = global.Aggressiveness;
  if (!Agg && typeof require === 'function') { try { Agg = require('./aggressiveness.js'); } catch (e) { Agg = null; } }

  var LEVELS = [
    { id: 'conservative', label: 'Conservative', risk_pct: 0.005, leverage: 1, drawdown_pause_pct: 10,
      note: '0.5% risk per trade, 1x leverage, pauses at 10% drawdown.' },
    { id: 'balanced', label: 'Balanced', risk_pct: 0.01, leverage: 1, drawdown_pause_pct: 25,
      note: '1% risk per trade, 1x leverage, pauses at 25% drawdown.' },
    { id: 'aggressive', label: 'Aggressive', risk_pct: 0.02, leverage: 2, drawdown_pause_pct: 40,
      note: '2% risk per trade, leverage up to 2x (never above the bot ceiling), pauses at 40% drawdown.' }
  ];
  var BY_ID = {};
  LEVELS.forEach(function (l) { BY_ID[l.id] = l; });

  function levelId(level) {
    var key = String(level == null ? '' : level).trim().toLowerCase();
    return BY_ID[key] ? key : 'balanced';
  }

  /* Aggressiveness mapping used by the finder, bot create/edit and tests. */
  function aggressiveness(level, opts) {
    opts = opts || {};
    var l = BY_ID[levelId(level)];
    var cap = Number(opts.leverage_max != null ? opts.leverage_max : (opts.max_leverage != null ? opts.max_leverage : 5));
    if (!isFinite(cap) || cap < 1) { cap = 5; }
    var ceiling = l.id === 'aggressive' ? Math.min(2, cap) : Math.min(1, cap);
    var lev = Math.min(l.leverage, ceiling);
    if (!(lev >= 1)) { lev = 1; }
    return {
      level: l.id, label: l.label,
      risk_pct: l.risk_pct, risk_pct_100: l.risk_pct * 100,
      risk_mode: 'pct', risk_value: l.risk_pct,
      leverage: lev, leverage_max: ceiling,
      drawdown_pause_pct: l.drawdown_pause_pct,
      summary: l.label + ' \u00b7 ' + (l.risk_pct * 100).toFixed(1) + '% risk \u00b7 ' + lev +
        'x leverage \u00b7 pauses at ' + l.drawdown_pause_pct + '% drawdown',
      note: l.note
    };
  }
  function levels() {
    return LEVELS.map(function (l) {
      return { id: l.id, label: l.label, risk_pct: l.risk_pct, risk_pct_100: l.risk_pct * 100,
        leverage: l.leverage, drawdown_pause_pct: l.drawdown_pause_pct, note: l.note };
    });
  }

  function median(values) {
    var list = (values || []).filter(function (v) { return isFinite(v); }).slice().sort(function (a, b) { return a - b; });
    if (!list.length) { return null; }
    var mid = (list.length - 1) / 2, lo = Math.floor(mid), hi = Math.ceil(mid);
    return lo === hi ? list[lo] : (list[lo] + list[hi]) / 2;
  }

  /* Same reject test as docs/backtest-search.js. Returns null when passed. */
  function sliceReject(m) {
    if (!m) { return 'no result'; }
    if (!(Number(m.trades) >= MIN_TRADES)) {
      return 'too few trades: ' + (Number(m.trades) || 0) + ' (need ' + MIN_TRADES + ')';
    }
    var pf = m.profit_factor;
    if (pf === null || pf === undefined || !isFinite(pf)) {
      return 'profit factor not defined (no losing trades)';
    }
    if (!(Number(pf) > 1)) {
      return 'profit factor ' + Number(pf).toFixed(2) + ' is not above 1 (does not make money after fees)';
    }
    if (!(Number(m.total_return_pct) > 0)) {
      return 'total return after fees is not above 0 (' + Number(m.total_return_pct).toFixed(2) + '%)';
    }
    if (!(Number(m.median_trade_pct) > 0)) {
      return 'median trade after fees is not above 0 (' + Number(m.median_trade_pct).toFixed(2) + '%)';
    }
    return null;
  }
  function passesSlice(m) { return sliceReject(m) === null; }

  /* Candidate shapes accepted:
     { slices: [{name, metrics} | {name, ...metrics}], holdout: metrics }
     or { blocks: {tune, prove, unseen_slices, holdout} }.
     Every block must pass. The holdout is checked too. */
  function collectSlices(cand) {
    var out = [];
    if (!cand) { return out; }
    function add(name, obj) {
      if (!obj) { return; }
      var metrics = obj.metrics ? obj.metrics : obj;
      out.push({ name: name || obj.name || 'Slice', metrics: metrics });
    }
    if (cand.slices && cand.slices.length) {
      cand.slices.forEach(function (s, i) { add(s && s.name ? s.name : ('Slice ' + (i + 1)), s); });
    }
    if (cand.blocks) {
      if (cand.blocks.tune) { add('Tune', cand.blocks.tune); }
      if (cand.blocks.prove) { add('Prove', cand.blocks.prove); }
      (cand.blocks.unseen_slices || []).forEach(function (s, i) {
        add(s && s.name ? s.name : ('Unseen slice ' + (i + 1)), s);
      });
      if (cand.blocks.holdout) { add('Holdout', cand.blocks.holdout); }
    }
    if (cand.tune) { add('Tune', cand.tune); }
    if (cand.prove) { add('Prove', cand.prove); }
    if (cand.unseen_slices && cand.unseen_slices.length) {
      cand.unseen_slices.forEach(function (s, i) { add(s && s.name ? s.name : ('Unseen slice ' + (i + 1)), s); });
    }
    if (cand.holdout) { add('Holdout', cand.holdout); }
    if (cand.unseen && !cand.holdout && !cand.unseen_slices) { add('Holdout', cand.unseen); }
    if (cand.test && !cand.holdout) { add('Holdout', cand.test); }
    return out;
  }

  /* Check every slice and the holdout. Returns the first failed slice and why. */
  function evaluateCandidate(cand) {
    var slices = collectSlices(cand);
    if (!slices.length) { return { passed: false, failed_slice: 'All slices', reason: 'no slices to test', slices: [] }; }
    for (var i = 0; i < slices.length; i++) {
      var why = sliceReject(slices[i].metrics);
      if (why) {
        return { passed: false, failed_slice: slices[i].name, reason: why, slices: slices };
      }
    }
    return { passed: true, failed_slice: null, reason: null, slices: slices };
  }

  function metricOf(m, key) {
    if (!m) { return null; }
    var v = m[key];
    if (v === undefined && m.metrics) { v = m.metrics[key]; }
    return v === undefined ? null : v;
  }
  function unseenReturn(c) {
    var v = metricOf(c, 'unseen_return_pct');
    if (v !== null) { return Number(v) || 0; }
    var h = c && c.holdout ? (c.holdout.metrics || c.holdout) : (c && c.test ? c.test : null);
    v = metricOf(h, 'total_return_pct');
    if (v !== null) { return Number(v) || 0; }
    var b = c && c.blocks ? c.blocks : null;
    if (b && b.holdout) { return Number(b.holdout.total_return_pct) || 0; }
    return 0;
  }
  function unseenMetric(c, key) {
    var v = metricOf(c, key);
    if (v !== null) { return v; }
    var h = c && c.holdout ? (c.holdout.metrics || c.holdout) : (c && c.test ? c.test : null);
    v = metricOf(h, key);
    if (v !== null) { return v; }
    if (c && c.blocks && c.blocks.holdout) { return c.blocks.holdout[key]; }
    return null;
  }

  /* Rank winners: unseen-slice return first, then profit factor, then
     shallower worst drawdown, then more trades. */
  function compareWinners(a, b) {
    var ar = unseenReturn(a), br = unseenReturn(b);
    if (ar !== br) { return br - ar; }
    var ap = unseenMetric(a, 'profit_factor'), bp = unseenMetric(b, 'profit_factor');
    ap = (ap === null || ap === undefined || !isFinite(ap)) ? -Infinity : Number(ap);
    bp = (bp === null || bp === undefined || !isFinite(bp)) ? -Infinity : Number(bp);
    if (ap !== bp) { return bp - ap; }
    var ad = Number(unseenMetric(a, 'max_drawdown_pct')) || 0;
    var bd = Number(unseenMetric(b, 'max_drawdown_pct')) || 0;
    if (ad !== bd) { return ad - bd; }
    return (Number(unseenMetric(b, 'trades')) || 0) - (Number(unseenMetric(a, 'trades')) || 0);
  }
  function rankWinners(list) {
    return (list || []).slice().sort(compareWinners);
  }
  /* Keep only candidates that pass every slice/holdout, then rank. */
  function selectWinners(candidates) {
    var passed = [];
    (candidates || []).forEach(function (c) {
      var check = evaluateCandidate(c);
      c.gate = check;
      if (check.passed) { passed.push(c); }
    });
    return rankWinners(passed);
  }

  /* Research split dates. Long histories use the research dev and holdout
     dates from index.json: tune = first half of dev, prove = second half of
     dev, unseen = holdout window. Series that only exist inside the holdout
     window (the 15m files) use the same half / quarter / quarter proportions
     on their own data range, so they still get honest tune, prove and unseen
     blocks instead of an empty test. */
  function iso(ts) { return new Date(ts * 1000).toISOString().slice(0, 10); }
  function splitUnseen(start, end, n) {
    var count = Math.max(1, n || UNSEEN_SLICES);
    var span = end - start + 1;
    var out = [];
    for (var i = 0; i < count; i++) {
      var s = start + Math.floor(span * i / count);
      var e = i === count - 1 ? end : (start + Math.floor(span * (i + 1) / count) - 1);
      if (e >= s) { out.push({ name: 'Unseen slice ' + (i + 1) + ' of ' + count, start: s, end: e }); }
    }
    return out;
  }
  function researchBlocks(splits, seriesStart, seriesEnd, slices) {
    var devStart = Number(splits.dev_start), devEnd = Number(splits.dev_end) + 1;
    var holdStart = Number(splits.holdout_start), holdEnd = Number(splits.holdout_end) + 1;
    var sStart = Number(seriesStart), sEnd = Number(seriesEnd) + 1;
    var tolerance = (devEnd - devStart) * 0.15;
    var coversDev = sStart <= devStart + tolerance && sEnd >= devEnd - tolerance;
    var mode = 'index';
    var tune, prove, unseen;
    if (coversDev) {
      var mid = Math.floor((devStart + devEnd) / 2);
      tune = { start: devStart, end: mid - 1, name: 'Tune' };
      prove = { start: mid, end: devEnd - 1, name: 'Prove' };
      unseen = { start: Math.max(holdStart, sStart), end: Math.min(holdEnd - 1, seriesEnd), name: 'Holdout' };
    } else {
      mode = 'series';
      var span = seriesEnd - seriesStart;
      var tuneEnd = Math.floor(seriesStart + span * 0.5);
      var proveEnd = Math.floor(seriesStart + span * 0.75);
      tune = { start: seriesStart, end: tuneEnd, name: 'Tune' };
      prove = { start: tuneEnd + 1, end: proveEnd, name: 'Prove' };
      unseen = { start: proveEnd + 1, end: seriesEnd, name: 'Holdout' };
    }
    if (!(unseen.end > unseen.start)) {
      unseen = { start: prove.end + 1, end: seriesEnd, name: 'Holdout' };
    }
    var unseenSlices = splitUnseen(unseen.start, unseen.end, slices || UNSEEN_SLICES);
    return { mode: mode, tune: tune, prove: prove, holdout: unseen, unseen_slices: unseenSlices,
      dates: { tune: iso(tune.start) + ' to ' + iso(tune.end), prove: iso(prove.start) + ' to ' + iso(prove.end),
        unseen: iso(unseen.start) + ' to ' + iso(unseen.end) } };
  }

  /* Exact settings text for a result row. Uses the same field labels as the
     settings search. */
  function exactSettings(strategyId, settings, isOrb, Search) {
    if (!settings) { return []; }
    if (Search && typeof Search.fieldSpec === 'function' && strategyId !== 'daytrade') {
      return Search.fieldSpec(!!isOrb, strategyId).map(function (f) {
        return { label: f.label, value: f.text(settings) };
      });
    }
    if (strategyId === 'daytrade') {
      return [
        { label: '4h filter average (bars)', value: String(settings.filter_ma) },
        { label: '4h filter slope (bars)', value: String(settings.filter_slope_lb) },
        { label: '15m breakout (bars)', value: String(settings.breakout) },
        { label: 'Pullback (candles)', value: String(settings.pullback) },
        { label: 'Stop (ATR)', value: Number(settings.stop_atr).toFixed(2) + ' x ATR' },
        { label: 'ATR period', value: String(settings.atr_period) },
        { label: 'Entry rule', value: settings.entry_rule || (settings.confirm_candles >= 1 ? 'confirm' + settings.confirm_candles : 'current') },
        { label: 'Exit', value: settings.exit_mode },
        { label: 'Entry order', value: settings.fee_mode === 'maker' ? 'maker limit' : 'taker market' }
      ];
    }
    return Object.keys(settings).sort().map(function (k) {
      return { label: k, value: typeof settings[k] === 'number' ? String(+Number(settings[k]).toFixed(6)) : String(settings[k]) };
    });
  }

  var API = {
    MIN_TRADES: MIN_TRADES, UNSEEN_SLICES: UNSEEN_SLICES, LEVELS: LEVELS,
    levels: levels, levelId: levelId, aggressiveness: aggressiveness,
    median: median, sliceReject: sliceReject, passesSlice: passesSlice,
    collectSlices: collectSlices, evaluateCandidate: evaluateCandidate,
    compareWinners: compareWinners, rankWinners: rankWinners, selectWinners: selectWinners,
    researchBlocks: researchBlocks, exactSettings: exactSettings
  };
  global.StrategyFinder = API;
  if (typeof module === 'object' && module.exports) { module.exports = API; }
})(typeof window !== 'undefined' ? window : globalThis);
