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

  // =========================================================================
  // Engine (keep in step with bt_engine.py and rules.py)
  // =========================================================================
  var ENGINE_VERSION = 1;
  var MAX_RISK_PCT = 0.01;

  var DEFAULT_PARAMS = {
    entry_ma: 100, breakout: 55, slope_lb: 5, exit_ma: 100,
    stop_mode: 'pct', stop_value: 0.05, atr_period: 14,
    risk_pct: 0.01, fee: 0.0040, slippage: 0.0005, starting_balance: 10000.0
  };
  var LIMITS = {
    entry_ma: [2, 400], exit_ma: [2, 400], breakout: [2, 400], slope_lb: [1, 60],
    stop_value: [0.0001, 50.0], atr_period: [2, 100], risk_pct: [0.0001, MAX_RISK_PCT],
    fee: [0.0, 0.05], slippage: [0.0, 0.05], starting_balance: [10.0, 10000000.0]
  };
  var INT_KEYS = { entry_ma: 1, exit_ma: 1, breakout: 1, slope_lb: 1, atr_period: 1 };

  function normaliseParams(params) {
    var p = {};
    var k;
    for (k in DEFAULT_PARAMS) { p[k] = DEFAULT_PARAMS[k]; }
    if (params) {
      for (k in params) {
        if (Object.prototype.hasOwnProperty.call(params, k) && params[k] !== null && params[k] !== undefined) {
          p[k] = params[k];
        }
      }
    }
    var out = {};
    for (k in LIMITS) {
      var v = Number(p[k]);
      if (!isFinite(v)) { throw new Error(k + ' must be a number'); }
      if (INT_KEYS[k]) { v = Math.round(v); }
      v = Math.min(Math.max(v, LIMITS[k][0]), LIMITS[k][1]);
      out[k] = v;
    }
    out.stop_mode = String(p.stop_mode || 'pct');
    if (out.stop_mode !== 'pct' && out.stop_mode !== 'atr') { throw new Error('stop_mode must be pct or atr'); }
    if (out.stop_mode === 'pct' && out.stop_value >= 1.0) { out.stop_value = 0.5; }
    out.risk_pct = Math.min(out.risk_pct, MAX_RISK_PCT);
    return out;
  }

  function ruleProfile(p) {
    var q = normaliseParams(p);
    return {
      ma_period: q.entry_ma, breakout: q.breakout, slope_lb: q.slope_lb, exit_ma: q.exit_ma,
      stop_mode: q.stop_mode, stop_value: q.stop_value, atr_period: q.atr_period, risk_pct: q.risk_pct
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

  function stopFor(p, entry, atrValue) {
    if (entry === null || entry === undefined || entry <= 0) { return null; }
    var stop;
    if (p.stop_mode === 'atr') {
      if (!atrValue || atrValue <= 0) { return null; }
      stop = entry - Number(p.stop_value) * atrValue;
    } else {
      stop = entry * (1.0 - Number(p.stop_value));
    }
    if (stop <= 0 || stop >= entry) { return null; }
    return stop;
  }

  // rules.evaluate_entry: same tests, same numbers, same order of addition.
  function evaluateEntry(candles, p) {
    var maP = p.ma_period, breakout = p.breakout, slopeLb = p.slope_lb, atrP = p.atr_period || 14;
    var n = candles.length;
    var need = minCandles(p);
    var close = n ? candles[n - 1].c : null;
    if (n < need) {
      return { ok: false, close: close, ma: null, ma_prev: null, prior_high: null, atr: null,
               above_ma: false, fresh_high: false, ma_rising: false,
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
    var ok = aboveMa && freshHigh && maRising;
    var pc = fmtPrice(close), pm = fmtPrice(ma), ph = fmtPrice(priorHigh);
    var reason;
    if (ok) {
      reason = 'Trend up: close ' + pc + ' is above the ' + maP + '-bar average ' + pm +
        '; fresh ' + breakout + '-bar higher high (beat the ' + ph + ' high of the last ' + breakout + ' candles); ' +
        maP + '-bar average is rising. BUY signal.';
    } else {
      var misses = [];
      if (!aboveMa) { misses.push('close ' + pc + ' is not above the ' + maP + '-bar average ' + pm); }
      if (!freshHigh) { misses.push('close ' + pc + ' is not a fresh higher high (last ' + breakout + '-bar high is ' + ph + ')'); }
      if (!maRising) { misses.push(maP + '-bar average ' + pm + ' is not rising (was ' + fmtPrice(maPrev) + ' ' + slopeLb + ' bars ago)'); }
      reason = 'No entry: ' + misses.join('; ') + '.';
    }
    return { ok: ok, reason: reason, close: close, ma: ma, ma_prev: maPrev, prior_high: priorHigh,
             atr: atrAt(candles, n - 1, atrP), above_ma: aboveMa, fresh_high: freshHigh, ma_rising: maRising };
  }

  // rules.evaluate_exit: a closed candle closes below the exit average.
  function evaluateExit(candles, p) {
    var period = p.exit_ma;
    var n = candles.length;
    if (n < period) {
      return { broken: false, close: null, ma: null, reason: 'Not enough history to check the ' + period + '-bar average.' };
    }
    var closes = new Array(n);
    for (var i = 0; i < n; i++) { closes[i] = candles[i].c; }
    var close = candles[n - 1].c;
    var ma = smaAt(closes, n - 1, period);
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
    var bars = new Array(n);
    for (i = 0; i < n; i++) {
      bars[i] = { t: ts[i], o: co[i] / scale, h: ch[i] / scale, l: cl[i] / scale, c: cc[i] / scale };
    }
    return { key: doc.key, label: doc.label, bars: bars };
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

  // Same as bt_engine.simulate. series: [{key, label, bars}] oldest first.
  function simulate(series, params, startTs, endTs) {
    var p = normaliseParams(params);
    var rp = ruleProfile(p);
    var exitMa = p.exit_ma;
    var W = Math.max(minCandles(rp), exitMa + 1, (rp.atr_period || 14) + 2);
    var fee = p.fee, slip = p.slippage, risk = p.risk_pct;
    var startBalance = p.starting_balance;
    var prep = {}, keys = [], s, i, k;
    for (i = 0; i < series.length; i++) {
      s = series[i];
      var bars = s.bars.slice().sort(function (a, b) { return a.t - b.t; });
      var closes = new Array(bars.length);
      var index = {};
      for (k = 0; k < bars.length; k++) { closes[k] = bars[k].c; index[bars[k].t] = k; }
      prep[s.key] = { label: s.label || s.key, bars: bars, closes: closes, index: index };
      keys.push(s.key);
    }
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
    var trades = [];
    var lastClose = {};
    var curve = [];
    var peak = startBalance, maxDd = 0.0, heldSlots = 0, totalSlots = 0;

    function equityValue() {
      var eq = cash;
      for (var key in positions) {
        if (Object.prototype.hasOwnProperty.call(positions, key)) { eq += positions[key].qty * lastClose[key]; }
      }
      return eq;
    }

    for (var ti = 0; ti < tsList.length; ti++) {
      var t = tsList[ti];
      for (ki = 0; ki < keys.length; ki++) {
        var key2 = keys[ki];
        var pr = prep[key2];
        var idx = pr.index[t];
        if (idx === undefined) { continue; }
        var bars2 = pr.bars;
        var bar = bars2[idx];
        lastClose[key2] = bar.c;
        totalSlots++;
        var win = bars2.slice(Math.max(0, idx - W + 1), idx + 1);

        var pos = positions[key2];
        if (pos) {
          heldSlots++;
          var stop = pos.stop;
          var exitPrice = null, kind = null, reason = null;
          if (bar.o <= stop) {
            exitPrice = bar.o * (1.0 - slip); kind = 'stop_gap';
            reason = 'Hard stop hit at the open: the candle opened at ' + fmtPrice(bar.o) + ', below the stop ' +
              fmtPrice(stop) + '. Sold at ' + fmtPrice(exitPrice) + ' (' + (slip * 100) + '% slippage).';
          } else if (bar.l <= stop) {
            exitPrice = stop * (1.0 - slip); kind = 'stop';
            reason = 'Hard stop hit: the price fell to the stop ' + fmtPrice(stop) + '. Sold at ' +
              fmtPrice(exitPrice) + ' (' + (slip * 100) + '% slippage).';
          } else {
            var ex = evaluateExit(win, rp);
            if (ex.broken) {
              exitPrice = bar.c * (1.0 - slip); kind = 'trend_break';
              reason = 'Trend broken: the candle closed at ' + fmtPrice(bar.c) + ', below the ' + exitMa +
                '-bar average ' + fmtPrice(ex.ma) + '. Sold at ' + fmtPrice(exitPrice) + ' (close minus ' + (slip * 100) + '% slippage).';
            }
          }
          if (exitPrice !== null) {
            var proceeds = pos.qty * exitPrice;
            var feeOut = proceeds * fee;
            cash += proceeds - feeOut;
            var costB = pos.qty * pos.entry_price;
            var pnl = proceeds - costB - pos.entry_fee - feeOut;
            trades.push({
              symbol: key2, label: pr.label, entry_t: pos.entry_time, exit_t: t,
              entry_i: pos.entry_i, exit_i: idx,
              entry_price: pos.entry_price, exit_price: exitPrice, qty: pos.qty,
              pnl: pnl, pnl_pct: pnl / costB * 100.0, fees: pos.entry_fee + feeOut,
              exit_kind: kind, bars: pos.bars, stop: stop,
              entry_reason: pos.entry_reason, exit_reason: reason
            });
            delete positions[key2];
            pos = null;
          } else {
            pos.bars++;
          }
        }

        if (!pos && idx >= Math.max(p.entry_ma + p.slope_lb, p.breakout + 1)) {
          var ev = evaluateEntry(win, rp);
          if (ev.ok) {
            var price = bar.c * (1.0 + slip);
            var stopNew = stopFor(rp, price, ev.atr);
            if (stopNew !== null) {
              var stopFill = stopNew * (1.0 - slip);
              var lossPerCoin = (price - stopFill) + price * fee + stopFill * fee;
              var eqNow = equityValue();
              var qty = Math.floor((eqNow * risk / lossPerCoin) * 1e8) / 1e8;
              var maxQty = Math.floor((cash / (price * (1.0 + fee))) * 1e8) / 1e8;
              qty = Math.min(qty, maxQty);
              if (qty > 0) {
                var cost = qty * price;
                var entryFee = cost * fee;
                cash -= cost + entryFee;
                positions[key2] = { qty: qty, entry_price: price, entry_fee: entryFee, stop: stopNew,
                                    entry_time: t, entry_i: idx, bars: 0, entry_reason: ev.reason };
              }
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
      var exitP = lastClose[ok2] * (1.0 - slip);
      var proceeds2 = pos2.qty * exitP;
      var feeOut2 = proceeds2 * fee;
      cash += proceeds2 - feeOut2;
      var cost2 = pos2.qty * pos2.entry_price;
      var pnl2 = proceeds2 - cost2 - pos2.entry_fee - feeOut2;
      trades.push({
        symbol: ok2, label: prep[ok2].label, entry_t: pos2.entry_time,
        exit_t: curve.length ? curve[curve.length - 1][0] : pos2.entry_time,
        entry_i: pos2.entry_i, exit_i: prep[ok2].bars.length - 1,
        entry_price: pos2.entry_price, exit_price: exitP, qty: pos2.qty,
        pnl: pnl2, pnl_pct: pnl2 / cost2 * 100.0, fees: pos2.entry_fee + feeOut2,
        exit_kind: 'end_of_data', bars: pos2.bars, stop: pos2.stop,
        entry_reason: pos2.entry_reason,
        exit_reason: 'Still open at the end of the test: closed at the last price ' + fmtPrice(exitP) +
          ' (minus ' + (slip * 100) + '% slippage).'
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
    var feesTotal = 0;
    for (i = 0; i < trades.length; i++) { feesTotal += trades[i].fees; }
    var exitKinds = {};
    for (i = 0; i < trades.length; i++) { exitKinds[trades[i].exit_kind] = (exitKinds[trades[i].exit_kind] || 0) + 1; }

    var bh = {}, bhSum = 0;
    for (ki = 0; ki < keys.length; ki++) {
      var kk = keys[ki];
      var inRange = prep[kk].bars.filter(function (b) { return b.t >= startTs && b.t <= endTs; });
      if (inRange.length) {
        var buy = inRange[0].o * (1.0 + slip) * (1.0 + fee);
        var sell = inRange[inRange.length - 1].c * (1.0 - slip) * (1.0 - fee);
        bh[kk] = (sell / buy - 1.0) * 100.0;
        bhSum += bh[kk];
      }
    }
    var bhFixed = {}, bhCount = Object.keys(bh).length;
    for (ki = 0; ki < keys.length; ki++) { if (bh[keys[ki]] !== undefined) { bhFixed[keys[ki]] = bh[keys[ki]]; } }
    bhFixed.avg = bhCount ? bhSum / bhCount : null;

    var stats = {
      trades: trades.length, wins: wins.length, losses: trades.length - wins.length,
      win_rate_pct: trades.length ? (wins.length / trades.length * 100.0) : null,
      total_return_pct: (equityEnd / startBalance - 1.0) * 100.0,
      final_equity: equityEnd,
      cagr_pct: (Math.pow(equityEnd / startBalance, 1.0 / years) - 1.0) * 100.0,
      max_drawdown_pct: maxDd,
      fees_paid: feesTotal,
      profit_factor: grossLoss > 0 ? grossProfit / grossLoss : null,
      exposure_pct: totalSlots ? (heldSlots / totalSlots * 100.0) : 0.0,
      exit_kinds: exitKinds,
      biggest_wins: biggestWins, biggest_losses: biggestLosses,
      start_ts: startTs, end_ts: endTs,
      bars_in_range: tsList.length,
      first_bar_t: tsList.length ? tsList[0] : null,
      last_bar_t: tsList.length ? tsList[tsList.length - 1] : null,
      buy_hold_pct: bhFixed.avg, buy_hold_by_symbol: bhFixed
    };

    var ma = {};
    for (ki = 0; ki < keys.length; ki++) {
      var mk = keys[ki];
      ma[mk] = { fast: smaList(prep[mk].closes, p.entry_ma), slow: smaList(prep[mk].closes, exitMa) };
    }
    return { engine_version: ENGINE_VERSION, params: p, trades: trades, stats: stats, curve: curve, ma: ma };
  }

  var BT = {
    ENGINE_VERSION: ENGINE_VERSION, MAX_RISK_PCT: MAX_RISK_PCT,
    DEFAULT_PARAMS: DEFAULT_PARAMS, normaliseParams: normaliseParams, ruleProfile: ruleProfile,
    decodeSeries: decodeSeries, simulate: simulate, evaluateEntry: evaluateEntry, evaluateExit: evaluateExit,
    stopFor: stopFor, atrAt: atrAt, smaAt: smaAt, minCandles: minCandles, _fmtPrice: fmtPrice
  };
  global.BT = BT;
  if (typeof module !== 'undefined' && module.exports) { module.exports = BT; }
})(typeof window !== 'undefined' ? window : globalThis);
