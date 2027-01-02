/* Backtest engine for the paper-bot platform. READ ONLY.
 *
 * A line-by-line copy of bt_engine.py: same entry / exit / stop arithmetic as
 * rules.py, so the browser, the Python engine and the backtest tool give the
 * same result on the same candles and settings (checked by node in
 * tests/test_backtest_page.py). The page code (drawing, forms) is in
 * docs/backtest.js. This file has no page code, so node can load it directly.
 */
(function (global) {
  'use strict';

  // Same calculator as the dashboard and live bots (loaded before this file in the browser).
  var PC = (typeof PositionCalculator !== 'undefined') ? PositionCalculator : null;
  if (!PC && typeof require === 'function') {
    try { PC = require('./loss-calculator.js'); } catch (e) { PC = null; }
  }

  // =========================================================================
  // Engine (keep in step with bt_engine.py and rules.py)
  // =========================================================================
  var ENGINE_VERSION = 2; // v2: entries fill at the next candle's open after the signal candle
  var MAX_RISK_PCT = 0.02;

  var DEFAULT_PARAMS = {
    entry_ma: 100, breakout: 55, slope_lb: 5, exit_ma: 100,
    entry_type: 'breakout',
    stop_mode: 'pct', stop_value: 0.05, atr_period: 14,
    risk_pct: 0.01, fee: 0.0010, slippage: 0.000155, starting_balance: 10000.0,
    // Volume confirmation gate (research only, default OFF).
    volume_gate: false, volume_lookback: 20, volume_factor: 1.0, volume_direction: false,
    // Fixed take profit in multiples of the stop distance at entry (0 = off).
    take_profit_r: 0.0,
    // Trend shorts (default OFF): mirror the long rule and charge daily borrow.
    allow_shorts: false,
    // Multi-timeframe trend confirmation (research only, default OFF).
    timeframe: '15m', confirm_timeframes: [],
    // Break-even stop after this many R of open profit (0 = off).
    break_even_after_r: 0.0,
    // Leverage and Binance USD-M bracket cap (same calculator as the live bots).
    leverage: 1.0, leverage_max: 1.0
  };
  // Paper assumption: simple daily borrow cost on short notional.
  var SHORT_BORROW_RATE_DAILY = 0.0003;
  var LIMITS = {
    entry_ma: [2, 400], exit_ma: [2, 400], breakout: [2, 400], slope_lb: [1, 60],
    stop_value: [0.0001, 50.0], atr_period: [2, 100], risk_pct: [0.0001, MAX_RISK_PCT],
    fee: [0.0, 0.05], slippage: [0.0, 0.05], starting_balance: [10.0, 10000000.0],
    volume_lookback: [2, 400], volume_factor: [1.0, 5.0], take_profit_r: [0.0, 10.0],
    break_even_after_r: [0.0, 10.0],
    leverage: [1.0, 125.0], leverage_max: [1.0, 125.0]
  };
  var TF_MINUTES = { '5m': 5, '15m': 15, '30m': 30, '1h': 60, '4h': 240, '1d': 1440 };

  function timeframeMinutes(tf) {
    var text = String(tf || '').trim().toLowerCase();
    if (!Object.prototype.hasOwnProperty.call(TF_MINUTES, text)) {
      throw new Error('unknown timeframe: ' + tf);
    }
    return TF_MINUTES[text];
  }

  function _emitClosedBucket(out, bucket, rows, expected, fastSec) {
    if (rows.length !== expected) { return; }
    for (var k = 0; k < rows.length; k++) {
      if (Number(rows[k].t) !== bucket + k * fastSec) { return; }
    }
    var h = rows[0].h, l = rows[0].l, hasVol = true, v = 0.0;
    for (var j = 0; j < rows.length; j++) {
      if (rows[j].h > h) { h = rows[j].h; }
      if (rows[j].l < l) { l = rows[j].l; }
      if (rows[j].v === undefined || rows[j].v === null) { hasVol = false; }
      else { v += Number(rows[j].v); }
    }
    var bar = { t: bucket, o: rows[0].o, h: h, l: l, c: rows[rows.length - 1].c };
    if (hasVol) { bar.v = v; }
    out.push(bar);
  }

  // Same as rules.resample_closed: complete slower buckets only, and with asOf
  // set, only slower candles closed at or before asOf (no lookahead).
  function resampleClosed(fast, fastMinutes, slowMinutes, asOf) {
    var fastMin = Number(fastMinutes), slowMin = Number(slowMinutes);
    if (fastMin <= 0 || slowMin <= 0 || slowMin < fastMin || slowMin % fastMin !== 0) {
      throw new Error('slower timeframe must be a whole multiple of the fast timeframe');
    }
    if (!fast || !fast.length) { return []; }
    var fastSec = fastMin * 60, slowSec = slowMin * 60;
    var expected = slowMin / fastMin;
    var ordered = fast.slice().sort(function (a, b) { return a.t - b.t; });
    var out = [], bucket = null, rows = [];
    for (var i = 0; i < ordered.length; i++) {
      var b = ordered[i], t = Number(b.t), end = t + fastSec;
      if (asOf !== null && asOf !== undefined && end > asOf) { break; }
      var bkt = Math.floor(t / slowSec) * slowSec;
      if (bucket !== null && bkt !== bucket) {
        _emitClosedBucket(out, bucket, rows, expected, fastSec);
        rows = [];
      }
      bucket = bkt;
      rows.push(b);
    }
    if (bucket !== null) { _emitClosedBucket(out, bucket, rows, expected, fastSec); }
    return out;
  }
  var INT_KEYS = { entry_ma: 1, exit_ma: 1, breakout: 1, slope_lb: 1, atr_period: 1, volume_lookback: 1 };

  function asBool(value) {
    if (typeof value === 'boolean') { return value; }
    if (typeof value === 'string') { return ['1', 'true', 'yes', 'on'].indexOf(value.trim().toLowerCase()) >= 0; }
    return !!value;
  }

  // Same as bt_engine.volume_check: never fills or invents volume.
  // Optional per-symbol slippage map (fractions, like slippage). Falls back to
  // the single slippage rate. Same as bt_engine._slip_for.
  function slipFor(p, key, pair, defaultSlip) {
    var m = p.slippage_by_symbol || {};
    var v = m[key];
    if (v === undefined || v === null) { v = m[pair]; }
    return (v === undefined || v === null) ? Number(defaultSlip) : Number(v);
  }

  // Same as bt_engine.trade_extra_stats. A losing streak is consecutive losing
  // closed trades in exit order. Worst losing days is the longest run of UTC
  // trading days with summed P&L below zero; no-trade days are skipped.
  function addTradeExtra(stats, trades) {
    var ordered = trades.slice().sort(function (a, b) {
      var dt = (a.exit_t || 0) - (b.exit_t || 0);
      if (dt !== 0) { return dt; }
      return (a.entry_t || 0) - (b.entry_t || 0);
    });
    var wins = [], losses = [], sum = 0, i;
    for (i = 0; i < ordered.length; i++) {
      var p = ordered[i].pnl || 0.0;
      sum += p;
      if (p > 0) { wins.push(p); } else { losses.push(p); }
    }
    var gp = 0, gl = 0;
    for (i = 0; i < wins.length; i++) { gp += wins[i]; }
    for (i = 0; i < losses.length; i++) { gl += -losses[i]; }
    var avgWin = wins.length ? gp / wins.length : 0.0;
    var avgLoss = losses.length ? gl / losses.length : 0.0;
    var streak = 0, longest = 0;
    for (i = 0; i < ordered.length; i++) {
      if ((ordered[i].pnl || 0.0) <= 0) {
        streak++;
        if (streak > longest) { longest = streak; }
      } else { streak = 0; }
    }
    var byDay = {}, days = [];
    for (i = 0; i < ordered.length; i++) {
      var day = Math.floor((ordered[i].exit_t || 0) / 86400);
      if (byDay[day] === undefined) { byDay[day] = 0.0; days.push(day); }
      byDay[day] += (ordered[i].pnl || 0.0);
    }
    days.sort(function (a, b) { return a - b; });
    var dayStreak = 0, worstDays = 0;
    for (i = 0; i < days.length; i++) {
      if (byDay[days[i]] < 0) {
        dayStreak++;
        if (dayStreak > worstDays) { worstDays = dayStreak; }
      } else { dayStreak = 0; }
    }
    stats.avg_trade_usd = ordered.length ? sum / ordered.length : 0.0;
    stats.avg_win = avgWin;
    stats.avg_loss = avgLoss;
    stats.avg_win_loss_ratio = avgLoss > 0 ? avgWin / avgLoss : null;
    stats.longest_losing_streak = longest;
    stats.worst_losing_days = worstDays;
    return stats;
  }

  function tradeExtraStats(trades) {
    return addTradeExtra({}, trades);
  }

  function volumeCheck(bars) {
    var n = bars.length, missing = 0, zero = 0, negative = 0, usable = 0, i;
    for (i = 0; i < n; i++) {
      var v = bars[i].v;
      if (v === undefined || v === null || !isFinite(Number(v))) { missing++; continue; }
      var fv = Number(v);
      if (fv < 0) { negative++; } else if (fv === 0) { zero++; } else { usable++; }
    }
    var ok = n > 0 && missing === 0 && negative === 0 && zero === 0 && usable === n && usable >= 2;
    var note;
    if (!n) { note = 'no bars'; }
    else if (missing) { note = 'volume missing on ' + missing + ' of ' + n + ' bars; series skipped, volume is never filled with a guess'; }
    else if (negative) { note = 'volume negative on ' + negative + ' of ' + n + ' bars; series skipped'; }
    else if (zero) { note = 'volume zero on ' + zero + ' of ' + n + ' bars; series skipped, volume is never filled with a guess'; }
    else { note = 'volume present on every bar'; }
    return { bars: n, usable: ok, missing: missing, zero: zero, negative: negative, positive: usable,
             first_t: n ? bars[0].t : null, last_t: n ? bars[n - 1].t : null, note: note };
  }

  // Same as bt_engine.volume_signal_ok: no lookahead (bars closed at or before i only).
  function volumeSignalOk(bars, i, lookback, factor, direction) {
    lookback = Math.round(Number(lookback));
    if (i + 1 < lookback || i < 0 || i >= bars.length) { return false; }
    var sum = 0, vols = [], k;
    for (k = i - lookback + 1; k <= i; k++) {
      var v = bars[k].v;
      if (v === undefined || v === null) { return false; }
      var fv = Number(v);
      if (!isFinite(fv) || fv < 0) { return false; }
      vols.push(fv);
      sum += fv;
    }
    var avg = sum / lookback;
    var cur = vols[vols.length - 1];
    if (avg <= 0 || cur <= 0 || cur <= avg * Number(factor)) { return false; }
    if (direction) {
      if (i < 1 || vols[vols.length - 2] <= 0 || cur <= vols[vols.length - 2]) { return false; }
      if (bars[i].c < bars[i].o) { return false; }
    }
    return true;
  }

  var PERCOCO_DEFAULTS = {
    strategy: 'percoco', pivot_n: 2, atr_period: 14,
    gap_age_limit: 16, min_gap_atr: 0.25, session: 'all_day',
    target_r: 4.0, stop_type: 'gap', stop_buffer_atr: 0.1,
    fee_mode: 'taker', fee: 0.0010, maker_fee: 0.0002, taker_fee: 0.00055,
    slippage: 0.000155, risk_pct: 0.01, starting_balance: 10000.0,
    leverage: 1.0, leverage_max: 1.0, allow_shorts: true
  };
  var NY_FMT = null;

  function isNyOpen(ts) {
    if (!NY_FMT) {
      NY_FMT = new Intl.DateTimeFormat('en-US', {
        timeZone: 'America/New_York', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
      });
    }
    var parts = NY_FMT.formatToParts(new Date(Number(ts) * 1000));
    var hh = 0, mm = 0;
    for (var i = 0; i < parts.length; i++) {
      if (parts[i].type === 'hour') { hh = Number(parts[i].value); }
      else if (parts[i].type === 'minute') { mm = Number(parts[i].value); }
    }
    var mins = hh * 60 + mm;
    return mins >= 9 * 60 + 30 && mins < 11 * 60 + 30;
  }

  function normalisePercocoParams(params) {
    var raw = {};
    var k;
    if (params) {
      for (k in params) {
        if (Object.prototype.hasOwnProperty.call(params, k) && params[k] !== null && params[k] !== undefined) {
          raw[k] = params[k];
        }
      }
    }
    var p = {};
    for (k in PERCOCO_DEFAULTS) { p[k] = PERCOCO_DEFAULTS[k]; }
    for (k in raw) {
      if (Object.prototype.hasOwnProperty.call(raw, k) && raw[k] !== null && raw[k] !== undefined) { p[k] = raw[k]; }
    }
    function num(name, lo, hi, integer) {
      var v = Number(p[name]);
      if (!isFinite(v)) { throw new Error(name + ' must be a number'); }
      v = Math.min(Math.max(v, lo), hi);
      return integer ? Math.round(v) : v;
    }
    var out = {
      strategy: 'percoco',
      pivot_n: num('pivot_n', 1, 10, true),
      atr_period: num('atr_period', 2, 100, true),
      gap_age_limit: num('gap_age_limit', 1, 500, true),
      min_gap_atr: num('min_gap_atr', 0.0, 10.0, false),
      target_r: num('target_r', 0.5, 20.0, false),
      stop_buffer_atr: num('stop_buffer_atr', 0.0, 5.0, false),
      fee: num('fee', 0.0, 0.05, false),
      maker_fee: num('maker_fee', 0.0, 0.05, false),
      taker_fee: num('taker_fee', 0.0, 0.05, false),
      slippage: num('slippage', 0.0, 0.05, false),
      risk_pct: Math.min(num('risk_pct', 0.0001, MAX_RISK_PCT, false), MAX_RISK_PCT),
      starting_balance: num('starting_balance', 10.0, 10000000.0, false),
      leverage: num('leverage', 1.0, 125.0, false),
      leverage_max: num('leverage_max', 1.0, 125.0, false),
      allow_shorts: asBool(p.allow_shorts === undefined ? true : p.allow_shorts)
    };
    var session = String(p.session || 'all_day').trim().toLowerCase();
    if (session !== 'all_day' && session !== 'ny_open') {
      throw new Error("session must be 'all_day' or 'ny_open'");
    }
    out.session = session;
    var stopType = String(p.stop_type || 'gap').trim().toLowerCase();
    if (stopType !== 'gap' && stopType !== 'swing') {
      throw new Error("stop_type must be 'gap' or 'swing'");
    }
    out.stop_type = stopType;
    var feeMode = String(p.fee_mode || 'taker').trim().toLowerCase();
    if (feeMode !== 'taker' && feeMode !== 'maker') {
      throw new Error("fee_mode must be 'taker' or 'maker'");
    }
    out.fee_mode = feeMode;
    if (out.leverage_max < out.leverage) { out.leverage_max = out.leverage; }
    if (raw.slippage_by_symbol && typeof raw.slippage_by_symbol === 'object') {
      var sbs = {}, sk;
      for (sk in raw.slippage_by_symbol) {
        if (!Object.prototype.hasOwnProperty.call(raw.slippage_by_symbol, sk)) { continue; }
        var fv = Number(raw.slippage_by_symbol[sk]);
        if (!isFinite(fv) || fv < 0) { throw new Error('slippage_by_symbol values must be finite and non-negative'); }
        sbs[String(sk)] = Math.min(fv, 0.05);
      }
      out.slippage_by_symbol = sbs;
    }
    return out;
  }

  function normaliseParams(params) {
    var raw = {};
    var k;
    if (params) {
      for (k in params) {
        if (Object.prototype.hasOwnProperty.call(params, k) && params[k] !== null && params[k] !== undefined) {
          raw[k] = params[k];
        }
      }
    }
    var strategy = String(raw.strategy || 'trend').trim().toLowerCase();
    if (strategy === 'percoco' || strategy === 'percoco-model' || strategy === 'craig-percoco') {
      return normalisePercocoParams(params);
    }
    if (strategy === 'crypto-volume-breakout' || strategy === 'volume_breakout' || strategy === 'volume-breakout') {
      strategy = 'volume-breakout';
      if (raw.breakout === undefined) { raw.breakout = 55; }
      if (raw.volume_lookback === undefined) { raw.volume_lookback = 20; }
      if (raw.volume_factor === undefined) { raw.volume_factor = 1.5; }
      if (raw.volume_direction === undefined) { raw.volume_direction = false; }
      if (raw.volume_gate === undefined) { raw.volume_gate = false; }
      if (raw.exit_ma === undefined) { raw.exit_ma = 20; }
      if (raw.stop_mode === undefined) { raw.stop_mode = 'atr'; }
      if (raw.stop_value === undefined) { raw.stop_value = 1.5; }
      if (raw.atr_period === undefined) { raw.atr_period = 14; }
      if (raw.allow_shorts === undefined) { raw.allow_shorts = false; }
    }
    if (strategy === 'crypto-pinbar' || strategy === 'pinbar') {
      strategy = 'pinbar';
      if (raw.pivot_n === undefined) { raw.pivot_n = 3; }
      if (raw.wick_ratio === undefined) { raw.wick_ratio = 2.0; }
      if (raw.trend_ma === undefined) { raw.trend_ma = 20; }
      if (raw.exit_ma === undefined) { raw.exit_ma = 20; }
      if (raw.stop_atr === undefined) { raw.stop_atr = 0.25; }
      if (raw.atr_period === undefined) { raw.atr_period = 14; }
      if (raw.allow_shorts === undefined) { raw.allow_shorts = true; }
      raw.stop_mode = 'atr';
      raw.stop_value = raw.stop_atr;
    }
    if (strategy === 'fifty-ema-breakout' || strategy === 'fifty_ema_breakout' || strategy === 'fifty') {
      strategy = 'fifty-ema-breakout';
      if (raw.fresh_breakout === undefined) { raw.fresh_breakout = true; }
      if (raw.pullback_n === undefined) { raw.pullback_n = 2; }
      if (raw.pullback_test === undefined) { raw.pullback_test = 'either'; }
      if (raw.stop_mode === undefined) { raw.stop_mode = 'pullback_low'; }
      if (raw.exit_mode === undefined) { raw.exit_mode = 'ema_break'; }
      if (raw.atr_period === undefined) { raw.atr_period = 14; }
      raw.allow_shorts = false;
    }
    if (raw.stop_atr !== undefined && raw.stop_atr !== null && (raw.stop_value === undefined || raw.stop_value === null)) {
      raw.stop_value = raw.stop_atr;
      if (raw.stop_mode === undefined) { raw.stop_mode = 'atr'; }
    }
    var p = {};
    for (k in DEFAULT_PARAMS) { p[k] = DEFAULT_PARAMS[k]; }
    for (k in raw) {
      if (Object.prototype.hasOwnProperty.call(raw, k)) { p[k] = raw[k]; }
    }
    var out = {};
    for (k in LIMITS) {
      var v = Number(p[k]);
      if (!isFinite(v)) { throw new Error(k + ' must be a number'); }
      if (INT_KEYS[k]) { v = Math.round(v); }
      v = Math.min(Math.max(v, LIMITS[k][0]), LIMITS[k][1]);
      out[k] = v;
    }
    out.volume_gate = asBool(p.volume_gate);
    out.volume_direction = asBool(p.volume_direction);
    out.allow_shorts = asBool(p.allow_shorts);
    out.stop_mode = String(p.stop_mode || 'pct');
    if (strategy === 'fifty-ema-breakout') {
      if (out.stop_mode !== 'pullback_low' && out.stop_mode !== 'atr') {
        throw new Error('fifty-ema-breakout stop_mode must be pullback_low or atr');
      }
      out.fresh_breakout = asBool(p.fresh_breakout === undefined ? true : p.fresh_breakout);
      var pbn = Number(p.pullback_n === undefined ? 2 : p.pullback_n);
      if (!isFinite(pbn)) { throw new Error('pullback_n must be a number'); }
      out.pullback_n = Math.min(Math.max(Math.round(pbn), 1), 3);
      out.pullback_test = String(p.pullback_test || 'either').trim().toLowerCase();
      if (['either', 'lower_close', 'dip_ema'].indexOf(out.pullback_test) < 0) {
        throw new Error('pullback_test must be either, lower_close or dip_ema');
      }
      out.exit_mode = String(p.exit_mode || 'ema_break').trim().toLowerCase();
      if (['ema_break', 'max_hold_1', 'max_hold_3', 'max_hold_5',
           'take_profit_1.5', 'take_profit_2', 'take_profit_3'].indexOf(out.exit_mode) < 0) {
        throw new Error('unknown fifty-ema-breakout exit_mode');
      }
      out.allow_shorts = false;
    } else if (strategy === 'pinbar') {
      out.stop_mode = 'atr';
      var piv = Number(p.pivot_n === undefined ? 3 : p.pivot_n);
      var wick = Number(p.wick_ratio === undefined ? 2.0 : p.wick_ratio);
      var tma = Number(p.trend_ma === undefined ? 20 : p.trend_ma);
      var satr = Number(p.stop_atr === undefined ? 0.25 : p.stop_atr);
      if (!isFinite(piv) || !isFinite(wick) || !isFinite(tma) || !isFinite(satr)) {
        throw new Error('pinbar settings must be numbers');
      }
      out.pivot_n = Math.min(Math.max(Math.round(piv), 2), 10);
      out.wick_ratio = Math.min(Math.max(wick, 0.5), 10.0);
      out.trend_ma = Math.min(Math.max(Math.round(tma), 2), 400);
      out.stop_atr = Math.min(Math.max(satr, 0.0), 10.0);
      out.exit_mode = String(p.exit_mode || 'pinbar_exit').trim().toLowerCase();
      out.allow_shorts = asBool(p.allow_shorts === undefined ? true : p.allow_shorts);
    } else if (out.stop_mode !== 'pct' && out.stop_mode !== 'atr') {
      throw new Error('stop_mode must be pct or atr');
    }
    out.entry_type = String(p.entry_type || 'breakout').trim().toLowerCase();
    if (out.entry_type !== 'breakout' && out.entry_type !== 'cross') { throw new Error('entry_type must be breakout or cross'); }
    if (out.stop_mode === 'pct' && out.stop_value >= 1.0) { out.stop_value = 0.5; }
    out.risk_pct = Math.min(out.risk_pct, MAX_RISK_PCT);
    out.strategy = strategy;
    var entryTf = String(p.timeframe || '15m').trim().toLowerCase();
    var entryMin;
    try { entryMin = timeframeMinutes(entryTf); }
    catch (e) { throw new Error(e.message); }
    var rawConf = p.confirm_timeframes;
    if (rawConf === undefined || rawConf === null) { rawConf = []; }
    if (typeof rawConf === 'string') {
      var ctext = rawConf.trim().toLowerCase();
      if (ctext === '' || ctext === 'off' || ctext === 'none' || ctext === 'false') { rawConf = []; }
      else if (ctext === 'both') { rawConf = ['30m', '1h']; }
      else { rawConf = ctext.split(',').map(function (x) { return x.trim(); }).filter(function (x) { return x; }); }
    } else if (Object.prototype.toString.call(rawConf) === '[object Array]') {
      var expandedConf = [];
      for (var ri = 0; ri < rawConf.length; ri++) {
        var rtext = String(rawConf[ri]).trim().toLowerCase();
        if (!rtext) { continue; }
        if (rtext === 'both') { expandedConf.push('30m'); expandedConf.push('1h'); }
        else { expandedConf.push(rtext); }
      }
      rawConf = expandedConf;
    } else {
      throw new Error('confirm_timeframes must be a list or comma-separated string');
    }
    var confirmTfs = [];
    for (var ci = 0; ci < rawConf.length; ci++) {
      var tfName = rawConf[ci], slowMin;
      try { slowMin = timeframeMinutes(tfName); }
      catch (e2) { throw new Error(e2.message); }
      if (slowMin <= entryMin) { throw new Error('confirm timeframe ' + tfName + ' must be slower than entry timeframe ' + entryTf); }
      if (slowMin % entryMin !== 0) { throw new Error('confirm timeframe ' + tfName + ' must be a whole multiple of entry timeframe ' + entryTf); }
      if (confirmTfs.indexOf(tfName) < 0) { confirmTfs.push(tfName); }
    }
    out.timeframe = entryTf;
    out.confirm_timeframes = confirmTfs;
    if (raw.slippage_by_symbol && typeof raw.slippage_by_symbol === 'object') {
      var sbs = {}, sk;
      for (sk in raw.slippage_by_symbol) {
        if (!Object.prototype.hasOwnProperty.call(raw.slippage_by_symbol, sk)) { continue; }
        var fv = Number(raw.slippage_by_symbol[sk]);
        if (!isFinite(fv) || fv < 0) { throw new Error('slippage_by_symbol values must be finite and non-negative'); }
        sbs[String(sk)] = Math.min(fv, 0.05);
      }
      out.slippage_by_symbol = sbs;
    }
    return out;
  }

  function ruleProfile(p) {
    var q = normaliseParams(p);
    return {
      ma_period: q.entry_ma, breakout: q.breakout, slope_lb: q.slope_lb, exit_ma: q.exit_ma,
      entry_type: q.entry_type,
      stop_mode: q.stop_mode, stop_value: q.stop_value, atr_period: q.atr_period, risk_pct: q.risk_pct,
      strategy: q.strategy, volume_lookback: q.volume_lookback, volume_factor: q.volume_factor,
      volume_direction: q.volume_direction
    };
  }

  function fmtPrice(value) {
    if (value === null || value === undefined) { return 'n/a'; }
    if (Math.abs(value) >= 1) {
      return value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    return value.toFixed(6);
  }

  function smaAt(closes, i, period) {
    if (i + 1 < period) { return null; }
    var s = 0;
    for (var k = i - period + 1; k <= i; k++) { s += closes[k]; }
    return s / period;
  }

  function atrAt(bars, i, period) {
    if (i < period) { return null; }
    var s = 0;
    for (var k = i - period + 1; k <= i; k++) {
      var h = bars[k].h, l = bars[k].l, pc = bars[k - 1].c;
      s += Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc));
    }
    return s / period;
  }

  function minCandles(p) {
    return Math.max(p.ma_period + p.slope_lb, p.breakout + 1, (p.atr_period || 14) + 1);
  }

  function stopFor(p, entry, atrValue, side) {
    if (entry === null || entry === undefined || entry <= 0) { return null; }
    var shortSide = side === 'short';
    var stop;
    if (p.stop_mode === 'atr') {
      if (!atrValue || atrValue <= 0) { return null; }
      stop = shortSide ? entry + Number(p.stop_value) * atrValue : entry - Number(p.stop_value) * atrValue;
    } else {
      stop = shortSide ? entry * (1.0 + Number(p.stop_value)) : entry * (1.0 - Number(p.stop_value));
    }
    if (shortSide) { return stop > entry ? stop : null; }
    if (stop <= 0 || stop >= entry) { return null; }
    return stop;
  }

  // rules.evaluate_entry: same tests, same numbers, same order of addition.
  function evaluateEntry(candles, p) {
    var maP = p.ma_period, breakout = p.breakout, slopeLb = p.slope_lb, atrP = p.atr_period || 14;
    var entryType = String(p.entry_type || 'breakout').trim().toLowerCase();
    if (entryType !== 'breakout' && entryType !== 'cross') { entryType = 'breakout'; }
    var n = candles.length;
    var need = minCandles(p);
    var close = n ? candles[n - 1].c : null;
    if (n < need) {
      return { ok: false, close: close, ma: null, ma_prev: null, prior_high: null, atr: null,
               above_ma: false, fresh_high: false, ma_rising: false, crossed: false, entry_type: entryType,
               reason: 'Not enough history: need ' + need + ' closed candles, have ' + n + '.' };
    }
    var closes = new Array(n);
    for (var i = 0; i < n; i++) { closes[i] = candles[i].c; }
    var ma = smaAt(closes, n - 1, maP);
    var maPrev = smaAt(closes, n - 1 - slopeLb, maP);
    var priorHigh = -Infinity;
    for (var k = n - breakout - 1; k <= n - 2; k++) {
      if (candles[k].h > priorHigh) { priorHigh = candles[k].h; }
    }
    var aboveMa = close > ma;
    var freshHigh = close > priorHigh;
    var maRising = ma > maPrev;
    var prevMa = n > 1 ? smaAt(closes, n - 2, maP) : null;
    var crossed = prevMa !== null && closes[n - 2] <= prevMa && close > ma;
    // entry_type: 'breakout' needs a fresh N-bar high (live default); 'cross'
    // needs the close to cross from at/below the entry average to above it.
    var ok = aboveMa && maRising && (entryType === 'cross' ? crossed : freshHigh);
    var pc = fmtPrice(close), pm = fmtPrice(ma), ph = fmtPrice(priorHigh);
    var reason;
    if (ok) {
      if (entryType === 'cross') {
        reason = 'Trend up: close ' + pc + ' crossed above the ' + maP + '-bar average ' + pm +
          ' (previous close ' + fmtPrice(closes[n - 2]) + ' was at or below ' + fmtPrice(prevMa) + '); ' +
          maP + '-bar average is rising. BUY signal.';
      } else {
        reason = 'Trend up: close ' + pc + ' is above the ' + maP + '-bar average ' + pm +
          '; fresh ' + breakout + '-bar higher high (beat the ' + ph + ' high of the last ' + breakout + ' candles); ' +
          maP + '-bar average is rising. BUY signal.';
      }
    } else {
      var misses = [];
      if (!aboveMa) { misses.push('close ' + pc + ' is not above the ' + maP + '-bar average ' + pm); }
      if (entryType === 'cross') {
        if (!crossed) { misses.push('close ' + pc + ' did not cross above the ' + maP + '-bar average ' + pm +
          ' (previous close ' + fmtPrice(closes[n - 2]) + ', previous average ' + fmtPrice(prevMa) + ')'); }
      } else if (!freshHigh) {
        misses.push('close ' + pc + ' is not a fresh higher high (last ' + breakout + '-bar high is ' + ph + ')');
      }
      if (!maRising) { misses.push(maP + '-bar average ' + pm + ' is not rising (was ' + fmtPrice(maPrev) + ' ' + slopeLb + ' bars ago)'); }
      reason = 'No entry: ' + misses.join('; ') + '.';
    }
    return { ok: ok, reason: reason, close: close, ma: ma, ma_prev: maPrev, prior_high: priorHigh,
             atr: atrAt(candles, n - 1, atrP), above_ma: aboveMa, fresh_high: freshHigh, ma_rising: maRising,
             crossed: crossed, entry_type: entryType };
  }

  // rules.evaluate_exit: long closes below the exit average; short closes above it.
  function evaluateExit(candles, p, side) {
    var period = p.exit_ma;
    var n = candles.length;
    if (n < period) {
      return { broken: false, close: null, ma: null, reason: 'Not enough history to check the ' + period + '-bar average.' };
    }
    var closes = new Array(n);
    for (var i = 0; i < n; i++) { closes[i] = candles[i].c; }
    var close = candles[n - 1].c;
    var ma = smaAt(closes, n - 1, period);
    if (side === 'short') {
      if (close > ma) {
        return { broken: true, close: close, ma: ma,
                 reason: 'Trend broken: candle closed at ' + fmtPrice(close) + ', above the ' + period + '-bar average ' + fmtPrice(ma) + '.' };
      }
      return { broken: false, close: close, ma: ma,
               reason: 'Trend intact: close ' + fmtPrice(close) + ' is below the ' + period + '-bar average ' + fmtPrice(ma) + '.' };
    }
    if (close < ma) {
      return { broken: true, close: close, ma: ma,
               reason: 'Trend broken: candle closed at ' + fmtPrice(close) + ', below the ' + period + '-bar average ' + fmtPrice(ma) + '.' };
    }
    return { broken: false, close: close, ma: ma,
             reason: 'Trend intact: close ' + fmtPrice(close) + ' is above the ' + period + '-bar average ' + fmtPrice(ma) + '.' };
  }

  function b64ToU32(text) {
    var bin = global.atob(text);
    var len = bin.length;
    var bytes = new Uint8Array(len);
    for (var i = 0; i < len; i++) { bytes[i] = bin.charCodeAt(i); }
    var view = new DataView(bytes.buffer);
    var out = new Uint32Array(len >> 2);
    for (var k = 0; k < out.length; k++) { out[k] = view.getUint32(k * 4, true); }
    return out;
  }

  function b64ToF32(text) {
    var bin = global.atob(text);
    var len = bin.length;
    var bytes = new Uint8Array(len);
    for (var i = 0; i < len; i++) { bytes[i] = bin.charCodeAt(i); }
    var view = new DataView(bytes.buffer);
    var out = new Float32Array(len >> 2);
    for (var k = 0; k < out.length; k++) { out[k] = view.getFloat32(k * 4, true); }
    return out;
  }

  // Same format as bt_engine.decode_series / tools/build_backtest_page.py.
  function decodeSeries(doc) {
    var n = doc.n | 0;
    var scale = Math.pow(10, doc.dec | 0);
    var ts = new Array(n);
    var i;
    if (doc.t_mode === 'array') {
      var tarr = b64ToU32(doc.t);
      for (i = 0; i < n; i++) { ts[i] = tarr[i]; }
    } else {
      for (i = 0; i < n; i++) { ts[i] = doc.t0 + i * doc.step; }
      var over = doc.overrides || [];
      for (var k = 0; k < over.length; k += 2) { ts[over[k]] = over[k + 1]; }
    }
    var co = b64ToU32(doc.o), ch = b64ToU32(doc.h), cl = b64ToU32(doc.l), cc = b64ToU32(doc.c);
    var vols = doc.v ? b64ToF32(doc.v) : null;
    var bars = new Array(n);
    for (i = 0; i < n; i++) {
      bars[i] = { t: ts[i], o: co[i] / scale, h: ch[i] / scale, l: cl[i] / scale, c: cc[i] / scale };
      if (vols) { bars[i].v = vols[i]; }
    }
    var out = { key: doc.key, label: doc.label, bars: bars };
    if (doc.spread_pips !== undefined && doc.spread_pips !== null) { out.spread_pips = Number(doc.spread_pips); }
    if (doc.pair) { out.pair = doc.pair; }
    return out;
  }

  function smaList(closes, period) {
    var n = closes.length, out = new Array(n), i;
    for (i = 0; i < n; i++) { out[i] = null; }
    for (i = period - 1; i < n; i++) {
      var s = 0;
      for (var k = i - period + 1; k <= i; k++) { s += closes[k]; }
      out[i] = s / period;
    }
    return out;
  }

  // Per-bar signal cache for simulate. Same sums in the same order as
  // evaluateEntry / evaluateExit / atrAt on the tail window, so the trade
  // sequence and prices are identical. It only skips rebuilding the window
  // and the reason strings on every bar (which made long searches slow).
  function smaSeries(closes, period) {
    var n = closes.length, out = new Array(n), i;
    for (i = 0; i < n; i++) { out[i] = null; }
    if (period <= 0 || n < period) { return out; }
    var run = 0;
    for (i = 0; i < period; i++) { run += closes[i]; }
    out[period - 1] = run / period;
    for (i = period; i < n; i++) {
      run += closes[i] - closes[i - period];
      out[i] = run / period;
    }
    return out;
  }

  function prepareSignals(prep, rp, W, p) {
    var out = {};
    var maP = rp.ma_period, slopeLb = rp.slope_lb, breakout = rp.breakout, atrP = rp.atr_period || 14, exitP = rp.exit_ma;
    var entryType = rp.entry_type || 'breakout';
    var isVolume = rp.strategy === 'volume-breakout';
    var need = isVolume ? Math.max(breakout + 1, rp.volume_lookback, exitP, atrP + 1)
                        : Math.max(maP + slopeLb, breakout + 1, atrP + 1);
    for (var key in prep) {
      if (!Object.prototype.hasOwnProperty.call(prep, key)) { continue; }
      var pr = prep[key], bars = pr.bars, closes = pr.closes, n = bars.length, i, k, s;
      var entryMa = new Array(n), exitMa = new Array(n), atrArr = new Array(n);
      var entryOk = new Array(n), exitBroken = new Array(n), priorHighArr = new Array(n), maPrevArr = new Array(n);
      var shortOk = new Array(n), exitBrokenShort = new Array(n), priorLowArr = new Array(n);
      for (i = 0; i < n; i++) {
        entryOk[i] = false; exitBroken[i] = false; entryMa[i] = null; exitMa[i] = null;
        atrArr[i] = null; priorHighArr[i] = null; maPrevArr[i] = null;
        shortOk[i] = false; exitBrokenShort[i] = false; priorLowArr[i] = null;
      }
      if (maP <= n) {
        for (i = maP - 1; i < n; i++) {
          s = 0;
          for (k = i - maP + 1; k <= i; k++) { s += closes[k]; }
          entryMa[i] = s / maP;
        }
      }
      if (exitP <= n) {
        for (i = exitP - 1; i < n; i++) {
          s = 0;
          for (k = i - exitP + 1; k <= i; k++) { s += closes[k]; }
          exitMa[i] = s / exitP;
        }
      }
      for (i = atrP; i < n; i++) {
        s = 0;
        for (k = i - atrP + 1; k <= i; k++) {
          var h = bars[k].h, l = bars[k].l, pc = bars[k - 1].c;
          s += Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc));
        }
        atrArr[i] = s / atrP;
      }
      for (i = need - 1; i < n; i++) {
        var priorHigh = -Infinity, priorLow = Infinity;
        for (k = i - breakout; k <= i - 1; k++) {
          if (bars[k].h > priorHigh) { priorHigh = bars[k].h; }
          if (bars[k].l < priorLow) { priorLow = bars[k].l; }
        }
        var close = closes[i];
        priorHighArr[i] = priorHigh;
        priorLowArr[i] = priorLow;
        if (isVolume) {
          var vsum = 0, vbad = false;
          for (k = i - rp.volume_lookback + 1; k <= i; k++) {
            var vv = bars[k].v;
            if (vv === undefined || vv === null || !isFinite(Number(vv)) || Number(vv) < 0) { vbad = true; break; }
            vsum += Number(vv);
          }
          var vavg = rp.volume_lookback > 0 ? vsum / rp.volume_lookback : 0;
          var vcur = Number(bars[i].v);
          entryOk[i] = !vbad && vavg > 0 && vcur > 0 && vcur > vavg * rp.volume_factor && close > priorHigh;
          shortOk[i] = false;
        } else {
          var ma = entryMa[i];
          var maPrev = (i - slopeLb >= maP - 1) ? entryMa[i - slopeLb] : null;
          maPrevArr[i] = maPrev;
          var crossed = entryType === 'cross' && i >= 1 && entryMa[i - 1] !== null && close > ma && closes[i - 1] <= entryMa[i - 1];
          entryOk[i] = close > ma && ma > maPrev && (entryType === 'cross' ? crossed : close > priorHigh);
          var crossedDown = entryType === 'cross' && i >= 1 && entryMa[i - 1] !== null && close < ma && closes[i - 1] >= entryMa[i - 1];
          shortOk[i] = close < ma && ma < maPrev && (entryType === 'cross' ? crossedDown : close < priorLow);
        }
      }
      for (i = exitP - 1; i < n; i++) { exitBroken[i] = closes[i] < exitMa[i]; exitBrokenShort[i] = closes[i] > exitMa[i]; }
      var confirmLong = {}, confirmShort = {};
      var confTfs = (p && p.confirm_timeframes) ? p.confirm_timeframes : [];
      if (confTfs.length) {
        var entryMin = timeframeMinutes(p.timeframe || '15m');
        var cMaP = rp.ma_period, cSlope = rp.slope_lb, cNeed = cMaP + cSlope;
        for (var ct = 0; ct < confTfs.length; ct++) {
          var tfN = confTfs[ct], sMin = timeframeMinutes(tfN), sSec = sMin * 60;
          var slow = resampleClosed(bars, entryMin, sMin, null);
          var sCloses = new Array(slow.length);
          for (k = 0; k < slow.length; k++) { sCloses[k] = slow[k].c; }
          var sMa = smaSeries(sCloses, cMaP);
          var lFlags = new Array(n), sFlags = new Array(n);
          for (i = 0; i < n; i++) { lFlags[i] = false; sFlags[i] = false; }
          var jSlow = -1;
          for (i = 0; i < n; i++) {
            var sigClose = Number(bars[i].t) + entryMin * 60;
            while (jSlow + 1 < slow.length && Number(slow[jSlow + 1].t) + sSec <= sigClose) { jSlow++; }
            if (jSlow >= cNeed - 1) {
              var mNow = sMa[jSlow], mPrev = sMa[jSlow - cSlope];
              if (mNow !== null && mPrev !== null) {
                var cNow = sCloses[jSlow];
                lFlags[i] = cNow > mNow && mNow > mPrev;
                sFlags[i] = cNow < mNow && mNow < mPrev;
              }
            }
          }
          confirmLong[tfN] = lFlags;
          confirmShort[tfN] = sFlags;
        }
      }
      out[key] = { entryOk: entryOk, atr: atrArr, exitBroken: exitBroken, entryMa: entryMa,
                   maPrev: maPrevArr, priorHigh: priorHighArr, exitMa: exitMa,
                   shortOk: shortOk, exitBrokenShort: exitBrokenShort, priorLow: priorLowArr,
                   confirmLong: confirmLong, confirmShort: confirmShort };
    }
    return out;
  }

  // =========================================================================
  // 50 EMA breakout pullback and pin bar at a level (page + Python parity)
  // =========================================================================
  function prepRuleSeries(series) {
    var prep = {}, keys = [], i, k;
    for (i = 0; i < series.length; i++) {
      var s = series[i];
      var bars = s.bars.slice().sort(function (a, b) { return a.t - b.t; });
      var closes = new Array(bars.length), index = {};
      for (k = 0; k < bars.length; k++) { closes[k] = bars[k].c; index[bars[k].t] = k; }
      prep[s.key] = { label: s.label || s.key, pair: s.pair || s.label || s.key,
                      bars: bars, closes: closes, index: index };
      keys.push(s.key);
    }
    return { prep: prep, keys: keys };
  }

  function ruleOpen(p, pr, side, price, stop, reason, t, idx, eq, cash, fee, slip,
                    risk, leverage, leverageMax, fundingRate) {
    if (!(price > 0) || stop === null || stop === undefined) { return { cash: cash, pos: null }; }
    if (side === 'long' && !(stop > 0 && stop < price)) { return { cash: cash, pos: null }; }
    if (side === 'short' && !(stop > price)) { return { cash: cash, pos: null }; }
    var c = PC.calcTrade({
      equity: eq, cash: cash, entry: price, stop: stop, feeRate: fee, side: side,
      leverage: leverage, leverageMax: leverageMax, riskMode: 'pct', riskValue: risk,
      exitSlippage: slip, exitFeeRate: fee, fundingRate: fundingRate, pair: pr.pair
    });
    if (c.skip || !(c.qty > 0)) { return { cash: cash, pos: null }; }
    var margin = c.margin, entryFee = c.entry_fee;
    cash -= margin + entryFee;
    return { cash: cash, pos: {
      side: side, qty: c.qty, entry_price: price, entry_fee: entryFee, stop: stop,
      entry_time: t, entry_i: idx, bars: 0, entry_reason: reason, target: null,
      margin: margin, notional: c.notional, leverage: c.leverage_used, leverage_set: c.leverage_set,
      effective_leverage_cap: c.effective_leverage_cap, liquidation_price: c.liquidation_price,
      maintenance_margin_rate: c.maintenance_margin_rate, bracket: c.bracket,
      bracket_capped: !!c.bracket_capped, funding_ts: t, funding_paid: 0.0,
      borrow_ts: t, borrow_paid: 0.0, calculator: c, exit_pending: false, tp_pending: false
    } };
  }

  function ruleClose(cash, pos, pr, key, exitPrice, kind, reason, t, idx, fee, trades) {
    var feeOut = pos.qty * exitPrice * fee;
    var gross = pos.side === 'short' ? pos.qty * (pos.entry_price - exitPrice) : pos.qty * (exitPrice - pos.entry_price);
    var returned = pos.margin + gross - feeOut;
    cash += returned;
    var cost = pos.qty * pos.entry_price;
    var pnl = (returned - pos.margin) - pos.entry_fee - (pos.funding_paid || 0.0) - (pos.borrow_paid || 0.0);
    trades.push({
      symbol: key, label: pr.label, side: pos.side, entry_t: pos.entry_time, exit_t: t,
      entry_i: pos.entry_i, exit_i: idx, entry_price: pos.entry_price, exit_price: exitPrice,
      qty: pos.qty, pnl: pnl, pnl_pct: cost > 0 ? pnl / cost * 100.0 : 0.0,
      fees: pos.entry_fee + feeOut, borrow: pos.borrow_paid || 0.0, funding: pos.funding_paid || 0.0,
      margin: pos.margin, notional: pos.notional, leverage: pos.leverage,
      effective_leverage_cap: pos.effective_leverage_cap, liquidation_price: pos.liquidation_price,
      maintenance_margin_rate: pos.maintenance_margin_rate, bracket_capped: pos.bracket_capped,
      calculator: pos.calculator, exit_kind: kind, bars: pos.bars + 1, stop: pos.stop, target: pos.target === undefined ? null : pos.target,
      entry_reason: pos.entry_reason, exit_reason: reason
    });
    return cash;
  }

  function finishRuleSim(p, keys, prep, startTs, endTs, tsList, trades, curve, cash,
                         startBalance, maxDd, heldSlots, totalSlots, ma) {
    var fee = p.fee, slip = p.slippage, i;
    var slips = p.slippage_by_symbol || {};
    var wins = [], grossProfit = 0, grossLoss = 0;
    for (i = 0; i < trades.length; i++) {
      if (trades[i].pnl > 0) { wins.push(trades[i]); grossProfit += trades[i].pnl; }
      else { grossLoss += -trades[i].pnl; }
    }
    var years = Math.max((endTs - startTs) / (365.25 * 86400), 1e-9);
    var equityEnd = cash;
    var ranked = trades.slice().sort(function (a, b) { return a.pnl - b.pnl; });
    function brief(x) {
      return { symbol: x.symbol, label: x.label, entry_t: x.entry_t, exit_t: x.exit_t,
               entry_price: x.entry_price, exit_price: x.exit_price, pnl: x.pnl,
               pnl_pct: x.pnl_pct, exit_kind: x.exit_kind };
    }
    var bh = {}, bhVals = [];
    for (i = 0; i < keys.length; i++) {
      var k = keys[i], bars = prep[k].bars, inRange = [];
      var sl = slipFor(p, k, prep[k].pair, slip);
      for (var b = 0; b < bars.length; b++) { if (bars[b].t >= startTs && bars[b].t <= endTs) { inRange.push(bars[b]); } }
      if (inRange.length) {
        var buy = inRange[0].o * (1.0 + sl) * (1.0 + fee);
        var sell = inRange[inRange.length - 1].c * (1.0 - sl) * (1.0 - fee);
        bh[k] = (sell / buy - 1.0) * 100.0;
        bhVals.push(bh[k]);
      }
    }
    var bhAvg = bhVals.length ? bhVals.reduce(function (a, b2) { return a + b2; }, 0.0) / bhVals.length : null;
    var exitKinds = {};
    for (i = 0; i < trades.length; i++) {
      var ek = trades[i].exit_kind;
      exitKinds[ek] = (exitKinds[ek] || 0) + 1;
    }
    var biggestWins = [], biggestLosses = [];
    for (i = ranked.length - 1; i >= 0 && biggestWins.length < 3; i--) {
      if (ranked[i].pnl > 0) { biggestWins.push(brief(ranked[i])); }
    }
    for (i = 0; i < ranked.length && biggestLosses.length < 3; i++) {
      if (ranked[i].pnl <= 0) { biggestLosses.push(brief(ranked[i])); }
    }
    var feesPaid = 0, borrowPaid = 0, fundingPaid = 0;
    for (i = 0; i < trades.length; i++) {
      feesPaid += trades[i].fees; borrowPaid += trades[i].borrow || 0.0; fundingPaid += trades[i].funding || 0.0;
    }
    var bhBySymbol = {};
    for (i = 0; i < keys.length; i++) { if (bh[keys[i]] !== undefined) { bhBySymbol[keys[i]] = bh[keys[i]]; } }
    var stats = {
      trades: trades.length, wins: wins.length, losses: trades.length - wins.length,
      win_rate_pct: trades.length ? wins.length / trades.length * 100.0 : null,
      total_return_pct: (equityEnd / startBalance - 1.0) * 100.0,
      final_equity: equityEnd,
      cagr_pct: (Math.pow(equityEnd / startBalance, 1.0 / years) - 1.0) * 100.0,
      max_drawdown_pct: maxDd, fees_paid: feesPaid, borrow_paid: borrowPaid, funding_paid: fundingPaid,
      profit_factor: grossLoss > 0 ? grossProfit / grossLoss : null,
      exposure_pct: totalSlots ? heldSlots / totalSlots * 100.0 : 0.0,
      exit_kinds: exitKinds, biggest_wins: biggestWins, biggest_losses: biggestLosses,
      start_ts: startTs, end_ts: endTs, bars_in_range: tsList.length,
      first_bar_t: tsList.length ? tsList[0] : null, last_bar_t: tsList.length ? tsList[tsList.length - 1] : null,
      buy_hold_pct: bhAvg, buy_hold_by_symbol: bhBySymbol
    };
    addTradeExtra(stats, trades);
    return { engine_version: ENGINE_VERSION, params: p, trades: trades, stats: stats, curve: curve, ma: ma };
  }

  function fiftySeriesLists(prep, keys) {
    var out = {}, ki, i;
    for (ki = 0; ki < keys.length; ki++) {
      var key = keys[ki], bars = prep[key].bars, closes = prep[key].closes, n = bars.length;
      var ema = new Array(n); for (i = 0; i < n; i++) { ema[i] = null; }
      if (n >= 50) {
        var seed = 0; for (i = 0; i < 50; i++) { seed += closes[i]; }
        seed /= 50.0; ema[49] = seed;
        var kk = 2.0 / 51.0;
        for (i = 50; i < n; i++) { ema[i] = closes[i] * kk + ema[i - 1] * (1.0 - kk); }
      }
      var tr = new Array(n); tr[0] = 0.0;
      for (i = 1; i < n; i++) {
        var h = bars[i].h, l = bars[i].l, pc = closes[i - 1];
        tr[i] = Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc));
      }
      var atr = new Array(n); for (i = 0; i < n; i++) { atr[i] = null; }
      if (n > 14) {
        var window = 0; for (i = 1; i <= 14; i++) { window += tr[i]; }
        atr[14] = window / 14.0;
        for (i = 15; i < n; i++) { window += tr[i] - tr[i - 14]; atr[i] = window / 14.0; }
      }
      out[key] = { ema: ema, atr: atr };
    }
    return out;
  }

  function simulateFifty(series, p, startTs, endTs) {
    var ps = prepRuleSeries(series), prep = ps.prep, keys = ps.keys;
    var lists = fiftySeriesLists(prep, keys);
    var tsSet = {}, tsList = [], ki, bi;
    for (ki = 0; ki < keys.length; ki++) {
      var pb = prep[keys[ki]].bars;
      for (bi = 0; bi < pb.length; bi++) {
        var tt = pb[bi].t;
        if (tt >= startTs && tt <= endTs && !tsSet[tt]) { tsSet[tt] = 1; tsList.push(tt); }
      }
    }
    tsList.sort(function (a, b) { return a - b; });
    var fee = p.fee, slip = p.slippage, risk = p.risk_pct;
    var slips = p.slippage_by_symbol || {};
    var startBalance = p.starting_balance, leverage = p.leverage, leverageMax = p.leverage_max;
    var fundingRate = PC ? PC.FUNDING_RATE_ANNUAL : 0.08, borrowRate = SHORT_BORROW_RATE_DAILY;
    var fresh = !!p.fresh_breakout, pullbackN = p.pullback_n, pullbackTest = p.pullback_test;
    var stopMode = p.stop_mode, exitMode = p.exit_mode;
    var exitKind, exitValue;
    if (exitMode === 'ema_break') { exitKind = 'ema_break'; exitValue = 0; }
    else if (exitMode.indexOf('max_hold_') === 0) { exitKind = 'max_hold'; exitValue = parseInt(exitMode.split('_').pop(), 10); }
    else { exitKind = 'take_profit'; exitValue = parseFloat(exitMode.split('_').pop()); }
    var cash = startBalance, positions = {}, pending = {}, states = {}, lastClose = {};
    for (ki = 0; ki < keys.length; ki++) { states[keys[ki]] = { setup: null }; }
    var trades = [], curve = [], peak = startBalance, maxDd = 0.0, heldSlots = 0, totalSlots = 0;

    function equityValue() {
      var eq = cash;
      for (var key in positions) {
        if (Object.prototype.hasOwnProperty.call(positions, key)) {
          var pv = positions[key];
          if (pv.side === 'short') { eq += pv.margin + pv.qty * (pv.entry_price - lastClose[key]); }
          else { eq += pv.margin + pv.qty * (lastClose[key] - pv.entry_price); }
        }
      }
      return eq;
    }

    for (var ti = 0; ti < tsList.length; ti++) {
      var t = tsList[ti];
      for (var fk in positions) {
        if (!Object.prototype.hasOwnProperty.call(positions, fk)) { continue; }
        var fp = positions[fk];
        var fsec = t - (fp.funding_ts === undefined ? t : fp.funding_ts);
        if (fsec > 0) {
          var borrowed = Math.max(0.0, fp.notional - fp.margin);
          var fcost = borrowed * fundingRate * fsec / (365.0 * 86400.0);
          if (fcost) { cash -= fcost; fp.funding_paid = (fp.funding_paid || 0.0) + fcost; fp.funding_ts = t; }
        }
        if (fp.side === 'short') {
          var bsec = t - fp.borrow_ts;
          if (bsec > 0) {
            var bcost = fp.notional * borrowRate * bsec / 86400.0;
            cash -= bcost; fp.borrow_paid += bcost; fp.borrow_ts = t;
          }
        }
      }
      for (ki = 0; ki < keys.length; ki++) {
        var key = keys[ki], pr = prep[key];
        var idx = pr.index[t];
        var sl = slipFor(p, key, pr.pair, slip);
        if (idx === undefined) { continue; }
        var bars = pr.bars, bar = bars[idx], closes = pr.closes;
        var e = lists[key].ema[idx];
        var prevE = idx > 0 ? lists[key].ema[idx - 1] : null;
        var a = lists[key].atr[idx];
        lastClose[key] = bar.c;
        totalSlots++;
        var st = states[key];

        var sig = pending[key];
        if (sig && !positions[key]) {
          delete pending[key];
          var entryP = bar.o * (1.0 + sl);
          var stopRaw;
          if (stopMode === 'pullback_low') { stopRaw = sig.pullback_low; }
          else {
            var trigAtr = lists[key].atr[sig.trigger_i];
            stopRaw = trigAtr === null || trigAtr === undefined ? null : entryP - 1.5 * trigAtr;
          }
          if (stopRaw !== null && stopRaw !== undefined) {
            var reason = '50 EMA breakout pullback: trigger close ' + fmtPrice(closes[idx - 1]) + ' above line ' +
              fmtPrice(sig.line) + '; buy at next open ' + fmtPrice(entryP) + '.';
            var opened = ruleOpen(p, pr, 'long', entryP, stopRaw, reason, t, idx, equityValue(), cash,
                                  fee, sl, risk, leverage, leverageMax, fundingRate);
            cash = opened.cash;
            if (opened.pos) {
              if (exitKind === 'take_profit') { opened.pos.target = entryP + exitValue * (entryP - stopRaw); }
              positions[key] = opened.pos;
            }
          }
        }

        var pos = positions[key];
        if (pos) {
          heldSlots++;
          var stop = pos.stop, target = pos.target;
          var exitPrice = null, kind = null, reason2 = null;
          if (pos.tp_pending) {
            exitPrice = bar.o * (1.0 - sl); kind = 'take_profit';
            reason2 = 'Take profit reached: the prior candle touched the target ' + fmtPrice(target) +
              '; sold at next open ' + fmtPrice(bar.o) + ' minus slippage.';
          } else if (bar.o <= stop) {
            exitPrice = bar.o * (1.0 - sl); kind = 'stop_gap';
            reason2 = 'Hard stop gapped at the open ' + fmtPrice(bar.o) + '; sold at ' + fmtPrice(exitPrice) + ' minus slippage.';
          } else if (bar.l <= stop) {
            exitPrice = stop * (1.0 - sl); kind = 'stop';
            reason2 = 'Hard stop hit at ' + fmtPrice(stop) + '; sold at ' + fmtPrice(exitPrice) + ' minus slippage.';
          } else if (exitKind === 'take_profit' && target !== null && target !== undefined && bar.h >= target) {
            pos.tp_pending = true;
          } else {
            if (exitKind === 'ema_break' && e !== null && e !== undefined && closes[idx] < e) {
              exitPrice = closes[idx] * (1.0 - sl); kind = 'trend_break';
              reason2 = 'Close ' + fmtPrice(closes[idx]) + ' fell below the 50 EMA ' + fmtPrice(e) + '; sold at close minus slippage.';
            } else if (exitKind === 'max_hold' && pos.bars + 1 >= exitValue) {
              exitPrice = closes[idx] * (1.0 - sl); kind = 'max_hold';
              reason2 = 'Max hold ' + exitValue + ' candles reached; sold at close minus slippage.';
            } else if (exitKind === 'take_profit' && e !== null && e !== undefined && closes[idx] < e) {
              exitPrice = closes[idx] * (1.0 - sl); kind = 'trend_break';
              reason2 = 'Close ' + fmtPrice(closes[idx]) + ' fell below the 50 EMA ' + fmtPrice(e) + '; sold at close minus slippage.';
            }
          }
          if (exitPrice !== null) {
            cash = ruleClose(cash, pos, pr, key, exitPrice, kind, reason2, t, idx, fee, trades);
            delete positions[key];
            pos = null;
          } else {
            pos.bars++;
          }
        }

        if (!pos && !pending[key]) {
          var setup = st.setup;
          if (setup) {
            if (setup.phase === 'pullback') {
              if (e === null || e === undefined || closes[idx] <= e) { st.setup = null; setup = null; }
              else {
                var h = bar.h, l = bar.l;
                if (h > setup.pullback_high) { setup.pullback_high = h; }
                if (l < setup.pullback_low) { setup.pullback_low = l; }
                if (closes[idx] < setup.breakout_close) { setup.cond_lower_close = true; }
                if (a !== null && a !== undefined && l <= e + 0.5 * a) { setup.cond_dip_ema = true; }
                setup.seen++;
                if (setup.seen >= pullbackN) {
                  var cond = pullbackTest === 'lower_close' ? setup.cond_lower_close :
                    (pullbackTest === 'dip_ema' ? setup.cond_dip_ema : (setup.cond_lower_close || setup.cond_dip_ema));
                  if (!cond) { st.setup = null; setup = null; }
                  else { setup.phase = 'wait'; setup.line = setup.pullback_high; }
                }
              }
            } else if (setup.phase === 'wait') {
              if (e === null || e === undefined || closes[idx] <= e) { st.setup = null; setup = null; }
              else if (closes[idx] > setup.line) {
                pending[key] = { trigger_i: idx, line: setup.line, pullback_low: setup.pullback_low,
                                 setup_i: setup.breakout_i, breakout_i: setup.breakout_i };
                st.setup = null; setup = null;
              }
            }
          }
          if (!st.setup && !pending[key] && !positions[key]) {
            if (e !== null && e !== undefined && closes[idx] > e) {
              var isFresh = prevE !== null && prevE !== undefined && idx > 0 && closes[idx - 1] <= prevE;
              if (!fresh || isFresh) {
                st.setup = { phase: 'pullback', breakout_i: idx, breakout_close: closes[idx],
                             pullback_high: -Infinity, pullback_low: Infinity, seen: 0,
                             cond_lower_close: false, cond_dip_ema: false };
              }
            }
          }
        }
      }
      var eq = equityValue();
      if (eq > peak) { peak = eq; }
      maxDd = Math.max(maxDd, (peak - eq) / peak * 100.0);
      curve.push([t, eq]);
    }

    var openKeys = Object.keys(positions);
    for (ki = 0; ki < openKeys.length; ki++) {
      var ok = openKeys[ki], pos2 = positions[ok];
      delete positions[ok];
      var lastI = prep[ok].bars.length - 1;
      var sl = slipFor(p, ok, prep[ok].pair, slip);
      var exitP = lastClose[ok] * (1.0 - sl);
      cash = ruleClose(cash, pos2, prep[ok], ok, exitP, 'end_of_data',
                       'Still open at the end of the test; sold at last close ' + fmtPrice(exitP) + ' minus slippage.',
                       tsList.length ? tsList[tsList.length - 1] : pos2.entry_time, lastI, fee, trades);
    }
    if (curve.length) { curve[curve.length - 1][1] = cash; }
    var ma = {};
    for (ki = 0; ki < keys.length; ki++) { ma[keys[ki]] = { fast: lists[keys[ki]].ema, slow: null }; }
    return finishRuleSim(p, keys, prep, startTs, endTs, tsList, trades, curve, cash,
                         startBalance, maxDd, heldSlots, totalSlots, ma);
  }

  function pinbarMinCandles(p) {
    return Math.max(Number(p.atr_period || 14) + 1, Number(p.trend_ma || 20) + 1,
                    Number(p.exit_ma || 20) + 1, 3 + 200 + 3);
  }
  function pinbarPivotLevels(candles, lookback, pivotN) {
    var n = candles.length, i = n - 1, highs = [], lows = [], loP = Math.max(pivotN, i - lookback - pivotN);
    for (var p = loP; p <= i - pivotN; p++) {
      if (p - pivotN < 0 || p + pivotN >= n) { continue; }
      var hv = candles[p].h, lv = candles[p].l, maxBefore = -Infinity, maxAfter = -Infinity;
      var minBefore = Infinity, minAfter = Infinity;
      for (var k = p - pivotN; k < p; k++) {
        if (candles[k].h > maxBefore) { maxBefore = candles[k].h; }
        if (candles[k].l < minBefore) { minBefore = candles[k].l; }
      }
      for (var k2 = p + 1; k2 <= p + pivotN; k2++) {
        if (candles[k2].h > maxAfter) { maxAfter = candles[k2].h; }
        if (candles[k2].l < minAfter) { minAfter = candles[k2].l; }
      }
      if (hv > maxBefore && hv > maxAfter) { highs.push(hv); }
      if (lv < minBefore && lv < minAfter) { lows.push(lv); }
    }
    return { highs: highs, lows: lows };
  }
  function priorDayWeekLevels(candles) {
    var n = candles.length;
    if (n < 2) { return { pdh: null, pdl: null, pwh: null, pwl: null }; }
    var lastT = candles[n - 1].t, dayKey = Math.floor(lastT / 86400);
    var weekKey = Math.floor((lastT + 3 * 86400) / (7 * 86400));
    var prevDay = null, prevWeek = null, seenDay = false, seenWeek = false;
    for (var j = n - 2; j >= 0; j--) {
      var t = candles[j].t, dk = Math.floor(t / 86400), wk = Math.floor((t + 3 * 86400) / (7 * 86400));
      if (!seenDay && dk !== dayKey) {
        var dayH = candles[j].h, dayL = candles[j].l, startDay = dk; seenDay = true;
        for (var k = j - 1; k >= 0; k--) {
          if (Math.floor(candles[k].t / 86400) !== startDay) { break; }
          dayH = Math.max(dayH, candles[k].h); dayL = Math.min(dayL, candles[k].l);
        }
        prevDay = { h: dayH, l: dayL };
      }
      if (!seenWeek && wk !== weekKey) {
        var weekH = candles[j].h, weekL = candles[j].l, startWeek = wk; seenWeek = true;
        for (var k3 = j - 1; k3 >= 0; k3--) {
          var kk = Math.floor((candles[k3].t + 3 * 86400) / (7 * 86400));
          if (kk !== startWeek) { break; }
          weekH = Math.max(weekH, candles[k3].h); weekL = Math.min(weekL, candles[k3].l);
        }
        prevWeek = { h: weekH, l: weekL };
      }
      if (seenDay && seenWeek) { break; }
    }
    return { pdh: prevDay ? prevDay.h : null, pdl: prevDay ? prevDay.l : null,
             pwh: prevWeek ? prevWeek.h : null, pwl: prevWeek ? prevWeek.l : null };
  }
  function evaluatePinbarEntry(candles, p, allowShorts) {
    var trendMa = Number(p.trend_ma || 20), exitMa = Number(p.exit_ma || 20);
    var wickRatio = Number(p.wick_ratio === undefined ? 2.0 : p.wick_ratio);
    var stopAtr = Number(p.stop_atr === undefined ? 0.25 : p.stop_atr);
    var pivotN = Number(p.pivot_n || 3), atrP = Number(p.atr_period || 14);
    var need = pinbarMinCandles(p), n = candles.length;
    if (n < need) {
      return { ok: false, side: null, reason: 'Not enough history: need ' + need + ' closed candles, have ' + n + '.',
               close: n ? candles[n - 1].c : null, high: null, low: null, atr: null, trend_ma: null, level: null, stop: null };
    }
    var last = candles[n - 1], closes = new Array(n);
    for (var i = 0; i < n; i++) { closes[i] = candles[i].c; }
    var a = atrAt(candles, n - 1, atrP), smaT = smaAt(closes, n - 1, trendMa);
    var o = last.o, h = last.h, l = last.l, c = last.c, rng = h - l, body = Math.abs(c - o);
    var piv = pinbarPivotLevels(candles, 200, pivotN);
    var hiLevels = piv.highs.slice(), loLevels = piv.lows.slice();
    var dw = priorDayWeekLevels(candles);
    if (dw.pdl !== null) { loLevels.push(dw.pdl); }
    if (dw.pwl !== null) { loLevels.push(dw.pwl); }
    if (dw.pdh !== null) { hiLevels.push(dw.pdh); }
    if (dw.pwh !== null) { hiLevels.push(dw.pwh); }
    var base = { close: c, high: h, low: l, atr: a, trend_ma: smaT, wick_ratio: wickRatio,
                 stop_atr: stopAtr, exit_ma: exitMa, pivot_n: pivotN, trend_filter: trendMa, level: null, stop: null };
    if (a === null || a <= 0 || smaT === null || rng <= 0) {
      base.ok = false; base.side = null; base.reason = 'No entry: ATR or trend average is not ready.';
      return base;
    }
    var lowWick = Math.min(o, c) - l, upWick = h - Math.max(o, c);
    var bull = lowWick >= wickRatio * body && lowWick >= 0.6 * rng && c >= l + (2.0 / 3.0) * rng;
    var bear = upWick >= wickRatio * body && upWick >= 0.6 * rng && c <= l + (1.0 / 3.0) * rng;
    if (bull && c > smaT) {
      for (var j = 0; j < loLevels.length; j++) {
        var lvl = loLevels[j];
        if (lvl <= l && l <= lvl + 0.5 * a && c > lvl) {
          base.ok = true; base.side = 'long'; base.level = lvl; base.stop = l - stopAtr * a;
          base.reason = 'Pin bar long at level ' + fmtPrice(lvl) + ': close ' + fmtPrice(c) + ' is above the ' +
            trendMa + '-bar average ' + fmtPrice(smaT) + '; lower wick ' + lowWick + ' is at least ' +
            wickRatio + ' x body and 60% of range; low ' + fmtPrice(l) + ' tested the level. BUY signal.';
          return base;
        }
      }
    }
    if (bear && c < smaT && allowShorts) {
      for (var j2 = 0; j2 < hiLevels.length; j2++) {
        var lvl2 = hiLevels[j2];
        if (lvl2 - 0.5 * a <= h && h <= lvl2 && c < lvl2) {
          base.ok = true; base.side = 'short'; base.level = lvl2; base.stop = h + stopAtr * a;
          base.reason = 'Pin bar short at level ' + fmtPrice(lvl2) + ': close ' + fmtPrice(c) + ' is below the ' +
            trendMa + '-bar average ' + fmtPrice(smaT) + '; upper wick ' + upWick + ' is at least ' +
            wickRatio + ' x body and 60% of range; high ' + fmtPrice(h) + ' tested the level. SHORT signal.';
          return base;
        }
      }
    }
    var why;
    if (!bull && !bear) { why = 'no pin bar shape on this closed candle'; }
    else if (bull) { why = 'bullish pin shape, but trend filter or level location is missing'; }
    else if (bear) { why = !allowShorts ? 'bearish pin shape, but shorting is off' : 'bearish pin shape, but trend filter or level location is missing'; }
    else { why = 'no qualifying pin bar'; }
    base.ok = false; base.side = null; base.reason = 'No entry: ' + why + '.';
    return base;
  }
  function evaluatePinbarExit(candles, p) {
    var exitMa = Number(p.exit_ma || 20), closes = new Array(candles.length);
    for (var i = 0; i < candles.length; i++) { closes[i] = candles[i].c; }
    var ma = smaAt(closes, closes.length - 1, exitMa);
    var close = candles.length ? candles[candles.length - 1].c : null;
    var longBroken = !!(ma !== null && close !== null && close < ma);
    var shortBroken = !!(ma !== null && close !== null && close > ma);
    return { broken: longBroken || shortBroken, broken_long: longBroken, broken_short: shortBroken, ma: ma, close: close };
  }

  function simulatePinbar(series, p, startTs, endTs) {
    var ps = prepRuleSeries(series), prep = ps.prep, keys = ps.keys;
    var tsSet = {}, tsList = [], ki, bi;
    for (ki = 0; ki < keys.length; ki++) {
      var pb = prep[keys[ki]].bars;
      for (bi = 0; bi < pb.length; bi++) {
        var tt = pb[bi].t;
        if (tt >= startTs && tt <= endTs && !tsSet[tt]) { tsSet[tt] = 1; tsList.push(tt); }
      }
    }
    tsList.sort(function (a, b) { return a - b; });
    var fee = p.fee, slip = p.slippage, risk = p.risk_pct;
    var slips = p.slippage_by_symbol || {};
    var startBalance = p.starting_balance, leverage = p.leverage, leverageMax = p.leverage_max;
    var fundingRate = PC ? PC.FUNDING_RATE_ANNUAL : 0.08, borrowRate = SHORT_BORROW_RATE_DAILY;
    var allowShorts = p.allow_shorts, W = pinbarMinCandles(p), exitMa = Number(p.exit_ma || 20);
    var cash = startBalance, positions = {}, pending = {}, lastClose = {};
    var trades = [], curve = [], peak = startBalance, maxDd = 0.0, heldSlots = 0, totalSlots = 0;

    function equityValue() {
      var eq = cash;
      for (var key in positions) {
        if (Object.prototype.hasOwnProperty.call(positions, key)) {
          var pv = positions[key];
          if (pv.side === 'short') { eq += pv.margin + pv.qty * (pv.entry_price - lastClose[key]); }
          else { eq += pv.margin + pv.qty * (lastClose[key] - pv.entry_price); }
        }
      }
      return eq;
    }

    for (var ti = 0; ti < tsList.length; ti++) {
      var t = tsList[ti];
      for (var fk in positions) {
        if (!Object.prototype.hasOwnProperty.call(positions, fk)) { continue; }
        var fp = positions[fk];
        var fsec = t - (fp.funding_ts === undefined ? t : fp.funding_ts);
        if (fsec > 0) {
          var borrowed = Math.max(0.0, fp.notional - fp.margin);
          var fcost = borrowed * fundingRate * fsec / (365.0 * 86400.0);
          if (fcost) { cash -= fcost; fp.funding_paid = (fp.funding_paid || 0.0) + fcost; fp.funding_ts = t; }
        }
        if (fp.side === 'short') {
          var bsec = t - fp.borrow_ts;
          if (bsec > 0) {
            var bcost = fp.notional * borrowRate * bsec / 86400.0;
            cash -= bcost; fp.borrow_paid += bcost; fp.borrow_ts = t;
          }
        }
      }
      for (ki = 0; ki < keys.length; ki++) {
        var key = keys[ki], pr = prep[key];
        var idx = pr.index[t];
        var sl = slipFor(p, key, pr.pair, slip);
        if (idx === undefined) { continue; }
        var bars = pr.bars, bar = bars[idx];
        lastClose[key] = bar.c;
        totalSlots++;

        var pos = positions[key];
        if (pos && pos.exit_pending) {
          var exitPend = bar.o * (pos.side === 'short' ? (1.0 + sl) : (1.0 - sl));
          cash = ruleClose(cash, pos, pr, key, exitPend, 'trend_break',
                           'Pin bar exit: prior close broke the ' + exitMa + '-bar exit average; closed at next open ' +
                           fmtPrice(bar.o) + ' with slippage.', t, idx, fee, trades);
          delete positions[key];
          pos = null;
        }

        var sig = pending[key];
        if (sig && !positions[key]) {
          delete pending[key];
          var side = sig.side;
          var price = bar.o * (side === 'short' ? (1.0 - sl) : (1.0 + sl));
          var opened = ruleOpen(p, pr, side, price, sig.stop, sig.reason, t, idx, equityValue(), cash,
                                fee, sl, risk, leverage, leverageMax, fundingRate);
          cash = opened.cash;
          if (opened.pos) { positions[key] = opened.pos; pos = opened.pos; }
        }

        if (pos) {
          heldSlots++;
          var side2 = pos.side, stop = pos.stop;
          var exitPrice = null, kind = null, reason = null;
          if (side2 === 'short') {
            if (bar.o >= stop) {
              exitPrice = bar.o * (1.0 + sl); kind = 'stop_gap';
              reason = 'Hard stop gapped at open ' + fmtPrice(bar.o) + '; bought back at ' + fmtPrice(exitPrice) + ' plus slippage.';
            } else if (bar.h >= stop) {
              exitPrice = stop * (1.0 + sl); kind = 'stop';
              reason = 'Hard stop hit at ' + fmtPrice(stop) + '; bought back at ' + fmtPrice(exitPrice) + ' plus slippage.';
            } else {
              var winExitS = bars.slice(Math.max(0, idx - exitMa + 1), idx + 1);
              var exS = evaluatePinbarExit(winExitS, p);
              if (exS.broken_short) { pos.exit_pending = true; }
            }
          } else {
            if (bar.o <= stop) {
              exitPrice = bar.o * (1.0 - sl); kind = 'stop_gap';
              reason = 'Hard stop gapped at open ' + fmtPrice(bar.o) + '; sold at ' + fmtPrice(exitPrice) + ' minus slippage.';
            } else if (bar.l <= stop) {
              exitPrice = stop * (1.0 - sl); kind = 'stop';
              reason = 'Hard stop hit at ' + fmtPrice(stop) + '; sold at ' + fmtPrice(exitPrice) + ' minus slippage.';
            } else {
              var winExitL = bars.slice(Math.max(0, idx - exitMa + 1), idx + 1);
              var exL = evaluatePinbarExit(winExitL, p);
              if (exL.broken_long) { pos.exit_pending = true; }
            }
          }
          if (exitPrice !== null) {
            cash = ruleClose(cash, pos, pr, key, exitPrice, kind, reason, t, idx, fee, trades);
            delete positions[key];
            pos = null;
          } else {
            pos.bars++;
          }
        }

        if (!positions[key] && !pending[key] && idx + 1 < bars.length) {
          var win = bars.slice(Math.max(0, idx - W + 1), idx + 1);
          var ev = evaluatePinbarEntry(win, p, allowShorts);
          if (ev.ok) { pending[key] = { side: ev.side, stop: ev.stop, reason: ev.reason }; }
        }
      }
      var eq = equityValue();
      if (eq > peak) { peak = eq; }
      maxDd = Math.max(maxDd, (peak - eq) / peak * 100.0);
      curve.push([t, eq]);
    }

    var openKeys = Object.keys(positions);
    for (ki = 0; ki < openKeys.length; ki++) {
      var ok = openKeys[ki], pos2 = positions[ok], pr2 = prep[ok];
      delete positions[ok];
      var lastI = pr2.bars.length - 1;
      var sl = slipFor(p, pr2.key, pr2.pair, slip);
      var exitP = lastClose[ok] * (pos2.side === 'short' ? (1.0 + sl) : (1.0 - sl));
      cash = ruleClose(cash, pos2, pr2, ok, exitP, 'end_of_data',
                       'Still open at the end of the test; closed at last price ' + fmtPrice(exitP) +
                       (pos2.side === 'short' ? ' (plus slippage).' : ' (minus slippage).'),
                       tsList.length ? tsList[tsList.length - 1] : pos2.entry_time, lastI, fee, trades);
    }
    if (curve.length) { curve[curve.length - 1][1] = cash; }
    var ma = {};
    for (ki = 0; ki < keys.length; ki++) {
      var closes = prep[keys[ki]].closes;
      ma[keys[ki]] = { fast: smaList(closes, Number(p.trend_ma || 20)), slow: smaList(closes, exitMa) };
    }
    return finishRuleSim(p, keys, prep, startTs, endTs, tsList, trades, curve, cash,
                         startBalance, maxDd, heldSlots, totalSlots, ma);
  }

  function smaList(closes, period) {
    var out = new Array(closes.length), i;
    for (i = 0; i < closes.length; i++) { out[i] = null; }
    for (i = period - 1; i < closes.length; i++) {
      var s = 0; for (var k = i - period + 1; k <= i; k++) { s += closes[k]; }
      out[i] = s / period;
    }
    return out;
  }

  function arrMax(a, start, end) {
    var m = a[start];
    for (var i = start + 1; i < end; i++) { if (a[i] > m) { m = a[i]; } }
    return m;
  }

  function arrMin(a, start, end) {
    var m = a[start];
    for (var i = start + 1; i < end; i++) { if (a[i] < m) { m = a[i]; } }
    return m;
  }

  // Same as rules.percoco_setups. Closed bars only; event is available at close of bar c.
  function percocoSetups(bars, pivotN, atrPeriod, stopBufferAtr) {
    var n = bars.length;
    if (n < Math.max(pivotN * 2 + 1, atrPeriod + 2, 4)) { return []; }
    var highs = new Array(n), lows = new Array(n), tr = new Array(n), atrList = new Array(n), i, k;
    for (i = 0; i < n; i++) { highs[i] = bars[i].h; lows[i] = bars[i].l; tr[i] = 0.0; atrList[i] = null; }
    for (k = 1; k < n; k++) {
      var pc = bars[k - 1].c;
      tr[k] = Math.max(highs[k] - lows[k], Math.abs(highs[k] - pc), Math.abs(lows[k] - pc));
    }
    if (n > atrPeriod) {
      var run = 0.0;
      for (k = 1; k <= atrPeriod; k++) { run += tr[k]; }
      atrList[atrPeriod] = run / atrPeriod;
      for (k = atrPeriod + 1; k < n; k++) {
        run += tr[k] - tr[k - atrPeriod];
        atrList[k] = run / atrPeriod;
      }
    }
    var sh = [], sl = [], out = [];
    for (i = pivotN; i < n; i++) {
      var pidx = i - pivotN;
      if (pidx - pivotN >= 0) {
        var hp = highs[pidx];
        if (hp > arrMax(highs, pidx - pivotN, pidx) && hp > arrMax(highs, pidx + 1, i + 1)) {
          sh.push([pidx, hp]);
        }
        var lp = lows[pidx];
        if (lp < arrMin(lows, pidx - pivotN, pidx) && lp < arrMin(lows, pidx + 1, i + 1)) {
          sl.push([pidx, lp]);
        }
      }
      if (sh.length < 2 || sl.length < 2 || i + 1 >= n) { continue; }
      var d = i, c = d + 1;
      var closeD = bars[d].c, prevClose = bars[d - 1].c;
      var longChoch = (sh[sh.length - 1][1] < sh[sh.length - 2][1] &&
                       sl[sl.length - 1][1] < sl[sl.length - 2][1] &&
                       closeD > sh[sh.length - 1][1] && prevClose <= sh[sh.length - 1][1] &&
                       closeD > bars[d].o);
      var shortChoch = (sh[sh.length - 1][1] > sh[sh.length - 2][1] &&
                        sl[sl.length - 1][1] > sl[sl.length - 2][1] &&
                        closeD < sl[sl.length - 1][1] && prevClose >= sl[sl.length - 1][1] &&
                        closeD < bars[d].o);
      if (!longChoch && !shortChoch) { continue; }
      var atrC = atrList[c];
      if (!atrC || atrC <= 0) { continue; }
      var buf = Number(stopBufferAtr) * atrC;
      var gapBottom, gapTop, side, chochLevel, swingLevel, gapLow, gapHigh, stopGap, stopSwing;
      if (longChoch) {
        gapBottom = highs[d - 1]; gapTop = lows[c];
        if (!(gapTop > gapBottom)) { continue; }
        side = 'long'; chochLevel = sh[sh.length - 1][1]; swingLevel = sl[sl.length - 1][1];
        gapLow = arrMin(lows, d - 1, c + 1); gapHigh = arrMax(highs, d - 1, c + 1);
        stopGap = gapLow - buf; stopSwing = swingLevel - buf;
      } else {
        gapBottom = highs[c]; gapTop = lows[d - 1];
        if (!(gapTop > gapBottom)) { continue; }
        side = 'short'; chochLevel = sl[sl.length - 1][1]; swingLevel = sh[sh.length - 1][1];
        gapLow = arrMin(lows, d - 1, c + 1); gapHigh = arrMax(highs, d - 1, c + 1);
        stopGap = gapHigh + buf; stopSwing = swingLevel + buf;
      }
      out.push({
        side: side, d: d, c: c, t_d: bars[d].t, t_c: bars[c].t,
        gap_top: gapTop, gap_bottom: gapBottom, mid: (gapTop + gapBottom) / 2.0,
        gap_low: gapLow, gap_high: gapHigh, size_atr: (gapTop - gapBottom) / atrC,
        atr: atrC, choch_level: chochLevel, swing_level: swingLevel,
        stop_gap: stopGap, stop_swing: stopSwing
      });
    }
    return out;
  }

  function percocoEntryFee(p) {
    return p.fee_mode === 'maker' ? p.maker_fee : p.fee;
  }

  function percocoExitFee(p, kind) {
    if (p.fee_mode === 'maker') { return kind === 'target' ? p.maker_fee : p.taker_fee; }
    return p.fee;
  }

  function percocoOne(key, label, pair, allBars, events, p, startTs, endTs) {
    var bars = allBars;
    var n = bars.length;
    var times = new Array(n), highs = new Array(n), lows = new Array(n), i;
    for (i = 0; i < n; i++) { times[i] = bars[i].t; highs[i] = bars[i].h; lows[i] = bars[i].l; }
    var startIdx = 0;
    while (startIdx < n && times[startIdx] < startTs) { startIdx++; }
    var endIdx = n - 1;
    while (endIdx >= 0 && times[endIdx] > endTs) { endIdx--; }
    if (endIdx < startIdx || endIdx < 0) {
      var zstats = { trades: 0, wins: 0, losses: 0, win_rate_pct: null, total_return_pct: 0.0,
        final_equity: p.starting_balance, max_drawdown_pct: 0.0, fees_paid: 0.0, borrow_paid: 0.0,
        funding_paid: 0.0, profit_factor: null, setups: 0, entries: 0, exit_kinds: {},
        start_ts: startTs, end_ts: endTs, bars_in_range: 0, first_bar_t: null, last_bar_t: null,
        avg_win_r: 0.0, avg_loss_r: 0.0, avg_trade_r: 0.0 };
      addTradeExtra(zstats, []);
      return { trades: [], curve: [], stats: zstats };
    }
    var slip = slipFor(p, key, pair, p.slippage);
    var feeEntry = percocoEntryFee(p);
    var feeStopSize = percocoExitFee(p, 'stop');
    var borrowRate = SHORT_BORROW_RATE_DAILY;
    var pivotN = p.pivot_n;
    var buffered = [];
    for (i = 0; i < events.length; i++) {
      var ev0 = events[i];
      if (ev0.c >= startIdx && ev0.c < endIdx && ev0.size_atr >= p.min_gap_atr &&
          (p.allow_shorts || ev0.side === 'long')) { buffered.push(ev0); }
    }
    buffered.sort(function (a, b) { return a.c !== b.c ? a.c - b.c : a.d - b.d; });
    var setupsCount = buffered.length;
    var cash = Number(p.starting_balance), peak = cash, maxDd = 0.0;
    var trades = [], curve = [], pending = null, pos = null, entries = 0;
    var ageLimit = p.gap_age_limit, sessionNy = p.session === 'ny_open';
    var fundingRate = PC ? PC.FUNDING_RATE_ANNUAL : 0.08;

    function mark(t, eq) {
      if (eq > peak) { peak = eq; }
      var dd = peak > 0 ? (peak - eq) / peak * 100.0 : 0.0;
      if (dd > maxDd) { maxDd = dd; }
      curve.push([t, eq]);
    }

    function eqMark(pos_, price, ts) {
      var unreal = pos_.side === 'short' ? pos_.qty * (pos_.entry_price - price) : pos_.qty * (price - pos_.entry_price);
      var borrow = pos_.notional * borrowRate * Math.max(0, ts - pos_.entry_t) / 86400.0;
      return cash + pos_.margin + unreal - borrow;
    }

    function closePos(pos_, raw, kind, idx, ts) {
      var side = pos_.side;
      var exitPrice = side === 'long' ? raw * (1.0 - slip) : raw * (1.0 + slip);
      var feeRate = percocoExitFee(p, kind);
      var feeOut = pos_.qty * exitPrice * feeRate;
      var gross = side === 'long' ? pos_.qty * (exitPrice - pos_.entry_price) : pos_.qty * (pos_.entry_price - exitPrice);
      var returned = pos_.margin + gross - feeOut;
      cash += returned;
      var borrow = pos_.notional * borrowRate * Math.max(0, ts - pos_.entry_t) / 86400.0;
      cash -= borrow;
      var pnl = gross - pos_.entry_fee - feeOut - borrow;
      var riskDist = pos_.risk_dist;
      var denom = pos_.qty * riskDist;
      var rMult = denom > 0 ? pnl / denom : 0.0;
      var cost = pos_.qty * pos_.entry_price;
      trades.push({
        symbol: key, label: label, side: side, entry_t: pos_.entry_t, exit_t: ts,
        entry_i: pos_.entry_i, exit_i: idx, entry_price: pos_.entry_price, exit_price: exitPrice,
        qty: pos_.qty, pnl: pnl, pnl_pct: cost > 0 ? pnl / cost * 100.0 : 0.0,
        r_multiple: rMult, fees: pos_.entry_fee + feeOut, borrow: borrow,
        margin: pos_.margin, notional: pos_.notional, exit_kind: kind,
        stop_initial: pos_.initial_stop, stop_final: pos_.stop, target: pos_.target,
        risk_dist: riskDist, be_armed: pos_.be_armed, entry_reason: pos_.entry_reason, exit_reason: kind
      });
      mark(ts, cash);
    }

    function openPos(event, bar, idx) {
      var side = event.side;
      var baseStop = p.stop_type === 'gap' ? event.stop_gap : event.stop_swing;
      var mid = event.mid;
      var entryPrice;
      if (side === 'long') {
        entryPrice = mid * (1.0 + slip);
        if (!(baseStop > 0 && baseStop < entryPrice)) { return false; }
      } else {
        entryPrice = mid * (1.0 - slip);
        if (!(baseStop > entryPrice)) { return false; }
      }
      var c = PC.calcTrade({
        equity: cash, cash: cash, entry: entryPrice, stop: baseStop, feeRate: feeEntry, side: side,
        leverage: p.leverage, leverageMax: p.leverage_max, riskMode: 'pct', riskValue: p.risk_pct,
        exitSlippage: slip, exitFeeRate: feeStopSize, fundingRate: fundingRate, pair: pair
      });
      if (c.skip || !(c.qty > 0)) { return false; }
      var qty = c.qty, entryFee = c.entry_fee, margin = c.margin;
      cash -= margin + entryFee;
      var riskDist = Math.abs(entryPrice - baseStop);
      var target = side === 'long' ? entryPrice + p.target_r * riskDist : entryPrice - p.target_r * riskDist;
      pos = {
        side: side, qty: qty, entry_price: entryPrice, entry_fee: entryFee,
        stop: baseStop, initial_stop: baseStop, target: target, risk_dist: riskDist,
        margin: margin, notional: c.notional, entry_t: bar.t, entry_i: idx,
        next_i: idx + 1, be_armed: false,
        entry_reason: 'Percoco ' + side + ': CHOCH at ' + event.t_d + ', FVG ' + event.gap_bottom +
          '-' + event.gap_top + ', midpoint limit ' + mid + ', stop ' + baseStop + ', target ' +
          p.target_r + 'R at ' + target + '.'
      };
      entries++;
      mark(bar.t, eqMark(pos, bar.c, bar.t));
      return true;
    }

    function runPosition(upToIdx) {
      while (pos !== null) {
        var j = pos.next_i;
        if (j > upToIdx) { break; }
        var bar = bars[j], side = pos.side, stop = pos.stop;
        var raw = null, kind = null;
        if (side === 'long') {
          if (bar.o <= stop) { raw = bar.o; kind = pos.be_armed ? 'break_even' : 'stop_gap'; }
          else if (bar.l <= stop) { raw = stop; kind = pos.be_armed ? 'break_even' : 'stop'; }
          else if (bar.h >= pos.target) { raw = pos.target; kind = 'target'; }
        } else {
          if (bar.o >= stop) { raw = bar.o; kind = pos.be_armed ? 'break_even' : 'stop_gap'; }
          else if (bar.h >= stop) { raw = stop; kind = pos.be_armed ? 'break_even' : 'stop'; }
          else if (bar.l <= pos.target) { raw = pos.target; kind = 'target'; }
        }
        if (kind !== null) { closePos(pos, raw, kind, j, bar.t); pos = null; break; }
        mark(bar.t, eqMark(pos, bar.c, bar.t));
        var pidx = j - pivotN;
        if (!pos.be_armed && pidx > pos.entry_i && pidx - pivotN >= 0 && pidx + pivotN === j) {
          if (side === 'long') {
            var hp = highs[pidx];
            if (hp > pos.entry_price && hp > arrMax(highs, pidx - pivotN, pidx) && hp > arrMax(highs, pidx + 1, j + 1)) {
              pos.stop = Math.max(pos.stop, pos.entry_price); pos.be_armed = true;
            }
          } else {
            var lp = lows[pidx];
            if (lp < pos.entry_price && lp < arrMin(lows, pidx - pivotN, pidx) && lp < arrMin(lows, pidx + 1, j + 1)) {
              pos.stop = Math.min(pos.stop, pos.entry_price); pos.be_armed = true;
            }
          }
        }
        pos.next_i = j + 1;
      }
    }

    function advancePending(upToIdx) {
      while (pending !== null) {
        var j = pending.next_i;
        if (j > upToIdx) { break; }
        var event = pending.event;
        if (j - event.c > ageLimit) { pending = null; break; }
        var bar = bars[j];
        if (sessionNy && !isNyOpen(bar.t)) { pending.next_i = j + 1; continue; }
        var mid = event.mid;
        if (event.side === 'long') {
          if (bar.l <= mid && mid <= bar.h) { pending = null; openPos(event, bar, j); break; }
          if (bar.c < event.gap_bottom) { pending = null; break; }
        } else {
          if (bar.h >= mid && mid >= bar.l) { pending = null; openPos(event, bar, j); break; }
          if (bar.c > event.gap_top) { pending = null; break; }
        }
        pending.next_i = j + 1;
      }
    }

    for (i = 0; i < buffered.length; i++) {
      var event = buffered[i], cIdx = event.c;
      if (pos !== null) {
        runPosition(cIdx);
        if (pos !== null) { continue; }
      }
      if (pending !== null) {
        advancePending(cIdx);
        if (pos !== null) { continue; }
      }
      pending = { event: event, next_i: cIdx + 1 };
    }
    if (pending !== null) { advancePending(endIdx); }
    if (pos !== null) { runPosition(endIdx); }
    if (pos !== null) {
      var lastBar = bars[endIdx];
      closePos(pos, lastBar.c, 'end_of_data', endIdx, lastBar.t);
      pos = null;
    }

    var wins = [], grossProfit = 0, grossLoss = 0, feesTotal = 0, borrowTotal = 0;
    var winRs = [], lossRs = [], rSum = 0.0, exitKinds = {};
    for (i = 0; i < trades.length; i++) {
      var tr0 = trades[i];
      if (tr0.pnl > 0) { wins.push(tr0); grossProfit += tr0.pnl; winRs.push(tr0.r_multiple); }
      else { grossLoss += -tr0.pnl; lossRs.push(tr0.r_multiple); }
      feesTotal += tr0.fees; borrowTotal += tr0.borrow; rSum += tr0.r_multiple;
      exitKinds[tr0.exit_kind] = (exitKinds[tr0.exit_kind] || 0) + 1;
    }
    var firstBar = bars[startIdx], lastBar2 = bars[endIdx];
    var bh = null;
    if (firstBar.o > 0) {
      bh = ((lastBar2.c * (1.0 - slip) * (1.0 + feeEntry)) /
            (firstBar.o * (1.0 + slip) * (1.0 + feeEntry)) - 1.0) * 100.0;
    }
    var stats = {
      trades: trades.length, wins: wins.length, losses: trades.length - wins.length,
      win_rate_pct: trades.length ? (wins.length / trades.length * 100.0) : null,
      total_return_pct: (cash / p.starting_balance - 1.0) * 100.0,
      final_equity: cash, max_drawdown_pct: maxDd, fees_paid: feesTotal,
      borrow_paid: borrowTotal, funding_paid: 0.0,
      profit_factor: grossLoss > 0 ? grossProfit / grossLoss : null,
      setups: setupsCount, entries: entries, exit_kinds: exitKinds,
      avg_win_r: winRs.length ? winRs.reduce(function (a, b) { return a + b; }, 0) / winRs.length : 0.0,
      avg_loss_r: lossRs.length ? lossRs.reduce(function (a, b) { return a + b; }, 0) / lossRs.length : 0.0,
      avg_trade_r: trades.length ? rSum / trades.length : 0.0,
      start_ts: startTs, end_ts: endTs, bars_in_range: endIdx - startIdx + 1,
      first_bar_t: firstBar.t, last_bar_t: lastBar2.t, buy_hold_pct: bh
    };
    addTradeExtra(stats, trades);
    return { trades: trades, curve: curve, stats: stats };
  }

  // Same as bt_engine._simulate_percoco.
  function simulatePercoco(series, p, startTs, endTs) {
    var parts = [], allTrades = [], i, si;
    for (si = 0; si < series.length; si++) {
      var s = series[si];
      var bars = s.bars.slice().sort(function (a, b) { return a.t - b.t; });
      var events = percocoSetups(bars, p.pivot_n, p.atr_period, p.stop_buffer_atr);
      var res = percocoOne(s.key, s.label || s.key, s.pair || s.label || s.key, bars, events, p, startTs, endTs);
      parts.push(res);
      allTrades = allTrades.concat(res.trades);
    }
    if (parts.length === 1) {
      return { engine_version: ENGINE_VERSION, params: p, trades: parts[0].trades,
               stats: parts[0].stats, curve: parts[0].curve, ma: {} };
    }
    var startTotal = p.starting_balance * parts.length;
    var totalPnl = 0, wins = 0, gp = 0, gl = 0, feeSum = 0, borSum = 0;
    var winRs = [], lossRs = [], rSum = 0, exitKinds = {};
    for (i = 0; i < allTrades.length; i++) {
      var x = allTrades[i];
      totalPnl += x.pnl; feeSum += x.fees; borSum += x.borrow; rSum += x.r_multiple;
      if (x.pnl > 0) { wins++; gp += x.pnl; winRs.push(x.r_multiple); }
      else { gl += -x.pnl; lossRs.push(x.r_multiple); }
      exitKinds[x.exit_kind] = (exitKinds[x.exit_kind] || 0) + 1;
    }
    var stats2 = {
      trades: allTrades.length, wins: wins, losses: allTrades.length - wins,
      win_rate_pct: allTrades.length ? wins / allTrades.length * 100.0 : null,
      total_return_pct: startTotal > 0 ? totalPnl / startTotal * 100.0 : 0.0,
      final_equity: startTotal + totalPnl,
      max_drawdown_pct: parts.reduce(function (m, r) { return Math.max(m, r.stats.max_drawdown_pct); }, 0.0),
      fees_paid: feeSum, borrow_paid: borSum, funding_paid: 0.0,
      profit_factor: gl > 0 ? gp / gl : null,
      setups: parts.reduce(function (a, r) { return a + (r.stats.setups || 0); }, 0),
      entries: parts.reduce(function (a, r) { return a + (r.stats.entries || 0); }, 0),
      exit_kinds: exitKinds,
      avg_win_r: winRs.length ? winRs.reduce(function (a, b) { return a + b; }, 0) / winRs.length : 0.0,
      avg_loss_r: lossRs.length ? lossRs.reduce(function (a, b) { return a + b; }, 0) / lossRs.length : 0.0,
      avg_trade_r: allTrades.length ? rSum / allTrades.length : 0.0,
      start_ts: startTs, end_ts: endTs,
      bars_in_range: parts.reduce(function (a, r) { return a + (r.stats.bars_in_range || 0); }, 0)
    };
    addTradeExtra(stats2, allTrades);
    var curve2 = [];
    for (i = 0; i < parts.length; i++) { curve2 = curve2.concat(parts[i].curve); }
    curve2.sort(function (a, b) { return a[0] - b[0]; });
    return { engine_version: ENGINE_VERSION, params: p, trades: allTrades, stats: stats2, curve: curve2, ma: {} };
  }

  // Same as bt_engine.simulate. series: [{key, label, bars}] oldest first.
  function simulate(series, params, startTs, endTs) {
    var p = normaliseParams(params);
    if (p.strategy === 'percoco') { return simulatePercoco(series, p, startTs, endTs); }
    if (p.strategy === 'pinbar') { return simulatePinbar(series, p, startTs, endTs); }
    if (p.strategy === 'fifty-ema-breakout') { return simulateFifty(series, p, startTs, endTs); }
    var rp = ruleProfile(p);
    var isVolume = p.strategy === 'volume-breakout';
    var exitMa = p.exit_ma;
    var W = Math.max(minCandles(rp), exitMa + 1, (rp.atr_period || 14) + 2);
    if (isVolume) { W = Math.max(W, p.volume_lookback, p.breakout + 1, exitMa); }
    var fee = p.fee, slip = p.slippage, risk = p.risk_pct;
    var slips = p.slippage_by_symbol || {};
    var tpR = p.take_profit_r;
    var beAfterR = p.break_even_after_r || 0.0;
    var confTfs = p.confirm_timeframes || [];
    var signalsRaw = 0, signalsBlocked = 0, signalsConfirmed = 0, blockedByTf = {};
    var allowShorts = p.allow_shorts;
    var borrowRate = SHORT_BORROW_RATE_DAILY;
    var startBalance = p.starting_balance;
    var leverage = p.leverage, leverageMax = p.leverage_max;
    var fundingRate = PC ? PC.FUNDING_RATE_ANNUAL : 0.08;
    var prep = {}, keys = [], s, i, k;
    for (i = 0; i < series.length; i++) {
      s = series[i];
      var bars = s.bars.slice().sort(function (a, b) { return a.t - b.t; });
      var closes = new Array(bars.length);
      var index = {};
      for (k = 0; k < bars.length; k++) { closes[k] = bars[k].c; index[bars[k].t] = k; }
      prep[s.key] = { label: s.label || s.key, pair: s.pair || s.label || s.key, bars: bars, closes: closes, index: index };
      keys.push(s.key);
    }
    var signals = prepareSignals(prep, rp, W, p);
    var tsSet = {}, tsList = [], ki, bi;
    for (ki = 0; ki < keys.length; ki++) {
      var pb = prep[keys[ki]].bars;
      for (bi = 0; bi < pb.length; bi++) {
        var tt = pb[bi].t;
        if (tt >= startTs && tt <= endTs && !tsSet[tt]) { tsSet[tt] = 1; tsList.push(tt); }
      }
    }
    tsList.sort(function (a, b) { return a - b; });

    var cash = startBalance;
    var positions = {};
    var pending = {}; // key -> entry signal waiting for the next candle's open
    var trades = [];
    var lastClose = {};
    var curve = [];
    var peak = startBalance, maxDd = 0.0, heldSlots = 0, totalSlots = 0;

    function equityValue() {
      var eq = cash;
      for (var key in positions) {
        if (Object.prototype.hasOwnProperty.call(positions, key)) {
          var pv = positions[key];
          if (pv.side === 'short') { eq += pv.margin + pv.qty * (pv.entry_price - lastClose[key]); }
          else { eq += pv.margin + pv.qty * (lastClose[key] - pv.entry_price); }
        }
      }
      return eq;
    }

    for (var ti = 0; ti < tsList.length; ti++) {
      var t = tsList[ti];
      // Accrue funding on the borrowed part of perp positions (zero at 1x).
      for (var fk in positions) {
        if (!Object.prototype.hasOwnProperty.call(positions, fk)) { continue; }
        var fp = positions[fk];
        var fsec = t - (fp.funding_ts === undefined ? t : fp.funding_ts);
        if (fsec > 0) {
          var borrowed = Math.max(0.0, fp.notional - fp.margin);
          var fcost = borrowed * fundingRate * fsec / (365.0 * 86400.0);
          if (fcost) {
            cash -= fcost;
            fp.funding_paid = (fp.funding_paid || 0.0) + fcost;
          }
          fp.funding_ts = t;
        }
      }
      // Accrue simple daily borrow cost on open short notional (assumption).
      for (var bk in positions) {
        if (!Object.prototype.hasOwnProperty.call(positions, bk)) { continue; }
        var bp = positions[bk];
        if (bp.side !== 'short') { continue; }
        var bsec = t - bp.borrow_ts;
        if (bsec > 0) {
          var bcost = bp.notional * borrowRate * bsec / 86400.0;
          cash -= bcost;
          bp.borrow_paid += bcost;
          bp.borrow_ts = t;
        }
      }
      for (ki = 0; ki < keys.length; ki++) {
        var key2 = keys[ki];
        var pr = prep[key2];
        var sl = slipFor(p, key2, pr.pair, slip);
        var idx = pr.index[t];
        if (idx === undefined) { continue; }
        var bars2 = pr.bars;
        var bar = bars2[idx];
        var sig = signals[key2];

        // 1) a signal from the previous candle fills at THIS candle's open.
        var pend = pending[key2];
        if (pend && !positions[key2]) {
          delete pending[key2];
          var pendSide = pend.side || 'long';
          var entryPS = bar.o * (pendSide === 'short' ? (1.0 - sl) : (1.0 + sl));
          var stopPend = stopFor(rp, entryPS, pend.atr, pendSide === 'short' ? 'short' : 'long');
          if (stopPend !== null) {
            var c = PC.calcTrade({
              equity: equityValue(), cash: cash, entry: entryPS, stop: stopPend,
              feeRate: fee, side: pendSide, leverage: leverage, leverageMax: leverageMax,
              riskMode: 'pct', riskValue: risk, exitSlippage: sl, exitFeeRate: fee,
              fundingRate: fundingRate, pair: pr.pair
            });
            if (!c.skip && c.qty > 0) {
              var qtyPS = c.qty;
              var entryFeePS = c.entry_fee;
              var marginPS = c.margin;
              cash -= marginPS + entryFeePS;
              positions[key2] = { side: pendSide, qty: qtyPS, entry_price: entryPS, entry_fee: entryFeePS, stop: stopPend,
                                  entry_time: t, entry_i: idx, bars: 0, entry_reason: pend.reason,
                                  target: tpR > 0 ? (pendSide === 'short' ? entryPS - tpR * (stopPend - entryPS) : entryPS + tpR * (entryPS - stopPend)) : null,
                                  margin: marginPS, notional: c.notional,
                                  leverage: c.leverage_used, leverage_set: c.leverage_set,
                                  effective_leverage_cap: c.effective_leverage_cap,
                                  liquidation_price: c.liquidation_price,
                                  maintenance_margin_rate: c.maintenance_margin_rate,
                                  bracket: c.bracket, bracket_capped: !!c.bracket_capped,
                                  funding_ts: t, funding_paid: 0.0,
                                  borrow_ts: t, borrow_paid: 0.0, tp_pending: false,
                                  best_price: entryPS, stop_dist: Math.abs(entryPS - stopPend),
                                  break_even_armed: false, calculator: c };
            }
          }
        }
        lastClose[key2] = bar.c;
        totalSlots++;

        var pos = positions[key2];
        if (pos) {
          heldSlots++;
          var stop = pos.stop;
          var target = pos.target;
          var posSide = pos.side || 'long';
          var exitPrice = null, kind = null, reason = null;
          if (posSide === 'short') {
            var liqS = pos.liquidation_price;
            if (pos.tp_pending) {
              exitPrice = bar.o * (1.0 + sl); kind = 'take_profit';
              reason = 'Take profit reached: the candle low touched the target ' + fmtPrice(target) +
                ' = entry - ' + tpR + ' x stop distance. Bought back at the next candle open ' + fmtPrice(bar.o) +
                ' plus ' + (sl * 100) + '% slippage.';
            } else if (liqS !== null && liqS !== undefined && bar.o >= liqS) {
              exitPrice = bar.o * (1.0 + sl); kind = 'liquidation';
              reason = 'Liquidated at the open: the candle opened at ' + fmtPrice(bar.o) +
                ', above the liquidation price ' + fmtPrice(liqS) + '. Bought back at ' + fmtPrice(exitPrice) +
                ' (' + (sl * 100) + '% slippage). Margin lost.';
            } else if (bar.o >= stop) {
              exitPrice = bar.o * (1.0 + sl); kind = 'stop_gap';
              reason = 'Hard stop hit at the open: the candle opened at ' + fmtPrice(bar.o) + ', above the stop ' +
                fmtPrice(stop) + '. Bought back at ' + fmtPrice(exitPrice) + ' (' + (sl * 100) + '% slippage).';
            } else if (bar.h >= stop) {
              exitPrice = stop * (1.0 + sl); kind = 'stop';
              reason = 'Hard stop hit: the price rose to the stop ' + fmtPrice(stop) + '. Bought back at ' +
                fmtPrice(exitPrice) + ' (' + (sl * 100) + '% slippage).';
            } else if (target !== null && target !== undefined && bar.l <= target) {
              pos.tp_pending = true;
            } else if (sig.exitBrokenShort[idx]) {
              exitPrice = bar.c * (1.0 + sl); kind = 'trend_break';
              reason = 'Trend broken: the candle closed at ' + fmtPrice(bar.c) + ', above the ' + exitMa +
                '-bar average ' + fmtPrice(sig.exitMa[idx]) + '. Bought back at ' + fmtPrice(exitPrice) + ' (close plus ' + (sl * 100) + '% slippage).';
            }
          } else if (isVolume && pos.exit_pending) {
            exitPrice = bar.o * (1.0 - sl); kind = 'volume_exit';
            reason = 'Volume exit: the prior daily candle closed below the ' + exitMa +
              '-bar average. Sold at the next candle open ' + fmtPrice(bar.o) + ' minus ' + (sl * 100) + '% slippage.';
          } else if (pos.tp_pending) {
            exitPrice = bar.o * (1.0 - sl); kind = 'take_profit';
            reason = 'Take profit reached: the candle high touched the target ' + fmtPrice(target) +
              ' = entry + ' + tpR + ' x stop distance. Sold at the next candle open ' + fmtPrice(bar.o) +
              ' minus ' + (sl * 100) + '% slippage.';
          } else if (pos.liquidation_price !== null && pos.liquidation_price !== undefined && bar.o <= pos.liquidation_price) {
            exitPrice = bar.o * (1.0 - sl); kind = 'liquidation';
            reason = 'Liquidated at the open: the candle opened at ' + fmtPrice(bar.o) +
              ', below the liquidation price ' + fmtPrice(pos.liquidation_price) + '. Sold at ' + fmtPrice(exitPrice) +
              ' (' + (sl * 100) + '% slippage). Margin lost.';
          } else if (bar.o <= stop) {
            exitPrice = bar.o * (1.0 - sl); kind = 'stop_gap';
            reason = 'Hard stop hit at the open: the candle opened at ' + fmtPrice(bar.o) + ', below the stop ' +
              fmtPrice(stop) + '. Sold at ' + fmtPrice(exitPrice) + ' (' + (sl * 100) + '% slippage).';
          } else if (bar.l <= stop) {
            exitPrice = stop * (1.0 - sl); kind = 'stop';
            reason = 'Hard stop hit: the price fell to the stop ' + fmtPrice(stop) + '. Sold at ' +
              fmtPrice(exitPrice) + ' (' + (sl * 100) + '% slippage).';
          } else if (target !== null && target !== undefined && bar.h >= target) {
            // Reached the target on this candle: exit at the NEXT open.
            pos.tp_pending = true;
          } else if (sig.exitBroken[idx]) {
            if (isVolume) {
              pos.exit_pending = true;
            } else {
              exitPrice = bar.c * (1.0 - sl); kind = 'trend_break';
              reason = 'Trend broken: the candle closed at ' + fmtPrice(bar.c) + ', below the ' + exitMa +
                '-bar average ' + fmtPrice(sig.exitMa[idx]) + '. Sold at ' + fmtPrice(exitPrice) + ' (close minus ' + (sl * 100) + '% slippage).';
            }
          }
          if (exitPrice !== null) {
            var feeOutC = pos.qty * exitPrice * fee;
            var grossC = posSide === 'short' ? pos.qty * (pos.entry_price - exitPrice) : pos.qty * (exitPrice - pos.entry_price);
            var returnedC = pos.margin + grossC - feeOutC;
            if (kind === 'liquidation') { returnedC = Math.max(0.0, returnedC); }
            cash += returnedC;
            var costC = pos.qty * pos.entry_price;
            var closePnl = (returnedC - pos.margin) - pos.entry_fee - (pos.funding_paid || 0.0) - (pos.borrow_paid || 0.0);
            trades.push({
              symbol: key2, label: pr.label, side: posSide, entry_t: pos.entry_time, exit_t: t,
              entry_i: pos.entry_i, exit_i: idx, entry_price: pos.entry_price, exit_price: exitPrice,
              qty: pos.qty, pnl: closePnl, pnl_pct: closePnl / costC * 100.0,
              fees: pos.entry_fee + feeOutC, borrow: pos.borrow_paid || 0.0, funding: pos.funding_paid || 0.0,
              margin: pos.margin, notional: pos.notional, leverage: pos.leverage,
              effective_leverage_cap: pos.effective_leverage_cap, liquidation_price: pos.liquidation_price,
              maintenance_margin_rate: pos.maintenance_margin_rate, bracket_capped: pos.bracket_capped,
              calculator: pos.calculator,
              exit_kind: kind, bars: pos.bars, stop: stop, target: pos.target === undefined ? null : pos.target,
              entry_reason: pos.entry_reason, exit_reason: reason
            });
            delete positions[key2];
            pos = null;
          } else {
            if (beAfterR > 0 && pos) {
              var sideNow = pos.side || 'long';
              var bestNow = sideNow === 'short' ? Math.min(pos.best_price, bar.l) : Math.max(pos.best_price, bar.h);
              var favNow = sideNow === 'short' ? (pos.entry_price - bestNow) : (bestNow - pos.entry_price);
              pos.best_price = bestNow;
              if (!pos.break_even_armed && favNow >= beAfterR * pos.stop_dist) {
                var bePrice = sideNow === 'short' ? pos.entry_price * (1.0 - 2.0 * fee) : pos.entry_price * (1.0 + 2.0 * fee);
                pos.stop = sideNow === 'short' ? Math.min(pos.stop, bePrice) : Math.max(pos.stop, bePrice);
                pos.break_even_armed = true;
              }
            }
            pos.bars++;
          }
        }

        var entryNeed = isVolume ? Math.max(p.breakout + 1, p.volume_lookback, exitMa, p.atr_period + 1)
                                 : Math.max(p.entry_ma + p.slope_lb, p.breakout + 1);
        if (!pos && !pending[key2] && idx >= entryNeed - 1) {
          var volOk = isVolume ? true : (!p.volume_gate || volumeSignalOk(bars2, idx, p.volume_lookback, p.volume_factor, p.volume_direction));
          var entrySide = null;
          if (isVolume) {
            if (sig.entryOk[idx]) { entrySide = 'long'; }
          } else if (allowShorts) {
            if (sig.entryOk[idx]) { entrySide = 'long'; }
            else if (sig.shortOk[idx]) { entrySide = 'short'; }
          } else if (sig.entryOk[idx]) {
            entrySide = 'long';
          }
          if (entrySide && volOk && idx + 1 < bars2.length) {
            signalsRaw++;
            var confOk = true;
            if (confTfs.length) {
              for (var cf = 0; cf < confTfs.length; cf++) {
                var cfTf = confTfs[cf];
                var cfFlags = entrySide === 'short' ? sig.confirmShort[cfTf] : sig.confirmLong[cfTf];
                if (!cfFlags || !cfFlags[idx]) {
                  confOk = false;
                  blockedByTf[cfTf] = (blockedByTf[cfTf] || 0) + 1;
                }
              }
            }
            if (!confOk) {
              signalsBlocked++;
            } else {
              signalsConfirmed++;
              // Signal on this closed candle; the entry fills at the next
              // candle's open (with slippage), never at this close.
              var entryReason;
            if (isVolume) {
              entryReason = 'Volume breakout: daily close ' + fmtPrice(bar.c) + ' is above the prior ' +
                rp.breakout + '-bar high ' + fmtPrice(sig.priorHigh[idx]) + '; volume above ' +
                rp.volume_factor + ' x its ' + rp.volume_lookback + '-bar average. BUY signal.';
            } else if (entrySide === 'short') {
              if (rp.entry_type === 'cross') {
                entryReason = 'Trend down: close ' + fmtPrice(bar.c) + ' crossed below the ' + rp.ma_period +
                  '-bar average ' + fmtPrice(sig.entryMa[idx]) + '; ' + rp.ma_period +
                  '-bar average is falling. SHORT signal.';
              } else {
                entryReason = 'Trend down: close ' + fmtPrice(bar.c) + ' is below the ' + rp.ma_period +
                  '-bar average ' + fmtPrice(sig.entryMa[idx]) + '; fresh ' + rp.breakout +
                  '-bar lower low (fell below the ' + fmtPrice(sig.priorLow[idx]) + ' low of the last ' + rp.breakout +
                  ' candles); ' + rp.ma_period + '-bar average is falling. SHORT signal.';
              }
            } else if (rp.entry_type === 'cross') {
              entryReason = 'Trend up: close ' + fmtPrice(bar.c) + ' crossed above the ' + rp.ma_period +
                '-bar average ' + fmtPrice(sig.entryMa[idx]) + '; ' + rp.ma_period +
                '-bar average is rising. BUY signal.';
            } else {
              entryReason = 'Trend up: close ' + fmtPrice(bar.c) + ' is above the ' + rp.ma_period +
                '-bar average ' + fmtPrice(sig.entryMa[idx]) + '; fresh ' + rp.breakout +
                '-bar higher high (beat the ' + fmtPrice(sig.priorHigh[idx]) + ' high of the last ' + rp.breakout +
                ' candles); ' + rp.ma_period + '-bar average is rising. BUY signal.';
            }
            if (confTfs.length) {
              entryReason += ' Confirmed by closed ' + confTfs.join(' and ') + ' trend: close on the same side of the ' +
                rp.ma_period + '-bar average and that average moving the same way.';
            }
              pending[key2] = { atr: sig.atr[idx], reason: entryReason, signal_t: t, side: entrySide };
            }
          }
        }
      }
      var eq = equityValue();
      if (eq > peak) { peak = eq; }
      var dd = (peak - eq) / peak * 100.0;
      if (dd > maxDd) { maxDd = dd; }
      curve.push([t, eq]);
    }

    var openList = Object.keys(positions);
    for (ki = 0; ki < openList.length; ki++) {
      var ok2 = openList[ki];
      var pos2 = positions[ok2];
      delete positions[ok2];
      var side2 = pos2.side || 'long';
      var sl = slipFor(p, ok2, prep[ok2].pair, slip);
      var exitP = side2 === 'short' ? lastClose[ok2] * (1.0 + sl) : lastClose[ok2] * (1.0 - sl);
      var feeOut2 = pos2.qty * exitP * fee;
      var gross2 = side2 === 'short' ? pos2.qty * (pos2.entry_price - exitP) : pos2.qty * (exitP - pos2.entry_price);
      var returned2 = pos2.margin + gross2 - feeOut2;
      cash += returned2;
      var cost2 = pos2.qty * pos2.entry_price;
      var pnl2 = (returned2 - pos2.margin) - pos2.entry_fee - (pos2.funding_paid || 0.0) - (pos2.borrow_paid || 0.0);
      trades.push({
        symbol: ok2, label: prep[ok2].label, side: side2, entry_t: pos2.entry_time,
        exit_t: curve.length ? curve[curve.length - 1][0] : pos2.entry_time,
        entry_i: pos2.entry_i, exit_i: prep[ok2].bars.length - 1,
        entry_price: pos2.entry_price, exit_price: exitP, qty: pos2.qty,
        pnl: pnl2, pnl_pct: pnl2 / cost2 * 100.0, fees: pos2.entry_fee + feeOut2,
        borrow: pos2.borrow_paid || 0.0, funding: pos2.funding_paid || 0.0,
        margin: pos2.margin, notional: pos2.notional, leverage: pos2.leverage,
        effective_leverage_cap: pos2.effective_leverage_cap, liquidation_price: pos2.liquidation_price,
        maintenance_margin_rate: pos2.maintenance_margin_rate, bracket_capped: pos2.bracket_capped,
        calculator: pos2.calculator,
        exit_kind: 'end_of_data', bars: pos2.bars, stop: pos2.stop, target: pos2.target === undefined ? null : pos2.target,
        entry_reason: pos2.entry_reason,
        exit_reason: side2 === 'short'
          ? 'Still open at the end of the test: closed at the last price ' + fmtPrice(exitP) +
            ' (plus ' + (sl * 100) + '% slippage).'
          : 'Still open at the end of the test: closed at the last price ' + fmtPrice(exitP) +
            ' (minus ' + (sl * 100) + '% slippage).'
      });
    }
    if (curve.length) { curve[curve.length - 1] = [curve[curve.length - 1][0], cash]; }

    var wins = [], grossProfit = 0, grossLoss = 0;
    for (i = 0; i < trades.length; i++) {
      if (trades[i].pnl > 0) { wins.push(trades[i]); grossProfit += trades[i].pnl; }
      else { grossLoss += -trades[i].pnl; }
    }
    var years = Math.max((endTs - startTs) / (365.25 * 86400), 1e-9);
    var equityEnd = cash;
    var ranked = trades.slice().sort(function (a, b) { return a.pnl - b.pnl; });
    function brief(x) {
      return { symbol: x.symbol, label: x.label, entry_t: x.entry_t, exit_t: x.exit_t,
               entry_price: x.entry_price, exit_price: x.exit_price, pnl: x.pnl, pnl_pct: x.pnl_pct,
               exit_kind: x.exit_kind };
    }
    // Same as bt_engine.py: look at the 3 best and the 3 worst trades, then keep
    // only the winners (or only the losers).
    var biggestWins = [], biggestLosses = [], r;
    for (r = ranked.length - 1; r >= Math.max(0, ranked.length - 3); r--) {
      if (ranked[r] && ranked[r].pnl > 0) { biggestWins.push(brief(ranked[r])); }
    }
    for (r = 0; r < Math.min(3, ranked.length); r++) {
      if (ranked[r] && ranked[r].pnl <= 0) { biggestLosses.push(brief(ranked[r])); }
    }
    var feesTotal = 0, borrowTotal = 0, fundingTotal = 0;
    for (i = 0; i < trades.length; i++) { feesTotal += trades[i].fees; borrowTotal += (trades[i].borrow || 0.0); fundingTotal += (trades[i].funding || 0.0); }
    var exitKinds = {};
    for (i = 0; i < trades.length; i++) { exitKinds[trades[i].exit_kind] = (exitKinds[trades[i].exit_kind] || 0) + 1; }

    var bh = {}, bhSum = 0;
    for (ki = 0; ki < keys.length; ki++) {
      var kk = keys[ki];
      var sl = slipFor(p, kk, prep[kk].pair, slip);
      var inRange = prep[kk].bars.filter(function (b) { return b.t >= startTs && b.t <= endTs; });
      if (inRange.length) {
        var buy = inRange[0].o * (1.0 + sl) * (1.0 + fee);
        var sell = inRange[inRange.length - 1].c * (1.0 - sl) * (1.0 - fee);
        bh[kk] = (sell / buy - 1.0) * 100.0;
        bhSum += bh[kk];
      }
    }
    var bhFixed = {}, bhSym = {}, bhCount = Object.keys(bh).length;
    for (ki = 0; ki < keys.length; ki++) {
      if (bh[keys[ki]] !== undefined) { bhFixed[keys[ki]] = bh[keys[ki]]; bhSym[keys[ki]] = bh[keys[ki]]; }
    }
    bhFixed.avg = bhCount ? bhSum / bhCount : null;

    var stats = {
      trades: trades.length, wins: wins.length, losses: trades.length - wins.length,
      win_rate_pct: trades.length ? (wins.length / trades.length * 100.0) : null,
      total_return_pct: (equityEnd / startBalance - 1.0) * 100.0,
      final_equity: equityEnd,
      cagr_pct: (Math.pow(equityEnd / startBalance, 1.0 / years) - 1.0) * 100.0,
      max_drawdown_pct: maxDd,
      fees_paid: feesTotal,
      borrow_paid: borrowTotal,
      funding_paid: fundingTotal,
      signals_raw: signalsRaw, signals_blocked: signalsBlocked,
      signals_confirmed: signalsConfirmed, signals_blocked_by_tf: blockedByTf,
      profit_factor: grossLoss > 0 ? grossProfit / grossLoss : null,
      exposure_pct: totalSlots ? (heldSlots / totalSlots * 100.0) : 0.0,
      exit_kinds: exitKinds,
      biggest_wins: biggestWins, biggest_losses: biggestLosses,
      start_ts: startTs, end_ts: endTs,
      bars_in_range: tsList.length,
      first_bar_t: tsList.length ? tsList[0] : null,
      last_bar_t: tsList.length ? tsList[tsList.length - 1] : null,
      buy_hold_pct: bhFixed.avg, buy_hold_by_symbol: bhSym
    };
    addTradeExtra(stats, trades);

    var ma = {};
    for (ki = 0; ki < keys.length; ki++) {
      var mk = keys[ki];
      ma[mk] = { fast: smaList(prep[mk].closes, p.entry_ma), slow: smaList(prep[mk].closes, exitMa) };
    }
    return { engine_version: ENGINE_VERSION, params: p, trades: trades, stats: stats, curve: curve, ma: ma };
  }

  // =========================================================================
  // Forex opening range breakout (ORB) rule (keep in step with bt_engine.py)
  // =========================================================================
  var ORB_DAY_START_UTC = 22 * 3600;
  var ORB_DAY_SECONDS = 86400;
  var ORB_BAR_SECONDS = 900;
  var ORB_PIP_SIZE = { 'EURUSD': 0.0001, 'EUR/USD': 0.0001, 'GBPUSD': 0.0001, 'GBP/USD': 0.0001, 'USDJPY': 0.01, 'USD/JPY': 0.01 };
  var ORB_SPREAD_PIPS = { 'EURUSD': 0.8, 'EUR/USD': 0.8, 'GBPUSD': 1.2, 'GBP/USD': 1.2, 'USDJPY': 1.0, 'USD/JPY': 1.0 };
  var ORB_SKIP_REASONS = ['missing_band', 'no_atr', 'no_session_bars', 'missing_open', 'open_gap',
    'ambiguous_first_candle', 'band_too_wide', 'no_breakout', 'no_next_candle', 'invalid_stop', 'no_size'];
  var ORB_DEFAULT_PARAMS = {
    strategy: 'orb', band_candle_minutes: 60, band_candles: 2,
    stop_mode: 'band', stop_atr: 1.5, atr_period: 14,
    exit_mode: 'day_close', max_band_atr: 6.0,
    risk_pct: 0.01, slippage: 0.0005, starting_balance: 10000.0,
    leverage: 1.0, leverage_max: 1.0, fee: 0.0
  };
  var ORB_LIMITS = {
    band_candle_minutes: [15, 240], band_candles: [2, 2], stop_atr: [0.1, 10.0],
    atr_period: [2, 100], max_band_atr: [0.5, 50.0], risk_pct: [0.0001, MAX_RISK_PCT],
    slippage: [0.0, 0.05], starting_balance: [10.0, 10000000.0],
    leverage: [1.0, 5.0], leverage_max: [1.0, 5.0]
  };
  var ORB_BAND_CHOICES = [15, 60, 240];
  var ORB_STOP_MODES = ['band', 'atr'];
  var ORB_EXIT_MODES = ['day_close', 'target_1.5', 'target_2', 'target_3'];
  var ORB_TARGET_MULT = { 'target_1.5': 1.5, 'target_2': 2.0, 'target_3': 3.0 };

  function normaliseOrbParams(params) {
    var p = {}, k;
    for (k in ORB_DEFAULT_PARAMS) { p[k] = ORB_DEFAULT_PARAMS[k]; }
    if (params) {
      for (k in params) {
        if (Object.prototype.hasOwnProperty.call(params, k) && params[k] !== null && params[k] !== undefined) { p[k] = params[k]; }
      }
    }
    var out = { strategy: 'orb' };
    for (k in ORB_LIMITS) {
      var v = Number(p[k]);
      if (!isFinite(v)) { throw new Error(k + ' must be a number'); }
      if (k === 'band_candle_minutes' || k === 'band_candles' || k === 'atr_period') { v = Math.round(v); }
      v = Math.min(Math.max(v, ORB_LIMITS[k][0]), ORB_LIMITS[k][1]);
      out[k] = v;
    }
    if (ORB_BAND_CHOICES.indexOf(out.band_candle_minutes) < 0) { throw new Error('band_candle_minutes must be 15, 60 or 240'); }
    if (out.band_candles !== 2) { throw new Error('band_candles is fixed at 2'); }
    out.stop_mode = String(p.stop_mode || 'band');
    if (ORB_STOP_MODES.indexOf(out.stop_mode) < 0) { throw new Error("stop_mode must be 'band' or 'atr'"); }
    out.exit_mode = String(p.exit_mode || 'day_close');
    if (ORB_EXIT_MODES.indexOf(out.exit_mode) < 0) { throw new Error('exit_mode must be day_close, target_1.5, target_2 or target_3'); }
    out.risk_pct = Math.min(out.risk_pct, MAX_RISK_PCT);
    out.leverage_max = Math.max(out.leverage_max, out.leverage);
    out.fee = 0.0;
    return out;
  }

  function orbWeekday(dayStart) {
    var wd = (Math.floor(dayStart / ORB_DAY_SECONDS) + 3) % 7;
    return wd < 0 ? wd + 7 : wd;
  }

  function orbAtrList(bars, period) {
    var n = bars.length, out = new Array(n), trs = new Array(n), i, k;
    for (i = 0; i < n; i++) { out[i] = null; trs[i] = 0.0; }
    for (i = 1; i < n; i++) {
      var h = bars[i].h, l = bars[i].l, pc = bars[i - 1].c;
      trs[i] = Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc));
    }
    for (i = period; i < n; i++) {
      var s = 0.0;
      for (k = i - period + 1; k <= i; k++) { s += trs[k]; }
      out[i] = s / period;
    }
    return out;
  }

  function floorQty8(x) { return Math.floor(x * 1e8) / 1e8; }

  function lowerBound(arr, value) {
    var lo = 0, hi = arr.length;
    while (lo < hi) {
      var mid = (lo + hi) >> 1;
      if (arr[mid] < value) { lo = mid + 1; } else { hi = mid; }
    }
    return lo;
  }

  function orbPairResult(pairLabel, key, equity, startBalance, maxDd, trades, skips, daysConsidered, curve, totalSessionBars) {
    var wins = [], losses = [], gp = 0, gl = 0, exitKinds = {}, heldBars = 0, i;
    for (i = 0; i < trades.length; i++) {
      var t = trades[i];
      if (t.pnl > 0) { wins.push(t); gp += t.pnl; } else { losses.push(t); gl += -t.pnl; }
      exitKinds[t.exit_kind] = (exitKinds[t.exit_kind] || 0) + 1;
      heldBars += t.bars + 1;
    }
    var skipTotal = 0;
    for (var sk in skips) { if (Object.prototype.hasOwnProperty.call(skips, sk)) { skipTotal += skips[sk]; } }
    var out = {
      pair: pairLabel, key: key,
      trades: trades.length, wins: wins.length, losses: losses.length,
      win_rate_pct: trades.length ? (wins.length / trades.length * 100.0) : null,
      avg_win: wins.length ? gp / wins.length : 0.0,
      avg_loss: losses.length ? gl / losses.length : 0.0,
      return_pct: (equity / startBalance - 1.0) * 100.0,
      total_return_pct: (equity / startBalance - 1.0) * 100.0,
      final_equity: equity, max_drawdown_pct: maxDd,
      fees_paid: 0.0, funding_paid: 0.0,
      profit_factor: gl > 0 ? gp / gl : null,
      exposure_pct: totalSessionBars ? heldBars / totalSessionBars * 100.0 : 0.0,
      exit_kinds: exitKinds, skips: skips,
      days_considered: daysConsidered, skipped_total: skipTotal,
      trade_log: trades.slice(),
      equity_curve: curve.map(function (pt) { return { t: pt[0], e: pt[1] }; }),
      trades_list: trades.slice()
    };
    return addTradeExtra(out, trades);
  }

  function orbSimulatePair(series, p, startTs, endTs, slip, spreadMult) {
    var key = series.key, label = series.label || key, pairLabel = series.pair || label;
    var bars = series.bars.slice().sort(function (a, b) { return a.t - b.t; });
    var startBalance = p.starting_balance, equity = startBalance, peak = equity, maxDd = 0.0;
    var trades = [], skips = {}, curve = [], daysConsidered = 0, totalSessionBars = 0, i, tt, r;
    for (i = 0; i < ORB_SKIP_REASONS.length; i++) { skips[ORB_SKIP_REASONS[i]] = 0; }
    if (!bars.length) { return orbPairResult(pairLabel, key, equity, startBalance, maxDd, trades, skips, 0, curve, 0); }
    var spreadPips = series.spread_pips;
    if (spreadPips === undefined || spreadPips === null) {
      spreadPips = bars[0].spread_pips !== undefined ? bars[0].spread_pips : (ORB_SPREAD_PIPS[key] !== undefined ? ORB_SPREAD_PIPS[key] : 1.0);
    }
    spreadPips = Number(spreadPips);
    var spreadPrice = spreadPips * spreadMult * (ORB_PIP_SIZE[key] !== undefined ? ORB_PIP_SIZE[key] : 0.0001);
    var tsList = new Array(bars.length), byT = {};
    for (i = 0; i < bars.length; i++) { tsList[i] = bars[i].t; byT[bars[i].t] = { i: i, b: bars[i] }; }
    var atrList = orbAtrList(bars, p.atr_period);
    var bandBars = Math.floor(p.band_candle_minutes * 60 / ORB_BAR_SECONDS) * p.band_candles;
    var atrPeriod = p.atr_period, stopAtr = p.stop_atr, maxBandAtr = p.max_band_atr;
    var stopMode = p.stop_mode, exitMode = p.exit_mode, targetMult = ORB_TARGET_MULT[exitMode];
    var risk = p.risk_pct, levSet = p.leverage, levMax = p.leverage_max;
    var firstT = tsList[0], lastT = tsList[tsList.length - 1];
    var lower = Math.max(startTs, firstT);
    var d = Math.floor((lower - ORB_DAY_START_UTC + ORB_DAY_SECONDS - 1) / ORB_DAY_SECONDS) * ORB_DAY_SECONDS + ORB_DAY_START_UTC;
    while (d < endTs && d <= lastT) {
      var wd = orbWeekday(d);
      if ([6, 0, 1, 2, 3].indexOf(wd) < 0) { d += ORB_DAY_SECONDS; continue; }
      daysConsidered++;
      var skip = null;
      var bandLo = d - bandBars * ORB_BAR_SECONDS;
      var bandBarsList = [];
      var complete = true;
      for (tt = bandLo; tt < d; tt += ORB_BAR_SECONDS) {
        var item0 = byT[tt];
        if (!item0) { complete = false; break; }
        bandBarsList.push(item0.b);
      }
      if (!complete) { skip = 'missing_band'; }
      var atr = null, j = -1;
      if (skip === null) {
        j = lowerBound(tsList, d) - 1;
        atr = (j >= 0 && j < atrList.length) ? atrList[j] : null;
        if (atr === null || atr <= 0) { skip = 'no_atr'; }
      }
      var session = [];
      var limit = Math.min(d + ORB_DAY_SECONDS, endTs + 1);
      for (tt = d; tt < limit; tt += ORB_BAR_SECONDS) {
        var item1 = byT[tt];
        if (item1) { session.push(item1.b); }
      }
      var bandHigh = null, bandLow = null;
      if (skip === null) {
        if (!session.length) { skip = 'no_session_bars'; }
        else if (session[0].t !== d) { skip = 'missing_open'; }
      }
      if (skip === null) {
        bandHigh = -Infinity; bandLow = Infinity;
        for (i = 0; i < bandBarsList.length; i++) {
          if (bandBarsList[i].h > bandHigh) { bandHigh = bandBarsList[i].h; }
          if (bandBarsList[i].l < bandLow) { bandLow = bandBarsList[i].l; }
        }
        var firstBar = session[0];
        if (firstBar.o > bandHigh || firstBar.o < bandLow) { skip = 'open_gap'; }
        else if (firstBar.h > bandHigh && firstBar.l < bandLow) { skip = 'ambiguous_first_candle'; }
        else if ((bandHigh - bandLow) / atr > maxBandAtr) { skip = 'band_too_wide'; }
      }
      var side = null, signalI = null, bi;
      if (skip === null) {
        totalSessionBars += session.length;
        for (bi = 0; bi < session.length; bi++) {
          if (session[bi].c > bandHigh) { side = 'long'; signalI = bi; break; }
          if (session[bi].c < bandLow) { side = 'short'; signalI = bi; break; }
        }
        if (side === null) { skip = 'no_breakout'; }
      }
      var sigBar, sigClose, entryBar = null, entryIdx, entryPrice, stopBid, lossUnit, targetBid;
      if (skip === null) {
        sigBar = session[signalI]; sigClose = sigBar.c;
        if (signalI + 1 >= session.length) { skip = 'no_next_candle'; }
        else {
          entryBar = session[signalI + 1];
          var entryOpen = entryBar.o;
          entryIdx = byT[entryBar.t].i;
          if (side === 'long') {
            entryPrice = (entryOpen + spreadPrice) * (1.0 + slip);
            stopBid = stopMode === 'band' ? bandLow : entryPrice - stopAtr * atr;
            if (stopBid <= 0 || stopBid >= entryPrice) { skip = 'invalid_stop'; }
            else {
              lossUnit = entryPrice - stopBid * (1.0 - slip);
              targetBid = (targetMult === undefined || targetMult === null) ? null :
                (entryPrice + targetMult * lossUnit) / (1.0 - slip);
            }
          } else {
            entryPrice = entryOpen * (1.0 - slip);
            stopBid = stopMode === 'band' ? bandHigh : entryPrice + stopAtr * atr;
            if (stopBid <= entryPrice) { skip = 'invalid_stop'; }
            else {
              lossUnit = (stopBid + spreadPrice) * (1.0 + slip) - entryPrice;
              targetBid = (targetMult === undefined || targetMult === null) ? null :
                ((entryPrice - targetMult * lossUnit) / (1.0 + slip)) - spreadPrice;
            }
          }
        }
      }
      if (skip !== null) {
        skips[skip]++;
        curve.push([Math.min(d + ORB_DAY_SECONDS - ORB_BAR_SECONDS, endTs), equity]);
        d += ORB_DAY_SECONDS;
        continue;
      }
      var planned = equity * risk, qty = 0.0;
      if (lossUnit > 0 && planned > 0) {
        var levUsed = Math.min(levSet, levMax);
        var stopDist = Math.abs(entryPrice - stopBid);
        if (levUsed > 1.0 && stopDist > 0) {
          var allowed = Math.min(entryPrice / (1.6 * stopDist), 0.6 * entryPrice / stopDist);
          if (allowed < levUsed) { levUsed = Math.max(1.0, Math.floor(allowed * 100.0) / 100.0); }
        }
        var qtyRisk = planned / lossUnit;
        var qtyCap = floorQty8((equity * levUsed) / entryPrice);
        qty = floorQty8(Math.min(qtyRisk, qtyCap));
      }
      if (qty <= 0) {
        skips.no_size++;
        curve.push([Math.min(d + ORB_DAY_SECONDS - ORB_BAR_SECONDS, endTs), equity]);
        d += ORB_DAY_SECONDS;
        continue;
      }
      var exitPrice = null, exitKind = null, exitBar = session[session.length - 1];
      for (bi = signalI + 1; bi < session.length; bi++) {
        var b = session[bi];
        if (side === 'long') {
          if (b.o <= stopBid) { exitPrice = b.o * (1.0 - slip); exitKind = 'stop_gap'; exitBar = b; break; }
          if (b.l <= stopBid) { exitPrice = stopBid * (1.0 - slip); exitKind = 'stop'; exitBar = b; break; }
          if (targetBid !== null && b.h >= targetBid) { exitPrice = targetBid * (1.0 - slip); exitKind = 'target'; exitBar = b; break; }
        } else {
          if (b.o >= stopBid) { exitPrice = (b.o + spreadPrice) * (1.0 + slip); exitKind = 'stop_gap'; exitBar = b; break; }
          if (b.h >= stopBid) { exitPrice = (stopBid + spreadPrice) * (1.0 + slip); exitKind = 'stop'; exitBar = b; break; }
          if (targetBid !== null && b.l <= targetBid) { exitPrice = (targetBid + spreadPrice) * (1.0 + slip); exitKind = 'target'; exitBar = b; break; }
        }
      }
      if (exitPrice === null) {
        exitBar = session[session.length - 1]; exitKind = 'day_close';
        if (side === 'long') { exitPrice = exitBar.c * (1.0 - slip); }
        else { exitPrice = (exitBar.c + spreadPrice) * (1.0 + slip); }
      }
      var pnl, entryReason, exitReason;
      if (side === 'long') {
        pnl = qty * (exitPrice - entryPrice);
        entryReason = 'First 15m close above the band high: ' + fmtPrice(sigClose) + ' > ' + fmtPrice(bandHigh) +
          ' after the 22:00 UTC open; bought at the next candle open ' + fmtPrice(entryBar.o) + ' + ' + spreadPips +
          ' pip spread + ' + (slip * 100) + '% slippage = ask ' + fmtPrice(entryPrice) + '.';
        exitReason = 'Long closed (' + exitKind + ') at ' + fmtPrice(exitPrice) + ': bid exit with ' + (slip * 100) +
          '% slippage; stop at ' + fmtPrice(stopBid) + '.';
      } else {
        pnl = qty * (entryPrice - exitPrice);
        entryReason = 'First 15m close below the band low: ' + fmtPrice(sigClose) + ' < ' + fmtPrice(bandLow) +
          ' after the 22:00 UTC open; sold at the next candle open ' + fmtPrice(entryBar.o) + ' minus ' + (slip * 100) +
          '% slippage = bid ' + fmtPrice(entryPrice) + '.';
        exitReason = 'Short closed (' + exitKind + ') at ' + fmtPrice(exitPrice) + ': ask exit (bid + ' + spreadPips +
          ' pip spread, + ' + (slip * 100) + '% slippage); stop at ' + fmtPrice(stopBid) + '.';
      }
      equity += pnl;
      if (equity > peak) { peak = equity; }
      var dd = peak > 0 ? (peak - equity) / peak * 100.0 : 0.0;
      if (dd > maxDd) { maxDd = dd; }
      var exitIdx = byT[exitBar.t].i;
      trades.push({
        symbol: key, label: label, pair: pairLabel, side: side,
        entry_t: entryBar.t, exit_t: exitBar.t, entry_i: entryIdx, exit_i: exitIdx,
        entry_price: entryPrice, exit_price: exitPrice, qty: qty, pnl: pnl,
        pnl_pct: qty * entryPrice ? pnl / (qty * entryPrice) * 100.0 : 0.0,
        fees: 0.0, exit_kind: exitKind, bars: Math.max(0, exitIdx - entryIdx), stop: stopBid,
        target: targetBid, entry_reason: entryReason, exit_reason: exitReason,
        band_high: bandHigh, band_low: bandLow, band_atr: (bandHigh - bandLow) / atr,
        spread_pips: spreadPips, atr: atr, risk_amount: qty * lossUnit
      });
      curve.push([Math.min(d + ORB_DAY_SECONDS - ORB_BAR_SECONDS, endTs), equity]);
      d += ORB_DAY_SECONDS;
    }
    return orbPairResult(pairLabel, key, equity, startBalance, maxDd, trades, skips, daysConsidered, curve, totalSessionBars);
  }

  function simulateOrb(series, params, startTs, endTs, opts) {
    var p = normaliseOrbParams(params);
    if (!Array.isArray(series)) { series = [series]; }
    opts = opts || {};
    var slip = (opts.slippage === undefined || opts.slippage === null) ? p.slippage : Number(opts.slippage);
    var spreadMult = opts.spread_mult === undefined ? 1.0 : Number(opts.spread_mult);
    var perPair = {}, keys = [], allTrades = [], skipsTotal = {}, startingTotal = 0.0, finalTotal = 0.0, daysTotal = 0, i;
    for (i = 0; i < ORB_SKIP_REASONS.length; i++) { skipsTotal[ORB_SKIP_REASONS[i]] = 0; }
    for (i = 0; i < series.length; i++) {
      var s = series[i];
      var r = orbSimulatePair(s, p, startTs, endTs, slip, spreadMult);
      perPair[s.key] = r;
      keys.push(s.key);
      for (var ti = 0; ti < r.trade_log.length; ti++) { allTrades.push(r.trade_log[ti]); }
      startingTotal += p.starting_balance;
      finalTotal += r.final_equity;
      daysTotal += r.days_considered;
      for (var sk in r.skips) {
        if (Object.prototype.hasOwnProperty.call(r.skips, sk)) { skipsTotal[sk] = (skipsTotal[sk] || 0) + r.skips[sk]; }
      }
    }
    var wins = [], losses = [], gp = 0, gl = 0, exitKinds = {};
    for (i = 0; i < allTrades.length; i++) {
      var t = allTrades[i];
      if (t.pnl > 0) { wins.push(t); gp += t.pnl; } else { losses.push(t); gl += -t.pnl; }
      exitKinds[t.exit_kind] = (exitKinds[t.exit_kind] || 0) + 1;
    }
    var allTsSet = {}, allTs = [];
    for (i = 0; i < keys.length; i++) {
      var pts = perPair[keys[i]].equity_curve;
      for (var pi = 0; pi < pts.length; pi++) {
        if (!allTsSet[pts[pi].t]) { allTsSet[pts[pi].t] = 1; allTs.push(pts[pi].t); }
      }
    }
    allTs.sort(function (a, b) { return a - b; });
    var lastEq = {}, idxByPair = {}, combinedCurve = [];
    for (i = 0; i < keys.length; i++) { lastEq[keys[i]] = p.starting_balance; idxByPair[keys[i]] = 0; }
    for (var tsi = 0; tsi < allTs.length; tsi++) {
      var ts = allTs[tsi], sumEq = 0.0;
      for (i = 0; i < keys.length; i++) {
        var kk = keys[i], plist = perPair[kk].equity_curve;
        while (idxByPair[kk] < plist.length && plist[idxByPair[kk]].t <= ts) {
          lastEq[kk] = plist[idxByPair[kk]].e; idxByPair[kk]++;
        }
        sumEq += lastEq[kk];
      }
      combinedCurve.push([ts, sumEq]);
    }
    var bh = {}, barsInRange = 0, firstBarT = null, lastBarT = null;
    for (i = 0; i < series.length; i++) {
      var s2 = series[i], b2 = s2.bars.slice().sort(function (a, b) { return a.t - b.t; });
      var inRange = b2.filter(function (b) { return b.t >= startTs && b.t <= endTs; });
      barsInRange += inRange.length;
      if (inRange.length) {
        if (firstBarT === null || inRange[0].t < firstBarT) { firstBarT = inRange[0].t; }
        if (lastBarT === null || inRange[inRange.length - 1].t > lastBarT) { lastBarT = inRange[inRange.length - 1].t; }
        bh[s2.key] = (inRange[inRange.length - 1].c / inRange[0].c - 1.0) * 100.0;
      }
    }
    var bhVals = Object.keys(bh).map(function (k) { return bh[k]; });
    var bhAvg = bhVals.length ? bhVals.reduce(function (a, b) { return a + b; }, 0) / bhVals.length : null;
    bh.avg = bhAvg;
    var totalReturn = startingTotal ? (finalTotal / startingTotal - 1.0) * 100.0 : 0.0;
    var years = Math.max((endTs - startTs) / (365.25 * 86400.0), 1e-9);
    var maxDd = 0.0;
    for (i = 0; i < keys.length; i++) { if (perPair[keys[i]].max_drawdown_pct > maxDd) { maxDd = perPair[keys[i]].max_drawdown_pct; } }
    var byPairStats = {};
    for (i = 0; i < keys.length; i++) {
      var rp = perPair[keys[i]], cp = {};
      for (var qk in rp) {
        if (Object.prototype.hasOwnProperty.call(rp, qk) && qk !== 'trade_log' && qk !== 'equity_curve' && qk !== 'trades_list') { cp[qk] = rp[qk]; }
      }
      byPairStats[keys[i]] = cp;
    }
    var ranked = allTrades.slice().sort(function (a, b) { return a.pnl - b.pnl; });
    function brief(x) {
      return { symbol: x.symbol, label: x.label, entry_t: x.entry_t, exit_t: x.exit_t,
               entry_price: x.entry_price, exit_price: x.exit_price, pnl: x.pnl, pnl_pct: x.pnl_pct, exit_kind: x.exit_kind };
    }
    var biggestWins = [], biggestLosses = [];
    for (i = ranked.length - 1; i >= Math.max(0, ranked.length - 3); i--) { if (ranked[i] && ranked[i].pnl > 0) { biggestWins.push(brief(ranked[i])); } }
    for (i = 0; i < Math.min(3, ranked.length); i++) { if (ranked[i] && ranked[i].pnl <= 0) { biggestLosses.push(brief(ranked[i])); } }
    var exposure = 0.0;
    if (keys.length) { for (i = 0; i < keys.length; i++) { exposure += perPair[keys[i]].exposure_pct; } exposure /= keys.length; }
    var bhBySymbol = {};
    for (i = 0; i < keys.length; i++) { if (bh[keys[i]] !== undefined) { bhBySymbol[keys[i]] = bh[keys[i]]; } }
    var stats = {
      trades: allTrades.length, wins: wins.length, losses: losses.length,
      win_rate_pct: allTrades.length ? wins.length / allTrades.length * 100.0 : null,
      avg_win: wins.length ? gp / wins.length : 0.0, avg_loss: losses.length ? gl / losses.length : 0.0,
      total_return_pct: totalReturn, final_equity: finalTotal, starting_equity: startingTotal,
      cagr_pct: startingTotal > 0 ? (Math.pow(finalTotal / startingTotal, 1.0 / years) - 1.0) * 100.0 : 0.0,
      max_drawdown_pct: maxDd, fees_paid: 0.0,
      profit_factor: gl > 0 ? gp / gl : null, exposure_pct: exposure, exit_kinds: exitKinds,
      biggest_wins: biggestWins, biggest_losses: biggestLosses,
      start_ts: startTs, end_ts: endTs, bars_in_range: barsInRange,
      first_bar_t: firstBarT, last_bar_t: lastBarT,
      buy_hold_pct: bhAvg, buy_hold_by_symbol: bhBySymbol,
      skips: skipsTotal, skipped_total: Object.keys(skipsTotal).reduce(function (a, k) { return a + skipsTotal[k]; }, 0),
      days_considered: daysTotal, trades_per_year: years > 0 ? allTrades.length / years : null,
      by_pair: byPairStats,
      note: 'FX ask is modelled from the fixed spread estimate in the data (EUR/USD 0.8, GBP/USD 1.2, USD/JPY 1.0 pips), not real quote history. Cost = spread + 0.05% slippage per fill; no taker fee.'
    };
    addTradeExtra(stats, allTrades);
    var outParams = {};
    for (var pk in p) { outParams[pk] = p[pk]; }
    outParams.fee = 0.0;
    outParams.starting_balance = series.length > 1 ? startingTotal : p.starting_balance;
    outParams.per_pair_balance = p.starting_balance;
    outParams.slippage = slip;
    var ma = {};
    for (i = 0; i < series.length; i++) { ma[series[i].key] = { fast: null, slow: null }; }
    if (series.length === 1) {
      var only = perPair[series[0].key];
      var single = {};
      for (var ok in only) { if (Object.prototype.hasOwnProperty.call(only, ok)) { single[ok] = only[ok]; } }
      single.engine_version = ENGINE_VERSION; single.params = outParams; single.stats = stats;
      single.curve = combinedCurve; single.ma = ma; single.by_pair = {}; single.by_pair[series[0].key] = only;
      single.trades = allTrades; single.return_pct = stats.total_return_pct;
      delete single.trade_log; delete single.trades_list;
      return single;
    }
    return { engine_version: ENGINE_VERSION, params: outParams, trades: allTrades, stats: stats, curve: combinedCurve, ma: ma,
             by_pair: perPair, return_pct: stats.total_return_pct, max_drawdown_pct: stats.max_drawdown_pct, fees_paid: 0.0, funding_paid: 0.0 };
  }

  var BT = {
    ENGINE_VERSION: ENGINE_VERSION, MAX_RISK_PCT: MAX_RISK_PCT,
    ORB_DEFAULT_PARAMS: ORB_DEFAULT_PARAMS, normaliseOrbParams: normaliseOrbParams, simulateOrb: simulateOrb,
    ORB_DAY_START_UTC: ORB_DAY_START_UTC,
    DEFAULT_PARAMS: DEFAULT_PARAMS, normaliseParams: normaliseParams, ruleProfile: ruleProfile,
    decodeSeries: decodeSeries, simulate: simulate, evaluateEntry: evaluateEntry, evaluateExit: evaluateExit,
    tradeExtraStats: tradeExtraStats,
    stopFor: stopFor, atrAt: atrAt, smaAt: smaAt, minCandles: minCandles, _fmtPrice: fmtPrice,
    volumeCheck: volumeCheck, volumeSignalOk: volumeSignalOk,
    percocoSetups: percocoSetups, normalisePercocoParams: normalisePercocoParams
  };
  global.BT = BT;
  if (typeof module !== 'undefined' && module.exports) { module.exports = BT; }
})(typeof window !== 'undefined' ? window : globalThis);
