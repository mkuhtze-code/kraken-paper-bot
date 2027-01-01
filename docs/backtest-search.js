/* Parameter search for the backtest page. READ ONLY.
 *
 * Searches the rule fields that the backtest form already has. It never adds a
 * field and never changes a live bot. One search:
 *   1. cuts the selected dates into a tune block (first 70% by time) and an
 *      unseen test block (last 30%),
 *   2. starts from the current form settings (the baseline),
 *   3. tries bounded one-field changes on the tune block (coordinate search)
 *      and keeps a change only when it beats the current best on the tune block,
 *   4. ranks by the median result per trade and the whole equity curve
 *      (profit factor, worst drawdown, trade count), never by one top trade,
 *   5. rejects any setting with too few trades to trust,
 *   6. runs the baseline and the top few settings once on the unseen block and
 *      gives a plain verdict.
 *
 * Costs are modelled in every run by the engine (fee, spread, slippage). The
 * fee, slippage and risk fields are only ever tried at the form value or at a
 * more conservative value, so the search can never assume cheaper costs.
 */
(function (global) {
  'use strict';

  var BT = global.BT;
  if (!BT && typeof require === 'function') {
    try { BT = require('./backtest-engine.js'); } catch (e) { BT = null; }
  }

  var SPLIT_FRAC = 0.7;
  var MIN_TRADES = 10;
  var MAX_CANDIDATES = 24;
  var MAX_PASSES = 3;
  var MAX_TOP_ROWS = 3;

  var ORB_BAND_LABEL = { 15: '15m', 60: '1h', 240: '4h' };
  var ORB_EXIT_LABEL = {
    day_close: 'Exit at day close', 'target_1.5': 'Target 1.5 x stop',
    'target_2': 'Target 2 x stop', 'target_3': 'Target 3 x stop'
  };

  function median(values) {
    var list = values.filter(function (v) { return isFinite(v); }).slice().sort(function (a, b) { return a - b; });
    if (!list.length) { return null; }
    var mid = (list.length - 1) / 2;
    var lo = Math.floor(mid), hi = Math.ceil(mid);
    return lo === hi ? list[lo] : (list[lo] + list[hi]) / 2;
  }

  function splitRange(startTs, endTs, frac) {
    if (!isFinite(startTs) || !isFinite(endTs) || !(endTs > startTs)) {
      throw new Error('end date must be after start date');
    }
    var f = (frac === undefined || frac === null) ? SPLIT_FRAC : Number(frac);
    if (!(f > 0 && f < 1)) { throw new Error('split fraction must be between 0 and 1'); }
    var cut = Math.floor(startTs + (endTs - startTs) * f);
    if (!(cut >= startTs) || !(cut + 1 <= endTs)) { throw new Error('date range is too short to split'); }
    return {
      frac: f,
      train: { start: startTs, end: cut },
      test: { start: cut + 1, end: endTs }
    };
  }

  function rejectReason(m) {
    if (!m) { return 'no result'; }
    if (!(m.trades >= MIN_TRADES)) {
      return 'too few trades: ' + (m.trades || 0) + ' (need ' + MIN_TRADES + ')';
    }
    if (m.profit_factor === null || m.profit_factor === undefined || !isFinite(m.profit_factor)) {
      return 'profit factor not defined (no losing trades)';
    }
    return null;
  }

  function summariseResult(res) {
    var st = res && res.stats ? res.stats : {};
    var trades = res && res.trades ? res.trades : [];
    var pcts = trades.map(function (t) { return Number(t.pnl_pct); });
    var m = {
      trades: Number(st.trades) || 0,
      median_trade_pct: median(pcts),
      profit_factor: (st.profit_factor === undefined) ? null : st.profit_factor,
      max_drawdown_pct: Number(st.max_drawdown_pct) || 0,
      total_return_pct: Number(st.total_return_pct) || 0,
      win_rate_pct: (st.win_rate_pct === undefined) ? null : st.win_rate_pct,
      fees_paid: Number(st.fees_paid) || 0
    };
    if (m.median_trade_pct === null) { m.median_trade_pct = 0; }
    m.reject = rejectReason(m);
    return m;
  }

  // Ranking tuple, best first: median result per trade, profit factor, worst
  // stretch (smaller drawdown wins), then trade count. One big trade can never
  // lift a setting to the top.
  function compareMetrics(a, b) {
    if (a.median_trade_pct !== b.median_trade_pct) { return b.median_trade_pct - a.median_trade_pct; }
    var pa = (a.profit_factor === null || a.profit_factor === undefined) ? -Infinity : a.profit_factor;
    var pb = (b.profit_factor === null || b.profit_factor === undefined) ? -Infinity : b.profit_factor;
    if (pa !== pb) { return pb - pa; }
    if (a.max_drawdown_pct !== b.max_drawdown_pct) { return a.max_drawdown_pct - b.max_drawdown_pct; }
    return b.trades - a.trades;
  }

  function betterThan(a, b) {
    if (a.reject) { return false; }
    if (!b) { return true; }
    return compareMetrics(a, b) < 0;
  }

  function rankCandidates(list) {
    return list.filter(function (e) { return e && e.metrics && !e.metrics.reject; })
      .slice()
      .sort(function (a, b) {
        var c = compareMetrics(a.metrics, b.metrics);
        if (c !== 0) { return c; }
        var ka = String(a.key || ''), kb = String(b.key || '');
        if (ka < kb) { return -1; }
        if (ka > kb) { return 1; }
        return String(a.id || '').localeCompare(String(b.id || ''));
      });
  }

  // Does the candidate beat the current settings on unseen data? It must pass
  // the reject rules, have a higher median result per trade, profit factor at
  // least as good, and no deeper worst stretch than the current settings.
  function beatsOnUnseen(cand, base) {
    if (!cand) { return { beat: false, reason: 'no candidate', delta_median: null }; }
    if (cand.reject) { return { beat: false, reason: 'candidate rejected: ' + cand.reject, delta_median: null }; }
    if (!base || !(base.trades >= MIN_TRADES)) {
      return { beat: false, reason: 'not enough current-setting trades out of sample (' +
        ((base && base.trades) || 0) + ' < ' + MIN_TRADES + ')', delta_median: null };
    }
    if (base.profit_factor === null || base.profit_factor === undefined) {
      return { beat: false, reason: 'current-setting profit factor is not defined out of sample', delta_median: null };
    }
    var reasons = [];
    if (!(cand.median_trade_pct > base.median_trade_pct)) { reasons.push('median result per trade is not higher'); }
    if (!(cand.profit_factor !== null && cand.profit_factor !== undefined && cand.profit_factor >= base.profit_factor)) {
      reasons.push('profit factor is lower');
    }
    if (!(cand.max_drawdown_pct <= base.max_drawdown_pct + 1e-9)) { reasons.push('worst stretch is deeper'); }
    return {
      beat: reasons.length === 0,
      reason: reasons.length ? reasons.join('; ') : 'beats current settings on unseen data',
      delta_median: cand.median_trade_pct - base.median_trade_pct
    };
  }

  function clone(o) {
    var out = {};
    for (var k in o) { if (Object.prototype.hasOwnProperty.call(o, k)) { out[k] = o[k]; } }
    return out;
  }

  function normalise(settings, isOrb) {
    if (!BT) { throw new Error('backtest engine is not loaded'); }
    return isOrb ? BT.normaliseOrbParams(settings) : BT.normaliseParams(settings);
  }

  function settingsKey(settings, isOrb) {
    var p = normalise(settings, isOrb);
    var keys = isOrb
      ? ['band_candle_minutes', 'stop_mode', 'stop_atr', 'atr_period', 'exit_mode', 'max_band_atr', 'risk_pct', 'slippage']
      : ['entry_ma', 'exit_ma', 'breakout', 'stop_mode', 'stop_value', 'risk_pct', 'fee', 'slippage', 'slope_lb', 'atr_period'];
    return keys.map(function (k) { return k + '=' + p[k]; }).join('|');
  }

  function trimNum(v, digits) {
    var s = Number(v).toFixed(digits === undefined ? 2 : digits);
    return s.replace(/\.?0+$/, '');
  }

  function stopText(s, isOrb) {
    if (isOrb) {
      if (s.stop_mode === 'band') { return 'other side of band'; }
      return trimNum(s.stop_atr, 2) + ' x ATR';
    }
    if (s.stop_mode === 'pct') { return (Number(s.stop_value) * 100).toFixed(2) + '%'; }
    return trimNum(s.stop_value, 2) + ' x ATR';
  }

  function fieldSpec(isOrb) {
    if (isOrb) {
      return [
        { key: 'band', label: 'Band candle size', text: function (s) { return ORB_BAND_LABEL[s.band_candle_minutes] || s.band_candle_minutes + 'm'; } },
        { key: 'stop', label: 'Stop', text: function (s) { return stopText(s, true); } },
        { key: 'atr_period', label: 'ATR period', text: function (s) { return String(s.atr_period); } },
        { key: 'exit', label: 'Target / exit', text: function (s) { return ORB_EXIT_LABEL[s.exit_mode] || s.exit_mode; } },
        { key: 'max_band', label: 'Max band width (ATR)', text: function (s) { return trimNum(s.max_band_atr, 2); } },
        { key: 'risk', label: 'Risk per trade', text: function (s) { return (Number(s.risk_pct) * 100).toFixed(2) + '%'; } },
        { key: 'slip', label: 'Slippage per fill', text: function (s) { return (Number(s.slippage) * 100).toFixed(3) + '%'; } }
      ];
    }
    return [
      { key: 'entry_ma', label: 'Fast average (bars)', text: function (s) { return String(s.entry_ma); } },
      { key: 'exit_ma', label: 'Slow average (bars)', text: function (s) { return String(s.exit_ma); } },
      { key: 'breakout', label: 'Entry lookback (bars)', text: function (s) { return String(s.breakout); } },
      { key: 'stop', label: 'Stop', text: function (s) { return stopText(s, false); } },
      { key: 'risk', label: 'Risk per trade', text: function (s) { return (Number(s.risk_pct) * 100).toFixed(2) + '%'; } },
      { key: 'fee', label: 'Fee per fill', text: function (s) { return (Number(s.fee) * 100).toFixed(3) + '%'; } },
      { key: 'slip', label: 'Slippage per fill', text: function (s) { return (Number(s.slippage) * 100).toFixed(3) + '%'; } }
    ];
  }

  function diffSettings(base, settings, isOrb) {
    var out = [];
    fieldSpec(isOrb).forEach(function (f) {
      var from = f.text(base), to = f.text(settings);
      if (from !== to) { out.push({ key: f.key, label: f.label, from: from, to: to }); }
    });
    return out;
  }

  function changesText(changes) {
    if (!changes.length) { return 'No change from current settings'; }
    return changes.map(function (c) { return c.label + ': ' + c.from + ' -> ' + c.to; }).join('; ');
  }

  function boundsOf(v, lo, hi) { return Math.min(Math.max(v, lo), hi); }
  // Risk only tries the form value or a lower (more conservative) value.
  function riskValues(b) {
    return dedupeNumbers([b.risk_pct, BT.MAX_RISK_PCT]).filter(function (v) {
      return v <= b.risk_pct + 1e-12;
    });
  }
  function dedupeNumbers(arr) {
    var out = [];
    arr.forEach(function (v) {
      v = Math.round(v * 1e8) / 1e8;
      if (isFinite(v) && out.indexOf(v) < 0) { out.push(v); }
    });
    return out;
  }
  function aroundInts(base, lo, hi) {
    return dedupeNumbers([base, base * 0.5, base * 0.75, base * 1.25, base * 1.5].map(function (v) {
      return boundsOf(Math.round(v), lo, hi);
    }));
  }
  function stressValues(base, max) {
    if (!(base > 0)) { return dedupeNumbers([base, Math.min(max, 0.0005)]); }
    return dedupeNumbers([base, Math.min(max, base * 2)]);
  }

  // Bounded one-field choices for each rule family. Every field on the form is
  // here. Cost and sizing fields only try equal or more conservative values.
  function buildCoords(baseSettings, isOrb) {
    var b = normalise(baseSettings, isOrb);
    var coords = [];
    if (isOrb) {
      coords.push({ name: 'band_candle_minutes', label: 'Band candle size', values: [15, 60, 240],
        apply: function (s, v) { s.band_candle_minutes = v; } });
      coords.push({ name: 'stop', label: 'Stop', variants: [
        { label: 'other side of band', set: { stop_mode: 'band' } },
        { label: '1.0 x ATR', set: { stop_mode: 'atr', stop_atr: 1.0 } },
        { label: '1.5 x ATR', set: { stop_mode: 'atr', stop_atr: 1.5 } },
        { label: '2.0 x ATR', set: { stop_mode: 'atr', stop_atr: 2.0 } }
      ] });
      coords.push({ name: 'atr_period', label: 'ATR period', values: [10, 14, 20],
        apply: function (s, v) { s.atr_period = v; } });
      coords.push({ name: 'exit_mode', label: 'Target / exit', values: ['day_close', 'target_1.5', 'target_2', 'target_3'],
        apply: function (s, v) { s.exit_mode = v; } });
      coords.push({ name: 'max_band_atr', label: 'Max band width (ATR)', values: [3.0, 6.0, 9.0],
        apply: function (s, v) { s.max_band_atr = v; } });
      coords.push({ name: 'risk_pct', label: 'Risk per trade', values: riskValues(b),
        apply: function (s, v) { s.risk_pct = Math.min(v, BT.MAX_RISK_PCT); } });
      coords.push({ name: 'slippage', label: 'Slippage per fill', values: stressValues(b.slippage, 0.05),
        apply: function (s, v) { s.slippage = v; } });
      return coords;
    }
    coords.push({ name: 'entry_ma', label: 'Fast average (bars)', values: aroundInts(b.entry_ma, 2, 400),
      apply: function (s, v) { s.entry_ma = v; } });
    coords.push({ name: 'exit_ma', label: 'Slow average (bars)', values: aroundInts(b.exit_ma, 2, 400),
      apply: function (s, v) { s.exit_ma = v; } });
    coords.push({ name: 'breakout', label: 'Entry lookback (bars)', values: aroundInts(b.breakout, 2, 400),
      apply: function (s, v) { s.breakout = v; } });
    var stopVariants = [];
    [0.02, 0.03, 0.05, 0.08].forEach(function (v) {
      stopVariants.push({ label: (v * 100).toFixed(0) + '% of entry', set: { stop_mode: 'pct', stop_value: v } });
    });
    [1.0, 1.5, 2.0, 3.0].forEach(function (v) {
      stopVariants.push({ label: trimNum(v, 2) + ' x ATR', set: { stop_mode: 'atr', stop_value: v } });
    });
    coords.push({ name: 'stop', label: 'Stop', variants: stopVariants });
    coords.push({ name: 'risk_pct', label: 'Risk per trade', values: riskValues(b),
      apply: function (s, v) { s.risk_pct = Math.min(v, BT.MAX_RISK_PCT); } });
    coords.push({ name: 'fee', label: 'Fee per fill', values: stressValues(b.fee, 0.05),
      apply: function (s, v) { s.fee = v; } });
    coords.push({ name: 'slippage', label: 'Slippage per fill', values: stressValues(b.slippage, 0.05),
      apply: function (s, v) { s.slippage = v; } });
    return coords;
  }

  function neighboursOf(current, coords, isOrb) {
    var out = [];
    var seen = {};
    var currentKey = settingsKey(current, isOrb);
    coords.forEach(function (coord) {
      var made = [];
      if (coord.variants) {
        coord.variants.forEach(function (variant) {
          var s = clone(current);
          for (var k in variant.set) {
            if (Object.prototype.hasOwnProperty.call(variant.set, k)) { s[k] = variant.set[k]; }
          }
          made.push(s);
        });
      } else {
        coord.values.forEach(function (v) {
          var s = clone(current);
          coord.apply(s, v);
          made.push(s);
        });
      }
      made.forEach(function (raw) {
        var s = normalise(raw, isOrb);
        var key = settingsKey(s, isOrb);
        if (key === currentKey || seen[key]) { return; }
        seen[key] = true;
        out.push({ settings: s, key: key });
      });
    });
    return out;
  }

  function fmtSignedPts(v) {
    if (v === null || v === undefined || !isFinite(v)) { return 'n/a'; }
    return (v > 0 ? '+' : '') + v.toFixed(2);
  }

  // Main entry. opts: {series, baseSettings, isOrb, startTs, endTs, frac?,
  // maxCandidates?, simulate?}. simulate(settings, startTs, endTs) can be
  // passed in tests; the page uses the real backtest engine.
  function runSearch(opts) {
    if (!BT) { throw new Error('backtest engine is not loaded'); }
    var isOrb = !!opts.isOrb;
    var base = normalise(opts.baseSettings, isOrb);
    var split = splitRange(opts.startTs, opts.endTs, opts.frac);
    var cap = (opts.maxCandidates === undefined || opts.maxCandidates === null)
      ? MAX_CANDIDATES : Math.max(1, Math.floor(Number(opts.maxCandidates)));
    var simulateFn = opts.simulate || function (settings, a, b) {
      return isOrb ? BT.simulateOrb(opts.series, settings, a, b)
        : BT.simulate(opts.series, settings, a, b);
    };
    var coords = buildCoords(base, isOrb);
    var fields = coords.map(function (c) { return c.label; });
    var baseKey = settingsKey(base, isOrb);
    var tried = 0;

    function evaluate(settings, range) {
      return summariseResult(simulateFn(settings, range.start, range.end));
    }

    var baseTrain = evaluate(base, split.train);
    var current = base;
    var currentMetrics = baseTrain;
    var currentKey = baseKey;
    var seen = {};
    seen[baseKey] = { id: 'Current settings', settings: base, key: baseKey, train: baseTrain,
                      changes: [], changesText: 'Current settings', isBase: true };

    var passes = 0;
    while (passes < MAX_PASSES && tried < cap) {
      passes++;
      var neighbours = neighboursOf(current, coords, isOrb);
      var passBest = null;
      for (var ni = 0; ni < neighbours.length && tried < cap; ni++) {
        var nb = neighbours[ni];
        if (seen[nb.key]) { continue; }
        var train = evaluate(nb.settings, split.train);
        tried++;
        var changes = diffSettings(base, nb.settings, isOrb);
        var entry = { settings: nb.settings, key: nb.key, train: train, changes: changes,
                      changesText: changesText(changes) };
        seen[nb.key] = entry;
        if (!train.reject && betterThan(train, passBest ? passBest.train : currentMetrics)) {
          passBest = entry;
        }
      }
      if (passBest && betterThan(passBest.train, currentMetrics)) {
        current = passBest.settings;
        currentMetrics = passBest.train;
        currentKey = passBest.key;
      } else {
        break;
      }
    }
    void currentKey;

    var all = Object.keys(seen).map(function (k) { return seen[k]; });
    var candidateInput = all.filter(function (e) { return !e.isBase; }).map(function (e) {
      return { id: e.key, key: e.key, metrics: e.train, entry: e };
    });
    var candidates = rankCandidates(candidateInput).map(function (e) { return e.entry; });
    var rejectedTrain = all.filter(function (e) { return !e.isBase && e.train.reject; }).length;
    var top = candidates.slice(0, MAX_TOP_ROWS);

    // Baseline and the top few candidates are tested once on the unseen block.
    var baseTest = evaluate(base, split.test);
    var rows = [];
    var baseRow = { id: 'Current settings', label: 'Current settings', settings: base, changes: [],
                    changesText: 'Current settings', train: baseTrain, test: baseTest, isBase: true };
    baseRow.use = false;
    rows.push(baseRow);
    top.forEach(function (e, i) {
      var id = 'Candidate ' + (i + 1);
      var test = evaluate(e.settings, split.test);
      var row = { id: id, label: id, settings: e.settings, changes: e.changes, changesText: e.changesText,
                  train: e.train, test: test, isBase: false, use: true };
      rows.push(row);
    });

    var challenger = null;
    if (candidates.length) {
      var first = candidates[0];
      if (baseTrain.reject || betterThan(first.train, baseTrain)) { challenger = first; }
    }
    var verdict;
    var verdictDetail = '';
    var baseLoses = baseTest.total_return_pct <= 0 ||
      (baseTest.profit_factor !== null && baseTest.profit_factor < 1) || baseTest.median_trade_pct <= 0;
    var baseNote = baseLoses ? (' Current settings lost money on the unseen block after costs (' +
      fmtSignedPts(baseTest.total_return_pct) + '% total, median trade ' + fmtSignedPts(baseTest.median_trade_pct) +
      '%, profit factor ' + (baseTest.profit_factor === null ? 'n/a' : baseTest.profit_factor.toFixed(2)) +
      '). Keep them rather than fit the past.') : '';
    if (!(baseTest.trades >= MIN_TRADES)) {
      verdict = { kind: 'insufficient',
        text: 'Not enough trades out of sample to judge (' + baseTest.trades + ' trades; need ' + MIN_TRADES + '). Keep current settings.' };
    } else if (!challenger) {
      verdict = { kind: 'keep', text: 'Current settings win on unseen data, keep them.' };
      verdictDetail = 'No searched setting beat the current settings on the tune block.' + baseNote;
    } else {
      var chRow = null;
      for (var ri = 0; ri < rows.length; ri++) { if (rows[ri].settings === challenger.settings || rows[ri].label === 'Candidate 1') { chRow = rows[ri]; } }
      if (!chRow) {
        chRow = { label: 'Candidate 1', test: evaluate(challenger.settings, split.test) };
      }
      var beat = beatsOnUnseen(chRow.test, baseTest);
      if (beat.beat) {
        verdict = { kind: 'beat',
          text: 'Candidate 1 beats current settings out of sample by ' + fmtSignedPts(beat.delta_median) +
            ' points per trade, with ' + chRow.test.trades + ' trades.' };
        verdictDetail = 'It also beat the current settings on the tune block.';
      } else {
        verdict = { kind: 'keep', text: 'Current settings win on unseen data, keep them.' };
        verdictDetail = 'The tune-block best (Candidate 1) did not hold out of sample: ' + beat.reason + '.' + baseNote;
      }
    }

    var assessment;
    if (verdict.kind === 'beat') {
      assessment = 'The existing fields found a setting that beat the current settings on unseen data. No extra field is needed.';
    } else if (verdict.kind === 'insufficient') {
      assessment = 'There are too few trades out of sample to judge these fields. More fields would not fix a short sample.';
    } else if (!challenger) {
      assessment = 'The current ' + fields.length + ' fields gave no setting that beat the current settings on the tune block. ' +
        'On this data the current set of fields is enough; adding more fields is not justified.';
    } else {
      assessment = 'The search fitted the tune block but did not beat the current settings on unseen data. ' +
        'On this data the current set of fields is enough; more fields would only make overfitting easier.';
    }

    var note = 'Fee, spread and slippage are modelled in every run by the same engine. ' +
      'Searched fields: ' + fields.join(', ') + '. ' +
      'Fee, slippage and risk per trade only tried the form value or a more conservative value, never cheaper costs. ' +
      'A setting needs at least ' + MIN_TRADES + ' trades in a block to count. ' +
      'No live bot or paper test was changed.';

    return {
      split: split, fields: fields, tried: tried, passes: passes, cap: cap,
      minTrades: MIN_TRADES, rejected_train: rejectedTrain,
      base: baseRow, rows: rows, challenger: challenger ? challenger.key : null,
      verdict: verdict, verdictDetail: verdictDetail, assessment: assessment, note: note
    };
  }

  var API = {
    SPLIT_FRAC: SPLIT_FRAC, MIN_TRADES: MIN_TRADES, MAX_CANDIDATES: MAX_CANDIDATES, MAX_PASSES: MAX_PASSES,
    median: median, splitRange: splitRange, rejectReason: rejectReason, summariseResult: summariseResult,
    compareMetrics: compareMetrics, betterThan: betterThan, rankCandidates: rankCandidates,
    beatsOnUnseen: beatsOnUnseen, settingsKey: settingsKey, diffSettings: diffSettings,
    changesText: changesText, buildCoords: buildCoords, neighboursOf: neighboursOf,
    fieldSpec: fieldSpec, fmtSignedPts: fmtSignedPts, runSearch: runSearch
  };
  global.BTSearch = API;
  if (typeof module !== 'undefined' && module.exports) { module.exports = API; }
})(typeof window !== 'undefined' ? window : globalThis);
