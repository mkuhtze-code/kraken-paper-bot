/* Thorough parameter search for the backtest page and dashboard auto-tune.
 * READ ONLY: it never changes a live bot or a paper test.
 *
 * One search:
 *   1. cuts the selected dates into a tune block (first 70% by time) and a
 *      newest 30% holdout (unseen),
 *   2. varies every trade-changing rule field across wide value lists:
 *      entry average 5..200, exit average 5..200, entry type (breakout or
 *      cross), breakout lookback 5..100, slope lookback 2..30, ATR period
 *      7/10/14/20/30, stop type (ATR or percent), stop factor 1..6 in half
 *      steps, take_profit_r 0/1.5/2/3, volume gate on/off, volume average
 *      5..100, volume factor 1.0..3.0 and volume direction agreement; ORB
 *      band size, stop, ATR length, exit mode, max band width. Risk, fee,
 *      slippage and starting balance are never varied.
 *   3. runs a deterministic staged method with a fixed seed and a larger
 *      compute budget: a coarse joint sweep over a few wide levels per field
 *      (Latin-hypercube style), then a coordinate sweep around the best
 *      coarse point refining one field at a time, then a second pass of
 *      one-field neighbours around the top few settings,
 *   4. counts a setting only if it makes money after fees on that block
 *      (profit factor above 1, total return above 0, median trade above 0)
 *      and rejects the rest with the exact test it failed,
 *   5. ranks passing settings on the whole curve: total return after fees
 *      first, then profit factor, the shallower worst drawdown, and more
 *      trades. The median trade is shown but is never the ranking key,
 *   6. checks the top tune settings on several unseen periods: 3
 *      walk-forward slices of the newest 30% (each judged after all older
 *      history) plus the whole newest 30% holdout,
 *   7. offers a challenger for use only when it passes the tests on every
 *      walk-forward slice and on the holdout, and beats the current settings
 *      on both without a lower median trade. A losing current setting is
 *      never called the winner. In the browser a time limit can stop the run
 *      early; then it reports partial progress and offers no winner.
 *
 * Costs are modelled in every run by the same engine (fee, spread, slippage).
 * Risk, fee, slippage and starting balance are fixed at the form values
 * throughout: they are never varied, never cheaper and never higher risk.
 */
(function (global) {
  'use strict';

  var BT = global.BT;
  if (!BT && typeof require === 'function') {
    try { BT = require('./backtest-engine.js'); } catch (e) { BT = null; }
  }

  var SPLIT_FRAC = 0.7;
  var MIN_TRADES = 10;
  var MAX_CANDIDATES = 480;       // max settings on the tune block (was 144)
  var MIN_TUNE_BUDGET = 480;      // same larger budget for 15m and slower candles
  var TUNE_BAR_BUDGET = 60000000; // high enough that the 480 cap binds on every series
  var VALIDATE_TOP = 6;           // best tune settings checked on unseen periods
  var WALK_SLICES = 3;            // walk-forward unseen slices of the newest 30%
  var WARMUP_BARS = 500;          // trailing bars kept before a period start
  var SEED = 20270101;            // fixed seed: same bot gives the same result
  var BROWSER_TIME_MS = 12000;    // page search stops early and reports partial progress

  // Wide value lists. Engine limits allow averages/lookbacks as any whole bar
  // count from 2 to 400, so the lists below use every integer in the requested
  // range: the coarse sweep picks a few wide levels and the coordinate sweep
  // refines around the best point.
  function rangeInt(lo, hi, step) {
    var out = [];
    for (var v = lo; v <= hi + 1e-9; v += step) { out.push(Math.round(v)); }
    return out;
  }
  function rangeStep(lo, hi, step) {
    var out = [];
    for (var v = lo; v <= hi + 1e-9; v += step) { out.push(Math.round(v * 1e8) / 1e8); }
    return out;
  }
  // Averages: every whole bar count from 5 to 200 (4h: 5 bars = 20h, 200 bars
  // = 33 days; 1d: 5 days to 200 days). Short <5 is noise, >200 is slower than
  // the samples used by the live trend bots and only reduces trade count.
  var AVG_VALUES = rangeInt(5, 200, 1);
  // Breakout: every whole lookback 5..100 bars (fresh high window).
  var BREAKOUT_VALUES = rangeInt(5, 100, 1);
  // Slope lookback: every whole lookback 2..30 bars (compare the average with
  // itself that many bars ago). 1 bar is too noisy; >30 is a slow regime check.
  var SLOPE_VALUES = rangeInt(2, 30, 1);
  // ATR periods: common volatility lengths from one week of 1d bars (7) to a
  // month (30), with 10/14/20 covering the usual intraday choices.
  var ATR_VALUES = [7, 10, 14, 20, 30];
  // Stop factors: 1..6 in half steps. Below 1 ATR stops out on noise; above 6
  // ATR the stop is too far for the 1% risk sizing to matter. Percent stops
  // use the same factor as a percent (1..6% below entry).
  var STOP_FACTORS = rangeStep(1, 6, 0.5);
  // Fixed take profit in multiples of stop distance: off, 1.5R, 2R, 3R.
  var TAKE_PROFIT_VALUES = [0, 1.5, 2, 3];
  // Volume average: every whole bar count 5..100 (5 bars to 25h on 15m, 100
  // days on 1d). Volume factor: 1.0..3.0 in 0.1 steps; above 3x the average is
  // too rare to give enough trades for the 10-trade minimum.
  var VOLUME_LOOKBACK_VALUES = rangeInt(5, 100, 1);
  var VOLUME_FACTOR_VALUES = rangeStep(1.0, 3.0, 0.1);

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

  // Unseen validation periods: the newest 30% split into walk-forward slices,
  // plus the whole newest 30% holdout. Every period starts after the tune block.
  function buildPeriods(startTs, endTs, slices) {
    var split = splitRange(startTs, endTs);
    var n = Math.max(1, Math.floor(slices || WALK_SLICES));
    var a = split.test.start, b = split.test.end;
    var span = b - a + 1;
    var list = [];
    if (span >= n) {
      for (var i = 0; i < n; i++) {
        var s = a + Math.floor(span * i / n);
        var e = (i === n - 1) ? b : (a + Math.floor(span * (i + 1) / n) - 1);
        if (e >= s) {
          list.push({
            name: 'Walk-forward slice ' + (i + 1) + ' of ' + n,
            kind: 'walk_forward', start: s, end: e
          });
        }
      }
    }
    var walk = list.slice();
    list.push({ name: 'Newest 30% holdout', kind: 'holdout', start: a, end: b });
    return { split: split, slices: walk, holdout: { start: a, end: b }, periods: list };
  }

  function rejectReason(m) {
    if (!m) { return 'no result'; }
    if (!(m.trades >= MIN_TRADES)) {
      return 'too few trades: ' + (m.trades || 0) + ' (need ' + MIN_TRADES + ')';
    }
    var pf = m.profit_factor;
    if (pf === null || pf === undefined || !isFinite(pf)) {
      return 'profit factor not defined (no losing trades)';
    }
    if (!(pf > 1)) {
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

  function summariseResult(res) {
    var st = res && res.stats ? res.stats : {};
    var trades = res && res.trades ? res.trades : [];
    var pcts = trades.map(function (t) { return Number(t.pnl_pct); });
    var gp = 0, gl = 0;
    trades.forEach(function (t) {
      var p = Number(t.pnl) || 0;
      if (p > 0) { gp += p; } else { gl += -p; }
    });
    var m = {
      trades: Number(st.trades) || 0,
      median_trade_pct: median(pcts),
      profit_factor: (st.profit_factor === undefined) ? null : st.profit_factor,
      max_drawdown_pct: Number(st.max_drawdown_pct) || 0,
      total_return_pct: Number(st.total_return_pct) || 0,
      win_rate_pct: (st.win_rate_pct === undefined) ? null : st.win_rate_pct,
      buy_hold_pct: (st.buy_hold_pct === undefined || st.buy_hold_pct === null) ? null : Number(st.buy_hold_pct),
      fees_paid: Number(st.fees_paid) || 0,
      gross_profit: gp,
      gross_loss: gl
    };
    if (m.median_trade_pct === null) { m.median_trade_pct = 0; }
    m.reject = rejectReason(m);
    return m;
  }

  // Pool several simulated periods into one whole-curve view: pooled median
  // result per trade, pooled profit factor, worst-period drawdown, median
  // period return. Never the best fold.
  function summariseResults(results) {
    var list = results || [];
    if (!list.length) { return summariseResult({}); }
    if (list.length === 1) { return summariseResult(list[0]); }
    var pcts = [], gp = 0, gl = 0, dd = 0, fees = 0, returns = [], wins = 0, total = 0;
    list.forEach(function (res) {
      var m = summariseResult(res);
      var trades = res && res.trades ? res.trades : [];
      trades.forEach(function (t) { pcts.push(Number(t.pnl_pct)); });
      gp += m.gross_profit;
      gl += m.gross_loss;
      if (m.max_drawdown_pct > dd) { dd = m.max_drawdown_pct; }
      fees += m.fees_paid;
      returns.push(m.total_return_pct);
      total += m.trades;
      wins += (res && res.stats && Number(res.stats.wins)) || 0;
    });
    var out = {
      trades: total,
      median_trade_pct: median(pcts),
      profit_factor: gl > 0 ? gp / gl : null,
      max_drawdown_pct: dd,
      total_return_pct: median(returns) || 0,
      win_rate_pct: total ? wins / total * 100 : null,
      fees_paid: fees,
      gross_profit: gp,
      gross_loss: gl,
      periods: list.length
    };
    if (out.median_trade_pct === null) { out.median_trade_pct = 0; }
    out.reject = rejectReason(out);
    return out;
  }

  // Ranking tuple, best first: total return after fees, profit factor, worst
  // stretch (smaller drawdown wins), then trade count. Median result per trade
  // is shown but never used as a ranking key.
  function compareMetrics(a, b) {
    if (a.total_return_pct !== b.total_return_pct) { return b.total_return_pct - a.total_return_pct; }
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
  // the money-after-fees reject rules, have profit factor at least as good, no
  // deeper worst stretch and at least the same whole-curve return. The median
  // trade is not a ranking key.
  function beatsOnUnseen(cand, base) {
    if (!cand) { return { beat: false, reason: 'no candidate', delta_return: null, delta_median: null }; }
    if (cand.reject) { return { beat: false, reason: 'setting rejected: ' + cand.reject, delta_return: null, delta_median: null }; }
    if (!base || !(base.trades >= MIN_TRADES)) {
      return { beat: false, reason: 'not enough current-setting trades out of sample (' +
        ((base && base.trades) || 0) + ' < ' + MIN_TRADES + ')', delta_return: null, delta_median: null };
    }
    if (base.profit_factor === null || base.profit_factor === undefined) {
      return { beat: false, reason: 'current-setting profit factor is not defined out of sample', delta_return: null, delta_median: null };
    }
    var reasons = [];
    if (!(cand.profit_factor !== null && cand.profit_factor !== undefined && cand.profit_factor >= base.profit_factor)) {
      reasons.push('profit factor is lower');
    }
    if (!(cand.max_drawdown_pct <= base.max_drawdown_pct + 1e-9)) { reasons.push('worst stretch is deeper'); }
    if (!(cand.total_return_pct >= base.total_return_pct - 1e-9)) { reasons.push('total return is lower'); }
    if (!(cand.median_trade_pct >= base.median_trade_pct - 1e-9)) { reasons.push('median trade is lower'); }
    return {
      beat: reasons.length === 0,
      reason: reasons.length ? reasons.join('; ') : 'beats current settings on unseen data',
      delta_return: cand.total_return_pct - base.total_return_pct,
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
      ? ['band_candle_minutes', 'stop_mode', 'stop_atr', 'atr_period', 'exit_mode', 'max_band_atr', 'risk_pct', 'slippage', 'leverage', 'leverage_max']
      : ['entry_ma', 'exit_ma', 'entry_type', 'breakout', 'stop_mode', 'stop_value', 'risk_pct', 'fee', 'slippage', 'starting_balance', 'slope_lb', 'atr_period', 'take_profit_r', 'volume_gate', 'volume_lookback', 'volume_factor', 'volume_direction'];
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
  function stopFactorOf(s) {
    if (s.stop_mode === 'pct') { return Math.round(Number(s.stop_value) * 100 * 1e8) / 1e8; }
    return Number(s.stop_value);
  }
  function stopFactorText(s) {
    if (s.stop_mode === 'pct') { return trimNum(Number(s.stop_value) * 100, 3) + '% of entry'; }
    return trimNum(s.stop_value, 2) + ' x ATR';
  }

  function fieldSpec(isOrb, strategyId) {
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
      { key: 'entry_type', label: 'Entry type', text: function (s) { return s.entry_type === 'cross' ? 'cross' : 'breakout'; } },
      { key: 'breakout', label: 'Entry lookback (bars)', text: function (s) { return String(s.breakout); } },
      { key: 'slope_lb', label: 'Slope lookback (bars)', text: function (s) { return String(s.slope_lb); } },
      { key: 'atr_period', label: 'ATR period (bars)', text: function (s) { return String(s.atr_period); } },
      { key: 'stop_mode', label: 'Stop type', text: function (s) { return s.stop_mode === 'pct' ? 'percent of entry' : 'ATR multiple'; } },
      { key: 'stop_value', label: 'Stop factor', text: function (s) { return stopFactorText(s); } },
      { key: 'take_profit_r', label: 'Take profit (R)', text: function (s) { return Number(s.take_profit_r) > 0 ? trimNum(s.take_profit_r, 2) + 'R' : 'off'; } },
      { key: 'volume_gate', label: 'Volume gate', text: function (s) { return s.volume_gate ? 'on' : 'off'; } },
      { key: 'volume_lookback', label: 'Volume average (bars)', text: function (s) { return String(s.volume_lookback); } },
      { key: 'volume_factor', label: 'Volume factor', text: function (s) { return String(s.volume_factor); } },
      { key: 'volume_direction', label: 'Volume direction agreement', text: function (s) { return s.volume_direction ? 'on' : 'off'; } },
      { key: 'risk', label: 'Risk per trade', text: function (s) { return (Number(s.risk_pct) * 100).toFixed(2) + '%'; } },
      { key: 'fee', label: 'Fee per fill', text: function (s) { return (Number(s.fee) * 100).toFixed(3) + '%'; } },
      { key: 'slip', label: 'Slippage per fill', text: function (s) { return (Number(s.slippage) * 100).toFixed(3) + '%'; } }
    ];
  }

  function diffSettings(base, settings, isOrb, strategyId) {
    var out = [];
    fieldSpec(isOrb, strategyId).forEach(function (f) {
      var from = f.text(base), to = f.text(settings);
      if (from !== to) { out.push({ key: f.key, label: f.label, from: from, to: to }); }
    });
    return out;
  }

  function changesText(changes) {
    if (!changes.length) { return 'No change from current settings'; }
    return changes.map(function (c) { return c.label + ': ' + c.from + ' -> ' + c.to; }).join('; ');
  }

  function dedupeNumbers(arr) {
    var out = [];
    arr.forEach(function (v) {
      v = Math.round(v * 1e8) / 1e8;
      if (isFinite(v) && out.indexOf(v) < 0) { out.push(v); }
    });
    return out;
  }
  function setStopMode(s, mode) {
    var fac = stopFactorOf(s);
    s.stop_mode = mode;
    s.stop_value = mode === 'pct' ? fac / 100 : fac;
  }
  function setStopValue(s, factor) {
    s.stop_value = s.stop_mode === 'pct' ? Number(factor) / 100 : Number(factor);
  }

  // One-field grids for each trade-changing field. Risk, fee, slippage and
  // starting balance are deliberately NOT here: they are held fixed.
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
        { label: '2.0 x ATR', set: { stop_mode: 'atr', stop_atr: 2.0 } },
        { label: '3.0 x ATR', set: { stop_mode: 'atr', stop_atr: 3.0 } },
        { label: '6.0 x ATR', set: { stop_mode: 'atr', stop_atr: 6.0 } }
      ] });
      coords.push({ name: 'atr_period', label: 'ATR period', values: [7, 10, 14, 20, 30],
        apply: function (s, v) { s.atr_period = v; } });
      coords.push({ name: 'exit_mode', label: 'Target / exit', values: ['day_close', 'target_1.5', 'target_2', 'target_3'],
        apply: function (s, v) { s.exit_mode = v; } });
      coords.push({ name: 'max_band_atr', label: 'Max band width (ATR)', values: [2.0, 3.0, 4.5, 6.0, 9.0, 12.0],
        apply: function (s, v) { s.max_band_atr = v; } });
      coords.push({ name: 'risk_pct', label: 'Risk per trade', values: [b.risk_pct],
        apply: function (s, v) { s.risk_pct = Math.min(v, BT.MAX_RISK_PCT); } });
      coords.push({ name: 'slippage', label: 'Slippage per fill', values: [b.slippage],
        apply: function (s, v) { s.slippage = v; } });
      return coords;
    }
    coords.push({ name: 'entry_ma', label: 'Fast average (bars)', values: withBase(AVG_VALUES, b.entry_ma),
      apply: function (s, v) { s.entry_ma = v; } });
    coords.push({ name: 'exit_ma', label: 'Slow average (bars)', values: withBase(AVG_VALUES, b.exit_ma),
      apply: function (s, v) { s.exit_ma = v; } });
    coords.push({ name: 'entry_type', label: 'Entry type', values: withBase(['breakout', 'cross'], b.entry_type),
      apply: function (s, v) { s.entry_type = v; } });
    coords.push({ name: 'breakout', label: 'Entry lookback (bars)', values: withBase(BREAKOUT_VALUES, b.breakout),
      apply: function (s, v) { s.breakout = v; } });
    coords.push({ name: 'slope_lb', label: 'Slope lookback (bars)', values: withBase(SLOPE_VALUES, b.slope_lb),
      apply: function (s, v) { s.slope_lb = v; } });
    coords.push({ name: 'atr_period', label: 'ATR period (bars)', values: withBase(ATR_VALUES, b.atr_period),
      apply: function (s, v) { s.atr_period = v; } });
    coords.push({ name: 'stop_mode', label: 'Stop type', values: withBase(['atr', 'pct'], b.stop_mode),
      apply: function (s, v) { setStopMode(s, v); } });
    coords.push({ name: 'stop_value', label: 'Stop factor', values: withBase(STOP_FACTORS, stopFactorOf(b)),
      apply: function (s, v) { setStopValue(s, v); } });
    coords.push({ name: 'take_profit_r', label: 'Take profit (R)', values: withBase(TAKE_PROFIT_VALUES, b.take_profit_r),
      apply: function (s, v) { s.take_profit_r = v; } });
    coords.push({ name: 'volume_gate', label: 'Volume gate', values: withBase([false, true], !!b.volume_gate),
      apply: function (s, v) { s.volume_gate = !!v; } });
    coords.push({ name: 'volume_lookback', label: 'Volume average (bars)', values: withBase(VOLUME_LOOKBACK_VALUES, b.volume_lookback),
      apply: function (s, v) { s.volume_lookback = v; } });
    coords.push({ name: 'volume_factor', label: 'Volume factor', values: withBase(VOLUME_FACTOR_VALUES, b.volume_factor),
      apply: function (s, v) { s.volume_factor = v; } });
    coords.push({ name: 'volume_direction', label: 'Volume direction agreement', values: withBase([false, true], !!b.volume_direction),
      apply: function (s, v) { s.volume_direction = !!v; } });
    // Single fixed values keep the old grid shape for callers that inspect
    // every form field; neighboursOf skips them because the key does not change.
    coords.push({ name: 'risk_pct', label: 'Risk per trade', values: [b.risk_pct],
      apply: function (s, v) { s.risk_pct = Math.min(v, BT.MAX_RISK_PCT); } });
    coords.push({ name: 'fee', label: 'Fee per fill', values: [b.fee],
      apply: function (s, v) { s.fee = v; } });
    coords.push({ name: 'slippage', label: 'Slippage per fill', values: [b.slippage],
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

  // ---------------------------------------------------------------------------
  // Joint parameter space: every tunable rule field, sampled together.
  // ---------------------------------------------------------------------------

  function withBase(values, baseVal) {
    var out = values.slice();
    if (out.indexOf(baseVal) < 0) { out.push(baseVal); }
    return out.sort(function (a, b) {
      if (typeof a === 'number' && typeof b === 'number') { return a - b; }
      return String(a).localeCompare(String(b));
    });
  }

  function stopVariantsFor(base, isOrb) {
    var list = [];
    function add(v) { list.push(v); }
    if (isOrb) {
      add({ mode: 'band', value: null, label: 'Other side of band' });
      [0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0].forEach(function (v) {
        add({ mode: 'atr', value: v, label: trimNum(v, 2) + ' x ATR' });
      });
      if (base.stop_mode === 'atr') { add({ mode: 'atr', value: base.stop_atr, label: trimNum(base.stop_atr, 2) + ' x ATR' }); }
      else { add({ mode: 'band', value: null, label: 'Other side of band' }); }
    } else {
      [0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0].forEach(function (v) {
        add({ mode: 'atr', value: v, label: trimNum(v, 2) + ' x ATR' });
      });
      [0.01, 0.02, 0.03, 0.05, 0.08, 0.10, 0.15].forEach(function (v) {
        add({ mode: 'pct', value: v, label: (v * 100).toFixed(0) + '% of entry' });
      });
      add({ mode: base.stop_mode, value: base.stop_value, label: stopText(base, false) });
    }
    // Deduplicate by mode + value.
    var seen = {}, out = [];
    list.forEach(function (v) {
      var key = v.mode + '=' + v.value;
      if (seen[key]) { return; }
      seen[key] = true;
      out.push(v);
    });
    return out;
  }

  function buildSpace(baseSettings, isOrb, strategyId) {
    var b = normalise(baseSettings, isOrb);
    var dims = [];
    if (!isOrb && strategyId === 'trend-volume-gated') { b.volume_gate = true; }
    if (isOrb) {
      dims.push({ key: 'band_candle_minutes', label: 'Band candle size',
        values: withBase([15, 60, 240], b.band_candle_minutes),
        rangeText: '15, 60 or 240 minute band candles',
        apply: function (s, v) { s.band_candle_minutes = v; } });
      dims.push({ key: 'stop', label: 'Stop', stopVariants: stopVariantsFor(b, true),
        apply: function (s, v) {
          s.stop_mode = v.mode;
          if (v.mode === 'atr') { s.stop_atr = v.value; }
        } });
      dims.push({ key: 'atr_period', label: 'ATR period',
        values: withBase(ATR_VALUES, b.atr_period),
        rangeText: '7, 10, 14, 20, 30 bars',
        apply: function (s, v) { s.atr_period = v; } });
      dims.push({ key: 'exit_mode', label: 'Target / exit',
        values: ['day_close', 'target_1.5', 'target_2', 'target_3'],
        rangeText: 'day close, 1.5x, 2x or 3x stop target',
        apply: function (s, v) { s.exit_mode = v; } });
      dims.push({ key: 'max_band_atr', label: 'Max band width (ATR)',
        values: withBase([2.0, 3.0, 4.5, 6.0, 9.0, 12.0], b.max_band_atr),
        rangeText: '2 to 12 ATR',
        apply: function (s, v) { s.max_band_atr = v; } });
    } else {
      // Every trade-changing trend/engine setting is a separate dimension:
      // entry average, exit average, entry type, breakout lookback, slope
      // lookback, ATR period, stop type, stop factor, take profit, volume gate,
      // volume average, volume factor and volume direction agreement.
      dims.push({ key: 'entry_ma', label: 'Fast average (bars)',
        values: withBase(AVG_VALUES, b.entry_ma),
        rangeText: '5 to 200 bars (every whole bar, step 1)',
        apply: function (s, v) { s.entry_ma = v; } });
      dims.push({ key: 'exit_ma', label: 'Slow average (bars)',
        values: withBase(AVG_VALUES, b.exit_ma),
        rangeText: '5 to 200 bars (every whole bar, step 1)',
        apply: function (s, v) { s.exit_ma = v; } });
      dims.push({ key: 'entry_type', label: 'Entry type',
        values: withBase(['breakout', 'cross'], b.entry_type),
        rangeText: 'breakout (fresh N-bar high) or cross (close crosses above the entry average)',
        apply: function (s, v) { s.entry_type = v; } });
      dims.push({ key: 'breakout', label: 'Entry lookback (bars)',
        values: withBase(BREAKOUT_VALUES, b.breakout),
        rangeText: '5 to 100 bars (every whole bar, step 1)',
        apply: function (s, v) { s.breakout = v; } });
      dims.push({ key: 'slope_lb', label: 'Slope lookback (bars)',
        values: withBase(SLOPE_VALUES, b.slope_lb),
        rangeText: '2 to 30 bars (every whole bar, step 1)',
        apply: function (s, v) { s.slope_lb = v; } });
      dims.push({ key: 'atr_period', label: 'ATR period (bars)',
        values: withBase(ATR_VALUES, b.atr_period),
        rangeText: '7, 10, 14, 20 or 30 bars',
        apply: function (s, v) { s.atr_period = v; } });
      dims.push({ key: 'stop_mode', label: 'Stop type',
        values: withBase(['atr', 'pct'], b.stop_mode),
        rangeText: 'ATR multiple or percent of entry',
        apply: function (s, v) { setStopMode(s, v); } });
      dims.push({ key: 'stop_value', label: 'Stop factor',
        values: withBase(STOP_FACTORS, stopFactorOf(b)),
        rangeText: '1 to 6 in 0.5 steps (x ATR, or 1% to 6% below entry for a percent stop)',
        apply: function (s, v) { setStopValue(s, v); } });
      dims.push({ key: 'take_profit_r', label: 'Take profit (R)',
        values: withBase(TAKE_PROFIT_VALUES, b.take_profit_r),
        rangeText: '0 (off), 1.5, 2 or 3 x stop distance',
        apply: function (s, v) { s.take_profit_r = v; } });
      dims.push({ key: 'volume_gate', label: 'Volume gate',
        values: withBase([false, true], !!b.volume_gate),
        rangeText: 'off or on (signal bar volume must beat its average)',
        apply: function (s, v) { s.volume_gate = !!v; } });
      dims.push({ key: 'volume_lookback', label: 'Volume average (bars)',
        values: withBase(VOLUME_LOOKBACK_VALUES, b.volume_lookback),
        rangeText: '5 to 100 bars (every whole bar, step 1)',
        apply: function (s, v) { s.volume_lookback = v; } });
      dims.push({ key: 'volume_factor', label: 'Volume factor',
        values: withBase(VOLUME_FACTOR_VALUES, b.volume_factor),
        rangeText: '1.0 to 3.0 in 0.1 steps',
        apply: function (s, v) { s.volume_factor = v; } });
      dims.push({ key: 'volume_direction', label: 'Volume direction agreement',
        values: withBase([false, true], !!b.volume_direction),
        rangeText: 'off or on (volume above prior bar and close at/above open)',
        apply: function (s, v) { s.volume_direction = !!v; } });
    }
    return { dims: dims, isOrb: isOrb, base: b, strategyId: strategyId || null };
  }

  function dimValues(dim) {
    if (dim.stopVariants) { return dim.stopVariants; }
    return dim.values;
  }

  function dimText(dim, value) {
    if (dim.stopVariants) { return value.label; }
    return String(value);
  }

  function describeSpace(space) {
    var varied = space.dims.map(function (d) {
      var vals = dimValues(d);
      var texts = vals.map(function (v) { return dimText(d, v); });
      var range;
      if (d.stopVariants) {
        var atr = vals.filter(function (v) { return v.mode === 'atr' && v.value != null; }).map(function (v) { return v.value; });
        var pct = vals.filter(function (v) { return v.mode === 'pct' && v.value != null; }).map(function (v) { return v.value; });
        var parts = [];
        if (space.isOrb) { parts.push('other side of band'); }
        if (atr.length) {
          var lo = Math.min.apply(null, atr), hi = Math.max.apply(null, atr);
          parts.push((lo === hi ? trimNum(lo, 2) : trimNum(lo, 2) + ' to ' + trimNum(hi, 2)) + ' x ATR' +
            (space.isOrb ? '' : ' (ATR period varies)')); 
        }
        if (pct.length) {
          var plo = Math.min.apply(null, pct) * 100, phi = Math.max.apply(null, pct) * 100;
          parts.push((plo === phi ? plo : plo + ' to ' + phi) + '% of entry');
        }
        range = parts.join(', or ');
      } else if (d.rangeText) {
        range = d.rangeText;
      } else if (typeof vals[0] === 'number') {
        var lo2 = Math.min.apply(null, vals), hi2 = Math.max.apply(null, vals);
        range = lo2 === hi2 ? String(lo2) : lo2 + ' to ' + hi2;
      } else {
        range = texts.join(', ');
      }
      return { key: d.key, label: d.label, range: range, values: texts };
    });
    var fixed = space.isOrb
      ? [
          { label: 'Risk per trade', value: (Number(space.base.risk_pct) * 100).toFixed(2) + '%', note: 'held fixed, never varied and never higher' },
          { label: 'Slippage per fill', value: (Number(space.base.slippage) * 100).toFixed(3) + '%', note: 'held fixed, never cheaper' },
          { label: 'Starting balance', value: '$' + Number(space.base.starting_balance).toFixed(0), note: 'held fixed' }
        ]
      : [
          { label: 'Risk per trade', value: (Number(space.base.risk_pct) * 100).toFixed(2) + '%', note: 'held fixed, never varied and never higher' },
          { label: 'Fee per fill', value: (Number(space.base.fee) * 100).toFixed(3) + '%', note: 'held fixed, never cheaper' },
          { label: 'Slippage per fill', value: (Number(space.base.slippage) * 100).toFixed(3) + '%', note: 'held fixed, never cheaper' },
          { label: 'Starting balance', value: '$' + Number(space.base.starting_balance).toFixed(0), note: 'held fixed' }
        ];
    return { fields: varied, fixed: fixed };
  }

  // Deterministic PRNG (mulberry32).
  function makeRng(seed) {
    var a = (seed >>> 0) || 1;
    return function () {
      a = (a + 0x6D2B79F5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function shuffled(arr, rng) {
    var out = arr.slice();
    for (var i = out.length - 1; i > 0; i--) {
      var j = Math.floor(rng() * (i + 1));
      var tmp = out[i]; out[i] = out[j]; out[j] = tmp;
    }
    return out;
  }

  function applyDims(base, space, picks) {
    var raw = clone(base);
    space.dims.forEach(function (d, i) { d.apply(raw, picks[i]); });
    return normalise(raw, space.isOrb);
  }

  // Coarse sweep levels: a few wide steps per field (up to 8), so the first
  // stage spans the whole range before the coordinate sweep refines it.
  function coarseValues(dim, levels) {
    var vals = dimValues(dim);
    var n = Math.max(2, Math.floor(levels || 8));
    if (vals.length <= n) { return vals.slice(); }
    var out = [];
    for (var i = 0; i < n; i++) {
      var idx = Math.round(i * (vals.length - 1) / (n - 1));
      if (out.indexOf(vals[idx]) < 0) { out.push(vals[idx]); }
    }
    return out;
  }

  function spreadColumn(vals, n) {
    var col = new Array(n);
    if (vals.length === 1) {
      for (var i = 0; i < n; i++) { col[i] = vals[0]; }
      return col;
    }
    for (var j = 0; j < n; j++) {
      var idx = n === 1 ? 0 : Math.round(j * (vals.length - 1) / Math.max(1, n - 1));
      col[j] = vals[idx];
    }
    return col;
  }

  // Latin-hypercube style joint sample over all dims: each field covers the
  // whole range evenly, and each row mixes every field at once. When levels is
  // given only that many wide levels per field are used (coarse sweep).
  function sampleSpace(space, n, seed, levels) {
    n = Math.max(1, Math.floor(n));
    var rng = makeRng(seed);
    var dims = space.dims;
    function sourceVals(d) { return levels ? coarseValues(d, levels) : dimValues(d); }
    var seqs = dims.map(function (d) {
      return shuffled(spreadColumn(sourceVals(d), n), rng);
    });
    var baseKey = settingsKey(space.base, space.isOrb);
    var out = [], seen = {};
    var attempt = 0;
    while (out.length < n && attempt < Math.max(n * 4, n + 20)) {
      attempt++;
      if (attempt > 1) {
        seqs = dims.map(function (d) {
          var vals = sourceVals(d);
          var col = new Array(n);
          for (var i = 0; i < n; i++) { col[i] = vals[Math.floor(rng() * vals.length)]; }
          return shuffled(col, rng);
        });
      }
      for (var row = 0; row < n && out.length < n; row++) {
        var picks = seqs.map(function (col) { return col[row]; });
        var s = applyDims(space.base, space, picks);
        var key = settingsKey(s, space.isOrb);
        if (key === baseKey || seen[key]) { continue; }
        seen[key] = true;
        out.push({ settings: s, key: key });
      }
    }
    return out;
  }

  function dimNearestIndex(dim, settings, isOrb) {
    var vals = dimValues(dim);
    if (dim.stopVariants) {
      var mode = settings.stop_mode;
      var value = mode === 'pct' ? settings.stop_value : (mode === 'atr' ? (isOrb ? settings.stop_atr : settings.stop_value) : null);
      var best = 0, bestScore = Infinity;
      for (var i = 0; i < vals.length; i++) {
        var v = vals[i];
        if (v.mode !== mode) { continue; }
        var score = value == null || v.value == null ? 0 : Math.abs(Number(v.value) - Number(value));
        if (score < bestScore) { bestScore = score; best = i; }
      }
      return best;
    }
    if (dim.key === 'stop_value' && !isOrb) {
      var factor = stopFactorOf(settings);
      var nearF = 0, bestFactorDiff = Infinity;
      for (var f = 0; f < vals.length; f++) {
        var fd = Math.abs(Number(vals[f]) - factor);
        if (fd < bestFactorDiff) { bestFactorDiff = fd; nearF = f; }
      }
      return nearF;
    }
    if (typeof vals[0] === 'number') {
      var cur = Number(settings[dim.key]);
      var near = 0, bestDiff = Infinity;
      for (var j = 0; j < vals.length; j++) {
        var diff = Math.abs(Number(vals[j]) - cur);
        if (diff < bestDiff) { bestDiff = diff; near = j; }
      }
      return near;
    }
    var idx = vals.indexOf(settings[dim.key]);
    return idx >= 0 ? idx : 0;
  }

  // Second pass: one-field neighbours of the top few settings. Only one field
  // changes per row, so this tests whether the top region is a plateau rather
  // than a single lucky point.
  function neighbourPool(topSettings, space, rng, seenKeys, countLimit) {
    var dims = space.dims;
    var pool = [], inPool = {};
    function add(raw) {
      if (pool.length >= countLimit) { return; }
      var s = normalise(raw, space.isOrb);
      var key = settingsKey(s, space.isOrb);
      if (seenKeys[key] || inPool[key]) { return; }
      inPool[key] = true;
      pool.push({ settings: s, key: key });
    }
    var tops = topSettings.slice(0, 3);
    tops.forEach(function (top) {
      dims.forEach(function (d) {
        var vals = dimValues(d);
        var baseIdx = dimNearestIndex(d, top, space.isOrb);
        [-1, 1, -2, 2, -3, 3].forEach(function (off) {
          var ni = baseIdx + off;
          if (ni < 0 || ni >= vals.length) { return; }
          var raw = clone(top);
          d.apply(raw, vals[ni]);
          add(raw);
        });
      });
    });
    return shuffled(pool, rng);
  }

  // Kept as an alias for older callers; the zoom is now the neighbour pass.
  function zoomPool(topSettings, space, rng, seenKeys, countLimit) {
    return neighbourPool(topSettings, space, rng, seenKeys, countLimit);
  }

  // ---------------------------------------------------------------------------
  // Fast period clipping: drop bars after the period end and keep a warmup
  // window before the start. Trailing indicators on the retained bars are
  // identical to the full series, so the engine gives the same result.
  // ---------------------------------------------------------------------------
  function lowerBound(bars, t) {
    var lo = 0, hi = bars.length;
    while (lo < hi) {
      var mid = (lo + hi) >> 1;
      if (bars[mid].t < t) { lo = mid + 1; } else { hi = mid; }
    }
    return lo;
  }
  function upperBound(bars, t) {
    var lo = 0, hi = bars.length;
    while (lo < hi) {
      var mid = (lo + hi) >> 1;
      if (bars[mid].t <= t) { lo = mid + 1; } else { hi = mid; }
    }
    return lo;
  }
  function clippedSeries(series, startTs, endTs) {
    return (series || []).map(function (s) {
      var bars = (s.bars || []).slice().sort(function (a, b) { return a.t - b.t; });
      var a = Math.max(0, lowerBound(bars, startTs) - WARMUP_BARS);
      var b = upperBound(bars, endTs);
      var out = { key: s.key, label: s.label, bars: bars.slice(a, b) };
      if (s.spread_pips !== undefined && s.spread_pips !== null) { out.spread_pips = s.spread_pips; }
      if (s.pair) { out.pair = s.pair; }
      return out;
    });
  }
  function countBars(series, startTs, endTs) {
    var n = 0;
    (series || []).forEach(function (s) {
      var bars = s.bars || [];
      n += Math.max(0, upperBound(bars, endTs) - lowerBound(bars, startTs));
    });
    return n;
  }

  function fmtSignedPts(v) {
    if (v === null || v === undefined || !isFinite(v)) { return 'n/a'; }
    return (v > 0 ? '+' : '') + v.toFixed(2);
  }

  // Main entry. opts: {series, baseSettings, isOrb, startTs, endTs, frac?,
  // maxCandidates?, validateTop?, slices?, simulate?}. simulate(settings,
  // startTs, endTs, series) can be passed in tests; the page uses the engine.
  function runSearch(opts) {
    if (!BT) { throw new Error('backtest engine is not loaded'); }
    var isOrb = !!opts.isOrb;
    var base = normalise(opts.baseSettings, isOrb);
    var strategyId = opts.strategyId || null;
    if (!isOrb && strategyId === 'trend-volume-gated') { base.volume_gate = true; }
    else if (!isOrb && strategyId === 'trend-breakout') { base.volume_gate = false; }
    var sliceCount = (opts.slices === undefined || opts.slices === null) ? WALK_SLICES : Math.max(1, Math.floor(Number(opts.slices)));
    var periodInfo = buildPeriods(opts.startTs, opts.endTs, sliceCount);
    var split = periodInfo.split;
    var rawSeries = (opts.series || []).map(function (s) {
      var o = { key: s.key, label: s.label, bars: (s.bars || []).slice().sort(function (a, b) { return a.t - b.t; }) };
      if (s.spread_pips !== undefined && s.spread_pips !== null) { o.spread_pips = s.spread_pips; }
      if (s.pair) { o.pair = s.pair; }
      return o;
    });
    var tuneBars = countBars(rawSeries, split.train.start, split.train.end);
    var tuneBudget;
    if (opts.maxCandidates !== undefined && opts.maxCandidates !== null) {
      tuneBudget = Math.max(1, Math.floor(Number(opts.maxCandidates)));
    } else {
      tuneBudget = Math.max(MIN_TUNE_BUDGET, Math.min(MAX_CANDIDATES,
        Math.floor(TUNE_BAR_BUDGET / Math.max(1, tuneBars))));
    }
    var simulateFn = opts.simulate || function (settings, a, b, series) {
      return isOrb ? BT.simulateOrb(series || opts.series, settings, a, b)
        : BT.simulate(series || opts.series, settings, a, b);
    };
    var space = buildSpace(base, isOrb, strategyId);
    var spaceInfo = describeSpace(space);
    var fields = spaceInfo.fields.map(function (f) { return f.label; });
    var baseKey = settingsKey(base, isOrb);
    var tried = 0, totalRuns = 0;
    var timeLimitMs = (opts.timeLimitMs === undefined || opts.timeLimitMs === null)
      ? 0 : Math.max(0, Number(opts.timeLimitMs));
    var deadline = timeLimitMs > 0 ? Date.now() + timeLimitMs : Infinity;
    function timedOut() { return Date.now() > deadline; }

    function evaluate(settings, period) {
      totalRuns++;
      return summariseResult(simulateFn(settings, period.start, period.end, period.clipped));
    }
    function evaluateRaw(settings, period, useClip) {
      totalRuns++;
      return simulateFn(settings, period.start, period.end, useClip ? period.clipped : rawSeries);
    }

    // Prepare clipped series for each period once.
    var tunePeriod = { name: 'Tune block', kind: 'tune', start: split.train.start, end: split.train.end };
    tunePeriod.clipped = opts.simulate ? rawSeries : clippedSeries(rawSeries, tunePeriod.start, tunePeriod.end);
    var periods = periodInfo.periods.map(function (p) {
      return {
        name: p.name, kind: p.kind, start: p.start, end: p.end,
        clipped: opts.simulate ? rawSeries : clippedSeries(rawSeries, p.start, p.end)
      };
    });

    var baseTrain = evaluate(base, tunePeriod);
    var seen = {};
    seen[baseKey] = { id: 'Current settings', settings: base, key: baseKey, train: baseTrain,
      changes: [], changesText: 'Current settings', isBase: true };

    function record(raw) {
      var s = normalise(raw, isOrb);
      var key = settingsKey(s, isOrb);
      if (seen[key]) { return null; }
      var train = evaluate(s, tunePeriod);
      var changes = diffSettings(base, s, isOrb, strategyId);
      var entry = { settings: s, key: key, train: train, changes: changes,
        changesText: changesText(changes) };
      seen[key] = entry;
      tried++;
      return entry;
    }
    function rankedEntries() {
      var list = Object.keys(seen).map(function (k) { return seen[k]; })
        .filter(function (e) { return !e.isBase; })
        .map(function (e) { return { id: e.key, key: e.key, metrics: e.train, entry: e }; });
      return rankCandidates(list).map(function (x) { return x.entry; });
    }

    function bestRawEntry() {
      var all = Object.keys(seen).map(function (k) { return seen[k]; }).filter(function (e) { return !e.isBase; });
      all.sort(function (a, b) { return compareMetrics(a.train, b.train) || String(a.key).localeCompare(String(b.key)); });
      return all[0] || null;
    }
    function partialResult(stage) {
      var best = rankedEntries()[0] || bestRawEntry();
      return {
        split: split, periods: periodInfo.periods, sliceCount: periodInfo.slices.length,
        foldCount: periodInfo.slices.length, holdout: periodInfo.holdout,
        fields: fields, variedFields: spaceInfo.fields, fixedFields: spaceInfo.fixed,
        tried: tried, totalRuns: totalRuns, passes: 3,
        stages: { coarse: coarseTried, coordinate: coordinateTried, neighbours: neighboursTried,
                  zoom: neighboursTried, validation: 0 },
        budget: { tuneSettings: tuneBudget, maxSettings: MAX_CANDIDATES, minSettings: MIN_TUNE_BUDGET,
                  dataBars: tuneBars, validationTop: 0, validateTopMax: VALIDATE_TOP,
                  periods: periodInfo.periods.length, seed: SEED, timeLimitMs: timeLimitMs },
        cap: tuneBudget, maxCandidates: MAX_CANDIDATES, minTrades: MIN_TRADES,
        rejected_train: Object.keys(seen).map(function (k) { return seen[k]; })
          .filter(function (e) { return !e.isBase && e.train.reject; }).length,
        base: { id: 'Current settings', label: 'Current settings', settings: base, changes: [],
                changesText: 'Current settings', train: baseTrain, folds: null, slices: [],
                test: null, isBase: true, use: false },
        rows: [], challenger: null,
        incomplete: true,
        partial: { stage: stage, tried: tried, budget: tuneBudget,
                   bestSettings: best ? best.settings : null, bestTrain: best ? best.train : null },
        verdict: { kind: 'incomplete',
          text: 'Search did not finish inside the browser time limit. Partial progress: ' + tried + ' of ' +
            tuneBudget + ' settings tried on the tune block (' + stage + '). No setting is offered and there is no unseen verdict.' },
        verdictDetail: '', assessment: 'The search stopped early and made no recommendation.',
        note: 'Fee, spread and slippage are modelled in every run by the same engine. ' +
          'Risk per trade, fee, slippage and starting balance stayed fixed at your values. ' +
          'The search stopped at the time limit, so this is partial progress only. No live bot or paper test was changed.'
      };
    }

    // Stage 1: coarse joint sweep over a few wide levels of every rule field.
    var rng = makeRng(SEED);
    var coarseTarget = Math.max(1, Math.min(tuneBudget, Math.floor(tuneBudget * 0.35)));
    var coarse = sampleSpace(space, coarseTarget, SEED, 8);
    var coarseTried = 0, coordinateTried = 0, neighboursTried = 0;
    for (var ci = 0; ci < coarse.length && tried < coarseTarget; ci++) {
      if (timedOut()) { return partialResult('coarse sweep'); }
      if (record(coarse[ci].settings)) { coarseTried++; }
    }
    if (timedOut()) { return partialResult('coarse sweep'); }

    // Stage 2: coordinate sweep around the best coarse point, refining one
    // field at a time. Each round tries the nearest untried value of each
    // field; when a field improves the best point, later fields recenter on it.
    var coordinateEnd = Math.max(tried, Math.floor(tuneBudget * 0.8));
    if (tried < coordinateEnd) {
      var currentBest = rankedEntries()[0] || bestRawEntry();
      if (currentBest) {
        var centers = space.dims.map(function () { return null; });
        var cursors = space.dims.map(function () { return 0; });
        var guardRounds = 0;
        while (tried < coordinateEnd && guardRounds < 400) {
          guardRounds++;
          var anyLeft = false;
          for (var di = 0; di < space.dims.length && tried < coordinateEnd; di++) {
            if (timedOut()) { return partialResult('coordinate sweep'); }
            var d = space.dims[di];
            var vals = dimValues(d);
            var center = dimNearestIndex(d, currentBest.settings, isOrb);
            if (centers[di] !== center) { centers[di] = center; cursors[di] = 0; }
            var order = [center];
            for (var off = 1; off < vals.length; off++) {
              if (center - off >= 0) { order.push(center - off); }
              if (center + off < vals.length) { order.push(center + off); }
              if (order.length >= vals.length) { break; }
            }
            var picked = null;
            while (cursors[di] < order.length) {
              var raw = clone(currentBest.settings);
              d.apply(raw, vals[order[cursors[di]++]]);
              var ns = normalise(raw, isOrb);
              var nkey = settingsKey(ns, isOrb);
              if (seen[nkey]) { continue; }
              picked = ns;
              break;
            }
            if (!picked) { continue; }
            anyLeft = true;
            var entry = record(picked);
            if (entry) {
              coordinateTried++;
              if (betterThan(entry.train, currentBest.train)) { currentBest = entry; }
            }
          }
          if (!anyLeft) { break; }
        }
      }
    }
    if (timedOut()) { return partialResult('coordinate sweep'); }

    // Stage 3: second pass over one-field neighbours of the top few settings.
    var neighbourTarget = Math.max(0, tuneBudget - tried);
    if (neighbourTarget > 0) {
      var topForNeigh = rankedEntries().slice(0, 3);
      if (!topForNeigh.length) {
        var rawAll = Object.keys(seen).map(function (k) { return seen[k]; }).filter(function (e) { return !e.isBase; });
        rawAll.sort(function (a, b) { return compareMetrics(a.train, b.train); });
        topForNeigh = rawAll.slice(0, 3);
      }
      var pool = neighbourPool(topForNeigh.map(function (e) { return e.settings; }), space, rng, seen,
        Math.max(neighbourTarget * 4, neighbourTarget + 80));
      for (var ni = 0; ni < pool.length && tried < tuneBudget; ni++) {
        if (timedOut()) { return partialResult('neighbour pass'); }
        if (record(pool[ni].settings)) { neighboursTried++; }
      }
    }
    var zoomTried = neighboursTried;
    if (timedOut()) { return partialResult('tuning'); }

    var ranked = rankedEntries();
    var validateTop = (opts.validateTop === undefined || opts.validateTop === null)
      ? VALIDATE_TOP : Math.max(0, Math.floor(Number(opts.validateTop)));
    var shortlist = ranked.slice(0, validateTop);

    // Stage 3: validate baseline and top settings on unseen periods.
    function evaluatePeriods(settings) {
      var sliceResults = [];
      var sliceMetrics = [];
      periodInfo.slices.forEach(function (sp, i) {
        var period = periods.filter(function (p) { return p.kind === 'walk_forward'; })[i] ||
          { start: sp.start, end: sp.end, clipped: rawSeries };
        var res = evaluateRaw(settings, period, !opts.simulate);
        sliceResults.push(res);
        sliceMetrics.push(summariseResult(res));
      });
      var holdoutPeriod = periods.filter(function (p) { return p.kind === 'holdout'; })[0] ||
        { start: periodInfo.holdout.start, end: periodInfo.holdout.end, clipped: rawSeries };
      var holdoutRes = evaluateRaw(settings, holdoutPeriod, !opts.simulate);
      var holdoutMetrics = summariseResult(holdoutRes);
      return {
        slices: sliceMetrics,
        folds: summariseResults(sliceResults),
        test: holdoutMetrics
      };
    }

    if (timedOut()) { return partialResult('validation not started'); }
    var baseVal = evaluatePeriods(base);
    var baseRow = {
      id: 'Current settings', label: 'Current settings', settings: base, changes: [],
      changesText: 'Current settings', train: baseTrain, folds: baseVal.folds,
      slices: baseVal.slices, test: baseVal.test, isBase: true, use: false
    };
    var rows = [baseRow];
    var validationAborted = false;
    shortlist.forEach(function (e, i) {
      if (timedOut()) { validationAborted = true; return; }
      var val = evaluatePeriods(e.settings);
      rows.push({
        id: 'Tune setting ' + (i + 1), label: 'Tune setting ' + (i + 1), key: e.key,
        settings: e.settings, changes: e.changes, changesText: e.changesText,
        train: e.train, folds: val.folds, slices: val.slices, test: val.test,
        isBase: false, use: false, status: ''
      });
    });

    if (timedOut()) { return partialResult('validation'); }

    function sliceFailure(row) {
      var list = row.slices || [];
      if (!list.length) { return 'no walk-forward slice result'; }
      for (var i = 0; i < list.length; i++) {
        if (list[i].reject) {
          return 'Failed walk-forward slice ' + (i + 1) + ' of ' + list.length + ': ' + list[i].reject;
        }
      }
      return null;
    }
    function rowFailure(row) {
      if (row.train.reject) { return 'Failed tune block: ' + row.train.reject; }
      if (row.folds.reject) { return 'Failed walk-forward slices: ' + row.folds.reject; }
      var sf = sliceFailure(row);
      if (sf) { return sf; }
      if (row.test.reject) { return 'Failed newest 30% holdout: ' + row.test.reject; }
      if (!(baseTrain.reject || betterThan(row.train, baseTrain))) {
        return 'Did not beat current settings on the tune block';
      }
      var fb = beatsOnUnseen(row.folds, baseRow.folds);
      if (!fb.beat) { return 'Failed walk-forward slices against current settings: ' + fb.reason; }
      var tb = beatsOnUnseen(row.test, baseRow.test);
      if (!tb.beat) { return 'Failed newest 30% holdout against current settings: ' + tb.reason; }
      return null;
    }

    // A setting is offered only if it passes every money-after-fees test on
    // every walk-forward slice and on the newest 30% holdout, and beats the
    // current settings on both.
    var qualifying = [];
    rows.forEach(function (row) {
      if (row.isBase) { return; }
      var fail = rowFailure(row);
      if (!fail) { qualifying.push(row); }
      else { row.status = 'Not offered: ' + fail; }
    });
    var challengerRow = null;
    if (qualifying.length) {
      var foldRanked = rankCandidates(qualifying.map(function (r) {
        return { id: r.id, key: r.key, metrics: r.folds, row: r };
      }));
      if (foldRanked.length) { challengerRow = foldRanked[0].row; }
    }
    if (challengerRow) {
      challengerRow.use = true;
      challengerRow.status = 'Offered: passed every unseen test on all walk-forward slices and the holdout, and beat current settings on both.';
    }
    rows.forEach(function (row) {
      if (row.isBase || row === challengerRow || row.status) { return; }
      row.status = 'Not offered: passed the unseen tests, but another setting ranked higher.';
    });
    var challenger = challengerRow ? challengerRow.key : null;
    var rejectedTrain = Object.keys(seen).map(function (k) { return seen[k]; })
      .filter(function (e) { return !e.isBase && e.train.reject; }).length;

    var verdict;
    var verdictDetail = '';
    var btest = baseVal.test;
    var basePasses = !btest.reject;
    var baseLoses = Number(btest.total_return_pct) <= 0 || Number(btest.median_trade_pct) <= 0 ||
      (btest.profit_factor !== null && btest.profit_factor !== undefined && btest.profit_factor < 1);
    var baseNumbers = 'total return ' + fmtSignedPts(btest.total_return_pct) + '%, median trade ' +
      fmtSignedPts(btest.median_trade_pct) + '%, profit factor ' +
      (btest.profit_factor === null || btest.profit_factor === undefined ? 'n/a' : Number(btest.profit_factor).toFixed(2)) +
      ', worst stretch ' + Number(btest.max_drawdown_pct || 0).toFixed(1) + '%, ' + btest.trades + ' trades';
    var bh = btest.buy_hold_pct;
    var buyHoldText;
    if (bh === null || bh === undefined || !isFinite(Number(bh))) {
      buyHoldText = 'Buy and hold could not be compared on this data.';
    } else if (btest.total_return_pct > Number(bh)) {
      buyHoldText = 'The current settings did better than buy and hold on the same unseen data (' +
        fmtSignedPts(btest.total_return_pct) + '% vs ' + fmtSignedPts(Number(bh)) + '%).';
    } else if (btest.total_return_pct < Number(bh)) {
      buyHoldText = 'Buy and hold did better than the current settings on the same unseen data (' +
        fmtSignedPts(Number(bh)) + '% vs ' + fmtSignedPts(btest.total_return_pct) + '%).';
    } else {
      buyHoldText = 'The current settings matched buy and hold on the same unseen data (' +
        fmtSignedPts(btest.total_return_pct) + '%).';
    }
    if (!(btest.trades >= MIN_TRADES)) {
      verdict = { kind: 'insufficient',
        text: 'Not enough trades out of sample to judge (' + btest.trades + ' trades; need ' + MIN_TRADES + '). Keep current settings.' };
    } else if (!challengerRow) {
      if (basePasses) {
        verdict = { kind: 'keep',
          text: 'No searched setting passed every unseen test. The current settings passed on unseen data, so keep them.' };
        verdictDetail = 'Current settings on the newest 30% holdout after costs: ' + baseNumbers + '. ' + buyHoldText +
          ' None of the ' + shortlist.length + ' tune-passed settings passed every walk-forward slice and the holdout and beat the current settings on both.';
      } else {
        verdict = { kind: 'none',
          text: 'No setting made money after fees on unseen data. ' +
            (shortlist.length ? '' : 'None of the ' + tried + ' settings tried made money after fees on the tune block, so none was checked out of sample. ') +
            'Current settings also ' + (baseLoses ? 'lost money' : 'failed the unseen tests') + ': ' + baseNumbers + '. ' + buyHoldText };
        verdictDetail = shortlist.length
          ? 'None of the ' + shortlist.length + ' tune-passed settings passed every walk-forward slice and the holdout and beat the current settings on both.'
          : 'None of the ' + tried + ' settings tried on the tune block made money after fees there, so no setting was checked out of sample.';
      }
    } else {
      var beat = beatsOnUnseen(challengerRow.test, baseRow.test);
      if (beat.beat) {
        verdict = { kind: 'beat',
          text: challengerRow.label + ' beats current settings out of sample by ' + fmtSignedPts(beat.delta_return) +
            '% total return (' + fmtSignedPts(challengerRow.test.total_return_pct) + '% vs ' +
            fmtSignedPts(baseRow.test.total_return_pct) + '%), with ' + challengerRow.test.trades + ' trades.' };
        verdictDetail = 'It passed every unseen test on all ' + periodInfo.slices.length +
          ' walk-forward slices and the newest 30% holdout, and beat the current settings on both (whole curve, fees included).';
      } else {
        challengerRow.use = false;
        challengerRow.status = 'Not offered: ' + beat.reason;
        verdict = { kind: basePasses ? 'keep' : 'none',
          text: basePasses
            ? 'No searched setting passed every unseen test. The current settings passed on unseen data, so keep them.'
            : 'No setting made money after fees on unseen data. Current settings also ' +
              (baseLoses ? 'lost money' : 'failed the unseen tests') + ': ' + baseNumbers + '. ' + buyHoldText,
          detail: '' };
        verdictDetail = 'The tune-block and walk-forward pick (' + challengerRow.label + ') failed the newest 30% holdout: ' +
          beat.reason + '.';
      }
    }

    var assessment;
    if (verdict.kind === 'beat') {
      assessment = 'A joint search over all rule fields found a setting that passed every unseen test and beat the current settings on the walk-forward slices and the newest 30% holdout.';
    } else if (verdict.kind === 'insufficient') {
      assessment = 'There are too few trades out of sample to judge these settings. More settings would not fix a short sample.';
    } else if (verdict.kind === 'none') {
      assessment = 'Searched ' + tried + ' settings across ' + fields.length + ' rule fields jointly, then checked the top ' +
        shortlist.length + ' on ' + periodInfo.periods.length + ' unseen periods. No setting made money after fees on unseen data, so no candidate was offered.';
    } else {
      assessment = 'Searched ' + tried + ' settings across ' + fields.length + ' rule fields jointly, then checked the top ' +
        shortlist.length + ' on ' + periodInfo.periods.length + ' unseen periods. No searched setting beat the current settings on unseen data, so keep them.';
    }

    var note = 'Fee, spread and slippage are modelled in every run by the same engine. ' +
      'Fields varied jointly: ' + spaceInfo.fields.map(function (f) { return f.label + ' (' + f.range + ')'; }).join('; ') + '. ' +
      'Risk per trade, fee and slippage stayed at your values (never higher risk, never cheaper costs). ' +
      'A setting needs at least ' + MIN_TRADES + ' trades in a block and must make money after fees there (profit factor above 1, total return above 0, median trade above 0). ' +
      'Unseen validation: ' + periodInfo.slices.length + ' walk-forward slices across the newest 30% (each judged after all older history) plus the whole newest 30% holdout. ' +
      'Fixed seed ' + SEED + '. No live bot or paper test was changed.';

    return {
      split: split,
      periods: periodInfo.periods,
      sliceCount: periodInfo.slices.length,
      foldCount: periodInfo.slices.length,
      holdout: periodInfo.holdout,
      fields: fields,
      variedFields: spaceInfo.fields,
      fixedFields: spaceInfo.fixed,
      tried: tried,
      totalRuns: totalRuns,
      passes: 3,
      stages: { coarse: coarseTried, coordinate: coordinateTried, neighbours: neighboursTried,
                zoom: zoomTried, validation: shortlist.length },
      incomplete: false,
      budget: {
        tuneSettings: tuneBudget,
        maxSettings: MAX_CANDIDATES,
        minSettings: MIN_TUNE_BUDGET,
        dataBars: tuneBars,
        validationTop: shortlist.length,
        validateTopMax: validateTop,
        periods: periodInfo.periods.length,
        seed: SEED,
        timeLimitMs: timeLimitMs
      },
      cap: tuneBudget,
      maxCandidates: MAX_CANDIDATES,
      minTrades: MIN_TRADES,
      rejected_train: rejectedTrain,
      base: baseRow,
      rows: rows,
      challenger: challenger,
      verdict: verdict,
      verdictDetail: verdictDetail,
      assessment: assessment,
      note: note
    };
  }

  var API = {
    SPLIT_FRAC: SPLIT_FRAC, MIN_TRADES: MIN_TRADES, MAX_CANDIDATES: MAX_CANDIDATES,
    MIN_TUNE_BUDGET: MIN_TUNE_BUDGET, TUNE_BAR_BUDGET: TUNE_BAR_BUDGET,
    VALIDATE_TOP: VALIDATE_TOP, WALK_SLICES: WALK_SLICES, SEED: SEED,
    BROWSER_TIME_MS: BROWSER_TIME_MS,
    AVG_VALUES: AVG_VALUES, BREAKOUT_VALUES: BREAKOUT_VALUES, SLOPE_VALUES: SLOPE_VALUES,
    ATR_VALUES: ATR_VALUES, STOP_FACTORS: STOP_FACTORS, TAKE_PROFIT_VALUES: TAKE_PROFIT_VALUES,
    VOLUME_LOOKBACK_VALUES: VOLUME_LOOKBACK_VALUES, VOLUME_FACTOR_VALUES: VOLUME_FACTOR_VALUES,
    median: median, splitRange: splitRange, buildPeriods: buildPeriods,
    rejectReason: rejectReason, summariseResult: summariseResult, summariseResults: summariseResults,
    compareMetrics: compareMetrics, betterThan: betterThan, rankCandidates: rankCandidates,
    beatsOnUnseen: beatsOnUnseen, settingsKey: settingsKey, diffSettings: diffSettings,
    changesText: changesText, buildCoords: buildCoords, neighboursOf: neighboursOf,
    buildSpace: buildSpace, describeSpace: describeSpace, sampleSpace: sampleSpace,
    coarseValues: coarseValues, neighbourPool: neighbourPool, zoomPool: zoomPool,
    makeRng: makeRng, clippedSeries: clippedSeries,
    fieldSpec: fieldSpec, fmtSignedPts: fmtSignedPts, runSearch: runSearch
  };
  global.BTSearch = API;
  if (typeof module !== 'undefined' && module.exports) { module.exports = API; }
})(typeof window !== 'undefined' ? window : globalThis);
